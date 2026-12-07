#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
poche_offensive.py — brique de calcul déterministe de la « poche offensive » (Phase 1).

Satellite long seul, sans levier, décisions sur clôtures quotidiennes. Ce fichier ne passe aucun ordre.

Principes (hérités de moteur_v3.py)
- Bibliothèque standard Python (3.10+) uniquement ; aucun accès réseau.
- Aucune donnée personnelle dans ce fichier : capital, univers et seuils viennent de params.json (privé).
- Tout chiffre (indicateur, verdict, taille, stop) sort de ce fichier. L'agent apporte des faits sourcés,
  une thèse et une contre-thèse ; il ne calcule rien.
- Les contraintes dures sont du code (garde-fous de params, valider_proposition), jamais du texte de prompt.
- moteur_v3.py est chargé par son chemin, après vérification de son empreinte SHA-256 : `python3 -I`
  n'ajoute pas le dossier du script à sys.path, un `import moteur_v3` y échouerait. Calendriers, empreintes
  et recoupement des clôtures sont réutilisés, pas copiés.

Périmètre de la Phase 1
- Instruments en EUR, calendrier Euronext (XPAR) seulement : pas de change, pas d'autre place.
- Pas de renfort sur une position ouverte, pas de vente à découvert, pas de dérivés.
- L'orchestration quotidienne (état, journal, rapports) est la Phase 2 ; ici : fonctions pures, validateur,
  schéma d'état scellé, commandes scan et valider-proposition.

Commandes
  selftest              vecteurs de contrôle internes
  version               version et empreintes (ce fichier, cœur)
  empreinte-params      contrôle de l'empreinte du bloc de paramètres
  etat-initial          état scellé d'une poche vide
  verifier-etat         contrôle d'intégrité d'un état
  scan                  verdict de l'univers (cascade déterministe), sans appel à l'agent
  valider-proposition   validation d'une proposition de trade : rejets codés, ou taille et plan de sortie

Codes de sortie : 0 succès ; 1 refus métier (proposition rejetée, état invalide, selftest en échec) ;
2 paramètres refusés (empreinte ou garde-fous) ; 3 empreinte du cœur refusée ; 4 état refusé ;
5 entrée illisible (JSON, fichier absent, horodatage manquant).

Bibliothèque (utilisée par l'orchestration de la Phase 2) : séries et indicateurs, verdict_setup, taille_position,
plan_sortie, evaluer_barre, état scellé (etat_vide, verifier_etat, sceller), cycle de vie d'une position
(enregistrer_proposition, ouvrir_position, appliquer_barre), freins (maj_garde_fous, lever_gel, lever_suspension,
lever_arret, enregistrer_violation), kpi. Toute fonction qui modifie l'état le fait en place : appeler sceller()
avant de l'écrire.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import os
import sys
import types

sys.dont_write_bytecode = True

VERSION = "0.1.0-phase1"
SCHEMA_PARAMS = "params-poche-offensive"
SCHEMA_ETAT = "etat-poche-offensive"
VERSION_SCHEMA_ETAT = "0.1.0"
JOURNAL_MAX = 60
UNIVERS_MAX = 30
MARCHES_SUPPORTES = ("XPAR",)
SECTIONS = ("risque", "disjoncteurs", "signal", "stop", "sortie", "frais")
CLES_INSTRUMENT = {"marche", "devise", "type", "theme", "enveloppe", "indice", "sauts_valides", "exigences_cloture"}
CLES_EXIGENCES = {"sources_min", "primaire_requise", "tolerance"}
TYPES_INSTRUMENT = ("action", "etf")
ENVELOPPES = ("PEA", "CTO")
JAMBES = ("systematique", "discretionnaire")
NIVEAUX = ("NORMAL", "RISQUE_DIVISE", "GEL")
UN_JOUR = dt.timedelta(days=1)

# Paramètres génériques. Le bloc privé (params.json) les surcharge ; valider_params() refuse les valeurs
# au-delà des garde-fous codés ici. Les seuils de drawdown sont des grandeurs positives (0,08 = −8 %).
DEFAUTS_POCHE = {
    "schema": SCHEMA_PARAMS,
    "mode": "papier",                       # "papier" | "reel"
    "capital_initial_eur": None,            # obligatoire
    "indice_reference": None,               # clé de la série de l'indice (régime, force relative)
    "univers": {},                          # {clé: {marche, devise, type, theme, enveloppe, indice?, sauts_valides?, exigences_cloture?}}
    "risque": {
        "risque_trade_pct": 0.01,           # part du capital de la poche risquée par trade (jambe systématique)
        "facteur_discretionnaire": 0.5,     # demi-taille pour la jambe discrétionnaire
        "plafond_notionnel_pct": 0.20,      # poids maximal d'une ligne dans la poche
        "max_lignes": 8,
        "max_par_theme": 2,
        "max_entrees_semaine": 2,
        "max_discretionnaires": 2,
        "budget_risque_ouvert_pct": 0.08,   # somme des risques ouverts, en % de la poche
        "part_discretionnaire": 0.25,       # part du budget de risque laissée à la jambe discrétionnaire
        "cooldown_seances": 10,             # délai avant de rouvrir une clé après une sortie
        "conviction_min": 0.7,              # jambe discrétionnaire
        "validite_proposition_seances": 2,
    },
    "disjoncteurs": {
        "dd_demi_risque": 0.08,             # poche à −8 % de son plus haut : risque par trade ÷ 2
        "dd_gel": 0.15,                     # à −15 % : plus aucune entrée, revue obligatoire
        "dd_reprise": 0.04,                 # retour sous −4 % pour sortir du risque divisé (hystérésis)
        "plancher_r_discretionnaire": -5.0, # R cumulé de la jambe discrétionnaire qui la suspend
        "arret_min_trades": 40,             # arrêt si espérance nette < 0 après ce nombre de trades clos
        "arret_violations_mois": 2,
    },
    "signal": {
        "mm_courte": 20, "mm_moyenne": 50, "mm_longue": 200, "mm_hebdo": 40, "atr": 14,
        "cassure": 55, "rs_court": 21, "rs_long": 63,
        "etirement_max_atr": 3.5,           # (clôture − MM20) / ATR au plus
        "vix_max": None,                    # None : filtre désactivé
        "historique_min": 252, "saut_suspect": 0.35,
        "horizon_defaut_seances": 30,
        "gap_max_r": 2.0,                   # un gap de résultats historique ne doit pas coûter plus de 2 R
    },
    "stop": {
        "atr_stop": 2.5, "atr_min": 1.5, "swing": 10, "tampon_atr": 0.1,
        "distance_max_pct": 0.20, "ecart_entree_max_atr": 1.0,
        "remplissage_max_r": 0.25,          # achat annulé si l'ouverture dépasse l'entrée de plus de 0,25 R
    },
    "sortie": {
        "tp1_r": 2.0, "part_tp1": 0.5, "trail_atr": 3.0,
        "time_stop_seances": 30, "time_stop_r_min": 1.0,
    },
    "frais": {"pct_par_ordre": 0.001, "spread_pct": 0.001},
}


# ════════════════════════════════════════════════════════════════════════════
# 0. Cœur : chargement par chemin, vérifié par empreinte
# ════════════════════════════════════════════════════════════════════════════

class ErreurCoeur(RuntimeError):
    pass


_COEUR = None
_COEUR_EMPREINTE = None


def sha256_octets(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def charger_coeur(chemin=None, empreinte_attendue=None):
    """Charge moteur_v3.py depuis `chemin` (par défaut : à côté de ce fichier).

    Les octets lus sont ceux qui sont vérifiés puis exécutés (pas de relecture entre les deux).
    Sans `empreinte_attendue`, le cœur est chargé sans contrôle : réservé aux tests."""
    global _COEUR, _COEUR_EMPREINTE
    chemin = chemin or os.path.join(os.path.dirname(os.path.abspath(__file__)), "moteur_v3.py")
    try:
        with open(chemin, "rb") as f:
            source = f.read()
    except OSError as e:
        raise ErreurCoeur(f"cœur illisible : {chemin} ({e})")
    h = sha256_octets(source)
    if empreinte_attendue is not None and h != str(empreinte_attendue).strip().lower():
        raise ErreurCoeur(f"empreinte du cœur différente de celle annoncée : {h}")
    mod = types.ModuleType("moteur_v3_coeur")
    mod.__file__ = chemin
    avant = sys.modules.get("moteur_v3_coeur")
    sys.modules["moteur_v3_coeur"] = mod
    try:
        exec(compile(source, chemin, "exec", dont_inherit=True), mod.__dict__)
    except Exception as e:
        if avant is None:
            sys.modules.pop("moteur_v3_coeur", None)
        else:
            sys.modules["moteur_v3_coeur"] = avant
        raise ErreurCoeur(f"cœur inexécutable : {e}") from e
    _COEUR, _COEUR_EMPREINTE = mod, h
    return mod, h


def coeur():
    if _COEUR is None:
        charger_coeur()
    return _COEUR


# ════════════════════════════════════════════════════════════════════════════
# 1. Utilitaires
# ════════════════════════════════════════════════════════════════════════════

def _date(x) -> dt.date:
    if isinstance(x, dt.datetime):
        return x.date()
    if isinstance(x, dt.date):
        return x
    return dt.date.fromisoformat(str(x)[:10])


def _iso(d):
    return d.isoformat() if isinstance(d, dt.date) else d


def _flottant(x):
    if isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _arrondi(x, n=6):
    return None if x is None else round(float(x), n)


def compter_seances(apres: dt.date, jusqua: dt.date, marche: str = "XPAR") -> int:
    """Nombre de séances dans ]apres, jusqua]."""
    c, n, d = coeur(), 0, apres
    while d < jusqua:
        d += UN_JOUR
        if c.est_seance(d, marche):
            n += 1
    return n


def cout_ordre_pct(p: dict) -> float:
    """Coût d'un ordre, en part du montant : frais + demi-spread."""
    return p["frais"]["pct_par_ordre"] + p["frais"]["spread_pct"] / 2


# ════════════════════════════════════════════════════════════════════════════
# 2. Paramètres et garde-fous codés
# ════════════════════════════════════════════════════════════════════════════

def charger_params(prives: dict) -> dict:
    """Fusionne les valeurs par défaut et le bloc privé (un niveau de profondeur)."""
    p = copy.deepcopy(DEFAUTS_POCHE)
    for k, v in (prives or {}).items():
        if isinstance(v, dict) and isinstance(p.get(k), dict) and k != "univers":
            p[k] = {**p[k], **v}
        else:
            p[k] = v
    return p


def valider_params(p: dict) -> list:
    """Liste d'erreurs (vide si les paramètres sont acceptables). Les bornes sont des garde-fous :
    un bloc privé ne peut pas, par exemple, risquer plus de 2 % de la poche par trade."""
    if not isinstance(p, dict):
        return ["paramètres : objet attendu"]
    p = dict(p)
    err = []
    for k in SECTIONS:
        if not isinstance(p.get(k), dict):
            err.append(f"{k} : objet attendu")
            p[k] = {}
    # Une faute de frappe dans le bloc privé ne doit pas retomber en silence sur la valeur par défaut.
    for k, v in sorted(p.items()):
        if k not in DEFAUTS_POCHE and k != "empreinte":
            err.append(f"{k} : clé inconnue")
        elif isinstance(v, dict) and isinstance(DEFAUTS_POCHE.get(k), dict) and k != "univers":
            err.extend(f"{k}.{kk} : clé inconnue" for kk in sorted(set(v) - set(DEFAUTS_POCHE[k])))

    def num(chemin, v, lo, hi, entier=False, lo_exclu=False):
        bon = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        if bon and entier and int(v) != v:
            bon = False
        if bon and (v < lo or v > hi or (lo_exclu and v == lo)):
            bon = False
        if not bon:
            err.append(f"{chemin} : nombre {'entier ' if entier else ''}entre {lo} et {hi} attendu (reçu {v!r})")

    if p.get("schema") != SCHEMA_PARAMS:
        err.append(f"schema : {SCHEMA_PARAMS!r} attendu")
    if p.get("mode") not in ("papier", "reel"):
        err.append("mode : « papier » ou « reel »")
    num("capital_initial_eur", p.get("capital_initial_eur"), 0, 1e9, lo_exclu=True)
    univers = p.get("univers")
    if not isinstance(univers, dict) or not univers:
        err.append("univers : au moins une valeur")
        univers = {}
    if len(univers) > UNIVERS_MAX:
        err.append(f"univers : {UNIVERS_MAX} valeurs au plus ({len(univers)})")
    for cle, u in sorted(univers.items()):
        if not isinstance(u, dict):
            err.append(f"univers.{cle} : objet attendu")
            continue
        if u.get("marche") not in MARCHES_SUPPORTES:
            err.append(f"univers.{cle}.marche : {', '.join(MARCHES_SUPPORTES)} seulement en Phase 1")
        if u.get("devise") != "EUR":
            err.append(f"univers.{cle}.devise : EUR seulement en Phase 1 (change non géré)")
        if u.get("type") not in TYPES_INSTRUMENT:
            err.append(f"univers.{cle}.type : {' ou '.join(TYPES_INSTRUMENT)}")
        if not isinstance(u.get("theme"), str) or not u.get("theme", "").strip():
            err.append(f"univers.{cle}.theme : texte non vide")
        if u.get("enveloppe") not in ENVELOPPES:
            err.append(f"univers.{cle}.enveloppe : {' ou '.join(ENVELOPPES)}")
        if not (u.get("indice") or p.get("indice_reference")):
            err.append(f"univers.{cle} : indice ou indice_reference requis")
        err.extend(f"univers.{cle}.{kk} : clé inconnue" for kk in sorted(set(u) - CLES_INSTRUMENT))
        sv = u.get("sauts_valides")
        if sv is not None:
            try:
                if not isinstance(sv, list):
                    raise ValueError
                [dt.date.fromisoformat(x) for x in sv]
            except (TypeError, ValueError):
                err.append(f"univers.{cle}.sauts_valides : liste de dates AAAA-MM-JJ attendue")
        ex = u.get("exigences_cloture")
        if ex is not None:
            if not isinstance(ex, dict):
                err.append(f"univers.{cle}.exigences_cloture : objet attendu")
            else:
                err.extend(f"univers.{cle}.exigences_cloture.{kk} : clé inconnue" for kk in sorted(set(ex) - CLES_EXIGENCES))
                # le recoupement de la clôture est une contrainte dure : il peut être durci, jamais abaissé
                if "sources_min" in ex:
                    num(f"univers.{cle}.exigences_cloture.sources_min", ex["sources_min"], 2, 5, entier=True)
                if "tolerance" in ex:
                    num(f"univers.{cle}.exigences_cloture.tolerance", ex["tolerance"], 0, 0.01, lo_exclu=True)
                if "primaire_requise" in ex and not isinstance(ex["primaire_requise"], bool):
                    err.append(f"univers.{cle}.exigences_cloture.primaire_requise : booléen attendu")
    r = p.get("risque", {})
    num("risque.risque_trade_pct", r.get("risque_trade_pct"), 0, 0.02, lo_exclu=True)
    num("risque.facteur_discretionnaire", r.get("facteur_discretionnaire"), 0, 1, lo_exclu=True)
    num("risque.plafond_notionnel_pct", r.get("plafond_notionnel_pct"), 0, 0.35, lo_exclu=True)
    num("risque.max_lignes", r.get("max_lignes"), 1, 12, entier=True)
    num("risque.max_par_theme", r.get("max_par_theme"), 1, 12, entier=True)
    num("risque.max_entrees_semaine", r.get("max_entrees_semaine"), 1, 5, entier=True)
    num("risque.max_discretionnaires", r.get("max_discretionnaires"), 0, 4, entier=True)
    num("risque.budget_risque_ouvert_pct", r.get("budget_risque_ouvert_pct"), 0, 0.15, lo_exclu=True)
    num("risque.part_discretionnaire", r.get("part_discretionnaire"), 0, 0.5)
    num("risque.cooldown_seances", r.get("cooldown_seances"), 0, 60, entier=True)
    num("risque.conviction_min", r.get("conviction_min"), 0.5, 1)
    num("risque.validite_proposition_seances", r.get("validite_proposition_seances"), 1, 5, entier=True)
    d = p.get("disjoncteurs", {})
    num("disjoncteurs.dd_gel", d.get("dd_gel"), 0, 0.25, lo_exclu=True)
    num("disjoncteurs.dd_demi_risque", d.get("dd_demi_risque"), 0, 0.25, lo_exclu=True)
    num("disjoncteurs.dd_reprise", d.get("dd_reprise"), 0, 0.25, lo_exclu=True)
    if all(isinstance(d.get(k), (int, float)) for k in ("dd_gel", "dd_demi_risque", "dd_reprise")):
        if not d["dd_reprise"] < d["dd_demi_risque"] < d["dd_gel"]:
            err.append("disjoncteurs : dd_reprise < dd_demi_risque < dd_gel requis")
    num("disjoncteurs.plancher_r_discretionnaire", d.get("plancher_r_discretionnaire"), -50, -1)
    num("disjoncteurs.arret_min_trades", d.get("arret_min_trades"), 20, 1000, entier=True)
    num("disjoncteurs.arret_violations_mois", d.get("arret_violations_mois"), 1, 10, entier=True)
    s = p.get("signal", {})
    for k in ("mm_courte", "mm_moyenne", "mm_longue", "mm_hebdo", "atr", "cassure", "rs_court", "rs_long"):
        num(f"signal.{k}", s.get(k), 2, 400, entier=True)
    if all(isinstance(s.get(k), int) for k in ("mm_courte", "mm_moyenne", "mm_longue")):
        if not s["mm_courte"] < s["mm_moyenne"] < s["mm_longue"]:
            err.append("signal : mm_courte < mm_moyenne < mm_longue requis")
    if isinstance(s.get("mm_hebdo"), int) and isinstance(s.get("mm_longue"), int):
        besoin = max(s["mm_longue"] + 10, (s["mm_hebdo"] + 5) * 5)
        num("signal.historique_min", s.get("historique_min"), besoin, 2000, entier=True)
    num("signal.etirement_max_atr", s.get("etirement_max_atr"), 0, 10, lo_exclu=True)
    if s.get("vix_max") is not None:
        num("signal.vix_max", s.get("vix_max"), 10, 80)
    num("signal.saut_suspect", s.get("saut_suspect"), 0.1, 1)
    num("signal.horizon_defaut_seances", s.get("horizon_defaut_seances"), 2, 120, entier=True)
    num("signal.gap_max_r", s.get("gap_max_r"), 0.5, 5)
    t = p.get("stop", {})
    num("stop.atr_stop", t.get("atr_stop"), 1, 6)
    num("stop.atr_min", t.get("atr_min"), 0.5, 6)
    if isinstance(t.get("atr_min"), (int, float)) and isinstance(t.get("atr_stop"), (int, float)) and t["atr_min"] > t["atr_stop"]:
        err.append("stop : atr_min ≤ atr_stop requis")
    num("stop.swing", t.get("swing"), 3, 60, entier=True)
    num("stop.tampon_atr", t.get("tampon_atr"), 0, 2)
    num("stop.distance_max_pct", t.get("distance_max_pct"), 0, 0.35, lo_exclu=True)
    num("stop.ecart_entree_max_atr", t.get("ecart_entree_max_atr"), 0, 3, lo_exclu=True)
    num("stop.remplissage_max_r", t.get("remplissage_max_r"), 0, 0.5)
    o = p.get("sortie", {})
    num("sortie.tp1_r", o.get("tp1_r"), 1, 5)
    num("sortie.part_tp1", o.get("part_tp1"), 0.1, 0.9)
    num("sortie.trail_atr", o.get("trail_atr"), 1, 6)
    num("sortie.time_stop_seances", o.get("time_stop_seances"), 5, 120, entier=True)
    num("sortie.time_stop_r_min", o.get("time_stop_r_min"), 0, 3)
    f = p.get("frais", {})
    num("frais.pct_par_ordre", f.get("pct_par_ordre"), 0, 0.01)
    num("frais.spread_pct", f.get("spread_pct"), 0, 0.02)
    return err


# ════════════════════════════════════════════════════════════════════════════
# 3. Séries de prix et indicateurs
# ════════════════════════════════════════════════════════════════════════════
# Format d'une série fournie par la collecte (script ou agent), ajustée des splits :
#   {"marche": "XPAR", "ajuste_splits": true, "source": "...",
#    "barres": [["2026-01-02", ouverture, haut, bas, clôture, volume], ...]}   (volume facultatif)

def normaliser_serie(brut, cle="", saut_suspect=0.35, sauts_valides=(), fenetre=252) -> dict:
    """Valide et convertit une série.

    Une série illisible (prix absent, dates non croissantes) est toujours bloquante. Une anomalie de contenu
    (barre incohérente, hors séance, saut suspect) bloque si elle touche les `fenetre` dernières barres ;
    plus ancienne, elle est signalée sans bloquer : elle n'influence plus les indicateurs."""
    S = {"cle": cle, "d": [], "o": [], "h": [], "b": [], "c": [], "v": [],
         "marche": brut.get("marche") if isinstance(brut, dict) else None,
         "ajuste_splits": bool(brut.get("ajuste_splits")) if isinstance(brut, dict) else False,
         "source": brut.get("source") if isinstance(brut, dict) else None,
         "anomalies": []}

    def anom(code, detail, bloquant=True):
        S["anomalies"].append({"code": code, "bloquant": bloquant, "detail": detail})

    rows = brut.get("barres") if isinstance(brut, dict) else None
    if not isinstance(rows, list) or not rows:
        anom("SERIE_ILLISIBLE", "aucune barre")
        return S
    valides = {str(x)[:10] for x in (sauts_valides or ())}
    controle_seance = S["marche"] in MARCHES_SUPPORTES
    prec_d, prec_c, contenu = None, None, []
    for i, r in enumerate(rows):
        try:
            d = _date(r[0])
            o, h, b, c = (_flottant(r[k]) for k in (1, 2, 3, 4))
            v = _flottant(r[5]) if len(r) > 5 else None
        except (TypeError, ValueError, IndexError, KeyError):
            anom("SERIE_ILLISIBLE", f"barre {i} illisible")
            return S
        if None in (o, h, b, c) or min(o, h, b, c) <= 0:
            anom("SERIE_ILLISIBLE", f"barre {i} : prix absent ou non positif")
            return S
        if prec_d is not None and d <= prec_d:
            anom("SERIE_ILLISIBLE", f"barre {i} : dates non croissantes")
            return S
        if d.weekday() >= 5:
            contenu.append((i, "BARRE_WEEKEND", d.isoformat()))
        elif controle_seance and not coeur().est_seance(d, S["marche"]):
            contenu.append((i, "BARRE_HORS_SEANCE", f"{d.isoformat()} : marché fermé"))
        eps = 1e-9 * max(h, 1.0)
        if h < max(o, c, b) - eps or b > min(o, c, h) + eps:
            contenu.append((i, "BARRE_INCOHERENTE", f"{d.isoformat()} : ouverture, haut, bas et clôture incohérents"))
        if prec_c is not None and abs(c / prec_c - 1) > saut_suspect and d.isoformat() not in valides:
            contenu.append((i, "SAUT_SUSPECT", f"{d.isoformat()} : {c / prec_c - 1:+.1%} (split non ajusté ?)"))
        S["d"].append(d); S["o"].append(o); S["h"].append(h); S["b"].append(b); S["c"].append(c); S["v"].append(v)
        prec_d, prec_c = d, c
    n = len(S["c"])
    for i, code, detail in contenu:
        anom(code, detail, bloquant=i >= n - fenetre)
    return S


def hebdomadaires(S: dict) -> dict:
    """Barres hebdomadaires (semaines ISO) ; la dernière peut être en cours."""
    out = {"d": [], "c": [], "h": [], "b": []}
    prec = None
    for d, h, b, c in zip(S["d"], S["h"], S["b"], S["c"]):
        iso = d.isocalendar()
        k = (iso[0], iso[1])
        if k != prec:
            out["d"].append(d); out["c"].append(c); out["h"].append(h); out["b"].append(b)
            prec = k
        else:
            out["d"][-1], out["c"][-1] = d, c
            out["h"][-1] = max(out["h"][-1], h)
            out["b"][-1] = min(out["b"][-1], b)
    return out


def sma(valeurs, n, fin=None):
    """Moyenne simple des n valeurs se terminant à l'indice `fin` inclus (dernier par défaut)."""
    j = len(valeurs) if fin is None else fin + 1
    if n <= 0 or j < n or j > len(valeurs):
        return None
    return math.fsum(valeurs[j - n:j]) / n


def atr(S: dict, n: int = 14):
    """ATR de Wilder : amorce par la moyenne des n premiers vrais intervalles, puis lissage."""
    h, b, c = S["h"], S["b"], S["c"]
    if len(c) < n + 1:
        return None
    tr = [max(h[i] - b[i], abs(h[i] - c[i - 1]), abs(b[i] - c[i - 1])) for i in range(1, len(c))]
    a = math.fsum(tr[:n]) / n
    for t in tr[n:]:
        a = (a * (n - 1) + t) / n
    return a


def plus_haut(valeurs, n, exclure_dernier=False):
    v = valeurs[:-1] if exclure_dernier else valeurs
    return max(v[-n:]) if len(v) >= n else None


def force_relative(S: dict, I: dict, n: int):
    """Écart de rendement titre − indice sur n séances communes. None si les séries ne se terminent pas
    à la même date ou si l'historique commun est trop court."""
    if not S["d"] or not I["d"] or S["d"][-1] != I["d"][-1]:
        return None
    ci = dict(zip(I["d"], I["c"]))
    communs = [(c, ci[d]) for d, c in zip(S["d"], S["c"]) if d in ci]
    if len(communs) < n + 1:
        return None
    (c0, i0), (c1, i1) = communs[-n - 1], communs[-1]
    return (c1 / c0 - 1) - (i1 / i0 - 1)


# ════════════════════════════════════════════════════════════════════════════
# 4. Verdict : cascade déterministe (régime → tendances → force relative → extension → résultats → déclencheur)
# ════════════════════════════════════════════════════════════════════════════
# NO_TRADE est l'état par défaut : tout désaccord ou toute donnée manquante l'impose.
# EN_VEILLE : les filtres passent, aucun déclencheur aujourd'hui. LONG_OK : filtres et déclencheur.

def _etape_resultats(faits: dict, seance: dt.date, marche: str, distance_stop, sg: dict, horizon=None):
    """Résultats dans l'horizon : date obligatoire pour une action ; si elle tombe dans l'horizon, l'historique
    des mouvements du jour de publication (fractions : 0,08 = 8 %) doit tenir dans gap_max_r fois la distance
    au stop (fraction du prix). Renvoie (ok, détail, motifs)."""
    horizon = horizon or sg["horizon_defaut_seances"]
    brut = faits.get("prochains_resultats")
    try:
        d = _date(brut) if brut else None
    except ValueError:
        d = None
    if d is None or d < seance:
        return False, {"date": None}, ["RESULTATS_INCONNUS"]
    n = compter_seances(seance, d, marche)
    detail = {"date": d.isoformat(), "seances": n}
    if n > horizon:
        return True, detail, []
    mv = [_flottant(x) for x in (faits.get("mouvements_resultats_pct") or [])]
    mv = [abs(x) for x in mv if x is not None]
    if not mv:
        return False, detail, ["RESULTATS_DANS_L_HORIZON_SANS_HISTORIQUE"]
    if max(mv) > 1.0:
        return False, detail, ["RESULTATS_UNITE_SUSPECTE"]
    gap_r = max(mv) / distance_stop if distance_stop and distance_stop > 0 else float("inf")
    detail["gap_r"] = _arrondi(gap_r, 3) if math.isfinite(gap_r) else None
    if gap_r > sg["gap_max_r"]:
        return False, detail, ["GAP_RESULTATS_TROP_RISQUE"]
    return True, detail, []


def verdict_setup(cle, u, S, I, ctx, p) -> dict:
    """Verdict d'un titre. `ctx` : seances (marché → date), vix, faits. Ne dépend d'aucun état."""
    sg, sp = p["signal"], p["stop"]
    marche = u.get("marche")
    seance = ctx["seances"].get(marche)
    motifs, etapes, mes = [], {}, {}

    def ajouter(code):
        if code not in motifs:
            motifs.append(code)

    def resultat(verdict, stop=None, ref=None):
        return {"cle": cle, "verdict": verdict, "motifs": list(motifs), "etapes": etapes,
                "mesures": mes, "stop_suggere": _arrondi(stop), "entree_ref": _arrondi(ref)}

    # 1. Données
    ok = True
    for a in S["anomalies"]:
        if a["bloquant"]:
            ajouter(a["code"]); ok = False
    if S.get("marche") != marche:
        ajouter("MARCHE_DIFFERENT"); ok = False
    if not S.get("ajuste_splits"):
        ajouter("SERIE_NON_AJUSTEE"); ok = False
    if len(S["c"]) < sg["historique_min"]:
        ajouter("HISTORIQUE_COURT"); ok = False
    if not S["d"] or seance is None or S["d"][-1] != seance:
        ajouter("SERIE_PERIMEE"); ok = False
    if I is None:
        ajouter("INDICE_MANQUANT"); ok = False
    else:
        if any(a["bloquant"] for a in I["anomalies"]):
            ajouter("INDICE_ILLISIBLE"); ok = False
        seance_i = ctx["seances"].get(I.get("marche") or marche)
        if not I["d"] or seance_i is None or I["d"][-1] != seance_i:
            ajouter("INDICE_PERIME"); ok = False
        if len(I["c"]) < sg["mm_longue"]:
            ajouter("INDICE_HISTORIQUE_COURT"); ok = False
    etapes["donnees"] = {"ok": ok}
    if not ok:
        return resultat("NO_TRADE")

    # Mesures
    c, h, b = S["c"], S["h"], S["b"]
    close = c[-1]
    a_ = atr(S, sg["atr"])
    sma20, sma50, sma200 = (sma(c, sg[k]) for k in ("mm_courte", "mm_moyenne", "mm_longue"))
    W = hebdomadaires(S)
    h_now = sma(W["c"], sg["mm_hebdo"])
    h_prec = sma(W["c"], sg["mm_hebdo"], fin=len(W["c"]) - 5)
    if None in (a_, sma20, sma50, sma200, h_now, h_prec) or len(b) < sp["swing"]:
        ajouter("HISTORIQUE_COURT")
        etapes["donnees"] = {"ok": False}
        return resultat("NO_TRADE")
    if not a_ > 0:
        ajouter("VOLATILITE_NULLE")
        etapes["donnees"] = {"ok": False}
        return resultat("NO_TRADE")
    idx_close, idx_mm = I["c"][-1], sma(I["c"], sg["mm_longue"])
    mes.update({"close": _arrondi(close), "mm20": _arrondi(sma20), "mm50": _arrondi(sma50), "mm200": _arrondi(sma200),
                "atr": _arrondi(a_), "atr_pct": _arrondi(a_ / close), "hebdo_close": _arrondi(W["c"][-1]),
                "mm_hebdo": _arrondi(h_now), "mm_hebdo_il_y_a_4s": _arrondi(h_prec),
                "indice_close": _arrondi(idx_close), "indice_mm200": _arrondi(idx_mm), "vix": ctx.get("vix")})

    # 2. Régime de marché
    indice_ok = idx_close > idx_mm
    vix, vix_ok = ctx.get("vix"), True
    if sg["vix_max"] is not None:
        if vix is None:
            vix_ok = None; ajouter("VIX_INCONNU")
        elif vix > sg["vix_max"]:
            vix_ok = False; ajouter("VIX_ELEVE")
    if not indice_ok:
        ajouter("REGIME_INDICE_SOUS_MM200")
    etapes["regime"] = {"ok": bool(indice_ok and vix_ok is True), "indice_sur_mm200": indice_ok, "vix_ok": vix_ok}

    # 3. Tendances hebdomadaire (« timeframe patron ») et quotidienne : elles doivent s'accorder
    hebdo = W["c"][-1] > h_now and h_now >= h_prec
    quot = close > sma50 and sma50 > sma200
    if hebdo and quot:
        tend_ok = True
    else:
        tend_ok = False
        ajouter("HEBDO_QUOTIDIEN_DESACCORD" if (hebdo or quot) else "TENDANCE_NON_HAUSSIERE")
    etapes["tendance"] = {"ok": tend_ok, "hebdo": hebdo, "quotidien": quot}

    # 4. Force relative contre l'indice : « pourquoi ne pas détenir l'indice ? »
    rs_c, rs_l = force_relative(S, I, sg["rs_court"]), force_relative(S, I, sg["rs_long"])
    if rs_c is None or rs_l is None:
        rs_ok = False; ajouter("FORCE_RELATIVE_INCONNUE")
    else:
        rs_ok = rs_c > 0 and rs_l > 0
        if not rs_ok:
            ajouter("FORCE_RELATIVE_FAIBLE")
    mes.update({"rs_court": _arrondi(rs_c), "rs_long": _arrondi(rs_l)})
    etapes["force_relative"] = {"ok": rs_ok}

    # 5. Extension : un titre étiré est une poursuite de cours, pas une entrée
    etir = (close - sma20) / a_
    mes["etirement_atr"] = _arrondi(etir, 3)
    etir_ok = etir <= sg["etirement_max_atr"]
    if not etir_ok:
        ajouter("TITRE_ETIRE")
    etapes["etirement"] = {"ok": etir_ok}

    # Stop suggéré : le plus éloigné de la structure (plus bas récent − tampon) et de la volatilité (n × ATR)
    ref = close
    bas_swing = min(b[-sp["swing"]:])
    stop = min(bas_swing - sp["tampon_atr"] * a_, ref - sp["atr_stop"] * a_)
    dist = (ref - stop) / ref
    mes["bas_swing"] = _arrondi(bas_swing)
    mes["distance_stop_pct"] = _arrondi(dist)
    stop_ok = stop > 0 and dist <= sp["distance_max_pct"]
    if not stop_ok:
        ajouter("STOP_TROP_LOIN")
    etapes["stop"] = {"ok": stop_ok}

    # 6. Résultats (actions seulement)
    if u.get("type") == "etf":
        res_ok, det = True, {"non_applicable": True}
    else:
        faits = (ctx.get("faits") or {}).get(cle) or {}
        res_ok, det, mot = _etape_resultats(faits, seance, marche, dist if stop_ok else None, sg)
        for m in mot:
            ajouter(m)
    etapes["resultats"] = {"ok": res_ok, **det}

    # 7. Déclencheur : cassure du plus haut de n séances, ou reprise sur la MM courte après un repli
    cass = plus_haut(h, sg["cassure"], exclure_dernier=True)
    cassure = cass is not None and close > cass
    reprise = False
    if len(c) >= sg["mm_courte"] + 5 and len(h) >= 2:
        touche = any(b[-k] <= sma(c, sg["mm_courte"], fin=len(c) - k) for k in range(1, 6))
        reprise = touche and close > sma20 and close > h[-2]
    mes["plus_haut_cassure"] = _arrondi(cass)
    decl = bool(cassure or reprise)
    etapes["declencheur"] = {"ok": decl, "cassure": bool(cassure), "reprise": bool(reprise)}

    filtres = all(etapes[k]["ok"] is True for k in ("regime", "tendance", "force_relative", "etirement", "resultats", "stop"))
    if not filtres:
        return resultat("NO_TRADE", stop, ref)
    if not decl:
        ajouter("PAS_DE_DECLENCHEUR")
        return resultat("EN_VEILLE", stop, ref)
    return resultat("LONG_OK", stop, ref)


# ════════════════════════════════════════════════════════════════════════════
# 5. Taille, plan de sortie, stop à cliquet
# ════════════════════════════════════════════════════════════════════════════

def taille_position(equity, cash, risque_pct, entree, stop, plafond_notionnel_pct, cout_pct=0.0) -> dict:
    """Unités = plancher(risque en € ÷ risque par unité), bornées par le poids maximal d'une ligne et par le cash.
    Le risque réel ne dépasse jamais le risque visé."""
    out = {"unites": 0, "limite": None, "erreur": None}
    if not (equity > 0 and entree > 0 and 0 < stop < entree and risque_pct > 0):
        out["erreur"] = "ENTREES_INVALIDES"
        return out
    f = coeur().floor_strict
    ru = entree - stop
    cible = equity * risque_pct
    n_r = f(cible / ru)
    n_n = f(plafond_notionnel_pct * equity / (entree * (1 + cout_pct)))
    n_c = f(cash / (entree * (1 + cout_pct)))
    n = max(0, min(n_r, n_n, n_c))
    limite = "risque" if n == n_r else "notionnel" if n == n_n else "cash"
    out.update({"unites": n, "limite": limite, "risque_unitaire": _arrondi(ru),
                "risque_cible_eur": _arrondi(cible, 2), "risque_eur": _arrondi(n * ru, 2),
                "risque_pct_reel": _arrondi(n * ru / equity), "notionnel": _arrondi(n * entree, 2),
                "pct_equity": _arrondi(n * entree / equity), "cout_entree_eur": _arrondi(n * entree * cout_pct, 2)})
    return out


def plan_sortie(entree, stop, unites, ps) -> dict:
    """Stop initial, premier objectif à tp1_r × R sur une part de la position, le reste en trailing."""
    f = coeur().floor_strict
    ru = entree - stop
    u1 = f(unites * ps["part_tp1"])
    u1 = min(max(u1, 1), unites - 1) if unites >= 2 else 0
    return {"stop_initial": _arrondi(stop), "R_unitaire": _arrondi(ru), "tp1_prix": _arrondi(entree + ps["tp1_r"] * ru),
            "tp1_unites": u1, "reste_unites": unites - u1, "trail_atr": ps["trail_atr"],
            "time_stop_seances": ps["time_stop_seances"], "time_stop_r_min": ps["time_stop_r_min"]}


def maj_stop_cliquet(stop, entree, tp1_pris, close, atr_, ps):
    """Le stop ne descend jamais. Avant TP1 : inchangé. Après TP1 : au moins le prix d'entrée, puis
    clôture − trail × ATR ; jamais au-dessus du cours (il serait déjà touché)."""
    if not tp1_pris:
        return stop
    cand = max(stop, entree)
    if atr_ is not None:
        cand = max(cand, close - ps["trail_atr"] * atr_)
    return max(stop, min(cand, close * (1 - 1e-6)))


def evaluer_barre(pos: dict, barre: dict, atr_, ps: dict):
    """Fait avancer une position d'une séance. Pure : renvoie (position, évènements, sorties).

    Hypothèses de remplissage, barres quotidiennes :
    - un ordre de sortie décidé après la clôture précédente s'exécute à l'ouverture ;
    - ouverture sous le stop : sortie à l'ouverture ; stop touché en séance : sortie au stop ;
    - stop et objectif touchés dans la même séance : le stop est supposé touché en premier ;
    - ouverture au-dessus de l'objectif : vente de la part prévue à l'ouverture, le reste garde l'ancien stop ;
    - le stop relevé à la clôture s'applique à partir de la séance suivante."""
    pos = copy.deepcopy(pos)
    o, hh, bb, cc, d = barre["o"], barre["h"], barre["b"], barre["c"], barre["d"]
    ev, sorties = [], []
    pos["sessions"] += 1

    def sortir(unites, prix, raison):
        if unites <= 0:
            return
        sorties.append({"unites": unites, "prix": _arrondi(prix), "raison": raison})
        pos["unites"] -= unites

    if pos.get("ordre_sortie"):
        raison = pos["ordre_sortie"]["raison"]
        sortir(pos["unites"], o, raison)
        ev.append({"type": "SORTIE_EXECUTEE", "detail": raison})
        pos["ordre_sortie"] = None
        pos["dernier_cours"] = cc
        return pos, ev, sorties
    if o <= pos["stop"]:
        raison = "STOP_GAP" if o < pos["stop"] else "STOP"
        sortir(pos["unites"], o, raison)
        ev.append({"type": "STOP_TOUCHE", "detail": f"{raison} à l'ouverture"})
        pos["dernier_cours"] = cc
        return pos, ev, sorties
    tp1 = pos["tp1_prix"]
    if not pos["tp1_pris"] and o >= tp1:
        sortir(pos["tp1_unites"], o, "TP1")
        pos["tp1_pris"] = True
        ev.append({"type": "TP1_ATTEINT", "detail": "à l'ouverture (gap haussier)"})
    if bb <= pos["stop"]:
        sortir(pos["unites"], pos["stop"], "STOP")
        ev.append({"type": "STOP_TOUCHE", "detail": "en séance"})
        pos["dernier_cours"] = cc
        return pos, ev, sorties
    if not pos["tp1_pris"] and hh >= tp1:
        sortir(pos["tp1_unites"], tp1, "TP1")
        pos["tp1_pris"] = True
        ev.append({"type": "TP1_ATTEINT", "detail": "en séance"})
    pos["dernier_cours"] = cc
    nouveau = maj_stop_cliquet(pos["stop"], pos["entree"], pos["tp1_pris"], cc, atr_, ps)
    if nouveau > pos["stop"] + 1e-12:
        ev.append({"type": "STOP_RELEVE", "detail": f"{_arrondi(pos['stop'])} → {_arrondi(nouveau)}"})
        pos["stop"] = _arrondi(nouveau)
    if (not pos["tp1_pris"] and pos["sessions"] >= ps["time_stop_seances"]
            and (cc - pos["entree"]) < ps["time_stop_r_min"] * pos["R_unitaire"]):
        pos["ordre_sortie"] = {"raison": "SORTIE_TEMPS", "depuis": _iso(d)}
        ev.append({"type": "SORTIE_PLANIFIEE", "detail": "SORTIE_TEMPS : sans progrès, exécutée à la prochaine ouverture"})
    return pos, ev, sorties


def planifier_sortie(pos: dict, raison: str, date) -> dict:
    """Ordre de sortie décidé hors prix (thèse invalidée par un fait sourcé) : exécuté à la prochaine ouverture."""
    pos = copy.deepcopy(pos)
    pos["ordre_sortie"] = {"raison": raison, "depuis": _iso(date)}
    return pos


# ════════════════════════════════════════════════════════════════════════════
# 6. État : schéma, intégrité, valorisation, journal compact
# ════════════════════════════════════════════════════════════════════════════

def _compteurs_vides() -> dict:
    base = {"n": 0, "gagnants": 0, "perdants": 0, "somme_r": 0.0, "gains_r": 0.0, "pertes_r": 0.0}
    return {**base, "par_jambe": {j: dict(base) for j in JAMBES}}


def sceller(etat: dict) -> dict:
    """À appeler après toute modification, avant d'écrire l'état."""
    etat["empreinte"] = coeur().empreinte(etat)
    return etat


def etat_vide(p: dict) -> dict:
    cap = float(p["capital_initial_eur"])
    e = {"schema": SCHEMA_ETAT, "version_schema": VERSION_SCHEMA_ETAT, "run_seq": 0,
         "derniere_seance": None, "mode": p["mode"],
         "capital": {"initial": cap, "verse_total": 0.0, "cash": cap, "hwm": cap, "hwm_date": None},
         "positions": {}, "propositions": {}, "journal": [], "compteurs": _compteurs_vides(),
         "disjoncteur": {"niveau": "NORMAL", "depuis": None},
         "suspensions": {"discretionnaire": {"active": False, "depuis": None, "r_ref": 0.0}},
         "arret": {"actif": False, "motifs": [], "depuis": None, "base": {"n": 0, "somme_r": 0.0, "date": None}},
         "violations": [], "revues": []}
    return sceller(e)


POS_CHAMPS = ("id", "cle", "jambe", "theme", "date_entree", "entree", "unites", "unites_init", "stop_initial", "stop",
              "R_unitaire", "tp1_prix", "tp1_unites", "tp1_pris", "sessions", "dernier_cours", "ordre_sortie",
              "couts_entree", "produit_brut", "couts_sortie", "derniere_raison")
PROP_CHAMPS = ("id", "cle", "jambe", "theme", "date_decision", "date_entree_prevue", "expire_le", "entree_ref",
               "stop", "unites", "limite_achat", "risque_eur")


def verifier_etat(etat) -> dict:
    """Intégrité d'un état : structure, sceau, invariants (pas de levier, un stop ne descend jamais)."""
    if not isinstance(etat, dict):
        return {"ok": False, "erreurs": ["état : objet attendu"]}
    erreurs = []
    if etat.get("schema") != SCHEMA_ETAT:
        erreurs.append(f"schema : {SCHEMA_ETAT!r} attendu")
    if str(etat.get("version_schema", "")).split(".")[0] != VERSION_SCHEMA_ETAT.split(".")[0]:
        erreurs.append(f"version_schema incompatible : {etat.get('version_schema')!r}")
    if etat.get("empreinte") != coeur().empreinte(etat):
        erreurs.append("empreinte différente du contenu (état modifié ou mal recopié)")
    for k in ("capital", "positions", "propositions", "compteurs", "disjoncteur", "suspensions", "arret"):
        if not isinstance(etat.get(k), dict):
            erreurs.append(f"{k} : objet attendu")
    for k in ("journal", "violations", "revues"):
        if not isinstance(etat.get(k), list):
            erreurs.append(f"{k} : liste attendue")
    if erreurs:
        return {"ok": False, "erreurs": erreurs}
    cap = etat["capital"]
    for k in ("initial", "cash", "hwm", "verse_total"):
        if _flottant(cap.get(k)) is None:
            erreurs.append(f"capital.{k} : nombre attendu")
    if (_flottant(cap.get("cash")) or 0) < -1e-6:
        erreurs.append("capital.cash négatif : levier non autorisé")
    sd = etat["suspensions"].get("discretionnaire")
    if not isinstance(sd, dict) or any(k not in sd for k in ("active", "depuis", "r_ref")):
        erreurs.append("suspensions.discretionnaire : champs active, depuis, r_ref attendus")
    ar = etat["arret"]
    if any(k not in ar for k in ("actif", "motifs", "depuis")) or not isinstance(ar.get("base"), dict) \
            or any(k not in ar["base"] for k in ("n", "somme_r", "date")):
        erreurs.append("arret : champs actif, motifs, depuis, base{n, somme_r, date} attendus")
    c = etat["compteurs"]
    champs_c = ("n", "gagnants", "perdants", "somme_r", "gains_r", "pertes_r")
    if any(k not in c for k in champs_c) or not isinstance(c.get("par_jambe"), dict) \
            or any(not isinstance(c["par_jambe"].get(j), dict) or any(k not in c["par_jambe"][j] for k in champs_c) for j in JAMBES):
        erreurs.append("compteurs : champs manquants")
    if etat["disjoncteur"].get("niveau") not in NIVEAUX:
        erreurs.append("disjoncteur.niveau inconnu")
    if erreurs:
        return {"ok": False, "erreurs": erreurs}
    for pid, pos in sorted(etat["positions"].items()):
        if not isinstance(pos, dict) or any(k not in pos for k in POS_CHAMPS):
            erreurs.append(f"position {pid} : champs manquants")
            continue
        if pos["id"] != pid:
            erreurs.append(f"position {pid} : identifiant incohérent")
        if not (isinstance(pos["unites"], int) and not isinstance(pos["unites"], bool) and pos["unites"] >= 1):
            erreurs.append(f"position {pid} : unités entières ≥ 1 attendues")
        if pos["jambe"] not in JAMBES:
            erreurs.append(f"position {pid} : jambe inconnue")
        if _flottant(pos["stop"]) is None or not pos["stop"] > 0:
            erreurs.append(f"position {pid} : stop absent")
        elif _flottant(pos["stop_initial"]) is not None and pos["stop"] < pos["stop_initial"] - 1e-9:
            erreurs.append(f"position {pid} : stop abaissé sous le stop initial")
    for pid, pr in sorted(etat["propositions"].items()):
        if not isinstance(pr, dict) or any(k not in pr for k in PROP_CHAMPS):
            erreurs.append(f"proposition {pid} : champs manquants")
    if len(etat["journal"]) > JOURNAL_MAX:
        erreurs.append(f"journal : {JOURNAL_MAX} trades au plus (les agrégats sont dans compteurs)")
    return {"ok": not erreurs, "erreurs": erreurs}


def equity(etat: dict) -> float:
    """Cash + valeur des positions au dernier cours connu."""
    return etat["capital"]["cash"] + sum(pos["unites"] * pos.get("dernier_cours", pos["entree"])
                                          for pos in etat["positions"].values())


def risque_ouvert(etat: dict, jambe=None) -> float:
    """Risque engagé : unités × (entrée − stop courant), sans valeur négative (profit verrouillé)."""
    return sum(pos["unites"] * max(0.0, pos["entree"] - pos["stop"])
               for pos in etat["positions"].values() if jambe in (None, pos["jambe"]))


def kpi(compteurs: dict) -> dict:
    """Indicateurs en R (multiples du risque initial). Le taux de réussite n'a de sens qu'avec le payoff."""
    n = compteurs["n"]
    gm = compteurs["gains_r"] / compteurs["gagnants"] if compteurs["gagnants"] else None
    pm = compteurs["pertes_r"] / compteurs["perdants"] if compteurs["perdants"] else None
    return {"n": n, "taux_reussite": _arrondi(compteurs["gagnants"] / n, 4) if n else None,
            "gain_moyen_r": _arrondi(gm, 4), "perte_moyenne_r": _arrondi(pm, 4),
            "payoff": _arrondi(gm / pm, 4) if gm is not None and pm else None,
            "profit_factor": _arrondi(compteurs["gains_r"] / compteurs["pertes_r"], 4) if compteurs["pertes_r"] else None,
            "esperance_r": _arrondi(compteurs["somme_r"] / n, 4) if n else None,
            "total_r": _arrondi(compteurs["somme_r"], 4)}


def propositions_en_attente(etat: dict, seance) -> list:
    """Propositions validées dont la dernière séance d'exécution possible est encore à venir."""
    s = _date(seance)
    return [x for _, x in sorted(etat["propositions"].items()) if _date(x["expire_le"]) > s]


def enregistrer_proposition(etat: dict, val: dict, p: dict) -> dict:
    """Retient une proposition validée : elle compte dans les limites du portefeuille jusqu'à son exécution
    ou son expiration. `expire_le` est la dernière séance dont l'ouverture peut l'exécuter."""
    if not val.get("valide"):
        raise ValueError("proposition non valide : rien à enregistrer")
    c, marche = coeur(), p["univers"][val["cle"]]["marche"]
    expire = _date(val["date_decision"])
    for _ in range(p["risque"]["validite_proposition_seances"]):
        expire = c.seance_suivante(expire, marche)
    rec = {"id": val["id"], "cle": val["cle"], "jambe": val["jambe"], "theme": p["univers"][val["cle"]]["theme"],
           "date_decision": val["date_decision"], "date_entree_prevue": val["date_entree_prevue"],
           "expire_le": expire.isoformat(), "entree_ref": val["ordres_a_passer"][0]["reference"],
           "stop": val["plan_sortie"]["stop_initial"], "unites": val["taille"]["unites"],
           "limite_achat": val["limite_achat"], "risque_eur": val["taille"]["risque_eur"]}
    etat["propositions"][rec["id"]] = rec
    return rec


def purger_propositions(etat: dict, seance) -> list:
    """Retire les propositions dont la dernière séance d'exécution est passée. Renvoie leurs identifiants."""
    s = _date(seance)
    perimees = sorted(k for k, x in etat["propositions"].items() if _date(x["expire_le"]) <= s)
    for k in perimees:
        del etat["propositions"][k]
    return perimees


def ouvrir_position(etat: dict, prop_id: str, fill_prix: float, date_fill, p: dict):
    """Exécute (modèle papier) une proposition enregistrée au prix d'ouverture `fill_prix` de la séance `date_fill`.
    Renvoie (position | None, motif). Un échec (écart, stop, financement) retire la proposition à sa dernière
    séance valide ; avant, elle reste en attente. Passer ensuite la barre de cette séance à appliquer_barre :
    le stop peut être touché le jour même de l'entrée."""
    pr = etat["propositions"].get(prop_id)
    if pr is None:
        return None, "PROPOSITION_INCONNUE"
    fd = _date(date_fill)
    if fd < _date(pr["date_entree_prevue"]):
        return None, "TROP_TOT"
    if fd > _date(pr["expire_le"]):
        del etat["propositions"][prop_id]
        return None, "ANNULEE_EXPIREE"

    def echec(motif):
        if fd >= _date(pr["expire_le"]):
            del etat["propositions"][prop_id]
        return None, motif

    if fill_prix > pr["limite_achat"]:
        return echec("ANNULEE_ECART")
    if fill_prix <= pr["stop"]:
        return echec("ANNULEE_SOUS_STOP")
    unites = pr["unites"]
    cout = unites * fill_prix * cout_ordre_pct(p)
    if unites * fill_prix + cout > etat["capital"]["cash"] + 1e-9:
        return echec("ANNULEE_FINANCEMENT")
    plan = plan_sortie(fill_prix, pr["stop"], unites, p["sortie"])
    pos = {"id": pr["id"], "cle": pr["cle"], "jambe": pr["jambe"], "theme": pr["theme"],
           "date_entree": _iso(fd), "entree": _arrondi(fill_prix), "unites": unites, "unites_init": unites,
           "stop_initial": plan["stop_initial"], "stop": plan["stop_initial"], "R_unitaire": plan["R_unitaire"],
           "tp1_prix": plan["tp1_prix"], "tp1_unites": plan["tp1_unites"], "tp1_pris": False,
           "sessions": 0, "dernier_cours": _arrondi(fill_prix), "ordre_sortie": None,
           "couts_entree": _arrondi(cout, 4), "produit_brut": 0.0, "couts_sortie": 0.0, "derniere_raison": None}
    etat["capital"]["cash"] = _arrondi(etat["capital"]["cash"] - unites * fill_prix - cout, 6)
    etat["positions"][pos["id"]] = pos
    del etat["propositions"][prop_id]
    return pos, None


def appliquer_sortie(etat: dict, pos_id: str, sortie: dict, p: dict) -> None:
    """Comptabilise une sortie déjà décomptée de la position par evaluer_barre : cash et coûts."""
    pos = etat["positions"][pos_id]
    brut = sortie["unites"] * sortie["prix"]
    cout = brut * cout_ordre_pct(p)
    etat["capital"]["cash"] = _arrondi(etat["capital"]["cash"] + brut - cout, 6)
    pos["produit_brut"] = _arrondi(pos["produit_brut"] + brut, 6)
    pos["couts_sortie"] = _arrondi(pos["couts_sortie"] + cout, 6)
    pos["derniere_raison"] = sortie["raison"]


def cloturer_si_solde(etat: dict, pos_id: str, date):
    """Si la position est soldée : trade au journal (R net de coûts) et dans les compteurs. Renvoie l'enregistrement."""
    pos = etat["positions"][pos_id]
    if pos["unites"] > 0:
        return None
    pnl = pos["produit_brut"] - pos["unites_init"] * pos["entree"] - pos["couts_entree"] - pos["couts_sortie"]
    r_net = pnl / (pos["R_unitaire"] * pos["unites_init"])
    rec = {"id": pos["id"], "cle": pos["cle"], "jambe": pos["jambe"], "date_entree": pos["date_entree"],
           "date_sortie": _iso(_date(date)), "entree": pos["entree"],
           "sortie_moy": _arrondi(pos["produit_brut"] / pos["unites_init"]), "unites": pos["unites_init"],
           "pnl_eur": _arrondi(pnl, 2), "R_net": _arrondi(r_net, 4), "raison": pos["derniere_raison"],
           "tp1_pris": pos["tp1_pris"], "sessions": pos["sessions"]}
    etat["journal"] = (etat["journal"] + [rec])[-JOURNAL_MAX:]
    for cible in (etat["compteurs"], etat["compteurs"]["par_jambe"][pos["jambe"]]):
        cible["n"] += 1
        cible["somme_r"] = _arrondi(cible["somme_r"] + rec["R_net"], 6)
        if rec["R_net"] > 0:
            cible["gagnants"] += 1
            cible["gains_r"] = _arrondi(cible["gains_r"] + rec["R_net"], 6)
        elif rec["R_net"] < 0:
            cible["perdants"] += 1
            cible["pertes_r"] = _arrondi(cible["pertes_r"] - rec["R_net"], 6)
    del etat["positions"][pos_id]
    return rec


def appliquer_barre(etat: dict, pos_id: str, barre: dict, atr_, p: dict) -> list:
    """Une séance pour une position : évolution de la position, puis comptabilisation de toutes ses sorties
    (une barre peut en produire deux : objectif puis stop), puis clôture si elle est soldée."""
    pos2, ev, sorties = evaluer_barre(etat["positions"][pos_id], barre, atr_, p["sortie"])
    etat["positions"][pos_id] = pos2
    for s in sorties:
        appliquer_sortie(etat, pos_id, s, p)
    rec = cloturer_si_solde(etat, pos_id, barre["d"])
    if rec:
        ev.append({"type": "POSITION_CLOTUREE", "detail": f"{rec['cle']} {rec['R_net']:+.2f} R ({rec['raison']})"})
    return ev


def ajuster_capital(etat: dict, montant: float) -> None:
    """Versement (ou retrait si négatif) : le cash et le plus haut bougent du même montant,
    pour qu'un flux ne fausse pas le drawdown."""
    if etat["capital"]["cash"] + montant < -1e-9:
        raise ValueError("retrait supérieur au cash disponible")
    etat["capital"]["cash"] = _arrondi(etat["capital"]["cash"] + montant, 6)
    etat["capital"]["hwm"] = _arrondi(etat["capital"]["hwm"] + montant, 6)
    etat["capital"]["verse_total"] = _arrondi(etat["capital"]["verse_total"] + montant, 6)


# ════════════════════════════════════════════════════════════════════════════
# 7. Disjoncteurs, suspension de la jambe discrétionnaire, arrêt
# ════════════════════════════════════════════════════════════════════════════
# Trois freins, tous à sens unique : seule une décision humaine motivée (lever_*) les relâche, et la décision
# est journalisée dans `revues`. Une levée repart d'une base neuve : sans cela le frein se redéclencherait
# aussitôt sur la même perte.

def niveau_disjoncteur(niveau_prec: str, dd: float, p: dict) -> str:
    """NORMAL → RISQUE_DIVISE à dd_demi_risque ; → GEL à dd_gel. Hystérésis : le risque divisé dure jusqu'à
    dd < dd_reprise. Le gel est collant : il ne se lève que par lever_gel (revue obligatoire)."""
    d = p["disjoncteurs"]
    if niveau_prec == "GEL" or dd >= d["dd_gel"]:
        return "GEL"
    if dd >= d["dd_demi_risque"]:
        return "RISQUE_DIVISE"
    if niveau_prec == "RISQUE_DIVISE" and dd >= d["dd_reprise"]:
        return "RISQUE_DIVISE"
    return "NORMAL"


def drawdown_poche(etat: dict) -> float:
    eq = equity(etat)
    hwm = max(etat["capital"]["hwm"], eq)
    return 1 - eq / hwm if hwm > 0 else 0.0


def _revue(etat: dict, date, type_: str, motif: str) -> None:
    if not str(motif or "").strip():
        raise ValueError("motif requis : une levée est une décision humaine justifiée")
    etat["revues"] = (etat["revues"] + [{"date": _iso(_date(date)), "type": type_, "motif": str(motif).strip()[:240]}])[-JOURNAL_MAX:]


def enregistrer_violation(etat: dict, date, code: str, detail: str = "") -> None:
    """Une contrainte non respectée (ordre sans stop, taille hors plan, entrée sans validation...) : deux dans
    le même mois civil arrêtent la poche."""
    etat["violations"] = (etat["violations"] + [{"date": _iso(_date(date)), "code": str(code)[:60],
                                                  "detail": str(detail)[:240]}])[-JOURNAL_MAX:]


def lever_gel(etat: dict, date, motif: str) -> None:
    """Après la revue obligatoire : le plus haut repart du niveau actuel (la perte reste visible dans la valeur
    de la poche face au capital et aux versements) et le niveau repasse à NORMAL."""
    if etat["disjoncteur"]["niveau"] != "GEL":
        raise ValueError("aucun gel à lever")
    _revue(etat, date, "LEVEE_GEL", motif)
    etat["capital"]["hwm"], etat["capital"]["hwm_date"] = _arrondi(equity(etat)), _iso(_date(date))
    etat["disjoncteur"] = {"niveau": "NORMAL", "depuis": _iso(_date(date))}


def lever_suspension(etat: dict, date, motif: str) -> None:
    """La jambe discrétionnaire repart : le plancher de R se compte depuis le R cumulé du moment."""
    sd = etat["suspensions"]["discretionnaire"]
    if not sd["active"]:
        raise ValueError("aucune suspension à lever")
    _revue(etat, date, "LEVEE_SUSPENSION", motif)
    sd.update({"active": False, "depuis": None, "r_ref": etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"]})


def lever_arret(etat: dict, date, motif: str) -> None:
    """Reprise après un arrêt : les critères se comptent depuis cette date (trades clos et violations)."""
    if not etat["arret"]["actif"]:
        raise ValueError("aucun arrêt à lever")
    _revue(etat, date, "LEVEE_ARRET", motif)
    c = etat["compteurs"]
    etat["arret"] = {"actif": False, "motifs": [], "depuis": None,
                     "base": {"n": c["n"], "somme_r": c["somme_r"], "date": _iso(_date(date))}}


def arret_poche(etat: dict, p: dict, date) -> dict:
    """Critères d'arrêt écrits à l'avance : espérance nette < 0 après arret_min_trades trades clos,
    ou arret_violations_mois violations de contraintes dans le mois civil (depuis la dernière levée)."""
    d, motifs = p["disjoncteurs"], []
    base, c = etat["arret"]["base"], etat["compteurs"]
    n, somme = c["n"] - base["n"], c["somme_r"] - base["somme_r"]
    if n >= d["arret_min_trades"] and somme / n < 0:
        motifs.append(f"espérance nette {somme / n:+.3f} R < 0 après {n} trades")
    jour = _date(date)
    depuis = _date(base["date"]) if base["date"] else None
    ce_mois = [v for v in etat["violations"]
               if _date(v["date"]).strftime("%Y-%m") == jour.strftime("%Y-%m") and (depuis is None or _date(v["date"]) > depuis)]
    if len(ce_mois) >= d["arret_violations_mois"]:
        motifs.append(f"{len(ce_mois)} violations de contraintes ce mois-ci")
    return {"arret": bool(motifs), "motifs": motifs}


def maj_garde_fous(etat: dict, p: dict, date) -> dict:
    """À appeler après chaque valorisation : plus haut, disjoncteur, suspension de la jambe discrétionnaire, arrêt."""
    jour = _iso(_date(date))
    eq = equity(etat)
    if eq > etat["capital"]["hwm"]:
        etat["capital"]["hwm"], etat["capital"]["hwm_date"] = _arrondi(eq), jour
    dd = drawdown_poche(etat)
    niveau = niveau_disjoncteur(etat["disjoncteur"]["niveau"], dd, p)
    if niveau != etat["disjoncteur"]["niveau"]:
        etat["disjoncteur"] = {"niveau": niveau, "depuis": jour}
    sd = etat["suspensions"]["discretionnaire"]
    r_disc = etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"]
    if not sd["active"] and r_disc - sd["r_ref"] <= p["disjoncteurs"]["plancher_r_discretionnaire"]:
        sd["active"], sd["depuis"] = True, jour
    arret = arret_poche(etat, p, jour)
    if arret["arret"] and not etat["arret"]["actif"]:
        etat["arret"].update({"actif": True, "motifs": arret["motifs"], "depuis": jour})
    return {"drawdown": _arrondi(dd), "niveau": etat["disjoncteur"]["niveau"],
            "jambe_discretionnaire_suspendue": sd["active"], "arret": etat["arret"]["actif"]}


# ════════════════════════════════════════════════════════════════════════════
# 8. Validation d'une proposition de trade
# ════════════════════════════════════════════════════════════════════════════
# Proposition (JSON strict, l'agent ne fournit aucun chiffre de taille) :
#   {"cle", "jambe", "entree", "stop", "invalidation", "these", "contre_these",
#    "conviction"?, "horizon_seances"?, "sources"?, "date"?}

CHAMPS_PROP_OBLIG = {"cle", "jambe", "entree", "stop", "invalidation", "these", "contre_these"}
CHAMPS_PROP_OPT = {"conviction", "horizon_seances", "sources", "date"}
SIGNAUX = ("regime", "tendance", "force_relative", "etirement", "declencheur")


def _schema_proposition(prop):
    rejets = []

    def rej(code, detail=""):
        rejets.append({"code": code, "detail": detail})

    if not isinstance(prop, dict):
        return None, [{"code": "FORMAT", "detail": "proposition : objet JSON attendu"}]
    inconnus = sorted(set(prop) - CHAMPS_PROP_OBLIG - CHAMPS_PROP_OPT)
    if inconnus:
        rej("FORMAT", "champs inconnus : " + ", ".join(str(x) for x in inconnus))
    pr = {}
    for k in ("cle", "jambe"):
        v = prop.get(k)
        if isinstance(v, str) and v.strip():
            pr[k] = v.strip()
        else:
            rej("FORMAT", f"{k} : texte non vide attendu")
    if pr.get("jambe") is not None and pr["jambe"] not in JAMBES:
        rej("FORMAT", f"jambe : {' ou '.join(JAMBES)}")
    for k in ("entree", "stop"):
        v = _flottant(prop.get(k))
        if v is None or v <= 0:
            rej("FORMAT", f"{k} : nombre positif attendu")
        else:
            pr[k] = v
    for k, code, mx in (("invalidation", "INVALIDATION_MANQUANTE", 240), ("these", "THESE_MANQUANTE", 600),
                        ("contre_these", "CONTRE_THESE_MANQUANTE", 600)):
        v = prop.get(k)
        if not isinstance(v, str) or not v.strip():
            rej(code)
        elif len(v) > mx:
            rej("FORMAT", f"{k} : {mx} caractères au plus")
        else:
            pr[k] = v.strip()
    if "conviction" in prop:
        v = _flottant(prop["conviction"])
        if v is None or not 0 <= v <= 1:
            rej("FORMAT", "conviction : nombre entre 0 et 1")
        else:
            pr["conviction"] = v
    if "horizon_seances" in prop:
        v = prop["horizon_seances"]
        if isinstance(v, bool) or not isinstance(v, int) or not 2 <= v <= 120:
            rej("FORMAT", "horizon_seances : entier entre 2 et 120")
        else:
            pr["horizon_seances"] = v
    if "sources" in prop:
        v = prop["sources"]
        if not (isinstance(v, list) and len(v) <= 5 and all(isinstance(x, str) and 0 < len(x) <= 300 for x in v)):
            rej("FORMAT", "sources : 5 textes (300 caractères) au plus")
        else:
            pr["sources"] = v
    if "date" in prop:
        try:
            pr["date"] = _date(prop["date"])
        except ValueError:
            rej("FORMAT", "date : AAAA-MM-JJ attendu")
    return pr, rejets


def valider_proposition(prop, etat: dict, ctx: dict, p: dict, series: dict) -> dict:
    """Validation par le code. Renvoie `valide`, les `rejets` (codes), les `avertissements` et, si valide,
    la taille, le plan de sortie et les ordres à passer par l'utilisateur. Aucun ordre n'est passé."""
    c = coeur()
    rejets, avert = [], []

    def rej(code, detail=""):
        rejets.append({"code": code, "detail": detail})

    def avt(code, detail=""):
        avert.append({"code": code, "detail": detail})

    def sortie(**kw):
        res = {"valide": not rejets, "id": None, "cle": None, "jambe": None, "rejets": rejets,
               "avertissements": avert, "verdict": None, "taille": None, "plan_sortie": None,
               "limite_achat": None, "ordres_a_passer": [], "mesures": {}}
        res.update(kw)
        res["valide"] = not rejets
        if not res["valide"]:
            res["id"] = res["taille"] = res["plan_sortie"] = res["limite_achat"] = None
            res["ordres_a_passer"] = []
        res["empreinte"] = c.empreinte(res)
        return res

    pr, errs = _schema_proposition(prop)
    rejets.extend(errs)
    if pr is None or any(k not in pr for k in ("cle", "jambe", "entree", "stop")):
        return sortie()
    cle, jambe = pr["cle"], pr["jambe"]
    disc = jambe == "discretionnaire"
    u = p["univers"].get(cle)
    if u is None:
        rej("UNIVERS", f"{cle} n'appartient pas à l'univers")
        return sortie(cle=cle, jambe=jambe)
    marche = u["marche"]
    seance = ctx["seances"][marche]
    date_entree = c.seance_suivante(seance, marche)
    ident = "PO-" + hashlib.sha256(c.json_canonique({"cle": cle, "jambe": jambe, "seance": seance.isoformat(),
                                                      "entree": pr["entree"], "stop": pr["stop"]}).encode("utf-8")).hexdigest()[:8]
    if "date" in pr and pr["date"] != seance:
        rej("DATE_PERIMEE", f"séance de décision {seance.isoformat()}, proposition datée {pr['date'].isoformat()}")

    # Garde-fous de la poche
    eq = equity(etat)
    hwm = max(etat["capital"]["hwm"], eq)
    dd = 1 - eq / hwm if hwm > 0 else 0.0
    niveau = niveau_disjoncteur(etat["disjoncteur"]["niveau"], dd, p)
    if etat["arret"]["actif"]:
        rej("ARRET_POCHE", " ; ".join(etat["arret"]["motifs"]))
    if niveau == "GEL":
        rej("GEL_POCHE", f"drawdown {dd:.1%} : revue obligatoire avant toute entrée")
    elif niveau == "RISQUE_DIVISE":
        avt("RISQUE_DIVISE_ACTIF", f"drawdown {dd:.1%} : risque par trade divisé par 2")
    if disc and etat["suspensions"]["discretionnaire"]["active"]:
        rej("JAMBE_SUSPENDUE", "R cumulé de la jambe discrétionnaire sous le plancher : revue obligatoire")

    # Données et verdict
    S = series.get(cle) or normaliser_serie(None, cle)
    I = series.get(u.get("indice") or p["indice_reference"])
    v = verdict_setup(cle, u, S, I, ctx, p)
    et = v["etapes"]
    if not et["donnees"]["ok"]:
        for m in v["motifs"]:
            rej(m)
        return sortie(cle=cle, jambe=jambe, verdict=v)
    m_ = v["mesures"]
    if et["regime"]["vix_ok"] is not True:
        rej("VIX_ELEVE" if et["regime"]["vix_ok"] is False else "VIX_INCONNU")
    if not disc:
        manquants = [k for k in SIGNAUX if et[k]["ok"] is not True]
        if manquants:
            rej("SETUP_NON_VALIDE", "étapes non validées : " + ", ".join(manquants) + " (" + ", ".join(v["motifs"]) + ")")
    else:
        hors = [k for k in SIGNAUX if et[k]["ok"] is not True]
        if hors:
            avt("SIGNAL_HORS_FILTRES", "jambe discrétionnaire hors filtres : " + ", ".join(hors))

    # Clôture recoupée (deux sources) et cohérente avec la série
    nature = u["type"]
    exig = {"sources_min": 2, **(u.get("exigences_cloture") or {})}
    q = c.valider_observations(ctx["observations"], cle, seance, nature, None, 0, exig)
    if not c.qualite_suffit_pour_transition(q):
        rej("CLOTURE_NON_RECOUPEE", f"qualité {q['qualite']}" + (f" ; {q['recoupement_insuffisant']}" if q.get("recoupement_insuffisant") else ""))
    else:
        ecart = abs(S["c"][-1] / q["valeur"] - 1)
        tol = exig.get("tolerance", c.TOLERANCE.get(nature, 0.003))
        if ecart > tol + 1e-12:
            rej("DIVERGENCE_SERIE", f"clôture de la série {S['c'][-1]} contre {q['valeur']} recoupée ({ecart:.2%})")

    # Stop : jamais rapproché pour grossir la taille
    sp, sg = p["stop"], p["signal"]
    entree, stop = pr["entree"], pr["stop"]
    atr_, close = m_["atr"], m_["close"]
    if stop >= entree:
        rej("STOP_MAUVAIS_COTE", f"stop {stop} ≥ entrée {entree}")
    else:
        dist = (entree - stop) / entree
        if entree - stop < sp["atr_min"] * atr_:
            rej("STOP_TROP_PROCHE_ATR", f"{(entree - stop) / atr_:.2f} ATR < {sp['atr_min']}")
        structure = m_["bas_swing"] - sp["tampon_atr"] * atr_
        if stop > structure + max(0.005, 0.01 * atr_):      # tolérance d'arrondi : un centime ne se discute pas
            rej("STOP_PLUS_PROCHE_QUE_STRUCTURE", f"stop {stop} au-dessus du niveau structurel {_arrondi(structure)}")
        if dist > sp["distance_max_pct"]:
            rej("STOP_TROP_LOIN", f"{dist:.1%} > {sp['distance_max_pct']:.0%}")
        if abs(entree - close) > sp["ecart_entree_max_atr"] * atr_:
            rej("ENTREE_ECART", f"entrée {entree} à {abs(entree - close) / atr_:.2f} ATR de la clôture {close}")
        if u["type"] != "etf":
            ok_r, det, mot = _etape_resultats((ctx.get("faits") or {}).get(cle) or {}, seance, marche, dist, sg,
                                              pr.get("horizon_seances"))
            for code in mot:
                rej(code, json.dumps(det, ensure_ascii=False))

    # Jambe discrétionnaire : conviction et sources
    if disc:
        if pr.get("conviction") is None or pr["conviction"] < p["risque"]["conviction_min"]:
            rej("CONVICTION_FAIBLE", f"conviction {pr.get('conviction')} < {p['risque']['conviction_min']}")
        if not pr.get("sources"):
            rej("SOURCES_MANQUANTES", "au moins une source pour une idée hors filtres")

    # Contraintes de portefeuille (positions ouvertes et propositions validées en attente)
    r = p["risque"]
    en_attente = [x for x in propositions_en_attente(etat, seance) if x["id"] != ident]
    lignes = [{"cle": x["cle"], "jambe": x["jambe"], "theme": x["theme"], "date": x["date_entree"]} for x in etat["positions"].values()] \
        + [{"cle": x["cle"], "jambe": x["jambe"], "theme": x["theme"], "date": x["date_entree_prevue"]} for x in en_attente]
    if any(x["cle"] == cle for x in lignes):
        rej("DEJA_EN_POSITION", "pas de renfort en Phase 1")
    if len(lignes) >= r["max_lignes"]:
        rej("POSITIONS_MAX", f"{len(lignes)} lignes (au plus {r['max_lignes']})")
    if sum(1 for x in lignes if x["theme"] == u["theme"]) >= r["max_par_theme"]:
        rej("THEME_MAX", f"thème « {u['theme']} » : {r['max_par_theme']} lignes au plus")
    if disc and sum(1 for x in lignes if x["jambe"] == "discretionnaire") >= r["max_discretionnaires"]:
        rej("DISCRETIONNAIRES_MAX", f"{r['max_discretionnaires']} positions discrétionnaires au plus")
    semaine = date_entree.isocalendar()[:2]
    if sum(1 for x in lignes if _date(x["date"]).isocalendar()[:2] == semaine) \
            + sum(1 for x in etat["journal"] if _date(x["date_entree"]).isocalendar()[:2] == semaine) >= r["max_entrees_semaine"]:
        rej("ENTREES_SEMAINE", f"{r['max_entrees_semaine']} entrées par semaine au plus")
    for x in etat["journal"]:
        if x["cle"] == cle and compter_seances(_date(x["date_sortie"]), date_entree, marche) <= r["cooldown_seances"]:
            rej("DELAI_APRES_SORTIE", f"{cle} sorti le {x['date_sortie']} ({x['raison']}) : {r['cooldown_seances']} séances d'attente")
            break

    # Taille (le code calcule, l'agent ne propose aucun nombre d'unités)
    risque_pct = r["risque_trade_pct"] * (r["facteur_discretionnaire"] if disc else 1.0) * (0.5 if niveau == "RISQUE_DIVISE" else 1.0)
    t = None
    if stop < entree:
        t = taille_position(eq, etat["capital"]["cash"], risque_pct, entree, stop, r["plafond_notionnel_pct"], cout_ordre_pct(p))
        if t["unites"] < 1:
            rej("TAILLE_NULLE", f"aucune unité entière ne tient dans le risque, le poids maximal ou le cash (limite : {t['limite']})")
        else:
            part = r["part_discretionnaire"] if disc else 1 - r["part_discretionnaire"]
            budget = r["budget_risque_ouvert_pct"] * eq * part
            deja = risque_ouvert(etat, jambe) + sum(x.get("risque_eur", 0.0) for x in en_attente if x["jambe"] == jambe)
            if deja + t["risque_eur"] > budget + 1e-9:
                rej("BUDGET_RISQUE_JAMBE", f"risque {deja + t['risque_eur']:.2f} € > budget {budget:.2f} € ({jambe})")
    if rejets:
        return sortie(cle=cle, jambe=jambe, verdict=v, mesures=m_)
    plan = plan_sortie(entree, stop, t["unites"], p["sortie"])
    limite = entree + sp["remplissage_max_r"] * (entree - stop)
    ordres = [{"type": "ACHAT", "unites": t["unites"], "reference": _arrondi(entree), "limite": _arrondi(limite),
               "quand": date_entree.isoformat(), "note": "à l'ouverture, annulé si l'ouverture dépasse la limite"},
              {"type": "STOP", "prix": plan["stop_initial"], "unites": t["unites"], "note": "ordre stop natif chez le courtier, posé dès l'exécution"},
              {"type": "OBJECTIF_TP1", "prix": plan["tp1_prix"], "unites": plan["tp1_unites"]}]
    return sortie(id=ident, cle=cle, jambe=jambe, verdict=v, mesures=m_, taille=t, plan_sortie=plan,
                  limite_achat=_arrondi(limite), date_entree_prevue=date_entree.isoformat(),
                  date_decision=seance.isoformat(), ordres_a_passer=ordres)


# ════════════════════════════════════════════════════════════════════════════
# 9. Contexte, scan et commandes
# ════════════════════════════════════════════════════════════════════════════

def contexte_depuis_collecte(collecte: dict, p: dict) -> dict:
    """Instant, dernières séances clôturées, faits sourcés, observations. Le VIX n'est lu que si le filtre est
    actif, et seulement recoupé (deux sources, même règle que la clôture) : sinon il reste inconnu."""
    c = coeur()
    brut = (collecte.get("run") or {}).get("maintenant")
    if not brut:
        raise ValueError("collecte.run.maintenant manquant")
    maintenant = c.lire_instant(brut)
    obs = collecte.get("observations") or []
    marches = sorted({u["marche"] for u in p["univers"].values()} | {"XPAR", "XNYS"})
    seances = {m: c.derniere_seance_cloturee(maintenant, m) for m in marches}
    vix = None
    if p["signal"]["vix_max"] is not None:
        q = c.valider_observations(obs, "VIX", seances["XNYS"], "volatilite", None, 0, {"sources_min": 2})
        if c.qualite_suffit_pour_transition(q):
            vix = q["valeur"]
    return {"maintenant": maintenant, "seances": seances, "vix": vix,
            "faits": collecte.get("faits") or {}, "observations": obs}


def series_depuis_collecte(collecte: dict, p: dict) -> dict:
    """Normalise les séries de l'univers et des indices demandés."""
    cles = set(p["univers"]) | {u.get("indice") or p["indice_reference"] for u in p["univers"].values()}
    brutes = collecte.get("series") or {}
    out = {}
    for k in sorted(x for x in cles if x):
        u = p["univers"].get(k, {})
        out[k] = normaliser_serie(brutes.get(k), k, p["signal"]["saut_suspect"], u.get("sauts_valides") or (),
                                  p["signal"]["historique_min"])
    return out


def scan(p: dict, etat: dict, collecte: dict) -> dict:
    """Verdict de tout l'univers, sans agent : l'agent n'approfondit que les candidats."""
    ctx = contexte_depuis_collecte(collecte, p)
    series = series_depuis_collecte(collecte, p)
    eq = equity(etat)
    niveau = niveau_disjoncteur(etat["disjoncteur"]["niveau"], drawdown_poche(etat), p)
    res = {}
    for cle in sorted(p["univers"]):
        u = p["univers"][cle]
        v = verdict_setup(cle, u, series[cle], series.get(u.get("indice") or p["indice_reference"]), ctx, p)
        if v["verdict"] in ("LONG_OK", "EN_VEILLE") and v["stop_suggere"] and v["entree_ref"] > v["stop_suggere"] > 0:
            v["apercu_taille"] = taille_position(eq, etat["capital"]["cash"], p["risque"]["risque_trade_pct"] * (0.5 if niveau == "RISQUE_DIVISE" else 1.0),
                                                 v["entree_ref"], v["stop_suggere"], p["risque"]["plafond_notionnel_pct"], cout_ordre_pct(p))
        res[cle] = v
    ordre = sorted((r for r in res.values() if r["verdict"] != "NO_TRADE"),
                   key=lambda r: (r["verdict"] != "LONG_OK", -(r["mesures"].get("rs_long") or 0.0), r["cle"]))
    return {"seances": {m: d.isoformat() for m, d in ctx["seances"].items()}, "niveau_disjoncteur": niveau,
            "jambe_discretionnaire_suspendue": etat["suspensions"]["discretionnaire"]["active"],
            "arret": etat["arret"]["actif"], "candidats": [r["cle"] for r in ordre],
            "a_recouper": [r["cle"] for r in ordre if r["verdict"] == "LONG_OK"],
            "verdicts": res, "version": VERSION}


def selftest() -> dict:
    """Vecteurs de contrôle : un écart signale un fichier corrompu ou mal recopié."""
    ok = []
    ok.append(("cœur chargé", isinstance(coeur().VERSION, str)))
    ok.append(("sma 3 sur 1..5", sma([1, 2, 3, 4, 5], 3) == 4.0))
    ok.append(("sma insuffisante", sma([1, 2], 3) is None))
    S = {"h": [10, 11, 13, 12.5, 14], "b": [8, 8.5, 10, 11, 11.5], "c": [9, 10, 12, 11.5, 13.5]}
    ok.append(("ATR de Wilder (n=3)", abs(atr(S, 3) - 2.388889) < 1e-6))
    t = taille_position(10000, 10000, 0.01, 50, 48, 0.20)
    ok.append(("taille bornée par le poids maximal", t["unites"] == 40 and t["limite"] == "notionnel"))
    t = taille_position(10000, 10000, 0.01, 50, 45, 0.20)
    ok.append(("taille bornée par le risque", t["unites"] == 20 and t["limite"] == "risque" and t["risque_eur"] == 100.0))
    pl = plan_sortie(100, 95, 10, DEFAUTS_POCHE["sortie"])
    ok.append(("plan de sortie 2 R, moitié", pl["tp1_prix"] == 110.0 and pl["tp1_unites"] == 5))
    ok.append(("stop jamais abaissé", maj_stop_cliquet(104, 100, True, 105, 1.0, DEFAUTS_POCHE["sortie"]) == 104))
    ok.append(("stop relevé après TP1", maj_stop_cliquet(95, 100, True, 112, 2.0, DEFAUTS_POCHE["sortie"]) == 106))
    ok.append(("stop inchangé avant TP1", maj_stop_cliquet(95, 100, False, 112, 2.0, DEFAUTS_POCHE["sortie"]) == 95))
    ok.append(("disjoncteur : risque divisé", niveau_disjoncteur("NORMAL", 0.09, DEFAUTS_POCHE) == "RISQUE_DIVISE"))
    ok.append(("disjoncteur : hystérésis", niveau_disjoncteur("RISQUE_DIVISE", 0.05, DEFAUTS_POCHE) == "RISQUE_DIVISE"
               and niveau_disjoncteur("RISQUE_DIVISE", 0.03, DEFAUTS_POCHE) == "NORMAL"))
    ok.append(("disjoncteur : gel collant", niveau_disjoncteur("GEL", 0.01, DEFAUTS_POCHE) == "GEL"))
    # Cycle comptable de bout en bout : entrée à 100, stop à 95, 10 titres, coûts 0,15 % par ordre.
    # Sortie au stop : produit 950 − 1 000 − 1,5 − 1,425 = −52,925 € soit −1,0585 R.
    p = charger_params({"capital_initial_eur": 10000, "indice_reference": "IDX",
                        "univers": {"A": {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": "t", "enveloppe": "PEA"}}})
    e = etat_vide(p)
    e["propositions"]["x"] = {"id": "x", "cle": "A", "jambe": "systematique", "theme": "t", "date_decision": "2026-01-02",
                              "date_entree_prevue": "2026-01-05", "expire_le": "2026-01-06", "entree_ref": 100.0,
                              "stop": 95.0, "unites": 10, "limite_achat": 101.0, "risque_eur": 50.0}
    pos, motif = ouvrir_position(e, "x", 100.0, "2026-01-05", p)
    appliquer_barre(e, "x", {"d": dt.date(2026, 1, 5), "o": 99.0, "h": 99.5, "b": 94.0, "c": 96.0}, 2.0, p)
    ok.append(("cycle comptable : stop à −1,0585 R, coûts inclus",
               motif is None and e["journal"][0]["R_net"] == -1.0585 and e["positions"] == {}
               and abs(e["capital"]["cash"] - (10000 - 52.925)) < 1e-6))
    ok.append(("empreinte canonique", coeur().empreinte({"b": 1, "a": [1, 2]}) == coeur().empreinte(json.loads('{"a":[1,2],"b":1}'))))
    return {"ok": all(x for _, x in ok), "controles": ok, "version": VERSION}


def _lire(chemin):
    if chemin in (None, "", "-"):
        return None
    with open(chemin, encoding="utf-8") as f:
        return json.load(f)


def _sortie_json(dossier, nom, obj):
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, nom), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def _refus(code, **contenu):
    print(json.dumps(contenu, ensure_ascii=False))
    raise SystemExit(code)


def _preparer(args, avec_etat=True):
    """Cœur vérifié, paramètres contrôlés, état vérifié. Renvoie (p, etat) ou lève SystemExit(code)."""
    charger_coeur(args.coeur, args.empreinte_coeur)
    prives = _lire(args.params)
    ctrl = coeur().controle_params(prives, args.empreinte_params)
    if not ctrl["conforme"]:
        _refus(2, erreur="paramètres refusés : " + ctrl["motif"], empreinte=ctrl["empreinte"])
    p = charger_params(prives)
    erreurs = valider_params(p)
    if erreurs:
        _refus(2, erreur="paramètres invalides", details=erreurs)
    etat = None
    if avec_etat:
        etat = _lire(args.etat)
        v = verifier_etat(etat)
        if not v["ok"]:
            _refus(4, erreur="état refusé", details=v["erreurs"])
    return p, etat


def _arguments(argv):
    ap = argparse.ArgumentParser(prog="poche_offensive")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def commun(a, etat=True):
        a.add_argument("--params", required=True)
        a.add_argument("--empreinte-params", required=True, help="empreinte attendue, recopiée de l'en-tête du prompt")
        a.add_argument("--empreinte-coeur", required=True, help="SHA-256 attendu de moteur_v3.py")
        a.add_argument("--coeur", help="chemin de moteur_v3.py (par défaut : à côté de ce fichier)")
        if etat:
            a.add_argument("--etat", required=True)

    def diagnostic(a):
        a.add_argument("--coeur", help="chemin de moteur_v3.py (par défaut : à côté de ce fichier)")
        a.add_argument("--empreinte-coeur", help="SHA-256 attendu de moteur_v3.py (facultatif pour un diagnostic)")

    sp.add_parser("selftest")
    diagnostic(sp.add_parser("version"))
    a = sp.add_parser("empreinte-params")
    a.add_argument("--params", required=True)
    a.add_argument("--attendue", required=True)
    diagnostic(a)
    a = sp.add_parser("etat-initial")
    commun(a, etat=False)
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("verifier-etat")
    a.add_argument("--etat", required=True)
    diagnostic(a)
    a = sp.add_parser("scan")
    commun(a)
    a.add_argument("--collecte", required=True)
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("valider-proposition")
    commun(a)
    a.add_argument("--collecte", required=True)
    a.add_argument("--proposition", required=True)
    a.add_argument("--sortie", required=True)
    return ap.parse_args(argv)


def _executer(x) -> int:
    if x.cmd == "selftest":
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if x.cmd == "version":
        _, h = charger_coeur(x.coeur, x.empreinte_coeur)
        with open(os.path.abspath(__file__), "rb") as f:
            moi = sha256_octets(f.read())
        print(json.dumps({"version": VERSION, "sha256_fichier": moi, "sha256_coeur": h, "version_coeur": coeur().VERSION}))
        return 0
    if x.cmd == "empreinte-params":
        charger_coeur(x.coeur, x.empreinte_coeur)
        r = coeur().controle_params(_lire(x.params), x.attendue)
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["conforme"] else 2
    if x.cmd == "verifier-etat":
        charger_coeur(x.coeur, x.empreinte_coeur)
        r = verifier_etat(_lire(x.etat))
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if x.cmd == "etat-initial":
        p, _ = _preparer(x, avec_etat=False)
        e = etat_vide(p)
        os.makedirs(x.sortie, exist_ok=True)
        coeur()._ecrire_journal(os.path.join(x.sortie, "etat_poche.json"), e)
        print(json.dumps({"empreinte_etat": e["empreinte"], "capital": e["capital"]["cash"]}, ensure_ascii=False))
        return 0
    p, etat = _preparer(x)
    collecte = _lire(x.collecte)
    if x.cmd == "scan":
        r = scan(p, etat, collecte)
        _sortie_json(x.sortie, "scan.json", r)
        print(json.dumps({"candidats": r["candidats"], "a_recouper": r["a_recouper"], "niveau_disjoncteur": r["niveau_disjoncteur"],
                          "verdicts": {k: v["verdict"] for k, v in r["verdicts"].items()}}, ensure_ascii=False))
        return 0
    ctx = contexte_depuis_collecte(collecte, p)
    series = series_depuis_collecte(collecte, p)
    r = valider_proposition(_lire(x.proposition), etat, ctx, p, series)
    _sortie_json(x.sortie, "validation.json", r)
    print(json.dumps({"valide": r["valide"], "id": r["id"], "rejets": [z["code"] for z in r["rejets"]],
                      "avertissements": [z["code"] for z in r["avertissements"]]}, ensure_ascii=False))
    return 0 if r["valide"] else 1


def main(argv=None) -> int:
    x = _arguments(argv)
    try:
        return _executer(x)
    except ErreurCoeur as e:
        print(json.dumps({"erreur": str(e)}, ensure_ascii=False))
        return 3
    except (ValueError, OSError) as e:      # JSON illisible, fichier absent, horodatage manquant ou mal formé
        print(json.dumps({"erreur": f"entrée illisible ou invalide : {e}"}, ensure_ascii=False))
        return 5


if __name__ == "__main__":
    sys.exit(main())
