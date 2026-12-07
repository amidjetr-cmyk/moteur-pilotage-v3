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

## Poche offensive (prototype, Phase 1)

`poche_offensive.py` est la brique de calcul d'une poche satellite **offensive** : long seul, sans levier ni dérivés, 2 à 12 semaines, décisions sur clôtures quotidiennes. Comme le reste du dépôt, elle ne passe aucun ordre.

`moteur_v3.py` n'est pas modifié. La poche le charge **par son chemin**, après vérification de son empreinte SHA-256 : `python3 -I` n'ajoute pas le dossier du script à `sys.path`, un `import moteur_v3` y échouerait. Calendriers, empreintes et recoupement des clôtures (deux sources) sont réutilisés, pas copiés.

```sh
python3 -I poche_offensive.py selftest
python3 -I poche_offensive.py etat-initial --params params.json --empreinte-params <empreinte du prompt> --empreinte-coeur <sha256 de moteur_v3.py> --sortie sortie
python3 -I poche_offensive.py scan --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py valider-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --proposition proposition.json --sortie sortie
```

- **Le code calcule, l'agent propose.** L'agent apporte des faits sourcés, une thèse, une contre-thèse et une condition d'invalidation. Indicateurs, verdict, taille, stop et objectif sortent du code, qui **rejette** par un code toute proposition violant une contrainte : stop plus proche que la structure, clôture non recoupée, résultats dans l'horizon, plafonds de lignes, de thème et de risque, drawdown.
- **Deux jambes.** Systématique : cascade fixe (régime de marché → tendance hebdomadaire et quotidienne → force relative → extension → résultats → déclencheur), `NO_TRADE` par défaut. Discrétionnaire : demi-taille, conviction et sources exigées, suspendue sous un plancher de R cumulé.
- **Freins à sens unique** (drawdown de la poche, jambe discrétionnaire, espérance nette, violations de contraintes) : seule une décision humaine motivée les lève, journalisée, et le frein repart d'une base neuve.
- **Mesure en R**, net de frais et de spread ; le modèle de remplissage papier (stop avant objectif dans une même séance, gap exécuté à l'ouverture) est explicite dans `evaluer_barre`.
- **Périmètre de la Phase 1** : EUR et Euronext Paris seulement, pas de renfort sur une position ouverte. La collecte des séries, l'orchestration quotidienne, le journal et les rapports viennent ensuite.
- Les paramètres (capital, univers, seuils) vivent dans le bloc privé, validés contre des garde-fous codés : on ne peut pas, par exemple, risquer plus de 2 % de la poche par trade ni abaisser le recoupement de la clôture sous deux sources.
- Codes de sortie : 0 succès, 1 refus métier, 2 paramètres refusés, 3 empreinte du cœur refusée, 4 état refusé, 5 entrée illisible.

Les tests de la poche sont **synthétiques** (graines fixes, aucune donnée personnelle) et publics :

```sh
python3 -B -m unittest test_poche_offensive
```

## Ce qu'il ne faut pas publier

Les tests de `moteur_v3.py` (`test_moteur_v3.py`) et les fichiers de rejeu utilisent des données réelles : ils restent privés.
