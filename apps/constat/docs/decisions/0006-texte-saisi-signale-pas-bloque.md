# 0006 : Un chiffre saisi par l'utilisateur est signalé, pas bloqué

Date : 2026-11-14. Statut : acceptée.

## Contexte

Principe de l'app : aucun chiffre d'un support sans analyse, le code le vérifie et bloque sinon.
Ce contrôle vise le modèle, qui peut inventer un nombre. Les specs 14 (rejeu) et 15 (édition au
clic) laissent l'utilisateur écrire lui-même un titre ou un commentaire.

## Décision

- Un texte écrit par le modèle doit se vérifier : inchangé, bloquant.
- Un texte saisi par l'utilisateur dans l'interface est publié même si un nombre ne se retrouve
  dans aucune analyse. Le nombre est signalé : la fiche de la version porte
  `textes_non_verifies` (chemin du texte et nombres), et l'interface l'affiche sur le support.
- Le code sait qui a écrit quoi : chaque version garde la liste des chemins saisis à la main
  (`textes_saisis` dans `rejeu.json`). Un texte saisi reste « saisi » dans les versions
  suivantes tant qu'il n'est pas réécrit par le modèle.
- Seules les actions du graphe `projet` (appelées par l'interface) peuvent marquer un texte
  comme saisi. L'outil `composer_support` du modèle ne le peut pas.

## Raisons

- L'utilisateur répond de ce qu'il écrit ; le bloquer sur son propre texte serait une gêne sans
  gain de sûreté. Le signaler garde la promesse lisible : on voit ce qui n'est pas prouvé.
- Le modèle ne gagne aucune échappatoire : le marquage ne passe pas par ses outils.

## Conséquences

- Un support peut porter un chiffre non prouvé, toujours marqué comme tel dans sa fiche.
- Au rejeu, un texte du modèle devenu faux bloque et est listé ; corrigé par l'utilisateur, il
  devient un texte saisi.
- Revenir en arrière : rendre `textes_non_verifies` bloquant dans `supports.recomposer`.

## Alternatives écartées

- Tout bloquer : contredit la demande, et pousse à retirer les chiffres plutôt qu'à les montrer.
- Ne rien signaler : la fiche ne dirait plus ce qui est vérifié.
