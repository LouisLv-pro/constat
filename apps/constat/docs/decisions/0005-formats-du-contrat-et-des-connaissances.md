# 0005 : Contrat de données exporté en ODCS, connaissances lues en OKF

Date : 2026-11-14. Statut : acceptée.

## Contexte

L'auteur veut un contrat de données par source (spec 08) et une base de connaissances par projet
(spec 17), et cite trois formats : l'Open Knowledge Format de Google (OKF), l'Open Data Contract
Standard (ODCS, Bitol) et Data Package (Frictionless). Recherche du 2026-11-13, sources lues :
la spec OKF v0.2 (`GoogleCloudPlatform/open-knowledge-format`, Apache-2.0), le schéma JSON
d'ODCS v3.2.0 (Linux Foundation, Apache-2.0), Data Package v2.

- **OKF** : un fichier Markdown par concept, en-tête YAML (`type` obligatoire ; `title`,
  `description`, `tags`, `status`, `stale_after`, `sources`, clés libres), corps libre. Aucun
  champ structuré par colonne. Jeune (v0.2, déjà une rupture), sans validateur.
- **ODCS** : contrat YAML par jeu de données. Porte nativement le nom métier, le grain
  (`dataGranularityDescription`), la classification d'une colonne, les relations entre contrats
  (v3.1 et plus), et des `customProperties` à tout niveau.
- **Data Package** : décrit mieux le fichier CSV lui-même (dialecte, valeurs manquantes), mais
  grain, mesure ou dimension, sensibilité et fraîcheur y sont tous des champs maison.

## Décision

1. Le format interne du contrat reste le nôtre : `sources/<table>.contrat.json`, champs en
   français (spec 08). Il sert le contexte de l'agent et l'interface, pas l'échange.
2. L'export d'un contrat (`exporter_contrat`) rend un YAML **ODCS v3.2.0**. Champs natifs :
   `name`, `businessName`, `description`, `dataGranularityDescription`, `logicalType`,
   `classification` (colonne sensible), `relationships`. En `customProperties` : `role`, `unite`,
   `polarite`, `agregation`, `proprietaire`, `origine`, `fraicheur`.
3. La base de connaissances lit des documents Markdown à en-tête **OKF v0.2**, en sous-ensemble
   et en lecture tolérante : `type`, `title`, `description`, `tags`, `status`, `stale_after`,
   plus une clé maison `tables`. Une clé inconnue est gardée telle quelle et sans effet, jamais refusée.
4. Data Package est écarté. Aucune dépendance ajoutée : l'export s'écrit avec `yaml`, déjà là.

## Raisons

- Les deux formats ne se concurrencent pas : ODCS décrit des colonnes, OKF décrit des
  connaissances. OKF le dit lui-même : il référence les schémas, il ne les remplace pas.
- ODCS exprime cinq de nos notions sans champ maison, et les relations entre deux CSV.
- Garder un format interne nous protège des ruptures : ODCS et OKF bougent, notre fichier non.
  Changer de standard, c'est réécrire une fonction d'export.

## Conséquences

- `role` part en `customProperties`, pas en `semanticType` : une `measure` ODCS désigne une
  valeur déjà agrégée, pas une colonne brute sommable.
- L'export n'est pas validé contre le schéma officiel dans nos tests (le schéma n'est pas copié
  dans le dépôt). À faire à la main avec `datacontract lint` avant de s'en réclamer.
- L'import d'un contrat ODCS existant et l'export d'un bundle OKF restent hors périmètre.
- Revenir en arrière : remplacer `contrats.exporter` ; aucun fichier de projet à migrer.

## Alternatives écartées

- ODCS comme format interne : verbeux, pensé pour l'entreprise, et il nous lierait à ses versions.
- OKF pour le contrat : colonnes dans un tableau Markdown libre, donc rien de vérifiable par le code.
- Data Package : bon pour décrire un CSV, pauvre sur le sens métier.
