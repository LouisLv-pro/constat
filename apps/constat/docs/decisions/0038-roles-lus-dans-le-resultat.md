# 0038 : Axe, bornes et repères se lisent dans le résultat, pas dans un paramètre

Date : 2026-12-26. Statut : acceptée.

## Contexte

Une analyse statistique a besoin d'un axe numérique, d'intervalles et de repères. Quelqu'un doit dire quelle colonne joue
quel rôle. Le contexte fixe est à 160 caractères de son plafond (10 400, décision 0037) et il est payé à chaque appel,
même pour une question à un chiffre.

## Décision

1. **Le code déduit le rôle** (`axe`, `borne`, `repere`) des valeurs et du nom des colonnes du résultat. Les valeurs
   priment : une borne encadre vraiment une estimation, un axe est strictement monotone, un repère est constant. Le nom
   ne fait que départager.
2. **Aucun paramètre d'outil de plus.** Les conventions (`x_bas`, `x_haut`, l'axe en première colonne) sont dites là où
   elles servent : la phrase de refus d'une forme.
3. **Un repère vient d'une colonne de l'analyse**, donc d'une requête. Une valeur donnée en paramètre serait un nombre
   dessiné sans preuve.
4. **Des champs ajoutés** à `encodage` et `donnees`, jamais requis : une version déjà publiée ne change pas.

## Raisons

- Dans les huit conversations du 2026-12-26, les deux modèles ont écrit d'eux-mêmes `ic95_bas` et `ic95_haut`, et mis
  l'axe en première colonne.
- Un rôle mal déduit se voit et se corrige (menu de forme, autre requête) ; rien n'est faux dans les données.
- Un rôle n'est qu'un défaut : une colonne nommée, déjà dessinée par une version publiée, ou nécessaire à une forme demandée
  redevient une mesure. Sans cette règle, une relecture a montré un chiffre faux publié (« la température maximale atteint
  21 » affichait la moyenne) et des graphiques d'anciens supports qui changeaient à la première édition.

## Écarté

- **Des paramètres `axe`, `bornes`, `repere` sur `afficher`** : quelques centaines de caractères à chaque appel, et un
  modèle qui oublie de les remplir retombe sur le tableau.
- **Une convention de nom seule** (`x__axe`) : le modèle devrait l'apprendre dans le prompt.
- **Un graphique écrit par le modèle** (Vega-Lite) : contraire aux décisions 0016 et 0023, le code ne vérifierait plus rien.
