# 0031 : Un chiffre peut être prouvé par une analyse du fil, le code la rattache

Date : 2026-12-23. Statut : acceptée. Précise le principe « aucun chiffre d'un support sans preuve »
(specs 02, 07 et 29).

## Contexte

Un nombre d'une diapositive doit se retrouver dans une analyse **de cette diapositive**. Or le modèle
cite souvent un chiffre juste, calculé dans la conversation, sur une diapositive qui en montre une autre :
« la France, 61,5 % du CA » à côté d'un graphique par pays et canal. Le support entier est refusé.

Mesuré sur 11 conversations (chiffres tirés au hasard, part acceptée à tort) :

| Nombre inventé          | Analyse de la diapositive (aujourd'hui) | Analyses du support | Analyses du fil |
| ----------------------- | --------------------------------------- | ------------------- | --------------- |
| 2 chiffres (« 47 % »)   | 3,8 %                                   | 13,5 %              | 15,6 %          |
| 3 chiffres (« 47,3 % ») | 0,4 %                                   | 1,6 %               | 1,9 %           |
| 4 chiffres (« 4 731 »)  | 0,0 %                                   | 0,2 %               | 0,2 %           |

Un nombre précis se retrouve rarement par hasard. Un nombre court, souvent.

## Décision

1. Un nombre absent de sa diapositive est cherché dans les analyses du fil. S'il y est, l'analyse est
   **rattachée** au texte comme preuve : figée avec la version, montrée dans les Preuves.
2. Il lui faut trois chiffres significatifs. Un nombre plus court n'est accepté que si la même analyse
   prouve aussi un nombre précis du même texte (« 3 commandes, -91,7 % »).
3. Le titre d'une diapositive garde la règle d'avant : son nombre doit être celui du dessin (spec 86).
4. Un nombre qui n'est dans aucune analyse reste bloqué.

## Raisons

- La promesse tient : chaque chiffre a une cellule, qu'on peut ouvrir. Seul change qui la désigne.
- Le code la cherche mieux que le modèle, qui recompose tout le support pour déplacer un chiffre.

## Écarté

- **Signaler au lieu de bloquer** : un chiffre inventé par le modèle serait publié (décision 0006).
- **Les analyses du support seulement** : risque presque égal (1,6 % contre 1,9 %), et le « 61,5 % »
  constaté resterait refusé.
- **Toutes les analyses du projet** : un calcul d'une autre conversation, sur un autre périmètre,
  prouverait un chiffre par accident.
- **Accepter les nombres courts** : une chance sur six de laisser passer un nombre inventé.

## Conséquences

- Le contrôle prouve qu'un nombre existe, pas que la phrase dit vrai. C'est déjà le cas sur une
  diapositive ; le risque augmente un peu, car l'analyse rattachée peut parler d'autre chose.
- `rejeu.json` gagne une clé. Une version d'avant se relit sans elle.
- Un comptage écrit dans un sous-titre (« 60 magasins ») se prouve par le profil de la source, pas par une
  analyse. Le compte utilisé est figé dans une seconde clé, `comptages` : sans elle, un nouveau dépôt
  bloquerait l'édition d'une version déjà publiée.
- Revenir en arrière : un réglage coupe le rattachement ; les versions publiées gardent leurs preuves.
