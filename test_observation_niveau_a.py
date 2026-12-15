#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests de observation_niveau_a.py sur des données entièrement synthétiques (aucune donnée personnelle).

    python3 -I -m unittest test_observation_niveau_a      (depuis le dossier du dépôt)
    python3 test_observation_niveau_a.py
"""
import copy
import json
import os
import sys
import tempfile
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)

import observation_niveau_a as oa  # noqa: E402

M = oa.charger_moteur(os.path.join(ICI, "moteur_v3.py"))
CFG = oa.fusionner_config(None)

INSTANT = "2026-12-15T05:13:00+00:00"       # séance cible NYSE : lundi 14/12/2026
SEANCE = "2026-12-14"


def params():
    return {
        "instruments": {"AAA": {}, "SPX": {}, "GOOGL": {}, "LLY": {}, "CW8": {"marche": "XPAR"}},
        "regles": {
            "R1": {"type": "seuil_poids", "libelle": "Poids AAA", "instrument": "AAA", "mesure": "poids_aaa",
                   "seuil": 0.04, "rearmement": 0.038, "aggravation": 0.002},
            "R2": {"type": "tranches_drawdown", "libelle": "Réserve", "mesure": "dd_eur_spx", "garde_date": "2026-12-11",
                   "tranches": [{"id": "T1", "seuil": -0.08, "montant": 1000}, {"id": "T2", "seuil": -0.12, "montant": 1000}]},
            "R3": {"type": "tranches_drawdown", "libelle": "Relais", "mesure": "dd_CW8",
                   "tranches": [{"id": "T1", "seuil": -0.15, "montant": 1000}]},
            "R7": {"type": "renfort", "libelle": "Renfort B", "instrument": "GOOGL", "mesure_ratio": "ratio_b",
                   "reference": "cloture_fixe", "ratio_max": 0.95, "garde_date": "2026-12-11"},
            "R8": {"type": "renfort", "libelle": "Renfort C", "instrument": "LLY", "mesure_ratio": "ratio_c",
                   "reference": "plus_haut_52s", "ratio_max": 0.85},
            "R11": {"type": "interdiction", "libelle": "Interdite"},
        },
    }


def cl(d, v, q="VALIDE", ok=True, **extra):
    return {"date": d, "v": v, "q": q, "ok": ok, **extra}


def etat():
    return {
        "marche": {
            "AAA": {"clotures": [cl("2026-12-03", 100.0), cl("2026-12-04", 101.0), cl("2026-12-07", 99.0),
                                 cl("2026-12-08", 100.0), cl("2026-12-09", 98.0, "PROBABLE", False)]},
            "SPX": {"hwm_eur": {"valeur": 7000.0, "complet": False},
                    "clotures": [cl("2026-12-07", 6900.0, eur=6900.0), cl("2026-12-09", 6900.0, eur=6900.0)]},
            "CW8": {"hwm": {"valeur": 100.0, "init_verifie": True},
                    "clotures": [cl("2026-12-04", 97.0), cl("2026-12-07", 96.0)]},
            "GOOGL": {"reference": {"valeur": 100.0}, "clotures": [cl("2026-12-04", 120.0)]},
            "LLY": {"fenetre_max": [{"date": "2026-11-13", "v": 200.0}],
                    "clotures": [cl("2026-12-04", 200.0)]},
        },
        "regles": {
            "R1": {"etat": "ARMEE", "suivi": {"seance": "2026-12-07", "poids": 0.03, "denominateur": 300000.0}},
            "R2": {"etat": "ARMEE/ARMEE", "tranches": [{"id": "T1", "etat": "ARMEE"}, {"id": "T2", "etat": "ARMEE"}]},
            "R3": {"etat": "ARMEE", "tranches": [{"id": "T1", "etat": "ARMEE"}]},
            "R7": {"etat": "EN_ATTENTE"}, "R8": {"etat": "ARMEE"},
        },
    }


def resultat(non_evaluees=("R1", "R2", "R3", "R7", "R8"), evenements=None, mode="RATTRAPAGE"):
    regles = {}
    for rid in ("R1", "R2", "R3", "R7", "R8"):
        regles[rid] = {"regle": rid, "etat": "ARMEE", "evaluee": rid not in non_evaluees,
                       "evenements": [{"type": t} for t in (evenements or {}).get(rid, [])]}
    return {"mode": {"mode": mode, "seance_cible": SEANCE, "maintenant_utc": INSTANT}, "regles": regles}


class Marges(unittest.TestCase):
    def test_couverture_quand_marge_large(self):
        r = oa.observer(M, params(), etat(), resultat(), CFG)
        for rid in ("R1", "R3", "R7", "R8"):
            self.assertEqual(r["regles"][rid]["verdict"], "TENUE_PAR_MARGE", rid)
            self.assertEqual(r["regles"][rid]["categorie"], "COUVERTURE", rid)
        self.assertEqual(r["bilan"]["non_evaluees_strict"], 5)

    def test_r1_hausse_necessaire(self):
        rec = oa.observer(M, params(), etat(), resultat(), CFG)["regles"]["R1"]
        r = 98.0 / 99.0                                   # poids ajusté sur la dernière clôture (09/12 contre 07/12)
        w = 0.03 * r / (1 + 0.03 * (r - 1))
        self.assertAlmostEqual(rec["mouvement_necessaire"], 0.04 * (1 - w) / (w * 0.96) - 1, delta=1e-3)
        self.assertEqual(rec["sens"], "hausse")
        self.assertEqual(rec["derniere_mesure"]["qualite"], "PROBABLE")        # A2 : PROBABLE utilisé

    def test_r2_borne_signalee(self):
        rec = oa.observer(M, params(), etat(), resultat(), CFG)["regles"]["R2"]
        self.assertTrue(any("incomplet" in a for a in rec["avertissements"]))
        self.assertEqual(rec["tranche"], "T1")

    def test_marge_insuffisante(self):
        e = etat()
        e["marche"]["SPX"]["clotures"][-1].update({"v": 6510.0, "eur": 6510.0})     # −7 % : proche de −8 %
        rec = oa.observer(M, params(), e, resultat(), CFG)["regles"]["R2"]
        self.assertEqual(rec["verdict"], "NON_EVALUEE")
        self.assertEqual(rec["categorie"], "NON_COUVERT")
        self.assertIn("marge insuffisante", rec["motif"])

    def test_anciennete_maximale(self):
        e = etat()
        e["marche"]["CW8"]["clotures"] = [cl("2026-11-27", 96.0)]
        rec = oa.observer(M, params(), e, resultat(), CFG)["regles"]["R3"]
        self.assertEqual(rec["verdict"], "NON_EVALUEE")
        self.assertIn("trop ancienne", rec["motif"])

    def test_hors_perimetre_si_deja_franchi(self):
        e = etat()
        e["marche"]["GOOGL"]["clotures"] = [cl("2026-12-04", 90.0)]                  # ratio 0,90 <= 0,95
        rec = oa.observer(M, params(), e, resultat(), CFG)["regles"]["R7"]
        self.assertEqual(rec["verdict"], "HORS_PERIMETRE")

    def test_regle_non_armee_hors_perimetre(self):
        e = etat()
        e["regles"]["R2"]["tranches"] = [{"id": "T1", "etat": "ELIGIBLE"}, {"id": "T2", "etat": "ELIGIBLE"}]
        rec = oa.observer(M, params(), e, resultat(), CFG)["regles"]["R2"]
        self.assertEqual(rec["verdict"], "HORS_PERIMETRE")

    def test_gardes_expirees(self):
        r = oa.observer(M, params(), etat(), resultat(), CFG)
        self.assertEqual(r["gardes_expirees_retirables"], ["R2", "R7"])

    def test_sans_etat(self):
        r = oa.observer(M, params(), None, resultat(), CFG)
        self.assertEqual(r["bilan"]["couvertures"], 0)
        self.assertEqual(r["bilan"]["non_couverts"], 5)


class ContreEpreuve(unittest.TestCase):
    def test_accord(self):
        r = oa.observer(M, params(), etat(), resultat(non_evaluees=()), CFG)
        self.assertEqual(r["regles"]["R1"]["categorie"], "ACCORD")
        self.assertEqual(r["bilan"]["faux_negatifs"], 0)

    def test_faux_negatif(self):
        r = oa.observer(M, params(), etat(), resultat(non_evaluees=(), evenements={"R3": ["ELIGIBLE"]}), CFG)
        self.assertEqual(r["regles"]["R3"]["categorie"], "FAUX_NEGATIF")
        self.assertEqual(r["bilan"]["faux_negatifs"], 1)
        self.assertTrue(r["ligne_rapport"].startswith("ALERTE FAUX NÉGATIF"))

    def test_abstention(self):
        e = etat()
        e["marche"]["SPX"]["clotures"][-1].update({"v": 6510.0, "eur": 6510.0})
        r = oa.observer(M, params(), e, resultat(non_evaluees=()), CFG)
        self.assertEqual(r["regles"]["R2"]["categorie"], "ABSTENTION")


class Bascule(unittest.TestCase):
    def test_cumuls_et_proposition(self):
        c = None
        for i in range(10):
            jour = f"2026-12-{14 + i:02d}"
            c, _ = oa.maj_cumuls(c, {"accords": 2, "couvertures": 1, "faux_negatifs": 0}, jour, "OFFICIEL")
        b = oa.evaluer_bascule(c, CFG)
        self.assertEqual(b["verdict"], "BASCULE_PROPOSABLE")
        self.assertEqual(b["manquants"], [])

    def test_un_faux_negatif_bloque(self):
        c = None
        for i in range(10):
            fn = 1 if i == 3 else 0
            c, _ = oa.maj_cumuls(c, {"accords": 3, "couvertures": 1, "faux_negatifs": fn}, f"2026-12-{14 + i:02d}", "OFFICIEL")
        b = oa.evaluer_bascule(c, CFG)
        self.assertEqual(b["verdict"], "OBSERVATION_EN_COURS")
        self.assertIn("B5", b["manquants"])
        self.assertIn("B2", b["manquants"])

    def test_insuffisant_au_depart(self):
        b = oa.evaluer_bascule(oa.cumuls_vides(), CFG)
        self.assertEqual(b["verdict"], "OBSERVATION_EN_COURS")
        self.assertEqual(set(b["manquants"]), {"B1", "B2", "B3", "B4"})

    def test_relance_meme_seance(self):
        r1 = oa.observer(M, params(), etat(), resultat(), CFG)
        r2 = oa.observer(M, params(), etat(), resultat(), CFG, r1["cumuls"])
        self.assertFalse(r2["seance_nouvelle"])
        self.assertEqual(r2["cumuls"]["seances"], 1)


class LigneDeCommande(unittest.TestCase):
    def test_observer_ne_modifie_rien(self):
        with tempfile.TemporaryDirectory() as d:
            chemins = {}
            for nom, obj in (("params", params()), ("etat", etat()), ("resultat", resultat())):
                chemins[nom] = os.path.join(d, nom + ".json")
                with open(chemins[nom], "w", encoding="utf-8") as f:
                    json.dump(obj, f)
            def lire(c):
                with open(c, "rb") as f:
                    return f.read()
            avant = {n: lire(c) for n, c in chemins.items()}
            sortie = os.path.join(d, "sortie")
            code = oa.main(["observer", "--moteur", os.path.join(ICI, "moteur_v3.py"), "--params", chemins["params"],
                            "--etat", chemins["etat"], "--resultat", chemins["resultat"], "--sortie", sortie])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(os.listdir(sortie)), ["cumuls_a.json", "observation_a.json"])
            for n, c in chemins.items():
                self.assertEqual(lire(c), avant[n], n)
            with open(os.path.join(sortie, "cumuls_a.json"), encoding="ascii") as f:
                cum = json.load(f)
            self.assertEqual(cum["seances"], 1)

    def test_erreur_sans_blocage(self):
        with tempfile.TemporaryDirectory() as d:
            code = oa.main(["observer", "--moteur", os.path.join(ICI, "moteur_v3.py"),
                            "--params", os.path.join(d, "absent.json"), "--resultat", os.path.join(d, "absent.json"),
                            "--sortie", os.path.join(d, "s")])
            self.assertEqual(code, 1)

    def test_selftest(self):
        self.assertTrue(oa.selftest()["ok"])


if __name__ == "__main__":
    unittest.main()
