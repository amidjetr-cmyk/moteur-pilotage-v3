#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests de poche_rotation.py (essai n°2) : données synthétiques uniquement, aucun historique réel, aucun réseau."""
import copy
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

import poche_rotation as R

DATES = ["2026-01-28", "2026-01-29", "2026-01-30", "2026-02-02", "2026-02-03", "2026-02-04", "2026-02-05", "2026-02-06"]


def petit(frais=(0.0, 0.0)):
    """Deux valeurs, un indice haussier : B a le meilleur score à la décision du 2026-01-30, achetée à l'ouverture du 2026-02-02."""
    S = {"IDX": {"d": DATES, "o": [100 + k for k in range(8)], "c": [100 + k for k in range(8)]},
         "A": {"d": DATES, "o": [100.0] * 8, "c": [100.0] * 8},
         "B": {"d": DATES, "o": [100, 105, 110, 110, 115, 120, 125, 130], "c": [100, 105, 110, 121, 126, 128, 130, 132]}}
    p = {"schema": R.SCHEMA_PARAMS, "univers": ["A", "B"], "indice": "IDX", "rang_mois": 2, "saut_mois": 0, "lignes": 1, "rang_sortie": 1,
         "moyenne_indice": 3, "frais": {"pct_par_ordre": frais[0], "spread_pct": frais[1]}}
    return {"dates": DATES, "series": S, "empreinte": "x"}, p


def params_ok():
    return R._params_jouet()


class TestScenarioMain(unittest.TestCase):
    def test_execution_a_l_ouverture_suivante_et_solde_final(self):
        d, p = petit()
        s = R.simuler(d, p)
        self.assertEqual(len(s["trades"]), 1)
        t = s["trades"][0]
        self.assertEqual((t["valeur"], t["entree"], t["prix_entree"], t["sortie"], t["fin_fenetre"]), ("B", "2026-02-02", 110.0, "2026-02-06", True))
        self.assertAlmostEqual(t["rendement_net"], 132 / 110 - 1, places=12)
        self.assertAlmostEqual(s["courbe"][-1], 132 / 110, places=12)

    def test_frais_sur_achat_et_vente(self):
        d, p = petit(frais=(0.01, 0.0))
        s = R.simuler(d, p)
        c = 0.01
        q = 1 / (110 * (1 + c))
        self.assertAlmostEqual(s["courbe"][-1], q * 132 * (1 - c), places=12)
        self.assertAlmostEqual(s["trades"][0]["rendement_net"], 132 * (1 - c) / (110 * (1 + c)) - 1, places=12)

    def test_frais_doubles_et_demi_spread(self):
        d, p = petit(frais=(0.007, 0.002))
        self.assertAlmostEqual(R.cout_par_ordre(p), 0.008)
        self.assertAlmostEqual(R.cout_par_ordre(p, 2.0), 0.016)
        self.assertLess(R.simuler(d, p, 2.0)["courbe"][-1], R.simuler(d, p, 1.0)["courbe"][-1])

    def test_exposition_et_indice_expose(self):
        d, p = petit()
        s = R.simuler(d, p)
        self.assertEqual(s["exposition"][0], 0.0)
        self.assertTrue(all(abs(e - 1.0) < 1e-12 for e in s["exposition"][1:]))
        # exposition nulle jusqu'à la séance d'achat, puis 1 : l'indice exposé ne suit l'indice qu'à partir de l'achat
        attendu = 1.0
        ci = d["series"]["IDX"]["c"]
        for i in range(4, 8):
            attendu *= ci[i] / ci[i - 1]
        self.assertAlmostEqual(R.rendement_indice_expose(d, p, s), attendu - 1, places=12)

    def test_indice_sous_sa_moyenne_filtre(self):
        d, p = petit()
        d["series"]["IDX"]["c"] = [105, 104, 90, 91, 92, 93, 94, 95]
        d["series"]["IDX"]["o"] = list(d["series"]["IDX"]["c"])
        self.assertTrue(R.indice_sous_moyenne(d, p, 2))
        o = R.decider(d, p, 2, set())
        self.assertEqual((o["acheter"], o["vendre"], o["filtre"]), ([], [], True))
        o = R.decider(d, p, 2, {"A"})
        self.assertEqual(o["vendre"], ["A"])

    def test_pas_d_ordre_hors_fin_de_mois(self):
        d, p = petit()
        self.assertTrue(R.est_fin_de_mois(DATES, 2))
        self.assertFalse(R.est_fin_de_mois(DATES, 3))
        self.assertFalse(R.est_fin_de_mois(DATES, 7))   # dernière séance : pas de séance suivante

    def test_egalite_departagee_par_ordre_alphabetique(self):
        d, p = petit()
        d["series"]["B"]["c"] = [100.0] * 8
        cl = R.classement(d, p, 2)
        self.assertEqual([c for c, _ in cl], ["A", "B"])

    def test_un_seul_ordre_par_place_libre(self):
        d, p = petit()
        p["lignes"], p["rang_sortie"] = 2, 2
        o = R.decider(d, p, 2, {"A"})
        self.assertEqual((o["acheter"], o["vendre"]), (["B"], []))


class TestMesures(unittest.TestCase):
    def test_stats(self):
        s = R.stats_trades([{"rendement_net": x} for x in (0.1, -0.05, 0.2, 0.0)])
        self.assertEqual(s["n"], 4)
        self.assertAlmostEqual(s["moyenne"], 0.0625)
        self.assertAlmostEqual(s["reussite"], 0.5)
        self.assertIsNotNone(s["t"])
        self.assertIsNone(R.stats_trades([])["moyenne"])
        self.assertIsNone(R.stats_trades([{"rendement_net": 0.1}])["t"])

    def test_fenetres_consecutives(self):
        sim = {"courbe": [1.1, 1.2, 1.2, 1.0, 1.0, 1.1, 1.1, 1.3]}
        f = R.rendements_fenetres(sim)
        self.assertEqual(len(f), 4)
        self.assertAlmostEqual(f[0], 1.2 / 1.0 - 1)
        self.assertAlmostEqual(f[1], 1.0 / 1.2 - 1)
        self.assertAlmostEqual((1 + f[0]) * (1 + f[1]) * (1 + f[2]) * (1 + f[3]), 1.3)

    def test_creux(self):
        self.assertAlmostEqual(R.creux_max([1.0, 1.2, 0.9, 1.5]), 0.9 / 1.2 - 1)
        self.assertEqual(R.creux_max([1.0, 1.1]), 0.0)


class TestVerdict(unittest.TestCase):
    """Cascade du verdict, sur un portefeuille simulé dont on force les mesures."""

    def evaluer_avec(self, trades_n, moyenne, moyenne2, rend, expo, fenetres):
        d, p = petit()
        vraies = (R.simuler, R.rendements_fenetres, R.rendement_indice_expose, R.stats_trades)
        try:
            appel = {"n": 0}

            def sim(donnees, params, m=1.0):
                appel["n"] += 1
                return {"debut": 2, "courbe": [rend + 1.0] * 4, "exposition": [0.5] * 4, "trades": [{"fin_fenetre": False}], "ordres": 2, "decisions_filtre": 0}
            R.simuler = sim
            R.rendements_fenetres = lambda s, k=4: fenetres
            R.rendement_indice_expose = lambda a, b, c: expo

            def stats(trades):
                appel["n"] += 0
                stats.i += 1
                m = {1: moyenne, 2: moyenne2, 3: 0.0}[stats.i]
                return {"n": trades_n, "moyenne": m, "ecart_type": 0.1, "t": 1.0, "reussite": 0.5}
            stats.i = 0
            R.stats_trades = stats
            return R.evaluer(d, p)
        finally:
            R.simuler, R.rendements_fenetres, R.rendement_indice_expose, R.stats_trades = vraies

    def test_non_rejetee(self):
        r = self.evaluer_avec(60, 0.01, 0.005, 0.2, 0.1, [0.1, 0.1, 0.1, -0.1])
        self.assertEqual(r["verdict"], "NON_REJETEE")

    def test_rejetee_esperance(self):
        self.assertEqual(self.evaluer_avec(60, -0.01, 0.005, 0.2, 0.1, [0.1] * 4)["verdict"], "REJETEE")

    def test_rejetee_indice(self):
        r = self.evaluer_avec(60, 0.01, 0.005, 0.05, 0.1, [0.1] * 4)
        self.assertEqual(r["verdict"], "REJETEE")
        self.assertIn("E2_BAT_L_INDICE_EXPOSE", r["motif"])

    def test_non_concluant_robustesse(self):
        self.assertEqual(self.evaluer_avec(60, 0.01, -0.005, 0.2, 0.1, [0.1] * 4)["verdict"], "NON_CONCLUANT")
        self.assertEqual(self.evaluer_avec(60, 0.01, 0.005, 0.2, 0.1, [0.1, 0.1, -0.1, -0.1])["verdict"], "NON_CONCLUANT")

    def test_non_concluant_peu_de_trades(self):
        self.assertEqual(self.evaluer_avec(39, -0.5, -0.5, -0.5, 0.1, [-0.1] * 4)["verdict"], "NON_CONCLUANT")
        self.assertEqual(self.evaluer_avec(40, -0.5, -0.5, -0.5, 0.1, [-0.1] * 4)["verdict"], "REJETEE")


class TestParametres(unittest.TestCase):
    def test_refus(self):
        cas = [lambda q: q.update(lignes=0), lambda q: q.update(rang_sortie=1), lambda q: q.update(extra=1), lambda q: q.pop("indice"),
               lambda q: q["frais"].update(pct_par_ordre=-0.1), lambda q: q["frais"].update(spread_pct=0.5), lambda q: q.update(indice="A"),
               lambda q: q.update(univers=["A", "A"]), lambda q: q.update(rang_mois=True), lambda q: q.update(schema="autre"),
               lambda q: q.update(moyenne_indice=5), lambda q: q.update(lignes=7)]
        for mod in cas:
            q = params_ok()
            mod(q)
            with self.assertRaises(R.ErreurRotation) as c:
                R.controler_params(q)
            self.assertEqual(c.exception.code, 2)

    def test_acceptation(self):
        self.assertIs(R.controler_params(params_ok())["lignes"], 2)

    def test_empreinte_canonique(self):
        a, b = {"x": 1, "y": [1, 2]}, {"y": [1, 2], "x": 1}
        self.assertEqual(R.empreinte_json(a), R.empreinte_json(b))
        self.assertNotEqual(R.empreinte_json(a), R.empreinte_json({"x": 2, "y": [1, 2]}))


class TestDonnees(unittest.TestCase):
    def brut(self):
        return {"schema": R.SCHEMA_DONNEES, "series": {k: {"barres": [[d, v["o"][i], max(v["o"][i], v["c"][i]) + 1, min(v["o"][i], v["c"][i]) - 1, v["c"][i], 10]
                                                              for i, d in enumerate(DATES)]} for k, v in petit()[0]["series"].items()}}

    def test_ok(self):
        d, p = petit()
        r = R.preparer_donnees(self.brut(), p)
        self.assertEqual(r["dates"], DATES)
        self.assertEqual(r["series"]["B"]["c"], d["series"]["B"]["c"])

    def test_refus(self):
        d, p = petit()
        mods = [lambda b: b["series"].pop("B"), lambda b: b["series"]["B"]["barres"][3].__setitem__(4, -1.0),
                lambda b: b["series"]["B"]["barres"][3].__setitem__(0, "2026-01-01"), lambda b: b["series"]["B"]["barres"].pop(),
                lambda b: b["series"]["A"]["barres"][2].__setitem__(2, 1.0), lambda b: b["series"]["A"]["barres"][2].__setitem__(1, True),
                lambda b: b.update(schema="x")]
        for mod in mods:
            b = self.brut()
            mod(b)
            with self.assertRaises(R.ErreurRotation) as c:
                R.preparer_donnees(b, p)
            self.assertIn(c.exception.code, (5, 6))


class TestSansRegardVersAvenir(unittest.TestCase):
    def test_decision_independante_du_futur(self):
        d = R._donnees_jouet()
        p = params_ok()
        i = R.premiere_decision(p) + 30
        while not R.est_fin_de_mois(d["dates"], i):
            i += 1
        d2 = copy.deepcopy(d)
        for cle in d2["series"]:
            for k in range(i + 1, len(d2["dates"])):
                d2["series"][cle]["c"][k] *= 5
        for tenues in (set(), {"C"}, {"A", "F"}):
            self.assertEqual(R.decider(d, p, i, tenues), R.decider(d2, p, i, tenues))
        self.assertEqual(R.classement(d, p, i), R.classement(d2, p, i))

    def test_courbe_passee_independante_du_futur(self):
        d = R._donnees_jouet()
        p = params_ok()
        n = len(d["dates"])
        court = {"dates": d["dates"][:n - 100], "series": {k: {"d": v["d"][:n - 100], "o": v["o"][:n - 100], "c": v["c"][:n - 100]}
                                                          for k, v in d["series"].items()}}
        long, courte = R.simuler(d, p), R.simuler(court, p)
        m = len(courte["courbe"]) - 1                    # la dernière séance du court est soldée : on compare avant
        self.assertEqual(long["courbe"][:m - 1], courte["courbe"][:m - 1])


class TestSurvivants(unittest.TestCase):
    """Cas ajoutés après le test de mutation : vente à l'ouverture, deux lignes, fenêtres de score, égalités."""

    def test_vente_a_l_ouverture_suivante(self):
        # B est achetée le 02-02 ; la décision du 02-04 n'est pas une fin de mois : on force le filtre à la fin de mois suivante
        dates = ["2026-01-28", "2026-01-29", "2026-01-30", "2026-02-02", "2026-02-03", "2026-02-26", "2026-02-27", "2026-03-02", "2026-03-03"]
        idx = [100, 100, 100, 100, 100, 100, 50, 50, 50]
        B = {"d": dates, "o": [100, 105, 110, 110, 115, 120, 125, 70, 75], "c": [100, 105, 110, 121, 126, 128, 100, 72, 76]}
        A = {"d": dates, "o": [100.0] * 9, "c": [100.0] * 9}
        d = {"dates": dates, "series": {"IDX": {"d": dates, "o": idx, "c": idx}, "A": A, "B": B}, "empreinte": "x"}
        p = {"schema": R.SCHEMA_PARAMS, "univers": ["A", "B"], "indice": "IDX", "rang_mois": 2, "saut_mois": 0, "lignes": 1, "rang_sortie": 1,
             "moyenne_indice": 3, "frais": {"pct_par_ordre": 0.0, "spread_pct": 0.0}}
        s = R.simuler(d, p)
        t = s["trades"][0]
        self.assertEqual((t["valeur"], t["entree"], t["sortie"], t["fin_fenetre"]), ("B", "2026-02-02", "2026-03-02", False))
        self.assertEqual((t["prix_entree"], t["prix_sortie"]), (110.0, 70.0))      # vente à l'ouverture suivante, pas à la clôture
        self.assertEqual(s["exposition"][-1], 0.0)

    def test_deux_lignes_poids_egaux(self):
        d, p = petit()
        d["series"]["C"] = {"d": DATES, "o": [100, 104, 108, 108, 109, 110, 111, 112], "c": [100, 104, 108, 110, 111, 112, 113, 114]}
        p["univers"], p["lignes"], p["rang_sortie"] = ["A", "B", "C"], 2, 2
        s = R.simuler(d, p)
        self.assertEqual(sorted(t["valeur"] for t in s["trades"]), ["B", "C"])
        # 1/2 du portefeuille à l'ouverture dans la première valeur, 1/2 dans la seconde (et non tout le liquide)
        q_b, q_c = 0.5 / 110, 0.5 / 108
        self.assertAlmostEqual(s["courbe"][-1], q_b * 132 + q_c * 114, places=12)

    def test_fenetre_du_score(self):
        d, p = petit()
        p["rang_mois"], p["saut_mois"] = 2, 1
        d["series"]["A"]["c"] = [100, 100, 80, 100, 100, 100, 100, 100]     # score(i=3) = c[2]/c[0]-1 = -0.20
        d["series"]["B"]["c"] = [100, 100, 100, 100, 100, 100, 100, 100]
        sc = dict(R.classement(d, p, 3))
        self.assertAlmostEqual(sc["A"], 80 / 100 - 1)
        self.assertAlmostEqual(sc["B"], 0.0)
        p["rang_mois"], p["saut_mois"] = 3, 0
        d["series"]["A"]["c"] = [100, 50, 100, 120, 100, 100, 100, 100]
        self.assertAlmostEqual(dict(R.classement(d, p, 3))["A"], 120 / 100 - 1)

    def test_egalite_a_la_moyenne_n_est_pas_sous_la_moyenne(self):
        d, p = petit()
        d["series"]["IDX"]["c"] = [100.0] * 8
        self.assertFalse(R.indice_sous_moyenne(d, p, 4))
        d["series"]["IDX"]["c"][4] = 99.9
        self.assertTrue(R.indice_sous_moyenne(d, p, 4))

    def test_egalite_au_rendement_de_l_indice_expose_est_un_rejet(self):
        d, p = petit()
        vrais = R.rendement_indice_expose
        try:
            R.rendement_indice_expose = lambda a, b, c: R.simuler(d, p)["courbe"][-1] - 1
            self.assertFalse(R.evaluer(d, p)["criteres"]["E2_BAT_L_INDICE_EXPOSE"])
        finally:
            R.rendement_indice_expose = vrais

    def test_frais_doubles_reellement_appliques(self):
        d = R._donnees_jouet()
        r = R.evaluer(d, params_ok())
        m = r["mesures"]
        self.assertLess(m["trades_frais_doubles"]["moyenne"], m["trades"]["moyenne"])
        self.assertLess(m["trades"]["moyenne"], m["trades_sans_frais"]["moyenne"])

    def test_exposition_d_un_jour_utilise_la_cloture_precedente(self):
        d, p = petit()
        s = {"debut": 2, "courbe": [1.0, 1.0, 1.0, 1.0], "exposition": [0.0, 0.5, 1.0, 0.0]}
        ci = d["series"]["IDX"]["c"]
        attendu = (1 + 0.0 * (ci[3] / ci[2] - 1)) * (1 + 0.5 * (ci[4] / ci[3] - 1)) * (1 + 1.0 * (ci[5] / ci[4] - 1)) - 1
        self.assertAlmostEqual(R.rendement_indice_expose(d, p, s), attendu, places=14)


class TestSurvivantsBis(unittest.TestCase):
    def test_pas_d_achat_quand_toutes_les_places_sont_prises(self):
        d, p = petit()
        o = R.decider(d, p, 2, {"B"})          # une ligne, B détenue et première du classement
        self.assertEqual((o["acheter"], o["vendre"]), ([], []))

    def _scenario_taille(self, b_ouv, b_clo):
        dates = ["2026-01-28", "2026-01-29", "2026-01-30", "2026-02-02", "2026-02-03", "2026-02-26", "2026-02-27", "2026-03-02", "2026-03-03"]
        idx = [100.0 + k for k in range(9)]
        B = {"d": dates, "o": [100, 105, 110, 100, 100, 100, 100, b_ouv, b_ouv], "c": [100, 105, 110, 100, 100, 100, 105, b_clo, 60]}
        A = {"d": dates, "o": [100, 100, 100, 100, 100, 100, 100, 90, 90], "c": [100, 100, 100, 100, 100, 100, 90, 90, 90]}
        C = {"d": dates, "o": [100.0] * 9, "c": [100, 100, 100, 100, 100, 100, 130, 130, 130]}
        d = {"dates": dates, "series": {"IDX": {"d": dates, "o": idx, "c": idx}, "A": A, "B": B, "C": C}, "empreinte": "x"}
        p = {"schema": R.SCHEMA_PARAMS, "univers": ["A", "B", "C"], "indice": "IDX", "rang_mois": 2, "saut_mois": 0, "lignes": 2, "rang_sortie": 2,
             "moyenne_indice": 3, "frais": {"pct_par_ordre": 0.0, "spread_pct": 0.0}}
        return R.simuler(d, p)

    def test_taille_sur_la_valeur_a_l_ouverture(self):
        s = self._scenario_taille(50, 100)
        par_valeur = {t["valeur"]: t for t in s["trades"]}
        self.assertEqual(set(par_valeur), {"A", "B", "C"})
        self.assertEqual((par_valeur["A"]["entree"], par_valeur["A"]["sortie"]), ("2026-02-02", "2026-03-02"))
        self.assertEqual(par_valeur["C"]["entree"], "2026-03-02")
        # A vendue à 90 : liquidités 0,45 ; B valait 0,005 × 50 à l'ouverture : valeur 0,70, taille de C = 0,35 (pas 0,45)
        self.assertAlmostEqual(s["courbe"][-1], 0.10 + 0.005 * 60 + 0.0035 * 130, places=12)

    def test_taille_plafonnee_par_les_liquidites(self):
        s = self._scenario_taille(150, 100)
        # valeur à l'ouverture 0,45 + 0,75 = 1,20 : la moitié (0,60) dépasse les liquidités (0,45), qui plafonnent l'achat de C
        self.assertAlmostEqual(s["courbe"][-1], 0.0 + 0.005 * 60 + 0.0045 * 130, places=12)

    def test_une_valeur_detenue_n_est_pas_rachetee(self):
        d, p = petit()
        p["lignes"], p["rang_sortie"] = 2, 2
        o = R.decider(d, p, 2, {"B"})
        self.assertEqual(o["acheter"], ["A"])

    def test_bornes_des_fenetres_arrondies(self):
        sim = {"courbe": [float(k) for k in range(1, 11)]}
        f = R.rendements_fenetres(sim)       # bornes round(j × 10 / 4) = 0, 2, 5, 8, 10
        for obtenu, attendu in zip(f, (2 / 1, 5 / 2, 8 / 5, 10 / 8)):
            self.assertAlmostEqual(obtenu, attendu - 1)


class TestLigneDeCommande(unittest.TestCase):
    def lancer(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = R.main(args)
        return code, out.getvalue(), err.getvalue()

    def fichiers(self, tmp):
        d, p = R._donnees_jouet(), params_ok()
        brut = {"schema": R.SCHEMA_DONNEES, "series": {k: {"barres": [[dt, v["o"][i], max(v["o"][i], v["c"][i]) + 1, min(v["o"][i], v["c"][i]) - 1, v["c"][i], 10]
                                                                       for i, dt in enumerate(d["dates"])]} for k, v in d["series"].items()}}
        pf, df = os.path.join(tmp, "p.json"), os.path.join(tmp, "d.json")
        with open(pf, "w") as f:
            json.dump(p, f)
        with open(df, "w") as f:
            json.dump(brut, f)
        return pf, df, R.empreinte_json(p), R.empreinte_json(brut)

    def test_selftest_et_version(self):
        code, out, _ = self.lancer(["selftest"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])
        self.assertEqual(self.lancer(["version"])[0], 0)

    def test_un_seul_passage(self):
        with tempfile.TemporaryDirectory() as tmp:
            pf, df, hp, hd = self.fichiers(tmp)
            sortie = os.path.join(tmp, "sortie")
            args = ["executer", "--params", pf, "--empreinte-params", hp, "--donnees", df, "--empreinte-donnees", hd, "--sortie", sortie]
            code, out, _ = self.lancer(args)
            self.assertEqual(code, 0)
            r = json.loads(out)
            self.assertIn(r["verdict"], ("REJETEE", "NON_CONCLUANT", "NON_REJETEE"))
            with open(os.path.join(sortie, "rapport_rotation.json"), encoding="utf-8") as f:
                rapport = json.load(f)
            self.assertEqual(rapport["empreintes"]["params"], hp)
            self.assertTrue(os.path.exists(os.path.join(sortie, "rapport_rotation.md")))
            code, _, err = self.lancer(args)
            self.assertEqual(code, 5)
            self.assertIn("un seul passage", err)

    def test_empreintes_refusees(self):
        with tempfile.TemporaryDirectory() as tmp:
            pf, df, hp, hd = self.fichiers(tmp)
            base = ["executer", "--params", pf, "--donnees", df, "--sortie", os.path.join(tmp, "s")]
            self.assertEqual(self.lancer(base + ["--empreinte-params", "0" * 64])[0], 3)
            self.assertEqual(self.lancer(base + ["--empreinte-params", hp, "--empreinte-donnees", "0" * 64])[0], 3)
            self.assertFalse(os.path.exists(os.path.join(tmp, "s", "rapport_rotation.json")))

    def test_entrees_illisibles(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = ["executer", "--params", os.path.join(tmp, "absent.json"), "--empreinte-params", "0" * 64, "--donnees", os.path.join(tmp, "x"),
                    "--sortie", tmp]
            self.assertEqual(self.lancer(args)[0], 5)

    def test_rendu_lisible(self):
        d, p = petit()
        d["series"]["IDX"]["o"] = d["series"]["IDX"]["c"]
        r = R.evaluer(d, p)
        txt = R.rendre(r)
        self.assertIn("Essai n°2", txt)
        self.assertIn("Limites", txt)
        self.assertIn("E1_ESPERANCE_POSITIVE", txt)


if __name__ == "__main__":
    unittest.main()
