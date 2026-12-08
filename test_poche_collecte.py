#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests publics de poche_collecte.py : réponses entièrement synthétiques (aucun accès réseau), aucune donnée personnelle.

    python3 -m unittest -v test_poche_collecte

Ce qui est vérifié : les correspondances et les adresses, la couche réseau (pause, une reprise après un refus de débit, abandon du site
après trois refus, cache borné, adresse hors liste, redirection hors hôte, réponse trop grande), la lecture de Yahoo et de la page du
courtier (chaque refus), l'écart des barres (jour férié plat, doubles, incomplètes, postérieures), la règle de la clôture manquante à
chacune de ses frontières (heure, prix dans la barre, écart de confirmation), la collecte de bout en bout contre le moteur (séries sans
anomalie, clôture recoupée selon la règle du cœur, déterminisme), et la ligne de commande, y compris sous `python3 -I`.
"""
import contextlib
import datetime as dt
import gzip
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import urllib.request
from unittest import mock

sys.dont_write_bytecode = True
ICI = os.path.dirname(os.path.abspath(__file__))
CHEMIN_MODULE = os.path.join(ICI, "poche_collecte.py")
CHEMIN_POCHE = os.path.join(ICI, "poche_offensive.py")
CHEMIN_COEUR = os.path.join(ICI, "moteur_v3.py")

_spec = importlib.util.spec_from_file_location("poche_collecte_sous_test", CHEMIN_MODULE)
pc = importlib.util.module_from_spec(_spec)
sys.modules["poche_collecte_sous_test"] = pc
_spec.loader.exec_module(pc)
po, EMPREINTE_POCHE = pc.charger_poche(CHEMIN_POCHE)
po.charger_coeur(CHEMIN_COEUR)
C = po.coeur()
with open(CHEMIN_COEUR, "rb") as _f:
    EMPREINTE_COEUR = hashlib.sha256(_f.read()).hexdigest()
with open(CHEMIN_MODULE, "rb") as _f:
    EMPREINTE_MODULE = hashlib.sha256(_f.read()).hexdigest()

PARIS, UTC = pc.PARIS, pc.UTC
SEANCE = dt.date(2026, 12, 7)                                     # un lundi
APRES = dt.datetime(2026, 12, 7, 17, 39, 14, tzinfo=PARIS)        # cotation après l'enchère de clôture
SOIR = dt.datetime(2026, 12, 7, 18, 40, tzinfo=PARIS)
LIMITE = C.heure_cloture(SEANCE, "XPAR") + dt.timedelta(minutes=pc.MARGE_ENCHERE_MIN)


def est_seance(d):
    return C.est_seance(d, "XPAR")


def lire_octets(chemin):
    with open(chemin, "rb") as f:
        return f.read()


def lire_json(chemin):
    return json.loads(lire_octets(chemin).decode("utf-8"))


def prives(cles=("SU", "MC")):
    return {"schema": po.SCHEMA_PARAMS, "mode": "papier", "capital_initial_eur": 10000, "indice_reference": "CAC40",
            "univers": {k: {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": "t" + k, "enveloppe": "PEA"} for k in cles}}


def params(cles=("SU", "MC")):
    return po.charger_params(prives(cles))


def url_y(symbole):
    return pc.url_yahoo(symbole, SEANCE - dt.timedelta(days=pc.HISTORIQUE_JOURS_DEFAUT), SEANCE + 2 * pc.UN_JOUR)


def monde(cles=("SU", "MC"), sans_cloture=(), indice_sans_cloture=False, page_courtier=True, cloture_courtier=True):
    """Réponses du réseau factice : l'indice, les lignes, et leurs pages du courtier. Renvoie (réponses, historiques)."""
    hist = {"CAC40": pc.synthetique_barres(SEANCE, 330, graine=7, depart=7000.0)}
    reponses = {}
    reponses[url_y("^FCHI")] = (200, pc.synthetique_yahoo("^FCHI", hist["CAC40"], derniere_sans_cloture=indice_sans_cloture,
                                                          cotation=(hist["CAC40"][-1][4], APRES)))
    reponses[pc.url_courtier(pc.correspondance("CAC40"))] = (200, pc.synthetique_courtier("1rPCAC", "CAC", hist["CAC40"][-1][4], APRES,
                                                                                         cloture=cloture_courtier))
    for i, k in enumerate(cles):
        hist[k] = pc.synthetique_barres(SEANCE, 330, graine=i + 1, depart=100.0 * (i + 1))
        reponses[url_y(k + ".PA")] = (200, pc.synthetique_yahoo(k + ".PA", hist[k], derniere_sans_cloture=k in sans_cloture,
                                                                 cotation=(hist[k][-1][4], APRES)))
        if page_courtier:
            reponses[pc.url_courtier(pc.correspondance(k, "action"))] = (200, pc.synthetique_courtier(
                "1rP" + k, k, hist[k][-1][4], APRES, cloture=cloture_courtier))
    return reponses, hist


def reseau(reponses, **kw):
    site = pc.SiteSynthetique(dict(reponses))
    kw.setdefault("pause", 0)
    kw.setdefault("dormir", lambda s: None)
    return pc.Reseau(site, **kw), site


def collecter(reponses=None, cles=("SU", "MC"), maintenant=SOIR, **kw):
    reponses = monde(cles)[0] if reponses is None else reponses
    r, site = reseau(reponses)
    return pc.collecter(params(cles), maintenant, r, **kw), r, site


class TestCorrespondances(unittest.TestCase):
    def test_action_etf_indice(self):
        self.assertEqual(pc.correspondance("SU", "action"), {"yahoo": "SU.PA", "boursorama": "1rPSU", "page": "cours"})
        self.assertEqual(pc.correspondance("CW8", "etf"), {"yahoo": "CW8.PA", "boursorama": "1rTCW8", "page": "cours"})
        self.assertEqual(pc.correspondance("CAC40"), {"yahoo": "^FCHI", "boursorama": "1rPCAC", "page": "indice"})

    def test_cle_douteuse_refusee(self):
        for k in ("su", "A/B", "", "X" * 13, "SU PA", "SU.PA", "É"):
            with self.assertRaises(pc.ErreurCollecte, msg=k) as cm:
                pc.correspondance(k, "action")
            self.assertEqual(cm.exception.code, 2)
        self.assertEqual(pc.correspondance("X" * 12, "action")["yahoo"], "X" * 12 + ".PA")

    def test_indice_inconnu_refuse(self):
        with self.assertRaises(pc.ErreurCollecte) as cm:
            pc.correspondance("SPX")
        self.assertEqual(cm.exception.code, 2)

    def test_le_type_decide_jamais_le_nom(self):
        # Une clé d'action qui ressemblerait au nom d'un indice reste une action ; un indice ne se déclare qu'avec le type absent.
        self.assertEqual(pc.correspondance("CAC40", "action"), {"yahoo": "CAC40.PA", "boursorama": "1rPCAC40", "page": "cours"})
        with self.assertRaises(pc.ErreurCollecte):
            pc.correspondance("SU")                                  # sans type, seule une clé d'INDICES_CONNUS est admise

    def test_adresses(self):
        u = pc.url_yahoo("^FCHI", dt.date(2026, 1, 1), dt.date(2026, 1, 3))
        self.assertTrue(u.startswith("https://query1.finance.yahoo.com/v8/finance/chart/%5EFCHI?period1="))
        self.assertIn("period1=1767225600&period2=1767398400&interval=1d&events=split", u)
        self.assertEqual(pc.url_courtier(pc.correspondance("SU", "action")), "https://www.boursorama.com/cours/1rPSU/")
        self.assertEqual(pc.url_courtier(pc.correspondance("CAC40")), "https://www.boursorama.com/bourse/indices/cours/1rPCAC/")
        for u in (pc.url_yahoo("SU.PA", SEANCE, SEANCE), pc.url_courtier(pc.correspondance("SU", "action"))):
            self.assertIn(urllib.parse.urlsplit(u).hostname, pc.HOTES)


class TestReseau(unittest.TestCase):
    def setUp(self):
        self.t = [0.0]
        self.dormis = []

    def dormir(self, s):
        self.dormis.append(s)
        self.t[0] += s

    def faire(self, reponses, **kw):
        site = pc.SiteSynthetique(reponses)
        return pc.Reseau(site, dormir=self.dormir, horloge=lambda: self.t[0], **kw), site

    def test_pause_entre_deux_requetes(self):
        r, _ = self.faire({"https://www.boursorama.com/a": (200, b"x"), "https://www.boursorama.com/b": (200, b"y")}, pause=3.0)
        r.lire("https://www.boursorama.com/a")
        self.assertEqual(self.dormis, [])                      # pas d'attente avant la première
        r.lire("https://www.boursorama.com/b")
        self.assertEqual(self.dormis, [3.0])
        self.t[0] += 10
        r.lire("https://www.boursorama.com/a")
        self.assertEqual(self.dormis, [3.0])                   # déjà plus de 3 s écoulées : pas d'attente
        self.assertEqual(r.requetes, 3)

    def test_reprise_unique_apres_429(self):
        r, site = self.faire({"https://www.boursorama.com/a": [(429, b""), (200, b"ok")]}, pause=1.0, attente_429=90.0)
        self.assertEqual(r.lire("https://www.boursorama.com/a"), (b"ok", None))
        self.assertIn(90.0, self.dormis)
        self.assertEqual(len(site.appels), 2)

    def test_deux_429_et_abandon_apres_trois_refus(self):
        r, site = self.faire({"https://www.boursorama.com/a": (429, b"")}, pause=0.0, attente_429=5.0)
        for _ in range(pc.REFUS_MAX):
            self.assertEqual(r.lire("https://www.boursorama.com/a"), (None, "LIMITE_DEBIT"))
        n = len(site.appels)
        self.assertEqual(n, 2 * pc.REFUS_MAX)                  # deux requêtes par refus
        self.assertIn("www.boursorama.com", r.arretes)
        self.assertEqual(r.lire("https://www.boursorama.com/autre"), (None, "LIMITE_DEBIT"))
        self.assertEqual(len(site.appels), n)                  # aucune requête de plus : le site est abandonné
        self.assertEqual(self.dormis.count(5.0), pc.REFUS_MAX)   # une longue attente par refus, pas davantage

    def test_un_succes_remet_le_compte_de_refus_a_zero(self):
        rep = {"https://www.boursorama.com/a": [(429, b""), (429, b"")], "https://www.boursorama.com/ok": (200, b"x")}
        r, _ = self.faire(rep, pause=0.0)
        for _ in range(pc.REFUS_MAX - 1):
            r.lire("https://www.boursorama.com/a")
        self.assertEqual(r.refus["www.boursorama.com"], pc.REFUS_MAX - 1)
        r.lire("https://www.boursorama.com/ok")
        self.assertEqual(r.refus["www.boursorama.com"], 0)
        self.assertFalse(r.arretes)

    def test_un_site_abandonne_n_arrete_pas_l_autre(self):
        rep = {"https://www.boursorama.com/a": (429, b""), "https://query1.finance.yahoo.com/b": (200, b"y")}
        r, _ = self.faire(rep, pause=0.0)
        for _ in range(pc.REFUS_MAX):
            r.lire("https://www.boursorama.com/a")
        self.assertEqual(r.lire("https://query1.finance.yahoo.com/b"), (b"y", None))

    def test_autres_statuts_et_reponse_vide(self):
        rep = {"https://www.boursorama.com/403": (403, b""), "https://www.boursorama.com/0": (0, b""), "https://www.boursorama.com/v": (200, b"")}
        r, site = self.faire(rep, pause=0.0)
        self.assertEqual(r.lire("https://www.boursorama.com/403"), (None, "HTTP_403"))
        self.assertEqual(r.lire("https://www.boursorama.com/0"), (None, "RESEAU"))
        self.assertEqual(r.lire("https://www.boursorama.com/v"), (None, "REPONSE_VIDE"))
        self.assertEqual(r.lire("https://www.boursorama.com/inconnue"), (None, "HTTP_404"))
        self.assertEqual(len(site.appels), 4)                  # aucune reprise hors 429
        self.assertFalse(r.arretes)

    def test_cache_borne_dans_le_temps(self):
        with tempfile.TemporaryDirectory() as d:
            h = {"https://www.boursorama.com/a": [(200, b"un"), (200, b"deux")]}
            r, site = self.faire(h, pause=0.0, cache=d, ttl=3600)
            self.assertEqual(r.lire("https://www.boursorama.com/a"), (b"un", None))
            ecrit = time_fichier(d)                              # l'âge d'une entrée se mesure à son horodatage de fichier
            maintenant = [ecrit + 100]
            r2 = pc.Reseau(site, pause=0.0, dormir=self.dormir, horloge=lambda: self.t[0], cache=d, ttl=3600, maintenant=lambda: maintenant[0])
            self.assertEqual(r2.lire("https://www.boursorama.com/a"), (b"un", None))     # relu du cache
            self.assertEqual(len(site.appels), 1)
            maintenant[0] = ecrit + 3599
            self.assertEqual(r2.lire("https://www.boursorama.com/a"), (b"un", None))     # encore valable
            self.assertEqual(len(site.appels), 1)
            maintenant[0] = ecrit + 3601
            self.assertEqual(r2.lire("https://www.boursorama.com/a"), (b"deux", None))   # périmé : redemandé
            self.assertEqual(len(site.appels), 2)

    def test_une_reponse_en_echec_n_est_pas_mise_en_cache(self):
        with tempfile.TemporaryDirectory() as d:
            r, _ = self.faire({"https://www.boursorama.com/a": (500, b"")}, pause=0.0, cache=d)
            r.lire("https://www.boursorama.com/a")
            self.assertEqual(os.listdir(d), [])

    def test_adresse_hors_liste_jamais_ouverte(self):
        with mock.patch.object(urllib.request, "build_opener", side_effect=AssertionError("ouvert")):
            for u in ("https://exemple.invalid/x", "http://www.boursorama.com/", "ftp://www.boursorama.com/", "https://www.boursorama.com.evil.example/"):
                self.assertEqual(pc.ouvrir_https(u), (0, b""), u)

    def test_redirection_hors_hote_refusee(self):
        h = pc._MemeHote()
        req = urllib.request.Request("https://www.boursorama.com/a")
        self.assertIsNone(h.redirect_request(req, None, 302, "Found", {}, "https://evil.example/a"))
        self.assertIsNone(h.redirect_request(req, None, 302, "Found", {}, "http://www.boursorama.com/b"))
        suivi = h.redirect_request(req, None, 302, "Found", {}, "https://www.boursorama.com/b")
        self.assertIsNotNone(suivi)
        self.assertEqual(suivi.full_url, "https://www.boursorama.com/b")

    def _ouvrir_avec(self, corps, entetes=None, statut=200):
        class Rep:
            def __init__(s):
                s.status, s.headers, s._c = statut, entetes or {}, io.BytesIO(corps)

            def read(s, n=-1):
                return s._c.read(n)

            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

        class Opener:
            def open(s, req, timeout=None):
                return Rep()
        with mock.patch.object(urllib.request, "build_opener", return_value=Opener()):
            return pc.ouvrir_https("https://www.boursorama.com/a")

    def test_lecture_simple_gzip_et_bornes(self):
        self.assertEqual(self._ouvrir_avec(b"abc"), (200, b"abc"))
        self.assertEqual(self._ouvrir_avec(gzip.compress(b"abc" * 100), {"Content-Encoding": "gzip"}), (200, b"abc" * 100))
        self.assertEqual(self._ouvrir_avec(b"x" * (pc.OCTETS_MAX + 1)), (0, b""))
        self.assertEqual(self._ouvrir_avec(gzip.compress(b"\0" * (pc.OCTETS_MAX + 10)), {"Content-Encoding": "gzip"}), (0, b""))
        self.assertEqual(self._ouvrir_avec(b"pas du gzip", {"Content-Encoding": "gzip"}), (0, b""))


def time_fichier(dossier):
    return max(os.path.getmtime(os.path.join(dossier, f)) for f in os.listdir(dossier))


class TestLireYahoo(unittest.TestCase):
    def setUp(self):
        self.barres = pc.synthetique_barres(SEANCE, 30)

    def test_lecture_complete(self):
        lignes, meta = pc.lire_yahoo(pc.synthetique_yahoo("SU.PA", self.barres, cotation=(100.0, APRES)), "su.pa")
        self.assertEqual(len(lignes), 30)
        self.assertEqual(lignes[-1], self.barres[-1])
        self.assertEqual(meta["regularMarketPrice"], 100.0)

    def test_valeurs_absentes_ou_invalides_deviennent_none(self):
        brut = json.loads(pc.synthetique_yahoo("SU.PA", self.barres))
        q = brut["chart"]["result"][0]["indicators"]["quote"][0]
        q["close"][-1], q["open"][-2], q["high"][-3], q["low"][-4] = None, 0, -1.0, float("nan")
        q["volume"][-1], q["volume"][-2] = None, -5
        lignes, _ = pc.lire_yahoo(json.dumps(brut).encode(), "SU.PA")
        self.assertIsNone(lignes[-1][4])
        self.assertIsNone(lignes[-2][1])
        self.assertIsNone(lignes[-3][2])
        self.assertIsNone(lignes[-4][3])
        self.assertIsNone(lignes[-1][5])
        self.assertIsNone(lignes[-2][5])

    def test_refus(self):
        bon = json.loads(pc.synthetique_yahoo("SU.PA", self.barres))

        def avec(modif):
            b = json.loads(json.dumps(bon))
            modif(b)
            return json.dumps(b).encode()
        cas = {
            "autre symbole": pc.synthetique_yahoo("MC.PA", self.barres),
            "autre devise": pc.synthetique_yahoo("SU.PA", self.barres, devise="USD"),
            "autre place": pc.synthetique_yahoo("SU.PA", self.barres, place="NMS"),
            "pas du json": b"<html>",
            "octets non utf-8": b"\xff\xfe",
            "erreur annoncée": avec(lambda b: b["chart"].update(error={"code": "Not Found"})),
            "résultat vide": avec(lambda b: b["chart"].update(result=[])),
            "colonnes inégales": avec(lambda b: b["chart"]["result"][0]["indicators"]["quote"][0]["close"].pop()),
            "horodatage texte": avec(lambda b: b["chart"]["result"][0]["timestamp"].__setitem__(0, "x")),
            "horodatage booléen": avec(lambda b: b["chart"]["result"][0]["timestamp"].__setitem__(0, True)),
            "horodatage hors bornes": avec(lambda b: b["chart"]["result"][0]["timestamp"].__setitem__(0, 10 ** 15)),
            "méta absente": avec(lambda b: b["chart"]["result"][0].pop("meta")),
            "racine inattendue": b"[]",
        }
        for nom, octets in cas.items():
            with self.assertRaises(ValueError, msg=nom):
                pc.lire_yahoo(octets, "SU.PA")

    def test_dates_a_paris(self):
        # La date d'une barre est celle de Paris. Un horodatage à 00 h 30 à Paris est encore la veille en UTC (heure d'été comme d'hiver) :
        # un calcul en UTC donnerait la date d'avant. À 09 h, l'heure habituelle des barres de Yahoo, les deux calculs seraient d'accord.
        for jour in (dt.date(2026, 7, 1), dt.date(2026, 12, 1)):
            brut = json.loads(pc.synthetique_yahoo("SU.PA", [(jour, 1.0, 2.0, 0.5, 1.5, 10)]))
            brut["chart"]["result"][0]["timestamp"] = [int(dt.datetime.combine(jour, dt.time(0, 30), PARIS).timestamp())]
            self.assertEqual(pc.lire_yahoo(json.dumps(brut).encode(), "SU.PA")[0][0][0], jour, jour)
            neuf_heures = pc.synthetique_yahoo("SU.PA", [(jour, 1.0, 2.0, 0.5, 1.5, 10)])
            self.assertEqual(pc.lire_yahoo(neuf_heures, "SU.PA")[0][0][0], jour, jour)


def page(code="1rPSU", mnemo="SU", valeur=228.05, instant=APRES, cloture=True, isin="FR0000121972"):
    return pc.synthetique_courtier(code, mnemo, valeur, instant, cloture, isin)


class TestLireCourtier(unittest.TestCase):
    def test_lecture(self):
        r = pc.lire_courtier(page(), "1rPSU", "SU")
        self.assertEqual(r, {"valeur": 228.05, "date": SEANCE, "heure": "17:39:14", "cloture": True, "isin": "FR0000121972"})

    def test_sans_marqueur_de_cloture(self):
        self.assertFalse(pc.lire_courtier(page(cloture=False), "1rPSU", "SU")["cloture"])

    def test_mnemonique_facultatif_pour_un_indice(self):
        self.assertEqual(pc.lire_courtier(page("1rPCAC", "CAC", 8418.5), "1rPCAC")["valeur"], 8418.5)

    def test_refus(self):
        octets = page()
        cas = {
            "autre valeur": (octets, "1rPSU", "MC"),
            "autre code": (octets, "1rPMC", "SU"),
            "cours affiché différent": (octets.replace(b">228,0500<", b">229,0500<"), "1rPSU", "SU"),
            "page vide": (b"<html></html>", "1rPSU", "SU"),
            "json cassé": (octets.replace(b"&quot;last&quot;", b"&quot;last"), "1rPSU", "SU"),
            "sans bloc de cotation": (octets.replace(b"c-faceplate__price ", b"autre "), "1rPSU", "SU"),
            "sans isin": (octets.replace(b"c-faceplate__isin", b"autre"), "1rPSU", "SU"),
            "date illisible": (octets.replace(b"2026-12-07 17:39:14", b"hier"), "1rPSU", "SU"),
            "date impossible": (octets.replace(b"2026-12-07 17:39:14", b"2026-13-45 17:39:14"), "1rPSU", "SU"),
            "cours nul": (octets.replace(b"228.05", b"0"), "1rPSU", "SU"),
        }
        for nom, (o, code, mnemo) in cas.items():
            with self.assertRaises(ValueError, msg=nom):
                pc.lire_courtier(o, code, mnemo)

    def test_espaces_insecables_dans_le_cours_affiche(self):
        octets = page(valeur=8418.5).replace(b">8418,5000<", "> 8 418,50 00 <".encode("utf-8"))
        self.assertEqual(pc.lire_courtier(octets, "1rPSU", "SU")["valeur"], 8418.5)

    def test_la_bonne_cotation_est_choisie_parmi_plusieurs(self):
        autre = b'<a data-ist="1rPMC" data-ist-init="{&quot;symbol&quot;:&quot;1rPMC&quot;,&quot;last&quot;:1.0,&quot;tradeDate&quot;:&quot;2026-12-07 17:35:00&quot;}"></a>'
        octets = page().replace(b"<html><body>", b"<html><body>" + autre + b'<a data-ist-init="pas du json"></a>')
        self.assertEqual(pc.lire_courtier(octets, "1rPSU", "SU")["valeur"], 228.05)

    def test_la_marque_de_cloture_d_un_autre_bloc_ne_compte_pas(self):
        # « (c) » ailleurs que derrière le cours du bloc de cotation : pas une clôture
        octets = page(cloture=False).replace(b"</body>", b'<span class="c-faceplate__settle"> (c) </span></body>')
        self.assertFalse(pc.lire_courtier(octets, "1rPSU", "SU")["cloture"])


class TestBarres(unittest.TestCase):
    def test_ordre_doubles_identiques_et_futur(self):
        b = pc.synthetique_barres(SEANCE, 5)
        futur = (SEANCE + dt.timedelta(days=1), 1.0, 2.0, 0.5, 1.5, 1)
        barres, inc, incidents = pc.construire_barres([b[3], b[0], b[1], b[2], b[4], b[4], futur], SEANCE, est_seance)
        self.assertEqual(barres, b)
        self.assertIsNone(inc)
        self.assertEqual(incidents, [("BARRE_POSTERIEURE_IGNOREE", futur[0])])

    def test_double_divergente_ecartee(self):
        b = pc.synthetique_barres(SEANCE, 5)
        autre = (*b[2][:4], b[2][4] * 1.01, b[2][5])
        barres, _, incidents = pc.construire_barres([*b, autre], SEANCE, est_seance)
        self.assertNotIn(b[2][0], [x[0] for x in barres])
        self.assertEqual(incidents, [("BARRE_DOUBLE_DIVERGENTE", b[2][0])])

    def test_ferie_plat_et_sans_volume_ecarte_seulement_a_ces_conditions(self):
        b = pc.synthetique_barres(SEANCE, 5)
        noel = dt.date(2026, 12, 25)
        self.assertFalse(est_seance(noel))
        for ligne, ecartee in (((noel, 5.0, 5.0, 5.0, 5.0, 0), True), ((noel, 5.0, 5.0, 5.0, 5.0, None), True),
                               ((noel, 5.0, 5.0, 5.0, 5.0, 100), False), ((noel, 5.0, 5.5, 5.0, 5.0, 0), False)):
            barres, _, incidents = pc.construire_barres([*b, ligne], dt.date(2026, 12, 28), est_seance)
            self.assertEqual(("BARRE_FERIE_ECARTEE", noel) in incidents, ecartee, ligne)
            self.assertEqual(noel in [x[0] for x in barres], not ecartee, ligne)

    def test_un_samedi_n_est_jamais_ecarte_en_silence(self):
        b = pc.synthetique_barres(SEANCE, 5)
        samedi = (dt.date(2026, 12, 5), 5.0, 5.0, 5.0, 5.0, 0)
        barres, _, incidents = pc.construire_barres([*b, samedi], SEANCE, est_seance)
        self.assertIn(samedi[0], [x[0] for x in barres])         # le moteur le signalera (BARRE_WEEKEND)
        self.assertEqual(incidents, [])

    def test_barre_incomplete_ancienne_ecartee_et_celle_du_jour_rendue(self):
        b = pc.synthetique_barres(SEANCE, 5)
        ancienne = (*b[1][:4], None, b[1][5])
        du_jour = (*b[4][:4], None, b[4][5])
        barres, inc, incidents = pc.construire_barres([b[0], ancienne, b[2], b[3], du_jour], SEANCE, est_seance)
        self.assertEqual([x[0] for x in barres], [b[0][0], b[2][0], b[3][0]])
        self.assertEqual(inc, du_jour)
        self.assertEqual(incidents, [("BARRE_INCOMPLETE_ECARTEE", b[1][0])])

    def test_doublon_incomplet_d_une_barre_complete_est_ignore(self):
        b = pc.synthetique_barres(SEANCE, 3)
        barres, inc, incidents = pc.construire_barres([*b, (*b[2][:4], None, None)], SEANCE, est_seance)
        self.assertEqual(barres, b)
        self.assertIsNone(inc)
        self.assertEqual(incidents, [])

    def test_la_ligne_incomplete_la_plus_remplie_est_gardee(self):
        b = pc.synthetique_barres(SEANCE, 3)
        pauvre, riche = (SEANCE, None, None, None, None, None), (SEANCE, 1.0, 2.0, 0.5, None, 7)
        self.assertEqual(pc.construire_barres([*b[:2], pauvre, riche], SEANCE, est_seance)[1], riche)
        self.assertEqual(pc.construire_barres([*b[:2], riche, pauvre], SEANCE, est_seance)[1], riche)


class TestCotation(unittest.TestCase):
    def meta(self, instant, prix=100.0):
        return {"regularMarketPrice": prix, "regularMarketTime": int(instant.timestamp())}

    def test_frontiere_de_l_heure(self):
        self.assertEqual(pc.cotation_apres_cloture(self.meta(LIMITE), SEANCE, LIMITE), (100.0, None))
        self.assertEqual(pc.cotation_apres_cloture(self.meta(LIMITE - dt.timedelta(seconds=1)), SEANCE, LIMITE), (None, "COTATION_AVANT_CLOTURE"))
        self.assertEqual(LIMITE.astimezone(PARIS).strftime("%H:%M"), "17:35")

    def test_autre_jour(self):
        veille = dt.datetime(2026, 12, 4, 17, 39, tzinfo=PARIS)
        lendemain = dt.datetime(2026, 12, 8, 9, 5, tzinfo=PARIS)
        for instant in (veille, lendemain):
            self.assertEqual(pc.cotation_apres_cloture(self.meta(instant), SEANCE, LIMITE), (None, "COTATION_AUTRE_JOUR"))

    def test_cotation_absente_ou_illisible(self):
        for meta in ({}, {"regularMarketPrice": 100.0}, {"regularMarketTime": 1}, {"regularMarketPrice": 0, "regularMarketTime": int(APRES.timestamp())},
                     {"regularMarketPrice": True, "regularMarketTime": int(APRES.timestamp())},
                     {"regularMarketPrice": 100.0, "regularMarketTime": True}, {"regularMarketPrice": 100.0, "regularMarketTime": "x"},
                     {"regularMarketPrice": 100.0, "regularMarketTime": 10 ** 15}):
            self.assertEqual(pc.cotation_apres_cloture(meta, SEANCE, LIMITE), (None, "COTATION_ABSENTE"), meta)

    def test_seance_ecourtee_du_24_decembre(self):
        veille_noel = dt.date(2026, 12, 24)
        limite = C.heure_cloture(veille_noel, "XPAR") + dt.timedelta(minutes=pc.MARGE_ENCHERE_MIN)
        self.assertEqual(limite.astimezone(PARIS).strftime("%H:%M"), "14:10")
        apres = dt.datetime(2026, 12, 24, 14, 20, tzinfo=PARIS)
        self.assertEqual(pc.cotation_apres_cloture(self.meta(apres), veille_noel, limite)[1], None)


class TestCompleter(unittest.TestCase):
    def setUp(self):
        self.sans = (SEANCE, 229.0, 231.125, 226.2, None, 766752)
        self.prix = 228.05
        self.meta = {"regularMarketPrice": self.prix, "regularMarketTime": int(APRES.timestamp())}
        self.conf = {"valeur": self.prix, "date": SEANCE, "cloture": True, "heure": "17:39:14"}

    def completer(self, **kw):
        a = {"incomplete": self.sans, "meta": self.meta, "conf": self.conf}
        a.update(kw)
        return pc.completer_barre(a["incomplete"], a["meta"], SEANCE, LIMITE, a["conf"])

    def test_cas_nominal(self):
        self.assertEqual(self.completer(), ((SEANCE, 229.0, 231.125, 226.2, 228.05, 766752), []))

    def test_chaque_condition_refuse_avec_son_motif(self):
        att = [   # une liste, pas un dictionnaire : deux cas ont le même motif
            ("COTATION_AVANT_CLOTURE", {"meta": {**self.meta, "regularMarketTime": int((LIMITE - dt.timedelta(seconds=1)).timestamp())}}),
            ("COTATION_AUTRE_JOUR", {"meta": {**self.meta, "regularMarketTime": int(dt.datetime(2026, 12, 8, 9, 30, tzinfo=PARIS).timestamp())}}),
            ("COTATION_ABSENTE", {"meta": {}}),
            ("COTATION_HORS_BARRE", {"meta": {**self.meta, "regularMarketPrice": 231.2}, "conf": {**self.conf, "valeur": 231.2}}),
            ("NON_CONFIRMEE_PAR_LE_COURTIER", {"conf": None}),
            ("NON_CONFIRMEE_PAR_LE_COURTIER", {"conf": {**self.conf, "cloture": False}}),
            ("CONFIRMATION_DIVERGENTE", {"conf": {**self.conf, "valeur": self.prix * 1.001}}),
            ("BARRE_SANS_OHLC", {"incomplete": (SEANCE, None, 231.125, 226.2, None, 1)}),
        ]
        for motif, kw in att:
            barre, mot = self.completer(**kw)
            self.assertIsNone(barre, motif)
            self.assertEqual(mot, [motif], motif)

    def test_courtier_d_un_autre_jour(self):
        barre, mot = self.completer(conf={**self.conf, "date": dt.date(2026, 12, 4)})
        self.assertIsNone(barre)
        self.assertEqual(mot, ["NON_CONFIRMEE_PAR_LE_COURTIER"])

    def test_frontieres_du_prix_dans_la_barre(self):
        for prix, ok in ((226.2, True), (231.125, True), (226.19, False), (231.13, False)):
            barre, _ = self.completer(meta={**self.meta, "regularMarketPrice": prix}, conf={**self.conf, "valeur": prix})
            self.assertEqual(barre is not None, ok, prix)

    def test_frontiere_de_l_ecart_de_confirmation(self):
        limite = self.prix * (1 + pc.TOLERANCE_CONFIRMATION)
        self.assertIsNotNone(self.completer(conf={**self.conf, "valeur": limite - 1e-9})[0])
        self.assertIsNone(self.completer(conf={**self.conf, "valeur": limite + 1e-4})[0])
        self.assertIsNone(self.completer(conf={**self.conf, "valeur": self.prix * (1 - pc.TOLERANCE_CONFIRMATION) - 1e-4})[0])

    def test_motifs_cumules(self):
        barre, mot = self.completer(meta={}, conf=None)
        self.assertIsNone(barre)
        self.assertEqual(mot, ["COTATION_ABSENTE", "NON_CONFIRMEE_PAR_LE_COURTIER"])


class TestCollecte(unittest.TestCase):
    def test_nominal_sans_barre_incomplete(self):
        res, r, _ = collecter()
        d = res["diagnostic"]
        self.assertEqual(res["seance"], SEANCE)
        self.assertEqual(d["resume"]["series_du_jour"], 2)
        self.assertEqual(d["resume"]["recoupees"], 2)
        self.assertEqual(d["resume"]["barres_completees"], 0)
        self.assertTrue(d["resume"]["indice_du_jour"])
        self.assertEqual(d["resume"]["incidents"], {})
        self.assertEqual(d["requetes"], r.requetes)
        self.assertEqual(r.requetes, 3 + 2)                    # indice + 2 lignes chez Yahoo, 2 pages du courtier (pas celle de l'indice)

    def test_le_bloc_run_et_la_forme_de_la_collecte(self):
        res, _, _ = collecter()
        col = res["collecte"]
        self.assertEqual(col["run"]["maintenant"], "2026-12-07T17:40:00Z")
        self.assertEqual(col["run"]["run_id"], "2026-12-07-1740")
        self.assertEqual(col["run"]["collecteur"]["version"], pc.VERSION)
        self.assertEqual(col["run"]["collecteur"]["sha256"], EMPREINTE_MODULE)
        self.assertEqual(col["faits"], {})
        self.assertEqual(sorted(col["series"]), ["CAC40", "MC", "SU"])
        s = col["series"]["SU"]
        self.assertEqual((s["marche"], s["ajuste_splits"], s["source"]), ("XPAR", True, pc.SOURCE_SERIES))
        self.assertEqual(s["barres"][-1][0], "2026-12-07")
        self.assertEqual(len(s["barres"]), 330)

    def test_le_moteur_lit_les_series_et_recoupe_les_clotures(self):
        res, _, _ = collecter()
        p = params()
        series = po.series_depuis_collecte(res["collecte"], p)
        ctx = po.contexte_depuis_collecte(res["collecte"], p)
        for k in ("SU", "MC"):
            self.assertEqual(series[k]["anomalies"], [])
            self.assertEqual(po.controle_cloture(ctx, k, SEANCE, p["univers"][k], series[k]["c"][-1]), (None, ""))
        self.assertEqual(series["CAC40"]["anomalies"], [])

    def test_observations_a_deux_sources_distinctes(self):
        res, _, _ = collecter()
        obs = [o for o in res["collecte"]["observations"] if o["cle"] == "SU"]
        self.assertEqual(sorted(o["source_nom"] for o in obs), [pc.NOM_COURTIER, pc.NOM_YAHOO])
        for o in obs:
            self.assertEqual((o["source_type"], o["extraction"], o["date_obs"]), ("secondaire", "extrait_textuel", "2026-12-07"))
            self.assertTrue(o["url"].startswith("https://"))
        self.assertFalse([o for o in res["collecte"]["observations"] if o["cle"] == "CAC40"])

    def test_barre_completee_avec_confirmation(self):
        reponses, hist = monde(sans_cloture=("SU",))
        res, _, _ = collecter(reponses)
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["SU"]["yahoo"]["statut"], "COMPLETEE")
        self.assertEqual(d["resume"]["barres_completees"], 1)
        self.assertEqual(res["collecte"]["series"]["SU"]["barres"][-1][4], hist["SU"][-1][4])
        self.assertTrue(d["lignes"]["SU"]["cloture"]["suffit"])

    def test_barre_non_completee_sans_confirmation_du_courtier(self):
        reponses, _ = monde(sans_cloture=("SU",), page_courtier=False)
        res, _, _ = collecter(reponses)
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["SU"]["yahoo"]["statut"], "INCOMPLETE_NON_COMPLETEE")
        self.assertEqual(res["collecte"]["series"]["SU"]["barres"][-1][0], "2026-12-04")      # la série s'arrête la veille : le moteur bloquera
        self.assertIn("NON_CONFIRMEE_PAR_LE_COURTIER", d["resume"]["incidents"])
        self.assertFalse(d["lignes"]["SU"]["cloture"]["suffit"])
        # La clôture de la veille ne devient jamais l'observation du jour : aucune observation pour cette ligne.
        self.assertEqual([o for o in res["collecte"]["observations"] if o["cle"] == "SU"], [])
        p = params()
        series = po.series_depuis_collecte(res["collecte"], p)
        ctx = po.contexte_depuis_collecte(res["collecte"], p)
        v = po.verdict_setup("SU", p["univers"]["SU"], series["SU"], series["CAC40"], ctx, p)
        self.assertEqual((v["verdict"], "SERIE_PERIMEE" in v["motifs"]), ("NO_TRADE", True))

    def test_serie_sans_barre_du_jour(self):
        # Yahoo s'arrête à la séance précédente (rien pour le jour, pas même une barre sans clôture) : la ligne est ABSENTE, sans observation Yahoo.
        reponses, hist = monde()
        reponses[url_y("SU.PA")] = (200, pc.synthetique_yahoo("SU.PA", hist["SU"][:-1]))
        res, _, _ = collecter(reponses)
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["SU"]["yahoo"]["statut"], "ABSENTE")
        self.assertEqual(res["collecte"]["series"]["SU"]["barres"][-1][0], hist["SU"][-2][0].isoformat())
        self.assertEqual([o["source_nom"] for o in res["collecte"]["observations"] if o["cle"] == "SU"], [pc.NOM_COURTIER])
        self.assertEqual((d["resume"]["series_du_jour"], d["resume"]["recoupees"]), (1, 1))
        self.assertFalse(d["lignes"]["SU"]["cloture"]["suffit"])
        p = params()
        series = po.series_depuis_collecte(res["collecte"], p)
        ctx = po.contexte_depuis_collecte(res["collecte"], p)
        v = po.verdict_setup("SU", p["univers"]["SU"], series["SU"], series["CAC40"], ctx, p)
        self.assertEqual((v["verdict"], "SERIE_PERIMEE" in v["motifs"]), ("NO_TRADE", True))

    def test_page_du_courtier_d_un_autre_jour_ne_recoupe_pas(self):
        # Une clôture « (c) » d'une séance précédente garde sa propre date : elle ne vaut jamais confirmation de la séance du jour.
        reponses, hist = monde()
        veille = dt.datetime(2026, 12, 4, 17, 39, 14, tzinfo=PARIS)
        reponses[pc.url_courtier(pc.correspondance("SU", "action"))] = (200, pc.synthetique_courtier("1rPSU", "SU", hist["SU"][-2][4], veille))
        res, _, _ = collecter(reponses)
        obs = {o["source_nom"]: o for o in res["collecte"]["observations"] if o["cle"] == "SU"}
        self.assertEqual(obs[pc.NOM_COURTIER]["date_obs"], "2026-12-04")
        self.assertEqual(obs[pc.NOM_YAHOO]["date_obs"], "2026-12-07")
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["SU"]["cloture"], {"qualite": "PROBABLE", "suffit": False})
        self.assertEqual(d["resume"]["recoupees"], 1)

    def test_courtier_sans_cloture_ne_confirme_rien(self):
        reponses, _ = monde(sans_cloture=("SU",), cloture_courtier=False)
        res, _, _ = collecter(reponses)
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["SU"]["yahoo"]["statut"], "INCOMPLETE_NON_COMPLETEE")
        self.assertEqual(d["lignes"]["SU"]["courtier"]["statut"], "PAS_CLOTURE")
        self.assertFalse([o for o in res["collecte"]["observations"] if o["source_nom"] == pc.NOM_COURTIER])

    def test_indice_complete_seulement_s_il_est_confirme(self):
        reponses, hist = monde(indice_sans_cloture=True)
        res, _, site = collecter(reponses)
        self.assertEqual(res["diagnostic"]["lignes"]["CAC40"]["yahoo"]["statut"], "COMPLETEE")
        self.assertTrue(res["diagnostic"]["resume"]["indice_du_jour"])
        self.assertIn(pc.url_courtier(pc.correspondance("CAC40")), site.appels)
        reponses, _ = monde(indice_sans_cloture=True)
        del reponses[pc.url_courtier(pc.correspondance("CAC40"))]
        res, _, _ = collecter(reponses)
        self.assertEqual(res["diagnostic"]["lignes"]["CAC40"]["yahoo"]["statut"], "INCOMPLETE_NON_COMPLETEE")
        self.assertFalse(res["diagnostic"]["resume"]["indice_du_jour"])

    def test_deux_sources_en_desaccord_sont_gardees_telles_quelles(self):
        reponses, hist = monde()
        reponses[pc.url_courtier(pc.correspondance("SU", "action"))] = (200, pc.synthetique_courtier("1rPSU", "SU", hist["SU"][-1][4] * 1.01, APRES))
        res, _, _ = collecter(reponses)
        d = res["diagnostic"]["lignes"]["SU"]
        self.assertAlmostEqual(d["ecart"], 0.01, places=6)              # écart relatif à la clôture de la série, arrondi à 6 décimales
        self.assertEqual(d["cloture"], {"qualite": "DIVERGENTE", "suffit": False})
        self.assertEqual(res["diagnostic"]["resume"]["recoupees"], 1)

    def test_limite_de_debit_chez_yahoo_laisse_la_ligne_sans_serie(self):
        reponses, _ = monde()
        reponses[url_y("MC.PA")] = (429, b"")
        res, r, _ = collecter(reponses)
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["MC"]["yahoo"]["statut"], "LIMITE_DEBIT")
        self.assertNotIn("MC", res["collecte"]["series"])
        self.assertEqual(d["resume"]["incidents"], {"YAHOO_LIMITE_DEBIT": 1})
        self.assertEqual(d["resume"]["series_du_jour"], 1)

    def test_page_du_courtier_illisible(self):
        reponses, _ = monde()
        reponses[pc.url_courtier(pc.correspondance("SU", "action"))] = (200, b"<html>captcha</html>")
        res, _, _ = collecter(reponses)
        d = res["diagnostic"]
        self.assertEqual(d["lignes"]["SU"]["courtier"]["statut"], "ILLISIBLE")
        self.assertEqual(d["resume"]["incidents"], {"COURTIER_ILLISIBLE": 1})
        self.assertEqual(d["resume"]["recoupees"], 1)

    def test_yahoo_d_un_autre_symbole_est_refuse(self):
        reponses, hist = monde()
        reponses[url_y("SU.PA")] = (200, pc.synthetique_yahoo("MC.PA", hist["SU"]))
        res, _, _ = collecter(reponses)
        self.assertEqual(res["diagnostic"]["lignes"]["SU"]["yahoo"]["statut"], "ILLISIBLE")
        self.assertNotIn("SU", res["collecte"]["series"])

    def test_la_seance_cible_suit_l_heure(self):
        for instant, attendue in ((dt.datetime(2026, 12, 7, 17, 44, tzinfo=PARIS), dt.date(2026, 12, 4)),
                                  (dt.datetime(2026, 12, 7, 17, 45, tzinfo=PARIS), SEANCE),
                                  (dt.datetime(2026, 12, 8, 7, 20, tzinfo=PARIS), SEANCE)):
            r, _ = reseau({})
            self.assertEqual(pc.collecter(params(), instant, r)["seance"], attendue, instant)

    def test_les_barres_posterieures_sont_ignorees(self):
        reponses, hist = monde()
        futur = hist["SU"] + [(SEANCE + dt.timedelta(days=1), 1.0, 2.0, 0.5, 1.5, 1)]
        reponses[url_y("SU.PA")] = (200, pc.synthetique_yahoo("SU.PA", futur, cotation=(hist["SU"][-1][4], APRES)))
        res, _, _ = collecter(reponses)
        self.assertEqual(res["collecte"]["series"]["SU"]["barres"][-1][0], "2026-12-07")
        self.assertEqual(res["diagnostic"]["resume"]["incidents"], {"BARRE_POSTERIEURE_IGNOREE": 1})

    def test_la_barre_ferie_ecartee_est_notee_et_la_serie_reste_lisible(self):
        reponses, hist = monde()
        noel = dt.date(2025, 12, 25)
        ligne = sorted([*hist["SU"], (noel, 50.0, 50.0, 50.0, 50.0, 0)], key=lambda x: x[0])
        reponses[url_y("SU.PA")] = (200, pc.synthetique_yahoo("SU.PA", ligne, cotation=(hist["SU"][-1][4], APRES)))
        res, _, _ = collecter(reponses)
        self.assertEqual(res["diagnostic"]["resume"]["incidents"], {"BARRE_FERIE_ECARTEE": 1})
        series = po.series_depuis_collecte(res["collecte"], params())
        self.assertEqual(series["SU"]["anomalies"], [])

    def test_deterministe(self):
        a = json.dumps(collecter()[0]["collecte"], sort_keys=True)
        b = json.dumps(collecter()[0]["collecte"], sort_keys=True)
        self.assertEqual(a, b)

    def test_un_indice_inconnu_est_refuse_avant_toute_requete(self):
        p = params()
        p["indice_reference"] = "SPX"
        r, site = reseau({})
        with self.assertRaises(pc.ErreurCollecte) as cm:
            pc.collecter(p, SOIR, r)
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(site.appels, [])

    def test_aucune_donnee_personnelle_dans_les_requetes(self):
        _, _, site = collecter()
        for u in site.appels:
            self.assertRegex(u, r"^https://(query1\.finance\.yahoo\.com/v8/finance/chart/[%A-Z0-9.]+\?period1=\d+&period2=\d+&interval=1d&events=split"
                                r"|www\.boursorama\.com/(bourse/indices/)?cours/1r[PT][A-Z0-9]+/)$")


class TestLigneDeCommande(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dossier, True)
        self.params = os.path.join(self.dossier, "params.json")
        with open(self.params, "w", encoding="utf-8") as f:
            json.dump(prives(), f)
        self.empreinte = C.empreinte(prives())
        self.sortie = os.path.join(self.dossier, "sortie")

    def args(self, *plus, **kw):
        base = ["collecter", "--params", self.params, "--empreinte-params", kw.get("empreinte", self.empreinte),
                "--empreinte-coeur", kw.get("coeur", EMPREINTE_COEUR), "--coeur", CHEMIN_COEUR, "--poche", CHEMIN_POCHE,
                "--sortie", self.sortie, "--pause", "0", "--maintenant", "2026-12-07T17:40:00Z"]
        return base + list(plus)

    def lancer(self, argv, reponses=None):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), mock.patch.object(pc, "ouvrir_https", pc.SiteSynthetique(reponses or {})):
            code = pc.main(argv)
        return code, sortie.getvalue()

    def test_collecte_de_bout_en_bout(self):
        code, out = self.lancer(self.args(), monde()[0])
        self.assertEqual(code, 0, out)
        r = json.loads(out)
        self.assertEqual((r["seance"], r["series_du_jour"], r["recoupees"], r["requetes"]), ("2026-12-07", 2, 2, 5))
        self.assertEqual(sorted(os.listdir(self.sortie)), ["collecte.json", "collecte_diagnostic.json"])
        texte = lire_octets(os.path.join(self.sortie, "collecte.json")).decode("utf-8")
        self.assertEqual(texte.count("\n"), 1)                      # compact : une ligne
        col = json.loads(texte)
        self.assertEqual(r["empreinte_collecte"], C.empreinte(col))
        self.assertEqual(col["series"]["SU"]["barres"][-1][0], "2026-12-07")
        diag = lire_json(os.path.join(self.sortie, "collecte_diagnostic.json"))
        self.assertEqual(diag["resume"]["lignes"], 2)

    def test_la_sortie_est_lisible_par_le_moteur_en_ligne_de_commande(self):
        # Le fichier produit est celui que `scan` consomme : même contrôle de forme que la production.
        code, out = self.lancer(self.args(), monde()[0])
        self.assertEqual(code, 0, out)
        col = lire_json(os.path.join(self.sortie, "collecte.json"))
        p = params()
        self.assertEqual(sorted(po.series_depuis_collecte(col, p)), ["CAC40", "MC", "SU"])
        self.assertEqual(po.contexte_depuis_collecte(col, p)["seances"]["XPAR"], SEANCE)

    def test_rien_d_utilisable_sort_en_6_mais_ecrit_le_diagnostic(self):
        code, out = self.lancer(self.args(), {})
        self.assertEqual(code, 6, out)
        self.assertTrue(os.path.exists(os.path.join(self.sortie, "collecte_diagnostic.json")))

    def test_refus_de_parametres(self):
        code, out = self.lancer(self.args(empreinte="0" * 64))
        self.assertEqual(code, 2, out)
        self.assertIn("paramètres refusés", out)
        self.assertFalse(os.path.exists(self.sortie))
        mauvais = dict(prives(), capital_initial_eur=-1)
        with open(self.params, "w", encoding="utf-8") as f:
            json.dump(mauvais, f)
        code, out = self.lancer(self.args(empreinte=C.empreinte(mauvais)))
        self.assertEqual(code, 2, out)
        self.assertIn("paramètres invalides", out)

    def test_refus_d_empreinte_du_coeur_ou_de_la_poche(self):
        code, _ = self.lancer(self.args(coeur="0" * 64))
        self.assertEqual(code, 3)
        code, _ = self.lancer(self.args("--empreinte-poche", "0" * 64))
        self.assertEqual(code, 3)
        code, _ = self.lancer(self.args("--empreinte-poche", EMPREINTE_POCHE), monde()[0])
        self.assertEqual(code, 0)

    def test_entrees_et_options_refusees(self):
        os.remove(self.params)
        self.assertEqual(self.lancer(self.args())[0], 5)
        with open(self.params, "w", encoding="utf-8") as f:
            json.dump(prives(), f)
        self.assertEqual(self.lancer(self.args("--maintenant", "hier"))[0], 2)
        for plus in (["--pause", "-1"], ["--attente-429", "-1"], ["--historique-jours", "10"], ["--historique-jours", "99999"]):
            self.assertEqual(self.lancer(self.args(*plus))[0], 2, plus)

    def test_sortie_impossible_a_ecrire(self):
        fichier = os.path.join(self.dossier, "un_fichier")
        open(fichier, "w").close()
        self.sortie = os.path.join(fichier, "sous-dossier")
        code, out = self.lancer(self.args(), monde()[0])
        self.assertEqual(code, 5, out)

    def test_le_cache_evite_de_redemander(self):
        cache = os.path.join(self.dossier, "cache")
        reponses = monde()[0]
        site = pc.SiteSynthetique(reponses)
        for _ in range(2):
            sortie = io.StringIO()
            with contextlib.redirect_stdout(sortie), mock.patch.object(pc, "ouvrir_https", site):
                self.assertEqual(pc.main(self.args("--cache", cache)), 0)
        self.assertEqual(len(site.appels), 5)                        # la seconde collecte est relue du cache

    def test_version_et_selftest_sous_isolation(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        for cmd in (["version"], ["selftest"]):
            r = subprocess.run([sys.executable, "-I", CHEMIN_MODULE, *cmd], capture_output=True, text=True, cwd=self.dossier, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(subprocess.run([sys.executable, "-I", CHEMIN_MODULE, "version"], capture_output=True, text=True, cwd=self.dossier,
                                                   env=env).stdout)["poche_offensive"], EMPREINTE_POCHE)

    def test_la_ligne_de_commande_refuse_une_empreinte_fausse_sous_isolation(self):
        r = subprocess.run([sys.executable, "-I", CHEMIN_MODULE, "collecter", "--params", self.params, "--empreinte-params", "0" * 64,
                            "--empreinte-coeur", EMPREINTE_COEUR, "--sortie", self.sortie], capture_output=True, text=True, cwd=self.dossier, timeout=120)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class TestAutoTest(unittest.TestCase):
    def test_selftest(self):
        r = pc.selftest()
        self.assertTrue(r["ok"], [c for c in r["controles"] if not c["ok"]])
        self.assertGreaterEqual(len(r["controles"]), 18)


if __name__ == "__main__":
    unittest.main()
