# 0023 : La composition est demandée, Python la rend possible

Date : 2026-12-15. Statut : acceptée. Amende les décisions 0008 (plafond du contexte fixe) et 0016
(structure d'un support), et les specs 55, 56, 57 et 63.

## Contexte

Le moteur ne suit pas l'intention de la demande et rend toujours les deux ou trois mêmes blocs :

- L'`intention` du modèle (dix valeurs abstraites) ne fait que filtrer les candidates que la
  table des règles déduit de la forme des colonnes. « camembert » est rejeté par le schéma ;
  `correlation`, `hierarchy` et `geo` n'ont aucune composition.
- Une analyse large (une part ou un taux à côté de la mesure, deux dimensions et plusieurs
  mesures) ne se dessine qu'en tableau, et le tableau est le défaut. Rejoué le 2026-12-15 sur
  les supports du poste : la moitié des graphiques restent en tableau seul.
- Un seul gabarit de contenu (`preuve`) : toutes les diapositives se ressemblent.
- Le contexte fixe (prompt et schémas) est à 37 caractères de son plafond de 5700 : aucun
  champ ne peut être ajouté à `composer_support`.

## Décision

1. **Le modèle demande une composition, Python la rend possible.** Le champ `intention` cède
   la place à `composition` : le nom d'une composition du glossaire, plus des alias lus par le
   code (« camembert », « secteurs », « donut » → `anneau` ; « aire » → `aire`…). Python valide
   la demande contre le contrat de la composition (types et nombre de colonnes, additivité,
   positivité, nombre de parts) ; un refus nomme les compositions valides. `intention` reste lu
   dans les `rejeu.json` déjà écrits.
2. **Le défaut est le meilleur graphique, jamais le tableau** quand un graphique est possible.
   Une colonne de part ou de taux qui accompagne la mesure devient une étiquette du graphique,
   pas une mesure concurrente.
3. **L'analyse se plie au graphique par des transformations fermées**, calculées par Python sur
   le CSV figé de l'analyse, à la lecture, après le masquage du moment : `top_n` (avec
   « Autres »), `part_du_total`, `pivot`, `base_100`, `cumul`. Aucun SQL nouveau : la
   transformation est une fonction pure, testée, et la table transformée est l'une des tables
   où le contrôle des chiffres cherche un nombre. Refusée sur une analyse verrouillée ou masquée.
4. **`support.json` ne porte toujours aucune valeur de cellule.** Une étiquette, un encadré
   chiffré ou une annotation désigne une cellule (analyse, colonne, repère de ligne) ou une
   transformation ; la valeur est lue et masquée à la lecture, comme les données à dessiner.
5. **Grammaire de diapositives par rôle** : `synthese`, `chiffre_heros`, `preuve` (avec
   encadrés), `comparaison`, `recommandation`, plus `repeter_par` (une diapositive par
   modalité, dépliée par Python). `petits_multiples` est une composition, pas un gabarit. Python calcule la mise en page ; le web dessine.
   Jev choisit le gabarit parmi ceux que la règle déclare valides, en ombre d'abord (spec 42).
6. **Plafond du contexte fixe relevé de 5700 à 7000 caractères.** Le schéma de
   `composer_support` grandit de la liste des compositions et des transformations. Coût : environ
   350 jetons par appel, en tête stable donc en cache (décision 0008). La mise en scène dans un
   sous-graphe dédié, hors de ce plafond, reste l'étape 79.
7. **Format** : `support.json` passe à `format: 2` dès qu'une diapositive porte un gabarit, une
   transformation ou un encadré. Le web lit les deux formats ; un rejeu d'une version 1 reste en
   version 1.

## Écarté

- **Ajouter un camembert seul** : la demande resterait filtrée par la table des règles.
- **Faire réécrire le SQL au modèle selon un gabarit de requête** (DeepSeek) : un SQL de plus,
  et la preuve d'une part ou d'un « Autres » se calcule plus sûrement en Python.
- **Sous-graphe de composition dès maintenant** : plus d'appels au modèle par support ; reporté
  à la spec 79, coupé par défaut.
- **Capture d'écran critiquée par un modèle de vision** : elle ferait sortir des valeurs, donc
  des colonnes sensibles.

## Conséquences

- Neuf tests du plafond, dans sept fichiers (`test_tools.py`, `test_spec_31.py`,
  `test_spec_50.py` qui porte aussi 6600, `test_spec_54.py`, `test_middleware.py`,
  `test_connexions.py`, `test_modeles.py`), changent de valeur .
- Chaque composition nouvelle demande un composant de `visionneuse/`, son export HTML
  (`exportHtml.ts`) et une entrée de la galerie.
- Glossaire : « composition » garde son sens et gagne des valeurs ; « transformation »,
  « encadré » et « réserve » entrent ; « gabarit » gagne des valeurs.
