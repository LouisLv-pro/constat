# 0011 : Une mesure compilée par le code, à côté du SQL libre

Date : 2026-11-14. Statut : acceptée. Amende la décision 0001.

## Contexte

La décision 0001 confie le calcul à DuckDB et laisse le modèle écrire un `SELECT` borné. Elle a
écarté des « opérations typées » (le modèle choisit une opération, le code écrit la requête)
pour deux raisons : plus de tokens, moins de portée.

Depuis, le projet porte des métriques nommées (spec 26) : une expression et un filtre validés
par le code. Le modèle doit encore les recopier dans son SQL, et rien ne garantit qu'il le fait.

Mesures publiées, lues le 2026-11-14 :

- dbt Labs (7 avril 2026), 11 questions, 20 tirages : avec une couche sémantique, 98,2 % et
  100 % de justesse selon le modèle ; en SQL libre, 90,0 % et 84,1 %. Hors de ce que la couche
  couvre, elle refuse au lieu de rendre un faux chiffre. Réserves : dbt est juge et partie, un
  seul jeu de données, chiffres obtenus après une modélisation ajoutée ; avant elle, la couche
  faisait 0 % sur les questions à plusieurs sauts, où le SQL libre faisait 70 à 100 %.
- arXiv 2604.25149, 100 questions : un document de définitions donné au modèle ajoute 17 à 23
  points. Cela plaide d'abord pour la spec 26 (définitions dans le contexte), pas pour la
  compilation.

Aucune de ces mesures n'a été refaite ici.

## Décision

1. `interroger` reçoit une seconde forme d'appel : au lieu de `sql`, un objet `mesure` qui nomme
   une métrique, des dimensions, des filtres, une période et une comparaison. Le code écrit le
   `SELECT`.
2. Les deux formes coexistent. Le SQL libre reste entier : rien n'est retiré au modèle.
3. Le SQL compilé suit le chemin d'`interroger` sans exception : verrou, masquage, contrôles,
   analyse écrite avec son SQL, rejeu.
4. Ce que la forme compilée ne sait pas exprimer est refusé avec une phrase, jamais approché.
5. La forme compilée n'entre dans le harnais que si l'eval à trois bras de la spec 50 la montre
   au moins aussi juste que le SQL libre avec métriques en contexte, sur les questions qu'elle
   couvre, sans coût en tokens supérieur de plus de 10 %.

## Raisons

- Une métrique définie une fois est calculée de la même façon à chaque fois : c'est le cap
  « déterministe au possible ».
- Les pièges que la spec 28 ne fait que signaler (somme d'un taux, jointure hors relation,
  période incomplète, comparaison de périodes faite de tête) sont exclus par construction dans
  la forme compilée.
- Un argument d'outil plutôt qu'un quatrième outil : le contexte fixe est au plafond, et un
  outil de plus grossit chaque appel.
- Les objections de la décision 0001 sont levées en partie : la demande compilée est plus courte
  qu'une requête, et la portée n'est pas réduite puisque le SQL libre reste.

## Conséquences

- Le schéma d'`interroger` grossit : le plafond du contexte fixe (5700 caractères) doit être
  relevé, ou la docstring raccourcie d'autant. À chiffrer dans la spec 50, avec l'accord de
  l'auteur sur le test qui fige ce plafond.
- Deux façons de faire la même chose : le modèle peut choisir la mauvaise. L'eval le mesure.
- Revenir en arrière : retirer l'argument `mesure`. Les analyses déjà écrites gardent leur SQL
  et se rejouent.

## Alternatives écartées

- Un quatrième outil `mesurer` : un schéma de plus à chaque appel.
- Remplacer le SQL libre : la couche ne couvre pas tout, et un refus sans autre voie bloquerait
  l'utilisateur.
- Une vue ou une macro DuckDB par métrique : elle cache les colonnes au masquage (spec 08) et
  à la liste des tables du rejeu (spec 14).
- Une dépendance (MetricFlow, Cube, sidemantic) : lourde, ou sous une licence gênante pour un
  harnais ouvert.
