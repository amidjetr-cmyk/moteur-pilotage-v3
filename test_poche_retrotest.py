#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests publics de poche_retrotest.py : données entièrement synthétiques (graines fixes), aucune donnée personnelle.

    python3 -m unittest -v test_poche_retrotest

Ce qui est vérifié : le chargement de poche_offensive.py par empreinte, les garde-fous de la grille (4 paramètres au plus, 81 combinaisons),
la préparation stricte des données (une ligne douteuse est exclue, un indice douteux arrête), les vues bornées et l'absence de regard vers
l'avenir (changer ou supprimer le futur ne change rien au passé), la boucle de simulation (gel levé après 20 séances, arrêt jamais levé,
solde de fin de fenêtre), les mesures (rendement chaîné, drawdown, indice à la même exposition), les fenêtres du walk-forward et la
sélection sur l'apprentissage seul, chaque critère du verdict à sa frontière, le rapport (jamais « validée »), et la ligne de commande,
y compris sous `python3 -I`.
"""
import contextlib
import copy
import datetime as dt
import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
ICI = os.path.dirname(os.path.abspath(__file__))
CHEMIN_MODULE = os.path.join(ICI, "poche_retrotest.py")
CHEMIN_POCHE = os.path.join(ICI, "poche_offensive.py")
CHEMIN_COEUR = os.path.join(ICI, "moteur_v3.py")

_spec = importlib.util.spec_from_file_location("poche_retrotest_sous_test", CHEMIN_MODULE)
rt = importlib.util.module_from_spec(_spec)
sys.modules["poche_retrotest_sous_test"] = rt
_spec.loader.exec_module(rt)
po, EMPREINTE_POCHE = rt.charger_poche(CHEMIN_POCHE)
po.charger_coeur(CHEMIN_COEUR)
C = po.coeur()
PO_INITIAL = rt._PO


def sha(chemin):
    with open(chemin, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# ───────────────────────────── Jeux de données synthétiques ─────────────────────────────

@functools.lru_cache(maxsize=None)
def _jeu(graine=1, n_seances=800, actions=4, derive_action=(0.0030, 0.0012, 0.0, -0.0015), derive_indice=(0.0006, 0.0003, -0.0004)):
    brut, prives = rt.donnees_synthetiques(graine=graine, n_seances=n_seances, actions=actions, derive_action=derive_action,
                                           derive_indice=derive_indice)
    p = po.charger_params(prives)
    return brut, prives, p, rt.preparer_donnees(brut, p)


def jeu(**kw):
    """(brut, prives, p, donnees) du jeu synthétique. brut, prives et p sont des copies que le test peut modifier ; `donnees` est partagé
    entre les tests : ne pas le modifier (en prendre une copie superficielle avec dict(d, ...))."""
    brut, prives, p, d = _jeu(**kw)
    return copy.deepcopy(brut), copy.deepcopy(prives), copy.deepcopy(p), d


@functools.lru_cache(maxsize=None)
def chrono_du_jeu(**kw):
    brut, prives, p, d = _jeu(**kw)
    return rt.Chronologies(d).pour(p)


GRILLE_2X2 = {"signal.cassure": [40, 55], "sortie.tp1_r": [1.5, 2.0]}


@functools.lru_cache(maxsize=None)
def wf_petit():
    """800 séances, grille 2×2, apprentissage 126, test 63 : 4 fenêtres."""
    brut, prives, p, d = _jeu()
    return rt.walk_forward(d, p, copy.deepcopy(GRILLE_2X2), 126, 63)


@functools.lru_cache(maxsize=None)
def wf_sans_grille():
    brut, prives, p, d = _jeu()
    return rt.walk_forward(d, p, None, 0, 63)


@functools.lru_cache(maxsize=None)
def jeu_tendance():
    """Univers haussier (8 actions, 1500 séances) : le walk-forward y donne NON_REJETEE."""
    return _jeu(graine=3, n_seances=1500, actions=8)


@functools.lru_cache(maxsize=None)
def wf_tendance():
    brut, prives, p, d = jeu_tendance()
    return rt.walk_forward(d, p, copy.deepcopy(GRILLE_2X2), 126, 126)


@functools.lru_cache(maxsize=None)
def jeu_bruit():
    """Marches aléatoires sans dérive (10 actions, 1500 séances) : aucun avantage à trouver."""
    return _jeu(graine=2, n_seances=1500, actions=10, derive_action=(0.0,), derive_indice=(0.0,))


@functools.lru_cache(maxsize=None)
def wf_bruit():
    brut, prives, p, d = jeu_bruit()
    return rt.walk_forward(d, p, None, 0, 63)


def contexte(wf_donnees, grille=None, **plus):
    return {"calcule_le": "2026-12-07T10:00:00Z", "grille": grille,
            "empreintes": {"retrotest": "a" * 64, "poche_offensive": "b" * 64, "coeur": "c" * 64, "params": "d" * 64,
                           "donnees": "e" * 64, "grille": None if grille is None else "f" * 64}, **plus}


@functools.lru_cache(maxsize=None)
def rapport_petit():
    brut, prives, p, d = _jeu()
    return rt.construire_rapport(d, p, wf_petit(), contexte(d, GRILLE_2X2))


def decaler_niveau(serie, k, facteur):
    """Multiplie les prix des barres d'indice ≥ k : un seul saut de niveau (le split non ajusté, en somme)."""
    for b in serie["barres"][k:]:
        for j in (1, 2, 3, 4):
            b[j] = round(b[j] * facteur, 4)


# ───────────────────────────── Doublure de poche_offensive pour la boucle ─────────────────────────────

class FauxPoche:
    """Remplace poche_offensive dans `simuler` : état et évènements sont scriptés (par date), pour tester la boucle seule —
    ordre des décisions, gel levé après 20 séances, arrêt jamais levé, solde de fin de fenêtre, courbe et exposition."""

    def __init__(self, gels=(), arrets=(), clotures=None, evenements=None, equity=None, cash=None, ouvertures=None, refuses=(), codes_refus=None,
                 motifs_ajoutes=None):
        self.gels, self.arrets, self.refuses = set(gels), set(arrets), set(refuses)
        self.codes_refus, self.motifs_ajoutes = codes_refus or {}, motifs_ajoutes or {}
        self.clotures, self.evenements = clotures or {}, evenements or {}
        self.equity_par_date, self.cash_par_date, self.ouvertures = equity or {}, cash or {}, ouvertures or {}
        self.appels, self.ordre = [], 0

    def etat_vide(self, p, seance):
        self.appels.append(("etat_vide", seance))
        return {"compteurs": {"n": 0}, "journal": [], "capital": {"cash": 1000.0}, "disjoncteur": {"niveau": "NORMAL"},
                "arret": {"actif": False, "motifs": []}, "positions": {}, "propositions": {}, "eq": 1000.0}

    def rejouer_seance(self, etat, p, s, series, instant):
        self.appels.append(("rejouer", s, instant))
        if s in self.gels:
            etat["disjoncteur"]["niveau"] = "GEL"
        if s in self.arrets:
            etat["arret"] = {"actif": True, "motifs": ["ARRET_TEST"]}
        if s in self.motifs_ajoutes:
            etat["arret"]["motifs"].append(self.motifs_ajoutes[s])
        for t in self.clotures.get(s, ()):
            etat["compteurs"]["n"] += 1
            etat["journal"].append(dict(t))
        for pid, cle, unites in self.ouvertures.get(s, ()):
            etat["positions"][pid] = {"cle": cle, "unites": unites}
        if s in self.equity_par_date:
            etat["eq"] = self.equity_par_date[s]
        if s in self.cash_par_date:
            etat["capital"]["cash"] = self.cash_par_date[s]
        return [dict(e) for e in self.evenements.get(s, ())]

    def equity(self, etat):
        return etat["eq"]

    def lever_gel(self, etat, s, motif):
        self.appels.append(("lever_gel", s, motif))
        etat["disjoncteur"]["niveau"] = "NORMAL"

    def valider_proposition(self, prop, etat, ctx, p, series):
        self.appels.append(("valider", prop["cle"], ctx["seances"]["XPAR"], prop, ctx))
        return {"valide": prop["cle"] not in self.refuses, "cle": prop["cle"],
                "rejets": [{"code": c} for c in self.codes_refus.get(prop["cle"], ["REFUS_TEST"])]}

    def enregistrer_proposition(self, etat, val, p):
        self.ordre += 1
        etat["propositions"][f"P{self.ordre}"] = {"cle": val["cle"]}
        self.appels.append(("enregistrer", val["cle"]))

    def appliquer_sortie(self, etat, pid, ordre, p):
        self.appels.append(("sortie", pid, ordre))

    def cloturer_si_solde(self, etat, pid, s_fin):
        pos = etat["positions"].pop(pid)
        self.appels.append(("solde", pid, s_fin, pos["unites"]))
        etat["eq"] += 5.0
        return {"id": pid, "cle": pos["cle"], "R_net": 0.5, "raison": "FIN_FENETRE"}

    def appels_de(self, nom):
        return [a for a in self.appels if a[0] == nom]


# ───────────────────────────── Chargement de poche_offensive.py ─────────────────────────────

class TestChargement(unittest.TestCase):
    def setUp(self):
        self._sauve = (rt._PO, rt._PO_EMPREINTE, sys.modules.get("poche_offensive_retrotest"))

    def tearDown(self):
        rt._PO, rt._PO_EMPREINTE = self._sauve[0], self._sauve[1]
        if self._sauve[2] is None:
            sys.modules.pop("poche_offensive_retrotest", None)
        else:
            sys.modules["poche_offensive_retrotest"] = self._sauve[2]

    def ecrire(self, texte):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        chemin = os.path.join(d, "poche_offensive.py")
        with open(chemin, "w", encoding="utf-8") as f:
            f.write(texte)
        return chemin

    def test_charge_avec_la_bonne_empreinte(self):
        mod, h = rt.charger_poche(CHEMIN_POCHE, EMPREINTE_POCHE)
        self.assertEqual(h, sha(CHEMIN_POCHE))
        self.assertEqual(rt.empreinte_poche(), h)
        self.assertIs(rt.poche(), mod)
        self.assertEqual(mod.__file__, CHEMIN_POCHE)
        self.assertTrue(hasattr(mod, "verdict_setup"))

    def test_l_empreinte_annoncee_est_normalisee(self):
        _, h = rt.charger_poche(CHEMIN_POCHE, "  " + EMPREINTE_POCHE.upper() + "\n")
        self.assertEqual(h, EMPREINTE_POCHE)

    def test_mauvaise_empreinte_refusee_et_etat_inchange(self):
        avant = (rt._PO, rt._PO_EMPREINTE)
        with self.assertRaises(rt.ErreurRetrotest) as c:
            rt.charger_poche(CHEMIN_POCHE, "0" * 64)
        self.assertEqual(c.exception.code, 3)
        self.assertIn(EMPREINTE_POCHE, c.exception.message)
        self.assertEqual((rt._PO, rt._PO_EMPREINTE), avant)

    def test_fichier_illisible_code_3(self):
        with self.assertRaises(rt.ErreurRetrotest) as c:
            rt.charger_poche(os.path.join(tempfile.gettempdir(), "absent_" + os.urandom(4).hex(), "poche_offensive.py"))
        self.assertEqual(c.exception.code, 3)
        self.assertIn("illisible", c.exception.message)

    def test_source_inexecutable_code_3_sans_module_residuel(self):
        chemin = self.ecrire("raise RuntimeError('cassé')\n")
        sys.modules.pop("poche_offensive_retrotest", None)
        avant = rt._PO
        with self.assertRaises(rt.ErreurRetrotest) as c:
            rt.charger_poche(chemin)
        self.assertEqual(c.exception.code, 3)
        self.assertIn("inexécutable", c.exception.message)
        self.assertIn("cassé", c.exception.message)
        self.assertNotIn("poche_offensive_retrotest", sys.modules)
        self.assertIs(rt._PO, avant)

    def test_source_inexecutable_restaure_le_module_precedent(self):
        chemin = self.ecrire("x = 1 / 0\n")
        sentinelle = types.ModuleType("poche_offensive_retrotest")
        sys.modules["poche_offensive_retrotest"] = sentinelle
        with self.assertRaises(rt.ErreurRetrotest):
            rt.charger_poche(chemin)
        self.assertIs(sys.modules["poche_offensive_retrotest"], sentinelle)

    def test_erreur_de_syntaxe_aussi_code_3(self):
        chemin = self.ecrire("def (:\n")
        with self.assertRaises(rt.ErreurRetrotest) as c:
            rt.charger_poche(chemin)
        self.assertEqual(c.exception.code, 3)

    def test_chargement_par_defaut_a_cote_du_module(self):
        rt._PO = None
        mod = rt.poche()
        self.assertEqual(mod.__file__, CHEMIN_POCHE)
        self.assertEqual(rt.empreinte_poche(), sha(CHEMIN_POCHE))

    def test_l_empreinte_seule_declenche_le_chargement(self):
        rt._PO, rt._PO_EMPREINTE = None, None
        self.assertEqual(rt.empreinte_poche(), sha(CHEMIN_POCHE))
        self.assertEqual(rt.poche().__file__, CHEMIN_POCHE)

    def test_empreinte_de_ce_fichier(self):
        self.assertEqual(rt.empreinte_de_ce_fichier(), sha(CHEMIN_MODULE))
        self.assertEqual(rt.empreinte_fichier(CHEMIN_COEUR), sha(CHEMIN_COEUR))
        self.assertEqual(rt.sha256_octets(b"abc"), hashlib.sha256(b"abc").hexdigest())

    def test_erreur_porte_son_code_et_ses_details(self):
        e = rt.ErreurRetrotest(6, "message", indice="IDX", motifs=["X"])
        self.assertEqual((e.code, e.message, e.details, str(e)), (6, "message", {"indice": "IDX", "motifs": ["X"]}, "message"))


# ───────────────────────────── Grille ─────────────────────────────

class TestGrille(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()

    def erreurs(self, grille):
        return rt.controle_grille(grille, self.p)

    def test_constantes_du_contrat(self):
        self.assertEqual((rt.PARAMETRES_MAX, rt.VALEURS_MAX, rt.COMBINAISONS_MAX), (4, 5, 81))
        self.assertEqual(rt.PARAMETRES_REGLABLES, ("signal", "stop", "sortie"))
        self.assertEqual(set(rt.PARAMETRES_EXCLUS), {"signal.vix_max", "signal.historique_min", "signal.saut_suspect"})

    def test_grille_par_defaut_acceptee_et_81_combinaisons(self):
        self.assertEqual(self.erreurs(rt.GRILLE_DEFAUT), [])
        self.assertEqual(len(rt.combinaisons(rt.GRILLE_DEFAUT, self.p)), 81)
        self.assertEqual(len(rt.GRILLE_DEFAUT), rt.PARAMETRES_MAX)

    def test_formes_refusees(self):
        for grille in (None, {}, [], "signal.cassure", 3):
            with self.subTest(grille=grille):
                self.assertEqual(len(self.erreurs(grille)), 1)
                self.assertIn("non vide attendu", self.erreurs(grille)[0])

    def test_cinq_parametres_refuses_quatre_acceptes(self):
        quatre = {"signal.cassure": [40, 55], "stop.atr_stop": [2.0, 2.5], "sortie.tp1_r": [1.5, 2.0], "sortie.trail_atr": [3.0, 4.0]}
        self.assertEqual(self.erreurs(quatre), [])
        cinq = {**quatre, "signal.rs_court": [21, 30]}
        e = self.erreurs(cinq)
        self.assertEqual(len(e), 1)
        self.assertIn("4 paramètres au plus (5)", e[0])

    def test_parametres_refuses(self):
        for chemin in ("signal.inconnu", "risque.risque_trade_pct", "frais.spread_pct", "disjoncteurs.dd_gel", "signal.vix_max",
                       "signal.historique_min", "signal.saut_suspect", "stop", "a.b.c", "signal.cassure.x", "sortie.tp1_r.2", "", 3):
            with self.subTest(chemin=chemin):
                e = self.erreurs({chemin: [1, 2]})
                self.assertEqual(len(e), 1)
                self.assertIn(f"grille.{chemin} : paramètre de signal, stop, sortie attendu", e[0])

    def test_nombre_de_valeurs_et_types(self):
        ok5 = {"stop.atr_stop": [1.5, 2.0, 2.5, 3.0, 3.5]}
        self.assertEqual(self.erreurs(ok5), [])
        self.assertEqual(self.erreurs({"stop.atr_stop": [2.5, 3.0]}), [])
        for valeurs in ([2.5], [], [1.5, 2.0, 2.5, 3.0, 3.5, 4.0], (2.5, 3.0), "2.5,3", [2.5, "3"], [2.5, None], [2.5, True], [2.5, float("nan")],
                        [2.5, float("inf")], [2.5, 2.5], [2.5, 2.5, 3.0], [55, 55.0]):
            with self.subTest(valeurs=valeurs):
                chemin = "signal.cassure" if valeurs == [55, 55.0] else "stop.atr_stop"
                e = self.erreurs({chemin: valeurs})
                self.assertEqual(len(e), 1, e)
                self.assertIn(f"grille.{chemin} : de 2 à 5 nombres distincts attendus", e[0])

    def test_la_valeur_de_production_doit_figurer_dans_la_liste(self):
        e = self.erreurs({"signal.cassure": [40, 80]})
        self.assertEqual(len(e), 1)
        self.assertIn("la valeur de production (55) doit figurer dans la liste", e[0])
        self.assertEqual(self.erreurs({"signal.cassure": [40, 55.0]}), [])        # 55.0 == 55 : c'est la production

    def test_nombre_de_combinaisons(self):
        trois = {"signal.cassure": [20, 30, 40, 55, 80], "stop.atr_stop": [1.5, 2.0, 2.5, 3.0, 3.5], "sortie.tp1_r": [1.5, 2.0, 2.5, 3.0, 4.0]}
        e = self.erreurs(trois)
        self.assertEqual(e, ["grille : 81 combinaisons au plus (125)"])
        quatre_de_trois = {"signal.cassure": [40, 55, 80], "stop.atr_stop": [2.0, 2.5, 3.0], "sortie.tp1_r": [1.5, 2.0, 3.0],
                           "sortie.trail_atr": [2.5, 3.0, 4.0]}
        self.assertEqual(self.erreurs(quatre_de_trois), [])                  # 81 : la limite est atteinte, pas dépassée
        e = self.erreurs({**quatre_de_trois, "sortie.trail_atr": [2.5, 3.0, 4.0, 5.0]})
        self.assertEqual(e, ["grille : 81 combinaisons au plus (108)"])

    def test_combinaison_invalide_refusee_avec_son_motif(self):
        e = self.erreurs({"sortie.tp1_r": [2.0, 0.5]})
        self.assertEqual(len(e), 1)
        self.assertIn("combinaison", e[0])
        self.assertIn("sortie.tp1_r", e[0])
        self.assertIn("0.5", e[0])
        e = self.erreurs({"signal.mm_courte": [20, 60]})
        self.assertIn("mm_courte < mm_moyenne < mm_longue", e[0])

    def test_une_erreur_par_combinaison_et_dix_au_plus(self):
        grille = {"sortie.tp1_r": [2.0, 0.5, 0.6, 0.7, 0.8], "sortie.trail_atr": [3.0, 0.5, 0.6, 0.7, 0.8]}
        e = self.erreurs(grille)
        self.assertEqual(len(e), 10)
        self.assertEqual(len(set(e)), 10)
        self.assertEqual(len({x.split(" : ")[0] for x in e}), 10, "une seule erreur par combinaison")
        combo = {"sortie.tp1_r": [2.0, 0.5], "sortie.trail_atr": [3.0, 0.5]}
        cumul = [c for c in rt.combinaisons(combo, self.p) if len(po.valider_params(c["p"])) > 1]
        self.assertTrue(cumul, "au moins une combinaison viole plusieurs garde-fous à la fois")
        self.assertEqual(len(self.erreurs(combo)), 3, "trois combinaisons invalides sur quatre, une erreur chacune")

    def test_les_erreurs_de_parametres_arretent_avant_le_produit(self):
        e = self.erreurs({"signal.inconnu": [1, 2], "stop.atr_stop": [2.5]})
        self.assertEqual(len(e), 2)        # la liste d'une seule valeur est aussi signalée : toutes les erreurs de forme, ensemble

    def test_les_erreurs_de_parametres_passent_avant_le_nombre_de_combinaisons(self):
        trois = {"signal.cassure": [20, 30, 40, 55, 80], "stop.atr_stop": [1.5, 2.0, 2.5, 3.0, 3.5], "sortie.tp1_r": [1.5, 2.0, 2.5, 3.0, 4.0]}
        e = self.erreurs({**trois, "signal.vix_max": [1, 2]})
        self.assertEqual(len(e), 1, e)
        self.assertIn("grille.signal.vix_max : paramètre de signal, stop, sortie attendu", e[0])
        e = self.erreurs({"sortie.tp1_r": [2.0, 0.5], "signal.inconnu": [1, 2]})
        self.assertEqual(len(e), 1, "les combinaisons ne sont pas essayées tant que la forme des paramètres est fausse")
        self.assertIn("signal.inconnu", e[0])

    def test_combinaisons_ordre_ecarts_et_copies(self):
        grille = {"stop.atr_stop": [2.0, 2.5], "signal.cassure": [40, 55]}
        cs = rt.combinaisons(grille, self.p)
        self.assertEqual([c["id"] for c in cs], [0, 1, 2, 3])
        self.assertEqual([c["valeurs"] for c in cs], [{"signal.cassure": 40, "stop.atr_stop": 2.0}, {"signal.cassure": 40, "stop.atr_stop": 2.5},
                                                       {"signal.cassure": 55, "stop.atr_stop": 2.0}, {"signal.cassure": 55, "stop.atr_stop": 2.5}])
        self.assertEqual([c["ecarts"] for c in cs], [2, 1, 1, 0])
        for c in cs:
            self.assertEqual(c["p"]["signal"]["cassure"], c["valeurs"]["signal.cassure"])
            self.assertEqual(c["p"]["stop"]["atr_stop"], c["valeurs"]["stop.atr_stop"])
        self.assertEqual(self.p["signal"]["cassure"], 55)
        self.assertEqual(self.p["stop"]["atr_stop"], 2.5)
        cs[0]["p"]["signal"]["cassure"] = 99
        self.assertEqual(cs[1]["p"]["signal"]["cassure"], 40)
        self.assertEqual(cs[3]["p"], self.p)

    def test_lire_grille(self):
        g = {"schema": "grille-retrotest", "parametres": {"signal.cassure": [40, 55]}}
        self.assertEqual(rt.lire_grille(g), {"signal.cassure": [40, 55]})
        for mauvais in (None, [], {"parametres": {}}, {"schema": "autre", "parametres": {}}, {**g, "extra": 1}, {"schema": "grille-retrotest"}):
            with self.subTest(mauvais=mauvais):
                with self.assertRaises(ValueError):
                    rt.lire_grille(mauvais)


# ───────────────────────────── Préparation des données ─────────────────────────────

AUCUN = object()


class TestDonnees(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()

    def prepare(self, brut=AUCUN, p=AUCUN, **kw):
        return rt.preparer_donnees(self.brut if brut is AUCUN else brut, self.p if p is AUCUN else p, **kw)

    def erreur(self, brut=AUCUN, p=AUCUN, **kw):
        with self.assertRaises(rt.ErreurRetrotest) as c:
            self.prepare(brut, p, **kw)
        return c.exception

    def test_donnees_acceptees(self):
        avant = copy.deepcopy(self.brut)
        d = self.prepare()
        self.assertEqual(self.brut, avant, "les données fournies ne sont jamais modifiées")
        self.assertEqual(d["retenues"], ["A1", "A2", "A3", "A4", "E1"])
        self.assertEqual(d["exclues"], {})
        self.assertEqual(d["indice"], "IDX")
        self.assertEqual(len(d["seances"]), 800)
        self.assertEqual(d["seances"], d["toutes"]["IDX"]["S"]["d"])
        self.assertEqual(d["sources"], ["synthetique"])
        self.assertEqual(d["empreinte"], C.empreinte(self.brut))
        self.assertEqual(d["sans_calendrier"], [])
        self.assertIs(d["ignorer"], False)
        self.assertEqual(d["mouvements"], {})
        self.assertEqual(sorted(d["resultats"]), ["A1", "A2", "A3", "A4"])
        for dates in d["resultats"].values():
            self.assertEqual(dates, sorted(set(dates)))
            self.assertTrue(all(isinstance(x, dt.date) for x in dates))
        pos = d["toutes"]["A1"]["pos"]
        self.assertEqual(pos[d["seances"][10]], 10)
        self.assertEqual(len(pos), 800)

    def test_forme_du_fichier_refusee_code_5(self):
        for brut in (None, [], {}, {"schema": "autre", "series": {}}, "x"):
            with self.subTest(brut=brut):
                e = self.erreur(brut)
                self.assertEqual(e.code, 5)
                self.assertIn("donnees-retrotest", e.message)
        e = self.erreur({**self.brut, "extra": 1, "autre": 2})
        self.assertEqual(e.code, 5)
        self.assertIn("champs inconnus : autre, extra", e.message)
        for series in ({}, [], None, "x"):
            with self.subTest(series=series):
                e = self.erreur({**self.brut, "series": series})
                self.assertEqual(e.code, 5)
                self.assertIn("series", e.message)
        for res in ([], "x", 3):
            with self.subTest(resultats=res):
                e = self.erreur({**self.brut, "resultats": res})
                self.assertEqual(e.code, 5)
                self.assertIn("resultats", e.message)

    def test_les_resultats_sont_facultatifs(self):
        brut = {k: v for k, v in self.brut.items() if k != "resultats"}
        d = self.prepare(brut)
        self.assertEqual(d["resultats"], {})
        self.assertEqual(d["sans_calendrier"], ["A1", "A2", "A3", "A4"])

    def test_indice_douteux_arrete_code_6(self):
        brut = copy.deepcopy(self.brut)
        brut["series"]["IDX"]["barres"][100][2] = 0.5
        e = self.erreur(brut)
        self.assertEqual(e.code, 6)
        self.assertEqual(e.details["indice"], "IDX")
        self.assertEqual(e.details["motifs"], ["BARRE_INCOHERENTE"])
        self.assertIn("indice IDX inutilisable : BARRE_INCOHERENTE", e.message)

    def test_les_motifs_de_l_indice_sont_listes_une_fois_chacun(self):
        brut = copy.deepcopy(self.brut)
        for i in (100, 200, 300):
            brut["series"]["IDX"]["barres"][i][2] = 0.5                    # trois barres incohérentes : un seul motif
        e = self.erreur(brut)
        self.assertEqual(e.details["motifs"], ["BARRE_INCOHERENTE"])
        self.assertEqual(e.message, "indice IDX inutilisable : BARRE_INCOHERENTE")
        brut["series"]["IDX"]["marche"] = "XNYS"
        e = self.erreur(brut)
        self.assertEqual(e.details["motifs"], ["BARRE_INCOHERENTE", "MARCHE_DIFFERENT"])
        self.assertEqual(e.message, "indice IDX inutilisable : BARRE_INCOHERENTE, MARCHE_DIFFERENT")

    def test_indice_sur_un_autre_marche_arrete(self):
        brut = copy.deepcopy(self.brut)
        brut["series"]["IDX"]["marche"] = "XNYS"
        e = self.erreur(brut)
        self.assertEqual(e.code, 6)
        self.assertIn("MARCHE_DIFFERENT", e.details["motifs"])

    def test_indice_absent_arrete(self):
        brut = copy.deepcopy(self.brut)
        del brut["series"]["IDX"]
        e = self.erreur(brut)
        self.assertEqual(e.code, 6)
        self.assertEqual(e.details["motifs"][0], "SERIE_ILLISIBLE")

    def test_indice_propre_a_une_ligne_controle_lui_aussi(self):
        brut, prives = copy.deepcopy(self.brut), copy.deepcopy(self.prives)
        brut["series"]["SEC"] = copy.deepcopy(brut["series"]["IDX"])
        decaler_niveau(brut["series"]["SEC"], 0, 1.01)
        prives["univers"]["A1"]["indice"] = "SEC"
        p = po.charger_params(prives)
        d = self.prepare(brut, p)
        self.assertIn("SEC", d["toutes"])
        self.assertNotIn("SEC", d["retenues"])
        brut["series"]["SEC"]["barres"][50][3] = 10 ** 6            # bas au-dessus du haut
        e = self.erreur(brut, p)
        self.assertEqual((e.code, e.details["indice"]), (6, "SEC"))

    def test_indice_aussi_present_dans_l_univers_reutilise_sa_serie(self):
        prives = copy.deepcopy(self.prives)
        prives["univers"]["IDX"] = {"marche": "XPAR", "devise": "EUR", "type": "etf", "theme": "monde", "enveloppe": "PEA"}
        d = self.prepare(p=po.charger_params(prives))
        self.assertIn("IDX", d["retenues"])
        self.assertIs(d["seances"], d["toutes"]["IDX"]["S"]["d"])

    def test_chaque_anomalie_exclut_la_ligne_sans_reparation(self):
        brut, prives, p, _ = jeu(actions=7)
        s = brut["series"]
        s["A2"]["barres"][100][2] = 0.5                                       # haut sous la clôture
        s["A3"]["ajuste_splits"] = False
        s["A4"]["marche"] = "XNYS"
        del s["A5"]["barres"][-1]                                             # s'arrête une séance avant l'indice
        s["A6"]["barres"].pop(200)                                            # séance manquante
        s["A7"]["barres"][300][4] = s["A7"]["barres"][299][4] * 2             # clôture doublée : incohérente et saut suspect
        d = rt.preparer_donnees(brut, p)
        self.assertEqual(d["retenues"], ["A1", "E1"])
        self.assertEqual(d["exclues"]["A2"], ["BARRE_INCOHERENTE"])
        self.assertEqual(d["exclues"]["A3"], ["SERIE_NON_AJUSTEE"])
        self.assertEqual(d["exclues"]["A4"], ["MARCHE_DIFFERENT"])
        self.assertEqual(d["exclues"]["A5"], ["SERIE_COURTE_FIN"])
        self.assertEqual(d["exclues"]["A6"], ["BARRE_MANQUANTE"])
        self.assertEqual(d["exclues"]["A7"], ["BARRE_INCOHERENTE", "SAUT_SUSPECT"])
        for cle in d["exclues"]:
            self.assertNotIn(cle, d["toutes"])
            self.assertNotIn(cle, d["resultats"])

    def test_une_anomalie_ancienne_exclut_aussi_la_ligne(self):
        """La production tolère une anomalie plus vieille que la fenêtre ; le rétro-test, jamais : toute la série est la fenêtre."""
        brut = copy.deepcopy(self.brut)
        brut["series"]["A2"]["barres"][5][2] = 0.5
        d = self.prepare(brut)
        self.assertEqual(d["exclues"], {"A2": ["BARRE_INCOHERENTE"]})

    def test_ligne_absente_des_series_exclue(self):
        brut = copy.deepcopy(self.brut)
        del brut["series"]["A3"]
        d = self.prepare(brut)
        self.assertEqual(d["exclues"]["A3"][0], "SERIE_ILLISIBLE")
        self.assertNotIn("A3", d["retenues"])

    def test_saut_valide_par_l_utilisateur_accepte(self):
        brut, prives = copy.deepcopy(self.brut), copy.deepcopy(self.prives)
        k = 400
        decaler_niveau(brut["series"]["A1"], k, 1.6)
        d = self.prepare(brut)
        self.assertEqual(d["exclues"], {"A1": ["SAUT_SUSPECT"]})
        prives["univers"]["A1"]["sauts_valides"] = [brut["series"]["A1"]["barres"][k][0]]
        d = self.prepare(brut, po.charger_params(prives))
        self.assertEqual(d["exclues"], {})
        self.assertIn("A1", d["retenues"])

    def test_aucune_ligne_exploitable_code_6(self):
        brut = copy.deepcopy(self.brut)
        for cle in ("A1", "A2", "A3", "A4", "E1"):
            brut["series"][cle]["ajuste_splits"] = False
        e = self.erreur(brut)
        self.assertEqual(e.code, 6)
        self.assertIn("aucune ligne exploitable : A1 (SERIE_NON_AJUSTEE)", e.message)
        self.assertEqual(sorted(e.details["exclues"]), ["A1", "A2", "A3", "A4", "E1"])

    def test_calendrier_des_resultats_trie_et_dedoublonne(self):
        brut = copy.deepcopy(self.brut)
        brut["resultats"]["A1"] = ["2026-03-10", "2026-01-05", "2026-03-10"]
        d = self.prepare(brut)
        self.assertEqual(d["resultats"]["A1"], [dt.date(2026, 1, 5), dt.date(2026, 3, 10)])

    def test_calendrier_invalide_refuse_code_5(self):
        for mauvais in (["2026-13-45"], ["hier"], [20260105], [None], "2026-01-05", {}, ["2026-01-05", "2026-1-5"]):
            with self.subTest(mauvais=mauvais):
                brut = copy.deepcopy(self.brut)
                brut["resultats"]["A1"] = mauvais
                e = self.erreur(brut)
                self.assertEqual(e.code, 5)
                self.assertIn("resultats.A1", e.message)

    def test_calendrier_de_200_dates_au_plus(self):
        jours = [(dt.date(2020, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(201)]
        brut = copy.deepcopy(self.brut)
        brut["resultats"]["A1"] = jours[:200]
        self.assertEqual(len(self.prepare(brut)["resultats"]["A1"]), 200)
        brut["resultats"]["A1"] = jours
        e = self.erreur(brut)
        self.assertEqual(e.code, 5)
        self.assertIn("200 dates au plus", e.message)

    def test_calendrier_d_un_etf_ou_d_une_ligne_inconnue_ignore(self):
        brut = copy.deepcopy(self.brut)
        brut["resultats"]["E1"] = "n'importe quoi"
        brut["resultats"]["ZZ"] = 12
        d = self.prepare(brut)
        self.assertNotIn("E1", d["resultats"])
        self.assertNotIn("ZZ", d["resultats"])

    def test_calendrier_d_une_ligne_exclue_non_lu(self):
        brut = copy.deepcopy(self.brut)
        brut["series"]["A2"]["ajuste_splits"] = False
        brut["resultats"]["A2"] = "pas une liste"
        d = self.prepare(brut)
        self.assertIn("A2", d["exclues"])

    def test_action_sans_calendrier_listee(self):
        brut = copy.deepcopy(self.brut)
        del brut["resultats"]["A2"]
        d = self.prepare(brut)
        self.assertEqual(d["sans_calendrier"], ["A2"])
        self.assertIn("A2", d["retenues"])
        self.assertNotIn("A2", d["resultats"])

    def test_mode_resultats_ignores_enregistre(self):
        self.assertIs(self.prepare(ignorer_resultats=True)["ignorer"], True)
        self.assertIs(self.prepare()["ignorer"], False)

    def test_sources_declarees(self):
        brut, prives, p, _ = jeu(actions=6)
        s = brut["series"]
        s["A1"]["source"], s["A2"]["source"], s["A3"]["source"] = "  Euronext  ", None, 123
        s["A4"]["source"], s["A5"]["source"], s["E1"]["source"] = "x" * 100, "   ", "Euronext"
        s["A6"]["source"], s["A6"]["ajuste_splits"] = "ligne exclue", False
        d = rt.preparer_donnees(brut, p)
        self.assertEqual(d["sources"], ["Euronext", "non indiquée", "synthetique", "x" * 60])
        self.assertNotIn("ligne exclue", d["sources"])

    def test_longueur_de_vue(self):
        self.assertEqual(rt.longueur_vue(self.p), 420)
        self.assertEqual(rt.premiere_seance(self.p), 420)
        self.p["signal"]["historique_min"] = 400
        self.assertEqual(rt.longueur_vue(self.p), 520)
        self.p["signal"]["historique_min"] = 300
        self.assertEqual(rt.longueur_vue(self.p), 420)

    def test_longueur_d_une_serie_brute(self):
        self.assertEqual(rt._longueur(None), 0)
        self.assertEqual(rt._longueur({"barres": 3}), 0)
        self.assertEqual(rt._longueur({}), 0)
        self.assertEqual(rt._longueur({"barres": [1, 2]}), 2)


# ───────────────────────────── Vues bornées ─────────────────────────────

class TestDonneesSynthetiques(unittest.TestCase):
    """Le générateur de l'autotest et des tests : les tests de la simulation s'appuient sur ses propriétés."""

    @classmethod
    def setUpClass(cls):
        cls.brut, cls.prives = rt.donnees_synthetiques(graine=1, n_seances=400)
        cls.series = cls.brut["series"]
        cls.actions = ("A1", "A2", "A3", "A4")

    def test_format_du_fichier_et_des_parametres_prives(self):
        self.assertEqual(self.brut["schema"], rt.SCHEMA_DONNEES)
        self.assertEqual(sorted(self.series), ["A1", "A2", "A3", "A4", "E1", "IDX"])
        self.assertEqual(sorted(self.brut["resultats"]), ["A1", "A2", "A3", "A4"])
        self.assertEqual({k: v for k, v in self.prives.items() if k != "univers"},
                         {"capital_initial_eur": 10000, "indice_reference": "IDX", "mode": "papier"})
        self.assertEqual(sorted(self.prives["univers"]), ["A1", "A2", "A3", "A4", "E1"])
        for cle, u in self.prives["univers"].items():
            self.assertEqual((u["marche"], u["devise"], u["enveloppe"]), ("XPAR", "EUR", "PEA"), cle)
            self.assertEqual(u["type"], "etf" if cle == "E1" else "action", cle)
        for cle, s in self.series.items():
            self.assertEqual((s["marche"], s["ajuste_splits"], s["source"]), ("XPAR", True, "synthetique"), cle)

    def test_longueur_par_defaut_et_derniere_seance(self):
        brut, _ = rt.donnees_synthetiques()
        for s in brut["series"].values():
            self.assertEqual(len(s["barres"]), 1100)
            self.assertEqual(s["barres"][-1][0], "2026-12-04")

    def test_barres_coherentes_a_quatre_decimales_avec_un_volume(self):
        for cle, s in self.series.items():
            barres = s["barres"]
            self.assertEqual(len(barres), 400, cle)
            self.assertEqual([b[0] for b in barres], sorted({b[0] for b in barres}), cle)
            for _, o, h, b, c, v in barres:
                self.assertGreaterEqual(h, max(o, c))
                self.assertLessEqual(b, min(o, c))
                self.assertEqual(v, 100000)
                for x in (o, h, b, c):
                    self.assertEqual(x, round(x, 4))
        self.assertTrue(any(round(b[4], 2) != b[4] for b in self.series["A1"]["barres"]), "quatre décimales, pas deux")

    def test_niveaux_de_depart_et_series_independantes(self):
        for i, cle in enumerate(self.actions):
            self.assertLess(abs(self.series[cle]["barres"][0][4] / (50.0 + 10 * i) - 1), 0.02, cle)
        self.assertLess(abs(self.series["IDX"]["barres"][0][4] / 100.0 - 1), 0.02)
        self.assertLess(abs(self.series["E1"]["barres"][0][4] / 80.0 - 1), 0.02)

        def rendements(cle):
            c = [b[4] for b in self.series[cle]["barres"]]
            return [c[i] / c[i - 1] - 1 for i in range(1, len(c))]

        for a, b in (("IDX", "E1"), ("IDX", "A1"), ("A1", "A2"), ("A2", "A3"), ("A3", "A4")):
            self.assertLess(abs(statistics.correlation(rendements(a), rendements(b))), 0.5, (a, b))

    def test_publications_tous_les_63_jours_et_calendrier_a_venir(self):
        dates = [b[0] for b in self.series["A1"]["barres"]]
        for i, cle in enumerate(self.actions):
            publications = self.brut["resultats"][cle]
            self.assertEqual(publications, sorted(set(publications)), cle)
            positions = [dates.index(x) for x in publications if x <= dates[-1]]
            # les dernières séances sont écartées : le calendrier à venir recouvre quelques séances de la série
            self.assertEqual([k for k in positions if k < 380], list(range(10 + 7 * i, 380, 63)), cle)
            a_venir = [x for x in publications if x > dates[-1]]
            self.assertIn(len(a_venir), (1, 2), cle)

    def test_les_jours_de_publication_bougent_nettement_plus_que_les_autres(self):
        for cle in self.actions:
            barres = self.series[cle]["barres"]
            publications = set(self.brut["resultats"][cle])
            mouvements = [(barres[i][0] in publications, abs(barres[i][4] / barres[i - 1][4] - 1)) for i in range(1, len(barres))]
            jours = [m for est, m in mouvements if est]
            autres = [m for est, m in mouvements if not est]
            self.assertGreaterEqual(len(jours), 5, cle)
            self.assertGreater(statistics.mean(jours), 2 * statistics.mean(autres), cle)
            self.assertGreater(min(jours), 0.0)


class TestVues(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()
        self.S = self.d["seances"]

    def test_la_vue_s_arrete_a_la_seance_et_garde_la_longueur(self):
        v = rt.Vues(self.d, 420)
        for k in (100, 419, 420, 600, 799):
            v.placer(self.S[k])
            vue = v["A1"]
            a = max(0, k + 1 - 420)
            plein = self.d["toutes"]["A1"]["S"]
            self.assertEqual(vue["d"][-1], self.S[k])
            self.assertEqual(len(vue["d"]), k + 1 - a)
            for champ in ("d", "o", "h", "b", "c", "v"):
                self.assertEqual(vue[champ], plein[champ][a:k + 1], (k, champ))
            self.assertEqual(vue["anomalies"], [])
            self.assertEqual((vue["cle"], vue["marche"], vue["ajuste_splits"], vue["source"]), ("A1", "XPAR", True, "synthetique"))

    def test_la_vue_recopie_les_champs_de_la_ligne_mais_jamais_ses_anomalies(self):
        """Une ligne avec anomalie est exclue en amont : la vue n'en porte aucune (rien de ce qui est vu ne dépend d'une séance future)."""
        S = dict(self.d["toutes"]["A1"]["S"], marche="XETR", ajuste_splits=False, source="autre source",
                 anomalies=[{"code": "BARRE_INCOHERENTE", "date": "2020-01-01"}])
        d = dict(self.d, toutes={**self.d["toutes"], "A1": {"S": S, "pos": self.d["toutes"]["A1"]["pos"]}})
        v = rt.Vues(d, 420)
        v.placer(self.S[500])
        vue = v["A1"]
        self.assertEqual((vue["cle"], vue["marche"], vue["ajuste_splits"], vue["source"]), ("A1", "XETR", False, "autre source"))
        self.assertEqual(vue["anomalies"], [])

    def test_differentiel_contre_la_normalisation_de_production(self):
        brut = self.brut["series"]["A2"]
        v = rt.Vues(self.d, 420)
        for k in (300, 500, 799):
            prefixe = {**brut, "barres": brut["barres"][:k + 1]}
            S = po.normaliser_serie(prefixe, "A2", self.p["signal"]["saut_suspect"], (), k + 1)
            self.assertEqual(S["anomalies"], [])
            v.placer(self.S[k])
            vue = v["A2"]
            n = len(vue["c"])
            for champ in ("d", "o", "h", "b", "c", "v"):
                self.assertEqual(vue[champ], S[champ][-n:], (k, champ))

    def test_get_defaut_getitem_et_cache(self):
        v = rt.Vues(self.d, 420)
        self.assertIsNone(v.get("A1"))                      # aucune séance placée
        v.placer(self.S[500])
        self.assertIs(v.get("A1"), v["A1"])                 # même objet : calculé une fois par séance
        self.assertIsNone(v.get("ZZ"))
        self.assertEqual(v.get("ZZ", 7), 7)
        with self.assertRaises(KeyError):
            v["ZZ"]
        premiere = v["A1"]
        v.placer(self.S[501])
        self.assertIsNot(v["A1"], premiere)
        self.assertEqual(v["A1"]["d"][-1], self.S[501])

    def test_ligne_pas_encore_cotee(self):
        brut = copy.deepcopy(self.brut)
        brut["series"]["A1"]["barres"] = brut["series"]["A1"]["barres"][100:]
        d = rt.preparer_donnees(brut, self.p)
        self.assertIn("A1", d["retenues"])
        v = rt.Vues(d, 420)
        v.placer(d["seances"][50])
        self.assertIsNone(v.get("A1"))
        v.placer(d["seances"][100])
        self.assertEqual(len(v["A1"]["d"]), 1)

    def test_vue_bornee_et_historique_complet_donnent_le_meme_verdict(self):
        """Les 420 dernières barres suffisent : l'ATR de Wilder oublie son amorce (écart < 1e-12), les moyennes et plus hauts sont bornés."""
        court, complet = rt.Vues(self.d, rt.longueur_vue(self.p)), rt.Vues(self.d, 10 ** 6)
        longs, comparaisons = 0, 0
        for k in range(rt.premiere_seance(self.p), len(self.S)):
            s = self.S[k]
            court.placer(s)
            complet.placer(s)
            ctx = {"seances": {"XPAR": s}, "vix": None, "faits": rt.FaitsResultats(self.d, self.p, s)}
            for cle in self.d["retenues"]:
                u = self.p["univers"][cle]
                a = po.verdict_setup(cle, u, court[cle], court["IDX"], ctx, self.p)
                b = po.verdict_setup(cle, u, complet[cle], complet["IDX"], ctx, self.p)
                self.assertEqual((a["verdict"], a["motifs"]), (b["verdict"], b["motifs"]), (k, cle))
                self.assertEqual(a["etapes"], b["etapes"], (k, cle))
                for champ in ("stop_suggere", "entree_ref"):
                    if a[champ] is None:
                        self.assertIsNone(b[champ])
                    else:
                        self.assertAlmostEqual(a[champ], b[champ], places=6)
                for nom, x in a["mesures"].items():
                    if isinstance(x, float):
                        self.assertAlmostEqual(x, b["mesures"][nom], places=5, msg=(k, cle, nom))
                    else:
                        self.assertEqual(x, b["mesures"][nom], (k, cle, nom))
                comparaisons += 1
                longs += a["verdict"] == "LONG_OK"
        self.assertGreater(longs, 10)
        self.assertEqual(comparaisons, (len(self.S) - 420) * 5)


# ───────────────────────────── Faits « résultats » connus à la séance ─────────────────────────────

class TestFaitsResultats(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()
        self.S = self.d["seances"]
        self.c = self.d["toutes"]["A1"]["S"]["c"]

    def faits(self, resultats, k, ignorer=False, p=None):
        d = dict(self.d, resultats=resultats, mouvements={}, ignorer=ignorer)
        return rt.FaitsResultats(d, p or self.p, self.S[k]), d

    def mouvement(self, i):
        return max(abs(self.c[i] / self.c[i - 1] - 1), abs(self.c[i + 1] / self.c[i] - 1))

    def test_prochaine_publication_et_mouvements_passes(self):
        dates = [self.S[300], self.S[400], self.S[520]]
        f, d = self.faits({"A1": dates}, 350)
        self.assertEqual(f.get("A1"), {"prochains_resultats": self.S[400].isoformat(), "mouvements_resultats_pct": [self.mouvement(300)]})
        self.assertEqual(d["mouvements"], {("A1", self.S[300]): self.mouvement(300)})

    def test_le_jour_de_la_publication_elle_est_encore_a_venir(self):
        dates = [self.S[300], self.S[400], self.S[520]]
        f, _ = self.faits({"A1": dates}, 400)
        self.assertEqual(f.get("A1"), {"prochains_resultats": self.S[400].isoformat(), "mouvements_resultats_pct": [self.mouvement(300)]})

    def test_le_mouvement_du_jour_de_publication_est_connu_le_lendemain(self):
        dates = [self.S[300], self.S[400], self.S[520]]
        f, d = self.faits({"A1": dates}, 401)
        self.assertEqual(f.get("A1"), {"prochains_resultats": self.S[520].isoformat(),
                                       "mouvements_resultats_pct": [self.mouvement(300), self.mouvement(400)]})
        self.assertEqual(set(d["mouvements"]), {("A1", self.S[300]), ("A1", self.S[400])})

    def test_publication_un_week_end_mouvement_inconnu_le_lundi(self):
        k = next(i for i in range(450, 700) if (self.S[i] - self.S[i - 1]).days == 3)           # un lundi
        samedi = self.S[k] - dt.timedelta(days=2)
        f, d = self.faits({"A1": [samedi, self.S[k + 30]]}, k)
        self.assertEqual(f.get("A1"), {"prochains_resultats": self.S[k + 30].isoformat()})      # pas de clé « mouvements » vide
        self.assertEqual(d["mouvements"], {})                                                    # inconnu : pas mémorisé
        f, d = self.faits({"A1": [samedi, self.S[k + 30]]}, k + 1)
        self.assertEqual(f.get("A1")["mouvements_resultats_pct"], [self.mouvement(k)])
        self.assertEqual(d["mouvements"], {("A1", samedi): self.mouvement(k)})

    def test_aucune_publication_a_venir_ligne_non_negociable(self):
        f, _ = self.faits({"A1": [self.S[300], self.S[400]]}, 450)
        self.assertIsNone(f.get("A1"))
        self.assertEqual(f.get("A1", "defaut"), "defaut")
        f, _ = self.faits({"A1": []}, 450)
        self.assertIsNone(f.get("A1"))
        f, _ = self.faits({"A1": []}, 450, ignorer=True)
        self.assertIsNone(f.get("A1"), "un calendrier fourni, même vide, n'est jamais remplacé par le mode « résultats ignorés »")

    def test_huit_derniers_mouvements_au_plus(self):
        passees = [self.S[100 + 10 * i] for i in range(10)]
        f, _ = self.faits({"A1": passees + [self.S[600]]}, 300)
        attendu = [self.mouvement(100 + 10 * i) for i in range(2, 10)]
        self.assertEqual(rt.RESULTATS_PASSES_MAX, 8)
        self.assertEqual(f.get("A1")["mouvements_resultats_pct"], attendu)

    def test_moins_de_huit_publications_passees_toutes_retenues(self):
        passees = [self.S[100 + 10 * i] for i in range(3)]
        futures = [self.S[400 + 10 * i] for i in range(9)]
        f, _ = self.faits({"A1": passees + futures}, 300)
        self.assertEqual(f.get("A1")["prochains_resultats"], self.S[400].isoformat())
        self.assertEqual(f.get("A1")["mouvements_resultats_pct"], [self.mouvement(100 + 10 * i) for i in range(3)])

    def test_un_mouvement_connu_n_est_pas_recalcule_et_la_memoire_est_par_ligne(self):
        dates = [self.S[300], self.S[320], self.S[600]]
        d = dict(self.d, resultats={"A1": dates, "A2": dates}, mouvements={}, ignorer=False)
        with mock.patch.object(rt, "_mouvement_resultats", wraps=rt._mouvement_resultats) as espion:
            premier = rt.FaitsResultats(d, self.p, self.S[330]).get("A1")
            self.assertEqual(espion.call_count, 2)                      # deux publications passées, chacune calculée une fois
            self.assertEqual(rt.FaitsResultats(d, self.p, self.S[331]).get("A1"), premier)
            self.assertEqual(espion.call_count, 2)                      # séance suivante : lu dans la mémoire partagée
            a2 = rt.FaitsResultats(d, self.p, self.S[330]).get("A2")
            self.assertEqual(espion.call_count, 4)                      # une autre ligne, mêmes dates : ses propres calculs
        c2 = self.d["toutes"]["A2"]["S"]["c"]
        propre = max(abs(c2[300] / c2[299] - 1), abs(c2[301] / c2[300] - 1))
        self.assertNotAlmostEqual(propre, self.mouvement(300))
        self.assertAlmostEqual(a2["mouvements_resultats_pct"][0], propre)
        self.assertEqual({k[0] for k in d["mouvements"]}, {"A1", "A2"})

    def test_le_premier_jour_n_a_pas_de_mouvement(self):
        self.assertIsNone(rt._mouvement_resultats(self.d, "A1", self.S[0], 400))
        self.assertEqual(rt._mouvement_resultats(self.d, "A1", self.S[1], 400), self.mouvement(1))
        self.assertIsNone(rt._mouvement_resultats(self.d, "A1", self.S[400], 400))
        self.assertEqual(rt._mouvement_resultats(self.d, "A1", self.S[400], 401), self.mouvement(400))
        derniere = len(self.S) - 1
        self.assertIsNone(rt._mouvement_resultats(self.d, "A1", self.S[derniere], derniere + 5))
        self.assertIsNone(rt._mouvement_resultats(self.d, "A1", self.S[derniere], derniere))
        self.assertEqual(rt._mouvement_resultats(self.d, "A1", self.S[derniere - 1], derniere), self.mouvement(derniere - 1))

    def test_publication_de_l_avant_derniere_seance_connue_a_la_derniere(self):
        derniere = len(self.S) - 1
        f, d = self.faits({"A1": [self.S[derniere - 1], self.S[derniere] + dt.timedelta(days=30)]}, derniere)
        self.assertEqual(f.get("A1"), {"prochains_resultats": (self.S[derniere] + dt.timedelta(days=30)).isoformat(),
                                       "mouvements_resultats_pct": [self.mouvement(derniere - 1)]})
        self.assertEqual(d["mouvements"], {("A1", self.S[derniere - 1]): self.mouvement(derniere - 1)})

    def test_mode_resultats_ignores_pour_une_action_sans_calendrier(self):
        f, _ = self.faits({}, 500, ignorer=True)
        attendu = (self.S[500] + dt.timedelta(days=55)).isoformat()                    # ceil(30 × 1,5) + 10 jours
        self.assertEqual(f.get("A1"), {"prochains_resultats": attendu})
        p = copy.deepcopy(self.p)
        p["signal"]["horizon_defaut_seances"] = 20
        f, _ = self.faits({}, 500, ignorer=True, p=p)
        self.assertEqual(f.get("A1"), {"prochains_resultats": (self.S[500] + dt.timedelta(days=40)).isoformat()})
        p["signal"]["horizon_defaut_seances"] = 25                                      # 37,5 jours : arrondi au supérieur, 38 + 10
        f, _ = self.faits({}, 500, ignorer=True, p=p)
        self.assertEqual(f.get("A1"), {"prochains_resultats": (self.S[500] + dt.timedelta(days=48)).isoformat()})

    def test_sans_calendrier_et_sans_mode_ignore_la_ligne_est_non_negociable(self):
        f, _ = self.faits({}, 500)
        self.assertIsNone(f.get("A1"))

    def test_toujours_vrai_meme_vide(self):
        f, _ = self.faits({}, 500)
        self.assertTrue(f)
        self.assertTrue(bool(f))

    def test_resultat_memorise_par_ligne(self):
        f, d = self.faits({"A1": [self.S[300], self.S[600]]}, 450)
        premier = f.get("A1")
        d["resultats"]["A1"] = [self.S[460]]                  # sans effet : la ligne est déjà lue pour cette séance
        self.assertIs(f.get("A1"), premier)

    def test_observations_de_cloture_synthetiques(self):
        jour = dt.date(2026, 12, 4)
        obs = rt.observations_cloture("A1", 12.5, jour)
        self.assertEqual(len(obs), 2)
        self.assertEqual([o["source_type"] for o in obs], ["primaire", "secondaire"])
        for o in obs:
            self.assertEqual((o["cle"], o["valeur"], o["date_obs"], o["extraction"]), ("A1", 12.5, "2026-12-04", "extrait_textuel"))
        self.assertEqual(len({o["url"] for o in obs}), 2)
        self.assertEqual(len({o["source_nom"] for o in obs}), 2)
        self.assertEqual(len(rt.observations_cloture("A1", 1.0, jour, 3)), 3)
        self.assertEqual(len(rt.observations_cloture("A1", 1.0, jour, 1)), 2)
        self.assertEqual(len(rt.observations_cloture("A1", 1.0, jour, 2)), 2)
        self.assertTrue(all(o["url"].startswith("https://") for o in obs))


# ───────────────────────────── Chronologie des signaux ─────────────────────────────

class TestSignaux(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()
        self.S = self.d["seances"]

    def test_clef_du_signal_ignore_la_sortie_et_les_couts(self):
        k = rt.clef_signal(self.p)
        q = copy.deepcopy(self.p)
        q["sortie"]["tp1_r"] = 3.0
        q["frais"]["spread_pct"] = 0.5
        q["risque"]["risque_trade_pct"] = 0.02
        self.assertEqual(rt.clef_signal(q), k)
        q["signal"]["cassure"] = 40
        self.assertNotEqual(rt.clef_signal(q), k)
        r = copy.deepcopy(self.p)
        r["stop"]["atr_stop"] = 2.0
        self.assertNotEqual(rt.clef_signal(r), k)
        self.assertNotEqual(rt.clef_signal(r), rt.clef_signal(q))

    def test_chronologie_conforme_a_la_cascade_de_production(self):
        ch = rt.calculer_chronologie(self.d, self.p, debut=600, fin=700)
        self.assertEqual(sorted(ch), self.d["retenues"])
        vues = rt.Vues(self.d, rt.longueur_vue(self.p))
        vus = 0
        for k in range(600, 701):
            s = self.S[k]
            vues.placer(s)
            ctx = {"seances": {"XPAR": s}, "vix": None, "faits": rt.FaitsResultats(self.d, self.p, s)}
            for cle in self.d["retenues"]:
                v = po.verdict_setup(cle, self.p["univers"][cle], vues[cle], vues["IDX"], ctx, self.p)
                if v["verdict"] == "LONG_OK":
                    vus += 1
                    self.assertEqual(ch[cle][s], (v["mesures"].get("rs_long") or 0.0, v["entree_ref"], v["stop_suggere"]))
                    self.assertLess(v["stop_suggere"], v["entree_ref"])
                else:
                    self.assertNotIn(s, ch[cle])
        self.assertGreater(vus, 0)
        self.assertEqual(sum(len(x) for x in ch.values()), vus)

    def test_debut_et_fin_inclus(self):
        complet = chrono_du_jeu()
        jours = sorted({s for x in complet.values() for s in x})
        self.assertGreater(len(jours), 5)
        s = jours[len(jours) // 2]
        k = self.S.index(s)
        un_jour = rt.calculer_chronologie(self.d, self.p, debut=k, fin=k)
        self.assertEqual({x for v in un_jour.values() for x in v}, {s})
        self.assertEqual({cle for cle, v in un_jour.items() if v}, {cle for cle, v in complet.items() if s in v})
        for cle in un_jour:
            if s in un_jour[cle]:
                self.assertEqual(un_jour[cle][s], complet[cle][s])

    def test_par_defaut_de_la_premiere_seance_simulable_a_la_derniere(self):
        complet = chrono_du_jeu()
        tous = [s for x in complet.values() for s in x]
        self.assertGreaterEqual(min(tous), self.S[rt.premiere_seance(self.p)])
        self.assertLessEqual(max(tous), self.S[-1])
        self.assertEqual(complet, rt.Chronologies(self.d).pour(self.p))

    def test_la_plage_par_defaut_va_de_la_premiere_seance_simulable_a_la_derniere_incluses(self):
        def toujours_long(cle, u, serie, indice, ctx, params):
            return {"verdict": "LONG_OK", "mesures": {"rs_long": 1.5}, "entree_ref": 10.0, "stop_suggere": 9.0}

        with mock.patch.object(po, "verdict_setup", side_effect=toujours_long):
            ch = rt.calculer_chronologie(self.d, self.p)
        L = rt.premiere_seance(self.p)
        for cle in self.d["retenues"]:
            self.assertEqual(sorted(ch[cle]), self.S[L:], cle)
        self.assertEqual(ch["A1"][self.S[-1]], (1.5, 10.0, 9.0))

    def test_force_relative_absente_ou_nulle_vaut_zero(self):
        for mesures in ({}, {"rs_long": None}, {"rs_long": 0}):
            with self.subTest(mesures=mesures):
                def sans_force(cle, u, serie, indice, ctx, params, mesures=mesures):
                    return {"verdict": "LONG_OK", "mesures": mesures, "entree_ref": 10.0, "stop_suggere": 9.0}

                with mock.patch.object(po, "verdict_setup", side_effect=sans_force):
                    ch = rt.calculer_chronologie(self.d, self.p, debut=500, fin=500)
                self.assertEqual(ch["A1"][self.S[500]], (0.0, 10.0, 9.0))

    def test_contexte_transmis_a_la_cascade(self):
        recus = []

        def espion(cle, u, serie, indice, ctx, params):
            recus.append((cle, u, serie["d"][-1], indice["cle"], ctx, params))
            return {"verdict": "REFUS"}

        with mock.patch.object(po, "verdict_setup", side_effect=espion):
            rt.calculer_chronologie(self.d, self.p, debut=500, fin=501)
        self.assertEqual(len(recus), 2 * len(self.d["retenues"]))
        for cle, u, derniere, cle_indice, ctx, params in recus:
            self.assertIs(u, self.p["univers"][cle])
            self.assertIs(params, self.p)
            self.assertEqual(set(ctx), {"seances", "vix", "faits"})
            self.assertEqual(ctx["seances"], {"XPAR": derniere})
            self.assertIsNone(ctx["vix"], "pas de VIX dans le rétro-test : le filtre de volatilité n'est pas exercé")
            self.assertIsInstance(ctx["faits"], rt.FaitsResultats)
            self.assertEqual(ctx["faits"].seance, derniere)
            self.assertEqual(cle_indice, "IDX")

    def test_l_indice_propre_a_une_ligne_est_celui_que_la_cascade_recoit(self):
        brut, prives = copy.deepcopy(self.brut), copy.deepcopy(self.prives)
        brut["series"]["SEC"] = copy.deepcopy(brut["series"]["IDX"])
        decaler_niveau(brut["series"]["SEC"], 0, 1.01)
        prives["univers"]["A1"]["indice"] = "SEC"
        p = po.charger_params(prives)
        d = rt.preparer_donnees(brut, p)
        recus = {}

        def espion(cle, u, serie, indice, ctx, params):
            recus.setdefault(cle, set()).add(indice["cle"])
            return {"verdict": "REFUS"}

        with mock.patch.object(po, "verdict_setup", side_effect=espion):
            rt.calculer_chronologie(d, p, debut=500, fin=505)
        self.assertEqual(recus["A1"], {"SEC"})
        self.assertEqual(recus["A2"], {"IDX"})

    def test_progression_tous_les_250_jours(self):
        msgs = []
        rt.calculer_chronologie(self.d, self.p, debut=100, fin=799, progression=msgs.append)
        self.assertEqual(msgs, ["signaux : séance 250/700", "signaux : séance 500/700"])
        msgs = []
        rt.calculer_chronologie(self.d, self.p, debut=420, fin=668, progression=msgs.append)         # 249 séances : aucun message
        self.assertEqual(msgs, [])
        rt.calculer_chronologie(self.d, self.p, debut=420, fin=419)                                  # fenêtre vide, sans progression

    def test_ligne_pas_encore_cotee_ignoree(self):
        brut = copy.deepcopy(self.brut)
        brut["series"]["A1"]["barres"] = brut["series"]["A1"]["barres"][100:]
        d = rt.preparer_donnees(brut, self.p)
        ch = rt.calculer_chronologie(d, self.p, debut=50, fin=300)
        self.assertTrue(all(s >= d["seances"][100] for s in ch["A1"]))

    def test_une_chronologie_par_reglage_du_signal(self):
        msgs = []
        chrono = rt.Chronologies(self.d, msgs.append)
        a = chrono.pour(self.p)
        self.assertEqual(msgs[0], "signaux : nouveau réglage (1)")
        longueur = len(self.S) - rt.premiere_seance(self.p)
        self.assertEqual(longueur, 380)
        self.assertIn(f"signaux : séance 250/{longueur}", msgs, "la progression du calcul est relayée")
        n = len(msgs)
        q = copy.deepcopy(self.p)
        q["sortie"]["tp1_r"] = 3.0
        q["frais"]["pct_par_ordre"] = 0.002
        self.assertIs(chrono.pour(q), a)
        self.assertEqual(len(msgs), n)
        q["signal"]["cassure"] = 40
        b = chrono.pour(q)
        self.assertIsNot(b, a)
        self.assertIn("signaux : nouveau réglage (2)", msgs)
        self.assertIs(chrono.pour(q), b)


# ───────────────────────────── Boucle de simulation (production doublée) ─────────────────────────────

class TestSimulerBoucle(unittest.TestCase):
    """La boucle seule, avec une poche_offensive scriptée : ce que la boucle décide, dans quel ordre, et ce qu'elle mesure."""

    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()
        self.S = self.d["seances"]
        self._po = rt._PO

    def tearDown(self):
        rt._PO = self._po

    def lancer(self, faux, chrono=None, i0=500, i1=505):
        rt._PO = faux
        return rt.simuler(self.d, self.p, chrono or {}, i0, i1)

    def cloture(self, cle, k):
        return self.d["toutes"][cle]["S"]["c"][k]

    def signaux(self, cle, debut, fin, rs=0.2):
        return {self.S[k]: (rs, 50.0, 48.0) for k in range(debut, fin + 1)}

    def test_fenetre_hors_des_seances_refusee(self):
        n = len(self.S)
        for i0, i1 in ((0, 10), (-1, 5), (10, 9), (10, n), (n, n + 1)):
            with self.subTest(i0=i0, i1=i1):
                with self.assertRaises(ValueError):
                    rt.simuler(self.d, self.p, {}, i0, i1)
        self.assertEqual(self.lancer(FauxPoche(), None, 1, 2)["i0"], 1)
        self.assertEqual(self.lancer(FauxPoche(), None, n - 2, n - 1)["i1"], n - 1)

    def test_courbe_exposition_et_indice(self):
        S = self.S
        f = FauxPoche(equity={S[500]: 1010.0, S[501]: 990.0, S[502]: 0.0, S[503]: 1100.0},
                      cash={S[500]: 505.0, S[501]: 990.0, S[502]: 0.0, S[503]: 100.0})
        sim = self.lancer(f, None, 500, 504)
        self.assertEqual(sim["courbe"], [10000.0, 1010.0, 990.0, 0.0, 1100.0, 1100.0])
        self.assertEqual(sim["expo"], [0.0, 0.5, 0.0, 0.0, 1000 / 1100, 0.0])
        idx = self.d["toutes"]["IDX"]["S"]["c"]
        self.assertEqual(sim["indice"], idx[499:505])
        self.assertEqual((sim["i0"], sim["i1"], sim["debut"], sim["fin"], sim["capital"]), (500, 504, S[500].isoformat(), S[504].isoformat(), 10000.0))
        self.assertEqual(f.appels_de("etat_vide"), [("etat_vide", S[499])])
        self.assertEqual([(a[1], a[2]) for a in f.appels_de("rejouer")], [(S[k], S[k].isoformat() + "T17:30:00Z") for k in range(500, 505)])

    def test_le_capital_initial_vient_des_parametres(self):
        p = copy.deepcopy(self.p)
        for capital in (12345.5, 12345):
            with self.subTest(capital=capital):
                p["capital_initial_eur"] = capital
                rt._PO = FauxPoche()
                sim = rt.simuler(self.d, p, {}, 500, 502)
                self.assertEqual((sim["capital"], sim["courbe"][0]), (float(capital), float(capital)))
                self.assertIsInstance(sim["capital"], float)
                self.assertIsInstance(sim["courbe"][0], float)

    def test_une_fenetre_d_une_seance(self):
        f = FauxPoche()
        sim = self.lancer(f, self.signaux("A1", 500, 500), 500, 500)
        self.assertEqual((len(sim["courbe"]), len(sim["expo"]), len(sim["indice"])), (2, 2, 2))
        self.assertEqual(f.appels_de("valider"), [], "aucune décision le dernier soir de la fenêtre")

    def test_trades_clos_collectes_par_difference_de_compteur(self):
        t1, t2, t3 = ({"id": "T1", "R_net": 1.0}, {"id": "T2", "R_net": -1.0}, {"id": "T3", "R_net": 0.0})
        f = FauxPoche(clotures={self.S[501]: [t1, t2], self.S[503]: [t3]})
        sim = self.lancer(f)
        self.assertEqual(sim["trades"], [{"id": "T1", "R_net": 1.0, "fin_fenetre": False}, {"id": "T2", "R_net": -1.0, "fin_fenetre": False},
                                         {"id": "T3", "R_net": 0.0, "fin_fenetre": False}])
        self.assertNotIn("fin_fenetre", t1, "les enregistrements du journal ne sont pas modifiés")

    def test_evenements_comptes(self):
        S = self.S
        evts = {S[501]: [{"type": "ENTREE_EXECUTEE", "detail": "x"}, {"type": "ENTREE_EXECUTEE", "detail": "y"}],
                S[502]: [{"type": "ENTREE_ANNULEE", "detail": "ANNULEE_FREIN_GEL"}, {"type": "ENTREE_NON_EXECUTEE", "detail": "GAP"},
                         {"type": "ENTREE_ANNULEE", "detail": "ANNULEE_FREIN_GEL"}],
                S[503]: [{"type": "POSITION_CLOTUREE", "detail": "z"}]}
        sim = self.lancer(FauxPoche(evenements=evts))
        self.assertEqual(sim["propositions"], {"deposees": 0, "validees": 0, "executees": 2, "rejets": {},
                                               "non_executees": {"ANNULEE_FREIN_GEL": 2, "GAP": 1}})

    def test_decisions_du_soir_par_force_relative_decroissante(self):
        S = self.S
        chrono = {"A1": {S[501]: (0.10, 50.0, 48.0)}, "A2": {S[501]: (0.30, 60.0, 57.0)}, "A3": {S[501]: (0.30, 70.0, 66.0)},
                  "E1": {S[501]: (-0.05, 80.0, 77.0)}, "A4": {S[502]: (0.9, 90.0, 85.0)}}
        f = FauxPoche()
        sim = self.lancer(f, chrono)
        self.assertEqual([(a[1], a[2]) for a in f.appels_de("valider")],
                         [("A2", S[501]), ("A3", S[501]), ("A1", S[501]), ("E1", S[501]), ("A4", S[502])])
        self.assertEqual([a[1] for a in f.appels_de("enregistrer")], ["A2", "A3", "A1", "E1", "A4"])
        self.assertEqual((sim["propositions"]["deposees"], sim["propositions"]["validees"], sim["propositions"]["rejets"]), (5, 5, {}))

    def test_egalite_de_force_relative_departagee_par_la_cle(self):
        S = self.S
        chrono = {"A3": {S[501]: (0.3, 70.0, 66.0)}, "A2": {S[501]: (0.3, 60.0, 57.0)}, "A1": {S[501]: (0.3, 50.0, 48.0)},
                  "E1": {S[501]: (0.5, 80.0, 77.0)}}
        f = FauxPoche()
        self.lancer(f, chrono)
        self.assertEqual([a[1] for a in f.appels_de("valider")], ["E1", "A1", "A2", "A3"])

    def test_exigence_de_sources_de_la_ligne_transmise_aux_observations(self):
        S = self.S
        p = copy.deepcopy(self.p)
        p["univers"]["A2"]["exigences_cloture"] = {"sources_min": 4}
        f = FauxPoche()
        rt._PO = f
        rt.simuler(self.d, p, {"A2": {S[501]: (0.3, 60.0, 57.0)}, "A1": {S[501]: (0.2, 50.0, 48.0)}}, 500, 505)
        observations = {a[1]: a[4]["observations"] for a in f.appels_de("valider")}
        self.assertEqual((len(observations["A2"]), len(observations["A1"])), (4, 2))

    def test_proposition_et_contexte_transmis_au_validateur(self):
        S = self.S
        f = FauxPoche()
        self.lancer(f, {"A2": {S[501]: (0.3, 60.0, 57.0)}})
        (_, cle, seance, prop, ctx), = f.appels_de("valider")
        self.assertEqual((cle, seance), ("A2", S[501]))
        self.assertEqual(prop, {"cle": "A2", "jambe": "systematique", "entree": 60.0, "stop": 57.0, "invalidation": rt.TEXTE_INVALIDATION,
                                "these": rt.TEXTE_THESE, "contre_these": rt.TEXTE_CONTRE_THESE})
        self.assertEqual(ctx["seances"], {"XPAR": S[501]})
        self.assertIsNone(ctx["vix"])
        self.assertIsInstance(ctx["faits"], rt.FaitsResultats)
        self.assertEqual(ctx["faits"].seance, S[501])
        self.assertEqual(ctx["observations"], rt.observations_cloture("A2", self.cloture("A2", 501), S[501], 2))

    def test_rejets_comptes_par_code(self):
        S = self.S
        chrono = {"A1": {S[501]: (0.4, 50.0, 48.0)}, "A2": {S[501]: (0.3, 60.0, 57.0)}, "A3": {S[501]: (0.2, 70.0, 66.0)}}
        f = FauxPoche(refuses={"A1", "A2"}, codes_refus={"A1": ["X", "Y"], "A2": ["X"]})
        sim = self.lancer(f, chrono)
        self.assertEqual(sim["propositions"]["rejets"], {"X": 2, "Y": 1})
        self.assertEqual((sim["propositions"]["deposees"], sim["propositions"]["validees"]), (3, 1))
        self.assertEqual([a[1] for a in f.appels_de("enregistrer")], ["A3"])

    def test_ligne_en_attente_ou_detenue_non_reproposee(self):
        S = self.S
        chrono = {"A1": self.signaux("A1", 501, 504), "A2": self.signaux("A2", 503, 504), "A3": self.signaux("A3", 504, 504)}
        f = FauxPoche(ouvertures={S[502]: [("PO1", "A2", 3)]})
        sim = self.lancer(f, chrono, 500, 506)
        vus = [(a[1], a[2]) for a in f.appels_de("valider")]
        self.assertEqual(vus, [("A1", S[501]), ("A3", S[504])])        # A1 en attente dès le 501 ; A2 détenue depuis le 502
        self.assertEqual(sim["propositions"]["deposees"], 2)

    def test_pas_de_decision_le_dernier_soir(self):
        S = self.S
        f = FauxPoche(refuses={"A1"})
        self.lancer(f, {"A1": self.signaux("A1", 503, 505)}, 500, 505)
        self.assertEqual([a[2] for a in f.appels_de("valider")], [S[503], S[504]])

    def test_gel_leve_apres_vingt_seances_de_revue(self):
        S = self.S
        f = FauxPoche(gels={S[502]}, refuses={"A1"})
        sim = self.lancer(f, {"A1": self.signaux("A1", 500, 539)}, 500, 539)
        self.assertEqual(sim["gels"], [S[502].isoformat()])
        self.assertEqual(f.appels_de("lever_gel"), [("lever_gel", S[522], "reprise simulée après une revue de 20 séances")])
        decisions = [a[2] for a in f.appels_de("valider")]
        self.assertEqual(decisions, [S[500], S[501]] + [S[k] for k in range(522, 539)])
        self.assertIsNone(sim["arret"])
        self.assertEqual(rt.REPRISE_GEL_SEANCES, 20)

    def test_deux_gels_successifs(self):
        S = self.S
        f = FauxPoche(gels={S[502], S[530]}, refuses={"A1"})
        sim = self.lancer(f, {"A1": self.signaux("A1", 500, 560)}, 500, 560)
        self.assertEqual(sim["gels"], [S[502].isoformat(), S[530].isoformat()])
        self.assertEqual([a[1] for a in f.appels_de("lever_gel")], [S[522], S[550]])

    def test_gel_encore_actif_a_la_fin_de_la_fenetre(self):
        S = self.S
        f = FauxPoche(gels={S[502]}, refuses={"A1"})
        sim = self.lancer(f, {"A1": self.signaux("A1", 500, 515)}, 500, 515)
        self.assertEqual(sim["gels"], [S[502].isoformat()])
        self.assertEqual(f.appels_de("lever_gel"), [])
        self.assertEqual([a[2] for a in f.appels_de("valider")], [S[500], S[501]])

    def test_arret_jamais_leve_et_premiere_date_gardee(self):
        S = self.S
        f = FauxPoche(arrets={S[505], S[507]}, refuses={"A1"})
        sim = self.lancer(f, {"A1": self.signaux("A1", 500, 539)}, 500, 539)
        self.assertEqual(sim["arret"], {"date": S[505].isoformat(), "motifs": ["ARRET_TEST"]})
        self.assertEqual([a[2] for a in f.appels_de("valider")], [S[k] for k in range(500, 505)])
        self.assertEqual(f.appels_de("lever_gel"), [])

    def test_les_motifs_d_arret_sont_ceux_du_jour_de_l_arret(self):
        S = self.S
        f = FauxPoche(arrets={S[505]}, motifs_ajoutes={S[507]: "MOTIF_TARDIF"})
        sim = self.lancer(f, None, 500, 510)
        self.assertEqual(sim["arret"], {"date": S[505].isoformat(), "motifs": ["ARRET_TEST"]})

    def test_arret_et_gel_ensemble(self):
        S = self.S
        f = FauxPoche(gels={S[502]}, arrets={S[503]}, refuses={"A1"})
        sim = self.lancer(f, {"A1": self.signaux("A1", 500, 560)}, 500, 560)
        self.assertEqual([a[2] for a in f.appels_de("valider")], [S[500], S[501]])
        self.assertEqual(sim["arret"]["date"], S[503].isoformat())
        self.assertEqual(sim["gels"], [S[502].isoformat()])
        self.assertEqual([a[1] for a in f.appels_de("lever_gel")], [S[522]])

    def test_positions_soldees_a_la_derniere_cloture(self):
        S = self.S
        f = FauxPoche(ouvertures={S[502]: [("PO2", "A2", 4), ("PO1", "A1", 3)]})
        sim = self.lancer(f, None, 500, 505)
        self.assertEqual([a[1:] for a in f.appels_de("sortie")],
                         [("PO1", {"unites": 3, "prix": self.cloture("A1", 505), "raison": "FIN_FENETRE"}),
                          ("PO2", {"unites": 4, "prix": self.cloture("A2", 505), "raison": "FIN_FENETRE"})])
        self.assertEqual(f.appels_de("solde"), [("solde", "PO1", S[505], 0), ("solde", "PO2", S[505], 0)])
        self.assertEqual(sim["trades"], [{"id": "PO1", "cle": "A1", "R_net": 0.5, "raison": "FIN_FENETRE", "fin_fenetre": True},
                                         {"id": "PO2", "cle": "A2", "R_net": 0.5, "raison": "FIN_FENETRE", "fin_fenetre": True}])
        self.assertEqual(sim["courbe"][-1], 1010.0)         # après les deux soldes
        self.assertEqual(sim["expo"][-1], 0.0)

    def test_positions_soldees_dans_l_ordre_de_leurs_identifiants(self):
        S = self.S
        f = FauxPoche(ouvertures={S[502]: [("PO2", "A2", 4), ("PO3", "A3", 5), ("PO1", "A1", 3)]})
        sim = self.lancer(f, None, 500, 505)
        self.assertEqual([a[1] for a in f.appels_de("sortie")], ["PO1", "PO2", "PO3"])
        self.assertEqual([t["id"] for t in sim["trades"]], ["PO1", "PO2", "PO3"])

    def test_trades_normaux_puis_trades_de_fin_de_fenetre(self):
        S = self.S
        f = FauxPoche(clotures={S[501]: [{"id": "T1", "R_net": 1.0}]}, ouvertures={S[503]: [("PO1", "A1", 2)]})
        sim = self.lancer(f)
        self.assertEqual([(t["id"], t["fin_fenetre"]) for t in sim["trades"]], [("T1", False), ("PO1", True)])


# ───────────────────────────── Simulation avec la production réelle ─────────────────────────────

class TestSimulerProduction(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()
        self.S = self.d["seances"]
        self.chrono = chrono_du_jeu()

    def sim(self, i0=420, i1=700, p=None, d=None, chrono=None):
        return rt.simuler(d or self.d, p or self.p, chrono or self.chrono, i0, i1)

    def test_structure_et_comptabilite(self):
        i0, i1 = 420, 700
        sim = self.sim(i0, i1)
        n = i1 - i0 + 1
        self.assertEqual((len(sim["courbe"]), len(sim["expo"]), len(sim["indice"])), (n + 1, n + 1, n + 1))
        self.assertEqual(sim["courbe"][0], 10000.0)
        self.assertEqual((sim["expo"][0], sim["expo"][-1]), (0.0, 0.0))
        idx = self.d["toutes"]["IDX"]["S"]["c"]
        self.assertEqual((sim["indice"][0], sim["indice"][-1]), (idx[i0 - 1], idx[i1]))
        self.assertEqual((sim["debut"], sim["fin"]), (self.S[i0].isoformat(), self.S[i1].isoformat()))
        trades = sim["trades"]
        self.assertGreater(len(trades), 5)
        for t in trades:
            self.assertEqual(set(t), {"id", "cle", "jambe", "date_entree", "date_sortie", "entree", "sortie_moy", "unites", "pnl_eur", "R_net",
                                      "raison", "tp1_pris", "sessions", "fin_fenetre"})
            self.assertGreaterEqual(t["date_entree"], sim["debut"])
            self.assertLessEqual(t["date_sortie"], sim["fin"])
            self.assertEqual(t["jambe"], "systematique")
        # tout est clos à la fin : l'équité finale est le capital plus les plus-values nettes de coûts
        pnl = sum(t["pnl_eur"] for t in trades)
        self.assertAlmostEqual(sim["courbe"][-1] - sim["capital"], pnl, delta=0.006 * len(trades))
        fins = [t for t in trades if t["fin_fenetre"]]
        self.assertTrue(all(t["raison"] == "FIN_FENETRE" and t["date_sortie"] == sim["fin"] for t in fins))
        self.assertTrue(all(t["raison"] != "FIN_FENETRE" for t in trades if not t["fin_fenetre"]))
        pr = sim["propositions"]
        self.assertEqual(pr["executees"], len(trades))
        self.assertGreaterEqual(pr["deposees"], pr["validees"])
        self.assertGreaterEqual(pr["validees"], pr["executees"])
        self.assertGreaterEqual(sum(pr["rejets"].values()), pr["deposees"] - pr["validees"])
        self.assertTrue(all(0.0 <= x <= 1.0 for x in sim["expo"]))
        self.assertGreater(max(sim["expo"]), 0.0)

    def test_deterministe_et_sans_etat_cache_entre_fenetres(self):
        a = self.sim(420, 700)
        b = self.sim(500, 600)
        c = self.sim(420, 700)
        self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(c, sort_keys=True, default=str))
        self.assertEqual(self.sim(500, 600), b)
        self.assertNotEqual(a["trades"], b["trades"])

    def test_aucun_regard_vers_l_avenir_donnees_tronquees(self):
        i0, i1 = 420, 650
        pleine = self.sim(i0, i1)
        brut = copy.deepcopy(self.brut)
        for serie in brut["series"].values():
            serie["barres"] = serie["barres"][:i1 + 1]
        d2 = rt.preparer_donnees(brut, self.p)
        self.assertEqual(len(d2["seances"]), i1 + 1)
        coupee = self.sim(i0, i1, d=d2, chrono=rt.Chronologies(d2).pour(self.p))
        for cle in ("trades", "courbe", "expo", "indice", "propositions", "gels", "arret", "capital"):
            self.assertEqual(pleine[cle], coupee[cle], cle)

    def test_aucun_regard_vers_l_avenir_donnees_remplacees(self):
        i0, i1 = 420, 600
        pleine = self.sim(i0, i1)
        autre = rt._avenir_modifie(self.brut, 7, i1, 800)
        for cle, serie in autre["series"].items():
            self.assertEqual(serie["barres"][:i1 + 1], self.brut["series"][cle]["barres"][:i1 + 1])
            self.assertNotEqual(serie["barres"][i1 + 1:], self.brut["series"][cle]["barres"][i1 + 1:])
        d2 = rt.preparer_donnees(autre, self.p)
        modifiee = self.sim(i0, i1, d=d2, chrono=rt.Chronologies(d2).pour(self.p))
        for cle in ("trades", "courbe", "expo", "indice", "propositions", "gels", "arret"):
            self.assertEqual(pleine[cle], modifiee[cle], cle)

    def test_avenir_modifie_reste_continu(self):
        i = 300
        autre = rt._avenir_modifie(self.brut, 9, i, 800)
        for cle, serie in autre["series"].items():
            avant, apres = serie["barres"][i], serie["barres"][i + 1]
            self.assertEqual(avant, self.brut["series"][cle]["barres"][i])
            self.assertLess(abs(apres[1] / avant[4] - 1), 0.08, cle)       # pas de saut : la série reste exploitable
            self.assertEqual(apres[0], self.brut["series"][cle]["barres"][i + 1][0])
        d2 = rt.preparer_donnees(autre, self.p)
        self.assertEqual(d2["exclues"], {})

    def test_gel_reel_aucune_entree_pendant_la_revue(self):
        q = copy.deepcopy(self.p)
        q["disjoncteurs"].update(dd_demi_risque=0.003, dd_gel=0.006, dd_reprise=0.001)
        self.assertEqual(po.valider_params(q), [])
        sim = self.sim(420, 799, p=q)
        self.assertGreaterEqual(len(sim["gels"]), 2)
        for g in sim["gels"]:
            k = self.S.index(dt.date.fromisoformat(g))
            pendant = [t["date_entree"] for t in sim["trades"] if g < t["date_entree"] <= self.S[min(k + 20, 799)].isoformat()]
            self.assertEqual(pendant, [], g)
        k0 = self.S.index(dt.date.fromisoformat(sim["gels"][0]))
        self.assertTrue(any(t["date_entree"] > self.S[k0 + 20].isoformat() for t in sim["trades"]), "le gel est levé : les entrées reprennent")

    def test_couts_nuls_ne_diminuent_pas_le_rendement(self):
        q = rt._p_couts(self.p, 0.0)
        gratuit = self.sim(420, 799, p=q)
        reel = self.sim(420, 799)
        self.assertGreaterEqual(gratuit["courbe"][-1], reel["courbe"][-1])
        self.assertNotEqual(gratuit["courbe"][-1], reel["courbe"][-1])


# ───────────────────────────── Mesures ─────────────────────────────

def sim_fictive(courbe, indice, expo, trades=(), gels=(), arret=None):
    return {"courbe": courbe, "indice": indice, "expo": expo, "trades": list(trades), "gels": list(gels), "arret": arret}


def trade_fictif(r, fin=False):
    return {"R_net": r, "fin_fenetre": fin}


class TestMesures(unittest.TestCase):
    def test_compteurs_au_format_de_la_poche(self):
        c = rt.compteurs_de([trade_fictif(r) for r in (2.0, -1.0, 0.0, 0.5, -0.25)])
        self.assertEqual(c, {"n": 5, "gagnants": 2, "perdants": 2, "somme_r": 1.25, "somme_r2": 5.3125, "gains_r": 2.5, "pertes_r": 1.25})
        k = po.kpi(c)
        self.assertEqual((k["n"], k["esperance_r"], k["taux_reussite"], k["gain_moyen_r"], k["perte_moyenne_r"]), (5, 0.25, 0.4, 1.25, 0.625))
        self.assertEqual(rt.compteurs_de([]), {"n": 0, "gagnants": 0, "perdants": 0, "somme_r": 0.0, "somme_r2": 0.0, "gains_r": 0.0, "pertes_r": 0.0})

    def test_esperance_sans_les_meilleurs(self):
        trades = [trade_fictif(r) for r in (1.0, -2.0, 3.0, -1.0, 1.0)]
        self.assertAlmostEqual(rt.esperance_sans_meilleurs(trades, 0), 0.4)
        self.assertAlmostEqual(rt.esperance_sans_meilleurs(trades, 1), -0.25)
        self.assertAlmostEqual(rt.esperance_sans_meilleurs(trades, 2), -2 / 3)
        self.assertAlmostEqual(rt.esperance_sans_meilleurs(trades, 4), -2.0)
        self.assertIsNone(rt.esperance_sans_meilleurs(trades, 5))
        self.assertIsNone(rt.esperance_sans_meilleurs([], 0))

    def test_part_des_gains_due_aux_meilleurs(self):
        trades = [trade_fictif(r) for r in (1.0, -2.0, 3.0, 0.0, 1.0)]
        self.assertAlmostEqual(rt.part_gains_des_meilleurs(trades, 1), 0.6)
        self.assertAlmostEqual(rt.part_gains_des_meilleurs(trades, 2), 0.8)
        self.assertAlmostEqual(rt.part_gains_des_meilleurs(trades, 3), 1.0)
        self.assertAlmostEqual(rt.part_gains_des_meilleurs(trades, 10), 1.0)
        self.assertIsNone(rt.part_gains_des_meilleurs([trade_fictif(-1.0), trade_fictif(0.0)], 3))
        self.assertIsNone(rt.part_gains_des_meilleurs([], 3))

    def test_indice_detenu_a_la_meme_exposition(self):
        # l'exposition de la veille au soir s'applique au mouvement du jour : 100 → 110 (exposé à 0 %), 110 → 99 (exposé à 50 %), 99 → 99
        sim = sim_fictive([100, 100, 100, 100], [100, 110, 99, 99], [0.0, 0.5, 1.0, 0.0])
        self.assertAlmostEqual(rt.rendement_indice_expose(sim), -0.05)
        sim = sim_fictive([100] * 3, [100, 110, 99], [1.0, 0.0, 0.0])
        self.assertAlmostEqual(rt.rendement_indice_expose(sim), 0.10)
        sim = sim_fictive([100] * 3, [100, 110, 121], [1.0, 1.0, 1.0])
        self.assertAlmostEqual(rt.rendement_indice_expose(sim), 0.21)
        sim = sim_fictive([100] * 3, [100, 110, 121], [0.0, 0.0, 0.0])
        self.assertEqual(rt.rendement_indice_expose(sim), 0.0)

    def test_agregat_de_fenetres_consecutives(self):
        w1 = sim_fictive([100, 110, 99], [100, 105, 102], [0.0, 0.5, 0.0], [trade_fictif(2.0), trade_fictif(-1.0, True)], gels=["2026-01-05"])
        w2 = sim_fictive([100, 120], [100, 95], [0.0, 0.0], [trade_fictif(-0.5)], arret={"date": "2026-02-02", "motifs": ["X"]})
        a = rt.agreger([w1, w2])
        self.assertEqual((a["n_fenetres"], a["n_seances"]), (2, 3))
        self.assertAlmostEqual(a["rendement"], 0.99 * 1.2 - 1)                     # fenêtres chaînées, chacune repartant de son capital
        self.assertAlmostEqual(a["drawdown_max"], 1 - 0.99 / 1.10)                # du pic 1,10 au creux 0,99
        self.assertAlmostEqual(a["rendement_indice"], 1.02 * 0.95 - 1)
        expose = (1 + 0.5 * (102 / 105 - 1)) - 1
        self.assertAlmostEqual(a["rendement_indice_expose"], expose)
        self.assertAlmostEqual(a["ecart_expose"], (0.99 * 1.2) - (1 + expose))
        self.assertAlmostEqual(a["exposition_moyenne"], 0.5 / 3)
        self.assertEqual((a["gels"], a["arret"], a["fin_fenetre"], a["fenetres_positives"]), (1, {"date": "2026-02-02", "motifs": ["X"]}, 1, 1))
        self.assertEqual([t["R_net"] for t in a["trades"]], [2.0, -1.0, -0.5])
        self.assertEqual(a["kpi"], po.kpi(rt.compteurs_de(a["trades"])))

    def test_l_exposition_moyenne_ignore_l_etat_d_ouverture(self):
        a = rt.agreger([sim_fictive([100, 100, 100], [100, 100, 100], [0.9, 0.2, 0.4])])
        self.assertEqual(a["n_seances"], 2)
        self.assertAlmostEqual(a["exposition_moyenne"], 0.3)          # (0,2 + 0,4) / 2 : la séance 0 est l'état initial, pas une séance

    def test_le_drawdown_se_mesure_sur_la_courbe_chainee(self):
        w1 = sim_fictive([100, 120], [100, 100], [0.0, 0.0])
        w2 = sim_fictive([100, 90, 100], [100, 100, 100], [0.0, 0.0, 0.0])
        a = rt.agreger([w1, w2])
        self.assertAlmostEqual(a["drawdown_max"], 0.10)                          # 1,2 → 1,08 : creux de la 2e fenêtre sous le pic de la 1re
        self.assertAlmostEqual(a["rendement"], 1.2 * 1.0 - 1)

    def test_agregat_vide_et_premier_arret_garde(self):
        a = rt.agreger([])
        self.assertEqual((a["n_fenetres"], a["n_seances"], a["rendement"], a["drawdown_max"]), (0, 0, 0.0, 0.0))
        self.assertIsNone(a["exposition_moyenne"])
        self.assertEqual(a["kpi"]["n"], 0)
        w = lambda d: sim_fictive([100, 100], [100, 100], [0.0, 0.0], arret={"date": d, "motifs": []})
        self.assertEqual(rt.agreger([sim_fictive([100, 100], [100, 100], [0.0, 0.0]), w("a"), w("b")])["arret"]["date"], "a")

    def test_fenetre_a_r_total_nul_non_positive(self):
        w = sim_fictive([100, 100], [100, 100], [0.0, 0.0], [trade_fictif(1.0), trade_fictif(-1.0)])
        self.assertEqual(rt.agreger([w])["fenetres_positives"], 0)
        w = sim_fictive([100, 100], [100, 100], [0.0, 0.0])
        self.assertEqual(rt.agreger([w])["fenetres_positives"], 0)

    def test_couts_multiplies_sans_toucher_aux_parametres(self):
        brut, prives, p, d = jeu()
        q = rt._p_couts(p, 2.0)
        self.assertEqual(q["frais"], {"pct_par_ordre": 2 * p["frais"]["pct_par_ordre"], "spread_pct": 2 * p["frais"]["spread_pct"]})
        self.assertEqual(rt._p_couts(p, 0.0)["frais"], {"pct_par_ordre": 0.0, "spread_pct": 0.0})
        self.assertEqual(p["frais"], {"pct_par_ordre": 0.001, "spread_pct": 0.001})
        self.assertIsNot(q["signal"], p["signal"])
        q["signal"]["cassure"] = 1
        self.assertEqual(p["signal"]["cassure"], 55)
        r = rt._p_couts(p, 1.0)
        self.assertEqual({k: v for k, v in r.items() if k != "frais"}, {k: v for k, v in p.items() if k != "frais"})


# ───────────────────────────── Fenêtres et sélection ─────────────────────────────

class TestFenetres(unittest.TestCase):
    def test_exemples(self):
        fen = rt.fenetres_walk_forward(2000, 420, 756, 252)
        self.assertEqual([f["oos"] for f in fen], [(1176, 1427), (1428, 1679), (1680, 1931)])
        self.assertEqual([f["is"] for f in fen], [(420, 1175), (672, 1427), (924, 1679)])
        fen = rt.fenetres_walk_forward(800, 420, 126, 63)
        self.assertEqual([f["oos"] for f in fen], [(546, 608), (609, 671), (672, 734), (735, 797)])
        self.assertEqual([f["is"] for f in fen], [(420, 545), (483, 608), (546, 671), (609, 734)])

    def test_sans_apprentissage_les_tests_commencent_a_la_premiere_seance(self):
        fen = rt.fenetres_walk_forward(800, 420, 0, 63)
        self.assertEqual([f["oos"] for f in fen][:2], [(420, 482), (483, 545)])
        self.assertEqual(len(fen), 6)
        self.assertTrue(all(f["is"] is None for f in fen))

    def test_seules_les_fenetres_entieres_sont_gardees(self):
        self.assertEqual(len(rt.fenetres_walk_forward(924, 420, 126, 63)), 6)
        self.assertEqual(len(rt.fenetres_walk_forward(923, 420, 126, 63)), 5)
        self.assertEqual(rt.fenetres_walk_forward(608, 420, 126, 63), [])
        self.assertEqual(len(rt.fenetres_walk_forward(609, 420, 126, 63)), 1)
        self.assertEqual(rt.fenetres_walk_forward(100, 420, 126, 63), [])

    def test_tests_contigus_sans_recouvrement_et_apprentissage_juste_avant(self):
        for n in (700, 1000, 1337, 2200):
            for is_, oos in ((126, 21), (126, 63), (300, 100), (756, 252), (0, 50)):
                with self.subTest(n=n, is_=is_, oos=oos):
                    fen = rt.fenetres_walk_forward(n, 420, is_, oos)
                    for a, b in zip(fen, fen[1:]):
                        self.assertEqual(b["oos"][0], a["oos"][1] + 1)
                    for f in fen:
                        self.assertEqual(f["oos"][1] - f["oos"][0] + 1, oos)
                        self.assertLessEqual(f["oos"][1], n - 1)
                        self.assertGreaterEqual(f["oos"][0], 420 + is_)
                        if is_:
                            self.assertEqual(f["is"][1], f["oos"][0] - 1)
                            self.assertEqual(f["is"][1] - f["is"][0] + 1, is_)
                            self.assertGreaterEqual(f["is"][0], 420)
                    if fen:
                        self.assertLess(n - 1 - fen[-1]["oos"][1], oos)          # aucune fenêtre entière n'est laissée de côté


class TestSelection(unittest.TestCase):
    def test_score_borne_basse(self):
        k = {"n": 30, "esperance_r": 0.5, "erreur_type_r": 0.125}
        self.assertEqual(rt.score_apprentissage(k), 0.375)
        self.assertEqual(rt.score_apprentissage({**k, "n": 20}), 0.375)
        self.assertIsNone(rt.score_apprentissage({**k, "n": 19}))
        self.assertIsNone(rt.score_apprentissage({**k, "esperance_r": None}))
        self.assertIsNone(rt.score_apprentissage({**k, "erreur_type_r": None}))
        self.assertEqual(rt.score_apprentissage({"n": 25, "esperance_r": -0.25, "erreur_type_r": 0.25}), -0.5)

    def test_choix_meilleur_score_puis_proximite_de_la_production(self):
        base = {"id": 3, "ecarts": 0}
        ap = [{"id": 0, "ecarts": 2, "score": 0.5}, {"id": 1, "ecarts": 1, "score": 0.5}, {"id": 3, "ecarts": 0, "score": 0.5},
              {"id": 2, "ecarts": 1, "score": None}]
        self.assertEqual(rt.choisir(ap, base), (3, "PRODUCTION"))
        ap[1]["score"] = 0.6
        self.assertEqual(rt.choisir(ap, base), (1, "MEILLEUR_SCORE"))
        ap[0]["score"] = 0.6
        self.assertEqual(rt.choisir(ap, base), (1, "MEILLEUR_SCORE"))                      # à score égal, le plus proche de la production
        ap[0]["ecarts"] = 1
        self.assertEqual(rt.choisir(ap, base), (0, "MEILLEUR_SCORE"))                      # puis la première de la grille
        ap[2]["score"] = 0.6
        self.assertEqual(rt.choisir(ap, base), (3, "PRODUCTION"))

    def test_scores_negatifs_le_moins_mauvais_gagne(self):
        base = {"id": 0, "ecarts": 0}
        ap = [{"id": 0, "ecarts": 0, "score": -0.5}, {"id": 1, "ecarts": 1, "score": -0.2}, {"id": 2, "ecarts": 1, "score": -0.9}]
        self.assertEqual(rt.choisir(ap, base), (1, "MEILLEUR_SCORE"))

    def test_un_score_nul_est_eligible(self):
        base = {"id": 0, "ecarts": 0}
        ap = [{"id": 0, "ecarts": 0, "score": -0.5}, {"id": 1, "ecarts": 1, "score": 0.0}]
        self.assertEqual(rt.choisir(ap, base), (1, "MEILLEUR_SCORE"))
        self.assertEqual(rt.choisir([{"id": 0, "ecarts": 0, "score": 0.0}], base), (0, "PRODUCTION"))

    def test_aucune_combinaison_eligible_la_production_reste(self):
        base = {"id": 2, "ecarts": 0}
        self.assertEqual(rt.choisir([{"id": 0, "ecarts": 1, "score": None}, {"id": 2, "ecarts": 0, "score": None}], base), (2, "AUCUNE_ELIGIBLE"))
        self.assertEqual(rt.choisir([], base), (2, "AUCUNE_ELIGIBLE"))


# ───────────────────────────── Verdict ─────────────────────────────

MESURES_OK = {"n_trades": 100, "esperance_r": 0.2, "esperance_r_x2": 0.1, "esperance_sans_meilleurs": 0.1, "part_fenetres_positives": 0.8,
              "part_combos_positifs": 0.7, "ecart_expose": 0.05, "arret": False}


def agregat_fictif(esperance, n=50, fen_pos=3, n_fen=4, ecart=0.1, arret=None, trades=()):
    return {"kpi": {"n": n, "esperance_r": esperance}, "fenetres_positives": fen_pos, "n_fenetres": n_fen, "ecart_expose": ecart,
            "arret": arret, "trades": list(trades)}


class TestVerdict(unittest.TestCase):
    def verdict(self, **changes):
        return rt.evaluer_verdict({**MESURES_OK, **changes})

    def test_seuils_ecrits_avant_les_resultats(self):
        self.assertEqual(rt.SEUILS, {"trades_min": 40, "trades_min_is": 20, "meilleurs_retires": 3, "fenetres_positives_min": 0.5,
                                     "plateau_min": 0.5, "cout_multiple": 2.0})

    def test_tout_reussi_non_rejetee(self):
        v = self.verdict()
        self.assertEqual((v["verdict"], v["raisons"]), ("NON_REJETEE", []))
        self.assertTrue(all(c["ok"] is True for c in v["criteres"]))

    def test_une_valeur_absente_n_est_ni_reussie_ni_echouee(self):
        v = self.verdict(part_combos_positifs=None, part_fenetres_positives=None)
        c = {x["code"]: x for x in v["criteres"]}
        self.assertIsNone(c["PLATEAU"]["ok"])
        self.assertIsNone(c["FENETRES"]["ok"])
        self.assertEqual((v["verdict"], v["raisons"]), ("NON_CONCLUANT", ["FENETRES", "PLATEAU"]))

    def test_chaque_critere_lit_son_seuil_et_le_dit_dans_son_libelle(self):
        nouveaux = {"trades_min": 25, "cout_multiple": 3.0, "meilleurs_retires": 2, "fenetres_positives_min": 0.3, "plateau_min": 0.9}
        with mock.patch.dict(rt.SEUILS, nouveaux):
            v = self.verdict(n_trades=25, part_fenetres_positives=0.4, part_combos_positifs=0.6)
        c = {x["code"]: x for x in v["criteres"]}
        self.assertEqual((c["TRADES_SUFFISANTS"]["libelle"], c["TRADES_SUFFISANTS"]["seuil"], c["TRADES_SUFFISANTS"]["ok"]),
                         ("au moins 25 trades hors échantillon", 25, True))
        self.assertEqual(c["COUTS_DOUBLES"]["libelle"], "espérance encore positive avec des coûts ×3")
        self.assertEqual(c["SANS_LES_MEILLEURS"]["libelle"], "espérance encore positive sans les 2 meilleurs trades")
        self.assertEqual((c["FENETRES"]["seuil"], c["FENETRES"]["ok"]), (0.3, True))
        self.assertEqual((c["PLATEAU"]["seuil"], c["PLATEAU"]["ok"]), (0.9, False))
        self.assertEqual((v["verdict"], v["raisons"]), ("NON_CONCLUANT", ["PLATEAU"]))

    def test_criteres_ordre_types_unites_valeurs_et_seuils(self):
        v = self.verdict()
        self.assertEqual([(c["code"], c["type"], c["unite"]) for c in v["criteres"]],
                         [("TRADES_SUFFISANTS", "ROBUSTESSE", "n"), ("ESPERANCE_POSITIVE", "ELIMINATOIRE", "R"),
                          ("PAS_D_ARRET", "ELIMINATOIRE", "oui/non"), ("BAT_L_INDICE_EXPOSE", "ELIMINATOIRE", "pct"),
                          ("COUTS_DOUBLES", "ROBUSTESSE", "R"), ("SANS_LES_MEILLEURS", "ROBUSTESSE", "R"),
                          ("FENETRES", "ROBUSTESSE", "pct"), ("PLATEAU", "ROBUSTESSE", "pct")])
        self.assertEqual([(c["valeur"], c["seuil"]) for c in v["criteres"]],
                         [(100, 40), (0.2, 0.0), (False, False), (0.05, 0.0), (0.1, 0.0), (0.1, 0.0), (0.8, 0.5), (0.7, 0.5)])
        self.assertIn("40", v["criteres"][0]["libelle"])
        self.assertIn("×2", v["criteres"][4]["libelle"])
        self.assertIn("3 meilleurs", v["criteres"][5]["libelle"])

    def test_frontieres_de_chaque_critere(self):
        cas = [
            ({"n_trades": 40}, "NON_REJETEE", []),
            ({"n_trades": 39}, "NON_CONCLUANT", ["TRADES_SUFFISANTS"]),
            ({"esperance_r": 1e-9}, "NON_REJETEE", []),
            ({"esperance_r": 0.0}, "REJETEE", ["ESPERANCE_POSITIVE"]),
            ({"esperance_r": -0.01}, "REJETEE", ["ESPERANCE_POSITIVE"]),
            ({"esperance_r": None}, "NON_CONCLUANT", ["ESPERANCE_POSITIVE"]),
            ({"arret": True}, "REJETEE", ["PAS_D_ARRET"]),
            ({"ecart_expose": 1e-9}, "NON_REJETEE", []),
            ({"ecart_expose": 0.0}, "REJETEE", ["BAT_L_INDICE_EXPOSE"]),
            ({"ecart_expose": -0.1}, "REJETEE", ["BAT_L_INDICE_EXPOSE"]),
            ({"ecart_expose": None}, "NON_CONCLUANT", ["BAT_L_INDICE_EXPOSE"]),
            ({"esperance_r_x2": 1e-9}, "NON_REJETEE", []),
            ({"esperance_r_x2": 0.0}, "NON_CONCLUANT", ["COUTS_DOUBLES"]),
            ({"esperance_r_x2": None}, "NON_CONCLUANT", ["COUTS_DOUBLES"]),
            ({"esperance_sans_meilleurs": 1e-9}, "NON_REJETEE", []),
            ({"esperance_sans_meilleurs": 0.0}, "NON_CONCLUANT", ["SANS_LES_MEILLEURS"]),
            ({"esperance_sans_meilleurs": None}, "NON_CONCLUANT", ["SANS_LES_MEILLEURS"]),
            ({"part_fenetres_positives": 0.5}, "NON_REJETEE", []),
            ({"part_fenetres_positives": 0.49}, "NON_CONCLUANT", ["FENETRES"]),
            ({"part_fenetres_positives": None}, "NON_CONCLUANT", ["FENETRES"]),
            ({"part_combos_positifs": 0.5}, "NON_REJETEE", []),
            ({"part_combos_positifs": 0.49}, "NON_CONCLUANT", ["PLATEAU"]),
            ({"part_combos_positifs": None}, "NON_CONCLUANT", ["PLATEAU"]),
        ]
        for changes, attendu, raisons in cas:
            with self.subTest(changes=changes):
                v = self.verdict(**changes)
                self.assertEqual((v["verdict"], v["raisons"]), (attendu, raisons))

    def test_rejetee_seulement_avec_assez_de_trades(self):
        v = self.verdict(n_trades=39, esperance_r=-1.0)
        self.assertEqual((v["verdict"], v["raisons"]), ("NON_CONCLUANT", ["TRADES_SUFFISANTS", "ESPERANCE_POSITIVE"]))
        v = self.verdict(n_trades=40, esperance_r=-1.0)
        self.assertEqual((v["verdict"], v["raisons"]), ("REJETEE", ["ESPERANCE_POSITIVE"]))

    def test_un_critere_eliminatoire_non_evalue_ne_rejette_pas(self):
        v = self.verdict(esperance_r=None, ecart_expose=None)
        self.assertEqual(v["verdict"], "NON_CONCLUANT")

    def test_une_robustesse_en_echec_ne_rejette_pas(self):
        v = self.verdict(esperance_r_x2=-1.0, esperance_sans_meilleurs=-1.0, part_fenetres_positives=0.0, part_combos_positifs=0.0)
        self.assertEqual((v["verdict"], v["raisons"]), ("NON_CONCLUANT", ["COUTS_DOUBLES", "SANS_LES_MEILLEURS", "FENETRES", "PLATEAU"]))

    def test_raisons_dans_l_ordre_des_criteres(self):
        v = self.verdict(arret=True, esperance_r=-1.0, part_combos_positifs=None)
        self.assertEqual(v["raisons"], ["ESPERANCE_POSITIVE", "PAS_D_ARRET", "PLATEAU"])

    def test_jamais_de_validation(self):
        for changes in ({}, {"esperance_r": -1.0}, {"n_trades": 3}):
            self.assertIn(self.verdict(**changes)["verdict"], ("REJETEE", "NON_CONCLUANT", "NON_REJETEE"))
        self.assertEqual(set(rt.LIBELLES_VERDICT), {"REJETEE", "NON_CONCLUANT", "NON_REJETEE"})
        self.assertEqual(set(rt.SUITE), set(rt.LIBELLES_VERDICT))
        for texte in list(rt.LIBELLES_VERDICT.values()) + list(rt.SUITE.values()) + list(rt.LIMITES):
            self.assertNotIn("validée", texte.lower().replace("pas une validation", "").replace("n'est pas une validation", ""))

    def test_mesures_du_verdict_depuis_un_walk_forward(self):
        trades = [trade_fictif(r) for r in (3.0, 2.0, 1.0, -1.0, -2.0)]
        wf = {"base": agregat_fictif(0.3, n=50, fen_pos=3, n_fen=4, ecart=0.07, trades=trades),
              "surface": {0: agregat_fictif(0.2), 1: agregat_fictif(-0.1), 2: agregat_fictif(None), 3: agregat_fictif(0.0)},
              "couts": {"x2": agregat_fictif(0.11)}, "reglage": True}
        self.assertEqual(rt.mesures_du_verdict(wf), {"n_trades": 50, "esperance_r": 0.3, "esperance_r_x2": 0.11, "esperance_sans_meilleurs": -1.5,
                                                     "part_fenetres_positives": 0.75, "part_combos_positifs": 0.25, "ecart_expose": 0.07, "arret": False})
        wf["reglage"] = False
        self.assertIsNone(rt.mesures_du_verdict(wf)["part_combos_positifs"])
        wf["base"] = agregat_fictif(0.3, n_fen=0, fen_pos=0, arret={"date": "2026-01-05", "motifs": []}, trades=trades)
        m = rt.mesures_du_verdict(wf)
        self.assertIsNone(m["part_fenetres_positives"])
        self.assertIs(m["arret"], True)


# ───────────────────────────── Walk-forward ─────────────────────────────

class ChronosVides:
    """Remplace Chronologies : aucun signal, donc des simulations presque instantanées (la structure est seule en jeu)."""

    def __init__(self, donnees, progression=None):
        pass

    def pour(self, q):
        return {}


class TestWalkForward(unittest.TestCase):
    def setUp(self):
        self.brut, self.prives, self.p, self.d = jeu()

    def erreur(self, *a, **kw):
        with self.assertRaises(rt.ErreurRetrotest) as c:
            rt.walk_forward(*a, **kw)
        return c.exception

    def test_grille_refusee_code_2(self):
        e = self.erreur(self.d, self.p, {"signal.cassure": [40, 80]}, 126, 63)
        self.assertEqual(e.code, 2)
        self.assertIn("grille refusée", e.message)
        self.assertEqual(len(e.details["erreurs"]), 1)

    def test_une_grille_demande_un_apprentissage(self):
        e = self.erreur(self.d, self.p, copy.deepcopy(GRILLE_2X2), 0, 63)
        self.assertEqual(e.code, 2)
        self.assertIn("apprentissage", e.message)

    def test_fenetres_trop_courtes_refusees(self):
        for is_, oos in ((125, 63), (1, 63), (126, 20), (126, 0)):
            with self.subTest(is_=is_, oos=oos):
                e = self.erreur(self.d, self.p, copy.deepcopy(GRILLE_2X2), is_, oos)
                self.assertEqual(e.code, 2)
                self.assertIn("fenêtres", e.message)
        e = self.erreur(self.d, self.p, None, 0, 20)
        self.assertEqual(e.code, 2)

    def test_les_longueurs_minimales_sont_acceptees(self):
        with mock.patch.object(rt, "Chronologies", ChronosVides):
            wf = rt.walk_forward(self.d, self.p, copy.deepcopy(GRILLE_2X2), rt.IS_SEANCES_MIN, rt.OOS_SEANCES_MIN)
            self.assertEqual((wf["is_seances"], wf["oos_seances"]), (126, 21))
            wf = rt.walk_forward(self.d, self.p, None, 0, rt.OOS_SEANCES_MIN)
            self.assertEqual((wf["is_seances"], wf["oos_seances"]), (0, 21))

    def test_la_production_est_la_combinaison_sans_ecart_meme_au_milieu_de_la_grille(self):
        grille = {"signal.cassure": [40, 55, 80], "sortie.tp1_r": [1.5, 2.0, 3.0]}
        with mock.patch.object(rt, "Chronologies", ChronosVides):
            wf = rt.walk_forward(self.d, self.p, grille, 126, 126)
        self.assertEqual(wf["base_id"], 4)
        self.assertEqual(wf["combinaisons"][4], {"id": 4, "valeurs": {"signal.cassure": 55, "sortie.tp1_r": 2.0}, "ecarts": 0})
        self.assertIs(wf["base"], wf["surface"][4])
        self.assertIs(wf["couts"]["x1"], wf["surface"][4])

    def test_chaque_simulation_recoit_la_chronologie_de_ses_propres_parametres(self):
        appels = []

        class Chronos:
            def __init__(self, donnees, progression=None):
                pass

            def pour(self, q):
                return {"reglage": (q["signal"]["cassure"], q["stop"]["atr_stop"])}

        def faux_simuler(donnees, q, chrono, i0, i1):
            appels.append(((q["signal"]["cassure"], q["stop"]["atr_stop"]), chrono, (i0, i1)))
            return sim_fictive([100.0, 100.0], [100.0, 100.0], [0.0, 0.0])

        grille = {"signal.cassure": [40, 55], "stop.atr_stop": [2.0, 2.5]}
        with mock.patch.object(rt, "Chronologies", Chronos), mock.patch.object(rt, "simuler", faux_simuler):
            rt.walk_forward(self.d, self.p, grille, 126, 126)
        tous = {(40, 2.0), (40, 2.5), (55, 2.0), (55, 2.5)}
        fenetres = rt.fenetres_walk_forward(len(self.d["seances"]), rt.premiere_seance(self.p), 126, 126)
        self.assertGreater(len(fenetres), 1)
        for w in fenetres:
            for nom in ("is", "oos"):
                self.assertEqual({r for r, _, f in appels if f == w[nom]}, tous, (nom, w[nom]))
        for reglage, chrono, fenetre in appels:
            self.assertEqual(chrono, {"reglage": reglage}, fenetre)

    def test_historique_trop_court_code_6(self):
        brut, prives, p, d = jeu(n_seances=450)
        e = self.erreur(d, p, copy.deepcopy(GRILLE_2X2), 126, 63)
        self.assertEqual(e.code, 6)
        self.assertEqual(e.message, "historique trop court : 450 séances, au moins 609 requises (420 d'échauffement, 126 d'apprentissage, 63 de test)")
        e = self.erreur(d, p, None, 0, 63)
        self.assertEqual(e.code, 6)
        self.assertIn("au moins 483 requises", e.message)

    def test_structure_avec_grille(self):
        wf = wf_petit()
        self.assertEqual((wf["reglage"], wf["is_seances"], wf["oos_seances"], wf["premiere"]), (True, 126, 63, 420))
        self.assertEqual([c["valeurs"] for c in wf["combinaisons"]],
                         [{"signal.cassure": 40, "sortie.tp1_r": 1.5}, {"signal.cassure": 40, "sortie.tp1_r": 2.0},
                          {"signal.cassure": 55, "sortie.tp1_r": 1.5}, {"signal.cassure": 55, "sortie.tp1_r": 2.0}])
        self.assertEqual(wf["base_id"], 3)
        self.assertEqual(len(wf["fenetres"]), 4)
        base = {"id": 3, "ecarts": 0}
        for f in wf["fenetres"]:
            w = f["fenetre"]
            self.assertEqual(sorted(f["tests"]), [0, 1, 2, 3])
            self.assertEqual([a["id"] for a in f["apprentissage"]], [0, 1, 2, 3])
            self.assertEqual([a["ecarts"] for a in f["apprentissage"]], [2, 1, 1, 0])
            for a in f["apprentissage"]:
                self.assertEqual(a["score"], rt.score_apprentissage(a["kpi"]))
            for i, sim in f["tests"].items():
                self.assertEqual((sim["i0"], sim["i1"]), w["oos"])
            self.assertEqual(w["is"][1], w["oos"][0] - 1)
            self.assertEqual((f["choisi"], f["raison"]), rt.choisir(f["apprentissage"], base))
        for i in range(4):
            self.assertEqual(wf["surface"][i], rt.agreger([f["tests"][i] for f in wf["fenetres"]]))
        self.assertIs(wf["base"], wf["surface"][3])
        self.assertIs(wf["couts"]["x1"], wf["base"])
        self.assertEqual(wf["choisi"], rt.agreger([f["tests"][f["choisi"]] for f in wf["fenetres"]]))
        self.assertEqual(wf["base"]["n_fenetres"], 4)

    def test_l_apprentissage_est_simule_sur_sa_fenetre_avec_chaque_combinaison(self):
        wf = wf_petit()
        f = wf["fenetres"][1]
        combos = rt.combinaisons(GRILLE_2X2, self.p)
        chronos = rt.Chronologies(self.d)
        for c in combos:
            kpi = rt.agreger([rt.simuler(self.d, c["p"], chronos.pour(c["p"]), *f["fenetre"]["is"])])["kpi"]
            self.assertEqual(f["apprentissage"][c["id"]]["kpi"], kpi)
            test = rt.simuler(self.d, c["p"], chronos.pour(c["p"]), *f["fenetre"]["oos"])
            self.assertEqual(f["tests"][c["id"]]["trades"], test["trades"])

    def test_sans_grille_aucun_reglage(self):
        wf = wf_sans_grille()
        self.assertEqual((wf["reglage"], wf["is_seances"], wf["base_id"], len(wf["fenetres"])), (False, 0, 0, 6))
        self.assertEqual(wf["combinaisons"], [{"id": 0, "valeurs": {}, "ecarts": 0}])
        for f in wf["fenetres"]:
            self.assertIsNone(f["fenetre"]["is"])
            self.assertEqual((f["apprentissage"], f["choisi"], f["raison"]), ([], 0, "AUCUNE_ELIGIBLE"))
        self.assertIs(wf["choisi"], wf["base"])
        self.assertEqual(wf["fenetres"][0]["fenetre"]["oos"], (420, 482))

    def test_sans_grille_la_simulation_recoit_une_copie_des_parametres(self):
        brut, prives, p, d = jeu()
        recus = []

        class Chronos:
            def __init__(self, donnees, progression=None):
                pass

            def pour(self, q):
                recus.append(q)
                return {}

        with mock.patch.object(rt, "Chronologies", Chronos):
            rt.walk_forward(d, p, None, 0, 63)
        self.assertTrue(recus)
        self.assertTrue(all(q is not p for q in recus), "les paramètres de l'appelant ne sont jamais transmis à la simulation")
        self.assertEqual(recus[0], p)

    def test_le_resultat_choisi_assemble_les_tests_des_combinaisons_retenues(self):
        def faux_simuler(donnees, q, chrono, i0, i1):
            r = q["signal"]["cassure"] / 100.0                      # un trade par fenêtre : +0,40 (cassure 40) ou +0,55 (cassure 55)
            return sim_fictive([100.0, 101.0], [100.0, 100.0], [0.0, 0.0], [trade_fictif(r)])

        with mock.patch.object(rt, "Chronologies", ChronosVides), mock.patch.object(rt, "simuler", faux_simuler), \
                mock.patch.object(rt, "choisir", lambda ap, base: (0, "MEILLEUR_SCORE")):
            wf = rt.walk_forward(self.d, self.p, {"signal.cassure": [40, 55]}, 126, 126)
        self.assertEqual((wf["base_id"], wf["reglage"], len(wf["fenetres"])), (1, True, 2))
        self.assertAlmostEqual(wf["base"]["kpi"]["esperance_r"], 0.55)
        self.assertAlmostEqual(wf["choisi"]["kpi"]["esperance_r"], 0.40)
        self.assertEqual((wf["choisi"]["n_fenetres"], wf["choisi"]["kpi"]["n"]), (2, 2))
        self.assertIs(wf["base"], wf["surface"][1])

    def test_sans_grille_l_apprentissage_demande_est_ignore(self):
        brut, prives, p, d = jeu()
        wf = rt.walk_forward(d, p, None, 756, 63)
        self.assertEqual((wf["is_seances"], wf["reglage"], len(wf["fenetres"])), (0, False, 6))

    def test_la_selection_ne_voit_que_l_apprentissage(self):
        autre = rt._avenir_modifie(self.brut, 5, 545, 800)                    # tout ce qui suit la fin du 1er apprentissage est remplacé
        d2 = rt.preparer_donnees(autre, self.p)
        wf2 = rt.walk_forward(d2, self.p, copy.deepcopy(GRILLE_2X2), 126, 63)
        f1, f2 = wf_petit()["fenetres"][0], wf2["fenetres"][0]
        self.assertEqual(f1["fenetre"], f2["fenetre"])
        self.assertEqual(f1["apprentissage"], f2["apprentissage"])
        self.assertEqual((f1["choisi"], f1["raison"]), (f2["choisi"], f2["raison"]))
        self.assertNotEqual(f1["tests"][3]["indice"], f2["tests"][3]["indice"], "le test, lui, voit d'autres données")

    def test_les_couts_reduisent_l_esperance_et_le_rendement(self):
        wf = wf_petit()
        c = wf["couts"]
        e = [c[n]["kpi"]["esperance_r"] for n in ("brut", "x1", "x2")]
        self.assertNotIn(None, e)
        self.assertGreaterEqual(e[0], e[1])
        self.assertGreaterEqual(e[1], e[2])
        self.assertGreater(e[0], e[2])
        r = [c[n]["rendement"] for n in ("brut", "x1", "x2")]
        self.assertGreater(r[0], r[1])
        self.assertGreater(r[1], r[2])
        chronos = rt.Chronologies(self.d)
        for nom, multiple in (("brut", 0.0), ("x2", 2.0)):
            q = rt._p_couts(self.p, multiple)
            attendu = rt.agreger([rt.simuler(self.d, q, chronos.pour(q), *f["fenetre"]["oos"]) for f in wf["fenetres"]])
            self.assertEqual(c[nom], attendu, nom)

    def test_progression_signalee(self):
        msgs = []
        rt.walk_forward(self.d, self.p, None, 0, 63, msgs.append)
        self.assertEqual([m for m in msgs if m.startswith("fenêtre")], [f"fenêtre {i}/6" for i in range(1, 7)])
        self.assertIn("signaux : nouveau réglage (1)", msgs)

    def test_bruit_pur_aucun_avantage_etabli(self):
        wf = wf_bruit()
        m = rt.mesures_du_verdict(wf)
        v = rt.evaluer_verdict(m)
        self.assertGreaterEqual(m["n_trades"], 40)
        self.assertEqual(v["verdict"], "REJETEE")
        self.assertIn("ESPERANCE_POSITIVE", v["raisons"])
        self.assertIsNone(m["part_combos_positifs"])

    def test_sans_grille_le_verdict_ne_peut_pas_etre_non_rejetee(self):
        for wf in (wf_sans_grille(), wf_bruit()):
            v = rt.evaluer_verdict(rt.mesures_du_verdict(wf))
            self.assertNotEqual(v["verdict"], "NON_REJETEE")
            self.assertIn("PLATEAU", v["raisons"])

    def test_univers_haussier_non_rejetee_ce_qui_n_est_pas_une_validation(self):
        wf = wf_tendance()
        m = rt.mesures_du_verdict(wf)
        v = rt.evaluer_verdict(m)
        self.assertEqual((v["verdict"], v["raisons"]), ("NON_REJETEE", []))
        self.assertGreaterEqual(m["n_trades"], 40)
        self.assertGreater(m["esperance_r"], 0)
        self.assertGreater(m["ecart_expose"], 0)
        self.assertIsNotNone(m["part_combos_positifs"])


# ───────────────────────────── Rapport ─────────────────────────────

class TestFormats(unittest.TestCase):
    def test_formats_de_lecture(self):
        self.assertEqual(rt._f(None), "n.d.")
        self.assertEqual(rt._f(1.2571), C.fmt_nombre(1.2571, 2))
        self.assertEqual(rt._f(1.2571, 3), C.fmt_nombre(1.2571, 3))
        self.assertEqual(rt._pc(None), "n.d.")
        self.assertEqual(rt._pc(0.655), C.fmt_pct(0.655, 1))
        self.assertEqual(rt._pc(0.655, 0), C.fmt_pct(0.655, 0))
        self.assertEqual(rt._rr(None), "n.d.")
        self.assertEqual(rt._rr(1.5), "+" + C.fmt_nombre(1.5, 2) + " R")
        self.assertEqual(rt._rr(-0.5), C.fmt_nombre(-0.5, 2) + " R")
        self.assertTrue(rt._rr(-0.5).startswith("−"))
        self.assertEqual(rt._rr(0), C.fmt_nombre(0, 2) + " R")
        self.assertEqual(rt._rr(1.23456, 3), "+" + C.fmt_nombre(1.23456, 3) + " R")
        self.assertEqual((rt._oui(None), rt._oui(True), rt._oui(False)), ("n.d.", "oui", "non"))
        self.assertEqual((rt._neg(None), rt._neg(0.5), rt._neg(-2)), (None, -0.5, 2))

    def test_arrondi_des_mesures_du_rapport(self):
        self.assertEqual(rt._a(0.123456789), 0.123457)
        self.assertEqual(rt._a(0.123456789, 4), 0.1235)
        self.assertEqual(rt._a(2), 2.0)
        self.assertIsInstance(rt._a(2), float)
        self.assertIsNone(rt._a(None))

    def test_valeur_d_un_critere_dans_son_unite(self):
        self.assertEqual(rt._valeur(None, "R"), "n.d.")
        self.assertEqual((rt._valeur(True, "oui/non"), rt._valeur(False, "oui/non")), ("oui", "non"))
        self.assertEqual(rt._valeur(48, "n"), "48")
        self.assertEqual(rt._valeur(0.5, "pct"), C.fmt_pct(0.5, 1))
        self.assertEqual(rt._valeur(1.1431, "R"), "+" + C.fmt_nombre(1.1431, 2) + " R")
        self.assertEqual(rt._valeur(0.0, "R"), C.fmt_nombre(0.0, 2) + " R")

    def test_signe_de_l_esperance(self):
        self.assertEqual(rt._signe({"significatif": False, "trades": 100}), "non établi")
        self.assertEqual(rt._signe({"significatif": True, "trades": 40}), "établi")
        self.assertEqual(rt._signe({"significatif": True, "trades": 39}), "non établi (moins de 40 trades)")
        with mock.patch.dict(rt.SEUILS, {"trades_min": 25}):
            self.assertEqual(rt._signe({"significatif": True, "trades": 24}), "non établi (moins de 25 trades)")
            self.assertEqual(rt._signe({"significatif": True, "trades": 25}), "établi")

    def test_lignes_de_surface(self):
        def ligne(i, e, ecarts=1):
            return {"id": i, "valeurs": {"x": i}, "ecarts": ecarts, "trades": 10, "esperance_r": e, "rendement": 0.0}
        surface = [ligne(i, 0.1 * i, 0 if i == 7 else 1) for i in range(12)]
        self.assertEqual([s["id"] for s in rt.lignes_surface(surface, 2)], [11, 10, 7, 1, 0])
        self.assertEqual([s["id"] for s in rt.lignes_surface(surface, 1)], [11, 7, 0])
        self.assertEqual([s["id"] for s in rt.lignes_surface(surface, 0)], [7], "aucune extrémité demandée : la production seule")
        self.assertEqual([s["id"] for s in rt.lignes_surface(surface, 6)], list(range(11, -1, -1)))
        surface[10]["esperance_r"] = None
        self.assertEqual([s["id"] for s in rt.lignes_surface(surface, 2)], [11, 9, 7, 1, 0])
        egalite = [ligne(3, 0.5), ligne(1, 0.5), ligne(2, 0.5, 0)]
        self.assertEqual([s["id"] for s in rt.lignes_surface(egalite, 1)], [1, 2, 3])
        self.assertEqual(rt.lignes_surface([], 5), [])


def trade_complet(r):
    """Un trade au format du journal de la poche (les champs que le rapport recopie)."""
    return {"cle": "A1", "date_entree": "2026-01-05", "date_sortie": "2026-02-02", "entree": 10.0, "sortie_moy": 11.0, "unites": 3, "R_net": r,
            "raison": "SORTIE_TEMPS", "tp1_pris": False, "sessions": 20, "fin_fenetre": False}


@functools.lru_cache(maxsize=None)
def wf_choix_force(sans_trade=(), signe=1):
    """Walk-forward où la sélection retient la combinaison 0 (cassure 40, +0,40 R) et non la production (cassure 55, +0,55 R) : seul le
    rapport est en jeu, les simulations sont remplacées par 24 trades par fenêtre (R = espérance ± 0,2, donc un score défini). `sans_trade` :
    parmi « apprentissage », « test_choisi », « test_production », les simulations qui n'ont aucun trade. `signe` : -1 pour des
    espérances négatives (le verdict est alors REJETEE : 96 trades hors échantillon)."""
    brut, prives, p, d = _jeu()

    def faux_simuler(donnees, q, chrono, i0, i1):
        r = q["signal"]["cassure"] / 100.0
        apprentissage = i1 - i0 + 1 == 126
        vide = ("apprentissage" in sans_trade and apprentissage) \
            or ("test_choisi" in sans_trade and not apprentissage and r == 0.40) \
            or ("test_production" in sans_trade and not apprentissage and r == 0.55)
        n = 0 if vide else 24
        return sim_fictive([100.0, 100.0 + r], [100.0, 100.0], [0.0, 0.0], [trade_complet(signe * r + 0.2 * (-1) ** i) for i in range(n)])

    with mock.patch.object(rt, "Chronologies", ChronosVides), mock.patch.object(rt, "simuler", faux_simuler), \
            mock.patch.object(rt, "choisir", lambda ap, base: (0, "MEILLEUR_SCORE")):
        return rt.walk_forward(d, p, {"signal.cassure": [40, 55]}, 126, 63)


class TestResume(unittest.TestCase):
    def test_resume_d_un_agregat(self):
        a = rt.agreger([sim_fictive([100, 110, 99], [100, 105, 102], [0.0, 0.5, 0.0], [trade_fictif(2.0), trade_fictif(-1.0, True)])])
        r = rt.resume_agregat(a)
        self.assertEqual(set(r), {"trades", "taux_reussite", "gain_moyen_r", "perte_moyenne_r", "payoff", "profit_factor", "esperance_r",
                                  "total_r", "ecart_type_r", "erreur_type_r", "t", "significatif", "rendement", "rendement_indice",
                                  "rendement_indice_expose", "ecart_expose", "exposition_moyenne", "drawdown_max", "gels", "arret",
                                  "trades_soldes_en_fin_de_fenetre", "fenetres", "fenetres_positives", "seances"})
        self.assertEqual((r["trades"], r["trades_soldes_en_fin_de_fenetre"], r["fenetres"], r["fenetres_positives"], r["seances"]), (2, 1, 1, 1, 2))
        self.assertEqual((r["esperance_r"], r["total_r"], r["taux_reussite"], r["gain_moyen_r"], r["perte_moyenne_r"]), (0.5, 1.0, 0.5, 2.0, 1.0))
        self.assertEqual(r["rendement"], round(-0.01, 6))
        self.assertEqual(r["drawdown_max"], round(1 - 0.99 / 1.10, 6))
        self.assertEqual(r["rendement_indice"], round(0.02, 6))
        self.assertEqual(r["exposition_moyenne"], 0.25)
        vide = rt.resume_agregat(rt.agreger([]))
        self.assertIsNone(vide["exposition_moyenne"])
        self.assertIsNone(vide["esperance_r"])

    def test_chaque_champ_du_resume_vient_de_sa_source(self):
        net = sim_fictive([100, 110, 99], [100, 105, 102], [0.0, 0.5, 0.0],
                          [trade_fictif(1.0), trade_fictif(1.1), trade_fictif(0.9), trade_fictif(1.0, True)], gels=["2026-01-05"])
        mauvaise = sim_fictive([100, 90], [100, 98], [0.0, 0.25], [trade_fictif(-0.2)], arret={"date": "2026-02-02", "motifs": ["X"]})
        bruite = sim_fictive([100, 101], [100, 100], [0.0, 0.0], [trade_fictif(r) for r in (1.0, -1.0, 0.5, -0.8, 0.2)])
        resultats = {}
        for nom, sims in (("net", [net, mauvaise]), ("bruite", [bruite])):
            a = rt.agreger(sims)
            k, r = a["kpi"], rt.resume_agregat(a)
            resultats[nom] = r
            self.assertEqual(r["trades"], k["n"], nom)
            for champ in ("taux_reussite", "gain_moyen_r", "perte_moyenne_r", "payoff", "profit_factor", "esperance_r", "total_r", "ecart_type_r",
                          "erreur_type_r", "t", "significatif"):
                self.assertEqual(r[champ], k[champ], (nom, champ))
            for champ, source in (("rendement", "rendement"), ("rendement_indice", "rendement_indice"),
                                  ("rendement_indice_expose", "rendement_indice_expose"), ("ecart_expose", "ecart_expose"),
                                  ("exposition_moyenne", "exposition_moyenne"), ("drawdown_max", "drawdown_max")):
                self.assertEqual(r[champ], round(a[source], 6), (nom, champ))
            self.assertEqual((r["gels"], r["arret"], r["trades_soldes_en_fin_de_fenetre"], r["fenetres"], r["fenetres_positives"], r["seances"]),
                             (a["gels"], a["arret"], a["fin_fenetre"], a["n_fenetres"], a["fenetres_positives"], a["n_seances"]), nom)
        net, bruite = resultats["net"], resultats["bruite"]
        self.assertNotEqual(net["ecart_type_r"], net["erreur_type_r"])
        self.assertNotEqual(net["rendement_indice"], net["rendement_indice_expose"])
        self.assertEqual((net["fenetres"], net["fenetres_positives"], net["gels"], net["trades_soldes_en_fin_de_fenetre"]), (2, 1, 1, 1))
        self.assertEqual(net["arret"], {"date": "2026-02-02", "motifs": ["X"]})
        self.assertIs(net["significatif"], True)
        self.assertIs(bruite["significatif"], False)

    def test_trade_du_rapport(self):
        t = {"id": "PO-1", "cle": "A1", "jambe": "systematique", "date_entree": "2026-01-05", "date_sortie": "2026-02-02", "entree": 10.0,
             "sortie_moy": 11.0, "unites": 3, "pnl_eur": 3.0, "R_net": 0.5, "raison": "SORTIE_TEMPS", "tp1_pris": False, "sessions": 20,
             "fin_fenetre": False}
        self.assertEqual(rt._trade(t), {k: t[k] for k in ("cle", "date_entree", "date_sortie", "entree", "sortie_moy", "unites", "R_net", "raison",
                                                         "tp1_pris", "sessions", "fin_fenetre")})


class TestRapport(unittest.TestCase):
    def setUp(self):
        self.r = copy.deepcopy(rapport_petit())

    def md(self, r=None):
        return rt.rendre_rapport(self.r if r is None else r)

    def test_rapport_auto_descriptif_et_serialisable(self):
        r, wf = self.r, wf_petit()
        self.assertEqual(json.loads(json.dumps(r)), r)
        self.assertEqual((r["schema"], r["version"], r["calcule_le"]), ("rapport-retrotest", rt.VERSION, "2026-12-07T10:00:00Z"))
        self.assertEqual(r["empreintes"]["retrotest"], "a" * 64)
        c = r["conditions"]
        self.assertEqual((c["seances"], c["premiere_seance"], c["derniere_seance"], c["indice"]), (800, "2023-10-18", "2026-12-04", "IDX"))
        self.assertEqual((c["lignes_retenues"], c["lignes_exclues"], c["actions_sans_calendrier"], c["resultats_ignores"]),
                         (["A1", "A2", "A3", "A4", "E1"], {}, [], False))
        self.assertEqual((c["sources"], c["synthetique"]), (["synthetique"], True))
        self.assertEqual((c["echauffement_seances"], c["apprentissage_seances"], c["test_seances"], c["fenetres"], c["combinaisons"]), (420, 126, 63, 4, 4))
        self.assertEqual((c["grille"], c["capital_initial_eur"], c["frais_pct_par_ordre"], c["spread_pct"]), (GRILLE_2X2, 10000, 0.001, 0.001))
        self.assertEqual(r["seuils"], rt.SEUILS)
        self.assertEqual(r["limites"], list(rt.LIMITES))
        self.assertEqual(r["mesures"], rt.mesures_du_verdict(wf))
        self.assertEqual(r["verdict"], rt.evaluer_verdict(r["mesures"]))
        self.assertEqual(r["hors_echantillon"], rt.resume_agregat(wf["base"]))
        self.assertEqual(r["trades_hors_echantillon"], [rt._trade(t) for t in wf["base"]["trades"]])
        self.assertEqual({k: v for k, v in r["couts"].items()}, {n: rt.resume_agregat(wf["couts"][n]) for n in ("brut", "x1", "x2")})
        self.assertEqual(r["couts"]["x1"], r["hors_echantillon"])
        self.assertEqual(len(r["fenetres_de_test"]), 4)
        self.assertEqual(len(r["surface"]), 4)

    def test_conditions_du_rapport_reprennent_chaque_champ_de_leur_source(self):
        brut, prives, p, d = jeu()
        p["frais"] = {"pct_par_ordre": 0.002, "spread_pct": 0.0005}
        exclues = {"A9": ["BARRE_INCOHERENTE", "SERIE_COURTE_FIN"]}
        donnees = dict(d, exclues=exclues, sans_calendrier=["A1"], ignorer=True, sources=["Euronext", "Données SYNTHETIQUE"])
        c = rt.construire_rapport(donnees, p, wf_petit(), contexte(donnees, GRILLE_2X2))["conditions"]
        self.assertEqual((c["lignes_exclues"], c["actions_sans_calendrier"], c["resultats_ignores"]), (exclues, ["A1"], True))
        self.assertEqual((c["frais_pct_par_ordre"], c["spread_pct"], c["capital_initial_eur"]), (0.002, 0.0005, 10000))
        for sources, synthetique in ((["Euronext"], False), (["Données SYNTHETIQUE"], True), (["Euronext", "Données SYNTHETIQUE"], True),
                                     (["synthetique"], True), ([], False)):
            with self.subTest(sources=sources):
                donnees = dict(d, sources=sources)
                self.assertIs(rt.construire_rapport(donnees, p, wf_petit(), contexte(donnees, GRILLE_2X2))["conditions"]["synthetique"], synthetique)

    def test_le_rapport_porte_une_copie_des_seuils(self):
        brut, prives, p, d = jeu()
        r = rt.construire_rapport(d, p, wf_petit(), contexte(d, GRILLE_2X2))          # pas la copie profonde de setUp : l'objet tel que construit
        self.assertEqual(r["seuils"], rt.SEUILS)
        self.assertIsNot(r["seuils"], rt.SEUILS)

    def test_rapport_quand_la_selection_s_ecarte_de_la_production(self):
        wf, (_, _, p, d) = wf_choix_force(), jeu()
        r = rt.construire_rapport(d, p, wf, contexte(d, {"signal.cassure": [40, 55]}))
        self.assertEqual((wf["base_id"], len(wf["fenetres"])), (1, 4))
        # les mesures du verdict et le résultat hors échantillon sont ceux de la production, jamais ceux du choix
        self.assertAlmostEqual(r["hors_echantillon"]["esperance_r"], 0.55)
        self.assertEqual(r["hors_echantillon"], rt.resume_agregat(wf["base"]))
        self.assertEqual(r["trades_hors_echantillon"], [rt._trade(t) for t in wf["base"]["trades"]])
        self.assertEqual(len(r["trades_hors_echantillon"]), 4 * 24)
        self.assertAlmostEqual(sum(t["R_net"] for t in r["trades_hors_echantillon"]) / 96, 0.55)
        for f, w in zip(r["fenetres_de_test"], wf["fenetres"]):
            self.assertEqual((f["choisi"], f["raison"], f["valeurs_choisies"]), (0, "MEILLEUR_SCORE", {"signal.cassure": 40}))
            self.assertAlmostEqual(f["production"]["esperance_r"], 0.55)
            self.assertAlmostEqual(f["test_choisi"]["esperance_r"], 0.40)
            ap = next(a for a in w["apprentissage"] if a["id"] == 0)
            self.assertIsNotNone(ap["score"])
            self.assertEqual(f["apprentissage_choisi"], {"trades": 24, "esperance_r": ap["kpi"]["esperance_r"], "score": round(ap["score"], 6)})
            self.assertAlmostEqual(f["apprentissage_choisi"]["esperance_r"], 0.40)
            self.assertLess(f["apprentissage_choisi"]["score"], 0.40)
        g = r["reglage"]
        self.assertEqual((g["changements"], g["fenetres"], g["apporte"]), (4, 4, False))
        self.assertAlmostEqual(g["esperance_test_choisi"], 0.40)
        self.assertAlmostEqual(g["esperance_test_production"], 0.55)
        self.assertAlmostEqual(g["esperance_apprentissage_moyenne"], 0.40)
        self.assertEqual(g["degradation"], 0.0)

    def test_rapport_sans_trade_en_apprentissage_aucune_esperance_inventee(self):
        wf, (_, _, p, d) = wf_choix_force(("apprentissage",)), jeu()
        r = rt.construire_rapport(d, p, wf, contexte(d, {"signal.cassure": [40, 55]}))
        for f in r["fenetres_de_test"]:
            self.assertEqual(f["apprentissage_choisi"], {"trades": 0, "esperance_r": None, "score": None})
        g = r["reglage"]
        self.assertEqual((g["changements"], g["fenetres"]), (4, 4))
        self.assertIsNone(g["esperance_apprentissage_moyenne"])
        self.assertIsNone(g["degradation"])
        self.assertAlmostEqual(g["esperance_test_choisi"], 0.40)
        self.assertIs(g["apporte"], False)

    def test_rapport_sans_trade_en_test_ni_degradation_ni_apport_inventes(self):
        brut, prives, p, d = jeu()
        contexte_grille = contexte(d, {"signal.cassure": [40, 55]})
        g = rt.construire_rapport(d, p, wf_choix_force(("test_choisi",)), contexte_grille)["reglage"]
        self.assertIsNone(g["esperance_test_choisi"])
        self.assertIsNone(g["degradation"])
        self.assertIsNone(g["apporte"])
        self.assertAlmostEqual(g["esperance_test_production"], 0.55)
        self.assertAlmostEqual(g["esperance_apprentissage_moyenne"], 0.40)
        g = rt.construire_rapport(d, p, wf_choix_force(("test_production",)), contexte_grille)["reglage"]
        self.assertIsNone(g["esperance_test_production"])
        self.assertIsNone(g["apporte"])
        self.assertAlmostEqual(g["esperance_test_choisi"], 0.40)
        self.assertEqual(g["degradation"], 0.0)

    def test_fenetres_de_test_du_rapport(self):
        wf, r = wf_petit(), self.r
        seances = jeu()[3]["seances"]
        for f, w in zip(r["fenetres_de_test"], wf["fenetres"]):
            self.assertEqual(f["test"], {"debut": seances[w["fenetre"]["oos"][0]].isoformat(), "fin": seances[w["fenetre"]["oos"][1]].isoformat()})
            self.assertEqual(f["apprentissage"], {"debut": seances[w["fenetre"]["is"][0]].isoformat(), "fin": seances[w["fenetre"]["is"][1]].isoformat()})
            self.assertEqual(f["production"], rt.resume_agregat(rt.agreger([w["tests"][wf["base_id"]]])))
            self.assertEqual((f["choisi"], f["raison"]), (w["choisi"], w["raison"]))
            self.assertEqual(f["valeurs_choisies"], wf["combinaisons"][w["choisi"]]["valeurs"])
            self.assertEqual(f["test_choisi"], rt.resume_agregat(rt.agreger([w["tests"][w["choisi"]]])))
            ap = next(a for a in w["apprentissage"] if a["id"] == w["choisi"])
            self.assertEqual(f["apprentissage_choisi"], {"trades": ap["kpi"]["n"], "esperance_r": ap["kpi"]["esperance_r"],
                                                         "score": None if ap["score"] is None else round(ap["score"], 6)})

    def test_synthese_du_reglage(self):
        wf, g = wf_petit(), self.r["reglage"]
        choisis = [a["kpi"]["esperance_r"] for f in wf["fenetres"] for a in f["apprentissage"] if a["id"] == f["choisi"]]
        e_is = round(sum(choisis) / len(choisis), 4)
        e_oos, e_base = wf["choisi"]["kpi"]["esperance_r"], wf["base"]["kpi"]["esperance_r"]
        self.assertEqual(g, {"changements": sum(1 for f in wf["fenetres"] if f["choisi"] != wf["base_id"]), "fenetres": 4,
                             "esperance_apprentissage_moyenne": e_is, "esperance_test_choisi": e_oos, "esperance_test_production": e_base,
                             "degradation": round(e_is - e_oos, 4), "apporte": e_oos > e_base})

    def test_rapport_sans_reglage(self):
        brut, prives, p, d = jeu()
        r = rt.construire_rapport(d, p, wf_sans_grille(), contexte(d))
        self.assertIsNone(r["reglage"])
        self.assertIsNone(r["surface"])
        self.assertIsNone(r["conditions"]["grille"])
        self.assertEqual((r["conditions"]["apprentissage_seances"], r["conditions"]["fenetres"], r["conditions"]["combinaisons"]), (0, 6, 1))
        for f in r["fenetres_de_test"]:
            self.assertIsNone(f["apprentissage"])
            self.assertNotIn("valeurs_choisies", f)
            self.assertNotIn("test_choisi", f)
        t = rt.rendre_rapport(r)
        self.assertIn("aucun réglage ; 6 fenêtre(s) de test de 63 séances", t)
        self.assertNotIn("Réglage sur l'apprentissage", t)
        self.assertNotIn("Surface des paramètres", t)
        self.assertNotIn("Grille (", t)
        self.assertNotIn("Traçabilité\n\n- coeur", "")      # la grille n'a pas d'empreinte : la ligne est omise
        self.assertNotIn("- grille :", t)

    def test_titre_verdict_et_suite_pour_chaque_issue(self):
        for verdict in ("REJETEE", "NON_CONCLUANT", "NON_REJETEE"):
            with self.subTest(verdict=verdict):
                r = copy.deepcopy(self.r)
                r["verdict"]["verdict"] = verdict
                t = self.md(r)
                self.assertTrue(t.startswith(f"# Rétro-test de la jambe systématique — {verdict}\n"))
                self.assertIn(f"**Verdict : {rt.LIBELLES_VERDICT[verdict]}.**", t)
                self.assertIn(rt.SUITE[verdict], t)

    def test_textes_fixes_du_rapport_pour_chaque_issue(self):
        attendus = {
            "REJETEE": ("REJETÉE — l'idée est éliminée : ne pas passer au papier avec ces paramètres",
                        "Un nouveau réglage est un nouvel essai, à compter."),
            "NON_CONCLUANT": ("NON CONCLUANT — rien n'est éliminé, rien n'est établi", "sa porte est le processus (PROCEDURE_PAPIER.md)."),
            "NON_REJETEE": ("NON REJETÉE — l'idée a survécu à ces tests, sur ces données ; ce n'est pas une validation",
                            "Ce résultat ne prouve rien sur l'avenir ; sa porte de passage reste le processus (PROCEDURE_PAPIER.md)."),
        }
        for verdict, (libelle, suite) in attendus.items():
            with self.subTest(verdict=verdict):
                r = copy.deepcopy(self.r)
                r["verdict"]["verdict"] = verdict
                t = self.md(r)
                self.assertIn(f"**Verdict : {libelle}.**", t)
                self.assertIn(suite, t)
                self.assertIn("> Un rétro-test sert à éliminer les mauvaises idées, pas à prouver qu'une stratégie marche.", t)

    def test_ligne_de_critere_mesure_puis_seuil(self):
        r = copy.deepcopy(self.r)
        r["verdict"] = rt.evaluer_verdict(MESURES_OK)
        t = self.md(r)
        self.assertIn("| au moins 40 trades hors échantillon | robustesse | 100 | 40 | oui |", t)
        self.assertIn(f"| part des fenêtres de test à R total positif | robustesse | {rt._pc(0.8)} | {rt._pc(0.5)} | oui |", t)
        self.assertIn(f"| espérance nette hors échantillon strictement positive | éliminatoire | {rt._rr(0.2)} | {rt._rr(0.0)} | oui |", t)

    def test_tracabilite_triee_par_nom(self):
        lignes = [x for x in self.md().split("## Traçabilité")[1].splitlines() if x.startswith("- ")]
        noms = [x[2:].split(" : ")[0] for x in lignes]
        self.assertGreater(len(noms), 3)
        self.assertEqual(noms, sorted(noms))
        self.assertNotEqual(list(self.r["empreintes"]), sorted(self.r["empreintes"]), "l'ordre d'origine n'est pas déjà trié")

    def test_libelle_du_multiple_de_couts_suit_le_seuil(self):
        with mock.patch.dict(rt.SEUILS, {"cout_multiple": 3.0}):
            t = self.md()
        self.assertIn("| ×3 |", t)
        self.assertNotIn("| ×2 |", t)

    def test_grille_et_combinaisons_rendues_dans_l_ordre_des_chemins(self):
        r = copy.deepcopy(self.r)
        r["conditions"]["grille"] = {"sortie.tp1_r": [1.5, 2.0], "signal.cassure": [40, 55]}
        self.assertIn("signal.cassure ∈ {40, 55} ; sortie.tp1_r ∈ {1.5, 2}.", self.md(r))
        r["fenetres_de_test"][0]["valeurs_choisies"] = {"sortie.tp1_r": 2.0, "signal.cassure": 40}
        self.assertIn("| signal.cassure=40, sortie.tp1_r=2 (", self.md(r))
        r["surface"] = [{"id": 0, "valeurs": {"sortie.tp1_r": 2.0, "signal.cassure": 40}, "ecarts": 1, "trades": 10, "esperance_r": 0.2, "rendement": 0.0}]
        self.assertIn("| signal.cassure=40, sortie.tp1_r=2 | 10 |", self.md(r))

    def test_mediane_de_la_surface_et_nombre_de_lignes_montrees(self):
        r = copy.deepcopy(self.r)
        r["surface"] = [{"id": i, "valeurs": {"a": i}, "ecarts": 1, "trades": 10, "esperance_r": e, "rendement": 0.0}
                        for i, e in enumerate((-1.0, 0.0, 3.0))]
        self.assertIn(f"minimum {rt._rr(-1.0)}, médiane {rt._rr(0.0)}, maximum {rt._rr(3.0)}", self.md(r))
        with mock.patch.object(rt, "SURFACE_EXTREMES", 2):
            self.assertIn("Production, 2 meilleures et 2 moins bonnes ;", self.md(r))

    def test_reglage_lisible_quand_la_selection_s_ecarte_de_la_production(self):
        wf, (_, _, p, d) = wf_choix_force(), jeu()
        r = rt.construire_rapport(d, p, wf, contexte(d, {"signal.cassure": [40, 55]}))
        t = rt.rendre_rapport(r)
        self.assertIn("Critère de sélection, écrit à l'avance : espérance nette moins une erreur-type, 20 trades au moins en apprentissage ; "
                      "à égalité, la combinaison la plus proche de la production. Combinaison changée dans 4 fenêtre(s) sur 4.", t)
        for f in r["fenetres_de_test"]:
            self.assertIn(f"| {C.fmt_date(f['test']['debut'])} | signal.cassure=40 (changée) | {rt._rr(0.40)} (24 trades) | {rt._rr(0.40)} (24) | "
                          f"{rt._rr(0.55)} (24) |", t)
        g = r["reglage"]
        self.assertIn(f"Hors échantillon, le réglage donne {rt._rr(0.40)} contre {rt._rr(0.55)} pour les paramètres de production ; "
                      f"l'espérance moyenne en apprentissage de la combinaison retenue était {rt._rr(0.40)} (dégradation {rt._rr(g['degradation'])}). "
                      "Le réglage n'apporte rien : les paramètres de production sont conservés.", t)

    def test_bandeau_donnees_synthetiques(self):
        self.assertIn("**DONNÉES SYNTHÉTIQUES**", self.md())
        self.assertIn("source(s) déclarée(s) : synthetique.", self.md())
        self.r["conditions"].update(synthetique=False, sources=["Euronext", "Stooq"])
        t = self.md()
        self.assertNotIn("SYNTHÉTIQUES", t)
        self.assertIn("source(s) déclarée(s) : Euronext ; Stooq.", t)

    def test_lignes_exclues_et_modes_d_exercice_des_resultats(self):
        c = self.r["conditions"]
        self.assertNotIn("Lignes exclues", self.md())
        self.assertNotIn("NON exercé", self.md())
        self.assertNotIn("Actions sans calendrier", self.md())
        c["lignes_exclues"] = {"A3": ["SERIE_NON_AJUSTEE", "X"], "A2": ["BARRE_INCOHERENTE"]}
        self.assertIn("- Lignes exclues pour anomalie de données (aucune réparation) : A2 (BARRE_INCOHERENTE) ; A3 (SERIE_NON_AJUSTEE, X).", self.md())
        c["actions_sans_calendrier"] = ["A2", "A3"]
        self.assertIn("- Actions sans calendrier des résultats (non négociables, donc jamais testées) : A2, A3.", self.md())
        c["resultats_ignores"] = True
        t = self.md()
        self.assertIn("**Filtre des résultats NON exercé**", t)
        self.assertNotIn("Actions sans calendrier", t)

    def test_fenetres_et_grille_dans_les_conditions(self):
        t = self.md()
        self.assertIn("- Fenêtres : 420 séances d'échauffement, puis 126 séances d'apprentissage et 4 fenêtre(s) de test de 63 séances "
                      "(hors échantillon, contiguës).", t)
        self.assertIn("- Grille (4 combinaisons, 2 paramètres) : signal.cassure ∈ {40, 55} ; sortie.tp1_r ∈ {1.5, 2}.", t)
        self.assertIn(f"- Coûts par ordre : frais {C.fmt_pct(0.001, 2)} + demi-spread {C.fmt_pct(0.0005, 3)} ; capital initial {C.fmt_eur(10000)}.", t)
        self.assertIn("- Lignes testées (5) : A1, A2, A3, A4, E1.", t)
        self.assertIn(f"- Données : 800 séances, du {C.fmt_date('2023-10-18')} au {C.fmt_date('2026-12-04')} ; indice de référence « IDX »", t)

    def test_resultat_hors_echantillon_lisible(self):
        h, t = self.r["hors_echantillon"], self.md()
        self.assertIn(f"| Trades clos | {h['trades']} (dont {h['trades_soldes_en_fin_de_fenetre']} soldés en fin de fenêtre) |", t)
        self.assertIn(f"| Taux de réussite · gain moyen · perte moyenne | {C.fmt_pct(h['taux_reussite'], 1)} · +{C.fmt_nombre(h['gain_moyen_r'], 2)} R · "
                      f"{C.fmt_nombre(-h['perte_moyenne_r'], 2)} R |", t)
        self.assertIn(f"| Payoff · profit factor | {C.fmt_nombre(h['payoff'], 2)} · {C.fmt_nombre(h['profit_factor'], 2)} |", t)
        self.assertIn(f"| Rendement de la poche | {C.fmt_pct(h['rendement'], 1)} (drawdown maximal {C.fmt_pct(h['drawdown_max'], 1)}) |", t)
        self.assertIn(f"| Indice de référence | {C.fmt_pct(h['rendement_indice'], 1)} ; à la même exposition (moyenne "
                      f"{C.fmt_pct(h['exposition_moyenne'], 1)}) : {C.fmt_pct(h['rendement_indice_expose'], 1)} |", t)
        self.assertIn(f"| Écart à l'indice à exposition égale | {C.fmt_pct(h['ecart_expose'], 1)} |", t)
        self.assertIn(f"| Espérance nette | +{C.fmt_nombre(h['esperance_r'], 2)} R ± {C.fmt_nombre(h['erreur_type_r'], 2)} "
                      f"(t = {C.fmt_nombre(h['t'], 2)}) ; signe non établi (moins de 40 trades) |", t)
        self.assertIn("| Gels du disjoncteur · arrêt | 0 · non |", t)
        h["arret"] = {"date": "2026-02-02", "motifs": ["X"]}
        h["gels"] = 2
        self.assertIn(f"| Gels du disjoncteur · arrêt | 2 · DÉCLENCHÉ le {C.fmt_date('2026-02-02')} |", self.md())

    def test_signe_etabli_seulement_avec_assez_de_trades(self):
        h = self.r["hors_echantillon"]
        h["trades"], h["significatif"] = 45, True
        self.assertIn("; signe établi |", self.md())
        h["significatif"] = False
        self.assertIn("; signe non établi |", self.md())

    def test_sensibilite_aux_couts_et_fenetres_de_test(self):
        t = self.md()
        for nom, lib in (("brut", "nuls"), ("x1", "des paramètres"), ("x2", "×2")):
            a = self.r["couts"][nom]
            self.assertIn(f"| {lib} | {a['trades']} | {rt._rr(a['esperance_r'])} | {C.fmt_pct(a['rendement'], 1)} |", t)
        for f in self.r["fenetres_de_test"]:
            a = f["production"]
            self.assertIn(f"| {C.fmt_date(f['test']['debut'])} → {C.fmt_date(f['test']['fin'])} | {a['trades']} | {rt._rr(a['esperance_r'])} | "
                          f"{C.fmt_pct(a['rendement'], 1)} | {C.fmt_pct(a['rendement_indice'], 1)} |", t)

    def test_reglage_dans_le_rapport_lisible(self):
        t = self.md()
        self.assertIn("## Réglage sur l'apprentissage (walk-forward)", t)
        self.assertIn("Combinaison changée dans 0 fenêtre(s) sur 4.", t)
        self.assertIn("(aucune éligible : production)", t)
        self.assertIn("Le réglage n'apporte rien : les paramètres de production sont conservés.", t)
        g = self.r["reglage"]
        self.assertIn(f"Hors échantillon, le réglage donne {rt._rr(g['esperance_test_choisi'])} contre {rt._rr(g['esperance_test_production'])} "
                      f"pour les paramètres de production", t)
        self.assertIn(f"(dégradation {rt._rr(g['degradation'])})", t)
        g["apporte"] = True
        self.assertIn("Le réglage apporte quelque chose sur ces données : un nouvel essai serait nécessaire pour l'adopter, il n'est pas adopté ici.", self.md())
        for f in self.r["fenetres_de_test"]:
            f["raison"] = "MEILLEUR_SCORE"
        self.assertIn("(changée)", self.md())
        for f in self.r["fenetres_de_test"]:
            f["raison"] = "PRODUCTION"
        t = self.md()
        self.assertIn("(production)", t)
        self.assertNotIn("(changée)", t)

    def test_surface_resumee_production_et_extremes(self):
        r = self.r
        r["surface"] = [{"id": i, "valeurs": {"a": i}, "ecarts": 0 if i == 7 else 1, "trades": 10, "esperance_r": 0.1 * i - 0.5, "rendement": 0.0}
                        for i in range(20)]
        t = self.md()
        self.assertIn("20 combinaisons ; espérance nette positive pour 14 d'entre elles", t)
        self.assertIn(f"minimum {rt._rr(-0.5)}, médiane {rt._rr(0.45)}, maximum {rt._rr(1.4)}", t)
        corps = t.split("### Surface des paramètres (hors échantillon)")[1].split("## Critères du verdict")[0]
        lignes = [x for x in corps.splitlines() if x.startswith("| a=")]
        self.assertEqual(len(lignes), 11)
        self.assertEqual(sum("(production)" in x for x in lignes), 1)
        self.assertTrue(lignes[0].startswith("| a=19"))
        self.assertTrue(lignes[-1].startswith("| a=0"))
        self.assertIn("toutes les combinaisons sont dans le rapport JSON", corps)

    def test_surface_sans_trade(self):
        for s in self.r["surface"]:
            s["esperance_r"] = None
        t = self.md()
        self.assertIn("Aucune combinaison ne compte de trade hors échantillon.", t)
        self.assertNotIn("minimum", t.split("### Surface")[1].split("## Critères")[0])

    def test_criteres_dans_leur_unite(self):
        t = self.md()
        corps = t.split("## Critères du verdict (écrits avant les résultats)")[1].split("## Limites connues")[0]
        for k in self.r["verdict"]["criteres"]:
            self.assertIn(f"| {k['libelle']} | {'éliminatoire' if k['type'] == 'ELIMINATOIRE' else 'robustesse'} | ", corps)
        lignes = [x for x in corps.splitlines() if x.startswith("| ") and not x.startswith("| Critère")]
        self.assertEqual(len(lignes), 8)
        for ligne, k in zip(lignes, self.r["verdict"]["criteres"]):
            self.assertTrue(ligne.endswith(f" | {rt._oui(k['ok'])} |"), ligne)
        # des mots entiers : « gagnants » contient « nan » sans être un nombre invalide
        for jeton in ("True", "False", "None", "nan", "inf"):
            self.assertIsNone(re.search(rf"(?<![\w]){jeton}(?![\w])", t), jeton)
        self.assertIn("| aucun critère d'arrêt de la poche déclenché dans une fenêtre de test | éliminatoire | non | non | oui |", corps)

    def test_limites_tracabilite_et_mentions(self):
        t = self.md()
        for limite in rt.LIMITES:
            self.assertIn(f"- {limite}", t)
        self.assertIn("## Traçabilité", t)
        for nom, h in self.r["empreintes"].items():
            if h:
                self.assertIn(f"- {nom} : `{h}`", t)
        self.r["empreintes"]["grille"] = None
        self.assertNotIn("- grille :", self.md())
        self.assertTrue(t.endswith("*Simulation sur données historiques. Analyse, pas conseil réglementé. Le code n'a passé aucun ordre.*\n"))
        self.assertFalse(t.endswith("\n\n"))

    def test_jamais_de_validation_dans_le_rapport(self):
        for verdict in ("REJETEE", "NON_CONCLUANT", "NON_REJETEE"):
            r = copy.deepcopy(self.r)
            r["verdict"]["verdict"] = verdict
            t = self.md(r).lower()
            self.assertNotIn("validée", t)
            self.assertNotIn("validé ", t)
            self.assertNotIn("prouvé", t.replace("pas prouver", ""))




# ───────────────────────────── Ligne de commande ─────────────────────────────

def ecrire_json(chemin, objet):
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(objet, f, ensure_ascii=False)
    return chemin


def options(**kw):
    """options(oos_seances=63, resultats_ignores=True, grille=None) → ["--oos-seances", "63", "--resultats-ignores"] ;
    None et False retirent l'option."""
    sortie = []
    for cle, valeur in kw.items():
        if valeur is None or valeur is False:
            continue
        sortie.append("--" + cle.replace("_", "-"))
        if valeur is not True:
            sortie.append(str(valeur))
    return sortie


class Atelier(unittest.TestCase):
    """Un dossier temporaire garni des fichiers d'entrée du jeu synthétique. main() est appelé dans le processus : il recharge
    poche_offensive.py, l'état du module est donc remis comme avant à la fin de chaque test."""

    def setUp(self):
        sauve = (rt._PO, rt._PO_EMPREINTE, sys.modules.get("poche_offensive_retrotest"))
        self.addCleanup(self.restaurer, sauve)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.brut, self.prives, self.p, self.donnees = jeu()
        self.f_params = ecrire_json(os.path.join(self.d, "params.json"), self.prives)
        self.f_donnees = ecrire_json(os.path.join(self.d, "donnees.json"), self.brut)
        self.f_grille = ecrire_json(os.path.join(self.d, "grille.json"), {"schema": rt.SCHEMA_GRILLE, "parametres": GRILLE_2X2})
        self.sortie = os.path.join(self.d, "sortie")

    @staticmethod
    def restaurer(sauve):
        rt._PO, rt._PO_EMPREINTE = sauve[0], sauve[1]
        if sauve[2] is None:
            sys.modules.pop("poche_offensive_retrotest", None)
        else:
            sys.modules["poche_offensive_retrotest"] = sauve[2]

    def commun(self, **plus):
        """Options communes à retrotest et walk-forward ; `plus` en remplace, ou en retire (None)."""
        o = {"params": self.f_params, "empreinte_params": C.empreinte(self.prives), "empreinte_coeur": sha(CHEMIN_COEUR),
             "donnees": self.f_donnees, "sortie": self.sortie, "oos_seances": 63}
        o.update(plus)
        return options(**o)

    def lancer(self, *argv):
        """main() dans le processus : (code, sortie standard, sortie d'erreur)."""
        sortie, erreur = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(erreur):
            code = rt.main(list(argv))
        return code, sortie.getvalue(), erreur.getvalue()

    def refus(self, code, *argv):
        """La commande est refusée avec ce code, par un JSON d'une ligne sur la sortie standard, et n'écrit rien. Renvoie ce JSON."""
        c, out, err = self.lancer(*argv)
        self.assertEqual(c, code, out + err)
        self.assertEqual(out.count("\n"), 1, out)
        r = json.loads(out)
        self.assertIn("erreur", r)
        self.assertFalse(os.path.exists(self.sortie), "rien n'est écrit quand la commande est refusée")
        return r

    def attendu(self, wf, grille, calcule_le):
        """Le rapport que la commande doit produire : mêmes fonctions, mêmes entrées, empreintes des fichiers de ce dépôt."""
        emp = {"retrotest": sha(CHEMIN_MODULE), "poche_offensive": EMPREINTE_POCHE, "coeur": sha(CHEMIN_COEUR),
               "params": C.empreinte(self.prives), "donnees": C.empreinte(self.brut), "grille": C.empreinte(grille) if grille else None}
        return rt.construire_rapport(self.donnees, self.p, wf, {"calcule_le": calcule_le, "grille": grille, "empreintes": emp})

    def fichier_json(self, nom, objet):
        return ecrire_json(os.path.join(self.d, nom), objet)

    def lire_sortie(self, sortie=None):
        dossier = sortie or self.sortie
        with open(os.path.join(dossier, "rapport_retrotest.json"), encoding="utf-8") as f:
            texte_json = f.read()
        with open(os.path.join(dossier, "rapport_retrotest.md"), encoding="utf-8") as f:
            texte_md = f.read()
        return texte_json, texte_md


class TestCommandeRapport(Atelier):
    """Succès : la commande assemble les fonctions testées ailleurs ; le calcul (walk_forward) est remplacé par un résultat déjà calculé,
    le calcul réel est exercé une fois, sous `python3 -I`, par TestScriptIsole."""

    def test_retrotest_ecrit_le_rapport_et_le_resume(self):
        entrees = [self.f_params, self.f_donnees]
        avant = [sha(f) for f in entrees]
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            c, out, err = self.lancer("retrotest", *self.commun())
        self.assertEqual(c, 0, out + err)
        self.assertEqual(sorted(os.listdir(self.sortie)), ["rapport_retrotest.json", "rapport_retrotest.md"])
        texte_json, texte_md = self.lire_sortie()
        rapport = json.loads(texte_json)
        self.assertEqual(texte_json, json.dumps(rapport, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        self.assertRegex(rapport["calcule_le"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        attendu = self.attendu(wf_sans_grille(), None, rapport["calcule_le"])
        self.assertEqual(rapport, json.loads(json.dumps(attendu)))
        self.assertEqual(texte_md, rt.rendre_rapport(attendu))
        self.assertIsNone(rapport["conditions"]["grille"])
        self.assertIsNone(rapport["empreintes"]["grille"])
        self.assertNotEqual(rapport["verdict"]["verdict"], "NON_REJETEE", "sans grille, le plateau n'est pas évalué")
        # le résumé de la sortie standard : une ligne, ce qu'il faut pour lire le verdict sans ouvrir le rapport
        self.assertEqual(out.count("\n"), 1)
        self.assertEqual(json.loads(out), {"verdict": rapport["verdict"]["verdict"], "raisons": rapport["verdict"]["raisons"],
                                           "trades_hors_echantillon": rapport["hors_echantillon"]["trades"],
                                           "esperance_r": rapport["hors_echantillon"]["esperance_r"], "sortie": self.sortie,
                                           "version": rt.VERSION})
        self.assertEqual(rapport["version"], rt.VERSION)
        self.assertEqual([sha(f) for f in entrees], avant, "les fichiers d'entrée ne sont pas modifiés")

    def test_le_dossier_de_sortie_est_rapporte_tel_que_donne(self):
        ancien = os.getcwd()
        os.chdir(self.d)
        self.addCleanup(os.chdir, ancien)
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            c, out, err = self.lancer("retrotest", *self.commun(sortie=os.path.join("rapports", "essai")))
        self.assertEqual(c, 0, out + err)
        self.assertEqual(json.loads(out)["sortie"], os.path.join("rapports", "essai"))
        self.assertEqual(sorted(os.listdir(os.path.join(self.d, "rapports", "essai"))), ["rapport_retrotest.json", "rapport_retrotest.md"])

    def test_un_verdict_rejetee_n_est_pas_une_erreur_de_la_commande(self):
        grille = self.fichier_json("grille_cassure.json", {"schema": rt.SCHEMA_GRILLE, "parametres": {"signal.cassure": [40, 55]}})
        with mock.patch.object(rt, "walk_forward", return_value=wf_choix_force(signe=-1)):
            c, out, err = self.lancer("walk-forward", *self.commun(grille=grille, is_seances=126))
        self.assertEqual((c, err), (0, ""), out)
        resume = json.loads(out)
        self.assertEqual((resume["verdict"], resume["trades_hors_echantillon"]), ("REJETEE", 96))
        self.assertLess(resume["esperance_r"], 0)
        texte_json, _ = self.lire_sortie()
        self.assertEqual(json.loads(texte_json)["verdict"]["verdict"], "REJETEE")

    def test_walk_forward_avec_grille_explicite(self):
        with mock.patch.object(rt, "walk_forward", return_value=wf_petit()) as wf:
            c, out, err = self.lancer("walk-forward", *self.commun(grille=self.f_grille, is_seances=126))
        self.assertEqual(c, 0, out + err)
        args = wf.call_args.args
        self.assertEqual(args[2], GRILLE_2X2)
        self.assertEqual((args[3], args[4]), (126, 63))
        texte_json, texte_md = self.lire_sortie()
        rapport = json.loads(texte_json)
        self.assertEqual(rapport["conditions"]["grille"], GRILLE_2X2)
        self.assertEqual(rapport["empreintes"]["grille"], C.empreinte(GRILLE_2X2))
        attendu = self.attendu(wf_petit(), GRILLE_2X2, rapport["calcule_le"])
        self.assertEqual(rapport, json.loads(json.dumps(attendu)))
        self.assertEqual(texte_md, rt.rendre_rapport(attendu))

    def test_les_empreintes_sont_celles_des_fichiers_donnes(self):
        copie = os.path.join(self.d, "copies")
        os.makedirs(copie)
        poche_copie, coeur_copie = os.path.join(copie, "poche_offensive.py"), os.path.join(copie, "moteur_v3.py")
        for source, cible in ((CHEMIN_POCHE, poche_copie), (CHEMIN_COEUR, coeur_copie)):
            with open(source, "rb") as f, open(cible, "wb") as g:
                g.write(f.read() + b"\n# copie\n")
        self.assertNotEqual(sha(poche_copie), EMPREINTE_POCHE)
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            c, out, err = self.lancer("retrotest", *self.commun(poche=poche_copie, empreinte_poche=sha(poche_copie), coeur=coeur_copie,
                                                                  empreinte_coeur=sha(coeur_copie)))
        self.assertEqual(c, 0, out + err)
        emp = json.loads(self.lire_sortie()[0])["empreintes"]
        self.assertEqual((emp["poche_offensive"], emp["coeur"]), (sha(poche_copie), sha(coeur_copie)))
        self.assertEqual(emp["retrotest"], sha(CHEMIN_MODULE))
        self.assertEqual(emp["params"], C.empreinte(self.prives))
        self.assertEqual(emp["donnees"], C.empreinte(self.brut))

    def test_l_heure_du_calcul_est_en_utc(self):
        if not hasattr(time, "tzset"):
            self.skipTest("time.tzset indisponible")
        ancien = os.environ.get("TZ")

        def restaurer():
            if ancien is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = ancien
            time.tzset()

        self.addCleanup(restaurer)
        os.environ["TZ"] = "Asia/Tokyo"
        time.tzset()
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            self.lancer("retrotest", *self.commun())
        t = dt.datetime.strptime(json.loads(self.lire_sortie()[0])["calcule_le"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        self.assertLess(abs((dt.datetime.now(dt.timezone.utc) - t).total_seconds()), 300)

    def test_la_progression_va_sur_la_sortie_d_erreur(self):
        def faux(donnees, p, parametres, is_seances, oos_seances, progression):
            progression("fenêtre 1/2")
            return wf_sans_grille()

        with mock.patch.object(rt, "walk_forward", side_effect=faux):
            c, out, err = self.lancer("retrotest", *self.commun())
        self.assertEqual(c, 0)
        self.assertEqual(err, "[retrotest] fenêtre 1/2\n")
        self.assertNotIn("[retrotest]", out)
        json.loads(out)

    def test_valeurs_par_defaut(self):
        brut_donnees = self.donnees
        with mock.patch.object(rt, "GRILLE_DEFAUT", GRILLE_2X2), mock.patch.object(rt, "walk_forward", return_value=wf_petit()) as wf:
            c, out, err = self.lancer("walk-forward", *self.commun(oos_seances=None))
            self.assertEqual(c, 0, out + err)
            d, p, grille, is_seances, oos_seances, progression = wf.call_args.args
            self.assertEqual(grille, GRILLE_2X2)
            self.assertIsNot(grille, GRILLE_2X2, "la grille par défaut est copiée : la constante ne peut pas être modifiée")
            self.assertEqual((is_seances, oos_seances), (756, 252))
            self.assertEqual((rt.IS_SEANCES_DEFAUT, rt.OOS_SEANCES_DEFAUT), (756, 252))
            self.assertTrue(callable(progression))
            self.assertEqual(p, self.p)
            self.assertEqual(d["empreinte"], brut_donnees["empreinte"])
            self.assertIs(d["ignorer"], False)
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()) as wf:
            c, out, err = self.lancer("retrotest", *self.commun(oos_seances=None))
            self.assertEqual(c, 0, out + err)
            d, p, grille, is_seances, oos_seances, progression = wf.call_args.args
            self.assertEqual((grille, is_seances, oos_seances), (None, 0, 252))

    def test_resultats_ignores(self):
        sans_calendrier = {k: v for k, v in self.brut.items() if k != "resultats"}
        f = self.fichier_json("sans_calendrier.json", sans_calendrier)
        for ignores in (False, True):
            with self.subTest(ignores=ignores):
                with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()) as wf:
                    c, out, err = self.lancer("retrotest", *self.commun(donnees=f, resultats_ignores=ignores))
                self.assertEqual(c, 0, out + err)
                d = wf.call_args.args[0]
                self.assertIs(d["ignorer"], ignores)
                self.assertEqual(d["sans_calendrier"], ["A1", "A2", "A3", "A4"])
                conditions = json.loads(self.lire_sortie()[0])["conditions"]
                self.assertIs(conditions["resultats_ignores"], ignores)
                self.assertEqual(conditions["actions_sans_calendrier"], ["A1", "A2", "A3", "A4"])

    def test_le_dossier_de_sortie_est_cree_avec_ses_parents(self):
        sortie = os.path.join(self.d, "a", "b", "c")
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            c, out, err = self.lancer("retrotest", *self.commun(sortie=sortie))
        self.assertEqual(c, 0, out + err)
        self.assertEqual(sorted(os.listdir(sortie)), ["rapport_retrotest.json", "rapport_retrotest.md"])
        self.assertEqual(json.loads(out)["sortie"], sortie)

    def test_un_dossier_de_sortie_existant_est_reutilise_et_ecrase(self):
        os.makedirs(self.sortie)
        with open(os.path.join(self.sortie, "rapport_retrotest.md"), "w", encoding="utf-8") as f:
            f.write("ancien rapport\n")
        with open(os.path.join(self.sortie, "autre.txt"), "w", encoding="utf-8") as f:
            f.write("fichier du lecteur\n")
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            c, out, err = self.lancer("retrotest", *self.commun())
        self.assertEqual(c, 0, out + err)
        self.assertEqual(sorted(os.listdir(self.sortie)), ["autre.txt", "rapport_retrotest.json", "rapport_retrotest.md"])
        self.assertNotIn("ancien rapport", self.lire_sortie()[1])

    def test_la_poche_et_le_coeur_sont_charges_a_cote_de_ce_fichier_par_defaut(self):
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
            self.lancer("retrotest", *self.commun(empreinte_poche=EMPREINTE_POCHE.upper()))
        self.assertEqual(rt.poche().__file__, CHEMIN_POCHE)
        self.assertEqual(rt.poche().coeur().__file__, CHEMIN_COEUR)


class TestCommandeRefus(Atelier):
    """Chaque refus a son code, sa phrase sur la sortie standard, et n'écrit rien."""

    def test_parametres_non_conformes_code_2(self):
        r = self.refus(2, "retrotest", *self.commun(empreinte_params="0" * 64))
        self.assertIn("paramètres refusés : bloc différent de celui du prompt", r["erreur"])
        self.assertEqual(r["empreinte"], C.empreinte(self.prives))
        r = self.refus(2, "walk-forward", *self.commun(empreinte_params=""))
        self.assertIn("paramètres refusés : empreinte attendue non fournie", r["erreur"])

    def test_le_message_d_erreur_garde_ses_accents(self):
        c, out, err = self.lancer("retrotest", *self.commun(empreinte_params="0" * 64))
        self.assertEqual((c, err), (2, ""))
        self.assertIn("paramètres refusés : bloc différent de celui du prompt", out)
        self.assertNotIn("\\u", out)

    def test_les_empreintes_annoncees_sont_acceptees_en_majuscules(self):
        # acceptées : le refus suivant est celui du fichier de données absent (5), pas celui des paramètres (2) ni du cœur (3)
        r = self.refus(5, "retrotest", *self.commun(empreinte_params=C.empreinte(self.prives).upper(), empreinte_coeur=sha(CHEMIN_COEUR).upper(),
                                                     empreinte_poche=EMPREINTE_POCHE.upper(), donnees=os.path.join(self.d, "absent.json")))
        self.assertIn("absent.json illisible", r["erreur"])

    def test_parametres_invalides_code_2(self):
        q = copy.deepcopy(self.prives)
        q.setdefault("risque", {})["risque_trade_pct"] = 0.05
        r = self.refus(2, "retrotest", *self.commun(params=self.fichier_json("q.json", q), empreinte_params=C.empreinte(q)))
        self.assertTrue(r["erreur"].startswith("paramètres invalides : "), r["erreur"])
        self.assertIn("risque.risque_trade_pct", r["erreur"])
        self.assertEqual(r["erreurs"], po.valider_params(po.charger_params(q)))
        self.assertEqual(len(r["erreurs"]), 1)

    def test_filtre_vix_refuse_code_2(self):
        q = copy.deepcopy(self.prives)
        q.setdefault("signal", {})["vix_max"] = 30
        self.assertEqual(po.valider_params(po.charger_params(q)), [], "valide en production : c'est le rétro-test qui le refuse")
        r = self.refus(2, "retrotest", *self.commun(params=self.fichier_json("q.json", q), empreinte_params=C.empreinte(q)))
        self.assertIn("signal.vix_max", r["erreur"])
        self.assertIn("historique du VIX", r["erreur"])

    def test_coeur_refuse_code_3(self):
        r = self.refus(3, "retrotest", *self.commun(empreinte_coeur="0" * 64))
        self.assertIn("empreinte du cœur différente de celle annoncée : " + sha(CHEMIN_COEUR), r["erreur"])
        r = self.refus(3, "retrotest", *self.commun(coeur=os.path.join(self.d, "absent", "moteur_v3.py")))
        self.assertIn("cœur illisible", r["erreur"])
        cassé = os.path.join(self.d, "moteur_casse.py")
        with open(cassé, "w", encoding="utf-8") as f:
            f.write("raise RuntimeError('cassé')\n")
        r = self.refus(3, "retrotest", *self.commun(coeur=cassé, empreinte_coeur=sha(cassé)))
        self.assertIn("cœur inexécutable", r["erreur"])

    def test_poche_refusee_code_3(self):
        r = self.refus(3, "retrotest", *self.commun(empreinte_poche="0" * 64))
        self.assertIn("empreinte de poche_offensive.py différente de celle annoncée : " + EMPREINTE_POCHE, r["erreur"])
        r = self.refus(3, "retrotest", *self.commun(poche=os.path.join(self.d, "absent", "poche_offensive.py")))
        self.assertIn("poche_offensive.py illisible", r["erreur"])
        cassee = os.path.join(self.d, "poche_cassee.py")
        with open(cassee, "w", encoding="utf-8") as f:
            f.write("def (:\n")
        r = self.refus(3, "walk-forward", *self.commun(poche=cassee, empreinte_poche=sha(cassee)))
        self.assertIn("poche_offensive.py inexécutable", r["erreur"])

    def test_l_ordre_des_verifications(self):
        # la poche d'abord, puis le cœur, puis les paramètres, puis les données : chaque refus est celui du premier contrôle qui échoue
        faux = "0" * 64
        absent = os.path.join(self.d, "absent.json")
        r = self.refus(3, "retrotest", *self.commun(empreinte_poche=faux, empreinte_coeur=faux, empreinte_params=faux, donnees=absent))
        self.assertIn("poche_offensive.py", r["erreur"])
        r = self.refus(3, "retrotest", *self.commun(empreinte_coeur=faux, empreinte_params=faux, donnees=absent))
        self.assertIn("cœur", r["erreur"])
        r = self.refus(2, "retrotest", *self.commun(empreinte_params=faux, donnees=absent))
        self.assertIn("paramètres refusés", r["erreur"])
        r = self.refus(5, "walk-forward", *self.commun(donnees=absent, grille=absent))
        self.assertIn("absent.json illisible", r["erreur"])

    def test_fichiers_illisibles_code_5(self):
        absent = os.path.join(self.d, "absent.json")
        mal_forme = os.path.join(self.d, "mal_forme.json")
        with open(mal_forme, "w", encoding="utf-8") as f:
            f.write("{pas du json")
        trop_imbrique = os.path.join(self.d, "profond.json")
        with open(trop_imbrique, "w", encoding="utf-8") as f:
            f.write("[" * 200000 + "]" * 200000)
        pas_utf8 = os.path.join(self.d, "latin1.json")
        with open(pas_utf8, "wb") as f:
            f.write(b'{"x": "caf\xe9"}')
        for nom, f in (("absent", absent), ("mal formé", mal_forme), ("trop imbriqué", trop_imbrique), ("pas en UTF-8", pas_utf8)):
            for role, argv in (("params", ("retrotest", *self.commun(params=f))), ("données", ("retrotest", *self.commun(donnees=f))),
                               ("grille", ("walk-forward", *self.commun(grille=f, is_seances=126)))):
                with self.subTest(fichier=nom, role=role):
                    r = self.refus(5, *argv)
                    self.assertIn(f"{f} illisible", r["erreur"])

    def test_forme_des_donnees_refusee_code_5(self):
        for nom, brut in (("schéma", {"schema": "autre", "series": {}}), ("liste", []), ("champ inconnu", {**self.brut, "extra": 1}),
                          ("sans séries", {"schema": rt.SCHEMA_DONNEES, "series": {}})):
            with self.subTest(nom):
                r = self.refus(5, "retrotest", *self.commun(donnees=self.fichier_json("brut.json", brut)))
                self.assertIn("données", r["erreur"])

    def test_grille_refusee_code_2(self):
        cas = {
            "schéma": ({"schema": "autre", "parametres": GRILLE_2X2}, "grille-retrotest"),
            "champ en trop": ({"schema": rt.SCHEMA_GRILLE, "parametres": GRILLE_2X2, "x": 1}, "grille-retrotest"),
            "sans paramètres": ({"schema": rt.SCHEMA_GRILLE}, "grille-retrotest"),
            "liste": ([], "grille-retrotest"),
            "grille vide": ({"schema": rt.SCHEMA_GRILLE, "parametres": {}}, "non vide attendu"),
            "grille en liste": ({"schema": rt.SCHEMA_GRILLE, "parametres": [1, 2]}, "non vide attendu"),
            "valeur de production absente": ({"schema": rt.SCHEMA_GRILLE, "parametres": {"signal.cassure": [40, 80]}},
                                              "la valeur de production (55) doit figurer dans la liste"),
            "paramètre non réglable": ({"schema": rt.SCHEMA_GRILLE, "parametres": {"risque.risque_trade_pct": [0.005, 0.01]}},
                                       "paramètre de signal, stop, sortie attendu"),
            "cinq paramètres": ({"schema": rt.SCHEMA_GRILLE, "parametres": {"signal.cassure": [40, 55], "sortie.tp1_r": [1.5, 2.0],
                                                                            "stop.atr_stop": [2.0, 2.5], "sortie.trail_atr": [3.0, 4.0],
                                                                            "signal.rs_court": [21, 30]}}, "4 paramètres au plus (5)"),
        }
        for nom, (grille, phrase) in cas.items():
            with self.subTest(nom):
                r = self.refus(2, "walk-forward", *self.commun(grille=self.fichier_json("g.json", grille), is_seances=126))
                self.assertIn(phrase, r["erreur"])

    def test_la_grille_refusee_donne_ses_erreurs(self):
        g = {"schema": rt.SCHEMA_GRILLE, "parametres": {"signal.cassure": [40, 80], "sortie.tp1_r": [1.5, 3.0]}}
        r = self.refus(2, "walk-forward", *self.commun(grille=self.fichier_json("g.json", g), is_seances=126))
        self.assertTrue(r["erreur"].startswith("grille refusée : "), r["erreur"])
        self.assertEqual(len(r["erreurs"]), 2)
        self.assertEqual(r["erreur"], "grille refusée : " + " ; ".join(r["erreurs"]))

    def test_fenetres_refusees_code_2(self):
        r = self.refus(2, "walk-forward", *self.commun(grille=self.f_grille, is_seances=0))
        self.assertIn("une fenêtre d'apprentissage est nécessaire", r["erreur"])
        r = self.refus(2, "walk-forward", *self.commun(is_seances=0))
        self.assertIn("une fenêtre d'apprentissage est nécessaire", r["erreur"], "la grille par défaut a aussi besoin d'un apprentissage")
        for argv in (("walk-forward", *self.commun(grille=self.f_grille, is_seances=125)), ("retrotest", *self.commun(oos_seances=20)),
                     ("retrotest", *self.commun(oos_seances=0)), ("retrotest", *self.commun(oos_seances=-63))):
            with self.subTest(argv=argv[0]):
                r = self.refus(2, *argv)
                self.assertIn("apprentissage d'au moins 126 séances (ou 0), test d'au moins 21", r["erreur"])

    def test_historique_trop_court_code_6(self):
        prem, n = rt.premiere_seance(self.p), len(self.donnees["seances"])
        r = self.refus(6, "retrotest", *self.commun(oos_seances=700))
        self.assertIn(f"historique trop court : {n} séances, au moins {prem + 700} requises ({prem} d'échauffement, 0 d'apprentissage, "
                      f"700 de test)", r["erreur"])
        # valeurs par défaut de walk-forward : apprentissage de 756 séances, grille par défaut acceptée par les garde-fous
        r = self.refus(6, "walk-forward", *self.commun())
        self.assertIn(f"au moins {prem + 756 + 63} requises ({prem} d'échauffement, 756 d'apprentissage, 63 de test)", r["erreur"])
        # valeur par défaut du test de retrotest : 252 séances
        court, _ = rt.donnees_synthetiques(graine=1, n_seances=prem + 251)
        r = self.refus(6, "retrotest", *self.commun(donnees=self.fichier_json("court.json", court), oos_seances=None))
        self.assertIn(f"historique trop court : {prem + 251} séances, au moins {prem + 252} requises ({prem} d'échauffement, 0 d'apprentissage, "
                      f"252 de test)", r["erreur"])

    def test_indice_douteux_code_6(self):
        brut = copy.deepcopy(self.brut)
        brut["series"]["IDX"]["barres"][100][2] = 0.5
        r = self.refus(6, "retrotest", *self.commun(donnees=self.fichier_json("brut.json", brut)))
        self.assertEqual((r["indice"], r["motifs"]), ("IDX", ["BARRE_INCOHERENTE"]))
        self.assertIn("indice IDX inutilisable : BARRE_INCOHERENTE", r["erreur"])

    def test_aucune_ligne_exploitable_code_6(self):
        brut = copy.deepcopy(self.brut)
        for cle in ("A1", "A2", "A3", "A4", "E1"):
            brut["series"][cle]["barres"][100][2] = 0.5
        r = self.refus(6, "retrotest", *self.commun(donnees=self.fichier_json("brut.json", brut)))
        self.assertEqual(sorted(r["exclues"]), ["A1", "A2", "A3", "A4", "E1"])
        self.assertEqual(r["exclues"]["A1"], ["BARRE_INCOHERENTE"])
        self.assertIn("aucune ligne exploitable", r["erreur"])

    def test_dossier_de_sortie_impossible_code_5(self):
        fichier = os.path.join(self.d, "un_fichier")
        with open(fichier, "w", encoding="utf-8") as f:
            f.write("pas un dossier\n")
        for sortie in (fichier, os.path.join(fichier, "sous")):
            with self.subTest(sortie=os.path.basename(sortie)):
                with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()):
                    c, out, err = self.lancer("retrotest", *self.commun(sortie=sortie))
                self.assertEqual(c, 5, out + err)
                r = json.loads(out)
                self.assertIn("impossible à écrire", r["erreur"])
                self.assertIn(sortie, r["erreur"])
        with open(fichier, encoding="utf-8") as f:
            self.assertEqual(f.read(), "pas un dossier\n")

    def test_rien_n_est_ecrit_si_le_rendu_echoue(self):
        with mock.patch.object(rt, "walk_forward", return_value=wf_sans_grille()), \
                mock.patch.object(rt, "rendre_rapport", side_effect=RuntimeError("rendu")):
            with self.assertRaises(RuntimeError):
                self.lancer("retrotest", *self.commun())
        self.assertFalse(os.path.exists(self.sortie), "ni le JSON ni le texte : les deux sont prêts avant la première écriture")


class TestCommandeArguments(Atelier):
    def test_arguments_invalides_code_2(self):
        cas = {
            "aucune commande": [],
            "commande inconnue": ["inconnue"],
            "retrotest sans options": ["retrotest"],
            "walk-forward sans options": ["walk-forward"],
            "sans fichier de paramètres": ["retrotest", *self.commun(params=None)],
            "sans empreinte des paramètres": ["retrotest", *self.commun(empreinte_params=None)],
            "sans empreinte du cœur": ["retrotest", *self.commun(empreinte_coeur=None)],
            "sans données": ["retrotest", *self.commun(donnees=None)],
            "sans dossier de sortie": ["walk-forward", *self.commun(sortie=None)],
            "grille réservée à walk-forward": ["retrotest", *self.commun(grille=self.f_grille)],
            "apprentissage réservé à walk-forward": ["retrotest", *self.commun(is_seances=126)],
            "test non entier": ["retrotest", *self.commun(oos_seances="abc")],
            "option inconnue": ["retrotest", *self.commun(), "--inconnue"],
            "selftest n'a pas d'options": ["selftest", "--params", self.f_params],
        }
        for nom, argv in cas.items():
            with self.subTest(nom):
                with self.assertRaises(SystemExit) as c:
                    self.lancer(*argv)
                self.assertEqual(c.exception.code, 2)

    def test_main_lit_sys_argv_sans_argument(self):
        sortie = io.StringIO()
        with mock.patch.object(sys, "argv", ["poche_retrotest.py", "version"]), contextlib.redirect_stdout(sortie):
            code = rt.main()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(sortie.getvalue())["version"], rt.VERSION)


class TestSelftestEtVersion(Atelier):
    def test_selftest_ok_code_0(self):
        faux = {"ok": True, "controles": [{"nom": "x", "ok": True}], "version": rt.VERSION}
        with mock.patch.object(rt, "selftest", return_value=faux):
            c, out, err = self.lancer("selftest")
        self.assertEqual((c, out, err), (0, json.dumps(faux, ensure_ascii=False, indent=1) + "\n", ""))

    def test_selftest_en_echec_code_1(self):
        faux = {"ok": False, "controles": [{"nom": "x", "ok": False}], "version": rt.VERSION}
        with mock.patch.object(rt, "selftest", return_value=faux):
            c, out, err = self.lancer("selftest")
        self.assertEqual((c, json.loads(out)), (1, faux))

    def test_version(self):
        c, out, err = self.lancer("version")
        self.assertEqual((c, err), (0, ""))
        self.assertEqual(json.loads(out), {"version": rt.VERSION, "poche_offensive": EMPREINTE_POCHE, "coeur": sha(CHEMIN_COEUR),
                                           "retrotest": sha(CHEMIN_MODULE)})

    def test_version_sans_coeur_lisible(self):
        c, out, err = self.lancer("version", "--coeur", os.path.join(self.d, "absent", "moteur_v3.py"))
        self.assertEqual(c, 0, out + err)
        self.assertIsNone(json.loads(out)["coeur"])
        self.assertEqual(json.loads(out)["poche_offensive"], EMPREINTE_POCHE)

    def test_version_avec_poche_et_coeur_donnes(self):
        copie = os.path.join(self.d, "poche_offensive.py")
        with open(CHEMIN_POCHE, "rb") as f, open(copie, "wb") as g:
            g.write(f.read() + b"\n# copie\n")
        c, out, err = self.lancer("version", "--poche", copie, "--coeur", CHEMIN_COEUR)
        self.assertEqual(c, 0, out + err)
        r = json.loads(out)
        self.assertEqual((r["poche_offensive"], r["coeur"]), (sha(copie), sha(CHEMIN_COEUR)))
        # le cœur est cherché à côté de la poche chargée : la copie n'a pas de voisin
        c, out, err = self.lancer("version", "--poche", copie)
        self.assertEqual((c, json.loads(out)["coeur"]), (0, None))

    def test_version_poche_illisible_code_3(self):
        c, out, err = self.lancer("version", "--poche", os.path.join(self.d, "absent", "poche_offensive.py"))
        self.assertEqual(c, 3)
        self.assertIn("poche_offensive.py illisible", json.loads(out)["erreur"])


class TestSelftest(unittest.TestCase):
    def setUp(self):
        self._sauve = (rt._PO, rt._PO_EMPREINTE)
        self.addCleanup(self.restaurer)

    def restaurer(self):
        rt._PO, rt._PO_EMPREINTE = self._sauve

    def test_tous_les_controles_passent(self):
        r = rt.selftest()
        self.assertTrue(r["ok"], [c for c in r["controles"] if not c["ok"]])
        self.assertEqual(r["version"], rt.VERSION)
        noms = [c["nom"] for c in r["controles"]]
        self.assertEqual(len(noms), 14)
        self.assertEqual(len(set(noms)), 14)
        self.assertTrue(all(c["ok"] is True for c in r["controles"]))
        for phrase in ("aucun regard vers l'avenir", "déterminisme", "NON_REJETEE", "REJETEE", "81 combinaisons", "cinq paramètres"):
            self.assertTrue(any(phrase in n for n in noms), phrase)

    def test_un_regard_vers_l_avenir_est_detecte(self):
        vrai = rt.simuler

        def fuite(donnees, *a, **k):
            return {**vrai(donnees, *a, **k), "arret": donnees["empreinte"]}      # le résultat dépend de toutes les barres, futur compris

        with mock.patch.object(rt, "simuler", fuite):
            r = rt.selftest()
        self.assertFalse(r["ok"])
        self.assertEqual([c["nom"] for c in r["controles"] if not c["ok"]],
                         ["aucun regard vers l'avenir : changer toutes les barres après la séance finale ne change rien"])

    def test_des_garde_fous_casses_sont_detectes(self):
        with mock.patch.object(rt, "controle_grille", lambda *a, **k: []), \
                mock.patch.object(rt, "evaluer_verdict", lambda m: {"verdict": "NON_REJETEE"}):
            r = rt.selftest()
        self.assertFalse(r["ok"])
        self.assertEqual(sorted(c["nom"] for c in r["controles"] if not c["ok"]), sorted([
            "grille : cinq paramètres refusés", "grille : valeur de production absente refusée",
            "grille : le risque par trade ne se règle pas sur l'historique", "grille : plus de 81 combinaisons refusées",
            "verdict : espérance négative avec assez de trades → REJETEE",
            "verdict : espérance négative sans assez de trades → NON_CONCLUANT", "verdict : plateau non évalué → NON_CONCLUANT"]))

    def en_echec(self, r):
        return [c["nom"] for c in r["controles"] if not c["ok"]]

    def test_des_parametres_refuses_par_la_production_sont_detectes(self):
        with mock.patch.object(rt.poche(), "valider_params", return_value=["refusé"]):
            r = rt.selftest()
        self.assertFalse(r["ok"])
        self.assertIn("jeu synthétique : paramètres acceptés par les garde-fous de production", self.en_echec(r))

    def test_des_fenetres_decalees_ou_qui_se_touchent_mal_sont_detectees(self):
        vrai = rt.fenetres_walk_forward
        nom = "fenêtres : tests contigus, apprentissage juste avant, 3 fenêtres sur 2000 séances"

        def decalees(*a, **k):
            return [{**f, "oos": (f["oos"][0] + 1, f["oos"][1] + 1)} for f in vrai(*a, **k)]

        def chevauchantes(*a, **k):
            return [{**f, "is": (f["is"][0], f["oos"][0])} for f in vrai(*a, **k)]

        def trop_peu(*a, **k):
            return vrai(*a, **k)[:2]

        for nom_variante, variante in (("décalées", decalees), ("chevauchantes", chevauchantes), ("trop peu", trop_peu)):
            with self.subTest(nom_variante), mock.patch.object(rt, "fenetres_walk_forward", variante):
                r = rt.selftest()
                self.assertFalse(r["ok"])
                self.assertEqual(self.en_echec(r), [nom])

    def test_un_calcul_instable_est_detecte(self):
        vrai = rt.simuler
        appels = []

        def instable(*a, **k):
            appels.append(1)
            return {**vrai(*a, **k), "bruit": len(appels)}               # une clé que le contrôle de l'avenir ne regarde pas

        with mock.patch.object(rt, "simuler", instable):
            r = rt.selftest()
        self.assertEqual(self.en_echec(r), ["déterminisme : deux exécutions identiques"])

    def test_un_jeu_sans_proposition_est_detecte(self):
        vrai = rt.simuler

        def vide(*a, **k):
            r = vrai(*a, **k)
            return {**r, "propositions": {**r["propositions"], "deposees": 0}}

        with mock.patch.object(rt, "simuler", vide):
            r = rt.selftest()
        self.assertEqual(self.en_echec(r), ["le jeu synthétique produit des propositions (le contrôle suivant n'est pas vide)"])

    def test_avenir_modifie_garde_les_dates_et_volumes_d_origine(self):
        brut, _ = rt.donnees_synthetiques(graine=3, n_seances=900)
        for serie in brut["series"].values():
            for j in (701, 800, 899):
                serie["barres"][j][0] = f"1999-01-{j % 28 + 1:02d}"
                serie["barres"][j][5] = 777 + j
        out = rt._avenir_modifie(brut, 4, 700, 900)
        for cle, serie in out["series"].items():
            for j in (701, 800, 899):
                self.assertEqual((serie["barres"][j][0], serie["barres"][j][5]),
                                 (brut["series"][cle]["barres"][j][0], brut["series"][cle]["barres"][j][5]), (cle, j))

    def test_avenir_modifie_ne_change_que_l_avenir(self):
        brut, _ = rt.donnees_synthetiques(graine=3, n_seances=900)
        intact = copy.deepcopy(brut)
        autre, _ = rt.donnees_synthetiques(graine=4, n_seances=900)
        out = rt._avenir_modifie(brut, 4, 700, 900)
        self.assertEqual(brut, intact, "les données d'entrée ne sont pas modifiées")
        self.assertEqual(set(out), set(brut))
        self.assertEqual({k: v for k, v in out.items() if k != "series"}, {k: v for k, v in brut.items() if k != "series"})
        self.assertEqual(sorted(out["series"]), sorted(brut["series"]))
        for cle, serie in out["series"].items():
            with self.subTest(cle):
                a, b, k = brut["series"][cle]["barres"], serie["barres"], autre["series"][cle]["barres"]
                self.assertEqual(b[:701], a[:701], "jusqu'à la séance 700 incluse : identique")
                self.assertEqual(len(b), len(a))
                self.assertEqual([x[0] for x in b], [x[0] for x in a], "mêmes dates")
                self.assertEqual([x[5] for x in b], [x[5] for x in a], "mêmes volumes")
                self.assertTrue(all(b[j][1:5] != a[j][1:5] for j in range(701, 900)))
                f = a[700][4] / k[700][4]
                for j in (701, 750, 899):
                    for i in (1, 2, 3, 4):
                        self.assertAlmostEqual(b[j][i], k[j][i] * f, delta=6e-5)
                self.assertEqual({k2: v for k2, v in serie.items() if k2 != "barres"}, {k2: v for k2, v in brut["series"][cle].items() if k2 != "barres"})


class TestScriptIsole(Atelier):
    """Le fichier exécuté comme un script, sous `python3 -I` : le cœur et la poche sont chargés par leur chemin, jamais importés depuis le
    dossier courant ni depuis celui du script (des json.py piégés y sont posés), et rien n'est écrit hors du dossier de sortie."""

    def setUp(self):
        super().setUp()
        self.outil = os.path.join(self.d, "outil")
        self.ailleurs = os.path.join(self.d, "ailleurs")
        os.makedirs(self.outil)
        os.makedirs(self.ailleurs)
        for nom in ("poche_retrotest.py", "poche_offensive.py", "moteur_v3.py"):
            shutil.copy(os.path.join(ICI, nom), self.outil)
        for dossier in (self.outil, self.ailleurs):
            with open(os.path.join(dossier, "json.py"), "w", encoding="utf-8") as f:
                f.write("raise RuntimeError('json du dossier courant importé')\n")
        self.script = os.path.join(self.outil, "poche_retrotest.py")

    def script_i(self, *argv):
        return subprocess.run([sys.executable, "-I", self.script, *argv], cwd=self.ailleurs, capture_output=True, text=True,
                              encoding="utf-8", timeout=300)

    def test_version(self):
        r = self.script_i("version")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(json.loads(r.stdout), {"version": rt.VERSION, "poche_offensive": EMPREINTE_POCHE, "coeur": sha(CHEMIN_COEUR),
                                                "retrotest": sha(CHEMIN_MODULE)})

    def test_selftest(self):
        r = self.script_i("selftest")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertTrue(json.loads(r.stdout)["ok"])

    def test_walk_forward_complet_identique_au_calcul_en_processus(self):
        sortie = os.path.join(self.d, "sortie_script")
        r = self.script_i("walk-forward", *self.commun(grille=self.f_grille, is_seances=126, sortie=sortie))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count("\n"), 1)
        self.assertRegex(r.stderr, r"(?m)^\[retrotest\] fenêtre 1/4$")
        self.assertRegex(r.stderr, r"(?m)^\[retrotest\] fenêtre 4/4$")
        self.assertNotIn("Traceback", r.stderr)
        texte_json, texte_md = self.lire_sortie(sortie)
        rapport = json.loads(texte_json)
        # un autre processus, une autre graine de hachage, les mêmes résultats que le calcul fait ici (tests de walk_forward)
        attendu = self.attendu(wf_petit(), GRILLE_2X2, rapport["calcule_le"])
        self.assertEqual(rapport, json.loads(json.dumps(attendu)))
        self.assertEqual(texte_md, rt.rendre_rapport(attendu))
        self.assertEqual(json.loads(r.stdout)["verdict"], rapport["verdict"]["verdict"])
        self.assertEqual(sorted(os.listdir(self.ailleurs)), ["json.py"], "rien n'est écrit dans le dossier courant")
        self.assertEqual(sorted(os.listdir(self.outil)), ["json.py", "moteur_v3.py", "poche_offensive.py", "poche_retrotest.py"],
                         "ni octets compilés ni fichier à côté du code")

    def test_codes_de_sortie_et_sortie_standard(self):
        absent = os.path.join(self.d, "absent.json")
        for code, opts in ((2, self.commun(empreinte_params="0" * 64)), (3, self.commun(empreinte_coeur="0" * 64)),
                           (5, self.commun(donnees=absent)), (6, self.commun(oos_seances=700))):
            with self.subTest(code=code):
                r = self.script_i("retrotest", *opts)
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                self.assertIn("erreur", json.loads(r.stdout))
                self.assertEqual(r.stderr, "")
        self.assertFalse(os.path.exists(self.sortie))
        r = self.script_i()
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("usage:", r.stderr)


if __name__ == "__main__":
    unittest.main()
