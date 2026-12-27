# 0003 : Les outils écrivent dans le dossier du projet sans validation humaine

Date : 2026-11-13. Statut : acceptée.

## Contexte

L'architecture demande une validation humaine pour tout outil qui écrit, envoie ou supprime.
Les outils `interroger` et `composer_support` écrivent un fichier à chaque appel (une analyse,
une version de support). Une interruption à chaque requête rendrait l'outil inutilisable.

## Décision

- `interroger` et `composer_support` écrivent sans interruption, mais seulement dans
  `analyses/` et `supports/` du projet courant.
- Un support n'est jamais écrasé : chaque réussite crée une version (`v1`, `v2`...).
- Aucun outil du modèle ne supprime, n'envoie ni n'écrit ailleurs. Supprimer une source ou un
  projet se fait dans l'interface, par un geste de l'utilisateur.
- Tout outil futur à effet durable hors de ces deux dossiers (mémoire du projet, export,
  envoi) passe par une validation humaine.

## Raisons

- Ces écritures sont des brouillons de travail : locales, confinées, visibles dans l'interface,
  sans effet hors du poste.
- Le risque visé par la règle (effet de bord irréversible décidé par le modèle) n'existe pas ici.

## Conséquences

- Les chemins sont construits par le code à partir d'identifiants assainis, jamais par le modèle.
- Revenir en arrière : ajouter `HumanInTheLoopMiddleware` sur `composer_support`.
