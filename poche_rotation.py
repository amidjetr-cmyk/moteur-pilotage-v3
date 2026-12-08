#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
poche_rotation.py — Essai n°2 : rotation mensuelle par force relative, simulée sur l'historique (rétro-test unique).

Pré-enregistrement : l'hypothèse, les règles et la barre de décision ont été écrites AVANT ce code, dans le journal privé de l'utilisateur
(brouillon validé par l'utilisateur le 2026-12-08). Ce fichier ne choisit rien : il applique des paramètres fixes, sans grille, sans réglage.

Hypothèse : le signal de cassure de l'essai n°1 avait une espérance brute nulle et ce sont les frais qui l'ont fait basculer en négatif.
Une rotation lente par force relative, qui passe peu d'ordres, subit moins de frais pour un signal brut comparable.

Règles (toutes dans les paramètres, aucune n'est réglée ensuite)
- Une décision par mois, à la dernière clôture du mois (la dernière séance du mois dans les données, suivie d'une séance du mois suivant).
- Score d'une valeur : clôture(i − saut_mois) / clôture(i − saut_mois − rang_mois) − 1 (rendement sur 6 mois hors le dernier mois), i = séance de décision.
- Entrée : les `lignes` premières valeurs du classement (ordre de score, puis ordre alphabétique en cas d'égalité) qui ne sont pas déjà détenues,
  tant qu'il reste de la place ; exécution à l'ouverture de la séance suivante ; taille = 1/lignes de la valeur du portefeuille à l'ouverture.
- Sortie : une valeur détenue sort si son rang dépasse `rang_sortie` (hystérésis : peu d'ordres).
- Filtre : si la clôture de l'indice est sous sa moyenne simple à `moyenne_indice` jours, aucune entrée et toutes les positions sortent à l'ouverture suivante.
- Frais : pct_par_ordre + spread_pct / 2 par ordre, achat comme vente ; test à frais doublés ; liquidités à 0 % ; quantités fractionnaires.
- Aucun regard vers l'avenir : la décision d'une séance n'utilise que les barres jusqu'à elle (propriété testée).

Mesures et verdict (SEUILS, écrits avant les résultats). Trades = allers-retours clos ; une position encore ouverte à la dernière séance est soldée
à la dernière clôture avec frais et marquée FIN_FENETRE.
- E1 : espérance nette par trade > 0 (rendement net moyen).
- E2 : rendement net du portefeuille supérieur à celui de l'indice à exposition égale (indice × part investie, séance par séance).
- R1 : espérance nette par trade > 0 à frais doublés.
- R2 : plus de la moitié des quatre fenêtres consécutives de même longueur ont un rendement net positif.
- Moins de TRADES_MIN trades : NON_CONCLUANT. Sinon : E1 ou E2 en échec → REJETEE ; tous satisfaits (E1, E2, R1, R2) → NON_REJETEE ;
  sinon NON_CONCLUANT. Jamais « validée ».

Ce que ce code ne sait pas faire (LIMITES) : le biais du survivant, les dividendes, le change, la liquidité, les quantités entières ; les données
2017-2026 sont déjà « vues » pour l'essai n°1.

Commandes : selftest · version · executer (un seul passage ; refuse d'écraser un rapport existant).
Codes de sortie : 0 allé au bout (le verdict est dans la sortie, REJETEE comprise) ; 1 autotest en échec ; 2 paramètres refusés ; 3 empreinte ; 5 entrée ou
sortie impossible ; 6 données inutilisables.

Bibliothèque standard (3.10+) uniquement ; aucun réseau ; aucune donnée personnelle ni aucun montant.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import math
import os
import statistics
import sys

sys.dont_write_bytecode = True

VERSION = "1.0.0-essai2"
SCHEMA_PARAMS = "params-rotation"
SCHEMA_DONNEES = "donnees-retrotest"
TRADES_MIN = 40
FENETRES = 4
SEUILS = {"trades_min": TRADES_MIN, "fenetres": FENETRES, "eliminatoires": ["E1_ESPERANCE_POSITIVE", "E2_BAT_L_INDICE_EXPOSE"],
          "robustesse": ["R1_FRAIS_DOUBLES", "R2_FENETRES"]}
LIMITES = ("Univers de survivants : résultat plutôt optimiste.",
           "Les données 2017-2026 sont déjà vues pour l'essai n°1 : un succès vaut peu à lui seul.",
           "Dividendes, change et liquidité non modélisés ; quantités fractionnaires ; liquidités à 0 %.",
           "Une seule histoire de marché.")
CLES_PARAMS = {"schema", "univers", "indice", "rang_mois", "saut_mois", "lignes", "rang_sortie", "moyenne_indice", "frais"}


class ErreurRotation(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def empreinte_json(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def empreinte_fichier(chemin: str) -> str:
    with open(chemin, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _entier(p, k, mini, maxi):
    v = p.get(k)
    if isinstance(v, bool) or not isinstance(v, int) or not mini <= v <= maxi:
        raise ErreurRotation(2, f"paramètres : {k} : entier entre {mini} et {maxi} attendu")
    return v


def controler_params(p) -> dict:
    if not isinstance(p, dict) or p.get("schema") != SCHEMA_PARAMS:
        raise ErreurRotation(2, f"paramètres : schema {SCHEMA_PARAMS!r} attendu")
    if set(p) != CLES_PARAMS:
        raise ErreurRotation(2, "paramètres : champs attendus exactement : " + ", ".join(sorted(CLES_PARAMS)))
    u = p["univers"]
    if not isinstance(u, list) or not u or len(set(u)) != len(u) or not all(isinstance(x, str) and x for x in u):
        raise ErreurRotation(2, "paramètres : univers : liste de clés distinctes non vide attendue")
    if not isinstance(p["indice"], str) or not p["indice"] or p["indice"] in u:
        raise ErreurRotation(2, "paramètres : indice : clé hors univers attendue")
    _entier(p, "rang_mois", 20, 400)
    _entier(p, "saut_mois", 0, 60)
    n = _entier(p, "lignes", 1, len(u))
    r = _entier(p, "rang_sortie", n, len(u))
    _entier(p, "moyenne_indice", 20, 400)
    f = p["frais"]
    if not isinstance(f, dict) or set(f) != {"pct_par_ordre", "spread_pct"}:
        raise ErreurRotation(2, "paramètres : frais : pct_par_ordre et spread_pct attendus")
    for k, m in (("pct_par_ordre", 0.01), ("spread_pct", 0.02)):
        v = f[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= m:
            raise ErreurRotation(2, f"paramètres : frais.{k} : nombre entre 0 et {m} attendu")
    if r < n:
        raise ErreurRotation(2, "paramètres : rang_sortie ne peut pas être inférieur à lignes")
    return p


def cout_par_ordre(p: dict, multiple: float = 1.0) -> float:
    return multiple * (p["frais"]["pct_par_ordre"] + p["frais"]["spread_pct"] / 2)


def preparer_donnees(brut, p: dict) -> dict:
    """Séries strictes : pas de réparation. Une série à anomalie (date non croissante, prix non positif, barre incohérente, séances différentes
    de celles de l'indice) fait refuser le tout (code 6) : un univers est figé, on ne retire rien après avoir vu."""
    if not isinstance(brut, dict) or brut.get("schema") != SCHEMA_DONNEES or not isinstance(brut.get("series"), dict):
        raise ErreurRotation(5, f"données : schema {SCHEMA_DONNEES!r} et series attendus")
    series = brut["series"]
    sortie = {}
    for cle in [p["indice"], *p["univers"]]:
        s = series.get(cle)
        if not isinstance(s, dict) or not isinstance(s.get("barres"), list) or not s["barres"]:
            raise ErreurRotation(6, f"série absente ou vide : {cle}")
        dates, o, h, b, c = [], [], [], [], []
        for k, bar in enumerate(s["barres"]):
            if not isinstance(bar, list) or len(bar) != 6:
                raise ErreurRotation(6, f"{cle} : barre {k} illisible")
            try:
                d = dt.date.fromisoformat(bar[0]).isoformat()
            except (TypeError, ValueError):
                raise ErreurRotation(6, f"{cle} : date illisible barre {k}")
            vals = bar[1:5]
            if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0 for x in vals):
                raise ErreurRotation(6, f"{cle} : prix invalide à {d}")
            op, hi, lo, cl = vals
            if not (lo <= op <= hi and lo <= cl <= hi):
                raise ErreurRotation(6, f"{cle} : barre incohérente à {d}")
            if dates and d <= dates[-1]:
                raise ErreurRotation(6, f"{cle} : dates non croissantes à {d}")
            dates.append(d); o.append(float(op)); h.append(float(hi)); b.append(float(lo)); c.append(float(cl))
        sortie[cle] = {"d": dates, "o": o, "c": c}
    ref = sortie[p["indice"]]["d"]
    for cle in p["univers"]:
        if sortie[cle]["d"] != ref:
            raise ErreurRotation(6, f"{cle} : séances différentes de celles de l'indice")
    return {"dates": ref, "series": sortie, "empreinte": empreinte_json(brut)}


def premiere_decision(p: dict) -> int:
    return max(p["rang_mois"] + p["saut_mois"], p["moyenne_indice"] - 1)


def est_fin_de_mois(dates: list, i: int) -> bool:
    return i + 1 < len(dates) and dates[i + 1][:7] != dates[i][:7]


def classement(donnees: dict, p: dict, i: int) -> list:
    """Clés triées du meilleur au moins bon score, avec leur score ; n'utilise que les barres jusqu'à i."""
    j = i - p["saut_mois"]
    sc = []
    for cle in p["univers"]:
        c = donnees["series"][cle]["c"]
        sc.append((-(c[j] / c[j - p["rang_mois"]] - 1.0), cle))
    sc.sort()
    return [(cle, -v) for v, cle in sc]


def indice_sous_moyenne(donnees: dict, p: dict, i: int) -> bool:
    c = donnees["series"][p["indice"]]["c"]
    n = p["moyenne_indice"]
    return c[i] < sum(c[i - n + 1:i + 1]) / n


def decider(donnees: dict, p: dict, i: int, detenues: set) -> dict:
    """Ordres de la séance i+1 : {"vendre": [...], "acheter": [...]}. Dépend seulement des barres jusqu'à i et des positions détenues."""
    if indice_sous_moyenne(donnees, p, i):
        return {"vendre": sorted(detenues), "acheter": [], "filtre": True}
    rang = {cle: k + 1 for k, (cle, _) in enumerate(classement(donnees, p, i))}
    vendre = sorted(c for c in detenues if rang[c] > p["rang_sortie"])
    restantes = sorted(detenues - set(vendre))
    libres = p["lignes"] - len(restantes)
    acheter = []
    for cle in sorted(rang, key=rang.get):
        if libres <= 0:
            break
        if cle not in detenues:
            acheter.append(cle)
            libres -= 1
    return {"vendre": vendre, "acheter": acheter, "filtre": False}


def simuler(donnees: dict, p: dict, multiple_frais: float = 1.0) -> dict:
    dates, S = donnees["dates"], donnees["series"]
    n = len(dates)
    c = cout_par_ordre(p, multiple_frais)
    debut = premiere_decision(p)
    cash, pos, trades, ordres_en_attente = 1.0, {}, [], None
    courbe, exposition, nb_ordres, filtre_jours = [], [], 0, 0
    for i in range(debut, n):
        if ordres_en_attente is not None:
            for cle in ordres_en_attente["vendre"]:
                q, d_in, p_in = pos.pop(cle)
                prix = S[cle]["o"][i]
                cash += q * prix * (1 - c)
                trades.append({"valeur": cle, "entree": d_in, "sortie": dates[i], "prix_entree": p_in, "prix_sortie": prix,
                               "rendement_net": prix * (1 - c) / p_in - 1, "fin_fenetre": False})
                nb_ordres += 1
            valeur = cash + sum(q * S[k]["o"][i] for k, (q, _, _) in pos.items())
            for cle in ordres_en_attente["acheter"]:
                prix = S[cle]["o"][i]
                montant = min(valeur / p["lignes"], cash)
                if montant <= 0:
                    continue
                cout_unitaire = prix * (1 + c)
                pos[cle] = (montant / cout_unitaire, dates[i], cout_unitaire)
                cash -= montant
                nb_ordres += 1
            ordres_en_attente = None
        titres = sum(q * S[k]["c"][i] for k, (q, _, _) in pos.items())
        courbe.append(cash + titres)
        exposition.append(titres / (cash + titres))
        if i == n - 1:
            for cle in sorted(pos):
                q, d_in, p_in = pos.pop(cle)
                prix = S[cle]["c"][i]
                cash += q * prix * (1 - c)
                trades.append({"valeur": cle, "entree": d_in, "sortie": dates[i], "prix_entree": p_in, "prix_sortie": prix,
                               "rendement_net": prix * (1 - c) / p_in - 1, "fin_fenetre": True})
                nb_ordres += 1
            courbe[-1] = cash                    # le solde final est net de frais : la courbe et les trades disent la même chose
        elif est_fin_de_mois(dates, i):
            ordres_en_attente = decider(donnees, p, i, set(pos))
            if ordres_en_attente["filtre"]:
                filtre_jours += 1
    return {"debut": debut, "courbe": courbe, "exposition": exposition, "trades": trades, "ordres": nb_ordres, "decisions_filtre": filtre_jours}


def rendement_indice_expose(donnees: dict, p: dict, sim: dict) -> float:
    """Indice × part investie à la clôture précédente, séance par séance : le rendement qu'aurait un portefeuille d'indice exposé pareillement."""
    c = donnees["series"][p["indice"]]["c"]
    valeur = 1.0
    d = sim["debut"]
    for k in range(1, len(sim["courbe"])):
        i = d + k
        valeur *= 1 + sim["exposition"][k - 1] * (c[i] / c[i - 1] - 1)
    return valeur - 1


def stats_trades(trades: list) -> dict:
    r = [t["rendement_net"] for t in trades]
    n = len(r)
    if n == 0:
        return {"n": 0, "moyenne": None, "ecart_type": None, "t": None, "reussite": None}
    m = sum(r) / n
    sd = statistics.stdev(r) if n > 1 else None
    t = m / (sd / math.sqrt(n)) if sd else None
    return {"n": n, "moyenne": m, "ecart_type": sd, "t": t, "reussite": sum(1 for x in r if x > 0) / n}


def rendements_fenetres(sim: dict, k: int = FENETRES) -> list:
    courbe = sim["courbe"]
    n = len(courbe)
    bornes = [round(j * n / k) for j in range(k + 1)]
    sortie = []
    for j in range(k):
        a, b = bornes[j], bornes[j + 1]
        avant = courbe[a - 1] if a > 0 else 1.0
        sortie.append(courbe[b - 1] / avant - 1)
    return sortie


def evaluer(donnees: dict, p: dict) -> dict:
    sim = simuler(donnees, p, 1.0)
    sim2 = simuler(donnees, p, 2.0)
    sim0 = simuler(donnees, p, 0.0)
    st, st2, st0 = stats_trades(sim["trades"]), stats_trades(sim2["trades"]), stats_trades(sim0["trades"])
    rend = sim["courbe"][-1] - 1
    expo = rendement_indice_expose(donnees, p, sim)
    ci = donnees["series"][p["indice"]]["c"]
    indice = ci[-1] / ci[sim["debut"]] - 1
    fen = rendements_fenetres(sim)
    criteres = {"E1_ESPERANCE_POSITIVE": bool(st["moyenne"] is not None and st["moyenne"] > 0),
                "E2_BAT_L_INDICE_EXPOSE": bool(rend > expo),
                "R1_FRAIS_DOUBLES": bool(st2["moyenne"] is not None and st2["moyenne"] > 0),
                "R2_FENETRES": bool(sum(1 for x in fen if x > 0) > FENETRES / 2)}
    if st["n"] < TRADES_MIN:
        verdict, motif = "NON_CONCLUANT", f"moins de {TRADES_MIN} trades ({st['n']})"
    elif not (criteres["E1_ESPERANCE_POSITIVE"] and criteres["E2_BAT_L_INDICE_EXPOSE"]):
        verdict, motif = "REJETEE", "critère éliminatoire en échec : " + ", ".join(k for k in SEUILS["eliminatoires"] if not criteres[k])
    elif all(criteres.values()):
        verdict, motif = "NON_REJETEE", "tous les critères satisfaits (ce n'est pas une validation)"
    else:
        verdict, motif = "NON_CONCLUANT", "critère de robustesse en échec : " + ", ".join(k for k in SEUILS["robustesse"] if not criteres[k])
    return {"verdict": verdict, "motif": motif, "criteres": criteres,
            "mesures": {"trades": st, "trades_frais_doubles": st2, "trades_sans_frais": st0, "rendement_portefeuille": rend,
                        "rendement_indice": indice, "rendement_indice_expose": expo, "exposition_moyenne": sum(sim["exposition"]) / len(sim["exposition"]),
                        "fenetres": fen, "ordres": sim["ordres"], "mois_filtre": sim["decisions_filtre"],
                        "creux_max": creux_max(sim["courbe"]), "trades_fin_fenetre": sum(1 for t in sim["trades"] if t["fin_fenetre"]),
                        "seances": len(sim["courbe"]), "premiere_seance": donnees["dates"][sim["debut"]], "derniere_seance": donnees["dates"][-1]}}


def creux_max(courbe: list) -> float:
    pic, pire = 1.0, 0.0
    for v in courbe:
        pic = max(pic, v)
        pire = min(pire, v / pic - 1)
    return pire


def _pc(x, n=1):
    return "—" if x is None else f"{100 * x:+.{n}f} %".replace(".", ",")


def rendre(r: dict) -> str:
    m = r["mesures"]
    L = [f"# Essai n°2 — rotation mensuelle : {r['verdict']}", "", r["motif"], "",
         f"Séances {m['premiere_seance']} → {m['derniere_seance']} ({m['seances']}), {m['trades']['n']} trades, {m['ordres']} ordres, "
         f"{m['mois_filtre']} mois sous le filtre de l'indice.", ""]
    for nom, k in (("Frais du modèle", "trades"), ("Frais doublés", "trades_frais_doubles"), ("Sans frais", "trades_sans_frais")):
        s = m[k]
        t = "—" if s["t"] is None else "%.2f" % s["t"]
        L.append(f"- {nom} : rendement net moyen par trade {_pc(s['moyenne'], 2)} (n = {s['n']}, t = {t}), réussite {_pc(s['reussite'], 0)}")
    L += ["", f"- Portefeuille {_pc(m['rendement_portefeuille'])} (creux {_pc(m['creux_max'])}) ; indice {_pc(m['rendement_indice'])} ; "
          f"indice à exposition égale ({100 * m['exposition_moyenne']:.1f} % en moyenne) {_pc(m['rendement_indice_expose'])}",
          "- Quatre fenêtres consécutives : " + " / ".join(_pc(x) for x in m["fenetres"]), "", "Critères :"]
    L += [f"- {k} : {'oui' if v else 'NON'}" for k, v in r["criteres"].items()]
    L += ["", "Limites :"] + [f"- {x}" for x in LIMITES]
    return "\n".join(L) + "\n"


# ───────────────────────────── autotest ─────────────────────────────

def _donnees_jouet(n_mois=30, tendance=None, graine=1):
    """Données déterministes : indice haussier et 6 valeurs de pentes différentes ; 21 séances par mois."""
    import random
    rnd = random.Random(graine)
    tendance = tendance or {"A": 0.0012, "B": 0.0008, "C": 0.0004, "D": 0.0, "E": -0.0004, "F": -0.0008}
    dates = []
    d = dt.date(2015, 1, 1)
    while len(dates) < 21 * n_mois:
        if d.weekday() < 5:
            dates.append(d.isoformat())
        d += dt.timedelta(days=1)

    def serie(pente):
        c, o, ser = 100.0, [], {"d": dates, "o": [], "c": []}
        for _ in dates:
            ouv = c * (1 + rnd.uniform(-0.002, 0.002))
            c = c * (1 + pente + rnd.uniform(-0.004, 0.004))
            ser["o"].append(ouv); ser["c"].append(c)
        return ser
    series = {"IDX": serie(0.0006)}
    for k, v in tendance.items():
        series[k] = serie(v)
    return {"dates": dates, "series": series, "empreinte": "jouet"}


def _params_jouet():
    return {"schema": SCHEMA_PARAMS, "univers": ["A", "B", "C", "D", "E", "F"], "indice": "IDX", "rang_mois": 63, "saut_mois": 5, "lignes": 2,
            "rang_sortie": 4, "moyenne_indice": 50, "frais": {"pct_par_ordre": 0.007, "spread_pct": 0.001}}


def selftest() -> dict:
    cas = []

    def verif(nom, ok):
        cas.append({"cas": nom, "ok": bool(ok)})
    p = controler_params(_params_jouet())
    d = _donnees_jouet()
    r = evaluer(d, p)
    verif("le verdict est connu", r["verdict"] in ("REJETEE", "NON_CONCLUANT", "NON_REJETEE"))
    # aucun regard vers l'avenir : changer les barres après la séance i ne change pas la décision de i
    i = premiere_decision(p) + 40
    while not est_fin_de_mois(d["dates"], i):
        i += 1
    avant = decider(d, p, i, {"C", "E"})
    d2 = copy.deepcopy(d)
    for cle in d2["series"]:
        for k in range(i + 1, len(d2["dates"])):
            d2["series"][cle]["c"][k] *= 3.0
            d2["series"][cle]["o"][k] *= 0.4
    verif("pas de regard vers l'avenir", decider(d2, p, i, {"C", "E"}) == avant)
    # frais nuls : l'achat et la vente se font sans écart
    s0 = simuler(d, p, 0.0)
    verif("sans frais, rendement_net = prix_sortie / prix_entrée − 1",
          all(abs(t["rendement_net"] - (t["prix_sortie"] / t["prix_entree"] - 1)) < 1e-12 for t in s0["trades"]))
    s1 = simuler(d, p, 1.0)
    verif("les frais coûtent", s1["courbe"][-1] < s0["courbe"][-1])
    # un indice qui ne passe jamais sous sa moyenne : aucun mois filtré ; un indice qui chute : filtre
    chute = _donnees_jouet()
    chute["series"]["IDX"]["c"] = [100 * (0.999 ** k) for k in range(len(chute["dates"]))]
    sc = simuler(chute, p)
    verif("indice en chute : filtre actif, plus aucune position à la fin", sc["decisions_filtre"] > 0 and sc["exposition"][-1] == 0.0)
    # hystérésis : une valeur détenue de rang ≤ rang_sortie n'est pas vendue
    cl = [c for c, _ in classement(d, p, i)]
    tenue = cl[p["rang_sortie"] - 1]
    if not indice_sous_moyenne(d, p, i):
        verif("hystérésis : rang = rang_sortie reste", tenue not in decider(d, p, i, {tenue})["vendre"])
        hors = cl[p["rang_sortie"]]
        verif("rang > rang_sortie sort", hors in decider(d, p, i, {hors})["vendre"])
    # exposition : portefeuille entièrement en liquidités → indice exposé = 0
    verif("indice exposé nul sans exposition", abs(rendement_indice_expose(d, p, {"debut": 100, "courbe": [1.0] * 10, "exposition": [0.0] * 10})) < 1e-15)
    # verdict : sous TRADES_MIN → NON_CONCLUANT
    petit = {"dates": d["dates"][:300], "series": {k: {"d": v["d"][:300], "o": v["o"][:300], "c": v["c"][:300]} for k, v in d["series"].items()}}
    verif("peu de trades → NON_CONCLUANT", evaluer(petit, p)["verdict"] == "NON_CONCLUANT")
    # paramètres refusés
    refus = 0
    for mod in (lambda q: q.update(lignes=0), lambda q: q.update(rang_sortie=1), lambda q: q.update(extra=1),
                lambda q: q["frais"].update(pct_par_ordre=-1), lambda q: q.update(indice="A")):
        q = _params_jouet(); mod(q)
        try:
            controler_params(q)
        except ErreurRotation as e:
            refus += e.code == 2
    verif("paramètres refusés", refus == 5)
    return {"ok": all(c["ok"] for c in cas), "cas": cas, "version": VERSION}


# ───────────────────────────── ligne de commande ─────────────────────────────

def _lire_json(chemin):
    try:
        with open(chemin, "rb") as f:
            return json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError) as e:
        raise ErreurRotation(5, f"{chemin} illisible : {e}")


def _executer(x) -> int:
    p = controler_params(_lire_json(x.params))
    h = empreinte_json(p)
    if h != x.empreinte_params.strip().lower():
        raise ErreurRotation(3, f"empreinte des paramètres différente de celle annoncée : {h}")
    if x.empreinte_donnees and empreinte_json(_lire_json(x.donnees)) != x.empreinte_donnees.strip().lower():
        raise ErreurRotation(3, "empreinte des données différente de celle annoncée")
    brut = _lire_json(x.donnees)
    donnees = preparer_donnees(brut, p)
    chemin = os.path.join(x.sortie, "rapport_rotation.json")
    if os.path.exists(chemin):
        raise ErreurRotation(5, "un rapport existe déjà : un seul passage")
    r = evaluer(donnees, p)
    r["empreintes"] = {"code": empreinte_fichier(os.path.abspath(__file__)), "params": h, "donnees": donnees["empreinte"], "version": VERSION}
    r["limites"] = list(LIMITES)
    try:
        os.makedirs(x.sortie, exist_ok=True)
        with open(chemin, "x", encoding="utf-8") as f:
            f.write(json.dumps(r, indent=1, ensure_ascii=False, sort_keys=True))
        with open(os.path.join(x.sortie, "rapport_rotation.md"), "x", encoding="utf-8") as f:
            f.write(rendre(r))
    except OSError as e:
        raise ErreurRotation(5, f"écriture impossible : {e}")
    print(json.dumps({"verdict": r["verdict"], "motif": r["motif"], "trades": r["mesures"]["trades"]["n"], "empreintes": r["empreintes"]},
                     ensure_ascii=False, sort_keys=True))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="poche_rotation.py")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("selftest")
    sp.add_parser("version")
    e = sp.add_parser("executer")
    e.add_argument("--params", required=True)
    e.add_argument("--empreinte-params", required=True)
    e.add_argument("--donnees", required=True)
    e.add_argument("--empreinte-donnees")
    e.add_argument("--sortie", required=True)
    x = ap.parse_args(argv)
    try:
        if x.cmd == "selftest":
            r = selftest()
            print(json.dumps(r, ensure_ascii=False, sort_keys=True))
            return 0 if r["ok"] else 1
        if x.cmd == "version":
            print(json.dumps({"version": VERSION, "code": empreinte_fichier(os.path.abspath(__file__))}))
            return 0
        return _executer(x)
    except ErreurRotation as e:
        print(json.dumps({"refus": e.message, "code": e.code}, ensure_ascii=False), file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
