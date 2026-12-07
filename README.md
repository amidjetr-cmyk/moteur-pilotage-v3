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

## Poche offensive (prototype, phases 1 à 4 : simulation seulement)

`poche_offensive.py` est la brique de calcul d'une poche satellite **offensive** : long seul, sans levier ni dérivés, 2 à 12 semaines, décisions sur clôtures quotidiennes. Comme le reste du dépôt, elle ne passe aucun ordre. Le mode `reel` est refusé tant que la confirmation des exécutions réelles (Phase 5) n'existe pas : tout ce qui est décrit ici est une **simulation**.

`moteur_v3.py` n'est pas modifié. La poche le charge **par son chemin**, après vérification de son empreinte SHA-256 : `python3 -I` n'ajoute pas le dossier du script à `sys.path`, un `import moteur_v3` y échouerait. Calendriers, empreintes et recoupement des clôtures (deux sources) sont réutilisés, pas copiés.

```sh
python3 -I poche_offensive.py selftest
python3 -I poche_offensive.py etat-initial --params params.json --empreinte-params <empreinte du prompt> --empreinte-coeur <sha256 de moteur_v3.py> [--seance AAAA-MM-JJ] --sortie sortie
python3 -I poche_offensive.py scan --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py valider-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --proposition proposition.json --sortie sortie
python3 -I poche_offensive.py verifier-faits --params params.json --empreinte-params <…> --empreinte-coeur <…> --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py verifier-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --dossier dossier.json [--contre-passe contre_passe.json] --sortie sortie
python3 -I poche_offensive.py gabarit-contre-passe --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --dossier dossier.json --sortie sortie
python3 -I poche_offensive.py enregistrer-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json [--sauvegardes sortie/sauvegardes_poche.json] --collecte collecte.json --dossier dossier.json --contre-passe contre_passe.json --sortie sortie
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
- **`enregistrer-proposition`** retient la proposition (elle compte alors dans les limites de lignes, de thème et de risque) ; depuis la Phase 3 elle exige un dossier et sa contre-passe (voir plus bas). **`decision`** journalise les décisions humaines : versement ou retrait, levée de gel, de suspension ou d'arrêt (motif obligatoire), violation de contrainte, abandon d'une proposition, sortie planifiée. Une décision refusée laisse l'état intact.
- **Codes de sortie** : 0 succès, 1 refus métier, 2 paramètres refusés ou mode non géré, 3 empreinte du cœur refusée, 4 état refusé, 5 entrée illisible, 6 données bloquantes (`evaluer` : l'état n'a pas avancé, le rapport est produit).
- **Schéma d'état.** Une montée de version mineure invalide les états antérieurs, volontairement (aucun état de production n'existe encore) : en créer un nouveau avec `etat-initial`.

### Phase 3 : contrat de l'agent

Le contrat complet, à donner à l'agent, est dans [`CONTRAT_AGENT.md`](CONTRAT_AGENT.md). Le code en fait un contrat **vérifiable** : des sorties JSON strictes, des refus codés, un journal de ce que l'agent a produit.

- **Faits sourcés, « non fourni » plutôt qu'inventer.** Chaque fait de la collecte est une enveloppe `{valeur, source, url, date_obs, extrait}` ou la mention `"non fourni"`. Le code contrôle la forme, le lien (https, nom de domaine, liste de domaines autorisés facultative ; il n'est jamais ouvert), la date et la fraîcheur par champ (14, 180 et 5 jours par défaut). Un fait refusé vaut un fait absent : la ligne reste `NO_TRADE`, le refus reste visible (`verifier-faits`, `scan`). `a_documenter` désigne les actions dont **seuls les faits manquent** : les recherches utiles du jour.
- **Dossier de proposition.** `{schema, proposition, faits}` : jusqu'à 8 faits `F1…`, cités dans la thèse, la contre-thèse et l'invalidation (`[F1]`). Les `sources` de la proposition sont déduites des faits cités, l'agent ne les fournit pas. Le moteur de la Phase 1 valide ensuite la proposition : l'agent ne remet ni taille ni objectif.
- **Contre-passe.** `gabarit-contre-passe` produit des consignes (la proposition et ce qu'il faut relire, sans les valeurs déclarées des faits chiffrés ni les extraits) et un gabarit à remplir par une instance séparée : 2 à 6 objections graduées, une relecture par fait, une recommandation `MAINTENIR` ou `ABANDONNER`. Elle est **liée au dossier exact par une empreinte** (proposition, faits, séance, faits de la cascade) : toute modification du dossier la périme. Le code **compare** les valeurs relues aux valeurs déclarées pour les faits chiffrés (dates, mouvements) au lieu de croire le statut annoncé. La contre-passe ne peut que **bloquer** : jamais débloquer, jamais toucher aux niveaux.
- **Issues** : `A_COMPLETER`, `ENREGISTRABLE`, `ENREGISTREE`, `REJETEE_CONTRAT`, `REJETEE_MOTEUR`, `BLOQUEE_CONTRE_PASSE`. Refus de contrat avant refus du moteur, avant blocage par la passe. **Une seule chance par ligne et par séance après un blocage** : ni autre dossier, ni autre contre-passe (la passe ne se rejoue pas jusqu'à l'avis voulu) ; seule la resoumission strictement identique est reçue, sans être recomptée.
- **`verifier-proposition`** (sur le modèle de `verifier-rapport`) contrôle sans rien écrire dans l'état : dossier seul (`A_COMPLETER`) ou dossier et contre-passe (`ENREGISTRABLE`). Elle écrit `verification.json` et `dossier.md`, que le code compose entièrement : le texte de l'agent y est cité, neutralisé (une ligne, Markdown échappé, liens non cliquables) et présenté comme non vérifié. **`enregistrer-proposition`** est le seul chemin d'enregistrement, et journalise **toute** tentative, rejets compris.
- **Journal de processus** (`processus` dans l'état, schéma 0.3.0) : jours scannés, signaux `LONG_OK` (une fois par séance, écriture seule), dossiers soumis et issue de chacun, passes produites, **part des passes qui ont changé la décision**, accord de la relecture des faits. Les compteurs ne sont jamais purgés ; les 60 derniers signaux et tentatives sont gardés en détail. `porte` mesure la porte du papier, avant la Phase 5 (0 violation, 100 % des dossiers avec une invalidation valide, au moins 20 signaux) : **une mesure, pas une décision**.
- Codes de sortie des nouvelles commandes : 0 si le contrôle réussit (ou si la proposition est enregistrée), 1 pour un refus métier, 2 à 6 comme ci-dessus. `enregistrer-proposition` ne sort en 0 que si la proposition est retenue.

### Phase 4 : rétro-test, puis papier

`poche_retrotest.py` sert à **éliminer les mauvaises idées** avant le papier ; il ne prouve rien. Il rejoue la boucle quotidienne de production sur des séries historiques **sans en réécrire une règle** : `poche_offensive.py` est chargé par son chemin (empreinte SHA-256 vérifiable par `--empreinte-poche`), et c'est lui qui rend le verdict de chaque séance, valide les propositions, simule les exécutions, applique stops, sorties, freins, critère d'arrêt et coûts. Le rétro-test ne fournit que la boucle, les données et les mesures. Il ne teste que la **jambe systématique** : ni la jambe discrétionnaire ni l'agent.

```sh
python3 -I poche_retrotest.py selftest
python3 -I poche_retrotest.py version
python3 -I poche_retrotest.py retrotest --params params.json --empreinte-params <empreinte du prompt> --empreinte-coeur <sha256 de moteur_v3.py> [--empreinte-poche <sha256 de poche_offensive.py>] --donnees donnees.json [--oos-seances 252] [--resultats-ignores] --sortie sortie_retrotest
python3 -I poche_retrotest.py walk-forward --params params.json --empreinte-params <…> --empreinte-coeur <…> --donnees donnees.json [--grille grille.json] [--is-seances 756] [--oos-seances 252] [--resultats-ignores] --sortie sortie_retrotest
```

- **`retrotest`** : paramètres de production seuls, fenêtres de test consécutives, aucun réglage. Le verdict est au mieux `NON_CONCLUANT` (pas de surface de paramètres à examiner).
- **`walk-forward`** : réglage sur une fenêtre d'apprentissage, test hors échantillon, surface des paramètres, sensibilité aux coûts, verdict. Sans `--grille`, la grille par défaut (`GRILLE_DEFAUT`, 81 combinaisons) : de l'ordre de trois minutes sur neuf lignes et 2 200 séances.
- **Données** (`donnees-retrotest`) : `{schema, series, resultats}`. `series` a le format de la collecte de production (`{clé: {marche, ajuste_splits, source, barres: [[date, o, h, b, c, v], …]}}`) ; `resultats` (facultatif) donne, par action, les dates de publication passées et à venir. **Grille** : `{schema: "grille-retrotest", parametres: {"signal.cassure": [40, 55, 80], …}}`. Aucune donnée de marché n'est dans ce dépôt ; le jeu synthétique de l'autotest sert à éprouver le code, et le rapport l'écrit en tête quand les données le sont.
- **Aucun regard vers l'avenir.** À la séance *s*, chaque fonction de production ne voit que les barres jusqu'à *s* (vues bornées). Changer ou supprimer le futur ne change rien au passé : c'est testé, et `selftest` le contrôle.
- **Données strictes.** Une ligne avec la moindre anomalie est **exclue et listée**, jamais réparée ; une anomalie sur l'indice de référence arrête le rétro-test (code 6). Sans calendrier des publications, une action est non négociable, sauf `--resultats-ignores` (le filtre des résultats n'est alors pas exercé, et le rapport le dit).
- **Peu de degrés de liberté.** 4 paramètres au plus, 2 à 5 valeurs chacun, 81 combinaisons au plus, seulement les sections `signal`, `stop` et `sortie` (ni le risque, ni les coûts, ni les freins ; ni `signal.vix_max`, `historique_min` ou `saut_suspect`), la valeur de production dans chaque liste. Ces bornes sont codées, pas réglables.
- **Fenêtres.** Chaque fenêtre repart d'un état vide et solde ses positions à sa dernière clôture (`FIN_FENETRE`) ; les fenêtres de test sont contiguës et ne se recouvrent pas. La combinaison est choisie sur l'apprentissage seul (espérance nette moins une erreur-type, 20 trades au moins ; à défaut, la production). Un gel du disjoncteur est levé après 20 séances de revue simulée ; un arrêt n'est jamais levé.
- **Coûts et indice.** Coûts des paramètres, nuls, puis doublés. Comparaison à l'indice de référence **détenu à la même exposition** que la poche : battre un indice parce qu'on a été moins investi n'est pas un résultat.

**Verdict, écrit avant les résultats** (`SEUILS`, rappelés dans le rapport) : `REJETEE` si au moins 40 trades hors échantillon et un critère éliminatoire échoue (espérance nette strictement positive, aucun arrêt de la poche déclenché, rendement supérieur à l'indice à exposition égale) ; `NON_REJETEE` si les huit critères sont évalués et réussis (en plus : 40 trades, espérance encore positive avec des coûts ×2 et sans les 3 meilleurs trades, au moins la moitié des fenêtres et des combinaisons de la grille positives) ; `NON_CONCLUANT` sinon. **Jamais « validée »** : sans grille, le plateau n'est pas évalué et `NON_REJETEE` est impossible.

- **Sorties** : `rapport_retrotest.json` (audit : conditions, empreintes, critères, fenêtres, surface complète, trades, limites) et `rapport_retrotest.md` (lecture) ; un résumé d'une ligne sur la sortie standard ; la progression sur la sortie d'erreur. Un rapport s'auto-décrit (empreintes du code, des paramètres, des données et de la grille) pour qu'un second rétro-test soit comparable.
- **Codes de sortie** : 0 le rétro-test est allé au bout (le verdict est dans la sortie, `REJETEE` comprise), 1 autotest en échec, 2 paramètres, grille ou arguments refusés, 3 cœur ou poche refusés (empreinte), 5 fichier d'entrée illisible ou sortie impossible à écrire, 6 données inutilisables.
- **Papier** : 8 à 12 semaines, dont la porte de passage porte sur le **processus**, non sur le P&L. Voir [`PROCEDURE_PAPIER.md`](PROCEDURE_PAPIER.md).

### Ce que ces phases ne prouvent pas

Aucune espérance positive n'est établie : la simulation exécute toujours à l'ouverture (pas de remplissage partiel, pas de glissement au-delà du spread modélisé), et l'avantage d'une stratégie ne se juge pas avant plusieurs dizaines de trades. La jambe discrétionnaire ne se teste pas statistiquement ; son garde-fou est le plancher de R. La collecte des séries et la boucle de recherche de l'agent viennent ensuite.

La Phase 3 ne prouve pas non plus que :

- **un fait est vrai** : le code contrôle la forme, la date, la fraîcheur et le lien, jamais le contenu de la source (aucun accès réseau) ; il compare, pour les faits chiffrés, ce que la relecture a lu à ce que l'agent a déclaré, mais ne compare pas le **texte** d'un fait de dossier ;
- **la contre-passe est séparée** : « séparée » est une procédure imposée à l'agent (`CONTRAT_AGENT.md`), pas une propriété que le code peut établir. L'empreinte prouve que la passe porte sur ce dossier exact, pas qu'elle est indépendante ; le code compte seulement combien de fois elle change la décision ;
- **un signal manqué n'a pas existé** : un rattrapage ne journalise que le signal de la séance cible.

La Phase 4 ne prouve pas non plus :

- **qu'une stratégie marche** : un rétro-test positif est compatible avec le hasard (une seule histoire de marché, des paramètres déjà vus, des fenêtres de quelques dizaines de trades). Chaque combinaison de la grille et chaque nouveau rétro-test refait après lecture d'un rapport est un **essai de plus** ; le meilleur d'un grand nombre d'essais est optimiste ;
- **les résultats sur les valeurs disparues** : l'univers fourni est celui d'aujourd'hui, connu après coup (biais du survivant) ; le code ne peut ni le corriger ni le mesurer ;
- **l'exécution réelle** : ouverture suivante, coûts = frais + demi-spread ; ni impact de marché, ni liquidité, ni dividendes (prix), ni change ;
- **le filtre des résultats** sans calendrier des publications (mode `--resultats-ignores`), **ni le recoupement des clôtures** (simulé avec deux sources identiques) ;
- **la jambe discrétionnaire et l'agent**. Les fenêtres soldant leurs positions à leur dernière clôture, un suiveur de tendance y est pénalisé.

Aucun verdict sur des données de marché n'est produit par ce dépôt : il ne contient aucune donnée. Les tests de la poche sont **synthétiques** (graines fixes, aucune donnée personnelle), publics, et passent sur Python 3.10 à 3.13 :

```sh
python3 -B -m unittest test_poche_offensive
python3 -B -m unittest test_poche_retrotest        # environ deux minutes
```

## Ce qu'il ne faut pas publier

Les tests de `moteur_v3.py` (`test_moteur_v3.py`) et les fichiers de rejeu utilisent des données réelles : ils restent privés.
