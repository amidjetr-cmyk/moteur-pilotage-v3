#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests publics du mode réel de poche_offensive.py (Phase 5) : données entièrement synthétiques, aucune donnée personnelle.

    python3 -m unittest -v test_poche_reel

Ce qui est vérifié : le bloc « reel » des paramètres, l'état réel (schéma 0.4.0) et son intégrité, le rejeu d'une séance sans
exécution simulée, chaque confirmation (achat, vente, stop natif, sortie non exécutée) avec ses refus et ses violations, la
comptabilité en R sur les prix réels, l'écart d'exécution, le plafond de la poche, la mesure du palier et son passage décidé, les
verrous d'activation (un test par code de refus), le rapport, les notifications et les commandes. Aucun test ne passe d'ordre :
le programme n'en passe pas.

Les tests s'appuient sur les jeux de données de test_poche_offensive.py (séries synthétiques à graines fixes).
"""
import contextlib
import copy
import datetime as dt
import io
import json
import math
import os
import re
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
import test_poche_offensive as T

po, C = T.po, T.C
J = T.JOURS

# ───────────────────────────── Paramètres, état et scénarios du mode réel ─────────────────────────────

TEXTE = "Papier abouti sur huit semaines, rétro-test lu : je passe au réel au palier 1."
DECISION = {"date": "2026-12-04", "texte": TEXTE, "etat_papier": "a" * 64, "retrotest": "b" * 64}
PRIVES_REEL = {**T.PRIVES, "mode": "reel", "risque": {"risque_trade_pct": 0.005},
               "reel": {"palier": 1, "plafond_poche_eur": 20000, "decision": DECISION}}
PARAMS_REEL = po.charger_params(PRIVES_REEL)


def prives_reel(**modifs):
    """Bloc privé réel modifié par chemin (« reel__palier » descend dans les dictionnaires)."""
    prives = copy.deepcopy(PRIVES_REEL)
    for chemin, valeur in modifs.items():
        cible = prives
        *tete, dernier = chemin.split("__")
        for k in tete:
            cible = cible.setdefault(k, {})
        cible[dernier] = valeur
    return prives


def params_reel(**modifs):
    return po.charger_params(prives_reel(**modifs))


def origine(p=None):
    p = p or PARAMS_REEL
    return {"date": p["reel"]["decision"]["date"], "seance": T.FIN.isoformat(), "decision_empreinte": C.empreinte(p["reel"]["decision"]),
            "texte": TEXTE, "etat_papier": "a" * 64, "retrotest": "b" * 64, "verdict": "NON_REJETEE",
            "coeur": "c" * 64, "poche_offensive": "d" * 64, "jours_papier": 40}


def etat_reel(p=None, depart=T.FIN):
    """État réel plat à la clôture de `depart` (ce que crée passage_reel)."""
    p = p or PARAMS_REEL
    return po.etat_reel_neuf(p, depart, origine(p))


def reel_a_fin(*props, p=None):
    """État réel à la clôture de FIN, avec les propositions enregistrées par le code (validées)."""
    p = p or PARAMS_REEL
    etat = etat_reel(p)
    for pr in props:
        res = po.enregistrer(p, etat, T.COLLECTE, pr)
        assert res["enregistree"], res["validation"]["rejets"]
        etat = res["etat"]
    return etat


def iso(d):
    return d if isinstance(d, str) else d.isoformat()


def decider(etat, type_, date, p=None, **kw):
    r = po.decider(p or PARAMS_REEL, etat, {"type": type_, "date": iso(date), **kw})
    return r["etat"], r["effets"]


def evaluer(etat, series, d, p=None, tenus=("A",)):
    return po.evaluer(p or PARAMS_REEL, etat, T.collecte_a(d, series, tenus=tenus))


def barre_a(series, d):
    return next(b for b in series["A"]["barres"] if b[0] == iso(d))


def derouler_reel(etat, series, jours, p=None, avant=None):
    """Un run par séance ; `avant(etat, d)` : confirmations de l'utilisateur avant l'évaluation de la séance d. Renvoie (état, résultats)."""
    out = []
    for d in jours:
        if avant:
            etat = avant(etat, d)
        res = evaluer(etat, series, d, p)
        etat = res["etat"]
        out.append(res)
    return etat, out


def refuse(tc, etat, dec, fragment, p=None):
    """La décision est refusée avec un motif lisible et laisse l'état strictement inchangé (aucune modification à moitié faite)."""
    copie = copy.deepcopy(etat)
    with tc.assertRaises(ValueError) as cm:
        po.appliquer_decision(copie, p or PARAMS_REEL, dec)
    tc.assertIn(fragment, str(cm.exception))
    tc.assertEqual(copie, etat)


SERIES_CYCLE = T.scenario(T.LIGNES_CYCLE)    # j1 entrée, j2 objectif TP1, j3 rien, j4 stop relevé touché
SERIES_STOP = T.scenario(T.LIGNES_STOP)      # j1 entrée, j2 stop initial touché
ETAT_PROP = reel_a_fin(T.PROP_A)
PID = next(iter(ETAT_PROP["propositions"]))
PROP = ETAT_PROP["propositions"][PID]
OUVERTURE_J1 = barre_a(SERIES_CYCLE, J[0])[1]
# Plan sur l'exécution à l'ouverture de j1 : risque unitaire, objectif TP1 et ses titres
R_UNIT = OUVERTURE_J1 - PROP["stop"]
TP1 = OUVERTURE_J1 + 2 * R_UNIT


def achat(etat=None, **kw):
    """Achat confirmé à l'ouverture de la première séance, conforme au plan : titres de la proposition, prix de l'ouverture, 1 € de
    frais, stop natif au stop du plan. Chaque argument se surcharge ; `date` aussi. Renvoie (état, effets)."""
    dec = {"id": PID, "unites": PROP["unites"], "prix": OUVERTURE_J1, "frais": 1.0, "stop_natif": PROP["stop"], **kw}
    date = dec.pop("date", J[0])
    return decider(ETAT_PROP if etat is None else etat, "CONFIRMER_ACHAT", date, **dec)


def position_ouverte(**kw):
    """État réel avec l'achat du plan confirmé (stop natif posé), avant toute évaluation."""
    return achat(**kw)[0]


def ids_positions(etat):
    return sorted(etat["positions"])


class TestFixturesDuReel(unittest.TestCase):
    """Les jeux de test eux-mêmes : une erreur ici fausserait tous les tests qui suivent."""

    def test_parametres_et_etat_de_depart_valides(self):
        self.assertEqual(po.valider_params(PARAMS_REEL), [])
        self.assertEqual(po.verifier_etat(etat_reel()), {"ok": True, "erreurs": []})
        self.assertEqual(po.verifier_etat(ETAT_PROP), {"ok": True, "erreurs": []})

    def test_proposition_du_scenario(self):
        self.assertEqual((PROP["cle"], PROP["unites"], PROP["date_entree_prevue"], PROP["expire_le"]), ("A", 23, "2026-12-07", "2026-12-08"))
        self.assertEqual((PROP["entree_ref"], PROP["stop"], PROP["limite_achat"]), (84.88, 83.22, 85.295))
        self.assertGreater(PROP["limite_achat"], OUVERTURE_J1)                       # l'ouverture de j1 est dans la limite d'achat
        self.assertAlmostEqual(R_UNIT, 1.826, places=6)
        self.assertAlmostEqual(TP1, 88.698, places=6)


# ═════════════════════════════ Bloc « reel » des paramètres ═════════════════════════════

class TestParamsReel(unittest.TestCase):
    def erreurs(self, **modifs):
        return po.valider_params(params_reel(**modifs))

    def assertErreur(self, erreurs, fragment):
        self.assertTrue(any(fragment in e for e in erreurs), (fragment, erreurs))

    def test_parametres_reels_valides(self):
        self.assertEqual(po.valider_params(PARAMS_REEL), [])
        self.assertEqual(PARAMS_REEL["mode"], "reel")
        self.assertEqual(PARAMS_REEL["reel"]["palier"], 1)

    def test_le_defaut_est_sans_bloc_reel(self):
        self.assertIsNone(po.DEFAUTS_POCHE["reel"])
        self.assertIsNone(T.PARAMS["reel"])
        self.assertEqual(po.valider_params(T.PARAMS), [])

    def test_bloc_requis_en_mode_reel(self):
        sans = po.charger_params({**T.PRIVES, "mode": "reel", "risque": {"risque_trade_pct": 0.005}})
        e = po.valider_params(sans)
        self.assertEqual(len(e), 1, e)
        self.assertIn("reel : bloc requis en mode « reel »", e[0])
        for faux in ("x", 3, [], True):
            self.assertErreur(self.erreurs(reel=faux), "reel : bloc requis")

    def test_bloc_reserve_au_mode_reel(self):
        p = po.charger_params({**T.PRIVES, "reel": PRIVES_REEL["reel"]})
        self.assertErreur(po.valider_params(p), "reel : bloc réservé au mode « reel »")

    def test_le_mode_reste_papier_ou_reel(self):
        self.assertErreur(po.valider_params(po.charger_params({**PRIVES_REEL, "mode": "demo"})), "mode : « papier » ou « reel »")

    def test_cles_inconnues(self):
        self.assertErreur(self.erreurs(reel__extra=1), "reel.extra : clé inconnue")
        self.assertErreur(self.erreurs(reel__decision__extra=1), "reel.decision.extra : clé inconnue")
        for libre in ("commentaire", "note", "auteur", "signature"):
            self.assertErreur(self.erreurs(**{f"reel__decision__{libre}": "x"}), f"reel.decision.{libre} : clé inconnue")

    def test_ensembles_fermes_du_verrou(self):
        """Ce que le verrou accepte est une liste fermée : un verdict ou une clé de plus changerait la porte, il faut alors le dire ici."""
        self.assertEqual(po.VERDICTS_RETROTEST, ("REJETEE", "NON_CONCLUANT", "NON_REJETEE"))
        self.assertEqual(po.CLES_DECISION_REEL, {"date", "texte", "etat_papier", "retrotest"})

    def test_palier(self):
        for bon in (1, 2, 3):
            self.assertEqual(self.erreurs(reel__palier=bon), [], bon)
        for mauvais in (0, 4, -1, 1.0, 1.5, "1", None, True, False, [1]):
            self.assertErreur(self.erreurs(reel__palier=mauvais), "reel.palier")

    def test_plafond(self):
        for bon in (10000, 10000.5, 1e9, 20000):
            self.assertEqual(self.erreurs(reel__plafond_poche_eur=bon), [], bon)
        for mauvais in (0, -5, "20000", None, True, float("inf"), float("nan"), 1e9 + 1, [20000]):
            self.assertErreur(self.erreurs(reel__plafond_poche_eur=mauvais), "reel.plafond_poche_eur : nombre positif attendu")

    def test_plafond_au_moins_egal_au_capital_initial(self):
        self.assertErreur(self.erreurs(reel__plafond_poche_eur=9999), "au moins égal à capital_initial_eur")
        self.assertEqual(self.erreurs(reel__plafond_poche_eur=10000), [])            # égal : accepté

    def test_decision_ecrite_requise(self):
        for faux in (None, "texte", [], 3):
            self.assertErreur(self.erreurs(reel__decision=faux), "reel.decision : objet attendu")
        sans_cle = {k: v for k, v in DECISION.items() if k != "texte"}
        self.assertErreur(self.erreurs(reel__decision=sans_cle), "reel.decision.texte")

    def test_date_de_la_decision(self):
        self.assertEqual(self.erreurs(reel__decision__date="2026-12-04"), [])
        for mauvaise in ("2026-13-01", "2026-02-30", "2026-1-1", "04/12/2026", "2026-W49-5", "20261204", 20261204, None, "2026-12-04 "):
            self.assertErreur(self.erreurs(reel__decision__date=mauvaise), "reel.decision.date : AAAA-MM-JJ")

    def test_texte_de_la_decision(self):
        self.assertEqual(self.erreurs(reel__decision__texte="x" * 20), [])
        self.assertEqual(self.erreurs(reel__decision__texte="x" * 600), [])
        self.assertEqual(self.erreurs(reel__decision__texte="  " + "x" * 20 + "  "), [])          # les espaces de bordure ne comptent pas
        for mauvais in ("x" * 19, "   " + "x" * 19, "", "x" * 601, None, 12, ["x" * 30]):
            self.assertErreur(self.erreurs(reel__decision__texte=mauvais), "reel.decision.texte : décision écrite de 20 à 600")

    def test_empreintes_de_la_decision(self):
        for cle in ("etat_papier", "retrotest"):
            self.assertEqual(self.erreurs(**{f"reel__decision__{cle}": "0123456789abcdef" * 4}), [])
            for mauvaise in ("A" * 64, "a" * 63, "a" * 65, "g" * 64, "", None, 5, ["a" * 64], "a" * 63 + "\n"):
                self.assertErreur(self.erreurs(**{f"reel__decision__{cle}": mauvaise}), f"reel.decision.{cle} : empreinte SHA-256")

    def test_risque_par_trade_plafonne_par_palier(self):
        plafonds = {1: 0.005, 2: 0.0075, 3: 0.01}
        self.assertEqual(po.PALIERS_REEL, plafonds)
        for palier, plafond in plafonds.items():
            self.assertEqual(self.erreurs(reel__palier=palier, risque__risque_trade_pct=plafond), [], palier)
            self.assertEqual(self.erreurs(reel__palier=palier, risque__risque_trade_pct=plafond / 2), [], palier)
            self.assertErreur(self.erreurs(reel__palier=palier, risque__risque_trade_pct=plafond * 1.01),
                              f"risque.risque_trade_pct : {plafond} au plus au palier {palier}")

    def test_le_risque_par_defaut_depasse_le_palier_1(self):
        """Le défaut générique (1 %) est celui du palier 3 : sans réglage explicite, le palier 1 refuse (pas de dépassement silencieux)."""
        sans = prives_reel()
        del sans["risque"]
        self.assertEqual(po.DEFAUTS_POCHE["risque"]["risque_trade_pct"], 0.01)
        self.assertErreur(po.valider_params(po.charger_params(sans)), "0.005 au plus au palier 1")

    def test_le_bloc_reel_se_fusionne_sans_toucher_aux_defauts(self):
        self.assertEqual(PARAMS_REEL["reel"], PRIVES_REEL["reel"])
        self.assertIsNone(po.DEFAUTS_POCHE["reel"])
        self.assertEqual(po.DEFAUTS_POCHE["mode"], "papier")

    def test_exiger_mode(self):
        sans = po.charger_params({**T.PRIVES, "mode": "reel", "risque": {"risque_trade_pct": 0.005}})
        with self.assertRaises(po.ErreurParams) as cm:
            po.exiger_mode(sans)
        self.assertIn("passage-reel", str(cm.exception))
        po.exiger_mode(PARAMS_REEL)
        po.exiger_mode(T.PARAMS)
        po.exiger_mode(po.charger_params({**T.PRIVES, "reel": {"palier": 1}}))      # papier : le bloc n'est pas regardé ici (valider_params le refuse)

    def test_les_fonctions_metier_exigent_le_bloc(self):
        sans = po.charger_params({**T.PRIVES, "mode": "reel", "risque": {"risque_trade_pct": 0.005}})
        with self.assertRaises(po.ErreurParams):
            po.evaluer(sans, etat_reel(), T.COLLECTE)
        with self.assertRaises(po.ErreurParams):
            po.decider(sans, etat_reel(), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1})
        with self.assertRaises(po.ErreurParams):
            po.enregistrer(sans, etat_reel(), T.COLLECTE, T.PROP_A)


# ═════════════════════════════ État réel : schéma 0.4.0 et intégrité ═════════════════════════════

def etat_modifie(**modifs):
    return T.reseller(etat_reel(), **modifs)


def position_reelle(**kw):
    """Position réelle complète (titres du plan, stop natif posé, rien à confirmer)."""
    base = dict(entree=100.0, stop=95.0, unites=10, stop_natif=95.0, stop_natif_alerte=None, a_confirmer=[])
    base.update(kw)
    return T.position("A", **base)


def position_de(cle, **kw):
    """Comme position_reelle, pour la valeur `cle` (plusieurs positions dans un même état)."""
    base = dict(entree=100.0, stop=95.0, unites=10, stop_natif=95.0, stop_natif_alerte=None, a_confirmer=[])
    base.update(kw)
    return T.position(cle, **base)


def sortie_a_confirmer(unites, prix=95.0, raison="STOP", seance="2026-12-08"):
    return {"seance": seance, "raison": raison, "unites": unites, "prix": prix}


class TestEtatReel(unittest.TestCase):
    def ko(self, etat, fragment):
        v = po.verifier_etat(etat)
        self.assertFalse(v["ok"], fragment)
        self.assertTrue(any(fragment in e for e in v["erreurs"]), (fragment, v["erreurs"]))

    def test_etat_reel_neuf(self):
        e = etat_reel()
        self.assertEqual((e["mode"], e["version_schema"], e["derniere_seance"], e["run_seq"]), ("reel", "0.4.0", "2026-12-04", 0))
        self.assertEqual((e["capital"]["cash"], e["capital"]["initial"], e["capital"]["verse_total"]), (10000.0, 10000.0, 0.0))
        self.assertEqual((e["positions"], e["propositions"], e["journal"], e["violations"]), ({}, {}, [], []))
        self.assertEqual(e["reel"]["palier"], {"numero": 1, "depuis": "2026-12-04", "dd_max": 0.0,
                                                "base": {"n": 0, "somme_r": 0.0, "date": "2026-12-04"}})
        self.assertEqual(e["reel"]["execution"], {"entrees": {"n": 0, "somme_ecart_r": 0.0}, "sorties": {"n": 0, "somme_ecart_r": 0.0}, "ecarts": []})
        self.assertEqual((e["reel"]["sorties_hors_signal"], e["reel"]["confirmations"]), (0, []))
        self.assertEqual(e["reel"]["origine"], origine())
        self.assertEqual(e["empreinte"], C.empreinte(e))

    def test_le_palier_de_depart_vient_des_parametres(self):
        for palier in (1, 2, 3):
            e = etat_reel(params_reel(reel__palier=palier))
            self.assertEqual(e["reel"]["palier"]["numero"], palier)

    def test_l_etat_papier_reste_en_0_3_0_sans_section_reel(self):
        e = po.etat_vide(T.PARAMS)
        self.assertEqual((e["mode"], e["version_schema"]), ("papier", "0.3.0"))
        self.assertNotIn("reel", e)
        self.assertEqual(po.VERSIONS_SCHEMA_ETAT, {"papier": "0.3.0", "reel": "0.4.0"})
        self.assertTrue(po.verifier_etat(e)["ok"])

    def test_les_versions_ne_se_melangent_pas(self):
        self.ko(etat_modifie(version_schema="0.3.0"), "version_schema incompatible")
        self.ko(T.reseller(po.etat_vide(T.PARAMS), version_schema="0.4.0"), "version_schema incompatible")
        self.ko(etat_modifie(version_schema="0.5.0"), "version_schema incompatible")
        self.assertTrue(po.verifier_etat(etat_modifie(version_schema="0.4.7"))["ok"])          # patch : accepté
        for mode in ("demo", None, 3):
            self.ko(etat_modifie(mode=mode), "mode : « papier » ou « reel » attendu")

    def test_section_reel_reservee_au_mode_reel(self):
        e = copy.deepcopy(po.etat_vide(T.PARAMS))
        e["reel"] = etat_reel()["reel"]
        self.ko(po.sceller(e), "section réservée à un état en mode « reel »")

    def test_section_reel_absente_ou_incomplete(self):
        e = copy.deepcopy(etat_reel())
        del e["reel"]
        self.ko(po.sceller(e), "reel : champs origine, palier")
        for cle in po.CHAMPS_REEL:
            e = copy.deepcopy(etat_reel())
            del e["reel"][cle]
            self.ko(po.sceller(e), "reel : champs origine, palier")
        self.ko(etat_modifie(reel=[]), "reel : champs origine, palier")

    def test_chaque_champ_d_origine_est_exige(self):
        exiges = ("date", "seance", "decision_empreinte", "texte", "etat_papier", "retrotest", "verdict", "coeur", "poche_offensive", "jours_papier")
        self.assertEqual(po.CHAMPS_ORIGINE, exiges)
        for cle in exiges:
            e = copy.deepcopy(etat_reel())
            del e["reel"]["origine"][cle]
            with self.subTest(cle=cle):
                self.ko(po.sceller(e), "reel.origine : champs")

    def test_champs_invalides_de_la_section_reel(self):
        cas = [
            ({"reel__origine": {"date": "2026-12-04"}}, "reel.origine"),
            ({"reel__origine": None}, "reel.origine"),
            ({"reel__palier": None}, "reel.palier"),
            ({"reel__palier__numero": 0}, "reel.palier"),
            ({"reel__palier__numero": 4}, "reel.palier"),
            ({"reel__palier__numero": True}, "reel.palier"),
            ({"reel__palier__numero": "1"}, "reel.palier"),
            ({"reel__palier__depuis": "04/12/2026"}, "reel.palier"),
            ({"reel__palier__dd_max": "x"}, "reel.palier"),
            ({"reel__palier__base": None}, "reel.palier"),
            ({"reel__palier__base__n": -1}, "reel.palier"),
            ({"reel__palier__base__n": 1.5}, "reel.palier"),
            ({"reel__palier__base__somme_r": "x"}, "reel.palier"),
            ({"reel__palier__base__date": "demain"}, "reel.palier"),
            ({"reel__execution": None}, "reel.execution"),
            ({"reel__execution__ecarts": "x"}, "reel.execution"),
            ({"reel__execution__ecarts": [{}] * (po.ECARTS_MAX + 1)}, "reel.execution"),
            ({"reel__execution__entrees": {"n": -1, "somme_ecart_r": 0.0}}, "reel.execution"),
            ({"reel__execution__entrees": {"n": 0}}, "reel.execution"),
            ({"reel__execution__sorties": None}, "reel.execution"),
            ({"reel__execution__sorties__n": 1.5}, "reel.execution"),
            ({"reel__execution__sorties__somme_ecart_r": "x"}, "reel.execution"),
            ({"reel__sorties_hors_signal": -1}, "reel.sorties_hors_signal"),
            ({"reel__sorties_hors_signal": True}, "reel.sorties_hors_signal"),
            ({"reel__sorties_hors_signal": "2"}, "reel.sorties_hors_signal"),
            ({"reel__confirmations": "x"}, "reel.confirmations"),
            ({"reel__confirmations": [{}] * (po.CONFIRMATIONS_MAX + 1)}, "reel.confirmations"),
        ]
        for modifs, fragment in cas:
            with self.subTest(modifs=modifs):
                self.ko(etat_modifie(**modifs), fragment)

    def test_limites_exactes_des_pistes_d_audit(self):
        self.assertTrue(po.verifier_etat(etat_modifie(reel__execution__ecarts=[{}] * po.ECARTS_MAX))["ok"])
        self.assertTrue(po.verifier_etat(etat_modifie(reel__confirmations=[{}] * po.CONFIRMATIONS_MAX))["ok"])
        self.assertEqual((po.ECARTS_MAX, po.CONFIRMATIONS_MAX), (40, 80))

    def test_position_reelle_valide(self):
        e = T.avec_positions(etat_reel(), position_reelle())
        self.assertEqual(po.verifier_etat(e), {"ok": True, "erreurs": []})

    def test_position_reelle_champs_requis(self):
        for cle in po.POS_CHAMPS_REEL:
            pos = position_reelle()
            del pos[cle]
            self.ko(T.avec_positions(etat_reel(), pos), "champs manquants")

    def test_une_position_papier_n_a_pas_les_champs_reels(self):
        pos = T.position("A", entree=100.0, stop=95.0, unites=10)
        self.ko(T.avec_positions(etat_reel(), pos), "champs manquants")
        papier = T.avec_positions(po.etat_vide(T.PARAMS), pos)
        self.assertTrue(po.verifier_etat(papier)["ok"])
        pos_reelle = position_reelle()
        self.assertTrue(po.verifier_etat(T.avec_positions(po.etat_vide(T.PARAMS), pos_reelle))["ok"])      # des champs en plus ne gênent pas le papier

    def test_stop_natif_et_alerte(self):
        for natif in (None, 95.0, 0.01):
            self.assertTrue(po.verifier_etat(T.avec_positions(etat_reel(), position_reelle(stop_natif=natif)))["ok"], natif)
        for natif in (0, -1.0, "95", True, [95.0]):
            self.ko(T.avec_positions(etat_reel(), position_reelle(stop_natif=natif)), "stop natif : nombre positif ou null attendu")
        self.assertTrue(po.verifier_etat(T.avec_positions(etat_reel(), position_reelle(stop_natif_alerte="2026-12-08")))["ok"])
        for alerte in ("demain", 20261208, True, "2026-13-01"):
            self.ko(T.avec_positions(etat_reel(), position_reelle(stop_natif_alerte=alerte)), "stop_natif_alerte")

    def test_sorties_a_confirmer(self):
        sig = {"seance": "2026-12-08", "raison": "TP1", "unites": 4, "prix": 110.0}
        self.assertTrue(po.verifier_etat(T.avec_positions(etat_reel(), position_reelle(unites=6, a_confirmer=[sig])))["ok"])
        mauvaises = ["x", [{}], [{"seance": "2026-12-08", "raison": "TP1", "unites": 0, "prix": 110.0}],
                     [{"seance": "2026-12-08", "raison": "TP1", "unites": 1.5, "prix": 110.0}],
                     [{"seance": "2026-12-08", "raison": "TP1", "unites": True, "prix": 110.0}],
                     [{"seance": "2026-12-08", "raison": "TP1", "unites": 4, "prix": "x"}],
                     [{"seance": "2026-12-08", "raison": "TP1", "unites": 4}], [sig, 3], {}, "", None, {"seance": "2026-12-08"}]
        for liste in mauvaises:
            with self.subTest(liste=liste):
                self.ko(T.avec_positions(etat_reel(), position_reelle(unites=6, a_confirmer=liste)), "sorties à confirmer : liste d'objets")

    def test_zero_unite_du_plan_admis_si_des_titres_sont_a_confirmer(self):
        """Toutes les sorties du plan sont signalées : `unites` tombe à 0, les titres détenus sont ceux à confirmer."""
        sig = {"seance": "2026-12-08", "raison": "STOP", "unites": 10, "prix": 95.0}
        tout = position_reelle(unites=0, a_confirmer=[sig])
        self.assertTrue(po.verifier_etat(T.avec_positions(etat_reel(), tout))["ok"])
        self.ko(T.avec_positions(etat_reel(), position_reelle(unites=0, a_confirmer=[])), "aucun titre détenu")
        self.ko(T.avec_positions(etat_reel(), position_reelle(unites=-1, a_confirmer=[sig])), "unités entières ≥ 0 attendues")
        self.ko(T.avec_positions(etat_reel(), position_reelle(unites=1.5)), "unités entières ≥ 0 attendues")
        papier = T.position("A", unites=0)
        self.ko(T.avec_positions(po.etat_vide(T.PARAMS), papier), "unités entières ≥ 1 attendues")

    def test_titres_detenus_valorisation_et_risque(self):
        """Valorisation et risque ouvert portent sur les titres détenus (plan + sorties non confirmées), pas sur ceux du plan."""
        sig = {"seance": "2026-12-08", "raison": "TP1", "unites": 6, "prix": 110.0}
        pos = position_reelle(unites=4, a_confirmer=[sig], dernier=108.0)
        etat = etat_reel()
        etat["capital"]["cash"] = 9000.0
        etat["positions"][pos["id"]] = pos
        self.assertEqual(po.unites_detenues(pos), 10)
        self.assertEqual(po.equity(etat), 9000.0 + 10 * 108.0)
        self.assertEqual(po.risque_ouvert(etat), 10 * (100.0 - 95.0))
        self.assertEqual(po.risque_ouvert(etat, "systematique"), 50.0)
        self.assertEqual(po.risque_ouvert(etat, "discretionnaire"), 0.0)
        # une position papier n'a pas de sortie à confirmer
        self.assertEqual(po.unites_detenues(T.position("A", unites=7)), 7)

    def test_le_risque_ouvert_ignore_un_stop_au_dessus_de_l_entree(self):
        pos = position_reelle(unites=4, stop=102.0, stop_natif=102.0, a_confirmer=[{"seance": "2026-12-08", "raison": "TP1", "unites": 6, "prix": 110.0}])
        etat = etat_reel()
        etat["positions"][pos["id"]] = pos
        self.assertEqual(po.risque_ouvert(etat), 0.0)                                # profit verrouillé : jamais un risque négatif


class TestCoherenceParametresEtat(unittest.TestCase):
    def test_coherents(self):
        self.assertEqual(po.controle_coherence(PARAMS_REEL, etat_reel()), [])
        self.assertEqual(po.controle_coherence(T.PARAMS, po.etat_vide(T.PARAMS)), [])

    def test_mode_different(self):
        e = po.controle_coherence(T.PARAMS, etat_reel())
        self.assertEqual(len(e), 1)
        self.assertIn("mode de l'état (reel) différent de celui des paramètres (papier)", e[0])
        e = po.controle_coherence(PARAMS_REEL, po.etat_vide(T.PARAMS))
        self.assertEqual(len(e), 1)
        self.assertIn("mode de l'état (papier) différent de celui des paramètres (reel)", e[0])

    def test_capital_modifie(self):
        p = po.charger_params(prives_reel(capital_initial_eur=10500))
        e = po.controle_coherence(p, etat_reel())
        self.assertEqual(len(e), 1)
        self.assertIn("capital_initial_eur modifié", e[0])

    def test_palier_des_parametres_different_de_celui_de_l_etat(self):
        e = po.controle_coherence(params_reel(reel__palier=2), etat_reel())
        self.assertEqual(len(e), 1)
        self.assertIn("reel.palier des paramètres (2) différent de celui de l'état (1)", e[0])

    def test_la_decision_ecrite_ne_se_reecrit_pas(self):
        autre = params_reel(reel__decision__texte="Autre décision, écrite après coup, d'un autre contenu.")
        e = po.controle_coherence(autre, etat_reel())
        self.assertEqual(len(e), 1)
        self.assertIn("reel.decision différente de celle du passage au réel", e[0])
        for cle, valeur in (("date", "2026-12-05"), ("etat_papier", "c" * 64), ("retrotest", "c" * 64)):
            self.assertEqual(len(po.controle_coherence(params_reel(**{f"reel__decision__{cle}": valeur}), etat_reel())), 1, cle)

    def test_une_decision_qui_n_est_pas_un_objet_est_une_incoherence(self):
        for faux in (None, "texte", [], 3):
            e = po.controle_coherence(params_reel(reel__decision=faux), etat_reel())
            self.assertEqual(len(e), 1, faux)
            self.assertIn("reel.decision différente de celle du passage au réel", e[0])

    def test_evaluer_et_decider_refusent_une_incoherence(self):
        for p, etat in ((T.PARAMS, etat_reel()), (PARAMS_REEL, po.etat_vide(T.PARAMS)), (params_reel(reel__palier=2), etat_reel())):
            with self.assertRaises(po.ErreurEtat):
                po.evaluer(p, etat, T.COLLECTE)
            with self.assertRaises(po.ErreurEtat):
                po.decider(p, etat, {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1})
            with self.assertRaises(po.ErreurEtat):
                po.enregistrer(p, etat, T.COLLECTE, T.PROP_A)


# ═════════════════════════════ Rejeu d'une séance en mode réel ═════════════════════════════

STOP_J2 = 85.998904                           # stop requis après l'objectif TP1 du scénario (clôture − 3 ATR, valeur de référence du jeu de test)


class TestRejeuReel(unittest.TestCase):
    def test_aucune_execution_simulee(self):
        res = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])
        self.assertEqual(res["mode_poche"], "reel")
        self.assertEqual(T.types(res), ["ENTREE_A_CONFIRMER"])
        e = res["etat"]
        self.assertEqual((e["positions"], list(e["propositions"]), e["capital"]["cash"]), ({}, [PID], 10000.0))
        ev = res["evenements"][0]
        self.assertEqual((ev["cle"], ev["donnees"]["id"], ev["donnees"]["unites"], ev["donnees"]["limite"], ev["donnees"]["jusqu_au"]),
                         ("A", PID, 23, 85.295, "2026-12-08"))
        self.assertTrue(ev["notifier"])
        self.assertEqual([x["type"] for x in res["a_envoyer"]], ["ENTREE_A_CONFIRMER"])
        self.assertNotIn("ENTREE_EXECUTEE", [x["type"] for x in e["evenements"]])

    def test_le_papier_garde_son_execution_simulee(self):
        res = po.evaluer(T.PARAMS, T.etat_a_fin(T.PROP_A), T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",)))
        self.assertEqual(res["mode_poche"], "papier")
        self.assertEqual(T.types(res), ["ENTREE_EXECUTEE"])
        self.assertEqual(list(res["etat"]["positions"]), [PID])

    def test_ordres_et_confirmations_attendues_sur_la_fenetre_de_la_proposition(self):
        r1 = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])
        self.assertEqual([a["id"] for a in r1["ordres"]["achats"]], [PID])                    # l'ordre vit encore après la clôture de j1
        att = r1["ordres"]["a_confirmer"]["achats"]
        self.assertEqual(att, [{"id": PID, "cle": "A", "jambe": "systematique", "unites": 23, "limite": 85.295, "du": "2026-12-07",
                                "au": "2026-12-08", "stop_a_poser": 83.22}])
        self.assertEqual(r1["ordres"]["a_confirmer"]["ventes"], [])
        r2 = evaluer(r1["etat"], SERIES_CYCLE, J[1])                                         # dernier jour : plus d'ordre pour la suite…
        self.assertEqual((T.types(r2), r2["ordres"]["achats"]), (["ENTREE_A_CONFIRMER"], []))
        self.assertEqual([a["id"] for a in r2["ordres"]["a_confirmer"]["achats"]], [PID])     # …mais un achat de ce jour reste confirmable
        r3 = evaluer(r2["etat"], SERIES_CYCLE, J[2])
        self.assertEqual(T.types(r3), ["ENTREE_NON_CONFIRMEE"])
        self.assertEqual(r3["etat"]["propositions"], {})
        self.assertEqual((r3["ordres"]["achats"], r3["ordres"]["a_confirmer"]), ([], {"achats": [], "ventes": []}))
        self.assertTrue(r3["evenements"][0]["notifier"])

    def test_avant_la_fenetre_aucun_rappel(self):
        etat = T.reseller(ETAT_PROP, derniere_seance="2026-11-30")
        etat = copy.deepcopy(etat)
        etat["propositions"][PID]["date_entree_prevue"] = J[2].isoformat()
        etat["propositions"][PID]["expire_le"] = J[3].isoformat()
        etat = po.sceller(etat)
        res = evaluer(etat, SERIES_CYCLE, J[0])
        self.assertNotIn("ENTREE_A_CONFIRMER", T.types(res))
        self.assertEqual(list(res["etat"]["propositions"]), [PID])

    def test_cycle_complet_en_euros_et_en_r_reels(self):
        etat = position_ouverte()
        pos = etat["positions"][PID]
        self.assertEqual((pos["unites"], pos["entree"], pos["stop"], pos["stop_natif"], pos["a_confirmer"]), (23, OUVERTURE_J1, 83.22, 83.22, []))
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 23 * OUVERTURE_J1 - 1.0, places=6)
        r1 = evaluer(etat, SERIES_CYCLE, J[0])                                                 # j1 : rien à signaler, la position suit le plan
        self.assertEqual(T.types(r1), [])
        etat = r1["etat"]
        self.assertEqual((etat["positions"][PID]["unites"], etat["positions"][PID]["sessions"]), (23, 1))
        r2 = evaluer(etat, SERIES_CYCLE, J[1])                                                 # j2 : objectif touché, vente SIGNALÉE (pas exécutée)
        self.assertEqual(T.types(r2), ["TP1_ATTEINT", "SORTIE_A_CONFIRMER", "STOP_A_RELEVER"])
        ev = next(e for e in r2["evenements"] if e["type"] == "SORTIE_A_CONFIRMER")
        self.assertEqual(ev["donnees"], {"id": PID, "raison": "TP1", "unites": 11, "prix": round(TP1, 6)})
        self.assertEqual(ev["detail"], "TP1 : 11 titre(s) à vendre (prix attendu 88,70 €)")
        etat = r2["etat"]
        pos = etat["positions"][PID]
        self.assertEqual((pos["unites"], po.unites_detenues(pos), pos["tp1_pris"]), (12, 23, True))
        self.assertEqual(pos["a_confirmer"], [{"seance": "2026-12-08", "raison": "TP1", "unites": 11, "prix": round(TP1, 6)}])
        self.assertAlmostEqual(pos["stop"], STOP_J2, places=6)
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 23 * OUVERTURE_J1 - 1.0, places=6)         # le moteur n'a rien vendu
        self.assertEqual(r2["ordres"]["a_confirmer"]["ventes"], [{"id": PID, "cle": "A", "raison": "TP1", "unites": 11,
                                                                   "prix_attendu": round(TP1, 6), "depuis": "2026-12-08"}])
        etat, eff = decider(etat, "CONFIRMER_VENTE", J[1], id=PID, unites=11, prix=round(TP1, 6), frais=1.0)
        self.assertEqual(etat["positions"][PID]["a_confirmer"], [])
        etat, _ = decider(etat, "CONFIRMER_STOP", J[1], id=PID, niveau=86.0)
        r3 = evaluer(etat, SERIES_CYCLE, J[2])                                                 # j3 : rien, plus aucune alerte
        self.assertEqual(T.types(r3), [])
        etat = r3["etat"]
        r4 = evaluer(etat, SERIES_CYCLE, J[3])                                                 # j4 : stop relevé touché, sortie signalée
        self.assertEqual(T.types(r4), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER"])
        etat = r4["etat"]
        pos = etat["positions"][PID]
        self.assertEqual((pos["unites"], po.unites_detenues(pos)), (0, 12))
        self.assertAlmostEqual(pos["a_confirmer"][0]["prix"], STOP_J2, places=6)
        etat, eff = decider(etat, "CONFIRMER_VENTE", J[3], id=PID, unites=12, prix=85.99, frais=1.0)
        self.assertEqual(etat["positions"], {})
        pnl = 11 * round(TP1, 6) + 12 * 85.99 - 23 * OUVERTURE_J1 - 3.0
        trade = etat["journal"][-1]
        self.assertAlmostEqual(trade["pnl_eur"], pnl, places=2)
        self.assertAlmostEqual(trade["R_net"], pnl / (R_UNIT * 23), places=4)
        self.assertEqual((trade["raison"], trade["unites"], trade["entree"], trade["tp1_pris"], trade["sessions"], trade["date_sortie"]),
                         ("STOP", 23, OUVERTURE_J1, True, 4, "2026-12-10"))
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 + pnl, places=4)                 # tout est vendu : le cash est le capital plus le gain réel
        c = etat["compteurs"]
        self.assertEqual((c["n"], c["gagnants"], c["perdants"]), (1, 1, 0))
        self.assertAlmostEqual(c["somme_r"], trade["R_net"], places=6)
        self.assertEqual([(x["type"], x["unites"], x["date"]) for x in etat["reel"]["confirmations"]],
                         [("ACHAT", 23, "2026-12-07"), ("VENTE", 11, "2026-12-08"), ("STOP", None, "2026-12-08"), ("VENTE", 12, "2026-12-10")])
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})

    def test_stop_natif_absent_rappel_puis_violation_une_seule_fois(self):
        etat = position_ouverte(stop_natif=None)
        self.assertIsNone(etat["positions"][PID]["stop_natif"])
        r1 = evaluer(etat, SERIES_CYCLE, J[0])                                                 # jour de l'entrée : rappel seulement
        self.assertEqual(T.types(r1), ["STOP_NATIF_ABSENT"])
        ev = r1["evenements"][0]
        self.assertEqual((ev["donnees"]["violation"], ev["donnees"]["stop"], ev["detail"]), (False, 83.22, "stop natif à poser à 83,22 €"))
        self.assertEqual(r1["etat"]["violations"], [])
        r2 = evaluer(r1["etat"], SERIES_CYCLE, J[1])                                           # séance suivante : violation
        self.assertEqual(T.types(r2), ["TP1_ATTEINT", "SORTIE_A_CONFIRMER", "STOP_NATIF_ABSENT"])
        self.assertTrue(r2["evenements"][-1]["donnees"]["violation"])
        self.assertIn("(violation enregistrée)", r2["evenements"][-1]["detail"])
        self.assertEqual(r2["etat"]["violations"], [{"date": "2026-12-08", "code": "STOP_NATIF_ABSENT",
                                                      "detail": "A : aucun stop natif confirmé à la fin de la séance du 2026-12-08"}])
        self.assertEqual(r2["etat"]["positions"][PID]["stop_natif_alerte"], "2026-12-08")
        r3 = evaluer(r2["etat"], SERIES_CYCLE, J[2])                                           # puis rappel, jamais une seconde violation
        self.assertEqual(T.types(r3), ["CONFIRMATION_ATTENDUE", "STOP_NATIF_ABSENT"])
        self.assertFalse(r3["evenements"][-1]["donnees"]["violation"])
        self.assertEqual(len(r3["etat"]["violations"]), 1)
        etat, _ = decider(r3["etat"], "CONFIRMER_VENTE", J[2], id=PID, unites=11, prix=round(TP1, 6), frais=1.0)
        etat, _ = decider(etat, "CONFIRMER_STOP", J[2], id=PID, niveau=86.0)
        r4 = evaluer(etat, SERIES_CYCLE, J[3])
        self.assertEqual(T.types(r4), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER"])                   # stop posé : plus de rappel
        self.assertEqual(len(r4["etat"]["violations"]), 1)

    def test_stop_natif_absent_est_notifie(self):
        res = evaluer(position_ouverte(stop_natif=None), SERIES_CYCLE, J[0])
        self.assertEqual([e["type"] for e in res["a_envoyer"]], ["STOP_NATIF_ABSENT"])

    def test_sortie_signalee_a_la_premiere_seance_sans_stop_natif_est_une_violation(self):
        res = evaluer(evaluer(position_ouverte(stop_natif=None), SERIES_STOP, J[0])["etat"], SERIES_STOP, J[1])
        self.assertEqual(T.types(res), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER", "STOP_NATIF_ABSENT"])
        ev = res["evenements"][-1]
        self.assertTrue(ev["donnees"]["violation"])
        self.assertEqual(ev["detail"], "sortie signalée sans stop natif confirmé (violation enregistrée)")
        self.assertEqual([v["code"] for v in res["etat"]["violations"]], ["STOP_NATIF_ABSENT"])
        self.assertTrue(ev["notifier"])

    def test_meme_sortie_avec_un_stop_natif_n_est_pas_une_violation(self):
        res = evaluer(evaluer(position_ouverte(), SERIES_STOP, J[0])["etat"], SERIES_STOP, J[1])
        self.assertEqual(T.types(res), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER"])
        self.assertEqual(res["etat"]["violations"], [])

    def test_stop_touche_le_jour_de_l_entree_n_est_pas_une_violation(self):
        series = T.scenario([(0.10, 0.60, -1.30, -0.90)])                                       # j1 : le stop initial est touché en séance
        res = evaluer(position_ouverte(stop_natif=None), series, J[0])
        self.assertEqual(T.types(res), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER"])
        self.assertEqual(res["etat"]["violations"], [])
        self.assertEqual(res["etat"]["positions"][PID]["a_confirmer"][0]["unites"], 23)
        suite = T.scenario([(0.10, 0.60, -1.30, -0.90), (-1.0, -0.9, -1.2, -1.1)])
        res = evaluer(res["etat"], suite, J[1])                                                 # la sortie est signalée depuis la séance d'entrée :
        self.assertEqual(T.types(res), ["CONFIRMATION_ATTENDUE"])                               # la position n'était en place au début d'aucune séance
        self.assertEqual((res["etat"]["violations"], res["etat"]["positions"][PID]["stop_natif_alerte"]), ([], None))

    def test_stop_natif_sous_le_stop_requis_est_une_alerte_pas_une_violation(self):
        etat = position_ouverte()
        r2 = evaluer(evaluer(etat, SERIES_CYCLE, J[0])["etat"], SERIES_CYCLE, J[1])
        ev = [e for e in r2["evenements"] if e["type"] == "STOP_A_RELEVER"]
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["donnees"]["natif"], ev[0]["donnees"]["requis"]), (83.22, r2["etat"]["positions"][PID]["stop"]))
        self.assertTrue(ev[0]["notifier"])
        self.assertEqual(r2["etat"]["violations"], [])
        self.assertEqual(r2["indicateurs"]["reel"]["stops_natifs"], {"absents": 0, "en_retard": 1})
        etat, _ = decider(r2["etat"], "CONFIRMER_VENTE", J[1], id=PID, unites=11, prix=round(TP1, 6), frais=0.0)
        r3 = evaluer(etat, SERIES_CYCLE, J[2])                                                 # l'alerte revient à chaque séance tant que le stop n'est pas relevé
        self.assertEqual(T.types(r3), ["STOP_A_RELEVER"])
        self.assertEqual(r3["etat"]["violations"], [])
        etat, _ = decider(r3["etat"], "CONFIRMER_STOP", J[2], id=PID, niveau=STOP_J2)
        r4 = evaluer(etat, SERIES_CYCLE, J[3])
        self.assertNotIn("STOP_A_RELEVER", T.types(r4))
        self.assertEqual(r4["indicateurs"]["reel"]["stops_natifs"], {"absents": 0, "en_retard": 0})

    def test_tolerance_de_prix_du_stop_natif(self):
        base = evaluer(evaluer(position_ouverte(), SERIES_CYCLE, J[0])["etat"], SERIES_CYCLE, J[1])["etat"]
        base, _ = decider(base, "CONFIRMER_VENTE", J[1], id=PID, unites=11, prix=round(TP1, 6), frais=0.0)
        self.assertEqual(po.TOLERANCE_PRIX_PCT, 0.001)
        for ecart, alerte in ((0.0, False), (0.0009, False), (0.0011, True), (0.05, True)):
            natif = round(STOP_J2 * (1 - ecart), 6)
            etat = T.reseller(base, **{f"positions__{PID}__stop_natif": natif})
            res = evaluer(etat, SERIES_CYCLE, J[2])
            self.assertEqual(res["etat"]["positions"][PID]["stop"], STOP_J2)
            self.assertEqual("STOP_A_RELEVER" in T.types(res), alerte, ecart)
        frontiere = STOP_J2 * (1 - po.TOLERANCE_PRIX_PCT)                                          # pile à la limite : pas d'alerte ; au-dessous, oui
        for natif, alerte in ((frontiere, False), (math.nextafter(frontiere, 0.0), True), (math.nextafter(frontiere, 1e9), False)):
            etat = T.reseller(base, **{f"positions__{PID}__stop_natif": natif})
            self.assertEqual("STOP_A_RELEVER" in T.types(evaluer(etat, SERIES_CYCLE, J[2])), alerte, natif)

    def test_aucune_alerte_de_stop_a_relever_quand_plus_rien_n_est_en_place(self):
        etat = T.reseller(position_ouverte(), **{f"positions__{PID}__stop_natif": 80.0})        # stop natif très au-dessous du stop requis (83,22)
        r1 = evaluer(etat, SERIES_STOP, J[0])
        self.assertEqual(T.types(r1), ["STOP_A_RELEVER"])                                       # des titres sont en place : l'alerte est due
        r2 = evaluer(r1["etat"], SERIES_STOP, J[1])                                             # stop touché : tous les titres sont à vendre
        self.assertEqual(T.types(r2), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER"])
        self.assertEqual((r2["etat"]["positions"][PID]["unites"], r2["etat"]["violations"]), (0, []))
        self.assertEqual(r2["indicateurs"]["reel"]["stops_natifs"], {"absents": 0, "en_retard": 0})

    def test_sorties_signalees_restent_a_confirmer_a_chaque_seance(self):
        etat = position_ouverte()
        etat, res = derouler_reel(etat, SERIES_CYCLE, J[:3])
        self.assertEqual([T.types(r) for r in res], [[], ["TP1_ATTEINT", "SORTIE_A_CONFIRMER", "STOP_A_RELEVER"], ["CONFIRMATION_ATTENDUE", "STOP_A_RELEVER"]])
        ev = res[2]["evenements"][0]
        self.assertEqual((ev["donnees"]["raison"], ev["donnees"]["unites"], ev["donnees"]["depuis"]), ("TP1", 11, "2026-12-08"))
        self.assertIn("toujours sans confirmation", ev["detail"])
        self.assertTrue(ev["notifier"])
        pos = etat["positions"][PID]
        self.assertEqual(po.unites_detenues(pos), 23)                                         # tant que l'utilisateur ne confirme pas, il détient tout
        self.assertAlmostEqual(po.equity(etat), etat["capital"]["cash"] + 23 * pos["dernier_cours"], places=6)

    def test_position_entierement_signalee_n_est_plus_evaluee(self):
        series = T.scenario(T.LIGNES_CYCLE + [(2.0, 2.2, 1.9, 2.1)] * 2)
        etat, res = derouler_reel(position_ouverte(stop_natif=None), series, J[:4])
        pos = etat["positions"][PID]
        self.assertEqual((pos["unites"], pos["sessions"], len(pos["a_confirmer"])), (0, 4, 2))
        self.assertEqual(len(etat["violations"]), 1)
        r5 = evaluer(etat, series, J[4])
        self.assertEqual(T.types(r5), ["CONFIRMATION_ATTENDUE", "CONFIRMATION_ATTENDUE"])     # ni barre évaluée, ni stop natif à contrôler
        pos = r5["etat"]["positions"][PID]
        self.assertEqual((pos["sessions"], pos["unites"], pos["a_confirmer"]), (4, 0, etat["positions"][PID]["a_confirmer"]))
        self.assertEqual(pos["dernier_cours"], barre_a(series, J[4])[4])                      # la valorisation, elle, avance
        self.assertAlmostEqual(po.equity(r5["etat"]), r5["etat"]["capital"]["cash"] + 23 * barre_a(series, J[4])[4], places=6)
        self.assertEqual(len(r5["etat"]["violations"]), 1)
        r6 = evaluer(r5["etat"], series, J[5])
        self.assertEqual(r6["etat"]["positions"][PID]["sessions"], 4)

    def test_rattrapage_equivaut_aux_runs_quotidiens(self):
        for natif in (83.22, None):
            for lignes, n in ((T.LIGNES_CYCLE, 4), (T.LIGNES_STOP, 2), (T.LIGNES_CYCLE, 3), (T.LIGNES_CYCLE, 1)):
                series, etat = T.scenario(lignes), position_ouverte(stop_natif=natif)
                quotidien, _ = derouler_reel(etat, series, J[:n])
                res = evaluer(etat, series, J[n - 1])
                self.assertEqual(res["mode"]["mode"], "RATTRAPAGE" if n > 1 else "OFFICIEL")
                self.assertEqual(res["seances_traitees"], [d.isoformat() for d in J[:n]])
                self.assertEqual(T.sans_bruit(res["etat"]), T.sans_bruit(quotidien), (natif, n, lignes))

    def test_un_achat_confirme_a_une_date_posterieure_ne_recoit_pas_les_barres_precedentes(self):
        etat = position_ouverte(date=J[1], prix=85.2)                                           # exécuté le deuxième jour de la fenêtre
        res = evaluer(etat, SERIES_CYCLE, J[1])
        self.assertEqual(res["seances_traitees"], [J[0].isoformat(), J[1].isoformat()])
        self.assertEqual(res["etat"]["positions"][PID]["sessions"], 1)
        self.assertEqual(res["etat"]["positions"][PID]["date_entree"], J[1].isoformat())
        self.assertNotIn("ENTREE_A_CONFIRMER", T.types(res))                                   # plus de proposition : elle est devenue une position

    def test_deterministe_et_arguments_inchanges(self):
        etat = position_ouverte(stop_natif=None)
        avant = copy.deepcopy(etat)
        a, b = evaluer(etat, SERIES_CYCLE, J[1]), evaluer(etat, SERIES_CYCLE, J[1])
        self.assertEqual(a, b)
        self.assertEqual(etat, avant)

    def test_une_seance_deja_traitee_ne_change_rien(self):
        r1 = evaluer(position_ouverte(), SERIES_CYCLE, J[0])
        r2 = evaluer(r1["etat"], SERIES_CYCLE, J[0])
        self.assertEqual(r2["mode"]["mode"], "CONTROLE")
        self.assertEqual(r2["etat"], r1["etat"])
        self.assertFalse(r2["etat_modifie"])

    def test_une_donnee_douteuse_bloque_aussi_le_reel(self):
        res = po.evaluer(PARAMS_REEL, position_ouverte(), T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",), une_source=("A",)))
        self.assertEqual(res["mode"]["mode"], "BLOQUE_DONNEES")
        self.assertEqual(res["etat"]["derniere_seance"], T.FIN.isoformat())
        self.assertEqual(T.types(res), ["DONNEE_BLOQUANTE"])
        self.assertEqual(res["etat"]["positions"][PID]["sessions"], 0)

    def test_les_positions_detenues_sont_celles_a_recouper(self):
        """Une position réelle dont les titres sont tous signalés reste à recouper (elle est valorisée) : la clôture se contrôle."""
        etat, _ = derouler_reel(position_ouverte(), SERIES_STOP, J[:2])
        self.assertEqual(etat["positions"][PID]["unites"], 0)
        res = po.evaluer(PARAMS_REEL, etat, T.collecte_a(J[2], T.scenario(T.LIGNES_STOP + [(-1.3, -1.2, -1.5, -1.4)]), tenus=()))
        self.assertEqual(res["mode"]["mode"], "BLOQUE_DONNEES")
        self.assertIn("A", res["mode"]["raison"])

    def test_frein_risque_divise(self):
        etat = T.reseller(ETAT_PROP, capital__cash=9000.0)                                     # −10 % depuis le plus haut (10 000)
        res = evaluer(etat, SERIES_CYCLE, J[0])
        self.assertEqual(T.types(res), ["ENTREE_A_CONFIRMER", "DISJONCTEUR_RISQUE_DIVISE", "ENTREE_ANNULEE"])
        self.assertEqual(res["evenements"][-1]["detail"], "ANNULEE_FREIN_RISQUE_DIVISE")
        self.assertEqual(res["etat"]["propositions"], {})
        self.assertAlmostEqual(res["etat"]["reel"]["palier"]["dd_max"], 0.1, places=6)

    def test_frein_gel(self):
        etat = T.reseller(ETAT_PROP, capital__cash=8000.0)                                     # −20 %
        res = evaluer(etat, SERIES_CYCLE, J[0])
        self.assertIn("DISJONCTEUR_GEL", T.types(res))
        self.assertEqual(res["etat"]["propositions"], {})
        self.assertEqual(res["etat"]["disjoncteur"]["niveau"], "GEL")
        self.assertAlmostEqual(res["etat"]["reel"]["palier"]["dd_max"], 0.2, places=6)

    def test_le_drawdown_maximal_du_palier_ne_redescend_pas(self):
        etat = evaluer(T.reseller(ETAT_PROP, capital__cash=9000.0), SERIES_CYCLE, J[0])["etat"]
        etat = T.reseller(etat, capital__cash=9900.0)                                          # la poche remonte
        res = evaluer(etat, SERIES_CYCLE, J[1])
        self.assertAlmostEqual(res["etat"]["reel"]["palier"]["dd_max"], 0.1, places=6)
        self.assertLess(po.drawdown_poche(res["etat"]), 0.1)

    def test_le_drawdown_du_palier_ne_compte_que_depuis_le_palier(self):
        """`stats.dd_max` est le pire creux de toute la vie de la poche ; celui du palier ne repart de zéro qu'au changement de palier."""
        etat = T.reseller(ETAT_PROP, stats__dd_max=0.2, stats__dd_max_date="2026-10-01", capital__cash=9800.0)
        res = evaluer(etat, SERIES_CYCLE, J[0])
        self.assertAlmostEqual(res["etat"]["reel"]["palier"]["dd_max"], 0.02, places=6)
        self.assertEqual((res["etat"]["stats"]["dd_max"], res["etat"]["stats"]["dd_max_date"]), (0.2, "2026-10-01"))

    def test_une_proposition_freinee_des_le_debut_de_la_seance_n_est_pas_rappelee(self):
        for modifs, raison in (({"arret__actif": True, "arret__motifs": ["essai"], "arret__depuis": "2026-12-01"}, "ARRET_POCHE"),
                               ({"disjoncteur__niveau": "GEL", "disjoncteur__depuis": "2026-12-01"}, "GEL_POCHE")):
            res = evaluer(T.reseller(ETAT_PROP, **modifs), SERIES_CYCLE, J[0])
            self.assertEqual(T.types(res), ["ENTREE_ANNULEE"], raison)                          # ni rappel d'achat, ni ordre à passer
            self.assertEqual(res["evenements"][0]["detail"], "ANNULEE_FREIN_" + raison)
            self.assertEqual((res["etat"]["propositions"], res["ordres"]["achats"]), ({}, []))

    def test_l_historique_de_la_poche_commence_au_depart_puis_suit_les_fins_de_semaine(self):
        series = T.scenario(T.LIGNES_CYCLE + [(2.0, 2.2, 1.9, 2.1)] * 2)

        def indice(d):
            return next(b for b in series["IDX"]["barres"] if b[0] == d.isoformat())[4]
        etat, res = derouler_reel(ETAT_PROP, series, J[:5])                                      # proposition jamais confirmée : la poche reste en cash
        self.assertEqual(etat["historique"], [{"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": indice(T.FIN)},
                                               {"d": "2026-12-11", "eq": 10000.0, "verse": 0.0, "idx": indice(J[4])}])
        self.assertEqual(len(res[3]["etat"]["historique"]), 1)                                   # jeudi : seul le point de départ
        perf = res[4]["indicateurs"]["performance"]
        self.assertEqual((perf["disponible"], perf["depuis"], perf["jusqu_au"], perf["points"]), (True, "2026-12-04", "2026-12-11", 2))

    def test_deux_violations_dans_le_mois_arretent_la_poche(self):
        etat, _ = decider(position_ouverte(stop_natif=None), "VIOLATION", J[0], code="AUTRE", detail="essai")
        r1 = evaluer(etat, SERIES_CYCLE, J[0])
        self.assertFalse(r1["etat"]["arret"]["actif"])
        r2 = evaluer(r1["etat"], SERIES_CYCLE, J[1])                                           # 2e violation du mois : stop natif absent
        self.assertIn("ARRET_POCHE", T.types(r2))
        self.assertTrue(r2["etat"]["arret"]["actif"])
        self.assertEqual(len(r2["etat"]["violations"]), 2)

    def test_sortie_decidee_par_les_regles_du_temps(self):
        p = params_reel(sortie__time_stop_seances=5)
        etat = position_ouverte_avec(p)
        series = T.scenario([(0.10, 0.30, -0.30, 0.10)] * 7)
        etat, res = derouler_reel(etat, series, J[:7], p)
        types = [T.types(r) for r in res]
        self.assertEqual(types[:4], [[], [], [], []])
        self.assertEqual(types[4], ["SORTIE_PLANIFIEE"])                                       # j5 : sans progrès, sortie décidée
        self.assertTrue(res[4]["evenements"][0]["notifier"])
        self.assertEqual(types[5], ["SORTIE_A_CONFIRMER"])                                     # j6 : vente à passer à l'ouverture
        ev = res[5]["evenements"][0]
        self.assertEqual((ev["donnees"]["raison"], ev["donnees"]["unites"], ev["donnees"]["prix"]), ("SORTIE_TEMPS", 23, barre_a(series, J[5])[1]))
        self.assertEqual(types[6], ["CONFIRMATION_ATTENDUE"])
        pos = etat["positions"][PID]
        self.assertEqual((pos["unites"], pos["ordre_sortie"], po.unites_detenues(pos)), (0, None, 23))
        self.assertEqual(res[5]["ordres"]["a_confirmer"]["ventes"][0]["raison"], "SORTIE_TEMPS")


def position_ouverte_avec(p, **kw):
    """Comme position_ouverte, avec d'autres paramètres réels (même bloc reel : l'état et les paramètres restent cohérents)."""
    etat = reel_a_fin(T.PROP_A, p=p)
    dec = {"id": PID, "unites": PROP["unites"], "prix": OUVERTURE_J1, "frais": 1.0, "stop_natif": PROP["stop"], **kw}
    return decider(etat, "CONFIRMER_ACHAT", J[0], p=p, **dec)[0]


# ═════════════════════════════ Confirmations d'exécution ═════════════════════════════

def apres_j1(**kw):
    """Achat du plan confirmé puis séance j1 évaluée : rien n'est signalé."""
    return evaluer(position_ouverte(**kw), SERIES_CYCLE, J[0])["etat"]


def apres_tp1(**kw):
    """Jusqu'à j2 : l'objectif est touché, la vente de 11 titres est signalée et reste à confirmer."""
    return derouler_reel(position_ouverte(**kw), SERIES_CYCLE, J[:2])[0]


def codes_violations(etat):
    return [v["code"] for v in etat["violations"]]


class TestConfirmerAchat(unittest.TestCase):
    def test_achat_conforme_au_plan(self):
        etat, eff = achat()
        pos = etat["positions"][PID]
        attendu = {"id": PID, "cle": "A", "jambe": "systematique", "theme": PROP["theme"], "date_entree": "2026-12-07",
                   "entree": OUVERTURE_J1, "unites": 23, "unites_init": 23, "stop_initial": 83.22, "stop": 83.22,
                   "tp1_unites": 11, "tp1_pris": False, "sessions": 0, "dernier_cours": OUVERTURE_J1, "ordre_sortie": None,
                   "couts_entree": 1.0, "produit_brut": 0.0, "couts_sortie": 0.0, "derniere_raison": None,
                   "stop_natif": 83.22, "stop_natif_alerte": None, "a_confirmer": []}
        for k, v in attendu.items():
            self.assertEqual(pos[k], v, k)
        self.assertAlmostEqual(pos["R_unitaire"], R_UNIT, places=6)
        self.assertAlmostEqual(pos["tp1_prix"], TP1, places=6)
        self.assertNotIn(PID, etat["propositions"])
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 23 * OUVERTURE_J1 - 1.0, places=6)
        self.assertEqual(etat["violations"], [])
        self.assertEqual(etat["run_seq"], ETAT_PROP["run_seq"] + 1)
        self.assertEqual(etat["reel"]["confirmations"], [{"date": "2026-12-07", "type": "ACHAT", "id": PID, "cle": "A", "unites": 23,
                                                           "prix": OUVERTURE_J1, "frais": 1.0}])
        ex = etat["reel"]["execution"]
        self.assertEqual((ex["entrees"]["n"], ex["sorties"]["n"]), (1, 0))
        self.assertAlmostEqual(ex["entrees"]["somme_ecart_r"], (OUVERTURE_J1 - 84.88) / (84.88 - 83.22), places=5)
        self.assertEqual(ex["ecarts"][0]["type"], "ENTREE")
        self.assertEqual(ex["ecarts"][0]["id"], PID)
        self.assertEqual(ex["ecarts"][0]["date"], "2026-12-07")
        self.assertAlmostEqual(ex["ecarts"][0]["ecart_r"], 0.1, places=4)
        self.assertEqual(eff[0], "achat de 23 titre(s) A à 85,05 € confirmé (frais 1,00 €) : position ouverte, stop requis 83,22 €, "
                                  "objectif TP1 88,70 € (11 titre(s))")
        self.assertEqual(eff[1], "stop natif confirmé à 83,22 €")
        self.assertEqual(len(eff), 2)
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})

    def test_le_plan_se_calcule_sur_le_prix_reel(self):
        etat, _ = achat(prix=84.5, unites=20)
        pos = etat["positions"][PID]
        self.assertEqual((pos["entree"], pos["unites"], pos["unites_init"], pos["stop"]), (84.5, 20, 20, 83.22))
        self.assertAlmostEqual(pos["R_unitaire"], 84.5 - 83.22, places=6)
        self.assertAlmostEqual(pos["tp1_prix"], 84.5 + 2 * (84.5 - 83.22), places=6)
        self.assertEqual(pos["tp1_unites"], 10)
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 20 * 84.5 - 1.0, places=6)
        ex = etat["reel"]["execution"]["entrees"]
        self.assertAlmostEqual(ex["somme_ecart_r"], (84.5 - 84.88) / (84.88 - 83.22), places=5)        # meilleur que prévu : négatif
        self.assertLess(ex["somme_ecart_r"], 0)
        self.assertEqual(etat["violations"], [])                                                       # moins de titres que le plan : aucune violation

    def test_stop_natif_facultatif_a_l_achat(self):
        for natif in (None, ""):
            etat, eff = achat(stop_natif=natif)
            self.assertIsNone(etat["positions"][PID]["stop_natif"])
            self.assertIn("stop natif non confirmé : le poser chez le courtier au stop requis, puis le confirmer (CONFIRMER_STOP) ; "
                          "sans confirmation, une violation est enregistrée dès la séance suivante", eff)
            self.assertEqual(etat["violations"], [])                                                  # pas de violation le jour même
        etat, eff = decider(ETAT_PROP, "CONFIRMER_ACHAT", J[0], id=PID, unites=23, prix=OUVERTURE_J1, frais=0)
        self.assertIsNone(etat["positions"][PID]["stop_natif"])

    def test_tolerance_et_violation_sur_la_limite_d_achat(self):
        limite = PROP["limite_achat"]
        self.assertEqual(po.TOLERANCE_PRIX_PCT, 0.001)
        for prix, viole in ((limite, False), (85.38, False), (85.381, True), (86.0, True)):
            etat, eff = achat(prix=prix)
            self.assertEqual(codes_violations(etat), ["EXEC_AU_DESSUS_LIMITE"] if viole else [], prix)
            if viole:
                self.assertIn(f"violation EXEC_AU_DESSUS_LIMITE enregistrée : A : exécuté à {prix:.4f} pour une limite de 85.2950", eff)
                self.assertEqual(etat["violations"][0]["date"], "2026-12-07")
        etat, _ = achat(prix=85.381)
        self.assertEqual(etat["violations"][0]["detail"], "A : exécuté à 85.3810 pour une limite de 85.2950")
        frontiere = limite * (1 + po.TOLERANCE_PRIX_PCT)                                             # pile à la tolérance : toléré ; au-dessus, une violation
        for prix, viole in ((frontiere, False), (math.nextafter(frontiere, 1e9), True), (math.nextafter(frontiere, 0.0), False)):
            self.assertEqual(codes_violations(achat(prix=prix)[0]), ["EXEC_AU_DESSUS_LIMITE"] if viole else [], prix)

    def test_violation_sur_la_taille(self):
        etat, eff = achat(unites=24)
        self.assertEqual(codes_violations(etat), ["EXEC_TAILLE_HORS_PLAN"])
        self.assertEqual(etat["violations"][0]["detail"], "A : 24 titre(s) pour 23 au plan")
        self.assertEqual(etat["positions"][PID]["unites"], 24)                                       # le moteur suit ce que l'utilisateur détient
        for unites in (23, 22, 1):
            self.assertEqual(achat(unites=unites)[0]["violations"], [], unites)

    def test_violation_sur_le_stop_natif_pose_sous_le_plan(self):
        for natif, viole in ((83.22, False), (83.15, False), (83.13, True), (80.0, True), (84.0, False)):
            etat, _ = achat(stop_natif=natif)
            self.assertEqual(codes_violations(etat), ["STOP_NATIF_SOUS_LE_PLAN"] if viole else [], natif)
        etat, _ = achat(stop_natif=80.0)
        self.assertEqual(etat["violations"][0]["detail"], "A : stop natif 80.0000 sous le stop du plan 83.2200")
        self.assertEqual(etat["positions"][PID]["stop_natif"], 80.0)                                 # le moteur enregistre ce qui existe réellement
        frontiere = PROP["stop"] * (1 - po.TOLERANCE_PRIX_PCT)                                       # pile à la tolérance : toléré ; au-dessous, une violation
        for natif, viole in ((frontiere, False), (math.nextafter(frontiere, 0.0), True), (math.nextafter(frontiere, 1e9), False)):
            self.assertEqual(codes_violations(achat(stop_natif=natif)[0]), ["STOP_NATIF_SOUS_LE_PLAN"] if viole else [], natif)

    def test_plusieurs_ecarts_arretent_la_poche(self):
        etat, eff = achat(prix=86.0, unites=25, stop_natif=80.0)
        self.assertEqual(codes_violations(etat), ["EXEC_AU_DESSUS_LIMITE", "EXEC_TAILLE_HORS_PLAN", "STOP_NATIF_SOUS_LE_PLAN"])
        self.assertTrue(etat["arret"]["actif"])
        self.assertTrue(any(x.startswith("ARRÊT de la poche : ") for x in eff))
        etat, eff = achat(prix=86.0)                                                                  # une seule violation : pas d'arrêt
        self.assertFalse(etat["arret"]["actif"])
        self.assertFalse(any("ARRÊT" in x for x in eff))

    def test_execution_au_niveau_du_stop_ou_dessous(self):
        """Ouverture en gap sous le stop : la position est ouverte sur le prix réel, le plan sur la référence de la proposition."""
        series = T.scenario([(-1.2, -0.5, -1.3, -0.9)])                                               # j1 ouvre à 82,888, sous le stop (83,22)
        etat, eff = achat(prix=82.9, stop_natif=None)
        pos = etat["positions"][PID]
        self.assertEqual((pos["entree"], pos["stop"]), (82.9, 83.22))
        self.assertAlmostEqual(pos["R_unitaire"], 84.88 - 83.22, places=6)                            # R positif : calculé sur la référence
        self.assertAlmostEqual(pos["tp1_prix"], 84.88 + 2 * (84.88 - 83.22), places=6)
        self.assertIn("exécution au niveau du stop ou dessous : la position est déjà sous son stop, la sortie sera signalée à la prochaine "
                      "évaluation", eff)
        res = evaluer(etat, series, J[0])
        self.assertEqual(T.types(res), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER", ])
        sig = res["etat"]["positions"][PID]["a_confirmer"][0]
        self.assertEqual((sig["raison"], sig["unites"], sig["prix"]), ("STOP_GAP", 23, 82.888))
        etat2, eff = decider(res["etat"], "CONFIRMER_VENTE", J[0], id=PID, unites=23, prix=82.888, frais=1.0)
        trade = etat2["journal"][-1]
        self.assertAlmostEqual(trade["pnl_eur"], 23 * (82.888 - 82.9) - 2.0, places=2)
        self.assertAlmostEqual(trade["R_net"], trade["pnl_eur"] / (1.66 * 23), places=3)

    def test_au_dessus_du_stop_pas_de_message_de_gap(self):
        eff = achat(prix=83.23, stop_natif=None)[1]
        self.assertFalse(any("niveau du stop ou dessous" in x for x in eff))
        etat, eff = achat(prix=83.22, stop_natif=None)                                                # exactement au stop : déjà sous son stop, plan sur la référence
        self.assertTrue(any("niveau du stop ou dessous" in x for x in eff))
        self.assertAlmostEqual(etat["positions"][PID]["R_unitaire"], 84.88 - 83.22, places=6)
        self.assertAlmostEqual(achat(prix=83.23, stop_natif=None)[0]["positions"][PID]["R_unitaire"], 83.23 - 83.22, places=6)        # au-dessus : sur le prix

    def test_achat_apres_evaluation_de_la_seance(self):
        etat = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])["etat"]
        etat, eff = achat(etat)
        self.assertTrue(any("séance du 2026-12-07 déjà évaluée : sa barre n'a pas été appliquée à cette position" in x for x in eff), eff)
        self.assertEqual(etat["positions"][PID]["sessions"], 0)
        self.assertFalse(any("déjà évaluée" in x for x in achat()[1]))
        etat2 = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])["etat"]
        self.assertFalse(any("déjà évaluée" in x for x in achat(etat2, date=J[1])[1]))             # exécution postérieure à la dernière séance évaluée

    def test_dernier_jour_de_la_fenetre_accepte_le_lendemain_refuse(self):
        etat, _ = achat(date=J[1], prix=85.2)
        self.assertEqual(etat["positions"][PID]["date_entree"], J[1].isoformat())
        refuse(self, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": J[2].isoformat(), "id": PID, "unites": 23, "prix": 85.2, "frais": 0},
               "hors de la fenêtre de la proposition (du 2026-12-07 au 2026-12-08) : retirer l'ordre chez le courtier")
        refuse(self, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": T.FIN.isoformat(), "id": PID, "unites": 23, "prix": 85.2, "frais": 0},
               "hors de la fenêtre de la proposition")

    def test_proposition_purgee_ou_inconnue(self):
        purgee = derouler_reel(ETAT_PROP, SERIES_CYCLE, J[:3])[0]
        self.assertEqual(purgee["propositions"], {})
        refuse(self, purgee, {"type": "CONFIRMER_ACHAT", "date": J[1].isoformat(), "id": PID, "unites": 23, "prix": 85.2, "frais": 0},
               f"proposition {PID} : non trouvée parmi les propositions en attente")
        refuse(self, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": "PO-inconnue", "unites": 23, "prix": 85.2, "frais": 0},
               "proposition PO-inconnue : non trouvée")
        refuse(self, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "unites": 23, "prix": 85.2, "frais": 0},
               "proposition ? : non trouvée")

    def test_donnees_de_l_execution_invalides(self):
        base = {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": PID, "unites": 23, "prix": 85.0, "frais": 1.0}
        for unites in (0, -3, 2.5, "abc", None, True):
            refuse(self, ETAT_PROP, {**base, "unites": unites}, "unites : nombre entier de titres, 1 au moins")
        for prix in (0, -1, "x", None, True):
            refuse(self, ETAT_PROP, {**base, "prix": prix}, "prix : prix d'exécution par titre (euros) attendu")
        for frais in (-0.01, "x", None):
            refuse(self, ETAT_PROP, {**base, "frais": frais}, "frais : frais réels en euros attendus (0 si aucun)")
        for natif in (0, -2, "x"):
            refuse(self, ETAT_PROP, {**base, "stop_natif": natif}, "stop_natif : niveau du stop posé chez le courtier (euros) attendu")
        for natif in (85.0, 90.0):
            refuse(self, ETAT_PROP, {**base, "stop_natif": natif}, "stop_natif : inférieur au prix d'exécution attendu")
        refuse(self, ETAT_PROP, {**base, "date": "demain"}, "date : AAAA-MM-JJ attendu")
        self.assertEqual(achat(frais=0)[0]["positions"][PID]["couts_entree"], 0.0)                    # zéro frais : accepté

    def test_cash_insuffisant_et_aucun_levier(self):
        base = {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": PID, "unites": 23, "frais": 1.0}
        refuse(self, ETAT_PROP, {**base, "prix": 500.0}, "cash insuffisant : 11501.00 EUR payés pour 10000.00 EUR disponibles "
                                                          "(aucun levier ; un apport se déclare d'abord avec VERSEMENT)")
        etat, _ = achat(prix=434.0)                                                                   # 23 × 434 + 1 = 9 983 € : tient dans le cash
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 9983.0, places=6)
        refuse(self, ETAT_PROP, {**base, "prix": 434.8}, "cash insuffisant")                          # 23 × 434,8 + 1 = 10 001,4 €
        etat, _ = achat(prix=400.0, frais=800.0)                                                      # 23 × 400 + 800 = 10 000 € : le cash exact suffit
        self.assertEqual(etat["capital"]["cash"], 0.0)

    def test_les_frais_comptent_dans_le_cash_exigible(self):
        refuse(self, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": PID, "unites": 23, "prix": 434.7, "frais": 5.0},
               "cash insuffisant")
        etat, _ = achat(prix=434.7, frais=0.0)
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 23 * 434.7, places=6)

    def test_la_proposition_confirmee_ne_peut_l_etre_deux_fois(self):
        etat, _ = achat()
        refuse(self, etat, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": PID, "unites": 23, "prix": 85.0, "frais": 0},
               "non trouvée parmi les propositions en attente")

    def test_decider_laisse_l_etat_d_origine_intact(self):
        avant = copy.deepcopy(ETAT_PROP)
        r = po.decider(PARAMS_REEL, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": PID, "unites": 23,
                                                  "prix": OUVERTURE_J1, "frais": 1.0})
        self.assertEqual(ETAT_PROP, avant)
        self.assertEqual(r["sauvegardes"], [ETAT_PROP])
        self.assertTrue(r["etat_modifie"])
        self.assertEqual(po.verifier_etat(r["etat"]), {"ok": True, "erreurs": []})
        with self.assertRaises(ValueError):
            po.decider(PARAMS_REEL, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": "x", "unites": 1, "prix": 1.0, "frais": 0})
        self.assertEqual(ETAT_PROP, avant)

    def test_achat_apres_un_frein_la_proposition_a_disparu(self):
        gele = evaluer(T.reseller(ETAT_PROP, capital__cash=8000.0), SERIES_CYCLE, J[0])["etat"]
        refuse(self, gele, {"type": "CONFIRMER_ACHAT", "date": J[0].isoformat(), "id": PID, "unites": 23, "prix": 85.0, "frais": 0},
               "non trouvée parmi les propositions en attente")


class TestConfirmerVente(unittest.TestCase):
    def vente(self, etat, unites, prix, frais=1.0, date=J[1], **kw):
        return decider(etat, "CONFIRMER_VENTE", date, id=PID, unites=unites, prix=prix, frais=frais, **kw)

    def test_vente_au_prix_attendu_solde_la_sortie_signalee(self):
        avant = apres_tp1()
        etat, eff = self.vente(avant, 11, round(TP1, 6))
        pos = etat["positions"][PID]
        self.assertEqual((pos["a_confirmer"], pos["unites"], po.unites_detenues(pos)), ([], 12, 12))
        self.assertAlmostEqual(etat["capital"]["cash"], avant["capital"]["cash"] + 11 * round(TP1, 6) - 1.0, places=6)
        self.assertAlmostEqual(pos["produit_brut"], 11 * round(TP1, 6), places=6)
        self.assertEqual((pos["couts_sortie"], pos["derniere_raison"]), (1.0, "TP1"))
        self.assertEqual(eff, ["vente de 11 titre(s) A à 88,70 € confirmée (frais 1,00 €)", "11 titre(s) soldent les sorties signalées"])
        self.assertEqual(etat["reel"]["confirmations"][-1], {"date": "2026-12-08", "type": "VENTE", "id": PID, "cle": "A", "unites": 11,
                                                              "prix": round(TP1, 6), "frais": 1.0})
        ex = etat["reel"]["execution"]
        self.assertEqual((ex["sorties"]["n"], ex["sorties"]["somme_ecart_r"], ex["entrees"]["n"]), (1, 0.0, 1))
        self.assertEqual(etat["journal"], [])                                                          # la position reste ouverte
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})

    def test_ecart_de_prix_en_r_positif_quand_defavorable(self):
        attendu = round(TP1, 6)
        for prix in (88.0, 89.0, attendu):
            etat, _ = self.vente(apres_tp1(), 11, prix)
            ex = etat["reel"]["execution"]
            self.assertAlmostEqual(ex["sorties"]["somme_ecart_r"], (attendu - prix) / R_UNIT, places=5, msg=prix)
            self.assertEqual(ex["ecarts"][-1]["type"], "SORTIE")
            self.assertEqual(ex["ecarts"][-1]["id"], PID)
        etat, _ = self.vente(apres_tp1(), 11, 88.0)
        self.assertGreater(etat["reel"]["execution"]["sorties"]["somme_ecart_r"], 0)                   # vendu plus bas : défavorable
        etat, _ = self.vente(apres_tp1(), 11, 89.0)
        self.assertLess(etat["reel"]["execution"]["sorties"]["somme_ecart_r"], 0)

    def test_confirmation_partielle(self):
        etat, eff = self.vente(apres_tp1(), 5, 88.0)
        pos = etat["positions"][PID]
        self.assertEqual(pos["a_confirmer"], [{"seance": "2026-12-08", "raison": "TP1", "unites": 6, "prix": round(TP1, 6)}])
        self.assertEqual((pos["unites"], po.unites_detenues(pos)), (12, 18))
        self.assertAlmostEqual(etat["reel"]["execution"]["sorties"]["somme_ecart_r"], (round(TP1, 6) - 88.0) / R_UNIT, places=5)
        etat, _ = self.vente(etat, 6, 88.0)
        self.assertEqual(etat["positions"][PID]["a_confirmer"], [])
        self.assertEqual(etat["reel"]["execution"]["sorties"]["n"], 2)
        self.assertAlmostEqual(etat["reel"]["execution"]["sorties"]["somme_ecart_r"], 2 * (round(TP1, 6) - 88.0) / R_UNIT, places=5)    # les écarts s'additionnent

    def test_les_ventes_soldent_les_sorties_signalees_dans_l_ordre(self):
        etat = derouler_reel(position_ouverte(), SERIES_CYCLE, J[:4])[0]                              # TP1 (11) puis STOP (12) signalés, rien confirmé
        sigs = etat["positions"][PID]["a_confirmer"]
        self.assertEqual([(s["raison"], s["unites"]) for s in sigs], [("TP1", 11), ("STOP", 12)])
        etat, _ = self.vente(etat, 15, 86.0, date=J[3])
        reste = etat["positions"][PID]["a_confirmer"]
        self.assertEqual([(s["raison"], s["unites"]) for s in reste], [("STOP", 8)])                    # 11 de TP1 puis 4 de STOP
        self.assertEqual(etat["positions"][PID]["derniere_raison"], "STOP")
        attendu = (11 * round(TP1, 6) + 4 * sigs[1]["prix"]) / 15
        self.assertAlmostEqual(etat["reel"]["execution"]["sorties"]["somme_ecart_r"], (attendu - 86.0) / R_UNIT, places=5)
        etat, _ = self.vente(etat, 7, 86.0, date=J[3])
        self.assertEqual((po.unites_detenues(etat["positions"][PID]), etat["journal"]), (1, []))        # un titre reste détenu : pas de clôture
        etat, _ = self.vente(etat, 1, 86.0, date=J[3])
        self.assertEqual(etat["positions"], {})
        self.assertEqual(etat["compteurs"]["n"], 1)

    def test_vente_de_plus_que_detenu(self):
        etat = apres_tp1()
        refuse(self, etat, {"type": "CONFIRMER_VENTE", "date": J[1].isoformat(), "id": PID, "unites": 24, "prix": 88.0, "frais": 0},
               "24 titre(s) vendus pour 23 détenu(s)")

    def test_vente_hors_signal_solde_toute_la_position(self):
        etat = apres_j1()
        etat, eff = self.vente(etat, 23, 86.0, date=J[0], raison="DECISION_UTILISATEUR", motif="je prends le gain avant les résultats")
        self.assertEqual(etat["positions"], {})
        trade = etat["journal"][-1]
        pnl = 23 * (86.0 - OUVERTURE_J1) - 2.0
        self.assertAlmostEqual(trade["pnl_eur"], pnl, places=2)
        self.assertAlmostEqual(trade["R_net"], pnl / (R_UNIT * 23), places=4)
        self.assertEqual(trade["raison"], "DECISION_UTILISATEUR")
        self.assertEqual(etat["reel"]["sorties_hors_signal"], 1)
        self.assertEqual(etat["reel"]["execution"]["sorties"]["n"], 0)                                 # aucun prix attendu : pas d'écart de prix mesuré
        self.assertEqual(etat["revues"][-1]["type"], "SORTIE_HORS_SIGNAL")
        self.assertEqual(etat["revues"][-1]["motif"], f"{PID} (DECISION_UTILISATEUR) : je prends le gain avant les résultats")
        self.assertIn("23 titre(s) vendus hors signal (DECISION_UTILISATEUR) : décision comptée (sorties hors signal : 1)", eff)
        self.assertTrue(eff[-1].startswith("position A clôturée : "), eff)
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 + pnl, places=4)

    def test_vente_hors_signal_raison_et_motif_obligatoires(self):
        etat = apres_j1()
        base = {"type": "CONFIRMER_VENTE", "date": J[0].isoformat(), "id": PID, "unites": 23, "prix": 86.0, "frais": 1.0}
        refuse(self, etat, base, "motif requis : une sortie hors signal est une décision justifiée")
        refuse(self, etat, {**base, "motif": "   "}, "motif requis")
        refuse(self, etat, {**base, "motif": "x", "raison": "ENVIE"}, "raison : THESE_INVALIDEE, DECISION_UTILISATEUR, REVUE")
        for raison in po.RAISONS_SORTIE:
            e, _ = self.vente(etat, 23, 86.0, date=J[0], raison=raison, motif="décision écrite")
            self.assertEqual(e["journal"][-1]["raison"], raison)
        e, _ = self.vente(etat, 23, 86.0, date=J[0], motif="décision écrite")                         # raison omise : décision de l'utilisateur
        self.assertEqual(e["journal"][-1]["raison"], "DECISION_UTILISATEUR")

    def test_une_vente_partielle_hors_signal_n_est_pas_geree(self):
        etat = apres_j1()
        refuse(self, etat, {"type": "CONFIRMER_VENTE", "date": J[0].isoformat(), "id": PID, "unites": 10, "prix": 86.0, "frais": 0, "motif": "x"},
               "10 titre(s) vendus hors des sorties signalées : une sortie hors signal solde toute la position (23 titre(s) détenus) ; "
               "une vente partielle hors plan n'est pas gérée")
        etat = apres_tp1()                                                                             # 11 signalés : 20 vendus = 11 + 9 hors signal
        refuse(self, etat, {"type": "CONFIRMER_VENTE", "date": J[1].isoformat(), "id": PID, "unites": 20, "prix": 88.0, "frais": 0, "motif": "x"},
               "9 titre(s) vendus hors des sorties signalées")

    def test_vente_de_tout_apres_une_sortie_signalee(self):
        etat = apres_tp1()
        etat, eff = self.vente(etat, 23, 88.0, motif="je solde tout")
        self.assertEqual(etat["positions"], {})
        self.assertEqual(etat["reel"]["sorties_hors_signal"], 1)                                       # les 12 titres du plan sont partis hors signal
        self.assertEqual(etat["reel"]["execution"]["sorties"]["n"], 1)                                 # l'écart ne porte que sur les 11 signalés
        self.assertAlmostEqual(etat["reel"]["execution"]["sorties"]["somme_ecart_r"], (round(TP1, 6) - 88.0) / R_UNIT, places=5)
        self.assertIn("11 titre(s) soldent les sorties signalées", eff)
        self.assertIn("12 titre(s) vendus hors signal (DECISION_UTILISATEUR) : décision comptée (sorties hors signal : 1)", eff)
        self.assertEqual(etat["journal"][-1]["raison"], "DECISION_UTILISATEUR")                      # la raison du trade est celle de la décision, pas celle du signal

    def test_une_sortie_planifiee_par_l_utilisateur_n_est_pas_hors_signal(self):
        etat, _ = decider(apres_j1(), "SORTIE_PLANIFIEE", J[0], id=PID, raison="THESE_INVALIDEE", motif="résultats contredisant la thèse")
        self.assertEqual(etat["positions"][PID]["ordre_sortie"], {"raison": "THESE_INVALIDEE", "depuis": "2026-12-07"})
        etat, eff = self.vente(etat, 23, 85.5, date=J[0])                                              # ni raison ni motif : déjà écrits
        self.assertEqual(etat["positions"], {})
        self.assertEqual(etat["journal"][-1]["raison"], "THESE_INVALIDEE")
        self.assertEqual(etat["reel"]["sorties_hors_signal"], 0)
        self.assertIn("23 titre(s) vendus : la sortie planifiée (THESE_INVALIDEE) est exécutée", eff)
        self.assertEqual([r["type"] for r in etat["revues"]], ["SORTIE_PLANIFIEE"])

    def test_une_sortie_planifiee_non_confirmee_devient_une_sortie_a_confirmer(self):
        etat, _ = decider(apres_j1(), "SORTIE_PLANIFIEE", J[0], id=PID, raison="REVUE", motif="revue trimestrielle")
        res = evaluer(etat, SERIES_CYCLE, J[1])
        self.assertEqual(T.types(res), ["SORTIE_A_CONFIRMER"])
        sig = res["etat"]["positions"][PID]["a_confirmer"]
        self.assertEqual([(s["raison"], s["unites"], s["prix"]) for s in sig], [("REVUE", 23, barre_a(SERIES_CYCLE, J[1])[1])])
        self.assertIsNone(res["etat"]["positions"][PID]["ordre_sortie"])
        etat, _ = self.vente(res["etat"], 23, 85.5)
        self.assertEqual(etat["journal"][-1]["raison"], "REVUE")
        self.assertEqual(etat["reel"]["sorties_hors_signal"], 0)

    def test_planifier_une_sortie_quand_tout_est_deja_a_vendre_est_refuse(self):
        etat = derouler_reel(position_ouverte(), T.scenario(T.LIGNES_STOP), J[:2])[0]
        self.assertEqual(etat["positions"][PID]["unites"], 0)
        refuse(self, etat, {"type": "SORTIE_PLANIFIEE", "date": J[1].isoformat(), "id": PID, "raison": "REVUE", "motif": "x"},
               "tous les titres du plan sont déjà à vendre (sorties à confirmer)")

    def test_la_cloture_met_a_jour_les_freins(self):
        etat = apres_j1()
        etat, eff = self.vente(etat, 23, 50.0, date=J[0], motif="sortie forcée, essai de perte")
        self.assertEqual(etat["disjoncteur"]["niveau"], "RISQUE_DIVISE")                              # −8 % : risque divisé
        self.assertLess(etat["journal"][-1]["R_net"], -10)

    def test_la_cloture_compte_le_trade(self):
        etat, _ = self.vente(apres_j1(), 23, 88.0, date=J[0], motif="gain pris")
        c = etat["compteurs"]
        self.assertEqual((c["n"], c["gagnants"], c["perdants"]), (1, 1, 0))
        self.assertEqual(c["par_jambe"]["systematique"]["n"], 1)
        self.assertEqual(c["par_jambe"]["discretionnaire"]["n"], 0)
        etat, _ = self.vente(apres_j1(), 23, 80.0, date=J[0], motif="coupé")
        self.assertEqual((etat["compteurs"]["n"], etat["compteurs"]["gagnants"], etat["compteurs"]["perdants"]), (1, 0, 1))

    def test_la_cloture_qui_atteint_le_critere_d_arret_arrete_la_poche(self):
        p = copy.deepcopy(PARAMS_REEL)
        p["disjoncteurs"]["arret_min_trades"] = 1                                                      # l'espérance se juge dès le premier trade clos
        etat, eff = self.vente(apres_j1(), 23, 80.0, date=J[0], p=p, raison="THESE_INVALIDEE", motif="la thèse est invalidée")
        self.assertTrue(etat["arret"]["actif"])
        self.assertTrue(eff[-1].startswith("ARRÊT de la poche : espérance nette -"), eff)
        self.assertTrue(eff[-1].endswith(" R < 0 après 1 trades"), eff)
        self.assertEqual(etat["arret"]["motifs"], [eff[-1].split(" : ", 1)[1]])
        etat, eff = self.vente(apres_j1(), 23, 90.0, date=J[0], p=p, raison="DECISION_UTILISATEUR", motif="gain pris")      # un gain n'arrête rien
        self.assertFalse(etat["arret"]["actif"])
        self.assertFalse(any("ARRÊT" in x for x in eff), eff)

    def test_position_inconnue_ou_donnees_invalides(self):
        etat = apres_tp1()
        base = {"type": "CONFIRMER_VENTE", "date": J[1].isoformat(), "id": PID, "unites": 11, "prix": 88.0, "frais": 1.0}
        refuse(self, etat, {**base, "id": "PO-inconnue"}, "position PO-inconnue : non trouvée parmi les positions ouvertes")
        refuse(self, etat, {k: v for k, v in base.items() if k != "id"}, "position ? : non trouvée")
        refuse(self, etat, {**base, "unites": 0}, "unites : nombre entier de titres, 1 au moins")
        refuse(self, etat, {**base, "unites": 2.5}, "unites : nombre entier de titres, 1 au moins")
        refuse(self, etat, {**base, "prix": 0}, "prix : prix d'exécution par titre (euros) attendu")
        refuse(self, etat, {**base, "frais": -1}, "frais : frais réels en euros attendus (0 si aucun)")
        refuse(self, etat, {**base, "frais": None}, "frais : frais réels en euros attendus (0 si aucun)")

    def test_vente_d_une_position_deja_soldee(self):
        etat, _ = self.vente(apres_j1(), 23, 88.0, date=J[0], motif="gain pris")
        refuse(self, etat, {"type": "CONFIRMER_VENTE", "date": J[0].isoformat(), "id": PID, "unites": 1, "prix": 88.0, "frais": 0, "motif": "x"},
               "non trouvée parmi les positions ouvertes")


class TestConfirmerStop(unittest.TestCase):
    def stop(self, etat, niveau, date=J[1]):
        return decider(etat, "CONFIRMER_STOP", date, id=PID, niveau=niveau)

    def test_une_confirmation_sans_violation_ne_constate_pas_l_arret(self):
        deux = [{"date": "2026-12-01", "code": "AUTRE", "detail": "a"}, {"date": "2026-12-02", "code": "AUTRE", "detail": "b"}]
        etat = T.reseller(apres_j1(), violations=deux)                                            # deux violations du mois : l'arrêt est constaté à l'évaluation
        self.assertFalse(etat["arret"]["actif"])
        etat, effets = self.stop(etat, 83.5)
        self.assertFalse(etat["arret"]["actif"])
        self.assertFalse(any("ARRÊT" in e for e in effets), effets)
        self.assertIn("ARRET_POCHE", T.types(evaluer(etat, SERIES_CYCLE, J[1])))

    def test_premier_stop_natif_au_niveau_du_plan(self):
        etat = apres_j1(stop_natif=None)
        etat, eff = self.stop(etat, 83.22, date=J[0])
        pos = etat["positions"][PID]
        self.assertEqual(pos["stop_natif"], 83.22)
        self.assertEqual(eff, ["stop natif de A confirmé à 83,22 € (stop requis 83,22 €)"])
        self.assertEqual(etat["violations"], [])
        self.assertEqual(etat["reel"]["confirmations"][-1], {"date": "2026-12-07", "type": "STOP", "id": PID, "cle": "A", "unites": None,
                                                              "prix": 83.22, "frais": None})
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})

    def test_un_stop_natif_au_dessus_du_stop_requis_est_accepte(self):
        etat, eff = self.stop(apres_j1(stop_natif=None), 84.5, date=J[0])
        self.assertEqual(etat["positions"][PID]["stop_natif"], 84.5)
        self.assertEqual(etat["violations"], [])
        self.assertEqual(len(eff), 1)

    def test_premier_stop_natif_sous_le_plan_est_une_violation(self):
        etat, eff = self.stop(apres_j1(stop_natif=None), 82.0, date=J[0])
        self.assertEqual(codes_violations(etat), ["STOP_NATIF_SOUS_LE_PLAN"])
        self.assertEqual(etat["violations"][0]["detail"], "A : stop natif 82.0000 sous le stop du plan 83.2200")
        self.assertIn("encore sous le stop requis : le relever", eff)
        self.assertIn("violation STOP_NATIF_SOUS_LE_PLAN enregistrée : A : stop natif 82.0000 sous le stop du plan 83.2200", eff)
        self.assertEqual(etat["positions"][PID]["stop_natif"], 82.0)

    def test_tolerance_du_premier_stop_natif(self):
        for niveau, viole in ((83.22, False), (83.14, False), (83.13, True)):
            etat, _ = self.stop(apres_j1(stop_natif=None), niveau, date=J[0])
            self.assertEqual(codes_violations(etat), ["STOP_NATIF_SOUS_LE_PLAN"] if viole else [], niveau)
        frontiere = 83.22 * (1 - po.TOLERANCE_PRIX_PCT)                                               # pile à la tolérance : toléré ; au-dessous, une violation
        for niveau, viole in ((frontiere, False), (math.nextafter(frontiere, 0.0), True), (math.nextafter(frontiere, 1e9), False)):
            etat, _ = self.stop(apres_j1(stop_natif=None), niveau, date=J[0])
            self.assertEqual(codes_violations(etat), ["STOP_NATIF_SOUS_LE_PLAN"] if viole else [], niveau)

    def test_un_stop_deja_pose_encore_sous_le_stop_releve_n_est_qu_une_alerte(self):
        etat = apres_tp1()                                                                             # natif 83,22, stop requis 86,00
        etat, eff = self.stop(etat, 85.0)
        self.assertEqual(etat["violations"], [])
        self.assertIn("encore sous le stop requis : le relever", eff)
        self.assertEqual(etat["positions"][PID]["stop_natif"], 85.0)
        etat, eff = self.stop(etat, 86.0)
        self.assertEqual(eff, ["stop natif de A confirmé à 86,00 € (stop requis 86,00 €)"])
        self.assertEqual(etat["positions"][PID]["stop_natif"], 86.0)

    def test_un_stop_natif_ne_s_abaisse_jamais(self):
        etat = apres_tp1()
        etat, _ = self.stop(etat, 85.0)
        refuse(self, etat, {"type": "CONFIRMER_STOP", "date": J[1].isoformat(), "id": PID, "niveau": 84.0},
               "niveau : un stop natif ne s'abaisse jamais (actuel 85.0) ; un stop abaissé chez le courtier se déclare avec VIOLATION")
        etat, _ = self.stop(etat, 85.0)                                                                # le même niveau : accepté
        self.assertEqual(etat["positions"][PID]["stop_natif"], 85.0)

    def test_un_stop_au_dessus_du_cours_est_refuse(self):
        etat = apres_j1()
        cours = etat["positions"][PID]["dernier_cours"]
        refuse(self, etat, {"type": "CONFIRMER_STOP", "date": J[0].isoformat(), "id": PID, "niveau": cours},
               f"niveau : inférieur au dernier cours connu ({cours})")
        refuse(self, etat, {"type": "CONFIRMER_STOP", "date": J[0].isoformat(), "id": PID, "niveau": cours + 1}, "inférieur au dernier cours connu")
        etat, _ = self.stop(etat, cours - 0.01, date=J[0])
        self.assertEqual(etat["positions"][PID]["stop_natif"], round(cours - 0.01, 6))

    def test_donnees_invalides(self):
        etat = apres_j1()
        for niveau in (0, -1, "x", None):
            refuse(self, etat, {"type": "CONFIRMER_STOP", "date": J[0].isoformat(), "id": PID, "niveau": niveau},
                   "niveau : niveau du stop posé chez le courtier (euros) attendu")
        refuse(self, etat, {"type": "CONFIRMER_STOP", "date": J[0].isoformat(), "id": "PO-x", "niveau": 83.0}, "position PO-x : non trouvée")

    def test_deux_ecarts_arretent_la_poche(self):
        etat, _ = decider(apres_j1(stop_natif=None), "VIOLATION", J[0], code="AUTRE")
        etat, eff = self.stop(etat, 82.0, date=J[0])
        self.assertTrue(etat["arret"]["actif"])
        self.assertTrue(any(x.startswith("ARRÊT de la poche") for x in eff))


class TestSortieNonExecutee(unittest.TestCase):
    def declarer(self, etat, **kw):
        return decider(etat, "SORTIE_NON_EXECUTEE", J[1], id=PID, **kw)

    def test_les_titres_reviennent_a_la_position_et_c_est_une_violation(self):
        avant = apres_tp1()
        etat, eff = self.declarer(avant, motif="ordre limite non exécuté, objectif manqué à la clôture")
        pos = etat["positions"][PID]
        self.assertEqual((pos["unites"], pos["a_confirmer"], po.unites_detenues(pos)), (23, [], 23))
        self.assertTrue(pos["tp1_pris"])                                                               # l'objectif est consommé : le moteur ne le re-signalera pas
        self.assertEqual(codes_violations(etat), ["SORTIE_NON_APPLIQUEE"])
        self.assertEqual(etat["violations"][0]["detail"], "A : TP1 signalée(s) et non exécutée(s) : ordre limite non exécuté, objectif manqué à la clôture")
        self.assertEqual(etat["reel"]["confirmations"][-1], {"date": "2026-12-08", "type": "NON_EXECUTEE", "id": PID, "cle": "A", "unites": 11,
                                                              "prix": None, "frais": None})
        self.assertEqual(eff[0], "sortie de A (TP1) déclarée non exécutée : 11 titre(s) reviennent à la position, qui reste évaluée")
        self.assertIn("violation SORTIE_NON_APPLIQUEE enregistrée : A : TP1 signalée(s) et non exécutée(s) : ordre limite non exécuté, "
                      "objectif manqué à la clôture", eff)
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})

    def test_la_position_reste_evaluee_ensuite(self):
        etat, _ = self.declarer(apres_tp1(), motif="non exécutée")
        etat, _ = decider(etat, "CONFIRMER_STOP", J[1], id=PID, niveau=86.0)
        res = derouler_reel(etat, SERIES_CYCLE, J[2:4])[1]
        self.assertEqual(T.types(res[1]), ["STOP_TOUCHE", "SORTIE_A_CONFIRMER"])
        self.assertEqual(res[1]["etat"]["positions"][PID]["a_confirmer"][0]["unites"], 23)             # le stop porte sur tous les titres rendus

    def test_plusieurs_signaux_rendus_d_un_coup(self):
        etat = derouler_reel(position_ouverte(), SERIES_CYCLE, J[:4])[0]
        etat, eff = self.declarer(etat, motif="ordres non exécutés")
        self.assertEqual(etat["positions"][PID]["unites"], 23)
        self.assertIn("sortie de A (STOP, TP1) déclarée non exécutée : 23 titre(s) reviennent à la position, qui reste évaluée", eff)

    def test_refus(self):
        refuse(self, apres_tp1(), {"type": "SORTIE_NON_EXECUTEE", "date": J[1].isoformat(), "id": PID}, "motif requis : une sortie signalée et non "
               "exécutée est une décision justifiée")
        refuse(self, apres_tp1(), {"type": "SORTIE_NON_EXECUTEE", "date": J[1].isoformat(), "id": PID, "motif": " "}, "motif requis")
        refuse(self, apres_j1(), {"type": "SORTIE_NON_EXECUTEE", "date": J[0].isoformat(), "id": PID, "motif": "x"},
               f"position {PID} : aucune sortie signalée à écarter")
        refuse(self, apres_tp1(), {"type": "SORTIE_NON_EXECUTEE", "date": J[1].isoformat(), "id": "PO-x", "motif": "x"}, "position PO-x : non trouvée")


class TestPistesDAudit(unittest.TestCase):
    """Les écarts d'exécution et les confirmations gardent les plus récents : l'état ne grossit pas sans fin, les effectifs restent exacts."""

    def test_ecarts_d_execution_bornes_aux_plus_recents(self):
        etat = etat_reel()
        for i in range(po.ECARTS_MAX + 5):
            po._noter_ecart(etat, "ENTREE" if i % 2 == 0 else "SORTIE", f"PO-{i}", J[0], 0.1)
        ex = etat["reel"]["execution"]
        self.assertEqual(len(ex["ecarts"]), po.ECARTS_MAX)
        self.assertEqual((ex["ecarts"][0]["id"], ex["ecarts"][-1]["id"]), ("PO-5", f"PO-{po.ECARTS_MAX + 4}"))
        self.assertEqual((ex["entrees"]["n"], ex["sorties"]["n"]), (23, 22))                      # les effectifs et les sommes ne sont pas bornés
        self.assertAlmostEqual(ex["entrees"]["somme_ecart_r"], 2.3, places=6)
        self.assertAlmostEqual(ex["sorties"]["somme_ecart_r"], 2.2, places=6)
        self.assertEqual(po.verifier_etat(po.sceller(etat)), {"ok": True, "erreurs": []})

    def test_confirmations_bornees_aux_plus_recentes(self):
        etat = etat_reel()
        for i in range(po.CONFIRMATIONS_MAX + 7):
            po._noter_confirmation(etat, J[0], "ACHAT", f"PO-{i}", "A", 1, 100.0, 0.0)
        c = etat["reel"]["confirmations"]
        self.assertEqual(len(c), po.CONFIRMATIONS_MAX)
        self.assertEqual((c[0]["id"], c[-1]["id"]), ("PO-7", f"PO-{po.CONFIRMATIONS_MAX + 6}"))
        self.assertEqual(po.verifier_etat(po.sceller(etat)), {"ok": True, "erreurs": []})


class TestTypesDeDecision(unittest.TestCase):
    def test_les_confirmations_sont_reservees_au_mode_reel(self):
        etat = po.etat_vide(T.PARAMS)
        for type_ in po.TYPES_DECISION_REEL:
            copie = copy.deepcopy(etat)
            with self.assertRaises(ValueError) as cm:
                po.appliquer_decision(copie, T.PARAMS, {"type": type_, "date": "2026-12-04"})
            self.assertEqual(str(cm.exception), f"type {type_} : réservé au mode réel (la poche est en mode papier : les exécutions sont simulées)")
            self.assertEqual(copie, etat)

    def test_type_inconnu_liste_les_types_admis(self):
        with self.assertRaises(ValueError) as cm:
            po.appliquer_decision(etat_reel(), PARAMS_REEL, {"type": "VENDRE", "date": "2026-12-04"})
        for t in po.TYPES_DECISION + po.TYPES_DECISION_REEL:
            self.assertIn(t, str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            po.appliquer_decision(po.etat_vide(T.PARAMS), T.PARAMS, {"type": "VENDRE", "date": "2026-12-04"})
        for t in po.TYPES_DECISION:
            self.assertIn(t, str(cm.exception))
        self.assertNotIn("CONFIRMER_ACHAT", str(cm.exception))

    def test_les_types_du_reel(self):
        self.assertEqual(po.TYPES_DECISION_REEL, ("CONFIRMER_ACHAT", "CONFIRMER_VENTE", "CONFIRMER_STOP", "SORTIE_NON_EXECUTEE", "PASSER_PALIER"))
        self.assertTrue(set(po.TYPES_DECISION).isdisjoint(po.TYPES_DECISION_REEL))

    def test_les_decisions_du_papier_restent_valables_en_reel(self):
        etat, eff = decider(ETAT_PROP, "ABANDON_PROPOSITION", J[0], id=PID, motif="plus de conviction")
        self.assertEqual(etat["propositions"], {})
        self.assertIn(f"proposition {PID} (A) abandonnée : retirer l'ordre d'achat s'il a été placé", eff)
        etat, eff = decider(etat, "VIOLATION", J[0], code="SORTIE_PARTIELLE", detail="vente non prévue au plan")
        self.assertEqual(codes_violations(etat), ["SORTIE_PARTIELLE"])

    def test_la_date_d_une_confirmation_est_validee(self):
        for date in ("demain", "2026-13-01", None, 20261207, "20261207", "2026-W50-1", "2026-12-7", ""):
            refuse(self, ETAT_PROP, {"type": "CONFIRMER_ACHAT", "date": date, "id": PID, "unites": 23, "prix": 85.0, "frais": 0},
                   "date : AAAA-MM-JJ attendu")


class TestPlafondDeLaPoche(unittest.TestCase):
    def versement(self, etat, montant, p=None):
        return decider(etat, "VERSEMENT", T.FIN, p=p, montant=montant)

    def test_versement_dans_le_plafond(self):
        etat, eff = self.versement(etat_reel(), 5000)
        self.assertEqual((etat["capital"]["verse_total"], etat["capital"]["cash"]), (5000.0, 15000.0))
        self.assertEqual(eff, ["versement de 5000.00 EUR (plus haut ajusté du même montant)"])
        etat, _ = self.versement(etat_reel(), 10000)                                                   # exactement au plafond : accepté
        self.assertEqual(etat["capital"]["cash"], 20000.0)

    def test_versement_au_dessus_du_plafond_refuse(self):
        refuse(self, etat_reel(), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 10000.01},
               "versement refusé : la poche (10000.00 EUR, apports nets compris) passerait au-dessus du plafond déclaré (20000.00 EUR) ; "
               "relever le plafond est une décision à écrire dans les paramètres")
        refuse(self, etat_reel(), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1e6}, "versement refusé")

    def test_l_exposition_est_le_plus_grand_de_la_valeur_et_des_apports_nets(self):
        perte = T.reseller(etat_reel(), capital__cash=8000.0)                                          # valeur 8 000 € pour 10 000 € d'apports
        self.versement(perte, 10000)
        refuse(self, perte, {"type": "VERSEMENT", "date": "2026-12-04", "montant": 10001},
               "passerait au-dessus du plafond")                                                       # une perte ne libère pas de marge
        gain = T.reseller(etat_reel(), capital__cash=12000.0)                                          # valeur 12 000 € pour 10 000 € d'apports
        self.versement(gain, 8000)
        refuse(self, gain, {"type": "VERSEMENT", "date": "2026-12-04", "montant": 8001}, "(12000.00 EUR, apports nets compris)")

    def test_le_papier_n_a_pas_de_plafond(self):
        etat, _ = decider(po.etat_vide(T.PARAMS), "VERSEMENT", T.FIN, p=T.PARAMS, montant=1e6)
        self.assertEqual(etat["capital"]["verse_total"], 1e6)

    def test_le_retrait_n_est_pas_plafonne(self):
        etat, eff = decider(etat_reel(), "RETRAIT", T.FIN, montant=4000)
        self.assertEqual((etat["capital"]["cash"], etat["capital"]["verse_total"]), (6000.0, -4000.0))
        self.assertEqual(eff, ["retrait de 4000.00 EUR (plus haut ajusté du même montant)"])

    def test_un_retrait_n_est_jamais_bloque_par_un_plafond_atteint(self):
        plein = copy.deepcopy(PARAMS_REEL)
        plein["reel"]["plafond_poche_eur"] = 10000.0                                                  # le plafond est déjà atteint par la poche
        refuse(self, etat_reel(), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1}, "passerait au-dessus du plafond", p=plein)
        etat, _ = decider(etat_reel(), "RETRAIT", T.FIN, p=plein, montant=1)
        self.assertEqual(etat["capital"]["cash"], 9999.0)

    def test_les_apports_nets_comptent_meme_apres_une_perte(self):
        """5 000 € versés (15 000 € d'apports nets), puis 3 000 € perdus : la valeur est de 12 000 €, l'exposition reste de 15 000 €."""
        etat = T.reseller(etat_reel(), capital__cash=12000.0, capital__verse_total=5000.0)
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})
        refuse(self, etat, {"type": "VERSEMENT", "date": "2026-12-04", "montant": 5001}, "(15000.00 EUR, apports nets compris)")
        etat, _ = self.versement(etat, 5000)                                                          # 20 000 € d'apports : pile le plafond
        self.assertEqual(etat["capital"]["verse_total"], 10000.0)

    def test_versement_sans_plafond_dans_les_parametres_est_refuse(self):
        sans = copy.deepcopy(PARAMS_REEL)
        sans["reel"] = None
        refuse(self, etat_reel(), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 10}, "reel.plafond_poche_eur absent des paramètres", p=sans)

    def test_les_apports_deja_verses_comptent(self):
        etat, _ = self.versement(etat_reel(), 6000)
        refuse(self, etat, {"type": "VERSEMENT", "date": "2026-12-04", "montant": 4001}, "passerait au-dessus du plafond")
        etat, _ = self.versement(etat, 4000)
        self.assertEqual(etat["capital"]["verse_total"], 10000.0)

    def test_montant_invalide(self):
        for montant in (0, -5, "x", None):
            refuse(self, etat_reel(), {"type": "VERSEMENT", "date": "2026-12-04", "montant": montant}, "montant : nombre positif attendu (en euros)")


# ═════════════════════════════ Mesure du palier et passage au palier suivant ═════════════════════════════

def etat_palier_mur(**modifs):
    """État réel dont la mesure du palier est remplie : 30 trades (+0,2 R en moyenne), aucune violation, drawdown maximal de 3 %,
    poche +5 % pour un indice +2 %, freins normaux, rien à confirmer."""
    e = etat_reel()
    e["compteurs"].update({"n": 30, "gagnants": 20, "perdants": 10, "somme_r": 6.0, "somme_r2": 12.0, "gains_r": 9.0, "pertes_r": 3.0})
    e["reel"]["palier"]["dd_max"] = 0.03
    e["historique"] = [{"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}, {"d": "2027-03-05", "eq": 10500.0, "verse": 0.0, "idx": 102.0}]
    e["derniere_seance"] = "2027-03-05"
    e = po.sceller(e)
    return T.reseller(e, **modifs) if modifs else e


def mesure(etat, p=None):
    return po.mesure_palier(etat, p or PARAMS_REEL)


def criteres_ko(m):
    return [k for k, x in m["criteres"].items() if not x["ok"]]


class TestMesureDuPalier(unittest.TestCase):
    def test_etat_neuf(self):
        m = mesure(etat_reel())
        self.assertEqual((m["palier"], m["depuis"], m["suivant"], m["risque_max_suivant"], m["ok"]), (1, "2026-12-04", 2, 0.0075, False))
        c = m["criteres"]
        self.assertEqual(list(c), ["trades", "esperance", "violations", "drawdown", "indice", "freins", "confirmations"])
        self.assertEqual(c["trades"], {"valeur": 0, "seuil": 30, "ok": False})
        self.assertEqual(c["esperance"], {"valeur": None, "seuil": 0.0, "ok": False})
        self.assertEqual(c["violations"], {"valeur": 0, "seuil": 0, "ok": True})
        self.assertEqual(c["drawdown"], {"valeur": 0.0, "seuil": 0.08, "ok": True})
        self.assertEqual(c["indice"], {"valeur": None, "seuil": 0.0, "ok": False})
        self.assertEqual(c["freins"], {"valeur": "NORMAL", "seuil": "NORMAL", "ok": True})
        self.assertEqual(c["confirmations"], {"valeur": 0, "seuil": 0, "ok": True})
        self.assertEqual(m["performance"], {"disponible": False, "points": 0})
        self.assertEqual(criteres_ko(m), ["trades", "esperance", "indice"])

    def test_mesure_remplie(self):
        m = mesure(etat_palier_mur())
        self.assertTrue(m["ok"], m["criteres"])
        self.assertEqual(criteres_ko(m), [])
        self.assertEqual(m["criteres"]["trades"]["valeur"], 30)
        self.assertEqual(m["criteres"]["esperance"]["valeur"], 0.2)
        self.assertAlmostEqual(m["performance"]["ecart"], 0.05 - 0.02, places=6)
        self.assertEqual((m["performance"]["depuis"], m["performance"]["jusqu_au"], m["performance"]["points"]), ("2026-12-04", "2027-03-05", 2))

    def test_seuil_de_trades(self):
        self.assertEqual(po.PALIER_TRADES_MIN, 30)
        for n, ok in ((29, False), (30, True), (31, True)):
            m = mesure(etat_palier_mur(compteurs__n=n))
            self.assertEqual(m["criteres"]["trades"]["ok"], ok, n)
            self.assertEqual(m["ok"], ok, n)

    def test_trades_et_esperance_se_comptent_depuis_la_base_du_palier(self):
        base = {"n": 10, "somme_r": 5.0, "date": "2026-12-04"}
        e = etat_palier_mur(reel__palier__base=base, compteurs__n=40, compteurs__somme_r=11.0)       # 30 trades et +6 R depuis la base
        m = mesure(e)
        self.assertEqual((m["criteres"]["trades"]["valeur"], m["criteres"]["esperance"]["valeur"]), (30, 0.2))
        self.assertTrue(m["ok"])
        m = mesure(T.reseller(e, compteurs__n=39))                                                   # 29 depuis la base
        self.assertFalse(m["criteres"]["trades"]["ok"])
        m = mesure(T.reseller(e, compteurs__somme_r=5.0))                                            # 0 R depuis la base : espérance nulle
        self.assertEqual(m["criteres"]["esperance"], {"valeur": 0.0, "seuil": 0.0, "ok": False})
        self.assertFalse(m["ok"])

    def test_esperance_strictement_positive(self):
        for somme, ok in ((-3.0, False), (0.0, False), (0.03, True), (6.0, True)):
            m = mesure(etat_palier_mur(compteurs__somme_r=somme))
            self.assertEqual(m["criteres"]["esperance"]["ok"], ok, somme)
            self.assertEqual(m["ok"], ok, somme)

    def test_violations_depuis_la_base(self):
        avant = {"date": "2026-12-03", "code": "X", "detail": ""}
        le_jour = {"date": "2026-12-04", "code": "X", "detail": ""}
        apres = {"date": "2027-01-04", "code": "X", "detail": ""}
        self.assertTrue(mesure(etat_palier_mur(violations=[avant]))["ok"])                           # antérieure à la base : ne compte pas
        for violations in ([le_jour], [apres], [avant, apres]):
            m = mesure(etat_palier_mur(violations=violations))
            self.assertFalse(m["criteres"]["violations"]["ok"], violations)
            self.assertFalse(m["ok"])
        self.assertEqual(mesure(etat_palier_mur(violations=[avant, le_jour, apres]))["criteres"]["violations"]["valeur"], 2)

    def test_drawdown_maximal_du_palier(self):
        seuil = PARAMS_REEL["disjoncteurs"]["dd_demi_risque"]
        self.assertEqual(seuil, 0.08)
        for dd, ok in ((0.0, True), (0.0799, True), (0.08, False), (0.12, False)):
            m = mesure(etat_palier_mur(reel__palier__dd_max=dd))
            self.assertEqual((m["criteres"]["drawdown"]["valeur"], m["criteres"]["drawdown"]["seuil"], m["criteres"]["drawdown"]["ok"]), (dd, 0.08, ok))
            self.assertEqual(m["ok"], ok, dd)
        autre = po.charger_params(prives_reel(disjoncteurs__dd_demi_risque=0.05))
        self.assertFalse(mesure(etat_palier_mur(reel__palier__dd_max=0.06), autre)["criteres"]["drawdown"]["ok"])      # le seuil vient des paramètres

    def test_performance_face_a_l_indice(self):
        pts = lambda eq, idx: [{"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}, {"d": "2027-03-05", "eq": eq, "verse": 0.0, "idx": idx}]
        for eq, idx, ok in ((10200.0, 102.0, True), (10200.0, 102.5, False), (10300.0, 102.0, True), (9900.0, 100.0, False)):
            m = mesure(etat_palier_mur(historique=pts(eq, idx)))
            self.assertEqual(m["criteres"]["indice"]["ok"], ok, (eq, idx))
            self.assertEqual(m["ok"], ok, (eq, idx))
        m = mesure(etat_palier_mur(historique=pts(10200.0, 102.0)))
        self.assertEqual(m["criteres"]["indice"]["valeur"], 0.0)                                      # à égalité exacte : conforme (≥ 0)
        p = mesure(etat_palier_mur(historique=pts(10300.0, 102.0)))["performance"]
        self.assertEqual((p["poche"], p["indice"], p["ecart"]), (0.03, 0.02, 0.01))                  # chacun à sa place : la poche +3 %, l'indice +2 %

    def test_performance_indisponible(self):
        un_point = [{"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}]
        for hist in ([], un_point, un_point + [{"d": "2027-03-05", "eq": 10500.0, "verse": 0.0, "idx": None}]):
            m = mesure(etat_palier_mur(historique=hist))
            self.assertFalse(m["criteres"]["indice"]["ok"], hist)
            self.assertIsNone(m["criteres"]["indice"]["valeur"])
            self.assertFalse(m["performance"]["disponible"])
            self.assertFalse(m["ok"])

    def test_performance_depuis_la_base_du_palier_seulement(self):
        avant = {"d": "2026-11-27", "eq": 9000.0, "verse": 0.0, "idx": 90.0}                        # avant la base : ignoré
        hist = [avant, {"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}, {"d": "2027-03-05", "eq": 10500.0, "verse": 0.0, "idx": 102.0}]
        m = mesure(etat_palier_mur(historique=hist))
        self.assertEqual((m["performance"]["depuis"], m["performance"]["points"]), ("2026-12-04", 2))
        self.assertTrue(m["ok"])
        hist2 = [{"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}, {"d": "2027-01-08", "eq": 10500.0, "verse": 0.0, "idx": 130.0},
                 {"d": "2027-03-05", "eq": 10500.0, "verse": 0.0, "idx": 100.0}]
        self.assertTrue(mesure(etat_palier_mur(historique=hist2))["ok"])                              # chaînage : l'indice finit à +0 %, la poche à +5 %

    def test_les_versements_sont_neutralises_dans_la_comparaison(self):
        hist = [{"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}, {"d": "2027-03-05", "eq": 15000.0, "verse": 5000.0, "idx": 98.0}]
        m = mesure(etat_palier_mur(historique=hist))                                                 # +0 % de performance réelle contre −2 % de l'indice
        self.assertTrue(m["criteres"]["indice"]["ok"])
        self.assertAlmostEqual(m["performance"]["ecart"], 0.02, places=3)

    def test_freins_et_arret(self):
        for modifs in ({"disjoncteur__niveau": "RISQUE_DIVISE"}, {"disjoncteur__niveau": "GEL"}, {"arret__actif": True},
                       {"suspensions__discretionnaire__active": True}):
            m = mesure(etat_palier_mur(**modifs))
            self.assertFalse(m["criteres"]["freins"]["ok"], modifs)
            self.assertFalse(m["ok"], modifs)
        self.assertEqual(mesure(etat_palier_mur(disjoncteur__niveau="GEL"))["criteres"]["freins"]["valeur"], "GEL")

    def test_sorties_en_attente_de_confirmation(self):
        e = etat_palier_mur()
        sig = {"seance": "2027-03-05", "raison": "TP1", "unites": 4, "prix": 110.0}
        e["positions"]["PO-A"] = position_reelle(unites=6, a_confirmer=[sig])
        m = mesure(po.sceller(e))
        self.assertEqual(m["criteres"]["confirmations"], {"valeur": 1, "seuil": 0, "ok": False})
        self.assertFalse(m["ok"])
        e2 = etat_palier_mur()
        e2["positions"]["PO-A"] = position_reelle()                                                   # position sans sortie en attente
        self.assertTrue(mesure(po.sceller(e2))["ok"])

    def test_dernier_palier(self):
        e = etat_palier_mur(reel__palier__numero=3)
        m = mesure(e)
        self.assertEqual((m["palier"], m["suivant"], m["risque_max_suivant"], m["ok"]), (3, None, None, False))
        self.assertEqual(criteres_ko(m), [])                                                          # toutes les conditions sont là, mais il n'y a pas de palier suivant

    def test_la_mesure_ne_modifie_rien(self):
        e = etat_palier_mur()
        avant = copy.deepcopy(e)
        mesure(e)
        self.assertEqual(e, avant)

    def test_la_mesure_est_dans_les_indicateurs_du_rapport(self):
        res = evaluer(etat_reel(), SERIES_CYCLE, J[0])
        self.assertEqual(res["indicateurs"]["reel"]["palier"]["palier"], 1)
        self.assertEqual(res["indicateurs"]["reel"]["palier"], mesure(res["etat"]))


class TestPasserPalier(unittest.TestCase):
    MOTIF = "trente trades clos, espérance positive, aucune violation, poche au-dessus de l'indice"

    def passer(self, etat=None, date="2027-03-08", **kw):
        return decider(etat_palier_mur() if etat is None else etat, "PASSER_PALIER", date, **({"motif": self.MOTIF} | kw))

    def test_passage_decide(self):
        e0 = T.reseller(etat_palier_mur(), capital__cash=9800.0)                                      # −2 % depuis le plus haut
        etat, eff = self.passer(e0)
        self.assertEqual(etat["reel"]["palier"], {"numero": 2, "depuis": "2027-03-08", "dd_max": 0.02,
                                                   "base": {"n": 30, "somme_r": 6.0, "date": "2027-03-08"}})
        self.assertEqual(etat["revues"][-1], {"date": "2027-03-08", "type": "PASSER_PALIER", "motif": f"palier 1 → 2 : {self.MOTIF}"})
        self.assertEqual(eff, ["palier 2 : risque par trade jusqu'à 0,75 % de la poche. Mettre à jour reel.palier (2) et, si souhaité, "
                               "risque.risque_trade_pct dans les paramètres, puis recalculer leur empreinte : tant que les paramètres n'ont pas suivi, "
                               "la poche est refusée"])
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})

    def test_la_mesure_repart_de_zero_apres_le_passage(self):
        etat, _ = self.passer()
        m = mesure(etat, params_reel(reel__palier=2, risque__risque_trade_pct=0.0075))
        self.assertEqual((m["palier"], m["suivant"], m["risque_max_suivant"]), (2, 3, 0.01))
        self.assertEqual((m["criteres"]["trades"]["valeur"], m["ok"]), (0, False))

    def test_les_parametres_doivent_suivre(self):
        etat, _ = self.passer()
        incoh = po.controle_coherence(PARAMS_REEL, etat)
        self.assertEqual(len(incoh), 1)
        self.assertIn("reel.palier des paramètres (1) différent de celui de l'état (2)", incoh[0])
        collecte = T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",))
        with self.assertRaises(po.ErreurEtat):
            po.evaluer(PARAMS_REEL, etat, collecte)                                                    # tant que les paramètres n'ont pas suivi
        suivi = params_reel(reel__palier=2, risque__risque_trade_pct=0.0075)
        self.assertEqual(po.valider_params(suivi), [])
        self.assertEqual(po.controle_coherence(suivi, etat), [])
        res = po.evaluer(suivi, T.reseller(etat, derniere_seance=T.FIN.isoformat()), collecte)
        self.assertEqual(res["mode_poche"], "reel")

    def test_le_risque_ne_depasse_pas_le_nouveau_palier(self):
        self.assertTrue(any("0.0075 au plus au palier 2" in e for e in po.valider_params(params_reel(reel__palier=2, risque__risque_trade_pct=0.0076))))

    def test_motif_obligatoire(self):
        refuse(self, etat_palier_mur(), {"type": "PASSER_PALIER", "date": "2027-03-08"}, "motif requis : le passage au palier suivant est une décision écrite")
        refuse(self, etat_palier_mur(), {"type": "PASSER_PALIER", "date": "2027-03-08", "motif": "  "}, "motif requis")

    def test_mesure_non_remplie_refusee_avec_les_criteres_en_defaut(self):
        refuse(self, etat_reel(), {"type": "PASSER_PALIER", "date": "2026-12-08", "motif": "essai"},
               "mesure du palier non remplie : trades, esperance, indice")
        refuse(self, etat_palier_mur(compteurs__n=29), {"type": "PASSER_PALIER", "date": "2027-03-08", "motif": "essai"},
               "mesure du palier non remplie : trades")
        refuse(self, etat_palier_mur(disjoncteur__niveau="GEL", reel__palier__dd_max=0.2), {"type": "PASSER_PALIER", "date": "2027-03-08", "motif": "essai"},
               "mesure du palier non remplie : drawdown, freins")

    def test_pas_de_palier_au_dela_du_troisieme(self):
        e = etat_palier_mur(reel__palier__numero=3)
        refuse(self, e, {"type": "PASSER_PALIER", "date": "2027-03-08", "motif": "essai"},
               "palier 3 : dernier palier ; aller au-delà demande une nouvelle conception, pas une décision", p=params_reel(reel__palier=3))

    def test_aucun_passage_automatique(self):
        """Une mesure remplie ne change jamais le palier : seules une décision écrite et des paramètres qui suivent le font."""
        etat = etat_palier_mur(derniere_seance=T.FIN.isoformat())
        res = po.evaluer(PARAMS_REEL, etat, T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",)))
        self.assertEqual(res["etat"]["reel"]["palier"]["numero"], 1)
        self.assertEqual(res["etat"]["reel"]["palier"]["depuis"], "2026-12-04")

    def test_le_passage_ne_touche_ni_aux_positions_ni_au_cash(self):
        e = etat_palier_mur()
        e["positions"]["PO-A"] = position_reelle()
        e = po.sceller(e)
        etat, _ = self.passer(e)
        self.assertEqual((etat["positions"], etat["capital"]), (e["positions"], e["capital"]))


# ═════════════════════════════ Verrous d'activation du mode réel ═════════════════════════════

def etat_papier_abouti(jours=40, signaux=25, dossiers=3, sans_invalidation=0, violations=(), derniere_seance=T.FIN, positions=None, propositions=None):
    """État papier qui franchit la porte du papier : 40 séances scannées, aucune violation, toutes les invalidations valides."""
    e = po.etat_vide(T.PARAMS, seance=derniere_seance)
    c = e["processus"]["compteurs"]
    c.update({"jours_scannes": jours, "signaux": signaux, "dossiers": dossiers, "sans_invalidation": sans_invalidation})
    e["violations"] = list(violations)
    e["positions"] = dict(positions or {})
    e["propositions"] = dict(propositions or {})
    return po.sceller(e)


def rapport_retrotest(verdict="NON_REJETEE", synthetique=False, coeur=None, poche=None, lignes=None, **modifs):
    r = {"schema": "rapport-retrotest", "version": "0.4.0-phase4", "calcule_le": "2026-12-04T10:00:00Z",
         "empreintes": {"retrotest": "e" * 64, "poche_offensive": poche or po._sha_fichier_courant(), "coeur": coeur or po._COEUR_EMPREINTE,
                        "params": "f" * 64, "donnees": "1" * 64, "grille": "2" * 64},
         "conditions": {"synthetique": synthetique, "lignes_retenues": sorted(T.UNIVERS) if lignes is None else lignes, "lignes_exclues": []},
         "verdict": {"verdict": verdict, "raisons": []}}
    r.update(modifs)
    return r


def parametres_du_passage(etat_papier, rapport, **modifs):
    """Paramètres réels dont la décision écrite désigne exactement cet état papier et ce rapport."""
    decision = {**DECISION, "etat_papier": etat_papier["empreinte"], "retrotest": C.empreinte(rapport)}
    return params_reel(reel__decision=decision, **modifs)


class TestPassageReel(unittest.TestCase):
    def setUp(self):
        self.papier = etat_papier_abouti()
        self.rapport = rapport_retrotest()
        self.p = parametres_du_passage(self.papier, self.rapport)

    def passage(self, papier=None, rapport="defaut", seance="2026-12-04", p=None, **kw):
        return po.passage_reel(p or self.p, self.papier if papier is None else papier, self.rapport if rapport == "defaut" else rapport, seance, **kw)

    def codes(self, res):
        return [r["code"] for r in res["refus"]]

    def assertRefus(self, res, *codes):
        self.assertFalse(res["ok"], res["refus"])
        self.assertIsNone(res["etat"])
        self.assertEqual(self.codes(res), list(codes), res["refus"])

    def test_passage_accepte(self):
        res = self.passage()
        self.assertTrue(res["ok"], res["refus"])
        self.assertEqual((res["refus"], res["avertissements"]), ([], []))
        e = res["etat"]
        self.assertEqual(po.verifier_etat(e), {"ok": True, "erreurs": []})
        self.assertEqual((e["mode"], e["version_schema"], e["derniere_seance"], e["capital"]["cash"]), ("reel", "0.4.0", "2026-12-04", 10000.0))
        self.assertEqual((e["positions"], e["propositions"], e["journal"], e["violations"]), ({}, {}, [], []))
        o = e["reel"]["origine"]
        self.assertEqual(o, {"date": "2026-12-04", "seance": "2026-12-04", "decision_empreinte": C.empreinte(self.p["reel"]["decision"]),
                             "texte": TEXTE, "etat_papier": self.papier["empreinte"], "retrotest": C.empreinte(self.rapport),
                             "verdict": "NON_REJETEE", "coeur": po._COEUR_EMPREINTE, "poche_offensive": po._sha_fichier_courant(), "jours_papier": 40})
        self.assertEqual(res["empreintes"], {"etat_papier": self.papier["empreinte"], "retrotest": C.empreinte(self.rapport),
                                             "poche_offensive": po._sha_fichier_courant(), "coeur": po._COEUR_EMPREINTE})
        self.assertEqual(po.controle_coherence(self.p, e), [])
        self.assertEqual(e["reel"]["palier"]["numero"], 1)

    def test_le_texte_de_la_decision_est_consigne_sans_espaces_de_bordure(self):
        p = parametres_du_passage(self.papier, self.rapport, reel__decision__texte="  " + TEXTE + "  ")
        p["reel"]["decision"]["etat_papier"], p["reel"]["decision"]["retrotest"] = self.papier["empreinte"], C.empreinte(self.rapport)
        self.assertEqual(self.passage(p=p)["etat"]["reel"]["origine"]["texte"], TEXTE)

    def test_le_reel_demarre_a_la_seance_choisie(self):
        res = self.passage(seance="2026-12-07")
        self.assertTrue(res["ok"])
        self.assertEqual((res["etat"]["derniere_seance"], res["etat"]["reel"]["origine"]["seance"]), ("2026-12-07", "2026-12-07"))
        self.assertEqual(res["etat"]["reel"]["palier"]["depuis"], "2026-12-07")
        self.assertEqual(res["etat"]["reel"]["palier"]["base"]["date"], "2026-12-07")
        self.assertEqual(self.passage(seance=dt.date(2026, 12, 7))["etat"]["derniere_seance"], "2026-12-07")      # un objet date est accepté

    def test_aucun_argument_n_est_modifie(self):
        papier, rapport, p = copy.deepcopy(self.papier), copy.deepcopy(self.rapport), copy.deepcopy(self.p)
        self.passage()
        self.assertEqual((self.papier, self.rapport, self.p), (papier, rapport, p))

    def test_le_passage_est_deterministe(self):
        self.assertEqual(self.passage(), self.passage())

    def test_l_etat_obtenu_peut_etre_evalue(self):
        etat = self.passage()["etat"]
        res = po.enregistrer(self.p, etat, T.COLLECTE, T.PROP_A)
        self.assertTrue(res["enregistree"])
        res = po.evaluer(self.p, res["etat"], T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",)))
        self.assertEqual(T.types(res), ["ENTREE_A_CONFIRMER"])

    # ── un test par code de refus ──

    def test_parametres_en_mode_papier(self):
        res = self.passage(p=T.PARAMS)
        self.assertRefus(res, "PARAMS_INVALIDES")
        self.assertIn("mode : « reel » requis pour le passage au réel", res["refus"][0]["detail"])

    def test_parametres_invalides(self):
        p = copy.deepcopy(self.p)
        p["reel"]["palier"] = 7
        res = self.passage(p=p)
        self.assertRefus(res, "PARAMS_INVALIDES")
        self.assertIn("reel.palier", res["refus"][0]["detail"])
        self.assertRefus(self.passage(p=po.charger_params({**T.PRIVES, "mode": "reel", "risque": {"risque_trade_pct": 0.005}})), "PARAMS_INVALIDES")

    def test_etat_papier_invalide(self):
        for faux in (None, [], "x", {"schema": "autre"}):
            res = self.passage(papier=faux if faux is not None else {})
            self.assertRefus(res, "ETAT_PAPIER_INVALIDE")
        trafique = copy.deepcopy(self.papier)
        trafique["capital"]["cash"] = 99999.0                                                       # modifié sans rescellement
        res = self.passage(papier=trafique)
        self.assertRefus(res, "ETAT_PAPIER_INVALIDE")
        self.assertIn("empreinte différente du contenu", res["refus"][0]["detail"])

    def test_etat_papier_qui_n_est_pas_un_etat_papier(self):
        res = self.passage(papier=etat_reel())
        self.assertRefus(res, "ETAT_PAPIER_MODE")
        self.assertIn("l'état fourni est en mode 'reel' : l'état papier est attendu", res["refus"][0]["detail"])

    def test_empreinte_de_l_etat_papier_differente_de_la_decision(self):
        autre = etat_papier_abouti(jours=41)                                                         # un autre état, d'une autre empreinte
        res = self.passage(papier=autre)
        self.assertRefus(res, "ETAT_PAPIER_EMPREINTE")
        self.assertIn(autre["empreinte"], res["refus"][0]["detail"])

    def test_papier_trop_court(self):
        self.assertEqual(po.PAPIER_SEANCES_MIN, 40)
        for jours, ok in ((39, False), (40, True), (41, True)):
            papier = etat_papier_abouti(jours=jours)
            res = self.passage(papier=papier, p=parametres_du_passage(papier, self.rapport))
            self.assertEqual(res["ok"], ok, jours)
            if not ok:
                self.assertRefus(res, "PAPIER_TROP_COURT")
                self.assertEqual(res["refus"][0]["detail"], "39 séance(s) scannée(s) en papier sur 40 exigées")

    def test_porte_du_papier(self):
        cas = [({"violations": [{"date": "2026-11-20", "code": "X", "detail": ""}]}, "violations"),
               ({"dossiers": 0}, "invalidation"), ({"sans_invalidation": 1}, "invalidation"),
               ({"signaux": 19}, "signaux"), ({"signaux": 0, "dossiers": 0}, "invalidation, signaux")]
        for modifs, manque in cas:
            papier = etat_papier_abouti(**modifs)
            res = self.passage(papier=papier, p=parametres_du_passage(papier, self.rapport))
            self.assertRefus(res, "PORTE_PAPIER")
            self.assertEqual(res["refus"][0]["detail"], f"porte du papier non remplie : {manque}", modifs)
        papier = etat_papier_abouti(signaux=20)
        self.assertTrue(self.passage(papier=papier, p=parametres_du_passage(papier, self.rapport))["ok"])      # 20 signaux : la limite est atteinte

    def test_rapport_de_retrotest_invalide(self):
        cas = [None, [], "x", {}, rapport_retrotest(schema="autre"), rapport_retrotest(verdict="VALIDEE"), rapport_retrotest(verdict=None),
               rapport_retrotest(verdict="PROMETTEUR"), rapport_retrotest(verdict="non_rejetee"), rapport_retrotest(verdict="NON_REJETEE "),
               rapport_retrotest(empreintes=None), rapport_retrotest(conditions=[]), {**rapport_retrotest(), "verdict": "REJETEE"}]
        for rapport in cas:
            p = parametres_du_passage(self.papier, rapport if rapport is not None else {})
            res = self.passage(rapport=rapport, p=p)
            self.assertIn("RETROTEST_INVALIDE", self.codes(res), rapport)
            self.assertFalse(res["ok"])
            self.assertIn("rapport de rétro-test 'rapport-retrotest' attendu (verdict, empreintes, conditions)",
                          [r["detail"] for r in res["refus"] if r["code"] == "RETROTEST_INVALIDE"][0])

    def test_empreinte_du_rapport_differente_de_la_decision(self):
        autre = rapport_retrotest(version="0.4.1")
        res = self.passage(rapport=autre)                                                            # la décision désigne l'autre rapport
        self.assertRefus(res, "RETROTEST_EMPREINTE")
        self.assertIn(C.empreinte(autre), res["refus"][0]["detail"])

    def test_retrotest_rejete(self):
        rapport = rapport_retrotest(verdict="REJETEE")
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertRefus(res, "RETROTEST_REJETEE")
        self.assertEqual(res["refus"][0]["detail"], "le rétro-test a rejeté la jambe systématique : pas de passage au réel")

    def test_retrotest_non_concluant_passe_avec_un_avertissement(self):
        rapport = rapport_retrotest(verdict="NON_CONCLUANT")
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertTrue(res["ok"], res["refus"])
        self.assertEqual(res["avertissements"], ["rétro-test NON_CONCLUANT : l'absence de rejet n'est pas une preuve"])
        self.assertEqual(res["etat"]["reel"]["origine"]["verdict"], "NON_CONCLUANT")

    def test_retrotest_sur_donnees_synthetiques(self):
        rapport = rapport_retrotest(synthetique=True)
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertRefus(res, "RETROTEST_SYNTHETIQUE")
        self.assertIn("séries synthétiques", res["refus"][0]["detail"])

    def test_retrotest_calcule_avec_un_autre_coeur(self):
        rapport = rapport_retrotest(coeur="9" * 64)
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertRefus(res, "RETROTEST_CODE_COEUR")

    def test_retrotest_calcule_avec_un_autre_fichier_de_la_poche(self):
        rapport = rapport_retrotest(poche="9" * 64)
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertRefus(res, "RETROTEST_CODE_POCHE")
        self.assertIn("relancer le rétro-test avec ce fichier", res["refus"][0]["detail"])
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport), empreinte_poche="9" * 64)
        self.assertTrue(res["ok"], res["refus"])                                                     # l'empreinte du fichier qui tourne peut être fournie
        self.assertEqual(res["etat"]["reel"]["origine"]["poche_offensive"], "9" * 64)

    def test_lignes_de_l_univers_absentes_du_retrotest(self):
        rapport = rapport_retrotest(lignes=["A", "B"])
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertTrue(res["ok"], res["refus"])
        self.assertEqual(res["avertissements"], ["lignes de l'univers absentes du rétro-test : C, D, E"])

    def test_seance_de_depart_invalide(self):
        for seance in ("2026-12-05", "2026-12-25", "demain", "20261207", "2026-W50-1", "2026-12-7", None, 20261207, ""):
            res = self.passage(seance=seance)
            self.assertIn("SEANCE_INVALIDE", self.codes(res), seance)
            self.assertFalse(res["ok"])
        res = self.passage(seance="2026-12-05")
        self.assertEqual(res["refus"][0]["detail"], "2026-12-05 n'est pas une séance Euronext Paris")
        res = self.passage(seance="demain")
        self.assertEqual(res["refus"][0]["detail"], "séance de départ : AAAA-MM-JJ attendu")

    def test_seance_de_depart_anterieure_a_la_fin_du_papier(self):
        res = self.passage(seance="2026-12-03")
        self.assertRefus(res, "SEANCE_ANTERIEURE")
        self.assertEqual(res["refus"][0]["detail"], "séance de départ 2026-12-03 antérieure à la fin du papier (2026-12-04)")
        self.assertTrue(self.passage(seance="2026-12-04")["ok"])                                     # le jour même : accepté

    def test_tous_les_refus_sont_listes_ensemble(self):
        papier = etat_papier_abouti(jours=10, signaux=0)
        rapport = rapport_retrotest(verdict="REJETEE", synthetique=True, coeur="9" * 64, poche="9" * 64)
        res = self.passage(papier=papier, rapport=rapport, seance="2026-12-05")                      # décision écrite sur d'autres empreintes
        self.assertEqual(self.codes(res), ["ETAT_PAPIER_EMPREINTE", "PAPIER_TROP_COURT", "PORTE_PAPIER", "RETROTEST_EMPREINTE", "RETROTEST_REJETEE",
                                           "RETROTEST_SYNTHETIQUE", "RETROTEST_CODE_COEUR", "RETROTEST_CODE_POCHE", "SEANCE_INVALIDE"])
        self.assertFalse(res["ok"])
        self.assertIsNone(res["etat"])

    def test_les_parametres_invalides_arretent_le_controle(self):
        res = self.passage(papier={}, rapport=None, seance="demain", p=T.PARAMS)
        self.assertEqual(self.codes(res), ["PARAMS_INVALIDES"])

    def test_positions_du_papier_non_reprises(self):
        pos = {"PO-A": T.position("A", unites=5), "PO-B": T.position("B", unites=3)}
        papier = etat_papier_abouti(positions=pos, propositions={"PA-C": T.proposition_en_attente("C")})
        res = self.passage(papier=papier, p=parametres_du_passage(papier, self.rapport))
        self.assertTrue(res["ok"], res["refus"])
        self.assertEqual(res["etat"]["positions"], {})
        self.assertEqual(res["etat"]["propositions"], {})
        self.assertEqual(res["avertissements"], [
            "positions du papier non reprises (le réel démarre à plat, aucune exécution simulée n'est convertie) : A, B",
            "1 proposition(s) du papier en attente non reprise(s) : à enregistrer de nouveau si elles restent valables"])

    def test_les_avertissements_se_cumulent(self):
        rapport = rapport_retrotest(verdict="NON_CONCLUANT", lignes=["A"])
        res = self.passage(rapport=rapport, p=parametres_du_passage(self.papier, rapport))
        self.assertEqual(len(res["avertissements"]), 2)


# ═════════════════════════════ Rapport, ordres et notifications du mode réel ═════════════════════════════

def apres_cloture():
    """Un trade complet clos (TP1 puis stop relevé), toutes les sorties confirmées, évalué le lendemain de la clôture."""
    series = T.scenario(T.LIGNES_CYCLE + [(2.0, 2.2, 1.9, 2.1)])
    etat = derouler_reel(position_ouverte(), series, J[:4])[0]
    etat, _ = decider(etat, "CONFIRMER_VENTE", J[3], id=PID, unites=11, prix=88.698, frais=1.0)
    etat, _ = decider(etat, "CONFIRMER_VENTE", J[3], id=PID, unites=12, prix=85.99, frais=1.0)
    return evaluer(etat, series, J[4])


def contient(tc, texte, *fragments):
    for f in fragments:
        tc.assertIn(f, texte)


def rapport_reel_de(etat, p=None):
    """Les parties du rapport propres au réel, pour un état construit à la main (sans passer par une séance)."""
    p = p or PARAMS_REEL
    return po._rapport_reel({"etat": etat, "indicateurs": {"reel": po.indicateurs_reel(etat, p)}, "ordres": po.ordres_actifs(etat)})


class TestRapportReel(unittest.TestCase):
    def assertPropre(self, texte):
        self.assertNotIn("[[AGENT", texte)
        for interdit in ("None", "nan", "inf", "{", "}"):
            self.assertNotIn(interdit, texte)

    def test_proposition_a_confirmer(self):
        res = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])
        r = po.rapport(PARAMS_REEL, res)
        self.assertNotIn("Porte du papier", r)                                                    # la porte du papier est derrière : seul le papier l'affiche
        contient(self, r, "**Poche offensive — RÉEL (palier 1)** · séance du 07/12/2026 · mode OFFICIEL · run n° 2",
                 "*Ce programme ne passe aucun ordre : vous passez les ordres chez le courtier et vous les confirmez. Le rapport ne décrit que "
                 "ce que vous avez confirmé.*",
                 "**Alertes**", "- **1 achat(s) à confirmer** s'ils ont été exécutés (voir « À confirmer »).",
                 "**Positions détenues (0)** (titres confirmés par vous)", "**À confirmer** (ce que le moteur attend de vous)",
                 f"- ACHAT A ({PID}) : 23 titre(s), limite 85,30 €, valable du 07/12 au 08/12. Exécuté : CONFIRMER_ACHAT avec le prix et les frais "
                 "réels ; non exécuté : rien à confirmer.",
                 "- 07/12 · Achat à confirmer · A : 23 titre(s), limite 85,30 €, valable jusqu'au 08/12",
                 "**À avoir en place avant l'ouverture du 08/12**",
                 "- ACHAT A (systematique) : 23 titre(s), limite 85,30 € (référence 84,88 €), valable du 07/12 au 08/12 ; dès l'exécution : stop 83,22 €",
                 "**Exécution réelle** : 0 entrée(s) confirmée(s), écart moyen n.d. ; 0 sortie(s) signalée(s) confirmée(s), écart moyen n.d. "
                 "(positif : défavorable) ; sorties hors signal : 0",
                 "**Palier 1** depuis le 04/12/2026 (risque par trade : 0,50 % au plus) · mesure du palier suivant : trades 0/30 ✗ · espérance n.d. "
                 "(> 0) ✗ · 0 violation(s) (0 exigée) ✓ · drawdown max 0,0 % (< 8 %) ✓ · face à l'indice n.d. (≥ 0) ✗ · freins NORMAL ✓ · "
                 "0 sortie(s) en attente ✓ → mesure non remplie.",
                 "**Plafond de la poche** : valeur 10 000 €, apports nets 10 000 €, plafond déclaré 20 000 €.",
                 "*Analyse, pas conseil réglementé. Ce programme ne passe aucun ordre ; il ne connaît que ce que vous confirmez.*")
        self.assertNotIn("simulé", r.lower())
        self.assertNotIn("Rien à confirmer.", r)                                                  # il y a un achat à confirmer
        self.assertNotIn("Rien à placer.", r)                                                     # et un ordre à placer
        self.assertPropre(r)

    def test_sortie_a_confirmer_et_stop_a_relever(self):
        res = derouler_reel(position_ouverte(), SERIES_CYCLE, J[:2])[1][-1]
        r = po.rapport(PARAMS_REEL, res)
        contient(self, r, "- **1 sortie(s) signalée(s) à confirmer** : le moteur ne les considère pas exécutées tant que vous ne les avez pas confirmées.",
                 "- 1 stop(s) natif(s) sous le stop requis : à relever chez le courtier.",
                 "| Ligne | Jambe | Titres | Entrée | Cours | Stop requis | Stop natif | TP1 | R latent | Séances |",
                 "| A | systematique | 23 | 85,05 | 88,86 | 86,00 | 83,22 | pris | +2,09 R | 2 |",
                 f"- VENTE A ({PID}) : TP1, 11 titre(s), prix attendu 88,70 €, signalée le 08/12. CONFIRMER_VENTE avec le prix et les frais réels, "
                 "ou SORTIE_NON_EXECUTEE.",
                 f"- STOP A ({PID}) : stop natif à 83,22 €, stop requis 86,00 € ; relever puis CONFIRMER_STOP.",
                 "08/12 · Objectif TP1 atteint · A : en séance", "08/12 · Vente à confirmer · A : TP1 : 11 titre(s) à vendre (prix attendu 88,70 €)",
                 "08/12 · Stop natif à relever · A : stop natif 83,22 € → 86,00 €",
                 "- A : 23 titre(s) détenu(s), stop natif à 86,00 €", "1 sortie(s) en attente ✗")
        self.assertNotIn("Rien à confirmer.", r)
        self.assertPropre(r)

    def test_apres_un_stop_touche_il_ne_reste_que_la_vente_a_confirmer(self):
        """Toute la position est signalée à la vente : plus de stop ni d'objectif à avoir en place, et aucun rappel de stop à poser."""
        res = derouler_reel(position_ouverte(stop_natif=None), SERIES_STOP, J[:2])[1][-1]
        self.assertEqual(res["ordres"]["positions"][0]["unites"], 23)                                    # les 23 titres sont encore détenus
        r = po.rapport(PARAMS_REEL, res)
        contient(self, r, "**Positions détenues (1)** (titres confirmés par vous)", "| A | systematique | 23 |",
                 f"- VENTE A ({PID}) : STOP, 23 titre(s), prix attendu 83,22 €, signalée le 08/12. CONFIRMER_VENTE avec le prix et les frais réels, "
                 "ou SORTIE_NON_EXECUTEE.", "**À avoir en place avant l'ouverture du 09/12**", "Rien à placer.")
        self.assertNotIn("- A : 23 titre(s) détenu(s)", r)                                              # ni stop natif ni objectif TP1 pour une position qui sort
        self.assertNotIn("- STOP A", r)                                                                  # ni rappel de poser un stop (pas de stop natif confirmé ici)
        self.assertNotIn("position(s) sans stop natif confirmé", r)                                     # l'alerte ne compte que les titres que le plan garde
        self.assertIn("08/12 · Stop natif absent · A : sortie signalée sans stop natif confirmé (violation enregistrée)", r)   # la violation, elle, est constatée
        self.assertPropre(r)

    def test_stop_natif_absent(self):
        res = derouler_reel(position_ouverte(stop_natif=None), SERIES_CYCLE, J[:3])[1][-1]
        r = po.rapport(PARAMS_REEL, res)
        contient(self, r, "- **1 position(s) sans stop natif confirmé** : une position sans stop chez le courtier n'est pas protégée.",
                 "| A | systematique | 23 | 85,05 | 88,86 | 86,00 | ABSENT | pris | +2,09 R | 3 |",
                 f"- STOP A ({PID}) : aucun stop natif confirmé ; poser l'ordre à 86,00 € puis CONFIRMER_STOP.",
                 "09/12 · Vente toujours à confirmer · A : TP1 du 08/12 : 11 titre(s) à vendre, toujours sans confirmation",
                 "09/12 · Stop natif absent · A : stop natif à poser à 86,00 €", "1/2 violations ce mois-ci", "1 violation(s) (0 exigée) ✗")
        self.assertPropre(r)

    def test_apres_la_cloture(self):
        res = apres_cloture()
        r = po.rapport(PARAMS_REEL, res)
        contient(self, r, "**Positions détenues (0)** (titres confirmés par vous)", "Aucune position.", "Rien à confirmer.", "Rien à placer.",
                 "| Trades clos | 1 | 1 | 0 |", "**Derniers trades clos**", "| A | systematique | 07/12 à 85,05 | 10/12 à ", "| STOP |",
                 "0 sortie(s) en attente ✓", "2 sortie(s) signalée(s) confirmée(s), écart moyen ")
        self.assertNotIn("**Alertes**", r)                                                            # aucune alerte : la section n'est pas écrite
        self.assertPropre(r)

    def test_le_rapport_liste_les_cinq_derniers_trades_clos_du_plus_ancien_au_plus_recent(self):
        def avec_trades(n):
            etat = etat_reel()
            for i in range(1, n + 1):
                etat["journal"].append({"id": f"j{i}", "cle": f"T{i}", "jambe": "systematique", "date_entree": f"2026-11-{i:02d}",
                                        "date_sortie": f"2026-11-{i + 10:02d}", "entree": 10.0 + i, "sortie_moy": 9.0 + i, "unites": 1,
                                        "pnl_eur": -1.0 * i, "R_net": -0.1 * i, "raison": "STOP", "tp1_pris": False, "sessions": i})
            return po.sceller(etat)

        def lignes(n):
            r = po.rapport(PARAMS_REEL, evaluer(avec_trades(n), SERIES_CYCLE, J[0]))
            return [x.split(" | ")[0] for x in r.splitlines() if re.match(r"\| T\d ", x)]
        self.assertEqual(lignes(7), ["| T3", "| T4", "| T5", "| T6", "| T7"])                    # les plus récents, dans l'ordre du journal
        self.assertEqual(lignes(6), ["| T2", "| T3", "| T4", "| T5", "| T6"])
        self.assertEqual(lignes(5), ["| T1", "| T2", "| T3", "| T4", "| T5"])
        self.assertEqual(lignes(2), ["| T1", "| T2"])
        r = po.rapport(PARAMS_REEL, evaluer(avec_trades(1), SERIES_CYCLE, J[0]))
        self.assertIn("| T1 | systematique | 01/11 à 11,00 | 11/11 à 10,00 | 1 | −0,10 R (−1 €) | STOP |", r)
        self.assertNotIn("**Derniers trades clos**", po.rapport(PARAMS_REEL, evaluer(avec_trades(0), SERIES_CYCLE, J[0])))

    def test_plafond_depasse(self):
        res = evaluer(T.reseller(ETAT_PROP, capital__cash=25000.0, capital__hwm=25000.0), SERIES_CYCLE, J[0])
        r = po.rapport(PARAMS_REEL, res)
        contient(self, r, "- **Plafond dépassé** : poche 25 000 € (apports nets 10 000 €) pour un plafond déclaré de 20 000 € ; aucun versement n'est accepté.",
                 "**Plafond de la poche** : valeur 25 000 €, apports nets 10 000 €, plafond déclaré 20 000 €.")
        self.assertTrue(res["indicateurs"]["reel"]["plafond"]["depasse"])
        sous = po.rapport(PARAMS_REEL, evaluer(ETAT_PROP, SERIES_CYCLE, J[0]))
        self.assertNotIn("Plafond dépassé", sous)

    def test_plafond_atteint_sans_depassement(self):
        res = evaluer(T.reseller(ETAT_PROP, capital__cash=20000.0, capital__hwm=20000.0), SERIES_CYCLE, J[0])
        self.assertFalse(res["indicateurs"]["reel"]["plafond"]["depasse"])                            # égal au plafond : pas un dépassement
        res = evaluer(T.reseller(ETAT_PROP, capital__cash=20000.01, capital__hwm=20000.01), SERIES_CYCLE, J[0])
        self.assertTrue(res["indicateurs"]["reel"]["plafond"]["depasse"])

    def test_mesure_du_palier_remplie_reste_une_decision(self):
        res = evaluer(etat_palier_mur(derniere_seance=T.FIN.isoformat()), SERIES_CYCLE, J[0])
        self.assertTrue(res["indicateurs"]["reel"]["palier"]["ok"])
        contient(self, po.rapport(PARAMS_REEL, res), "**Poche offensive — RÉEL (palier 1)**", "→ mesure remplie : le passage au palier suivant reste "
                 "votre décision (PASSER_PALIER), jamais automatique.", "trades 30/30 ✓")
        p3 = params_reel(reel__palier=3, risque__risque_trade_pct=0.01)
        res3 = evaluer(etat_palier_mur(reel__palier__numero=3, derniere_seance=T.FIN.isoformat()), SERIES_CYCLE, J[0], p=p3)
        contient(self, po.rapport(p3, res3), "**Poche offensive — RÉEL (palier 3)**", "**Palier 3** depuis le 04/12/2026 (risque par trade : 1,00 % au plus)",
                 "→ dernier palier.")

    def test_le_papier_n_a_aucune_section_reelle(self):
        res = po.evaluer(T.PARAMS, T.etat_a_fin(T.PROP_A), T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",)))
        r = po.rapport(T.PARAMS, res)
        for interdit in ("RÉEL", "Exécution réelle", "Plafond de la poche", "À confirmer", "Palier", "stop natif", "Stop natif"):
            self.assertNotIn(interdit, r)
        self.assertIn("**Poche offensive — SIMULATION (papier)**", r)
        self.assertNotIn("reel", res["indicateurs"])
        self.assertNotIn("a_confirmer", res["ordres"])

    def test_aucun_texte_degrade_sur_tout_un_cycle(self):
        for natif in (83.22, None):
            etat, res = derouler_reel(position_ouverte(stop_natif=natif), T.scenario(T.LIGNES_CYCLE + [(2.0, 2.2, 1.9, 2.1)]), J[:5])
            for r in res:
                self.assertPropre(po.rapport(PARAMS_REEL, r))
                for n in po.composer_notifications(r):
                    self.assertLess(len(n["push"]), 200)
                    self.assertNotIn("€", n["push"])


class TestIndicateursReel(unittest.TestCase):
    """Les mesures du réel sur un état construit à la main, chaque chiffre vérifié à part (des mesures, jamais des jugements)."""

    def setUp(self):
        base, _ = decider(etat_reel(), "VERSEMENT", J[0], montant=1500.0)                         # 10 000 € de départ + 1 500 € versés
        limite = 100.0 * (1 - po.TOLERANCE_PRIX_PCT)
        positions = (
            position_de("A", unites=10, dernier=101.37, stop_natif=None),                                            # en place, stop natif absent
            position_de("B", unites=5, dernier=99.12, stop_natif=90.0),                                              # en place, stop natif trop bas
            position_de("C", unites=0, dernier=94.5, stop_natif=None, a_confirmer=[sortie_a_confirmer(3), sortie_a_confirmer(2, 94.0)]),  # tout est signalé
            position_de("D", entree=110.0, stop=100.0, unites=4, dernier=110.0, stop_natif=limite),                  # pile à la tolérance : pas en retard
            position_de("E", entree=110.0, stop=100.0, unites=4, dernier=110.0, stop_natif=99.95),                   # dans la tolérance
            position_de("F", unites=6, dernier=100.0, a_confirmer=[sortie_a_confirmer(4, 96.0)]))                    # stop natif posé, 4 titres à vendre
        etat = T.avec_positions(copy.deepcopy(base), *positions)
        self.etat = T.reseller(etat, reel__execution={"entrees": {"n": 4, "somme_ecart_r": 0.8}, "sorties": {"n": 2, "somme_ecart_r": -0.5},
                                                      "ecarts": []}, reel__sorties_hors_signal=3)
        self.assertEqual(po.verifier_etat(self.etat), {"ok": True, "erreurs": []})
        self.valeur = 11500 - (1000 + 500 + 0 + 440 + 440 + 600) + 10 * 101.37 + 5 * 99.12 + 5 * 94.5 + 4 * 110.0 + 4 * 110.0 + 10 * 100.0

    def mesures(self, etat=None, p=None):
        return po.indicateurs_reel(self.etat if etat is None else etat, p or PARAMS_REEL)

    def test_stops_natifs_seulement_sur_les_titres_en_place(self):
        self.assertEqual(self.mesures()["stops_natifs"], {"absents": 1, "en_retard": 1})        # A absent, B en retard ; C n'a plus rien en place

    def test_confirmations_attendues_comptent_les_sorties_signalees(self):
        self.assertEqual(self.mesures()["confirmations_attendues"], {"ventes": 3})              # 3 sorties (ni 9 titres, ni 2 positions)

    def test_ecarts_d_execution_moyens(self):
        self.assertEqual(self.mesures()["execution"], {"entrees": 4, "ecart_entree_moyen_r": 0.2, "sorties": 2, "ecart_sortie_moyen_r": -0.25,
                                                        "sorties_hors_signal": 3})
        etat = T.reseller(self.etat, reel__execution={"entrees": {"n": 3, "somme_ecart_r": 0.6}, "sorties": {"n": 0, "somme_ecart_r": 0.0}, "ecarts": []})
        self.assertEqual(self.mesures(etat)["execution"], {"entrees": 3, "ecart_entree_moyen_r": 0.2, "sorties": 0, "ecart_sortie_moyen_r": None,
                                                            "sorties_hors_signal": 3})

    def test_le_rapport_ne_demande_un_stop_que_pour_les_titres_que_le_plan_garde(self):
        """Mêmes positions que les compteurs : A sans stop natif, B sous le stop requis ; C n'a plus rien en place (tout est signalé), D est
        pile à la tolérance, E dans la tolérance, F a son stop (4 titres signalés sur 10 n'y changent rien)."""
        a_confirmer = rapport_reel_de(self.etat)["a_confirmer"]
        self.assertEqual(a_confirmer[0], "**À confirmer** (ce que le moteur attend de vous)")
        stops = [x for x in a_confirmer if x.startswith("- STOP")]
        self.assertEqual(stops, ["- STOP A (PO-A) : aucun stop natif confirmé ; poser l'ordre à 95,00 € puis CONFIRMER_STOP.",
                                 "- STOP B (PO-B) : stop natif à 90,00 €, stop requis 95,00 € ; relever puis CONFIRMER_STOP."])
        stops_natifs = self.mesures()["stops_natifs"]
        self.assertEqual(len(stops), stops_natifs["absents"] + stops_natifs["en_retard"])           # le rapport dit la même chose que les compteurs
        ventes = [x for x in a_confirmer if x.startswith("- VENTE")]
        self.assertEqual([x.split(" : ")[0] for x in ventes], ["- VENTE C (PO-C)", "- VENTE C (PO-C)", "- VENTE F (PO-F)"])
        self.assertEqual(len(a_confirmer), 1 + len(ventes) + len(stops))
        self.assertNotIn("Rien à confirmer.", a_confirmer)

    def test_un_seul_titre_en_place_demande_encore_son_stop(self):
        etat = T.avec_positions(etat_reel(), position_de("G", unites=1, stop_natif=None),
                                position_de("H", unites=1, stop_natif=None, a_confirmer=[sortie_a_confirmer(2)]),      # 1 titre gardé, 2 signalés
                                position_de("I", unites=0, stop_natif=None, a_confirmer=[sortie_a_confirmer(3)]))      # plus rien de gardé
        rapport = rapport_reel_de(etat)
        stops = [x.split(" : ")[0] for x in rapport["a_confirmer"] if x.startswith("- STOP")]
        self.assertEqual(stops, ["- STOP G (PO-G)", "- STOP H (PO-H)"])
        self.assertEqual(po.indicateurs_reel(etat, PARAMS_REEL)["stops_natifs"], {"absents": 2, "en_retard": 0})
        self.assertEqual([x.split(" : ")[0] for x in rapport["ordres"]], ["- G", "- H"])                 # I n'a plus rien à garder : aucun ordre

    def test_le_rapport_liste_les_ordres_a_avoir_en_place(self):
        ordres = rapport_reel_de(self.etat)["ordres"]
        self.assertEqual([x.split(" : ")[0] for x in ordres], ["- A", "- B", "- D", "- E", "- F"])       # C : tout est signalé à la vente, aucun ordre à garder
        self.assertEqual(ordres[0], "- A : 10 titre(s) détenu(s), stop natif à 95,00 € ; vente de 5 titre(s) à 110,00 € (TP1)")
        self.assertEqual(ordres[4], "- F : 10 titre(s) détenu(s), stop natif à 95,00 € ; vente de 3 titre(s) à 110,00 € (TP1)")
        planifiee = {"raison": "THESE_INVALIDEE", "depuis": "2026-12-04"}
        etat = T.avec_positions(etat_reel(), position_de("A", ordre_sortie=planifiee), position_de("B"), position_de("C", tp1_pris=True),
                                position_de("D", tp1_pris=True, ordre_sortie=planifiee))
        self.assertEqual(rapport_reel_de(etat)["ordres"], [
            "- A : 10 titre(s) détenu(s), stop natif à 95,00 € ; vente de 5 titre(s) à 110,00 € (TP1) ; **vendre tout à l'ouverture** (THESE_INVALIDEE)",
            "- B : 10 titre(s) détenu(s), stop natif à 95,00 € ; vente de 5 titre(s) à 110,00 € (TP1)",
            "- C : 10 titre(s) détenu(s), stop natif à 95,00 €",                                      # objectif déjà pris : plus d'ordre de vente
            "- D : 10 titre(s) détenu(s), stop natif à 95,00 € ; **vendre tout à l'ouverture** (THESE_INVALIDEE)"])

    def test_valeur_de_la_poche_et_apports_nets(self):
        pl = self.mesures()["plafond"]
        self.assertEqual((pl["eur"], pl["poche_eur"], pl["apports_nets_eur"]), (20000, round(self.valeur, 2), 11500.0))
        self.assertNotEqual(pl["poche_eur"], round(pl["poche_eur"]))                            # les centimes ne sont pas arrondis à l'euro
        self.assertAlmostEqual(po.equity(self.etat), self.valeur, places=6)

    def test_plafond_depasse_par_la_valeur_ou_par_les_apports(self):
        self.assertFalse(self.mesures()["plafond"]["depasse"])                                  # 12 381,80 € de valeur, 11 500 € d'apports, plafond 20 000 €
        self.assertTrue(self.mesures(p=params_reel(reel__plafond_poche_eur=12000))["plafond"]["depasse"])       # la valeur dépasse
        self.assertFalse(self.mesures(p=params_reel(reel__plafond_poche_eur=12500))["plafond"]["depasse"])
        perdu = T.reseller(self.etat, capital__cash=5000.0)                                     # la poche a perdu : valeur 8 861,80 € < apports 11 500 €
        self.assertLess(po.equity(perdu), 11500.0)
        self.assertTrue(self.mesures(perdu, params_reel(reel__plafond_poche_eur=11000))["plafond"]["depasse"])    # les apports dépassent encore
        self.assertFalse(self.mesures(perdu, params_reel(reel__plafond_poche_eur=11500))["plafond"]["depasse"])

    def test_sans_plafond_aucun_depassement(self):
        sans = {k: v for k, v in PARAMS_REEL.items() if k != "reel"}
        pl = po.indicateurs_reel(self.etat, sans)["plafond"]
        self.assertEqual((pl["eur"], pl["depasse"]), (None, False))

    def test_les_indicateurs_du_reel_ne_sont_pas_dans_ceux_du_papier(self):
        self.assertIn("reel", po.indicateurs(self.etat, PARAMS_REEL, {"disponible": False}, J[0]))
        self.assertNotIn("reel", po.indicateurs(po.etat_vide(T.PARAMS), T.PARAMS, {"disponible": False}, J[0]))


class TestOrdresReel(unittest.TestCase):
    def test_positions_et_confirmations(self):
        res = derouler_reel(position_ouverte(), SERIES_CYCLE, J[:2])[1][-1]
        pos = res["ordres"]["positions"][0]
        self.assertEqual((pos["id"], pos["cle"], pos["unites"], pos["stop_natif"], pos["stop"], pos["tp1"], pos["vente_a_l_ouverture"]),
                         (PID, "A", 23, 83.22, STOP_J2, None, None))
        self.assertEqual(pos["a_confirmer"], [{"seance": "2026-12-08", "raison": "TP1", "unites": 11, "prix": round(TP1, 6)}])
        self.assertEqual(pos["unites"], po.unites_detenues(res["etat"]["positions"][PID]))
        self.assertAlmostEqual(pos["r_latent"], (res["etat"]["positions"][PID]["dernier_cours"] - OUVERTURE_J1) / R_UNIT, places=3)

    def test_le_papier_n_a_ni_stop_natif_ni_confirmation(self):
        res = po.evaluer(T.PARAMS, T.etat_a_fin(T.PROP_A), T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",)))
        pos = res["ordres"]["positions"][0]
        self.assertNotIn("stop_natif", pos)
        self.assertNotIn("a_confirmer", pos)
        self.assertEqual(sorted(res["ordres"]), ["achats", "positions"])

    def test_objectif_a_poser_tant_qu_il_n_est_pas_pris(self):
        res = evaluer(position_ouverte(), SERIES_CYCLE, J[0])
        pos = res["ordres"]["positions"][0]
        self.assertEqual(pos["tp1"]["unites"], 11)
        self.assertAlmostEqual(pos["tp1"]["prix"], TP1, places=6)

    def test_les_achats_en_attente_apres_la_fenetre_ne_sont_plus_des_ordres(self):
        etat = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])["etat"]
        res = evaluer(etat, SERIES_CYCLE, J[1])
        self.assertEqual(res["ordres"]["achats"], [])
        paper = po.evaluer(T.PARAMS, T.etat_a_fin(T.PROP_A), T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",)))
        self.assertEqual(paper["ordres"]["achats"], [])                                              # papier : exécutée à l'ouverture, plus d'ordre


    def test_le_papier_ne_filtre_pas_ses_propositions_sur_la_derniere_seance(self):
        papier = T.reseller(T.etat_a_fin(T.PROP_A), derniere_seance="2026-12-09")                    # la fenêtre (7 et 8 décembre) est passée
        o = po.ordres_actifs(papier)
        self.assertEqual([a["id"] for a in o["achats"]], list(papier["propositions"]))
        self.assertEqual((len(o["achats"]), sorted(o)), (1, ["achats", "positions"]))
        self.assertEqual(po.ordres_actifs(T.reseller(ETAT_PROP, derniere_seance="2026-12-09"))["achats"], [])      # le réel, lui, les retire

    def test_achats_a_passer_et_a_confirmer_selon_la_fenetre_de_la_proposition(self):
        for fin, a_passer, a_confirmer in (("2026-12-04", True, False),      # avant la fenêtre : l'ordre se prépare, rien à confirmer
                                           ("2026-12-07", True, True),       # premier jour
                                           ("2026-12-08", False, True),      # dernier jour : plus d'ordre pour la suite, un achat de ce jour se confirme encore
                                           ("2026-12-09", False, False)):    # fenêtre passée
            o = po.ordres_actifs(T.reseller(ETAT_PROP, derniere_seance=fin))
            self.assertEqual(([a["id"] for a in o["achats"]], [a["id"] for a in o["a_confirmer"]["achats"]]),
                             ([PID] if a_passer else [], [PID] if a_confirmer else []), fin)


class TestNotificationsReel(unittest.TestCase):
    C = "2026-12-08T17:00:00+00:00"

    def ev(self, type_, cle="A", detail="x", **donnees):
        return po._evenement("2026-12-08", type_, cle, detail, donnees, self.C)

    def test_chaque_type_du_reel_a_son_texte(self):
        self.assertEqual(T.EVENEMENTS_DU_REEL, {"ENTREE_A_CONFIRMER", "ENTREE_NON_CONFIRMEE", "SORTIE_A_CONFIRMER", "CONFIRMATION_ATTENDUE",
                                                "STOP_NATIF_ABSENT", "STOP_A_RELEVER"})
        self.assertTrue(T.EVENEMENTS_DU_REEL <= po.EVENEMENTS_NOTIFIES)
        cas = {"ENTREE_A_CONFIRMER": self.ev("ENTREE_A_CONFIRMER", id="PO-x"), "ENTREE_NON_CONFIRMEE": self.ev("ENTREE_NON_CONFIRMEE", id="PO-x"),
               "SORTIE_A_CONFIRMER": self.ev("SORTIE_A_CONFIRMER", raison="TP1", unites=11, prix=88.7, id="PO-x"),
               "CONFIRMATION_ATTENDUE": self.ev("CONFIRMATION_ATTENDUE", raison="TP1", unites=11, depuis="2026-12-08", id="PO-x"),
               "STOP_NATIF_ABSENT": self.ev("STOP_NATIF_ABSENT", id="PO-x", stop=83.22, violation=False),
               "STOP_A_RELEVER": self.ev("STOP_A_RELEVER", id="PO-x", natif=83.22, requis=86.0)}
        self.assertEqual(set(cas), T.EVENEMENTS_DU_REEL)
        for type_, ev in cas.items():
            self.assertTrue(ev["notifier"], type_)
            self.assertIn(type_, po.LIBELLES_EVENEMENTS)
            push, message = po._texte_notification(ev, True)
            self.assertLess(len(f"[{ev['id']}] " + push), 200, type_)
            self.assertNotIn("€", push, type_)
            self.assertNotIn("None", push + message, type_)
            self.assertTrue(message.startswith(f"**PO · {po.LIBELLES_EVENEMENTS[type_]} · A** (séance du 08/12/2026, réf. {ev['id']})"), type_)
            self.assertTrue(message.endswith("*Ce programme ne passe aucun ordre : les ordres et leur confirmation sont les vôtres. Analyse, pas conseil réglementé.*"))

    def test_textes_precis(self):
        push, msg = po._texte_notification(self.ev("ENTREE_A_CONFIRMER", detail="23 titre(s)", id="PO-x"), True)
        self.assertEqual(push, "PO A : achat à confirmer s'il a été exécuté ; sinon l'ordre reste actif jusqu'à son terme.")
        self.assertIn("`decision --type CONFIRMER_ACHAT --id PO-x`", msg)
        push, msg = po._texte_notification(self.ev("ENTREE_NON_CONFIRMEE", id="PO-x"), True)
        self.assertEqual(push, "PO A : proposition expirée sans confirmation ; retirer l'ordre d'achat s'il est encore actif.")
        self.assertIn("Un achat exécuté et non confirmé n'est pas suivi par le moteur (ni stop, ni sortie, ni R).", msg)
        push, msg = po._texte_notification(self.ev("SORTIE_A_CONFIRMER", raison="STOP", id="PO-x"), True)
        self.assertEqual(push, "PO A : vente à confirmer (STOP). Voir le rapport.")
        self.assertIn("`decision --type CONFIRMER_VENTE --id PO-x`", msg)
        self.assertIn("`SORTIE_NON_EXECUTEE` (violation)", msg)
        push, msg = po._texte_notification(self.ev("CONFIRMATION_ATTENDUE", depuis="2026-12-04", id="PO-x"), True)
        self.assertEqual(push, "PO A : vente signalée le 04/12, toujours sans confirmation.")
        push, msg = po._texte_notification(self.ev("STOP_NATIF_ABSENT", id="PO-x", violation=True), True)
        self.assertEqual(push, "PO A : aucun stop natif confirmé : violation enregistrée.")
        push, msg = po._texte_notification(self.ev("STOP_NATIF_ABSENT", id="PO-x", violation=False), True)
        self.assertEqual(push, "PO A : aucun stop natif confirmé ; à poser avant l'ouverture.")
        self.assertIn("`decision --type CONFIRMER_STOP --id PO-x --niveau …`", msg)
        push, msg = po._texte_notification(self.ev("STOP_A_RELEVER", id="PO-x"), True)
        self.assertEqual(push, "PO A : stop natif à relever chez le courtier.")
        self.assertIn("Une alerte, pas une violation.", msg)

    def test_la_sortie_decidee_se_dit_autrement_en_reel(self):
        ev = self.ev("SORTIE_PLANIFIEE", detail="REVUE")
        self.assertEqual(po._texte_notification(ev, True)[0], "PO A : sortie décidée, à passer pour la prochaine ouverture.")
        self.assertEqual(po._texte_notification(ev, False)[0], "PO A : sortie décidée, exécutée à la prochaine ouverture.")

    def test_les_pieds_de_page_different(self):
        ev = self.ev("ENTREE_ANNULEE", detail="ANNULEE_ECART")
        self.assertTrue(po._texte_notification(ev, False)[1].endswith("*Aucun ordre n'a été passé. Simulation. Analyse, pas conseil réglementé.*"))
        self.assertTrue(po._texte_notification(ev, True)[1].endswith("*Ce programme ne passe aucun ordre : les ordres et leur confirmation sont les vôtres. "
                                                                    "Analyse, pas conseil réglementé.*"))

    def test_le_texte_depend_du_mode_de_la_poche(self):
        res = evaluer(ETAT_PROP, SERIES_CYCLE, J[0])
        n = po.composer_notifications(res)
        self.assertEqual(len(n), 1)
        self.assertTrue(n[0]["push"].startswith(f"[{res['a_envoyer'][0]['id']}] PO A : achat à confirmer"))
        self.assertTrue(n[0]["message"].endswith("Analyse, pas conseil réglementé.*"))
        self.assertNotIn("Simulation", n[0]["message"])
        paper = po.composer_notifications(po.evaluer(T.PARAMS, T.etat_a_fin(T.PROP_A), T.collecte_a(J[0], SERIES_CYCLE, tenus=("A",))))
        self.assertIn("achat simulé exécuté", paper[0]["push"])
        self.assertIn("Simulation", paper[0]["message"])
        self.assertNotIn("(Phase 5)", paper[0]["message"])
        self.assertIn("Simulation : rien à reproduire chez le courtier", paper[0]["message"])
        self.assertTrue(paper[0]["message"].endswith("*Aucun ordre n'a été passé. Simulation. Analyse, pas conseil réglementé.*"))

    def test_un_evenement_d_une_seance_rejouee_en_rattrapage_est_date(self):
        ancien = po._evenement("2026-12-07", "SORTIE_A_CONFIRMER", "A", "x", {"raison": "TP1", "id": "PO-x"}, self.C)
        du_jour = self.ev("STOP_A_RELEVER", id="PO-y")                                               # séance du 08/12, la séance traitée
        res = {"mode": {"seance_cible": "2026-12-08"}, "mode_poche": "reel", "a_envoyer": [ancien, du_jour]}
        n = po.composer_notifications(res)
        self.assertEqual([x["id"] for x in n], [ancien["id"], du_jour["id"]])
        self.assertEqual(n[0]["push"], f"[{ancien['id']}] (07/12/2026) PO A : vente à confirmer (TP1). Voir le rapport.")
        self.assertEqual(n[1]["push"], f"[{du_jour['id']}] PO A : stop natif à relever chez le courtier.")

    def test_notification_d_une_proposition_enregistree(self):
        rec = ETAT_PROP["propositions"][PID]
        n = po.notification_proposition(rec, True)
        self.assertEqual(n["id"], PID)
        self.assertEqual(n["push"], f"[{PID}] PO A : proposition d'achat enregistrée, ordre à placer avant l'ouverture du 07/12. Voir le dossier.")
        self.assertIn("valable jusqu'au 08/12 inclus.", n["message"])
        self.assertTrue(n["message"].endswith("*Ce programme ne passe aucun ordre : l'ordre et sa confirmation (CONFIRMER_ACHAT) sont les vôtres. "
                                              "Analyse, pas conseil réglementé.*"))
        p = po.notification_proposition(rec, False)
        self.assertIn("proposition d'achat enregistrée (simulation), ordre à placer", p["push"])
        self.assertTrue(p["message"].endswith("*Aucun ordre n'a été passé. Simulation. Analyse, pas conseil réglementé.*"))

    def test_dossier_enregistre_en_reel(self):
        dossier = T.dossier_de()
        cp = T.contre_passe_de(dossier)
        res = po.enregistrer_dossier(PARAMS_REEL, etat_reel(), T.COLLECTE, dossier, cp)
        self.assertIsNotNone(res["enregistree"], res["verification"])
        texte = po.rendre_dossier(PARAMS_REEL, res["verification"], dossier, cp)
        self.assertIn(po.LIBELLES_ISSUES_REEL["ENREGISTREE"], texte)
        self.assertIn("ENREGISTRÉE (ordre d'achat à passer par vous ; à confirmer une fois exécuté)", texte)
        self.assertTrue(texte.endswith("*Analyse, pas conseil réglementé. Le code n'a passé aucun ordre ni ouvert aucun lien : les ordres sont les vôtres.*"))
        papier = po.enregistrer_dossier(T.PARAMS, T.etat_a_fin(), T.COLLECTE, dossier, cp)
        texte_papier = po.rendre_dossier(T.PARAMS, papier["verification"], dossier, cp)
        self.assertIn(po.LIBELLES_ISSUES["ENREGISTREE"], texte_papier)
        self.assertTrue(texte_papier.endswith("*Simulation. Analyse, pas conseil réglementé. Le code n'a passé aucun ordre ni ouvert aucun lien.*"))


# ═════════════════════════════ Commandes du mode réel (processus de bout en bout) ═════════════════════════════

class TestCommandesReel(T._AideCommandes, unittest.TestCase):
    """Les commandes comme l'agent les lance : fichiers JSON en entrée, fichiers et code de sortie en retour."""

    def setUp(self):
        super().setUp()
        self.sortie = os.path.join(self.d, "sortie")
        self.etat = os.path.join(self.sortie, "etat_poche.json")
        self.papier, self.rapport = etat_papier_abouti(), rapport_retrotest()
        self.f_papier = self.ecrire("papier.json", self.papier)
        self.f_rapport = self.ecrire("rapport.json", self.rapport)
        self.definir_params(self.papier, self.rapport)

    def ecrire(self, nom, doc):
        chemin = os.path.join(self.d, nom)
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        return chemin

    def definir_params(self, papier, rapport, **modifs):
        """Paramètres réels dont la décision désigne ce papier et ce rapport ; ils remplacent les paramètres papier du parent."""
        self.prives = prives_reel(reel__decision={**DECISION, "etat_papier": papier["empreinte"], "retrotest": C.empreinte(rapport)}, **modifs)
        self.ecrire("params.json", self.prives)
        self.h_params = C.empreinte(self.prives)

    def fichier(self, nom):
        return os.path.join(self.sortie, nom)

    def passage(self, attendu=0, seance="2026-12-04", **surcharge):
        code, out = self.lancer("passage-reel", *self.communs(etat=False, **surcharge), "--etat-papier", self.f_papier,
                                "--retrotest", self.f_rapport, "--seance", seance, "--sortie", self.sortie)
        self.assertEqual(code, attendu, out)
        return json.loads(out)

    def enregistrer(self):
        code, out = self.lancer("enregistrer-proposition", *self.communs(), "--collecte", self.collecte, "--dossier", self.dossier,
                                "--contre-passe", self.contre_passe, "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def collecte_du(self, d, **kw):
        return self.ecrire(f"collecte_{d.isoformat()}.json", T.collecte_a(d, SERIES_CYCLE, **kw))

    def evaluer(self, d, attendu=0, **kw):
        code, out = self.lancer("evaluer", *self.communs(), "--collecte", self.collecte_du(d, **kw), "--sortie", self.sortie)
        self.assertEqual(code, attendu, out)
        return json.loads(out)

    def decision(self, type_, date, attendu=0, **options):
        argv = ["decision", *self.communs(), "--type", type_, "--date", date, "--sortie", self.sortie]
        for nom, valeur in options.items():
            argv += ["--" + nom.replace("_", "-"), str(valeur)]
        code, out = self.lancer(*argv)
        self.assertEqual(code, attendu, out)
        return json.loads(out)

    def pret(self):
        """Réel activé et proposition enregistrée à la clôture du 04/12 ; renvoie l'identifiant de la proposition."""
        self.passage()
        return self.enregistrer()["id"]

    def acheter(self, pid, date="2026-12-07", **options):
        return self.decision("CONFIRMER_ACHAT", date, id=pid, **{"unites": 23, "prix": 85.046, "frais": 1, "stop_natif": 83.22, **options})

    # ───────────── activation ─────────────

    def test_empreinte_document(self):
        def empreinte(chemin, *plus):
            code, out = self.lancer("empreinte-document", "--fichier", chemin, "--coeur", T.CHEMIN_COEUR, *plus)
            return code, json.loads(out)
        self.assertEqual(empreinte(self.f_papier), (0, {"empreinte": self.papier["empreinte"]}))
        self.assertEqual(empreinte(self.f_rapport), (0, {"empreinte": C.empreinte(self.rapport)}))
        autre = os.path.join(self.d, "rapport_indente.json")                    # même contenu, autre présentation : même empreinte
        with open(autre, "w", encoding="utf-8") as f:
            json.dump(self.rapport, f, indent=4, sort_keys=True, ensure_ascii=False)
        self.assertEqual(empreinte(autre), (0, {"empreinte": C.empreinte(self.rapport)}))
        self.assertEqual(empreinte(self.f_papier, "--empreinte-coeur", self.h_coeur)[0], 0)
        self.assertEqual(empreinte(self.f_papier, "--empreinte-coeur", "0" * 64)[0], 3)

    def test_empreinte_document_entree_illisible(self):
        for contenu in ("", "pas du json", "{", "[1, 2"):
            chemin = os.path.join(self.d, "illisible.json")
            with open(chemin, "w", encoding="utf-8") as f:
                f.write(contenu)
            code, out = self.lancer("empreinte-document", "--fichier", chemin, "--coeur", T.CHEMIN_COEUR)
            self.assertEqual(code, 5, contenu)
            self.assertIn("illisible", json.loads(out)["erreur"])
        code, out = self.lancer("empreinte-document", "--fichier", os.path.join(self.d, "absent.json"), "--coeur", T.CHEMIN_COEUR)
        self.assertEqual(code, 5)
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = self.lancer("empreinte-document")
        self.assertEqual(code, 2)

    def test_passage_accepte(self):
        r = self.passage()
        self.assertEqual((r["ok"], r["refus"], r["avertissements"]), (True, [], []))
        self.assertEqual(r["empreintes"], {"etat_papier": self.papier["empreinte"], "retrotest": C.empreinte(self.rapport),
                                           "poche_offensive": po._sha_fichier_courant(), "coeur": po._COEUR_EMPREINTE})
        self.assertEqual(sorted(os.listdir(self.sortie)), ["etat_poche.json", "passage_reel.json"])
        self.assertTrue(T.lire(self.etat, "ascii").isascii())
        etat = T.lire_json(self.etat, "ascii")
        self.assertEqual((etat["mode"], etat["version_schema"], etat["derniere_seance"]), ("reel", "0.4.0", "2026-12-04"))
        self.assertEqual((etat["positions"], etat["propositions"], etat["capital"]["cash"]), ({}, {}, 10000.0))
        self.assertEqual(r["empreinte_etat"], etat["empreinte"])
        self.assertEqual(etat["reel"]["origine"]["etat_papier"], self.papier["empreinte"])
        compte_rendu = T.lire_json(self.fichier("passage_reel.json"))
        self.assertEqual(sorted(compte_rendu), ["avertissements", "empreintes", "ok", "refus"])
        self.assertTrue(compte_rendu["ok"])
        code, out = self.lancer("verifier-etat", "--etat", self.etat, "--coeur", T.CHEMIN_COEUR)
        self.assertEqual((code, json.loads(out)), (0, {"ok": True, "erreurs": []}))

    def test_passage_refuse_n_ecrit_aucun_etat(self):
        court = etat_papier_abouti(jours=10)
        self.f_papier = self.ecrire("papier.json", court)
        self.definir_params(court, self.rapport)
        r = self.passage(attendu=1)
        self.assertEqual((r["ok"], [x["code"] for x in r["refus"]], r["empreinte_etat"]), (False, ["PAPIER_TROP_COURT"], None))
        self.assertEqual(os.listdir(self.sortie), ["passage_reel.json"])                # le compte rendu du refus, aucun état
        compte_rendu = T.lire_json(self.fichier("passage_reel.json"))
        self.assertEqual((compte_rendu["ok"], compte_rendu["refus"]), (False, r["refus"]))
        self.assertNotIn("etat", compte_rendu)

    def test_passage_avec_des_parametres_papier_est_refuse(self):
        self.ecrire("params.json", T.PRIVES)
        self.h_params = C.empreinte(T.PRIVES)
        r = self.passage(attendu=1)
        self.assertEqual([x["code"] for x in r["refus"]], ["PARAMS_INVALIDES"])
        self.assertFalse(os.path.exists(self.etat))

    def test_passage_seance_invalide(self):
        for seance in ("20261204", "2026-W49-5", "2026-12-4", "04/12/2026", ""):
            r = self.passage(attendu=1, seance=seance)
            self.assertEqual([x["code"] for x in r["refus"]], ["SEANCE_INVALIDE"], seance)
        self.assertEqual(os.listdir(self.sortie), ["passage_reel.json"])

    def test_passage_n_ecrase_aucun_etat_existant(self):
        """Un second passage dans le même dossier remettrait à plat l'état réel suivi : refusé, l'état reste octet pour octet."""
        self.passage()
        pid = self.enregistrer()["id"]
        self.acheter(pid)
        avant = T.lire(self.etat, "ascii")
        r = self.passage(attendu=1)
        self.assertEqual([x["code"] for x in r["refus"]], ["DESTINATION_OCCUPEE"])
        self.assertIsNone(r["empreinte_etat"])
        self.assertEqual(T.lire(self.etat, "ascii"), avant)
        self.assertEqual(len(json.loads(avant)["positions"]), 1)
        self.assertFalse(T.lire_json(self.fichier("passage_reel.json"))["ok"])
        # le dossier de l'état papier lui-même est protégé de la même façon : l'état papier, preuve du passage, n'est pas détruit
        dossier_papier = os.path.join(self.d, "papier")
        os.makedirs(dossier_papier)
        chemin = os.path.join(dossier_papier, "etat_poche.json")
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(self.papier, f)
        self.f_papier = chemin
        self.sortie = dossier_papier
        self.assertEqual([x["code"] for x in self.passage(attendu=1)["refus"]], ["DESTINATION_OCCUPEE"])
        self.assertEqual(T.lire_json(chemin), self.papier)

    def test_passage_un_refus_du_fond_passe_avant_la_destination(self):
        """Les motifs du fond restent ceux qui s'affichent, même quand la destination est aussi occupée."""
        self.passage()
        court = etat_papier_abouti(jours=10)
        self.f_papier = self.ecrire("papier.json", court)
        self.definir_params(court, self.rapport)
        self.assertEqual([x["code"] for x in self.passage(attendu=1)["refus"]], ["PAPIER_TROP_COURT"])

    def test_passage_empreintes_et_arguments(self):
        r = self.lancer("passage-reel", *self.communs(etat=False, empreinte_params="0" * 64), "--etat-papier", self.f_papier,
                        "--retrotest", self.f_rapport, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r[0], 2)
        self.assertIn("paramètres refusés", json.loads(r[1])["erreur"])
        r = self.lancer("passage-reel", *self.communs(etat=False, empreinte_coeur="0" * 64), "--etat-papier", self.f_papier,
                        "--retrotest", self.f_rapport, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r[0], 3)
        r = self.lancer("passage-reel", *self.communs(etat=False), "--etat-papier", self.f_papier,
                        "--retrotest", os.path.join(self.d, "absent.json"), "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r[0], 5)
        r = self.lancer("passage-reel", *self.communs(etat=False), "--etat-papier", os.path.join(self.d, "absent.json"),
                        "--retrotest", self.f_rapport, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r[0], 5)
        with contextlib.redirect_stderr(io.StringIO()):
            r = self.lancer("passage-reel", *self.communs(etat=False), "--etat-papier", self.f_papier, "--retrotest", self.f_rapport,
                            "--sortie", self.sortie)
        self.assertEqual(r[0], 2)                                                         # la séance de départ est obligatoire
        self.assertFalse(os.path.exists(self.sortie))                                     # aucun de ces refus n'a rien écrit

    def test_etat_initial_est_refuse_en_reel(self):
        code, out = self.lancer("etat-initial", *self.communs(etat=False), "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 2)
        self.assertIn("passage-reel", json.loads(out)["erreur"])
        self.assertFalse(os.path.exists(self.sortie))

    # ───────────── cycle de vie d'une position, en commandes ─────────────

    def test_proposition_enregistree_en_reel(self):
        self.passage()
        r = self.enregistrer()
        self.assertEqual((r["issue"], r["enregistree"], r["etat_modifie"]), ("ENREGISTREE", True, True))
        n = T.lire_json(self.fichier("notification_proposition.json"))
        self.assertEqual(n["id"], r["id"])
        self.assertIn("ordre à placer avant l'ouverture du 07/12", n["push"])
        self.assertIn("(CONFIRMER_ACHAT) sont les vôtres", n["message"])
        self.assertNotIn("simulation", (n["push"] + n["message"]).lower())
        self.assertIn("ENREGISTRÉE (ordre d'achat à passer par vous", T.lire(self.fichier("dossier.md")))
        self.assertEqual(list(T.lire_json(self.etat, "ascii")["propositions"]), [r["id"]])

    def test_evaluation_avant_confirmation_rappelle_ce_qui_est_a_confirmer(self):
        pid = self.pret()
        r = self.evaluer(J[0], tenus=("A",))
        self.assertEqual((r["mode"], r["seances_traitees"], r["positions"], r["propositions"], r["a_envoyer"]),
                         ("OFFICIEL", ["2026-12-07"], 0, 1, 1))
        rapport = T.lire(self.fichier("rapport_poche.md"))
        for fragment in ("**Poche offensive — RÉEL (palier 1)**", "- **1 achat(s) à confirmer**", "**À confirmer**", f"- ACHAT A ({pid})"):
            self.assertIn(fragment, rapport)
        ordres = T.lire_json(self.fichier("ordres.json"))
        self.assertEqual([a["id"] for a in ordres["a_confirmer"]["achats"]], [pid])
        self.assertEqual([(a["id"], a["jusqu_au"]) for a in ordres["achats"]], [(pid, "2026-12-08")])
        self.assertEqual(ordres["positions"], [])
        n = T.lire_json(self.fichier("notifications_poche.json"))
        self.assertEqual(len(n), 1)
        self.assertIn("achat à confirmer s'il a été exécuté", n[0]["push"])
        self.assertIn(f"`decision --type CONFIRMER_ACHAT --id {pid}`", n[0]["message"])
        kpi = T.lire_json(self.fichier("kpi.json"))
        self.assertEqual((kpi["reel"]["palier"]["palier"], kpi["reel"]["palier"]["ok"]), (1, False))
        self.assertFalse(kpi["reel"]["plafond"]["depasse"])

    def test_cycle_complet_en_commandes(self):
        pid = self.pret()
        effets = self.acheter(pid)["effets"]
        self.assertTrue(effets[0].startswith("achat de 23 titre(s) A à 85,05 € confirmé (frais 1,00 €) : position ouverte"), effets)
        self.assertIn("stop natif confirmé à 83,22 €", effets)
        d = T.lire_json(self.fichier("decision.json"))
        self.assertEqual((d["decision"]["type"], d["decision"]["id"], d["decision"]["unites"], d["decision"]["prix"]),
                         ("CONFIRMER_ACHAT", pid, "23", "85.046"))
        r = self.evaluer(J[0], tenus=("A",))                                                # séance 07/12 : position tenue, rien à signaler
        self.assertEqual((r["positions"], r["propositions"], r["a_envoyer"]), (1, 0, 0))
        self.assertNotIn("**Alertes**", T.lire(self.fichier("rapport_poche.md")))
        # 08/12 : objectif TP1 touché en séance → vente à confirmer, stop natif à relever
        r = self.evaluer(J[1], tenus=("A",))
        self.assertEqual((r["evenements_crees"], r["a_envoyer"]), (3, 2))
        rapport = T.lire(self.fichier("rapport_poche.md"))
        for fragment in ("- **1 sortie(s) signalée(s) à confirmer**", "- 1 stop(s) natif(s) sous le stop requis : à relever chez le courtier.",
                         f"- VENTE A ({pid}) : TP1, 11 titre(s), prix attendu 88,70 €"):
            self.assertIn(fragment, rapport)
        types = sorted(n["push"].split(" : ", 1)[1].split(" ")[0] for n in T.lire_json(self.fichier("notifications_poche.json")))
        self.assertEqual(types, ["stop", "vente"])
        ordres = T.lire_json(self.fichier("ordres.json"))["positions"][0]
        self.assertEqual((ordres["unites"], ordres["a_confirmer"][0]["raison"], ordres["a_confirmer"][0]["unites"]), (23, "TP1", 11))
        e = self.decision("CONFIRMER_VENTE", "2026-12-08", id=pid, unites=11, prix=88.698, frais=1)["effets"]
        self.assertEqual(e, ["vente de 11 titre(s) A à 88,70 € confirmée (frais 1,00 €)", "11 titre(s) soldent les sorties signalées"])
        e = self.decision("CONFIRMER_STOP", "2026-12-08", id=pid, niveau=86)["effets"]
        self.assertEqual(e, ["stop natif de A confirmé à 86,00 € (stop requis 86,00 €)"])
        self.evaluer(J[2], tenus=("A",))                                                    # 09/12 : rien
        self.assertEqual(T.lire_json(self.fichier("resultat_poche.json"))["mode"]["mode"], "OFFICIEL")
        # 10/12 : stop relevé touché → vente de la moitié restante à confirmer
        r = self.evaluer(J[3], tenus=("A",))
        self.assertEqual(r["a_envoyer"], 1)
        e = self.decision("CONFIRMER_VENTE", "2026-12-10", id=pid, unites=12, prix=85.99, frais=1)["effets"]
        self.assertEqual(e[0], "vente de 12 titre(s) A à 85,99 € confirmée (frais 1,00 €)")
        etat = T.lire_json(self.etat, "ascii")
        self.assertEqual(etat["positions"], {})                                             # soldée : la position est close
        pnl = 11 * 88.698 + 12 * 85.99 - 23 * 85.046 - 3                                    # oracle indépendant, à partir des saisies
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 + pnl, places=6)
        self.assertEqual(len(etat["journal"]), 1)
        self.assertAlmostEqual(etat["journal"][0]["pnl_eur"], pnl, places=2)
        self.assertAlmostEqual(etat["journal"][0]["R_net"], pnl / (R_UNIT * 23), places=3)
        self.assertEqual((etat["journal"][0]["raison"], etat["journal"][0]["tp1_pris"]), ("STOP", True))
        code, out = self.lancer("verifier-etat", "--etat", self.etat, "--coeur", T.CHEMIN_COEUR)
        self.assertEqual(code, 0, out)
        r = self.evaluer(J[4], tenus=("A",))                                                # le lendemain : plus rien à confirmer ni à placer
        rapport = T.lire(self.fichier("rapport_poche.md"))
        for fragment in ("Rien à confirmer.", "Rien à placer.", "Aucune position.", "| Trades clos | 1 | 1 | 0 |"):
            self.assertIn(fragment, rapport)
        self.assertEqual(T.lire_json(self.fichier("kpi.json"))["global"]["n"], 1)

    def test_les_commandes_de_lecture_acceptent_un_etat_reel_coherent(self):
        """scan, valider-proposition, verifier-proposition et gabarit-contre-passe lisent l'état réel avec les paramètres réels de son passage."""
        self.passage()
        avant = T.lire(self.etat, "ascii")

        def sortie(nom):
            return os.path.join(self.d, nom)
        code, out = self.lancer("scan", *self.communs(), "--collecte", self.collecte, "--sortie", sortie("scan"))
        self.assertEqual((code, json.loads(out)["a_recouper"]), (0, ["A", "E"]), out)
        self.assertEqual(T.lire_json(os.path.join(sortie("scan"), "scan.json"))["verdicts"]["A"]["verdict"], "LONG_OK")
        code, out = self.lancer("valider-proposition", *self.communs(), "--collecte", self.collecte, "--proposition", self.prop,
                                "--sortie", sortie("val"))
        self.assertEqual((code, json.loads(out)["valide"]), (0, True), out)
        code, out = self.lancer("verifier-proposition", *self.communs(), "--collecte", self.collecte, "--dossier", self.dossier,
                                "--contre-passe", self.contre_passe, "--sortie", sortie("ver"))
        self.assertEqual((code, json.loads(out)["issue"]), (0, "ENREGISTRABLE"), out)
        self.assertEqual(sorted(os.listdir(sortie("ver"))), ["dossier.md", "verification.json"])
        code, out = self.lancer("gabarit-contre-passe", *self.communs(), "--collecte", self.collecte, "--dossier", self.dossier,
                                "--sortie", sortie("gab"))
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(os.listdir(sortie("gab"))), ["contre_passe_consignes.json", "contre_passe_gabarit.json"])
        self.assertEqual(T.lire(self.etat, "ascii"), avant)                                          # ces commandes ne lisent que : l'état est intact

    def test_une_vente_hors_signal_se_commande_avec_sa_raison_et_son_motif(self):
        """La raison et le motif passent bien de la ligne de commande à l'état : ils ne sont pas remplacés par les valeurs par défaut."""
        pid = self.pret()
        self.acheter(pid)
        avant = T.lire(self.etat, "ascii")
        vente = dict(id=pid, unites=23, prix=86.5, frais=1)
        self.decision("CONFIRMER_VENTE", "2026-12-07", attendu=1, **vente)                  # sans motif : refus, l'état reste intact
        self.decision("CONFIRMER_VENTE", "2026-12-07", attendu=1, raison="ENVIE", motif="décision écrite", **vente)
        self.assertEqual(T.lire(self.etat, "ascii"), avant)
        e = self.decision("CONFIRMER_VENTE", "2026-12-07", raison="THESE_INVALIDEE", motif="les résultats démentent la thèse du signal",
                          **vente)["effets"]
        self.assertIn("23 titre(s) vendus hors signal (THESE_INVALIDEE) : décision comptée (sorties hors signal : 1)", e)
        etat = T.lire_json(self.etat, "ascii")
        self.assertEqual(etat["positions"], {})
        self.assertEqual(etat["journal"][-1]["raison"], "THESE_INVALIDEE")
        self.assertEqual(etat["reel"]["sorties_hors_signal"], 1)
        self.assertEqual(etat["revues"][-1]["motif"], f"{pid} (THESE_INVALIDEE) : les résultats démentent la thèse du signal")

    def test_une_seance_deja_evaluee_est_un_controle(self):
        pid = self.pret()
        self.acheter(pid)
        self.evaluer(J[0], tenus=("A",))
        avant = T.lire(self.etat, "ascii")
        r = self.evaluer(J[0], tenus=("A",))
        self.assertEqual((r["mode"], r["etat_modifie"], r["a_envoyer"]), ("CONTROLE", False, 0))
        self.assertEqual(T.lire(self.etat, "ascii"), avant)

    def test_une_confirmation_ne_se_rejoue_pas(self):
        pid = self.pret()
        self.acheter(pid)
        avant = T.lire(self.etat, "ascii")
        r = self.decision("CONFIRMER_ACHAT", "2026-12-07", attendu=1, id=pid, unites=23, prix=85.046, frais=1)     # la proposition est consommée
        self.assertIn("non trouvée parmi les propositions en attente", r["refus"])
        self.assertEqual(T.lire(self.etat, "ascii"), avant)

    # ───────────── refus : code 1, motif lisible, état intact ─────────────

    def test_refus_de_decision_laissent_l_etat_intact(self):
        pid = self.pret()
        avant = T.lire(self.etat, "ascii")
        cas = [
            (("CONFIRMER_ACHAT", "2026-12-07", {}), "non trouvée parmi les propositions en attente"),
            (("CONFIRMER_ACHAT", "2026-12-07", {"id": pid}), "unites : nombre entier de titres, 1 au moins"),
            (("CONFIRMER_ACHAT", "2026-12-07", {"id": pid, "unites": "23.5", "prix": "85", "frais": "1"}), "unites : nombre entier de titres"),
            (("CONFIRMER_ACHAT", "2026-12-07", {"id": pid, "unites": "23", "prix": "abc", "frais": "1"}), "prix : prix d'exécution par titre"),
            (("CONFIRMER_ACHAT", "2026-12-07", {"id": pid, "unites": "23", "prix": "85", "frais": "-1"}), "frais : frais réels en euros attendus"),
            (("CONFIRMER_ACHAT", "20261207", {"id": pid, "unites": "23", "prix": "85", "frais": "1"}), "date : AAAA-MM-JJ attendu"),
            (("CONFIRMER_ACHAT", "2026-12-07", {"id": "PO-inconnu", "unites": "23", "prix": "85", "frais": "1"}), "proposition PO-inconnu : non trouvée"),
            (("CONFIRMER_VENTE", "2026-12-07", {"id": pid, "unites": "1", "prix": "85", "frais": "1"}), "non trouvée parmi les positions ouvertes"),
            (("CONFIRMER_STOP", "2026-12-07", {"id": pid, "niveau": "80"}), "non trouvée parmi les positions ouvertes"),
            (("SORTIE_NON_EXECUTEE", "2026-12-07", {"id": pid}), "non trouvée parmi les positions ouvertes"),
            (("PASSER_PALIER", "2026-12-07", {"motif": "Trente trades clos, espérance positive, aucune violation : palier 2."}),
             "mesure du palier non remplie"),
            (("VERSEMENT", "2026-12-07", {"montant": "20000"}), "plafond déclaré"),
        ]
        for (type_, date, options), fragment in cas:
            r = self.decision(type_, date, attendu=1, **options)
            self.assertEqual(list(r), ["refus"], (type_, options))
            self.assertIn(fragment, r["refus"], (type_, options))
            self.assertEqual(T.lire(self.etat, "ascii"), avant, (type_, options))

    def test_types_du_reel_refuses_en_papier(self):
        self.ecrire("params.json", T.PRIVES)
        self.h_params = C.empreinte(T.PRIVES)
        code, out = self.lancer("etat-initial", *self.communs(etat=False), "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        avant = T.lire(self.etat, "ascii")
        for type_, options in (("CONFIRMER_ACHAT", {"id": "PO-x", "unites": 1, "prix": 1, "frais": 0}), ("CONFIRMER_VENTE", {"id": "PO-x", "unites": 1, "prix": 1, "frais": 0}),
                               ("CONFIRMER_STOP", {"id": "PO-x", "niveau": 1}), ("SORTIE_NON_EXECUTEE", {"id": "PO-x"}),
                               ("PASSER_PALIER", {"motif": "x" * 30})):
            r = self.decision(type_, "2026-12-07", attendu=1, **options)
            self.assertIn(f"type {type_} : réservé au mode réel", r["refus"])
        self.assertEqual(T.lire(self.etat, "ascii"), avant)

    def test_type_inconnu_refuse_par_la_ligne_de_commande(self):
        self.passage()
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = self.lancer("decision", *self.communs(), "--type", "ACHETER", "--date", "2026-12-07", "--sortie", self.sortie)
        self.assertEqual(code, 2)

    # ───────────── cohérence entre paramètres et état : code 4 ─────────────

    def test_parametres_et_etat_incoherents_code_4(self):
        self.passage()
        avant = T.lire(self.etat, "ascii")
        papier = os.path.join(self.d, "papier_params.json")
        with open(papier, "w", encoding="utf-8") as f:
            json.dump(T.PRIVES, f)
        communs_papier = ["--params", papier, "--empreinte-params", C.empreinte(T.PRIVES), "--empreinte-coeur", self.h_coeur, "--coeur", T.CHEMIN_COEUR]
        collecte = self.collecte_du(J[0], tenus=())
        sortie = os.path.join(self.d, "autre")
        for argv in (["evaluer", *communs_papier, "--etat", self.etat, "--collecte", collecte, "--sortie", sortie],
                     ["decision", *communs_papier, "--etat", self.etat, "--type", "VERSEMENT", "--date", "2026-12-07", "--montant", "5", "--sortie", sortie],
                     ["enregistrer-proposition", *communs_papier, "--etat", self.etat, "--collecte", self.collecte, "--dossier", self.dossier,
                      "--contre-passe", self.contre_passe, "--sortie", sortie],
                     ["scan", *communs_papier, "--etat", self.etat, "--collecte", collecte, "--sortie", sortie]):
            code, out = self.lancer(*argv)
            self.assertEqual(code, 4, argv[0])
            self.assertIn("mode de l'état (reel) différent de celui des paramètres (papier)", json.loads(out)["details"][0], argv[0])
        self.assertFalse(os.path.exists(sortie))
        self.assertEqual(T.lire(self.etat, "ascii"), avant)

    def test_etat_papier_avec_parametres_reels_code_4(self):
        self.ecrire("params_papier.json", T.PRIVES)
        code, out = self.lancer("etat-initial", "--params", os.path.join(self.d, "params_papier.json"), "--empreinte-params", C.empreinte(T.PRIVES),
                                "--empreinte-coeur", self.h_coeur, "--coeur", T.CHEMIN_COEUR, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        for argv in (["evaluer", "--collecte", self.collecte_du(J[0], tenus=())], ["scan", "--collecte", self.collecte]):
            code, out = self.lancer(argv[0], *self.communs(), *argv[1:], "--sortie", os.path.join(self.d, "autre"))
            self.assertEqual(code, 4, argv[0])
            self.assertIn("mode de l'état (papier) différent de celui des paramètres (reel)", json.loads(out)["details"][0])

    def test_un_palier_ne_change_que_par_la_decision(self):
        """Des paramètres qui annoncent le palier 2 sur un état au palier 1 sont refusés : le palier suit PASSER_PALIER, pas l'inverse."""
        self.passage()
        self.definir_params(self.papier, self.rapport, reel__palier=2, risque__risque_trade_pct=0.0075)
        avant = T.lire(self.etat, "ascii")
        for argv in (["evaluer", "--collecte", self.collecte_du(J[0], tenus=())],
                     ["decision", "--type", "VERSEMENT", "--date", "2026-12-07", "--montant", "5"]):
            code, out = self.lancer(argv[0], *self.communs(), *argv[1:], "--sortie", os.path.join(self.d, "autre"))
            self.assertEqual(code, 4, argv[0])
            self.assertIn("reel.palier des paramètres (2) différent de celui de l'état (1)", json.loads(out)["details"][0])
        self.assertEqual(T.lire(self.etat, "ascii"), avant)

    def test_un_etat_alteré_est_refuse(self):
        self.passage()
        etat = T.lire_json(self.etat, "ascii")
        etat["capital"]["cash"] = 99999.0                                                    # modification à la main : l'empreinte ne correspond plus
        with open(self.etat, "w", encoding="ascii") as f:
            json.dump(etat, f)
        code, out = self.lancer("verifier-etat", "--etat", self.etat, "--coeur", T.CHEMIN_COEUR)
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])
        code, out = self.lancer("decision", *self.communs(), "--type", "VERSEMENT", "--date", "2026-12-07", "--montant", "5", "--sortie", os.path.join(self.d, "autre"))
        self.assertNotEqual(code, 0)

    # ───────────── processus isolé ─────────────

    def test_sous_python_isole_chaine_du_reel(self):
        def py(*argv):
            return subprocess.run([sys.executable, "-I", T.CHEMIN_MODULE, *argv], cwd=self.d, capture_output=True, text=True, timeout=180)
        communs = ["--params", self.params, "--empreinte-params", self.h_params, "--empreinte-coeur", self.h_coeur]
        r = py("empreinte-document", "--fichier", self.f_papier)
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {"empreinte": self.papier["empreinte"]}), r.stderr)
        r = py("passage-reel", *communs, "--etat-papier", self.f_papier, "--retrotest", self.f_rapport, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
        r = py("etat-initial", *communs, "--sortie", os.path.join(self.d, "iso"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = py("enregistrer-proposition", *communs, "--etat", self.etat, "--collecte", self.collecte, "--dossier", self.dossier,
               "--contre-passe", self.contre_passe, "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pid = json.loads(r.stdout)["id"]
        r = py("decision", *communs, "--etat", self.etat, "--type", "CONFIRMER_ACHAT", "--date", "2026-12-07", "--id", pid, "--unites", "23",
               "--prix", "85.046", "--frais", "1", "--stop-natif", "83.22", "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = py("evaluer", *communs, "--etat", self.etat, "--collecte", self.collecte_du(J[0], tenus=("A",)), "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((json.loads(r.stdout)["positions"], json.loads(r.stdout)["origine_etat"]), (1, "COURANT"))
        r = py("decision", *communs, "--etat", self.etat, "--type", "CONFIRMER_VENTE", "--date", "2026-12-07", "--id", pid, "--unites", "99",
               "--prix", "1", "--frais", "0", "--sortie", self.sortie)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        r = py("passage-reel", *communs, "--etat-papier", self.f_papier, "--retrotest", self.f_rapport, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)                              # l'état réel suivi n'est pas remplacé
        self.assertIn("DESTINATION_OCCUPEE", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.d, "__pycache__")))
        self.assertTrue(T.lire(self.etat, "ascii").isascii())


if __name__ == "__main__":
    unittest.main()
