# 0036 : Un affichage du fil est une copie figée, lue hors de la file

Date : 2026-12-25. Statut : acceptée. Amende les décisions 0003 (dossiers où les outils écrivent),
0023 (plafond du contexte fixe) et 0030 (lectures hors de la file).

## Contexte

La spec 109 montre une analyse en graphique dans la conversation. Trois contraintes :

- `interroger` remplace une analyse quand son id est repris : un graphique qui lirait `analyses/` changerait dans les
  messages passés.
- `lire_analyse` attend la fin du tour, car l'agent réécrit une analyse en deux fichiers et le SQL du second décide du
  masquage du premier (décision 0030). L'auteur a confirmé ce choix pour « Voir le résultat » (2026-12-25).
- L'état d'un fil et les réponses d'outils partent dans les traces, et ne se remasquent pas quand un contrat change.

## Décision

1. **Copie figée.** L'outil `afficher` copie le CSV de l'analyse, son SQL et sa description dans
   `affichages/<analyse>-<empreinte>/`, avec la forme résolue par `rendu`. L'empreinte vient de l'appel d'outil et du
   contenu : rejoué, un appel retrouve sa copie ; deux appels ont chacun la leur, et leur forme se choisit à part. Le
   dossier est écrit à côté, puis renommé d'un bloc.
2. **Une référence dans l'état**, jamais une valeur : `{affichage, analyse, forme, lignes}` par id d'appel (`lignes` : leur
   nombre, pour réserver la place d'un tableau).
3. **Lecture hors de la file** (`lire_affichage` dans `LECTURES`), comme `lire_support` : la copie ne change plus, donc le
   risque de `lire_analyse` n'existe pas. Le masquage est celui du contrat du moment. Les cellules déjà sensibles sont
   masquées dans la copie. Une colonne devenue sensible ensuite, dont les anciennes valeurs ne sont plus dans la source,
   masque tout l'affichage : échec fermé, quitte à masquer trop.
4. **Un outil à part**, appelé après avoir vu le résultat. Le plafond du contexte fixe passe de 7 000 à 8 000 caractères
   (8 800 avec la mesure compilée).
5. **La forme choisie par l'utilisateur** s'écrit par un geste (décision 0034) : aucun tour ne lit `affichages/`.

## Écarté

- **Lire l'analyse vivante** : un ancien graphique changerait, et il faudrait attendre la fin du tour.
- **Mettre les données dans l'état ou l'artefact de l'outil** : elles partiraient dans les traces, resteraient en clair
  après un changement de contrat, et seraient recopiées à chaque point de reprise.
- **Un paramètre de plus à `interroger`** : un appel au modèle de moins, mais il déciderait avant de voir le résultat, et
  redessiner obligerait à refaire la requête.
- **Un bloc de graphique écrit par le modèle dans sa réponse** : ses valeurs ne viendraient plus d'une analyse.
- **Un support d'une diapositive** : versions, contrôles de textes et panneau pour un simple coup d'œil.
- **La marque du projet** : la conversation est l'app, pas le livrable (`DESIGN.md`, « Slides and Charts »).

## Conséquences

- Un appel au modèle de plus par affichage, et environ 200 jetons de plus en tête de chaque appel, en cache.
- `affichages/` grandit avec l'usage (200 lignes au plus par copie). Il part avec le projet, pas avec la conversation,
  comme les supports.
- Les principes de l'app nomment un troisième dossier où un outil écrit.
- Revenir en arrière : retirer l'outil ; les fils passés gardent une référence, montrée comme une étape simple.
