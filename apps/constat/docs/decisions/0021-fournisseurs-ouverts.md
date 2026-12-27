# 0021 : Tout fournisseur compatible avec l'API d'OpenAI se branche depuis l'app

Date : 2026-12-14. Statut : acceptée. Amende les décisions 0010 (connexions déclarées par fichier)
et 0018 (liste blanche de cinq clés).

## Contexte

constat parle à trois fournisseurs par leur paquet LangChain : Anthropic, OpenRouter,
DeepSeek. Les autres modèles passent par OpenRouter, ou par une connexion « compatible »
déclarée à la main dans `connexions.json` (décision 0010). La rubrique Clés accepte cinq noms
fixes. Un utilisateur de la version ouverte qui a une clé OpenAI, Google ou Mistral ne peut pas
s'en servir sans éditer un fichier.

Ce que font les deux projets lus le 2026-12-14 (clones publics, voir la spec 72) :

- **Pi** (`earendil-works/pi`) : une quarantaine de fournisseurs déclarés dans le code, chacun
  avec une `api` (`openai-completions`, `anthropic-messages`, `google-generative-ai`…), plus un
  fichier `models.json` où un identifiant inconnu ajoute un fournisseur compatible. Un
  fournisseur sans clé résolue n'apparaît pas dans le sélecteur. Aucune clé n'est testée à la
  saisie.
- **T3 Code** (`pingdotgg/t3code`) : ses « providers » sont des CLI d'agents, pas des API. Son
  formulaire « Text generators » est le seul comparable : quatre préréglages (OpenAI,
  OpenRouter, Anthropic, « Custom (OpenAI-compatible) » avec adresse libre), un test **avant**
  l'enregistrement (liste des modèles, puis un mini-prompt), des secrets rangés à part et
  jamais renvoyés au client.

Le point commun : presque tous les fournisseurs exposent une API compatible avec celle
d'OpenAI. constat a déjà ce pilote (`connexions.creer_modele`, `init_chat_model` avec
`model_provider="openai"` et une `base_url`), durci par la spec 34 (pas de redirection, pas
d'identifiants dans l'adresse).

## Décision

1. **Trois natifs, un pilote ouvert.** Anthropic, OpenRouter et DeepSeek gardent leur paquet.
   Tout autre fournisseur passe par le pilote `compatible`. Aucun nouveau paquet de
   fournisseur.
2. **Un registre de préréglages dans le code** (`constat.fournisseurs`) : identifiant, nom,
   adresse, nom de la variable de clé, clé requise ou non. Préréglages de départ : OpenAI,
   Google Gemini, Mistral, Groq, xAI (clé requise), Ollama et LM Studio (locaux, sans clé). Un
   préréglage n'est qu'une adresse et un nom de variable : en ajouter un est une ligne de code,
   sans pilote nouveau.
3. **Un fournisseur personnalisé** se déclare dans l'app : nom, adresse compatible, clé
   facultative. Il est écrit dans `$CONSTAT_DATA_DIR/fournisseurs.json`, sans secret.
   `connexions.json` reste lu tel quel, en lecture seule, pour ne rien casser : ses connexions
   apparaissent comme des fournisseurs « déclarés par fichier ».
4. **Identifiant d'un modèle : `<fournisseur>:<modèle>`**, comme aujourd'hui. Le registre, pas
   le préfixe de LangChain, choisit le pilote : `openai:gpt-…` passe par le pilote
   `compatible` à l'adresse du préréglage OpenAI. Les identifiants `anthropic`, `openrouter` et
   `deepseek` sont réservés aux natifs.
5. **Les clés restent dans le trousseau, par la route de la décision 0018.** La liste blanche
   n'est plus fixe : elle est calculée à chaque requête. Elle contient les noms des natifs et
   des préréglages (`OPENAI_API_KEY`, `GEMINI_API_KEY`…, pour qu'une clé déjà posée dans
   l'environnement serve), `TYPESAFE_API_KEY`, `LANGSMITH_API_KEY`, et, pour un fournisseur
   personnalisé, un nom **dérivé de son identifiant** sous un préfixe réservé :
   `CONSTAT_CLE_<IDENTIFIANT>`. Un nom libre n'est jamais accepté : la route pose la valeur
   dans `os.environ`, et un nom libre écraserait `PATH` ou `LANGSMITH_ENDPOINT`.
6. **Un essai avant d'enregistrer passe aussi par une route**, jamais par un graphe :
   `POST /constat/fournisseurs/essai` reçoit l'adresse et la clé, appelle `GET <adresse>/models`,
   et rend le nombre de modèles ou l'erreur classée. Rien n'est gardé.
7. **Capacités d'un modèle compatible : inconnues par défaut.** `/models` ne rend que des
   identifiants. Comme à la spec 60 : `outils` inconnu (activable, signalé « capacités
   inconnues »), pas de prix (compté en tokens), pas de niveaux de réflexion, aucun seuil
   d'eval (décision 0010, point 6).
8. **Projet sensible inchangé** : seule une adresse locale y est permise. Un préréglage
   distant (OpenAI, Google…) est refusé par le code, comme toute connexion non locale.

## Raisons

- « N'importe quel fournisseur » n'est tenable qu'avec un pilote ouvert : une liste de paquets
  ne couvre jamais le suivant, et chaque paquet est une dépendance.
- Le pilote et ses gardes existent et sont testés (spec 34) : on étend leur portée, pas leur
  code.
- La liste blanche calculée garde la promesse de la décision 0018 (aucun nom de variable
  libre) tout en acceptant un nombre ouvert de fournisseurs.

## Conséquences

- `langchain-openai` porte le pilote mais n'est pas déclaré dans `pyproject.toml` (il arrive
  par `langchain-deepseek`). La décision 0010 demandait de le figer : à faire avec la spec 72.
- Les adresses des préréglages et leur route `/models` sont à vérifier dans la doc de chaque
  fournisseur avant de coder (non vérifiées à l'écriture de cette décision).
- Un fournisseur appelé par l'API compatible perd ce que son paquet natif saurait faire
  (réflexion propre à Gemini, cache explicite). Si un besoin réel apparaît, un préréglage
  passera à un paquet natif par une décision à part.
- Les tests existants qui comptent cinq clés (spec 59) et le volet « Connexions » en lecture
  seule (spec 34) changent : la spec 72 les liste.
- Revenir en arrière : retirer les préréglages et `fournisseurs.json`. Les modèles de ces
  fournisseurs deviennent indisponibles (`MODELE_INDISPONIBLE`), rien n'est à migrer.

## Écarté

- **Un paquet LangChain par fournisseur** (`langchain-openai` natif, `langchain-google-genai`,
  `langchain-mistralai`…) : une dépendance par fournisseur, et toujours une liste fermée.
- **LiteLLM** (`ChatLiteLLM`) : une dépendance lourde de plus, une couche que les gardes de la
  spec 34 (redirections, adresse) ne couvrent pas.
- **Un nom de variable de clé libre** pour un fournisseur personnalisé : voir le point 5.
- **Connexion par compte (OAuth, abonnement ChatGPT)** comme Pi : hors besoin actuel, et un
  jeton de rafraîchissement à garder.
- **Plusieurs instances d'un même fournisseur** comme T3 Code : sans besoin pour un seul
  utilisateur.
