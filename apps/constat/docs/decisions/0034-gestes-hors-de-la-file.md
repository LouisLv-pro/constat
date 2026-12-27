# 0034 : Les gestes de rangement s'écrivent hors de la file

Date : 2026-12-24. Statut : acceptée. Amende la décision 0030 : « les écritures restent dans la file
» et « elle attend ses runs en cours avant de lire ».

## Contexte

La file n'exécute qu'un run à la fois, tour de l'agent compris. Un geste fait pendant un tour attend
donc sa fin : renommer un projet a pris 18,9 s pendant une réponse de 19,9 s, sans aucun signe à
l'écran. Pire, chaque lecture attend les écritures déjà lancées (0030) : après un archivage, le projet
ouvert ensuite reste vide jusqu'à la fin du tour (17,7 s mesurées).

## Décision

1. `POST /constat/projet/geste` écrit cinq gestes sans passer par la file (`graphe_projet.GESTES`) :
   renommer un projet, son épingle, son archive et son ordre, l'état d'un support, l'épingle et
   l'ordre d'une source, un avis. Même fonction, mêmes contrôles, même réponse que le graphe.
2. Le critère : un tour de l'agent ne lit ni n'écrit ce que le geste change. Ces gestes touchent la
   fiche du projet (`projet.json`), `lignes.json` et une ligne ajoutée au journal. Archiver une source
   change ce que l'agent peut interroger : ce geste reste dans la file.
3. La fiche a désormais son verrou (`projets.fiche_a_ecrire`), partagé avec le choix du modèle et la
   sensibilité, qui restent dans la file. `lignes.json` avait déjà le sien.
4. Une lecture n'attend plus toutes les écritures lancées, seulement celles qui peuvent la concerner :
   même projet, ou sans projet d'un côté ou de l'autre. Elle les attend jusqu'au bout.
5. Un geste dont la réponse se perd n'est pas rejoué par la file : il a pu être écrit.

## Écarté

- **Toutes les écritures** : le glossaire, les métriques, les réglages ou les skills changent un tour
  en cours. Il faudrait un verrou avec chaque outil de l'agent.
- **Un affichage d'avance seul** : l'écran mentirait pendant des minutes, et un rechargement
  effacerait le geste.
- **Deux runs à la fois** : même risque que « toutes les écritures » (0025, 0030).
- **Borner l'attente d'une lecture à une seconde** : codé d'abord, retiré à la relecture. Un écran relisait
  l'état d'avant, puis enregistrait une liste où l'écriture en attente manquait : une activation de modèle
  était effacée en silence.

## Conséquences

- Enregistrer un glossaire ou un réglage pendant un tour attend encore sa fin.
- Le navigateur n'ouvre que six connexions par serveur : avec six écritures retenues par un tour, un geste
  attend aussi.
- Une action ajoutée à `GESTES` doit tenir le critère du point 2. La liste est aussi dans
  `web/src/lib/lecture.ts` ; un test compare les deux.
