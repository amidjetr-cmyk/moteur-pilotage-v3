# Procédure du papier : poche offensive (Phase 4)

Ce document fixe comment se déroulent les 8 à 12 semaines de **papier** qui suivent le rétro-test (`poche_retrotest.py`) et précèdent tout palier réel. Il ne contient **aucune donnée personnelle** : capital, univers, seuils et dates vivent dans les paramètres privés et dans les notes privées de l'utilisateur, jamais dans ce dépôt.

Tout ce qui suit est une **simulation**. Ni le code ni l'agent ne passent d'ordre. Le passage au réel (Phase 5) est décrit dans [`PROCEDURE_REEL.md`](PROCEDURE_REEL.md) : le code le verrouille (dont 40 séances scannées au moins en papier), et il reste une décision de l'utilisateur.

## 1. Ce que le papier mesure, et ce qu'il ne mesure pas

- Le **rétro-test** élimine les mauvaises idées : une espérance négative nette de coûts, une idée qui ne survit pas à des coûts doublés, un résultat qui tient à trois trades. Il ne prouve rien d'une stratégie (une seule histoire de marché, univers connu après coup).
- Le **papier** teste le **processus** : l'agent remet-il des dossiers conformes, sourcés, avec une invalidation ? La contre-passe fait-elle son travail ? Les données arrivent-elles ? L'utilisateur tient-il la routine quotidienne ? **Il ne tranche pas sur la rentabilité** : 8 à 12 semaines donnent quelques trades, et l'erreur-type de l'espérance (≈ 1,5 R ÷ √n) y est plus grande que n'importe quel avantage plausible.
- La porte de passage du papier porte donc sur le **processus**, pas sur le P&L.

## 2. Avant de commencer

1. **Rétro-test fait et conservé.** `rapport_retrotest.json` et `rapport_retrotest.md` (voir le README) sont gardés avec leurs empreintes. Si le verdict est `REJETEE`, **le papier ne commence pas avec ces paramètres** : revoir l'idée ; un nouveau réglage est un nouvel essai, à compter (§ 8). `NON_CONCLUANT` n'élimine rien et n'établit rien ; `NON_REJETEE` n'est pas une validation.
2. **Une version figée.** L'empreinte des paramètres du papier (`--empreinte-params`) est celle du rétro-test (`empreintes.params` du rapport), et les deux fichiers de code sont épinglés à un commit, empreintes SHA-256 vérifiées. Tout changement de paramètre ou de code après le début est une **nouvelle version** : le papier repart de zéro.
3. **Mode `papier`**, capital simulé égal au montant du palier réel envisagé, état créé par `etat-initial` (voir le README).
4. **Dates écrites à l'avance** : début, fin (entre 8 et 12 semaines), jour de la revue hebdomadaire. La fin n'est ni avancée ni repoussée selon que les résultats plaisent ou non.
5. **Critères d'arrêt écrits à l'avance** (§ 5).
6. **Journal d'essais à jour** (§ 8) : combien de rétro-tests, de grilles et de versions de paramètres ont été vus avant celui-ci.

## 3. Déroulé quotidien

C'est celui de [`CONTRAT_AGENT.md`](CONTRAT_AGENT.md), § 2 : collecte, `verifier-faits`, `evaluer`, recherche, dossier, `verifier-proposition`, contre-passe séparée, `enregistrer-proposition`, diffusion des textes du code. Rien de plus, rien de moins.

- **Personne ne passe d'ordre.** L'exécution est simulée à l'ouverture suivante par `evaluer`. `ordres.json` est l'instantané des ordres qui devraient exister chez un courtier ; il sert à vérifier que la routine serait tenable, pas à agir.
- **Une séance manquée se rattrape par `evaluer`** (plus de 20 séances : `BLOQUE_RATTRAPAGE`, revue manuelle). Les signaux d'une séance manquée ne sont pas reconstitués : seule la séance cible est journalisée.
- **Une donnée douteuse n'avance pas l'état** (`DONNEE_BLOQUANTE`) : rien n'est « réparé » pour avancer. Les blocages sont comptés dans la revue hebdomadaire.
- Le cœur reste en statut `PROVISOIRE` (mode d'observation de `moteur_v3.py`) : cette procédure ne le change pas.

## 4. Revue hebdomadaire (15 minutes, jour fixé à l'avance)

À partir de `rapport_poche.md` et `kpi.json`, noter :

| Point | Où le lire | Ce qui alerte |
|-------|------------|---------------|
| Séances traitées et blocages de données | rapport, `jours_scannes` ; alertes `DONNEE_BLOQUANTE` | plus de deux blocages dans la semaine : la collecte est le problème, pas la stratégie |
| Signaux journalisés | `processus.signaux` | aucun signal sur plusieurs semaines : comparer à la fréquence du rétro-test (§ 7) |
| Dossiers soumis, refus du contrat, refus du moteur | `processus.dossiers`, `rejets_contrat`, `rejets_moteur` | des refus répétés pour la même cause : le contrat n'est pas respecté |
| Invalidation valide | `invalidation_valide_pct` | tout ce qui est sous 100 % : la porte se ferme |
| Contre-passe | `contre_passe_change_decision_pct`, `faits_en_desaccord_pct` | 0 % sur de nombreuses passes : la passe n'apporte rien (ou n'est pas séparée) ; un fort désaccord sur les faits : les sources sont fragiles |
| Violations | `violations` | une seule : voir § 5 |
| Freins | gel, risque divisé, suspension de la jambe discrétionnaire | tout déclenchement est noté et suivi (§ 5) |

La revue ne regarde pas le P&L pour décider d'un réglage : le P&L du papier est trop bruité pour piloter quoi que ce soit.

## 5. Critères d'arrêt (écrits avant, appliqués tels quels)

Ce sont ceux de la poche, déjà codés (`disjoncteurs`, `arret_*`) et appliqués au papier **comme s'ils étaient réels** :

- drawdown de la poche à −8 % : risque par trade divisé par deux ; à −15 % : gel (revue obligatoire) ;
- jambe discrétionnaire : suspendue sous −5 R cumulés ;
- arrêt de la poche : espérance nette négative après 40 trades, ou deux violations de contraintes dans le mois.

En plus, pour le papier seulement :

- **Une violation de contrainte ferme la porte** (0 exigée). Elle se journalise par `decision` avec son motif. Si elle vient d'un défaut de processus (consigne non respectée, donnée mal lue), corriger puis **recommencer le papier** (nouvelle version) ; si elle vient d'un défaut du code, le corriger et recommencer aussi.
- **Un arrêt déclenché en papier est un arrêt** : il n'est jamais levé pour finir la période prévue. On revoit l'idée, comme pour un rétro-test rejeté.
- Un gel ou une suspension sont levés par une décision humaine motivée et journalisée, jamais pour « voir la suite ».

## 6. Ce qu'on ne fait pas pendant le papier

- Pas de changement de paramètre, de code, de contrat ni d'univers : une nouvelle version, un nouveau papier.
- Pas de prolongation parce que le papier « n'a pas eu de chance », ni de raccourci parce qu'il a bien marché.
- Pas de retouche d'un dossier pour passer un filtre du moteur (voir `CONTRAT_AGENT.md`, § 6).
- Pas de lecture du P&L pour décider d'une entrée ou d'une sortie.

## 7. Fin du papier : le bilan

À la date prévue, l'utilisateur écrit un bilan privé :

1. **La porte, mesurée** (`processus.porte`) : 0 violation, 100 % des dossiers avec une invalidation valide, au moins 20 signaux journalisés. C'est une **mesure** que le code ne juge pas ; elle ouvre la question du palier réel, elle ne la tranche pas.
2. **Le processus, lu** : sur cinq dossiers pris au hasard, les extraits disent-ils ce que les valeurs affirment ? La contre-passe a-t-elle changé une décision ? Combien de séances bloquées par les données ?
3. **La fréquence, comparée au rétro-test** : trades par mois au rétro-test (rapport, `trades_hors_echantillon` et nombre de séances) contre trades par mois observés. Un écart d'ordre de grandeur signale une collecte ou un processus qui diffère de ce qui a été testé.
4. **Le P&L, à titre d'information** : avec son erreur-type. Tant que |t| < 2, son signe n'est pas établi, et à ce stade il ne le sera pas.

La décision appartient à l'utilisateur : (a) passer au palier réel (Phase 5, [`PROCEDURE_REEL.md`](PROCEDURE_REEL.md)), seulement sur un **accord explicite** de sa part et par la commande `passage-reel`, dont les verrous (40 séances scannées au moins, porte du papier, rétro-test non rejeté et calculé avec les fichiers qui tournent, décision écrite) s'ajoutent à cette décision sans la remplacer ; (b) refaire un papier avec une version corrigée ; (c) abandonner. Un papier n'est jamais une « validation » de l'idée.

## 8. Journal d'essais (privé)

Chaque rétro-test lancé après avoir lu un rapport précédent, avec d'autres paramètres ou une autre grille, est un **essai de plus** : la sélection sur l'apprentissage est optimiste, et le nombre d'essais s'ajoute à l'optimisme. Tenir une table :

| Date | Empreinte des paramètres | Grille | Verdict | Décision |
|------|--------------------------|--------|---------|----------|
| … | … | … | `REJETEE` / `NON_CONCLUANT` / `NON_REJETEE` | … |

Le nombre de lignes est à relire avant de croire un `NON_REJETEE`.
