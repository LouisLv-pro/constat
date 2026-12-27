# 0018 : Les clés saisies dans l'app vont dans le trousseau du système, par une route à part

Date : 2026-12-13. Statut : acceptée.

## Contexte

Aujourd'hui une clé ne se pose que dans le `.env` racine, lu au lancement par
`uv run --env-file`. L'interface n'affiche que la présence d'une clé. constat doit s'ouvrir en
open source : un utilisateur sans `.env` doit pouvoir poser sa clé depuis l'app.

Le seul serveur est celui de LangGraph. L'interface lui parle par des runs
(`runs.wait(null, "projet", {input})`). Une clé envoyée en entrée d'un run partirait dans
LangSmith quand le traçage est actif, et resterait dans les points de reprise de
`langgraph dev` (`.langgraph_api/*.pckl`), en clair sur le disque.

## Décision

1. **Stockage : le trousseau du système**, par la bibliothèque `keyring` (Trousseau d'accès sur
   macOS, Credential Locker sur Windows, Secret Service sur Linux). Service `constat`, compte :
   le nom de la variable (`ANTHROPIC_API_KEY`). Rien n'est écrit dans `~/.constat` ni dans le
   dépôt.
2. **Transport : une route HTTP à part**, montée par `http.app` de `langgraph.json`
   (`PUT /constat/cles/{nom}`, `DELETE /constat/cles/{nom}`). La clé ne passe jamais par un
   graphe : ni entrée de run, ni état, ni point de reprise, ni trace. C'est la première route
   propre à l'app ; elle ne sert qu'aux secrets. Tout le reste continue de passer par le graphe
   `projet`.
3. **De la clé au modèle : l'environnement du processus.** Les paquets des fournisseurs lisent
   leur clé dans l'environnement quand un modèle est créé. Au démarrage du serveur et à chaque
   enregistrement, la clé du trousseau est posée dans `os.environ`, et les modèles déjà créés
   sont oubliés (ils portent l'ancienne clé).
4. **Priorité : le trousseau l'emporte sur le `.env`.** Saisir une clé dans l'app est le geste le
   plus récent et le plus explicite. L'interface dit d'où vient la clé en usage (« trousseau »
   ou « environnement »). Supprimer la clé du trousseau rend la main à celle du `.env`, s'il y
   en a une.
5. **La clé ne revient jamais à l'interface.** Elle ne lit que la présence, la source et les
   quatre derniers caractères. Aucune réponse, aucun message d'erreur, aucun journal ne répète
   une valeur reçue.
6. **Pas de repli en clair.** Sans trousseau utilisable (serveur sans session graphique, par
   exemple), l'enregistrement est refusé avec un message qui renvoie au `.env`.

## Écarté

- **Un fichier dans `~/.constat`** (même en `chmod 600`) : une clé en clair sur le disque, prise
  par la moindre sauvegarde ou synchronisation du dossier personnel.
- **Écrire dans le `.env` racine** : il est commun à toutes les apps du workspace et tenu à la
  main ; l'app ne doit pas le modifier. Il n'existe pas chez un utilisateur de la version
  ouverte.
- **Une action du graphe `projet`, avec masquage dans les traces** : le masquage ne couvre pas
  les points de reprise du serveur, et une erreur de masquage envoie la clé chez LangSmith.
- **Attendre la coque Tauri** (spec 12) : le besoin est là maintenant. Le choix reste
  compatible : la coque pourra écrire dans le même trousseau, même service, mêmes comptes.

## Conséquences

- Dépendance nouvelle : `keyring` (légère, sans service).
- Les tests n'atteignent jamais le vrai trousseau : un trousseau en mémoire est posé par une
  fixture pour toute la suite.
- `keyring` est synchrone : il est appelé hors de la boucle asynchrone du serveur.
- La route est limitée aux origines locales, comme le reste du serveur (CORS de
  `langgraph.json`), et refuse une requête dont l'en-tête `Origin` n'est pas local.
- Non vérifié à l'écriture : Windows et Linux. Seul macOS est essayé.
