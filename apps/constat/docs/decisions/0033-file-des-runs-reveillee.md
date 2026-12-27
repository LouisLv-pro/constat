# 0033 : La file des runs est réveillée par l'arrivée d'un run

Date : 2026-12-24. Statut : acceptée. Amende la décision 0030, qui garde sa route de lecture.

## Contexte

`langgraph_runtime_inmem` cherche un run, et s'il n'y en a pas dort 500 ms avant de chercher encore.
Il note l'heure avant de dormir et ne prend que les runs plus anciens que cette heure : un run arrivé
pendant le sommeil attend donc le regard d'après. Un run attend de 500 à 1 000 ms, pour 10 à 30 ms de
travail. La décision 0030 a sorti les lectures de la file. Restent chaque écriture (renommer,
épingler, enregistrer un réglage) et le début de chaque tour de l'agent.

## Décision

`constat.file_reactive` enveloppe deux fonctions de la file, au démarrage du serveur :

- `Runs.put` signale l'arrivée d'un run ;
- `Runs.next` attend ce signal, 500 ms au plus, puis appelle la fonction d'origine sans son sommeil.

La file reste la même : un run à la fois, dans l'ordre d'arrivée. Seule l'attente à vide change.

Garde-fous :

- La bibliothèque installée n'est pas modifiée. Si la file n'a plus la forme attendue (paramètres de
  `next`, présence de `put`), rien n'est enveloppé et le serveur se comporte comme avant.
- Un test vérifie que la version installée a encore cette forme : une mise à jour qui la change se
  voit dans `pnpm check`, pas à l'usage.
- Sans signal (un run remis en attente, un run différé), le regard toutes les 500 ms demeure.
- `CONSTAT_FILE_REACTIVE=0` coupe tout.

## Écarté

- **Modifier la bibliothèque dans `.venv`** : perdu à chaque installation (déjà écarté par 0030).
- **Regarder plus souvent** (toutes les 20 ms) : aussi simple, mais réveille le processeur en
  permanence, même app inactive.
- **Sortir les écritures de la file**, comme les lectures : elles perdraient leur ordre, et il
  faudrait un verrou avec les outils de l'agent (0030). Le début d'un tour resterait lent.
- **Plusieurs runs à la fois** (`--n-jobs-per-worker`) : ne change rien au sommeil, et rend les
  écritures simultanées (0025, 0030).
- **Attendre le serveur à nous** : le module disparaîtra avec
  `langgraph dev`, le gain est utile d'ici là.

## Conséquences

- On dépend de deux fonctions internes d'un serveur de développement. Le risque est borné par le repli
  et par le test.
- Une écriture demandée pendant un tour de l'agent attend toujours la fin du tour, sauf les gestes de
  rangement (décision 0034).
