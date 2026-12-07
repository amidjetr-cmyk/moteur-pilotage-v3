#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
poche_retrotest.py — Phase 4 : rétro-test minimal de la jambe systématique de la poche offensive.

À quoi il sert : ÉLIMINER les mauvaises idées avant le papier, pas prouver qu'une stratégie marche. Un rétro-test positif ne
prouve rien (une seule histoire de marché, un univers choisi après coup, des paramètres que l'on a déjà vus) ; un rétro-test
négatif est une information utile : il évite trois mois de papier sur une idée sans avantage.

Principes
- Ce fichier ne réécrit aucune règle : il rejoue la boucle quotidienne de production (poche_offensive.py, chargé par son chemin) sur des
  séries historiques. Cascade de verdict, validateur de propositions (limites de portefeuille, taille, stop), exécution simulée à
  l'ouverture suivante, stop, objectif, trailing, sortie au temps, disjoncteurs et critère d'arrêt, coûts : tout est le code de production.
  Ce fichier ne fournit que la boucle, les données et les mesures.
- Aucun regard vers l'avenir : à la séance s, chaque fonction de production ne voit que les barres jusqu'à s incluse (vues bornées),
  et le résultat d'une séance ne dépend d'aucune barre postérieure (propriété testée : changer le futur ne change pas le passé).
- Données strictes : une série qui présente la moindre anomalie (barre incohérente, saut suspect non validé, séance manquante, hors séance)
  n'est pas réparée : la ligne est exclue et listée ; une anomalie sur l'indice de référence arrête le rétro-test.
- Walk-forward : fenêtres d'apprentissage puis de test, 4 paramètres au plus (garde-fou codé), au plus 81 combinaisons, valeur de
  production incluse dans chaque liste. La sélection ne voit que l'apprentissage ; une fenêtre est simulée à partir d'un état vide
  et ses positions ouvertes sont soldées à sa dernière clôture (FIN_FENETRE) : rien ne passe d'une fenêtre à l'autre.
- Verdict écrit avant les résultats (SEUILS) : REJETEE, NON_CONCLUANT ou NON_REJETEE. Jamais « validée ».

Ce que le code ne sait pas faire (voir LIMITES dans le rapport) : corriger le biais du survivant (univers connu après coup), valider les
données fournies, modéliser la liquidité, les dividendes ou le change, tester la jambe discrétionnaire ou l'agent.

Commandes
  selftest      vecteurs de contrôle internes (sans fichier)
  version       version et empreintes
  retrotest     paramètres de production seuls, fenêtres consécutives (verdict au mieux NON_CONCLUANT : pas de surface de paramètres)
  walk-forward  réglage sur l'apprentissage, test hors échantillon, surface de paramètres, sensibilité aux coûts, verdict

Codes de sortie : 0 le rétro-test est allé au bout (le verdict est dans la sortie, REJETEE comprise) ; 1 autotest en échec ; 2 paramètres,
grille ou arguments refusés ; 3 cœur ou poche_offensive.py refusés (empreinte) ; 5 fichier d'entrée illisible ou dossier de sortie
impossible à écrire ; 6 données inutilisables.

Bibliothèque standard Python (3.10+) uniquement ; aucun accès réseau ; aucune donnée personnelle dans ce fichier.
"""
from __future__ import annotations

import argparse
import bisect
import copy
import datetime as dt
import hashlib
import itertools
import json
import math
import os
import random
import statistics
import sys
import types

sys.dont_write_bytecode = True

VERSION = "0.4.0-phase4"
SCHEMA_DONNEES = "donnees-retrotest"
SCHEMA_GRILLE = "grille-retrotest"
SCHEMA_RAPPORT = "rapport-retrotest"

LONGUEUR_VUE_MIN = 420                  # barres visibles à chaque séance (l'ATR de Wilder oublie ≈ 14 séances sur 420 : écart < 1e-12)
IS_SEANCES_DEFAUT = 756                 # apprentissage : ≈ 3 ans
OOS_SEANCES_DEFAUT = 252                # test : ≈ 1 an, aussi le pas des fenêtres
IS_SEANCES_MIN = 126
OOS_SEANCES_MIN = 21
REPRISE_GEL_SEANCES = 20                # un gel (revue obligatoire) est levé, par hypothèse, après 20 séances de revue
RESULTATS_PASSES_MAX = 8                # derniers mouvements de jour de résultats fournis à la cascade
TEXTE_INVALIDATION = "Clôture sous le stop calculé par le moteur (règle mécanique du rétro-test)."
TEXTE_THESE = "Signal LONG_OK de la cascade déterministe (rétro-test mécanique, aucune thèse de l'agent)."
TEXTE_CONTRE_THESE = "Aucune contre-thèse : le rétro-test ne teste pas l'agent."
SOURCE_SYNTHETIQUE = "synthetique"      # valeur de `source` des séries fabriquées par ce fichier : le rapport le signale en tête
SOURCE_ABSENTE = "non indiquée"

PARAMETRES_REGLABLES = ("signal", "stop", "sortie")
PARAMETRES_EXCLUS = ("signal.vix_max", "signal.historique_min", "signal.saut_suspect")
PARAMETRES_MAX = 4
VALEURS_MAX = 5
COMBINAISONS_MAX = 81
SURFACE_EXTREMES = 5                    # lignes de surface montrées dans le rapport lisible, de chaque côté
GRILLE_DEFAUT = {"signal.cassure": [40, 55, 80], "stop.atr_stop": [2.0, 2.5, 3.0],
                 "sortie.tp1_r": [1.5, 2.0, 3.0], "sortie.trail_atr": [2.5, 3.0, 4.0]}

# Seuils du verdict, écrits avant d'avoir vu un résultat. Les modifier après lecture d'un rapport est un nouvel essai, à compter.
SEUILS = {
    "trades_min": 40,                   # comme arret_min_trades de la poche : en dessous, on ne conclut pas
    "trades_min_is": 20,                # une combinaison qui trade moins en apprentissage n'est pas éligible
    "meilleurs_retires": 3,             # l'espérance doit rester positive sans les 3 meilleurs trades
    "fenetres_positives_min": 0.5,      # au moins la moitié des fenêtres de test à R total positif
    "plateau_min": 0.5,                 # au moins la moitié des combinaisons à espérance positive hors échantillon
    "cout_multiple": 2.0,               # l'espérance doit rester positive avec des coûts ×2
}

LIMITES = (
    "Biais du survivant : l'univers est celui d'aujourd'hui, connu après coup ; les valeurs disparues, déclassées ou délistées en sont absentes. "
    "Les résultats sont optimistes de ce fait, d'une quantité que le code ne peut pas mesurer.",
    "Une seule histoire : un seul régime de marché sur la période fournie, des fenêtres de test de quelques dizaines de trades. "
    "L'erreur-type de l'espérance est affichée : tant que l'espérance est dans deux erreurs-types de zéro, son signe n'est pas établi.",
    "Dépendance au calendrier : les séances sont celles du calendrier Euronext codé dans le cœur (règles actuelles) ; un écart avec les "
    "données apparaît comme anomalie et exclut la ligne.",
    "Exécution : ouverture suivante au prix d'ouverture, coûts = frais + demi-spread des paramètres ; ni impact de marché, ni liquidité, "
    "ni dividendes (prix), ni change (EUR seulement).",
    "Recoupement des clôtures : simulé (deux sources identiques) ; il n'est pas testé ici. Le filtre des résultats n'est exercé que si "
    "un calendrier des publications est fourni (sinon : mode « résultats ignorés », indiqué dans le rapport).",
    "Périmètre : jambe systématique seulement. La jambe discrétionnaire, l'agent, la contre-passe et la qualité des faits sourcés ne sont pas testés.",
    "Chaque fenêtre repart d'un état vide et solde ses positions à sa dernière clôture (FIN_FENETRE) : les gagnants qui auraient continué "
    "sont coupés, ce qui pénalise un suiveur de tendance.",
    "Nombre d'essais : chaque combinaison de la grille est un essai ; refaire un rétro-test après avoir lu un rapport, avec d'autres "
    "réglages, est un essai de plus. La sélection sur l'apprentissage est optimiste, la fenêtre de test ne l'est pas.",
)


# ════════════════════════════════════════════════════════════════════════════
# 0. Chargement de poche_offensive.py par son chemin
# ════════════════════════════════════════════════════════════════════════════

class ErreurRetrotest(Exception):
    """Refus métier. `code` est le code de sortie de la commande ; `details` complète le message."""

    def __init__(self, code: int, message: str, **details):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


_PO = None
_PO_EMPREINTE = None


def sha256_octets(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def charger_poche(chemin=None, empreinte_attendue=None):
    """Charge poche_offensive.py depuis `chemin` (par défaut : à côté de ce fichier). `python3 -I` n'ajoute pas le dossier du script à
    sys.path : un `import` échouerait. Les octets lus sont ceux qui sont (éventuellement) vérifiés puis exécutés."""
    global _PO, _PO_EMPREINTE
    chemin = chemin or os.path.join(os.path.dirname(os.path.abspath(__file__)), "poche_offensive.py")
    try:
        with open(chemin, "rb") as f:
            source = f.read()
    except OSError as e:
        raise ErreurRetrotest(3, f"poche_offensive.py illisible : {chemin} ({e})")
    h = sha256_octets(source)
    if empreinte_attendue is not None and h != str(empreinte_attendue).strip().lower():
        raise ErreurRetrotest(3, f"empreinte de poche_offensive.py différente de celle annoncée : {h}")
    mod = types.ModuleType("poche_offensive_retrotest")
    mod.__file__ = chemin
    avant = sys.modules.get("poche_offensive_retrotest")
    sys.modules["poche_offensive_retrotest"] = mod
    try:
        exec(compile(source, chemin, "exec", dont_inherit=True), mod.__dict__)
    except Exception as e:
        if avant is None:
            sys.modules.pop("poche_offensive_retrotest", None)
        else:
            sys.modules["poche_offensive_retrotest"] = avant
        raise ErreurRetrotest(3, f"poche_offensive.py inexécutable : {e}")
    _PO, _PO_EMPREINTE = mod, h
    return mod, h


def poche():
    if _PO is None:
        charger_poche()
    return _PO


def empreinte_poche():
    poche()
    return _PO_EMPREINTE


def empreinte_fichier(chemin: str) -> str:
    with open(chemin, "rb") as f:
        return sha256_octets(f.read())


def empreinte_de_ce_fichier() -> str:
    return empreinte_fichier(os.path.abspath(__file__))


# ════════════════════════════════════════════════════════════════════════════
# 1. Grille : 4 paramètres au plus, la valeur de production dans chaque liste
# ════════════════════════════════════════════════════════════════════════════

def _lire_chemin(p: dict, chemin: str):
    section, nom = chemin.split(".")
    return p[section][nom]


def _ecrire_chemin(p: dict, chemin: str, valeur) -> None:
    section, nom = chemin.split(".")
    p[section][nom] = valeur


def _nombre(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def controle_grille(parametres, p: dict) -> list:
    """Erreurs de la grille {« section.nom » : [valeurs]} (liste vide si elle est acceptable). Garde-fous codés : 4 paramètres au plus
    (chaque degré de liberté ajoute du sur-ajustement), 2 à 5 valeurs chacun, 81 combinaisons au plus, seulement les sections signal,
    stop et sortie (le risque, les coûts et les freins ne se règlent pas sur l'historique), la valeur de production dans chaque liste,
    et chaque combinaison passe les garde-fous de valider_params."""
    po = poche()
    if not isinstance(parametres, dict) or not parametres:
        return ["grille : objet {« section.nom » : [valeurs]} non vide attendu"]
    err = []
    if len(parametres) > PARAMETRES_MAX:
        err.append(f"grille : {PARAMETRES_MAX} paramètres au plus ({len(parametres)})")
    valides = {}
    for chemin in sorted(parametres, key=str):
        valeurs = parametres[chemin]
        morceaux = chemin.split(".") if isinstance(chemin, str) else []
        if len(morceaux) != 2 or morceaux[0] not in PARAMETRES_REGLABLES or morceaux[1] not in po.DEFAUTS_POCHE[morceaux[0]] \
                or chemin in PARAMETRES_EXCLUS:
            err.append(f"grille.{chemin} : paramètre de {', '.join(PARAMETRES_REGLABLES)} attendu (hors {', '.join(PARAMETRES_EXCLUS)})")
            continue
        if not isinstance(valeurs, list) or not 2 <= len(valeurs) <= VALEURS_MAX or not all(_nombre(v) for v in valeurs) \
                or len(set(valeurs)) != len(valeurs):
            err.append(f"grille.{chemin} : de 2 à {VALEURS_MAX} nombres distincts attendus")
            continue
        if _lire_chemin(p, chemin) not in valeurs:
            err.append(f"grille.{chemin} : la valeur de production ({_lire_chemin(p, chemin)}) doit figurer dans la liste")
            continue
        valides[chemin] = valeurs
    if err:
        return err
    total = math.prod(len(v) for v in valides.values())
    if total > COMBINAISONS_MAX:
        return [f"grille : {COMBINAISONS_MAX} combinaisons au plus ({total})"]
    for c in combinaisons(valides, p):
        for e in po.valider_params(c["p"]):
            err.append(f"combinaison {c['valeurs']} : {e}")
            break
    return err[:10]


def combinaisons(parametres: dict, p: dict) -> list:
    """Combinaisons de la grille, dans un ordre déterministe ; `ecarts` : nombre de paramètres qui diffèrent de la production."""
    chemins = sorted(parametres)
    out = []
    for i, valeurs in enumerate(itertools.product(*(parametres[c] for c in chemins))):
        q = copy.deepcopy(p)
        for chemin, v in zip(chemins, valeurs):
            _ecrire_chemin(q, chemin, v)
        out.append({"id": i, "valeurs": dict(zip(chemins, valeurs)), "p": q,
                    "ecarts": sum(1 for c, v in zip(chemins, valeurs) if v != _lire_chemin(p, c))})
    return out


def lire_grille(brut) -> dict:
    """Fichier de grille {schema, parametres} → parametres (ValueError si la forme est mauvaise)."""
    if not isinstance(brut, dict) or brut.get("schema") != SCHEMA_GRILLE or set(brut) != {"schema", "parametres"}:
        raise ValueError(f"grille : {{schema: {SCHEMA_GRILLE!r}, parametres}} attendu")
    return brut["parametres"]


# ════════════════════════════════════════════════════════════════════════════
# 2. Données : séries strictes, calendrier des résultats, vues bornées
# ════════════════════════════════════════════════════════════════════════════
# Format du fichier de données :
#   {"schema": "donnees-retrotest",
#    "series": {clé: {"marche": "XPAR", "ajuste_splits": true, "source": "...", "barres": [["2019-01-02", o, h, b, c, v], ...]}, ...},
#    "resultats": {clé: ["2019-02-14", ...]}}          (facultatif : dates de publication des résultats, passées et à venir)
# Les séries ont le format de la collecte de production : le même fichier de séries sert aux deux.

def _longueur(serie) -> int:
    return len(serie["barres"]) if isinstance(serie, dict) and isinstance(serie.get("barres"), list) else 0


def longueur_vue(p: dict) -> int:
    return max(LONGUEUR_VUE_MIN, p["signal"]["historique_min"] + 120)


def _codes_anomalies(S: dict) -> list:
    """Codes d'anomalie d'une série, chacun une fois, dans l'ordre où la normalisation de production les rapporte."""
    return list(dict.fromkeys(a["code"] for a in S["anomalies"]))


def preparer_donnees(brut, p: dict, ignorer_resultats: bool = False) -> dict:
    """Séries normalisées une fois, avec la fonction de production : la moindre anomalie est bloquante (fenêtre = toute la série). Une
    ligne avec anomalie est exclue (listée avec ses codes) ; une anomalie sur un indice, ou aucune ligne exploitable, lève
    ErreurRetrotest(6). Les barres d'une ligne doivent aller jusqu'à la dernière séance de l'indice de référence.
    `ignorer_resultats` : sans calendrier des publications, une action est traitée comme n'ayant aucune publication dans l'horizon
    (le filtre des résultats n'est alors pas exercé) ; sinon elle reste non négociable."""
    po = poche()
    if not isinstance(brut, dict) or brut.get("schema") != SCHEMA_DONNEES:
        raise ErreurRetrotest(5, f"données : schema {SCHEMA_DONNEES!r} attendu")
    inconnus = sorted(str(k) for k in set(brut) - {"schema", "series", "resultats"})
    if inconnus:
        raise ErreurRetrotest(5, "données : champs inconnus : " + ", ".join(inconnus))
    series, calendriers = brut.get("series"), brut.get("resultats", {})
    if not isinstance(series, dict) or not series:
        raise ErreurRetrotest(5, "données : series : objet {clé: série} non vide attendu")
    if not isinstance(calendriers, dict):
        raise ErreurRetrotest(5, "données : resultats : objet {clé: [dates]} attendu")
    saut = p["signal"]["saut_suspect"]
    ref = p["indice_reference"]

    def normaliser(cle):
        u = p["univers"].get(cle, {})
        return po.normaliser_serie(series.get(cle), cle, saut, u.get("sauts_valides") or (), max(_longueur(series.get(cle)), 1))

    toutes, exclues = {}, {}
    for cle in sorted({ref} | {u["indice"] for u in p["univers"].values() if u.get("indice")}):
        S = normaliser(cle)
        motifs = _codes_anomalies(S)
        if S["marche"] != "XPAR":
            motifs.append("MARCHE_DIFFERENT")
        if motifs:
            raise ErreurRetrotest(6, f"indice {cle} inutilisable : {', '.join(motifs)}", indice=cle, motifs=motifs)
        toutes[cle] = {"S": S, "pos": {d: i for i, d in enumerate(S["d"])}}
    seances = toutes[ref]["S"]["d"]
    retenues = []
    for cle in sorted(p["univers"]):
        u = p["univers"][cle]
        S = toutes[cle]["S"] if cle in toutes else normaliser(cle)
        motifs = _codes_anomalies(S)
        if S["marche"] != u["marche"]:
            motifs.append("MARCHE_DIFFERENT")
        if not S["ajuste_splits"]:
            motifs.append("SERIE_NON_AJUSTEE")
        if S["d"] and S["d"][-1] < seances[-1]:
            motifs.append("SERIE_COURTE_FIN")
        if motifs:
            exclues[cle] = motifs
            continue
        toutes.setdefault(cle, {"S": S, "pos": {d: i for i, d in enumerate(S["d"])}})
        retenues.append(cle)
    if not retenues:
        raise ErreurRetrotest(6, "aucune ligne exploitable : " + "; ".join(f"{k} ({', '.join(v)})" for k, v in sorted(exclues.items())),
                              exclues=exclues)
    resultats, sans_calendrier = {}, []
    for cle in retenues:
        if p["univers"][cle]["type"] != "action":
            continue
        if cle not in calendriers:
            sans_calendrier.append(cle)
            continue
        dates = calendriers[cle]
        try:
            if not isinstance(dates, list) or len(dates) > 200:
                raise ValueError("liste de 200 dates au plus attendue")
            resultats[cle] = sorted({po._date_stricte(x) for x in dates})
        except ValueError as e:
            raise ErreurRetrotest(5, f"données : resultats.{cle} : {e}")
    sources = sorted({(toutes[cle]["S"]["source"].strip()[:60] or SOURCE_ABSENTE) if isinstance(toutes[cle]["S"]["source"], str) else SOURCE_ABSENTE
                      for cle in [ref, *retenues]})
    return {"seances": seances, "indice": ref, "toutes": toutes, "retenues": retenues, "exclues": exclues, "resultats": resultats,
            "sans_calendrier": sans_calendrier, "mouvements": {}, "ignorer": bool(ignorer_resultats), "sources": sources,
            "empreinte": poche().coeur().empreinte(brut)}


class Vues:
    """Séries telles que la séance `s` les voit : les `longueur` dernières barres jusqu'à s incluse, rien après. Se comporte comme le
    dictionnaire {clé: série normalisée} que consomment les fonctions de production."""

    def __init__(self, donnees: dict, longueur: int):
        self.donnees, self.longueur, self.seance, self._cache = donnees, longueur, None, {}

    def placer(self, s: dt.date) -> None:
        self.seance, self._cache = s, {}

    def get(self, cle, defaut=None):
        if cle in self._cache:
            v = self._cache[cle]
        else:
            v = None
            src = self.donnees["toutes"].get(cle)
            i = None if src is None else src["pos"].get(self.seance)
            if i is not None:
                S, a = src["S"], max(0, i + 1 - self.longueur)
                v = {"cle": cle, "d": S["d"][a:i + 1], "o": S["o"][a:i + 1], "h": S["h"][a:i + 1], "b": S["b"][a:i + 1],
                     "c": S["c"][a:i + 1], "v": S["v"][a:i + 1], "marche": S["marche"], "ajuste_splits": S["ajuste_splits"],
                     "source": S["source"], "anomalies": []}
            self._cache[cle] = v
        return defaut if v is None else v

    def __getitem__(self, cle):
        v = self.get(cle)
        if v is None:
            raise KeyError(cle)
        return v


def _mouvement_resultats(donnees: dict, cle: str, jour: dt.date, i_seance: int):
    """Mouvement (fraction du cours) autour d'une publication : plus grand écart de clôture à clôture du jour de la publication et du
    lendemain. Connu à la séance d'indice `i_seance` seulement si le lendemain est passé ; sinon None."""
    S = donnees["toutes"][cle]["S"]
    i = bisect.bisect_left(S["d"], jour)
    if i < 1 or i + 1 > i_seance or i + 1 >= len(S["c"]):
        return None
    c = S["c"]
    return max(abs(c[i] / c[i - 1] - 1), abs(c[i + 1] / c[i] - 1))


class FaitsResultats:
    """Faits « résultats » connus à la séance courante (dictionnaire {clé: faits} de la cascade). Avec un calendrier : prochaine
    publication (dernière date connue si aucune à venir : RESULTATS_INCONNUS) et derniers mouvements de jour de publication.
    Sans calendrier : mode « résultats ignorés » (aucune publication dans l'horizon) ou ligne non négociable, selon les données."""

    def __init__(self, donnees: dict, p: dict, seance: dt.date):
        self.donnees, self.p, self.seance, self._cache = donnees, p, seance, {}

    def __bool__(self):
        return True

    def get(self, cle, defaut=None):
        if cle not in self._cache:
            self._cache[cle] = self._faits(cle)
        return self._cache[cle] or defaut

    def _faits(self, cle):
        dates = self.donnees["resultats"].get(cle)
        if dates is None:
            if not self.donnees["ignorer"]:
                return None
            horizon = self.p["signal"]["horizon_defaut_seances"]
            return {"prochains_resultats": (self.seance + dt.timedelta(days=math.ceil(horizon * 1.5) + 10)).isoformat()}
        k = bisect.bisect_left(dates, self.seance)
        if k >= len(dates):
            return None
        faits = {"prochains_resultats": dates[k].isoformat()}
        i_seance = self.donnees["toutes"][cle]["pos"][self.seance]
        cache = self.donnees["mouvements"]
        mouvements = []
        for jour in dates[max(0, k - RESULTATS_PASSES_MAX):k]:
            m = cache.get((cle, jour))
            if m is None:
                m = _mouvement_resultats(self.donnees, cle, jour, i_seance)
                if m is not None:
                    cache[(cle, jour)] = m                    # connu une fois, valable ensuite
            if m is not None:
                mouvements.append(m)
        if mouvements:
            faits["mouvements_resultats_pct"] = mouvements
        return faits


def observations_cloture(cle: str, valeur: float, jour: dt.date, sources_min: int = 2) -> list:
    """Clôture « recoupée » synthétique : autant de sources identiques que l'univers l'exige (la première primaire)."""
    base = {"cle": cle, "date_obs": jour.isoformat(), "valeur": valeur, "extraction": "extrait_textuel"}
    return [{**base, "source_nom": f"Synthétique {i + 1}", "source_type": "primaire" if i == 0 else "secondaire",
             "url": f"https://exemple.invalid/s{i + 1}"} for i in range(max(2, sources_min))]


# ════════════════════════════════════════════════════════════════════════════
# 3. Signaux : verdict de production à chaque séance, calculé une fois par réglage du signal
# ════════════════════════════════════════════════════════════════════════════

def clef_signal(p: dict) -> str:
    """Le verdict ne dépend que des sections signal et stop : les réglages de sortie ou de coûts partagent la même chronologie."""
    return json.dumps([p["signal"], p["stop"]], sort_keys=True)


def premiere_seance(p: dict) -> int:
    """Première séance simulable : toutes les vues ont alors leur longueur pleine."""
    return longueur_vue(p)


def calculer_chronologie(donnees: dict, p: dict, debut=None, fin=None, progression=None) -> dict:
    """{clé: {séance: (force relative 63 j, entrée de référence, stop suggéré)}} des séances où la cascade de production rend LONG_OK."""
    po, L = poche(), longueur_vue(p)
    seances = donnees["seances"]
    debut = premiere_seance(p) if debut is None else debut
    fin = len(seances) - 1 if fin is None else fin
    vues = Vues(donnees, L)
    out = {cle: {} for cle in donnees["retenues"]}
    for k in range(debut, fin + 1):
        s = seances[k]
        vues.placer(s)
        ctx = {"seances": {"XPAR": s}, "vix": None, "faits": FaitsResultats(donnees, p, s)}
        for cle in donnees["retenues"]:
            if s not in donnees["toutes"][cle]["pos"]:          # ligne pas encore cotée : l'historique trop court est refusé par la cascade
                continue
            u = p["univers"][cle]
            v = po.verdict_setup(cle, u, vues[cle], vues.get(u.get("indice") or p["indice_reference"]), ctx, p)
            if v["verdict"] == "LONG_OK":
                out[cle][s] = (v["mesures"].get("rs_long") or 0.0, v["entree_ref"], v["stop_suggere"])
        if progression and (k - debut) % 250 == 249:
            progression(f"signaux : séance {k - debut + 1}/{fin - debut + 1}")
    return out


class Chronologies:
    """Une chronologie par réglage du signal, calculée à la demande et gardée."""

    def __init__(self, donnees: dict, progression=None):
        self.donnees, self.progression, self._cache = donnees, progression, {}

    def pour(self, p: dict) -> dict:
        cle = clef_signal(p)
        if cle not in self._cache:
            if self.progression:
                self.progression(f"signaux : nouveau réglage ({len(self._cache) + 1})")
            self._cache[cle] = calculer_chronologie(self.donnees, p, progression=self.progression)
        return self._cache[cle]


# ════════════════════════════════════════════════════════════════════════════
# 4. Simulation d'une fenêtre : la boucle quotidienne de production
# ════════════════════════════════════════════════════════════════════════════

def _compter(d: dict, code: str, n: int = 1) -> None:
    d[code] = d.get(code, 0) + n


def simuler(donnees: dict, p: dict, chrono: dict, i0: int, i1: int) -> dict:
    """Séances d'indices i0 à i1 inclus, à partir d'un état vide (capital initial des paramètres). Chaque séance :
    1. rejouer_seance de production (exécutions simulées à l'ouverture des propositions de la veille, barres, stops, objectifs, freins) ;
    2. si les freins le permettent, les signaux LONG_OK du jour, classés par force relative décroissante, passent un à un par
       valider_proposition (entrée = clôture, stop = stop suggéré, deux sources identiques simulées) puis enregistrer_proposition ;
    3. un gel est levé après REPRISE_GEL_SEANCES séances (revue supposée) ; un arrêt n'est jamais levé.
    À la dernière séance, les positions ouvertes sont soldées à la clôture (FIN_FENETRE) et les propositions en attente abandonnées."""
    po = poche()
    seances = donnees["seances"]
    if not 1 <= i0 <= i1 < len(seances):
        raise ValueError("fenêtre hors des séances disponibles")
    vues = Vues(donnees, longueur_vue(p))
    etat = po.etat_vide(p, seance=seances[i0 - 1])
    ref = donnees["toutes"][p["indice_reference"]]
    capital = float(p["capital_initial_eur"])
    courbe, indice, expo = [capital], [ref["S"]["c"][ref["pos"][seances[i0 - 1]]]], [0.0]
    trades, rejets, non_executees = [], {}, {}
    nb = {"deposees": 0, "validees": 0, "executees": 0}
    gels, arret, gel_depuis = [], None, None
    for k in range(i0, i1 + 1):
        s = seances[k]
        vues.placer(s)
        n_avant = etat["compteurs"]["n"]
        for e in po.rejouer_seance(etat, p, s, vues, s.isoformat() + "T17:30:00Z"):
            if e["type"] == "ENTREE_EXECUTEE":
                nb["executees"] += 1
            elif e["type"] in ("ENTREE_ANNULEE", "ENTREE_NON_EXECUTEE"):
                _compter(non_executees, e["detail"])
        nouveaux = etat["compteurs"]["n"] - n_avant
        if nouveaux:
            trades.extend({**t, "fin_fenetre": False} for t in etat["journal"][-nouveaux:])
        eq = po.equity(etat)
        courbe.append(eq)
        expo.append((eq - etat["capital"]["cash"]) / eq if eq > 0 else 0.0)
        indice.append(ref["S"]["c"][ref["pos"][s]])
        if etat["disjoncteur"]["niveau"] == "GEL":
            if gel_depuis is None:
                gel_depuis = k
                gels.append(s.isoformat())
            elif k - gel_depuis >= REPRISE_GEL_SEANCES:
                po.lever_gel(etat, s, f"reprise simulée après une revue de {REPRISE_GEL_SEANCES} séances")
                gel_depuis = None
        if etat["arret"]["actif"] and arret is None:
            arret = {"date": s.isoformat(), "motifs": list(etat["arret"]["motifs"])}
        if k < i1 and not etat["arret"]["actif"] and etat["disjoncteur"]["niveau"] != "GEL":
            _decider(po, donnees, p, chrono, etat, vues, s, nb, rejets)
    s_fin = seances[i1]
    for pid in sorted(etat["positions"]):
        pos = etat["positions"][pid]
        po.appliquer_sortie(etat, pid, {"unites": pos["unites"], "prix": vues[pos["cle"]]["c"][-1], "raison": "FIN_FENETRE"}, p)
        pos["unites"] = 0
        trades.append({**po.cloturer_si_solde(etat, pid, s_fin), "fin_fenetre": True})
    courbe[-1], expo[-1] = po.equity(etat), 0.0
    return {"i0": i0, "i1": i1, "debut": seances[i0].isoformat(), "fin": s_fin.isoformat(), "trades": trades, "courbe": courbe,
            "indice": indice, "expo": expo, "capital": capital, "gels": gels, "arret": arret,
            "propositions": {**nb, "rejets": rejets, "non_executees": non_executees}}


def _decider(po, donnees, p, chrono, etat, vues, s, nb, rejets) -> None:
    """Décisions du soir de la séance s : les signaux du jour passent, dans l'ordre, par le validateur de production."""
    du_jour = sorted(((rs, cle, entree, stop) for cle, serie in chrono.items() if s in serie for rs, entree, stop in [serie[s]]),
                     key=lambda t: (-t[0], t[1]))
    faits = FaitsResultats(donnees, p, s)
    for _, cle, entree, stop in du_jour:
        if any(x["cle"] == cle for x in itertools.chain(etat["positions"].values(), etat["propositions"].values())):
            continue
        exig = p["univers"][cle].get("exigences_cloture") or {}
        ctx = {"seances": {"XPAR": s}, "vix": None, "faits": faits,
               "observations": observations_cloture(cle, vues[cle]["c"][-1], s, exig.get("sources_min", 2))}
        prop = {"cle": cle, "jambe": "systematique", "entree": entree, "stop": stop, "invalidation": TEXTE_INVALIDATION,
                "these": TEXTE_THESE, "contre_these": TEXTE_CONTRE_THESE}
        nb["deposees"] += 1
        val = po.valider_proposition(prop, etat, ctx, p, vues)
        if val["valide"]:
            po.enregistrer_proposition(etat, val, p)
            nb["validees"] += 1
        else:
            for r in val["rejets"]:
                _compter(rejets, r["code"])


# ════════════════════════════════════════════════════════════════════════════
# 5. Données synthétiques (autotest et tests) : marches aléatoires à régimes, publications de résultats
# ════════════════════════════════════════════════════════════════════════════

def _seances_jusqu_a(fin: dt.date, n: int) -> list:
    c, out, d = poche().coeur(), [], fin
    while len(out) < n:
        if c.est_seance(d, "XPAR"):
            out.append(d)
        d -= dt.timedelta(days=1)
    return sorted(out)


def _serie_synthetique(dates, depart, graine, bruit, derives, publications=()):
    """Marche aléatoire à dérive par régime (60 à 160 séances chacun) ; un écart de ±1 % à ±6 % les jours de publication."""
    rng = random.Random(graine)
    clotures, px, drift, restant = [], depart, 0.0, 0
    sauts = {d: rng.choice((-1, 1)) * rng.uniform(0.01, 0.06) for d in publications}
    for d in dates:
        if restant == 0:
            drift, restant = rng.choice(derives), rng.randint(60, 160)
        restant -= 1
        px *= 1 + drift + (rng.random() - 0.5) * 2 * bruit
        px *= 1 + sauts.get(d, 0.0)
        clotures.append(px)
    barres, prec = [], depart
    for d, c in zip(dates, clotures):
        o = prec * (1 + (rng.random() - 0.5) * bruit)
        h = max(o, c) * (1 + rng.random() * bruit * 0.5)
        b = min(o, c) * (1 - rng.random() * bruit * 0.5)
        barres.append([d.isoformat(), round(o, 4), round(h, 4), round(b, 4), round(c, 4), 100000])
        prec = c
    return {"marche": "XPAR", "ajuste_splits": True, "source": "synthetique", "barres": barres}


def donnees_synthetiques(graine: int = 1, n_seances: int = 1100, fin: dt.date = dt.date(2026, 12, 4), actions: int = 4,
                         derive_action=(0.0030, 0.0012, 0.0, -0.0015), derive_indice=(0.0006, 0.0003, -0.0004)):
    """(données, bloc privé de paramètres) : un indice « IDX », `actions` actions et un ETF, sur `n_seances` séances finissant à `fin`, avec
    le calendrier de leurs publications de résultats (une tous les 63 séances, jusqu'à 80 séances après la fin). Déterministe."""
    dates = _seances_jusqu_a(fin, n_seances)
    futur = _seances_jusqu_a(fin + dt.timedelta(days=140), n_seances + 100)[n_seances:]
    series, resultats, univers = {"IDX": _serie_synthetique(dates, 100.0, graine * 1000 + 1, 0.006, derive_indice)}, {}, {}
    themes = ("industrie", "sante", "luxe", "energie", "tech", "banque")
    for i in range(actions):
        cle = f"A{i + 1}"
        publications = (dates + futur)[10 + 7 * i::63]
        series[cle] = _serie_synthetique(dates, 50.0 + 10 * i, graine * 1000 + 10 + i, 0.012, derive_action, [d for d in publications if d <= fin])
        resultats[cle] = [d.isoformat() for d in publications]
        univers[cle] = {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": themes[i % len(themes)], "enveloppe": "PEA"}
    series["E1"] = _serie_synthetique(dates, 80.0, graine * 1000 + 99, 0.008, derive_indice)
    univers["E1"] = {"marche": "XPAR", "devise": "EUR", "type": "etf", "theme": "monde", "enveloppe": "PEA"}
    return ({"schema": SCHEMA_DONNEES, "series": series, "resultats": resultats},
            {"capital_initial_eur": 10000, "indice_reference": "IDX", "mode": "papier", "univers": univers})


# ════════════════════════════════════════════════════════════════════════════
# 6. Mesures : trades, rendement, drawdown, indice à exposition égale
# ════════════════════════════════════════════════════════════════════════════

def compteurs_de(trades: list) -> dict:
    """Compteurs au format de la poche (poche_offensive.kpi les lit) à partir de trades clos en R net de coûts."""
    c = {"n": 0, "gagnants": 0, "perdants": 0, "somme_r": 0.0, "somme_r2": 0.0, "gains_r": 0.0, "pertes_r": 0.0}
    for t in trades:
        r = t["R_net"]
        c["n"] += 1
        c["somme_r"] += r
        c["somme_r2"] += r * r
        if r > 0:
            c["gagnants"] += 1
            c["gains_r"] += r
        elif r < 0:
            c["perdants"] += 1
            c["pertes_r"] -= r
    return c


def esperance_sans_meilleurs(trades: list, k: int):
    """Espérance (R net) une fois retirés les k meilleurs trades ; None s'il n'en reste aucun."""
    reste = sorted((t["R_net"] for t in trades), reverse=True)[k:]
    return sum(reste) / len(reste) if reste else None


def part_gains_des_meilleurs(trades: list, k: int):
    """Part du total des gains (R > 0) due aux k meilleurs trades ; None s'il n'y a aucun gain."""
    gains = sorted((t["R_net"] for t in trades if t["R_net"] > 0), reverse=True)
    return sum(gains[:k]) / sum(gains) if gains else None


def rendement_indice_expose(sim: dict) -> float:
    """Rendement de l'indice détenu à la même exposition que la poche, séance par séance (exposition de la veille au soir, sans coûts) :
    ce que rapporterait le seul pari « être investi », sans le choix des valeurs ni du moment."""
    b = 1.0
    for t in range(1, len(sim["indice"])):
        b *= 1 + sim["expo"][t - 1] * (sim["indice"][t] / sim["indice"][t - 1] - 1)
    return b - 1


def agreger(sims: list) -> dict:
    """Mesures de fenêtres consécutives : trades poolés, rendement chaîné, drawdown de la courbe chaînée, indice, indice à exposition égale."""
    po = poche()
    trades = [t for s in sims for t in s["trades"]]
    niveau = pic = 1.0
    dd = 0.0
    r_indice = r_expose = 1.0
    expo_somme = n_seances = 0
    for s in sims:
        base = s["courbe"][0]
        for eq in s["courbe"][1:]:
            v = niveau * eq / base
            pic = max(pic, v)
            dd = max(dd, 1 - v / pic)
        niveau *= s["courbe"][-1] / base
        r_indice *= s["indice"][-1] / s["indice"][0]
        r_expose *= 1 + rendement_indice_expose(s)
        expo_somme += sum(s["expo"][1:])
        n_seances += len(s["expo"]) - 1
    return {"n_fenetres": len(sims), "n_seances": n_seances, "kpi": po.kpi(compteurs_de(trades)), "trades": trades,
            "rendement": niveau - 1, "rendement_indice": r_indice - 1, "rendement_indice_expose": r_expose - 1,
            "ecart_expose": niveau - r_expose, "exposition_moyenne": expo_somme / n_seances if n_seances else None,
            "drawdown_max": dd, "gels": sum(len(s["gels"]) for s in sims),
            "arret": next((s["arret"] for s in sims if s["arret"]), None),
            "fin_fenetre": sum(1 for t in trades if t["fin_fenetre"]),
            "fenetres_positives": sum(1 for s in sims if sum(t["R_net"] for t in s["trades"]) > 0)}


def _p_couts(p: dict, multiple: float) -> dict:
    q = copy.deepcopy(p)
    q["frais"] = {k: v * multiple for k, v in p["frais"].items()}
    return q


# ════════════════════════════════════════════════════════════════════════════
# 7. Walk-forward : réglage sur l'apprentissage, test hors échantillon
# ════════════════════════════════════════════════════════════════════════════

def fenetres_walk_forward(n_seances: int, premiere: int, is_seances: int, oos_seances: int) -> list:
    """Fenêtres [apprentissage, test] glissantes, le pas étant la longueur du test : les tests sont contigus et ne se recouvrent jamais ;
    l'apprentissage précède son test et finit la séance d'avant. Seules les fenêtres de test entières sont gardées.
    is_seances = 0 : aucun réglage (paramètres de production seuls), les tests commencent à `premiere`."""
    out, j0 = [], premiere + is_seances
    while j0 + oos_seances <= n_seances:
        out.append({"is": (j0 - is_seances, j0 - 1) if is_seances else None, "oos": (j0, j0 + oos_seances - 1)})
        j0 += oos_seances
    return out


def score_apprentissage(k: dict):
    """Critère de sélection, écrit à l'avance : espérance nette moins une erreur-type (borne basse : une combinaison à espérance bruitée
    ne gagne pas). None si l'apprentissage compte moins de trades_min_is trades : la combinaison n'est pas éligible."""
    if k["n"] < SEUILS["trades_min_is"] or k["esperance_r"] is None or k["erreur_type_r"] is None:
        return None
    return k["esperance_r"] - k["erreur_type_r"]


def choisir(apprentissage: list, base: dict):
    """Combinaison retenue sur l'apprentissage : meilleur score, à égalité la plus proche de la production, puis la première de la
    grille. Aucune éligible : la production. Renvoie (id, raison)."""
    eligibles = [a for a in apprentissage if a["score"] is not None]
    if not eligibles:
        return base["id"], "AUCUNE_ELIGIBLE"
    meilleur = min(eligibles, key=lambda a: (-a["score"], a["ecarts"], a["id"]))
    return meilleur["id"], ("PRODUCTION" if meilleur["id"] == base["id"] else "MEILLEUR_SCORE")


def walk_forward(donnees: dict, p: dict, parametres=None, is_seances: int = IS_SEANCES_DEFAUT, oos_seances: int = OOS_SEANCES_DEFAUT,
                 progression=None) -> dict:
    """Walk-forward. Sans `parametres`, aucun réglage : les paramètres de production sont testés sur des fenêtres consécutives."""
    if parametres:
        erreurs = controle_grille(parametres, p)
        if erreurs:
            raise ErreurRetrotest(2, "grille refusée : " + " ; ".join(erreurs), erreurs=erreurs)
        if not is_seances:
            raise ErreurRetrotest(2, "grille : une fenêtre d'apprentissage est nécessaire pour choisir une combinaison (sans grille, aucun réglage)")
        combos = combinaisons(parametres, p)
    else:
        combos, is_seances = [{"id": 0, "valeurs": {}, "p": copy.deepcopy(p), "ecarts": 0}], 0
    if (is_seances and is_seances < IS_SEANCES_MIN) or oos_seances < OOS_SEANCES_MIN:
        raise ErreurRetrotest(2, f"fenêtres : apprentissage d'au moins {IS_SEANCES_MIN} séances (ou 0), test d'au moins {OOS_SEANCES_MIN}")
    premiere = premiere_seance(p)
    fenetres = fenetres_walk_forward(len(donnees["seances"]), premiere, is_seances, oos_seances)
    if not fenetres:
        raise ErreurRetrotest(6, f"historique trop court : {len(donnees['seances'])} séances, au moins "
                                 f"{premiere + is_seances + oos_seances} requises ({premiere} d'échauffement, {is_seances} d'apprentissage, "
                                 f"{oos_seances} de test)")
    chronos = Chronologies(donnees, progression)
    base = next(c for c in combos if c["ecarts"] == 0)
    par_fenetre = []
    for n, w in enumerate(fenetres, 1):
        if progression:
            progression(f"fenêtre {n}/{len(fenetres)}")
        apprentissage = []
        if w["is"]:
            for c in combos:
                k = agreger([simuler(donnees, c["p"], chronos.pour(c["p"]), *w["is"])])["kpi"]
                apprentissage.append({"id": c["id"], "ecarts": c["ecarts"], "kpi": k, "score": score_apprentissage(k)})
        choisi, raison = choisir(apprentissage, base)
        tests = {c["id"]: simuler(donnees, c["p"], chronos.pour(c["p"]), *w["oos"]) for c in combos}
        par_fenetre.append({"fenetre": w, "apprentissage": apprentissage, "choisi": choisi, "raison": raison, "tests": tests})
    ids = [c["id"] for c in combos]
    surface = {i: agreger([f["tests"][i] for f in par_fenetre]) for i in ids}
    couts = {"brut": None, "x1": surface[base["id"]], "x2": None}
    for nom, multiple in (("brut", 0.0), ("x2", SEUILS["cout_multiple"])):
        q = _p_couts(p, multiple)
        couts[nom] = agreger([simuler(donnees, q, chronos.pour(q), *w["oos"]) for w in fenetres])
    return {"combinaisons": [{"id": c["id"], "valeurs": c["valeurs"], "ecarts": c["ecarts"]} for c in combos], "base_id": base["id"],
            "reglage": bool(is_seances), "is_seances": is_seances, "oos_seances": oos_seances, "premiere": premiere,
            "fenetres": par_fenetre, "surface": surface, "base": surface[base["id"]],
            "choisi": agreger([f["tests"][f["choisi"]] for f in par_fenetre]) if is_seances else surface[base["id"]], "couts": couts}


# ════════════════════════════════════════════════════════════════════════════
# 8. Verdict : écrit avant les résultats
# ════════════════════════════════════════════════════════════════════════════

def mesures_du_verdict(wf: dict) -> dict:
    """Mesures du verdict : paramètres de production, tests hors échantillon mis bout à bout."""
    b = wf["base"]
    positives = [a for a in wf["surface"].values() if a["kpi"]["esperance_r"] is not None and a["kpi"]["esperance_r"] > 0]
    return {"n_trades": b["kpi"]["n"], "esperance_r": b["kpi"]["esperance_r"],
            "esperance_r_x2": wf["couts"]["x2"]["kpi"]["esperance_r"],
            "esperance_sans_meilleurs": esperance_sans_meilleurs(b["trades"], SEUILS["meilleurs_retires"]),
            "part_fenetres_positives": b["fenetres_positives"] / b["n_fenetres"] if b["n_fenetres"] else None,
            "part_combos_positifs": len(positives) / len(wf["surface"]) if wf["reglage"] else None,
            "ecart_expose": b["ecart_expose"], "arret": b["arret"] is not None}


def evaluer_verdict(m: dict) -> dict:
    """REJETEE : assez de trades et un critère éliminatoire échoue. NON_REJETEE : tous les critères sont évalués et réussis. NON_CONCLUANT
    sinon (échantillon trop court, critère de robustesse en échec ou non évalué). NON_REJETEE n'est pas une validation : c'est une idée
    qui a survécu à ces tests-là, sur ces données-là."""
    s = SEUILS

    def positif(x):
        return None if x is None else x > 0

    def au_moins(x, seuil):
        return None if x is None else x >= seuil

    criteres = [
        ("TRADES_SUFFISANTS", "ROBUSTESSE", f"au moins {s['trades_min']} trades hors échantillon", "n", m["n_trades"], s["trades_min"],
         m["n_trades"] >= s["trades_min"]),
        ("ESPERANCE_POSITIVE", "ELIMINATOIRE", "espérance nette hors échantillon strictement positive", "R", m["esperance_r"], 0.0,
         positif(m["esperance_r"])),
        ("PAS_D_ARRET", "ELIMINATOIRE", "aucun critère d'arrêt de la poche déclenché dans une fenêtre de test", "oui/non", m["arret"], False,
         not m["arret"]),
        ("BAT_L_INDICE_EXPOSE", "ELIMINATOIRE", "rendement supérieur à celui de l'indice détenu à la même exposition (écart)", "pct",
         m["ecart_expose"], 0.0, positif(m["ecart_expose"])),
        ("COUTS_DOUBLES", "ROBUSTESSE", f"espérance encore positive avec des coûts ×{s['cout_multiple']:g}", "R", m["esperance_r_x2"], 0.0,
         positif(m["esperance_r_x2"])),
        ("SANS_LES_MEILLEURS", "ROBUSTESSE", f"espérance encore positive sans les {s['meilleurs_retires']} meilleurs trades", "R",
         m["esperance_sans_meilleurs"], 0.0, positif(m["esperance_sans_meilleurs"])),
        ("FENETRES", "ROBUSTESSE", "part des fenêtres de test à R total positif", "pct", m["part_fenetres_positives"],
         s["fenetres_positives_min"], au_moins(m["part_fenetres_positives"], s["fenetres_positives_min"])),
        ("PLATEAU", "ROBUSTESSE", "part des combinaisons de la grille à espérance positive hors échantillon", "pct", m["part_combos_positifs"],
         s["plateau_min"], au_moins(m["part_combos_positifs"], s["plateau_min"])),
    ]
    criteres = [{"code": c, "type": t, "libelle": lib, "unite": u, "valeur": v, "seuil": seuil, "ok": ok}
                for c, t, lib, u, v, seuil, ok in criteres]
    if m["n_trades"] >= s["trades_min"] and any(c["type"] == "ELIMINATOIRE" and c["ok"] is False for c in criteres):
        verdict = "REJETEE"
    elif all(c["ok"] is True for c in criteres):
        verdict = "NON_REJETEE"
    else:
        verdict = "NON_CONCLUANT"
    raisons = [c["code"] for c in criteres if c["ok"] is not True]
    return {"verdict": verdict, "criteres": criteres, "raisons": raisons}


# ════════════════════════════════════════════════════════════════════════════
# 9. Rapport : JSON (audit) et Markdown (lecture)
# ════════════════════════════════════════════════════════════════════════════

def _a(x, n=6):
    return None if x is None else round(float(x), n)


def resume_agregat(a: dict) -> dict:
    """Mesures d'un agrégat de fenêtres, sans la liste des trades."""
    k = a["kpi"]
    return {"trades": k["n"], "taux_reussite": k["taux_reussite"], "gain_moyen_r": k["gain_moyen_r"], "perte_moyenne_r": k["perte_moyenne_r"],
            "payoff": k["payoff"], "profit_factor": k["profit_factor"], "esperance_r": k["esperance_r"], "total_r": k["total_r"],
            "ecart_type_r": k["ecart_type_r"], "erreur_type_r": k["erreur_type_r"], "t": k["t"], "significatif": k["significatif"],
            "rendement": _a(a["rendement"]), "rendement_indice": _a(a["rendement_indice"]),
            "rendement_indice_expose": _a(a["rendement_indice_expose"]), "ecart_expose": _a(a["ecart_expose"]),
            "exposition_moyenne": _a(a["exposition_moyenne"]), "drawdown_max": _a(a["drawdown_max"]), "gels": a["gels"],
            "arret": a["arret"], "trades_soldes_en_fin_de_fenetre": a["fin_fenetre"], "fenetres": a["n_fenetres"],
            "fenetres_positives": a["fenetres_positives"], "seances": a["n_seances"]}


def _trade(t: dict) -> dict:
    return {k: t[k] for k in ("cle", "date_entree", "date_sortie", "entree", "sortie_moy", "unites", "R_net", "raison", "tp1_pris",
                              "sessions", "fin_fenetre")}


def construire_rapport(donnees: dict, p: dict, wf: dict, contexte: dict) -> dict:
    """Rapport complet, JSON-sérialisable. `contexte` : empreintes (retrotest, poche_offensive, coeur, params, donnees, grille),
    grille (ou None) et date du calcul : ce rapport s'auto-décrit pour qu'un second rétro-test soit comparable."""
    seances = donnees["seances"]
    m = mesures_du_verdict(wf)
    v = evaluer_verdict(m)
    fen = []
    for f in wf["fenetres"]:
        w, base = f["fenetre"], f["tests"][wf["base_id"]]
        k_choisi = f["tests"][f["choisi"]]
        ligne = {"test": {"debut": seances[w["oos"][0]].isoformat(), "fin": seances[w["oos"][1]].isoformat()},
                 "apprentissage": None if not w["is"] else {"debut": seances[w["is"][0]].isoformat(), "fin": seances[w["is"][1]].isoformat()},
                 "production": resume_agregat(agreger([base])), "choisi": f["choisi"], "raison": f["raison"]}
        if wf["reglage"]:
            ap = next(a for a in f["apprentissage"] if a["id"] == f["choisi"])
            ligne["valeurs_choisies"] = wf["combinaisons"][f["choisi"]]["valeurs"]
            ligne["apprentissage_choisi"] = {"trades": ap["kpi"]["n"], "esperance_r": ap["kpi"]["esperance_r"], "score": _a(ap["score"])}
            ligne["test_choisi"] = resume_agregat(agreger([k_choisi]))
        fen.append(ligne)
    reglage = None
    if wf["reglage"]:
        ap_choisis = [a["kpi"]["esperance_r"] for f in wf["fenetres"] for a in f["apprentissage"]
                      if a["id"] == f["choisi"] and a["kpi"]["esperance_r"] is not None]
        e_is = sum(ap_choisis) / len(ap_choisis) if ap_choisis else None
        e_oos, e_base = wf["choisi"]["kpi"]["esperance_r"], wf["base"]["kpi"]["esperance_r"]
        reglage = {"changements": sum(1 for f in wf["fenetres"] if f["choisi"] != wf["base_id"]), "fenetres": len(wf["fenetres"]),
                   "esperance_apprentissage_moyenne": _a(e_is, 4), "esperance_test_choisi": e_oos, "esperance_test_production": e_base,
                   "degradation": None if e_is is None or e_oos is None else _a(e_is - e_oos, 4),
                   "apporte": None if e_oos is None or e_base is None else e_oos > e_base}
    return {"schema": SCHEMA_RAPPORT, "version": VERSION, "calcule_le": contexte.get("calcule_le"), "empreintes": contexte["empreintes"],
            "conditions": {"seances": len(seances), "premiere_seance": seances[0].isoformat(), "derniere_seance": seances[-1].isoformat(),
                           "indice": donnees["indice"], "lignes_retenues": donnees["retenues"], "lignes_exclues": donnees["exclues"],
                           "actions_sans_calendrier": donnees["sans_calendrier"], "resultats_ignores": donnees["ignorer"],
                           "sources": donnees["sources"], "synthetique": any(SOURCE_SYNTHETIQUE in s.lower() for s in donnees["sources"]),
                           "echauffement_seances": wf["premiere"], "apprentissage_seances": wf["is_seances"], "test_seances": wf["oos_seances"],
                           "fenetres": len(wf["fenetres"]), "grille": contexte.get("grille"), "combinaisons": len(wf["combinaisons"]),
                           "capital_initial_eur": p["capital_initial_eur"], "frais_pct_par_ordre": p["frais"]["pct_par_ordre"],
                           "spread_pct": p["frais"]["spread_pct"]},
            "seuils": dict(SEUILS), "verdict": v, "mesures": m,
            "hors_echantillon": resume_agregat(wf["base"]), "trades_hors_echantillon": [_trade(t) for t in wf["base"]["trades"]],
            "couts": {nom: resume_agregat(wf["couts"][nom]) for nom in ("brut", "x1", "x2")}, "fenetres_de_test": fen, "reglage": reglage,
            "surface": [{"id": c["id"], "valeurs": c["valeurs"], "ecarts": c["ecarts"], **{k: resume_agregat(wf["surface"][c["id"]])[k] for k in
                                                                                            ("trades", "esperance_r", "rendement")}}
                        for c in wf["combinaisons"]] if wf["reglage"] else None,
            "limites": list(LIMITES)}


LIBELLES_VERDICT = {
    "REJETEE": "REJETÉE — l'idée est éliminée : ne pas passer au papier avec ces paramètres",
    "NON_CONCLUANT": "NON CONCLUANT — rien n'est éliminé, rien n'est établi",
    "NON_REJETEE": "NON REJETÉE — l'idée a survécu à ces tests, sur ces données ; ce n'est pas une validation",
}
SUITE = {
    "REJETEE": "Un critère éliminatoire échoue avec assez de trades : revoir l'idée avant tout papier. Un nouveau réglage est un nouvel essai, à compter.",
    "NON_CONCLUANT": "L'échantillon ou la robustesse ne permettent pas de trancher. Le papier peut commencer si vous le décidez ; il ne tranchera pas "
                     "non plus sur la rentabilité (8 à 12 semaines ne comptent que quelques trades) : sa porte est le processus (PROCEDURE_PAPIER.md).",
    "NON_REJETEE": "Le papier peut commencer. Ce résultat ne prouve rien sur l'avenir ; sa porte de passage reste le processus (PROCEDURE_PAPIER.md).",
}


def _f(x, n=2):
    return "n.d." if x is None else poche().coeur().fmt_nombre(x, n)


def _pc(x, n=1):
    return "n.d." if x is None else poche().coeur().fmt_pct(x, n)


def _rr(x, n=2):
    return "n.d." if x is None else ("+" if x > 0 else "") + _f(x, n) + " R"


def _oui(ok):
    return "n.d." if ok is None else ("oui" if ok else "non")


def _neg(x):
    return None if x is None else -x


def _signe(h: dict) -> str:
    """Le signe de l'espérance n'est dit établi que s'il dépasse deux erreurs-types ET que l'échantillon atteint trades_min : avec 12 trades,
    un t de 2,4 ne vaut presque rien."""
    if not h["significatif"]:
        return "non établi"
    return "établi" if h["trades"] >= SEUILS["trades_min"] else f"non établi (moins de {SEUILS['trades_min']} trades)"


def _valeur(x, unite):
    """Mesure ou seuil d'un critère, dans son unité : « R » (multiples du risque), « pct » (fraction rendue en pourcentage), « n » (entier),
    « oui/non »."""
    if x is None:
        return "n.d."
    if unite == "oui/non":
        return "oui" if x else "non"
    return {"R": _rr, "pct": _pc}.get(unite, str)(x)


def lignes_surface(surface: list, n: int) -> list:
    """Lignes de la surface montrées dans le rapport lisible : la production, les n meilleures et les n moins bonnes espérances
    (sans doublon), de la meilleure à la moins bonne. Les combinaisons sans trade ne sont pas classables."""
    classees = sorted((s for s in surface if s["esperance_r"] is not None), key=lambda s: (-s["esperance_r"], s["id"]))
    pires = classees[-n:] if n > 0 else []                    # classees[-0:] serait toute la liste
    choisies = {s["id"]: s for s in classees[:n] + pires + [s for s in classees if not s["ecarts"]]}
    return [s for s in classees if s["id"] in choisies]


def rendre_rapport(r: dict) -> str:
    """Rapport lisible (Markdown), tout en français, produit par le code : aucun commentaire à compléter."""
    c = poche().coeur()
    cond, h, v = r["conditions"], r["hors_echantillon"], r["verdict"]
    L = [f"# Rétro-test de la jambe systématique — {v['verdict']}", "", f"**Verdict : {LIBELLES_VERDICT[v['verdict']]}.**", "",
         SUITE[v["verdict"]], "",
         "> Un rétro-test sert à éliminer les mauvaises idées, pas à prouver qu'une stratégie marche. Une seule histoire de marché, un univers "
         "connu après coup, des fenêtres de quelques dizaines de trades : le signe d'une espérance n'est établi que si elle dépasse deux erreurs-types.",
         ""]
    if cond["synthetique"]:
        L += ["> **DONNÉES SYNTHÉTIQUES** — ce rapport éprouve le code, il ne dit rien d'un marché réel ni d'une stratégie.", ""]
    L += ["## Conditions", ""]
    L += [f"- Données : {cond['seances']} séances, du {c.fmt_date(cond['premiere_seance'])} au {c.fmt_date(cond['derniere_seance'])} ; indice de "
          f"référence « {cond['indice']} » ; source(s) déclarée(s) : {' ; '.join(cond['sources'])}.",
          f"- Lignes testées ({len(cond['lignes_retenues'])}) : {', '.join(cond['lignes_retenues'])}."]
    if cond["lignes_exclues"]:
        L.append("- Lignes exclues pour anomalie de données (aucune réparation) : "
                 + " ; ".join(f"{k} ({', '.join(x)})" for k, x in sorted(cond["lignes_exclues"].items())) + ".")
    if cond["resultats_ignores"]:
        L.append("- **Filtre des résultats NON exercé** : mode « résultats ignorés » (aucune publication dans l'horizon pour les actions sans calendrier).")
    if cond["actions_sans_calendrier"] and not cond["resultats_ignores"]:
        L.append("- Actions sans calendrier des résultats (non négociables, donc jamais testées) : " + ", ".join(cond["actions_sans_calendrier"]) + ".")
    L += [f"- Fenêtres : {cond['echauffement_seances']} séances d'échauffement, puis "
          + (f"{cond['apprentissage_seances']} séances d'apprentissage et " if cond["apprentissage_seances"] else "aucun réglage ; ")
          + f"{cond['fenetres']} fenêtre(s) de test de {cond['test_seances']} séances (hors échantillon, contiguës).",
          f"- Coûts par ordre : frais {_pc(cond['frais_pct_par_ordre'], 2)} + demi-spread {_pc(cond['spread_pct'] / 2, 3)} ; capital initial "
          f"{c.fmt_eur(cond['capital_initial_eur'])}."]
    if cond["grille"]:
        L.append(f"- Grille ({cond['combinaisons']} combinaisons, {len(cond['grille'])} paramètres) : "
                 + " ; ".join(f"{k} ∈ {{{', '.join(f'{x:g}' for x in vals)}}}" for k, vals in sorted(cond["grille"].items())) + ".")
    L += ["", "## Résultat hors échantillon (paramètres de production)", "", "| Mesure | Valeur |", "|---|---|",
          f"| Trades clos | {h['trades']} (dont {h['trades_soldes_en_fin_de_fenetre']} soldés en fin de fenêtre) |",
          f"| Espérance nette | {_rr(h['esperance_r'])} ± {_f(h['erreur_type_r'])} (t = {_f(h['t'])}) ; signe {_signe(h)} |",
          f"| Taux de réussite · gain moyen · perte moyenne | {_pc(h['taux_reussite'])} · {_rr(h['gain_moyen_r'])} · {_rr(_neg(h['perte_moyenne_r']))} |",
          f"| Payoff · profit factor | {_f(h['payoff'])} · {_f(h['profit_factor'])} |",
          f"| Rendement de la poche | {_pc(h['rendement'])} (drawdown maximal {_pc(h['drawdown_max'])}) |",
          f"| Indice de référence | {_pc(h['rendement_indice'])} ; à la même exposition (moyenne {_pc(h['exposition_moyenne'])}) : "
          f"{_pc(h['rendement_indice_expose'])} |",
          f"| Écart à l'indice à exposition égale | {_pc(h['ecart_expose'])} |",
          f"| Gels du disjoncteur · arrêt | {h['gels']} · {'DÉCLENCHÉ le ' + c.fmt_date(h['arret']['date']) if h['arret'] else 'non'} |", "",
          "### Sensibilité aux coûts (mêmes fenêtres)", "", "| Coûts | Trades | Espérance nette | Rendement |", "|---|---|---|---|"]
    for nom, lib in (("brut", "nuls"), ("x1", "des paramètres"), ("x2", f"×{SEUILS['cout_multiple']:g}")):
        a = r["couts"][nom]
        L.append(f"| {lib} | {a['trades']} | {_rr(a['esperance_r'])} | {_pc(a['rendement'])} |")
    L += ["", "### Fenêtres de test", "", "| Test | Trades | Espérance nette | Rendement | Indice |", "|---|---|---|---|---|"]
    for f in r["fenetres_de_test"]:
        a = f["production"]
        L.append(f"| {c.fmt_date(f['test']['debut'])} → {c.fmt_date(f['test']['fin'])} | {a['trades']} | {_rr(a['esperance_r'])} | "
                 f"{_pc(a['rendement'])} | {_pc(a['rendement_indice'])} |")
    if r["reglage"]:
        g = r["reglage"]
        L += ["", "## Réglage sur l'apprentissage (walk-forward)", "",
              f"Critère de sélection, écrit à l'avance : espérance nette moins une erreur-type, {SEUILS['trades_min_is']} trades au moins en "
              f"apprentissage ; à égalité, la combinaison la plus proche de la production. Combinaison changée dans {g['changements']} fenêtre(s) "
              f"sur {g['fenetres']}.", "", "| Test | Combinaison retenue | Apprentissage | Test (retenue) | Test (production) |", "|---|---|---|---|---|"]
        for f in r["fenetres_de_test"]:
            ap, t, b = f["apprentissage_choisi"], f["test_choisi"], f["production"]
            L.append(f"| {c.fmt_date(f['test']['debut'])} | {', '.join(f'{k}={x:g}' for k, x in sorted(f['valeurs_choisies'].items()))} "
                     f"({'production' if f['raison'] == 'PRODUCTION' else 'aucune éligible : production' if f['raison'] == 'AUCUNE_ELIGIBLE' else 'changée'}) "
                     f"| {_rr(ap['esperance_r'])} ({ap['trades']} trades) | {_rr(t['esperance_r'])} ({t['trades']}) | {_rr(b['esperance_r'])} ({b['trades']}) |")
        L += ["", f"Hors échantillon, le réglage donne {_rr(g['esperance_test_choisi'])} contre {_rr(g['esperance_test_production'])} pour les "
              f"paramètres de production ; l'espérance moyenne en apprentissage de la combinaison retenue était {_rr(g['esperance_apprentissage_moyenne'])} "
              f"(dégradation {_rr(g['degradation'])}). "
              + ("Le réglage apporte quelque chose sur ces données : un nouvel essai serait nécessaire pour l'adopter, il n'est pas adopté ici."
                 if g["apporte"] else "Le réglage n'apporte rien : les paramètres de production sont conservés."), "",
              "### Surface des paramètres (hors échantillon)", ""]
        es = sorted(s["esperance_r"] for s in r["surface"] if s["esperance_r"] is not None)
        if es:
            L += [f"{len(r['surface'])} combinaisons ; espérance nette positive pour {sum(1 for e in es if e > 0)} d'entre elles ; minimum {_rr(es[0])}, "
                  f"médiane {_rr(statistics.median(es))}, maximum {_rr(es[-1])}. Ce qui compte est la forme d'ensemble (un plateau, ou un pic isolé qui "
                  f"serait un hasard), pas le meilleur point. Production, {SURFACE_EXTREMES} meilleures et {SURFACE_EXTREMES} moins bonnes ; "
                  "toutes les combinaisons sont dans le rapport JSON.", "", "| Combinaison | Trades | Espérance nette | Rendement |", "|---|---|---|---|"]
            for s in lignes_surface(r["surface"], SURFACE_EXTREMES):
                L.append(f"| {', '.join(f'{k}={x:g}' for k, x in sorted(s['valeurs'].items()))}{' (production)' if not s['ecarts'] else ''} | "
                         f"{s['trades']} | {_rr(s['esperance_r'])} | {_pc(s['rendement'])} |")
        else:
            L.append("Aucune combinaison ne compte de trade hors échantillon.")
    L += ["", "## Critères du verdict (écrits avant les résultats)", "", "| Critère | Type | Mesure | Seuil | Réussi |", "|---|---|---|---|---|"]
    for k in v["criteres"]:
        L.append(f"| {k['libelle']} | {'éliminatoire' if k['type'] == 'ELIMINATOIRE' else 'robustesse'} | {_valeur(k['valeur'], k['unite'])} | "
                 f"{_valeur(k['seuil'], k['unite'])} | {_oui(k['ok'])} |")
    L += ["", "## Limites connues", ""] + [f"- {x}" for x in r["limites"]]
    e = r["empreintes"]
    L += ["", "## Traçabilité", "", *(f"- {k} : `{x}`" for k, x in sorted(e.items()) if x), "",
          "*Simulation sur données historiques. Analyse, pas conseil réglementé. Le code n'a passé aucun ordre.*"]
    return "\n".join(L) + "\n"


# ════════════════════════════════════════════════════════════════════════════
# 10. Autotest : propriétés que le rétro-test doit à ses lecteurs
# ════════════════════════════════════════════════════════════════════════════

def _avenir_modifie(brut: dict, graine: int, apres: int, n_seances: int) -> dict:
    """Copie des données dont toutes les barres postérieures à l'indice `apres` sont remplacées par celles d'un autre tirage, remises à
    l'échelle pour que la série reste continue : seul l'avenir change."""
    autre, _ = donnees_synthetiques(graine=graine, n_seances=n_seances)
    out = copy.deepcopy(brut)
    for cle, serie in out["series"].items():
        a, k = serie["barres"], autre["series"][cle]["barres"]
        f = a[apres][4] / k[apres][4]
        serie["barres"] = a[:apres + 1] + [[a[j][0]] + [round(y * f, 4) for y in k[j][1:5]] + [a[j][5]] for j in range(apres + 1, len(a))]
    return out


def selftest() -> dict:
    """Vecteurs de contrôle internes. Chaque contrôle est (nom, réussi)."""
    ok = []
    po = poche()
    brut, prives = donnees_synthetiques(graine=3, n_seances=900)
    p = po.charger_params(prives)
    ok.append(("jeu synthétique : paramètres acceptés par les garde-fous de production", po.valider_params(p) == []))
    bonne = {"signal.cassure": [40, 55], "sortie.tp1_r": [1.5, 2.0]}
    ok.append(("grille : deux paramètres de deux valeurs acceptés", controle_grille(bonne, p) == []))
    ok.append(("grille : cinq paramètres refusés", controle_grille({**bonne, "stop.atr_stop": [2.0, 2.5], "sortie.trail_atr": [3.0, 4.0],
                                                                     "signal.rs_court": [21, 30]}, p) != []))
    ok.append(("grille : valeur de production absente refusée", controle_grille({"signal.cassure": [40, 80]}, p) != []))
    ok.append(("grille : le risque par trade ne se règle pas sur l'historique", controle_grille({"risque.risque_trade_pct": [0.005, 0.01]}, p) != []))
    ok.append(("grille : plus de 81 combinaisons refusées", controle_grille({"signal.cassure": [20, 30, 40, 55, 80], "stop.atr_stop": [1.5, 2.0, 2.5, 3.0, 3.5],
                                                                          "sortie.tp1_r": [1.5, 2.0, 2.5, 3.0, 4.0]}, p) != []))
    fen = fenetres_walk_forward(2000, 420, 756, 252)
    ok.append(("fenêtres : tests contigus, apprentissage juste avant, 3 fenêtres sur 2000 séances",
               [f["oos"] for f in fen] == [(1176, 1427), (1428, 1679), (1680, 1931)] and all(f["is"][1] == f["oos"][0] - 1 for f in fen)))
    sans_trades = {"n_trades": 100, "esperance_r": 0.2, "esperance_r_x2": 0.1, "esperance_sans_meilleurs": 0.1, "part_fenetres_positives": 0.8,
                   "part_combos_positifs": 0.7, "ecart_expose": 0.05, "arret": False}
    ok.append(("verdict : tous les critères réussis → NON_REJETEE", evaluer_verdict(sans_trades)["verdict"] == "NON_REJETEE"))
    ok.append(("verdict : espérance négative avec assez de trades → REJETEE",
               evaluer_verdict({**sans_trades, "esperance_r": -0.05})["verdict"] == "REJETEE"))
    ok.append(("verdict : espérance négative sans assez de trades → NON_CONCLUANT",
               evaluer_verdict({**sans_trades, "esperance_r": -0.5, "n_trades": 39})["verdict"] == "NON_CONCLUANT"))
    ok.append(("verdict : plateau non évalué → NON_CONCLUANT", evaluer_verdict({**sans_trades, "part_combos_positifs": None})["verdict"] == "NON_CONCLUANT"))
    donnees = preparer_donnees(brut, p)
    i0, i1 = premiere_seance(p), 700
    sim1 = simuler(donnees, p, Chronologies(donnees).pour(p), i0, i1)
    sim2 = simuler(donnees, p, Chronologies(donnees).pour(p), i0, i1)
    ok.append(("déterminisme : deux exécutions identiques", json.dumps(sim1, sort_keys=True, default=str) == json.dumps(sim2, sort_keys=True, default=str)))
    ok.append(("le jeu synthétique produit des propositions (le contrôle suivant n'est pas vide)", sim1["propositions"]["deposees"] > 0))
    futur = preparer_donnees(_avenir_modifie(brut, 4, i1, 900), p)
    sim3 = simuler(futur, p, Chronologies(futur).pour(p), i0, i1)
    ok.append(("aucun regard vers l'avenir : changer toutes les barres après la séance finale ne change rien",
               all(sim1[k] == sim3[k] for k in ("trades", "courbe", "expo", "indice", "propositions", "gels", "arret"))))
    return {"ok": all(x for _, x in ok), "controles": [{"nom": n, "ok": bool(x)} for n, x in ok], "version": VERSION}


# ════════════════════════════════════════════════════════════════════════════
# 11. Ligne de commande
# ════════════════════════════════════════════════════════════════════════════

def _lire(chemin):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError) as e:      # fichier absent, JSON mal formé ou trop imbriqué, octets non UTF-8
        raise ErreurRetrotest(5, f"{chemin} illisible : {e}")


def _ecrire(dossier: str, nom: str, texte: str) -> None:
    chemin = os.path.join(dossier, nom)
    try:
        os.makedirs(dossier, exist_ok=True)
        with open(chemin, "w", encoding="utf-8") as f:
            f.write(texte)
    except OSError as e:
        raise ErreurRetrotest(5, f"{chemin} impossible à écrire : {e}")


def _arguments(argv):
    ap = argparse.ArgumentParser(prog="poche_retrotest")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("selftest")
    v = sp.add_parser("version")
    v.add_argument("--coeur", help="chemin de moteur_v3.py (par défaut : à côté de poche_offensive.py)")
    v.add_argument("--poche", help="chemin de poche_offensive.py (par défaut : à côté de ce fichier)")
    for nom in ("retrotest", "walk-forward"):
        b = sp.add_parser(nom)
        b.add_argument("--params", required=True, help="le bloc privé de paramètres de production (le même fichier que poche_offensive.py)")
        b.add_argument("--empreinte-params", required=True)
        b.add_argument("--empreinte-coeur", required=True, help="SHA-256 attendu de moteur_v3.py")
        b.add_argument("--coeur", help="chemin de moteur_v3.py (par défaut : à côté de poche_offensive.py)")
        b.add_argument("--poche", help="chemin de poche_offensive.py (par défaut : à côté de ce fichier)")
        b.add_argument("--empreinte-poche", help="SHA-256 attendu de poche_offensive.py")
        b.add_argument("--donnees", required=True)
        b.add_argument("--sortie", required=True)
        b.add_argument("--oos-seances", type=int, default=OOS_SEANCES_DEFAUT)
        b.add_argument("--resultats-ignores", action="store_true",
                       help="actions sans calendrier : aucune publication dans l'horizon (le filtre des résultats n'est alors pas exercé)")
        if nom == "walk-forward":
            b.add_argument("--is-seances", type=int, default=IS_SEANCES_DEFAUT)
            b.add_argument("--grille", help="fichier de grille ; par défaut GRILLE_DEFAUT")
    return ap.parse_args(argv)


def _preparer(x):
    """Poche et cœur vérifiés, paramètres contrôlés. Renvoie (p, prives)."""
    po, _ = charger_poche(x.poche, x.empreinte_poche)
    try:
        po.charger_coeur(x.coeur, x.empreinte_coeur)
    except po.ErreurCoeur as e:
        raise ErreurRetrotest(3, str(e))
    prives = _lire(x.params)
    ctrl = po.coeur().controle_params(prives, x.empreinte_params)
    if not ctrl["conforme"]:
        raise ErreurRetrotest(2, "paramètres refusés : " + ctrl["motif"], empreinte=ctrl["empreinte"])
    p = po.charger_params(prives)
    erreurs = po.valider_params(p)
    if erreurs:
        raise ErreurRetrotest(2, "paramètres invalides : " + " ; ".join(erreurs), erreurs=erreurs)
    if p["signal"]["vix_max"] is not None:
        raise ErreurRetrotest(2, "signal.vix_max : le rétro-test ne dispose pas de l'historique du VIX ; désactiver le filtre (null) pour le tester")
    return p, prives


def _commande(x) -> int:
    def progression(msg):
        print(f"[retrotest] {msg}", file=sys.stderr, flush=True)

    p, prives = _preparer(x)
    po = poche()
    brut = _lire(x.donnees)
    parametres = None
    if x.cmd == "walk-forward":
        if x.grille:
            try:
                parametres = lire_grille(_lire(x.grille))
            except ValueError as e:
                raise ErreurRetrotest(2, str(e))
        else:
            parametres = copy.deepcopy(GRILLE_DEFAUT)
        erreurs = controle_grille(parametres, p)
        if erreurs:
            raise ErreurRetrotest(2, "grille refusée : " + " ; ".join(erreurs), erreurs=erreurs)
    donnees = preparer_donnees(brut, p, x.resultats_ignores)
    wf = walk_forward(donnees, p, parametres, getattr(x, "is_seances", 0), x.oos_seances, progression)
    c = po.coeur()
    contexte = {"calcule_le": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "grille": parametres,
                "empreintes": {"retrotest": empreinte_de_ce_fichier(), "poche_offensive": empreinte_poche(),
                               "coeur": empreinte_fichier(c.__file__), "params": c.empreinte(prives),
                               "donnees": donnees["empreinte"], "grille": c.empreinte(parametres) if parametres else None}}
    rapport = construire_rapport(donnees, p, wf, contexte)
    texte_json, texte_md = json.dumps(rapport, ensure_ascii=False, indent=1, sort_keys=True) + "\n", rendre_rapport(rapport)
    _ecrire(x.sortie, "rapport_retrotest.json", texte_json)
    _ecrire(x.sortie, "rapport_retrotest.md", texte_md)
    v = rapport["verdict"]
    print(json.dumps({"verdict": v["verdict"], "raisons": v["raisons"], "trades_hors_echantillon": rapport["hors_echantillon"]["trades"],
                      "esperance_r": rapport["hors_echantillon"]["esperance_r"], "sortie": x.sortie, "version": VERSION},
                     ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    x = _arguments(argv)
    try:
        if x.cmd == "selftest":
            r = selftest()
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0 if r["ok"] else 1
        if x.cmd == "version":
            po, h = charger_poche(x.poche)
            try:
                po.charger_coeur(x.coeur)
                h_coeur = empreinte_fichier(po.coeur().__file__)
            except po.ErreurCoeur:
                h_coeur = None
            print(json.dumps({"version": VERSION, "poche_offensive": h, "coeur": h_coeur, "retrotest": empreinte_de_ce_fichier()}))
            return 0
        return _commande(x)
    except ErreurRetrotest as e:
        print(json.dumps({"erreur": e.message, **e.details}, ensure_ascii=False))
        return e.code


if __name__ == "__main__":
    raise SystemExit(main())
