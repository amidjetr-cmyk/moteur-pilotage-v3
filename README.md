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
- Commandes : `selftest`, `version`, `calendrier`, `executer`, `verifier-etat`, `migrer-v2`, `empreinte-params`, `verifier-rapport`, `contenu-bloc`, `controle-bloc`.
- L'état est écrit en ASCII pur et scellé par une empreinte SHA-256 de son contenu : une recopie fautive est détectée à la lecture suivante.
- Notifications : chaque événement porte un booléen `envoye`. `executer` le passe à vrai en remettant l'événement dans `a_envoyer` (un seul envoi ; un échec se retente dans la même exécution). En rodage, il est vrai dès la création : rien n'est rattrapé au passage en production.
- Une seule sauvegarde (N−1). Un état antérieur à rc5 est converti au chargement, sans être invalidé.
- `executer` refuse des paramètres dont l'empreinte diffère de celle annoncée par le prompt.

## Ce qu'il ne faut pas publier

Les tests (`test_moteur_v3.py`) et les fichiers de rejeu utilisent des données réelles : ils restent privés.

## Observation du niveau A (module à part, observation seule)

`observation_niveau_a.py` s'exécute après `executer` et ne modifie ni le moteur (`moteur_v3.py` garde son SHA-256), ni l'état, ni les paramètres, ni les notifications. Il calcule, à côté, ce que donnerait le niveau A (mesure tenue par marge, qualité utilisable, ancienneté maximale par instrument, gardes de date expirées) et le compare à ce que le moteur strict a réellement fait.

```sh
python3 -I observation_niveau_a.py selftest
python3 -I observation_niveau_a.py observer --moteur moteur_v3.py --params params.json --etat etat.json --resultat sortie/resultat.json [--cumuls cumuls.json] --sortie sortie
```

- `etat.json` est l'état lu dans le journal AVANT l'exécution du moteur ; `cumuls.json` est le bloc de cumuls de l'onglet « Observation A » (absent à la première exécution).
- Sorties : `sortie/observation_a.json` (détail par règle, ligne de rapport, ligne de journal, conditions de bascule) et `sortie/cumuls_a.json` (cumuls mis à jour, ASCII pur, même forme que l'état pour `contenu-bloc` et `controle-bloc`).
- Catégories : COUVERTURE (moteur non évalué, niveau A tient la règle), ACCORD (moteur évalué, aucun franchissement), ABSTENTION, HORS_PERIMETRE, NON_COUVERT, FAUX_NEGATIF (tenue par marge alors que le moteur strict a franchi un seuil).
- Conditions de bascule vers l'actif, toutes requises : 10 séances traitées ; 10 séances consécutives sans faux négatif ; 20 accords ; 3 couvertures réelles ; 0 faux négatif cumulé. Le module propose, il ne bascule jamais : la décision est celle de l'utilisateur.
- Un échec du module (code de sortie 1) n'a aucun effet sur le pilotage.
- Tests : `python3 test_observation_niveau_a.py` (données synthétiques uniquement).
