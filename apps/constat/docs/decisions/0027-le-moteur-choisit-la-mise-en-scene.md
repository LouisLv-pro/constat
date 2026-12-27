# 0027 : Le moteur choisit la mise en scène

Amende la décision 0023 (points 1 et 5) et les specs 56, 76, 78 et 80.

## Contexte

Depuis la décision 0023, le modèle de la conversation nomme le `gabarit` et la `composition` de
chaque diapositive, et Python refuse le support si la forme des données ne s'y prête pas. Série du
2026-12-17 : gabarits et
compositions sont fautifs dans 67 et 44 des 90 appels refusés. Le modèle choisit une mise en page
sans voir les données dessinées ; il ne peut pas bien le faire, et chaque refus coûte un aller-retour.

## Décision

1. **Le modèle dit le fond, le moteur décide la forme.** Le schéma de `composer_support` ne porte
   plus `gabarit` ni `composition`. Le modèle donne, par diapositive : le message (titre,
   sous-titre, commentaire), les analyses qui le prouvent, la mesure dont il parle, les chiffres
   clés (encadrés, qui désignent une cellule), les points et actions ; et au niveau du support une
   synthèse facultative (chiffres clés et messages). La transformation et la répétition
   (« les 5 premiers et le reste », « une diapositive par ville ») restent des demandes de fond.
2. **Tous les gabarits et toutes les compositions sont toujours candidats.** Aucun réglage ne les
   retire. Ce qui est possible pour une diapositive se déduit de la forme de son contenu et de ses
   données : c'est le moteur qui le calcule, personne n'a à le connaître d'avance.
3. **Qui choisit.** Le gabarit se déduit du contenu par une table de règles en Python (pas
   d'analyse et des chiffres clés : synthèse ; deux analyses comparables : comparaison ; une
   valeur unique : chiffre héros ; une analyse avec des actions chiffrées : recommandation ;
   sinon preuve). La composition vient des règles de Python, départagées par Jev quand il est
   actif (`JEV_COMPOSITION`, spec 56). Jev ne départage les gabarits que là où la table en
   admet deux (héros ou preuve). Sans Jev, le premier candidat de la règle.
4. **Les mots de l'utilisateur l'emportent.** Une forme nommée dans la demande de l'utilisateur
   (« camembert », « en tableau », « une courbe ») est lue par le code (lexique de la spec 76,
   décision Jev `composition_demandee`) et retenue si les données le permettent ; sinon la
   candidate la plus proche est dessinée et le retour de l'outil le dit en une ligne, pour que le
   modèle l'annonce.
5. **Aucun refus pour la forme.** Un support n'est plus refusé pour un gabarit ou une
   composition. Restent des refus : la vérité (nombre non retrouvé, analyse inconnue), la
   sécurité (colonne sensible), un contenu mal formé (encadré hors de l'analyse) et les règles
   d'écriture bloquantes.
6. **L'utilisateur garde la main** depuis l'interface (spec 89) : il change un gabarit ou une
   composition parmi les possibles que le moteur calcule. Son choix est enregistré
   (`choisie_par: utilisateur`) et respecté par les rejeux.
7. **Format** : `support.json` et `rejeu.json` ne changent pas : le moteur y écrit les choix
   qu'il a faits. Les `rejeu.json` déjà écrits, qui portent les choix du modèle, se relisent et
   gardent leurs choix.

## Écarté

- **Annoncer au modèle les gabarits possibles** (première version de la spec 85) : moins de refus,
  mais le modèle choisit encore une forme sans voir le rendu.
- **Garder les champs comme préférences** : le modèle continue de les remplir, et une préférence
  ignorée en silence trompe autant qu'un refus.
- **Un plan de mise en scène par un modèle** (compositeur, spec 79) : deux à trois appels de plus
  par support, et ses replis viennent des mêmes refus. Il reste coupé ; s'il revient, son plan
  suivra cette abstraction.

## Conséquences

- Le contexte fixe diminue (la liste des compositions et des gabarits sort du schéma).
- Les tests des specs 76 et 78 qui passent `gabarit` ou `composition` dans la demande du
  modèle changent. Les evals des specs 76, 78 et 80 qui
  vérifient ce que le modèle nomme sont remplacées par des evals sur le support publié (forme
  demandée par l'utilisateur, synthèse en tête).
- Le compositeur (spec 79), coupé, ne suit plus le schéma : à revoir avant toute activation.
- Défaire : remettre les deux champs au schéma ; les choix du moteur restent lisibles.
