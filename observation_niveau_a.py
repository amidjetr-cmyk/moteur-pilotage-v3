#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
observation_niveau_a.py — contre-épreuve « niveau A » du pilotage V3 (OBSERVATION SEULE).

Ce module ne change rien au moteur : moteur_v3.py reste intact (même SHA-256), l'état, les paramètres,
les événements et les notifications sont ceux du moteur. Il lit ce que le moteur vient de produire et
calcule, à côté, ce que donnerait le niveau A :

  A1  mesure « tenue par marge » : une règle armée garde son statut, sans notification, tant que le
      mouvement nécessaire pour franchir son seuil dépasse k × σ × √(âge en séances) ;
  A2  qualité « utilisable » : la dernière clôture en mémoire sert même si elle est PROBABLE ;
  A3  ancienneté maximale par instrument (en séances) : au-delà, NON ÉVALUÉE ;
  A4  gardes de date expirées : signalées comme retirables.

Chaque règle (R1 seuil de poids, R2 et R3 tranches de drawdown, R7 et R8 renforts) reçoit un verdict :

  strict non évaluée  → COUVERTURE (le niveau A l'aurait tenue) ou NON_COUVERT ;
  strict évaluée      → contre-épreuve : le verdict du niveau A, calculé sur les seules données
                        antérieures à la séance, est comparé à ce que le moteur strict a réellement fait :
                        ACCORD, ABSTENTION, ou FAUX_NEGATIF (tenue par marge, mais seuil franchi).

Niveaux B et C, toujours en observation :
  B   R1 « à confirmer » : une clôture d'Esquire PROBABLE qui porte le poids au seuil serait signalée (le moteur
      strict ne dit rien). Le repli de mesure de R3 et la réserve fiscale demandent des données que ce module
      n'a pas : ils restent des décisions de l'utilisateur.
  C   les seuils des décisions (R1, R2, R3, R7, R8) ne bougent pas : tout écart avec le registre est signalé.

Trois conditions de bascule : V1 durée, V2 couvertures (par épisode), V3 aucun faux négatif. La bascule vers
l'actif n'est JAMAIS décidée par ce module : il la propose, l'utilisateur la décide.

Bibliothèque standard uniquement ; aucun accès réseau ; aucune donnée personnelle dans ce fichier.

Commandes
  selftest   vecteurs de contrôle
  version    version et empreinte du fichier
  observer   --params --etat --resultat --sortie [--etat-apres] [--moteur] [--cumuls] [--config]
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import math
import os
import sys

VERSION = "ABC-obs-1.1.0"

CONFIG_DEFAUT = {
    "k_sigma": 3.0,
    "sigma_min_rendements": 4,
    "sigma_plancher_defaut": 0.02,
    "sigma_plancher": {"SPX": 0.008, "CW8": 0.008},
    "anciennete_defaut_seances": 5,
    "anciennete_max_seances": {"GOOGL": 7, "LLY": 7, "UNH": 7},
    "bascule": {"seances_min": 10, "couvertures_min": 3, "faux_negatifs_max": 0},
}

TRANSITIONS = {"DECLENCHEE", "ELIGIBLE", "TOUCHE_GELE", "AGGRAVATION"}
MODES_COMPTES = ("OFFICIEL", "RATTRAPAGE")

# Niveau C : registre des seuils décidés (D1 à D8). Un écart n'est jamais corrigé ici, seulement signalé.
INVARIANTS_C = {"R1": {"seuil": 0.038}, "R7": {"ratio_max": 0.95}, "R8": {"ratio_max": 0.85},
                "R2": {"tranches": [-0.08, -0.12]}, "R3": {"tranches": [-0.15, -0.25, -0.35]}}


class NonCouvert(Exception):
    def __init__(self, statut: str, motif: str, extra: dict | None = None):
        super().__init__(motif)
        self.statut, self.motif, self.extra = statut, motif, extra or {}


# ════════════════════════════════════════════════════════════════════════════
# Accès au moteur et aux séries
# ════════════════════════════════════════════════════════════════════════════

def charger_moteur(chemin: str):
    spec = importlib.util.spec_from_file_location("moteur_v3", chemin)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["moteur_v3"] = mod
    spec.loader.exec_module(mod)
    return mod


def fusionner_config(surcharge: dict | None) -> dict:
    cfg = copy.deepcopy(CONFIG_DEFAUT)
    for k, v in (surcharge or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k] = {**cfg[k], **v}
        else:
            cfg[k] = v
    return cfg


def serie(marche_instr: dict | None, niveau: str = "local") -> list:
    """Clôtures en mémoire, par date croissante : (date, valeur, qualité, ok)."""
    out = []
    for c in (marche_instr or {}).get("clotures", []):
        v = c.get("eur") if niveau == "eur" else c.get("v", c.get("usd"))
        if v is not None and c.get("date"):
            out.append((c["date"], float(v), c.get("q"), c.get("ok")))
    out.sort(key=lambda x: x[0])
    return out


def nb_seances(m, d0: str, d1, marche: str) -> int:
    return len(m.seances_entre(m.lire_date(d0), m.lire_date(d1), marche, limite=90))


def sigma_jour(m, ser: list, marche: str, cfg: dict, cle: str) -> tuple:
    """Volatilité par séance : racine de la moyenne des rendements² ÷ nombre de séances écoulées,
    plancher par instrument (hypothèse d'observation, pas une mesure)."""
    r2 = []
    for (d0, v0, _, _), (d1, v1, _, _) in zip(ser, ser[1:]):
        if v0 > 0 and v1 > 0:
            n = max(1, nb_seances(m, d0, d1, marche))
            r = math.log(v1 / v0)
            r2.append(r * r / n)
    est = math.sqrt(sum(r2) / len(r2)) if len(r2) >= cfg["sigma_min_rendements"] else None
    plancher = cfg["sigma_plancher"].get(cle, cfg["sigma_plancher_defaut"])
    return max(est or 0.0, plancher), est, plancher


def marge(m, cfg, cle, marche, ser, x, cible, d_dernier, valeur_dernier, q, ok, avert=None, extra=None) -> dict:
    """Test de marge : le mouvement x (relatif) nécessaire pour franchir le seuil dépasse-t-il
    k × σ × √âge ? Lève NonCouvert si la valeur est trop ancienne."""
    if x is None or 1 + x <= 0:
        raise NonCouvert("HORS_PERIMETRE", "mouvement nécessaire non défini")
    age = nb_seances(m, d_dernier, cible, marche)
    age_max = cfg["anciennete_max_seances"].get(cle, cfg["anciennete_defaut_seances"])
    if age > age_max:
        raise NonCouvert("NON_EVALUEE", f"valeur trop ancienne ({age} séances > {age_max})")
    sigma, est, plancher = sigma_jour(m, ser, marche, cfg, cle)
    racine = math.sqrt(max(age, 1))
    necessaire = abs(math.log1p(x))
    plausible = cfg["k_sigma"] * sigma * racine
    rec = {
        "derniere_mesure": {"date": d_dernier, "valeur": round(valeur_dernier, 6), "qualite": q, "ok": ok,
                            "age_seances": age},
        "mouvement_necessaire": round(x, 6),
        "mouvement_plausible": round(plausible, 6),
        "sigma_retenu": round(sigma, 6), "sigma_estime": None if est is None else round(est, 6),
        "sigma_plancher": plancher,
        "marge_en_sigma": round(necessaire / (sigma * racine), 3),
        "avertissements": list(avert or []),
    }
    rec.update(extra or {})
    if necessaire > plausible:
        rec["verdict"] = "TENUE_PAR_MARGE"
        rec["motif"] = f"franchissement nécessite {x:+.1%}, au-delà de {cfg['k_sigma']:g} σ sur {age} séance(s)"
    else:
        rec["verdict"] = "NON_EVALUEE"
        rec["motif"] = f"marge insuffisante : {x:+.1%} contre {plausible:.1%} plausibles sur {age} séance(s)"
    return rec


# ════════════════════════════════════════════════════════════════════════════
# Un évaluateur par type de règle
# ════════════════════════════════════════════════════════════════════════════

def _etat_regle(etat_prec: dict, rid: str) -> dict:
    return ((etat_prec or {}).get("regles") or {}).get(rid) or {}


def regle_seuil_poids(m, cfg, p, rid, rp, etat_prec, cibles):
    st = _etat_regle(etat_prec, rid)
    if st.get("etat", "ARMEE") != "ARMEE":
        raise NonCouvert("HORS_PERIMETRE", f"statut {st.get('etat')} : réarmement et aggravation hors périmètre")
    suivi = st.get("suivi") or {}
    w0, d0 = suivi.get("poids"), suivi.get("seance")
    if not w0 or not d0:
        raise NonCouvert("NON_EVALUEE", "aucun poids de suivi en mémoire")
    cle = rp["instrument"]
    marche = (p.get("instruments", {}).get(cle) or {}).get("marche", "XNYS")
    ser = serie((etat_prec.get("marche") or {}).get(cle))
    c0 = next((v for d, v, _, _ in ser if d == d0), None)
    plus_tard = [x for x in ser if x[0] > d0]
    w, d_dernier, q, ok, avert = float(w0), d0, None, None, []
    v_dernier = None
    if plus_tard and c0:
        d1, c1, q, ok = plus_tard[-1]
        r = c1 / c0
        w = w * r / (1 + w * (r - 1))
        d_dernier, v_dernier = d1, c1
        avert.append("poids ajusté sur la dernière clôture en devise de cotation, change non ajusté")
    else:
        avert.append("poids du dernier suivi, sans ajustement")
        v_dernier = w
    s = rp["seuil"]
    if w >= s:
        raise NonCouvert("HORS_PERIMETRE", "seuil déjà atteint sur la dernière valeur : jugement laissé au moteur",
                         {"poids_estime": round(w, 6), "ok": ok, "qualite": q})
    x = s * (1 - w) / (w * (1 - s)) - 1
    return marge(m, cfg, cle, marche, ser, x, m.lire_date(cibles.get(marche, cibles["XNYS"])), d_dernier, v_dernier,
                 q, ok, avert, {"poids_estime": round(w, 6), "seuil": s, "sens": "hausse"})


def regle_tranches(m, cfg, p, rid, rp, etat_prec, cibles):
    st = _etat_regle(etat_prec, rid)
    cle_mesure = f"dd_{rp['etf_retenu']}" if rp.get("etf_retenu") else rp["mesure"]
    etats = {t["id"]: t.get("etat", "ARMEE") for t in st.get("tranches", [])}
    armees = [t for t in rp["tranches"] if etats.get(t["id"], "ARMEE") == "ARMEE"]
    if not armees:
        raise NonCouvert("HORS_PERIMETRE", "aucune tranche armée")
    t = max(armees, key=lambda x: x["seuil"])          # tranche dont le seuil est le moins profond
    marche_etat = etat_prec.get("marche") or {}
    avert = []
    if cle_mesure == "dd_eur_spx":
        cle, ms = "SPX", marche_etat.get("SPX") or {}
        ser = serie(ms, "eur")
        he = ms.get("hwm_eur") or {}
        hwm = he.get("valeur")
        if not he.get("complet"):
            avert.append("plus haut EUR incomplet (borne du drawdown) : marge possiblement surestimée")
    elif cle_mesure.startswith("dd_"):
        cle = cle_mesure[3:]
        ms = marche_etat.get(cle) or {}
        h = ms.get("hwm") or {}
        if not h.get("init_verifie"):
            raise NonCouvert("NON_EVALUEE", "plus haut non vérifié")
        ser, hwm = serie(ms), h.get("valeur")
    else:
        raise NonCouvert("HORS_PERIMETRE", f"mesure {cle_mesure} non prise en charge")
    if not ser or not hwm:
        raise NonCouvert("NON_EVALUEE", "aucune clôture ou aucun plus haut en mémoire")
    marche = (p.get("instruments", {}).get(cle) or {}).get("marche", "XNYS")
    d_dernier, niveau, q, ok = ser[-1]
    hwm = max(float(hwm), niveau)
    dd = niveau / hwm - 1
    if dd <= t["seuil"] + 1e-12:
        raise NonCouvert("HORS_PERIMETRE", f"seuil {t['id']} déjà atteint sur la dernière valeur : jugement laissé au moteur")
    x = (1 + t["seuil"]) * hwm / niveau - 1
    return marge(m, cfg, cle, marche, ser, x, m.lire_date(cibles.get(marche, cibles["XNYS"])), d_dernier, niveau, q, ok,
                 avert, {"drawdown_estime": round(dd, 6), "tranche": t["id"], "seuil": t["seuil"], "sens": "baisse"})


def regle_renfort(m, cfg, p, rid, rp, etat_prec, cibles):
    st = _etat_regle(etat_prec, rid)
    if st.get("etat") == "CONSOMMEE":
        raise NonCouvert("HORS_PERIMETRE", "règle consommée")
    cle = rp["instrument"]
    marche = (p.get("instruments", {}).get(cle) or {}).get("marche", "XNYS")
    ms = (etat_prec.get("marche") or {}).get(cle) or {}
    ser = serie(ms)
    if not ser:
        raise NonCouvert("NON_EVALUEE", "aucune clôture en mémoire")
    d_dernier, niveau, q, ok = ser[-1]
    if rp.get("reference") == "cloture_fixe":
        ref = (ms.get("reference") or {}).get("valeur")
    elif rp.get("reference") == "plus_haut_52s":
        fen = ms.get("fenetre_max") or []
        ref = max(fen[0]["v"], niveau) if fen else None
    else:
        ref = None
    if not ref:
        raise NonCouvert("NON_EVALUEE", "référence non initialisée")
    ratio = niveau / ref
    if ratio <= rp["ratio_max"] + 1e-12:
        raise NonCouvert("HORS_PERIMETRE", "condition de prix déjà remplie : jugement laissé au moteur")
    x = rp["ratio_max"] / ratio - 1
    return marge(m, cfg, cle, marche, ser, x, m.lire_date(cibles.get(marche, cibles["XNYS"])), d_dernier, niveau, q, ok,
                 ["la condition fondamentale n'est pas évaluée ici"],
                 {"ratio": round(ratio, 6), "seuil": rp["ratio_max"], "sens": "baisse"})


EVALUATEURS = {"seuil_poids": regle_seuil_poids, "tranches_drawdown": regle_tranches, "renfort": regle_renfort}


def niveau_b_r1(m, cfg, p, etat_prec, etat_apres, cibles) -> dict:
    """B · R1 « à confirmer » : le poids estimé sur la dernière clôture, même PROBABLE, atteint-il le seuil ?
    Les clôtures viennent de l'état APRÈS l'exécution (celle de la séance cible y figure), le suivi de l'état avant."""
    out = {}
    for rid, rp in p.get("regles", {}).items():
        if rp.get("type") != "seuil_poids":
            continue
        e = {**etat_prec, "marche": (etat_apres or etat_prec).get("marche")}
        try:
            regle_seuil_poids(m, cfg, p, rid, rp, e, cibles)
            out[rid] = {"statut": "AUCUNE"}
        except NonCouvert as x:
            ex = x.extra
            if "poids_estime" not in ex:
                out[rid] = {"statut": "NON_EVALUABLE", "motif": x.motif}
            elif ex.get("ok") is False:
                out[rid] = {"statut": "ALERTE_A_CONFIRMER", **ex}
            else:
                out[rid] = {"statut": "SEUIL_ATTEINT_JUGE_PAR_LE_MOTEUR", **ex}
    return out


def _egal(a, b) -> bool:
    if isinstance(b, list):
        return isinstance(a, list) and len(a) == len(b) and all(_egal(x, y) for x, y in zip(a, b))
    return isinstance(a, (int, float)) and math.isclose(a, b, abs_tol=1e-12)


def niveau_c(p) -> dict:
    """C · les seuils décidés n'ont pas bougé. R11 et R14 ne sont pas contrôlés ici."""
    ecarts = []
    for rid, attendu in INVARIANTS_C.items():
        rp = (p.get("regles") or {}).get(rid)
        if rp is None:
            ecarts.append(f"{rid} absente des paramètres")
            continue
        for cle, ref in attendu.items():
            val = [t.get("seuil") for t in rp.get("tranches", [])] if cle == "tranches" else rp.get(cle)
            if not _egal(val, ref):
                ecarts.append(f"{rid} {cle} : {val} au lieu de {ref}")
    return {"conforme": not ecarts, "ecarts": ecarts}


# ════════════════════════════════════════════════════════════════════════════
# Observation, cumuls, conditions de bascule
# ════════════════════════════════════════════════════════════════════════════

def cumuls_vides() -> dict:
    return {"schema": "cumuls-observation-a", "seances": 0, "accords": 0, "couvertures": 0, "faux_negatifs": 0,
            "en_couverture": False, "derniere_seance": None}


def evaluer_bascule(cumuls: dict, cfg: dict) -> dict:
    b = cfg["bascule"]
    criteres = [
        {"id": "V1", "libelle": "séances d'observation traitées", "requis": f">= {b['seances_min']}",
         "actuel": cumuls["seances"], "ok": cumuls["seances"] >= b["seances_min"]},
        {"id": "V2", "libelle": "couvertures réelles, une par épisode (moteur strict non évalué, niveau A l'aurait tenue)",
         "requis": f">= {b['couvertures_min']}", "actuel": cumuls["couvertures"],
         "ok": cumuls["couvertures"] >= b["couvertures_min"]},
        {"id": "V3", "libelle": "faux négatifs cumulés", "requis": f"<= {b['faux_negatifs_max']}",
         "actuel": cumuls["faux_negatifs"], "ok": cumuls["faux_negatifs"] <= b["faux_negatifs_max"]},
    ]
    manquants = [c["id"] for c in criteres if not c["ok"]]
    verdict = "BASCULE_PROPOSABLE" if not manquants else "OBSERVATION_EN_COURS"
    return {"verdict": verdict, "criteres": criteres, "manquants": manquants,
            "rappel": "La bascule est décidée par l'utilisateur, jamais par le module ni par la tâche."}


def maj_cumuls(cumuls: dict | None, bilan: dict, seance: str, mode: str) -> tuple:
    """Cumuls après cette exécution. Une séance ne compte qu'une fois ; seuls OFFICIEL et RATTRAPAGE comptent.
    Une couverture compte une fois par épisode : des séances consécutives où le niveau A tient au moins une règle
    que le moteur strict n'a pas pu évaluer valent une couverture (une panne de données, pas trois règles)."""
    vides = cumuls_vides()
    c = {**vides, **{k: v for k, v in (cumuls or {}).items() if k in vides}}
    nouveau = c["derniere_seance"] != seance and mode in MODES_COMPTES
    if nouveau:
        couvert = bool(bilan.get("rids_couverts"))
        c["seances"] += 1
        c["accords"] += bilan["accords"]
        c["couvertures"] += 1 if couvert and not c["en_couverture"] else 0
        c["en_couverture"] = couvert
        c["faux_negatifs"] += bilan["faux_negatifs"]
        c["derniere_seance"] = seance
    return c, nouveau


def observer(m, params: dict, etat_prec: dict | None, resultat: dict, cfg: dict, cumuls: dict | None = None,
             etat_apres: dict | None = None) -> dict:
    p = m.charger_params(params)
    etat_prec = etat_prec or {}
    mode = resultat["mode"]
    seance, instant = mode["seance_cible"], mode["maintenant_utc"]
    cibles = m.seances_par_marche(seance, m.lire_instant(instant))
    regles, bilan = {}, {"non_evaluees_strict": 0, "couvertures": 0, "non_couverts": 0, "accords": 0,
                         "abstentions": 0, "faux_negatifs": 0, "hors_perimetre": 0, "rids_couverts": []}
    for rid, rp in p.get("regles", {}).items():
        fn = EVALUATEURS.get(rp["type"])
        if fn is None:
            continue
        strict = (resultat.get("regles") or {}).get(rid) or {}
        evaluee = strict.get("evaluee", True)
        transition = any(e.get("type") in TRANSITIONS for e in strict.get("evenements", []))
        try:
            rec = fn(m, cfg, p, rid, rp, etat_prec, cibles)
        except NonCouvert as e:
            rec = {"verdict": e.statut, "motif": e.motif}
        rec["regle"], rec["libelle"], rec["strict_evaluee"] = rid, rp.get("libelle", rid), evaluee
        if not evaluee:
            bilan["non_evaluees_strict"] += 1
            if rec["verdict"] == "TENUE_PAR_MARGE":
                rec["categorie"] = "COUVERTURE"
                bilan["couvertures"] += 1
                bilan["rids_couverts"].append(rid)
            else:
                rec["categorie"] = "NON_COUVERT"
                bilan["non_couverts"] += 1
        elif rec["verdict"] == "TENUE_PAR_MARGE":
            if transition:
                rec["categorie"] = "FAUX_NEGATIF"
                bilan["faux_negatifs"] += 1
            else:
                rec["categorie"] = "ACCORD"
                bilan["accords"] += 1
        elif rec["verdict"] == "HORS_PERIMETRE":
            rec["categorie"] = "HORS_PERIMETRE"
            bilan["hors_perimetre"] += 1
        else:
            rec["categorie"] = "ABSTENTION"
            bilan["abstentions"] += 1
        regles[rid] = rec
    gardes = sorted(rid for rid, rp in p.get("regles", {}).items()
                    if rp.get("garde_date") and m.lire_date(seance) >= m.lire_date(rp["garde_date"]))
    c, nouveau = maj_cumuls(cumuls, bilan, seance, mode["mode"])
    bascule = evaluer_bascule(c, cfg)
    b = niveau_b_r1(m, cfg, p, etat_prec, etat_apres, cibles)
    cc = niveau_c(p)
    a_confirmer = sorted(r for r, v in b.items() if v["statut"] == "ALERTE_A_CONFIRMER")
    ligne = (f"Observation A, B, C (observation seule, aucune notification) : "
             f"A : {bilan['non_evaluees_strict']} règle(s) non évaluée(s) par le moteur, {bilan['couvertures']} tenue(s) par marge, "
             f"{bilan['accords']} accord(s), {bilan['faux_negatifs']} faux négatif(s) ; "
             f"B : {'R1 À CONFIRMER' if a_confirmer else 'aucune alerte R1 à confirmer'} ; "
             f"C : {'seuils conformes' if cc['conforme'] else 'ÉCART ' + ' ; '.join(cc['ecarts'])} ; "
             f"séances d'observation {c['seances']}/{cfg['bascule']['seances_min']} ; {bascule['verdict']}.")
    if a_confirmer:
        ligne = "ALERTE R1 À CONFIRMER (clôture non validée). " + ligne
    if not cc["conforme"]:
        ligne = "ALERTE SEUIL MODIFIÉ. " + ligne
    if bilan["faux_negatifs"]:
        ligne = "ALERTE FAUX NÉGATIF. " + ligne
    return {"version_observation": VERSION, "seance": seance, "instant": instant, "mode": mode["mode"],
            "config": {k: cfg[k] for k in ("k_sigma", "anciennete_defaut_seances", "anciennete_max_seances")},
            "bilan": bilan, "regles": regles, "b": b, "c": cc, "gardes_expirees_retirables": gardes,
            "cumuls": c, "seance_nouvelle": nouveau, "bascule": bascule, "ligne_rapport": ligne,
            "ligne_journal": [seance, instant, mode["mode"], str(bilan["non_evaluees_strict"]), str(bilan["couvertures"]),
                              str(bilan["accords"]), str(bilan["abstentions"]), str(bilan["faux_negatifs"]),
                              f"{c['seances']}/{cfg['bascule']['seances_min']}", bascule["verdict"]]}


# ════════════════════════════════════════════════════════════════════════════
# Contrôles et ligne de commande
# ════════════════════════════════════════════════════════════════════════════

def selftest() -> dict:
    ok = []
    s, w = 0.038, 0.034154
    ok.append(("hausse nécessaire R1", abs((s * (1 - w) / (w * (1 - s)) - 1) - 0.11706) < 5e-4))
    ok.append(("baisse nécessaire drawdown", abs(((1 - 0.08) * 100 / 96.15 - 1) - (-0.04315)) < 5e-4))
    ok.append(("baisse nécessaire ratio", abs((0.85 / 0.9863 - 1) - (-0.13828)) < 5e-4))
    c, nouveau = maj_cumuls(None, {"accords": 2, "couvertures": 1, "faux_negatifs": 0}, "2026-12-14", "RATTRAPAGE")
    c2, nouveau2 = maj_cumuls(c, {"accords": 2, "couvertures": 1, "faux_negatifs": 0}, "2026-12-14", "OFFICIEL")
    ok.append(("une séance ne compte qu'une fois", nouveau and not nouveau2 and c2["seances"] == 1))
    c3, _ = maj_cumuls(c2, {"accords": 0, "couvertures": 0, "faux_negatifs": 1}, "2026-12-15", "OFFICIEL")
    ok.append(("un faux négatif est cumulé", c3["faux_negatifs"] == 1))
    c4, _ = maj_cumuls(c3, {"accords": 9, "couvertures": 0, "faux_negatifs": 0}, "2026-12-16", "CONTROLE")
    ok.append(("le mode CONTRÔLE ne compte pas", c4["seances"] == c3["seances"]))
    e1, _ = maj_cumuls(None, {"accords": 0, "faux_negatifs": 0, "rids_couverts": ["R1"]}, "2026-12-14", "OFFICIEL")
    e2, _ = maj_cumuls(e1, {"accords": 0, "faux_negatifs": 0, "rids_couverts": ["R1", "R3"]}, "2026-12-15", "OFFICIEL")
    e3, _ = maj_cumuls(e2, {"accords": 0, "faux_negatifs": 0, "rids_couverts": []}, "2026-12-16", "OFFICIEL")
    e4, _ = maj_cumuls(e3, {"accords": 0, "faux_negatifs": 0, "rids_couverts": ["R8"]}, "2026-12-17", "OFFICIEL")
    ok.append(("une couverture compte par épisode", e2["couvertures"] == 1 and e4["couvertures"] == 2))
    ref = {r: {"tranches": [{"seuil": s} for s in a["tranches"]]} if "tranches" in a else dict(a)
           for r, a in INVARIANTS_C.items()}
    ok.append(("seuils du registre conformes", niveau_c({"regles": ref})["conforme"]))
    ref["R1"]["seuil"] = 0.05
    ok.append(("un seuil modifié est signalé", not niveau_c({"regles": ref})["conforme"]))
    return {"ok": all(v for _, v in ok), "controles": ok, "version": VERSION}


def _lire(chemin):
    if chemin in (None, "", "-"):
        return None
    with open(chemin, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="observation_niveau_a")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("selftest")
    sp.add_parser("version")
    a = sp.add_parser("observer")
    a.add_argument("--moteur", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "moteur_v3.py"))
    a.add_argument("--params", required=True)
    a.add_argument("--etat", help="état lu AVANT l'exécution du moteur (celui du journal)")
    a.add_argument("--resultat", required=True, help="sortie/resultat.json du moteur")
    a.add_argument("--etat-apres", help="sortie/etat.json écrit par le moteur (niveau B : dernière clôture collectée)")
    a.add_argument("--cumuls", help="cumuls précédents (bloc du journal), absent à la première exécution")
    a.add_argument("--config", help="surcharge JSON de la configuration (facultatif)")
    a.add_argument("--sortie", required=True)
    x = ap.parse_args(argv)
    if x.cmd == "selftest":
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if x.cmd == "version":
        with open(os.path.abspath(__file__), "rb") as f:
            print(json.dumps({"version": VERSION, "sha256_fichier": hashlib.sha256(f.read()).hexdigest()}))
        return 0
    try:
        m = charger_moteur(x.moteur)
        res = observer(m, _lire(x.params), _lire(x.etat), _lire(x.resultat), fusionner_config(_lire(x.config)), _lire(x.cumuls),
                       _lire(x.etat_apres))
        os.makedirs(x.sortie, exist_ok=True)
        with open(os.path.join(x.sortie, "observation_a.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        m._ecrire_journal(os.path.join(x.sortie, "cumuls_a.json"), res["cumuls"])
        print(json.dumps({"ligne_rapport": res["ligne_rapport"], "ligne_journal": res["ligne_journal"],
                          "faux_negatifs": res["bilan"]["faux_negatifs"], "bascule": res["bascule"]["verdict"],
                          "seance_nouvelle": res["seance_nouvelle"]}, ensure_ascii=False))
        return 0
    except Exception as e:                       # l'observation ne bloque jamais le pilotage
        print(json.dumps({"erreur": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
