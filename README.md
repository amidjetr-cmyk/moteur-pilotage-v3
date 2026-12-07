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

## Poche offensive (prototype, phases 1 et 2 : simulation seulement)

`poche_offensive.py` est la brique de calcul d'une poche satellite **offensive** : long seul, sans levier ni dérivés, 2 à 12 semaines, décisions sur clôtures quotidiennes. Comme le reste du dépôt, elle ne passe aucun ordre. Le mode `reel` est refusé tant que la confirmation des exécutions réelles (Phase 5) n'existe pas : tout ce qui est décrit ici est une **simulation**.

`moteur_v3.py` n'est pas modifié. La poche le charge **par son chemin**, après vérification de son empreinte SHA-256 : `python3 -I` n'ajoute pas le dossier du script à `sys.path`, un `import moteur_v3` y échouerait. Calendriers, empreintes et recoupement des clôtures (deux sources) sont réutilisés, pas copiés.

```sh
python3 -I poche_offensive.py selftest
python3 -I poche_offensive.py etat-initial --params params.json --empreinte-params <empreinte du prompt> --empreinte-coeur <sha256 de moteur_v3.py> [--seance AAAA-MM-JJ] --sortie sortie
python3 -I poche_offensive.py scan --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py valider-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --proposition proposition.json --sortie sortie
python3 -I poche_offensive.py enregistrer-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --proposition proposition.json --sortie sortie
python3 -I poche_offensive.py evaluer --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json [--sauvegardes sortie/sauvegardes_poche.json] --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py decision --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --type VERSEMENT --date AAAA-MM-JJ --montant 500 --motif "…" --sortie sortie
```

### Phase 1 : le validateur

- **Le code calcule, l'agent propose.** L'agent apporte des faits sourcés, une thèse, une contre-thèse et une condition d'invalidation. Indicateurs, verdict, taille, stop et objectif sortent du code, qui **rejette** par un code toute proposition violant une contrainte : stop plus proche que la structure, clôture non recoupée, résultats dans l'horizon, plafonds de lignes, de thème et de risque, drawdown.
- **Deux jambes.** Systématique : cascade fixe (régime de marché → tendance hebdomadaire et quotidienne → force relative → extension → résultats → déclencheur), `NO_TRADE` par défaut. Discrétionnaire : demi-taille, conviction et sources exigées, suspendue sous un plancher de R cumulé.
- **Freins à sens unique** (drawdown de la poche, jambe discrétionnaire, espérance nette, violations de contraintes) : seule une décision humaine motivée les lève, journalisée, et le frein repart d'une base neuve.
- **Mesure en R**, net de frais et de spread ; le modèle de remplissage papier (stop avant objectif dans une même séance, gap exécuté à l'ouverture) est explicite dans `evaluer_barre`.
- Périmètre : EUR et Euronext Paris seulement, pas de renfort sur une position ouverte. Les paramètres (capital, univers, seuils) vivent dans le bloc privé, validés contre des garde-fous codés : on ne peut pas, par exemple, risquer plus de 2 % de la poche par trade ni abaisser le recoupement de la clôture sous deux sources.

### Phase 2 : exécution quotidienne

- **`evaluer`** est une fonction pure (mêmes entrées, mêmes sorties, arguments jamais modifiés). Elle rejoue chaque séance close depuis `derniere_seance` : exécution simulée des propositions à l'ouverture (limite d'achat bornée en R), barre de chaque position (stop avant objectif, gap à l'ouverture, stop à cliquet, sortie au temps, sortie planifiée), propositions échues, freins, point d'historique hebdomadaire. L'ATR est tronqué à la barre rejouée : pas d'anticipation.
- **Modes.** `OFFICIEL` (une séance), `RATTRAPAGE` (plusieurs : l'état obtenu est identique à celui de autant d'exécutions quotidiennes, ce que les tests vérifient), `CONTROLE` (séance déjà traitée : rapport sans écriture), `BLOQUE_DONNEES`, `BLOQUE_RATTRAPAGE` (plus de 20 séances de retard : revue manuelle des positions chez le courtier). Sans `--seance` à la création, le premier run ne traite que sa séance cible.
- **Une donnée douteuse n'avance pas l'état.** Pour chaque ligne détenue ou à exécuter : instrument connu des paramètres, série lisible, ajustée des splits, de la bonne place, sans séance manquante sur la fenêtre des indicateurs, une barre pour chaque séance à traiter, clôture de la séance cible recoupée par deux sources et cohérente avec la série. Sinon, seule l'alerte `DONNEE_BLOQUANTE` est écrite (notifiée une fois) et la séance reste à traiter. *Limite connue* : en rattrapage, seule la clôture de la séance cible est recoupée ; les barres rejouées viennent de la série seule.
- **Évènements.** Identifiants déterministes (séance, type, ligne, détail) : relancer ne notifie jamais deux fois. Un évènement créé par un rattrapage est remis même si sa séance est plus ancienne que la fenêtre d'envoi du cœur (5 jours), et daté. Notifiés : entrée exécutée ou annulée, sortie planifiée, position clôturée, freins, blocage de données, revue des 12 mois. Les textes sont produits par le code : push de moins de 200 caractères, sans montant en euros.
- **Sorties** : `etat_poche.json` et `sauvegardes_poche.json` (N−1, ASCII scellé), `resultat_poche.json`, `notifications_poche.json`, `kpi.json`, `ordres.json` (instantané des ordres à avoir chez le courtier à l'ouverture suivante), `scan.json`, `rapport_poche.md` (en français). Un état illisible bascule sur la première sauvegarde intègre (`origine_etat`) ; sans sauvegarde intègre, refus (code 4).
- **Mesure.** L'espérance en R est donnée **avec son erreur-type** (σ ≈ 1,5 R : ±0,27 R à 30 trades, ±0,15 R à 100) ; tant que |t| < 2, le rapport écrit que le signe n'est pas établi. Comparaison à l'indice de référence (`indice_reference`, requis dans les paramètres) : rendements chaînés sur des points hebdomadaires (Dietz modifié, versements neutralisés, prix hors dividendes des deux côtés, cash inactif compris) ; une revue est déclenchée à chaque échéance de 12 mois (12, 24 puis 36 mois : l'historique garde 160 points hebdomadaires) si la poche est sous l'indice.
- **`enregistrer-proposition`** valide puis retient la proposition (elle compte alors dans les limites de lignes, de thème et de risque). **`decision`** journalise les décisions humaines : versement ou retrait, levée de gel, de suspension ou d'arrêt (motif obligatoire), violation de contrainte, abandon d'une proposition, sortie planifiée. Une décision refusée laisse l'état intact.
- **Codes de sortie** : 0 succès, 1 refus métier, 2 paramètres refusés ou mode non géré, 3 empreinte du cœur refusée, 4 état refusé, 5 entrée illisible, 6 données bloquantes (`evaluer` : l'état n'a pas avancé, le rapport est produit).
- **Schéma d'état 0.2.0.** Les états de Phase 1 (0.1.x, issus des seuls tests) sont refusés : en créer un nouveau avec `etat-initial`. Une montée de version mineure invalide les états antérieurs, volontairement.

### Ce que ces phases ne prouvent pas

Aucune espérance positive n'est établie : la simulation exécute toujours à l'ouverture (pas de remplissage partiel, pas de glissement au-delà du spread modélisé), et l'avantage d'une stratégie ne se juge pas avant plusieurs dizaines de trades. La jambe discrétionnaire ne se teste pas statistiquement ; son garde-fou est le plancher de R. La collecte des séries et la boucle de recherche de l'agent viennent ensuite.

Les tests de la poche sont **synthétiques** (graines fixes, aucune donnée personnelle), publics, et passent sur Python 3.10 à 3.13 :

```sh
python3 -B -m unittest test_poche_offensive
```

## Ce qu'il ne faut pas publier

Les tests de `moteur_v3.py` (`test_moteur_v3.py`) et les fichiers de rejeu utilisent des données réelles : ils restent privés.
