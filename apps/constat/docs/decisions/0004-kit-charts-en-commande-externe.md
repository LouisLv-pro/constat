# 0004 : kit-charts est appelé comme une commande externe

Date : 2026-11-13. Statut : remplacée par la décision 0016.

## Contexte

Les graphiques et les diapositives viennent de kit-charts, un outil de graphiques en ligne de commande (Node, 73 templates, gabarits de
diapositives, contrôles cognitifs). Mesure du 2026-11-13, hors du dépôt kit-charts :
`kit-charts deck deck.json --offline --json` rend 5 diapositives et 2 graphiques en 1,4 s
(0,14 s avec `--no-check`), page autonome de 616 Ko, compte rendu JSON de quelques lignes,
chiffres des titres contrôlés (`TITLE_NUMBER_UNVERIFIED`).

## Décision

- L'agent lance la commande `kit-charts` trouvée sur le PATH, ou celle que donne
  `CONSTAT_KIT_CHARTS`. Aucun chemin en dur.
- Appel par liste d'arguments (jamais de shell), dans le dossier du support, avec un délai.
- Le modèle n'écrit ni HTML ni Chart.js : il remplit les champs d'un diaporama, le code écrit
  `deck.json`.
- La marque du projet habille les diapositives, jamais les graphiques (décision 0003 de
  kit-charts) : les graphiques gardent un thème cognitif.
- Si la commande manque ou ne connaît pas `deck`, l'outil renvoie une erreur claire.

## Conséquences

- Prérequis : Node, kit-charts installé, Chrome pour la vérification du rendu (sans Chrome, le
  rendu est noté « non vérifié »).
- Revenir en arrière : remplacer `kit_charts.py` par un autre moteur de rendu ; le format des
  analyses (CSV) ne change pas.
