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
import math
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
            "unites": 20, "limite_achat": 50.5, "risque_eur": risque_eur, "niveau": "NORMAL"}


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


# ───────────────────────────── Phase 2 : séries prolongées et collectes datées ─────────────────────────────

def prolonger(brut, lignes):
    """Prolonge une série brute de barres explicites (ouverture, haut, bas, clôture), une par séance Euronext suivante."""
    barres, d = list(brut["barres"]), dt.date.fromisoformat(brut["barres"][-1][0])
    for o, h, b, c in lignes:
        d = C.seance_suivante(d, "XPAR")
        barres.append([d.isoformat(), o, h, b, c, 100000])
    return {**brut, "barres": barres}


def prolonger_marche(brut, n, derive, bruit, graine):
    """Prolonge de n séances par une marche aléatoire (graine fixe) : barres cohérentes autour des clôtures."""
    rng, px, lignes = random.Random(graine), brut["barres"][-1][4], []
    for _ in range(n):
        c = px * (1 + derive + (rng.random() - 0.5) * 2 * bruit)
        o = px * (1 + (rng.random() - 0.5) * bruit)
        h = max(o, c) * (1 + rng.random() * bruit * 0.5)
        b = min(o, c) * (1 - rng.random() * bruit * 0.5)
        lignes.append((round(o, 4), round(h, 4), round(b, 4), round(c, 4)))
        px = lignes[-1][3]
    return prolonger(brut, lignes)


def prolonger_indice(brut, n, derive=0.0004):
    return prolonger_marche(brut, n, derive, 0.0, 0)


def jusqu_a(brut, d):
    iso = d.isoformat() if isinstance(d, dt.date) else d
    return {**brut, "barres": [b for b in brut["barres"] if b[0] <= iso]}


def apres_fin(n):
    """Les n séances Euronext qui suivent FIN."""
    out, d = [], FIN
    for _ in range(n):
        d = C.seance_suivante(d, "XPAR")
        out.append(d)
    return out


PROP_A = proposition()                      # entrée = clôture de A arrondie, stop = stop suggéré arrondi vers le bas
E0, S0 = PROP_A["entree"], PROP_A["stop"]
R0 = E0 - S0


def lignes_R(*rel):
    """Barres exprimées en multiples du risque de la proposition standard : prix = E0 + k × R0."""
    return [tuple(round(E0 + k * R0, 4) for k in ligne) for ligne in rel]


def scenario(lignes_a, n_indice=None):
    """Séries complètes d'un scénario : A prolongée de barres explicites (en R), l'indice du même nombre de séances."""
    n = len(lignes_a) if n_indice is None else n_indice
    return {"A": prolonger(SER_A, lignes_R(*lignes_a)), "B": SER_B, "C": SER_C, "D": SER_D, "E": SER_E,
            "IDX": prolonger_indice(IDX, n)}


def collecte_a(d, series, tenus=(), une_source=(), obs_en_plus=(), faits=None):
    """Collecte du soir de la séance d : séries tronquées à d, clôtures de `tenus` recoupées par deux sources
    (une seule pour `une_source`), à la valeur de la série ce jour-là."""
    ser = {k: jusqu_a(v, d) for k, v in series.items()}
    obs = []
    for k in tenus:
        derniere = ser[k]["barres"][-1]
        if derniere[0] == d.isoformat():
            obs += observations_cloture(k, derniere[4], d, deux=k not in une_source)
    return {"run": {"maintenant": f"{d.isoformat()}T17:00:00Z", "run_id": f"r-{d.isoformat()}"}, "series": ser,
            "faits": FAITS if faits is None else faits, "observations": obs + list(obs_en_plus)}


def etat_a_fin(*props):
    """État à la clôture de FIN avec les propositions de A enregistrées par le code (validées)."""
    etat = po.etat_vide(PARAMS, seance=FIN)
    for pr in props:
        res = po.enregistrer(PARAMS, etat, COLLECTE, pr)
        assert res["enregistree"], res["validation"]["rejets"]
        etat = res["etat"]
    return etat


def sans_bruit(etat):
    """L'état sans ce qui dépend du nombre d'exécutions (compteur, journal des runs, empreinte)."""
    e = copy.deepcopy(etat)
    for k in ("run_seq", "journal_runs", "empreinte"):
        e.pop(k)
    for ev in e["evenements"]:
        ev.pop("cree_le", None)
    return e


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
        autorises = {"__future__", "argparse", "bisect", "copy", "datetime", "hashlib", "json", "math", "os", "sys", "types"}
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
        # résultats 2, 2, 1,5, −1, −1 : somme 3,5 ; somme des carrés 12,25 ; variance (12,25 − 5 × 0,7²) / 4 = 2,45
        c = {"n": 5, "gagnants": 3, "perdants": 2, "somme_r": 3.5, "somme_r2": 12.25, "gains_r": 5.5, "pertes_r": 2.0}
        k = po.kpi(c)
        self.assertEqual(k["taux_reussite"], 0.6)
        self.assertAlmostEqual(k["ecart_type_r"], math.sqrt(2.45), places=4)
        self.assertAlmostEqual(k["erreur_type_r"], 0.7, places=4)               # sqrt(2,45 / 5)
        self.assertEqual(k["t"], 1.0)
        self.assertFalse(k["significatif"])
        self.assertEqual(k["trades_pour_erreur_0_1"], 245)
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

class _AideCommandes:
    """Fabrique des fichiers d'entrée dans un dossier temporaire et lance les commandes en processus."""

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


class TestCommandes(_AideCommandes, unittest.TestCase):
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
        self.creer_etat()
        with open(self.prop, "w", encoding="utf-8") as f:
            json.dump(proposition(these=""), f)
        code, out = self.lancer("valider-proposition", *self.communs(), "--collecte", self.collecte, "--proposition", self.prop,
                                "--sortie", os.path.join(self.d, "val"))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["rejets"], ["THESE_MANQUANTE"])

    def test_empreinte_des_parametres_refusee(self):
        self.creer_etat()
        code, out = self.lancer("scan", *self.communs(empreinte_params="0" * 64), "--collecte", self.collecte,
                                "--sortie", os.path.join(self.d, "scan"))
        self.assertEqual(code, 2)
        self.assertIn("paramètres refusés", json.loads(out)["erreur"])
        self.assertFalse(os.path.exists(os.path.join(self.d, "scan", "scan.json")))

    def test_empreinte_du_coeur_refusee(self):
        self.creer_etat()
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
        self.creer_etat()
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


# ═════════════════════════════ Phase 2 : exécution quotidienne ═════════════════════════════

LIGNES_CYCLE = [(0.10, 0.60, -0.30, 0.40),      # j1 : ouverture dans la limite d'achat, la position est ouverte
                (0.40, 2.60, 0.20, 2.40),       # j2 : objectif TP1 touché en séance, stop relevé à la clôture
                (2.30, 2.50, 1.90, 2.40),       # j3 : rien
                (2.00, 2.00, -0.50, -0.20)]     # j4 : retournement, stop (relevé) touché
LIGNES_STOP = [(0.10, 0.60, -0.30, 0.40),       # j1 : entrée
               (0.30, 0.80, -1.20, -0.90)]      # j2 : stop initial touché avant l'objectif
JOURS = apres_fin(12)


def derouler(etat, series, jours, tenus=("A",), params=None):
    """Un run par séance. Renvoie (état final, résultats de chaque run)."""
    out = []
    for d in jours:
        res = po.evaluer(params or PARAMS, etat, collecte_a(d, series, tenus=tenus))
        etat = res["etat"]
        out.append(res)
    return etat, out


def types(res):
    return [e["type"] for e in res["evenements"]]


def valeur_attendue(etat):
    """Valeur de la poche reconstituée par les flux : capital + versements + trades clos + positions ouvertes."""
    cap = etat["capital"]
    clos = sum(x["pnl_eur"] for x in etat["journal"])
    ouvert = sum(x["produit_brut"] - x["couts_sortie"] - x["couts_entree"] - x["unites_init"] * x["entree"]
                 + x["unites"] * x["dernier_cours"] for x in etat["positions"].values())
    return cap["initial"] + cap["verse_total"] + clos + ouvert


def reseller(etat, **modifs):
    """Copie modifiée puis rescellée (un état falsifié sans rescellement est refusé : voir TestEtat)."""
    e = copy.deepcopy(etat)
    for chemin, valeur in modifs.items():
        cible = e
        *tete, dernier = chemin.split("__")
        for k in tete:
            cible = cible[k]
        cible[dernier] = valeur
    return po.sceller(e)


class TestDonneesPhase2(unittest.TestCase):
    def test_indice_reference_obligatoire(self):
        sans = po.charger_params({k: v for k, v in PRIVES.items() if k != "indice_reference"})
        self.assertTrue(any("indice_reference" in e for e in po.valider_params(sans)))
        self.assertTrue(any("indice_reference" in e for e in po.valider_params(po.charger_params({**PRIVES, "indice_reference": " "}))))
        self.assertEqual(po.valider_params(PARAMS), [])

    def test_barre_manquante_dans_la_fenetre_bloque(self):
        brut = copy.deepcopy(SER_A)
        del brut["barres"][250]
        S = po.normaliser_serie(brut, "A", fenetre=252)
        manquante = [a for a in S["anomalies"] if a["code"] == "BARRE_MANQUANTE"]
        self.assertEqual(len(manquante), 1)
        self.assertTrue(manquante[0]["bloquant"])
        self.assertIn("1 séance(s) sans barre", manquante[0]["detail"])
        v = po.verdict_setup("A", UNIVERS["A"], S, SERIES["IDX"], CTX, PARAMS)
        self.assertEqual(v["verdict"], "NO_TRADE")
        self.assertIn("BARRE_MANQUANTE", v["motifs"])

    def test_barre_manquante_ancienne_signalee_sans_bloquer(self):
        brut = copy.deepcopy(SER_A)
        del brut["barres"][10]
        S = po.normaliser_serie(brut, "A", fenetre=252)
        manquante = [a for a in S["anomalies"] if a["code"] == "BARRE_MANQUANTE"]
        self.assertEqual([a["bloquant"] for a in manquante], [False])
        self.assertFalse(any(a["bloquant"] for a in S["anomalies"]))

    def test_serie_complete_sans_trou(self):
        for brut in (SER_A, SER_B, SER_E, IDX):
            self.assertEqual([a for a in po.normaliser_serie(brut, "x", fenetre=252)["anomalies"]], [])

    def test_trou_ancien_et_recent_bloque(self):
        brut = copy.deepcopy(SER_A)
        del brut["barres"][250]
        del brut["barres"][10]
        S = po.normaliser_serie(brut, "A", fenetre=252)
        manquante = [a for a in S["anomalies"] if a["code"] == "BARRE_MANQUANTE"]
        self.assertEqual((len(manquante), manquante[0]["bloquant"]), (1, True))
        self.assertIn("2 séance(s)", manquante[0]["detail"])

    def test_serie_hors_place_geree_non_controlee_par_calendrier(self):
        """Une série d'une autre place n'est pas contrôlée séance par séance (refusée plus haut : MARCHE_DIFFERENT)."""
        brut = {**SER_A, "marche": "XNYS"}
        self.assertNotIn("BARRE_MANQUANTE", [a["code"] for a in po.normaliser_serie(brut, "A")["anomalies"]])


class TestEtatPhase2(unittest.TestCase):
    def test_etat_vide_phase_2(self):
        e = etat_neuf()
        self.assertEqual(e["version_schema"], "0.2.0")
        self.assertEqual((e["evenements"], e["journal_runs"], e["historique"]), ([], [], []))
        self.assertEqual(e["stats"], {"dd_max": 0.0, "dd_max_date": None})
        self.assertEqual(e["suivi"], {"revue_12m_k": 0, "revues_12m": []})
        self.assertEqual(e["compteurs"]["somme_r2"], 0.0)
        self.assertEqual(e["compteurs"]["par_jambe"]["discretionnaire"]["somme_r2"], 0.0)
        self.assertIsNone(e["derniere_seance"])
        self.assertEqual(po.etat_vide(PARAMS, seance=FIN)["derniere_seance"], "2026-12-04")
        self.assertEqual(po.etat_vide(PARAMS, seance=dt.date(2026, 12, 4))["derniere_seance"], "2026-12-04")
        self.assertEqual(po.verifier_etat(po.etat_vide(PARAMS, seance=FIN)), {"ok": True, "erreurs": []})

    def test_version_du_schema_majeure_et_mineure(self):
        e = etat_neuf()
        for ancienne in ("0.1.0", "1.2.0", "0.3.0", ""):
            r = po.verifier_etat(reseller(e, version_schema=ancienne))
            self.assertFalse(r["ok"], ancienne)
            self.assertTrue(any("version_schema" in x for x in r["erreurs"]))
        self.assertTrue(po.verifier_etat(reseller(e, version_schema="0.2.7"))["ok"])        # correctif : accepté

    def test_champs_phase_2_exiges(self):
        for chemin in ("compteurs__somme_r2", "stats", "suivi", "historique", "evenements", "journal_runs"):
            e = copy.deepcopy(etat_neuf())
            *tete, dernier = chemin.split("__")
            cible = e
            for k in tete:
                cible = cible[k]
            del cible[dernier]
            self.assertFalse(po.verifier_etat(po.sceller(e))["ok"], chemin)
        e = copy.deepcopy(etat_neuf())
        del e["compteurs"]["par_jambe"]["discretionnaire"]["somme_r2"]
        self.assertFalse(po.verifier_etat(po.sceller(e))["ok"])
        self.assertFalse(po.verifier_etat(reseller(etat_neuf(), suivi={"revue_12m_k": 0}))["ok"])
        self.assertFalse(po.verifier_etat(reseller(etat_neuf(), stats={"dd_max": 0.0}))["ok"])

    def test_historique_forme_et_borne(self):
        pt = {"d": "2026-12-04", "eq": 10000.0, "verse": 0.0, "idx": 100.0}
        self.assertTrue(po.verifier_etat(reseller(etat_neuf(), historique=[pt]))["ok"])
        self.assertFalse(po.verifier_etat(reseller(etat_neuf(), historique=[{"d": "2026-12-04", "eq": 1.0}]))["ok"])
        self.assertTrue(po.verifier_etat(reseller(etat_neuf(), historique=[pt] * po.HISTORIQUE_MAX))["ok"])
        self.assertFalse(po.verifier_etat(reseller(etat_neuf(), historique=[pt] * (po.HISTORIQUE_MAX + 1)))["ok"])

    def test_proposition_en_attente_porte_le_niveau_du_disjoncteur(self):
        etat = etat_a_fin(PROP_A)
        pr = next(iter(etat["propositions"].values()))
        self.assertEqual(pr["niveau"], "NORMAL")
        sans = copy.deepcopy(etat)
        del next(iter(sans["propositions"].values()))["niveau"]
        self.assertFalse(po.verifier_etat(po.sceller(sans))["ok"])

    def test_dd_max_suit_le_pire_drawdown(self):
        etat = po.etat_vide(PARAMS)
        po.maj_garde_fous(etat, PARAMS, "2026-12-04")
        self.assertEqual(etat["stats"], {"dd_max": 0.0, "dd_max_date": None})
        etat["capital"]["cash"] = 9500.0
        po.maj_garde_fous(etat, PARAMS, "2026-12-07")
        etat["capital"]["cash"] = 9800.0
        po.maj_garde_fous(etat, PARAMS, "2026-12-08")
        self.assertEqual(etat["stats"], {"dd_max": 0.05, "dd_max_date": "2026-12-07"})

    def test_etat_vide_refuse_une_proposition_non_a_jour(self):
        etat = po.etat_vide(PARAMS, seance=dt.date(2026, 12, 3))
        self.assertIn("ETAT_NON_A_JOUR", codes(valider(proposition(), etat=etat)))
        etat = po.etat_vide(PARAMS, seance=dt.date(2026, 12, 7))                 # état en avance sur la collecte
        self.assertIn("ETAT_NON_A_JOUR", codes(valider(proposition(), etat=etat)))
        self.assertEqual(codes(valider(proposition(), etat=po.etat_vide(PARAMS, seance=FIN))), [])
        self.assertEqual(codes(valider(proposition(), etat=po.etat_vide(PARAMS))), [])           # jamais exécutée : toléré


class TestKpiPhase2(unittest.TestCase):
    def test_erreur_type_et_significativite(self):
        c = po._compteurs_vides()
        for r in (1.0, 1.0, 1.0, 1.0, -0.5, 1.0, 1.0, 1.0, 1.0, 1.0):
            for cible in (c, c["par_jambe"]["systematique"]):
                cible["n"] += 1
                cible["somme_r"] += r
                cible["somme_r2"] += r * r
                cible["gagnants" if r > 0 else "perdants"] += 1
                cible["gains_r" if r > 0 else "pertes_r"] += abs(r)
        k = po.kpi(c)
        moyenne = 8.5 / 10
        sigma = math.sqrt((9 * 1.0 + 0.25 - 10 * moyenne ** 2) / 9)
        self.assertAlmostEqual(k["esperance_r"], moyenne, places=4)
        self.assertAlmostEqual(k["ecart_type_r"], sigma, places=4)
        self.assertAlmostEqual(k["erreur_type_r"], sigma / math.sqrt(10), places=4)
        self.assertTrue(k["significatif"])
        self.assertEqual(po.kpi(c["par_jambe"]["systematique"])["n"], 10)
        self.assertEqual(po.kpi(c["par_jambe"]["discretionnaire"])["n"], 0)

    def test_pas_d_erreur_type_sous_deux_trades(self):
        c = po._compteurs_vides()
        c.update({"n": 1, "somme_r": 1.0, "somme_r2": 1.0, "gagnants": 1, "gains_r": 1.0})
        k = po.kpi(c)
        self.assertEqual((k["erreur_type_r"], k["t"], k["significatif"], k["trades_pour_erreur_0_1"]), (None, None, False, None))

    def test_resultats_identiques_dispersion_nulle(self):
        c = po._compteurs_vides()
        c.update({"n": 4, "somme_r": 4.0, "somme_r2": 4.0, "gagnants": 4, "gains_r": 4.0})
        k = po.kpi(c)
        self.assertEqual((k["ecart_type_r"], k["erreur_type_r"], k["t"]), (0.0, 0.0, None))
        self.assertFalse(k["significatif"])
        self.assertIsNone(k["trades_pour_erreur_0_1"])

    def test_somme_des_carres_tenue_par_la_cloture(self):
        etat = etat_neuf()
        etat["propositions"]["x"] = {**proposition_en_attente("A"), "id": "x", "entree_ref": 100.0, "stop": 95.0,
                                     "unites": 10, "limite_achat": 101.0}
        po.ouvrir_position(etat, "x", 100.0, "2026-12-07", PARAMS)
        po.appliquer_barre(etat, "x", barre("2026-12-07", 100, 101, 94, 96), 2.0, PARAMS)
        r = etat["journal"][0]["R_net"]
        for cible in (etat["compteurs"], etat["compteurs"]["par_jambe"]["systematique"]):
            self.assertAlmostEqual(cible["somme_r2"], r * r, places=5)
        self.assertEqual(etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r2"], 0.0)


class TestModeEtDonnees(unittest.TestCase):
    def test_modes(self):
        etat = {"derniere_seance": "2026-12-02"}
        m = po.determiner_mode(etat, dt.date(2026, 12, 4))
        self.assertEqual((m["mode"], m["seances_a_traiter"]), ("RATTRAPAGE", ["2026-12-03", "2026-12-04"]))
        m = po.determiner_mode({"derniere_seance": "2026-12-03"}, dt.date(2026, 12, 4))
        self.assertEqual((m["mode"], m["seances_a_traiter"]), ("OFFICIEL", ["2026-12-04"]))
        m = po.determiner_mode({"derniere_seance": "2026-12-04"}, dt.date(2026, 12, 4))
        self.assertEqual((m["mode"], m["seances_a_traiter"]), ("CONTROLE", []))
        m = po.determiner_mode({"derniere_seance": "2026-12-07"}, dt.date(2026, 12, 4))
        self.assertEqual(m["mode"], "CONTROLE")
        self.assertIn("en avance", m["raison"])
        m = po.determiner_mode({"derniere_seance": None}, dt.date(2026, 12, 4))
        self.assertEqual((m["mode"], m["seances_a_traiter"]), ("OFFICIEL", ["2026-12-04"]))

    def test_les_week_ends_et_les_jours_feries_ne_sont_pas_des_seances(self):
        m = po.determiner_mode({"derniere_seance": "2026-12-04"}, dt.date(2026, 12, 14))
        self.assertEqual(m["seances_a_traiter"], ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"])
        m = po.determiner_mode({"derniere_seance": "2026-12-24"}, dt.date(2026, 12, 28))          # 25/12 férié ; 26-27 week-end
        self.assertEqual(m["seances_a_traiter"], ["2026-12-28"])

    def test_limite_de_rattrapage_a_la_seance_pres(self):
        limite = po.LIMITE_RATTRAPAGE
        dernier = seances(FIN, limite + 1)[0]                       # exactement `limite` séances à rejouer
        m = po.determiner_mode({"derniere_seance": dernier.isoformat()}, FIN)
        self.assertEqual((m["mode"], len(m["seances_a_traiter"])), ("RATTRAPAGE", limite))
        dernier = seances(FIN, limite + 2)[0]
        m = po.determiner_mode({"derniere_seance": dernier.isoformat()}, FIN)
        self.assertEqual((m["mode"], m["seances_a_traiter"]), ("BLOQUE_RATTRAPAGE", []))

    def test_cles_a_controler(self):
        etat = avec_positions(etat_neuf(), position("B", entree=100, stop=95))
        etat["propositions"]["PA-A"] = proposition_en_attente("A", date_prevue="2026-12-07", expire="2026-12-08")
        etat["propositions"]["PA-C"] = proposition_en_attente("C", date_prevue="2026-12-09", expire="2026-12-10")
        self.assertEqual(po.cles_a_controler(etat, [dt.date(2026, 12, 7)]), ["A", "B"])                  # C : plus tard
        self.assertEqual(po.cles_a_controler(etat, [dt.date(2026, 12, 8), dt.date(2026, 12, 9)]), ["A", "B", "C"])

    def test_restaurer_etat(self):
        bon, autre = etat_neuf(), etat_a_fin(PROP_A)
        casse = copy.deepcopy(bon)
        casse["capital"]["cash"] += 1
        self.assertEqual(po.restaurer_etat(bon, [autre])[1], "COURANT")
        e, origine, erreurs = po.restaurer_etat(casse, [casse, autre])
        self.assertEqual((e is autre, origine), (True, "SAUVEGARDE_2"))
        self.assertTrue(any("empreinte" in x for x in erreurs))
        self.assertEqual(po.restaurer_etat(casse, [casse])[:2], (None, "AUCUN"))
        self.assertEqual(po.restaurer_etat(None, [])[:2], (None, "AUCUN"))
        self.assertEqual(po.restaurer_etat(None, [bon])[1], "SAUVEGARDE_1")
        self.assertEqual(po.restaurer_etat("n'importe quoi", None)[:2], (None, "AUCUN"))

    def test_coherence_des_parametres_et_de_l_etat(self):
        etat = etat_neuf()
        self.assertEqual(po.controle_coherence(PARAMS, etat), [])
        self.assertTrue(po.controle_coherence({**PARAMS, "capital_initial_eur": 20000}, etat))
        self.assertTrue(po.controle_coherence({**PARAMS, "mode": "reel"}, etat))


class TestControleDesDonnees(unittest.TestCase):
    """Un blocage laisse l'état intact (hors alerte) : la séance n'est pas marquée traitée."""

    def setUp(self):
        self.series = scenario(LIGNES_CYCLE)
        self.etat = etat_a_fin(PROP_A)

    def bloquer(self, col, params=None):
        res = po.evaluer(params or PARAMS, self.etat, col)
        self.assertEqual(res["mode"]["mode"], "BLOQUE_DONNEES", res["blocages"])
        avant, apres = sans_bruit(self.etat), sans_bruit(res["etat"])
        self.assertEqual([e["type"] for e in apres.pop("evenements")], ["DONNEE_BLOQUANTE"])
        avant.pop("evenements")
        self.assertEqual(avant, apres)
        self.assertEqual(res["etat"]["derniere_seance"], "2026-12-04")
        self.assertEqual([e["type"] for e in res["a_envoyer"]], ["DONNEE_BLOQUANTE"])
        self.assertEqual(res["seances_traitees"], [])
        self.assertTrue(po.verifier_etat(res["etat"])["ok"])
        return res

    def motifs(self, res):
        return {b["cle"]: b["motifs"] for b in res["blocages"]}

    def test_serie_qui_s_arrete_la_veille(self):
        col = collecte_a(JOURS[0], self.series)
        col["series"]["A"] = jusqu_a(self.series["A"], FIN)
        col["observations"] = observations_cloture("A", E0, JOURS[0])
        self.assertEqual(self.motifs(self.bloquer(col)), {"A": ["BARRE_ABSENTE"]})

    def test_une_seule_source_pour_la_cloture(self):
        res = self.bloquer(collecte_a(JOURS[0], self.series, tenus=("A",), une_source=("A",)))
        self.assertEqual(self.motifs(res), {"A": ["CLOTURE_NON_RECOUPEE"]})
        self.assertIn("1 source(s) sur 2", res["blocages"][0]["detail"])

    def test_aucune_observation(self):
        self.assertEqual(self.motifs(self.bloquer(collecte_a(JOURS[0], self.series))), {"A": ["CLOTURE_NON_RECOUPEE"]})

    def test_sources_en_desaccord(self):
        col = collecte_a(JOURS[0], self.series)
        col["observations"] = observations_cloture("A", 80.0, JOURS[0])[:1] + observations_cloture("A", 90.0, JOURS[0])[1:]
        res = self.bloquer(col)
        self.assertEqual(self.motifs(res), {"A": ["CLOTURE_NON_RECOUPEE"]})
        self.assertIn("DIVERGENTE", res["blocages"][0]["detail"])

    def test_serie_differente_de_la_cloture_recoupee(self):
        col = collecte_a(JOURS[0], self.series)
        col["observations"] = observations_cloture("A", round(col["series"]["A"]["barres"][-1][4] * 1.02, 2), JOURS[0])
        res = self.bloquer(col)
        self.assertEqual(self.motifs(res), {"A": ["DIVERGENCE_SERIE"]})

    def test_ecart_dans_la_tolerance_accepte(self):
        col = collecte_a(JOURS[0], self.series)
        col["observations"] = observations_cloture("A", round(col["series"]["A"]["barres"][-1][4] * 1.001, 4), JOURS[0])
        self.assertEqual(po.evaluer(PARAMS, self.etat, col)["mode"]["mode"], "OFFICIEL")

    def test_saut_suspect_sur_la_derniere_barre(self):
        series = scenario([(0.10, 26.0, -0.30, 25.6)])                       # +50 % : un split non ajusté ?
        res = self.bloquer(collecte_a(JOURS[0], series, tenus=("A",)))
        self.assertEqual(self.motifs(res), {"A": ["SAUT_SUSPECT"]})

    def test_saut_valide_dans_les_parametres_est_accepte(self):
        series = scenario([(0.10, 26.0, -0.30, 25.6)])
        prives = {**PRIVES, "univers": {**UNIVERS, "A": {**UNIVERS["A"], "sauts_valides": [JOURS[0].isoformat()]}}}
        p = po.charger_params(prives)
        res = po.evaluer(p, self.etat, collecte_a(JOURS[0], series, tenus=("A",)))
        self.assertEqual(res["mode"]["mode"], "OFFICIEL")

    def test_trou_dans_la_serie(self):
        col = collecte_a(JOURS[0], self.series, tenus=("A",))
        del col["series"]["A"]["barres"][-30]
        self.assertEqual(self.motifs(self.bloquer(col)), {"A": ["BARRE_MANQUANTE"]})

    def test_serie_non_ajustee_et_autre_place(self):
        col = collecte_a(JOURS[0], self.series, tenus=("A",))
        col["series"]["A"]["ajuste_splits"] = False
        self.assertEqual(self.motifs(self.bloquer(col)), {"A": ["SERIE_NON_AJUSTEE"]})
        col = collecte_a(JOURS[0], self.series, tenus=("A",))
        col["series"]["A"]["marche"] = "XNYS"
        self.assertEqual(self.motifs(self.bloquer(col)), {"A": ["MARCHE_DIFFERENT"]})

    def test_barre_absente_d_une_seance_rattrapee_sans_controle_de_calendrier(self):
        """Défense en profondeur : une place sans calendrier connu n'a pas de contrôle BARRE_MANQUANTE ; il reste BARRE_ABSENTE."""
        series = scenario(LIGNES_CYCLE)
        col = collecte_a(JOURS[3], series, tenus=("A",))
        col["series"]["A"]["marche"] = "XAMS"
        col["series"]["A"]["barres"] = [b for b in col["series"]["A"]["barres"] if b[0] != JOURS[1].isoformat()]
        res = self.bloquer(col)
        self.assertEqual(self.motifs(res), {"A": ["MARCHE_DIFFERENT", "BARRE_ABSENTE"]})
        self.assertIn(JOURS[1].isoformat(), res["blocages"][0]["detail"])

    def test_serie_illisible(self):
        col = collecte_a(JOURS[0], self.series, tenus=("A",))
        col["series"]["A"] = {"marche": "XPAR", "ajuste_splits": True, "barres": [["2026-12-07", 1, 2]]}
        self.assertEqual(self.motifs(self.bloquer(col)), {"A": ["SERIE_ILLISIBLE"]})        # inutile de recouper la clôture d'une série illisible

    def test_ligne_retiree_des_parametres(self):
        sans_a = po.charger_params({**PRIVES, "univers": {k: v for k, v in UNIVERS.items() if k != "A"}})
        res = self.bloquer(collecte_a(JOURS[0], self.series, tenus=("A",)), params=sans_a)
        self.assertEqual(self.motifs(res), {"A": ["HORS_UNIVERS"]})

    def test_plusieurs_lignes_en_cause(self):
        etat = avec_positions(self.etat, position("B", entree=100, stop=95, theme="industrie"))
        etat["positions"]["PO-B"]["dernier_cours"] = 100.0
        res = po.evaluer(PARAMS, po.sceller(etat), collecte_a(JOURS[0], self.series))
        self.assertEqual(sorted(self.motifs(res)), ["A", "B"])

    def test_seule_la_ligne_detenue_compte(self):
        """Les séries périmées des valeurs ni détenues ni à exécuter ne bloquent pas la séance : le scan les écarte."""
        etat = po.etat_vide(PARAMS, seance=FIN)
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], self.series))
        self.assertEqual((res["mode"]["mode"], res["blocages"]), ("OFFICIEL", []))
        self.assertEqual({k: v["motifs"] for k, v in res["scan"]["verdicts"].items() if k != "A"}, {k: ["SERIE_PERIMEE"] for k in "BCDE"})
        self.assertEqual(res["scan"]["candidats"], ["A"])

    def test_donnees_corrigees_la_seance_est_alors_traitee_comme_si_de_rien_n_etait(self):
        bloque = self.bloquer(collecte_a(JOURS[0], self.series))
        propre = po.evaluer(PARAMS, self.etat, collecte_a(JOURS[0], self.series, tenus=("A",)))
        repris = po.evaluer(PARAMS, bloque["etat"], collecte_a(JOURS[0], self.series, tenus=("A",)))
        self.assertEqual(repris["mode"]["mode"], "OFFICIEL")
        a, b = sans_bruit(propre["etat"]), sans_bruit(repris["etat"])
        self.assertEqual([e["type"] for e in b["evenements"]], ["DONNEE_BLOQUANTE", "ENTREE_EXECUTEE"])
        b["evenements"] = [e for e in b["evenements"] if e["type"] != "DONNEE_BLOQUANTE"]
        self.assertEqual(a, b)

    def test_motif_different_dans_la_meme_seance_nouvelle_alerte(self):
        """Corriger une ligne mais en casser une autre le même soir : la seconde alerte n'est pas avalée par la première."""
        series = {**self.series, "B": prolonger_marche(SER_B, 1, 0.0, 0.004, 3)}
        etat = avec_positions(self.etat, position("B", entree=100.0, stop=95.0, theme="industrie"))
        premier = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], series, tenus=("B",)))                  # A sans clôture recoupée
        self.assertEqual(self.motifs(premier), {"A": ["CLOTURE_NON_RECOUPEE"]})
        second = po.evaluer(PARAMS, premier["etat"], collecte_a(JOURS[0], series, tenus=("A",)))        # A corrigée, B sans clôture
        self.assertEqual((second["mode"]["mode"], self.motifs(second)), ("BLOQUE_DONNEES", {"B": ["CLOTURE_NON_RECOUPEE"]}))
        self.assertEqual(len(second["evenements_crees"]), 1)
        self.assertEqual([e["type"] for e in second["a_envoyer"]], ["DONNEE_BLOQUANTE"])
        self.assertIn("B : CLOTURE_NON_RECOUPEE", po.composer_notifications(second)[0]["message"])
        self.assertEqual(len(second["etat"]["evenements"]), 2)
        troisieme = po.evaluer(PARAMS, second["etat"], collecte_a(JOURS[0], series, tenus=("A",)))      # mêmes données qu'avant : rien de neuf
        self.assertEqual((troisieme["evenements_crees"], troisieme["a_envoyer"]), ([], []))

    def test_alerte_envoyee_une_fois(self):
        col = collecte_a(JOURS[0], self.series)
        premier = po.evaluer(PARAMS, self.etat, col)
        second = po.evaluer(PARAMS, premier["etat"], col)
        self.assertEqual(second["mode"]["mode"], "BLOQUE_DONNEES")
        self.assertEqual((second["evenements_crees"], second["a_envoyer"]), ([], []))
        self.assertEqual(second["etat"]["run_seq"], premier["etat"]["run_seq"] + 1)
        self.assertEqual(len(second["etat"]["evenements"]), 1)

    def test_rattrapage_trop_long(self):
        etat = po.etat_vide(PARAMS, seance=dt.date(2026, 9, 1))
        res = po.evaluer(PARAMS, etat, COLLECTE)
        self.assertEqual(res["mode"]["mode"], "BLOQUE_RATTRAPAGE")
        self.assertEqual(res["etat"]["derniere_seance"], "2026-09-01")
        self.assertEqual([e["type"] for e in res["a_envoyer"]], ["RATTRAPAGE_TROP_LONG"])
        self.assertEqual(res["seances_traitees"], [])
        self.assertIsNone(res["scan"])
        self.assertTrue(po.verifier_etat(res["etat"])["ok"])


class TestExecutionQuotidienne(unittest.TestCase):
    def test_premiere_execution_sans_seance_de_depart(self):
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS), COLLECTE)
        self.assertEqual((res["mode"]["mode"], res["seances_traitees"]), ("OFFICIEL", ["2026-12-04"]))
        e = res["etat"]
        self.assertEqual((e["derniere_seance"], e["run_seq"]), ("2026-12-04", 1))
        self.assertEqual([x["d"] for x in e["historique"]], ["2026-12-03", "2026-12-04"])       # départ, puis fin de semaine
        self.assertEqual([x["eq"] for x in e["historique"]], [10000.0, 10000.0])
        self.assertEqual(res["scan"]["a_recouper"], ["A", "E"] if res["scan"]["a_recouper"][0] == "A" else ["E", "A"])
        self.assertEqual(e["journal_runs"], [{"run_id": None, "instant": "2026-12-04T17:00:00+00:00", "mode": "OFFICIEL",
                                              "seance": "2026-12-04", "seances": ["2026-12-04"], "evenements_crees": [],
                                              "version": po.VERSION}])
        self.assertTrue(po.verifier_etat(e)["ok"])
        self.assertTrue(res["etat_modifie"])

    def test_demarrage_a_une_seance_rejoue_les_suivantes(self):
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS, seance=dt.date(2026, 12, 1)), COLLECTE)
        self.assertEqual((res["mode"]["mode"], res["seances_traitees"]), ("RATTRAPAGE", ["2026-12-02", "2026-12-03", "2026-12-04"]))
        self.assertEqual([x["d"] for x in res["etat"]["historique"]], ["2026-12-01", "2026-12-04"])

    def test_controle_ne_modifie_rien(self):
        premier = po.evaluer(PARAMS, po.etat_vide(PARAMS), COLLECTE)
        second = po.evaluer(PARAMS, premier["etat"], COLLECTE, premier["sauvegardes"])
        self.assertEqual(second["mode"]["mode"], "CONTROLE")
        self.assertFalse(second["etat_modifie"])
        self.assertEqual(second["etat"], premier["etat"])
        self.assertEqual((second["evenements"], second["evenements_crees"], second["a_envoyer"], second["seances_traitees"]), ([], [], [], []))
        self.assertEqual(second["sauvegardes"], premier["sauvegardes"][:1])
        self.assertIsNotNone(second["scan"])
        self.assertIn("Contrôle", po.rapport(PARAMS, second))

    def test_n_modifie_pas_ses_arguments_et_reste_deterministe(self):
        etat = etat_a_fin(PROP_A)
        series = scenario(LIGNES_CYCLE)
        col = collecte_a(JOURS[1], series, tenus=("A",))
        sauv = [copy.deepcopy(etat)]
        copies = copy.deepcopy((etat, col, sauv))
        r1 = po.evaluer(PARAMS, etat, col, sauv)
        self.assertEqual((etat, col, sauv), copies)
        r2 = po.evaluer(PARAMS, etat, col, sauv)
        self.assertEqual(json.dumps(r1, sort_keys=True), json.dumps(r2, sort_keys=True))
        self.assertEqual(po.rapport(PARAMS, r1), po.rapport(PARAMS, r2))
        self.assertEqual(po.composer_notifications(r1), po.composer_notifications(r2))

    def test_cycle_complet_objectif_puis_stop(self):
        series, etat = scenario(LIGNES_CYCLE), etat_a_fin(PROP_A)
        prop = next(iter(etat["propositions"].values()))
        resultats = []
        for d in JOURS[:4]:
            res = po.evaluer(PARAMS, etat, collecte_a(d, series, tenus=("A",)))
            etat = res["etat"]
            resultats.append(res)
            self.assertEqual(res["mode"]["mode"], "OFFICIEL")
            self.assertTrue(po.verifier_etat(etat)["ok"])
            self.assertAlmostEqual(po.equity(etat), valeur_attendue(etat), delta=0.02)
        j1, j2, j3, j4 = resultats
        self.assertEqual(types(j1), ["ENTREE_EXECUTEE"])
        self.assertEqual([e["type"] for e in j1["a_envoyer"]], ["ENTREE_EXECUTEE"])
        pos = j1["etat"]["positions"][prop["id"]]
        self.assertEqual((pos["unites"], pos["date_entree"], pos["sessions"], pos["stop"]), (prop["unites"], "2026-12-07", 1, prop["stop"]))
        self.assertEqual(pos["entree"], series["A"]["barres"][-4][1])                     # exécution à l'ouverture
        self.assertEqual(j1["etat"]["propositions"], {})
        self.assertAlmostEqual(j1["etat"]["capital"]["cash"], 10000 - pos["unites"] * pos["entree"] * 1.0015, places=2)
        self.assertEqual(types(j2), ["TP1_ATTEINT", "STOP_RELEVE"])
        pos = j2["etat"]["positions"][prop["id"]]
        self.assertTrue(pos["tp1_pris"])
        self.assertEqual(pos["unites"], pos["unites_init"] - pos["tp1_unites"])
        self.assertGreater(pos["stop"], pos["entree"])                                     # profit verrouillé
        self.assertEqual(j2["a_envoyer"], [])                                              # ni TP1 ni stop relevé ne notifient
        self.assertEqual(types(j3), [])
        self.assertEqual(types(j4), ["STOP_TOUCHE", "POSITION_CLOTUREE"])
        self.assertEqual(j4["etat"]["positions"], {})
        rec = j4["etat"]["journal"][0]
        self.assertEqual((rec["raison"], rec["tp1_pris"], rec["sessions"], rec["date_sortie"]), ("STOP", True, 4, "2026-12-10"))
        self.assertGreater(rec["R_net"], 1.0)
        self.assertEqual(j4["trades_clos"], [rec])
        self.assertEqual(j3["trades_clos"], [])
        self.assertEqual([e["type"] for e in j4["a_envoyer"]], ["POSITION_CLOTUREE"])
        c = j4["etat"]["compteurs"]
        self.assertEqual((c["n"], c["gagnants"], c["perdants"]), (1, 1, 0))
        self.assertAlmostEqual(c["somme_r2"], rec["R_net"] ** 2, places=5)
        self.assertEqual(j4["etat"]["capital"]["cash"], po.equity(j4["etat"]))
        self.assertEqual(j4["indicateurs"]["global"]["n"], 1)
        self.assertEqual(j4["etat"]["run_seq"], 5)                                         # création + 4 runs

    def test_stop_initial_touche_avant_l_objectif(self):
        series, etat = scenario(LIGNES_STOP), etat_a_fin(PROP_A)
        etat, res = derouler(etat, series, JOURS[:2])
        self.assertEqual(types(res[1]), ["STOP_TOUCHE", "POSITION_CLOTUREE"])
        rec = etat["journal"][0]
        self.assertEqual((rec["raison"], rec["tp1_pris"]), ("STOP", False))
        self.assertTrue(-1.3 < rec["R_net"] < -1.0, rec["R_net"])                          # −1 R et les coûts
        self.assertEqual(rec["sortie_moy"], PROP_A["stop"])
        self.assertEqual(etat["compteurs"]["perdants"], 1)

    def test_rattrapage_equivaut_aux_runs_quotidiens(self):
        for lignes, n in ((LIGNES_CYCLE, 4), (LIGNES_STOP, 2), (LIGNES_CYCLE, 3), (LIGNES_CYCLE, 1)):
            series, etat = scenario(lignes), etat_a_fin(PROP_A)
            quotidien, _ = derouler(etat, series, JOURS[:n])
            res = po.evaluer(PARAMS, etat, collecte_a(JOURS[n - 1], series, tenus=("A",)))
            self.assertEqual(res["mode"]["mode"], "RATTRAPAGE" if n > 1 else "OFFICIEL")
            self.assertEqual(res["seances_traitees"], [d.isoformat() for d in JOURS[:n]])
            self.assertEqual(sans_bruit(res["etat"]), sans_bruit(quotidien), (n, lignes))
            self.assertEqual(quotidien["run_seq"], etat["run_seq"] + n)
            self.assertEqual(res["etat"]["run_seq"], etat["run_seq"] + 1)

    def test_rattrapage_notifie_les_evenements_des_seances_anciennes_en_les_datant(self):
        """Un stop touché pendant une panne de plus de cinq jours reste notifié au rattrapage (le cœur, lui, jette ces nouvelles)."""
        lignes = LIGNES_STOP + [(-1.3, -1.2, -1.5, -1.4)] * 10                        # entrée j1, stop j2, puis plus rien à détenir
        series, etat = scenario(lignes), etat_a_fin(PROP_A)
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[11], series, tenus=("A",)))
        self.assertEqual((res["mode"]["mode"], len(res["seances_traitees"])), ("RATTRAPAGE", 12))
        self.assertGreater((JOURS[11] - JOURS[1]).days, C.FENETRE_ENVOI_JOURS)
        self.assertEqual([e["type"] for e in res["a_envoyer"]], ["ENTREE_EXECUTEE", "POSITION_CLOTUREE"])
        self.assertEqual([e["seance"] for e in res["a_envoyer"]], [JOURS[0].isoformat(), JOURS[1].isoformat()])
        self.assertTrue(all(e["envoye"] for e in res["etat"]["evenements"] if e["notifier"]))
        push = [n["push"] for n in po.composer_notifications(res)]
        self.assertTrue(push[0].startswith(f"[{res['a_envoyer'][0]['id']}] (07/12/2026) PO A"), push[0])
        self.assertTrue(push[1].startswith(f"[{res['a_envoyer'][1]['id']}] (08/12/2026) PO A"), push[1])
        quotidien, _ = derouler(etat, series, JOURS[:12])
        self.assertEqual(sans_bruit(res["etat"]), sans_bruit(quotidien))                  # mêmes évènements, mêmes drapeaux d'envoi
        encore = po.evaluer(PARAMS, res["etat"], collecte_a(JOURS[11], series, tenus=("A",)))
        self.assertEqual((encore["mode"]["mode"], encore["a_envoyer"]), ("CONTROLE", []))
        # la séance cible garde un push sans date
        un_jour = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], series, tenus=("A",)))
        self.assertFalse(po.composer_notifications(un_jour)[0]["push"].split("] ", 1)[1].startswith("("))

    def test_rattrapage_sur_une_semaine_avec_points_hebdomadaires(self):
        series = scenario(LIGNES_CYCLE, n_indice=12)
        etat = po.etat_vide(PARAMS, seance=FIN)
        quotidien, _ = derouler(etat, series, JOURS[:10], tenus=())
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[9], series))
        self.assertEqual(sans_bruit(res["etat"]), sans_bruit(quotidien))
        self.assertEqual([x["d"] for x in res["etat"]["historique"]], ["2026-12-04", "2026-12-11", "2026-12-18"])

    def test_entree_non_executee_puis_annulee_au_dessus_de_la_limite(self):
        series = scenario([(0.50, 0.90, 0.40, 0.70), (0.60, 0.90, 0.50, 0.70)])           # ouvertures à +0,5 R et +0,6 R : limite +0,25 R
        etat = etat_a_fin(PROP_A)
        res1 = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], series, tenus=("A",)))
        self.assertEqual(types(res1), ["ENTREE_NON_EXECUTEE"])
        self.assertEqual(res1["evenements"][0]["detail"], "ANNULEE_ECART")
        self.assertEqual(len(res1["etat"]["propositions"]), 1)                              # encore valable demain
        self.assertEqual((res1["etat"]["positions"], res1["a_envoyer"]), ({}, []))
        res2 = po.evaluer(PARAMS, res1["etat"], collecte_a(JOURS[1], series, tenus=("A",)))
        self.assertEqual(types(res2), ["ENTREE_ANNULEE"])
        self.assertEqual(res2["etat"]["propositions"], {})
        self.assertEqual([e["type"] for e in res2["a_envoyer"]], ["ENTREE_ANNULEE"])
        self.assertEqual(res2["etat"]["capital"]["cash"], 10000.0)
        self.assertEqual(res2["etat"]["positions"], {})
        self.assertIn("ouverture au-dessus de la limite d'achat", po.rapport(PARAMS, res2))

    def test_entree_executee_le_lendemain_si_l_ouverture_revient_dans_la_limite(self):
        series = scenario([(0.50, 0.90, 0.40, 0.70), (0.20, 0.90, 0.10, 0.70)])
        etat, res = derouler(etat_a_fin(PROP_A), series, JOURS[:2])
        self.assertEqual((types(res[0]), types(res[1])), (["ENTREE_NON_EXECUTEE"], ["ENTREE_EXECUTEE"]))
        self.assertEqual(len(etat["positions"]), 1)

    def test_entree_annulee_sous_le_stop(self):
        series = scenario([(-1.20, -1.00, -1.40, -1.10), (-1.50, -1.30, -1.60, -1.40)])
        etat, res = derouler(etat_a_fin(PROP_A), series, JOURS[:2])
        self.assertEqual((types(res[0]), res[0]["evenements"][0]["detail"]), (["ENTREE_NON_EXECUTEE"], "ANNULEE_SOUS_STOP"))
        self.assertEqual((types(res[1]), res[1]["evenements"][0]["detail"]), (["ENTREE_ANNULEE"], "ANNULEE_SOUS_STOP"))
        self.assertEqual((etat["positions"], etat["propositions"], etat["capital"]["cash"]), ({}, {}, 10000.0))

    def test_entree_annulee_faute_de_cash(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        etat["propositions"]["PA-A"] = {**proposition_en_attente("A", date_prevue="2026-12-07", expire="2026-12-07"),
                                        "unites": 500, "limite_achat": 200.0, "stop": 50.0, "entree_ref": E0}
        etat = po.sceller(etat)
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], scenario(LIGNES_CYCLE), tenus=("A",)))
        self.assertEqual((types(res), res["evenements"][0]["detail"]), (["ENTREE_ANNULEE"], "ANNULEE_FINANCEMENT"))
        self.assertEqual(res["etat"]["capital"]["cash"], 10000.0)

    def test_proposition_arrivee_a_expiration_sans_tentative(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        etat["propositions"]["PA-A"] = proposition_en_attente("A", date_prevue="2026-12-09", expire="2026-12-08")
        res = po.evaluer(PARAMS, po.sceller(etat), collecte_a(JOURS[1], scenario(LIGNES_CYCLE)))
        self.assertEqual(types(res), ["PROPOSITION_EXPIREE"])
        self.assertEqual(res["etat"]["propositions"], {})
        self.assertEqual(res["a_envoyer"], [])

    def test_sortie_planifiee_executee_a_l_ouverture(self):
        series, etat = scenario(LIGNES_CYCLE), etat_a_fin(PROP_A)
        etat, _ = derouler(etat, series, JOURS[:1])
        pid = next(iter(etat["positions"]))
        r = po.decider(PARAMS, etat, {"type": "SORTIE_PLANIFIEE", "date": JOURS[0].isoformat(), "id": pid,
                                      "raison": "THESE_INVALIDEE", "motif": "résultats annoncés en baisse"})
        etat = r["etat"]
        self.assertEqual(etat["positions"][pid]["ordre_sortie"]["raison"], "THESE_INVALIDEE")
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[1], series, tenus=("A",)))
        self.assertEqual(types(res), ["SORTIE_EXECUTEE", "POSITION_CLOTUREE"])
        rec = res["etat"]["journal"][0]
        self.assertEqual((rec["raison"], rec["sortie_moy"]), ("THESE_INVALIDEE", series["A"]["barres"][-3][1]))   # ouverture de j2

    def test_historique_hebdomadaire_et_borne(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        pt = {"d": "2020-01-03", "eq": 10000.0, "verse": 0.0, "idx": 100.0}
        etat["historique"] = [dict(pt, d=(dt.date(2020, 1, 3) + dt.timedelta(weeks=i)).isoformat()) for i in range(po.HISTORIQUE_MAX)]
        series = scenario(LIGNES_CYCLE, n_indice=5)
        res = po.evaluer(PARAMS, po.sceller(etat), collecte_a(JOURS[4], series))                # j5 = vendredi 11/12
        h = res["etat"]["historique"]
        self.assertEqual(len(h), po.HISTORIQUE_MAX)
        self.assertEqual(h[-1]["d"], "2026-12-11")
        self.assertEqual(h[0]["d"], "2020-01-10")                                               # le plus ancien est sorti

    def test_pas_de_point_sans_indice_exploitable(self):
        series = scenario(LIGNES_CYCLE, n_indice=0)                       # l'indice s'arrête à FIN
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS, seance=FIN), collecte_a(JOURS[4], series))
        self.assertEqual(res["mode"]["mode"], "RATTRAPAGE")
        self.assertEqual([x["d"] for x in res["etat"]["historique"]], ["2026-12-04"])         # le point de départ seul : pas de point sans indice
        self.assertFalse(res["indicateurs"]["performance"]["disponible"])
        self.assertEqual(res["indicateurs"]["performance"]["points"], 1)

    def test_evenements_anciens_purges_et_non_reenvoyes(self):
        base = {"regle": "PO", "type": "STOP_TOUCHE", "cle": "A", "detail": "x", "notifier": True, "envoye": False,
                "donnees": {}, "cree_le": "2026-10-01T17:00:00+00:00"}
        etat = po.etat_vide(PARAMS, seance=dt.date(2026, 12, 3))
        etat["evenements"] = [dict(base, id="E-vieux", seance="2026-10-01"), dict(base, id="E-ancien", seance="2026-11-25"),
                              dict(base, id="E-recent", seance="2026-12-02")]
        res = po.evaluer(PARAMS, po.sceller(etat), COLLECTE)
        self.assertEqual([e["id"] for e in res["etat"]["evenements"]], ["E-ancien", "E-recent"])      # > 30 jours : purgé
        self.assertEqual([e["id"] for e in res["a_envoyer"]], ["E-recent"])                           # > 5 jours : jamais envoyé
        self.assertTrue(res["etat"]["evenements"][1]["envoye"])

    def test_journal_des_runs_borne(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        series = scenario(LIGNES_CYCLE, n_indice=10)
        etat, _ = derouler(etat, series, JOURS[:8], tenus=())
        self.assertEqual(len(etat["journal_runs"]), C.JOURNAL_RUNS_MAX)
        self.assertEqual(etat["journal_runs"][-1]["seance"], JOURS[7].isoformat())
        self.assertEqual(etat["run_seq"], 8)

    def test_le_scan_voit_l_etat_apres_la_seance(self):
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS, seance=dt.date(2026, 12, 3)), COLLECTE)
        self.assertEqual(sorted(res["scan"]["a_recouper"]), ["A", "E"])
        self.assertEqual(res["scan"]["verdicts"]["A"]["verdict"], "LONG_OK")
        self.assertIn("apercu_taille", res["scan"]["verdicts"]["A"])

    def test_mode_reel_et_etat_incoherent_refuses(self):
        reel = po.charger_params({**PRIVES, "mode": "reel"})
        with self.assertRaises(po.ErreurParams):
            po.evaluer(reel, po.etat_vide(reel), COLLECTE)
        with self.assertRaises(po.ErreurParams):
            po.enregistrer(reel, po.etat_vide(reel, seance=FIN), COLLECTE, proposition())
        with self.assertRaises(po.ErreurParams):
            po.decider(reel, po.etat_vide(reel), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1})
        with self.assertRaises(po.ErreurEtat) as cm:
            po.evaluer({**PARAMS, "capital_initial_eur": 20000}, etat_neuf(), COLLECTE)
        self.assertIn("capital_initial_eur", cm.exception.erreurs[0])
        with self.assertRaises(po.ErreurParams):                 # le mode réel est refusé avant même de lire l'état
            po.evaluer(reel, etat_neuf(), COLLECTE)

    def test_etat_illisible_restaure_depuis_la_sauvegarde(self):
        series, etat0 = scenario(LIGNES_CYCLE), etat_a_fin(PROP_A)
        j1 = po.evaluer(PARAMS, etat0, collecte_a(JOURS[0], series, tenus=("A",)))
        casse = copy.deepcopy(j1["etat"])
        casse["capital"]["cash"] += 1000                                                         # modifié sans rescellement
        col = collecte_a(JOURS[1], series, tenus=("A",))
        res = po.evaluer(PARAMS, casse, col, j1["sauvegardes"])
        self.assertEqual(res["origine_etat"], "SAUVEGARDE_1")
        self.assertTrue(res["etat_modifie"])
        self.assertEqual(res["mode"]["mode"], "RATTRAPAGE")                                      # la sauvegarde retardait d'une séance
        propre = po.evaluer(PARAMS, j1["etat"], col)
        self.assertEqual(sans_bruit(res["etat"]), sans_bruit(propre["etat"]))
        self.assertIn("restauré depuis la sauvegarde", po.rapport(PARAMS, res))
        with self.assertRaises(po.ErreurEtat) as cm:
            po.evaluer(PARAMS, casse, col, [casse])
        self.assertTrue(any("empreinte" in x for x in cm.exception.erreurs))
        with self.assertRaises(po.ErreurEtat):
            po.evaluer(PARAMS, None, col)

    def test_controle_avec_etat_restaure_reecrit_l_etat(self):
        bon = po.evaluer(PARAMS, po.etat_vide(PARAMS), COLLECTE)["etat"]
        casse = copy.deepcopy(bon)
        casse["capital"]["cash"] = 1.0
        res = po.evaluer(PARAMS, casse, COLLECTE, [bon])
        self.assertEqual((res["mode"]["mode"], res["origine_etat"], res["etat_modifie"]), ("CONTROLE", "SAUVEGARDE_1", True))
        self.assertEqual(res["etat"], bon)


class TestFreinsEnExecution(unittest.TestCase):
    def crash(self, *cloture_en_pct_de_e0, unites_pct=0.8):
        """Grosse position détenue (80 % de la poche) puis chute : clôtures successives en part de E0."""
        etat = po.etat_vide(PARAMS, seance=FIN)
        pos = position("A", entree=E0, stop=round(0.5 * E0, 2), unites=int(unites_pct * 10000 / E0), theme="industrie",
                       date_entree=FIN.isoformat(), sessions=1)
        etat = avec_positions(etat, pos)
        lignes, prec = [], E0
        for c in cloture_en_pct_de_e0:
            c = round(c * E0, 4)
            o = round(prec, 4)
            lignes.append((o, round(max(o, c) * 1.001, 4), round(min(o, c) * 0.999, 4), c))
            prec = c
        series = {"A": prolonger(SER_A, lignes), "B": SER_B, "C": SER_C, "D": SER_D, "E": SER_E, "IDX": prolonger_indice(IDX, len(lignes))}
        return etat, series

    def test_risque_divise_puis_gel_et_propositions_annulees(self):
        etat, series = self.crash(0.885, 0.80, 0.79)
        etat["propositions"]["PA-E"] = {**proposition_en_attente("E", date_prevue="2026-12-08", expire="2026-12-09"), "niveau": "NORMAL"}
        etat["propositions"]["PA-B"] = {**proposition_en_attente("B", date_prevue="2026-12-09", expire="2026-12-10"), "niveau": "RISQUE_DIVISE"}
        etat = po.sceller(etat)
        j1 = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], series, tenus=("A",)))
        self.assertEqual(j1["etat"]["disjoncteur"], {"niveau": "RISQUE_DIVISE", "depuis": "2026-12-07"})
        self.assertEqual(types(j1), ["DISJONCTEUR_RISQUE_DIVISE", "ENTREE_ANNULEE"])
        self.assertEqual(j1["evenements"][1]["detail"], "ANNULEE_FREIN_RISQUE_DIVISE")
        self.assertEqual(j1["evenements"][1]["cle"], "E")
        self.assertEqual(list(j1["etat"]["propositions"]), ["PA-B"])                             # dimensionnée en régime divisé : conservée
        self.assertEqual([e["type"] for e in j1["a_envoyer"]], ["DISJONCTEUR_RISQUE_DIVISE", "ENTREE_ANNULEE"])
        self.assertIn("Risque divisé par 2", po.rapport(PARAMS, j1))
        j2 = po.evaluer(PARAMS, j1["etat"], collecte_a(JOURS[1], series, tenus=("A",)))
        self.assertEqual(j2["etat"]["disjoncteur"]["niveau"], "GEL")
        self.assertEqual(types(j2), ["DISJONCTEUR_GEL", "ENTREE_ANNULEE"])
        self.assertEqual(j2["evenements"][1]["detail"], "ANNULEE_FREIN_GEL_POCHE")
        self.assertEqual(j2["etat"]["propositions"], {})
        self.assertIn("**GEL**", po.rapport(PARAMS, j2))
        j3 = po.evaluer(PARAMS, j2["etat"], collecte_a(JOURS[2], series, tenus=("A",)))
        self.assertEqual((j3["etat"]["disjoncteur"]["niveau"], types(j3)), ("GEL", []))          # le gel est collant
        self.assertGreater(j3["etat"]["stats"]["dd_max"], 0.15)
        self.assertEqual(j3["indicateurs"]["freins"]["disjoncteur"]["niveau"], "GEL")

    def test_levee_du_gel_par_decision_humaine(self):
        etat, series = self.crash(0.80)
        j1 = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], series, tenus=("A",)))
        self.assertEqual(j1["etat"]["disjoncteur"]["niveau"], "GEL")
        with self.assertRaises(ValueError):
            po.decider(PARAMS, j1["etat"], {"type": "LEVER_GEL", "date": JOURS[0].isoformat()})            # motif obligatoire
        r = po.decider(PARAMS, j1["etat"], {"type": "LEVER_GEL", "date": JOURS[0].isoformat(), "motif": "revue faite"})
        self.assertEqual(r["etat"]["disjoncteur"]["niveau"], "NORMAL")
        self.assertEqual(r["etat"]["revues"][-1]["type"], "LEVEE_GEL")

    def test_jambe_discretionnaire_suspendue_et_proposition_annulee(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -5.2
        etat["propositions"]["PA-E"] = proposition_en_attente("E", jambe="discretionnaire", date_prevue="2026-12-08", expire="2026-12-09")
        etat["propositions"]["PA-B"] = proposition_en_attente("B", jambe="systematique", date_prevue="2026-12-09", expire="2026-12-10")
        res = po.evaluer(PARAMS, po.sceller(etat), collecte_a(JOURS[0], scenario(LIGNES_CYCLE)))
        self.assertEqual(types(res), ["JAMBE_SUSPENDUE", "ENTREE_ANNULEE"])
        self.assertEqual((res["evenements"][1]["cle"], res["evenements"][1]["detail"]), ("E", "ANNULEE_FREIN_JAMBE_SUSPENDUE"))
        self.assertEqual(list(res["etat"]["propositions"]), ["PA-B"])                           # la jambe systématique continue
        self.assertEqual(res["etat"]["suspensions"]["discretionnaire"]["active"], True)
        again = po.evaluer(PARAMS, res["etat"], collecte_a(JOURS[1], scenario(LIGNES_CYCLE), tenus=()))
        self.assertEqual(again["mode"]["mode"], "OFFICIEL")                                     # la séance suivante est bien traitée
        self.assertNotIn("JAMBE_SUSPENDUE", types(again))                                       # mais l'alerte n'est donnée qu'une fois
        self.assertTrue(again["etat"]["suspensions"]["discretionnaire"]["active"])

    def test_arret_sur_violations_annule_les_entrees_mais_garde_les_positions(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        pos = position("A", entree=E0, stop=S0, unites=10, theme="industrie", date_entree=FIN.isoformat(), sessions=1)
        etat = avec_positions(etat, pos)
        for jour in ("2026-12-01", "2026-12-03"):
            po.enregistrer_violation(etat, jour, "ORDRE_SANS_STOP", "test")
        etat["propositions"]["PA-E"] = proposition_en_attente("E", date_prevue="2026-12-08", expire="2026-12-09")
        res = po.evaluer(PARAMS, po.sceller(etat), collecte_a(JOURS[0], scenario(LIGNES_CYCLE), tenus=("A",)))
        self.assertEqual(types(res), ["ARRET_POCHE", "ENTREE_ANNULEE"])
        self.assertEqual(res["evenements"][1]["detail"], "ANNULEE_FREIN_ARRET_POCHE")
        self.assertTrue(res["etat"]["arret"]["actif"])
        self.assertEqual(len(res["etat"]["positions"]), 1)                                       # la position garde son stop
        self.assertEqual(res["etat"]["propositions"], {})
        self.assertIn("ARRÊT de la poche", po.rapport(PARAMS, res))
        texte = {n["id"]: n for n in po.composer_notifications(res)}
        self.assertTrue(any("ARRÊT" in n["push"] for n in texte.values()))
        again = po.evaluer(PARAMS, res["etat"], collecte_a(JOURS[1], scenario(LIGNES_CYCLE), tenus=("A",)))
        self.assertEqual(again["mode"]["mode"], "OFFICIEL")
        self.assertNotIn("ARRET_POCHE", types(again))                                           # l'alerte n'est donnée qu'une fois
        self.assertTrue(again["etat"]["arret"]["actif"])


class TestRevueDouzeMois(unittest.TestCase):
    def etat_avec_historique(self, depart, idx_depart, eq=10000.0):
        etat = po.etat_vide(PARAMS, seance=dt.date(2026, 12, 3))
        etat["historique"] = [{"d": depart, "eq": eq, "verse": 0.0, "idx": idx_depart}]
        return po.sceller(etat)

    def test_poche_sous_l_indice_apres_douze_mois(self):
        etat = self.etat_avec_historique("2025-11-28", 100.0)                 # indice à ≈ 113,8 le 04/12/2026, poche inchangée
        res = po.evaluer(PARAMS, etat, COLLECTE)
        pf = res["indicateurs"]["performance"]
        self.assertTrue(pf["disponible"])
        self.assertGreaterEqual(pf["mois"], 12)
        self.assertLess(pf["poche"], pf["indice"])
        self.assertEqual(types(res), ["REVUE_12_MOIS"])
        self.assertEqual([e["type"] for e in res["a_envoyer"]], ["REVUE_12_MOIS"])
        self.assertEqual(res["etat"]["suivi"]["revue_12m_k"], 1)
        self.assertTrue(res["etat"]["suivi"]["revues_12m"][0]["sous_indice"])
        self.assertIn("Revue des 12 mois", po.rapport(PARAMS, res))
        # une seule fois : ni le lendemain, ni après la purge de l'évènement
        series = scenario(LIGNES_CYCLE)
        suite = po.evaluer(PARAMS, res["etat"], collecte_a(JOURS[0], series))
        self.assertNotIn("REVUE_12_MOIS", types(suite))
        tard = po.evaluer(PARAMS, reseller(suite["etat"], evenements=[]), collecte_a(JOURS[1], series))
        self.assertNotIn("REVUE_12_MOIS", types(tard))
        self.assertEqual(tard["etat"]["suivi"]["revue_12m_k"], 1)

    def test_poche_au_dessus_de_l_indice_aucune_revue(self):
        etat = self.etat_avec_historique("2025-11-28", 200.0)                  # indice en baisse de 43 %
        res = po.evaluer(PARAMS, etat, COLLECTE)
        self.assertEqual(types(res), [])
        self.assertEqual(res["etat"]["suivi"]["revue_12m_k"], 1)               # l'échéance est consignée, sans revue
        self.assertFalse(res["etat"]["suivi"]["revues_12m"][0]["sous_indice"])

    def test_avant_douze_mois(self):
        res = po.evaluer(PARAMS, self.etat_avec_historique("2026-03-06", 100.0), COLLECTE)
        self.assertEqual((types(res), res["etat"]["suivi"]["revue_12m_k"]), ([], 0))
        self.assertLess(res["indicateurs"]["performance"]["mois"], 12)

    def test_frontiere_des_douze_mois(self):
        for depart, k, mois in (("2026-01-02", 0, 11.0), ("2025-12-05", 0, 11.9), ("2025-12-04", 0, 11.9), ("2025-12-03", 1, 12.0)):
            res = po.evaluer(PARAMS, self.etat_avec_historique(depart, 100.0), COLLECTE)
            self.assertEqual(res["etat"]["suivi"]["revue_12m_k"], k, depart)
            self.assertEqual(types(res), ["REVUE_12_MOIS"] if k else [], depart)
            self.assertGreaterEqual(res["indicateurs"]["performance"]["mois"], mois, depart)

    def test_vingt_quatre_mois(self):
        etat = reseller(self.etat_avec_historique("2024-11-29", 60.0), suivi={"revue_12m_k": 1, "revues_12m": []})
        res = po.evaluer(PARAMS, etat, COLLECTE)
        self.assertEqual(res["etat"]["suivi"]["revue_12m_k"], 2)
        self.assertEqual(res["etat"]["suivi"]["revues_12m"][0]["k"], 2)

    def test_le_controle_ne_consigne_rien(self):
        premier = po.evaluer(PARAMS, self.etat_avec_historique("2026-03-06", 100.0), COLLECTE)
        etat = reseller(premier["etat"], historique=[{"d": "2025-01-03", "eq": 10000.0, "verse": 0.0, "idx": 50.0}])
        res = po.evaluer(PARAMS, etat, COLLECTE)                               # séance déjà traitée
        self.assertEqual((res["mode"]["mode"], types(res), res["etat"]["suivi"]["revue_12m_k"]), ("CONTROLE", [], 0))

    def test_chainage_dietz_et_flux_neutralises(self):
        pts = [{"d": "2026-01-02", "eq": 10000.0, "verse": 0.0, "idx": 100.0},
               {"d": "2026-01-09", "eq": 10100.0, "verse": 0.0, "idx": 101.0},
               {"d": "2026-01-16", "eq": 11200.0, "verse": 1000.0, "idx": 102.0}]
        rp, ri = po.chainer_points(pts)
        self.assertAlmostEqual(rp, 1.01 * (1 + 100 / 10600) - 1, places=12)               # le versement de 1 000 ne compte pas
        self.assertAlmostEqual(ri, 1.02 - 1, places=12)
        etat = copy.deepcopy(etat_neuf())
        etat["historique"] = pts
        etat["capital"]["verse_total"] = 1000.0
        pf = po.performance(etat, None, None)
        self.assertEqual((pf["points"], pf["depuis"], pf["jusqu_au"]), (3, "2026-01-02", "2026-01-16"))
        self.assertAlmostEqual(pf["poche"], rp, places=5)
        self.assertAlmostEqual(pf["ecart"], rp - ri, places=5)
        self.assertAlmostEqual(pf["mois"], 14 / 30.4375, places=2)

    def test_point_virtuel_de_la_seance_courante_et_points_sans_indice(self):
        etat = copy.deepcopy(etat_neuf())
        etat["historique"] = [{"d": "2026-01-02", "eq": 10000.0, "verse": 0.0, "idx": 100.0},
                              {"d": "2026-01-09", "eq": 10050.0, "verse": 0.0, "idx": None}]
        etat["capital"]["cash"] = 10200.0
        self.assertEqual(po.performance(etat, None, None), {"disponible": False, "mois": 0.0, "points": 1})
        pf = po.performance(etat, dt.date(2026, 1, 16), 103.0)
        self.assertEqual((pf["points"], pf["jusqu_au"]), (2, "2026-01-16"))
        self.assertAlmostEqual(pf["poche"], 0.02, places=6)
        self.assertAlmostEqual(pf["indice"], 0.03, places=6)
        self.assertEqual(po.performance(po.etat_vide(PARAMS), None, None)["disponible"], False)


class TestOrdresRapportNotifications(unittest.TestCase):
    def etat_charge(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        etat = avec_positions(etat,
                              position("A", entree=50.0, stop=48.0, unites=10, theme="industrie", dernier=51.0),
                              position("B", entree=80.0, stop=78.0, unites=10, theme="luxe", tp1_pris=True, dernier=90.0,
                                       ordre_sortie={"raison": "SORTIE_TEMPS", "depuis": "2026-12-04"}))
        etat["positions"]["PO-B"]["stop"] = 82.0
        etat["propositions"]["PA-E"] = proposition_en_attente("E", theme="monde")
        return po.sceller(etat)

    def test_ordres_actifs(self):
        o = po.ordres_actifs(self.etat_charge())
        self.assertEqual([a["cle"] for a in o["achats"]], ["E"])
        a = o["achats"][0]
        self.assertEqual((a["unites"], a["limite"], a["a_partir_du"], a["jusqu_au"], a["stop_a_poser"]), (20, 50.5, "2026-12-07", "2026-12-08", 48.0))
        pa, pb = o["positions"]
        self.assertEqual((pa["cle"], pa["tp1"], pa["vente_a_l_ouverture"], pa["r_latent"]), ("A", {"prix": 54.0, "unites": 5}, None, 0.5))
        self.assertEqual((pb["cle"], pb["tp1"], pb["vente_a_l_ouverture"], pb["stop"]), ("B", None, "SORTIE_TEMPS", 82.0))
        self.assertEqual(po.ordres_actifs(po.etat_vide(PARAMS)), {"achats": [], "positions": []})

    def test_les_ordres_suivent_l_instantane_apres_chaque_seance(self):
        series, etat = scenario(LIGNES_CYCLE), etat_a_fin(PROP_A)
        avant = po.ordres_actifs(etat)
        self.assertEqual(len(avant["achats"]), 1)
        etat, res = derouler(etat, series, JOURS[:2])
        o = res[0]["ordres"]
        self.assertEqual((o["achats"], len(o["positions"])), ([], 1))
        self.assertEqual(o["positions"][0]["tp1"]["unites"], etat["positions"][o["positions"][0]["id"]]["tp1_unites"])
        self.assertIsNone(res[1]["ordres"]["positions"][0]["tp1"])                       # objectif pris : plus d'ordre TP1
        self.assertGreater(res[1]["ordres"]["positions"][0]["stop"], res[0]["ordres"]["positions"][0]["stop"])

    def test_rapport_complet(self):
        series, etat = scenario(LIGNES_CYCLE), etat_a_fin(PROP_A)
        etat, res = derouler(etat, series, JOURS[:1])
        r1 = po.rapport(PARAMS, res[0])
        for attendu in ("SIMULATION (papier)", "Aucun ordre n'a été passé", "**Valeur de la poche**", "**Positions ouvertes (1)**",
                        "| A | systematique |", "**Ce qui a changé**", "Entrée simulée · A", "**À avoir en place avant l'ouverture du 08/12**",
                        "(TP1)", "**Indicateurs en R**", "**Face à l'indice**", "**Freins**", "run n° 2"):
            self.assertIn(attendu, r1)
        etat, res = derouler(etat, series, JOURS[1:4])
        r4 = po.rapport(PARAMS, res[-1])
        for attendu in ("**Trades clôturés**", "Position clôturée · A", "Aucune position.", "Rien à placer.", "séance du 10/12/2026"):
            self.assertIn(attendu, r4)
        for r in (r1, r4):
            self.assertNotIn("[[AGENT", r)
            for interdit in ("None", "nan", "inf", "{", "}"):
                self.assertNotIn(interdit, r)
        self.assertIn("Stop relevé", po.rapport(PARAMS, res[0]))
        self.assertRegex(po.rapport(PARAMS, res[0]), r"Stop relevé · A : 83,22 → 8\d,\d\d")

    def test_rapport_lecture_statistique(self):
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS), COLLECTE)
        self.assertIn("0 trade(s) clos sur 40", po.rapport(PARAMS, res))
        etat = copy.deepcopy(res["etat"])
        c = etat["compteurs"]
        c.update({"n": 45, "gagnants": 25, "perdants": 20, "somme_r": 4.0, "somme_r2": 60.0, "gains_r": 40.0, "pertes_r": 36.0})
        res2 = po.evaluer(PARAMS, po.sceller(etat), COLLECTE)
        self.assertIn("moins de 2 erreurs-types de zéro", po.rapport(PARAMS, res2))
        c.update({"somme_r": 40.0, "somme_r2": 90.0})
        res3 = po.evaluer(PARAMS, po.sceller(etat), COLLECTE)
        self.assertNotIn("moins de 2 erreurs-types", po.rapport(PARAMS, res3))
        self.assertNotIn("sur 40 nécessaires", po.rapport(PARAMS, res3))

    def test_rapport_blocage(self):
        etat = etat_a_fin(PROP_A)
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], scenario(LIGNES_CYCLE)))
        r = po.rapport(PARAMS, res)
        for attendu in ("mode BLOQUE_DONNEES", "**Séance non traitée : données douteuses.**", "  - A : CLOTURE_NON_RECOUPEE",
                        "Séance non traitée (données)", "ACHAT A (systematique)"):
            self.assertIn(attendu, r)

    def test_notifications(self):
        series, etat = scenario(LIGNES_CYCLE), etat_a_fin(PROP_A)
        textes = []
        for d in JOURS[:4]:
            res = po.evaluer(PARAMS, etat, collecte_a(d, series, tenus=("A",)))
            etat = res["etat"]
            n = po.composer_notifications(res)
            self.assertEqual([x["id"] for x in n], [e["id"] for e in res["a_envoyer"]])
            textes += n
        self.assertEqual(len(textes), 2)                                                       # entrée simulée, clôture
        for t in textes:
            self.assertLess(len(t["push"]), 200)
            self.assertTrue(t["push"].startswith(f"[{t['id']}] PO A"))
            self.assertNotIn("€", t["push"])                                                  # aucun montant sur l'écran verrouillé
            self.assertNotIn("[[AGENT", t["message"])
            self.assertIn("Aucun ordre n'a été passé", t["message"])
        self.assertIn("achat simulé exécuté", textes[0]["push"])
        self.assertIn("€", textes[0]["message"])
        self.assertIn("position clôturée", textes[1]["push"])
        self.assertRegex(textes[1]["push"], r"\+1,\d\d R")

    def test_push_tronque_a_moins_de_200_caracteres(self):
        ev = po._evenement("2026-12-07", "ENTREE_EXECUTEE", "X" * 300, "d", {"jambe": "systematique"}, "2026-12-07T17:00:00+00:00")
        n = po.composer_notifications({"a_envoyer": [ev], "mode": {"seance_cible": "2026-12-07"}})
        self.assertEqual(len(n[0]["push"]), 199)
        self.assertTrue(n[0]["push"].startswith(f"[{ev['id']}] PO XXX"))

    def test_notification_de_chaque_type(self):
        c = "2026-12-07T17:00:00+00:00"
        e = lambda t, **kw: po._evenement("2026-12-07", t, kw.pop("cle", "A"), kw.pop("detail", "x"), kw.pop("donnees", {}), c)
        cas = {"ENTREE_EXECUTEE": e("ENTREE_EXECUTEE", donnees={"jambe": "systematique", "unites": 5, "prix": 10.0, "stop": 9.0, "tp1": 12.0, "risque_eur": 5.0}),
               "ENTREE_ANNULEE": e("ENTREE_ANNULEE", detail="ANNULEE_ECART"), "SORTIE_PLANIFIEE": e("SORTIE_PLANIFIEE", detail="SORTIE_TEMPS"),
               "POSITION_CLOTUREE": e("POSITION_CLOTUREE", donnees={"R_net": -1.1, "raison": "STOP", "date_entree": "2026-12-01", "entree": 10.0,
                                                                    "sortie_moy": 9.0, "sessions": 4, "pnl_eur": -5.0}),
               "DISJONCTEUR_RISQUE_DIVISE": e("DISJONCTEUR_RISQUE_DIVISE", cle=""), "DISJONCTEUR_GEL": e("DISJONCTEUR_GEL", cle=""),
               "JAMBE_SUSPENDUE": e("JAMBE_SUSPENDUE", cle=""), "ARRET_POCHE": e("ARRET_POCHE", cle=""),
               "DONNEE_BLOQUANTE": e("DONNEE_BLOQUANTE", cle="", donnees={"blocages": [{"cle": "A", "motifs": ["BARRE_ABSENTE"], "detail": "d"}]}),
               "RATTRAPAGE_TROP_LONG": e("RATTRAPAGE_TROP_LONG", cle=""), "REVUE_12_MOIS": e("REVUE_12_MOIS", cle="")}
        self.assertEqual(set(cas), po.EVENEMENTS_NOTIFIES)                                      # chaque type notifié a son texte
        for type_, ev in cas.items():
            self.assertTrue(ev["notifier"], type_)
            push, message = po._texte_notification(ev)
            self.assertLess(len(f"[{ev['id']}] " + push), 200, type_)
            self.assertNotIn("€", push, type_)
            self.assertNotIn("None", push + message, type_)
            self.assertTrue(message.startswith("**PO · "), type_)
        for t in ("TP1_ATTEINT", "STOP_RELEVE", "STOP_TOUCHE", "SORTIE_EXECUTEE", "ENTREE_NON_EXECUTEE", "PROPOSITION_EXPIREE", "DISJONCTEUR_NORMAL"):
            self.assertFalse(e(t)["notifier"], t)


class TestEnregistrement(unittest.TestCase):
    def test_proposition_valide_retenue(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        res = po.enregistrer(PARAMS, etat, COLLECTE, proposition())
        self.assertTrue(res["validation"]["valide"])
        self.assertEqual(res["enregistree"]["id"], res["validation"]["id"])
        self.assertEqual(list(res["etat"]["propositions"]), [res["validation"]["id"]])
        self.assertEqual((res["etat"]["run_seq"], res["etat_modifie"]), (1, True))
        self.assertEqual(res["sauvegardes"], [etat])
        self.assertTrue(po.verifier_etat(res["etat"])["ok"])
        self.assertEqual(etat["propositions"], {})                                             # l'entrée n'est pas modifiée
        again = po.enregistrer(PARAMS, res["etat"], COLLECTE, proposition())                  # même proposition : même identifiant, pas de doublon
        self.assertEqual(list(again["etat"]["propositions"]), list(res["etat"]["propositions"]))

    def test_proposition_rejetee_laisse_l_etat_intact(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        res = po.enregistrer(PARAMS, etat, COLLECTE, proposition(these=""), [etat])
        self.assertFalse(res["validation"]["valide"])
        self.assertEqual((res["enregistree"], res["etat_modifie"], res["etat"]), (None, False, etat))
        self.assertEqual(res["sauvegardes"], [etat])

    def test_etat_en_retard_refuse(self):
        res = po.enregistrer(PARAMS, po.etat_vide(PARAMS, seance=dt.date(2026, 12, 3)), COLLECTE, proposition())
        self.assertEqual([r["code"] for r in res["validation"]["rejets"]], ["ETAT_NON_A_JOUR"])
        self.assertIsNone(res["enregistree"])

    def test_etat_illisible(self):
        casse = copy.deepcopy(po.etat_vide(PARAMS, seance=FIN))
        casse["capital"]["cash"] = 1.0
        with self.assertRaises(po.ErreurEtat):
            po.enregistrer(PARAMS, casse, COLLECTE, proposition())
        res = po.enregistrer(PARAMS, casse, COLLECTE, proposition(), [po.etat_vide(PARAMS, seance=FIN)])
        self.assertEqual((res["origine_etat"], res["enregistree"] is not None), ("SAUVEGARDE_1", True))

    def test_les_limites_comptent_les_propositions_enregistrees(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        r1 = po.enregistrer(PARAMS, etat, COLLECTE, proposition())
        e2 = proposition(cle="E", entree=round(derniere_cloture(SER_E), 2), stop=bas(0.9 * derniere_cloture(SER_E)))
        r2 = po.enregistrer(PARAMS, r1["etat"], COLLECTE, e2)
        self.assertEqual(len(r2["etat"]["propositions"]) if r2["enregistree"] else len(r1["etat"]["propositions"]), len(r2["etat"]["propositions"]))
        pas_deux = po.enregistrer(PARAMS, r1["etat"], COLLECTE, proposition(cle="B"))
        self.assertIn("SETUP_NON_VALIDE", [r["code"] for r in pas_deux["validation"]["rejets"]])


class TestDecisions(unittest.TestCase):
    def decider(self, etat, type_, **kw):
        return po.decider(PARAMS, etat, {"type": type_, "date": "2026-12-04", **kw})

    def test_versement_et_retrait(self):
        etat = etat_neuf()
        r = self.decider(etat, "VERSEMENT", montant="500", motif="apport mensuel")
        e = r["etat"]
        self.assertEqual((e["capital"]["cash"], e["capital"]["hwm"], e["capital"]["verse_total"]), (10500.0, 10500.0, 500.0))
        self.assertEqual((e["run_seq"], r["etat_modifie"], r["sauvegardes"]), (1, True, [etat]))
        self.assertEqual(e["revues"][-1], {"date": "2026-12-04", "type": "VERSEMENT", "motif": "500.00 EUR : apport mensuel"})
        self.assertEqual(po.drawdown_poche(e), 0.0)
        self.assertEqual(self.decider(e, "RETRAIT", montant=200.0)["etat"]["capital"]["verse_total"], 300.0)
        self.assertTrue(po.verifier_etat(e)["ok"])
        for mauvais in (0, -5, "abc", None, float("nan")):
            with self.assertRaises(ValueError):
                self.decider(etat, "VERSEMENT", montant=mauvais)
        with self.assertRaises(ValueError):
            self.decider(etat, "RETRAIT", montant=10001)                                      # plus que le cash

    def test_decision_refusee_ne_modifie_rien(self):
        etat = po.sceller(etat_a_fin(PROP_A))
        copie = copy.deepcopy(etat)
        refus = [("LEVER_GEL", {"motif": "m"}), ("LEVER_SUSPENSION", {"motif": "m"}), ("LEVER_ARRET", {"motif": "m"}),
                 ("ABANDON_PROPOSITION", {"id": "inconnue", "motif": "m"}), ("ABANDON_PROPOSITION", {"motif": "m"}),
                 ("SORTIE_PLANIFIEE", {"id": "inconnue", "motif": "m"}), ("VIOLATION", {}), ("VIOLATION", {"code": "  "}),
                 ("N_IMPORTE_QUOI", {})]
        for type_, kw in refus:
            with self.assertRaises(ValueError, msg=type_):
                self.decider(etat, type_, **kw)
        with self.assertRaises(ValueError):
            po.decider(PARAMS, etat, {"type": "VERSEMENT", "date": "pas une date", "montant": 1})
        with self.assertRaises(ValueError):
            po.decider(PARAMS, etat, {"type": "VERSEMENT", "montant": 1})
        pid = next(iter(etat["propositions"]))
        with self.assertRaises(ValueError):
            self.decider(etat, "ABANDON_PROPOSITION", id=pid)                                 # motif obligatoire
        self.assertEqual(etat, copie)

    def test_abandon_d_une_proposition(self):
        etat = etat_a_fin(PROP_A)
        pid = next(iter(etat["propositions"]))
        r = self.decider(etat, "ABANDON_PROPOSITION", id=pid, motif="ordre non placé")
        self.assertEqual(r["etat"]["propositions"], {})
        self.assertEqual(r["etat"]["revues"][-1]["type"], "ABANDON_PROPOSITION")
        self.assertIn("retirer l'ordre d'achat", r["effets"][0])

    def test_sorties_planifiees(self):
        etat = avec_positions(po.etat_vide(PARAMS, seance=FIN), position("A", theme="industrie"))
        r = self.decider(etat, "SORTIE_PLANIFIEE", id="PO-A", raison="DECISION_UTILISATEUR", motif="besoin de liquidités")
        self.assertEqual(r["etat"]["positions"]["PO-A"]["ordre_sortie"], {"raison": "DECISION_UTILISATEUR", "depuis": "2026-12-04"})
        self.assertEqual(r["etat"]["revues"][-1]["type"], "SORTIE_PLANIFIEE")
        for kw in ({"id": "PO-A", "motif": "m", "raison": "AUTRE"}, {"id": "PO-A", "raison": "REVUE"}):
            with self.assertRaises(ValueError):
                self.decider(etat, "SORTIE_PLANIFIEE", **kw)
        with self.assertRaises(ValueError):
            self.decider(r["etat"], "SORTIE_PLANIFIEE", id="PO-A", raison="REVUE", motif="m")      # déjà planifiée
        self.assertEqual(self.decider(etat, "SORTIE_PLANIFIEE", id="PO-A", motif="m")["etat"]["positions"]["PO-A"]["ordre_sortie"]["raison"],
                         "DECISION_UTILISATEUR")

    def test_deux_violations_arretent_la_poche_et_annulent_les_propositions(self):
        etat = etat_a_fin(PROP_A)
        r1 = self.decider(etat, "VIOLATION", code="ORDRE_SANS_STOP", detail="achat sans stop natif")
        self.assertFalse(r1["etat"]["arret"]["actif"])
        self.assertEqual(len(r1["etat"]["propositions"]), 1)
        r2 = self.decider(r1["etat"], "VIOLATION", code="TAILLE_HORS_PLAN")
        self.assertTrue(r2["etat"]["arret"]["actif"])
        self.assertEqual(r2["etat"]["propositions"], {})
        self.assertTrue(any("ARRÊT" in x for x in r2["effets"]))
        self.assertTrue(any("annulée" in x and "arrêt de la poche" in x for x in r2["effets"]))
        r3 = self.decider(r2["etat"], "LEVER_ARRET", motif="revue faite")
        self.assertFalse(r3["etat"]["arret"]["actif"])
        self.assertEqual(r3["etat"]["revues"][-1]["type"], "LEVEE_ARRET")

    def test_levee_de_suspension(self):
        etat = po.etat_vide(PARAMS)
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -6.0
        po.maj_garde_fous(etat, PARAMS, "2026-12-03")
        r = self.decider(po.sceller(etat), "LEVER_SUSPENSION", motif="revue faite")
        self.assertEqual(r["etat"]["suspensions"]["discretionnaire"], {"active": False, "depuis": None, "r_ref": -6.0})

    def test_etat_illisible_et_sauvegarde(self):
        casse = copy.deepcopy(etat_neuf())
        casse["capital"]["cash"] = 1.0
        with self.assertRaises(po.ErreurEtat):
            self.decider(casse, "VERSEMENT", montant=1)
        r = po.decider(PARAMS, casse, {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1}, [etat_neuf()])
        self.assertEqual((r["origine_etat"], r["etat"]["capital"]["cash"]), ("SAUVEGARDE_1", 10001.0))


class TestSimulationAleatoire(unittest.TestCase):
    """Marches aléatoires à graines fixes : l'état reste cohérent à chaque séance, quoi qu'il arrive."""

    def proposer(self, etat, res, d, series, rng):
        """Proposition discrétionnaire du soir sur une valeur libre, à partir des mesures du scan (le code dimensionne)."""
        faites = 0
        for cle in ("A", "E"):
            if rng.random() > 0.5 or any(x["cle"] == cle for x in list(etat["positions"].values()) + list(etat["propositions"].values())):
                continue
            v = res["scan"]["verdicts"][cle]
            if not v["stop_suggere"]:
                continue
            tenus = tuple(sorted({x["cle"] for x in etat["positions"].values()} | {x["cle"] for x in etat["propositions"].values()} | {cle}))
            prop = {"cle": cle, "jambe": "discretionnaire", "entree": round(v["entree_ref"], 2), "stop": bas(v["stop_suggere"]),
                    "conviction": 0.8, "sources": ["synthétique"], "invalidation": "clôture sous le stop",
                    "these": "marche aléatoire", "contre_these": "marche aléatoire"}
            r = po.enregistrer(PARAMS, etat, collecte_a(d, series, tenus=tenus), prop)
            if r["enregistree"]:
                etat, faites = r["etat"], faites + 1
        return etat, faites

    def invariants(self, etat):
        self.assertEqual(po.verifier_etat(etat), {"ok": True, "erreurs": []})
        self.assertGreaterEqual(etat["capital"]["cash"], -1e-6)                                # jamais de levier
        self.assertAlmostEqual(po.equity(etat), valeur_attendue(etat), delta=0.05)
        self.assertLessEqual(len(etat["positions"]), PARAMS["risque"]["max_lignes"])
        for x in etat["positions"].values():
            self.assertLess(x["stop"], x["dernier_cours"])
            self.assertGreaterEqual(x["stop"], x["stop_initial"])
            self.assertTrue(1 <= x["unites"] <= x["unites_init"])
        self.assertEqual(etat["compteurs"]["n"], etat["compteurs"]["gagnants"] + etat["compteurs"]["perdants"]
                         + sum(1 for t in etat["journal"] if t["R_net"] == 0))

    def test_invariants_et_rattrapage_sur_marches_aleatoires(self):
        trades, enregistrees, rattrapes = 0, 0, 0
        for graine in (1, 2, 3, 4):
            rng, n = random.Random(graine), 45
            series = {"A": prolonger_marche(SER_A, n, 0.0005, 0.016, graine), "E": prolonger_marche(SER_E, n, 0.0, 0.014, graine + 10),
                      "B": SER_B, "C": SER_C, "D": SER_D, "IDX": prolonger_indice(IDX, n)}
            etat, jours, instantane = po.etat_vide(PARAMS, seance=FIN), apres_fin(n), None
            for i, d in enumerate(jours):
                tenus = tuple(sorted({x["cle"] for x in etat["positions"].values()} | {x["cle"] for x in etat["propositions"].values()}))
                col = collecte_a(d, series, tenus=tenus)
                res = po.evaluer(PARAMS, etat, col)
                self.assertEqual(res["mode"]["mode"], "OFFICIEL")
                etat = res["etat"]
                self.invariants(etat)
                controle = po.evaluer(PARAMS, etat, col)                                       # rejouer la même séance ne change rien
                self.assertEqual((controle["mode"]["mode"], controle["etat_modifie"], controle["etat"]), ("CONTROLE", False, etat))
                if instantane is None and i >= 8 and (etat["positions"] or etat["propositions"]):
                    instantane = (copy.deepcopy(etat), i)                                      # point de départ du test de rattrapage
                if i < n - 12 and instantane is None or i < 12:
                    etat, f = self.proposer(etat, res, d, series, rng)
                    enregistrees += f
            trades += len(etat["journal"]) + len(etat["positions"])
            if instantane:
                depart, i0 = instantane
                quotidien, _ = derouler(depart, series, jours[i0 + 1:i0 + 11], tenus=("A", "E"))
                res = po.evaluer(PARAMS, depart, collecte_a(jours[i0 + 10], series, tenus=("A", "E")))
                self.assertEqual(sans_bruit(res["etat"]), sans_bruit(quotidien), graine)
                rattrapes += 1
        self.assertGreaterEqual(enregistrees, 3)
        self.assertGreaterEqual(trades, 2)
        self.assertGreaterEqual(rattrapes, 1)


class TestCommandesPhase2(_AideCommandes, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.series = scenario(LIGNES_CYCLE)
        self.sortie = os.path.join(self.d, "sortie")
        self.etat = os.path.join(self.sortie, "etat_poche.json")

    def collecte_du(self, d, **kw):
        chemin = os.path.join(self.d, f"collecte_{d.isoformat()}.json")
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(collecte_a(d, self.series, **kw), f)
        return chemin

    def initial(self):
        code, out = self.lancer("etat-initial", *self.communs(etat=False), "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["derniere_seance"], "2026-12-04")

    def enregistrer(self):
        code, out = self.lancer("enregistrer-proposition", *self.communs(), "--collecte", self.collecte, "--proposition", self.prop,
                                "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        r = json.loads(out)
        self.assertEqual((r["valide"], r["enregistree"], r["etat_modifie"]), (True, True, True))
        return r

    def evaluer(self, d, attendu=0, **kw):
        code, out = self.lancer("evaluer", *self.communs(), "--collecte", self.collecte_du(d, **kw), "--sortie", self.sortie)
        self.assertEqual(code, attendu, out)
        return json.loads(out)

    def test_chaine_quotidienne_complete(self):
        self.initial()
        self.assertTrue(lire(self.etat, "ascii").isascii())
        self.enregistrer()
        r = self.evaluer(JOURS[0], tenus=("A",))
        self.assertEqual((r["mode"], r["seances_traitees"], r["positions"], r["propositions"], r["a_envoyer"]), ("OFFICIEL", ["2026-12-07"], 1, 0, 1))
        for nom in ("etat_poche.json", "sauvegardes_poche.json", "resultat_poche.json", "notifications_poche.json", "kpi.json", "ordres.json",
                    "scan.json", "rapport_poche.md"):
            self.assertTrue(os.path.exists(os.path.join(self.sortie, nom)), nom)
        self.assertTrue(lire(self.etat, "ascii").isascii())
        self.assertTrue(lire(os.path.join(self.sortie, "sauvegardes_poche.json"), "ascii").isascii())
        notifs = lire_json(os.path.join(self.sortie, "notifications_poche.json"))
        self.assertEqual(len(notifs), 1)
        self.assertIn("achat simulé exécuté", notifs[0]["push"])
        self.assertIn("Entrée simulée", lire(os.path.join(self.sortie, "rapport_poche.md")))
        self.assertEqual(lire_json(os.path.join(self.sortie, "ordres.json"))["positions"][0]["cle"], "A")
        self.assertEqual(lire_json(os.path.join(self.sortie, "kpi.json"))["valeur"]["investi_pct"] > 0, True)
        code, out = self.lancer("verifier-etat", "--etat", self.etat, "--coeur", CHEMIN_COEUR)
        self.assertEqual(code, 0, out)
        # séance déjà traitée : contrôle, état identique
        avant = lire(self.etat, "ascii")
        r = self.evaluer(JOURS[0], tenus=("A",))
        self.assertEqual((r["mode"], r["etat_modifie"], r["a_envoyer"]), ("CONTROLE", False, 0))
        self.assertEqual(lire(self.etat, "ascii"), avant)
        # rattrapage de trois séances d'un coup
        r = self.evaluer(JOURS[3], tenus=("A",))
        self.assertEqual((r["mode"], r["seances_traitees"], r["positions"]), ("RATTRAPAGE", ["2026-12-08", "2026-12-09", "2026-12-10"], 0))
        self.assertEqual(lire_json(os.path.join(self.sortie, "kpi.json"))["global"]["n"], 1)

    def test_donnees_bloquantes_code_6(self):
        self.initial()
        self.enregistrer()
        r = self.evaluer(JOURS[0], attendu=6)                                       # aucune clôture recoupée pour la ligne à exécuter
        self.assertEqual((r["mode"], r["etat_modifie"], r["a_envoyer"], r["candidats"]), ("BLOQUE_DONNEES", True, 1, []))
        self.assertIn("Séance non traitée", lire(os.path.join(self.sortie, "rapport_poche.md")))
        self.assertEqual(lire_json(self.etat, "ascii")["derniere_seance"], "2026-12-04")
        r = self.evaluer(JOURS[0], tenus=("A",))                                    # données corrigées : la séance est traitée
        self.assertEqual((r["mode"], r["positions"]), ("OFFICIEL", 1))

    def test_etat_illisible_restaure_ou_refuse(self):
        self.initial()
        self.enregistrer()
        self.evaluer(JOURS[0], tenus=("A",))
        contenu = lire_json(self.etat, "ascii")
        contenu["capital"]["cash"] = 1.0
        with open(self.etat, "w", encoding="ascii") as f:
            f.write(C.texte_journal(contenu))
        sauvegardes = os.path.join(self.sortie, "sauvegardes_poche.json")
        code, out = self.lancer("evaluer", *self.communs(), "--collecte", self.collecte_du(JOURS[0], tenus=("A",)), "--sortie", self.sortie)
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out)["erreur"], "état refusé")
        code, out = self.lancer("evaluer", *self.communs(), "--sauvegardes", sauvegardes,
                                "--collecte", self.collecte_du(JOURS[0], tenus=("A",)), "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        r = json.loads(out)
        self.assertEqual((r["origine_etat"], r["mode"], r["positions"]), ("SAUVEGARDE_1", "OFFICIEL", 1))
        self.assertIn("restauré", lire(os.path.join(self.sortie, "rapport_poche.md")))

    def test_mode_reel_refuse_code_2(self):
        reel = {**PRIVES, "mode": "reel"}
        with open(self.params, "w", encoding="utf-8") as f:
            json.dump(reel, f)
        h = C.empreinte(reel)
        code, out = self.lancer("etat-initial", *self.communs(etat=False, empreinte_params=h), "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        code, out = self.lancer("evaluer", *self.communs(empreinte_params=h), "--collecte", self.collecte_du(JOURS[0]), "--sortie", self.sortie)
        self.assertEqual(code, 2)
        self.assertIn("reel", json.loads(out)["erreur"])
        self.assertFalse(os.path.exists(os.path.join(self.sortie, "rapport_poche.md")))

    def test_decisions(self):
        self.initial()
        code, out = self.lancer("decision", *self.communs(), "--type", "VERSEMENT", "--date", "2026-12-04", "--montant", "500",
                                "--motif", "apport", "--sortie", self.sortie)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["run_seq"], 1)
        self.assertEqual(lire_json(self.etat, "ascii")["capital"]["verse_total"], 500.0)
        self.assertEqual(lire_json(os.path.join(self.sortie, "decision.json"))["effets"][0][:9], "versement")
        code, out = self.lancer("decision", *self.communs(), "--type", "LEVER_GEL", "--date", "2026-12-04", "--motif", "x", "--sortie", self.sortie)
        self.assertEqual(code, 1)
        self.assertIn("aucun gel", json.loads(out)["refus"])
        self.assertEqual(lire_json(self.etat, "ascii")["run_seq"], 1)                  # refusée : l'état n'a pas bougé
        code, out = self.lancer("decision", *self.communs(), "--type", "VERSEMENT", "--date", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 1)                                                      # montant manquant
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = self.lancer("decision", *self.communs(), "--type", "INCONNUE", "--date", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(code, 2)                                                      # argparse refuse un type hors liste

    def test_sous_python_isole_chaine_complete(self):
        def py(*argv):
            return subprocess.run([sys.executable, "-I", CHEMIN_MODULE, *argv], cwd=self.d, capture_output=True, text=True, timeout=180)
        communs = ["--params", self.params, "--empreinte-params", self.h_params, "--empreinte-coeur", self.h_coeur]
        r = py("etat-initial", *communs, "--seance", "2026-12-04", "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = py("enregistrer-proposition", *communs, "--etat", self.etat, "--collecte", self.collecte, "--proposition", self.prop,
               "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = py("evaluer", *communs, "--etat", self.etat, "--collecte", self.collecte_du(JOURS[0], tenus=("A",)), "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["positions"], 1)
        r = py("evaluer", *communs, "--etat", self.etat, "--collecte", self.collecte_du(JOURS[1]), "--sortie", self.sortie)
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        r = py("decision", *communs, "--etat", self.etat, "--type", "VERSEMENT", "--date", "2026-12-08", "--montant", "100", "--sortie", self.sortie)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.d, "__pycache__")))
        self.assertTrue(lire(self.etat, "ascii").isascii())


class TestComplementsPhase2(unittest.TestCase):
    """Chemins de garde que le déroulé nominal n'atteint pas : refus d'état, rapports d'exception, données d'indice douteuses."""

    def refuse_etat(self, attendu, etat=None, **modifs):
        r = po.verifier_etat(reseller(etat or etat_neuf(), **modifs))
        self.assertFalse(r["ok"], modifs)
        self.assertTrue(any(attendu in x for x in r["erreurs"]), (attendu, r["erreurs"]))

    def test_etat_refuse_champ_par_champ(self):
        self.refuse_etat("capital : objet attendu", capital=5)
        self.refuse_etat("journal : liste attendue", journal=123)
        self.refuse_etat("capital.cash : nombre attendu", capital__cash="beaucoup")
        self.refuse_etat("capital.hwm : nombre attendu", capital__hwm=None)
        self.refuse_etat("levier non autorisé", capital__cash=-5.0)
        self.refuse_etat("suspensions.discretionnaire : champs", suspensions__discretionnaire={"active": False})
        self.refuse_etat("arret : champs", arret={"actif": False, "motifs": [], "depuis": None})
        self.refuse_etat("arret : champs", arret__base=None)
        self.refuse_etat("compteurs : champs manquants", compteurs={"n": 0})
        self.refuse_etat("disjoncteur.niveau inconnu", disjoncteur={"niveau": "SURCHAUFFE"})
        self.refuse_etat("stats : champs", stats={"dd_max": 0.0})
        self.refuse_etat("suivi : champs", suivi={"revue_12m_k": 0})
        self.refuse_etat("suivi : champs", suivi={"revue_12m_k": 0, "revues_12m": "aucune"})
        self.refuse_etat("historique : points", historique=[{"d": "2026-12-04"}])
        self.refuse_etat("journal : ", journal=[{}] * (po.JOURNAL_MAX + 1))
        self.refuse_etat("proposition PA-A : champs manquants", propositions={"PA-A": {"id": "PA-A"}})

    def test_position_refusee_champ_par_champ(self):
        bonne = position("A", entree=100.0, stop=95.0)
        self.assertTrue(po.verifier_etat(reseller(etat_neuf(), positions={"PO-A": bonne}))["ok"])
        self.refuse_etat("position PO-A : champs manquants", positions={"PO-A": {"id": "PO-A"}})
        self.refuse_etat("identifiant incohérent", positions={"PO-A": {**bonne, "id": "PO-X"}})
        for mauvaises in (0, -1, 1.5, True, "3"):
            self.refuse_etat("unités entières ≥ 1", positions={"PO-A": {**bonne, "unites": mauvaises}})
        self.refuse_etat("jambe inconnue", positions={"PO-A": {**bonne, "jambe": "speculative"}})
        for mauvais in (0, -2.0, None, "x"):
            self.refuse_etat("stop absent", positions={"PO-A": {**bonne, "stop": mauvais}})
        self.refuse_etat("stop abaissé sous le stop initial", positions={"PO-A": {**bonne, "stop": 90.0}})

    def test_parametres_refuses_champ_par_champ(self):
        cas = [({"schema": "autre"}, "schema"), ({"mode": "demain"}, "mode"), ({"univers": {**UNIVERS, "A": 5}}, "univers.A : objet attendu"),
               ({"risque": {"max_lignes": 2.5}}, "entier"), ({"signal": {"vix_max": 100}}, "signal.vix_max"),
               ({"signal": {"vix_max": 5}}, "signal.vix_max"), ({"capital_initial_eur": 0}, "capital_initial_eur"),
               ({"capital_initial_eur": True}, "capital_initial_eur")]
        for modif, attendu in cas:
            erreurs = po.valider_params(po.charger_params({**PRIVES, **modif}))
            self.assertTrue(any(attendu in e for e in erreurs), (modif, erreurs))
        self.assertEqual(po.valider_params(po.charger_params({**PRIVES, "signal": {"vix_max": 30}})), [])

    def test_utilitaires(self):
        self.assertEqual(po._date(dt.datetime(2026, 12, 4, 17, 30)), FIN)
        self.assertEqual(po._date("2026-12-04T17:00:00Z"), FIN)
        self.assertIsNone(po._flottant(True))
        self.assertIsNone(po._flottant("x"))
        self.assertEqual(po._flottant("2.5"), 2.5)

    def test_coeur_charge_a_la_demande_et_echec_sans_pollution(self):
        self.addCleanup(po.charger_coeur, CHEMIN_COEUR)
        po._COEUR = None
        self.assertEqual(po.coeur().VERSION, C.VERSION)                                  # chargé à côté du module
        with tempfile.TemporaryDirectory() as d:
            casse = os.path.join(d, "coeur.py")
            with open(casse, "w", encoding="utf-8") as f:
                f.write("raise RuntimeError('cœur cassé')\n")
            avant = sys.modules.pop("moteur_v3_coeur", None)
            self.addCleanup(lambda: sys.modules.__setitem__("moteur_v3_coeur", avant) if avant is not None else None)
            with self.assertRaises(po.ErreurCoeur):
                po.charger_coeur(casse)
            self.assertNotIn("moteur_v3_coeur", sys.modules)                             # rien de chargé à moitié
            self.assertEqual(po.coeur().VERSION, C.VERSION)                              # le cœur sain est resté en place

    def test_tp1_d_une_position_a_une_seule_unite(self):
        pos = position("Z", unites=1, tp1_unites=0, sessions=0)
        pos, ev, sorties = po.evaluer_barre(pos, barre("2026-12-07", 100, 112, 99, 111), 2.0, po.DEFAUTS_POCHE["sortie"])
        self.assertEqual(sorties, [])                                                  # rien à vendre : l'unique titre reste porté par le stop
        self.assertEqual((pos["tp1_pris"], pos["unites"]), (True, 1))
        self.assertIn("TP1_ATTEINT", [e["type"] for e in ev])
        self.assertGreaterEqual(pos["stop"], 100.0)

    def test_indice_a_donnee_douteuse_ni_point_ni_blocage(self):
        series = scenario(LIGNES_CYCLE, n_indice=10)
        idx = copy.deepcopy(series["IDX"])
        del idx["barres"][-5]                                                          # un trou récent dans l'indice
        series["IDX"] = idx
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS, seance=FIN), collecte_a(JOURS[9], series))
        self.assertEqual(res["mode"]["mode"], "RATTRAPAGE")                            # l'indice ne bloque pas la gestion des positions
        self.assertEqual((res["etat"]["historique"], res["indicateurs"]["performance"]["disponible"]), ([], False))
        self.assertEqual(res["scan"]["verdicts"]["A"]["verdict"], "NO_TRADE")
        self.assertIn("INDICE_ILLISIBLE", res["scan"]["verdicts"]["A"]["motifs"])

    def test_point_historique_idempotent(self):
        etat = po.etat_vide(PARAMS, seance=FIN)
        series = po.series_depuis_collecte(COLLECTE, PARAMS)
        self.assertTrue(po._point_historique(etat, PARAMS, series, FIN, force=True))
        self.assertFalse(po._point_historique(etat, PARAMS, series, FIN, force=True))           # même séance : pas de doublon
        self.assertFalse(po._point_historique(etat, PARAMS, series, FIN - dt.timedelta(days=7), force=True))
        self.assertFalse(po._point_historique(etat, PARAMS, series, FIN - dt.timedelta(days=1)))   # jeudi : pas une fin de semaine
        self.assertEqual([x["d"] for x in etat["historique"]], ["2026-12-04"])
        self.assertTrue(po._fin_de_semaine(FIN))
        self.assertFalse(po._fin_de_semaine(dt.date(2026, 12, 3)))
        self.assertTrue(po._fin_de_semaine(dt.date(2026, 12, 24)))                                 # veille de Noël férié... puis le 28 : semaine suivante
        self.assertIsNone(po._indice_a(series, PARAMS, None))

    def test_proposition_deja_gelee_n_est_jamais_executee(self):
        """Le gel s'impose avant l'ouverture : un ordre arrivé à échéance n'est pas simulé comme rempli."""
        etat = reseller(etat_a_fin(PROP_A), disjoncteur={"niveau": "GEL", "depuis": "2026-12-04"})
        res = po.evaluer(PARAMS, etat, collecte_a(JOURS[0], scenario(LIGNES_CYCLE), tenus=("A",)))
        self.assertEqual(types(res), ["ENTREE_ANNULEE"])
        self.assertEqual(res["evenements"][0]["detail"], "ANNULEE_FREIN_GEL_POCHE")
        self.assertEqual((res["etat"]["positions"], res["etat"]["propositions"], res["etat"]["capital"]["cash"]), ({}, {}, 10000.0))

    def test_chaque_motif_d_annulation_a_son_libelle(self):
        """Tout motif que le code peut produire a un texte français : le rapport n'affiche jamais un code brut."""
        produits = {"ANNULEE_EXPIREE", "ANNULEE_ECART", "ANNULEE_SOUS_STOP", "ANNULEE_FINANCEMENT"}
        produits |= {"ANNULEE_FREIN_" + r for r in ("ARRET_POCHE", "GEL_POCHE", "JAMBE_SUSPENDUE", "RISQUE_DIVISE")}
        self.assertEqual(produits, set(po.LIBELLES_MOTIFS))
        for code in produits:
            self.assertNotEqual(po._motif(code), code)
            self.assertNotIn("ANNULEE", po._motif(code))

    def test_incoherence_avec_les_parametres_refusee_partout(self):
        autre = {**PARAMS, "capital_initial_eur": 20000}
        with self.assertRaises(po.ErreurEtat):
            po.enregistrer(autre, po.etat_vide(PARAMS, seance=FIN), COLLECTE, proposition())
        with self.assertRaises(po.ErreurEtat):
            po.decider(autre, po.etat_vide(PARAMS), {"type": "VERSEMENT", "date": "2026-12-04", "montant": 1})

    def test_rapports_d_exception(self):
        res = po.evaluer(PARAMS, po.etat_vide(PARAMS, seance=dt.date(2026, 9, 1)), COLLECTE)
        r = po.rapport(PARAMS, res)
        for attendu in ("mode BLOQUE_RATTRAPAGE", "**Séance non traitée", "Vérifier positions et stops chez le courtier"):
            self.assertIn(attendu, r)
        etat = po.etat_vide(PARAMS, seance=FIN)
        etat["compteurs"]["par_jambe"]["discretionnaire"]["somme_r"] = -5.2
        po.maj_garde_fous(etat, PARAMS, FIN.isoformat())                                # arme la suspension comme le ferait une séance
        etat = avec_positions(etat, position("A", theme="industrie", ordre_sortie={"raison": "SORTIE_TEMPS", "depuis": "2026-12-04"}))
        res = po.evaluer(PARAMS, etat, COLLECTE)                                       # séance déjà traitée : contrôle
        self.assertEqual(res["mode"]["mode"], "CONTROLE")
        r = po.rapport(PARAMS, res)
        self.assertIn("**Jambe discrétionnaire suspendue**", r)
        self.assertIn("vendre tout à l'ouverture** (SORTIE_TEMPS)", r)
        self.assertIn("Contrôle : ", r)

    def test_texte_generique_des_evenements_non_notifies(self):
        for type_, libelle in (("STOP_TOUCHE", "stop touché"), ("TP1_ATTEINT", "objectif")):
            ev = po._evenement("2026-12-07", type_, "A", "en séance", {}, "2026-12-07T17:00:00+00:00")
            push, message = po._texte_notification(ev)
            self.assertTrue(push.startswith("PO : "), push)
            self.assertIn("en séance", message)
            self.assertFalse(ev["notifier"])

    def test_commande_selftest_en_processus(self):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie):
            code = po.main(["selftest"])
        self.addCleanup(po.charger_coeur, CHEMIN_COEUR)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(sortie.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
