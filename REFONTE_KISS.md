# Refonte ciblée de V3 (KISS) — décisions et plan

Document de suivi de la refonte de `moteur_v3.py` à partir de 3.0.0-rc5.
Aucune donnée personnelle : les éléments propres au portefeuille restent dans `params.json`.

## Décisions consignées (15/12/2026)

| # | Question | Décision | Conséquence |
|---|---|---|---|
| D1a | Mesure de drawdown EUR du S&P 500 qui fait foi pour R2 | **À RECONFIRMER** (réponse initiale : formule V2, sur une question mal posée ; la production utilise la baisse exacte, D8) | R2 ne change pas de comportement. Au lot 5, la baisse exacte en EUR (`dd_eur_spx`, `hwm_eur`, champ `eur` des clôtures) est supprimée. |
| D1b | État du rodage V2/V3 | **À RECONFIRMER** (réponse : terminé ; le prompt de production est encore en rodage) | Le lot 5 passe avant le découpage (lot 3). Le rodage est supprimé. |
| D2 | État de production au format 3.1 | **À vérifier par l'utilisateur** (étape 2.0) | Lot 2 bloqué jusqu'au résultat de la vérification. |
| D3 | Rapport hebdomadaire : éléments à supprimer | **Simulations de décisions** (recommandé) | Fourchettes de stress, thèmes CTO et échelle de liquidité conservés. |
| D4 | Comparaison du régime à l'état de référence (« dérive V3 ») | **Supprimer** (recommandé) | `rupture_v2` / `motifs_v2` deviennent `rupture` / `motifs` : prompt à ajuster. |
| D5 | Réécriture de l'historique Git | **Non** (recommandé) | Seul le code courant est nettoyé ; le commit épinglé dans le prompt reste valide. |
| R6 | R6 exprimée comme règle `sortie` : plus aucun critère rempli après ÉLIGIBLE | **Rester ÉLIGIBLE** (recommandé) | Option `verrouiller_eligible` ; comportement actuel conservé. |
| — | Démarrage | **Lots 0 et 1**, sur branche locale, sans push | Arrêt pour revue après le lot 1. |

## Ordre des lots

0 → 1 → 2 → 5 → 6 → 3 → 4

| Lot | Version | Contenu | Prérequis | `params.json` modifié |
|---|---|---|---|---|
| 0 | — | Tests synthétiques (`test_synthetique.py`) et golden master (`attendus/`) | — | non |
| 1 | rc6 | Corrections B1 (périmètre CTO), B2 (revalorisation multiple), B3 (expositions), B5 (double revalorisation), B4 (éléments personnels) | lot 0 | non, sauf `fiscalite.comptes_titres_ordinaires` s'il manque |
| 2 | rc8 | Suppression de la compatibilité rc4, de `migrer_v2`, cosmétique | D2 vérifié | non |
| 5 | rc7 | Fin de la V2 et du rodage : `dd_eur_spx` (D1a), dérive de référence (D4), champs V2 de la dérive de poids, rodage | lot 1 (fait avant le lot 2, en attente de D2) | non (voir journal) |
| 6 | rc9 | Suppression des simulations de décisions (D3) | lot 5 | oui (`simulations_decisions`) |
| 3 | rc10 | Découpage de `calculer_mesures`, `executer`, lisibilité d'`eval_tranches` (golden master identique) | lot 6 | non |
| 4 | rc11 | `resultats_vente` → `sortie` (avec `verrouiller_eligible`), helper de publication, état synthétique des tranches, seuils de régime et compte courant en paramètres | lot 3, bloc R6 de `params.json` | oui |

## Procédure de publication (chaque lot)

1. `python3 -I test_synthetique.py` et `python3 -I moteur_v3.py selftest` passent.
2. Golden master identique, ou écarts limités à ceux annoncés pour le lot.
3. Rejeux privés : `executer` avec l'ancienne et la nouvelle version, `diff` de `resultat.json`, `etat.json`, `rapport_brouillon.md`.
4. `VERSION` et README mis à jour.
5. Nouveau SHA-256 du fichier ; commit et empreinte mis à jour dans le prompt (par l'utilisateur).
6. Première exécution réelle en mode CONTROLE, puis exécution officielle.

## Vérification D2 (à lancer sur l'état réel)

```sh
python3 -I moteur_v3.py verifier-etat --etat etat.json
python3 -I -c "import json,sys;e=json.load(open(sys.argv[1]));print({'statut':[x['id'] for x in e['evenements'] if 'statut' in x],'cles':[k for k in ('performance','archives_evenements','flux','fiscalite','verrou') if k in e],'clotures_usd':[k for k,v in e['marche'].items() if any('usd' in c for c in v.get('clotures',[]))]})" etat.json
```

Les trois listes doivent être vides.

## Journal

- 15/12/2026 : décisions consignées ; branche `claude/refonte-kiss` créée.
- 15/12/2026 : lot 0 — 49 tests synthétiques (dont 3 échecs attendus B1, B2, B3) et golden master de 3 scénarios figés sur rc5.
- 15/12/2026 : lot 1 (rc6) — B1 périmètre CTO par `fiscalite.comptes_titres_ordinaires` (fonction `comptes_cto`) ; B2 revalorisation cumulée de plusieurs lignes ; B3 expositions fusionnées une fois dans `executer` (signature `diagnostic_complet(fin, params, expos)`) ; B5 une seule revalorisation ; B4 mentions personnelles retirées, périmètre fiscal lu dans `fiscalite.perimetre`. Golden master : seuls la version et le texte du périmètre changent.
- 15/12/2026 : branche poussée sur GitHub (`claude/refonte-kiss`).
- 15/12/2026 : lot 5 (rc7), fait avant le lot 2 en attendant D2 — une seule baisse EUR du S&P 500 (`dd_eur_spx_formule_v2`, D1a) : `dd_eur_spx`, `hwm_eur` et les champs `fx`/`eur` des clôtures disparaissent ; régime comparé au dernier état seulement (D4) : `rupture_v2`/`motifs_v2` deviennent `rupture`/`motifs`, `regime.reference` retiré de l'état ; décomposition de dérive sans champs V2 ; rodage supprimé (`run.rodage` refusé). Règles, événements et envois inchangés sur le golden master.
  - `params.json` : aucune modification obligatoire ; la clé `mesure_observation` de R2 devient inutile (peut rester).
  - Prompt : retirer `rodage` de la collecte ; lire `regime.rupture`/`regime.motifs` au lieu de `rupture_v2`/`motifs_v2` ; ne plus citer `dd_eur_spx` ni le bandeau de rodage.
- 15/12/2026 : `.gitignore` complété (état, paramètres, collecte, sorties). Tâche planifiée lancée en lecture seule pour la vérification D2.
- 15/12/2026 : **constats en lisant le prompt de production** :
  - la production épingle `ce5c399` (rc5 + correction D11 du 15/12 + `observation_niveau_a.py`), pas `main` ; cette branche l'a intégré par merge (aucune régression D11) ;
  - **R2 utilise très probablement `dd_eur_spx` (baisse exacte, décision D8)**, pas la formule V2 : la question D1a reposait sur un commentaire du code devenu faux. Le lot 5 tel quel rendrait R2 non évaluée en permanence, et priverait le module d'observation de `hwm_eur` et des clôtures en EUR ;
  - **le prompt est toujours en rodage** (V2 officielle, `run.rodage: true`, critère de bascule en cours) : rc7 refuserait l'exécution.
  - **Lot 5 bloqué, à ne pas déployer** : D1a et D1b à reconfirmer.
