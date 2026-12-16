# Refonte ciblée de V3 (KISS) — décisions et plan

Document de suivi de la refonte de `moteur_v3.py` à partir de 3.0.0-rc5.
Aucune donnée personnelle : les éléments propres au portefeuille restent dans `params.json`.

## Décisions consignées (15/12/2026)

| # | Question | Décision | Conséquence |
|---|---|---|---|
| D1a | Mesure de drawdown EUR du S&P 500 qui fait foi pour R2 | **Baisse exacte en EUR, `dd_eur_spx`** (D8, reconfirmé le 15/12) | R2 ne change pas de comportement. Au lot 5, la formule V2 (`dd_eur_spx_formule_v2`, `drawdown_eur_formule_v2`) est supprimée. |
| D1b | État du rodage V2/V3 | **Terminé** (reconfirmé le 15/12) : le prompt doit sortir du mode rodage au déploiement | Le lot 5 passe avant le découpage (lot 3). Le rodage est supprimé. |
| D2 | État de production au format 3.1 | **Vérifié le 15/12/2026** (copie faite par la tâche planifiée) : aucun statut rc4, aucune clé retirée ; clôtures `usd` encore présentes sur le S&P 500 | Lot 2 fait ; `_valeur_cloture` conservée. |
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
| 2 | rc9 | Suppression de la compatibilité rc4, de `migrer_v2`, cosmétique | D2 vérifié | non |
| 5 | rc8 | Fin de la V2 et du rodage : formule V2 (D1a), dérive de référence (D4), champs V2 de la dérive de poids, rodage | lot 1 (fait avant le lot 2, en attente de D2) | non (voir journal) |
| 6 | rc8 | Suppression des simulations de décisions (D3) | lot 5 | non (`simulations_decisions` ignoré ; retrait optionnel) |
| 3 | rc10 | Découpage de `calculer_mesures`, `executer`, lisibilité d'`eval_tranches` (golden master identique) | lot 6 | non |
| 4 | rc11 | **Version réduite, sans changement de `params.json`** : R4/R6 séparées en deux évaluateurs avec helper de publication commun, seuils de régime et identifiant du compte courant en valeurs par défaut des paramètres. **Non fait** : `resultats_vente` → `sortie` (R6 est CONSOMMÉE, voir journal) et état synthétique des tranches | lot 3 | non |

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
- 15/12/2026 : D1a et D1b reconfirmés (baisse exacte en EUR ; rodage terminé). **rc7 (`2ee8aa2`) retiré : ne jamais le déployer.**
- 15/12/2026 : lot 5 corrigé et lot 6 → **rc8** — formule V2 retirée (fonction, mesure, vecteur d'autotest remplacé par un vecteur de drawdown), baisse exacte en EUR et plus haut EUR conservés ; simulations de décisions retirées (`appliquer_operation`, `indicateurs_risque`, `simuler_decision`, `_montant_operation`, tableau hebdomadaire). Par rapport à rc6 : règles, événements, état de marché et baisse exacte identiques ; 49 tests et 30 tests du module d'observation passent.
  - Prompt, au déploiement de rc8 : sortir du mode rodage (retirer la section « Mode rodage », `rodage: true` et l'interdiction de notifier ; V3 officielle) ; lire `regime.rupture`/`regime.motifs` ; §7.2 D sans « simulations de décisions » ; épingler le nouveau commit et sa SHA-256.
  - `params.json` : aucune modification obligatoire ; `simulations_decisions` et `mesure_observation` deviennent inutiles (leur retrait change l'empreinte des paramètres).
- 15/12/2026 : D2 vérifié sur l'état réel (copie lue par la session de la tâche planifiée, interrompue avant toute écriture, puis supprimée) : `verifier-etat` ok avec rc5 et rc8 ; aucun événement avec `statut`, aucune clé retirée, clôtures `usd` encore présentes. Exécution simulée sur cet état avec rc5 puis rc8 : règles, baisse exacte et notifications identiques ; seul le régime perd sa référence.
- 15/12/2026 : lot 2 → **rc9** — retrait de `STATUTS_RC4`, `CLES_RETIREES`, `normaliser_etat` (et des clés `etat_normalise` du résultat), `migrer_v2` et de la commande `migrer-v2` ; `verifier_etat` exige un booléen `envoye`. `_valeur_cloture` conservée (clôtures `usd`). 50 tests (dont un sur le rejet de l'ancien format), 30 tests d'observation, autotest ok. Golden master : seuls la version, les empreintes et la clé `etat_normalise` changent.
  - Prompt : rien à changer, sauf épingler le nouveau commit et sa SHA-256 au déploiement.
- 15/12/2026 : lot 3 → **rc10** — découpage sans changement de comportement : `calculer_mesures` (185 → 24 lignes, 6 helpers `_mesures_*`, `_fixings_bce`, `_valider_instruments`), `executer` (190 → 94 lignes : `_compter_donnees_critiques`, `_regime_du_jour`, `_evenements_du_run`, `_maj_etat_regles`, `_regime_pour_etat`, `_maj_anomalies`, `_verifications_requises`), `eval_tranches` (`_seuil_consommation`, `_clause_fin_periode`). 2 tests ajoutés (seuil de consommation, clause de fin de période), qui passent à l'identique sur rc9. Golden master : seuls la version et les empreintes changent. Rejeu privé rc9/rc10 sur l'état réel avec hebdomadaire forcé : `resultat.json`, `etat.json`, `rapport_brouillon.md`, `notifications.json` identiques (hors version).
- 15/12/2026 : lot 4 réduit → **rc11** (aucun changement de `params.json`, donc empreinte des paramètres inchangée). Fait : `eval_resultats` scindée en `eval_resultats` (R4) et `eval_resultats_vente` (R6) avec `_resultats_commun` et `_publication_constatee` (le helper de publication sert aussi à R5) ; seuils de régime déplacés dans `DEFAUTS_PUBLICS` (`regime.seuils`, retire le doublon codé dans `executer`) ; identifiant du compte courant lu dans `liquidite.compte_courant` (défaut `COMPTE_COURANT`). 4 tests ajoutés (publication, vente déjà éligible ou consommée, valeurs par défaut) ; ceux sur R6 passent à l'identique sur rc10. Golden master : seuls version et empreintes changent ; rejeu privé rc10/rc11 sur l'état réel (hebdomadaire forcé) identique.
  - **Non fait, à décider** : (1) `resultats_vente` → `sortie` : en lisant le bloc réel, R6 est déjà CONSOMMÉE (vente du 10/12 confirmée le 11/12) ; migrer demanderait de changer `params.json` (nouvelle empreinte), le format de collecte de R6 (`criteres.*` devient un fait direct) et d'ajouter une option `verrouiller_eligible`, pour retirer environ 35 lignes d'une règle qui ne se réévalue plus. À grouper avec la revue annuelle du 04/01/2027, où les paramètres changent de toute façon : retirer R6 des paramètres puis supprimer `resultats_vente`. (2) État synthétique des tranches (`ELIGIBLE/ARMEE`) : changerait le format de l'état, les rapports et le module d'observation, sans problème concret démontré : abandonné.
- 16/12/2026 : passage de la tâche planifiée sur **rc11** (commit `dde1ce0`, SHA-256 `317ca7e0…`), à la demande de l'utilisateur. Retour arrière possible : remettre `bd0b466` / `36a51b9e…` au §1.3.
- 16/12/2026 : **rc12 (préparé, non déployé)** — correction du classement des sources : deux sources concordantes dont toutes sont des résumés du modèle (`extraction` = `resume_modele`) donnaient VALIDE (donc transition permise), contre D9/D11 ; elles donnent désormais DOUTEUSE avec un drapeau. Une source en `extrait_textuel` suffit toujours à valider. 1 test ajouté (5 cas), qui échoue sur rc11 et passe sur rc12 ; golden master : seuls version et empreintes changent. Au déploiement : épingler le nouveau commit et sa SHA-256 ; la phrase du prompt « le moteur ne peut pas le vérifier, c'est à toi de l'appliquer » (§2.2, repli D9) devient inexacte et peut être retirée.
