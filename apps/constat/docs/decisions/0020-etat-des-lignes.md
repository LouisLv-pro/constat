# 0020 : L'état des lignes de la barre vit avec ce qu'il décrit

Date : 2026-12-14. Statut : acceptée.

## Contexte

La spec 70 donne aux supports et aux sources l'épingle, l'archive et le titre que les projets
et les conversations ont déjà, et ajoute à toutes les lignes épinglées un ordre réglé à la main.
Aujourd'hui, un projet porte `epingle` et `archive` dans son `projet.json` (spec 46), une
conversation les porte dans les métadonnées de son fil LangGraph. Les supports et les sources
n'ont rien. Le format choisi sera lu par les exports, les automatisations et les projets
existants : il est difficile à défaire.

## Décision

1. **Chaque état vit à côté de ce qu'il décrit.**
   - Projet : `projet.json`, clés `epingle`, `archive` (existantes) et `ordre` (nouvelle).
   - Conversation : métadonnées du fil, clés `epingle`, `archive` (existantes) et `ordre`.
   - Support et source : un fichier par projet, `lignes.json`, à la racine du dossier du projet :
     `{"supports": {"<id>": {...}}, "sources": {"<id>": {...}}}`. Chaque entrée porte au plus
     `epingle` (booléen), `archive` (booléen), `titre` (texte, supports seulement) et `ordre`.
     Une clé absente vaut « non épinglé, non archivé, titre d'origine, sans ordre ».
2. **Clé d'ordre fractionnaire.** `ordre` est une chaîne de chiffres base 62 (`0-9A-Za-z`, 1 à 64
   caractères) comparée dans l'ordre lexicographique. Placer une ligne entre deux voisines
   calcule une clé strictement entre les leurs : un déplacement n'écrit qu'une ligne. Le calcul
   est une fonction pure du front (`cleEntre(avant, apres)`), car le front écrit déjà les
   métadonnées des fils ; Python valide le format et refuse le reste (`ErreurProjet`).
3. **Tri.** Épinglées d'abord, par `ordre` croissant ; une épinglée sans `ordre` vient après
   celles qui en ont, par dernière activité. Puis les autres, par dernière activité.
4. **Écriture par le graphe `projet`.** Deux entrées sans modèle, `etat_support` et
   `etat_source`, écrivent `lignes.json` (lecture, fusion, écriture atomique par renommage). Le
   titre d'un support n'en change ni l'identifiant ni le dossier. `ordre` des projets passe par
   l'entrée existante de la spec 46.
5. **Migration.** Aucune : un projet sans `lignes.json` ni `ordre` s'ouvre tel quel. Le premier
   déplacement d'une épinglée dans un groupe où des épinglées n'ont pas encore d'`ordre` leur
   en donne une à toutes, une seule fois ; ensuite, un déplacement n'écrit qu'une ligne.
6. **Export.** `lignes.json` est dans le dossier du projet : il suit une copie de ce dossier
   (sauvegarde, déplacement du dossier des données). Il n'entre pas dans le bundle OKF de la
   spec 53, qui ne porte par construction ni identifiant ni titre de support (test
   `test_bundle_okf_ne_contient_aucune_donnee_aucun_chemin_du_poste_ni_la_memoire`). Écart
   assumé à la phrase « ils suivent l'export du projet » de la spec 70 : la confidentialité du
   bundle l'emporte.

## Écarté

- **Un seul fichier global pour tout l'état des lignes** : il ne suivrait pas l'export d'un
  projet et mêlerait les projets.
- **Un fichier par support** (dans `supports/<id>/`) : le dossier d'un support est fait de
  versions publiées par renommage (spec 13) ; y écrire un état mutable mêle deux cycles de vie.
- **Un entier de position** : déplacer une ligne réécrit toutes celles qui suivent.
- **L'état dans le navigateur** (`localStorage`) : la spec veut qu'il suive le projet.

## Conséquences

- La spec 71 ajoute l'effet d'`archive` sur une source (refus dans `requetes.interroger`) ; ce
  champ est déjà là.
- Les conversations restent la seule ligne dont l'état n'est pas dans le dossier du projet : il
  suit le fil, comme leur titre.
