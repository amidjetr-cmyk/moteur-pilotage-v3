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
import os
import subprocess
import sys
import tempfile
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
                     [{"seance": "2026-12-08", "raison": "TP1", "unites": 4}], [sig, 3]]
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
        eff = achat(prix=83.22, stop_natif=None)[1]
        self.assertTrue(any("niveau du stop ou dessous" in x for x in eff))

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
        etat, _ = self.vente(etat, 8, 86.0, date=J[3])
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


if __name__ == "__main__":
    unittest.main()
