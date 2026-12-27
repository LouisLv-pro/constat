# 0001 : Un agent `create_agent`, des calculs en SQL DuckDB verrouillé

Date : 2026-11-13. Statut : acceptée.

## Contexte

Le harnais doit analyser des fichiers de données sans halluciner, vite et pour peu de tokens,
puis produire un support. Trois risques : un chiffre inventé par le modèle, du code libre exécuté
sur le poste, une facture qui s'envole.

## Décision

- Couche : `create_agent` (LangChain 1.x) avec des outils bornés et des middlewares. Pas de
  Deep Agents, pas de graphe écrit à la main pour la conversation.
- Répartition du travail, par ordre de coût :
  1. Python calcule à coup sûr : profil des sources, requêtes, contrôle des chiffres, budget.
  2. Jev (décision typée, « système 1 ») classe : périmètre de la demande, polarité d'une mesure.
  3. Le modèle (« système 2 ») choisit les analyses et rédige titres, commentaires, conclusion.
- Moteur de calcul : DuckDB en mémoire. Les sources sont chargées par le code, puis la connexion
  est verrouillée (`enable_external_access = false`, extensions coupées, `lock_configuration =
true`, limites de mémoire et de threads). Le modèle n'envoie qu'une instruction `SELECT`
  (type vérifié par `extract_statements`), avec un délai et un plafond de lignes.
- Le modèle n'écrit jamais un chiffre qu'un tableau d'analyse ne donne pas : le contrôle est fait
  par le code (commentaires, conclusion) et par kit-charts (titres).
- Le contenu d'un fichier n'entre jamais en entier dans les messages : le modèle voit un profil
  plafonné et l'aperçu plafonné d'un résultat.

## Raisons

- Les modèles écrivent bien le SQL : une requête vaut moins de tokens qu'une suite d'opérations
  typées, et couvre fenêtres, quantiles et dates sans code à nous.
- Verrouillage vérifié sur DuckDB 2.0 le 2026-11-13 : `read_csv('/etc/hosts')`, `COPY ... TO`,
  `ATTACH`, `INSTALL` et le déverrouillage sont refusés ; les tables déjà chargées restent lisibles.
- Une conversation où l'on demande « change le titre de la diapositive 3 » est une boucle
  d'outils : `create_agent` suffit. Les étapes sûres vivent dans les outils et les middlewares.
- Deep Agents apporte planification, fichiers et sous-agents, mais un long prompt et beaucoup
  d'outils à chaque appel : contraire à l'objectif de coût.

## Conséquences

- `duckdb` devient une dépendance de l'agent. `langchain-typesafe` est figé (alpha).
- DuckDB recommande d'ajouter un bac à sable du système pour du SQL non fiable. En local, pour un
  seul utilisateur, le verrouillage suffit. Avant un déploiement partagé : conteneur par
  exécution, à décider alors.
- Revenir en arrière : remplacer l'outil `interroger` par des opérations typées, sans toucher au
  reste (les analyses restent des fichiers CSV).

## Alternatives écartées

- Exécution de Python (pandas) écrit par le modèle : puissant, mais c'est du code libre.
- Opérations typées (regrouper, filtrer, trier) : sûres, mais plus de tokens et moins de portée.
- `StateGraph` en étapes fixes (profil, plan, calcul, support) : rapide pour un premier jet,
  mais rigide dès que l'utilisateur corrige ou pose une question simple.
