# 0015 : Un contrat s'importe d'ODCS et de dbt, le projet s'exporte en bundle OKF

Date : 2026-12-05. Statut : acceptée. Amende la décision 0005, qui met l'import d'un contrat et le
bundle OKF hors périmètre.

## Contexte

La décision 0005 garde un format interne (`sources/<table>.contrat.json`), exporte un contrat en
ODCS v3.2.0 avec une liste fixe de champs, et lit les connaissances en OKF v0.2. Elle écarte deux
choses : l'import d'un contrat ODCS existant et l'export d'un bundle OKF.

Le code livré s'y tient (`agent/src/constat/contrats.py`) : `exporter` écrit `name`,
`businessName`, `description`, `dataGranularityDescription`, `logicalType`, `classification`,
`relationships` et des `customProperties`. Rien n'importe un contrat. Rien n'exporte un projet.

Deux choses changent avec le lot 3 :

- le contrat s'enrichit : clé, additivité, grain de temps (spec 25), termes liés (spec 24),
  métriques (spec 26), tests de qualité (spec 27), requêtes certifiées (spec 30). L'export de
  la décision 0005 n'en porte aucun ;
- une équipe qui documente déjà ses tables ailleurs (un contrat ODCS, un `schema.yml` de dbt)
  devrait tout ressaisir. La décision 0005 n'avait pas regardé dbt : il n'entre ici que comme
  source d'import, pas comme format.

## Décision

1. Le format interne reste le nôtre (décision 0005, point 1, inchangé). Import et export sont
   des fonctions de traduction : aucun fichier de projet ne change de forme.
2. **Import d'un contrat** : action `importer_contrat`, sans modèle. Deux formats lus : ODCS
   v3.x (YAML) et `schema.yml` de dbt. Le code rend une proposition et n'écrit rien.
   L'utilisateur relit champ par champ (l'interface de la spec 20) et applique par
   `definir_contrat`, avec ses contrôles. Un champ appliqué prend l'origine `import` (spec 25).
3. L'import ne relâche rien : il ne retire jamais « sensible », ne change pas un rôle, et un
   champ d'origine `utilisateur` est montré décoché. Ce qui n'a pas d'équivalent chez nous est
   rejeté et nommé, jamais approché.
4. Le fichier importé est une donnée hostile possible : taille bornée, YAML chargé en mode sûr,
   aucune référence externe suivie.
5. **Export ODCS complet** : la liste du point 2 de la décision 0005 s'allonge. Hors
   `customProperties` : `primaryKey`, `primaryKeyPosition`, `synonyms`, `quality`. En `customProperties` :
   `additivite`, `non_additive_sur`, `grain_temps` (spec 25), la cardinalité d'une relation et
   les métriques de la table (spec 53). `origines` n'est pas exporté. La version visée reste
   ODCS v3.2.0.
6. **Export du projet en bundle OKF v0.2** : action `exporter_projet`, une archive ZIP. Une
   fiche Markdown par source, métrique, terme, événement, requête certifiée et document, plus
   `index.md`. Jamais de données : aucune ligne d'une source, aucune valeur d'exemple d'une
   colonne sensible, aucune analyse, aucun support. La mémoire du projet n'est pas exportée.
7. Restent hors périmètre : l'import d'un bundle OKF comme projet, la synchronisation avec un
   catalogue, l'import des métriques d'un autre outil, les autres formats (Apache Ossie,
   Snowflake, Cube, LookML, MetricFlow). Data Package reste écarté.

## Raisons

- Ressaisir des descriptions déjà écrites ailleurs est le premier frein à un contrat rempli.
- L'import donne la même garantie que l'assistant `documenter` (décision 0007) : une
  proposition, relue, appliquée par `definir_contrat`. Il le fait sans modèle : il est
  déterministe et se teste sans clé.
- ODCS décrit des colonnes, OKF décrit des connaissances (décision 0005). Le contrat sort donc
  en ODCS, et le projet entier, une fiche par concept, en OKF.
- Traduire aux bords garde la protection de la décision 0005 : un standard qui bouge, c'est
  une fonction à réécrire, pas un fichier de projet à migrer.

## Conséquences

- Un module de plus (`constat.echanges`) et deux actions au graphe `projet`, sans modèle.
  Aucune dépendance ajoutée : `yaml` et `zipfile` sont déjà là.
- L'export ODCS n'est toujours pas validé contre le schéma officiel dans nos tests : à passer à
  la main par `datacontract lint` avant de s'en réclamer (décision 0005). Un test vérifie
  seulement que le YAML se relit et porte les champs attendus.
- Les types de fiche du bundle sont ceux que la spec 53 retient. OKF v0.2 n'a pas de
  validateur : nos tests prouvent que chaque en-tête se relit et porte `type` et `generated`,
  pas que le bundle est conforme. OKF est jeune : l'export devra suivre ses ruptures.
- Le bundle sort du poste par la main de l'utilisateur. Les tests tiennent ce qu'il ne porte
  pas : aucune valeur de cellule, aucun chemin du poste, pas la mémoire. La réponse de
  `exporter_projet` est masquée dans les traces.
- De dbt, seuls `description` et quatre tests (`not_null`, `unique`, `accepted_values`,
  `relationships`) sont lus. Le reste d'un `schema.yml` est ignoré, ou rejeté et nommé.
- Revenir en arrière : retirer les deux actions et le module, et rendre à `contrats.exporter`
  la liste de la décision 0005. Aucun fichier de projet à migrer.

## Alternatives écartées

- Appliquer un contrat importé sans relecture : un fichier venu d'ailleurs écrirait des
  libellés et des tests que personne n'a lus.
- Faire lire le fichier par l'assistant `documenter` : un appel au modèle pour une traduction
  que le code fait à coup sûr.
- ODCS ou OKF comme format interne : écarté par la décision 0005, inchangé.
- Importer un bundle OKF comme projet : un bundle ne porte pas de données, et ses colonnes sont
  dans un tableau Markdown libre, donc rien de vérifiable par le code.
- Une dépendance pour lire ou valider (`datacontract-cli`, `dbt-core`) : lourde, pour deux
  lectures de YAML.
- Les modèles sémantiques d'autres outils en import (MetricFlow, Cube, LookML) : un format de
  plus à suivre chacun. À rouvrir quand un projet réel l'exige.
