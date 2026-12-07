#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests publics de poche_offensive.py : données entièrement synthétiques (graines fixes), aucune donnée personnelle.

    python3 -m unittest -v test_poche_offensive

Ce qui est vérifié : le chargement du cœur par empreinte, les indicateurs, la cascade de verdict, la taille,
le plan de sortie et son modèle de remplissage, la comptabilité en R net de coûts, les freins (disjoncteurs,
suspension, arrêt), le validateur de propositions (un test par code de rejet), l'intégrité de l'état scellé
et les commandes, y compris sous `python3 -I`.
"""
import ast
import contextlib
import copy
import datetime as dt
import hashlib
import importlib.util
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ICI = os.path.dirname(os.path.abspath(__file__))
CHEMIN_MODULE = os.path.join(ICI, "poche_offensive.py")
CHEMIN_COEUR = os.path.join(ICI, "moteur_v3.py")

_spec = importlib.util.spec_from_file_location("poche_offensive_sous_test", CHEMIN_MODULE)
po = importlib.util.module_from_spec(_spec)
sys.modules["poche_offensive_sous_test"] = po
_spec.loader.exec_module(po)
po.charger_coeur(CHEMIN_COEUR)
C = po.coeur()


# ───────────────────────────── Données synthétiques ─────────────────────────────

FIN = dt.date(2026, 12, 4)                 # vendredi : séance Euronext
FIN_NY = dt.date(2026, 12, 3)              # à 17 h UTC, la séance de New York du 4 n'est pas close
MAINTENANT = "2026-12-04T17:00:00Z"
ENTREE_PREVUE = dt.date(2026, 12, 7)       # lundi


def seances(fin, n, marche="XPAR"):
    out, d = [], fin
    while len(out) < n:
        if C.est_seance(d, marche):
            out.append(d)
        d -= dt.timedelta(days=1)
    return sorted(out)


def serie(fin, n, depart, derive, bruit, graine, marche="XPAR", saut_final=0.0):
    """Marche aléatoire à dérive par séance ; barres construites autour des clôtures. Déterministe."""
    rng = random.Random(graine)
    ds = seances(fin, n, marche)
    clotures, px = [], depart
    for i, _ in enumerate(ds):
        px *= 1 + derive + (rng.random() - 0.5) * 2 * bruit
        if i == n - 1:
            px *= 1 + saut_final
        clotures.append(px)
    barres, prec = [], depart
    for d, k in zip(ds, clotures):
        o = prec * (1 + (rng.random() - 0.5) * bruit)
        h = max(o, k) * (1 + rng.random() * bruit * 0.5)
        b = min(o, k) * (1 - rng.random() * bruit * 0.5)
        barres.append([d.isoformat(), round(o, 4), round(h, 4), round(b, 4), round(k, 4), 100000])
        prec = k
    return {"marche": marche, "ajuste_splits": True, "source": "synthetique", "barres": barres}


def serie_par_troncons(fin, troncons, depart, bruit, graine, marche="XPAR"):
    """Tendance par tronçons [(séances, rendement du tronçon), ...] : permet de fabriquer un rebond après une baisse."""
    rng = random.Random(graine)
    ds = seances(fin, sum(k for k, _ in troncons), marche)
    derives = [(1 + r) ** (1.0 / k) - 1 for k, r in troncons for _ in range(k)]
    clotures, px = [], depart
    for dr in derives:
        px *= 1 + dr + (rng.random() - 0.5) * 2 * bruit
        clotures.append(px)
    barres, prec = [], depart
    for d, k in zip(ds, clotures):
        o = prec * (1 + (rng.random() - 0.5) * bruit)
        h = max(o, k) * (1 + rng.random() * bruit * 0.5)
        b = min(o, k) * (1 - rng.random() * bruit * 0.5)
        barres.append([d.isoformat(), round(o, 4), round(h, 4), round(b, 4), round(k, 4), 100000])
        prec = k
    return {"marche": marche, "ajuste_splits": True, "source": "synthetique", "barres": barres}


IDX = serie(FIN, 300, 100, 0.0003, 0.005, 105)                      # indice haussier lent
SER_A = serie(FIN, 300, 50, 0.0015, 0.008, 5, saut_final=0.012)     # LONG_OK : cassure d'une tendance saine
SER_B = serie(FIN, 300, 80, -0.0010, 0.008, 11)                     # tendance baissière : NO_TRADE
SER_C = serie(FIN_NY, 300, 50, 0.0015, 0.008, 5)                    # série périmée (finit la veille)
SER_D = serie(FIN, 300, 50, 0.0015, 0.008, 5, saut_final=-0.006)    # tendance saine, pas de déclencheur : EN_VEILLE
SER_E = serie(FIN, 300, 50, 0.0012, 0.006, 21, saut_final=0.008)    # ETF : LONG_OK

UNIVERS = {
    "A": {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": "industrie", "enveloppe": "PEA"},
    "B": {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": "industrie", "enveloppe": "PEA"},
    "C": {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": "luxe", "enveloppe": "PEA"},
    "D": {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": "sante", "enveloppe": "PEA"},
    "E": {"marche": "XPAR", "devise": "EUR", "type": "etf", "theme": "monde", "enveloppe": "PEA"},
}
PRIVES = {"capital_initial_eur": 10000, "indice_reference": "IDX", "mode": "papier", "univers": UNIVERS}
PARAMS = po.charger_params(PRIVES)
FAITS = {"A": {"prochains_resultats": "2027-03-01"}, "B": {"prochains_resultats": "2027-03-01"},
         "C": {"prochains_resultats": "2027-03-01"}, "D": {"prochains_resultats": "2027-03-01"}}


def observations_cloture(cle, valeur, date=FIN, deux=True):
    base = {"cle": cle, "date_obs": date.isoformat(), "valeur": valeur, "extraction": "extrait_textuel"}
    obs = [{**base, "source_nom": "Euronext", "source_type": "primaire", "url": "https://exemple.invalid/a"}]
    if deux:
        obs.append({**base, "source_nom": "Courtier", "source_type": "secondaire", "url": "https://exemple.invalid/b"})
    return obs


def derniere_cloture(brut):
    return brut["barres"][-1][4]


def collecte(series=None, faits=None, observations=None, maintenant=MAINTENANT):
    series = series or {"A": SER_A, "B": SER_B, "C": SER_C, "D": SER_D, "E": SER_E, "IDX": IDX}
    if observations is None:
        observations = observations_cloture("A", derniere_cloture(SER_A)) + observations_cloture("E", derniere_cloture(SER_E)) \
            + observations_cloture("B", derniere_cloture(SER_B))
    return {"run": {"maintenant": maintenant}, "series": series, "faits": FAITS if faits is None else faits,
            "observations": observations}


COLLECTE = collecte()
CTX = po.contexte_depuis_collecte(COLLECTE, PARAMS)
SERIES = po.series_depuis_collecte(COLLECTE, PARAMS)
VERDICT_A = po.verdict_setup("A", UNIVERS["A"], SERIES["A"], SERIES["IDX"], CTX, PARAMS)
MES_A = VERDICT_A["mesures"]
VERDICT_B = po.verdict_setup("B", UNIVERS["B"], SERIES["B"], SERIES["IDX"], CTX, PARAMS)
MES_B = VERDICT_B["mesures"]


def bas(x):
    """Prix arrondi vers le bas au centime : un stop d'agent ne doit jamais être plus proche que le niveau calculé."""
    return int(x * 100) / 100


def proposition(**kw):
    p = {"cle": "A", "jambe": "systematique", "entree": round(MES_A["close"], 2), "stop": bas(VERDICT_A["stop_suggere"]),
         "invalidation": "clôture sous le plus bas des 10 derniers jours",
         "these": "cassure d'une tendance haussière avec force relative positive",
         "contre_these": "résultats annuels décevants ou retournement du marché"}
    p.update(kw)
    return p


def etat_neuf(params=None):
    return po.etat_vide(params or PARAMS)


def position(cle, jambe="systematique", theme="autre", entree=100.0, stop=95.0, unites=10,
             date_entree="2026-11-20", dernier=None, **kw):
    pos = {"id": f"PO-{cle}", "cle": cle, "jambe": jambe, "theme": theme, "date_entree": date_entree,
           "entree": entree, "unites": unites, "unites_init": unites, "stop_initial": stop, "stop": stop,
           "R_unitaire": round(entree - stop, 6), "tp1_prix": entree + 2 * (entree - stop), "tp1_unites": unites // 2,
           "tp1_pris": False, "sessions": 5, "dernier_cours": dernier if dernier is not None else entree,
           "ordre_sortie": None, "couts_entree": 0.0, "produit_brut": 0.0, "couts_sortie": 0.0, "derniere_raison": None}
    pos.update(kw)
    return pos


def avec_positions(etat, *positions):
    """Ajoute des positions en déduisant leur coût du cash : la valeur de la poche ne change pas."""
    for pos in positions:
        etat["capital"]["cash"] = po._arrondi(etat["capital"]["cash"] - pos["unites"] * pos["entree"], 6)
        etat["positions"][pos["id"]] = pos
    return po.sceller(etat)


def proposition_en_attente(cle, jambe="systematique", theme="autre", date_prevue="2026-12-07", expire="2026-12-08",
                           risque_eur=40.0):
    return {"id": f"PA-{cle}", "cle": cle, "jambe": jambe, "theme": theme, "date_decision": "2026-12-04",
            "date_entree_prevue": date_prevue, "expire_le": expire, "entree_ref": 50.0, "stop": 48.0,
            "unites": 20, "limite_achat": 50.5, "risque_eur": risque_eur}


def codes(res):
    return [r["code"] for r in res["rejets"]]


def valider(prop, etat=None, params=None, ctx=None, series=None):
    return po.valider_proposition(prop, etat if etat is not None else etat_neuf(params),
                                  ctx or CTX, params or PARAMS, series or SERIES)


def lire(chemin, encoding="utf-8"):
    with open(chemin, encoding=encoding) as f:
        return f.read()


def lire_json(chemin, encoding="utf-8"):
    return json.loads(lire(chemin, encoding))


def barre(d, o, h, b, c):
    return {"d": d if isinstance(d, dt.date) else dt.date.fromisoformat(d), "o": o, "h": h, "b": b, "c": c}


# ───────────────────────────── Cœur et hygiène du fichier ─────────────────────────────

class TestCoeur(unittest.TestCase):
    def test_empreinte_correcte_acceptee(self):
        with open(CHEMIN_COEUR, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        mod, h2 = po.charger_coeur(CHEMIN_COEUR, h)
        self.assertEqual(h, h2)
        self.assertTrue(hasattr(mod, "valider_observations"))
        po.charger_coeur(CHEMIN_COEUR, h.upper() + " ")      # casse et espaces tolérés
        po.charger_coeur(CHEMIN_COEUR)

    def test_empreinte_differente_refusee(self):
        with self.assertRaises(po.ErreurCoeur):
            po.charger_coeur(CHEMIN_COEUR, "0" * 64)
        po.charger_coeur(CHEMIN_COEUR)

    def test_coeur_illisible(self):
        with self.assertRaises(po.ErreurCoeur):
            po.charger_coeur(os.path.join(ICI, "absent_moteur.py"))
        po.charger_coeur(CHEMIN_COEUR)

    def test_octets_verifies_sont_les_octets_executes(self):
        """Un cœur modifié ne passe pas la vérification, même s'il reste valide en Python."""
        with tempfile.TemporaryDirectory() as d:
            copie = os.path.join(d, "moteur_v3.py")
            with open(CHEMIN_COEUR, "rb") as f:
                src = f.read()
            with open(copie, "wb") as f:
                f.write(src + b"\n# modification\n")
            with self.assertRaises(po.ErreurCoeur):
                po.charger_coeur(copie, hashlib.sha256(src).hexdigest())
        po.charger_coeur(CHEMIN_COEUR)

    def test_imports_bibliotheque_standard_sans_reseau(self):
        arbre = ast.parse(lire(CHEMIN_MODULE))
        noms = set()
        for n in ast.walk(arbre):
            if isinstance(n, ast.Import):
                noms |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                noms.add((n.module or "").split(".")[0])
        autorises = {"__future__", "argparse", "copy", "datetime", "hashlib", "json", "math", "os", "sys", "types"}
        self.assertLessEqual(noms, autorises, f"imports inattendus : {noms - autorises}")

    def test_syntaxe_python_3_10(self):
        for chemin in (CHEMIN_MODULE, os.path.join(ICI, "test_poche_offensive.py")):
            ast.parse(lire(chemin), feature_version=(3, 10))

    def test_coeur_inexecutable_ne_laisse_pas_de_trace(self):
        avant = po.coeur()
        with tempfile.TemporaryDirectory() as d:
            casse = os.path.join(d, "moteur_v3.py")
            for contenu in ("def (:\n", "raise RuntimeError('boum')\n"):
                with open(casse, "w", encoding="utf-8") as f:
                    f.write(contenu)
                with self.assertRaises(po.ErreurCoeur):
                    po.charger_coeur(casse)
        self.assertIs(po.coeur(), avant)
        self.assertIs(sys.modules["moteur_v3_coeur"], avant)

    def test_selftest(self):
        r = po.selftest()
        self.assertTrue(r["ok"], [n for n, v in r["controles"] if not v])


# ───────────────────────────── Paramètres ─────────────────────────────

class TestParams(unittest.TestCase):
    def test_parametres_minimaux_valides(self):
        self.assertEqual(po.valider_params(PARAMS), [])

    def test_defauts_non_mutes(self):
        avant = copy.deepcopy(po.DEFAUTS_POCHE)
        p = po.charger_params({"capital_initial_eur": 5, "risque": {"max_lignes": 3}})
        p["risque"]["max_lignes"] = 99
        self.assertEqual(po.DEFAUTS_POCHE, avant)

    def test_fusion_sur_un_niveau(self):
        p = po.charger_params({"risque": {"max_lignes": 3}})
        self.assertEqual(p["risque"]["max_lignes"], 3)
        self.assertEqual(p["risque"]["max_par_theme"], po.DEFAUTS_POCHE["risque"]["max_par_theme"])

    def _erreurs(self, **surcharges):
        prives = copy.deepcopy(PRIVES)
        for chemin, valeur in surcharges.items():
            cible = prives
            *debut, fin = chemin.split("__")
            for k in debut:
                cible = cible.setdefault(k, {})
            cible[fin] = valeur
        return po.valider_params(po.charger_params(prives))

    def test_garde_fous_codes(self):
        cas = {
            "risque__risque_trade_pct": 0.03, "risque__plafond_notionnel_pct": 0.5, "risque__max_lignes": 20,
            "risque__budget_risque_ouvert_pct": 0.5, "risque__conviction_min": 0.2,
            "disjoncteurs__dd_gel": 0.4, "disjoncteurs__plancher_r_discretionnaire": 0.0,
            "disjoncteurs__arret_min_trades": 5, "signal__mm_courte": 300, "signal__historique_min": 100,
            "stop__distance_max_pct": 0.9, "stop__atr_min": 9, "sortie__tp1_r": 0.5, "sortie__part_tp1": 1.0,
            "frais__pct_par_ordre": 0.5, "capital_initial_eur": 0, "capital_initial_eur ": None,
        }
        for chemin, valeur in cas.items():
            with self.subTest(chemin=chemin):
                self.assertTrue(self._erreurs(**{chemin.strip(): valeur}), f"{chemin} = {valeur!r} aurait dû être refusé")

    def test_sections_mal_typees_sans_exception(self):
        for section in po.SECTIONS:
            with self.subTest(section=section):
                self.assertTrue(any(f"{section} : objet attendu" in x for x in self._erreurs(**{section: "abc"})))
        self.assertEqual(po.valider_params(None), ["paramètres : objet attendu"])

    def test_recoupement_de_cloture_jamais_abaisse(self):
        def avec(**champs):
            return self._erreurs(univers={"A": {**UNIVERS["A"], **champs}})
        self.assertTrue(avec(exigences_cloture={"sources_min": 1}))
        self.assertTrue(avec(exigences_cloture={"tolerance": 0.05}))
        self.assertTrue(avec(exigences_cloture={"bizarre": 1}))
        self.assertTrue(avec(exigences_cloture={"primaire_requise": "oui"}))
        self.assertTrue(avec(exigences_cloture="x"))
        self.assertEqual(avec(exigences_cloture={"sources_min": 3, "primaire_requise": True, "tolerance": 0.001}), [])
        self.assertTrue(avec(sauts_valides=["2026-02-30"]))
        self.assertTrue(avec(sauts_valides="2026-02-27"))
        self.assertEqual(avec(sauts_valides=["2026-02-27"]), [])
        self.assertTrue(avec(typo=1))

    def test_ordre_des_disjoncteurs(self):
        e = self._erreurs(disjoncteurs__dd_reprise=0.09)
        self.assertTrue(any("dd_reprise < dd_demi_risque < dd_gel" in x for x in e))

    def test_cle_inconnue_refusee(self):
        self.assertTrue(any("riske : clé inconnue" in x for x in self._erreurs(riske=1)))
        self.assertTrue(any("risque.risque_trad_pct : clé inconnue" in x for x in self._erreurs(risque__risque_trad_pct=0.01)))

    def test_univers_contraintes_phase_1(self):
        base = dict(UNIVERS["A"])
        for champ, valeur in (("devise", "USD"), ("marche", "XNYS"), ("type", "option"), ("enveloppe", "AV"), ("theme", " ")):
            with self.subTest(champ=champ):
                u = {"X": {**base, champ: valeur}}
                self.assertTrue(self._erreurs(univers=u))
        self.assertTrue(self._erreurs(univers={}))
        trop = {f"V{i}": dict(base) for i in range(po.UNIVERS_MAX + 1)}
        self.assertTrue(any("30 valeurs au plus" in x for x in self._erreurs(univers=trop)))
        self.assertTrue(any("indice" in x for x in po.valider_params(po.charger_params(
            {"capital_initial_eur": 1000, "univers": {"X": dict(base)}}))))

    def test_empreinte_des_parametres_acceptee_par_le_coeur(self):
        h = C.empreinte(PRIVES)
        self.assertTrue(C.controle_params(PRIVES, h)["conforme"])
        self.assertFalse(C.controle_params({**PRIVES, "capital_initial_eur": 10001}, h)["conforme"])


# ───────────────────────────── Séries et indicateurs ─────────────────────────────

class TestSeriesEtIndicateurs(unittest.TestCase):
    def test_sma_atr_extrema(self):
        self.assertEqual(po.sma([1, 2, 3, 4, 5], 3), 4.0)
        self.assertEqual(po.sma([1, 2, 3, 4, 5], 3, fin=3), 3.0)
        self.assertIsNone(po.sma([1, 2], 3))
        self.assertIsNone(po.sma([1, 2, 3], 3, fin=1))
        S = {"h": [10, 11, 13, 12.5, 14], "b": [8, 8.5, 10, 11, 11.5], "c": [9, 10, 12, 11.5, 13.5]}
        self.assertAlmostEqual(po.atr(S, 3), 2.388889, places=6)
        self.assertIsNone(po.atr(S, 5))
        self.assertEqual(po.plus_haut([1, 5, 3, 4], 3), 5)
        self.assertEqual(po.plus_haut([1, 5, 3, 4], 3, exclure_dernier=True), 5)
        self.assertEqual(po.plus_haut([1, 2, 3, 9], 3, exclure_dernier=True), 3)
        self.assertIsNone(po.plus_haut([1, 2], 3))

    def test_hebdomadaires(self):
        brut = {"marche": "XPAR", "ajuste_splits": True, "barres": [
            ["2026-11-30", 10, 11, 9, 10.5, 1], ["2026-12-01", 10.5, 12, 10, 11, 1], ["2026-12-04", 11, 11.5, 8, 9, 1],
            ["2026-12-07", 9, 10, 8.5, 9.5, 1]]}
        W = po.hebdomadaires(po.normaliser_serie(brut))
        self.assertEqual([d.isoformat() for d in W["d"]], ["2026-12-04", "2026-12-07"])
        self.assertEqual(W["c"], [9, 9.5])
        self.assertEqual(W["h"], [12, 10])
        self.assertEqual(W["b"], [8, 8.5])

    def test_force_relative(self):
        d = [dt.date(2026, 12, 1), dt.date(2026, 12, 2), dt.date(2026, 12, 3)]
        t = {"d": d, "c": [100, 105, 110]}
        i = {"d": d, "c": [100, 102, 105]}
        self.assertAlmostEqual(po.force_relative(t, i, 2), 0.10 - 0.05)
        self.assertIsNone(po.force_relative(t, i, 3))                       # historique commun trop court
        decale = {"d": d[:2] + [dt.date(2026, 12, 4)], "c": [100, 102, 105]}
        self.assertIsNone(po.force_relative(t, decale, 2))                   # dernière date différente

    def test_serie_saine(self):
        S = po.normaliser_serie(SER_A, "A")
        self.assertEqual(S["anomalies"], [])
        self.assertEqual(len(S["c"]), 300)
        self.assertEqual(S["d"][-1], FIN)

    def test_series_illisibles_toujours_bloquantes(self):
        cas = {
            "vide": {"marche": "XPAR", "barres": []},
            "absente": None,
            "prix négatif": {"marche": "XPAR", "barres": [["2026-12-01", 10, 11, 9, -1]]},
            "date illisible": {"marche": "XPAR", "barres": [["pas une date", 10, 11, 9, 10]]},
            "ligne en dictionnaire": {"marche": "XPAR", "barres": [{"d": "2026-12-01"}]},
            "dates non croissantes": {"marche": "XPAR", "barres": [["2026-12-02", 10, 11, 9, 10], ["2026-12-01", 10, 11, 9, 10]]},
            "prix non numérique": {"marche": "XPAR", "barres": [["2026-12-01", "x", 11, 9, 10]]},
            "prix infini": {"marche": "XPAR", "barres": [["2026-12-01", 10, float("inf"), 9, 10]]},
        }
        for nom, brut in cas.items():
            with self.subTest(nom=nom):
                S = po.normaliser_serie(brut)
                self.assertTrue(any(a["code"] == "SERIE_ILLISIBLE" and a["bloquant"] for a in S["anomalies"]))

    def _avec_barre_modifiee(self, i, modif):
        brut = copy.deepcopy(SER_A)
        brut["barres"][i] = modif(brut["barres"][i])
        return po.normaliser_serie(brut, "A")

    def test_anomalie_recente_bloque_ancienne_signalee(self):
        incoherente = lambda b: [b[0], b[1], b[3] - 1, b[3], b[4], b[5]]      # haut sous le bas
        recente = self._avec_barre_modifiee(-5, incoherente)
        self.assertTrue(any(a["code"] == "BARRE_INCOHERENTE" and a["bloquant"] for a in recente["anomalies"]))
        ancienne = self._avec_barre_modifiee(10, incoherente)
        self.assertTrue(any(a["code"] == "BARRE_INCOHERENTE" and not a["bloquant"] for a in ancienne["anomalies"]))

    def test_saut_suspect_et_saut_valide(self):
        def double(b):
            return [b[0], b[1] * 2, b[2] * 2, b[3] * 2, b[4] * 2, b[5]]
        brut = copy.deepcopy(SER_A)
        brut["barres"][-3:] = [double(b) for b in brut["barres"][-3:]]
        S = po.normaliser_serie(brut, "A")
        self.assertTrue(any(a["code"] == "SAUT_SUSPECT" and a["bloquant"] for a in S["anomalies"]))
        date_saut = brut["barres"][-3][0]
        S = po.normaliser_serie(brut, "A", sauts_valides=[date_saut])
        self.assertFalse(any(a["code"] == "SAUT_SUSPECT" for a in S["anomalies"]))

    def test_barre_de_week_end_et_de_jour_ferie(self):
        S = po.normaliser_serie({"marche": "XPAR", "barres": [["2026-12-05", 10, 11, 9, 10]]})      # samedi
        self.assertTrue(any(a["code"] == "BARRE_WEEKEND" and a["bloquant"] for a in S["anomalies"]))
        S = po.normaliser_serie({"marche": "XPAR", "barres": [["2026-12-25", 10, 11, 9, 10]]})      # Noël : Euronext fermé
        self.assertTrue(any(a["code"] == "BARRE_HORS_SEANCE" for a in S["anomalies"]))
        S = po.normaliser_serie({"marche": "XPAR", "barres": [["2026-12-24", 10, 11, 9, 10]]})      # veille de Noël : séance écourtée
        self.assertEqual(S["anomalies"], [])


# ───────────────────────────── Verdict ─────────────────────────────

class TestVerdict(unittest.TestCase):
    def verdict(self, cle="A", brut=None, indice=None, ctx=None, params=None, faits=None, typ="action"):
        p = params or PARAMS
        ctx = copy.deepcopy(ctx or CTX)
        if faits is not None:
            ctx["faits"] = {cle: faits}
        S = po.normaliser_serie(brut if brut is not None else {"A": SER_A, "E": SER_E, "D": SER_D}.get(cle), cle, 0.35, (), 252)
        I = po.normaliser_serie(indice or IDX, "IDX", 0.35, (), 252)
        return po.verdict_setup(cle, {**UNIVERS["A"], "type": typ}, S, I, ctx, p)

    def test_long_ok_reference(self):
        v = VERDICT_A
        self.assertEqual(v["verdict"], "LONG_OK")
        self.assertEqual(v["motifs"], [])
        for etape in ("donnees", "regime", "tendance", "force_relative", "etirement", "stop", "resultats", "declencheur"):
            self.assertTrue(v["etapes"][etape]["ok"], etape)
        self.assertTrue(v["etapes"]["declencheur"]["cassure"])
        m = v["mesures"]
        self.assertLess(m["etirement_atr"], PARAMS["signal"]["etirement_max_atr"])
        self.assertGreater(m["rs_court"], 0)
        self.assertGreater(m["rs_long"], 0)
        self.assertGreater(m["close"], m["mm50"])
        self.assertGreater(m["mm50"], m["mm200"])
        # le stop suggéré est le plus éloigné de la structure et de la volatilité
        attendu = min(m["bas_swing"] - PARAMS["stop"]["tampon_atr"] * m["atr"], m["close"] - PARAMS["stop"]["atr_stop"] * m["atr"])
        self.assertAlmostEqual(v["stop_suggere"], attendu, places=5)
        self.assertAlmostEqual(v["entree_ref"], m["close"], places=5)

    def test_en_veille_sans_declencheur(self):
        v = po.verdict_setup("D", UNIVERS["D"], SERIES["D"], SERIES["IDX"], CTX, PARAMS)
        self.assertEqual(v["verdict"], "EN_VEILLE")
        self.assertEqual(v["motifs"], ["PAS_DE_DECLENCHEUR"])
        self.assertTrue(v["etapes"]["tendance"]["ok"])
        self.assertFalse(v["etapes"]["declencheur"]["ok"])

    def test_tendance_baissiere_no_trade(self):
        v = VERDICT_B
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertIn("TENDANCE_NON_HAUSSIERE", v["motifs"])
        self.assertIn("FORCE_RELATIVE_FAIBLE", v["motifs"])

    def test_serie_perimee_no_trade(self):
        v = po.verdict_setup("C", UNIVERS["C"], SERIES["C"], SERIES["IDX"], CTX, PARAMS)
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertEqual(v["motifs"], ["SERIE_PERIMEE"])
        self.assertFalse(v["etapes"]["donnees"]["ok"])
        self.assertNotIn("regime", v["etapes"])

    def test_donnees_insuffisantes_ou_mal_formees(self):
        courte = serie(FIN, 120, 50, 0.0015, 0.008, 5)
        self.assertIn("HISTORIQUE_COURT", self.verdict(brut=courte)["motifs"])
        non_ajustee = {**SER_A, "ajuste_splits": False}
        self.assertIn("SERIE_NON_AJUSTEE", self.verdict(brut=non_ajustee)["motifs"])
        mauvais_marche = {**SER_A, "marche": "XNYS"}
        self.assertIn("MARCHE_DIFFERENT", self.verdict(brut=mauvais_marche)["motifs"])
        self.assertIn("INDICE_PERIME", self.verdict(indice=serie(FIN_NY, 300, 100, 0.0003, 0.005, 105))["motifs"])
        self.assertIn("INDICE_HISTORIQUE_COURT", self.verdict(indice=serie(FIN, 150, 100, 0.0003, 0.005, 105))["motifs"])
        S = po.normaliser_serie(SER_A, "A")
        v = po.verdict_setup("A", UNIVERS["A"], S, None, CTX, PARAMS)
        self.assertIn("INDICE_MANQUANT", v["motifs"])

    def test_regime_indice_sous_mm200(self):
        v = self.verdict(indice=serie(FIN, 300, 100, -0.0008, 0.004, 77))
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertIn("REGIME_INDICE_SOUS_MM200", v["motifs"])
        self.assertFalse(v["etapes"]["regime"]["ok"])

    def test_filtre_vix(self):
        actif = po.charger_params({**PRIVES, "signal": {"vix_max": 25}})
        ctx = copy.deepcopy(CTX)
        for vix, attendu in ((18.0, "LONG_OK"), (30.0, "NO_TRADE"), (None, "NO_TRADE")):
            with self.subTest(vix=vix):
                ctx["vix"] = vix
                v = self.verdict(ctx=ctx, params=actif)
                self.assertEqual(v["verdict"], attendu)
        ctx["vix"] = 25.0
        self.assertEqual(self.verdict(ctx=ctx, params=actif)["verdict"], "LONG_OK")          # au seuil : accepté
        ctx["vix"] = 30.0
        self.assertIn("VIX_ELEVE", self.verdict(ctx=ctx, params=actif)["motifs"])
        ctx["vix"] = None
        self.assertIn("VIX_INCONNU", self.verdict(ctx=ctx, params=actif)["motifs"])
        self.assertEqual(self.verdict(ctx=ctx)["verdict"], "LONG_OK")          # filtre désactivé par défaut

    def test_resultats(self):
        self.assertIn("RESULTATS_INCONNUS", self.verdict(faits={"autre": 1})["motifs"])
        self.assertIn("RESULTATS_INCONNUS", self.verdict(faits={"prochains_resultats": "2026-11-01"})["motifs"])     # passée
        self.assertIn("RESULTATS_INCONNUS", self.verdict(faits={"prochains_resultats": "pas une date"})["motifs"])
        self.assertEqual(self.verdict(faits={"prochains_resultats": "2027-03-01"})["verdict"], "LONG_OK")            # hors horizon
        proche = {"prochains_resultats": "2026-12-15"}
        self.assertIn("RESULTATS_DANS_L_HORIZON_SANS_HISTORIQUE", self.verdict(faits=proche)["motifs"])
        v = self.verdict(faits={**proche, "mouvements_resultats_pct": [0.03, -0.05]})
        self.assertIn("GAP_RESULTATS_TROP_RISQUE", v["motifs"])
        self.assertGreater(v["etapes"]["resultats"]["gap_r"], PARAMS["signal"]["gap_max_r"])
        v = self.verdict(faits={**proche, "mouvements_resultats_pct": [0.01, -0.02]})
        self.assertEqual(v["verdict"], "LONG_OK")
        self.assertLessEqual(v["etapes"]["resultats"]["gap_r"], PARAMS["signal"]["gap_max_r"])
        v = self.verdict(faits={**proche, "mouvements_resultats_pct": [5, 8]})                                       # pourcents, pas fractions
        self.assertIn("RESULTATS_UNITE_SUSPECTE", v["motifs"])

    def test_etf_sans_resultats(self):
        v = self.verdict(cle="E", faits={}, typ="etf")
        self.assertEqual(v["verdict"], "LONG_OK")
        self.assertTrue(v["etapes"]["resultats"]["non_applicable"])

    def test_titre_etire_refuse(self):
        etire = serie(FIN, 300, 50, 0.0015, 0.008, 1, saut_final=0.012)       # graine calibrée : extension trop forte
        v = self.verdict(brut=etire)
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertIn("TITRE_ETIRE", v["motifs"])
        self.assertGreater(v["mesures"]["etirement_atr"], PARAMS["signal"]["etirement_max_atr"])

    def test_desaccord_hebdo_quotidien(self):
        """Rebond après une longue baisse : le quotidien est haussier (cours > MM50 > MM200) mais la moyenne
        hebdomadaire de 40 semaines baisse encore. L'hebdomadaire est le timeframe patron : pas d'entrée."""
        rebond = serie_par_troncons(FIN, [(100, 0.0), (100, -0.40), (100, 0.33)], 100, 0.006, 1)
        v = self.verdict(brut=rebond)
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertEqual(v["etapes"]["tendance"], {"ok": False, "hebdo": False, "quotidien": True})
        self.assertIn("HEBDO_QUOTIDIEN_DESACCORD", v["motifs"])
        m = v["mesures"]
        self.assertLess(m["mm_hebdo"], m["mm_hebdo_il_y_a_4s"])          # la moyenne hebdomadaire baisse
        self.assertGreater(m["close"], m["mm50"])
        self.assertGreater(m["mm50"], m["mm200"])                         # alors que le quotidien est haussier

    def test_serie_plate_volatilite_nulle(self):
        ds = seances(FIN, 300)
        plate = {"marche": "XPAR", "ajuste_splits": True, "barres": [[d.isoformat(), 50, 50, 50, 50, 1] for d in ds]}
        v = self.verdict(brut=plate)
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertEqual(v["motifs"], ["VOLATILITE_NULLE"])

    def test_verdict_pur_et_deterministe(self):
        ctx = copy.deepcopy(CTX)
        S = copy.deepcopy(SERIES["A"])
        I = copy.deepcopy(SERIES["IDX"])
        v1 = po.verdict_setup("A", UNIVERS["A"], S, I, ctx, PARAMS)
        v2 = po.verdict_setup("A", UNIVERS["A"], S, I, ctx, PARAMS)
        self.assertEqual(v1, v2)
        self.assertEqual(S, SERIES["A"])
        self.assertEqual(ctx, CTX)


# ───────────────────────────── Taille, plan de sortie, cliquet ─────────────────────────────

class TestTaille(unittest.TestCase):
    def test_limite_par_le_risque(self):
        t = po.taille_position(10000, 10000, 0.01, 50, 45, 0.20)
        self.assertEqual((t["unites"], t["limite"]), (20, "risque"))
        self.assertEqual(t["risque_eur"], 100.0)
        self.assertEqual(t["notionnel"], 1000.0)
        self.assertAlmostEqual(t["pct_equity"], 0.10)

    def test_limite_par_le_poids_maximal(self):
        t = po.taille_position(10000, 10000, 0.01, 50, 48, 0.20)
        self.assertEqual((t["unites"], t["limite"]), (40, "notionnel"))
        self.assertLess(t["risque_eur"], t["risque_cible_eur"])

    def test_limite_par_le_cash_et_les_frais(self):
        t = po.taille_position(10000, 500, 0.01, 50, 45, 0.50)
        self.assertEqual((t["unites"], t["limite"]), (10, "cash"))
        t = po.taille_position(10000, 500, 0.01, 50, 45, 0.50, cout_pct=0.0015)
        self.assertEqual(t["unites"], 9)                       # 500 / (50 × 1,0015) = 9,98 : les frais comptent
        self.assertEqual(t["cout_entree_eur"], round(9 * 50 * 0.0015, 2))

    def test_taille_nulle_et_entrees_invalides(self):
        self.assertEqual(po.taille_position(100, 100, 0.01, 80, 70, 0.20)["unites"], 0)
        for args in ((10000, 10000, 0.01, 50, 55, 0.2), (10000, 10000, 0.01, 50, 50, 0.2), (0, 0, 0.01, 50, 45, 0.2),
                     (10000, 10000, 0, 50, 45, 0.2), (10000, 10000, 0.01, 50, 0, 0.2), (10000, 10000, 0.01, 50, -1, 0.2)):
            with self.subTest(args=args):
                t = po.taille_position(*args)
                self.assertEqual((t["unites"], t["erreur"]), (0, "ENTREES_INVALIDES"))

    def test_tolerance_flottante_et_risque_jamais_depasse(self):
        t = po.taille_position(10000, 10000, 0.0008, 10, 9, 0.5)             # 8,000000000001 → 8
        self.assertEqual(t["unites"], 8)
        rng = random.Random(7)
        for _ in range(500):
            eq = rng.uniform(1000, 50000)
            entree = rng.uniform(5, 500)
            stop = entree * rng.uniform(0.7, 0.99)
            r = rng.uniform(0.001, 0.02)
            t = po.taille_position(eq, eq, r, entree, stop, 0.35, 0.0015)
            self.assertLessEqual(t["unites"] * (entree - stop), eq * r + 1e-6)
            self.assertLessEqual(t["unites"] * entree * 1.0015, eq + 1e-6)

    def test_plan_de_sortie(self):
        ps = po.DEFAUTS_POCHE["sortie"]
        pl = po.plan_sortie(100, 95, 10, ps)
        self.assertEqual((pl["tp1_prix"], pl["tp1_unites"], pl["reste_unites"], pl["R_unitaire"]), (110.0, 5, 5, 5.0))
        self.assertEqual(po.plan_sortie(100, 95, 3, ps)["tp1_unites"], 1)
        self.assertEqual(po.plan_sortie(100, 95, 2, ps)["tp1_unites"], 1)
        pl1 = po.plan_sortie(100, 95, 1, ps)
        self.assertEqual((pl1["tp1_unites"], pl1["reste_unites"]), (0, 1))
        self.assertEqual(po.plan_sortie(100, 95, 2, {**ps, "part_tp1": 0.9})["tp1_unites"], 1)    # jamais toute la position

    def test_cliquet(self):
        ps = po.DEFAUTS_POCHE["sortie"]
        self.assertEqual(po.maj_stop_cliquet(95, 100, False, 130, 2.0, ps), 95)      # avant TP1 : inchangé
        self.assertEqual(po.maj_stop_cliquet(95, 100, True, 103, 2.0, ps), 100)      # au moins le prix d'entrée
        self.assertEqual(po.maj_stop_cliquet(95, 100, True, 112, 2.0, ps), 106)      # clôture − 3 ATR
        self.assertEqual(po.maj_stop_cliquet(110, 100, True, 112, 2.0, ps), 110)     # ne descend jamais
        self.assertEqual(po.maj_stop_cliquet(95, 100, True, 112, None, ps), 100)     # sans ATR : entrée seulement
        self.assertLess(po.maj_stop_cliquet(95, 100, True, 99.5, 0.0, ps), 99.5)     # jamais au-dessus du cours
        self.assertEqual(po.maj_stop_cliquet(110, 100, True, 105, 2.0, ps), 110)     # même si le cours passe sous le stop

    def test_cliquet_monotone_sur_tirages_aleatoires(self):
        ps = po.DEFAUTS_POCHE["sortie"]
        rng = random.Random(3)
        for _ in range(2000):
            entree = rng.uniform(5, 500)
            stop = entree * rng.uniform(0.7, 1.3)
            close = entree * rng.uniform(0.6, 1.6)
            atr = rng.choice([None, 0.0, entree * rng.uniform(0.001, 0.08)])
            nouveau = po.maj_stop_cliquet(stop, entree, rng.random() < 0.5, close, atr, ps)
            self.assertGreaterEqual(nouveau, stop)


# ───────────────────────────── Évolution d'une position (modèle de remplissage papier) ─────────────────────────────

class TestBarres(unittest.TestCase):
    PS = po.DEFAUTS_POCHE["sortie"]

    def nouvelle(self, **kw):
        kw.setdefault("sessions", 0)
        return position("Z", entree=100.0, stop=95.0, unites=10, **kw)

    def avance(self, pos, b, atr=2.0):
        return po.evaluer_barre(pos, b, atr, self.PS)

    def test_rien_ne_se_passe(self):
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 100, 103, 98, 101))
        self.assertEqual((ev, sorties), ([], []))
        self.assertEqual((pos["unites"], pos["stop"], pos["sessions"], pos["dernier_cours"]), (10, 95.0, 1, 101))

    def test_pure_ne_modifie_pas_son_entree(self):
        pos = self.nouvelle()
        copie = copy.deepcopy(pos)
        self.avance(pos, barre("2026-12-07", 100, 111, 94, 100))
        self.assertEqual(pos, copie)

    def test_stop_touche_en_seance(self):
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 100, 101, 94, 96))
        self.assertEqual(sorties, [{"unites": 10, "prix": 95.0, "raison": "STOP"}])
        self.assertEqual(pos["unites"], 0)
        self.assertEqual(ev[0]["type"], "STOP_TOUCHE")

    def test_gap_sous_le_stop_execute_a_l_ouverture(self):
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 92, 93, 90, 91))
        self.assertEqual(sorties, [{"unites": 10, "prix": 92.0, "raison": "STOP_GAP"}])

    def test_stop_et_objectif_meme_seance_stop_d_abord(self):
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 100, 112, 94, 100))
        self.assertEqual([s["raison"] for s in sorties], ["STOP"])
        self.assertFalse(pos["tp1_pris"])

    def test_tp1_en_seance_puis_cliquet(self):
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 101, 111, 100.5, 109))
        self.assertEqual(sorties, [{"unites": 5, "prix": 110.0, "raison": "TP1"}])
        self.assertTrue(pos["tp1_pris"])
        self.assertEqual((pos["unites"], pos["stop"]), (5, 103.0))                  # 109 − 3 × 2
        self.assertEqual([e["type"] for e in ev], ["TP1_ATTEINT", "STOP_RELEVE"])

    def test_tp1_gap_haussier_a_l_ouverture(self):
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 112, 113, 111, 112))
        self.assertEqual(sorties, [{"unites": 5, "prix": 112.0, "raison": "TP1"}])
        self.assertEqual(pos["stop"], 106.0)

    def test_deux_sorties_dans_une_barre(self):
        """Gap haussier sur l'objectif, puis retournement sous l'ancien stop dans la même séance."""
        pos, ev, sorties = self.avance(self.nouvelle(), barre("2026-12-07", 112, 113, 94, 100))
        self.assertEqual([(s["unites"], s["prix"], s["raison"]) for s in sorties], [(5, 112.0, "TP1"), (5, 95.0, "STOP")])
        self.assertEqual(pos["unites"], 0)

    def test_stop_ne_descend_jamais(self):
        pos = self.nouvelle()
        pos, *_ = self.avance(pos, barre("2026-12-07", 101, 111, 100.5, 109))
        haut = pos["stop"]
        for i, c in enumerate((108, 106, 104), start=8):
            pos, *_ = self.avance(pos, barre(f"2026-12-{i:02d}", c, c + 1, c - 0.5, c))
            self.assertGreaterEqual(pos["stop"], haut)
            haut = pos["stop"]

    def test_sortie_temps_planifiee_puis_executee_a_l_ouverture(self):
        pos = self.nouvelle()
        d = dt.date(2026, 12, 7)
        for _ in range(29):
            pos, ev, sorties = self.avance(pos, barre(d, 100, 101, 99, 100.5))
            d += dt.timedelta(days=1)
            self.assertEqual((ev, sorties), ([], []))
        pos, ev, sorties = self.avance(pos, barre(d, 100, 101, 99, 100.5))          # 30e séance sans progrès
        self.assertEqual(pos["sessions"], 30)
        self.assertEqual(pos["ordre_sortie"]["raison"], "SORTIE_TEMPS")
        self.assertEqual(ev[-1]["type"], "SORTIE_PLANIFIEE")
        self.assertEqual(sorties, [])
        pos, ev, sorties = self.avance(pos, barre(d + dt.timedelta(days=1), 100.2, 102, 99, 101))
        self.assertEqual(sorties, [{"unites": 10, "prix": 100.2, "raison": "SORTIE_TEMPS"}])
        self.assertEqual(pos["unites"], 0)

    def test_pas_de_sortie_temps_si_progres_suffisant(self):
        pos = self.nouvelle(sessions=29)
        pos, ev, _ = self.avance(pos, barre("2026-12-07", 105, 106, 104, 106))        # +1,2 R au 30e jour
        self.assertIsNone(pos["ordre_sortie"])

    def test_sortie_decidee_hors_prix(self):
        pos = po.planifier_sortie(self.nouvelle(), "THESE_INVALIDEE", "2026-12-04")
        pos, ev, sorties = self.avance(pos, barre("2026-12-07", 99, 100, 90, 92))
        self.assertEqual(sorties, [{"unites": 10, "prix": 99.0, "raison": "THESE_INVALIDEE"}])


# ───────────────────────────── Comptabilité en R, net de coûts ─────────────────────────────

class TestComptabilite(unittest.TestCase):
    def ouvrir(self, etat=None, jambe="systematique", entree=100.0, stop=95.0, unites=10, fill=100.0, cle="A"):
        etat = etat if etat is not None else etat_neuf()
        etat["propositions"]["x"] = {**proposition_en_attente(cle, jambe, "industrie", "2026-12-07", "2026-12-08"),
                                     "id": "x", "entree_ref": entree, "stop": stop, "unites": unites, "limite_achat": entree * 1.01}
        pos, motif = po.ouvrir_position(etat, "x", fill, "2026-12-07", PARAMS)
        self.assertIsNone(motif)
        return etat, pos

    def test_stop_vaut_moins_un_r_et_un_peu_plus_avec_les_couts(self):
        etat, _ = self.ouvrir()
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 1000 - 1.5)
        ev = po.appliquer_barre(etat, "x", barre("2026-12-07", 100, 101, 94, 96), 2.0, PARAMS)
        self.assertEqual(etat["positions"], {})
        rec = etat["journal"][0]
        self.assertEqual(rec["raison"], "STOP")
        self.assertAlmostEqual(rec["R_net"], -1.0585, places=4)
        self.assertAlmostEqual(rec["pnl_eur"], -52.925, delta=0.006)
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 - 52.925, places=6)
        self.assertEqual(ev[-1]["type"], "POSITION_CLOTUREE")
        self.assertEqual((etat["compteurs"]["n"], etat["compteurs"]["perdants"], etat["compteurs"]["gagnants"]), (1, 1, 0))

    def test_gap_coute_plus_qu_un_r(self):
        etat, _ = self.ouvrir()
        po.appliquer_barre(etat, "x", barre("2026-12-08", 92, 93, 90, 91), 2.0, PARAMS)
        self.assertAlmostEqual(etat["journal"][0]["R_net"], (920 - 1000 - 1.5 - 1.38) / 50, places=4)
        self.assertLess(etat["journal"][0]["R_net"], -1.5)

    def test_tp1_puis_stop_suiveur(self):
        etat, _ = self.ouvrir()
        po.appliquer_barre(etat, "x", barre("2026-12-07", 101, 111, 100.5, 109), 2.0, PARAMS)
        self.assertEqual(etat["positions"]["x"]["unites"], 5)
        po.appliquer_barre(etat, "x", barre("2026-12-08", 108, 112, 107, 111), 2.0, PARAMS)
        self.assertEqual(etat["positions"]["x"]["stop"], 105.0)
        po.appliquer_barre(etat, "x", barre("2026-12-09", 110, 111, 104, 105), 2.0, PARAMS)
        rec = etat["journal"][0]
        self.assertTrue(rec["tp1_pris"])
        self.assertAlmostEqual(rec["R_net"], (550 + 525 - 1000 - 1.5 - 1075 * 0.0015) / 50, places=3)
        self.assertGreater(rec["R_net"], 1.4)

    def test_deux_sorties_comptabilisees_dans_la_meme_barre(self):
        """Régression : la clôture ne doit pas être comptée avant que toutes les sorties de la barre le soient."""
        etat, _ = self.ouvrir()
        po.appliquer_barre(etat, "x", barre("2026-12-07", 112, 113, 94, 100), 2.0, PARAMS)
        self.assertEqual(etat["positions"], {})
        self.assertEqual(len(etat["journal"]), 1)
        self.assertAlmostEqual(etat["journal"][0]["R_net"], (5 * 112 + 5 * 95 - 1000 - 1.5 - 1035 * 0.0015) / 50, places=3)
        self.assertEqual(etat["compteurs"]["n"], 1)

    def test_conservation_du_cash(self):
        etat, _ = self.ouvrir()
        po.appliquer_barre(etat, "x", barre("2026-12-07", 101, 111, 100.5, 109), 2.0, PARAMS)
        eq = po.equity(etat)
        self.assertAlmostEqual(eq, etat["capital"]["cash"] + 5 * 109)
        po.appliquer_barre(etat, "x", barre("2026-12-08", 108, 109, 100, 101), 2.0, PARAMS)
        r = etat["journal"][0]
        self.assertAlmostEqual(etat["capital"]["cash"], 10000 + r["pnl_eur"], places=1)

    def test_compteurs_par_jambe_et_kpi(self):
        etat = etat_neuf()
        scenarios = [("systematique", barre("2026-12-07", 101, 111, 100.5, 109)),    # TP1 (la barre suivante soldera)
                     ("discretionnaire", barre("2026-12-07", 100, 101, 94, 96))]
        for i, (jambe, b) in enumerate(scenarios):
            etat["propositions"][f"p{i}"] = {**proposition_en_attente("A", jambe), "id": f"p{i}", "entree_ref": 100.0, "stop": 95.0,
                                             "unites": 10, "limite_achat": 101.0}
            po.ouvrir_position(etat, f"p{i}", 100.0, "2026-12-07", PARAMS)
            po.appliquer_barre(etat, f"p{i}", b, 2.0, PARAMS)
            if f"p{i}" in etat["positions"]:
                po.appliquer_barre(etat, f"p{i}", barre("2026-12-08", 108, 109, 100, 101), 2.0, PARAMS)
        c = etat["compteurs"]
        self.assertEqual(c["n"], 2)
        self.assertEqual(c["par_jambe"]["systematique"]["n"], 1)
        self.assertEqual(c["par_jambe"]["discretionnaire"]["n"], 1)
        self.assertEqual(c["par_jambe"]["discretionnaire"]["perdants"], 1)
        self.assertAlmostEqual(c["somme_r"], c["par_jambe"]["systematique"]["somme_r"] + c["par_jambe"]["discretionnaire"]["somme_r"], places=5)
        k = po.kpi(c)
        self.assertEqual(k["n"], 2)
        self.assertAlmostEqual(k["total_r"], sum(r["R_net"] for r in etat["journal"]), places=3)

    def test_kpi_en_r(self):
        c = {"n": 5, "gagnants": 3, "perdants": 2, "somme_r": 3.5, "gains_r": 5.5, "pertes_r": 2.0}
        k = po.kpi(c)
        self.assertEqual(k["taux_reussite"], 0.6)
        self.assertAlmostEqual(k["gain_moyen_r"], 1.8333, places=4)
        self.assertEqual(k["perte_moyenne_r"], 1.0)
        self.assertAlmostEqual(k["payoff"], 1.8333, places=4)
        self.assertEqual(k["profit_factor"], 2.75)
        self.assertEqual(k["esperance_r"], 0.7)
        vide = po.kpi(po._compteurs_vides())
        self.assertEqual((vide["n"], vide["esperance_r"], vide["payoff"], vide["profit_factor"]), (0, None, None, None))

    def test_journal_borne(self):
        etat = etat_neuf()
        for i in range(po.JOURNAL_MAX + 5):
            etat["propositions"]["x"] = {**proposition_en_attente("A"), "id": "x", "entree_ref": 100.0, "stop": 95.0,
                                         "unites": 1, "limite_achat": 101.0}
            po.ouvrir_position(etat, "x", 100.0, "2026-12-07", PARAMS)
            po.appliquer_barre(etat, "x", barre("2026-12-07", 100, 101, 94, 96), 2.0, PARAMS)
        self.assertEqual(len(etat["journal"]), po.JOURNAL_MAX)
        self.assertEqual(etat["compteurs"]["n"], po.JOURNAL_MAX + 5)             # les agrégats ne se perdent pas

    def test_risque_ouvert_et_valeur(self):
        etat = avec_positions(etat_neuf(), position("A", jambe="systematique", entree=100, stop=95, unites=10),
                              position("B", jambe="discretionnaire", entree=50, stop=52, unites=10, dernier=60))
        self.assertEqual(po.risque_ouvert(etat), 50.0)                            # le profit verrouillé ne compte pas
        self.assertEqual(po.risque_ouvert(etat, "discretionnaire"), 0.0)
        self.assertAlmostEqual(po.equity(etat), 10000 + 10 * 10)


# ───────────────────────────── Freins : disjoncteurs, suspension, arrêt ─────────────────────────────

class TestGardeFous(unittest.TestCase):
    def avec_equity(self, valeur, hwm=10000.0):
        etat = etat_neuf()
        etat["capital"]["cash"] = valeur
        etat["capital"]["hwm"] = hwm
        return etat

    def test_niveaux_et_hysteresis(self):
        n = lambda prec, dd: po.niveau_disjoncteur(prec, dd, PARAMS)
        self.assertEqual(n("NORMAL", 0.079), "NORMAL")
        self.assertEqual(n("NORMAL", 0.08), "RISQUE_DIVISE")
        self.assertEqual(n("NORMAL", 0.149), "RISQUE_DIVISE")
        self.assertEqual(n("NORMAL", 0.15), "GEL")
        self.assertEqual(n("RISQUE_DIVISE", 0.05), "RISQUE_DIVISE")          # tant que dd ≥ 4 %
        self.assertEqual(n("RISQUE_DIVISE", 0.039), "NORMAL")
        self.assertEqual(n("GEL", 0.0), "GEL")                                # collant
        self.assertEqual(n("RISQUE_DIVISE", 0.16), "GEL")

    def test_maj_garde_fous_enchaine_les_niveaux(self):
        etat = self.avec_equity(9100)
        r = po.maj_garde_fous(etat, PARAMS, "2026-12-04")
        self.assertEqual((r["niveau"], etat["disjoncteur"]["depuis"]), ("RISQUE_DIVISE", "2026-12-04"))
        self.assertAlmostEqual(r["drawdown"], 0.09)
        etat["capital"]["cash"] = 9700                                        # remonte à −3 % : sortie du risque divisé
        self.assertEqual(po.maj_garde_fous(etat, PARAMS, "2026-12-07")["niveau"], "NORMAL")
        etat["capital"]["cash"] = 8400
        self.assertEqual(po.maj_garde_fous(etat, PARAMS, "2026-12-08")["niveau"], "GEL")
        etat["capital"]["cash"] = 10000                                       # le cours revient : le gel reste
        self.assertEqual(po.maj_garde_fous(etat, PARAMS, "2026-12-09")["niveau"], "GEL")

    def test_plus_haut_suit_la_valeur(self):
        etat = self.avec_equity(10500)
        po.maj_garde_fous(etat, PARAMS, "2026-12-04")
        self.assertEqual((etat["capital"]["hwm"], etat["capital"]["hwm_date"]), (10500.0, "2026-12-04"))
        etat["capital"]["cash"] = 10200
        po.maj_garde_fous(etat, PARAMS, "2026-12-07")
        self.assertEqual(etat["capital"]["hwm"], 10500.0)

    def test_lever_le_gel_exige_un_motif_et_repart_d_une_base_neuve(self):
        etat = self.avec_equity(8400)
        po.maj_garde_fous(etat, PARAMS, "2026-12-04")
        self.assertEqual(etat["disjoncteur"]["niveau"], "GEL")
        with self.assertRaises(ValueError):
            po.lever_gel(etat, "2026-12-08", "  ")
        self.assertEqual(etat["disjoncteur"]["niveau"], "GEL")
        po.lever_gel(etat, "2026-12-08", "revue faite : risque par trade réduit dans les paramètres")
        self.assertEqual(etat["disjoncteur"]["niveau"], "NORMAL")
        self.assertEqual(etat["capital"]["hwm"], 8400.0)
        self.assertEqual(etat["revues"][0]["type"], "LEVEE_GEL")
        self.assertEqual(po.maj_garde_fous(etat, PARAMS, "2026-12-09")["niveau"], "NORMAL")      # pas de redéclenchement
        with self.assertRaises(ValueError):
            po.lever_gel(etat, "2026-12-09", "x")                                                  # rien à lever

    def test_flux_de_capital_ne_cree_pas_de_drawdown(self):
        etat = etat_neuf()
        po.ajuster_capital(etat, 1000)
        self.assertEqual((etat["capital"]["cash"], etat["capital"]["hwm"], etat["capital"]["verse_total"]), (11000.0, 11000.0, 1000.0))
        self.assertEqual(po.drawdown_poche(etat), 0.0)
        po.ajuster_capital(etat, -500)
        self.assertEqual(po.drawdown_poche(etat), 0.0)
        with self.assertRaises(ValueError):
            po.ajuster_capital(etat, -20000)

    def test_suspension_de_la_jambe_discretionnaire(self):
        etat = etat_neuf()
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -4.9
        self.assertFalse(po.maj_garde_fous(etat, PARAMS, "2026-12-04")["jambe_discretionnaire_suspendue"])
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -5.0
        self.assertTrue(po.maj_garde_fous(etat, PARAMS, "2026-12-07")["jambe_discretionnaire_suspendue"])
        self.assertEqual(etat["suspensions"]["discretionnaire"]["depuis"], "2026-12-07")
        res = valider(proposition(jambe="discretionnaire", conviction=0.9, sources=["https://exemple.invalid/s"]), etat)
        self.assertIn("JAMBE_SUSPENDUE", codes(res))
        po.lever_suspension(etat, "2026-12-08", "revue : idées refaites sur de nouveaux critères")
        self.assertFalse(po.maj_garde_fous(etat, PARAMS, "2026-12-08")["jambe_discretionnaire_suspendue"])
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -9.9                         # −4,9 R depuis la reprise
        self.assertFalse(po.maj_garde_fous(etat, PARAMS, "2026-12-09")["jambe_discretionnaire_suspendue"])
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -10.0
        self.assertTrue(po.maj_garde_fous(etat, PARAMS, "2026-12-10")["jambe_discretionnaire_suspendue"])

    def test_la_jambe_systematique_n_est_pas_suspendue(self):
        etat = etat_neuf()
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -8.0
        po.maj_garde_fous(etat, PARAMS, "2026-12-04")
        self.assertNotIn("JAMBE_SUSPENDUE", codes(valider(proposition(), etat)))

    def test_arret_sur_esperance_negative(self):
        etat = etat_neuf()
        etat["compteurs"].update({"n": 39, "somme_r": -5.0})
        self.assertFalse(po.arret_poche(etat, PARAMS, "2026-12-04")["arret"])           # pas encore 40 trades
        etat["compteurs"].update({"n": 40, "somme_r": -0.4})
        r = po.arret_poche(etat, PARAMS, "2026-12-04")
        self.assertTrue(r["arret"])
        self.assertIn("espérance nette", r["motifs"][0])
        etat["compteurs"].update({"n": 40, "somme_r": 0.4})
        self.assertFalse(po.arret_poche(etat, PARAMS, "2026-12-04")["arret"])

    def test_arret_sur_violations_du_meme_mois(self):
        etat = etat_neuf()
        po.enregistrer_violation(etat, "2026-11-20", "ORDRE_SANS_STOP")
        po.enregistrer_violation(etat, "2026-12-02", "TAILLE_HORS_PLAN")
        self.assertFalse(po.arret_poche(etat, PARAMS, "2026-12-04")["arret"])           # deux mois différents
        po.enregistrer_violation(etat, "2026-12-03", "ENTREE_SANS_VALIDATION", "x" * 500)
        self.assertEqual(len(etat["violations"][-1]["detail"]), 240)
        r = po.arret_poche(etat, PARAMS, "2026-12-04")
        self.assertTrue(r["arret"])
        self.assertIn("2 violations", r["motifs"][0])

    def test_arret_bloque_les_entrees_puis_levee_repart_d_une_base_neuve(self):
        etat = etat_neuf()
        etat["compteurs"].update({"n": 40, "somme_r": -2.0})
        po.maj_garde_fous(etat, PARAMS, "2026-12-04")
        self.assertTrue(etat["arret"]["actif"])
        self.assertIn("ARRET_POCHE", codes(valider(proposition(), etat)))
        with self.assertRaises(ValueError):
            po.lever_arret(etat, "2026-12-08", "")
        po.lever_arret(etat, "2026-12-08", "revue : univers resserré, paramètres révisés")
        self.assertFalse(etat["arret"]["actif"])
        self.assertEqual(etat["arret"]["base"], {"n": 40, "somme_r": -2.0, "date": "2026-12-08"})
        po.maj_garde_fous(etat, PARAMS, "2026-12-09")
        self.assertFalse(etat["arret"]["actif"])                                         # pas de redéclenchement immédiat
        etat["compteurs"].update({"n": 80, "somme_r": -2.0 - 1.0})                       # 40 nouveaux trades à −1 R au total
        po.maj_garde_fous(etat, PARAMS, "2027-01-15")
        self.assertTrue(etat["arret"]["actif"])
        self.assertEqual(etat["revues"][0]["type"], "LEVEE_ARRET")

    def test_les_violations_anterieures_a_la_levee_ne_comptent_plus(self):
        etat = etat_neuf()
        po.enregistrer_violation(etat, "2026-12-01", "A")
        po.enregistrer_violation(etat, "2026-12-02", "B")
        po.maj_garde_fous(etat, PARAMS, "2026-12-03")
        self.assertTrue(etat["arret"]["actif"])
        po.lever_arret(etat, "2026-12-04", "revue faite")
        po.maj_garde_fous(etat, PARAMS, "2026-12-07")
        self.assertFalse(etat["arret"]["actif"])
        po.enregistrer_violation(etat, "2026-12-08", "C")
        po.maj_garde_fous(etat, PARAMS, "2026-12-08")
        self.assertFalse(etat["arret"]["actif"])                                         # une seule depuis la levée


# ───────────────────────────── État scellé ─────────────────────────────

class TestEtat(unittest.TestCase):
    def test_etat_vide_scelle_et_valide(self):
        etat = etat_neuf()
        self.assertTrue(po.verifier_etat(etat)["ok"])
        self.assertEqual(etat["capital"]["cash"], 10000.0)
        self.assertEqual(etat["disjoncteur"]["niveau"], "NORMAL")

    def test_aller_retour_json_ascii(self):
        etat = avec_positions(etat_neuf(), position("A"))
        etat["revues"].append({"date": "2026-12-04", "type": "LEVEE_GEL", "motif": "décision réfléchie — « ok » <b>&"})
        po.sceller(etat)
        texte = C.texte_journal(etat)
        self.assertTrue(texte.isascii())
        relu = json.loads(texte)
        self.assertEqual(relu, etat)
        self.assertTrue(po.verifier_etat(relu)["ok"])

    def test_falsification_detectee(self):
        etat = etat_neuf()
        etat["capital"]["cash"] = 20000.0
        r = po.verifier_etat(etat)
        self.assertFalse(r["ok"])
        self.assertTrue(any("empreinte" in x for x in r["erreurs"]))

    def test_invariants_meme_rescelle(self):
        etat = avec_positions(etat_neuf(), position("A"))
        etat["capital"]["cash"] = -50.0
        self.assertTrue(any("levier" in x for x in po.verifier_etat(po.sceller(etat))["erreurs"]))

        etat = avec_positions(etat_neuf(), position("A"))
        etat["positions"]["PO-A"]["stop"] = 90.0                                          # stop abaissé sous le stop initial
        self.assertTrue(any("abaissé" in x for x in po.verifier_etat(po.sceller(etat))["erreurs"]))

        etat = avec_positions(etat_neuf(), position("A"))
        etat["positions"]["PO-A"]["unites"] = 2.5
        self.assertFalse(po.verifier_etat(po.sceller(etat))["ok"])

        etat = avec_positions(etat_neuf(), position("A"))
        del etat["positions"]["PO-A"]["stop"]
        self.assertTrue(any("champs manquants" in x for x in po.verifier_etat(po.sceller(etat))["erreurs"]))

        etat = etat_neuf()
        etat["disjoncteur"]["niveau"] = "AUTRE"
        self.assertFalse(po.verifier_etat(po.sceller(etat))["ok"])

        etat = etat_neuf()
        etat["journal"] = [{}] * (po.JOURNAL_MAX + 1)
        self.assertFalse(po.verifier_etat(po.sceller(etat))["ok"])

    def test_formes_invalides_sans_exception(self):
        for x in (None, [], "texte", 3, {}, {"schema": po.SCHEMA_ETAT}):
            with self.subTest(x=x):
                self.assertFalse(po.verifier_etat(x)["ok"])
        etat = etat_neuf()
        etat["positions"] = []
        self.assertFalse(po.verifier_etat(po.sceller(etat))["ok"])

    def test_propositions_en_attente_et_expiration(self):
        etat = etat_neuf()
        val = valider(proposition())
        self.assertTrue(val["valide"], val["rejets"])
        rec = po.enregistrer_proposition(etat, val, PARAMS)
        self.assertEqual((rec["date_decision"], rec["date_entree_prevue"], rec["expire_le"]), ("2026-12-04", "2026-12-07", "2026-12-08"))
        self.assertEqual(rec["unites"], val["taille"]["unites"])
        self.assertTrue(po.verifier_etat(po.sceller(etat))["ok"])
        self.assertEqual(len(po.propositions_en_attente(etat, "2026-12-04")), 1)
        self.assertEqual(len(po.propositions_en_attente(etat, "2026-12-07")), 1)          # une ouverture reste possible (le 8)
        self.assertEqual(po.propositions_en_attente(etat, "2026-12-08"), [])              # dernière ouverture passée
        self.assertEqual(po.purger_propositions(etat, "2026-12-07"), [])
        self.assertEqual(po.purger_propositions(etat, "2026-12-08"), [val["id"]])
        self.assertEqual(etat["propositions"], {})

    def test_enregistrer_refuse_une_proposition_invalide(self):
        with self.assertRaises(ValueError):
            po.enregistrer_proposition(etat_neuf(), valider(proposition(cle="Z")), PARAMS)

    def test_ouverture_et_annulations(self):
        def preparer():
            etat = etat_neuf()
            etat["propositions"]["x"] = {**proposition_en_attente("A", "systematique", "industrie", "2026-12-07", "2026-12-08"),
                                         "id": "x", "entree_ref": 100.0, "stop": 95.0, "unites": 10, "limite_achat": 101.25}
            return etat
        etat = preparer()
        self.assertEqual(po.ouvrir_position(etat, "inconnue", 100, "2026-12-07", PARAMS), (None, "PROPOSITION_INCONNUE"))
        self.assertEqual(po.ouvrir_position(etat, "x", 100, "2026-12-04", PARAMS), (None, "TROP_TOT"))
        self.assertIn("x", etat["propositions"])
        # écart au-dessus de la limite : reste en attente le premier jour, retirée au dernier
        self.assertEqual(po.ouvrir_position(etat, "x", 102, "2026-12-07", PARAMS), (None, "ANNULEE_ECART"))
        self.assertIn("x", etat["propositions"])
        self.assertEqual(po.ouvrir_position(etat, "x", 102, "2026-12-08", PARAMS), (None, "ANNULEE_ECART"))
        self.assertNotIn("x", etat["propositions"])
        etat = preparer()
        self.assertEqual(po.ouvrir_position(etat, "x", 94, "2026-12-08", PARAMS), (None, "ANNULEE_SOUS_STOP"))
        etat = preparer()
        self.assertEqual(po.ouvrir_position(etat, "x", 100, "2026-12-09", PARAMS), (None, "ANNULEE_EXPIREE"))
        self.assertNotIn("x", etat["propositions"])
        etat = preparer()
        etat["capital"]["cash"] = 500.0
        self.assertEqual(po.ouvrir_position(etat, "x", 100, "2026-12-08", PARAMS), (None, "ANNULEE_FINANCEMENT"))
        etat = preparer()
        self.assertEqual(po.ouvrir_position(etat, "x", 95.0, "2026-12-08", PARAMS), (None, "ANNULEE_SOUS_STOP"))   # au stop : refusé
        etat = preparer()
        pos, motif = po.ouvrir_position(etat, "x", 101.25, "2026-12-07", PARAMS)                                    # à la limite : accepté
        self.assertIsNone(motif)
        etat = preparer()
        pos, motif = po.ouvrir_position(etat, "x", 100.5, "2026-12-07", PARAMS)
        self.assertIsNone(motif)
        self.assertEqual((pos["entree"], pos["stop"], pos["R_unitaire"], pos["tp1_prix"]), (100.5, 95.0, 5.5, 111.5))
        self.assertNotIn("x", etat["propositions"])
        self.assertTrue(po.verifier_etat(po.sceller(etat))["ok"])


# ───────────────────────────── Validateur de propositions ─────────────────────────────

class TestValidation(unittest.TestCase):
    def test_proposition_valide_complete(self):
        res = valider(proposition())
        self.assertTrue(res["valide"], res["rejets"])
        self.assertEqual(res["rejets"], [])
        self.assertTrue(res["id"].startswith("PO-"))
        t, plan = res["taille"], res["plan_sortie"]
        self.assertGreaterEqual(t["unites"], 1)
        self.assertLessEqual(t["risque_eur"], PARAMS["risque"]["risque_trade_pct"] * 10000 + 1e-9)
        self.assertLessEqual(t["pct_equity"], PARAMS["risque"]["plafond_notionnel_pct"] + 1e-9)
        self.assertEqual(plan["stop_initial"], proposition()["stop"])
        self.assertAlmostEqual(plan["tp1_prix"], res["ordres_a_passer"][0]["reference"] + 2 * plan["R_unitaire"], places=4)
        ordres = {o["type"]: o for o in res["ordres_a_passer"]}
        self.assertEqual(set(ordres), {"ACHAT", "STOP", "OBJECTIF_TP1"})
        self.assertEqual(ordres["ACHAT"]["quand"], ENTREE_PREVUE.isoformat())
        self.assertEqual(res["date_entree_prevue"], ENTREE_PREVUE.isoformat())
        self.assertEqual(res["date_decision"], FIN.isoformat())
        # la limite d'achat borne le risque réel à 1,25 R au plus
        self.assertAlmostEqual(res["limite_achat"], ordres["ACHAT"]["reference"] + 0.25 * plan["R_unitaire"], places=3)
        self.assertEqual(res["avertissements"], [])

    def test_determinisme_et_purete(self):
        etat, ctx, series = etat_neuf(), copy.deepcopy(CTX), copy.deepcopy(SERIES)
        avant = (copy.deepcopy(etat), copy.deepcopy(ctx), copy.deepcopy(series))
        r1 = po.valider_proposition(proposition(), etat, ctx, PARAMS, series)
        r2 = po.valider_proposition(proposition(), etat, ctx, PARAMS, series)
        self.assertEqual(r1, r2)
        self.assertEqual(r1["empreinte"], r2["empreinte"])
        self.assertEqual((etat, ctx, series), avant)

    def test_taille_limitee_par_le_risque_avec_un_stop_large(self):
        res = valider(proposition(stop=bas(MES_A["close"] * 0.90)))
        self.assertTrue(res["valide"], res["rejets"])
        self.assertEqual(res["taille"]["limite"], "risque")
        self.assertLessEqual(res["taille"]["risque_eur"], 100.0)
        self.assertGreater(res["taille"]["risque_eur"], 85.0)

    def test_aucun_chiffre_de_taille_accepte(self):
        res = valider(proposition(unites=500))
        self.assertIn("FORMAT", codes(res))
        self.assertFalse(res["valide"])
        self.assertIsNone(res["taille"])

    def test_format(self):
        for prop in (None, [], "texte", 3):
            with self.subTest(prop=prop):
                self.assertEqual(codes(valider(prop)), ["FORMAT"])
        base = proposition()
        cas = {"jambe": "autre", "entree": "abc", "stop": -1, "conviction": 1.5, "horizon_seances": True, "sources": "texte",
               "date": "pas-une-date", "these": "x" * 601, "cle": "  "}
        for champ, valeur in cas.items():
            with self.subTest(champ=champ):
                res = valider({**base, champ: valeur})
                self.assertIn("FORMAT", codes(res))
                self.assertFalse(res["valide"])
        manquant = dict(base)
        del manquant["entree"]
        self.assertIn("FORMAT", codes(valider(manquant)))
        self.assertEqual(valider({**base, "bizarre": 1})["rejets"][0]["code"], "FORMAT")

    def test_textes_obligatoires(self):
        for champ, code in (("these", "THESE_MANQUANTE"), ("contre_these", "CONTRE_THESE_MANQUANTE"),
                            ("invalidation", "INVALIDATION_MANQUANTE")):
            for valeur in (None, "", "   "):
                with self.subTest(champ=champ, valeur=valeur):
                    prop = proposition()
                    if valeur is None:
                        del prop[champ]
                    else:
                        prop[champ] = valeur
                    self.assertIn(code, codes(valider(prop)))

    def test_univers_et_date(self):
        res = valider(proposition(cle="Z"))
        self.assertEqual(codes(res), ["UNIVERS"])
        self.assertIn("DATE_PERIMEE", codes(valider(proposition(date="2026-12-03"))))
        self.assertTrue(valider(proposition(date="2026-12-04"))["valide"])

    def test_setup_requis_pour_la_jambe_systematique(self):
        mes = MES_B
        prop = proposition(cle="B", entree=round(mes["close"], 2), stop=bas(mes["close"] - 3 * mes["atr"]))
        res = valider(prop)
        self.assertIn("SETUP_NON_VALIDE", codes(res))
        self.assertFalse(res["valide"])

    def test_donnees_perimees_refusees(self):
        res = valider(proposition(cle="C"))
        self.assertEqual(codes(res), ["SERIE_PERIMEE"])

    def test_cloture_recoupee_par_deux_sources(self):
        un = collecte(observations=observations_cloture("A", derniere_cloture(SER_A), deux=False))
        res = valider(proposition(), ctx=po.contexte_depuis_collecte(un, PARAMS))
        self.assertIn("CLOTURE_NON_RECOUPEE", codes(res))
        aucune = collecte(observations=[])
        self.assertIn("CLOTURE_NON_RECOUPEE", codes(valider(proposition(), ctx=po.contexte_depuis_collecte(aucune, PARAMS))))
        # deux sources qui divergent entre elles
        o = observations_cloture("A", derniere_cloture(SER_A))
        o[1]["valeur"] = o[1]["valeur"] * 1.02
        res = valider(proposition(), ctx=po.contexte_depuis_collecte(collecte(observations=o), PARAMS))
        self.assertIn("CLOTURE_NON_RECOUPEE", codes(res))
        # mauvaise date d'observation
        vieux = observations_cloture("A", derniere_cloture(SER_A), date=FIN_NY)
        res = valider(proposition(), ctx=po.contexte_depuis_collecte(collecte(observations=vieux), PARAMS))
        self.assertIn("CLOTURE_NON_RECOUPEE", codes(res))

    def test_cloture_recoupee_mais_differente_de_la_serie(self):
        o = observations_cloture("A", round(derniere_cloture(SER_A) * 1.01, 4))
        res = valider(proposition(), ctx=po.contexte_depuis_collecte(collecte(observations=o), PARAMS))
        self.assertEqual(codes(res), ["DIVERGENCE_SERIE"])

    def test_stop_garde_fous(self):
        close, atr = MES_A["close"], MES_A["atr"]
        cas = {
            "STOP_MAUVAIS_COTE": proposition(stop=round(close + 1, 2)),
            "STOP_TROP_PROCHE_ATR": proposition(stop=bas(close - 0.5 * atr)),
            "STOP_PLUS_PROCHE_QUE_STRUCTURE": proposition(stop=bas(MES_A["bas_swing"] + 0.5 * atr)),
            "STOP_TROP_LOIN": proposition(stop=bas(close * 0.70)),
            "ENTREE_ECART": proposition(entree=round(close + 1.5 * atr, 2)),
        }
        for code, prop in cas.items():
            with self.subTest(code=code):
                res = valider(prop)
                self.assertIn(code, codes(res), res["rejets"])
                self.assertFalse(res["valide"])

    def test_stop_arrondi_au_centime_accepte(self):
        structure = MES_A["bas_swing"] - PARAMS["stop"]["tampon_atr"] * MES_A["atr"]
        for delta in (0.0, 0.004):
            with self.subTest(delta=delta):
                res = valider(proposition(stop=round(structure + delta, 3)))
                self.assertNotIn("STOP_PLUS_PROCHE_QUE_STRUCTURE", codes(res))

    def test_resultats_dans_l_horizon(self):
        faits = {"A": {"prochains_resultats": "2026-12-15", "mouvements_resultats_pct": [0.03, -0.09]}}
        res = valider(proposition(), ctx=po.contexte_depuis_collecte(collecte(faits=faits), PARAMS))
        self.assertIn("GAP_RESULTATS_TROP_RISQUE", codes(res))
        sans = po.contexte_depuis_collecte(collecte(faits={}), PARAMS)
        self.assertIn("RESULTATS_INCONNUS", codes(valider(proposition(), ctx=sans)))
        # une publication au-delà de l'horizon annoncé par la proposition est sans objet
        proche = {"A": {"prochains_resultats": "2026-12-22"}}
        ctx = po.contexte_depuis_collecte(collecte(faits=proche), PARAMS)
        self.assertIn("RESULTATS_DANS_L_HORIZON_SANS_HISTORIQUE", codes(valider(proposition(), ctx=ctx)))
        self.assertTrue(valider(proposition(horizon_seances=5), ctx=ctx)["valide"])

    def test_etf_sans_resultats(self):
        mes = po.verdict_setup("E", UNIVERS["E"], SERIES["E"], SERIES["IDX"], CTX, PARAMS)["mesures"]
        prop = proposition(cle="E", entree=round(mes["close"], 2), stop=bas(mes["close"] - 2.6 * mes["atr"]))
        res = valider(prop)
        self.assertTrue(res["valide"], res["rejets"])

    def test_vix_filtre_actif(self):
        actif = po.charger_params({**PRIVES, "signal": {"vix_max": 25}})
        ctx = po.contexte_depuis_collecte(collecte(), actif)
        self.assertIsNone(ctx["vix"])
        self.assertIn("VIX_INCONNU", codes(valider(proposition(), params=actif, ctx=ctx)))
        obs = [{"cle": "VIX", "date_obs": FIN_NY.isoformat(), "valeur": 31.0, "source_nom": n, "source_type": t, "extraction": "extrait_textuel",
                "url": "https://exemple.invalid/v"} for n, t in (("Cboe", "primaire"), ("Autre", "secondaire"))]
        c = collecte(observations=observations_cloture("A", derniere_cloture(SER_A)) + obs)
        ctx = po.contexte_depuis_collecte(c, actif)
        self.assertEqual(ctx["vix"], 31.0)
        self.assertIn("VIX_ELEVE", codes(valider(proposition(), params=actif, ctx=ctx)))
        inactif = po.contexte_depuis_collecte(c, PARAMS)
        self.assertIsNone(inactif["vix"])                                                  # non lu quand le filtre est désactivé
        unique = [o for o in obs if o["source_nom"] == "Cboe"]
        ctx = po.contexte_depuis_collecte(collecte(observations=unique), actif)
        self.assertIsNone(ctx["vix"])                                                      # une seule source : inconnu

    def test_contraintes_de_portefeuille(self):
        def avec(*positions, attente=()):
            etat = avec_positions(etat_neuf(), *positions)
            for a in attente:
                etat["propositions"][a["id"]] = a
            return po.sceller(etat)
        self.assertIn("DEJA_EN_POSITION", codes(valider(proposition(), avec(position("A", theme="industrie")))))
        self.assertIn("DEJA_EN_POSITION", codes(valider(proposition(), avec(attente=[proposition_en_attente("A")]))))
        pleines = [position(f"P{i}", theme=f"t{i}", unites=1) for i in range(8)]
        self.assertIn("POSITIONS_MAX", codes(valider(proposition(), avec(*pleines))))
        deux = [position("P1", theme="industrie", unites=1), position("P2", theme="industrie", unites=1)]
        self.assertIn("THEME_MAX", codes(valider(proposition(), avec(*deux))))
        autres_themes = [position("P1", theme="x", unites=1), position("P2", theme="y", unites=1)]
        self.assertNotIn("THEME_MAX", codes(valider(proposition(), avec(*autres_themes))))
        deux_cette_semaine = [proposition_en_attente("P1", theme="x"), proposition_en_attente("P2", theme="y")]
        self.assertIn("ENTREES_SEMAINE", codes(valider(proposition(), avec(attente=deux_cette_semaine))))
        semaine_precedente = [proposition_en_attente("P1", theme="x", date_prevue="2026-11-30", expire="2026-12-08"),
                              proposition_en_attente("P2", theme="y", date_prevue="2026-12-01", expire="2026-12-08")]
        self.assertNotIn("ENTREES_SEMAINE", codes(valider(proposition(), avec(attente=semaine_precedente))))

    def test_entrees_de_la_semaine_comptent_les_trades_deja_clos(self):
        etat = etat_neuf()
        for i in range(2):
            etat["journal"].append({"id": f"j{i}", "cle": f"P{i}", "jambe": "systematique", "date_entree": "2026-12-07",
                                    "date_sortie": "2026-12-07", "entree": 10, "sortie_moy": 9, "unites": 1, "pnl_eur": -1.0,
                                    "R_net": -1.0, "raison": "STOP", "tp1_pris": False, "sessions": 1})
        self.assertIn("ENTREES_SEMAINE", codes(valider(proposition(), po.sceller(etat))))

    def test_delai_apres_sortie(self):
        def etat_avec_sortie(date_sortie):
            etat = etat_neuf()
            etat["journal"].append({"id": "j", "cle": "A", "jambe": "systematique", "date_entree": "2026-11-02", "date_sortie": date_sortie,
                                    "entree": 10, "sortie_moy": 9, "unites": 1, "pnl_eur": -1.0, "R_net": -1.0, "raison": "STOP",
                                    "tp1_pris": False, "sessions": 5})
            return po.sceller(etat)
        self.assertIn("DELAI_APRES_SORTIE", codes(valider(proposition(), etat_avec_sortie("2026-12-01"))))
        self.assertNotIn("DELAI_APRES_SORTIE", codes(valider(proposition(), etat_avec_sortie("2026-11-10"))))
        autre_valeur = etat_avec_sortie("2026-12-01")
        autre_valeur["journal"][0]["cle"] = "B"
        self.assertNotIn("DELAI_APRES_SORTIE", codes(valider(proposition(), po.sceller(autre_valeur))))

    def test_budget_de_risque_par_jambe(self):
        # budget systématique : 8 % × 10 000 € × 75 % = 600 €
        lourdes = [position(f"P{i}", theme=f"t{i}", entree=100, stop=90, unites=20) for i in range(3)]      # 3 × 200 € = 600 €
        res = valider(proposition(), avec_positions(etat_neuf(), *lourdes))
        self.assertIn("BUDGET_RISQUE_JAMBE", codes(res))
        moins = [position(f"P{i}", theme=f"t{i}", entree=100, stop=90, unites=10) for i in range(3)]        # 3 × 100 € = 300 €
        self.assertNotIn("BUDGET_RISQUE_JAMBE", codes(valider(proposition(), avec_positions(etat_neuf(), *moins))))

    def test_stop_remonte_libere_du_budget(self):
        verrouille = [position(f"P{i}", theme=f"t{i}", entree=100, stop=105, unites=20, dernier=112) for i in range(3)]
        res = valider(proposition(), avec_positions(etat_neuf(), *verrouille))
        self.assertNotIn("BUDGET_RISQUE_JAMBE", codes(res))

    def test_gel_et_risque_divise(self):
        etat = etat_neuf()
        etat["capital"]["cash"] = 8400.0
        res = valider(proposition(), etat)
        self.assertIn("GEL_POCHE", codes(res))
        etat["capital"]["cash"] = 9100.0
        res = valider(proposition(), etat)
        self.assertTrue(res["valide"], res["rejets"])
        self.assertEqual([a["code"] for a in res["avertissements"]], ["RISQUE_DIVISE_ACTIF"])
        normal = valider(proposition(stop=bas(MES_A["close"] * 0.90)), etat_neuf())
        divise = valider(proposition(stop=bas(MES_A["close"] * 0.90)), etat)
        self.assertLess(divise["taille"]["risque_eur"], normal["taille"]["risque_eur"])
        self.assertLessEqual(divise["taille"]["risque_eur"], 0.5 * 0.01 * 9100 + 1e-9)

    def test_gel_collant_meme_si_le_cours_revient(self):
        etat = etat_neuf()
        etat["disjoncteur"] = {"niveau": "GEL", "depuis": "2026-11-30"}
        self.assertIn("GEL_POCHE", codes(valider(proposition(), etat)))

    def test_taille_nulle(self):
        etat = etat_neuf()
        etat["capital"]["cash"] = 100.0
        etat["capital"]["hwm"] = 100.0
        res = valider(proposition(), etat)
        self.assertIn("TAILLE_NULLE", codes(res))

    def test_jambe_discretionnaire(self):
        mes = MES_B
        base = {"cle": "B", "jambe": "discretionnaire", "entree": round(mes["close"], 2),
                "stop": bas(mes["bas_swing"] - PARAMS["stop"]["tampon_atr"] * mes["atr"] - 0.02),
                "invalidation": "offre rejetée", "these": "offre publique annoncée",
                "contre_these": "l'offre échoue et le titre retombe", "conviction": 0.8,
                "sources": ["https://exemple.invalid/communique"]}
        res = valider(base)
        self.assertTrue(res["valide"], res["rejets"])
        self.assertEqual([a["code"] for a in res["avertissements"]], ["SIGNAL_HORS_FILTRES"])
        self.assertGreater(res["taille"]["risque_eur"], 0)
        self.assertIn("SETUP_NON_VALIDE", codes(valider({**base, "jambe": "systematique"})))
        # demi-taille pour la jambe discrétionnaire : le risque visé est la moitié (même valeur, seule la jambe change)
        large = proposition(stop=bas(MES_A["close"] * 0.90))
        r_sys = valider(large)
        r_disc = valider({**large, "jambe": "discretionnaire", "conviction": 0.8, "sources": ["https://exemple.invalid/s"]})
        self.assertTrue(r_sys["valide"] and r_disc["valide"], (r_sys["rejets"], r_disc["rejets"]))
        self.assertEqual(r_sys["taille"]["risque_cible_eur"], 100.0)
        self.assertEqual(r_disc["taille"]["risque_cible_eur"], 50.0)
        self.assertEqual(r_disc["avertissements"], [])                 # A passe les filtres : aucune alerte de hors-filtre

    def test_conviction_exactement_au_seuil_acceptee(self):
        mes = MES_B
        base = {"cle": "B", "jambe": "discretionnaire", "entree": round(mes["close"], 2),
                "stop": bas(mes["bas_swing"] - PARAMS["stop"]["tampon_atr"] * mes["atr"] - 0.02),
                "invalidation": "x", "these": "x", "contre_these": "x", "sources": ["https://exemple.invalid/s"]}
        self.assertTrue(valider({**base, "conviction": PARAMS["risque"]["conviction_min"]})["valide"])
        self.assertIn("CONVICTION_FAIBLE", codes(valider({**base, "conviction": 0.69})))

    def test_conviction_et_sources_exigees(self):
        mes = MES_B
        base = {"cle": "B", "jambe": "discretionnaire", "entree": round(mes["close"], 2),
                "stop": bas(mes["bas_swing"] - PARAMS["stop"]["tampon_atr"] * mes["atr"] - 0.02),
                "invalidation": "x", "these": "x", "contre_these": "x", "conviction": 0.8, "sources": ["https://exemple.invalid/s"]}
        self.assertIn("CONVICTION_FAIBLE", codes(valider({**base, "conviction": 0.5})))
        sans = dict(base)
        del sans["conviction"]
        self.assertIn("CONVICTION_FAIBLE", codes(valider(sans)))
        sans = dict(base)
        del sans["sources"]
        self.assertIn("SOURCES_MANQUANTES", codes(valider(sans)))
        self.assertIn("SOURCES_MANQUANTES", codes(valider({**base, "sources": []})))

    def test_plafond_de_positions_discretionnaires(self):
        mes = MES_B
        base = {"cle": "B", "jambe": "discretionnaire", "entree": round(mes["close"], 2),
                "stop": bas(mes["bas_swing"] - PARAMS["stop"]["tampon_atr"] * mes["atr"] - 0.02),
                "invalidation": "x", "these": "x", "contre_these": "x", "conviction": 0.8, "sources": ["https://exemple.invalid/s"]}
        deux = [position(f"P{i}", jambe="discretionnaire", theme=f"t{i}", unites=1) for i in range(2)]
        self.assertIn("DISCRETIONNAIRES_MAX", codes(valider(base, avec_positions(etat_neuf(), *deux))))

    def test_budget_discretionnaire_distinct(self):
        # budget discrétionnaire : 8 % × 10 000 € × 25 % = 200 € ; le risque systématique ouvert ne compte pas
        mes = MES_B
        base = {"cle": "B", "jambe": "discretionnaire", "entree": round(mes["close"], 2),
                "stop": bas(mes["close"] * 0.90), "invalidation": "x", "these": "x", "contre_these": "x",
                "conviction": 0.8, "sources": ["https://exemple.invalid/s"]}
        syst = [position(f"P{i}", theme=f"t{i}", entree=100, stop=90, unites=20) for i in range(3)]
        self.assertNotIn("BUDGET_RISQUE_JAMBE", codes(valider(base, avec_positions(etat_neuf(), *syst))))
        disc = [position("D1", jambe="discretionnaire", theme="d1", entree=100, stop=80, unites=10)]       # 200 € déjà engagés
        self.assertIn("BUDGET_RISQUE_JAMBE", codes(valider(base, avec_positions(etat_neuf(), *disc))))

    def test_revalidation_de_la_meme_proposition_n_est_pas_un_doublon(self):
        etat = etat_neuf()
        premiere = valider(proposition(), etat)
        po.enregistrer_proposition(etat, premiere, PARAMS)
        seconde = valider(proposition(), etat)
        self.assertTrue(seconde["valide"], seconde["rejets"])
        self.assertEqual(seconde["id"], premiere["id"])
        autre = valider(proposition(entree=round(MES_A["close"], 2) + 0.01), etat)
        self.assertIn("DEJA_EN_POSITION", codes(autre))                                                     # autre prix = autre proposition

    def test_rejets_cumules_et_sans_effet_de_bord(self):
        res = valider(proposition(these="", contre_these="", invalidation="", stop=round(MES_A["close"] + 1, 2)))
        self.assertGreaterEqual(len(res["rejets"]), 4)
        self.assertIsNone(res["id"])
        self.assertEqual(res["ordres_a_passer"], [])


# ───────────────────────────── Scan et contexte ─────────────────────────────

class TestScan(unittest.TestCase):
    def test_contexte(self):
        self.assertEqual(CTX["seances"]["XPAR"], FIN)
        self.assertEqual(CTX["seances"]["XNYS"], FIN_NY)
        with self.assertRaises(ValueError):
            po.contexte_depuis_collecte({"run": {}}, PARAMS)
        apres_midi = po.contexte_depuis_collecte(collecte(maintenant="2026-12-04T15:00:00Z"), PARAMS)    # avant la clôture de Paris
        self.assertEqual(apres_midi["seances"]["XPAR"], dt.date(2026, 12, 3))

    def test_scan_de_l_univers(self):
        r = po.scan(PARAMS, etat_neuf(), COLLECTE)
        v = {k: x["verdict"] for k, x in r["verdicts"].items()}
        self.assertEqual(v, {"A": "LONG_OK", "B": "NO_TRADE", "C": "NO_TRADE", "D": "EN_VEILLE", "E": "LONG_OK"})
        self.assertEqual(sorted(r["a_recouper"]), ["A", "E"])
        self.assertEqual(r["candidats"][:2], sorted(r["candidats"][:2], key=lambda k: -r["verdicts"][k]["mesures"]["rs_long"]))
        self.assertEqual(r["candidats"][-1], "D")                                                           # EN_VEILLE après les LONG_OK
        self.assertEqual(r["niveau_disjoncteur"], "NORMAL")
        for k in ("A", "D", "E"):
            self.assertIn("apercu_taille", r["verdicts"][k])
        self.assertNotIn("apercu_taille", r["verdicts"]["B"])
        self.assertEqual(r["seances"]["XPAR"], FIN.isoformat())

    def test_scan_deterministe(self):
        a = json.dumps(po.scan(PARAMS, etat_neuf(), COLLECTE), sort_keys=True)
        b = json.dumps(po.scan(PARAMS, etat_neuf(), copy.deepcopy(COLLECTE)), sort_keys=True)
        self.assertEqual(a, b)

    def test_scan_tient_compte_du_risque_divise(self):
        etat = etat_neuf()
        etat["capital"]["cash"] = 9100.0
        r = po.scan(PARAMS, etat, COLLECTE)
        self.assertEqual(r["niveau_disjoncteur"], "RISQUE_DIVISE")
        normal = po.scan(PARAMS, etat_neuf(), COLLECTE)["verdicts"]["A"]["apercu_taille"]
        self.assertLessEqual(r["verdicts"]["A"]["apercu_taille"]["risque_cible_eur"], normal["risque_cible_eur"])

    def test_serie_absente_de_la_collecte(self):
        r = po.scan(PARAMS, etat_neuf(), collecte(series={"A": SER_A, "IDX": IDX}))
        self.assertEqual(r["verdicts"]["A"]["verdict"], "LONG_OK")
        self.assertEqual(r["verdicts"]["B"]["verdict"], "NO_TRADE")
        self.assertIn("SERIE_ILLISIBLE", r["verdicts"]["B"]["motifs"])


# ───────────────────────────── Commandes ─────────────────────────────

class TestCommandes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.params = os.path.join(self.d, "params.json")
        self.collecte = os.path.join(self.d, "collecte.json")
        self.prop = os.path.join(self.d, "proposition.json")
        with open(self.params, "w", encoding="utf-8") as f:
            json.dump(PRIVES, f)
        with open(self.collecte, "w", encoding="utf-8") as f:
            json.dump(COLLECTE, f)
        with open(self.prop, "w", encoding="utf-8") as f:
            json.dump(proposition(), f)
        with open(CHEMIN_COEUR, "rb") as f:
            self.h_coeur = hashlib.sha256(f.read()).hexdigest()
        self.h_params = C.empreinte(PRIVES)

    def lancer(self, *argv):
        out = io.StringIO()
        code = None
        try:
            with contextlib.redirect_stdout(out):
                code = po.main(list(argv))
        except SystemExit as e:
            code = e.code
        finally:
            po.charger_coeur(CHEMIN_COEUR)
        return code, out.getvalue()

    def communs(self, etat=True, **surcharge):
        a = ["--params", self.params, "--empreinte-params", surcharge.get("empreinte_params", self.h_params),
             "--empreinte-coeur", surcharge.get("empreinte_coeur", self.h_coeur), "--coeur", CHEMIN_COEUR]
        if etat:
            a += ["--etat", surcharge.get("etat", os.path.join(self.d, "sortie", "etat_poche.json"))]
        return a

    def creer_etat(self):
        code, out = self.lancer("etat-initial", *self.communs(etat=False), "--sortie", os.path.join(self.d, "sortie"))
        self.assertEqual(code, 0, out)
        return os.path.join(self.d, "sortie", "etat_poche.json")

    def test_chaine_complete(self):
        etat = self.creer_etat()
        self.assertTrue(lire(etat, "ascii").isascii())
        code, out = self.lancer("verifier-etat", "--etat", etat, "--coeur", CHEMIN_COEUR)
        self.assertEqual(code, 0, out)
        code, out = self.lancer("scan", *self.communs(), "--collecte", self.collecte, "--sortie", os.path.join(self.d, "scan"))
        self.assertEqual(code, 0, out)
        resume = json.loads(out)
        self.assertEqual(sorted(resume["a_recouper"]), ["A", "E"])
        scan = lire_json(os.path.join(self.d, "scan", "scan.json"))
        self.assertEqual(scan["verdicts"]["A"]["verdict"], "LONG_OK")
        code, out = self.lancer("valider-proposition", *self.communs(), "--collecte", self.collecte, "--proposition", self.prop,
                                "--sortie", os.path.join(self.d, "val"))
        self.assertEqual(code, 0, out)
        res = lire_json(os.path.join(self.d, "val", "validation.json"))
        self.assertTrue(res["valide"])
        self.assertEqual(res["empreinte"], C.empreinte(res))
        self.assertEqual(json.loads(out)["id"], res["id"])

    def test_proposition_refusee_code_de_sortie_1(self):
        etat = self.creer_etat()
        with open(self.prop, "w", encoding="utf-8") as f:
            json.dump(proposition(these=""), f)
        code, out = self.lancer("valider-proposition", *self.communs(), "--collecte", self.collecte, "--proposition", self.prop,
                                "--sortie", os.path.join(self.d, "val"))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["rejets"], ["THESE_MANQUANTE"])

    def test_empreinte_des_parametres_refusee(self):
        etat = self.creer_etat()
        code, out = self.lancer("scan", *self.communs(empreinte_params="0" * 64), "--collecte", self.collecte,
                                "--sortie", os.path.join(self.d, "scan"))
        self.assertEqual(code, 2)
        self.assertIn("paramètres refusés", json.loads(out)["erreur"])
        self.assertFalse(os.path.exists(os.path.join(self.d, "scan", "scan.json")))

    def test_empreinte_du_coeur_refusee(self):
        etat = self.creer_etat()
        code, out = self.lancer("scan", *self.communs(empreinte_coeur="f" * 64), "--collecte", self.collecte,
                                "--sortie", os.path.join(self.d, "scan"))
        self.assertEqual(code, 3)
        self.assertIn("empreinte du cœur", json.loads(out)["erreur"])

    def test_etat_falsifie_refuse(self):
        etat = self.creer_etat()
        contenu = lire_json(etat, "ascii")
        contenu["capital"]["cash"] = 99999.0
        with open(etat, "w", encoding="ascii") as f:
            f.write(C.texte_journal(contenu))
        code, out = self.lancer("scan", *self.communs(), "--collecte", self.collecte, "--sortie", os.path.join(self.d, "scan"))
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out)["erreur"], "état refusé")
        code, out = self.lancer("verifier-etat", "--etat", etat, "--coeur", CHEMIN_COEUR)
        self.assertEqual(code, 1)

    def test_parametres_invalides_refuses_meme_avec_la_bonne_empreinte(self):
        mauvais = {**PRIVES, "risque": {"risque_trade_pct": 0.05}}
        with open(self.params, "w", encoding="utf-8") as f:
            json.dump(mauvais, f)
        code, out = self.lancer("etat-initial", *self.communs(etat=False, empreinte_params=C.empreinte(mauvais)),
                                "--sortie", os.path.join(self.d, "sortie"))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["erreur"], "paramètres invalides")

    def test_empreinte_params_et_version(self):
        code, out = self.lancer("empreinte-params", "--params", self.params, "--attendue", self.h_params, "--coeur", CHEMIN_COEUR)
        self.assertEqual(code, 0)
        code, out = self.lancer("empreinte-params", "--params", self.params, "--attendue", "0" * 64, "--coeur", CHEMIN_COEUR)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["empreinte"], self.h_params)
        code, out = self.lancer("version", "--coeur", CHEMIN_COEUR)
        info = json.loads(out)
        self.assertEqual((code, info["version"], info["sha256_coeur"]), (0, po.VERSION, self.h_coeur))
        with open(CHEMIN_MODULE, "rb") as f:
            self.assertEqual(info["sha256_fichier"], hashlib.sha256(f.read()).hexdigest())

    def test_entrees_illisibles_code_5(self):
        etat = self.creer_etat()
        sortie = os.path.join(self.d, "scan")
        with open(self.collecte, "w", encoding="utf-8") as f:
            json.dump({"series": {}}, f)
        code, out = self.lancer("scan", *self.communs(), "--collecte", self.collecte, "--sortie", sortie)
        self.assertEqual(code, 5)
        self.assertIn("maintenant", json.loads(out)["erreur"])
        with open(self.collecte, "w", encoding="utf-8") as f:
            f.write("{pas du json")
        code, out = self.lancer("scan", *self.communs(), "--collecte", self.collecte, "--sortie", sortie)
        self.assertEqual(code, 5)
        code, out = self.lancer("scan", *self.communs(), "--collecte", os.path.join(self.d, "absent.json"), "--sortie", sortie)
        self.assertEqual(code, 5)
        with open(self.collecte, "w", encoding="utf-8") as f:
            json.dump({"run": {"maintenant": "demain matin"}}, f)
        code, out = self.lancer("scan", *self.communs(), "--collecte", self.collecte, "--sortie", sortie)
        self.assertEqual(code, 5)
        self.assertFalse(os.path.exists(os.path.join(sortie, "scan.json")))

    def test_diagnostics_acceptent_une_empreinte_de_coeur(self):
        etat = self.creer_etat()
        code, _ = self.lancer("verifier-etat", "--etat", etat, "--coeur", CHEMIN_COEUR, "--empreinte-coeur", self.h_coeur)
        self.assertEqual(code, 0)
        code, out = self.lancer("verifier-etat", "--etat", etat, "--coeur", CHEMIN_COEUR, "--empreinte-coeur", "0" * 64)
        self.assertEqual(code, 3)
        code, _ = self.lancer("empreinte-params", "--params", self.params, "--attendue", self.h_params, "--coeur", CHEMIN_COEUR,
                              "--empreinte-coeur", "0" * 64)
        self.assertEqual(code, 3)

    def test_sous_python_isole_depuis_un_autre_dossier(self):
        """Le cas d'usage réel : `python3 -I`, dossier courant quelconque, cœur chargé par chemin."""
        def py(*argv):
            return subprocess.run([sys.executable, "-I", CHEMIN_MODULE, *argv], cwd=self.d, capture_output=True, text=True, timeout=120)
        r = py("selftest")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
        sortie = os.path.join(self.d, "iso")
        communs = ["--params", self.params, "--empreinte-params", self.h_params, "--empreinte-coeur", self.h_coeur]
        r = py("etat-initial", *communs, "--sortie", sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        etat = os.path.join(sortie, "etat_poche.json")
        r = py("scan", *communs, "--etat", etat, "--collecte", self.collecte, "--sortie", sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(json.loads(r.stdout)["a_recouper"]), ["A", "E"])
        r = py("valider-proposition", *communs, "--etat", etat, "--collecte", self.collecte, "--proposition", self.prop, "--sortie", sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(json.loads(r.stdout)["id"].startswith("PO-"))
        r = py("scan", "--params", self.params, "--empreinte-params", self.h_params, "--empreinte-coeur", "0" * 64,
               "--etat", etat, "--collecte", self.collecte, "--sortie", sortie)
        self.assertEqual(r.returncode, 3)
        self.assertFalse(os.path.exists(os.path.join(self.d, "__pycache__")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
