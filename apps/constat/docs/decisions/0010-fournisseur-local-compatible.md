# 0010 : Un fournisseur local, compatible avec l'API d'OpenAI

Date : 2026-11-14. Statut : acceptée.

## Contexte

constat traite des données d'entreprise. Aujourd'hui tout appel au modèle sort du poste : vers
OpenRouter ou DeepSeek. Les aperçus de résultats partent avec. Certains projets ne peuvent pas
l'accepter.

Des serveurs locaux (Ollama, LM Studio, llama.cpp) exposent une API compatible avec celle
d'OpenAI. Pi et deepseek-harness déclarent un tel fournisseur par un fichier (lus le 2026-11-14).
T3 Code sépare le pilote de la connexion et refuse les redirections pour que la clé ne parte pas
ailleurs.

## Décision

1. Un troisième pilote, `compatible`, à côté d'`openrouter` et de `deepseek`. Il parle l'API
   d'OpenAI à une adresse donnée.
2. Une connexion est déclarée dans `$CONSTAT_DATA_DIR/connexions.json` : nom, adresse, nom de la
   variable de clé (facultatif), modèles et leurs capacités déclarées (faute de profil).
3. L'adresse est validée : `http` ou `https`, sans identifiants, sans paramètres. Les
   redirections sont refusées.
4. Une connexion est dite **locale** quand son adresse désigne la machine (`localhost`,
   `127.0.0.1`, `[::1]`).
5. Un projet peut être marqué **sensible** : il n'accepte alors que des connexions locales, pour
   la conversation, les assistants et les agents. Le code le tient ; LangSmith et Jev sont
   coupés pour ce projet.
6. Les evals et leurs seuils se tiennent par modèle : un modèle local n'hérite d'aucun seuil.

## Raisons

- La promesse « rien ne sort du poste » devient vérifiable par le code, projet par projet.
- Un seul pilote couvre tous les serveurs compatibles : aucun code par produit.
- Le fichier de connexions garde les clés hors du dépôt et hors de l'interface.

## Conséquences

- Une dépendance : le paquet LangChain qui parle l'API d'OpenAI (`langchain-openai`), à figer.
  À vérifier dans la doc de LangChain 1.x avant de coder.
- Un modèle local petit appelle mal les outils : la qualité n'est pas garantie. L'interface le
  dit, et la spec 34 exige que le modèle déclare l'appel d'outils.
- Un projet sensible perd Jev : la garde de périmètre et le choix des documents retombent sur
  leurs replis sans clé.
- Revenir en arrière : retirer le pilote. Aucun fichier de projet à migrer, sauf le marqueur
  « sensible ».

## Alternatives écartées

- Un pilote par produit (Ollama, LM Studio) : du code par fournisseur, pour la même API.
- Autoriser une adresse quelconque pour un projet sensible : la garde ne vaudrait plus rien.
- Embarquer un modèle dans l'application : taille, mise à jour et matériel hors de portée de la
  spec 12.
