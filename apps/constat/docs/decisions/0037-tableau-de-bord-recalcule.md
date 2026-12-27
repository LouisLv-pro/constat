# 0037 : Un tableau de bord est une définition, recalculée à chaque lecture

Date : 2026-12-26. Statut : acceptée. Amende les décisions 0001 (où s'exécute le SQL du modèle),
0003 (dossiers où les outils écrivent), 0030 (lectures hors de la file) et 0036 (plafond du contexte
fixe).

## Contexte

Le besoin : des tableaux de bord dynamiques, à onglets, créés par l'agent, et qui ne
cassent pas quand les données changent. Dans Claude, un artefact est une page écrite par le modèle. Constat a choisi
l'inverse pour ses supports (décision 0016) : une donnée, que Python calcule et que l'interface dessine.

Un support et un affichage (décision 0036) copient leurs données. Un tableau de bord doit les suivre.

## Décision

1. **Une définition, sans aucun résultat.** `tableaux-de-bord/<id>/v<N>.json` : onglets, vignettes (id, SQL, description,
   forme demandée), filtres. Un seul fichier par version, écrit d'un bloc, jamais réécrit. Les données viennent des sources
   du moment, donc rien ne peut être périmé. Le SQL et les textes peuvent citer une constante : ils passent par le
   masquage du moment à chaque lecture.
2. **La forme se choisit à la lecture.** La définition garde la forme demandée, pas le graphique résolu : un treizième mois
   ou une sixième série change ce qui est dessinable.
3. **Un second chemin d'exécution, en lecture.** Jusqu'ici le SQL du modèle ne tournait que dans `requetes.interroger` et
   `metriques.definir`. Une fonction de `requetes.py` exécute les requêtes d'un onglet sur une seule connexion : sources
   chargées une fois, puis même verrou, mêmes délais, même refus de ce qui n'est pas un `SELECT`, même masquage. Elle
   n'écrit rien. `interroger` ne convient pas : il écrit dans `analyses/`, partagé par tout le projet, refuse un résultat
   vide, et recharge les sources à chaque requête.
4. **Un filtre réduit la source chargée**, avant le verrou : une copie `ventes` réduite par `WHERE ville IN (?)`, dans une
   base en mémoire que la requête lit en premier. Un seul chargement sert aux listes des filtres, aux dates et aux
   vignettes exclues d'un filtre. Le SQL de la vignette n'est pas touché. Colonne prise dans le profil, valeurs liées en paramètres. Les types se décident
   sur le fichier entier : filtrer ne les change pas. Une colonne sensible ne peut pas filtrer.
   Masquage : la règle « par la requête » lit l'arbre du SQL sans ses `WHERE`, un filtre ne la relâche pas. La règle « par la
   valeur » doit lire les **sources entières** (`_sensibles_du_projet`, déjà en mémoire), jamais les tables chargées :
   essayé le 2026-12-26, un nom écarté par le filtre ressort en clair s'il est recopié dans une autre table.
5. **Lecture hors de la file** (`lire_tableau_de_bord` dans `LECTURES`), pour filtrer pendant un tour. Le risque de la
   décision 0030, lire entre deux fichiers d'un même dépôt, est couvert : l'état de `sources/` est relevé avant et après ;
   s'il a changé, la route répond 409 et la file refait la lecture. Le corps permis pour une lecture passe de 4 à 64 Ko
   (une longue sélection).
   Exception à la décision 0034, qui fait attendre une lecture derrière les écritures du même projet : changer une grille,
   rétablir et supprimer un tableau ne la retiennent pas. Un tour de l'agent gelait sinon filtres et onglets jusqu'à sa fin.
   Sans risque ici : une version est un seul fichier, et aucun écran ne réenregistre une liste de tableaux.
6. **Une vignette vient d'une analyse du fil.** Le modèle envoie un id, pas du SQL : la requête a déjà tourné, il en a vu le
   résultat, et modifier un tableau ne lui fait rien recopier. Dans le tableau, elle a son propre id (`v3`) : les ids
   d'analyses sont partagés par tout le projet, et une analyse refaite ailleurs sous le même nom changerait sa requête.
7. **Écriture sans carte de validation**, dans un quatrième dossier (`tableaux-de-bord/`). Une version ne remplace jamais la
   précédente : l'erreur se rattrape d'un clic.
8. **Un outil de plus.** Le plafond du contexte fixe passe de 8 000 à 10 400 caractères (11 200 avec la mesure
   compilée) : 10 174 mesurés, le reste est une marge.
9. **Un catalogue de trames et de grilles, en Python**. Une trame guide ce que l'agent
   calcule ; une grille place ce qu'il a calculé. Aucune n'est obligatoire et aucune ne peut faire échouer un tableau : la
   définition garde le rôle de chaque vignette, et la place se calcule à partir des rôles. Le catalogue n'entre jamais dans
   le contexte fixe : la queue du tour n'en porte que ce que la demande et les données permettent.
10. **Jev décide à la création, jamais à la lecture** : la forme d'une vignette quand plusieurs conviennent (réglage de la
    spec 56, `actif`) et la trame de la demande (`actif` depuis son eval, 10 sur 10 le 2026-12-26). La forme est écrite dans la
    définition : un recalcul reste gratuit, rapide et stable.

## Écarté

- **Jev à chaque lecture** : une forme pourrait changer d'un clic à l'autre, et chaque filtre attendrait un service externe.

- **Un choix de trame fait par le code seul** : il ne sait pas ce que l'utilisateur veut suivre. Il écarte seulement celles
  que les données ne permettent pas.
- **Une page HTML ou React écrite par le modèle, dans un cadre isolé** (la façon de Claude). Plus libre dans la forme.
  Mais chaque chiffre pourrait être inventé, le masquage ne verrait plus ce qui s'affiche, une colonne renommée casserait
  la page entière, et il faudrait un modèle pour réparer. La décision 0016 a déjà retiré un cadre de ce genre.
- **Filtrer le résultat déjà calculé, dans l'interface** : impossible quand le résultat n'a plus la colonne (un total par
  mois ne se filtre pas par ville), et faux pour une moyenne ou une part.
- **Des paramètres dans le SQL** (`WHERE ville = $ville`) : le modèle devrait les écrire partout sans en oublier un ; un
  oubli donne un chiffre faux, sans erreur.
- **Réécrire l'arbre du SQL** pour y ajouter le filtre : fragile, pour le même résultat que le chargement filtré.
- **Rejouer à chaque dépôt et garder les résultats** (façon spec 14) : un résultat par combinaison de filtres.
- **Un cache des sources chargées** : 0,35 s au pire sans lui. Seuls les types des colonnes sont gardés, tant que le fichier
  ne change pas : les redécider prend neuf dixièmes du chargement (0,75 s pour 38 Mo).
- **Étendre `composer_support`** : deux livrables aux règles opposées (chiffres prouvés et figés, chiffres vivants) dans un
  même schéma.

## Conséquences

- Un tableau de bord ne prouve pas un chiffre d'hier : pour garder une trace, il faut un support.
- La mise en page est celle du moteur. Une forme hors des dix-neuf compositions n'existe pas ici.
- Une jointure externe ou une table hors du filtre donne un filtre partiel : la vignette le dit, elle ne le corrige pas.
- Environ 500 jetons de plus en tête de chaque appel, en cache.
- Les principes de l'app changent sur deux points : où s'exécute le SQL, où écrivent les outils.
- Revenir en arrière : retirer l'outil, l'action et le groupe de la barre. Aucune autre donnée n'en dépend.
