# Constat

Un harnais d'analyse de données. Vous déposez des fichiers, vous posez vos questions en français, et vous repartez avec des
graphiques, un tableau de bord, une présentation ou un compte rendu. Chaque chiffre se clique et montre la requête qui l'a calculé.

![Un tableau de bord sur quinze ans d'électricité en France](docs/images/tableau-de-bord.webp)

> _In English: Constat is a data analysis harness. A LangGraph agent with only six tools writes SQL (DuckDB), code checks every
> number it writes, and charts are drawn from ready-made forms. The interface and docs are in French. Source available, free for
> noncommercial use._

## L'idée

Un harnais, c'est tout ce qui entoure un modèle d'IA pour le faire travailler : ses outils, son contexte, ses garde-fous.

- **Sept outils, pas un de plus.** Dès qu'il faut calculer, le modèle écrit du SQL. DuckDB l'exécute, en lecture seule.
- **Les graphiques existent déjà.** 21 formes dessinées à l'avance : le modèle choisit l'analyse à montrer, le code la dessine.
- **Le code vérifie les chiffres.** Chaque nombre écrit par le modèle est cherché dans les résultats de ses requêtes. Introuvable,
  il est signalé dans la conversation et bloqué dans une présentation.
- **Le contexte est tenu à jour.** Contrat de données, glossaire, métriques, événements, mémoire : le modèle le complète au fil des
  conversations, et un clic suffit pour annuler.

L'histoire du projet est racontée sur [louislv-pro.fr](https://louislv-pro.fr).

## En images

|                                                                                                       |                                                                                     |
| ----------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| ![Une conversation avec deux courbes de survie](docs/images/conversation.webp)                        | ![La preuve d'un chiffre et sa requête SQL](docs/images/preuve.webp)                |
| Une question sur le cancer du sein : deux courbes, un test statistique, et les limites de la réponse. | Un clic sur un nombre : la colonne, la ligne, et la requête qui l'a calculé.        |
| ![Un compte rendu en pages A4](docs/images/compte-rendu.webp)                                         | ![Le contrat de données d'une source](docs/images/contrat.webp)                     |
| Le même résultat en compte rendu A4 ou en diaporama, à vos couleurs.                                  | Le contrat de données : ce que veut dire chaque colonne, son unité, son agrégation. |

Données des captures : [RTE éCO2mix](https://odre.opendatasoft.com/explore/dataset/eco2mix-national-cons-def/), cohortes GBSG et
Rotterdam ([paquet R `survival`](https://cran.r-project.org/package=survival)),
[NASA C-MAPSS](https://data.nasa.gov/dataset/cmapss-jet-engine-simulated-data). Ces projets ne sont pas livrés avec Constat, qui a ses
propres exemples.

## Installer

Il faut [uv](https://docs.astral.sh/uv/), [Node 26](https://nodejs.org) et [pnpm](https://pnpm.io). uv installe Python 3.13 tout
seul. Constat est développé et testé sur macOS ; Linux et Windows n'ont pas été essayés.

```bash
git clone https://github.com/LouisLv-pro/constat.git
cd constat
uv sync
pnpm install
```

Puis, dans deux terminaux :

```bash
pnpm agent   # le serveur de l'agent, port 2024
pnpm web     # l'interface, port 1420
```

Ouvrez <http://localhost:1420>. Sur macOS, `bash apps/constat/lanceur/installer.sh` fabrique une application à glisser dans le Dock,
qui démarre les deux serveurs pour vous.

## Premiers pas

1. **Paramètres, Fournisseurs** : saisissez une clé d'API. Une seule suffit.
2. **Paramètres, Modèles** : choisissez le modèle par défaut. Claude Haiku 5.5 suffit pour commencer, à moins d'un centime la question.
3. **Accueil** : ouvrez un projet d'exemple, ou glissez un fichier `.csv`, `.tsv`, `.xlsx` ou `.parquet`.
4. Posez une question.

### Les clés

Elles se saisissent dans l'application et vont dans le trousseau de votre système. Elles ne sont écrites dans aucun fichier du projet.

| Service                                                                   | Rôle                                     |              |
| ------------------------------------------------------------------------- | ---------------------------------------- | ------------ |
| Anthropic, OpenRouter, DeepSeek, OpenAI, Gemini, Mistral, Groq ou xAI     | Le modèle qui analyse                    | Une au choix |
| Un modèle local (Ollama, ou toute adresse compatible avec l'API d'OpenAI) | Le modèle qui analyse, sans rien envoyer | À la place   |
| [TypeSafe](https://typesafe.ai)                                           | Jev, qui choisit la forme des graphiques | Facultatif   |
| [LangSmith](https://www.langchain.com/langsmith/observability)            | Garder la trace des échanges             | Facultatif   |

Un fichier `.env` à la racine marche aussi (`ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY`, `TYPESAFE_API_KEY`…). Une clé saisie dans
l'application l'emporte.

## Ce qui sort de votre machine

- **Vers le fournisseur du modèle** : vos messages, la description des colonnes avec quelques valeurs d'exemple, un aperçu des
  résultats de requêtes, et ce que vous avez écrit dans le projet (glossaire, métriques, mémoire, documents utiles à la question).
  Un fichier de données n'est jamais envoyé tel quel. Les valeurs d'une colonne marquée « sensible » ne partent pas.
- **Vers TypeSafe**, si vous posez sa clé : votre dernier message, les titres sans leurs nombres, les noms de tables et de colonnes,
  les définitions du glossaire et la fiche de vos documents. Quand l'agent enregistre une note ou un événement, Jev la compare à
  ceux du projet pour éviter un doublon : il lit jusqu'à 32 de ces textes. Aucune valeur de vos fichiers de données.
- **Vers LangSmith** : aucune trace par défaut. Pour les activer, passez `LANGSMITH_TRACING` à `true` dans
  `apps/constat/langgraph.json`. Dès qu'une clé LangSmith est posée, le serveur de LangGraph lui envoie aussi ses propres compteurs
  (versions, nombre d'exécutions).
- **Un projet déclaré sensible** ne parle qu'à un modèle local.

Vos projets restent dans `~/.constat`. Le serveur n'écoute que votre machine et n'a pas de mot de passe : ne l'exposez pas sur un
réseau.

## Comment c'est fait

```
apps/constat/
  agent/      l'agent : Python, LangGraph, DuckDB
    src/      outils, garde-fous, contrôle des chiffres, moteur de rendu
    tests/    plus de 5 000 tests, sans réseau ni clé
    evals/    ce qui dépend d'un vrai modèle
  web/        l'interface : React, TypeScript, Tailwind, avec ses 2 000 tests
  docs/       glossaire, décisions, articles scientifiques
  lanceur/    l'application macOS
```

Trois principes tiennent l'ensemble :

- Python calcule, [Jev](https://typesafe.ai) classe, le modèle choisit et rédige.
- Un support est une donnée, pas une page : Python décide de la mise en scène, l'interface dessine.
- Rien ne s'écrit hors du dossier du projet, et une modification de vos définitions demande votre accord.

Pour aller plus loin : les [décisions](apps/constat/docs/decisions) disent pourquoi, et les
[31 articles scientifiques](apps/constat/docs/references.md) disent d'où viennent les idées. Les numéros de « spec » cités dans le code
renvoient à mes fiches de travail, qui ne sont pas publiées.

## L'adapter

Tout se règle depuis l'application : modèles, budgets, méthodes d'analyse (skills), agents, marque, définitions. Les valeurs par
défaut sont dans [`config.py`](apps/constat/agent/src/constat/config.py), et chacune se change par une variable `CONSTAT_<NOM>`.

Le prompt système est la seule pièce qui ne se change que dans le code :
[`prompts.py`](apps/constat/agent/src/constat/prompts.py).

```bash
pnpm check                                     # formatage, lint, types et tests, sans clé
pnpm bac demarrer --nom essai --projet support # une instance jetable avec un faux modèle, sans coût
pnpm e2e                                       # les essais de bout en bout sur cette instance
pnpm evals                                     # avec un vrai modèle : coûte des appels
```

## Limites

- Constat est un outil personnel, construit autour d'une façon de travailler. Il n'est ni hébergé, ni prévu pour plusieurs utilisateurs.
- Un chiffre vérifié est un chiffre bien recopié depuis une requête. La requête, elle, peut mal répondre à la question : c'est pour
  ça qu'elle est à un clic.
- Pas de Python dans les analyses : ce qui ne s'écrit pas en SQL ne se calcule pas.
- L'interface n'existe qu'en français.

## Sécurité

`orjson`, une dépendance de LangGraph, a trois failles connues sans version corrigée au 27 décembre 2026
([GHSA-x24x-6cph-g679](https://github.com/advisories/GHSA-x24x-6cph-g679),
[GHSA-8w9h-qcf8-jg86](https://github.com/advisories/GHSA-8w9h-qcf8-jg86),
[GHSA-xx49-6mph-j9xm](https://github.com/advisories/GHSA-xx49-6mph-j9xm)). Constat garde la version la moins touchée et passera à la
suivante dès qu'elle sort. Raison de plus pour ne pas l'exposer sur un réseau.

Une faille à signaler ? Utilisez l'onglet « Security » de ce dépôt plutôt qu'une issue publique.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md). Vous pouvez utiliser Constat, le modifier et le partager pour un usage personnel, pour
apprendre, pour la recherche ou dans une association. L'usage commercial n'est pas permis.

Le serveur local de LangGraph (`langgraph-api`, `langgraph-runtime-inmem`) est installé à part, sous sa propre licence
(Elastic License 2.0).

Required Notice: Copyright 2026 LouisLv-pro (https://github.com/LouisLv-pro)

## Merci

À [LangChain](https://www.langchain.com), sur qui tout repose. À [TypeSafe](https://typesafe.ai), pour Jev. À [Pi](https://pi.dev),
qui prouve qu'un harnais peut rester minimal. À Anthropic, pour ses
[billets techniques](https://www.anthropic.com/engineering). À [shadcn/ui](https://ui.shadcn.com) (licence MIT), dont viennent les composants, et à Vercel,
dont Geist a inspiré l'interface. Et aux chercheurs qui publient sur [arXiv](https://arxiv.org).
