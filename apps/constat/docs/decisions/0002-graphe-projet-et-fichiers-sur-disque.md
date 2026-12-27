# 0002 : Les projets sont des dossiers, servis par un graphe sans modèle

Date : 2026-11-13. Statut : acceptée.

## Contexte

Un projet réunit des sources, un glossaire, une marque, une mémoire, des analyses et des
supports. DuckDB et kit-charts lisent des fichiers. L'interface doit lister les projets, déposer
un fichier et afficher un support, hors de toute conversation. L'architecture interdit une API
maison entre le front et l'agent.

## Décision

- Un projet est un dossier : `$CONSTAT_DATA_DIR/projets/<id>/` (défaut `~/.constat`).
- Un second graphe, `projet`, est déclaré dans `langgraph.json`. C'est un `StateGraph` à un nœud,
  sans modèle : il reçoit une action (`lister`, `creer`, `ouvrir`, `ajouter_source`...) et renvoie
  son résultat. Toute la logique est dans `projets.py`, en fonctions Python testées sans serveur.
- Le front l'appelle par une exécution sans fil (`client.runs.wait(null, "projet", { input })`)
  du SDK officiel, depuis un seul fichier : `web/src/lib/projets.ts`.
- La conversation (graphe `agent`) reçoit l'identifiant du projet dans son état (`projet`).
- Un support s'affiche dans une `iframe` en `sandbox="allow-scripts"`, à partir du HTML renvoyé
  par l'action `lire_support`. L'état de la conversation ne porte que la fiche de l'artefact.

## Raisons

- Le serveur LangGraph reste la seule API : aucune route maison, aucun second serveur.
- Les fichiers sur disque sont la vérité : ils survivent à l'arrêt du serveur de dev (qui garde
  les fils en mémoire), se sauvegardent et se versionnent comme des fichiers.
- Un support pèse environ 600 Ko : dans l'état, il serait renvoyé à chaque étape du flux.
- Une exécution sans fil ne laisse pas le fichier déposé dans un point de reprise.

## Conséquences

- Écart 1 : `lib/projets.ts` utilise le client du SDK en plus de `useStream`. Limité à ce fichier.
- Écart 2 : le graphe `projet` n'est pas un agent. C'est une façade, à ne pas enrichir de règles
  métier hors de `projets.py`.
- Identifiants et noms de fichiers sont assainis, et tout chemin est vérifié sous le dossier du
  projet avant lecture ou écriture.
- Le graphe `projet` lit et écrit des fichiers : le serveur ne doit pas répondre à n'importe quel
  site ouvert dans le navigateur. `langgraph.json` limite donc le CORS aux origines locales
  (`http.cors` : `allow_origins: []` et une `allow_origin_regex` sur `localhost` et `127.0.0.1`).
  `allow_origins` doit être écrit, même vide : sans lui, langgraph-api 0.17 remet `*`. Vérifié le
  2026-11-13 : une origine externe reçoit 400. Effet de bord : LangGraph Studio (hébergé sur
  smith.langchain.com) ne peut plus s'y connecter, sauf à ajouter son origine.
- Pas d'authentification : le serveur n'écoute que sur la boucle locale, pour un seul
  utilisateur. Avant tout déploiement partagé : `auth` de `langgraph.json` avec un jeton.
- Revenir en arrière : remplacer `lib/projets.ts` par des routes HTTP (`http.app` de
  `langgraph.json`) sans changer `projets.py`.

## Alternatives écartées

- Store LangGraph : il faudrait le synchroniser avec le disque, dont DuckDB et kit-charts ont besoin.
- Fichier joint dans un message : le contenu resterait dans l'historique et les points de reprise.
- Routes maison (`http.app`) : plus classique, mais c'est l'API maison que l'architecture écarte.
