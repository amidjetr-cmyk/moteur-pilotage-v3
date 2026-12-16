#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests publics de moteur_v3.py, sur données entièrement fictives.

Lancement : python3 -I test_synthetique.py
Mise à jour du golden master (après un écart voulu et vérifié) :
            MAJ_ATTENDUS=1 python3 -I test_synthetique.py

Les tests sur données réelles (test_moteur_v3.py, rejeux) restent privés.
"""
import copy
import json
import os
import sys
import unittest

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import moteur_v3 as m  # noqa: E402

ATTENDUS = os.path.join(ICI, "attendus")


# ════════════════════════════════════════════════════════════════════════════
# Données fictives
# ════════════════════════════════════════════════════════════════════════════

def mes(v, q="VALIDE", primaire=True):
    return {"valeur": v, "qualite": q,
            "sources": [{"type": "primaire" if primaire else "secondaire", "extraction": "extrait_textuel"}]}


def obs(cle, v, d, nom="src_a", type_="primaire", extraction="extrait_textuel"):
    return {"cle": cle, "valeur": v, "date_obs": d, "source_nom": nom, "source_type": type_,
            "extraction": extraction, "url": f"https://exemple.invalid/{nom}/{cle}"}


def obs2(cle, v, d):
    """Deux sources primaires concordantes."""
    return [obs(cle, v, d, "src_a"), obs(cle, v, d, "src_b")]


PARAMS = {
    "instruments": {
        "SPX": {"nature": "indice", "marche": "XNYS"},
        "EURUSD": {"nature": "change", "marche": "XNYS", "anteriorite_max_jours": 3},
        "ACME": {"nature": "action", "marche": "XNYS"},
        "US10Y": {"nature": "taux", "marche": "XNYS"},
        "BRENT": {"nature": "matiere", "marche": "XNYS"},
        "VIX": {"nature": "volatilite", "marche": "XNYS"},
    },
    "donnees_critiques": ["SPX", "EURUSD"],
    "lignes": {
        "ACME": {"isin": "XX0000000001", "type": "action", "emetteur": "Acme", "compte": "CTO",
                 "pru_eur": 80.0, "secteur": "tech", "pays": "US"},
        "FONDS": {"isin": "XX0000000002", "type": "etf", "expo": "MONDE", "compte": "PEA"},
    },
    "comptes_sans_lignes": {"LIVRET": {"type": "livret"}},
    "fiscalite": {"comptes_titres_ordinaires": ["CTO"], "tmi_foyer": 0.11},
    "liquidite": {"compte_matelas": "LIVRET", "matelas_cible": 5000.0, "reserve_fiscale": 1000.0,
                  "depenses_mensuelles": 2000.0},
    "expositions_fonds": {"MONDE": {"date": "2026-12-01", "emetteurs": {"Acme": 0.02, "Globex": 0.05},
                                    "pays": {"US": 0.7, "FR": 0.3}}},
    "themes": {"Tech": {"lignes": ["ACME"], "poche_cto": True, "definition": "fictif"}},
    "regles": {
        "R1": {"type": "seuil_poids", "libelle": "Acme", "ligne": "ACME", "instrument": "ACME",
               "mesure": "poids_r1", "seuil": 0.30, "rearmement": 0.28, "aggravation": 0.01,
               "cible_allegement": 0.25, "statut_validation": "VALIDE"},
        "R2": {"type": "tranches_drawdown", "libelle": "Renfort indice", "mesure": "dd_eur_spx",
               "compte_source": "LIVRET", "garde_date": "2026-01-01",
               "tranches": [{"id": "T1", "seuil": -0.10, "montant": 1000.0},
                            {"id": "T2", "seuil": -0.20, "montant": 1000.0}],
               "statut_validation": "VALIDE"},
        "R12": {"type": "rappels", "libelle": "Fiscalité", "rappels": ["2026-12-14", "2026-12-20"],
                "fiscal": True, "statut_validation": "VALIDE"},
        "R14": {"type": "plafond_consolide", "libelle": "Émetteur", "seuil": 0.30, "rearmement": 0.28,
                "statut_validation": "VALIDE"},
    },
}


def params():
    return copy.deepcopy(PARAMS)


def finary():
    return {
        "fa_total": 50000.0, "brut": 50000.0, "horodatage": "2026-12-14T20:00:00+00:00",
        "comptes": [
            {"nom": "CTO", "alias": "CTO", "type": "investment", "valeur": 15000.0,
             "derniere_synchro_reussie": "2026-12-14T20:00:00+00:00"},
            {"nom": "PEA", "alias": "PEA", "type": "investment", "valeur": 28000.0,
             "derniere_synchro_reussie": "2026-12-14T20:00:00+00:00"},
            {"nom": "LIVRET", "alias": "LIVRET", "type": "savings", "valeur": 7000.0,
             "derniere_synchro_reussie": "2026-12-14T20:00:00+00:00"},
        ],
        "lignes": [
            {"compte": "CTO", "isin": "XX0000000001", "valeur_eur": 15000.0, "quantite": 100},
            {"compte": "PEA", "isin": "XX0000000002", "valeur_eur": 28000.0, "quantite": 200},
        ],
    }


HWM = 7000.0
FX = 1.10


def etat_initial(derniere="2026-12-11"):
    e = m.etat_vide()
    e["derniere_seance_officielle"] = derniere
    e["marche"] = {
        "SPX": {"hwm_usd": {"valeur": HWM, "date": "2026-10-01", "complet": True, "init_verifie": True},
                "hwm_eur": {"valeur": HWM / FX, "date": "2026-10-01", "complet": False},
                "clotures": [{"date": derniere, "v": 6900.0}]},
        "EURUSD": {"fixings": {"2026-10-01": FX}},
        "ACME": {"clotures": [{"date": derniere, "v": 158.0}]},
    }
    e["patrimoine"] = {"fa_total": 50000.0, "soldes": {"LIVRET": 7000.0}}
    e["regime"] = {"reference": {"us10y": 4.0, "brent": 70.0, "vix": 15.0, "date": "2026-06-01"},
                   "dernier": {"us10y": 4.1, "brent": 72.0, "vix": 16.0, "date": derniere}}
    return m.sceller(e)


def observations(seance, dd_spx=-0.05, acme=160.0, vix=17.0):
    return (obs2("SPX", round(HWM * (1 + dd_spx), 2), seance) + [obs("EURUSD", FX, seance, "BCE")]
            + obs2("ACME", acme, seance) + obs2("US10Y", 4.15, seance) + obs2("BRENT", 73.0, seance)
            + obs2("VIX", vix, seance))


def collecte(maintenant, seance, **kw):
    c = {"run": {"maintenant": maintenant, "run_id": "test"}, "finary": finary(),
         "observations": observations(seance, **{k: kw.pop(k) for k in ("dd_spx", "acme", "vix") if k in kw}),
         "faits": {}, "confirmations": {}}
    c.update(kw)
    return c


MARDI = "2026-12-15T03:00:00+00:00"     # séance cible : lundi 14/12/2026
LUNDI = "2026-12-14T22:00:00+00:00"     # séance cible : lundi 14/12/2026, exécution hebdomadaire (Paris lundi)


# ════════════════════════════════════════════════════════════════════════════
# Calendrier
# ════════════════════════════════════════════════════════════════════════════

class Calendrier(unittest.TestCase):
    def test_officiel(self):
        r = m.determiner_mode(MARDI, "2026-12-11")
        self.assertEqual((r["mode"], r["seance_cible"], r["seances_a_traiter"]), ("OFFICIEL", "2026-12-14", ["2026-12-14"]))
        self.assertFalse(r["hebdomadaire"])

    def test_rattrapage(self):
        r = m.determiner_mode(MARDI, "2026-12-10")
        self.assertEqual(r["mode"], "RATTRAPAGE")
        self.assertEqual(r["seances_a_traiter"], ["2026-12-11", "2026-12-14"])

    def test_controle(self):
        self.assertEqual(m.determiner_mode(MARDI, "2026-12-14")["mode"], "CONTROLE")

    def test_allege_jour_ferie_us(self):
        r = m.determiner_mode("2026-11-26T12:00:00+00:00", "2026-11-25")   # Thanksgiving
        self.assertEqual(r["mode"], "ALLEGE")
        self.assertTrue(r["jour_ferie_us"])

    def test_hebdomadaire_lundi(self):
        self.assertTrue(m.determiner_mode(LUNDI, "2026-12-11")["hebdomadaire"])


# ════════════════════════════════════════════════════════════════════════════
# Qualité des données
# ════════════════════════════════════════════════════════════════════════════

class Qualite(unittest.TestCase):
    D = "2026-12-14"

    def test_valide(self):
        r = m.valider_observations([obs("X", 100, self.D, "a"), obs("X", 100.05, self.D, "b")], "X", self.D, "indice")
        self.assertEqual((r["qualite"], r["valeur"]), ("VALIDE", 100))

    def test_divergente(self):
        r = m.valider_observations([obs("X", 100, self.D, "a"), obs("X", 102, self.D, "b")], "X", self.D, "indice")
        self.assertEqual(r["qualite"], "DIVERGENTE")

    def test_rejetee_mauvaise_date(self):
        r = m.valider_observations([obs("X", 100, "2026-12-11")], "X", self.D, "indice")
        self.assertEqual(r["qualite"], "REJETEE")

    def test_manquante(self):
        self.assertEqual(m.valider_observations([], "X", self.D, "indice")["qualite"], "MANQUANTE")

    def test_probable_et_douteuse(self):
        self.assertEqual(m.valider_observations([obs("X", 100, self.D)], "X", self.D, "indice")["qualite"], "PROBABLE")
        r = m.valider_observations([obs("X", 100, self.D, type_="secondaire", extraction="resume_modele")], "X", self.D, "indice")
        self.assertEqual(r["qualite"], "DOUTEUSE")

    def test_deux_resumes_du_modele_ne_valident_pas(self):
        """D9 : deux résumés concordants restent DOUTEUSE ; un extrait textuel suffit à valider."""
        def res(*sources):
            obs_ = [obs("X", v, self.D, nom, type_=t, extraction=e) for nom, t, e, v in sources]
            r = m.valider_observations(obs_, "X", self.D, "indice")
            return r["qualite"], m.qualite_suffit_pour_transition(r)
        R, T = "resume_modele", "extrait_textuel"
        self.assertEqual(res(("a", "secondaire", R, 100), ("b", "secondaire", R, 100.05)), ("DOUTEUSE", False))
        self.assertEqual(res(("a", "primaire", R, 100), ("b", "secondaire", R, 100.05)), ("DOUTEUSE", False))
        self.assertEqual(res(("a", "secondaire", R, 100), ("b", "secondaire", T, 100.05)), ("VALIDE", True))
        self.assertEqual(res(("a", "secondaire", T, 100), ("b", "secondaire", T, 100.05)), ("VALIDE", True))
        self.assertEqual(res(("a", "secondaire", R, 100), ("b", "secondaire", R, 102)), ("DIVERGENTE", False))

    def test_recoupement_insuffisant(self):
        r = m.valider_observations([obs("X", 100, self.D)], "X", self.D, "indice", exigences={"sources_min": 2})
        self.assertIn("recoupement_insuffisant", r)
        self.assertFalse(m.qualite_suffit_pour_transition(r))

    def test_variation_hors_bornes(self):
        r = m.valider_observations([obs("X", 120, self.D)], "X", self.D, "indice", precedent=100)
        self.assertEqual(r["qualite"], "DOUTEUSE")

    def test_transition_mesure_composee(self):
        self.assertTrue(m.qualite_suffit_pour_transition({"composantes": [mes(1), mes(1, "PROBABLE")]}))
        self.assertFalse(m.qualite_suffit_pour_transition({"composantes": [mes(1), mes(1, "PROBABLE", primaire=False)]}))


# ════════════════════════════════════════════════════════════════════════════
# Évaluateurs de règles
# ════════════════════════════════════════════════════════════════════════════

def ctx(**kw):
    c = {"seance": "2026-12-14", "mesures": {}, "faits": {}, "confirmations": {}}
    c.update(kw)
    return c


def types_evts(r):
    return [e["type"] for e in r["evenements"]]


class SeuilPoids(unittest.TestCase):
    P = {"mesure": "w", "instrument": "ACME", "seuil": 0.05, "rearmement": 0.045, "aggravation": 0.005}

    def test_declenchement(self):
        r = m.eval_seuil_poids("R1", self.P, {}, ctx(mesures={"w": mes(0.051)}))
        self.assertEqual((r["etat"], types_evts(r), r["dernier_notifie"]), ("DECLENCHEE", ["DECLENCHEE"], 0.051))

    def test_qualite_insuffisante(self):
        r = m.eval_seuil_poids("R1", self.P, {}, ctx(mesures={"w": mes(0.051, "DOUTEUSE")}))
        self.assertEqual((r["etat"], types_evts(r)), ("ARMEE", []))
        self.assertTrue(r["verifications"])

    def test_aggravation(self):
        r = m.eval_seuil_poids("R1", self.P, {"etat": "DECLENCHEE", "dernier_notifie": 0.051}, ctx(mesures={"w": mes(0.057)}))
        self.assertEqual(types_evts(r), ["AGGRAVATION"])

    def test_rearmement(self):
        r = m.eval_seuil_poids("R1", self.P, {"etat": "DECLENCHEE"}, ctx(mesures={"w": mes(0.04)}))
        self.assertEqual(r["etat"], "ARMEE")

    def test_non_evaluee(self):
        r = m.eval_seuil_poids("R1", self.P, {"etat": "DECLENCHEE"}, ctx())
        self.assertFalse(r["evaluee"])
        self.assertEqual(r["etat"], "DECLENCHEE")


class Tranches(unittest.TestCase):
    P = {"mesure": "dd", "garde_date": "2026-12-01", "compte_source": "LIVRET",
         "tranches": [{"id": "T1", "seuil": -0.10, "montant": 1000.0}, {"id": "T2", "seuil": -0.20, "montant": 1000.0}]}

    def ev(self, dd, st=None, **kw):
        return m.eval_tranches("R2", self.P, st or {}, ctx(mesures={"dd": mes(dd)}, **kw))

    def test_eligible(self):
        r = self.ev(-0.12)
        self.assertEqual(r["etat"], "ELIGIBLE/ARMEE")
        self.assertEqual(types_evts(r), ["ELIGIBLE"])

    def test_gel_avant_garde_notifie_une_fois(self):
        r = self.ev(-0.12, seance="2026-11-20")
        self.assertEqual((r["tranches"][0]["etat"], types_evts(r)), ("TOUCHEE_GELEE", ["TOUCHE_GELE"]))
        r2 = self.ev(-0.12, {"tranches": r["tranches"]}, seance="2026-11-23")
        self.assertEqual((r2["tranches"][0]["etat"], types_evts(r2)), ("TOUCHEE_GELEE", []))
        r3 = self.ev(-0.12, {"tranches": r["tranches"]})
        self.assertEqual((r3["tranches"][0]["etat"], types_evts(r3)), ("ELIGIBLE", ["ELIGIBLE"]))

    def test_rebond_sortie_eligible(self):
        r = self.ev(-0.05, {"tranches": [{"id": "T1", "etat": "ELIGIBLE"}]})
        self.assertEqual((r["tranches"][0]["etat"], types_evts(r)), ("ARMEE", ["SORTIE_ELIGIBLE"]))

    def test_confirmation_consomme(self):
        r = self.ev(-0.12, {"tranches": [{"id": "T1", "etat": "ELIGIBLE"}]}, confirmations={"R2_T1": "execute"})
        self.assertEqual(r["tranches"][0]["etat"], "CONSOMMEE")

    def test_probablement_consommee(self):
        r = self.ev(-0.12, {"tranches": [{"id": "T1", "etat": "ELIGIBLE"}]},
                    soldes={"LIVRET": 6000.0}, soldes_precedents={"LIVRET": 7000.0})
        self.assertTrue(r["tranches"][0].get("probablement_consommee"))

    def test_consommation_seuil_explicite_et_ratio(self):
        st = {"tranches": [{"id": "T1", "etat": "ELIGIBLE"}]}
        soldes = {"soldes": {"LIVRET": 6600.0}, "soldes_precedents": {"LIVRET": 7000.0}}      # baisse de 400
        for extra, attendu in (({"consommation_baisse_min": 300.0}, True), ({"consommation_baisse_min": 500.0}, False),
                               ({"consommation_ratio": 0.3}, True), ({"consommation_ratio": 0.5}, False)):
            r = m.eval_tranches("R2", dict(self.P, **extra), st, ctx(mesures={"dd": mes(-0.12)}, **soldes))
            self.assertEqual(bool(r["tranches"][0].get("probablement_consommee")), attendu, extra)

    def test_clause_fin_periode(self):
        p = dict(self.P, clause_fin_periode={"date_limite": "2026-12-31", "action": "acheter", "statut_validation": "VALIDE"})
        avant = m.eval_tranches("R2", p, {}, ctx(mesures={"dd": mes(-0.02)}, seance="2026-12-30"))
        self.assertNotIn("clause", avant)
        apres = m.eval_tranches("R2", p, {}, ctx(mesures={"dd": mes(-0.02)}, seance="2027-01-04"))
        self.assertEqual((apres["clause"], types_evts(apres)), ("ELIGIBLE", ["ELIGIBLE"]))
        self.assertTrue(any("fin de période" in n for n in apres["notes"]))
        p2 = dict(p, clause_fin_periode=dict(p["clause_fin_periode"], statut_validation="PROPOSITION"))
        prop = m.eval_tranches("R2", p2, {}, ctx(mesures={"dd": mes(-0.02)}, seance="2027-01-04"))
        self.assertEqual((prop.get("clause"), types_evts(prop)), (None, []))
        touchee = m.eval_tranches("R2", p, {"tranches": [{"id": "T1", "seuil_atteint_une_fois": True, "etat": "ARMEE"}]},
                                  ctx(mesures={"dd": mes(-0.02)}, seance="2027-01-04"))
        self.assertEqual(touchee["clause"], "SANS_OBJET")

    def test_plafond_matelas(self):
        p = dict(self.P, plafond_matelas=True)
        r = m.eval_tranches("R2", p, {}, ctx(mesures={"dd": mes(-0.12)}, soldes={"LIVRET": 7000.0},
                                             liquidite={"compte_matelas": "LIVRET", "matelas_cible": 5000.0,
                                                        "reserve_fiscale": 1000.0}))
        self.assertEqual([t["montant_effectif"] for t in r["tranches"]], [500.0, 500.0])


class ParametresParDefaut(unittest.TestCase):
    def test_seuils_de_regime_par_defaut_et_surcharge(self):
        self.assertEqual(m.charger_params({})["regime"]["seuils"]["us10y_pb"], 25)
        p = m.charger_params({"regime": {"seuils": {"us10y_pb": 10, "brent_pct": 0.1, "vix_haut": 30, "vix_bas": 15}}})
        self.assertEqual(p["regime"]["seuils"]["us10y_pb"], 10)

    def test_compte_courant_configurable(self):
        self.assertEqual(m.charger_params({})["liquidite"]["compte_courant"], "COMPTE_COURANT")
        p = m.charger_params({"liquidite": {"matelas_cible": 1000.0, "compte_courant": "CC_PRINCIPAL"}})
        self.assertEqual((p["liquidite"]["compte_courant"], p["liquidite"]["matelas_cible"]), ("CC_PRINCIPAL", 1000.0))


class Resultats(unittest.TestCase):
    P = {"type": "resultats", "ligne": "ACME", "date_publication": "2026-12-10", "seance_reaction": "2026-12-11",
         "criteres_deceleration": ["decel"], "rebond_seuil": 0.05,
         "cible_si_les_deux": 0.02, "cible_si_deceleration": 0.03, "cible_si_rebond": 0.04}

    def test_avant_publication(self):
        r = m.eval_resultats("R4", self.P, {}, ctx(seance="2026-12-09"))
        self.assertEqual(r["etat"], "EN_ATTENTE")

    def test_eligible_les_deux(self):
        f = {"R4": {"publie": True, "criteres": {"decel": True}, "variation_reaction": 0.06}}
        r = m.eval_resultats("R4", self.P, {}, ctx(faits=f))
        self.assertEqual((r["etat"], r["cible"]), ("ELIGIBLE", 0.02))
        self.assertEqual(types_evts(r), ["RESULTATS_PUBLIES", "ELIGIBLE"])

    def test_expiree(self):
        f = {"R4": {"publie": True, "criteres": {"decel": False}, "variation_reaction": 0.01}}
        self.assertEqual(m.eval_resultats("R4", self.P, {}, ctx(faits=f))["etat"], "EXPIREE")

    def test_criteres_non_extraits(self):
        r = m.eval_resultats("R4", self.P, {}, ctx(faits={"R4": {"publie": True}}))
        self.assertTrue(r["verifications"])

    def test_vente(self):
        p = {"type": "resultats_vente", "ligne": "ACME", "date_publication": "2026-12-10",
             "criteres_vente": ["c1", "c2"], "action": "vendre"}
        ev = m.EVALUATEURS[p["type"]]
        r = ev("R6", p, {}, ctx(faits={"R6": {"publie": True, "criteres": {"c2": True}}}))
        self.assertEqual((r["etat"], types_evts(r)), ("ELIGIBLE", ["RESULTATS_PUBLIES", "ELIGIBLE"]))
        r = ev("R6", p, {}, ctx(faits={"R6": {"publie": True, "criteres": {}}}))
        self.assertEqual(r["etat"], "EN_ATTENTE")

    def test_vente_deja_eligible_ni_renotifiee_ni_publication(self):
        p = {"type": "resultats_vente", "ligne": "ACME", "date_publication": "2026-12-10", "criteres_vente": ["c1"]}
        ev = m.EVALUATEURS[p["type"]]
        r = ev("R6", p, {"etat": "ELIGIBLE", "depuis": "2026-12-11"}, ctx(faits={"R6": {"publie": True, "criteres": {"c1": True}}}))
        self.assertEqual((r["etat"], types_evts(r)), ("ELIGIBLE", []))
        r = ev("R6", p, {"etat": "CONSOMMEE"}, ctx(faits={"R6": {"publie": True, "criteres": {"c1": True}}}))
        self.assertEqual((r["etat"], types_evts(r)), ("CONSOMMEE", []))

    def test_publication_attendue_non_constatee(self):
        p = dict(self.P, date_publication="2026-12-01", seance_reaction="2026-12-02")
        r = m.eval_resultats("R4", p, {}, ctx(faits={}))
        self.assertTrue(any("publication attendue" in v["raison"] for v in r["verifications"]))
        r = m.eval_resultats("R4", p, {"publication_notifiee": True}, ctx(faits={}))
        self.assertFalse(any("publication attendue" in v["raison"] for v in r["verifications"]))

    def test_sans_regle_notifie_une_fois(self):
        p = {"ligne": "ACME", "date_publication": "2026-12-10"}
        r = m.eval_resultats_sans_regle("R5", p, {}, ctx(faits={"R5": {"publie": True}}))
        self.assertEqual(types_evts(r), ["RESULTATS_PUBLIES"])
        r = m.eval_resultats_sans_regle("R5", p, {"publication_notifiee": True}, ctx(faits={"R5": {"publie": True}}))
        self.assertEqual(types_evts(r), [])


class Renfort(unittest.TestCase):
    P = {"mesure_ratio": "ratio", "ratio_max": 0.8, "cible": 0.03}
    F = {"R7": {"conditions_fondamentales_ok": True}}

    def test_eligible_puis_retour(self):
        r = m.eval_renfort("R7", self.P, {}, ctx(mesures={"ratio": mes(0.75)}, faits=self.F))
        self.assertEqual((r["etat"], types_evts(r)), ("ELIGIBLE", ["ELIGIBLE"]))
        r = m.eval_renfort("R7", self.P, {"etat": "ELIGIBLE"}, ctx(mesures={"ratio": mes(0.9)}, faits=self.F))
        self.assertEqual(r["etat"], "ARMEE")

    def test_fondamentaux_a_verifier(self):
        r = m.eval_renfort("R7", self.P, {}, ctx(mesures={"ratio": mes(0.75)}))
        self.assertTrue(r["verifications"])


class Sortie(unittest.TestCase):
    P = {"criteres_sortie": [{"code": "C1", "libelle": "marge négative", "leve_si": "rachat",
                              "conditions": [{"fait": "marge", "op": "<", "valeur": 0, "plage": [-1, 1]}]}],
         "revue_cours_max": 50}

    def test_eligible(self):
        r = m.eval_sortie("R9", self.P, {}, ctx(faits={"R9": {"marge": -0.1}}))
        self.assertEqual((r["etat"], types_evts(r), r["criteres_remplis"]), ("ELIGIBLE", ["ELIGIBLE"], ["C1"]))

    def test_levee(self):
        r = m.eval_sortie("R9", self.P, {"etat": "ELIGIBLE", "criteres_remplis": ["C1"]},
                          ctx(faits={"R9": {"marge": -0.1, "rachat": True}}))
        self.assertEqual((r["etat"], types_evts(r)), ("EN_ATTENTE", ["ALERTE_LEVEE"]))

    def test_hors_plage(self):
        r = m.eval_sortie("R9", self.P, {}, ctx(faits={"R9": {"marge": 5}}))
        self.assertEqual(r["etat"], "EN_ATTENTE")
        self.assertTrue(r["verifications"])


class AutresRegles(unittest.TestCase):
    def test_plafonds(self):
        p = {"lignes": {"A": {"plafond": 0.1}}, "baisse_jour": -0.08}
        r = m.eval_plafonds("R10", p, {}, ctx(mesures={"poids_A": mes(0.11)}))
        self.assertEqual((r["etat"], types_evts(r)), ("DECLENCHEE", ["DECLENCHEE"]))
        r = m.eval_plafonds("R10", p, {"lignes": {"A": {"etat": "DECLENCHEE"}}}, ctx(mesures={"poids_A": mes(0.11)}))
        self.assertEqual(types_evts(r), [])
        r = m.eval_plafonds("R10", p, {"lignes": {"A": {"etat": "DECLENCHEE", "poids": 0.11}}}, ctx())
        self.assertTrue(r["lignes"]["A"]["non_evaluee"])
        self.assertEqual(r["etat"], "DECLENCHEE")

    def test_interdiction(self):
        p = {"isin": "XX9", "libelle": "Interdite"}
        r = m.eval_interdiction("R11", p, {}, ctx(lignes=[{"isin": "XX9"}]))
        self.assertEqual((r["etat"], types_evts(r)), ("DECLENCHEE", ["LIGNE_INTERDITE"]))
        r = m.eval_interdiction("R11", p, {"etat": "DECLENCHEE"}, ctx(lignes=[{"isin": "XX9"}]))
        self.assertEqual(types_evts(r), [])

    def test_rappels(self):
        p = {"libelle": "Fiscalité", "rappels": ["2026-12-14", "2026-12-20"]}
        r = m.eval_rappels("R12", p, {}, ctx(seance_precedente_officielle="2026-12-11"))
        self.assertIn("rappel du 14/12", r["notes"])
        self.assertEqual(r["prochain"]["date"], "2026-12-20")

    def test_plafond_consolide_hysteresis(self):
        p = {"seuil": 0.10, "rearmement": 0.09}

        def c(w):
            return {"date_expositions": "2026-12-01", "emetteurs": {"X": {"poids_min": w}}}
        r = m.eval_plafond_consolide("R14", p, {}, ctx(consolide=c(0.105)))
        self.assertEqual((r["etat"], types_evts(r)), ("DECLENCHEE", ["DECLENCHEE"]))
        st = {"etat": "DECLENCHEE", "emetteurs": r["emetteurs"]}
        r = m.eval_plafond_consolide("R14", p, st, ctx(consolide=c(0.095)))
        self.assertEqual((r["etat"], types_evts(r)), ("DECLENCHEE", []))
        self.assertEqual(m.eval_plafond_consolide("R14", p, st, ctx(consolide=c(0.08)))["etat"], "ARMEE")

    def test_evaluer_regles(self):
        regles = {"R7": dict(Renfort.P, type="renfort", statut_validation="PROVISOIRE")}
        c = ctx(mesures={"ratio": mes(0.75)}, faits=Renfort.F)
        self.assertEqual(m.evaluer_regles(regles, {"R7": {"etat": "SUSPENDUE"}}, c)["R7"]["etat"], "SUSPENDUE")
        r = m.evaluer_regles(regles, {}, c)["R7"]
        self.assertTrue(r["mode_observation"])
        r = m.evaluer_regles(regles, {}, dict(c, confirmations={"R7": "execute"}))["R7"]
        self.assertEqual((r["etat"], types_evts(r)), ("CONSOMMEE", []))


# ════════════════════════════════════════════════════════════════════════════
# Pipeline complet
# ════════════════════════════════════════════════════════════════════════════

class Pipeline(unittest.TestCase):
    def test_officiel_puis_controle_idempotent(self):
        r1 = m.executer(params(), etat_initial(), collecte(MARDI, "2026-12-14"))
        self.assertEqual(r1["mode"]["mode"], "OFFICIEL")
        self.assertTrue(m.verifier_etat(r1["etat"])["ok"])
        self.assertEqual(r1["etat"]["derniere_seance_officielle"], "2026-12-14")
        r2 = m.executer(params(), r1["etat"], collecte(MARDI, "2026-12-14"))
        self.assertEqual(r2["mode"]["mode"], "CONTROLE")
        self.assertEqual(r2["etat"], r1["etat"])
        self.assertEqual(r2["a_envoyer"], [])
        self.assertFalse(r2["etat_modifie"])

    def test_ancien_format_rejete(self):
        """rc9 ne convertit plus les statuts rc4 : un tel état est invalide, la sauvegarde prend le relais."""
        e = etat_initial()
        e["evenements"] = [{"id": "E-1", "statut": "ENVOYE"}]
        self.assertFalse(m.verifier_etat(e)["ok"])

    def test_evenement_envoye_une_seule_fois(self):
        r1 = m.executer(params(), etat_initial(), collecte(MARDI, "2026-12-14", dd_spx=-0.12))
        self.assertIn("ELIGIBLE", [e["type"] for e in r1["a_envoyer"]])
        self.assertTrue(all(e["envoye"] for e in r1["etat"]["evenements"] if e["notifier"]))
        self.assertEqual(m.prendre_a_envoyer(copy.deepcopy(r1["etat"]), "2026-12-14"), [])

    def test_seance_sans_donnees_non_traitee(self):
        c = collecte(MARDI, "2026-12-14")
        c["observations"] = []
        r = m.executer(params(), etat_initial(), c)
        self.assertTrue(r["seance_non_traitee"])
        self.assertEqual(r["etat"]["derniere_seance_officielle"], "2026-12-11")
        self.assertIn("SEANCE_SANS_DONNEES", [a["code"] for a in r["anomalies"]])

    def test_etat_corrompu_sauvegarde(self):
        bon = etat_initial()
        corrompu = copy.deepcopy(bon)
        corrompu["run_seq"] = 99          # modifié sans rescellement
        r = m.executer(params(), corrompu, collecte(MARDI, "2026-12-14"), [bon])
        self.assertEqual(r["origine_etat"], "sauvegarde N−1")

    def test_rodage_refuse(self):
        """Depuis rc7, un reste de rodage dans la collecte est refusé au lieu d'envoyer sans le dire."""
        c = collecte(MARDI, "2026-12-14")
        c["run"]["rodage"] = True
        with self.assertRaises(ValueError):
            m.executer(params(), etat_initial(), c)


# ════════════════════════════════════════════════════════════════════════════
# Défauts corrigés au lot 1 (B1, B2, B3)
# ════════════════════════════════════════════════════════════════════════════

class DefautsConnus(unittest.TestCase):
    def test_b1_perimetre_cto_par_parametre(self):
        fin = {"fa_total": 100.0, "comptes": [], "lignes": [
            {"id": "X", "enveloppe": "TITRES", "pru_eur": 10.0, "quantite": 2, "valeur_eur": 30.0}]}
        p = {"fiscalite": {"comptes_titres_ordinaires": ["TITRES"]}}
        self.assertEqual(m.diagnostic_leger(fin, p)["latents_cto"], {"X": 10.0})

    def test_b2_revalorisation_de_plusieurs_lignes(self):
        fin = {"fa_total": 1000.0, "lignes": [{"id": "A", "valeur_eur": 100.0}, {"id": "B", "valeur_eur": 200.0}]}
        mesures = {"m1": {"ligne": "A", "valeur": 0.1, "detail": {"valeur_recalculee": 110.0, "denominateur_recalcule": 1010.0}},
                   "m2": {"ligne": "B", "valeur": 0.2, "detail": {"valeur_recalculee": 190.0, "denominateur_recalcule": 990.0}}}
        self.assertAlmostEqual(m.revaloriser(fin, mesures)["fa_total"], 1000.0)

    def test_b3_expositions_collectees_dans_l_hebdomadaire(self):
        p = params()
        expos = p.pop("expositions_fonds")
        c = collecte(MARDI, "2026-12-14", expositions=expos)
        c["run"]["forcer_hebdomadaire"] = True
        r = m.executer(p, etat_initial("2026-12-14"), c)      # séance déjà traitée : mode CONTROLE
        self.assertEqual(r["mode"]["mode"], "CONTROLE")
        self.assertIn("Globex", r["diagnostic_complet"]["emetteurs"])


# ════════════════════════════════════════════════════════════════════════════
# Golden master : sorties complètes de trois scénarios
# ════════════════════════════════════════════════════════════════════════════

def scenarios():
    g3 = collecte(MARDI, "2026-12-14")
    g3["observations"] += obs2("SPX", 6880.0, "2026-12-10") + obs2("SPX", 6850.0, "2026-12-11") \
        + [obs("EURUSD", 1.09, "2026-12-10", "BCE"), obs("EURUSD", 1.095, "2026-12-11", "BCE")]
    return {
        "g1_jour_ordinaire": (etat_initial(), collecte(MARDI, "2026-12-14")),
        "g2_lundi_hebdo": (etat_initial(), collecte(
            LUNDI, "2026-12-14", dd_spx=-0.12, acme=175.0, vix=42.0,
            cessions=[{"date": "2026-03-02", "plus_value": 1200.0}],
            moins_values_reportables=[{"annee": 2024, "montant": 300.0}])),
        "g3_rattrapage": (etat_initial("2026-12-09"), g3),
    }


def sorties(etat, coll):
    p = params()
    res = m.executer(p, etat, coll)
    rapport = m.rapport_quotidien(p, res)
    if res.get("diagnostic_complet"):
        rapport += "\n\n" + m.rapport_hebdomadaire(p, res)
    return {"resultat": {k: v for k, v in res.items() if k not in ("etat", "sauvegardes")},
            "etat": res["etat"], "notifications": m.composer_notifications(p, res),
            "rapport": rapport.split("\n")}


def arrondir(x):
    if isinstance(x, float):
        return round(x, 9)
    if isinstance(x, dict):
        return {k: arrondir(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [arrondir(v) for v in x]
    return x


class GoldenMaster(unittest.TestCase):
    def test_scenarios(self):
        maj = os.environ.get("MAJ_ATTENDUS") == "1"
        for nom, (etat, coll) in scenarios().items():
            with self.subTest(nom):
                obtenu = arrondir(json.loads(json.dumps(sorties(etat, coll))))
                chemin = os.path.join(ATTENDUS, nom + ".json")
                if maj:
                    os.makedirs(ATTENDUS, exist_ok=True)
                    with open(chemin, "w", encoding="utf-8") as f:
                        json.dump(obtenu, f, ensure_ascii=False, indent=1, sort_keys=True)
                        f.write("\n")
                with open(chemin, encoding="utf-8") as f:
                    attendu = json.load(f)
                self.maxDiff = None
                for partie in ("resultat", "etat", "notifications", "rapport"):
                    self.assertEqual(obtenu[partie], attendu[partie], f"{nom} : {partie}")


if __name__ == "__main__":
    unittest.main(verbosity=1)
