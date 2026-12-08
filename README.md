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

## Poche offensive (phases 1 à 4 : simulation ; phase 5 : machinerie du réel, verrouillée)

`poche_offensive.py` est la brique de calcul d'une poche satellite **offensive** : long seul, sans levier ni dérivés, 2 à 12 semaines, décisions sur clôtures quotidiennes. Comme le reste du dépôt, elle ne passe aucun ordre. Des phases 1 à 4, tout est une **simulation** (mode `papier`). La phase 5 ajoute la machinerie du mode `reel`, qui **ne passe toujours aucun ordre** : l'utilisateur les passe chez le courtier et les **confirme** au moteur ; le mode ne s'active que par une commande explicite (`passage-reel`) qui vérifie des verrous, après une décision écrite de l'utilisateur. Procédure : [`PROCEDURE_REEL.md`](PROCEDURE_REEL.md).

`moteur_v3.py` n'est pas modifié. La poche le charge **par son chemin**, après vérification de son empreinte SHA-256 : `python3 -I` n'ajoute pas le dossier du script à `sys.path`, un `import moteur_v3` y échouerait. Calendriers, empreintes et recoupement des clôtures (deux sources) sont réutilisés, pas copiés.

```sh
python3 -I poche_offensive.py selftest
python3 -I poche_offensive.py empreinte-document --fichier document.json [--empreinte-coeur <sha256 de moteur_v3.py>]
python3 -I poche_offensive.py passage-reel --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat-papier etat_papier_final.json --retrotest rapport_retrotest.json --seance AAAA-MM-JJ --sortie sortie_reel
python3 -I poche_offensive.py etat-initial --params params.json --empreinte-params <empreinte du prompt> --empreinte-coeur <sha256 de moteur_v3.py> [--seance AAAA-MM-JJ] --sortie sortie
python3 -I poche_offensive.py scan --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py valider-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --proposition proposition.json --sortie sortie
python3 -I poche_offensive.py verifier-faits --params params.json --empreinte-params <…> --empreinte-coeur <…> --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py verifier-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --dossier dossier.json [--contre-passe contre_passe.json] --sortie sortie
python3 -I poche_offensive.py gabarit-contre-passe --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --collecte collecte.json --dossier dossier.json --sortie sortie
python3 -I poche_offensive.py enregistrer-proposition --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json [--sauvegardes sortie/sauvegardes_poche.json] --collecte collecte.json --dossier dossier.json --contre-passe contre_passe.json --sortie sortie
python3 -I poche_offensive.py evaluer --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json [--sauvegardes sortie/sauvegardes_poche.json] --collecte collecte.json --sortie sortie
python3 -I poche_offensive.py decision --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json --type VERSEMENT --date AAAA-MM-JJ --montant 500 --motif "…" --sortie sortie
python3 -I poche_offensive.py decision … --type CONFIRMER_ACHAT --id <proposition> --unites <n> --prix <prix> --frais <frais> [--stop-natif <niveau>] --date AAAA-MM-JJ     # réel seulement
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

### Phase 5 : le mode réel (machinerie ; activation verrouillée)

La phase 5 construit la machinerie, la procédure et les tests du réel. **Elle n'active rien** : le mode `reel` n'existe que si l'utilisateur lance `passage-reel` après avoir écrit sa décision, et le code ne le fait jamais seul. Le palier 1, ses seuils et son calendrier restent à la décision de l'utilisateur. Le détail opérationnel est dans [`PROCEDURE_REEL.md`](PROCEDURE_REEL.md).

- **Aucun ordre, aucune exécution simulée.** Le moteur ne connaît que ce que l'utilisateur confirme, avec le prix et les frais réels : `CONFIRMER_ACHAT`, `CONFIRMER_VENTE`, `CONFIRMER_STOP`, `SORTIE_NON_EXECUTEE`. Une proposition retenue est **rappelée** (`ENTREE_A_CONFIRMER`) pendant sa fenêtre ; une sortie décidée par les règles (stop, objectif, sortie planifiée ou au temps) devient une **sortie à confirmer**, rappelée à chaque séance. La position suit le plan ; les titres valorisés sont ceux que l'utilisateur détient. Un ordre exécuté et non confirmé est **invisible** pour le moteur : c'est la limite centrale du réel.
- **Écarts au plan comptés.** Le prix d'exécution contre la limite d'achat, les titres contre le plan, le stop natif contre le stop requis, une sortie signalée et non exécutée, l'absence de stop natif confirmé : chacun est une **violation** (`EXEC_AU_DESSUS_LIMITE`, `EXEC_TAILLE_HORS_PLAN`, `STOP_NATIF_SOUS_LE_PLAN`, `SORTIE_NON_APPLIQUEE`, `STOP_NATIF_ABSENT`) ; deux dans le mois civil arrêtent la poche. Un stop natif en retard sur un stop relevé n'est qu'une **alerte**. L'écart de prix à l'exécution se mesure en R (positif : défavorable).
- **Verrous d'activation** (`passage-reel`, un code de refus chacun) : paramètres valides, état papier intègre désigné par empreinte, au moins 40 séances scannées, porte du papier remplie, rétro-test désigné par empreinte, non rejeté, sur données réelles et calculé avec les fichiers qui tournent, séance de départ valide ; le passage n'écrase jamais un `etat_poche.json` existant (`DESTINATION_OCCUPEE` : dossier de sortie neuf). Il crée un état réel **plat** (aucune position papier convertie). `etat-initial` refuse le mode `reel` : il n'y a pas d'autre chemin.
- **Paliers.** Risque par trade au plus de 0,50 %, 0,75 % puis 1,00 % de la poche (valeurs codées). `kpi.json` et le rapport portent la **mesure** du palier suivant (30 trades clos, espérance nette positive, aucune violation, drawdown du palier sous le seuil de demi-risque, poche au moins égale à l'indice, freins normaux, aucune confirmation en attente) ; **une mesure, jamais une décision** : `PASSER_PALIER` est une décision écrite, refusée tant que la mesure n'est pas remplie, après laquelle les paramètres doivent suivre (sinon la poche est refusée). Un `VERSEMENT` est refusé au-dessus du **plafond** déclaré de la poche.
- **Schéma d'état.** Le réel est un document à part (0.4.0, section `reel` : origine du passage, palier, écarts d'exécution, pistes d'audit des confirmations) ; l'état papier reste en 0.3.0, inchangé. Les deux versions ne se mélangent pas : un état d'un autre mode est refusé.
- **Rapport, notifications, ordres.** En réel, le rapport dit en tête que le programme ne passe aucun ordre, liste les positions détenues et ce qui attend une confirmation, l'exécution réelle, le palier ; `ordres.json` porte les ordres à avoir en place (stops natifs inclus) et ce qui est à confirmer. Les textes sont produits par le code, comme en papier.
- Codes de sortie de `passage-reel` : 0 passage accompli, 1 refus (lire `passage_reel.json`), 2 paramètres, 3 empreinte du cœur, 5 fichier illisible.

### Collecte quotidienne : `poche_collecte.py`

Produit le `collecte.json` que les commandes ci-dessus consomment, à partir de deux sources publiques et gratuites, sans clé ni compte : l'API « chart » de Yahoo (séries journalières ajustées des splits) et la page de cotation publique du courtier (seconde source de la clôture). Il se charge comme les autres (`python3 -I`, empreintes vérifiées) et réutilise par leur chemin le cœur et la poche, dont il ne copie ni le calendrier ni la règle de recoupement.

```sh
python3 -I poche_collecte.py selftest
python3 -I poche_collecte.py version
python3 -I poche_collecte.py collecter --params params.json --empreinte-params <…> --empreinte-coeur <…> [--empreinte-poche <…>] --sortie sortie_collecte [--maintenant AAAA-MM-JJThh:mm:ssZ] [--cache dossier] [--pause 3] [--attente-429 90] [--historique-jours 800]
```

- **Sorties** : `collecte.json` (une ligne : `run`, `series`, `observations`, et `faits` vide, que l'agent complète) et `collecte_diagnostic.json` (par ligne : état de chaque source, incidents comptés, écart des deux clôtures, qualité de la clôture selon la règle du cœur). La séance cible est la dernière séance close avant l'instant donné.
- **Clôture manquante.** Yahoo sert la barre de la dernière séance avec `close: null` pendant des heures. Elle n'est complétée que si **tout** est réuni : ouverture, plus haut et plus bas présents ; cotation de Yahoo datée de la séance et postérieure à la fin de l'enchère de clôture (clôture + 5 minutes) ; cotation comprise dans la barre ; page du courtier qui confirme (marqueur « (c) », date de la séance, écart d'au plus 0,05 %). Sinon la barre est écartée, la série s'arrête la veille et le moteur bloque la ligne (`SERIE_PERIMEE`) : l'échec va vers le refus de décider. Après l'ouverture suivante, la cotation de Yahoo change de jour : collecter entre la clôture (plus quelques minutes) et l'ouverture suivante.
- **Écartées, avec incident compté** : barres d'un jour férié aux prix plats et au volume nul (artefact connu de Yahoo), barres incomplètes anciennes, dates doubles divergentes. **Ignorées** : barres postérieures à la séance cible. Les lectures vérifient symbole, devise (EUR) et place (Paris) ; pour la page du courtier, l'accord du cours affiché avec le cours structuré et le mnémonique : sinon la ligne est refusée (`ILLISIBLE`), jamais devinée.
- **Politesse** : 3 secondes par défaut entre deux requêtes (à ne pas réduire en production), une seule reprise après un refus de débit (HTTP 429), après une longue attente, abandon d'un site après trois refus ; ni rotation d'adresse ni en-tête trompeur. Seuls les hôtes de la liste, en https, sont ouverts ; une redirection hors hôte est refusée ; les réponses sont bornées en taille. Les adresses ne contiennent que des symboles de valeurs : rien de personnel.
- **Reprise** : `--cache` désigne un dossier où les réponses de moins d'une heure sont relues au lieu d'être redemandées, pour reprendre une collecte interrompue sans solliciter de nouveau les sites ; il ne sert pas à rejouer la collecte du lendemain.
- **Codes de sortie** : 0 ; 1 autotest en échec ; 2 paramètres ou options refusés ; 3 empreinte du cœur ou de la poche refusée ; 5 fichier illisible ou sortie impossible à écrire ; 6 rien d'utilisable (indice ou séries du jour absents : les fichiers, diagnostic compris, sont tout de même écrits).
- **À lire par qui l'exploite** : ce sont des sources non officielles, aux formats susceptibles de changer sans préavis, et leurs conditions d'usage sont à lire avant de planifier la collecte.

### Essai n°2 : `poche_rotation.py` (rotation mensuelle, un seul passage)

Le rétro-test n°1 (cassure à stops ATR) a été **rejeté** : espérance brute proche de zéro, les frais ont fait le négatif. L'essai n°2 teste une autre hypothèse,
écrite avant le code : une rotation mensuelle par force relative (score sur 6 mois hors le dernier mois, quatre lignes, sortie au rang 8, filtre de l'indice sous
sa moyenne à 200 jours) passe peu d'ordres et subit donc moins de frais. Aucun paramètre n'est réglé, aucune grille.

- `python3 -I poche_rotation.py selftest` · `version` · `executer --params … --empreinte-params … --donnees … --sortie …` (refuse d'écraser un rapport : un seul passage).
- Barre fixée d'avance : espérance nette par trade positive, rendement supérieur à celui de l'indice à exposition égale, positive à frais doublés, plus de la moitié
  des quatre fenêtres positives, au moins 40 trades. Sinon `REJETEE` (éliminatoire) ou `NON_CONCLUANT`. Jamais « validée ».
- Les paramètres (l'univers) et les données restent hors du dépôt ; le rapport porte les empreintes du code, des paramètres et des données.
- Les données 2017-2026 sont déjà vues pour l'essai n°1 : un succès ne vaudrait que très peu, un échec suffit à écarter l'idée.

### Ce que ces phases ne prouvent pas

Aucune espérance positive n'est établie : la simulation exécute toujours à l'ouverture (pas de remplissage partiel, pas de glissement au-delà du spread modélisé), et l'avantage d'une stratégie ne se juge pas avant plusieurs dizaines de trades. La jambe discrétionnaire ne se teste pas statistiquement ; son garde-fou est le plancher de R. La collecte quotidienne est décrite plus haut (`poche_collecte.py`) ; la boucle de recherche de l'agent reste à la charge de la tâche planifiée.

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

La Phase 5 ne prouve pas non plus :

- **que le réel marchera** : aucun verdict sur des données réelles n'est produit ici. Un verrou rempli atteste des papiers (un papier abouti, un rétro-test non rejeté, une décision écrite), jamais une espérance ; à 30 trades, l'erreur-type de l'espérance est de l'ordre de 0,27 R ;
- **que les confirmations sont exactes** : le moteur n'a ni relevé de courtier ni accès à un compte ; il ne voit pas un ordre exécuté et non confirmé, ni un trade hors proposition (à déclarer par `VIOLATION`). Le plafond de la poche est déclaré par l'utilisateur, le code ne le vérifie pas ;
- **que ses seuils sont les bons** : les trois risques par palier, les écarts comptés comme violations, les 40 séances de papier minimales, la tolérance de prix de 0,1 %, les 30 trades d'un palier et la règle du stop natif absent sont des **choix de conception** proposés, codés pour ne pas bouger en route, à relire et à assumer par l'utilisateur avant tout passage ;
- **le coût réel** : les dividendes, la fiscalité, le change, la liquidité et l'impact de marché sont hors du modèle.

La collecte ne prouve pas non plus :

- **qu'un cours est juste** : deux sites qui s'accordent ne sont pas deux sources indépendantes de la vérité (ils peuvent reprendre le même flux). Le recoupement attrape une erreur de lecture ou une page périmée, pas une erreur à la source ;
- **que les formats tiendront** : les lecteurs sont éprouvés sur des réponses synthétiques et sur des pages réelles relevées à l'écriture (non versionnées ici) ; aucun test de ce dépôt n'interroge les sites. Un format qui change doit produire une ligne refusée, jamais une valeur devinée ;
- **qu'une collecte a eu lieu** : seul le diagnostic du jour le dit. Sans collecte du jour, l'état n'avance pas.

Aucun verdict sur des données de marché n'est produit par ce dépôt : il ne contient aucune donnée. Les tests de la poche sont **synthétiques** (graines fixes, aucune donnée personnelle), publics, et passent sur Python 3.10 à 3.13 :

```sh
python3 -B -m unittest test_poche_offensive
python3 -B -m unittest test_poche_reel             # environ quinze secondes
python3 -B -m unittest test_poche_retrotest        # environ deux minutes
python3 -B -m unittest test_poche_collecte         # quelques secondes ; aucun accès réseau
python3 -B -m unittest test_poche_rotation         # moins d'une seconde ; données synthétiques
```

## Ce qu'il ne faut pas publier

Les tests de `moteur_v3.py` (`test_moteur_v3.py`) et les fichiers de rejeu utilisent des données réelles : ils restent privés.
