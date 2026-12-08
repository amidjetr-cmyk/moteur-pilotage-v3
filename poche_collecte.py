#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
poche_collecte.py : collecte quotidienne de la poche offensive (Phase 6).

Produit `collecte.json` (séries journalières ajustées des splits + observations de clôture à deux sources) pour la dernière séance
close, et `collecte_diagnostic.json` (ce qui a marché ou non, ligne par ligne). Bibliothèque standard seulement (Python 3.10+).

Ce que ce module ne fait pas : il ne lit ni n'écrit aucun état, ne passe aucun ordre, ne cherche aucun fait (résultats, actualité :
c'est le travail de l'agent, voir CONTRAT_AGENT.md) et ne contient aucune donnée personnelle : l'univers vient du bloc privé de
paramètres passé en argument. Il ne fait que des lectures, lentes (une pause entre deux requêtes), vers deux sites publics, sans
contournement : un refus de débit (429) arrête la source, il n'est jamais forcé.

Sources.
  1. Yahoo Finance, API graphique (chart v8) : barres journalières ouverture-haut-bas-clôture-volume, ajustées des splits.
  2. La page de cotation du courtier (Boursorama) : cours structuré de la page, daté, avec le marqueur « (c) » quand il s'agit de la
     clôture. Deuxième source gratuite, sans API ; elle donne la même clôture que Yahoo.
Les deux entrent dans `observations` : la clôture d'une ligne n'est recoupée que si les deux concordent (règle du cœur, inchangée).

La clôture manquante. Yahoo sert parfois la barre de la dernière séance avec une clôture vide (null) pendant des heures, alors que sa
cotation (`meta.regularMarketPrice`) porte déjà le cours de clôture. La barre n'est complétée que si TOUT ce qui suit est vrai :
ouverture, haut et bas présents ; cotation datée de la séance cible et postérieure à la fin de l'enchère de clôture ; cotation dans
[bas, haut] ; clôture du courtier lue avec « (c) », datée de la séance cible et égale à la cotation (écart ≤ 0,05 %). Sinon la barre
est écartée et la ligne reste sans barre du jour (le moteur la bloque : « une donnée douteuse n'avance pas l'état »).

Autres écarts, tous notés dans le diagnostic : barres d'un jour férié (prix plats, volume nul : artefact de Yahoo) écartées ; barres
incomplètes anciennes ou doubles divergentes écartées (le moteur signale alors la séance manquante) ; barres postérieures à la séance
cible ignorées.

    python3 -I poche_collecte.py selftest
    python3 -I poche_collecte.py version
    python3 -I poche_collecte.py collecter --params params.json --empreinte-params <…> --empreinte-coeur <…> [--empreinte-poche <…>] --sortie dossier
"""
import argparse
import datetime as dt
import hashlib
import html
import http.client
import json
import math
import os
import re
import sys
import tempfile
import time
import types
import urllib.error
import urllib.parse
import urllib.request
import zlib
import zoneinfo

VERSION = "1.0.0"
PARIS = zoneinfo.ZoneInfo("Europe/Paris")
UTC = dt.timezone.utc
UN_JOUR = dt.timedelta(days=1)

AGENT = "moteur-pilotage-collecte/1"            # nom d'outil générique : aucune coordonnée personnelle dans les requêtes
HOTES = ("query1.finance.yahoo.com", "www.boursorama.com")
OCTETS_MAX = 6_000_000                           # borne d'une réponse, après décompression
PAUSE_DEFAUT = 3.0                               # secondes entre deux requêtes, tous sites confondus
ATTENTE_429_DEFAUT = 90.0                        # attente avant l'unique reprise d'une requête refusée pour débit
REFUS_MAX = 3                                    # refus de débit successifs après lesquels la source est abandonnée pour la collecte
TTL_CACHE_S = 3600                               # un cache sert à reprendre une collecte interrompue, pas à la rejouer le lendemain
HISTORIQUE_JOURS_DEFAUT = 800                    # jours calendaires d'historique demandés (≈ 550 séances)
MARGE_ENCHERE_MIN = 5                            # fin de l'enchère de clôture, après l'heure de clôture du calendrier
TOLERANCE_CONFIRMATION = 0.0005                  # écart relatif toléré entre la cotation de Yahoo et la clôture du courtier pour compléter une barre
ECART_AFFICHAGE = 1e-6                           # écart relatif toléré entre le cours affiché de la page et son cours structuré
CLE_SIMPLE = re.compile(r"[A-Z0-9]{1,12}")
INDICES_CONNUS = {"CAC40": {"yahoo": "^FCHI", "boursorama": "1rPCAC", "page": "indice"}}
SOURCE_SERIES = "Yahoo Finance (API chart v8, ajustée des splits)"
NOM_YAHOO, NOM_COURTIER = "Yahoo Finance", "Boursorama"
INCIDENTS_MAX = 10                               # par ligne et par code, dans le diagnostic

RE_INIT = re.compile(r'data-ist-init="([^"]{1,6000})"')
RE_ISIN = re.compile(r'class="c-faceplate__isin">\s*([A-Z]{2}[A-Z0-9]{9}[0-9])\s+([A-Z0-9.\-]{1,12})\s*<')
RE_PRIX = re.compile(r'class="c-faceplate__price[^"]*">\s*<span[^>]*data-ist-last[^>]*>([^<]{1,20})</span>'
                     r'(\s*<span class="c-faceplate__settle">\s*\(c\)\s*</span>)?')
RE_INSTANT = re.compile(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})")


class ErreurCollecte(Exception):
    """Refus avec un code de sortie : 2 paramètres, 3 empreinte d'un fichier de code, 5 entrée ou sortie illisible, 6 rien d'utilisable."""

    def __init__(self, code: int, message: str, **details):
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


# ════════════════════════════════════════════════════════════════════════════
# 0. Chargement du code vérifié
# ════════════════════════════════════════════════════════════════════════════

_PO = None


def sha256_octets(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def empreinte_fichier(chemin: str) -> str:
    with open(chemin, "rb") as f:
        return sha256_octets(f.read())


def charger_poche(chemin=None, empreinte_attendue=None):
    """Charge poche_offensive.py depuis `chemin` (par défaut : à côté de ce fichier). `python3 -I` n'ajoute pas le dossier du script
    à sys.path : un `import` échouerait. Les octets lus sont ceux qui sont (éventuellement) vérifiés puis exécutés."""
    global _PO
    chemin = chemin or os.path.join(os.path.dirname(os.path.abspath(__file__)), "poche_offensive.py")
    try:
        with open(chemin, "rb") as f:
            source = f.read()
    except OSError as e:
        raise ErreurCollecte(3, f"poche_offensive.py illisible : {chemin} ({e})")
    h = sha256_octets(source)
    if empreinte_attendue is not None and h != str(empreinte_attendue).strip().lower():
        raise ErreurCollecte(3, f"empreinte de poche_offensive.py différente de celle annoncée : {h}")
    mod = types.ModuleType("poche_offensive_collecte")
    mod.__file__ = chemin
    avant = sys.modules.get("poche_offensive_collecte")
    sys.modules["poche_offensive_collecte"] = mod
    try:
        exec(compile(source, chemin, "exec", dont_inherit=True), mod.__dict__)
    except Exception as e:
        if avant is None:
            sys.modules.pop("poche_offensive_collecte", None)
        else:
            sys.modules["poche_offensive_collecte"] = avant
        raise ErreurCollecte(3, f"poche_offensive.py inexécutable : {e}")
    _PO = mod
    return mod, h


def poche():
    if _PO is None:
        charger_poche()
    return _PO


# ════════════════════════════════════════════════════════════════════════════
# 1. Correspondances et adresses
# ════════════════════════════════════════════════════════════════════════════

def correspondance(cle: str, type_instrument=None) -> dict:
    """Codes de la valeur chez les deux sources. Une clé de l'univers est le mnémonique Euronext (« SU ») : Yahoo `SU.PA`, page du
    courtier `1rPSU` (action) ou `1rTSU` (ETF). Un indice se déclare dans INDICES_CONNUS. Toute autre clé est refusée : une clé
    ne devient jamais un morceau d'adresse sans avoir été contrôlée."""
    if type_instrument is None:
        if cle in INDICES_CONNUS:
            return dict(INDICES_CONNUS[cle])
        raise ErreurCollecte(2, f"indice {cle[:30]} : sans correspondance connue (INDICES_CONNUS)")
    if not CLE_SIMPLE.fullmatch(cle):
        raise ErreurCollecte(2, f"clé {cle[:30]} : sans correspondance (majuscules et chiffres, 12 au plus)")
    return {"yahoo": f"{cle}.PA", "boursorama": ("1rT" if type_instrument == "etf" else "1rP") + cle, "page": "cours"}


def url_yahoo(symbole: str, debut: dt.date, fin: dt.date) -> str:
    p1 = int(dt.datetime.combine(debut, dt.time(), UTC).timestamp())
    p2 = int(dt.datetime.combine(fin, dt.time(), UTC).timestamp())
    return (f"https://{HOTES[0]}/v8/finance/chart/{urllib.parse.quote(symbole, safe='')}"
            f"?period1={p1}&period2={p2}&interval=1d&events=split")


def url_courtier(corr: dict) -> str:
    base = "bourse/indices/cours" if corr["page"] == "indice" else "cours"
    return f"https://{HOTES[1]}/{base}/{corr['boursorama']}/"


# ════════════════════════════════════════════════════════════════════════════
# 2. Réseau : lectures lentes, bornées, sans contournement
# ════════════════════════════════════════════════════════════════════════════

class _MemeHote(urllib.request.HTTPRedirectHandler):
    """Une redirection n'est suivie que vers le même hôte, en https."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        a, b = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if b.scheme != "https" or b.hostname != a.hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def ouvrir_https(url: str, delai: float = 40.0):
    """Une lecture : (statut, octets). Statut 0 : échec de transport, adresse refusée ou réponse trop grande (gzip décompressé compris)."""
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.hostname not in HOTES:
        return 0, b""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip", "Accept-Language": "fr-FR,fr;q=0.8,en;q=0.5"})
    try:
        with urllib.request.build_opener(_MemeHote()).open(req, timeout=delai) as r:
            statut, brut = r.status, r.read(OCTETS_MAX + 1)
            gz = (r.headers.get("Content-Encoding") or "").lower() == "gzip"
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
        return 0, b""
    if len(brut) > OCTETS_MAX:
        return 0, b""
    if gz:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            brut = d.decompress(brut, OCTETS_MAX + 1)
        except zlib.error:
            return 0, b""
        if len(brut) > OCTETS_MAX or d.unconsumed_tail:
            return 0, b""
    return statut, brut


class Reseau:
    """Pause minimale entre deux requêtes, une seule reprise après un refus de débit (après une longue attente), abandon d'un site
    après REFUS_MAX refus de débit successifs. Rien d'autre : pas de rotation d'adresse, pas d'en-tête trompeur."""

    def __init__(self, ouvrir=None, pause=PAUSE_DEFAUT, attente_429=ATTENTE_429_DEFAUT, dormir=time.sleep, horloge=time.monotonic,
                 cache=None, ttl=TTL_CACHE_S, maintenant=time.time):
        self.ouvrir, self.pause, self.attente_429 = ouvrir or ouvrir_https, pause, attente_429
        self.dormir, self.horloge, self.cache, self.ttl, self.maintenant = dormir, horloge, cache, ttl, maintenant
        self.requetes, self.derniere, self.refus, self.arretes = 0, None, {}, set()

    def _attendre(self) -> None:
        if self.derniere is not None:
            reste = self.pause - (self.horloge() - self.derniere)
            if reste > 0:
                self.dormir(reste)

    def _chemin_cache(self, url: str):
        return os.path.join(self.cache, sha256_octets(url.encode("utf-8"))[:32] + ".bin") if self.cache else None

    def lire(self, url: str):
        """(octets, None) ou (None, code d'incident) : LIMITE_DEBIT, RESEAU, HTTP_<statut> ou REPONSE_VIDE."""
        hote = urllib.parse.urlsplit(url).hostname
        if hote in self.arretes:
            return None, "LIMITE_DEBIT"
        chemin = self._chemin_cache(url)
        if chemin and os.path.isfile(chemin):
            try:
                if self.maintenant() - os.path.getmtime(chemin) <= self.ttl:
                    with open(chemin, "rb") as f:
                        return f.read(), None
            except OSError:
                pass
        for essai in (1, 2):
            self._attendre()
            statut, octets = self.ouvrir(url)
            self.requetes += 1
            self.derniere = self.horloge()
            if statut == 200:
                if not octets:
                    return None, "REPONSE_VIDE"
                self.refus[hote] = 0
                if chemin:
                    try:
                        os.makedirs(self.cache, exist_ok=True)
                        with open(chemin, "wb") as f:
                            f.write(octets)
                    except OSError:
                        pass
                return octets, None
            if statut == 429:
                if essai == 1:
                    self.dormir(self.attente_429)
                    continue
                self.refus[hote] = self.refus.get(hote, 0) + 1
                if self.refus[hote] >= REFUS_MAX:
                    self.arretes.add(hote)
                return None, "LIMITE_DEBIT"
            return None, "RESEAU" if statut == 0 else f"HTTP_{statut}"
        return None, "LIMITE_DEBIT"


# ════════════════════════════════════════════════════════════════════════════
# 3. Lecture des réponses
# ════════════════════════════════════════════════════════════════════════════

def _positif(x):
    """Nombre fini strictement positif, sinon None (un prix absent, nul ou négatif n'est pas un prix)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) and x > 0 else None


def lire_yahoo(octets: bytes, symbole: str):
    """Réponse de l'API chart : (lignes, meta). Une ligne : (date, ouverture, haut, bas, clôture, volume), None pour une valeur absente.
    ValueError si la réponse est illisible, d'un autre symbole, ou d'une autre devise ou place que l'euro à Paris."""
    try:
        chart = json.loads(octets.decode("utf-8"))["chart"]
        if chart.get("error"):
            raise ValueError("erreur annoncée par la source")
        r = chart["result"][0]
        meta, horodatages, q = r["meta"], r.get("timestamp") or [], r["indicators"]["quote"][0]
        colonnes = [q[k] for k in ("open", "high", "low", "close", "volume")]
        if not isinstance(horodatages, list) or not all(isinstance(x, list) and len(x) == len(horodatages) for x in colonnes):
            raise ValueError("colonnes de longueurs différentes")
        if not isinstance(meta, dict):
            raise ValueError("méta absente")
    except (KeyError, IndexError, TypeError, AttributeError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"réponse illisible ({type(e).__name__})") from e
    if str(meta.get("symbol", "")).upper() != symbole.upper():
        raise ValueError("symbole différent de celui demandé")
    if meta.get("currency") != "EUR" or meta.get("exchangeName") != "PAR":
        raise ValueError("devise ou place différente (euro à Paris attendu)")
    lignes = []
    for i, t in enumerate(horodatages):
        if isinstance(t, bool) or not isinstance(t, int):
            raise ValueError("horodatage illisible")
        try:
            d = dt.datetime.fromtimestamp(t, PARIS).date()
        except (OverflowError, OSError, ValueError):
            raise ValueError("horodatage hors bornes")
        v = colonnes[4][i]
        v = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0 else None
        lignes.append((d, _positif(colonnes[0][i]), _positif(colonnes[1][i]), _positif(colonnes[2][i]), _positif(colonnes[3][i]), v))
    return lignes, meta


def _nombre_fr(texte: str) -> float:
    return float(texte.replace(" ", "").replace(" ", "").replace(" ", "").replace(",", "."))


def lire_courtier(octets: bytes, code: str, mnemonique=None) -> dict:
    """Page de cotation du courtier : {valeur, date, heure, cloture, isin}. `cloture` est vrai si le marqueur « (c) » suit le cours affiché.
    Le cours structuré de la page (JSON `data-ist-init` du code demandé) doit égaler le cours affiché ; si `mnemonique` est donné, le
    mnémonique de la page doit l'égaler. ValueError sinon : une page qui ne ressemble pas à ce qu'on attend ne donne aucune clôture."""
    texte = octets.decode("utf-8", errors="replace")
    cotation = None
    for brut in RE_INIT.findall(texte):
        try:
            j = json.loads(html.unescape(brut))
        except ValueError:
            continue
        if isinstance(j, dict) and j.get("symbol") == code:
            cotation = j
            break
    if cotation is None:
        raise ValueError("cotation de la valeur absente de la page")
    valeur = _positif(cotation.get("last"))
    m = RE_INSTANT.fullmatch(cotation.get("tradeDate") if isinstance(cotation.get("tradeDate"), str) else "")
    if valeur is None or m is None:
        raise ValueError("cours ou date de cotation illisible")
    try:
        date = dt.date.fromisoformat(m.group(1))
    except ValueError:
        raise ValueError("date de cotation illisible")
    px = RE_PRIX.search(texte)
    if px is None:
        raise ValueError("bloc de cotation absent")
    try:
        affiche = _nombre_fr(px.group(1))
    except ValueError:
        raise ValueError("cours affiché illisible")
    if abs(affiche / valeur - 1) > ECART_AFFICHAGE:
        raise ValueError("cours affiché différent du cours structuré")
    isin = RE_ISIN.search(texte)
    if mnemonique is not None and (isin is None or isin.group(2) != mnemonique):
        raise ValueError("la page est celle d'une autre valeur")
    return {"valeur": valeur, "date": date, "heure": m.group(2), "cloture": px.group(2) is not None, "isin": isin.group(1) if isin else None}


# ════════════════════════════════════════════════════════════════════════════
# 4. Barres : écarts, clôture manquante
# ════════════════════════════════════════════════════════════════════════════

def construire_barres(lignes, seance: dt.date, est_seance) -> tuple:
    """Barres complètes jusqu'à la séance cible. Renvoie (barres, incomplete, incidents) : `incomplete` est la ligne de la séance cible
    privée de sa clôture (à compléter ou écarter), `incidents` une liste de (code, date). Écartées : barres d'un jour férié aux prix plats
    et au volume nul, barres incomplètes anciennes, dates doubles divergentes. Ignorées : barres postérieures à la séance cible."""
    incidents, par_date = [], {}
    for ligne in lignes:
        if ligne[0] > seance:
            incidents.append(("BARRE_POSTERIEURE_IGNOREE", ligne[0]))
            continue
        par_date.setdefault(ligne[0], []).append(ligne)
    barres, incomplete = [], None
    for d in sorted(par_date):
        completes = [x for x in par_date[d] if None not in x[1:5]]
        if completes:
            if any(x[1:5] != completes[0][1:5] for x in completes[1:]):
                incidents.append(("BARRE_DOUBLE_DIVERGENTE", d))
                continue
            x = completes[0]
            if d.weekday() < 5 and not est_seance(d) and x[1] == x[2] == x[3] == x[4] and not x[5]:
                incidents.append(("BARRE_FERIE_ECARTEE", d))
                continue
            barres.append(x)
        elif d == seance:
            incomplete = max(par_date[d], key=lambda x: sum(v is not None for v in x[1:]))
        else:
            incidents.append(("BARRE_INCOMPLETE_ECARTEE", d))
    return barres, incomplete, incidents


def cotation_apres_cloture(meta: dict, seance: dt.date, limite: dt.datetime):
    """(prix, None) si la cotation de la méta est celle de la séance cible, postérieure à `limite` (fin de l'enchère de clôture) ;
    sinon (None, code du motif)."""
    t, prix = meta.get("regularMarketTime"), _positif(meta.get("regularMarketPrice"))
    if prix is None or isinstance(t, bool) or not isinstance(t, int):
        return None, "COTATION_ABSENTE"
    try:
        instant = dt.datetime.fromtimestamp(t, UTC)
    except (OverflowError, OSError, ValueError):
        return None, "COTATION_ABSENTE"
    if instant.astimezone(PARIS).date() != seance:
        return None, "COTATION_AUTRE_JOUR"
    if instant < limite:
        return None, "COTATION_AVANT_CLOTURE"
    return prix, None


def completer_barre(incomplete, meta: dict, seance: dt.date, limite: dt.datetime, confirmation):
    """Complète la barre de la séance cible privée de sa clôture, ou la refuse. Renvoie (barre, motifs) ; barre None si un motif subsiste.
    `confirmation` : lecture de la page du courtier (lire_courtier), ou None."""
    d, o, h, b, _, v = incomplete
    motifs = []
    if None in (o, h, b):
        motifs.append("BARRE_SANS_OHLC")
    prix, motif = cotation_apres_cloture(meta, seance, limite)
    if prix is None:
        motifs.append(motif)
    elif None not in (o, h, b) and not b <= prix <= h:
        motifs.append("COTATION_HORS_BARRE")
    if not confirmation or not confirmation["cloture"] or confirmation["date"] != seance:
        motifs.append("NON_CONFIRMEE_PAR_LE_COURTIER")
    elif prix is not None and abs(confirmation["valeur"] / prix - 1) > TOLERANCE_CONFIRMATION:
        motifs.append("CONFIRMATION_DIVERGENTE")
    return (None, motifs) if motifs else ((d, o, h, b, prix, v), [])


# ════════════════════════════════════════════════════════════════════════════
# 5. Collecte
# ════════════════════════════════════════════════════════════════════════════

def _ajouter(entree: dict, code: str, detail=None) -> None:
    """Un incident de la ligne : le total par code est exact, le détail est gardé pour les INCIDENTS_MAX premiers seulement."""
    entree["nombre"][code] = entree["nombre"].get(code, 0) + 1
    if entree["nombre"][code] <= INCIDENTS_MAX:
        entree["incidents"].append({"code": code, **({"detail": detail} if detail is not None else {})})


def collecter(p: dict, maintenant: dt.datetime, reseau: Reseau, historique_jours: int = HISTORIQUE_JOURS_DEFAUT) -> dict:
    """Collecte de la dernière séance close avant `maintenant`. Renvoie {seance, collecte, diagnostic}. Le cœur et la poche sont chargés."""
    po = poche()
    c = po.coeur()
    maintenant = maintenant.astimezone(UTC)
    seance = c.derniere_seance_cloturee(maintenant, "XPAR")
    limite = c.heure_cloture(seance, "XPAR") + dt.timedelta(minutes=MARGE_ENCHERE_MIN)
    debut, fin = seance - dt.timedelta(days=historique_jours), seance + 2 * UN_JOUR
    univers = p["univers"]
    indices = sorted({p["indice_reference"]} | {u["indice"] for u in univers.values() if u.get("indice")})
    cles = indices + sorted(univers)
    corr = {k: correspondance(k, None if k in indices else univers[k]["type"]) for k in cles}
    est_seance = lambda d: c.est_seance(d, "XPAR")
    diag = {k: {"yahoo": {"statut": None}, "courtier": {"statut": None}, "incidents": [], "nombre": {}} for k in cles}

    # 1. Yahoo : séries
    lues = {}
    for k in cles:
        octets, inc = reseau.lire(url_yahoo(corr[k]["yahoo"], debut, fin))
        if inc:
            diag[k]["yahoo"]["statut"] = inc
            continue
        try:
            lignes, meta = lire_yahoo(octets, corr[k]["yahoo"])
        except ValueError as e:
            diag[k]["yahoo"]["statut"] = "ILLISIBLE"
            _ajouter(diag[k], "YAHOO_ILLISIBLE", str(e)[:120])
            continue
        barres, incomplete, incidents = construire_barres(lignes, seance, est_seance)
        for code, d in incidents:
            _ajouter(diag[k], code, d.isoformat())
        lues[k] = {"barres": barres, "incomplete": incomplete, "meta": meta}

    # 2. Page du courtier : une lecture par ligne ; pour un indice, seulement s'il faut compléter sa barre du jour
    confirmations = {}
    for k in cles:
        if k in indices and not (k in lues and lues[k]["incomplete"] is not None):
            continue
        octets, inc = reseau.lire(url_courtier(corr[k]))
        if inc:
            diag[k]["courtier"]["statut"] = inc
            continue
        try:
            conf = lire_courtier(octets, corr[k]["boursorama"], None if k in indices else k)
        except ValueError as e:
            diag[k]["courtier"]["statut"] = "ILLISIBLE"
            _ajouter(diag[k], "COURTIER_ILLISIBLE", str(e)[:120])
            continue
        confirmations[k] = conf
        diag[k]["courtier"].update({"statut": "CLOTURE" if conf["cloture"] else "PAS_CLOTURE", "valeur": conf["valeur"],
                                    "date": conf["date"].isoformat(), "heure": conf["heure"]})
        if not conf["cloture"]:
            _ajouter(diag[k], "COURTIER_PAS_CLOTURE")

    # 3. Séries finales et observations
    series, observations = {}, []
    for k in cles:
        if k not in lues:
            continue
        barres, incomplete, meta = lues[k]["barres"], lues[k]["incomplete"], lues[k]["meta"]
        statut = "COMPLETE" if barres and barres[-1][0] == seance else "ABSENTE"
        if incomplete is not None:
            barre, motifs = completer_barre(incomplete, meta, seance, limite, confirmations.get(k))
            if barre is None:
                statut = "INCOMPLETE_NON_COMPLETEE"
                for m in motifs:
                    _ajouter(diag[k], m)
            else:
                barres, statut = barres + [barre], "COMPLETEE"
        diag[k]["yahoo"].update({"statut": statut, "barres": len(barres), "premiere": barres[0][0].isoformat() if barres else None,
                                 "derniere": barres[-1][0].isoformat() if barres else None})
        series[k] = {"marche": "XPAR", "ajuste_splits": True, "source": SOURCE_SERIES,
                     "barres": [[x[0].isoformat(), x[1], x[2], x[3], x[4], x[5]] for x in barres]}
        if k in indices:
            continue
        if statut in ("COMPLETE", "COMPLETEE"):
            observations.append({"cle": k, "valeur": barres[-1][4], "date_obs": seance.isoformat(), "source_nom": NOM_YAHOO,
                                 "source_type": "secondaire", "extraction": "extrait_textuel", "url": url_yahoo(corr[k]["yahoo"], debut, fin)})
        conf = confirmations.get(k)
        if conf and conf["cloture"]:
            observations.append({"cle": k, "valeur": conf["valeur"], "date_obs": conf["date"].isoformat(), "source_nom": NOM_COURTIER,
                                 "source_type": "secondaire", "extraction": "extrait_textuel", "url": url_courtier(corr[k])})
            if statut in ("COMPLETE", "COMPLETEE"):
                diag[k]["ecart"] = round(abs(conf["valeur"] / barres[-1][4] - 1), 6)

    # 4. Diagnostic : la règle du cœur, appliquée telle quelle
    collecte = {"run": {"run_id": f"{seance.isoformat()}-{maintenant:%H%M}", "maintenant": maintenant.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "declencheur": "planifie", "collecteur": {"version": VERSION, "sha256": empreinte_fichier(os.path.abspath(__file__))}},
                "series": series, "observations": observations, "faits": {}}
    recoupees = 0
    for k in sorted(univers):
        q = c.valider_observations(observations, k, seance, univers[k]["type"], None, 0, {"sources_min": 2})
        diag[k]["cloture"] = {"qualite": q["qualite"], "suffit": bool(c.qualite_suffit_pour_transition(q))}
        recoupees += diag[k]["cloture"]["suffit"]
    codes = {}
    for k in cles:
        for code, n in diag[k]["nombre"].items():
            codes[code] = codes.get(code, 0) + n
        for source, prefixe in (("yahoo", "YAHOO_"), ("courtier", "COURTIER_")):
            st = diag[k][source]["statut"]
            if st in ("LIMITE_DEBIT", "RESEAU", "REPONSE_VIDE") or str(st).startswith("HTTP_"):
                codes[prefixe + st] = codes.get(prefixe + st, 0) + 1
    diagnostic = {"version": VERSION, "seance": seance.isoformat(), "maintenant": collecte["run"]["maintenant"],
                  "limite_cotation": limite.strftime("%Y-%m-%dT%H:%M:%SZ"), "requetes": reseau.requetes,
                  "sources_arretees": sorted(reseau.arretes), "lignes": {k: diag[k] for k in cles},
                  "resume": {"lignes": len(univers), "series_du_jour": sum(1 for k in sorted(univers) if diag[k]["yahoo"]["statut"] in ("COMPLETE", "COMPLETEE")),
                             "barres_completees": sum(1 for k in cles if diag[k]["yahoo"]["statut"] == "COMPLETEE"),
                             "recoupees": recoupees, "indice_du_jour": all(diag[k]["yahoo"]["statut"] in ("COMPLETE", "COMPLETEE") for k in indices),
                             "incidents": dict(sorted(codes.items()))}}
    return {"seance": seance, "collecte": collecte, "diagnostic": diagnostic}


# ════════════════════════════════════════════════════════════════════════════
# 6. Ligne de commande
# ════════════════════════════════════════════════════════════════════════════

def _lire(chemin: str):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        raise ErreurCollecte(5, f"{chemin} illisible : {e}")


def _ecrire(dossier: str, nom: str, objet, compact: bool) -> str:
    chemin = os.path.join(dossier, nom)
    texte = (json.dumps(objet, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if compact
             else json.dumps(objet, ensure_ascii=False, sort_keys=True, indent=1)) + "\n"
    try:
        os.makedirs(dossier, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dossier, prefix=nom + ".")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texte)
        os.replace(tmp, chemin)
    except OSError as e:
        raise ErreurCollecte(5, f"{chemin} impossible à écrire : {e}")
    return chemin


def _preparer(x):
    """Poche et cœur vérifiés, paramètres contrôlés (empreinte, garde-fous). Renvoie p."""
    po, _ = charger_poche(x.poche, x.empreinte_poche)
    try:
        po.charger_coeur(x.coeur, x.empreinte_coeur)
    except po.ErreurCoeur as e:
        raise ErreurCollecte(3, str(e))
    prives = _lire(x.params)
    ctrl = po.coeur().controle_params(prives, x.empreinte_params)
    if not ctrl["conforme"]:
        raise ErreurCollecte(2, "paramètres refusés : " + ctrl["motif"], empreinte=ctrl["empreinte"])
    p = po.charger_params(prives)
    erreurs = po.valider_params(p)
    if erreurs:
        raise ErreurCollecte(2, "paramètres invalides : " + " ; ".join(erreurs), erreurs=erreurs)
    return p


def _commande_collecter(x) -> int:
    p = _preparer(x)
    if x.maintenant:
        try:
            maintenant = poche().coeur().lire_instant(x.maintenant)
        except (ValueError, TypeError) as e:
            raise ErreurCollecte(2, f"--maintenant : instant illisible ({e})")
    else:
        maintenant = dt.datetime.now(UTC)
    reseau = Reseau(pause=x.pause, attente_429=x.attente_429, cache=x.cache)
    res = collecter(p, maintenant, reseau, x.historique_jours)
    chemin = _ecrire(x.sortie, "collecte.json", res["collecte"], compact=True)
    _ecrire(x.sortie, "collecte_diagnostic.json", res["diagnostic"], compact=False)
    r = res["diagnostic"]["resume"]
    print(json.dumps({"seance": res["seance"].isoformat(), **r, "requetes": reseau.requetes, "sources_arretees": sorted(reseau.arretes),
                      "collecte": chemin, "empreinte_collecte": poche().coeur().empreinte(res["collecte"]), "version": VERSION},
                     ensure_ascii=False, sort_keys=True))
    if not r["indice_du_jour"] or r["series_du_jour"] == 0:
        raise ErreurCollecte(6, "rien d'utilisable : indice ou séries du jour absents", **r)
    return 0


def _arguments(argv):
    ap = argparse.ArgumentParser(prog="poche_collecte")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("selftest")
    v = sp.add_parser("version")
    v.add_argument("--poche")
    c = sp.add_parser("collecter")
    c.add_argument("--params", required=True, help="le bloc privé de paramètres de production (le même fichier que poche_offensive.py)")
    c.add_argument("--empreinte-params", required=True)
    c.add_argument("--empreinte-coeur", required=True, help="SHA-256 attendu de moteur_v3.py")
    c.add_argument("--empreinte-poche", help="SHA-256 attendu de poche_offensive.py")
    c.add_argument("--coeur", help="chemin de moteur_v3.py (par défaut : à côté de poche_offensive.py)")
    c.add_argument("--poche", help="chemin de poche_offensive.py (par défaut : à côté de ce fichier)")
    c.add_argument("--sortie", required=True)
    c.add_argument("--maintenant", help="instant de la collecte (AAAA-MM-JJThh:mm:ssZ) ; par défaut, maintenant")
    c.add_argument("--cache", help="dossier de reprise : les réponses de moins d'une heure y sont relues au lieu d'être redemandées")
    c.add_argument("--pause", type=float, default=PAUSE_DEFAUT, help="secondes entre deux requêtes (3 au moins en production)")
    c.add_argument("--attente-429", type=float, default=ATTENTE_429_DEFAUT, help="secondes avant l'unique reprise d'une requête refusée pour débit")
    c.add_argument("--historique-jours", type=int, default=HISTORIQUE_JOURS_DEFAUT)
    return ap.parse_args(argv)


def main(argv=None) -> int:
    x = _arguments(argv)
    try:
        if x.cmd == "selftest":
            r = selftest()
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0 if r["ok"] else 1
        if x.cmd == "version":
            _, h = charger_poche(x.poche)
            print(json.dumps({"version": VERSION, "poche_offensive": h, "collecte": empreinte_fichier(os.path.abspath(__file__))}))
            return 0
        if x.pause < 0 or x.attente_429 < 0 or not 30 <= x.historique_jours <= 4000:
            raise ErreurCollecte(2, "pause, attente ou historique hors bornes")
        return _commande_collecter(x)
    except ErreurCollecte as e:
        print(json.dumps({"erreur": e.message, **e.details}, ensure_ascii=False, default=str))
        return e.code


# ════════════════════════════════════════════════════════════════════════════
# 7. Jeux synthétiques et auto-test
# ════════════════════════════════════════════════════════════════════════════

def synthetique_barres(seance: dt.date, n: int, graine: int = 1, depart: float = 100.0) -> list:
    """`n` barres cohérentes se terminant à `seance` (séances du calendrier de Paris), marche aléatoire à graine fixe."""
    import random
    c = poche().coeur()
    rng, jours, d = random.Random(graine), [], seance
    while len(jours) < n:
        if c.est_seance(d, "XPAR"):
            jours.append(d)
        d -= UN_JOUR
    jours.reverse()
    out, cours = [], depart
    for j in jours:
        o = cours * (1 + rng.uniform(-0.004, 0.004))
        cl = o * (1 + rng.uniform(-0.012, 0.012))
        h, b = max(o, cl) * (1 + rng.uniform(0, 0.006)), min(o, cl) * (1 - rng.uniform(0, 0.006))
        out.append((j, round(o, 4), round(h, 4), round(b, 4), round(cl, 4), rng.randint(200_000, 900_000)))
        cours = cl
    return out


def synthetique_yahoo(symbole: str, barres, derniere_sans_cloture: bool = False, cotation=None, devise: str = "EUR", place: str = "PAR") -> bytes:
    """Réponse de l'API chart pour `barres`. `derniere_sans_cloture` : la clôture de la dernière barre est null ; `cotation` : (prix, instant UTC)."""
    horodatages = [int(dt.datetime.combine(x[0], dt.time(9, 0), PARIS).timestamp()) for x in barres]
    cols = [[x[i] for x in barres] for i in range(1, 6)]
    if derniere_sans_cloture and barres:
        cols[3][-1] = None
    meta = {"symbol": symbole, "currency": devise, "exchangeName": place}
    if cotation:
        meta["regularMarketPrice"], meta["regularMarketTime"] = cotation[0], int(cotation[1].timestamp())
    return json.dumps({"chart": {"result": [{"meta": meta, "timestamp": horodatages,
                                             "indicators": {"quote": [dict(zip(("open", "high", "low", "close", "volume"), cols))]}}],
                                 "error": None}}).encode("utf-8")


def synthetique_courtier(code: str, mnemonique: str, valeur: float, instant: dt.datetime, cloture: bool = True, isin: str = "FR0000121972") -> bytes:
    """Page de cotation minimale, à la structure observée : cours structuré (JSON échappé), bloc de cotation et ISIN."""
    init = html.escape(json.dumps({"symbol": code, "last": valeur, "tradeDate": instant.strftime("%Y-%m-%d %H:%M:%S"), "category": "STK"}), quote=True)
    affiche = f"{valeur:.4f}".replace(".", ",")
    page = (f'<html><body><a data-ist="{code}" data-ist-init="{init}"><span data-ist-last>{affiche[:-2]}</span></a>'
            f'<div class="c-faceplate__price "><span class="c-instrument c-instrument--last" data-ist-last>{affiche}</span>'
            + ('<span class="c-faceplate__settle"> (c) </span>' if cloture else "")
            + f'<span class="c-faceplate__price-currency"> EUR</span></div>'
            f'<h2 class="c-faceplate__isin">{isin} {mnemonique}</h2></body></html>')
    return page.encode("utf-8")


class SiteSynthetique:
    """Réseau factice : {url: (statut, octets) ou liste de réponses successives}. Compte les appels."""

    def __init__(self, reponses: dict):
        self.reponses, self.appels = reponses, []

    def __call__(self, url, delai=40.0):
        self.appels.append(url)
        r = self.reponses.get(url, (404, b""))
        if isinstance(r, list):
            r = r.pop(0) if len(r) > 1 else r[0]
        return r


def selftest() -> dict:
    ok = []
    po, _ = charger_poche()
    po.charger_coeur()
    c = po.coeur()
    seance = dt.date(2026, 12, 7)
    maintenant = dt.datetime(2026, 12, 7, 18, 40, tzinfo=PARIS)
    limite = c.heure_cloture(seance, "XPAR") + dt.timedelta(minutes=MARGE_ENCHERE_MIN)
    apres = dt.datetime(2026, 12, 7, 17, 39, 14, tzinfo=PARIS)
    ok.append(("la limite de cotation est la fin de l'enchère de clôture (17 h 35)", limite.astimezone(PARIS).strftime("%H:%M") == "17:35"))
    ok.append(("correspondance : action, ETF, indice connu ; clé douteuse refusée",
               correspondance("SU", "action") == {"yahoo": "SU.PA", "boursorama": "1rPSU", "page": "cours"}
               and correspondance("CW8", "etf")["boursorama"] == "1rTCW8" and correspondance("CAC40")["yahoo"] == "^FCHI"
               and all(_refuse(lambda k=k: correspondance(k, "action")) for k in ("su", "A/B", "", "X" * 13))
               and _refuse(lambda: correspondance("SPX500"))))
    # Lecture de Yahoo
    barres = synthetique_barres(seance, 30)
    lignes, meta = lire_yahoo(synthetique_yahoo("SU.PA", barres), "SU.PA")
    ok.append(("Yahoo : trente barres lues, dates de Paris", len(lignes) == 30 and lignes[-1][0] == seance and lignes[-1][4] == barres[-1][4]))
    ok.append(("Yahoo : un autre symbole, une autre devise ou une autre place sont refusés",
               _refuse(lambda: lire_yahoo(synthetique_yahoo("AB.PA", barres), "SU.PA"), ValueError)
               and _refuse(lambda: lire_yahoo(synthetique_yahoo("SU.PA", barres, devise="USD"), "SU.PA"), ValueError)
               and _refuse(lambda: lire_yahoo(synthetique_yahoo("SU.PA", barres, place="NMS"), "SU.PA"), ValueError)
               and _refuse(lambda: lire_yahoo(b"pas du json", "SU.PA"), ValueError)))
    # Page du courtier
    page = synthetique_courtier("1rPSU", "SU", 228.05, apres)
    lu = lire_courtier(page, "1rPSU", "SU")
    ok.append(("courtier : cours, date, heure et marqueur « (c) » lus", lu["valeur"] == 228.05 and lu["date"] == seance and lu["cloture"] and lu["heure"] == "17:39:14"))
    ok.append(("courtier : sans « (c) », ce n'est pas une clôture",
               lire_courtier(synthetique_courtier("1rPSU", "SU", 228.05, apres, cloture=False), "1rPSU", "SU")["cloture"] is False))
    ok.append(("courtier : autre valeur, cours affiché différent ou page vide sont refusés",
               _refuse(lambda: lire_courtier(page, "1rPSU", "MC"), ValueError)
               and _refuse(lambda: lire_courtier(page.replace(b">228,0500<", b">229,0500<"), "1rPSU", "SU"), ValueError)
               and _refuse(lambda: lire_courtier(b"<html></html>", "1rPSU", "SU"), ValueError)))
    # Barres : jour férié, clôture manquante
    ferie = (dt.date(2019, 12, 25), 414.1, 414.1, 414.1, 414.1, 0)
    brutes = [barres[0], ferie, *barres[1:]]
    b2, inc2, i2 = construire_barres(sorted(brutes, key=lambda x: x[0]), seance, lambda d: c.est_seance(d, "XPAR"))
    ok.append(("barres : la barre fériée plate et sans volume est écartée et notée", len(b2) == 30 and ("BARRE_FERIE_ECARTEE", ferie[0]) in i2))
    # Complétion
    sans = (*barres[-1][:4], None, barres[-1][5])
    px = barres[-1][3] + (barres[-1][2] - barres[-1][3]) / 2
    conf = {"valeur": px, "date": seance, "cloture": True, "heure": "17:39:14"}
    m_ok = {"regularMarketPrice": px, "regularMarketTime": int(apres.timestamp())}
    barre, mot = completer_barre(sans, m_ok, seance, limite, conf)
    ok.append(("complétion : cotation datée après la clôture, dans la barre, confirmée → barre complétée", barre is not None and barre[4] == px and not mot))
    refus = {"cotation avant la fin de l'enchère": ({**m_ok, "regularMarketTime": int(dt.datetime(2026, 12, 7, 17, 34, tzinfo=PARIS).timestamp())}, conf),
             "cotation de la veille": ({**m_ok, "regularMarketTime": int(dt.datetime(2026, 12, 4, 17, 39, tzinfo=PARIS).timestamp())}, conf),
             "cotation hors de la barre": ({**m_ok, "regularMarketPrice": barres[-1][2] * 1.05}, conf),
             "courtier absent": (m_ok, None), "courtier sans « (c) »": (m_ok, {**conf, "cloture": False}),
             "courtier d'un autre jour": (m_ok, {**conf, "date": dt.date(2026, 12, 4)}),
             "courtier divergent": (m_ok, {**conf, "valeur": px * 1.002})}
    ok.append(("complétion : chaque condition manquante la refuse",
               all(completer_barre(sans, m, seance, limite, cf)[0] is None for m, cf in refus.values())))
    # Réseau : pause, une reprise après 429, abandon après trois refus
    horloge = [0.0]
    dormis = []

    def dormir(s):
        dormis.append(s)
        horloge[0] += s
    site = SiteSynthetique({"https://www.boursorama.com/a": [(429, b""), (200, b"ok")], "https://www.boursorama.com/b": (429, b"")})
    r = Reseau(site, pause=3.0, attente_429=90.0, dormir=dormir, horloge=lambda: horloge[0])
    o1 = r.lire("https://www.boursorama.com/a")
    o2 = r.lire("https://www.boursorama.com/b")
    ok.append(("réseau : une reprise après 429 réussit, l'attente est faite", o1 == (b"ok", None) and 90.0 in dormis))
    ok.append(("réseau : deux 429 de suite rendent LIMITE_DEBIT", o2 == (None, "LIMITE_DEBIT")))
    r.lire("https://www.boursorama.com/b")
    o4 = r.lire("https://www.boursorama.com/b")
    n = len(site.appels)
    ok.append(("réseau : après trois refus, le site est abandonné sans nouvelle requête", o4 == (None, "LIMITE_DEBIT") and r.lire("https://www.boursorama.com/c") == (None, "LIMITE_DEBIT") and len(site.appels) == n))
    ok.append(("réseau : une adresse hors liste n'est jamais ouverte", ouvrir_https("https://exemple.invalid/x") == (0, b"") and ouvrir_https("http://www.boursorama.com/") == (0, b"")))
    # Bout en bout avec le moteur : séries lisibles, clôture recoupée
    prives = {"schema": po.SCHEMA_PARAMS, "mode": "papier", "capital_initial_eur": 10000, "indice_reference": "CAC40",
              "univers": {k: {"marche": "XPAR", "devise": "EUR", "type": "action", "theme": t, "enveloppe": "PEA"} for k, t in (("SU", "a"), ("MC", "b"))}}
    p = po.charger_params(prives)
    ok.append(("jeu synthétique : paramètres acceptés par les garde-fous de production", po.valider_params(p) == []))
    hist = {k: synthetique_barres(seance, 330, graine=g, depart=d) for k, g, d in (("CAC40", 7, 7000.0), ("SU", 1, 228.0), ("MC", 2, 399.0))}
    pages = {}
    reponses = {}
    for k, y in (("CAC40", "^FCHI"), ("SU", "SU.PA"), ("MC", "MC.PA")):
        lignes_k = hist[k]
        if k == "MC":
            reponses[url_yahoo(y, seance - dt.timedelta(days=HISTORIQUE_JOURS_DEFAUT), seance + 2 * UN_JOUR)] = (200, synthetique_yahoo(
                y, lignes_k, derniere_sans_cloture=True, cotation=(lignes_k[-1][4], apres)))
        else:
            reponses[url_yahoo(y, seance - dt.timedelta(days=HISTORIQUE_JOURS_DEFAUT), seance + 2 * UN_JOUR)] = (200, synthetique_yahoo(y, lignes_k))
    for k, code in (("SU", "1rPSU"), ("MC", "1rPMC")):
        pages[url_courtier(correspondance(k, "action"))] = (200, synthetique_courtier(code, k, hist[k][-1][4], apres))
    reponses.update(pages)
    res = collecter(p, maintenant, Reseau(SiteSynthetique(reponses), pause=0, dormir=lambda s: None))
    d = res["diagnostic"]
    ok.append(("collecte : la séance cible est celle du jour, deux lignes recoupées, une barre complétée",
               res["seance"] == seance and d["resume"]["recoupees"] == 2 and d["resume"]["barres_completees"] == 1 and d["resume"]["indice_du_jour"]))
    series = po.series_depuis_collecte(res["collecte"], p)
    ok.append(("collecte : le moteur lit les trois séries sans aucune anomalie", all(not s["anomalies"] for s in series.values()) and all(s["d"][-1] == seance for s in series.values())))
    ctx = po.contexte_depuis_collecte(res["collecte"], p)
    ok.append(("collecte : la règle de clôture du moteur est satisfaite pour chaque ligne",
               all(po.controle_cloture(ctx, k, seance, p["univers"][k], series[k]["c"][-1])[0] is None for k in ("SU", "MC"))))
    return {"ok": all(x for _, x in ok), "controles": [{"nom": n_, "ok": bool(x)} for n_, x in ok], "version": VERSION}


def _refuse(f, exception=ErreurCollecte) -> bool:
    try:
        f()
    except exception:
        return True
    return False


if __name__ == "__main__":
    raise SystemExit(main())
