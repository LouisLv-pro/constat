# 0035 : La région LangSmith a son fichier, et LangSmith dit lui-même s'il accepte la clé

Date : 2026-12-25. Statut : acceptée.

## Contexte

Une clé LangSmith ne vaut que dans la région du compte. L'app ne connaissait que la clé : les traces d'un compte
européen étaient toutes refusées, sans que rien ne le dise.

## Décision

1. La région choisie est gardée dans `langsmith.json`, dans le dossier des données. `LANGSMITH_ENDPOINT`, la variable du
   SDK, l'emporte quand elle est posée. Aucune variable d'environnement n'est modifiée : l'adresse est donnée au
   client de traces.
2. Changer la clé ou la région recrée le client de traces, déjà masqué, puis le pose d'un seul geste : jamais un instant
   sans masque, et pas de redémarrage.
3. Savoir si LangSmith accepte la clé vient de deux endroits : la réponse à chaque envoi de traces, et un envoi vide
   (`POST /runs/multipart` sans lot) fait à la demande ou au démarrage. Le diagnostic lit ce résultat en mémoire et
   n'appelle toujours aucun service.
4. Le choix et la vérification passent par deux routes, à côté de l'essai d'un fournisseur (décision 0021).

## Écarté

- **Un dix-septième réglage de la rubrique Général** : loin de la clé qu'il complète, et son nom ferait double emploi
  avec la variable du SDK.
- **Essayer toutes les régions** : la clé partirait vers des serveurs qui ne sont pas ceux du compte.
- **Vérifier par une lecture** (`GET /sessions`) : une clé limitée à l'envoi de traces y serait refusée à tort.
- **Une action du graphe `projet`** : elle attendrait la fin d'un tour, et les lectures hors de la file n'appellent pas
  le réseau (décision 0030).

## Conséquences

- La réponse à un envoi vide n'est pas documentée. Mesurée le 2026-12-25 : 422 (« empty batch ») pour une clé valable,
  403 dans les autres régions. 400 vaut 422. Si LangSmith change cette réponse, « Vérifier » dira « ne répond pas » ;
  les vrais envois, eux, restent jugés sur leur propre code.
- L'état vit dans le processus : après un redémarrage, il est inconnu jusqu'à la vérification du démarrage.
- `CONSTAT_ADRESSE_LANGSMITH` remplace le modèle d'adresse : les essais visent un faux serveur.
