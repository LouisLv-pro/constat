# 0030 : Les lectures du projet passent par une route, les écritures par la file

Date : 2026-12-23. Statut : acceptée. Amende la décision 0002 (« le front l'appelle par une
exécution sans fil ») et la décision 0018, point 2.

## Contexte

Sous `langgraph dev`, un run attend que la file le voie : elle dort 500 ms entre deux regards, et un
run créé pendant ce sommeil peut n'être vu qu'au regard suivant. Mesuré : 1 000 ms d'attente au
pire, 691 ms en médiane sur un Mac, pour environ 10 ms de travail. La file n'exécute
qu'un run à la fois : une lecture attend aussi la fin d'un tour de l'agent.

## Décision

`POST /constat/projet/lecture`, montée par `http.app` comme les routes des décisions 0018 et 0025,
exécute les actions de lecture de la liste blanche `graphe_projet.LECTURES`. La route et le nœud du
graphe partagent la même fonction : mêmes contrôles, mêmes messages, même forme de réponse.

- Les écritures restent dans la file : c'est elle qui les exécute une par une.
- Pendant une lecture par la route, `projets.ecrire` lève. La route répond alors 409 et l'interface
  refait la demande par la file. Un résultat que JSON ne sait pas porter suit le même chemin.
- Chaque fichier est remplacé d'un bloc (`projets.ecrire`) : jamais un fichier à moitié écrit. Une
  opération peut en écrire plusieurs, et une lecture tomber entre deux. Si elle échoue sur un
  fichier, la route répond aussi 409 et la file sert la lecture après l'écriture. Sinon, elle rend
  un état intermédiaire, remplacé par la relecture que l'interface fait après chaque écriture.
- La file garantissait qu'une lecture suive l'écriture demandée juste avant. L'interface garde cet
  ordre : elle attend ses runs en cours avant de lire par la route. Ceux d'un tour de l'agent ne
  comptent pas.
- Restent dans la file `lire_analyse` et `apercu_edition` (spec 98) : une analyse est réécrite en
  deux fichiers, et le SQL du second décide du masquage du premier. Lue entre les deux, une colonne
  sensible pourrait s'afficher en clair.
- L'interface repasse par la file dès que la route ne rend pas une réponse complète.

## Écarté

- **Plusieurs runs à la fois** (`--n-jobs-per-worker`) : les 500 ms de sommeil restent, et les
  écritures deviendraient simultanées (déjà écarté par la décision 0025).
- **Mettre à jour `langgraph-runtime-inmem`** : la 0.39.1, dernière version, garde ce sommeil. Il
  n'est pas réglable.
- **Modifier la bibliothèque installée** : perdu à chaque mise à jour.
- **Un cache dans l'interface** : la première ouverture resterait lente, et un onglet périmé
  effacerait un ajout de l'agent en enregistrant sa liste entière (spec 92).
- **Tout passer par la route** : les écritures perdraient leur ordre.

## Conséquences

- Deux chemins pour une lecture. La liste blanche est aussi dans `web/src/lib/lecture.ts` ; un oubli
  d'un côté ne coûte que la vitesse.
- Une lecture par la route n'est plus tracée dans LangSmith. Aucune n'appelle de modèle.
- Une action ajoutée à `LECTURES` doit passer le test de la spec 96 : même réponse, rien d'écrit.
- Revenir en arrière : vider `LECTURES`.
