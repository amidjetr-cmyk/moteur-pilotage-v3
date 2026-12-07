#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
poche_offensive.py — calcul déterministe de la « poche offensive » (Phase 1 : brique de calcul ; Phase 2 : exécution
quotidienne, journal, indicateurs et rapport ; Phase 3 : contrat de l'agent, faits sourcés, contre-passe, journal de processus).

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

Périmètre (Phases 1 à 5)
- Instruments en EUR, calendrier Euronext (XPAR) seulement : pas de change, pas d'autre place.
- Pas de renfort sur une position ouverte, pas de vente à découvert, pas de dérivés.
- Mode « papier » : les exécutions sont simulées (ouverture de séance, coûts inclus).
- Mode « reel » (Phase 5) : aucune exécution simulée et aucun ordre passé. L'utilisateur passe les ordres chez le courtier et
  les confirme avec le prix et les frais réels (decision CONFIRMER_ACHAT, CONFIRMER_VENTE, CONFIRMER_STOP) ; le moteur ne connaît
  que ce qui est confirmé, rappelle à chaque séance ce qui ne l'est pas, et compte comme violations les écarts au plan.
  L'état réel (schéma 0.4.0) ne se crée que par la commande passage-reel, qui vérifie les verrous d'activation (décision écrite,
  papier abouti, rétro-test non rejeté et calculé avec ces fichiers) ; le risque par trade est plafonné par palier (PALIERS_REEL)
  et un palier ne change que par une décision écrite quand sa mesure est remplie (PASSER_PALIER).
- Cours en prix, dividendes exclus (positions comme indice de référence : la comparaison reste cohérente).

Exécution quotidienne (evaluer)
- Une exécution fait avancer l'état séance par séance, comme le ferait un run par jour : un rattrapage de
  plusieurs séances donne exactement l'état des runs quotidiens manqués.
- Aucune transition d'état si une donnée d'une ligne détenue ou à exécuter est douteuse (barre absente, anomalie
  bloquante, clôture non recoupée par deux sources) : la séance n'est pas marquée traitée, une alerte est émise.
- Une séance déjà traitée n'est jamais rejouée (mode CONTROLE : rapport sans écriture d'état).

Contrat de l'agent (Phase 3 ; CONTRAT_AGENT.md)
- Faits sourcés : chaque fait de la collecte est une enveloppe {valeur, source, url, date_obs, extrait} ou « non fourni » ;
  seuls les faits valides alimentent la cascade, un fait refusé vaut un fait absent (NO_TRADE par défaut).
- Une proposition est remise dans un dossier {schema, proposition, faits} dont la thèse cite ses faits ([F1]) ; une contre-passe
  séparée (consignes et gabarit produits par gabarit-contre-passe) relit chaque fait et recommande de maintenir ou d'abandonner.
  Elle est liée au dossier exact par une empreinte et ne peut que bloquer ; « séparée » est une procédure de l'agent, que le code
  ne peut pas établir : il établit que la passe porte sur ce dossier, qu'elle est complète, et il compte combien de fois elle
  change la décision. Après un blocage, une seule chance par ligne et par séance.
- Le journal de processus de l'état (schéma 0.3.0) compte signaux, dossiers et issues (rejets compris) ; indicateurs_processus
  mesure la porte du papier, qui précède la Phase 5 (0 violation, 100 % d'invalidations valides, au moins 20 signaux), sans la juger.

Commandes
  selftest                  vecteurs de contrôle internes
  version                   version et empreintes (ce fichier, cœur)
  empreinte-params          contrôle de l'empreinte du bloc de paramètres
  empreinte-document        empreinte canonique d'un document JSON (état, rapport de rétro-test) pour la décision écrite du passage
  passage-reel              verrous d'activation du mode réel : crée l'état réel plat, ou liste les refus codés (jamais d'ordre)
  etat-initial              état scellé d'une poche papier vide (--seance : démarrage à la clôture de cette séance)
  verifier-etat             contrôle d'intégrité d'un état
  scan                      verdict de l'univers (cascade déterministe), sans appel à l'agent
  valider-proposition       validation d'une proposition de trade : rejets codés, ou taille et plan de sortie
  verifier-faits            contrôle des faits sourcés de la collecte ; lignes dont seuls les faits manquent (a_documenter)
  verifier-proposition      contrôle d'un dossier (puis de sa contre-passe) sans rien écrire dans l'état
  gabarit-contre-passe      consignes et gabarit de la contre-passe d'un dossier recevable
  enregistrer-proposition   dossier + contre-passe contrôlés, proposition retenue dans l'état (exécution simulée à l'ouverture
                            suivante) ; toute tentative, rejets compris, est journalisée
  evaluer                   exécution quotidienne : séances à traiter, évènements, indicateurs, ordres, rapport
  decision                  décision humaine datée : versement, retrait, levée de frein, violation, abandon, sortie ; en mode
                            réel : confirmation d'un achat, d'une vente, d'un stop natif, sortie non exécutée, passage de palier

Codes de sortie : 0 succès ; 1 refus métier (proposition ou dossier rejeté ou bloqué, fait refusé, décision refusée, état
invalide, selftest en échec ; enregistrer-proposition ne sort en 0 que si la proposition est retenue) ; 2 paramètres refusés
(empreinte, garde-fous, mode non géré) ; 3 empreinte du cœur refusée ; 4 état refusé ; 5 entrée illisible (JSON, fichier
absent, horodatage manquant) ; 6 données bloquantes : séance non traitée, état inchangé (hors alerte), rapport produit.

Bibliothèque : séries et indicateurs, verdict_setup, taille_position, plan_sortie, evaluer_barre, état scellé
(etat_vide, verifier_etat, sceller), cycle de vie d'une position (enregistrer_proposition, ouvrir_position,
appliquer_barre), freins (maj_garde_fous, lever_gel, lever_suspension, lever_arret, enregistrer_violation), kpi,
orchestration (determiner_mode, controler_donnees, rejouer_seance, evaluer, rapport) et contrat de l'agent
(controler_faits, controle_dossier, controle_contre_passe, traiter_dossier, gabarit_contre_passe, enregistrer_dossier,
indicateurs_processus, rendre_dossier). Toute fonction qui modifie l'état le fait en place : appeler sceller() avant de
l'écrire (evaluer et enregistrer_dossier travaillent sur une copie).
"""
from __future__ import annotations

import argparse
import bisect
import copy
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys
import types
import urllib.parse

sys.dont_write_bytecode = True

VERSION = "0.5.0-phase5"
SCHEMA_PARAMS = "params-poche-offensive"
SCHEMA_ETAT = "etat-poche-offensive"
# Une version de schéma par mode : l'état papier reste en 0.3.0 (inchangé), l'état réel est un autre document (0.4.0).
# majeure.mineure doivent coïncider avec celles du mode de l'état : un état d'une autre version est refusé.
VERSIONS_SCHEMA_ETAT = {"papier": "0.3.0", "reel": "0.4.0"}
VERSION_SCHEMA_ETAT = VERSIONS_SCHEMA_ETAT["papier"]
JOURNAL_MAX = 60
HISTORIQUE_MAX = 160                   # points hebdomadaires de valorisation (≈ 3 ans)
LIMITE_RATTRAPAGE = 20                 # séances rejouables en une exécution ; au-delà, revue manuelle
UNIVERS_MAX = 30
MARCHES_SUPPORTES = ("XPAR",)
SECTIONS = ("risque", "disjoncteurs", "signal", "stop", "sortie", "frais", "faits")
CLES_INSTRUMENT = {"marche", "devise", "type", "theme", "enveloppe", "indice", "sauts_valides", "exigences_cloture"}
CLES_EXIGENCES = {"sources_min", "primaire_requise", "tolerance"}
TYPES_INSTRUMENT = ("action", "etf")
ENVELOPPES = ("PEA", "CTO")
JAMBES = ("systematique", "discretionnaire")
NIVEAUX = ("NORMAL", "RISQUE_DIVISE", "GEL")
UN_JOUR = dt.timedelta(days=1)
# Hôte nommé (jamais une adresse IP), caractères d'URL usuels (ni espace, ni guillemet, ni chevron, ni accent),
# date ISO stricte (pas de forme « semaine » acceptée par certaines versions de Python), identifiants de faits.
HOTE = re.compile(r"(?=.{4,100}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,23}")
URL_CARS = re.compile(r"[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+")
DATE_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ID_FAIT = re.compile(r"F[0-9]{1,2}")
CITATION = re.compile(r"\[(F[0-9]{1,2})\]")
EMPREINTE_HEX = re.compile(r"[0-9a-f]{64}")

# Mode réel (Phase 5). Le moteur ne passe aucun ordre : l'utilisateur les passe au courtier et les confirme. Ces valeurs sont
# des garde-fous codés, donc non réglables par le bloc privé ; les modifier est une décision à écrire, pas un réglage.
PALIERS_REEL = {1: 0.005, 2: 0.0075, 3: 0.01}   # risque maximal par trade (part de la poche) de chaque palier
PAPIER_SEANCES_MIN = 40                         # séances scannées en papier avant le passage au réel (≈ 8 semaines)
PALIER_TRADES_MIN = 30                          # trades réels clos avant de mesurer le palier suivant
TOLERANCE_PRIX_PCT = 0.001                      # écart de prix toléré (pas de cotation) : 0,1 % du niveau comparé
ECARTS_MAX = 40                                 # derniers écarts d'exécution conservés
CONFIRMATIONS_MAX = 80                          # dernières confirmations conservées (pistes d'audit)
SCHEMA_RAPPORT_RETROTEST = "rapport-retrotest"
VERDICTS_RETROTEST = ("REJETEE", "NON_CONCLUANT", "NON_REJETEE")
CLES_REEL = {"palier", "plafond_poche_eur", "decision"}
CLES_DECISION_REEL = {"date", "texte", "etat_papier", "retrotest"}
TEXTE_DECISION_MIN = 20                         # une décision écrite tient en une phrase au moins

# Paramètres génériques. Le bloc privé (params.json) les surcharge ; valider_params() refuse les valeurs
# au-delà des garde-fous codés ici. Les seuils de drawdown sont des grandeurs positives (0,08 = −8 %).
DEFAUTS_POCHE = {
    "schema": SCHEMA_PARAMS,
    "mode": "papier",                       # "papier" | "reel"
    "reel": None,                           # bloc du mode réel : {palier, plafond_poche_eur, decision{date, texte, etat_papier, retrotest}}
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
    "faits": {
        "fraicheur_resultats_jours": 14,    # date des prochains résultats : lue il y a 14 jours au plus
        "fraicheur_historique_jours": 180,  # mouvements passés des jours de résultats
        "fraicheur_these_jours": 5,         # faits d'un dossier (actualité, catalyseur) : lus il y a 5 jours au plus
        "hotes_autorises": [],              # suffixes de domaine acceptés pour les liens ; vide : tout hôte https
    },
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


def _est_nombre(x) -> bool:
    """Nombre JSON fini : ni booléen, ni texte (contrairement à _flottant, qui tolère « 12,5 » écrit en texte)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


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


def _est_date_iso(x) -> bool:
    if not isinstance(x, str) or not DATE_ISO.fullmatch(x):
        return False
    try:
        dt.date.fromisoformat(x)
    except ValueError:
        return False
    return True


def _erreurs_reel(p: dict) -> list:
    """Bloc `reel` d'un paramétrage en mode « reel » : palier, plafond en euros et décision écrite (date, texte, empreintes de
    l'état papier et du rapport de rétro-test sur lesquels elle s'appuie). Le risque par trade ne dépasse pas celui du palier."""
    reel = p.get("reel")
    if not isinstance(reel, dict):
        return ["reel : bloc requis en mode « reel » (palier, plafond_poche_eur, decision)"]
    err = [f"reel.{k} : clé inconnue" for k in sorted(set(reel) - CLES_REEL)]
    palier = reel.get("palier")
    palier_ok = isinstance(palier, int) and not isinstance(palier, bool) and palier in PALIERS_REEL
    if not palier_ok:
        err.append("reel.palier : " + ", ".join(str(k) for k in PALIERS_REEL) + " attendu")
    plafond = reel.get("plafond_poche_eur")
    if not (_est_nombre(plafond) and 0 < plafond <= 1e9):
        err.append("reel.plafond_poche_eur : nombre positif attendu (euros)")
    elif _est_nombre(p.get("capital_initial_eur")) and p["capital_initial_eur"] > plafond:
        err.append("reel.plafond_poche_eur : au moins égal à capital_initial_eur")
    dec = reel.get("decision")
    if not isinstance(dec, dict):
        err.append("reel.decision : objet attendu (date, texte, etat_papier, retrotest)")
    else:
        err.extend(f"reel.decision.{k} : clé inconnue" for k in sorted(set(dec) - CLES_DECISION_REEL))
        if not _est_date_iso(dec.get("date")):
            err.append("reel.decision.date : AAAA-MM-JJ attendu")
        texte = dec.get("texte")
        if not (isinstance(texte, str) and TEXTE_DECISION_MIN <= len(texte.strip()) <= 600):
            err.append(f"reel.decision.texte : décision écrite de {TEXTE_DECISION_MIN} à 600 caractères")
        for k in ("etat_papier", "retrotest"):
            if not (isinstance(dec.get(k), str) and EMPREINTE_HEX.fullmatch(dec[k])):
                err.append(f"reel.decision.{k} : empreinte SHA-256 (64 caractères hexadécimaux en minuscules) attendue")
    risque = p.get("risque")
    rt = risque.get("risque_trade_pct") if isinstance(risque, dict) else None
    if palier_ok and _est_nombre(rt) and rt > PALIERS_REEL[palier] + 1e-12:
        err.append(f"risque.risque_trade_pct : {PALIERS_REEL[palier]} au plus au palier {palier} (reçu {rt})")
    return err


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
    if p.get("mode") == "reel":
        err.extend(_erreurs_reel(p))
    elif p.get("reel") is not None:
        err.append("reel : bloc réservé au mode « reel » (le mode papier n'en a pas)")
    num("capital_initial_eur", p.get("capital_initial_eur"), 0, 1e9, lo_exclu=True)
    # La comparaison à l'indice (critère d'arrêt « revue si sous l'indice après 12 mois ») exige un indice nommé.
    if not isinstance(p.get("indice_reference"), str) or not p["indice_reference"].strip():
        err.append("indice_reference : clé de la série de l'indice de référence requise")
    univers = p.get("univers")
    if not isinstance(univers, dict) or not univers:
        err.append("univers : au moins une valeur")
        univers = {}
    if len(univers) > UNIVERS_MAX:
        err.append(f"univers : {UNIVERS_MAX} valeurs au plus ({len(univers)})")
    for cle, u in sorted(univers.items()):
        if not 0 < len(cle) <= 30:
            err.append(f"univers.{cle[:30]} : clé de 30 caractères au plus (elle figure dans le journal de processus)")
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
    fa = p.get("faits", {})
    num("faits.fraicheur_resultats_jours", fa.get("fraicheur_resultats_jours"), 1, 30, entier=True)
    num("faits.fraicheur_historique_jours", fa.get("fraicheur_historique_jours"), 1, 365, entier=True)
    num("faits.fraicheur_these_jours", fa.get("fraicheur_these_jours"), 1, 14, entier=True)
    hotes = fa.get("hotes_autorises")
    if not (isinstance(hotes, list) and len(hotes) <= 50 and all(isinstance(x, str) and HOTE.fullmatch(x) for x in hotes)):
        err.append("faits.hotes_autorises : 50 domaines au plus, en minuscules (par exemple « euronext.com »)")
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
    # Une séance sans barre fausse les fenêtres des indicateurs et le rejeu des positions : bloquant sur la fenêtre récente.
    if controle_seance and n:
        seuil = S["d"][max(0, n - fenetre)]
        presentes, d, manque = set(S["d"]), S["d"][0], []
        while d <= S["d"][-1]:
            if d not in presentes and coeur().est_seance(d, S["marche"]):
                manque.append(d)
            d += UN_JOUR
        if manque:
            anom("BARRE_MANQUANTE", f"{len(manque)} séance(s) sans barre : " + ", ".join(x.isoformat() for x in manque[:5])
                 + (", …" if len(manque) > 5 else ""), bloquant=any(x >= seuil for x in manque))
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
        ev.append({"type": "STOP_RELEVE", "detail": f"{_arrondi(pos['stop'])} → {_arrondi(nouveau)}",
                   "ancien": pos["stop"], "nouveau": _arrondi(nouveau)})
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

CHAMPS_COMPTEURS = ("n", "gagnants", "perdants", "somme_r", "somme_r2", "gains_r", "pertes_r")

# Journal de processus : ce que l'agent a produit, mesuré par le code (signaux vus, dossiers soumis, issue de chacun).
# Les compteurs ne sont jamais purgés ; les listes ne gardent que les derniers éléments.
SIGNAUX_MAX = 60
TENTATIVES_MAX = 60
PORTE_SIGNAUX_MIN = 20                 # porte du papier (avant la Phase 5) : au moins 20 signaux journalisés
COMPTEURS_PROCESSUS = ("jours_scannes", "signaux", "dossiers", "enregistres", "rejets_contrat", "rejets_moteur",
                       "bloques_contre_passe", "sans_invalidation", "passes", "passes_sur_valides", "passes_decisives",
                       "faits_verifies", "faits_confirmes", "faits_divergents", "faits_non_verifies")
ISSUES = ("ENREGISTREE", "REJETEE_CONTRAT", "REJETEE_MOTEUR", "BLOQUEE_CONTRE_PASSE")
CHAMPS_SIGNAL = ("seance", "cle", "entree_ref", "stop_suggere", "suite")
CHAMPS_TENTATIVE = ("id", "seance", "cle", "jambe", "issue", "codes", "empreinte_dossier", "recommandation", "faits",
                    "faits_confirmes", "faits_divergents", "faits_non_verifies", "proposition")


def processus_vide() -> dict:
    return {"signaux": [], "tentatives": [], "derniere_scan": None, "compteurs": {k: 0 for k in COMPTEURS_PROCESSUS}}


def _compteurs_vides() -> dict:
    base = {"n": 0, "gagnants": 0, "perdants": 0, "somme_r": 0.0, "somme_r2": 0.0, "gains_r": 0.0, "pertes_r": 0.0}
    return {**base, "par_jambe": {j: dict(base) for j in JAMBES}}


def sceller(etat: dict) -> dict:
    """À appeler après toute modification, avant d'écrire l'état."""
    etat["empreinte"] = coeur().empreinte(etat)
    return etat


def etat_vide(p: dict, seance=None) -> dict:
    """État d'une poche neuve. `seance` : le démarrage est la clôture de cette séance ; la première exécution
    rejoue les séances suivantes. Sans elle, la première exécution ne traite que sa séance cible."""
    cap = float(p["capital_initial_eur"])
    e = {"schema": SCHEMA_ETAT, "version_schema": VERSIONS_SCHEMA_ETAT.get(p["mode"], VERSION_SCHEMA_ETAT), "run_seq": 0,
         "derniere_seance": _iso(_date(seance)) if seance else None, "mode": p["mode"],
         "capital": {"initial": cap, "verse_total": 0.0, "cash": cap, "hwm": cap, "hwm_date": None},
         "positions": {}, "propositions": {}, "journal": [], "compteurs": _compteurs_vides(),
         "disjoncteur": {"niveau": "NORMAL", "depuis": None},
         "suspensions": {"discretionnaire": {"active": False, "depuis": None, "r_ref": 0.0}},
         "arret": {"actif": False, "motifs": [], "depuis": None, "base": {"n": 0, "somme_r": 0.0, "date": None}},
         "violations": [], "revues": [], "evenements": [], "journal_runs": [], "historique": [],
         "stats": {"dd_max": 0.0, "dd_max_date": None}, "suivi": {"revue_12m_k": 0, "revues_12m": []},
         "processus": processus_vide()}
    return sceller(e)


POS_CHAMPS = ("id", "cle", "jambe", "theme", "date_entree", "entree", "unites", "unites_init", "stop_initial", "stop",
              "R_unitaire", "tp1_prix", "tp1_unites", "tp1_pris", "sessions", "dernier_cours", "ordre_sortie",
              "couts_entree", "produit_brut", "couts_sortie", "derniere_raison")
PROP_CHAMPS = ("id", "cle", "jambe", "theme", "date_decision", "date_entree_prevue", "expire_le", "entree_ref",
               "stop", "unites", "limite_achat", "risque_eur", "niveau")
# Position réelle : stop natif (niveau de l'ordre posé chez le courtier, confirmé par l'utilisateur), date de la violation
# « stop natif absent » (une fois par position) et sorties signalées par le moteur, non encore confirmées. Les `unites`
# d'une position réelle sont celles du plan (le moteur a déjà décompté ses sorties signalées) ; les titres détenus sont
# les `unites` plus les titres des sorties à confirmer.
POS_CHAMPS_REEL = ("stop_natif", "stop_natif_alerte", "a_confirmer")
CHAMPS_SIGNAL_SORTIE = ("seance", "raison", "unites", "prix")
CHAMPS_REEL = ("origine", "palier", "execution", "sorties_hors_signal", "confirmations")
CHAMPS_ORIGINE = ("date", "seance", "decision_empreinte", "texte", "etat_papier", "retrotest", "verdict", "coeur",
                  "poche_offensive", "jours_papier")


def unites_detenues(pos: dict) -> int:
    """Titres que l'utilisateur détient encore selon ses confirmations : les `unites` du plan, plus celles dont le moteur
    a signalé la vente sans que l'utilisateur l'ait confirmée. Une position papier n'a pas de sortie à confirmer."""
    return pos["unites"] + sum(x["unites"] for x in pos.get("a_confirmer") or ())


def _erreurs_processus(pr: dict) -> list:
    """Structure du journal de processus : compteurs entiers, listes bornées, champs des entrées."""
    err = []
    if any(k not in pr for k in ("signaux", "tentatives", "derniere_scan", "compteurs")):
        return ["processus : champs signaux, tentatives, derniere_scan, compteurs attendus"]
    c = pr["compteurs"]
    if not isinstance(c, dict) or any(not isinstance(c.get(k), int) or isinstance(c.get(k), bool) or c[k] < 0
                                      for k in COMPTEURS_PROCESSUS):
        err.append("processus.compteurs : entiers positifs ou nuls attendus (" + ", ".join(COMPTEURS_PROCESSUS) + ")")
    for nom, champs, mx in (("signaux", CHAMPS_SIGNAL, SIGNAUX_MAX), ("tentatives", CHAMPS_TENTATIVE, TENTATIVES_MAX)):
        liste = pr[nom]
        if not isinstance(liste, list) or len(liste) > mx:
            err.append(f"processus.{nom} : liste de {mx} éléments au plus attendue")
        elif any(not isinstance(x, dict) or any(k not in x for k in champs) for x in liste):
            err.append(f"processus.{nom} : champs {', '.join(champs)} attendus")
        elif nom == "tentatives" and any(x["issue"] not in ISSUES for x in liste):
            err.append("processus.tentatives : issue inconnue")
    return err


def _entier(x, minimum=0) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and x >= minimum


def _erreurs_reel_etat(etat: dict) -> list:
    """Section `reel` d'un état en mode « reel » : origine du passage, palier et sa base de mesure, statistiques d'exécution,
    pistes d'audit des confirmations."""
    r = etat.get("reel")
    if not isinstance(r, dict) or any(k not in r for k in CHAMPS_REEL):
        return ["reel : champs " + ", ".join(CHAMPS_REEL) + " attendus"]
    err = []
    if not isinstance(r["origine"], dict) or any(k not in r["origine"] for k in CHAMPS_ORIGINE):
        err.append("reel.origine : champs " + ", ".join(CHAMPS_ORIGINE) + " attendus")
    pal = r["palier"]
    base = pal.get("base") if isinstance(pal, dict) else None
    if not (isinstance(pal, dict) and _entier(pal.get("numero")) and pal["numero"] in PALIERS_REEL and _est_date_iso(pal.get("depuis"))
            and _est_nombre(pal.get("dd_max")) and isinstance(base, dict) and _entier(base.get("n"))
            and _est_nombre(base.get("somme_r")) and _est_date_iso(base.get("date"))):
        err.append("reel.palier : champs numero (1 à 3), depuis, dd_max, base{n, somme_r, date} attendus")
    ex = r["execution"]
    if not (isinstance(ex, dict) and isinstance(ex.get("ecarts"), list) and len(ex["ecarts"]) <= ECARTS_MAX
            and all(isinstance(ex.get(k), dict) and _entier(ex[k].get("n")) and _est_nombre(ex[k].get("somme_ecart_r"))
                    for k in ("entrees", "sorties"))):
        err.append(f"reel.execution : entrees{{n, somme_ecart_r}}, sorties{{n, somme_ecart_r}}, ecarts ({ECARTS_MAX} au plus) attendus")
    if not _entier(r["sorties_hors_signal"]):
        err.append("reel.sorties_hors_signal : entier positif ou nul attendu")
    if not isinstance(r["confirmations"], list) or len(r["confirmations"]) > CONFIRMATIONS_MAX:
        err.append(f"reel.confirmations : liste de {CONFIRMATIONS_MAX} éléments au plus attendue")
    return err


def _erreurs_position_reelle(pid: str, pos: dict) -> list:
    """Champs propres à une position réelle : stop natif, alerte, sorties à confirmer ; titres détenus ≥ 1."""
    err = []
    sn = pos["stop_natif"]
    if sn is not None and not (_est_nombre(sn) and sn > 0):
        err.append(f"position {pid} : stop natif : nombre positif ou null attendu")
    if pos["stop_natif_alerte"] is not None and not _est_date_iso(pos["stop_natif_alerte"]):
        err.append(f"position {pid} : stop_natif_alerte : date AAAA-MM-JJ ou null attendu")
    sig = pos["a_confirmer"]
    if not isinstance(sig, list) or any(not isinstance(x, dict) or any(k not in x for k in CHAMPS_SIGNAL_SORTIE)
                                       or not _entier(x["unites"], 1) or not _est_nombre(x["prix"]) for x in sig):
        err.append(f"position {pid} : sorties à confirmer : liste d'objets {', '.join(CHAMPS_SIGNAL_SORTIE)} attendue")
    elif _entier(pos["unites"]) and pos["unites"] + sum(x["unites"] for x in sig) < 1:
        err.append(f"position {pid} : aucun titre détenu (une position soldée est clôturée)")
    return err


def verifier_etat(etat) -> dict:
    """Intégrité d'un état : structure, sceau, invariants (pas de levier, un stop ne descend jamais)."""
    if not isinstance(etat, dict):
        return {"ok": False, "erreurs": ["état : objet attendu"]}
    erreurs = []
    if etat.get("schema") != SCHEMA_ETAT:
        erreurs.append(f"schema : {SCHEMA_ETAT!r} attendu")
    mode = etat.get("mode")
    attendue = VERSIONS_SCHEMA_ETAT.get(mode) if isinstance(mode, str) else None
    if attendue is None:
        erreurs.append("mode : « papier » ou « reel » attendu")
    elif str(etat.get("version_schema", "")).split(".")[:2] != attendue.split(".")[:2]:
        erreurs.append(f"version_schema incompatible : {etat.get('version_schema')!r} (attendu {attendue})")
    if etat.get("empreinte") != coeur().empreinte(etat):
        erreurs.append("empreinte différente du contenu (état modifié ou mal recopié)")
    for k in ("capital", "positions", "propositions", "compteurs", "disjoncteur", "suspensions", "arret", "stats", "suivi", "processus"):
        if not isinstance(etat.get(k), dict):
            erreurs.append(f"{k} : objet attendu")
    for k in ("journal", "violations", "revues", "evenements", "journal_runs", "historique"):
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
    if any(k not in c for k in CHAMPS_COMPTEURS) or not isinstance(c.get("par_jambe"), dict) \
            or any(not isinstance(c["par_jambe"].get(j), dict) or any(k not in c["par_jambe"][j] for k in CHAMPS_COMPTEURS) for j in JAMBES):
        erreurs.append("compteurs : champs manquants")
    if etat["disjoncteur"].get("niveau") not in NIVEAUX:
        erreurs.append("disjoncteur.niveau inconnu")
    if any(k not in etat["stats"] for k in ("dd_max", "dd_max_date")):
        erreurs.append("stats : champs dd_max, dd_max_date attendus")
    if "revue_12m_k" not in etat["suivi"] or not isinstance(etat["suivi"].get("revues_12m"), list):
        erreurs.append("suivi : champs revue_12m_k, revues_12m attendus")
    erreurs.extend(_erreurs_processus(etat["processus"]))
    if mode == "reel":
        erreurs.extend(_erreurs_reel_etat(etat))
    elif "reel" in etat:
        erreurs.append("reel : section réservée à un état en mode « reel »")
    if len(etat["historique"]) > HISTORIQUE_MAX:
        erreurs.append(f"historique : {HISTORIQUE_MAX} points au plus")
    if any(not isinstance(x, dict) or any(k not in x for k in ("d", "eq", "verse", "idx")) for x in etat["historique"]):
        erreurs.append("historique : points {d, eq, verse, idx} attendus")
    if erreurs:
        return {"ok": False, "erreurs": erreurs}
    reel = mode == "reel"
    for pid, pos in sorted(etat["positions"].items()):
        if not isinstance(pos, dict) or any(k not in pos for k in POS_CHAMPS + (POS_CHAMPS_REEL if reel else ())):
            erreurs.append(f"position {pid} : champs manquants")
            continue
        if pos["id"] != pid:
            erreurs.append(f"position {pid} : identifiant incohérent")
        if not _entier(pos["unites"], 0 if reel else 1):
            erreurs.append(f"position {pid} : unités entières ≥ {0 if reel else 1} attendues")
        if reel:
            erreurs.extend(_erreurs_position_reelle(pid, pos))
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
    return etat["capital"]["cash"] + sum(unites_detenues(pos) * pos.get("dernier_cours", pos["entree"])
                                          for pos in etat["positions"].values())


def risque_ouvert(etat: dict, jambe=None) -> float:
    """Risque engagé : titres détenus × (entrée − stop courant), sans valeur négative (profit verrouillé)."""
    return sum(unites_detenues(pos) * max(0.0, pos["entree"] - pos["stop"])
               for pos in etat["positions"].values() if jambe in (None, pos["jambe"]))


def kpi(compteurs: dict) -> dict:
    """Indicateurs en R (multiples du risque initial). Le taux de réussite n'a de sens qu'avec le payoff.

    `erreur_type_r` est l'erreur-type de l'espérance (écart-type empirique ÷ √n) : avec un écart-type voisin de
    1,5 R, elle vaut ≈ 0,27 R à 30 trades et ≈ 0,15 R à 100. Tant que |espérance| < 2 erreurs-types, le signe de
    l'espérance n'est pas établi (`significatif` faux). `trades_pour_erreur_0_1` : taille d'échantillon à
    atteindre, à dispersion constante, pour que l'erreur-type tombe à 0,1 R."""
    n = compteurs["n"]
    gm = compteurs["gains_r"] / compteurs["gagnants"] if compteurs["gagnants"] else None
    pm = compteurs["pertes_r"] / compteurs["perdants"] if compteurs["perdants"] else None
    esp = compteurs["somme_r"] / n if n else None
    sigma = se = t = None
    if n >= 2:
        var = (compteurs["somme_r2"] - n * esp * esp) / (n - 1)
        sigma = math.sqrt(max(0.0, var))
        se = sigma / math.sqrt(n)
        t = esp / se if se > 1e-12 else None
    return {"n": n, "taux_reussite": _arrondi(compteurs["gagnants"] / n, 4) if n else None,
            "gain_moyen_r": _arrondi(gm, 4), "perte_moyenne_r": _arrondi(pm, 4),
            "payoff": _arrondi(gm / pm, 4) if gm is not None and pm else None,
            "profit_factor": _arrondi(compteurs["gains_r"] / compteurs["pertes_r"], 4) if compteurs["pertes_r"] else None,
            "esperance_r": _arrondi(esp, 4), "total_r": _arrondi(compteurs["somme_r"], 4),
            "ecart_type_r": _arrondi(sigma, 4), "erreur_type_r": _arrondi(se, 4), "t": _arrondi(t, 2),
            "significatif": bool(t is not None and abs(t) >= 2),
            "trades_pour_erreur_0_1": math.ceil(round((sigma / 0.1) ** 2, 9)) if sigma else None}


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
    # Niveau du disjoncteur à l'enregistrement : une proposition dimensionnée en régime normal n'est pas exécutée
    # si la poche passe en risque divisé avant son exécution (evaluer l'annule).
    rec["niveau"] = niveau_disjoncteur(etat["disjoncteur"]["niveau"], drawdown_poche(etat), p)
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
    """Si la position est soldée : trade au journal (R net de coûts) et dans les compteurs. Renvoie l'enregistrement.
    Une position réelle n'est soldée que lorsque l'utilisateur a confirmé toutes les sorties signalées."""
    pos = etat["positions"][pos_id]
    if unites_detenues(pos) > 0:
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
        cible["somme_r2"] = _arrondi(cible["somme_r2"] + rec["R_net"] ** 2, 6)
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


def violations_du_mois(etat: dict, date) -> list:
    """Violations du mois civil de `date`, postérieures à la dernière levée d'arrêt."""
    jour = _date(date)
    base = etat["arret"]["base"]
    depuis = _date(base["date"]) if base["date"] else None
    return [v for v in etat["violations"]
            if _date(v["date"]).strftime("%Y-%m") == jour.strftime("%Y-%m") and (depuis is None or _date(v["date"]) > depuis)]


def arret_poche(etat: dict, p: dict, date) -> dict:
    """Critères d'arrêt écrits à l'avance : espérance nette < 0 après arret_min_trades trades clos,
    ou arret_violations_mois violations de contraintes dans le mois civil (depuis la dernière levée)."""
    d, motifs = p["disjoncteurs"], []
    base, c = etat["arret"]["base"], etat["compteurs"]
    n, somme = c["n"] - base["n"], c["somme_r"] - base["somme_r"]
    if n >= d["arret_min_trades"] and somme / n < 0:
        motifs.append(f"espérance nette {somme / n:+.3f} R < 0 après {n} trades")
    ce_mois = violations_du_mois(etat, date)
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
    st = etat.setdefault("stats", {"dd_max": 0.0, "dd_max_date": None})
    if dd > st["dd_max"]:
        st["dd_max"], st["dd_max_date"] = _arrondi(dd), jour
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


def controle_cloture(ctx: dict, cle: str, seance: dt.date, u: dict, cloture_serie) -> tuple:
    """Règle unique : la clôture d'une ligne doit être recoupée par au moins deux sources (davantage si l'univers
    l'exige), puis concorder avec celle de la série (`cloture_serie`, None si la série n'a pas la barre).
    Renvoie (code, détail) ; code None si tout est en ordre. Appliquée à l'identique par le validateur de
    propositions et par le contrôle quotidien des données."""
    c, nature = coeur(), u["type"]
    exig = {"sources_min": 2, **(u.get("exigences_cloture") or {})}
    q = c.valider_observations(ctx["observations"], cle, seance, nature, None, 0, exig)
    if not c.qualite_suffit_pour_transition(q):
        return "CLOTURE_NON_RECOUPEE", f"qualité {q['qualite']}" + (f" ; {q['recoupement_insuffisant']}" if q.get("recoupement_insuffisant") else "")
    if cloture_serie is not None:
        ecart = abs(cloture_serie / q["valeur"] - 1)
        if ecart > exig.get("tolerance", c.TOLERANCE.get(nature, 0.003)) + 1e-12:
            return "DIVERGENCE_SERIE", f"clôture de la série {cloture_serie} contre {q['valeur']} recoupée ({ecart:.2%})"
    return None, ""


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
    # Les limites (lignes, budget, taille) se calculent sur un état à jour : evaluer d'abord, proposer ensuite.
    if etat.get("derniere_seance") and _date(etat["derniere_seance"]) != seance:
        rej("ETAT_NON_A_JOUR", f"état arrêté à la séance du {etat['derniere_seance']}, décision sur celle du "
                               f"{seance.isoformat()} : exécuter evaluer sur cette séance d'abord")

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
    code_cloture, detail_cloture = controle_cloture(ctx, cle, seance, u, S["c"][-1])
    if code_cloture:
        rej(code_cloture, detail_cloture)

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
# 8b. Faits sourcés (« non fourni » plutôt qu'inventer)
# ════════════════════════════════════════════════════════════════════════════
# L'agent ne fournit aucun fait « nu » : chaque fait est une enveloppe {valeur, source, url, date_obs, extrait} ou la
# mention explicite « non fourni ». Seuls les faits valides alimentent la cascade ; un fait refusé vaut un fait absent
# (NO_TRADE par défaut) et reste visible (scan, rapport). Le code contrôle la forme, le lien, la date et la fraîcheur.
# Il ne peut pas contrôler que l'extrait dit ce que la valeur affirme : c'est le rôle de la contre-passe, qui relit
# la source séparément (§ 9b), puis de l'utilisateur, qui a le lien et l'extrait sous les yeux.

NON_FOURNI = "non fourni"
CHAMPS_FAIT = ("valeur", "source", "url", "date_obs", "extrait")
FAITS_CASCADE = {"prochains_resultats": "fraicheur_resultats_jours", "mouvements_resultats_pct": "fraicheur_historique_jours"}


def _texte(v, mx):
    """Texte non vide de `mx` caractères au plus (espaces de bord retirés), sinon None."""
    return v.strip() if isinstance(v, str) and 0 < len(v.strip()) <= mx else None


def _date_stricte(x) -> dt.date:
    """AAAA-MM-JJ et rien d'autre (ValueError sinon) : le résultat ne dépend pas de la version de Python."""
    if not isinstance(x, str) or not DATE_ISO.fullmatch(x):
        raise ValueError("AAAA-MM-JJ attendu")
    return dt.date.fromisoformat(x)


def _date_saisie(x) -> dt.date:
    """Date donnée par l'utilisateur (décision, séance de départ) : un objet date, ou AAAA-MM-JJ strict (ValueError sinon).
    Les formes que seules certaines versions de Python acceptent (« 20261207 », « 2026-W49-1 ») sont refusées partout."""
    return _date(x) if isinstance(x, dt.date) else _date_stricte(x)


def _valeur_date(v):
    return _date_stricte(v).isoformat()


def _valeur_mouvements(v):
    """Mouvements du jour des résultats passés, en fractions du cours (0,08 = 8 %) : de 1 à 12 nombres."""
    if not (isinstance(v, list) and 1 <= len(v) <= 12):
        raise ValueError("liste de 1 à 12 nombres attendue (fractions du cours : 0,08 = 8 %)")
    if not all(_est_nombre(x) for x in v):
        raise ValueError("nombres finis attendus (ni texte, ni booléen)")
    return [float(x) for x in v]


def _valeur_texte(v):
    t = _texte(v, 300)
    if t is None:
        raise ValueError("texte de 300 caractères au plus attendu")
    return t


def controle_lien(url, hotes=()) -> tuple:
    """(code, détail), code None si le lien est acceptable : https, nom de domaine (ni adresse IP, ni identifiants, ni
    port), caractères d'URL usuels (rien qui puisse sortir d'une ligne de rapport) et, si la liste `hotes` est
    renseignée, domaine autorisé. Aucun accès réseau : le lien n'est pas ouvert."""
    if not isinstance(url, str) or not 0 < len(url) <= 200 or not URL_CARS.fullmatch(url):
        return "FAIT_URL_INVALIDE", "lien : 200 caractères au plus, caractères d'URL usuels (ni espace, ni guillemet, ni accent)"
    try:
        s = urllib.parse.urlsplit(url)
    except ValueError:
        return "FAIT_URL_INVALIDE", "lien illisible"
    hote = s.netloc.lower()
    if s.scheme != "https" or not HOTE.fullmatch(hote):
        return "FAIT_URL_INVALIDE", "lien : https et nom de domaine exigés (ni adresse IP, ni identifiants, ni port)"
    if hotes and not any(hote == h or hote.endswith("." + h) for h in hotes):
        return "FAIT_HOTE_NON_AUTORISE", f"{hote} : domaine hors de la liste autorisée"
    return None, ""


def controle_fait(fait, jour: dt.date, fraicheur: int, hotes, valeur) -> tuple:
    """Enveloppe d'un fait → (fait normalisé | None, [(code, détail)]). `valeur` normalise la valeur ou lève ValueError.
    Fraîcheur : `date_obs` (jour de lecture de la source) ne dépasse pas `jour` et date de `fraicheur` jours au plus."""
    if not isinstance(fait, dict):
        return None, [("FAIT_FORMAT", "enveloppe attendue : objet {valeur, source, url, date_obs, extrait}, ou « non fourni »")]
    err = []
    inconnus = sorted(str(k) for k in set(fait) - set(CHAMPS_FAIT))
    if inconnus:
        err.append(("FAIT_FORMAT", "champs inconnus : " + ", ".join(inconnus)))
    val = None
    if "valeur" not in fait:
        err.append(("FAIT_VALEUR", "valeur absente"))
    else:
        try:
            val = valeur(fait["valeur"])
        except ValueError as e:
            err.append(("FAIT_VALEUR", str(e)))
    src = _texte(fait.get("source"), 80)
    if src is None:
        err.append(("FAIT_SOURCE_MANQUANTE", "source : nom de la source attendu (80 caractères au plus)"))
    code, detail = controle_lien(fait.get("url"), hotes)
    if code:
        err.append((code, detail))
    d = None
    try:
        d = _date_stricte(fait.get("date_obs"))
    except ValueError:
        err.append(("FAIT_DATE_INVALIDE", "date_obs : AAAA-MM-JJ attendu (jour de lecture de la source)"))
    if d is not None:
        age = (jour - d).days
        if age < 0:
            err.append(("FAIT_DATE_FUTURE", f"date_obs {d.isoformat()} postérieure au jour du run ({jour.isoformat()})"))
        elif age > fraicheur:
            err.append(("FAIT_PERIME", f"lu il y a {age} jours (au plus {fraicheur})"))
    ext = _texte(fait.get("extrait"), 300)
    if ext is None:
        err.append(("FAIT_EXTRAIT_MANQUANT", "extrait : citation de la source attendue (300 caractères au plus)"))
    if err:
        return None, err
    return {"valeur": val, "source": src, "url": fait["url"], "date_obs": d.isoformat(), "extrait": ext}, []


def est_non_fourni(v) -> bool:
    return isinstance(v, str) and v.strip().casefold() == NON_FOURNI


def controler_faits(brut, p: dict, maintenant) -> dict:
    """Contrôle les faits de la collecte ({ligne: {champ: enveloppe | « non fourni »}}).
    Renvoie `valides` ({ligne: {champ: valeur}}, la seule chose que lit la cascade), `sources` (enveloppes normalisées),
    `statuts` ({ligne: {champ: VALIDE | NON_FOURNI | REFUSE | ABSENT}} ; ABSENT ne concerne que les actions) et `refus`."""
    fa, univers = p["faits"], p["univers"]
    jour = maintenant.astimezone(coeur().PARIS).date()
    valides, sources, statuts, refus = {}, {}, {}, []

    def refuser(cle, champ, erreurs):
        refus.append({"cle": cle, "champ": champ, "codes": [c for c, _ in erreurs], "detail": " ; ".join(d for _, d in erreurs)})

    brut = brut or {}
    if not isinstance(brut, dict):
        refuser("", "", [("FAIT_FORMAT", "faits : objet {ligne: {champ: enveloppe}} attendu")])
        brut = {}
    for cle in sorted(str(k) for k in brut if k not in univers):
        refuser(cle, "", [("FAIT_LIGNE_INCONNUE", "ligne absente de l'univers")])
    for cle in sorted(univers):
        champs, statuts[cle] = brut.get(cle), {}
        if champs is None:
            champs = {}
        elif not isinstance(champs, dict):
            refuser(cle, "", [("FAIT_FORMAT", "objet {champ: enveloppe} attendu")])
            champs = {}
        for champ in sorted(str(k) for k in champs if k not in FAITS_CASCADE):
            refuser(cle, champ, [("FAIT_CHAMP_INCONNU", "champs admis : " + ", ".join(FAITS_CASCADE))])
        for champ, fraicheur in FAITS_CASCADE.items():
            if champ not in champs:
                if univers[cle]["type"] != "etf":
                    statuts[cle][champ] = "ABSENT"
            elif est_non_fourni(champs[champ]):
                statuts[cle][champ] = "NON_FOURNI"
            else:
                env, erreurs = controle_fait(champs[champ], jour, fa[fraicheur], fa["hotes_autorises"],
                                             _valeur_date if champ == "prochains_resultats" else _valeur_mouvements)
                if erreurs:
                    statuts[cle][champ] = "REFUSE"
                    refuser(cle, champ, erreurs)
                else:
                    statuts[cle][champ] = "VALIDE"
                    valides.setdefault(cle, {})[champ] = env["valeur"]
                    sources.setdefault(cle, {})[champ] = env
    return {"valides": valides, "sources": sources, "statuts": statuts, "refus": refus}


def lignes_a_documenter(p: dict, ctx: dict, verdicts: dict) -> dict:
    """Actions dont seuls les faits manquent : tous les autres filtres de la cascade passent, mais l'étape « résultats »
    n'a pas ce qu'il lui faut. {ligne: {champ: statut}} ; statut ABSENT, NON_FOURNI, REFUSE ou DATE_PASSEE (date
    valide mais déjà échue : chercher la suivante). Une ligne bloquée ailleurs n'a pas besoin de ses faits."""
    out, statuts = {}, ctx.get("faits_statuts") or {}
    for cle in sorted(verdicts):
        v = verdicts[cle]
        date_inconnue = "RESULTATS_INCONNUS" in v["motifs"]
        sans_historique = "RESULTATS_DANS_L_HORIZON_SANS_HISTORIQUE" in v["motifs"]
        if p["univers"][cle]["type"] == "etf" or not (date_inconnue or sans_historique):
            continue
        if not all(v["etapes"].get(k, {}).get("ok") is True for k in ("regime", "tendance", "force_relative", "etirement", "stop")):
            continue
        manque = {}
        if date_inconnue:
            s = statuts.get(cle, {}).get("prochains_resultats", "ABSENT")
            manque["prochains_resultats"] = "DATE_PASSEE" if s == "VALIDE" else s
        if sans_historique:
            manque["mouvements_resultats_pct"] = statuts.get(cle, {}).get("mouvements_resultats_pct", "ABSENT")
        out[cle] = manque
    return out


def verifier_faits(p: dict, collecte: dict) -> dict:
    """Porte d'entrée des faits de la collecte (sur le modèle de verifier-rapport) : `ok` si aucun fait n'est refusé.
    Un fait absent ou « non fourni » n'est pas une erreur : il rend la ligne non négociable (NO_TRADE), rien de plus."""
    ctx, series = contexte_depuis_collecte(collecte, p), series_depuis_collecte(collecte, p)
    verdicts = {}
    for cle in sorted(p["univers"]):
        u = p["univers"][cle]
        verdicts[cle] = verdict_setup(cle, u, series[cle], series.get(u.get("indice") or p["indice_reference"]), ctx, p)
    return {"ok": not ctx["faits_refus"], "refus": ctx["faits_refus"], "statuts": ctx["faits_statuts"],
            "a_documenter": lignes_a_documenter(p, ctx, verdicts), "version": VERSION}


# ════════════════════════════════════════════════════════════════════════════
# 9. Contexte et scan
# ════════════════════════════════════════════════════════════════════════════

def contexte_depuis_collecte(collecte: dict, p: dict) -> dict:
    """Instant, dernières séances clôturées, faits sourcés, observations. Le VIX n'est lu que si le filtre est
    actif, et seulement recoupé (deux sources, même règle que la clôture) : sinon il reste inconnu.
    `faits` ne contient que les faits valides (valeurs nues, pour la cascade) ; `faits_sources` leurs enveloppes,
    `faits_statuts` l'état de chaque fait attendu, `faits_refus` ce qui a été refusé et pourquoi."""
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
    fx = controler_faits(collecte.get("faits"), p, maintenant)
    return {"maintenant": maintenant, "seances": seances, "vix": vix, "faits": fx["valides"], "faits_sources": fx["sources"],
            "faits_statuts": fx["statuts"], "faits_refus": fx["refus"], "observations": obs}


def series_depuis_collecte(collecte: dict, p: dict) -> dict:
    """Normalise les séries de l'univers, de leurs indices et de l'indice de référence de la poche."""
    cles = set(p["univers"]) | {u.get("indice") or p["indice_reference"] for u in p["univers"].values()} | {p["indice_reference"]}
    brutes = collecte.get("series") or {}
    out = {}
    for k in sorted(x for x in cles if x):
        u = p["univers"].get(k, {})
        out[k] = normaliser_serie(brutes.get(k), k, p["signal"]["saut_suspect"], u.get("sauts_valides") or (),
                                  p["signal"]["historique_min"])
    return out


def scan(p: dict, etat: dict, collecte: dict, ctx=None, series=None) -> dict:
    """Verdict de tout l'univers, sans agent : l'agent n'approfondit que les candidats."""
    ctx = ctx or contexte_depuis_collecte(collecte, p)
    series = series or series_depuis_collecte(collecte, p)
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
            "a_documenter": lignes_a_documenter(p, ctx, res), "faits": ctx.get("faits_statuts") or {},
            "faits_refus": ctx.get("faits_refus") or [], "verdicts": res, "version": VERSION}


# ════════════════════════════════════════════════════════════════════════════
# 9b. Dossier de proposition et contre-passe
# ════════════════════════════════════════════════════════════════════════════
# L'agent remet un dossier {proposition, faits sourcés} : la thèse cite ses faits ([F1], [F2]…). Une passe séparée, la
# contre-passe, relit chaque fait à la source, formule les objections et recommande de maintenir ou d'abandonner ; elle
# est liée à CE dossier par son empreinte : modifier la proposition ou un fait après la passe l'invalide. Le code applique
# le contrat, puis le validateur de propositions (§ 8) ; la contre-passe ne peut que bloquer : jamais débloquer, jamais
# modifier la taille ni les niveaux. « Séparée » est une procédure de l'agent (CONTRAT_AGENT.md), pas une propriété que
# le code peut établir : il établit que la passe porte sur ce dossier exact, qu'elle est complète, et il compte combien
# de fois elle a changé la décision.

SCHEMA_DOSSIER = "dossier-poche-offensive"
SCHEMA_CONTRE_PASSE = "contre-passe-poche-offensive"
FAITS_DOSSIER_MAX = 8
OBJECTIONS = (2, 6)
GRAVITES = ("FAIBLE", "MOYENNE", "FORTE")
STATUTS_VERIFICATION = ("CONFIRME", "DIVERGE", "NON_VERIFIE")
RECOMMANDATIONS = ("MAINTENIR", "ABANDONNER")
CODES_AVIS = ("CONTRE_PASSE_ABANDON", "FAIT_CONTESTE", "FAIT_NON_VERIFIE")      # avis qui bloquent ; le reste est de forme
DESCRIPTIONS_FAITS = {
    "prochains_resultats": "date de la prochaine publication des résultats de la société (AAAA-MM-JJ)",
    "mouvements_resultats_pct": "variation du cours le jour de chacune des dernières publications de résultats, "
                                "en fractions du cours (0,08 = 8 %) : liste de 1 à 12 nombres"}


def controle_dossier(dossier, ctx: dict, p: dict) -> dict:
    """Contrat du dossier. Renvoie `erreurs` et `avertissements` ([{code, detail}]), `faits` (thèse : {id: fait normalisé}),
    `cle`, `jambe`, `proposition` (la proposition à soumettre au validateur, `sources` déduites des faits cités dans la thèse ;
    None si elle est illisible) et `citations`."""
    err, avt = [], []

    def e(code, detail=""):
        err.append({"code": code, "detail": detail})

    out = {"erreurs": err, "avertissements": avt, "faits": {}, "cle": None, "jambe": None, "proposition": None, "citations": []}
    if not isinstance(dossier, dict):
        e("DOSSIER_FORMAT", "dossier : objet JSON attendu")
        return out
    if dossier.get("schema") != SCHEMA_DOSSIER:
        e("DOSSIER_FORMAT", f"schema : {SCHEMA_DOSSIER!r} attendu")
    inconnus = sorted(str(k) for k in set(dossier) - {"schema", "proposition", "faits"})
    if inconnus:
        e("DOSSIER_FORMAT", "champs inconnus : " + ", ".join(inconnus))
    brut = dossier.get("proposition")
    if not isinstance(brut, dict):
        e("DOSSIER_FORMAT", "proposition : objet attendu")
        brut = None
    bruts = dossier.get("faits")
    lisibles = isinstance(bruts, list) and len(bruts) <= FAITS_DOSSIER_MAX
    if not lisibles:
        e("DOSSIER_FORMAT", f"faits : liste de {FAITS_DOSSIER_MAX} faits au plus attendue (vide si aucun)")
        bruts = []
    if brut is not None:
        out["cle"] = (brut["cle"].strip() or None) if isinstance(brut.get("cle"), str) else None
        out["jambe"] = brut["jambe"].strip() if isinstance(brut.get("jambe"), str) and brut["jambe"].strip() in JAMBES else None

    jour = ctx["maintenant"].astimezone(coeur().PARIS).date()
    ids = set()
    for i, f in enumerate(bruts):
        ident = f.get("id") if isinstance(f, dict) else None
        if not isinstance(ident, str) or not ID_FAIT.fullmatch(ident):
            e("FAIT_FORMAT", f"faits[{i}].id : identifiant F1, F2… attendu")
        elif ident in ids:
            e("FAIT_DOUBLON", f"{ident} déclaré plusieurs fois")
        else:
            ids.add(ident)
            fait, erreurs = controle_fait({k: v for k, v in f.items() if k != "id"}, jour, p["faits"]["fraicheur_these_jours"],
                                          p["faits"]["hotes_autorises"], _valeur_texte)
            for code, detail in erreurs:
                e(code, f"{ident} : {detail}")
            if fait is not None:
                out["faits"][ident] = fait
    if brut is None:
        return out

    # Citations : la thèse, la contre-thèse et l'invalidation ne s'appuient que sur des faits du dossier.
    cites = {}
    for champ in ("these", "contre_these", "invalidation"):
        texte = brut.get(champ) if isinstance(brut.get(champ), str) else ""
        cites[champ] = list(dict.fromkeys(CITATION.findall(texte)))
        for ident in cites[champ]:
            if lisibles and ident not in ids:          # une liste de faits illisible n'a pas à valoir autant d'erreurs de citation
                e("CITATION_INCONNUE", f"{champ} cite [{ident}], fait absent du dossier")
    out["citations"] = sorted({i for v in cites.values() for i in v} & ids)
    for ident in sorted(ids - set(out["citations"])):
        avt.append({"code": "FAIT_NON_CITE", "detail": f"{ident} n'est cité nulle part : le retirer ou le citer"})

    prop = dict(brut)
    if "sources" in prop:
        e("DOSSIER_FORMAT", "proposition.sources : déduites des faits cités dans la thèse, à ne pas fournir")
        del prop["sources"]
    sources = [f"{out['faits'][i]['source']} — {out['faits'][i]['url']}" for i in cites["these"] if i in out["faits"]]
    if sources:
        prop["sources"] = sources[:5]
    _, rejets = _schema_proposition(prop)
    for r in rejets:
        e(r["code"], r["detail"])
    if not rejets:
        out["proposition"] = prop
    return out


def _egaux(a, b) -> bool:
    """Valeurs de faits égales : dates identiques, ou listes de mouvements égales (à l'ordre près, à 1e-9)."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(abs(x - y) <= 1e-9 for x, y in zip(sorted(a), sorted(b)))
    return a == b


def controle_contre_passe(cp, empreinte, attendus: dict, hotes=()) -> dict:
    """Contrat de la contre-passe. `attendus` : {fait: (type, valeur déclarée)} ; type « date », « mouvements » ou « texte ».
    Un fait typé n'est confirmé que si la valeur relue est égale à la valeur déclarée (comparaison faite par le code : le
    statut annoncé par la passe ne suffit pas). Renvoie `erreurs` (forme : passe inexploitable), `avis` (la passe est
    exploitable et s'oppose), le détail des faits et `bien_formee`."""
    erreurs, avis = [], []
    res = {"erreurs": erreurs, "avis": avis, "recommandation": None, "objections": 0, "objections_fortes": 0,
           "confirmes": 0, "divergents": 0, "non_verifies": 0, "bien_formee": False}

    def e(code, detail=""):
        erreurs.append({"code": code, "detail": detail})

    if not isinstance(cp, dict):
        e("CONTRE_PASSE_FORMAT", "contre-passe : objet JSON attendu")
        return res
    if cp.get("schema") != SCHEMA_CONTRE_PASSE:
        e("CONTRE_PASSE_FORMAT", f"schema : {SCHEMA_CONTRE_PASSE!r} attendu")
    inconnus = sorted(str(k) for k in set(cp) - {"schema", "dossier_empreinte", "objections", "verifications", "recommandation", "motif"})
    if inconnus:
        e("CONTRE_PASSE_FORMAT", "champs inconnus : " + ", ".join(inconnus))
    if cp.get("dossier_empreinte") != empreinte:
        e("CONTRE_PASSE_PERIMEE", "l'empreinte ne correspond pas au dossier soumis : la proposition, un fait ou la séance a "
                                  "changé depuis la passe, ou la passe porte sur un autre dossier")
        return res
    obj = cp.get("objections")
    if not isinstance(obj, list) or not OBJECTIONS[0] <= len(obj) <= OBJECTIONS[1]:
        e("CONTRE_PASSE_FORMAT", f"objections : de {OBJECTIONS[0]} à {OBJECTIONS[1]} objections attendues")
        obj = []
    for i, o in enumerate(obj):
        if not isinstance(o, dict) or set(o) != {"gravite", "texte"} or o["gravite"] not in GRAVITES or _texte(o["texte"], 300) is None:
            e("CONTRE_PASSE_FORMAT", f"objections[{i}] : {{gravite ({', '.join(GRAVITES)}), texte (300 caractères au plus)}} attendu")
            continue
        res["objections"] += 1
        res["objections_fortes"] += o["gravite"] == "FORTE"
    ver = cp.get("verifications")
    if not isinstance(ver, list) or len(ver) > 2 * FAITS_DOSSIER_MAX:
        e("CONTRE_PASSE_FORMAT", "verifications : liste attendue")
        ver = []
    vus = {}
    for i, v in enumerate(ver):
        cadre = isinstance(v, dict) and set(v) == {"fait", "statut", "valeur_lue", "url"}
        if not cadre or v["statut"] not in STATUTS_VERIFICATION or not isinstance(v["fait"], str):
            e("CONTRE_PASSE_FORMAT", f"verifications[{i}] : {{fait, statut ({', '.join(STATUTS_VERIFICATION)}), valeur_lue, url}} attendu")
            continue
        code, detail = controle_lien(v["url"], hotes)
        if code:
            e("CONTRE_PASSE_FORMAT", f"verifications[{i}].url : {detail}")
        lue = v["valeur_lue"]
        if not (_texte(lue, 300) is not None or _est_nombre(lue)
                or (isinstance(lue, list) and 1 <= len(lue) <= 12 and all(_est_nombre(x) for x in lue))):
            e("CONTRE_PASSE_FORMAT", f"verifications[{i}].valeur_lue : texte (300 caractères), nombre ou liste de nombres attendu")
        if v["fait"] not in attendus:
            e("VERIFICATION_INCONNUE", f"{v['fait']} n'est pas un fait de ce dossier")
        elif v["fait"] in vus:
            e("VERIFICATION_DOUBLON", f"{v['fait']} vérifié plusieurs fois")
        else:
            vus[v["fait"]] = v
    for ident in sorted(set(attendus) - set(vus)):
        e("VERIFICATION_MANQUANTE", f"{ident} : aucune relecture fournie")
    rec = cp.get("recommandation")
    if rec not in RECOMMANDATIONS:
        e("CONTRE_PASSE_FORMAT", "recommandation : " + " ou ".join(RECOMMANDATIONS))
    motif = _texte(cp.get("motif"), 400)
    if motif is None:
        e("CONTRE_PASSE_FORMAT", "motif : texte de 400 caractères au plus attendu")
    if rec == "MAINTENIR" and res["objections_fortes"]:
        e("CONTRE_PASSE_INCOHERENTE", "une objection de gravité FORTE est incompatible avec MAINTENIR")
    res["recommandation"] = rec if rec in RECOMMANDATIONS else None
    res["bien_formee"] = not erreurs
    if erreurs:
        return res
    for ident in sorted(vus):
        v, (genre, declaree) = vus[ident], attendus[ident]
        lue, egal = v["valeur_lue"], None
        if v["statut"] == "CONFIRME" and genre != "texte":
            try:
                egal = _egaux(_valeur_date(lue) if genre == "date" else _valeur_mouvements(lue), declaree)
            except ValueError:
                egal = False
        if v["statut"] == "NON_VERIFIE":
            res["non_verifies"] += 1
            avis.append({"code": "FAIT_NON_VERIFIE", "detail": f"{ident} : la source n'a pas pu être relue"})
        elif v["statut"] == "DIVERGE" or egal is False:
            res["divergents"] += 1
            avis.append({"code": "FAIT_CONTESTE", "detail": f"{ident} : relu {json.dumps(lue, ensure_ascii=False)}, déclaré "
                                                            f"{json.dumps(declaree, ensure_ascii=False)}"})
        else:
            res["confirmes"] += 1
    if rec == "ABANDONNER":
        avis.append({"code": "CONTRE_PASSE_ABANDON", "detail": motif})
    return res


def traiter_dossier(p: dict, etat: dict, collecte: dict, dossier, contre_passe=None, exiger_contre_passe=False,
                    ctx=None, series=None) -> dict:
    """Dossier (puis contre-passe) → issue, sans rien écrire. Étapes : CONTRAT (forme du dossier, citations, faits, une seule
    chance par ligne et par séance après un blocage), MOTEUR (validateur de propositions), CONTRE_PASSE (forme, puis avis).
    Issue : REJETEE_CONTRAT, REJETEE_MOTEUR, BLOQUEE_CONTRE_PASSE, A_COMPLETER (dossier recevable, contre-passe à produire)
    ou ENREGISTRABLE. Le moteur est consulté dès que la proposition est lisible, pour que l'agent voie toutes les raisons
    d'un refus en un seul passage ; il n'est jamais court-circuité par un avis favorable de la contre-passe."""
    c = coeur()
    ctx = ctx or contexte_depuis_collecte(collecte, p)
    series = series or series_depuis_collecte(collecte, p)
    d = controle_dossier(dossier, ctx, p)
    erreurs = [{"etape": "CONTRAT", **x} for x in d["erreurs"]]
    avert = [{"etape": "CONTRAT", **x} for x in d["avertissements"]]
    cle = d["cle"]
    u = p["univers"].get(cle) if cle is not None else None
    seance = ctx["seances"][u["marche"] if u else "XPAR"]
    empreinte = None
    if isinstance(dossier, dict) and isinstance(dossier.get("proposition"), dict) and isinstance(dossier.get("faits"), list):
        empreinte = c.empreinte({"proposition": dossier["proposition"], "faits": dossier["faits"], "seance": seance.isoformat(),
                                 "faits_cascade": (ctx["faits_sources"].get(cle) or {}) if u else {}})
    bloquees = {t["id"] for t in etat["processus"]["tentatives"]
                if u and t["cle"] == cle and t["seance"] == seance.isoformat() and t["issue"] == "BLOQUEE_CONTRE_PASSE"}
    if bloquees and not (empreinte is not None and contre_passe is not None
                         and _id_tentative(seance.isoformat(), empreinte, contre_passe, "BLOQUEE_CONTRE_PASSE") in bloquees):
        # une seule chance par ligne et par séance : ni autre dossier, ni autre contre-passe sur le même dossier (la passe ne se
        # rejoue pas jusqu'à l'avis voulu) ; seule la resoumission identique est reçue, elle rend le même blocage sans le recompter
        erreurs.append({"etape": "CONTRAT", "code": "NOUVELLE_PASSE_INTERDITE",
                        "detail": f"{cle} a été bloquée par la contre-passe à la séance du {seance.isoformat()} : "
                                  "ni nouveau dossier, ni nouvelle contre-passe sur cette ligne avant la séance suivante"})
    val = None
    if d["proposition"] is not None:
        val = valider_proposition(d["proposition"], etat, ctx, p, series)
        erreurs += [{"etape": "MOTEUR", **x} for x in val["rejets"]]
        avert += [{"etape": "MOTEUR", **x} for x in val["avertissements"]]
    cp = None
    if not any(x["etape"] == "CONTRAT" for x in erreurs):
        if contre_passe is None:
            if exiger_contre_passe:
                erreurs.append({"etape": "CONTRAT", "code": "CONTRE_PASSE_MANQUANTE",
                                "detail": "pas d'enregistrement sans contre-passe liée à ce dossier (empreinte_dossier)"})
        else:
            attendus = {i: ("texte", f["valeur"]) for i, f in d["faits"].items()}
            for champ, f in (ctx["faits_sources"].get(cle) or {}).items():
                attendus[champ] = ("date" if champ == "prochains_resultats" else "mouvements", f["valeur"])
            cp = controle_contre_passe(contre_passe, empreinte, attendus, p["faits"]["hotes_autorises"])
            erreurs += [{"etape": "CONTRE_PASSE", **x} for x in cp["erreurs"] + cp["avis"]]
    de_forme = [x for x in erreurs if x["etape"] == "CONTRAT" or (x["etape"] == "CONTRE_PASSE" and x["code"] not in CODES_AVIS)]
    if de_forme:
        issue = "REJETEE_CONTRAT"
    elif any(x["etape"] == "MOTEUR" for x in erreurs):
        issue = "REJETEE_MOTEUR"
    elif erreurs:
        issue = "BLOQUEE_CONTRE_PASSE"
    else:
        issue = "ENREGISTRABLE" if contre_passe is not None else "A_COMPLETER"
    resume = None if cp is None else {k: cp[k] for k in ("recommandation", "objections", "objections_fortes", "confirmes",
                                                         "divergents", "non_verifies", "bien_formee")}
    return {"etape": "DOSSIER" if contre_passe is None and not exiger_contre_passe else "COMPLET", "issue": issue,
            "enregistrable": issue == "ENREGISTRABLE", "erreurs": erreurs, "avertissements": avert,
            "empreinte_dossier": empreinte, "seance": seance.isoformat(), "cle": cle, "jambe": d["jambe"],
            "faits": sorted(d["faits"]), "citations": d["citations"], "validation": val, "contre_passe": resume,
            "detail_faits": {"dossier": d["faits"], "cascade": (ctx["faits_sources"].get(cle) or {}) if u else {}},
            "version": VERSION}


def gabarit_contre_passe(p: dict, etat: dict, collecte: dict, dossier) -> dict:
    """Consignes et gabarit pour la contre-passe d'un dossier recevable. Les consignes sont tout ce que la passe doit recevoir
    (la proposition, ce qu'il faut relire et où) : elles omettent à dessein les valeurs déclarées des faits chiffrés et les
    extraits, pour que la relecture soit indépendante. Le gabarit a la forme exacte attendue, empreinte comprise, et reste
    invalide tant que les statuts, gravités et recommandation ne sont pas remplis. Lève ValueError si le dossier est refusé."""
    ctx = contexte_depuis_collecte(collecte, p)
    r = traiter_dossier(p, etat, collecte, dossier, ctx=ctx)
    if r["issue"] in ("REJETEE_CONTRAT", "REJETEE_MOTEUR"):
        raise ValueError("dossier refusé (" + ", ".join(x["code"] for x in r["erreurs"]) + ") : corriger avant la contre-passe")
    d = controle_dossier(dossier, ctx, p)
    a_relire = [{"fait": i, "affirmation": f["valeur"], "source": f["source"], "url": f["url"]} for i, f in sorted(d["faits"].items())]
    for champ, f in sorted((ctx["faits_sources"].get(r["cle"]) or {}).items()):
        a_relire.append({"fait": champ, "a_relire": DESCRIPTIONS_FAITS[champ], "source": f["source"], "url": f["url"]})
    consignes = {"proposition": dossier["proposition"], "a_relire": a_relire,
                 "rappel": f"objections : de {OBJECTIONS[0]} à {OBJECTIONS[1]} (gravité {', '.join(GRAVITES)}) ; "
                           f"statut de relecture : {', '.join(STATUTS_VERIFICATION)} ; recommandation : {', '.join(RECOMMANDATIONS)}"}
    gabarit = {"schema": SCHEMA_CONTRE_PASSE, "dossier_empreinte": r["empreinte_dossier"],
               "objections": [{"gravite": "", "texte": ""} for _ in range(OBJECTIONS[0])],
               "verifications": [{"fait": x["fait"], "statut": "", "valeur_lue": "", "url": ""} for x in a_relire],
               "recommandation": "", "motif": ""}
    return {"consignes": consignes, "gabarit": gabarit}


# ════════════════════════════════════════════════════════════════════════════
# 9c. Journal de processus : signaux, dossiers, issue de chacun
# ════════════════════════════════════════════════════════════════════════════

def _id_tentative(seance: str, dossier, contre_passe, issue: str) -> str:
    """Identifiant d'une tentative : même séance, même dossier (son empreinte, à défaut le dossier brut), même contre-passe et
    même issue donnent le même identifiant. Sert à ne compter qu'une fois une resoumission identique, et à la reconnaître."""
    return coeur().empreinte({"seance": seance, "dossier": dossier, "contre_passe": contre_passe, "issue": issue})[:12]


def journaliser_signaux(etat: dict, sc: dict) -> int:
    """Journalise les signaux LONG_OK du scan de la séance (une fois par séance). Renvoie leur nombre."""
    pr, seance = etat["processus"], sc["seances"]["XPAR"]
    if pr["derniere_scan"] == seance:
        return 0
    pr["derniere_scan"] = seance
    pr["compteurs"]["jours_scannes"] += 1
    for cle in sc["a_recouper"]:
        v = sc["verdicts"][cle]
        pr["signaux"].append({"seance": seance, "cle": cle, "entree_ref": v["entree_ref"], "stop_suggere": v["stop_suggere"],
                              "suite": None})
    pr["compteurs"]["signaux"] += len(sc["a_recouper"])
    pr["signaux"] = pr["signaux"][-SIGNAUX_MAX:]
    return len(sc["a_recouper"])


def journaliser_tentative(etat: dict, res: dict, issue: str, dossier, contre_passe) -> bool:
    """Ajoute au journal de processus la tentative décrite par `res` (traiter_dossier). Une tentative identique (même
    dossier, même contre-passe, même issue, même séance) n'est comptée qu'une fois : un second appel après une panne n'ajoute
    rien. Renvoie True si elle a été ajoutée. Si la ligne est un signal du jour, le signal retient la suite donnée."""
    pr, cp = etat["processus"], res["contre_passe"] or {}
    ident = _id_tentative(res["seance"], res["empreinte_dossier"] or dossier, contre_passe, issue)
    if any(t["id"] == ident for t in pr["tentatives"]):
        return False
    codes = sorted({x["code"] for x in res["erreurs"]})
    val = res["validation"]
    entree = {"id": ident, "seance": res["seance"], "cle": (res["cle"] or "")[:30] or None, "jambe": res["jambe"], "issue": issue,
              "codes": codes[:12],
              "empreinte_dossier": res["empreinte_dossier"], "recommandation": cp.get("recommandation"),
              "faits": len(res["faits"]), "faits_confirmes": cp.get("confirmes", 0), "faits_divergents": cp.get("divergents", 0),
              "faits_non_verifies": cp.get("non_verifies", 0),
              "proposition": val["id"] if issue == "ENREGISTREE" and val else None}
    pr["tentatives"] = (pr["tentatives"] + [entree])[-TENTATIVES_MAX:]
    k = pr["compteurs"]
    k["dossiers"] += 1
    k[{"ENREGISTREE": "enregistres", "REJETEE_CONTRAT": "rejets_contrat", "REJETEE_MOTEUR": "rejets_moteur",
       "BLOQUEE_CONTRE_PASSE": "bloques_contre_passe"}[issue]] += 1
    k["sans_invalidation"] += "INVALIDATION_MANQUANTE" in codes
    if cp.get("bien_formee"):
        k["passes"] += 1
        k["passes_sur_valides"] += issue in ("ENREGISTREE", "BLOQUEE_CONTRE_PASSE")
        k["passes_decisives"] += issue == "BLOQUEE_CONTRE_PASSE"
        k["faits_verifies"] += cp["confirmes"] + cp["divergents"] + cp["non_verifies"]
        k["faits_confirmes"] += cp["confirmes"]
        k["faits_divergents"] += cp["divergents"]
        k["faits_non_verifies"] += cp["non_verifies"]
    if res["jambe"] == "systematique":
        for s in pr["signaux"]:
            if s["cle"] == res["cle"] and s["seance"] == res["seance"]:
                s["suite"] = issue
    return True


def enregistrer_dossier(p: dict, etat_prec, collecte: dict, dossier, contre_passe=None, sauvegardes=None) -> dict:
    """Seul chemin d'enregistrement de l'agent : dossier et contre-passe contrôlés, proposition retenue dans l'état si tout
    passe (elle sera exécutée, en simulation, à l'ouverture suivante), et dans tous les cas la tentative est journalisée
    (rejets compris : le journal mesure ce que l'agent produit, pas seulement ce qui réussit). L'état doit être à jour."""
    etat0, origine = _etat_de_travail(p, etat_prec, sauvegardes)
    res = traiter_dossier(p, etat0, collecte, dossier, contre_passe, exiger_contre_passe=True)
    etat, rec = copy.deepcopy(etat0), None
    if res["enregistrable"]:
        rec = enregistrer_proposition(etat, res["validation"], p)
    issue = "ENREGISTREE" if rec else res["issue"]
    journalise = journaliser_tentative(etat, res, issue, dossier, contre_passe)
    nouvelle = rec is not None and etat0["propositions"].get(rec["id"]) != rec
    changement = journalise or nouvelle
    if changement:
        etat["run_seq"] += 1
        sceller(etat)
    modifie = changement or origine != "COURANT"
    return {"verification": {**res, "issue": issue}, "enregistree": rec, "origine_etat": origine,
            "etat": etat if changement else etat0, "etat_modifie": modifie,
            "sauvegardes": [etat0] if modifie else list(sauvegardes or [])[:1]}


# ════════════════════════════════════════════════════════════════════════════
# 10. Exécution quotidienne : mode, contrôle des données, rejeu des séances, évènements
# ════════════════════════════════════════════════════════════════════════════
# evaluer() fait avancer l'état séance par séance (exécutions simulées à l'ouverture, barre de chaque position,
# expiration des propositions, freins, point d'historique), exactement comme le feraient autant de runs
# quotidiens : un rattrapage et des runs quotidiens donnent le même état (testé). Les évènements sont
# dédoublonnés par identifiant (séance, type, ligne) : rejouer une séance ne notifie jamais deux fois.

class ErreurEtat(Exception):
    """Aucun état intègre (ni courant, ni sauvegarde), ou état incohérent avec les paramètres."""

    def __init__(self, erreurs):
        super().__init__(" ; ".join(erreurs))
        self.erreurs = list(erreurs)


class ErreurParams(Exception):
    """Paramètres valides mais inutilisables tels quels (mode réel sans bloc reel : l'activation passe par passage-reel)."""


EVENEMENTS_NOTIFIES = {"ENTREE_EXECUTEE", "ENTREE_ANNULEE", "SORTIE_PLANIFIEE", "POSITION_CLOTUREE",
                       "DISJONCTEUR_RISQUE_DIVISE", "DISJONCTEUR_GEL", "JAMBE_SUSPENDUE", "ARRET_POCHE",
                       "DONNEE_BLOQUANTE", "RATTRAPAGE_TROP_LONG", "REVUE_12_MOIS",
                       # mode réel : ce que l'utilisateur doit confirmer ou corriger chez le courtier
                       "ENTREE_A_CONFIRMER", "ENTREE_NON_CONFIRMEE", "SORTIE_A_CONFIRMER", "CONFIRMATION_ATTENDUE",
                       "STOP_NATIF_ABSENT", "STOP_A_RELEVER"}
LIBELLES_EVENEMENTS = {
    "ENTREE_EXECUTEE": "Entrée simulée", "ENTREE_ANNULEE": "Entrée annulée",
    "ENTREE_NON_EXECUTEE": "Entrée non exécutée, encore valable", "TP1_ATTEINT": "Objectif TP1 atteint",
    "STOP_RELEVE": "Stop relevé", "STOP_TOUCHE": "Stop touché", "SORTIE_PLANIFIEE": "Sortie décidée",
    "SORTIE_EXECUTEE": "Sortie exécutée", "POSITION_CLOTUREE": "Position clôturée",
    "PROPOSITION_EXPIREE": "Proposition expirée", "DISJONCTEUR_RISQUE_DIVISE": "Frein : risque divisé",
    "DISJONCTEUR_GEL": "Frein : GEL", "DISJONCTEUR_NORMAL": "Retour au régime normal",
    "JAMBE_SUSPENDUE": "Jambe discrétionnaire suspendue", "ARRET_POCHE": "ARRÊT de la poche",
    "DONNEE_BLOQUANTE": "Séance non traitée (données)", "RATTRAPAGE_TROP_LONG": "Séance non traitée (retard)",
    "REVUE_12_MOIS": "Revue des 12 mois",
    "ENTREE_A_CONFIRMER": "Achat à confirmer", "ENTREE_NON_CONFIRMEE": "Proposition expirée sans confirmation",
    "SORTIE_A_CONFIRMER": "Vente à confirmer", "CONFIRMATION_ATTENDUE": "Vente toujours à confirmer",
    "STOP_NATIF_ABSENT": "Stop natif absent", "STOP_A_RELEVER": "Stop natif à relever"}
LIBELLES_MOTIFS = {
    "ANNULEE_ECART": "ouverture au-dessus de la limite d'achat", "ANNULEE_SOUS_STOP": "ouverture sous le stop",
    "ANNULEE_FINANCEMENT": "cash insuffisant", "ANNULEE_EXPIREE": "proposition expirée",
    "ANNULEE_FREIN_GEL_POCHE": "gel de la poche", "ANNULEE_FREIN_ARRET_POCHE": "arrêt de la poche",
    "ANNULEE_FREIN_JAMBE_SUSPENDUE": "jambe discrétionnaire suspendue",
    "ANNULEE_FREIN_RISQUE_DIVISE": "risque divisé depuis l'enregistrement"}


def exiger_mode(p: dict) -> None:
    """Le mode réel n'est géré qu'avec le bloc `reel` du passage au réel (décision écrite, palier, plafond) : sans lui, refus.
    Le passage lui-même (passage_reel) vérifie les verrous d'activation et crée l'état réel."""
    if p["mode"] == "reel" and not isinstance(p.get("reel"), dict):
        raise ErreurParams("mode « reel » sans bloc reel dans les paramètres : l'état réel se crée avec passage-reel "
                           "(décision écrite, papier abouti, rétro-test non rejeté)")


def restaurer_etat(etat, sauvegardes=None):
    """L'état courant s'il est intègre, sinon la première sauvegarde intègre (N−1, N−2…).
    Renvoie (état, origine, erreurs de l'état courant) ; état None si aucun n'est utilisable."""
    v = verifier_etat(etat)
    if v["ok"]:
        return etat, "COURANT", []
    for i, s in enumerate(sauvegardes or []):
        if verifier_etat(s)["ok"]:
            return s, f"SAUVEGARDE_{i + 1}", v["erreurs"]
    return None, "AUCUN", v["erreurs"]


def controle_coherence(p: dict, etat: dict) -> list:
    """Paramètres et état doivent décrire la même poche."""
    err = []
    if etat["mode"] != p["mode"]:
        err.append(f"mode de l'état ({etat['mode']}) différent de celui des paramètres ({p['mode']})")
    if abs(etat["capital"]["initial"] - float(p["capital_initial_eur"])) > 1e-9:
        err.append("capital_initial_eur modifié depuis la création de l'état : un apport se déclare avec la commande decision")
    if p["mode"] == "reel" and etat["mode"] == "reel":
        reel, r = p.get("reel") or {}, etat["reel"]
        if reel.get("palier") != r["palier"]["numero"]:
            err.append(f"reel.palier des paramètres ({reel.get('palier')}) différent de celui de l'état ({r['palier']['numero']}) : "
                       "un palier ne change que par la décision PASSER_PALIER, puis les paramètres suivent (palier, risque par trade)")
        if not isinstance(reel.get("decision"), dict) or coeur().empreinte(reel["decision"]) != r["origine"]["decision_empreinte"]:
            err.append("reel.decision différente de celle du passage au réel : la décision écrite ne se réécrit pas")
    return err


def determiner_mode(etat: dict, cible: dt.date, marche: str = "XPAR") -> dict:
    """CONTROLE : séance cible déjà traitée (aucune écriture). OFFICIEL : une séance à traiter. RATTRAPAGE : plusieurs
    (une poche sans séance de départ ne traite que sa séance cible). BLOQUE_RATTRAPAGE : plus de LIMITE_RATTRAPAGE
    séances en retard, revue manuelle (positions et stops à vérifier chez le courtier avant de rejouer)."""
    dernier = _date(etat["derniere_seance"]) if etat["derniere_seance"] else None
    out = {"seance_cible": cible.isoformat(), "derniere_seance": _iso(dernier), "seances_a_traiter": []}
    if dernier is not None and dernier >= cible:
        raison = "séance cible déjà traitée" if dernier == cible else "état en avance sur la séance cible (collecte ancienne ?)"
        return {**out, "mode": "CONTROLE", "raison": raison}
    a_traiter = coeur().seances_entre(dernier, cible, marche, limite=LIMITE_RATTRAPAGE + 1)
    if len(a_traiter) > LIMITE_RATTRAPAGE:
        return {**out, "mode": "BLOQUE_RATTRAPAGE", "raison": f"plus de {LIMITE_RATTRAPAGE} séances en retard : revue manuelle"}
    out["seances_a_traiter"] = [d.isoformat() for d in a_traiter]
    if len(a_traiter) > 1:
        return {**out, "mode": "RATTRAPAGE", "raison": f"{len(a_traiter) - 1} séance(s) manquée(s)"}
    return {**out, "mode": "OFFICIEL", "raison": "séance cible non traitée"}


def _indice_date(S: dict, d: dt.date):
    """Position de la barre datée d dans la série normalisée, ou None."""
    i = bisect.bisect_left(S["d"], d)
    return i if i < len(S["d"]) and S["d"][i] == d else None


def _barre(S: dict, i: int) -> dict:
    return {"d": S["d"][i], "o": S["o"][i], "h": S["h"][i], "b": S["b"][i], "c": S["c"][i]}


def _atr_a(S: dict, i: int, n: int):
    """ATR calculé sans regarder au-delà de la barre i (pas d'anticipation lors d'un rejeu)."""
    return atr({"h": S["h"][:i + 1], "b": S["b"][:i + 1], "c": S["c"][:i + 1]}, n)


def cles_a_controler(etat: dict, a_traiter: list) -> list:
    """Lignes détenues, et lignes dont une exécution simulée tombe dans les séances à traiter."""
    cible = a_traiter[-1]
    return sorted({pos["cle"] for pos in etat["positions"].values()}
                  | {x["cle"] for x in etat["propositions"].values() if _date(x["date_entree_prevue"]) <= cible})


def controler_donnees(p: dict, etat: dict, ctx: dict, series: dict, a_traiter: list) -> list:
    """Une donnée douteuse sur une ligne détenue ou à exécuter fausserait stops, sorties et valorisation : l'état
    n'avance pas. Contrôles : instrument connu, série lisible (aucune anomalie bloquante), ajustée des splits, sur la
    bonne place, une barre pour chaque séance à traiter, clôture de la séance cible recoupée par deux sources et
    cohérente avec la série. Renvoie [{cle, motifs, detail}] (vide si tout est en ordre).
    Limite connue : seule la clôture de la séance cible est recoupée ; les barres des séances rattrapées viennent de
    la série seule (la source déclarée), après les contrôles de cohérence de normaliser_serie."""
    cible = a_traiter[-1]
    out = []
    for cle in cles_a_controler(etat, a_traiter):
        u = p["univers"].get(cle)
        if u is None:
            out.append({"cle": cle, "motifs": ["HORS_UNIVERS"],
                        "detail": "ligne absente des paramètres : ne la retirer qu'après sa sortie"})
            continue
        S, motifs, details = series[cle], [], []
        for a in S["anomalies"]:
            if a["bloquant"] and a["code"] not in motifs:
                motifs.append(a["code"])
                details.append(a["detail"])
        if S.get("marche") != u["marche"]:
            motifs.append("MARCHE_DIFFERENT")
        if not S.get("ajuste_splits"):
            motifs.append("SERIE_NON_AJUSTEE")
        absentes = [d.isoformat() for d in a_traiter if _indice_date(S, d) is None]
        if absentes and "SERIE_ILLISIBLE" not in motifs:
            motifs.append("BARRE_ABSENTE")
            details.append("séance(s) sans barre : " + ", ".join(absentes[:5]))
        i = _indice_date(S, cible)
        code, detail = controle_cloture(ctx, cle, cible, u, None if i is None else S["c"][i])
        if code:
            motifs.append(code)
            details.append(detail)
        if motifs:
            out.append({"cle": cle, "motifs": motifs, "detail": " ; ".join(details)})
    return out


def _evenement(seance: str, type_: str, cle: str, detail: str, donnees: dict, instant: str) -> dict:
    ident = coeur().cle_evenement("PO", type_, seance, f"{cle}|{detail}|{donnees.get('id', '')}")
    return {"id": ident, "regle": "PO", "type": type_, "cle": cle, "detail": detail, "seance": seance,
            "notifier": type_ in EVENEMENTS_NOTIFIES, "donnees": donnees, "cree_le": instant}


def _indice_a(series: dict, p: dict, d):
    """Clôture de l'indice de référence à la date d, si sa série est exploitable."""
    S = series.get(p["indice_reference"])
    if S is None or d is None or any(a["bloquant"] for a in S["anomalies"]):
        return None
    i = _indice_date(S, d)
    return None if i is None else S["c"][i]


def _fin_de_semaine(d: dt.date, marche: str = "XPAR") -> bool:
    return coeur().seance_suivante(d, marche).isocalendar()[:2] != d.isocalendar()[:2]


def _point_historique(etat: dict, p: dict, series: dict, d: dt.date, force: bool = False) -> bool:
    """Point de valorisation pour la comparaison à l'indice : point de départ, puis dernière séance de chaque semaine."""
    idx = _indice_a(series, p, d)
    if idx is None or (not force and not _fin_de_semaine(d)):
        return False
    if etat["historique"] and _date(etat["historique"][-1]["d"]) >= d:
        return False
    pt = {"d": d.isoformat(), "eq": _arrondi(equity(etat), 2), "verse": etat["capital"]["verse_total"], "idx": idx}
    etat["historique"] = (etat["historique"] + [pt])[-HISTORIQUE_MAX:]
    return True


def annuler_propositions_freinees(etat: dict) -> list:
    """Une proposition en attente ne survit pas à un frein : arrêt, gel, jambe discrétionnaire suspendue, ou risque
    divisé alors qu'elle a été dimensionnée en régime normal. Renvoie [(id, clé, raison)] des propositions retirées."""
    niveau, arret = etat["disjoncteur"]["niveau"], etat["arret"]["actif"]
    out = []
    for pid in sorted(etat["propositions"]):
        pr = etat["propositions"][pid]
        if arret:
            raison = "ARRET_POCHE"
        elif niveau == "GEL":
            raison = "GEL_POCHE"
        elif pr["jambe"] == "discretionnaire" and etat["suspensions"]["discretionnaire"]["active"]:
            raison = "JAMBE_SUSPENDUE"
        elif niveau == "RISQUE_DIVISE" and pr.get("niveau") == "NORMAL":
            raison = "RISQUE_DIVISE"
        else:
            continue
        del etat["propositions"][pid]
        out.append((pid, pr["cle"], raison))
    return out


def _ouvrir_historique(etat: dict, p: dict, s: dt.date, series: dict) -> None:
    """Premier point de valorisation (le départ de la comparaison à l'indice), à la séance qui précède le premier rejeu."""
    if not etat["historique"]:
        depart = _date(etat["derniere_seance"]) if etat["derniere_seance"] else coeur().seance_precedente(s, "XPAR")
        _point_historique(etat, p, series, depart, force=True)


def _freins_de_seance(etat: dict, p: dict, s: dt.date, evt) -> dict:
    """Fin de séance : plus haut, disjoncteur, suspension de la jambe discrétionnaire, arrêt ; évènements de leurs changements ;
    retrait des propositions qu'un frein annule. Renvoie l'état des garde-fous."""
    c = coeur()
    niv0 = etat["disjoncteur"]["niveau"]
    sus0 = etat["suspensions"]["discretionnaire"]["active"]
    arr0 = etat["arret"]["actif"]
    gf = maj_garde_fous(etat, p, s)
    if gf["niveau"] != niv0:
        type_ = {"RISQUE_DIVISE": "DISJONCTEUR_RISQUE_DIVISE", "GEL": "DISJONCTEUR_GEL", "NORMAL": "DISJONCTEUR_NORMAL"}[gf["niveau"]]
        evt(type_, "", f"{niv0} → {gf['niveau']} (drawdown {c.fmt_pct(gf['drawdown'], 1)})", drawdown=gf["drawdown"])
    if gf["jambe_discretionnaire_suspendue"] and not sus0:
        evt("JAMBE_SUSPENDUE", "", "plancher de R cumulé de la jambe discrétionnaire atteint")
    if gf["arret"] and not arr0:
        evt("ARRET_POCHE", "", " ; ".join(etat["arret"]["motifs"]))
    for pid, cle, raison in annuler_propositions_freinees(etat):
        evt("ENTREE_ANNULEE", cle, "ANNULEE_FREIN_" + raison, id=pid)
    return gf


def rejouer_seance(etat: dict, p: dict, s: dt.date, series: dict, instant: str) -> list:
    """Fait avancer `etat` (en place) d'une séance `s` dont les données sont déjà contrôlées. Ordre :
    1. propositions encore valables : exécution simulée à l'ouverture (annulées si un frein est actif) ;
    2. barre de la séance pour chaque position (stop, objectif, sortie planifiée, stop à cliquet, sortie au temps) ;
    3. propositions arrivées à expiration ; 4. freins ; 5. point d'historique. Renvoie les évènements créés."""
    c = coeur()
    jour, evts = s.isoformat(), []

    def evt(type_, cle, detail, **donnees):
        evts.append(_evenement(jour, type_, cle, detail, donnees, instant))

    _ouvrir_historique(etat, p, s, series)
    for pid, cle, raison in annuler_propositions_freinees(etat):
        evt("ENTREE_ANNULEE", cle, "ANNULEE_FREIN_" + raison, id=pid)
    for pid in sorted(etat["propositions"]):
        pr = etat["propositions"][pid]
        if s < _date(pr["date_entree_prevue"]):
            continue
        S = series[pr["cle"]]
        pos, motif = ouvrir_position(etat, pid, S["o"][_indice_date(S, s)], s, p)
        if pos:
            evt("ENTREE_EXECUTEE", pos["cle"], f"{pos['unites']} titre(s) à {c.fmt_eur(pos['entree'])}", id=pid,
                jambe=pos["jambe"], unites=pos["unites"], prix=pos["entree"], stop=pos["stop"], tp1=pos["tp1_prix"],
                risque_eur=pr["risque_eur"])
        elif motif:
            evt("ENTREE_ANNULEE" if pid not in etat["propositions"] else "ENTREE_NON_EXECUTEE", pr["cle"], motif, id=pid)
    for pid in sorted(etat["positions"]):
        cle = etat["positions"][pid]["cle"]
        S = series[cle]
        i = _indice_date(S, s)
        for e in appliquer_barre(etat, pid, _barre(S, i), _atr_a(S, i, p["signal"]["atr"]), p):
            donnees = {"id": pid, **{k: e[k] for k in ("ancien", "nouveau") if k in e}}
            if e["type"] == "POSITION_CLOTUREE":
                rec = etat["journal"][-1]
                donnees.update({k: rec[k] for k in ("R_net", "pnl_eur", "raison", "jambe", "sessions", "entree", "sortie_moy", "date_entree")})
            evt(e["type"], cle, e["detail"], **donnees)
    avant = {k: x["cle"] for k, x in etat["propositions"].items()}
    for pid in purger_propositions(etat, s):
        evt("PROPOSITION_EXPIREE", avant[pid], "non exécutée avant son expiration", id=pid)
    _freins_de_seance(etat, p, s, evt)
    _point_historique(etat, p, series, s)
    etat["derniere_seance"] = jour
    return evts


# ════════════════════════════════════════════════════════════════════════════
# 10b. Mode réel : rejeu d'une séance, sans exécution simulée
# ════════════════════════════════════════════════════════════════════════════
# Le moteur ne passe aucun ordre et ne simule aucune exécution : ce qu'il sait d'une exécution, c'est ce que l'utilisateur
# lui confirme (section 12b), avec le prix et les frais réels. Le rejeu évalue chaque position détenue avec les règles du papier
# (evaluer_barre). Les sorties que ces règles décident (stop touché, objectif, sortie au temps, sortie planifiée) ne sont pas
# exécutées : elles deviennent des « sorties à confirmer » de la position. La position suit le plan (ses `unites` sont celles
# du plan, son stop est le stop requis) : aucune séance n'est donc aveugle tant qu'une confirmation tarde. Les titres détenus
# restent ceux que l'utilisateur a confirmés (unites_detenues), et c'est ce qui est valorisé.

def _stop_natif_de_seance(etat: dict, pos: dict, s: dt.date, evt) -> None:
    """Le stop requis ne protège la position que si un ordre stop natif existe chez le courtier à ce niveau. Contrôle des positions
    que le moteur croyait en place au début de la séance, y compris celles dont la sortie vient d'être signalée (`unites` à 0) :
    - aucun stop natif confirmé : rappel le jour de l'entrée (le stop se pose après l'exécution) ; dès la séance suivante,
      violation « STOP_NATIF_ABSENT » (une seule fois par position, même si la sortie est signalée ce jour-là : la position n'était
      pas protégée), puis rappel à chaque séance tant que rien n'est confirmé et que des titres restent en place ;
    - stop natif sous le stop requis (le plan a relevé son stop) : alerte à chaque séance, jamais une violation, et seulement
      si des titres restent en place."""
    cle, jour, c = pos["cle"], s.isoformat(), coeur()
    natif, en_place = pos["stop_natif"], pos["unites"] > 0
    if natif is None:
        nouvelle = s > _date(pos["date_entree"]) and pos["stop_natif_alerte"] is None
        if nouvelle:
            enregistrer_violation(etat, s, "STOP_NATIF_ABSENT", f"{cle} : aucun stop natif confirmé à la fin de la séance du {jour}")
            pos["stop_natif_alerte"] = jour
        if en_place or nouvelle:
            evt("STOP_NATIF_ABSENT", cle, (f"stop natif à poser à {c.fmt_eur(pos['stop'])}" if en_place else "sortie signalée sans stop natif confirmé")
                + (" (violation enregistrée)" if nouvelle else ""), id=pos["id"], stop=pos["stop"], violation=nouvelle)
    elif en_place and natif < pos["stop"] * (1 - TOLERANCE_PRIX_PCT):
        evt("STOP_A_RELEVER", cle, f"stop natif {c.fmt_eur(natif)} → {c.fmt_eur(pos['stop'])}", id=pos["id"], natif=natif, requis=pos["stop"])


def rejouer_seance_reelle(etat: dict, p: dict, s: dt.date, series: dict, instant: str) -> list:
    """Fait avancer `etat` (en place, mode réel) d'une séance `s` dont les données sont déjà contrôlées. Ordre :
    1. propositions dans leur fenêtre : rappel de confirmer l'achat s'il a été exécuté (aucune exécution simulée) ;
    2. barre de la séance pour chaque position entrée (rappel des sorties déjà signalées et non confirmées ; stop, objectif,
       sortie planifiée, stop à cliquet, sortie au temps : les sorties décidées deviennent des sorties à confirmer) ;
    3. contrôle des stops natifs (aussi pour une position dont la sortie vient d'être signalée) ; 4. propositions expirées sans confirmation (retirées une séance après leur dernier jour,
       pour qu'un achat exécuté le dernier jour puisse encore être confirmé) ; 5. freins ; 6. point d'historique."""
    c = coeur()
    jour, evts = s.isoformat(), []

    def evt(type_, cle, detail, **donnees):
        evts.append(_evenement(jour, type_, cle, detail, donnees, instant))

    _ouvrir_historique(etat, p, s, series)
    for pid, cle, raison in annuler_propositions_freinees(etat):
        evt("ENTREE_ANNULEE", cle, "ANNULEE_FREIN_" + raison, id=pid)
    for pid in sorted(etat["propositions"]):
        pr = etat["propositions"][pid]
        if _date(pr["date_entree_prevue"]) <= s <= _date(pr["expire_le"]):
            evt("ENTREE_A_CONFIRMER", pr["cle"], f"{pr['unites']} titre(s), limite {c.fmt_eur(pr['limite_achat'])}, valable jusqu'au "
                f"{c.fmt_date(pr['expire_le'], False)}", id=pid, unites=pr["unites"], limite=pr["limite_achat"], jusqu_au=pr["expire_le"])
    for pid in sorted(etat["positions"]):
        pos = etat["positions"][pid]
        if _date(pos["date_entree"]) > s:
            continue                  # entrée confirmée à une date postérieure à la séance rejouée (rattrapage)
        cle, S = pos["cle"], series[pos["cle"]]
        i = _indice_date(S, s)
        en_place = pos["unites"] > 0                                            # le moteur la croyait encore en place au début de la séance
        for sig in pos["a_confirmer"]:
            evt("CONFIRMATION_ATTENDUE", cle, f"{sig['raison']} du {c.fmt_date(sig['seance'], False)} : {sig['unites']} titre(s) à vendre, "
                "toujours sans confirmation", id=pid, raison=sig["raison"], unites=sig["unites"], depuis=sig["seance"])
        if en_place:
            nouvelle, ev, sorties = evaluer_barre(pos, _barre(S, i), _atr_a(S, i, p["signal"]["atr"]), p["sortie"])
            nouvelle["a_confirmer"] = pos["a_confirmer"] + [{"seance": jour, "raison": x["raison"], "unites": x["unites"], "prix": x["prix"]}
                                                           for x in sorties]
            etat["positions"][pid] = pos = nouvelle
            for e in ev:
                if e["type"] not in ("SORTIE_EXECUTEE", "STOP_RELEVE"):         # l'un n'est pas exécuté, l'autre est rappelé par le contrôle du stop natif
                    evt(e["type"], cle, e["detail"], id=pid)
            for x in sorties:
                evt("SORTIE_A_CONFIRMER", cle, f"{x['raison']} : {x['unites']} titre(s) à vendre (prix attendu {c.fmt_eur(x['prix'])})",
                    id=pid, raison=x["raison"], unites=x["unites"], prix=x["prix"])
        else:
            pos["dernier_cours"] = S["c"][i]                                    # tout est vendu en théorie : seule la valorisation avance
        if en_place:                                                            # sinon plus rien n'est à protéger : il reste à confirmer
            _stop_natif_de_seance(etat, pos, s, evt)
    for pid in sorted(k for k, x in etat["propositions"].items() if _date(x["expire_le"]) < s):
        pr = etat["propositions"].pop(pid)
        evt("ENTREE_NON_CONFIRMEE", pr["cle"], "expirée sans confirmation : retirer l'ordre d'achat s'il est encore actif", id=pid)
    gf = _freins_de_seance(etat, p, s, evt)
    palier = etat["reel"]["palier"]
    palier["dd_max"] = max(palier["dd_max"], gf["drawdown"])
    _point_historique(etat, p, series, s)
    etat["derniere_seance"] = jour
    return evts


def chainer_points(pts: list):
    """Rendements chaînés de la poche (Dietz modifié : un flux est supposé au milieu de sa période) et de l'indice."""
    rp = ri = 1.0
    for a, b in zip(pts, pts[1:]):
        flux = b["verse"] - a["verse"]
        base = a["eq"] + flux / 2
        if base > 0:
            rp *= 1 + (b["eq"] - a["eq"] - flux) / base
        ri *= b["idx"] / a["idx"]
    return rp - 1, ri - 1


def performance(etat: dict, date_now, idx_now) -> dict:
    """Poche contre indice de référence depuis le premier point d'historique. Prix hors dividendes des deux côtés ;
    les versements et retraits sont neutralisés ; le cash inactif de la poche pèse sur son rendement (c'est
    l'alternative réelle : détenir l'indice avec le même capital)."""
    pts = [x for x in etat["historique"] if x["idx"] is not None]
    if date_now is not None and idx_now is not None and (not pts or _date(pts[-1]["d"]) < date_now):
        pts = pts + [{"d": _iso(date_now), "eq": equity(etat), "verse": etat["capital"]["verse_total"], "idx": idx_now}]
    if len(pts) < 2:
        return {"disponible": False, "mois": 0.0, "points": len(pts)}
    rp, ri = chainer_points(pts)
    mois = (_date(pts[-1]["d"]) - _date(pts[0]["d"])).days / 30.4375
    return {"disponible": True, "depuis": pts[0]["d"], "jusqu_au": pts[-1]["d"], "mois": _arrondi(mois, 2),
            "poche": _arrondi(rp, 6), "indice": _arrondi(ri, 6), "ecart": _arrondi(rp - ri, 6), "points": len(pts)}


def controle_revue_12_mois(etat: dict, perf: dict, seance: str, instant: str) -> list:
    """Critère d'arrêt écrit à l'avance : après 12 mois (puis 24, …), une poche sous l'indice appelle une revue.
    Chaque échéance n'est contrôlée qu'une fois (suivi.revue_12m_k) ; le résultat est conservé dans suivi.revues_12m."""
    if not perf.get("disponible"):
        return []
    k = int(perf["mois"] // 12)
    if k < 1 or k <= etat["suivi"]["revue_12m_k"]:
        return []
    sous = perf["poche"] < perf["indice"]
    etat["suivi"]["revue_12m_k"] = k
    etat["suivi"]["revues_12m"] = (etat["suivi"]["revues_12m"] + [
        {"k": k, "date": seance, "poche": perf["poche"], "indice": perf["indice"], "sous_indice": sous}])[-10:]
    if not sous:
        return []
    c = coeur()
    return [_evenement(seance, "REVUE_12_MOIS", "", f"{12 * k} mois : poche {c.fmt_pct(perf['poche'], 1)} contre indice "
                       f"{c.fmt_pct(perf['indice'], 1)}", {"k": k, "poche": perf["poche"], "indice": perf["indice"]}, instant)]


def statut_freins(etat: dict, p: dict, date) -> dict:
    """Distance de chaque frein à son seuil (les critères d'arrêt sont écrits à l'avance dans les paramètres)."""
    d, c = p["disjoncteurs"], etat["compteurs"]
    base, sd = etat["arret"]["base"], etat["suspensions"]["discretionnaire"]
    n, somme = c["n"] - base["n"], c["somme_r"] - base["somme_r"]
    return {"disjoncteur": {"niveau": etat["disjoncteur"]["niveau"], "depuis": etat["disjoncteur"]["depuis"],
                            "drawdown": _arrondi(drawdown_poche(etat), 4), "seuil_demi_risque": d["dd_demi_risque"],
                            "seuil_gel": d["dd_gel"], "seuil_reprise": d["dd_reprise"]},
            "jambe_discretionnaire": {"suspendue": sd["active"], "plancher": d["plancher_r_discretionnaire"],
                                      "r_cumule": _arrondi(c["par_jambe"]["discretionnaire"]["somme_r"] - sd["r_ref"], 4)},
            "arret": {"actif": etat["arret"]["actif"], "motifs": list(etat["arret"]["motifs"]), "trades": n,
                      "trades_requis": d["arret_min_trades"], "esperance_r": _arrondi(somme / n, 4) if n else None,
                      "violations_mois": len(violations_du_mois(etat, date)), "violations_max": d["arret_violations_mois"]}}


def _part(n, d):
    return _arrondi(n / d, 4) if d else None


def indicateurs_processus(etat: dict) -> dict:
    """Ce que l'agent a produit, mesuré : signaux vus, dossiers soumis et issue de chacun, effet de la contre-passe, accord
    de la relecture des faits. `porte` : la porte du papier, avant la Phase 5 (0 violation, 100 % des dossiers avec une
    invalidation valide, au moins PORTE_SIGNAUX_MIN signaux journalisés), mesurés ici et jugés par l'utilisateur."""
    pr = etat["processus"]
    k, d = pr["compteurs"], pr["compteurs"]["dossiers"]
    porte = {"violations": {"valeur": len(etat["violations"]), "seuil": 0, "ok": not etat["violations"]},
             "invalidation": {"valeur": _part(d - k["sans_invalidation"], d), "seuil": 1.0, "ok": d > 0 and k["sans_invalidation"] == 0},
             "signaux": {"valeur": k["signaux"], "seuil": PORTE_SIGNAUX_MIN, "ok": k["signaux"] >= PORTE_SIGNAUX_MIN}}
    porte["ok"] = all(x["ok"] for x in porte.values())
    return {"jours_scannes": k["jours_scannes"], "signaux": k["signaux"],
            "signaux_recents": len(pr["signaux"]), "signaux_recents_suivis": sum(1 for x in pr["signaux"] if x["suite"] is not None),
            "dossiers": d, "enregistres": k["enregistres"], "rejets_contrat": k["rejets_contrat"],
            "rejets_moteur": k["rejets_moteur"], "bloques_contre_passe": k["bloques_contre_passe"],
            "invalidation_valide_pct": porte["invalidation"]["valeur"],
            "passes": k["passes"], "passes_sur_valides": k["passes_sur_valides"], "passes_decisives": k["passes_decisives"],
            "contre_passe_change_decision_pct": _part(k["passes_decisives"], k["passes_sur_valides"]),
            "faits_verifies": k["faits_verifies"], "faits_divergents": k["faits_divergents"], "faits_non_verifies": k["faits_non_verifies"],
            "faits_en_desaccord_pct": _part(k["faits_divergents"] + k["faits_non_verifies"], k["faits_verifies"]), "porte": porte}


def indicateurs_reel(etat: dict, p: dict) -> dict:
    """Mode réel : palier et sa mesure, écarts d'exécution (en R, positifs quand défavorables), plafond de la poche, stops natifs,
    confirmations attendues. Des mesures, pas des jugements."""
    r = etat["reel"]
    ex, plafond = r["execution"], (p.get("reel") or {}).get("plafond_poche_eur")
    eq, apports = equity(etat), etat["capital"]["initial"] + etat["capital"]["verse_total"]
    tenues = [x for x in etat["positions"].values() if x["unites"] > 0]
    return {"palier": mesure_palier(etat, p),
            "execution": {"entrees": ex["entrees"]["n"], "ecart_entree_moyen_r": _part(ex["entrees"]["somme_ecart_r"], ex["entrees"]["n"]),
                          "sorties": ex["sorties"]["n"], "ecart_sortie_moyen_r": _part(ex["sorties"]["somme_ecart_r"], ex["sorties"]["n"]),
                          "sorties_hors_signal": r["sorties_hors_signal"]},
            "plafond": {"eur": plafond, "poche_eur": _arrondi(eq, 2), "apports_nets_eur": _arrondi(apports, 2),
                        "depasse": _est_nombre(plafond) and max(eq, apports) > plafond + 1e-9},
            "stops_natifs": {"absents": sum(1 for x in tenues if x["stop_natif"] is None),
                             "en_retard": sum(1 for x in tenues if x["stop_natif"] is not None
                                              and x["stop_natif"] < x["stop"] * (1 - TOLERANCE_PRIX_PCT))},
            "confirmations_attendues": {"ventes": sum(len(x["a_confirmer"]) for x in etat["positions"].values())}}


def indicateurs(etat: dict, p: dict, perf: dict, date) -> dict:
    cap, eq = etat["capital"], equity(etat)
    return {"valeur": {"poche_eur": _arrondi(eq, 2), "cash_eur": _arrondi(cap["cash"], 2),
                       "investi_pct": _arrondi(1 - cap["cash"] / eq, 4) if eq > 0 else 0.0,
                       "capital_initial_eur": cap["initial"], "verse_total_eur": cap["verse_total"],
                       "plus_value_eur": _arrondi(eq - cap["initial"] - cap["verse_total"], 2)},
            "drawdown": {"actuel": _arrondi(drawdown_poche(etat), 4), "max": etat["stats"]["dd_max"],
                         "max_date": etat["stats"]["dd_max_date"], "hwm": cap["hwm"]},
            "global": kpi(etat["compteurs"]), "jambes": {j: kpi(etat["compteurs"]["par_jambe"][j]) for j in JAMBES},
            "performance": perf, "freins": statut_freins(etat, p, date), "processus": indicateurs_processus(etat),
            **({"reel": indicateurs_reel(etat, p)} if etat["mode"] == "reel" else {})}


def ordres_actifs(etat: dict) -> dict:
    """Ordres qui devraient exister chez le courtier à l'issue de la séance traitée. Un instantané, pas un delta :
    une journée manquée se corrige d'elle-même à la lecture suivante. En mode réel : les titres sont ceux que l'utilisateur
    détient, chaque position porte son stop natif confirmé et ses sorties à confirmer, et `a_confirmer` rassemble les achats
    et les ventes dont le moteur attend la confirmation ; une proposition dont le dernier jour est passé n'est plus un ordre."""
    reel = etat["mode"] == "reel"
    fin = _date(etat["derniere_seance"]) if reel and etat["derniere_seance"] else None
    achats = [{"id": x["id"], "cle": x["cle"], "jambe": x["jambe"], "unites": x["unites"], "reference": x["entree_ref"],
               "limite": x["limite_achat"], "a_partir_du": x["date_entree_prevue"], "jusqu_au": x["expire_le"],
               "stop_a_poser": x["stop"], "risque_eur": x["risque_eur"]}
              for _, x in sorted(etat["propositions"].items()) if fin is None or _date(x["expire_le"]) > fin]
    positions = []
    for _, x in sorted(etat["positions"].items()):
        pos = {"id": x["id"], "cle": x["cle"], "jambe": x["jambe"], "theme": x["theme"], "unites": unites_detenues(x),
               "date_entree": x["date_entree"], "entree": x["entree"], "dernier_cours": x["dernier_cours"],
               "stop": x["stop"], "stop_initial": x["stop_initial"], "sessions": x["sessions"],
               "tp1": None if x["tp1_pris"] else {"prix": x["tp1_prix"], "unites": x["tp1_unites"]},
               "vente_a_l_ouverture": x["ordre_sortie"]["raison"] if x["ordre_sortie"] else None,
               "r_latent": _arrondi((x["dernier_cours"] - x["entree"]) / x["R_unitaire"], 3)}
        if reel:
            pos["stop_natif"] = x["stop_natif"]
            pos["a_confirmer"] = [dict(s) for s in x["a_confirmer"]]
        positions.append(pos)
    out = {"achats": achats, "positions": positions}
    if reel:
        out["a_confirmer"] = {
            "achats": [{"id": x["id"], "cle": x["cle"], "jambe": x["jambe"], "unites": x["unites"], "limite": x["limite_achat"],
                        "du": x["date_entree_prevue"], "au": x["expire_le"], "stop_a_poser": x["stop"]}
                       for _, x in sorted(etat["propositions"].items())
                       if fin is not None and _date(x["date_entree_prevue"]) <= fin <= _date(x["expire_le"])],
            "ventes": [{"id": x["id"], "cle": x["cle"], "raison": s["raison"], "unites": s["unites"], "prix_attendu": s["prix"],
                        "depuis": s["seance"]} for _, x in sorted(etat["positions"].items()) for s in x["a_confirmer"]]}
    return out


def _evenements_a_envoyer(etat: dict, cible: dt.date, crees: list) -> list:
    """Évènements à remettre à l'agent, marqués envoyés dans l'état. Le cœur ne remet que ceux de moins de
    FENETRE_ENVOI_JOURS jours (pas de rattrapage massif d'anciennes nouvelles) ; or un rattrapage rejoue des séances plus
    anciennes dont les évènements, neufs pour l'utilisateur, ne doivent pas se perdre en silence (un stop touché il y a
    huit jours, par exemple) : ceux que ce run vient de créer sont donc toujours remis, quel que soit l'âge de leur séance."""
    c, frais, out = coeur(), set(crees), []
    for e in etat["evenements"]:
        age = (cible - _date(e.get("seance") or cible.isoformat())).days
        if e.get("notifier") and not e.get("envoye") and (e["id"] in frais or age <= c.FENETRE_ENVOI_JOURS):
            e["envoye"] = True
            out.append(dict(e))
    return out


def evaluer(p: dict, etat_prec, collecte: dict, sauvegardes=None) -> dict:
    """Exécution quotidienne. Ne modifie pas ses arguments ; déterministe (mêmes entrées, mêmes sorties).

    Modes : OFFICIEL (une séance à traiter), RATTRAPAGE (plusieurs), CONTROLE (déjà traitée : aucune écriture),
    BLOQUE_DONNEES (une donnée douteuse : l'état n'avance pas, seule l'alerte est écrite) et BLOQUE_RATTRAPAGE
    (retard supérieur à LIMITE_RATTRAPAGE séances). Lève ErreurEtat (aucun état intègre, état incohérent avec les
    paramètres) ou ErreurParams (mode réel sans bloc reel)."""
    exiger_mode(p)
    c = coeur()
    etat0, origine, erreurs_courant = restaurer_etat(copy.deepcopy(etat_prec), copy.deepcopy(sauvegardes or []))
    if etat0 is None:
        raise ErreurEtat(erreurs_courant)
    incoherences = controle_coherence(p, etat0)
    if incoherences:
        raise ErreurEtat(incoherences)
    ctx = contexte_depuis_collecte(collecte, p)
    series = series_depuis_collecte(collecte, p)
    cible, instant = ctx["seances"]["XPAR"], ctx["maintenant"].isoformat()
    run = collecte.get("run") or {}
    mode = determiner_mode(etat0, cible)
    etat = copy.deepcopy(etat0)
    evts, blocages, traitees = [], [], []
    if mode["mode"] in ("OFFICIEL", "RATTRAPAGE"):
        a_traiter = [_date(x) for x in mode["seances_a_traiter"]]
        blocages = controler_donnees(p, etat, ctx, series, a_traiter)
        if blocages:
            mode = {**mode, "mode": "BLOQUE_DONNEES", "raison": "données douteuses : " + ", ".join(b["cle"] for b in blocages)}
            evts.append(_evenement(cible.isoformat(), "DONNEE_BLOQUANTE", "",
                                   " ; ".join(f"{b['cle']} : {', '.join(b['motifs'])}" for b in blocages),
                                   {"blocages": blocages}, instant))
        else:
            rejouer = rejouer_seance_reelle if p["mode"] == "reel" else rejouer_seance
            for s in a_traiter:
                evts += rejouer(etat, p, s, series, instant)
                traitees.append(s.isoformat())
    elif mode["mode"] == "BLOQUE_RATTRAPAGE":
        evts.append(_evenement(cible.isoformat(), "RATTRAPAGE_TROP_LONG", "", mode["raison"], {}, instant))
    d_etat = _date(etat["derniere_seance"]) if etat["derniere_seance"] else None
    perf = performance(etat, d_etat, _indice_a(series, p, d_etat)) if d_etat else {"disponible": False, "mois": 0.0, "points": 0}
    if traitees:
        evts += controle_revue_12_mois(etat, perf, cible.isoformat(), instant)
    ecrire = mode["mode"] != "CONTROLE"
    a_jour = etat["derniere_seance"] == cible.isoformat()
    sc = scan(p, etat, collecte, ctx, series) if a_jour else None
    crees, a_envoyer = [], []
    if ecrire:
        for e in evts:
            if c.ajouter_evenement(etat, e)[1]:
                crees.append(e["id"])
        etat["run_seq"] = etat0["run_seq"] + 1
        etat["journal_runs"] = (etat["journal_runs"] + [{
            "run_id": run.get("run_id"), "instant": instant, "mode": mode["mode"], "seance": cible.isoformat(),
            "seances": traitees, "evenements_crees": crees, "version": VERSION}])[-c.JOURNAL_RUNS_MAX:]
        a_envoyer = _evenements_a_envoyer(etat, cible, crees)      # marqués envoyés avant le scellement
        c.purger_evenements(etat, cible)
        if sc is not None:
            journaliser_signaux(etat, sc)
        sceller(etat)
    ids_avant = {x["id"] for x in etat0["journal"]}
    modifie = ecrire or origine != "COURANT"
    return {"version": VERSION, "mode_poche": p["mode"], "mode": mode, "origine_etat": origine, "erreurs_etat_courant": erreurs_courant,
            "seances_traitees": traitees, "blocages": blocages, "evenements": evts, "evenements_crees": crees,
            "a_envoyer": a_envoyer, "trades_clos": [x for x in etat["journal"] if x["id"] not in ids_avant],
            "indicateurs": indicateurs(etat, p, perf, d_etat or cible), "ordres": ordres_actifs(etat),
            "scan": sc, "etat": etat, "etat_modifie": modifie, "sauvegardes": [etat0] if modifie else list(sauvegardes or [])[:1]}


# ════════════════════════════════════════════════════════════════════════════
# 11. Notifications et rapport (texte produit par le code, aucun commentaire à compléter par l'agent)
# ════════════════════════════════════════════════════════════════════════════

def _r(x, n=2) -> str:
    return "n.d." if x is None else ("+" if x > 0 else "") + coeur().fmt_nombre(x, n) + " R"


def _pct_signe(x, n=1) -> str:
    return "n.d." if x is None else ("+" if x > 0 else "") + coeur().fmt_pct(x, n)


def _motif(code: str) -> str:
    return LIBELLES_MOTIFS.get(code, code)


def _texte_notification(e: dict, reel: bool = False):
    """(push, message) d'un évènement. Le push tient en une ligne, sans montant en euros (écran verrouillé)."""
    c, d, cle = coeur(), e.get("donnees") or {}, e.get("cle") or ""
    ligne = f"**PO · {LIBELLES_EVENEMENTS.get(e['type'], e['type'])}" + (f" · {cle}" if cle else "") \
            + f"** (séance du {c.fmt_date(e['seance'])}, réf. {e['id']})"
    corps = [ligne, ""]
    if e["type"] == "ENTREE_EXECUTEE":
        push = f"PO {cle} : achat simulé exécuté à l'ouverture ({d.get('jambe')}). Voir le rapport."
        corps.append(f"- {d.get('unites')} titre(s) à {c.fmt_eur(d.get('prix'))} ; stop {c.fmt_eur(d.get('stop'))} ; "
                     f"objectif TP1 {c.fmt_eur(d.get('tp1'))} ; risque {c.fmt_eur(d.get('risque_eur'))}.")
        corps.append("- Simulation : rien à reproduire chez le courtier tant que le passage au réel n'est pas décidé (passage-reel).")
    elif e["type"] == "ENTREE_ANNULEE":
        push = f"PO {cle} : achat annulé ({_motif(e['detail'])}). Retirer l'ordre s'il a été placé."
        corps.append(f"- Motif : {_motif(e['detail'])}.")
    elif e["type"] == "SORTIE_PLANIFIEE":
        push = f"PO {cle} : sortie décidée, " + ("à passer pour la prochaine ouverture." if reel else "exécutée à la prochaine ouverture.")
        corps.append(f"- {e['detail']}.")
    elif e["type"] == "POSITION_CLOTUREE":
        push = f"PO {cle} : position clôturée ({_r(d.get('R_net'))}, {d.get('raison')})."
        corps.append(f"- Entrée du {c.fmt_date(d.get('date_entree'))} à {c.fmt_eur(d.get('entree'))}, sortie moyenne "
                     f"{c.fmt_eur(d.get('sortie_moy'))}, {d.get('sessions')} séance(s) ; résultat net de coûts {_r(d.get('R_net'), 3)} "
                     f"({c.fmt_eur(d.get('pnl_eur'))}), motif {d.get('raison')}.")
    elif e["type"] == "DISJONCTEUR_RISQUE_DIVISE":
        push = "PO : drawdown de la poche, risque par trade divisé par 2 jusqu'au retour sous le seuil de reprise."
        corps.append(f"- {e['detail']}.")
    elif e["type"] == "DISJONCTEUR_GEL":
        push = "PO : GEL de la poche, plus aucune entrée ; revue obligatoire."
        corps.append(f"- {e['detail']}. Seule une décision humaine motivée (decision LEVER_GEL) lève le gel.")
    elif e["type"] == "JAMBE_SUSPENDUE":
        push = "PO : jambe discrétionnaire suspendue (plancher de R atteint) ; revue obligatoire."
        corps.append(f"- {e['detail']}. Levée par décision humaine motivée (LEVER_SUSPENSION).")
    elif e["type"] == "ARRET_POCHE":
        push = "PO : ARRÊT de la poche (critère d'arrêt atteint) ; revue obligatoire."
        corps.append(f"- {e['detail']}. Aucune entrée jusqu'à une décision humaine motivée (LEVER_ARRET).")
    elif e["type"] == "DONNEE_BLOQUANTE":
        n = len(d.get("blocages", []))
        push = f"PO : séance non traitée, données douteuses sur {n} ligne(s). Voir le rapport."
        corps += [f"- {b['cle']} : {', '.join(b['motifs'])}" + (f" ({b['detail']})" if b.get("detail") else "") for b in d.get("blocages", [])]
        corps.append("- L'état n'a pas avancé ; la prochaine exécution reprendra cette séance.")
    elif e["type"] == "RATTRAPAGE_TROP_LONG":
        push = "PO : retard trop long, séance non traitée ; revue manuelle des positions."
        corps.append(f"- {e['detail']}.")
    elif e["type"] == "REVUE_12_MOIS":
        push = "PO : 12 mois écoulés, poche sous l'indice de référence ; revue prévue."
        corps.append(f"- {e['detail']}. Critère d'arrêt écrit à l'avance : revue de la stratégie.")
    elif e["type"] == "ENTREE_A_CONFIRMER":
        push = f"PO {cle} : achat à confirmer s'il a été exécuté ; sinon l'ordre reste actif jusqu'à son terme."
        corps.append(f"- {e['detail']}. Exécuté : `decision --type CONFIRMER_ACHAT --id {d.get('id')}` avec le prix et les frais réels. "
                     "Non exécuté : rien à faire, retirer l'ordre au terme de sa validité.")
    elif e["type"] == "ENTREE_NON_CONFIRMEE":
        push = f"PO {cle} : proposition expirée sans confirmation ; retirer l'ordre d'achat s'il est encore actif."
        corps.append(f"- {e['detail']}. Un achat exécuté et non confirmé n'est pas suivi par le moteur (ni stop, ni sortie, ni R).")
    elif e["type"] == "SORTIE_A_CONFIRMER":
        push = f"PO {cle} : vente à confirmer ({d.get('raison')}). Voir le rapport."
        corps.append(f"- {e['detail']}. Vente exécutée (stop natif, objectif ou ordre passé) : `decision --type CONFIRMER_VENTE --id {d.get('id')}` "
                     "avec les titres, le prix et les frais réels. Non exécutée : la vendre, ou `SORTIE_NON_EXECUTEE` (violation).")
    elif e["type"] == "CONFIRMATION_ATTENDUE":
        push = f"PO {cle} : vente signalée le {c.fmt_date(d.get('depuis'), False)}, toujours sans confirmation."
        corps.append(f"- {e['detail']}. Confirmer la vente (CONFIRMER_VENTE) ou déclarer qu'elle n'a pas eu lieu (SORTIE_NON_EXECUTEE).")
    elif e["type"] == "STOP_NATIF_ABSENT":
        push = f"PO {cle} : aucun stop natif confirmé" + (" : violation enregistrée." if d.get("violation") else " ; à poser avant l'ouverture.")
        corps.append(f"- {e['detail']}. Poser l'ordre stop chez le courtier puis `decision --type CONFIRMER_STOP --id {d.get('id')} --niveau …`.")
    elif e["type"] == "STOP_A_RELEVER":
        push = f"PO {cle} : stop natif à relever chez le courtier."
        corps.append(f"- {e['detail']}. Relever l'ordre stop puis le confirmer (CONFIRMER_STOP). Une alerte, pas une violation.")
    else:
        push = f"PO : {LIBELLES_EVENEMENTS.get(e['type'], e['type'])} {cle}".strip()
        corps.append(f"- {e['detail']}.")
    corps += ["", "*Ce programme ne passe aucun ordre : les ordres et leur confirmation sont les vôtres. Analyse, pas conseil réglementé.*"
              if reel else "*Aucun ordre n'a été passé. Simulation. Analyse, pas conseil réglementé.*"]
    return push, "\n".join(corps)


def composer_notifications(res: dict) -> list:
    """Textes prêts à envoyer pour les évènements remis par evaluer (`a_envoyer`)."""
    out, cible, reel = [], res["mode"]["seance_cible"], res.get("mode_poche") == "reel"
    for e in res["a_envoyer"]:
        push, message = _texte_notification(e, reel)
        if e["seance"] != cible:                      # évènement d'une séance rejouée en rattrapage : le dater
            push = f"({coeur().fmt_date(e['seance'])}) " + push
        out.append({"id": e["id"], "push": (f"[{e['id']}] " + push)[:199], "message": message})
    return out


def _titres_du_plan(x: dict) -> int:
    """Titres que le plan garde pour une position de `ordres_actifs` en mode réel : les titres détenus moins ceux dont la vente est
    déjà signalée. Zéro : tout est à vendre, il n'y a plus ni stop à poser ni objectif à placer, seule la vente à confirmer compte."""
    return x["unites"] - sum(s["unites"] for s in x["a_confirmer"])


def _rapport_reel(res: dict) -> dict:
    """Parties du rapport propres au mode réel (texte produit par le code) : alertes, positions (titres confirmés, stop requis et stop
    natif), ce que le moteur attend de l'utilisateur, ordres à avoir en place, bilan d'exécution, palier et plafond."""
    c = coeur()
    fe, fd, fp, fn = c.fmt_eur, c.fmt_date, c.fmt_pct, c.fmt_nombre
    etat, ind, ordres = res["etat"], res["indicateurs"], res["ordres"]
    rl, att, P = ind["reel"], ordres["a_confirmer"], ordres["positions"]
    sn, pl, ex = rl["stops_natifs"], rl["plafond"], rl["execution"]
    alertes = []
    if att["achats"]:
        alertes.append(f"**{len(att['achats'])} achat(s) à confirmer** s'ils ont été exécutés (voir « À confirmer »).")
    if att["ventes"]:
        alertes.append(f"**{len(att['ventes'])} sortie(s) signalée(s) à confirmer** : le moteur ne les considère pas exécutées tant que "
                       "vous ne les avez pas confirmées.")
    if sn["absents"]:
        alertes.append(f"**{sn['absents']} position(s) sans stop natif confirmé** : une position sans stop chez le courtier n'est pas protégée.")
    if sn["en_retard"]:
        alertes.append(f"{sn['en_retard']} stop(s) natif(s) sous le stop requis : à relever chez le courtier.")
    if pl["depasse"]:
        alertes.append(f"**Plafond dépassé** : poche {fe(pl['poche_eur'], 0)} (apports nets {fe(pl['apports_nets_eur'], 0)}) pour un plafond déclaré de "
                       f"{fe(pl['eur'], 0)} ; aucun versement n'est accepté.")
    positions = [f"**Positions détenues ({len(P)})** (titres confirmés par vous)"]
    if P:
        positions += ["| Ligne | Jambe | Titres | Entrée | Cours | Stop requis | Stop natif | TP1 | R latent | Séances |",
                      "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for x in P:
            tp1 = "pris" if x["tp1"] is None else fn(x["tp1"]["prix"])
            positions.append(f"| {x['cle']} | {x['jambe']} | {x['unites']} | {fn(x['entree'])} | {fn(x['dernier_cours'])} | {fn(x['stop'])} | "
                             f"{'ABSENT' if x['stop_natif'] is None else fn(x['stop_natif'])} | {tp1} | {_r(x['r_latent'])} | {x['sessions']} |")
    else:
        positions.append("Aucune position.")
    a_conf = ["**À confirmer** (ce que le moteur attend de vous)"]
    for a in att["achats"]:
        a_conf.append(f"- ACHAT {a['cle']} ({a['id']}) : {a['unites']} titre(s), limite {fe(a['limite'])}, valable du {fd(a['du'], False)} au "
                      f"{fd(a['au'], False)}. Exécuté : CONFIRMER_ACHAT avec le prix et les frais réels ; non exécuté : rien à confirmer.")
    for v in att["ventes"]:
        a_conf.append(f"- VENTE {v['cle']} ({v['id']}) : {v['raison']}, {v['unites']} titre(s), prix attendu {fe(v['prix_attendu'])}, signalée le "
                      f"{fd(v['depuis'], False)}. CONFIRMER_VENTE avec le prix et les frais réels, ou SORTIE_NON_EXECUTEE.")
    for x in P:
        # Un stop se pose ou se relève pour les titres que le plan garde ; ceux dont la vente est signalée n'en ont plus besoin
        # (même règle que les alertes de stop natif d'indicateurs_reel et les évènements STOP_NATIF_ABSENT / STOP_A_RELEVER).
        if _titres_du_plan(x) < 1:
            continue
        if x["stop_natif"] is None:
            a_conf.append(f"- STOP {x['cle']} ({x['id']}) : aucun stop natif confirmé ; poser l'ordre à {fe(x['stop'])} puis CONFIRMER_STOP.")
        elif x["stop_natif"] < x["stop"] * (1 - TOLERANCE_PRIX_PCT):
            a_conf.append(f"- STOP {x['cle']} ({x['id']}) : stop natif à {fe(x['stop_natif'])}, stop requis {fe(x['stop'])} ; relever puis CONFIRMER_STOP.")
    if len(a_conf) == 1:
        a_conf.append("Rien à confirmer.")
    ordres_en_place = []
    for a in ordres["achats"]:
        ordres_en_place.append(f"- ACHAT {a['cle']} ({a['jambe']}) : {a['unites']} titre(s), limite {fe(a['limite'])} (référence {fe(a['reference'])}), "
                               f"valable du {fd(a['a_partir_du'], False)} au {fd(a['jusqu_au'], False)} ; dès l'exécution : stop {fe(a['stop_a_poser'])}")
    for x in P:
        if _titres_du_plan(x) < 1:
            continue                                      # tout est signalé à la vente : « À confirmer » le dit, aucun ordre n'est à garder
        s = f"- {x['cle']} : {x['unites']} titre(s) détenu(s), stop natif à {fe(x['stop'])}"
        if x["tp1"]:
            s += f" ; vente de {x['tp1']['unites']} titre(s) à {fe(x['tp1']['prix'])} (TP1)"
        if x["vente_a_l_ouverture"]:
            s += f" ; **vendre tout à l'ouverture** ({x['vente_a_l_ouverture']})"
        ordres_en_place.append(s)
    pal = rl["palier"]
    crit = pal["criteres"]
    noms = (("trades", f"trades {crit['trades']['valeur']}/{crit['trades']['seuil']}"),
            ("esperance", f"espérance {_r(crit['esperance']['valeur'], 3)} (> 0)"),
            ("violations", f"{crit['violations']['valeur']} violation(s) (0 exigée)"),
            ("drawdown", f"drawdown max {fp(crit['drawdown']['valeur'], 1)} (< {fp(crit['drawdown']['seuil'], 0)})"),
            ("indice", "face à l'indice " + (_pct_signe(crit["indice"]["valeur"]) if crit["indice"]["valeur"] is not None else "n.d.") + " (≥ 0)"),
            ("freins", f"freins {crit['freins']['valeur']}"), ("confirmations", f"{crit['confirmations']['valeur']} sortie(s) en attente"))
    bilan = [f"**Exécution réelle** : {ex['entrees']} entrée(s) confirmée(s), écart moyen {_r(ex['ecart_entree_moyen_r'], 3)} ; "
             f"{ex['sorties']} sortie(s) signalée(s) confirmée(s), écart moyen {_r(ex['ecart_sortie_moyen_r'], 3)} (positif : défavorable) ; "
             f"sorties hors signal : {ex['sorties_hors_signal']}",
             f"**Palier {pal['palier']}** depuis le {fd(pal['depuis'])} (risque par trade : {fp(PALIERS_REEL[pal['palier']], 2)} au plus) · mesure du palier suivant : "
             + " · ".join(f"{texte} {'✓' if crit[cle]['ok'] else '✗'}" for cle, texte in noms)
             + (" → mesure remplie : le passage au palier suivant reste votre décision (PASSER_PALIER), jamais automatique." if pal["ok"]
                else (" → dernier palier." if pal["suivant"] is None else " → mesure non remplie.")),
             f"**Plafond de la poche** : valeur {fe(pl['poche_eur'], 0)}, apports nets {fe(pl['apports_nets_eur'], 0)}, plafond déclaré {fe(pl['eur'], 0)}."]
    clos = etat["journal"][-5:]
    if clos:
        bilan += ["", "**Derniers trades clos**", "| Ligne | Jambe | Entrée | Sortie | Séances | Résultat | Motif |", "| --- | --- | --- | --- | --- | --- | --- |"]
        bilan += [f"| {t['cle']} | {t['jambe']} | {fd(t['date_entree'], False)} à {fn(t['entree'])} | {fd(t['date_sortie'], False)} à "
                  f"{fn(t['sortie_moy'])} | {t['sessions']} | {_r(t['R_net'])} ({fe(t['pnl_eur'], 0)}) | {t['raison']} |" for t in clos]
    return {"alertes": alertes, "positions": positions, "a_confirmer": a_conf, "ordres": ordres_en_place, "bilan": bilan}


def rapport(p: dict, res: dict) -> str:
    """Rapport quotidien en français, entièrement produit par le code."""
    c = coeur()
    fe, fd, fp, fn = c.fmt_eur, c.fmt_date, c.fmt_pct, c.fmt_nombre
    etat, m, ind, ordres = res["etat"], res["mode"], res["indicateurs"], res["ordres"]
    cible = _date(m["seance_cible"])
    reel = res.get("mode_poche") == "reel"
    R = _rapport_reel(res) if reel else None
    if reel:
        L = [f"**Poche offensive — RÉEL (palier {etat['reel']['palier']['numero']})** · séance du {fd(cible)} · mode {m['mode']} · run n° {etat['run_seq']}",
             "*Ce programme ne passe aucun ordre : vous passez les ordres chez le courtier et vous les confirmez. Le rapport ne décrit que ce que vous avez confirmé.*", ""]
    else:
        L = [f"**Poche offensive — SIMULATION (papier)** · séance du {fd(cible)} · mode {m['mode']} · run n° {etat['run_seq']}",
             "*Aucun ordre n'a été passé. Les exécutions décrites sont simulées (ouverture de séance, coûts compris).*", ""]
    al = list(R["alertes"]) if reel else []
    if res["origine_etat"] != "COURANT":
        al.append(f"**État restauré depuis la sauvegarde ({res['origine_etat']})** : l'état courant était illisible "
                  f"({(res['erreurs_etat_courant'] or ['?'])[0]}). Vérifier le document d'état.")
    if m["mode"] == "BLOQUE_DONNEES":
        al.append("**Séance non traitée : données douteuses.** L'état n'a pas avancé ; corriger la collecte puis relancer.")
        al += ["  - " + b["cle"] + " : " + ", ".join(b["motifs"]) + (f" ({b['detail']})" if b.get("detail") else "") for b in res["blocages"]]
    elif m["mode"] == "BLOQUE_RATTRAPAGE":
        al.append(f"**Séance non traitée : {m['raison']}.** Vérifier positions et stops chez le courtier, puis repartir d'un état daté.")
    elif m["mode"] == "CONTROLE":
        al.append(f"Contrôle : {m['raison']} ; l'état n'est pas modifié.")
    fr = ind["freins"]
    if etat["arret"]["actif"]:
        al.append("**ARRÊT de la poche** : " + " ; ".join(etat["arret"]["motifs"]) + ". Aucune entrée ; revue obligatoire. "
                  "Les positions ouvertes gardent leur stop et leur plan de sortie.")
    if fr["disjoncteur"]["niveau"] == "GEL":
        al.append(f"**GEL** depuis le {fd(fr['disjoncteur']['depuis'])} : drawdown {fp(fr['disjoncteur']['drawdown'], 1)}, "
                  "plus aucune entrée ; revue obligatoire.")
    elif fr["disjoncteur"]["niveau"] == "RISQUE_DIVISE":
        al.append(f"**Risque divisé par 2** depuis le {fd(fr['disjoncteur']['depuis'])} : drawdown {fp(fr['disjoncteur']['drawdown'], 1)} "
                  f"(retour au régime normal sous {fp(fr['disjoncteur']['seuil_reprise'], 0)}).")
    if fr["jambe_discretionnaire"]["suspendue"]:
        al.append("**Jambe discrétionnaire suspendue** : plancher de R cumulé atteint ; revue obligatoire.")
    if al:
        L += ["**Alertes**"] + [(x if x.startswith("  ") else "- " + x) for x in al] + [""]
    v, dd = ind["valeur"], ind["drawdown"]
    L += [f"**Valeur de la poche** : {fe(v['poche_eur'], 0)} (capital {fe(v['capital_initial_eur'], 0)}, versements "
          f"{fe(v['verse_total_eur'], 0)}, plus-value {fe(v['plus_value_eur'], 0)}) · cash {fe(v['cash_eur'], 0)} · "
          f"investi {fp(v['investi_pct'], 0)} · drawdown {fp(dd['actuel'], 1)} (maximum {fp(dd['max'], 1)})", ""]
    P = ordres["positions"]
    if reel:
        L += R["positions"] + [""] + R["a_confirmer"] + [""]
    else:
        L.append(f"**Positions ouvertes ({len(P)})**")
        if P:
            L += ["| Ligne | Jambe | Titres | Entrée | Cours | Stop | TP1 | R latent | Séances |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
            for x in P:
                tp1 = "pris" if x["tp1"] is None else fn(x["tp1"]["prix"])
                L.append(f"| {x['cle']} | {x['jambe']} | {x['unites']} | {fn(x['entree'])} | {fn(x['dernier_cours'])} | "
                         f"{fn(x['stop'])} | {tp1} | {_r(x['r_latent'])} | {x['sessions']} |")
        else:
            L.append("Aucune position.")
        L.append("")
    if res["evenements"]:
        L.append("**Ce qui a changé**")
        for e in res["evenements"]:
            d_ = e.get("donnees") or {}
            if e["type"] in ("ENTREE_ANNULEE", "ENTREE_NON_EXECUTEE"):
                detail = _motif(e["detail"])
            elif e["type"] == "STOP_RELEVE" and "nouveau" in d_:
                detail = f"{fn(d_['ancien'])} → {fn(d_['nouveau'])}"
            elif e["type"] == "POSITION_CLOTUREE" and "R_net" in d_:
                detail = f"{_r(d_['R_net'])} net de coûts ({d_['raison']})"
            else:
                detail = e["detail"]
            L.append(f"- {fd(e['seance'], False)} · {LIBELLES_EVENEMENTS.get(e['type'], e['type'])}"
                     + (f" · {e['cle']}" if e["cle"] else "") + (f" : {detail}" if detail else ""))
        L.append("")
    if res["trades_clos"]:
        L += ["**Trades clôturés**", "| Ligne | Jambe | Entrée | Sortie | Séances | Résultat | Motif |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for t in res["trades_clos"]:
            L.append(f"| {t['cle']} | {t['jambe']} | {fd(t['date_entree'], False)} à {fn(t['entree'])} | {fd(t['date_sortie'], False)} à "
                     f"{fn(t['sortie_moy'])} | {t['sessions']} | {_r(t['R_net'])} ({fe(t['pnl_eur'], 0)}) | {t['raison']} |")
        L.append("")
    suivante = c.seance_suivante(cible, "XPAR")
    L.append(f"**À avoir en place avant l'ouverture du {fd(suivante, False)}** (instantané : il remplace les ordres existants)")
    lignes = []
    if reel:
        lignes = R["ordres"]
    else:
        for a in ordres["achats"]:
            lignes.append(f"- ACHAT {a['cle']} ({a['jambe']}) : {a['unites']} titre(s), limite {fe(a['limite'])} (référence {fe(a['reference'])}), "
                          f"valable du {fd(a['a_partir_du'], False)} au {fd(a['jusqu_au'], False)} ; dès l'exécution : stop {fe(a['stop_a_poser'])}")
        for x in P:
            s = f"- {x['cle']} : stop {fe(x['stop'])}"
            if x["tp1"]:
                s += f" ; vente de {x['tp1']['unites']} titre(s) à {fe(x['tp1']['prix'])} (TP1)"
            if x["vente_a_l_ouverture"]:
                s += f" ; **vendre tout à l'ouverture** ({x['vente_a_l_ouverture']})"
            lignes.append(s)
    L += (lignes or ["Rien à placer."]) + [""]
    sc = res.get("scan")
    if sc:
        ver = sc["verdicts"]
        longs = [k for k in sc["candidats"] if ver[k]["verdict"] == "LONG_OK"]
        veille = [k for k in sc["candidats"] if ver[k]["verdict"] == "EN_VEILLE"]
        L.append("**Candidats du jour** (cascade déterministe ; l'agent doit encore recouper et argumenter)")
        for k in longs:
            v_ = ver[k]
            t = v_.get("apercu_taille") or {}
            L.append(f"- {k} : LONG_OK, entrée de référence {fe(v_['entree_ref'])}, stop suggéré {fe(v_['stop_suggere'])}"
                     + (f", taille indicative {t['unites']} titre(s) (risque {fe(t['risque_eur'])})" if t.get("unites") else ""))
        if veille:
            L.append("- En veille (filtres passés, pas de déclencheur) : " + ", ".join(veille))
        if not longs and not veille:
            L.append("- Aucun candidat : NO_TRADE sur tout l'univers.")
        L.append("")
        if sc["a_documenter"]:
            L.append("**Faits à documenter** (seuls ces faits empêchent la cascade d'aboutir ; « non fourni » plutôt que d'inventer)")
            L += [f"- {_propre(k, 30)} : " + ", ".join(f"{champ} ({statut})" for champ, statut in m.items())
                  for k, m in sc["a_documenter"].items()]
            L.append("")
        if sc["faits_refus"]:
            L.append("**Faits refusés par le contrôle** (traités comme absents)")
            L += [f"- {_propre(r['cle'] or '?', 30)}" + (f" · {_propre(r['champ'], 30)}" if r["champ"] else "")
                  + f" : {', '.join(r['codes'])} ({_propre(r['detail'], 200)})" for r in sc["faits_refus"]]
            L.append("")
    pi = ind["processus"]
    pt = pi["porte"]
    L += ["**Processus de l'agent** (mesuré par le code ; une mesure, pas un jugement)",
          f"- Signaux journalisés : {pi['signaux']} sur {pi['jours_scannes']} séance(s) scannée(s) · dossiers soumis : {pi['dossiers']} "
          f"(enregistrés {pi['enregistres']}, refusés par le contrat {pi['rejets_contrat']}, par le validateur {pi['rejets_moteur']}, "
          f"bloqués par la contre-passe {pi['bloques_contre_passe']})",
          f"- Dossiers avec une invalidation valide : {fp(pi['invalidation_valide_pct'], 0)} · la contre-passe a changé la décision dans "
          f"{pi['passes_decisives']} cas sur {pi['passes_sur_valides']} · faits relus en désaccord ou non relus : "
          f"{pi['faits_divergents'] + pi['faits_non_verifies']} sur {pi['faits_verifies']}"]
    if not reel:
        L += ["- Porte du papier (avant la Phase 5) : "
              + " · ".join(f"{nom} {'✓' if pt[cle]['ok'] else '✗'}" for nom, cle in (
                  (f"{pt['violations']['valeur']} violation(s) (0 exigée)", "violations"),
                  (f"invalidations valides {fp(pt['invalidation']['valeur'], 0)} (100 % exigés)", "invalidation"),
                  (f"signaux {pt['signaux']['valeur']}/{pt['signaux']['seuil']}", "signaux")))
              + (" → remplie (le passage à la Phase 5 reste votre décision)." if pt["ok"] else " → non remplie.")]
    L.append("")
    L.append("**Indicateurs en R** (multiples du risque initial, nets de coûts)")
    L += ["| | Global | Systématique | Discrétionnaire |", "| --- | --- | --- | --- |"]
    cols = [ind["global"], ind["jambes"]["systematique"], ind["jambes"]["discretionnaire"]]

    def ligne(nom, f):
        return f"| {nom} | " + " | ".join(f(k) for k in cols) + " |"

    L += [ligne("Trades clos", lambda k: str(k["n"])), ligne("Espérance", lambda k: _r(k["esperance_r"], 3)),
          ligne("Erreur-type", lambda k: _r(k["erreur_type_r"], 3).lstrip("+") if k["erreur_type_r"] is not None else "n.d."),
          ligne("Taux de réussite", lambda k: fp(k["taux_reussite"], 0)),
          ligne("Gain moyen / perte moyenne", lambda k: f"{_r(k['gain_moyen_r'])} / {_r(k['perte_moyenne_r'])}"),
          ligne("Profit factor", lambda k: fn(k["profit_factor"])), ligne("Total", lambda k: _r(k["total_r"]))]
    g = ind["global"]
    mini = p["disjoncteurs"]["arret_min_trades"]
    if g["n"] < mini:
        L.append(f"Lecture : {g['n']} trade(s) clos sur {mini} nécessaires avant tout critère d'arrêt statistique ; l'espérance mesurée "
                 "n'est pas encore interprétable"
                 + (f" (il en faudrait ≈ {g['trades_pour_erreur_0_1']} pour une erreur-type de 0,1 R)." if g["trades_pour_erreur_0_1"] else "."))
    elif not g["significatif"]:
        L.append("Lecture : l'espérance reste à moins de 2 erreurs-types de zéro ; son signe n'est pas établi.")
    L += ["La jambe discrétionnaire ne se juge pas statistiquement (trop peu de trades) : son garde-fou est le plancher de R cumulé.", ""]
    pf = ind["performance"]
    if pf["disponible"]:
        L.append(f"**Face à l'indice** depuis le {fd(pf['depuis'])} ({fn(pf['mois'], 1)} mois) : poche {_pct_signe(pf['poche'])}, indice "
                 f"{_pct_signe(pf['indice'])}, écart {_pct_signe(pf['ecart'])} (prix, hors dividendes ; versements neutralisés ; "
                 "le cash inactif pèse sur la poche).")
    else:
        L.append("**Face à l'indice** : indisponible (moins de deux points de valorisation hebdomadaires).")
    ar = fr["arret"]
    L += [f"**Freins** : drawdown {fp(fr['disjoncteur']['drawdown'], 1)} (risque divisé à {fp(fr['disjoncteur']['seuil_demi_risque'], 0)}, "
          f"gel à {fp(fr['disjoncteur']['seuil_gel'], 0)}) · jambe discrétionnaire {_r(fr['jambe_discretionnaire']['r_cumule'], 1)} "
          f"(plancher {_r(fr['jambe_discretionnaire']['plancher'], 0)}) · arrêt : {ar['trades']}/{ar['trades_requis']} trades, "
          f"{ar['violations_mois']}/{ar['violations_max']} violations ce mois-ci", ""]
    if reel:
        L += R["bilan"] + ["", "*Analyse, pas conseil réglementé. Ce programme ne passe aucun ordre ; il ne connaît que ce que vous confirmez.*"]
    else:
        L.append("*Simulation. Analyse, pas conseil réglementé. Aucun ordre n'a été passé.*")
    return "\n".join(L)


# ════════════════════════════════════════════════════════════════════════════
# 11b. Rendu du dossier et notification de proposition (texte produit par le code)
# ════════════════════════════════════════════════════════════════════════════

LIBELLES_ISSUES = {"ENREGISTREE": "ENREGISTRÉE (exécution simulée à la prochaine ouverture)",
                   "ENREGISTRABLE": "ENREGISTRABLE (rien n'est écrit : vérification seulement)",
                   "A_COMPLETER": "DOSSIER RECEVABLE, contre-passe à produire",
                   "REJETEE_CONTRAT": "REFUSÉE : le contrat n'est pas respecté", "REJETEE_MOTEUR": "REFUSÉE par le validateur de la poche",
                   "BLOQUEE_CONTRE_PASSE": "BLOQUÉE par la contre-passe"}


LIBELLES_ISSUES_REEL = {"ENREGISTREE": "ENREGISTRÉE (ordre d'achat à passer par vous ; à confirmer une fois exécuté)"}


def _propre(texte, n=300) -> str:
    """Texte d'agent mis sur une seule ligne, sans caractère de contrôle, et neutralisé pour le Markdown : il ne peut ni ouvrir
    un titre, ni créer un lien, ni fausser un tableau du rapport où il figure. Le texte du fichier source n'est pas modifié."""
    t = " ".join("".join(ch if ch.isprintable() else " " for ch in str(texte)).split())
    t = t if len(t) <= n else t[:n - 1] + "…"
    t = re.sub(r"([\\`*_\[\]<>|#!~])", r"\\\1", t)
    return t.replace("://", ":\\/\\/")            # un lien écrit dans le texte n'est pas cliquable


def rendre_dossier(p: dict, res: dict, dossier, contre_passe) -> str:
    """Dossier lisible : issue, ordres à passer, texte de l'agent (cité, non vérifié), faits avec leur source, contre-passe,
    contrôles. Tout le texte de l'agent passe par `_propre`."""
    c = coeur()
    fe, fd, fn = c.fmt_eur, c.fmt_date, c.fmt_nombre
    v, cp = res["validation"], res["contre_passe"]
    brut = dossier.get("proposition") if isinstance(dossier, dict) and isinstance(dossier.get("proposition"), dict) else {}
    reel = p.get("mode") == "reel"
    issue = LIBELLES_ISSUES_REEL.get(res["issue"]) if reel else None
    L = [f"**Dossier de proposition — {_propre(res['cle'] or '?', 30)} ({_propre(res['jambe'] or '?', 20)})** · séance du {fd(res['seance'])}"
         f" · empreinte du dossier {res['empreinte_dossier'] or 'n.d.'}",
         f"**Issue : {issue or LIBELLES_ISSUES.get(res['issue'], res['issue'])}**", ""]
    if res["erreurs"]:
        L += ["**Refus et avis**"] + [f"- {x['etape']} · {x['code']}" + (f" : {_propre(x['detail'], 240)}" if x["detail"] else "")
                                    for x in res["erreurs"]] + [""]
    if v and v["valide"] and res["issue"] in ("ENREGISTREE", "ENREGISTRABLE", "A_COMPLETER"):
        # seul un dossier enregistré donne des ordres à passer ; refusé ou bloqué, il n'en donne aucun
        t, pl = v["taille"], v["plan_sortie"]
        L += ["**Ordres à passer** (par vous, chez le courtier ; rien n'est passé par ce programme)" if res["issue"] == "ENREGISTREE"
              else "**Ordres prévus si le dossier est enregistré** (ne rien placer avant son enregistrement)",
              f"- ACHAT {res['cle']} : {t['unites']} titre(s) à l'ouverture du {fd(v['date_entree_prevue'], False)}, limite {fe(v['limite_achat'])} "
              f"(référence {fe(v['ordres_a_passer'][0]['reference'])}) ; annulé si l'ouverture dépasse la limite",
              f"- STOP à {fe(pl['stop_initial'])} dès l'exécution ; objectif TP1 {fe(pl['tp1_prix'])} ({pl['tp1_unites']} titre(s)) ; "
              f"risque {fe(t['risque_eur'])}", ""]
    if v and v["avertissements"]:
        L += ["**Avertissements du validateur**"] + [f"- {x['code']} : {_propre(x['detail'], 240)}" for x in v["avertissements"]] + [""]
    avert_contrat = [x for x in res["avertissements"] if x["etape"] == "CONTRAT"]       # ceux du validateur sont montrés plus haut
    if avert_contrat:
        L += ["**Avertissements du contrat**"] + [f"- {x['code']} : {_propre(x['detail'], 240)}" for x in avert_contrat] + [""]
    if brut:
        def nombre(x):
            return fn(_flottant(x), 2) if _flottant(x) is not None else _propre(x, 20)

        L += ["**Proposition de l'agent** (texte cité, non vérifié par le code)",
              f"- Entrée {nombre(brut.get('entree'))} · stop {nombre(brut.get('stop'))}"
              + (f" · conviction {nombre(brut['conviction'])}" if "conviction" in brut else "")
              + (f" · horizon {_propre(brut['horizon_seances'], 10)} séances" if "horizon_seances" in brut else ""),
              f"- Thèse : {_propre(brut.get('these'))}", f"- Contre-thèse : {_propre(brut.get('contre_these'))}",
              f"- Invalidation : {_propre(brut.get('invalidation'), 240)}", ""]
    det = res.get("detail_faits") or {"dossier": {}, "cascade": {}}
    if det["dossier"] or det["cascade"]:
        L.append("**Faits sourcés** (le lien et l'extrait permettent de vérifier ; le code n'a rien ouvert)")
        for ident, f in sorted(det["dossier"].items()):
            L.append(f"- [{ident}] {_propre(f['valeur'])} — {_propre(f['source'], 80)}, lu le {fd(f['date_obs'], False)} · `{f['url']}` · "
                     f"« {_propre(f['extrait'])} »")
        for champ, f in sorted(det["cascade"].items()):
            val = ", ".join(fn(x * 100, 1) + " %" for x in f["valeur"]) if isinstance(f["valeur"], list) else fd(f["valeur"])
            L.append(f"- {champ} : {val} — {_propre(f['source'], 80)}, lu le {fd(f['date_obs'], False)} · `{f['url']}` · "
                     f"« {_propre(f['extrait'])} »")
        L.append("")
    if cp and cp["bien_formee"] and isinstance(contre_passe, dict):
        L += [f"**Contre-passe** : {cp['recommandation']} (objections : {cp['objections']}, dont {cp['objections_fortes']} de gravité FORTE ; "
              f"faits relus : {cp['confirmes']} confirmé(s), {cp['divergents']} en désaccord, {cp['non_verifies']} non relu(s))",
              f"- Motif : {_propre(contre_passe.get('motif'))}"]
        L += [f"- [{x['gravite']}] {_propre(x['texte'])}" for x in contre_passe["objections"]]
        L += [f"- Relecture de {_propre(x['fait'], 30)} : {x['statut']} · lu « "
              f"{_propre(x['valeur_lue'] if isinstance(x['valeur_lue'], str) else json.dumps(x['valeur_lue'], ensure_ascii=False), 120)} » · "
              f"`{x['url']}`" for x in contre_passe["verifications"]]
        L.append("")
    if v and v.get("verdict"):
        vd = v["verdict"]
        L += [f"**Cascade déterministe** : {vd['verdict']}" + (f" ({', '.join(vd['motifs'])})" if vd["motifs"] else ""), ""]
    L.append("*Analyse, pas conseil réglementé. Le code n'a passé aucun ordre ni ouvert aucun lien : les ordres sont les vôtres.*" if reel
             else "*Simulation. Analyse, pas conseil réglementé. Le code n'a passé aucun ordre ni ouvert aucun lien.*")
    return "\n".join(L)


def notification_proposition(rec: dict, reel: bool = False) -> dict:
    """Notification d'une proposition enregistrée : le push ne contient ni montant ni texte de l'agent."""
    c = coeur()
    push = (f"[{rec['id']}] PO {rec['cle']} : proposition d'achat enregistrée" + ("" if reel else " (simulation)")
            + f", ordre à placer avant l'ouverture du {c.fmt_date(rec['date_entree_prevue'], False)}. Voir le dossier.")
    message = (f"**PO · Proposition enregistrée · {rec['cle']}** ({rec['jambe']}, réf. {rec['id']})\n\n"
               f"- {rec['unites']} titre(s), limite {c.fmt_eur(rec['limite_achat'])}, stop {c.fmt_eur(rec['stop'])} à poser dès l'exécution ; "
               f"valable jusqu'au {c.fmt_date(rec['expire_le'], False)} inclus.\n- Détail, faits et contre-passe : dossier.md.\n\n"
               + ("*Ce programme ne passe aucun ordre : l'ordre et sa confirmation (CONFIRMER_ACHAT) sont les vôtres. Analyse, pas conseil réglementé.*"
                  if reel else "*Aucun ordre n'a été passé. Simulation. Analyse, pas conseil réglementé.*"))
    return {"id": rec["id"], "push": push[:199], "message": message}


# ════════════════════════════════════════════════════════════════════════════
# 12. Enregistrement d'une proposition et décisions humaines
# ════════════════════════════════════════════════════════════════════════════

TYPES_DECISION = ("VERSEMENT", "RETRAIT", "LEVER_GEL", "LEVER_SUSPENSION", "LEVER_ARRET", "VIOLATION",
                  "ABANDON_PROPOSITION", "SORTIE_PLANIFIEE")
# Confirmations d'exécution et de palier : mode réel seulement (section 12b)
TYPES_DECISION_REEL = ("CONFIRMER_ACHAT", "CONFIRMER_VENTE", "CONFIRMER_STOP", "SORTIE_NON_EXECUTEE", "PASSER_PALIER")
RAISONS_SORTIE = ("THESE_INVALIDEE", "DECISION_UTILISATEUR", "REVUE")


def _etat_de_travail(p: dict, etat_prec, sauvegardes):
    exiger_mode(p)
    etat0, origine, erreurs = restaurer_etat(copy.deepcopy(etat_prec), copy.deepcopy(sauvegardes or []))
    if etat0 is None:
        raise ErreurEtat(erreurs)
    incoherences = controle_coherence(p, etat0)
    if incoherences:
        raise ErreurEtat(incoherences)
    return etat0, origine


def enregistrer(p: dict, etat_prec, collecte: dict, proposition, sauvegardes=None) -> dict:
    """Valide la proposition par le code ; si elle est valide, la retient dans l'état (elle compte alors dans les
    limites du portefeuille et sera exécutée, en simulation, à l'ouverture suivante). L'état doit être à jour."""
    etat0, origine = _etat_de_travail(p, etat_prec, sauvegardes)
    val = valider_proposition(proposition, etat0, contexte_depuis_collecte(collecte, p), p, series_depuis_collecte(collecte, p))
    etat, rec = copy.deepcopy(etat0), None
    if val["valide"]:
        rec = enregistrer_proposition(etat, val, p)
        etat["run_seq"] += 1
        sceller(etat)
    modifie = rec is not None or origine != "COURANT"
    return {"validation": val, "enregistree": rec, "origine_etat": origine, "etat": etat if rec else etat0,
            "etat_modifie": modifie, "sauvegardes": [etat0] if modifie else list(sauvegardes or [])[:1]}


def appliquer_decision(etat: dict, p: dict, dec: dict) -> list:
    """Applique en place une décision humaine datée. ValueError (motif lisible) si elle est refusée ; chaque contrôle
    précède la modification, l'état n'est donc jamais laissé à moitié modifié. Renvoie les effets, en clair."""
    t = dec.get("type")
    admis = TYPES_DECISION + (TYPES_DECISION_REEL if etat.get("mode") == "reel" else ())
    if t not in admis:
        if t in TYPES_DECISION_REEL:
            raise ValueError(f"type {t} : réservé au mode réel (la poche est en mode papier : les exécutions sont simulées)")
        raise ValueError(f"type : {', '.join(admis)}")
    try:
        date = _date_saisie(dec.get("date"))
    except (ValueError, TypeError):
        raise ValueError("date : AAAA-MM-JJ attendu")
    motif = str(dec.get("motif") or "").strip()
    effets = []
    if t in ("VERSEMENT", "RETRAIT"):
        m = _flottant(dec.get("montant"))
        if m is None or m <= 0:
            raise ValueError("montant : nombre positif attendu (en euros)")
        if t == "VERSEMENT" and etat["mode"] == "reel":
            plafond = (p.get("reel") or {}).get("plafond_poche_eur")
            exposition = max(equity(etat), etat["capital"]["initial"] + etat["capital"]["verse_total"])
            if not _est_nombre(plafond):
                raise ValueError("reel.plafond_poche_eur absent des paramètres : un versement réel exige un plafond déclaré")
            if exposition + m > plafond + 1e-9:
                raise ValueError(f"versement refusé : la poche ({exposition:.2f} EUR, apports nets compris) passerait au-dessus du plafond "
                                 f"déclaré ({plafond:.2f} EUR) ; relever le plafond est une décision à écrire dans les paramètres")
        ajuster_capital(etat, m if t == "VERSEMENT" else -m)
        _revue(etat, date, t, f"{m:.2f} EUR" + (f" : {motif}" if motif else ""))
        effets.append(("versement" if t == "VERSEMENT" else "retrait") + f" de {m:.2f} EUR (plus haut ajusté du même montant)")
    elif t == "LEVER_GEL":
        lever_gel(etat, date, motif)
        effets.append("gel levé : le plus haut repart de la valeur actuelle")
    elif t == "LEVER_SUSPENSION":
        lever_suspension(etat, date, motif)
        effets.append("jambe discrétionnaire reprise : le plancher se compte depuis le R cumulé actuel")
    elif t == "LEVER_ARRET":
        lever_arret(etat, date, motif)
        effets.append("arrêt levé : les critères se comptent depuis cette date")
    elif t == "VIOLATION":
        code = str(dec.get("code") or "").strip()
        if not code:
            raise ValueError("code : identifiant de la contrainte non respectée requis")
        enregistrer_violation(etat, date, code, str(dec.get("detail") or ""))
        effets.append(f"violation {code} enregistrée")
        if maj_garde_fous(etat, p, date)["arret"]:
            effets.append("ARRÊT de la poche : " + " ; ".join(etat["arret"]["motifs"]))
    elif t == "ABANDON_PROPOSITION":
        pid = str(dec.get("id") or "")
        if pid not in etat["propositions"]:
            raise ValueError(f"proposition {pid or '?'} : non trouvée parmi les propositions en attente")
        if not motif:
            raise ValueError("motif requis")
        cle = etat["propositions"][pid]["cle"]
        del etat["propositions"][pid]
        _revue(etat, date, t, f"{pid} ({cle}) : {motif}")
        effets.append(f"proposition {pid} ({cle}) abandonnée : retirer l'ordre d'achat s'il a été placé")
    elif t == "SORTIE_PLANIFIEE":
        pid, raison = str(dec.get("id") or ""), str(dec.get("raison") or "DECISION_UTILISATEUR")
        if pid not in etat["positions"]:
            raise ValueError(f"position {pid or '?'} : non trouvée parmi les positions ouvertes")
        if raison not in RAISONS_SORTIE:
            raise ValueError(f"raison : {', '.join(RAISONS_SORTIE)}")
        if etat["positions"][pid]["ordre_sortie"]:
            raise ValueError(f"position {pid} : une sortie est déjà planifiée")
        if not motif:
            raise ValueError("motif requis : une sortie hors plan est une décision justifiée")
        if etat["positions"][pid]["unites"] < 1:
            raise ValueError(f"position {pid} : tous les titres du plan sont déjà à vendre (sorties à confirmer)")
        etat["positions"][pid] = planifier_sortie(etat["positions"][pid], raison, date)
        _revue(etat, date, t, f"{pid} ({raison}) : {motif}")
        effets.append(f"sortie de {etat['positions'][pid]['cle']} planifiée ({raison}) : vente à la prochaine ouverture")
    elif t == "CONFIRMER_ACHAT":
        effets += confirmer_achat(etat, p, dec, date)
    elif t == "CONFIRMER_VENTE":
        effets += confirmer_vente(etat, p, dec, date, motif)
    elif t == "CONFIRMER_STOP":
        effets += confirmer_stop(etat, p, dec, date)
    elif t == "SORTIE_NON_EXECUTEE":
        effets += sortie_non_executee(etat, p, dec, date, motif)
    elif t == "PASSER_PALIER":
        effets += passer_palier(etat, p, date, motif)
    for pid, cle, raison in annuler_propositions_freinees(etat):
        effets.append(f"proposition {pid} ({cle}) annulée : {_motif('ANNULEE_FREIN_' + raison)}")
    return effets


def decider(p: dict, etat_prec, dec: dict, sauvegardes=None) -> dict:
    """Décision humaine sur une copie de l'état : refusée (ValueError), l'état d'origine reste intact."""
    etat0, origine = _etat_de_travail(p, etat_prec, sauvegardes)
    etat = copy.deepcopy(etat0)
    effets = appliquer_decision(etat, p, dec)
    etat["run_seq"] += 1
    sceller(etat)
    return {"decision": dec, "effets": effets, "origine_etat": origine, "etat": etat, "etat_modifie": True, "sauvegardes": [etat0]}


# ════════════════════════════════════════════════════════════════════════════
# 12b. Mode réel : confirmations d'exécution, paliers, passage au réel
# ════════════════════════════════════════════════════════════════════════════
# L'utilisateur passe les ordres chez le courtier ; le moteur ne connaît d'une exécution que ce qu'il confirme, avec le prix
# et les frais réels. Ordre conseillé : confirmer les achats AVANT d'évaluer la séance (la position existe alors pour sa barre
# d'entrée), les ventes APRÈS (le moteur a signalé la sortie). Un écart au plan (prix au-dessus de la limite, titres au-dessus
# du plan, stop natif sous le stop du plan, sortie signalée et non exécutée, stop natif absent) est une violation : deux dans le
# mois civil arrêtent la poche (arret_poche). Le moteur ne contrôle que ce qu'il reçoit : un ordre passé et non confirmé lui
# échappe, d'où les rappels à chaque séance.

def _titres(dec: dict) -> int:
    v = _flottant(dec.get("unites"))
    if v is None or v < 1 or v != int(v):
        raise ValueError("unites : nombre entier de titres, 1 au moins")
    return int(v)


def _montant(dec: dict, cle: str, libelle: str, zero: bool = False) -> float:
    v = _flottant(dec.get(cle))
    if v is None or v < 0 or (v == 0 and not zero):
        raise ValueError(f"{cle} : {libelle}")
    return v


def _position(etat: dict, dec: dict) -> tuple:
    pid = str(dec.get("id") or "")
    pos = etat["positions"].get(pid)
    if pos is None:
        raise ValueError(f"position {pid or '?'} : non trouvée parmi les positions ouvertes")
    return pid, pos


def _noter_ecart(etat: dict, type_: str, ident: str, date, ecart_r: float) -> None:
    """Écart d'exécution en R, positif quand il est défavorable (acheté plus haut, vendu plus bas que prévu)."""
    ex = etat["reel"]["execution"]
    cible = ex["entrees" if type_ == "ENTREE" else "sorties"]
    cible["n"] += 1
    cible["somme_ecart_r"] = _arrondi(cible["somme_ecart_r"] + ecart_r, 6)
    ex["ecarts"] = (ex["ecarts"] + [{"date": _iso(date), "type": type_, "id": ident, "ecart_r": _arrondi(ecart_r, 4)}])[-ECARTS_MAX:]


def _noter_confirmation(etat: dict, date, type_: str, ident: str, cle: str, unites, prix, frais) -> None:
    """Piste d'audit : de quoi rapprocher le moteur des relevés du courtier."""
    r = etat["reel"]
    r["confirmations"] = (r["confirmations"] + [{"date": _iso(date), "type": type_, "id": ident, "cle": cle, "unites": unites,
                                                  "prix": prix, "frais": frais}])[-CONFIRMATIONS_MAX:]


def _violations_et_arret(etat: dict, p: dict, date, violations: list) -> list:
    """Enregistre les violations, puis contrôle le critère d'arrêt. Renvoie les effets, en clair."""
    effets = []
    for code, detail in violations:
        enregistrer_violation(etat, date, code, detail)
        effets.append(f"violation {code} enregistrée : {detail}")
    if violations and maj_garde_fous(etat, p, date)["arret"]:
        effets.append("ARRÊT de la poche : " + " ; ".join(etat["arret"]["motifs"]))
    return effets


def confirmer_achat(etat: dict, p: dict, dec: dict, date: dt.date) -> list:
    """L'utilisateur a acheté d'après une proposition enregistrée : la position s'ouvre aux données réelles (titres, prix, frais) ;
    le plan de sortie se calcule sur le prix réel, comme en papier. ValueError (motif lisible) avant toute modification."""
    pid = str(dec.get("id") or "")
    pr = etat["propositions"].get(pid)
    if pr is None:
        raise ValueError(f"proposition {pid or '?'} : non trouvée parmi les propositions en attente")
    unites = _titres(dec)
    prix = _montant(dec, "prix", "prix d'exécution par titre (euros) attendu")
    frais = _montant(dec, "frais", "frais réels en euros attendus (0 si aucun)", zero=True)
    natif = None if dec.get("stop_natif") in (None, "") else _montant(dec, "stop_natif", "niveau du stop posé chez le courtier (euros) attendu")
    if natif is not None and natif >= prix:
        raise ValueError("stop_natif : inférieur au prix d'exécution attendu")
    debut, fin = _date(pr["date_entree_prevue"]), _date(pr["expire_le"])
    if not debut <= date <= fin:
        raise ValueError(f"exécution du {date.isoformat()} hors de la fenêtre de la proposition (du {debut.isoformat()} au "
                         f"{fin.isoformat()}) : retirer l'ordre chez le courtier")
    cout = unites * prix + frais
    if cout > etat["capital"]["cash"] + 1e-9:
        raise ValueError(f"cash insuffisant : {cout:.2f} EUR payés pour {etat['capital']['cash']:.2f} EUR disponibles "
                         "(aucun levier ; un apport se déclare d'abord avec VERSEMENT)")
    c, cle = coeur(), pr["cle"]
    violations = []
    if prix > pr["limite_achat"] * (1 + TOLERANCE_PRIX_PCT):
        violations.append(("EXEC_AU_DESSUS_LIMITE", f"{cle} : exécuté à {prix:.4f} pour une limite de {pr['limite_achat']:.4f}"))
    if unites > pr["unites"]:
        violations.append(("EXEC_TAILLE_HORS_PLAN", f"{cle} : {unites} titre(s) pour {pr['unites']} au plan"))
    if natif is not None and natif < pr["stop"] * (1 - TOLERANCE_PRIX_PCT):
        violations.append(("STOP_NATIF_SOUS_LE_PLAN", f"{cle} : stop natif {natif:.4f} sous le stop du plan {pr['stop']:.4f}"))
    # Plan sur le prix réel ; si l'exécution est au niveau du stop ou dessous (ouverture en gap), sur la référence de la
    # proposition : le risque unitaire reste positif, la perte réelle se mesure en R du plan et la sortie est signalée aussitôt.
    plan = plan_sortie(prix if prix > pr["stop"] else pr["entree_ref"], pr["stop"], unites, p["sortie"])
    etat["positions"][pid] = {
        "id": pid, "cle": cle, "jambe": pr["jambe"], "theme": pr["theme"], "date_entree": _iso(date), "entree": _arrondi(prix),
        "unites": unites, "unites_init": unites, "stop_initial": plan["stop_initial"], "stop": plan["stop_initial"],
        "R_unitaire": plan["R_unitaire"], "tp1_prix": plan["tp1_prix"], "tp1_unites": plan["tp1_unites"], "tp1_pris": False,
        "sessions": 0, "dernier_cours": _arrondi(prix), "ordre_sortie": None, "couts_entree": _arrondi(frais, 4),
        "produit_brut": 0.0, "couts_sortie": 0.0, "derniere_raison": None,
        "stop_natif": _arrondi(natif), "stop_natif_alerte": None, "a_confirmer": []}
    etat["capital"]["cash"] = _arrondi(etat["capital"]["cash"] - cout, 6)
    del etat["propositions"][pid]
    _noter_ecart(etat, "ENTREE", pid, date, (prix - pr["entree_ref"]) / (pr["entree_ref"] - pr["stop"]))
    _noter_confirmation(etat, date, "ACHAT", pid, cle, unites, _arrondi(prix), _arrondi(frais, 4))
    effets = [f"achat de {unites} titre(s) {cle} à {c.fmt_eur(prix)} confirmé (frais {c.fmt_eur(frais)}) : position ouverte, "
              f"stop requis {c.fmt_eur(plan['stop_initial'])}, objectif TP1 {c.fmt_eur(plan['tp1_prix'])} ({plan['tp1_unites']} titre(s))"]
    if natif is None:
        effets.append("stop natif non confirmé : le poser chez le courtier au stop requis, puis le confirmer (CONFIRMER_STOP) ; "
                      "sans confirmation, une violation est enregistrée dès la séance suivante")
    else:
        effets.append(f"stop natif confirmé à {c.fmt_eur(natif)}")
    if prix <= pr["stop"]:
        effets.append("exécution au niveau du stop ou dessous : la position est déjà sous son stop, la sortie sera signalée à la prochaine évaluation")
    if etat["derniere_seance"] and _date(etat["derniere_seance"]) >= date:
        effets.append(f"séance du {date.isoformat()} déjà évaluée : sa barre n'a pas été appliquée à cette position "
                      "(contrôler le stop chez le courtier) ; confirmer les achats avant l'évaluation l'évite")
    return effets + _violations_et_arret(etat, p, date, violations)


def confirmer_vente(etat: dict, p: dict, dec: dict, date: dt.date, motif: str) -> list:
    """L'utilisateur a vendu (stop natif exécuté, objectif atteint, sortie décidée, ou de sa propre initiative). Les ventes
    confirmées soldent d'abord les sorties signalées par le moteur, dans l'ordre ; l'écart de prix à la valeur attendue se compte en R.
    Au-delà des sorties signalées, la vente est une sortie hors signal : elle solde toute la position, avec raison et motif."""
    pid, pos = _position(etat, dec)
    unites = _titres(dec)
    prix = _montant(dec, "prix", "prix d'exécution par titre (euros) attendu")
    frais = _montant(dec, "frais", "frais réels en euros attendus (0 si aucun)", zero=True)
    detenues = unites_detenues(pos)
    if unites > detenues:
        raise ValueError(f"{unites} titre(s) vendus pour {detenues} détenu(s)")
    hors = max(0, unites - sum(x["unites"] for x in pos["a_confirmer"]))
    raison, planifiee = None, pos["ordre_sortie"]
    if hors:
        if unites != detenues:
            raise ValueError(f"{hors} titre(s) vendus hors des sorties signalées : une sortie hors signal solde toute la position "
                             f"({detenues} titre(s) détenus) ; une vente partielle hors plan n'est pas gérée")
        if planifiee:                    # la vente exécute une sortie que l'utilisateur avait déjà décidée et motivée (SORTIE_PLANIFIEE)
            raison = planifiee["raison"]
        else:
            raison = str(dec.get("raison") or "DECISION_UTILISATEUR")
            if raison not in RAISONS_SORTIE:
                raise ValueError(f"raison : {', '.join(RAISONS_SORTIE)}")
            if not motif:
                raise ValueError("motif requis : une sortie hors signal est une décision justifiée")
    c, cle = coeur(), pos["cle"]
    restant, attendu, derniere, reste = unites - hors, 0.0, None, []
    for sig in pos["a_confirmer"]:
        k = min(restant, sig["unites"])
        restant -= k
        if k:
            attendu += k * sig["prix"]
            derniere = sig["raison"]
        if sig["unites"] > k:
            reste.append({**sig, "unites": sig["unites"] - k})
    brut = unites * prix
    etat["capital"]["cash"] = _arrondi(etat["capital"]["cash"] + brut - frais, 6)
    pos["produit_brut"] = _arrondi(pos["produit_brut"] + brut, 6)
    pos["couts_sortie"] = _arrondi(pos["couts_sortie"] + frais, 6)
    pos["derniere_raison"] = raison or derniere
    pos["a_confirmer"] = reste
    effets = [f"vente de {unites} titre(s) {cle} à {c.fmt_eur(prix)} confirmée (frais {c.fmt_eur(frais)})"]
    if unites > hors:
        _noter_ecart(etat, "SORTIE", pid, date, (attendu / (unites - hors) - prix) / pos["R_unitaire"])
        effets.append(f"{unites - hors} titre(s) soldent les sorties signalées")
    if hors and planifiee:
        pos["unites"] -= hors
        pos["ordre_sortie"] = None
        effets.append(f"{hors} titre(s) vendus : la sortie planifiée ({raison}) est exécutée")
    elif hors:
        pos["unites"] -= hors
        etat["reel"]["sorties_hors_signal"] += 1
        _revue(etat, date, "SORTIE_HORS_SIGNAL", f"{pid} ({raison}) : {motif}")
        effets.append(f"{hors} titre(s) vendus hors signal ({raison}) : décision comptée (sorties hors signal : {etat['reel']['sorties_hors_signal']})")
    _noter_confirmation(etat, date, "VENTE", pid, cle, unites, _arrondi(prix), _arrondi(frais, 4))
    rec = cloturer_si_solde(etat, pid, date)
    if rec:
        effets.append(f"position {cle} clôturée : {rec['R_net']:+.3f} R net de coûts ({rec['pnl_eur']:.2f} EUR), motif {rec['raison']}")
        if maj_garde_fous(etat, p, date)["arret"]:
            effets.append("ARRÊT de la poche : " + " ; ".join(etat["arret"]["motifs"]))
    return effets


def confirmer_stop(etat: dict, p: dict, dec: dict, date: dt.date) -> list:
    """L'utilisateur a posé (ou relevé) l'ordre stop natif chez le courtier. Un stop natif ne s'abaisse jamais. Un premier stop
    posé sous le stop du plan est une violation ; un stop encore sous le stop relevé par le plan n'est qu'une alerte."""
    pid, pos = _position(etat, dec)
    niveau = _montant(dec, "niveau", "niveau du stop posé chez le courtier (euros) attendu")
    if niveau >= pos["dernier_cours"]:
        raise ValueError(f"niveau : inférieur au dernier cours connu ({pos['dernier_cours']}) ; un stop au-dessus du cours se déclencherait aussitôt")
    if pos["stop_natif"] is not None and niveau < pos["stop_natif"] - 1e-9:
        raise ValueError(f"niveau : un stop natif ne s'abaisse jamais (actuel {pos['stop_natif']}) ; "
                         "un stop abaissé chez le courtier se déclare avec VIOLATION")
    c, cle = coeur(), pos["cle"]
    sous = niveau < pos["stop"] * (1 - TOLERANCE_PRIX_PCT)
    violations = [("STOP_NATIF_SOUS_LE_PLAN", f"{cle} : stop natif {niveau:.4f} sous le stop du plan {pos['stop']:.4f}")] \
        if sous and pos["stop_natif"] is None else []
    pos["stop_natif"] = _arrondi(niveau)
    _noter_confirmation(etat, date, "STOP", pid, cle, None, _arrondi(niveau), None)
    effets = [f"stop natif de {cle} confirmé à {c.fmt_eur(niveau)} (stop requis {c.fmt_eur(pos['stop'])})"]
    if sous:
        effets.append("encore sous le stop requis : le relever")
    return effets + _violations_et_arret(etat, p, date, violations)


def sortie_non_executee(etat: dict, p: dict, dec: dict, date: dt.date, motif: str) -> list:
    """Une sortie signalée n'a pas été exécutée : c'est une violation (le plan n'a pas été appliqué), les titres reviennent
    à la position et le moteur continuera de l'évaluer."""
    pid, pos = _position(etat, dec)
    if not pos["a_confirmer"]:
        raise ValueError(f"position {pid} : aucune sortie signalée à écarter")
    if not motif:
        raise ValueError("motif requis : une sortie signalée et non exécutée est une décision justifiée")
    cle, rendus = pos["cle"], sum(x["unites"] for x in pos["a_confirmer"])
    raisons = ", ".join(sorted({x["raison"] for x in pos["a_confirmer"]}))
    pos["unites"] += rendus
    pos["a_confirmer"] = []
    _noter_confirmation(etat, date, "NON_EXECUTEE", pid, cle, rendus, None, None)
    effets = [f"sortie de {cle} ({raisons}) déclarée non exécutée : {rendus} titre(s) reviennent à la position, qui reste évaluée"]
    return effets + _violations_et_arret(etat, p, date, [("SORTIE_NON_APPLIQUEE", f"{cle} : {raisons} signalée(s) et non exécutée(s) : {motif}")])


def _performance_depuis(etat: dict, depuis: str) -> dict:
    """Poche contre indice depuis une date, sur les points hebdomadaires de l'historique (même méthode que `performance`)."""
    pts = [x for x in etat["historique"] if x["idx"] is not None and x["d"] >= depuis]
    if len(pts) < 2:
        return {"disponible": False, "points": len(pts)}
    rp, ri = chainer_points(pts)
    return {"disponible": True, "depuis": pts[0]["d"], "jusqu_au": pts[-1]["d"], "poche": _arrondi(rp, 6), "indice": _arrondi(ri, 6),
            "ecart": _arrondi(rp - ri, 6), "points": len(pts)}


def mesure_palier(etat: dict, p: dict) -> dict:
    """Mesure du palier suivant, jamais une décision : toutes les conditions mesurées depuis la base du palier courant doivent
    être remplies avant que l'utilisateur puisse décider de passer au palier suivant (PASSER_PALIER)."""
    r = etat["reel"]
    pal, c = r["palier"], etat["compteurs"]
    base = pal["base"]
    n, somme = c["n"] - base["n"], c["somme_r"] - base["somme_r"]
    depuis = _date(base["date"])
    violations = [v for v in etat["violations"] if _date(v["date"]) >= depuis]
    perf = _performance_depuis(etat, base["date"])
    seuil_dd = p["disjoncteurs"]["dd_demi_risque"]
    attente = sum(1 for x in etat["positions"].values() if x["a_confirmer"])
    freins = (not etat["arret"]["actif"] and etat["disjoncteur"]["niveau"] == "NORMAL"
              and not etat["suspensions"]["discretionnaire"]["active"])
    criteres = {
        "trades": {"valeur": n, "seuil": PALIER_TRADES_MIN, "ok": n >= PALIER_TRADES_MIN},
        "esperance": {"valeur": _arrondi(somme / n, 4) if n else None, "seuil": 0.0, "ok": n > 0 and somme / n > 0},
        "violations": {"valeur": len(violations), "seuil": 0, "ok": not violations},
        "drawdown": {"valeur": pal["dd_max"], "seuil": seuil_dd, "ok": pal["dd_max"] < seuil_dd},
        "indice": {"valeur": perf.get("ecart"), "seuil": 0.0, "ok": perf["disponible"] and perf["ecart"] >= 0},
        "freins": {"valeur": etat["disjoncteur"]["niveau"], "seuil": "NORMAL", "ok": freins},
        "confirmations": {"valeur": attente, "seuil": 0, "ok": attente == 0}}
    suivant = pal["numero"] + 1 if pal["numero"] + 1 in PALIERS_REEL else None
    return {"palier": pal["numero"], "depuis": pal["depuis"], "suivant": suivant,
            "risque_max_suivant": PALIERS_REEL.get(suivant), "criteres": criteres, "performance": perf,
            "ok": suivant is not None and all(x["ok"] for x in criteres.values())}


def passer_palier(etat: dict, p: dict, date: dt.date, motif: str) -> list:
    """Décision écrite de passer au palier suivant (risque par trade plus élevé). Elle n'est possible que si la mesure du palier est
    remplie ; elle n'est jamais automatique. Les paramètres doivent ensuite suivre (palier, risque par trade) : tant qu'ils
    n'ont pas suivi, evaluer et les autres décisions refusent la poche (cohérence paramètres et état)."""
    pal = etat["reel"]["palier"]
    m = mesure_palier(etat, p)
    if m["suivant"] is None:
        raise ValueError(f"palier {pal['numero']} : dernier palier ; aller au-delà demande une nouvelle conception, pas une décision")
    if not motif:
        raise ValueError("motif requis : le passage au palier suivant est une décision écrite")
    if not m["ok"]:
        raise ValueError("mesure du palier non remplie : " + ", ".join(k for k, x in m["criteres"].items() if not x["ok"]))
    c = etat["compteurs"]
    etat["reel"]["palier"] = {"numero": m["suivant"], "depuis": _iso(date), "dd_max": _arrondi(drawdown_poche(etat)),
                              "base": {"n": c["n"], "somme_r": c["somme_r"], "date": _iso(date)}}
    _revue(etat, date, "PASSER_PALIER", f"palier {pal['numero']} → {m['suivant']} : {motif}")
    return [f"palier {m['suivant']} : risque par trade jusqu'à {coeur().fmt_pct(PALIERS_REEL[m['suivant']], 2)} de la poche. "
            f"Mettre à jour reel.palier ({m['suivant']}) et, si souhaité, risque.risque_trade_pct dans les paramètres, puis recalculer leur empreinte : "
            "tant que les paramètres n'ont pas suivi, la poche est refusée"]


def etat_reel_neuf(p: dict, depart, origine: dict) -> dict:
    """État réel plat (aucune position, aucune proposition) : la poche réelle démarre à la clôture de `depart`, avec le capital des
    paramètres. `origine` consigne ce sur quoi le passage s'est appuyé (voir CHAMPS_ORIGINE). Réservé à passage_reel et aux tests."""
    depart = _date(depart)
    etat = etat_vide(p, depart)
    etat["reel"] = {
        "origine": origine,
        "palier": {"numero": p["reel"]["palier"], "depuis": depart.isoformat(), "dd_max": 0.0,
                   "base": {"n": 0, "somme_r": 0.0, "date": depart.isoformat()}},
        "execution": {"entrees": {"n": 0, "somme_ecart_r": 0.0}, "sorties": {"n": 0, "somme_ecart_r": 0.0}, "ecarts": []},
        "sorties_hors_signal": 0, "confirmations": []}
    return sceller(etat)


def _sha_fichier_courant() -> str:
    with open(os.path.abspath(__file__), "rb") as f:
        return sha256_octets(f.read())


def passage_reel(p: dict, etat_papier, rapport_retrotest, seance, empreinte_poche=None) -> dict:
    """Verrous d'activation du mode réel. Rien n'est activé par la seule présence de paramètres « reel » : la poche réelle n'existe que
    si ce contrôle aboutit, et sa création est une commande explicite de l'utilisateur. Contrôles (chacun a son code de refus) :
    paramètres valides en mode « reel » (palier, plafond, décision écrite) ; état papier intègre, d'empreinte égale à celle de la
    décision ; au moins PAPIER_SEANCES_MIN séances scannées ; porte du papier remplie ; rapport de rétro-test d'empreinte égale à
    celle de la décision, sur données réelles, non rejeté, et calculé avec le cœur et ce fichier qui tournent ; séance de départ
    valide. Renvoie {ok, refus, avertissements, empreintes, etat} ; `etat` est l'état réel plat (aucune position papier convertie)."""
    refus, avert = [], []

    def non(code, detail):
        refus.append({"code": code, "detail": detail})

    c = coeur()
    moi = empreinte_poche or _sha_fichier_courant()
    emp = {"etat_papier": etat_papier.get("empreinte") if isinstance(etat_papier, dict) else None,
           "retrotest": c.empreinte(rapport_retrotest) if rapport_retrotest is not None else None,
           "poche_offensive": moi, "coeur": _COEUR_EMPREINTE}
    sortie = {"ok": False, "refus": refus, "avertissements": avert, "empreintes": emp, "etat": None}
    erreurs = valider_params(p)
    if p.get("mode") != "reel":
        erreurs = ["mode : « reel » requis pour le passage au réel"] + erreurs
    if erreurs:
        non("PARAMS_INVALIDES", " ; ".join(erreurs))
        return sortie
    decision = p["reel"]["decision"]
    # 1. état papier
    jours = 0
    v = verifier_etat(etat_papier)
    if not v["ok"]:
        non("ETAT_PAPIER_INVALIDE", " ; ".join(v["erreurs"][:3]))
    elif etat_papier["mode"] != "papier":
        non("ETAT_PAPIER_MODE", f"l'état fourni est en mode {etat_papier['mode']!r} : l'état papier est attendu")
    else:
        if etat_papier["empreinte"] != decision["etat_papier"]:
            non("ETAT_PAPIER_EMPREINTE", f"empreinte de l'état papier {etat_papier['empreinte']} ≠ celle de la décision écrite")
        jours = etat_papier["processus"]["compteurs"]["jours_scannes"]
        if jours < PAPIER_SEANCES_MIN:
            non("PAPIER_TROP_COURT", f"{jours} séance(s) scannée(s) en papier sur {PAPIER_SEANCES_MIN} exigées")
        porte = indicateurs_processus(etat_papier)["porte"]
        if not porte["ok"]:
            non("PORTE_PAPIER", "porte du papier non remplie : " + ", ".join(k for k in ("violations", "invalidation", "signaux") if not porte[k]["ok"]))
        if etat_papier["positions"]:
            avert.append("positions du papier non reprises (le réel démarre à plat, aucune exécution simulée n'est convertie) : "
                         + ", ".join(sorted(x["cle"] for x in etat_papier["positions"].values())))
        if etat_papier["propositions"]:
            avert.append(f"{len(etat_papier['propositions'])} proposition(s) du papier en attente non reprise(s) : à enregistrer de nouveau si elles "
                         "restent valables")
    # 2. rapport de rétro-test
    r = rapport_retrotest
    verdict = r.get("verdict", {}).get("verdict") if isinstance(r, dict) and isinstance(r.get("verdict"), dict) else None
    if not (isinstance(r, dict) and r.get("schema") == SCHEMA_RAPPORT_RETROTEST and verdict in VERDICTS_RETROTEST
            and isinstance(r.get("empreintes"), dict) and isinstance(r.get("conditions"), dict)):
        non("RETROTEST_INVALIDE", f"rapport de rétro-test {SCHEMA_RAPPORT_RETROTEST!r} attendu (verdict, empreintes, conditions)")
    else:
        if emp["retrotest"] != decision["retrotest"]:
            non("RETROTEST_EMPREINTE", f"empreinte du rapport {emp['retrotest']} ≠ celle de la décision écrite")
        if verdict == "REJETEE":
            non("RETROTEST_REJETEE", "le rétro-test a rejeté la jambe systématique : pas de passage au réel")
        elif verdict == "NON_CONCLUANT":
            avert.append("rétro-test NON_CONCLUANT : l'absence de rejet n'est pas une preuve")
        if r["conditions"].get("synthetique"):
            non("RETROTEST_SYNTHETIQUE", "le rapport porte sur des séries synthétiques : un rétro-test sur données réelles est exigé")
        if r["empreintes"].get("coeur") != emp["coeur"]:
            non("RETROTEST_CODE_COEUR", "le rapport a été calculé avec un autre moteur_v3.py que celui qui tourne")
        if r["empreintes"].get("poche_offensive") != moi:
            non("RETROTEST_CODE_POCHE", "le rapport a été calculé avec une autre version de poche_offensive.py que celle qui tourne : "
                "relancer le rétro-test avec ce fichier")
        absentes = sorted(set(p["univers"]) - set(r["conditions"].get("lignes_retenues") or []))
        if absentes:
            avert.append("lignes de l'univers absentes du rétro-test : " + ", ".join(absentes))
    # 3. séance de départ
    try:
        depart = _date_saisie(seance)
        if not c.est_seance(depart, "XPAR"):
            non("SEANCE_INVALIDE", f"{depart.isoformat()} n'est pas une séance Euronext Paris")
        elif isinstance(etat_papier, dict) and etat_papier.get("derniere_seance") and depart < _date(etat_papier["derniere_seance"]):
            non("SEANCE_ANTERIEURE", f"séance de départ {depart.isoformat()} antérieure à la fin du papier ({etat_papier['derniere_seance']})")
    except (ValueError, TypeError):
        non("SEANCE_INVALIDE", "séance de départ : AAAA-MM-JJ attendu")
    if refus:
        return sortie
    origine = {"date": decision["date"], "seance": depart.isoformat(), "decision_empreinte": c.empreinte(decision),
               "texte": decision["texte"].strip(), "etat_papier": emp["etat_papier"], "retrotest": emp["retrotest"],
               "verdict": verdict, "coeur": emp["coeur"], "poche_offensive": moi, "jours_papier": jours}
    return {**sortie, "ok": True, "etat": etat_reel_neuf(p, depart, origine)}


# ════════════════════════════════════════════════════════════════════════════
# 13. Auto-test et ligne de commande
# ════════════════════════════════════════════════════════════════════════════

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
    # Phase 2. Résultats −1, 2, 1,5, 1,5... : n = 4, somme 1,5, somme des carrés 6,25 → variance (6,25 − 4 × 0,375²) / 3.
    k = kpi({"n": 4, "gagnants": 2, "perdants": 2, "somme_r": 1.5, "somme_r2": 6.25, "gains_r": 3.0, "pertes_r": 1.5})
    ok.append(("erreur-type de l'espérance", k["esperance_r"] == 0.375 and abs(k["erreur_type_r"] - 0.6884) < 1e-3))
    # Dietz : 1 000 → 1 210 avec 100 versés en cours de période : (1 210 − 1 000 − 100) / (1 000 + 50) ; indice +5 %.
    rp, ri = chainer_points([{"eq": 1000.0, "verse": 0.0, "idx": 100.0}, {"eq": 1210.0, "verse": 100.0, "idx": 105.0}])
    ok.append(("rendement pondéré du temps (Dietz modifié)", abs(rp - 110 / 1050) < 1e-12 and abs(ri - 0.05) < 1e-12))
    m1 = determiner_mode({"derniere_seance": "2026-12-02"}, dt.date(2026, 12, 4))
    ok.append(("rattrapage de deux séances", m1["mode"] == "RATTRAPAGE" and m1["seances_a_traiter"] == ["2026-12-03", "2026-12-04"]))
    ok.append(("séance déjà traitée : contrôle", determiner_mode({"derniere_seance": "2026-12-04"}, dt.date(2026, 12, 4))["mode"] == "CONTROLE"))
    ok.append(("première exécution : une séance", determiner_mode({"derniere_seance": None}, dt.date(2026, 12, 4))["seances_a_traiter"] == ["2026-12-04"]))
    # Phase 3. Faits sourcés : lien, date de lecture, fraîcheur.
    ok.append(("lien : https accepté, http et adresse IP refusés",
               controle_lien("https://exemple.invalid/a")[0] is None and controle_lien("http://exemple.invalid/a")[0] == "FAIT_URL_INVALIDE"
               and controle_lien("https://10.0.0.1/a")[0] == "FAIT_URL_INVALIDE"))
    fait = {"valeur": "2027-03-01", "source": "S", "url": "https://exemple.invalid/a", "date_obs": "2026-12-04", "extrait": "x"}
    jour = dt.date(2026, 12, 4)

    def codes_fait(**modif):
        return [c_ for c_, _ in controle_fait({**fait, **modif}, jour, 14, [], _valeur_date)[1]]

    ok.append(("fait sourcé : lu le jour même accepté, lu demain refusé", codes_fait() == [] and codes_fait(date_obs="2026-12-05") == ["FAIT_DATE_FUTURE"]))
    ok.append(("fait sourcé : 14 jours acceptés, 15 refusés", codes_fait(date_obs="2026-11-20") == [] and codes_fait(date_obs="2026-11-19") == ["FAIT_PERIME"]))
    ok.append(("fait sourcé : date mal écrite refusée", codes_fait(valeur="1/3/2027") == ["FAIT_VALEUR"]))
    ok.append(("valeurs de faits comparées par le code", _egaux([0.01, -0.02], [-0.02, 0.01]) and not _egaux([0.01], [0.01, 0.02])
               and _egaux("2027-03-01", "2027-03-01") and not _egaux("2027-03-01", "2027-03-02")))
    ok.append(("texte d'agent neutralisé", _propre("[a](https://x.invalid)\n# t") == "\\[a\\](https:\\/\\/x.invalid) \\# t"))
    # Dossier et contre-passe : la citation d'un fait absent est refusée ; la passe est liée à l'empreinte et ses relectures sont comparées.
    prop = {"cle": "A", "jambe": "systematique", "entree": 50.0, "stop": 48.0, "invalidation": "i", "these": "t [F2]", "contre_these": "c"}
    dos = controle_dossier({"schema": SCHEMA_DOSSIER, "proposition": prop, "faits": []},
                           {"maintenant": dt.datetime(2026, 12, 4, 17, 0, tzinfo=dt.timezone.utc)}, DEFAUTS_POCHE)
    ok.append(("dossier : citer un fait absent est refusé", [x["code"] for x in dos["erreurs"]] == ["CITATION_INCONNUE"]))
    emp = "a" * 64
    cp = {"schema": SCHEMA_CONTRE_PASSE, "dossier_empreinte": emp, "objections": [{"gravite": "FAIBLE", "texte": "x"}, {"gravite": "MOYENNE", "texte": "y"}],
          "verifications": [{"fait": "prochains_resultats", "statut": "CONFIRME", "valeur_lue": "2027-03-02", "url": "https://exemple.invalid/r"}],
          "recommandation": "MAINTENIR", "motif": "m"}
    att = {"prochains_resultats": ("date", "2027-03-01")}
    r1 = controle_contre_passe(cp, emp, att)
    ok.append(("contre-passe : une date relue différente contredit « CONFIRME »", r1["bien_formee"] and [x["code"] for x in r1["avis"]] == ["FAIT_CONTESTE"]))
    cp["verifications"][0]["valeur_lue"] = "2027-03-01"
    ok.append(("contre-passe : la même date relue est confirmée", controle_contre_passe(cp, emp, att)["avis"] == []))
    ok.append(("contre-passe : liée à son dossier par l'empreinte", [x["code"] for x in controle_contre_passe(cp, "b" * 64, att)["erreurs"]] == ["CONTRE_PASSE_PERIMEE"]))
    cp["recommandation"] = "ABANDONNER"
    ok.append(("contre-passe : ABANDONNER bloque", [x["code"] for x in controle_contre_passe(cp, emp, att)["avis"]] == ["CONTRE_PASSE_ABANDON"]))
    # Porte du papier : 20 signaux, aucun dossier sans invalidation (un dossier au moins), aucune violation.
    e2 = etat_vide(p)
    e2["processus"]["compteurs"].update(signaux=20, dossiers=5)
    ok.append(("porte du papier : remplie à 20 signaux", indicateurs_processus(e2)["porte"]["ok"] is True))
    e2["processus"]["compteurs"]["signaux"] = 19
    ok.append(("porte du papier : 19 signaux ne suffisent pas", indicateurs_processus(e2)["porte"]["signaux"]["ok"] is False))
    e2["processus"]["compteurs"].update(signaux=20, sans_invalidation=1)
    ok.append(("porte du papier : une invalidation manquante la ferme", indicateurs_processus(e2)["porte"]["invalidation"]["ok"] is False))
    # Phase 5. Mode réel : une position confirmée puis soldée au stop. Achat de 10 titres à 100 (stop 95) et frais réels de 1 €,
    # vente de 10 titres à 95 et frais de 1 € : produit 950 − 1 000 − 1 − 1 = −52 € soit −1,04 R ; le cash perd exactement 52 €.
    pr = charger_params({"mode": "reel", "capital_initial_eur": 10000, "indice_reference": "IDX", "risque": {"risque_trade_pct": 0.005},
                         "reel": {"palier": 1, "plafond_poche_eur": 20000,
                                  "decision": {"date": "2026-12-04", "texte": "décision d'essai, sans valeur", "etat_papier": "a" * 64,
                                               "retrotest": "b" * 64}},
                         "univers": p["univers"]})
    ok.append(("paliers : risque croissant, plafonné à 1 % de la poche", list(PALIERS_REEL.values()) == sorted(PALIERS_REEL.values())
               and max(PALIERS_REEL.values()) <= 0.01 and valider_params(pr) == []))
    ok.append(("risque par trade au-dessus du palier refusé", any("risque_trade_pct" in x for x in valider_params(
        charger_params({**pr, "risque": {"risque_trade_pct": 0.006}})))))
    er = etat_reel_neuf(pr, "2026-12-04", {k: None for k in CHAMPS_ORIGINE})
    er["propositions"]["x"] = {"id": "x", "cle": "A", "jambe": "systematique", "theme": "t", "date_decision": "2026-01-02",
                               "date_entree_prevue": "2026-01-05", "expire_le": "2026-01-06", "entree_ref": 100.0, "stop": 95.0,
                               "unites": 10, "limite_achat": 101.0, "risque_eur": 50.0, "niveau": "NORMAL"}
    confirmer_achat(er, pr, {"id": "x", "unites": 10, "prix": 100.0, "frais": 1.0, "stop_natif": 95.0}, dt.date(2026, 1, 5))
    er["positions"]["x"].update(unites=0, a_confirmer=[{"seance": "2026-01-05", "raison": "STOP", "unites": 10, "prix": 95.0}])
    confirmer_vente(er, pr, {"id": "x", "unites": 10, "prix": 95.0, "frais": 1.0}, dt.date(2026, 1, 5), "")
    ok.append(("réel : achat confirmé, stop exécuté à −1,04 R, frais réels compris",
               er["journal"][0]["R_net"] == -1.04 and er["positions"] == {} and abs(er["capital"]["cash"] - 9948.0) < 1e-9
               and verifier_etat(sceller(er))["ok"]))
    ok.append(("réel : état refusé sans papier abouti ni rétro-test",
               [x["code"] for x in passage_reel(pr, etat_vide(charger_params({**pr, "mode": "papier", "reel": None})), None, "2026-12-04",
                                                empreinte_poche="0" * 64)["refus"]][:2] == ["ETAT_PAPIER_EMPREINTE", "PAPIER_TROP_COURT"]))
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
        if p["mode"] == "reel" or etat["mode"] == "reel":              # un état réel ne se lit qu'avec les paramètres réels de son passage
            exiger_mode(p)
            incoherences = controle_coherence(p, etat)
            if incoherences:
                _refus(4, erreur="état incohérent avec les paramètres", details=incoherences)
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
    a = sp.add_parser("empreinte-document")
    a.add_argument("--fichier", required=True, help="document JSON (état, rapport de rétro-test...) dont on veut l'empreinte canonique")
    diagnostic(a)
    a = sp.add_parser("passage-reel")
    commun(a, etat=False)
    a.add_argument("--etat-papier", required=True, help="état papier final (document d'état de la poche papier)")
    a.add_argument("--retrotest", required=True, help="rapport_retrotest.json calculé avec les fichiers qui tournent")
    a.add_argument("--seance", required=True, help="le réel démarre à la clôture de cette séance (AAAA-MM-JJ) ; la première exécution rejoue les suivantes")
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("etat-initial")
    commun(a, etat=False)
    a.add_argument("--seance", help="démarrage à la clôture de cette séance (AAAA-MM-JJ) ; sans elle, la première exécution "
                                    "ne traite que sa séance cible")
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
    a = sp.add_parser("verifier-faits")
    commun(a, etat=False)
    a.add_argument("--collecte", required=True)
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("verifier-proposition")
    commun(a)
    a.add_argument("--collecte", required=True)
    a.add_argument("--dossier", required=True)
    a.add_argument("--contre-passe", help="sans elle : contrôle du dossier seul (empreinte à lier, contre-passe à produire)")
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("gabarit-contre-passe")
    commun(a)
    a.add_argument("--collecte", required=True)
    a.add_argument("--dossier", required=True)
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("enregistrer-proposition")
    commun(a)
    a.add_argument("--sauvegardes", help="liste des états précédents (N−1), utilisée si l'état courant est illisible")
    a.add_argument("--collecte", required=True)
    a.add_argument("--dossier", required=True)
    a.add_argument("--contre-passe", help="obligatoire pour enregistrer : sans elle, la tentative est refusée et journalisée")
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("evaluer")
    commun(a)
    a.add_argument("--sauvegardes", help="liste des états précédents (N−1), utilisée si l'état courant est illisible")
    a.add_argument("--collecte", required=True)
    a.add_argument("--sortie", required=True)
    a = sp.add_parser("decision")
    commun(a)
    a.add_argument("--sauvegardes", help="liste des états précédents (N−1), utilisée si l'état courant est illisible")
    a.add_argument("--type", required=True, choices=TYPES_DECISION + TYPES_DECISION_REEL)
    a.add_argument("--date", required=True, help="date de la décision (AAAA-MM-JJ) ; pour une confirmation, date de l'exécution")
    a.add_argument("--montant", help="euros (VERSEMENT, RETRAIT)")
    a.add_argument("--motif", help="obligatoire pour une levée de frein, un abandon, une sortie planifiée ou hors signal, "
                                   "une sortie non exécutée, un passage de palier")
    a.add_argument("--id", help="proposition (ABANDON_PROPOSITION, CONFIRMER_ACHAT) ou position (SORTIE_PLANIFIEE, CONFIRMER_VENTE, "
                                "CONFIRMER_STOP, SORTIE_NON_EXECUTEE)")
    a.add_argument("--code", help="contrainte non respectée (VIOLATION)")
    a.add_argument("--detail", help="précision (VIOLATION)")
    a.add_argument("--raison", help="SORTIE_PLANIFIEE, CONFIRMER_VENTE hors signal : " + ", ".join(RAISONS_SORTIE))
    a.add_argument("--unites", help="titres exécutés (CONFIRMER_ACHAT, CONFIRMER_VENTE)")
    a.add_argument("--prix", help="prix d'exécution par titre, en euros (CONFIRMER_ACHAT, CONFIRMER_VENTE)")
    a.add_argument("--frais", help="frais réels de l'ordre, en euros, 0 si aucun (CONFIRMER_ACHAT, CONFIRMER_VENTE)")
    a.add_argument("--stop-natif", help="niveau du stop posé chez le courtier à l'exécution (CONFIRMER_ACHAT, facultatif)")
    a.add_argument("--niveau", help="niveau du stop natif posé ou relevé (CONFIRMER_STOP)")
    a.add_argument("--sortie", required=True)
    return ap.parse_args(argv)


def _ecrire_etat(dossier: str, res: dict) -> None:
    """État et sauvegardes en ASCII pur (voir texte_journal du cœur), toujours écrits : le dossier de sortie est complet."""
    os.makedirs(dossier, exist_ok=True)
    coeur()._ecrire_journal(os.path.join(dossier, "etat_poche.json"), res["etat"])
    coeur()._ecrire_journal(os.path.join(dossier, "sauvegardes_poche.json"), res["sauvegardes"])


def _commande_evaluer(x, p) -> int:
    collecte = _lire(x.collecte)
    res = evaluer(p, _lire(x.etat), collecte, _lire(x.sauvegardes) or [])
    _ecrire_etat(x.sortie, res)
    _sortie_json(x.sortie, "resultat_poche.json", {k: v for k, v in res.items() if k not in ("etat", "sauvegardes", "scan")})
    _sortie_json(x.sortie, "notifications_poche.json", composer_notifications(res))
    _sortie_json(x.sortie, "kpi.json", res["indicateurs"])
    _sortie_json(x.sortie, "ordres.json", res["ordres"])
    if res["scan"] is not None:
        _sortie_json(x.sortie, "scan.json", res["scan"])
    with open(os.path.join(x.sortie, "rapport_poche.md"), "w", encoding="utf-8") as f:
        f.write(rapport(p, res) + "\n")
    m, e = res["mode"], res["etat"]
    print(json.dumps({"mode": m["mode"], "seance": m["seance_cible"], "seances_traitees": res["seances_traitees"],
                      "evenements_crees": len(res["evenements_crees"]), "a_envoyer": len(res["a_envoyer"]),
                      "positions": len(e["positions"]), "propositions": len(e["propositions"]),
                      "candidats": (res["scan"] or {}).get("a_recouper", []), "etat_modifie": res["etat_modifie"],
                      "origine_etat": res["origine_etat"], "run_seq": e["run_seq"], "empreinte_etat": e["empreinte"]},
                     ensure_ascii=False))
    return 6 if m["mode"].startswith("BLOQUE") else 0


def _ecrire_texte(dossier, nom, texte) -> None:
    os.makedirs(dossier, exist_ok=True)
    with open(os.path.join(dossier, nom), "w", encoding="utf-8") as f:
        f.write(texte + "\n")


def _resume_verification(r: dict) -> dict:
    return {"etape": r["etape"], "issue": r["issue"], "enregistrable": r["enregistrable"], "cle": r["cle"],
            "erreurs": [f"{x['etape']}:{x['code']}" for x in r["erreurs"]], "avertissements": [x["code"] for x in r["avertissements"]],
            "empreinte_dossier": r["empreinte_dossier"], "seance": r["seance"]}


def _commande_verifier_faits(x, p) -> int:
    r = verifier_faits(p, _lire(x.collecte))
    _sortie_json(x.sortie, "faits.json", r)
    print(json.dumps({"ok": r["ok"], "refus": [{k: z[k] for k in ("cle", "champ", "codes")} for z in r["refus"]],
                      "a_documenter": r["a_documenter"]}, ensure_ascii=False))
    return 0 if r["ok"] else 1


def _commande_verifier_proposition(x, p, etat) -> int:
    dossier, cp = _lire(x.dossier), _lire(x.contre_passe)
    r = traiter_dossier(p, etat, _lire(x.collecte), dossier, cp)
    _sortie_json(x.sortie, "verification.json", r)
    _ecrire_texte(x.sortie, "dossier.md", rendre_dossier(p, r, dossier, cp))
    print(json.dumps(_resume_verification(r), ensure_ascii=False))
    return 0 if r["issue"] in ("ENREGISTRABLE", "A_COMPLETER") else 1


def _commande_gabarit(x, p, etat) -> int:
    try:
        g = gabarit_contre_passe(p, etat, _lire(x.collecte), _lire(x.dossier))
    except ValueError as e:
        print(json.dumps({"refus": str(e)}, ensure_ascii=False))
        return 1
    _sortie_json(x.sortie, "contre_passe_consignes.json", g["consignes"])
    _sortie_json(x.sortie, "contre_passe_gabarit.json", g["gabarit"])
    print(json.dumps({"empreinte_dossier": g["gabarit"]["dossier_empreinte"], "a_relire": [z["fait"] for z in g["consignes"]["a_relire"]]},
                     ensure_ascii=False))
    return 0


def _commande_enregistrer(x, p) -> int:
    dossier, cp = _lire(x.dossier), _lire(x.contre_passe)
    res = enregistrer_dossier(p, _lire(x.etat), _lire(x.collecte), dossier, cp, _lire(x.sauvegardes) or [])
    v = res["verification"]
    _sortie_json(x.sortie, "verification.json", v)
    _ecrire_texte(x.sortie, "dossier.md", rendre_dossier(p, v, dossier, cp))
    if res["etat_modifie"]:
        _ecrire_etat(x.sortie, res)
    if res["enregistree"]:
        _sortie_json(x.sortie, "notification_proposition.json", notification_proposition(res["enregistree"], p["mode"] == "reel"))
    print(json.dumps({**_resume_verification(v), "enregistree": res["enregistree"] is not None,
                      "id": res["enregistree"]["id"] if res["enregistree"] else None, "etat_modifie": res["etat_modifie"],
                      "empreinte_etat": res["etat"]["empreinte"]}, ensure_ascii=False))
    return 0 if res["enregistree"] else 1


def _commande_passage_reel(x, p) -> int:
    res = passage_reel(p, _lire(x.etat_papier), _lire(x.retrotest), x.seance)
    destination = os.path.join(x.sortie, "etat_poche.json")
    if res["ok"] and os.path.exists(destination):
        # Le passage est un acte unique : l'état réel neuf ne remplace jamais un état existant (positions suivies perdues, ou état papier,
        # preuve du passage, détruit si le dossier de sortie est celui du papier).
        res = {**res, "ok": False, "etat": None, "refus": [{"code": "DESTINATION_OCCUPEE", "detail":
               "etat_poche.json existe déjà dans le dossier de sortie : le passage n'écrase aucun état (autre dossier, ou supprimer le fichier si c'est voulu)"}]}
    os.makedirs(x.sortie, exist_ok=True)
    _sortie_json(x.sortie, "passage_reel.json", {k: v for k, v in res.items() if k != "etat"})
    if res["ok"]:
        coeur()._ecrire_journal(destination, res["etat"])
    print(json.dumps({"ok": res["ok"], "refus": res["refus"], "avertissements": res["avertissements"], "empreintes": res["empreintes"],
                      "empreinte_etat": res["etat"]["empreinte"] if res["ok"] else None}, ensure_ascii=False))
    return 0 if res["ok"] else 1


def _commande_decision(x, p) -> int:
    dec = {"type": x.type, "date": x.date, "montant": x.montant, "motif": x.motif, "id": x.id, "code": x.code,
           "detail": x.detail, "raison": x.raison, "unites": x.unites, "prix": x.prix, "frais": x.frais,
           "stop_natif": x.stop_natif, "niveau": x.niveau}
    try:
        res = decider(p, _lire(x.etat), dec, _lire(x.sauvegardes) or [])
    except ValueError as e:
        print(json.dumps({"refus": str(e)}, ensure_ascii=False))
        return 1
    _ecrire_etat(x.sortie, res)
    _sortie_json(x.sortie, "decision.json", {"decision": dec, "effets": res["effets"], "origine_etat": res["origine_etat"]})
    print(json.dumps({"effets": res["effets"], "run_seq": res["etat"]["run_seq"], "empreinte_etat": res["etat"]["empreinte"]},
                     ensure_ascii=False))
    return 0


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
    if x.cmd == "empreinte-document":
        charger_coeur(x.coeur, x.empreinte_coeur)
        print(json.dumps({"empreinte": coeur().empreinte(_lire(x.fichier))}))
        return 0
    if x.cmd == "passage-reel":
        p, _ = _preparer(x, avec_etat=False)
        return _commande_passage_reel(x, p)
    if x.cmd == "etat-initial":
        p, _ = _preparer(x, avec_etat=False)
        if p["mode"] != "papier":
            _refus(2, erreur="mode « reel » : l'état réel ne se crée pas avec etat-initial mais avec passage-reel (verrous d'activation)")
        e = etat_vide(p, x.seance)
        os.makedirs(x.sortie, exist_ok=True)
        coeur()._ecrire_journal(os.path.join(x.sortie, "etat_poche.json"), e)
        print(json.dumps({"empreinte_etat": e["empreinte"], "capital": e["capital"]["cash"],
                          "derniere_seance": e["derniere_seance"]}, ensure_ascii=False))
        return 0
    if x.cmd in ("evaluer", "enregistrer-proposition", "decision", "verifier-faits"):
        # L'état est vérifié par la fonction métier : un état illisible bascule sur la sauvegarde N−1 (origine_etat).
        p, _ = _preparer(x, avec_etat=False)
        return {"evaluer": _commande_evaluer, "enregistrer-proposition": _commande_enregistrer,
                "decision": _commande_decision, "verifier-faits": _commande_verifier_faits}[x.cmd](x, p)
    p, etat = _preparer(x)
    if x.cmd == "verifier-proposition":
        return _commande_verifier_proposition(x, p, etat)
    if x.cmd == "gabarit-contre-passe":
        return _commande_gabarit(x, p, etat)
    collecte = _lire(x.collecte)
    if x.cmd == "scan":
        r = scan(p, etat, collecte)
        _sortie_json(x.sortie, "scan.json", r)
        print(json.dumps({"candidats": r["candidats"], "a_recouper": r["a_recouper"], "a_documenter": r["a_documenter"],
                          "faits_refus": len(r["faits_refus"]), "niveau_disjoncteur": r["niveau_disjoncteur"],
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
    except ErreurEtat as e:
        print(json.dumps({"erreur": "état refusé", "details": e.erreurs}, ensure_ascii=False))
        return 4
    except ErreurParams as e:
        print(json.dumps({"erreur": str(e)}, ensure_ascii=False))
        return 2
    except (ValueError, OSError, RecursionError) as e:      # JSON illisible ou trop imbriqué, fichier absent, horodatage mal formé
        print(json.dumps({"erreur": f"entrée illisible ou invalide : {e}"}, ensure_ascii=False))
        return 5


if __name__ == "__main__":
    sys.exit(main())
