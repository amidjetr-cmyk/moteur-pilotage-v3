# Procédure du réel : poche offensive (Phase 5)

Ce document fixe comment la poche passe du papier au **réel**, puis comment elle se conduit au premier palier et au-delà. Il ne contient **aucune donnée personnelle** : capital, plafond, univers, décisions écrites et dates vivent dans les paramètres privés et dans les notes privées de l'utilisateur, jamais dans ce dépôt.

Trois règles dominent tout le reste :

1. **Le code ne passe aucun ordre, jamais.** Vous passez les ordres chez le courtier et vous les **confirmez** au moteur, avec le prix et les frais réels. Le moteur ne connaît que ce que vous lui confirmez.
2. **Le réel ne s'active pas tout seul.** Aucun paramètre ne suffit : l'état réel n'existe que si la commande `passage-reel` aboutit, et la lancer est une **décision écrite de l'utilisateur**. Le code vérifie des verrous ; il ne décide pas.
3. **Un palier ne change que par une décision écrite**, quand sa mesure est remplie. Rien ne se relève automatiquement, et le dernier palier n'a pas de suivant.

Ce document décrit une **machinerie** et une procédure. Il ne dit pas que la stratégie gagne : aucune espérance positive n'est établie par ce dépôt (voir § 9).

## 1. Ce que le réel change, et ce qu'il ne change pas

| | Papier | Réel |
|---|---|---|
| Exécution | simulée à l'ouverture suivante, coûts modélisés | **aucune** : vous achetez et vendez, puis confirmez |
| Prix, frais, titres | ceux du modèle | **ceux du courtier**, tels que vous les confirmez |
| Ce que le moteur croit détenir | ce qu'il a simulé | ce que vous avez confirmé |
| Stop | stop simulé dans la barre | **stop natif** posé chez le courtier, que vous confirmez |
| Écart au plan | n'existe pas | mesuré en R, **violation** si hors tolérance |
| Risque par trade | paramètre | paramètre **plafonné par palier** (0,5 %, 0,75 %, 1,0 %) |
| Versement | libre | refusé au-dessus du **plafond de la poche** déclaré |

Inchangé : les règles de signal, de taille, de stop, de sortie, les freins (−8 % : risque ÷ 2, −15 % : gel, −5 R cumulés : jambe discrétionnaire suspendue, deux violations dans le mois civil ou espérance nette négative après 40 trades : arrêt), le contrat de l'agent ([`CONTRAT_AGENT.md`](CONTRAT_AGENT.md)), `moteur_v3.py`, l'état papier (schéma 0.3.0). L'état réel est un **autre document** (schéma 0.4.0) : les deux versions ne se confondent pas.

**Le moteur ne voit que ce qu'on lui confirme.** Un ordre exécuté mais non confirmé lui est invisible ; la position qu'il suit est alors fausse. Tout le dispositif de rappels (§ 4) existe pour cette raison. La confirmation est une tâche quotidienne, pas une formalité.

## 2. Avant le passage : ce qu'il faut avoir

1. **Une version figée.** `moteur_v3.py` et `poche_offensive.py` sont épinglés à un commit, empreintes SHA-256 vérifiées, et ce sont les **mêmes** pour le rétro-test, le papier et le réel. Le code **vérifie** que le rétro-test a été calculé avec ces deux fichiers-là (`RETROTEST_CODE_COEUR`, `RETROTEST_CODE_POCHE`) : tout changement de code après le rétro-test impose de le refaire. Il **ne peut pas vérifier** que le papier a été mené avec ces mêmes fichiers : c'est votre contrôle (`PROCEDURE_PAPIER.md`, § 2 : un changement de code est une nouvelle version, le papier repart de zéro).
2. **Un rétro-test conservé** (`rapport_retrotest.json`), sur **données réelles** (`RETROTEST_SYNTHETIQUE` sinon), de verdict **non rejeté** (`REJETEE` interdit le passage ; `NON_CONCLUANT` passe avec un avertissement, parce qu'il n'établit rien ; `NON_REJETEE` n'est pas une validation).
3. **Un papier abouti** (`PROCEDURE_PAPIER.md`) : état papier final intègre, au moins **40 séances scannées** (`PAPIER_TROP_COURT`), porte du papier remplie (0 violation, 100 % d'invalidations valides, au moins 20 signaux : `PORTE_PAPIER`).
4. **Une décision écrite**, dans le bloc privé `reel` des paramètres :

   ```json
   "mode": "reel",
   "reel": {"palier": 1, "plafond_poche_eur": <montant>, "decision": {"date": "AAAA-MM-JJ", "texte": "<vos mots>", "etat_papier": "<empreinte>", "retrotest": "<empreinte>"}}
   ```

   Le texte (20 à 600 caractères) est **le vôtre** : pourquoi, à quel palier, avec quel plafond. Les deux empreintes désignent **exactement** l'état papier et le rapport sur lesquels vous vous appuyez ; elles se calculent avec `empreinte-document` (§ 3). Le plafond est le montant au-delà duquel la poche ne doit pas monter, quoi qu'il arrive : il est **déclaré par vous**, le code ne le connaît pas autrement (il ne lit ni votre patrimoine ni votre courtier). Le risque par trade des paramètres (`risque.risque_trade_pct`) ne peut pas dépasser celui du palier.
5. **Une séance de départ** : la dernière séance close au moment du passage, qui ne peut pas précéder la fin du papier. La première évaluation rejouera les séances suivantes.
6. **Les notes privées à jour** : journal d'essais (`PROCEDURE_PAPIER.md`, § 8), critères d'arrêt relus (§ 7), plafond, enveloppe (PEA d'abord, puis CTO), courtier, et la manière dont vous poserez le stop natif.

**Le papier ne prouve pas que le réel marchera**, et le passage au réel n'est jamais exigé : c'est une décision, que vous pouvez ne pas prendre.

## 3. Le passage, commande par commande

```sh
python3 -I poche_offensive.py empreinte-document --fichier etat_papier_final.json
python3 -I poche_offensive.py empreinte-document --fichier rapport_retrotest.json
# écrire la décision (texte et deux empreintes) et le bloc reel dans les paramètres privés ; recalculer leur empreinte
python3 -I poche_offensive.py passage-reel --params params.json --empreinte-params <empreinte du prompt> --empreinte-coeur <sha256 de moteur_v3.py> \
        --etat-papier etat_papier_final.json --retrotest rapport_retrotest.json --seance AAAA-MM-JJ --sortie sortie_reel
```

- `passage-reel` écrit `passage_reel.json` (résultat, refus codés, avertissements, empreintes) et, **seulement si les verrous sont remplis**, `etat_poche.json`, l'état réel **plat** : aucune position et aucune proposition du papier n'est convertie (les positions du papier sont des simulations, les propositions en attente sont à enregistrer de nouveau si elles restent valables : avertissements).
- Il **n'écrase jamais** un `etat_poche.json` existant (`DESTINATION_OCCUPEE`) : utiliser un dossier de sortie neuf. Ce garde-fou protège aussi l'état papier, qui est la preuve sur laquelle repose la décision.
- Code de sortie : 0 passage accompli, 1 refus (un verrou ou la destination : lire `passage_reel.json`), 2 paramètres refusés, 3 empreinte du cœur refusée, 5 fichier illisible.
- `etat-initial` **refuse** le mode `reel` : il n'existe pas d'autre chemin vers un état réel.

| Code de refus | Ce qu'il dit |
|---|---|
| `PARAMS_INVALIDES` | paramètres ou bloc `reel` invalides, ou mode pas `reel` |
| `ETAT_PAPIER_INVALIDE` · `ETAT_PAPIER_MODE` · `ETAT_PAPIER_EMPREINTE` | l'état fourni n'est pas un état papier intègre, ou n'est pas celui que la décision désigne |
| `PAPIER_TROP_COURT` | moins de 40 séances scannées |
| `PORTE_PAPIER` | violation, invalidation manquante ou moins de 20 signaux |
| `RETROTEST_INVALIDE` · `RETROTEST_EMPREINTE` | rapport illisible, d'un autre schéma, ou pas celui que la décision désigne |
| `RETROTEST_REJETEE` · `RETROTEST_SYNTHETIQUE` | verdict `REJETEE` ; rapport sur données synthétiques |
| `RETROTEST_CODE_COEUR` · `RETROTEST_CODE_POCHE` | rapport calculé avec d'autres fichiers que ceux qui tournent |
| `SEANCE_INVALIDE` · `SEANCE_ANTERIEURE` | date mal formée, jour sans séance Euronext Paris, ou antérieure à la fin du papier |
| `DESTINATION_OCCUPEE` | un `etat_poche.json` existe déjà dans le dossier de sortie |

Avertissements (le passage a lieu) : rétro-test `NON_CONCLUANT` ; lignes de l'univers absentes du rétro-test ; positions ou propositions du papier non reprises.

Après le passage : conserver l'état papier d'origine à part, **jamais** dans le dossier de l'état réel ; le nouvel `etat_poche.json` est le document d'état privé de la poche réelle. À partir de là, `evaluer` et `decision` travaillent en mode réel ; toute incohérence entre paramètres et état (mode, capital initial, palier, décision écrite modifiée après coup) les **refuse** (code 4) : la décision écrite ne se réécrit pas.

## 4. Le déroulé quotidien en réel

C'est celui de [`CONTRAT_AGENT.md`](CONTRAT_AGENT.md), § 2 (collecte, `verifier-faits`, `evaluer`, recherche, dossier, `verifier-proposition`, contre-passe séparée, `enregistrer-proposition`, diffusion des textes du code), **plus la boucle de confirmation**. Un jour de bourse typique :

1. **Avant l'ouverture** : lire `ordres.json` et la section « À avoir en place » du rapport. Passer chez le courtier : les ordres d'achat à cours limité listés (jamais au-dessus de la limite), les ordres stop natifs (au stop requis), les ordres de vente des sorties signalées. Une position dont **toute** la vente est signalée (stop touché, par exemple) n'y figure plus : plus de stop ni d'objectif à garder, seule la vente de « À confirmer » compte.
2. **Après l'exécution** : confirmer chaque exécution (§ 5). **Les achats avant d'évaluer la séance** (la position existe alors pour sa barre d'entrée), **les ventes après** (le moteur a signalé la sortie).
3. **Après la clôture** : collecte, `evaluer`. L'état avance séance par séance ; une séance déjà traitée n'est jamais rejouée.
4. **Lire les alertes** : tout ce qui est « à confirmer » ou « à relever » attend une action de votre part.

Les rappels du moteur (notifiés, répétés à chaque séance tant que rien n'est fait) :

| Évènement | Ce que le moteur attend de vous |
|---|---|
| `ENTREE_A_CONFIRMER` | de la première à la dernière séance de la fenêtre de la proposition : si l'achat a été exécuté, le confirmer ; sinon rien |
| `ENTREE_NON_CONFIRMEE` | une séance après le dernier jour : proposition retirée ; retirer l'ordre d'achat s'il est encore actif chez le courtier |
| `SORTIE_A_CONFIRMER` | une sortie est décidée par les règles (stop touché, objectif, sortie planifiée ou au temps) : passer l'ordre, puis confirmer la vente |
| `CONFIRMATION_ATTENDUE` | une sortie signalée n'est toujours pas confirmée (à chaque séance) |
| `STOP_NATIF_ABSENT` | aucun stop natif confirmé : le poser au stop requis et le confirmer ; **violation** enregistrée dès la séance suivant l'entrée (une seule par position) |
| `STOP_A_RELEVER` | le stop natif confirmé est sous le stop que le plan a relevé : le relever (tolérance de 0,1 %) ; une alerte, pas une violation |

## 5. Les confirmations

Toutes passent par `decision` (état intact en cas de refus, motif lisible ; `--date` est la date d'**exécution**) :

```sh
python3 -I poche_offensive.py decision --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json \
        --type CONFIRMER_ACHAT --id <proposition> --unites <n> --prix <prix> --frais <frais> [--stop-natif <niveau>] --date AAAA-MM-JJ --sortie sortie
```

| Décision | Arguments | Ce qu'elle fait | Refus ou violation |
|---|---|---|---|
| `CONFIRMER_ACHAT` | `--id` (proposition), `--unites`, `--prix`, `--frais`, `--stop-natif` (facultatif) | ouvre la position **aux données réelles** ; le plan de sortie se calcule sur le prix réel ; le cash est débité | refus : date hors de la fenêtre de la proposition, cash insuffisant (aucun levier), stop natif égal ou supérieur au prix. Violations : `EXEC_AU_DESSUS_LIMITE` (prix > limite + 0,1 %), `EXEC_TAILLE_HORS_PLAN` (plus de titres que le plan), `STOP_NATIF_SOUS_LE_PLAN` |
| `CONFIRMER_STOP` | `--id` (position), `--niveau` | enregistre le stop natif posé ou relevé | refus : niveau égal ou supérieur au dernier cours connu (le stop se déclencherait aussitôt), ou stop natif abaissé (un stop natif ne s'abaisse jamais dans le moteur : un stop abaissé chez le courtier se déclare par `VIOLATION`). Violation : premier stop sous le stop du plan |
| `CONFIRMER_VENTE` | `--id`, `--unites`, `--prix`, `--frais`, `[--raison --motif]` | solde **dans l'ordre** les sorties signalées, mesure l'écart de prix en R (positif : défavorable) ; clôt la position quand plus aucun titre n'est détenu | refus : plus de titres que détenus. Une vente **au-delà des sorties signalées** est une sortie hors signal : elle solde toute la position, avec `--raison` (`THESE_INVALIDEE`, `DECISION_UTILISATEUR`, `REVUE`) et `--motif` obligatoires, et se compte (« sorties hors signal ») |
| `SORTIE_NON_EXECUTEE` | `--id`, `--motif` | les titres d'une sortie signalée et non exécutée reviennent à la position, qui reste évaluée | **toujours une violation** (`SORTIE_NON_APPLIQUEE`) : le plan n'a pas été appliqué |
| `SORTIE_PLANIFIEE` | `--id`, `--raison`, `--motif` | une sortie que vous décidez (et motivez) avant de passer l'ordre ; la vente qui l'exécute n'est pas « hors signal » | — |
| `VIOLATION` | `--code`, `--detail` | **à déclarer vous-même** : un trade hors proposition, un stop abaissé chez le courtier, toute entorse dont le moteur n'a pas connaissance | — |
| `VERSEMENT` · `RETRAIT` | `--montant` | capital ; un versement est **refusé** si la poche (valeur ou apports nets, le plus grand) passerait au-dessus du plafond déclaré | relever le plafond est une décision à écrire dans les paramètres |

Règles qui valent pour toutes les confirmations :

- **Une confirmation partielle est permise.** Acheter moins de titres que le plan ouvre une position plus petite ; vendre une partie d'une sortie signalée laisse le reste à confirmer. Un achat de plus que le plan est une violation.
- **Tolérance de prix de 0,1 %** (pas de cotation) pour les comparaisons de niveaux. Au-delà, c'est un écart.
- **Une séance déjà évaluée** : un achat confirmé à une date que le moteur a déjà évaluée n'a pas reçu sa barre d'entrée ; le moteur le dit (« contrôler le stop chez le courtier »). C'est la raison de l'ordre « achats avant évaluation ».
- **Un trade hors proposition n'est pas suivi.** Le moteur ne peut pas suivre ce qui ne vient pas d'une proposition enregistrée ; le déclarer par `VIOLATION`.
- **Un ordre qui n'a pas été exécuté** (non rempli, annulé) ne se confirme pas : rien n'est à enregistrer ; la proposition expire d'elle-même.
- **Dividendes** : les cours sont des prix, hors dividendes (positions comme indice) ; ils ne sont pas dans le résultat de la poche.

Les violations **comptent** : deux dans le mois civil arrêtent la poche (`arret_poche`). Elles ne s'effacent pas ; l'arrêt ne se lève que par `LEVER_ARRET`, motivé, et le critère repart alors d'une base neuve.

## 6. La revue hebdomadaire du réel (30 minutes, jour fixé à l'avance)

À faire en plus de celle de [`PROCEDURE_PAPIER.md`](PROCEDURE_PAPIER.md), § 4, à partir de `rapport_poche.md` et `kpi.json` (section `reel`) :

| Point | Où le lire | Ce qui alerte |
|---|---|---|
| **Rapprochement avec le courtier** | positions détenues et cash du rapport contre le relevé du courtier | tout écart : une exécution non confirmée ; confirmer ou déclarer, **avant** la séance suivante |
| Stops natifs | `stops_natifs` (absents, en retard) | tout stop absent ou en retard sur une position détenue |
| Sorties à confirmer | `confirmations_attendues` | tout ce qui traîne plus d'une séance |
| Écart d'exécution | `execution` : écart moyen d'entrée et de sortie, en R, positif quand défavorable | un écart moyen durablement défavorable : le plan n'est pas exécutable aux prix observés ; il se mesure, il ne se corrige pas en cours de route |
| Sorties hors signal | `execution.sorties_hors_signal` | leur nombre croît : le processus est contourné |
| Violations | `violations` | une seule : noter la cause (processus, outil, courtier) |
| Plafond | `plafond` (valeur, apports nets, dépassé) | `depasse` : ne plus verser ; décider du plafond par écrit |
| Freins | gel, risque divisé, suspension, arrêt | tout déclenchement est noté et suivi |

La revue ne lit pas le P&L pour décider d'un réglage : à ces effectifs, il est plus bruité que n'importe quel avantage plausible.

## 7. Critères d'arrêt (écrits avant, appliqués tels quels)

Ce sont ceux de la poche, déjà codés (`disjoncteurs`, `arret_*`), inchangés en réel :

- drawdown de la poche à −8 % : risque par trade ÷ 2 ; à −15 % : gel (revue obligatoire) ;
- jambe discrétionnaire : suspendue sous −5 R cumulés (25 % du budget de risque au plus) ;
- arrêt de la poche : espérance nette négative après 40 trades, ou deux violations de contraintes dans le mois civil ;
- revue à 12 mois (puis 24, 36) : une poche sous l'indice de référence appelle une revue.

Un frein est une **limite à sens unique** : seule une décision humaine motivée le lève (`LEVER_GEL`, `LEVER_SUSPENSION`, `LEVER_ARRET`), journalisée. **Un arrêt se lève pour reprendre une idée corrigée, pas pour finir la période prévue.** Une proposition en attente ne survit pas à un frein (évènement `ENTREE_ANNULEE` avec son motif : retirer l'ordre d'achat chez le courtier).

## 8. Les paliers

| Palier | Risque maximal par trade (part de la poche) |
|---|---|
| 1 | 0,50 % |
| 2 | 0,75 % |
| 3 | 1,00 % (le dernier : aller au-delà demande une nouvelle conception, pas une décision) |

Le palier de départ vient de la décision écrite. **Rien ne le relève seul.** `kpi.json` et le rapport affichent la **mesure du palier suivant** (`reel.palier`), calculée **depuis la base du palier courant** (le dernier changement de palier, ou le passage au réel) :

| Critère | Seuil |
|---|---|
| trades clos | au moins 30 |
| espérance nette | strictement positive |
| violations depuis la base | 0 |
| drawdown maximal du palier | strictement inférieur au seuil de demi-risque (−8 % par défaut) |
| poche face à l'indice de référence depuis la base | au moins égale (au moins deux points hebdomadaires) |
| freins | `NORMAL`, aucun arrêt, aucune suspension |
| confirmations en attente | aucune |

**C'est une mesure, jamais une décision.** 30 trades donnent une erreur-type de l'espérance d'environ 0,27 R : un critère rempli n'établit pas un avantage, il établit qu'**aucun signal d'alerte** n'est apparu sur la période. Même rempli, le passage reste facultatif.

Le passage est une décision écrite :

```sh
python3 -I poche_offensive.py decision --params params.json --empreinte-params <…> --empreinte-coeur <…> --etat sortie/etat_poche.json \
        --type PASSER_PALIER --motif "<vos mots>" --date AAAA-MM-JJ --sortie sortie
```

Elle est refusée si la mesure n'est pas remplie (la liste des critères en échec est donnée) ou s'il n'y a pas de palier suivant. Elle remet à zéro la base de mesure (effectif, somme de R, date) ; le drawdown du palier repart du drawdown du jour. **Les paramètres doivent ensuite suivre** (`reel.palier`, et `risque.risque_trade_pct` si vous voulez le nouveau risque), avec une nouvelle empreinte : tant qu'ils ne l'ont pas fait, `evaluer` et les autres décisions **refusent** la poche (incohérence paramètres / état). C'est voulu : un palier ne se change jamais à moitié.

## 9. Ce que le réel ne prouve pas, et ce que le code ne fait pas

- **Aucune espérance positive n'est établie.** Ni le rétro-test, ni le papier, ni les premiers trades réels ne tranchent : à 30 trades, l'erreur-type est de l'ordre de 0,27 R ; il faut des dizaines de trades de plus, et un indice battu **net de tout**, pour qu'un signe commence à se lire.
- **Le code ne passe aucun ordre et ne parle à aucun courtier.** Il ne vérifie ni votre relevé, ni votre solde, ni qu'un stop natif existe : il enregistre ce que vous confirmez. La fiabilité du rapport est celle de vos confirmations.
- **Un ordre exécuté et non confirmé est invisible.** Les rappels réduisent ce risque, ils ne l'éliminent pas. C'est la raison de la revue hebdomadaire de rapprochement (§ 6).
- **Le plafond est déclaratif.** Le code refuse un versement qui le franchit ; il ne connaît ni votre patrimoine, ni vos autres comptes.
- **Un trade hors proposition échappe au moteur** (§ 5) ; l'écart d'exécution est mesuré sur ce qui est confirmé, pas sur ce qui a été passé.
- **Les seuils de cette phase sont des choix de conception**, à relire et à assumer avant le passage : risque par palier (0,5 / 0,75 / 1,0 %), les écarts comptés comme violations, le minimum de 40 séances de papier, la tolérance de prix de 0,1 %, les 30 trades de la mesure d'un palier, la règle du stop natif absent (violation dès la séance suivant l'entrée, aussi quand la sortie est signalée ce jour-là), le refus d'écraser un état existant. Ils sont codés (non réglables par le bloc privé) précisément pour qu'ils ne bougent pas en route.
- **Univers et enveloppes** : le code ne distingue pas PEA et CTO au-delà de l'étiquette `enveloppe` de chaque ligne ; l'éligibilité réelle d'un titre à une enveloppe se vérifie chez le courtier.
- **Fiscalité, change, liquidité, impact de marché, dividendes** : hors du modèle.

Le passage au réel, le plafond, le palier et l'arrêt appartiennent à l'utilisateur. Le code les rend **vérifiables et refusables** ; il ne les prend jamais à sa place.
