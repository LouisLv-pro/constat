# 0025 : Progression d'une création longue lue par une route, hors des runs

Date : 2026-12-17. Statut : acceptée. Amende la décision 0018, point 2 (« tout le reste continue de
passer par le graphe `projet` »).

## Contexte

L'exemple riche se crée en 20 à 30 secondes (génération, puis neuf dépôts). La spec veut que le
bouton montre l'étape en cours. La création passe par `runs.wait` sur le graphe `projet`, comme
les autres actions. Sous `langgraph dev` lancé par `pnpm agent`, le serveur n'exécute qu'un run à
la fois (`max=1` dans ses journaux) : un run de lecture de la progression attend la fin de la
création. Mesuré : trois lectures en 24 secondes, toutes servies après la création.

## Décision

L'action `creer_exemple_riche` note le texte de l'étape dans un état du module `projets` (par
racine, sous verrou, vidé à la fin, succès ou échec). Une route à part,
`GET /constat/exemple-riche/progression`, montée par `http.app` comme celles des clés, le rend :
`{"texte": str | null}`. Elle ne lit que cet état, refuse une origine étrangère, n'écrit rien.
L'interface la lit toutes les 800 ms pendant la création.

## Écarté

- **Un run de lecture** : il attend dans la file derrière la création (mesuré).
- **Plusieurs runs à la fois** (`--n-jobs-per-worker` dans `scripts/agent.sh`) : le script sert
  toutes les apps, et les actions `projet`, exécutées aujourd'hui une par une, deviendraient
  concurrentes sur les mêmes fichiers.
- **Le flux `custom` de LangGraph** (`runs.stream`) : le bon outil pour une seule exécution,
  mais toutes les actions de `lib/projets.ts` passent par `runs.wait`, et le test de l'accueil
  écrit avant le code fixe cette forme.
- **Une progression estimée côté interface** (minuterie) : elle afficherait une étape qui n'est
  pas celle en cours.

## Conséquences

- Seconde route sans secret après `/constat/fournisseurs/essai` : les routes ne servent plus
  seulement aux clés. Une autre action longue pourra suivre le même chemin.
- L'état vit dans le processus du serveur : il disparaît à son redémarrage, ce qui suffit pour
  une progression.
