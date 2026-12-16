# moteur_v3 — moteur de calcul déterministe (pilotage patrimonial V3)

Ce dépôt ne contient **que du code**, sans aucune donnée personnelle : pas de position, de montant, de compte ni de paramètre privé.
Les paramètres personnels vivent dans le prompt de la tâche planifiée ; l'état vit dans un document privé.

## Utilisation dans une tâche planifiée

```sh
curl -fsSL "https://raw.githubusercontent.com/<compte>/<depot>/<commit>/moteur_v3.py" -o moteur_v3.py
sha256sum moteur_v3.py          # doit égaler l'empreinte inscrite dans le prompt
python3 -I moteur_v3.py selftest
python3 -I moteur_v3.py empreinte-params --params params.json --attendue <empreinte du prompt>
python3 -I moteur_v3.py executer --params params.json --empreinte-params <empreinte du prompt> --etat etat.json --collecte collecte.json --sortie sortie
python3 -I moteur_v3.py verifier-rapport --rapport rapport.md
python3 -I moteur_v3.py contenu-bloc --fichier sortie/etat.json          # chaîne à coller dans l'écriture du journal
python3 -I moteur_v3.py controle-bloc --fichier sortie/etat.json --h <h>  # contrôle de l'écriture, sans relecture
```

- Bibliothèque standard Python 3.10+ seulement ; aucun accès réseau.
- Toujours épingler un **commit** (jamais une branche) et vérifier l'empreinte SHA-256 avant exécution.
- Commandes : `selftest`, `version`, `calendrier`, `executer`, `verifier-etat`, `empreinte-params`, `verifier-rapport`, `contenu-bloc`, `controle-bloc`.
- L'état est écrit en ASCII pur et scellé par une empreinte SHA-256 de son contenu : une recopie fautive est détectée à la lecture suivante.
- Notifications : chaque événement porte un booléen `envoye`. `executer` le passe à vrai en remettant l'événement dans `a_envoyer` (un seul envoi ; un échec se retente dans la même exécution). Le rodage n'existe plus depuis rc8 : une collecte avec `run.rodage` est refusée.
- Baisse du S&P 500 en EUR : une seule mesure, `dd_eur_spx` (baisse exacte, D8) ; la formule V2 est retirée. Régime : comparaison au dernier état seulement (`regime.rupture`, `regime.motifs`).
- Plus de simulations de décisions dans le diagnostic hebdomadaire (`simulations_decisions` est ignoré).
- Une seule sauvegarde (N−1). Depuis rc9, un état au format antérieur à rc5 (événements avec `statut`) n'est plus converti : il est invalide et la sauvegarde ou l'état vide prend le relais. La commande `migrer-v2` est supprimée.
- Qualité des données : VALIDE exige au moins deux sources concordantes dont une n'est pas un résumé du modèle (`extraction` ≠ `resume_modele`) ; sinon DOUTEUSE, sans transition d'état possible (D9).
- Valeurs par défaut des paramètres (dans le moteur) : scénarios de stress, seuils de rupture de régime (`regime.seuils`), identifiant de la ligne du compte courant (`liquidite.compte_courant`). Un bloc privé les surcharge.
- `executer` refuse des paramètres dont l'empreinte diffère de celle annoncée par le prompt.

## Tests

- `python3 -I test_synthetique.py` : tests publics sur données entièrement fictives (évaluateurs, pipeline, golden master `attendus/`).
- Après un changement de sortie voulu et vérifié : `MAJ_ATTENDUS=1 python3 -I test_synthetique.py`, puis relire le diff de `attendus/`.

## Ce qu'il ne faut pas publier

Les tests `test_moteur_v3.py` et les fichiers de rejeu utilisent des données réelles : ils restent privés.
Aucun libellé, critère ou périmètre propre au portefeuille dans le code : ils vont dans `params.json`
(par exemple `fiscalite.comptes_titres_ordinaires`, `fiscalite.perimetre`).

## Observation des niveaux A, B et C (module à part, observation seule)

`observation_niveau_a.py` (le nom est resté) s'exécute après `executer` et ne modifie ni le moteur (`moteur_v3.py` garde son SHA-256), ni l'état, ni les paramètres, ni les notifications.

- **A** : ce que donnerait une mesure tenue par marge (qualité utilisable, ancienneté maximale par instrument, gardes de date expirées), comparé à ce que le moteur strict a réellement fait.
- **B** : R1 « à confirmer », c'est-à-dire une clôture d'Esquire PROBABLE qui porte le poids au seuil. Le repli de mesure de R3 et la réserve fiscale demandent des données que le module n'a pas : ils restent des décisions de l'utilisateur.
- **C** : les seuils décidés (R1, R2, R3, R7, R8) n'ont pas bougé. Un écart est signalé, jamais corrigé. R11 et R14 ne sont pas contrôlés.

```sh
python3 -I observation_niveau_a.py selftest
python3 -I observation_niveau_a.py observer --moteur moteur_v3.py --params params.json --etat etat.json --etat-apres sortie/etat.json --resultat sortie/resultat.json [--cumuls cumuls.json] --sortie sortie
```

- `etat.json` est l'état lu dans le journal AVANT l'exécution du moteur ; `--etat-apres` (niveau B) est celui que le moteur vient d'écrire ; `cumuls.json` est le bloc de cumuls de l'onglet « Observation A » (absent à la première exécution).
- Sorties : `sortie/observation_a.json` (détail par règle, B, C, ligne de rapport, ligne de journal, conditions de bascule) et `sortie/cumuls_a.json` (cumuls mis à jour, ASCII pur, pour `contenu-bloc` et `controle-bloc`).
- Catégories : COUVERTURE (moteur non évalué, niveau A tient la règle), ACCORD, ABSTENTION, HORS_PERIMETRE, NON_COUVERT, FAUX_NEGATIF (tenue par marge alors que le moteur strict a franchi un seuil).
- Conditions de bascule vers l'actif, toutes requises : V1 dix séances traitées ; V2 trois couvertures réelles, une par épisode de panne ; V3 aucun faux négatif. Le module propose, il ne bascule jamais : la décision est celle de l'utilisateur.
- Dix séances calmes ne peuvent pas révéler une erreur de calibration (chance de voir un faux négatif : de 9 à 26 % pour un vrai taux de 0,3 à 1 %). Le coefficient k est donc validé par l'épreuve de calibration de `test_observation_niveau_a.py`, pas par l'observation.
- Un échec du module (code de sortie 1) n'a aucun effet sur le pilotage.
- Tests : `python3 test_observation_niveau_a.py` (données synthétiques uniquement).
