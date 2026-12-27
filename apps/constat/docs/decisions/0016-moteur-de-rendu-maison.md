# 0016 : Les supports sont rendus par constat, plus par kit-charts

Date : 2026-12-07. Statut : acceptée. Remplace la décision 0004.

## Contexte

La décision 0004 confie le rendu des supports à la commande externe `kit-charts` (Node, Chrome
pour la vérification). Trois constats du 2026-12-07 :

- Le prérequis bloque l'usage : une version trop ancienne de la commande désactive la création d'un projet. Pour un code destiné à l'open
  source, installer Node, kit-charts et Chrome est le premier frein.
- La marque d'une entreprise habille les diapositives, jamais les graphiques (décision 0003 de
  kit-charts). Tout le support doit suivre le thème de l'entreprise.
- Le support est un HTML tiers affiché dans un cadre isolé : édition au clic par messages et
  égalité de texte, « Présenter » refusé par le bac à sable, comparaison de versions fondée sur
  une numérotation supposée, deux erreurs de console.

kit-charts portait aussi des garanties que constat n'a pas : le contrôle des nombres des titres
de diapositive, des limites de structure, le contrôle d'une marque.

## Décision

1. **Un support est une donnée, pas une page.** Une version publiée garde `support.json`
   (structure résolue : diapositives, composition de chaque graphique, colonnes à lire, mise en
   avant, textes), `donnees/<id>.csv`, `fiche.json`, `rejeu.json` et la copie du logo.
   `support.json` ne porte aucune valeur de cellule : les données à dessiner se lisent dans
   `donnees/` à la demande et passent par le masquage du contrat du moment. `index.html` et
   `deck.json` ne sont plus écrits.
2. **Python décide, le web dessine.** Le code Python calcule tout ce qui se teste : limites de
   structure, nombres des titres, composition, colonnes de chaque axe, ordre, mise en avant,
   unité, palette de la marque. Le web affiche ce que dit `support.json`, sans règle à lui.
   Raison : le web n'a pas de DOM de test, pytest couvre le reste.
3. **Le rendu est fait par l'interface**, avec des composants React de
   `apps/constat/web/src/features/visionneuse/` : gabarits de diapositive, tuiles KPI, tableaux,
   graphiques. Les graphiques s'appuient sur le composant `chart` de shadcn (Recharts), ajouté
   par `pnpm exec shadcn add chart`. Pas de paquet partagé entre apps (règle des trois apps).
4. **La marque habille tout le support, graphiques compris.** C'est le renversement de « la
   marque n'habille jamais les graphiques ». La palette des séries est dérivée de la marque par
   le code Python, qui en contrôle les contrastes. Les couleurs de sens (favorable,
   défavorable) restent des jetons fixes de `DESIGN.md`, jamais ceux de la marque.
5. **Le contrôle d'une marque est fait en Python** (schéma, contraste, logo, SVG dangereux) et
   remplace `brand check`. Le format `marque.json` ne change pas : aucune migration.
6. **Les garanties de kit-charts sont reprises en Python avant son retrait** : nombres des
   titres de diapositive vérifiés comme les autres textes (code `TITLE_NUMBER_UNVERIFIED`
   gardé, signalement d'un titre saisi inchangé, décision 0006), limites de structure. La spec
   55 dit lesquelles sont gardées, assouplies ou abandonnées.
7. **Jev choisit la composition parmi les graphiques que la règle déclare valides** (spec 56,
   second lot). Le choix est écrit dans la version et réutilisé par le rejeu, l'édition et la
   restauration, qui restent sans aucun appel. Il démarre en ombre, comme les autres décisions
   de Jev (spec 42), et devient décideur par un réglage une fois son eval passée.
8. **Le partage hors de l'app est un export fait par l'interface** : une page HTML statique
   (diapositives et graphiques en SVG, styles en ligne, aucun script), que le navigateur
   imprime en PDF. Écart avec ce qui avait été annoncé à l'auteur (« une visionneuse compilée
   embarquée dans le HTML ») : la page statique ne demande ni second assemblage ni script dans
   le fichier partagé, pour le même rendu.

## Conséquences

- **Prérequis retirés** : Node, kit-charts et Chrome. Le diagnostic perd ses deux contrôles ;
  l'accueil n'est plus bloqué par une version.
- **Un rejeu ne produit plus de fichier ouvrable sans l'app.** Il publie une version ; le
  fichier à partager se fait par « Exporter ». Un export sans interface (commande, rejeu
  planifié) est hors périmètre et demandera un rendu hors navigateur.
- **Versions déjà publiées** : une version sans `support.json` ne s'ouvre plus ; l'interface
  propose de la rejouer, ce qui la republie depuis `rejeu.json`. Aucune relecture de `deck.json`
  ni d'`index.html` : l'app n'a pas encore de supports réels à conserver, et un traducteur
  inverse serait du code mort.
- **Une version garde son aspect** : le logo est copié dans la version à la publication.
- **Vérification du rendu abandonnée** (`rendu_verifie`, Chrome) : la confiance d'un support
  n'en dépend plus. Les débordements sont évités par les limites de longueur et par la mise en
  page (texte coupé avec son intégralité au survol, graphique à taille fixe).
- **Sécurité** : plus de HTML tiers ni de cadre isolé. Tout texte est rendu comme du texte par
  React. L'échappement et l'absence de lien (spec 22) se vérifient sur `support.json` et sur la
  page exportée, qui porte une politique sans script (`default-src 'none'`, styles en ligne et
  images en données seuls permis ; texte complet dans la spec 55).
- **Nouvelle surface à masquer** : `lire_support` rend la structure, ses données à dessiner et
  le logo au lieu de `html`. Le choix d'un axe passe par le masquage des requêtes (un alias SQL
  ne contourne rien), les textes et la mise en avant sont remasqués à chaque lecture, et la
  trace masque le tout comme elle masquait `html`.
- **Règle du front** : exception écrite. Dans le conteneur du support, et là seulement, les
  couleurs et les polices viennent de variables CSS posées depuis la marque du projet. Les
  jetons de diapositive et de graphique par défaut entrent dans `DESIGN.md`.
- **Dépendance** : Recharts, dans la version qu'installe la commande shadcn ; avec React 19, le
  réglage `react-is` de la doc shadcn si l'installation le demande.
- **Outil du modèle** : le schéma de `composer_support` ne grandit pas (43 caractères de marge
  sous le plafond du contexte fixe).
- **Tests** : environ 230 tests rendent un vrai support. Ceux qui affirment sur le HTML ou sur
  un faux kit-charts sont supprimés ; ceux qui vérifient preuves, citations, rejeu, édition ou
  journal à travers une publication sont portés sur `support.json` et perdent leur `skipif`.
- **Perdu** : les 73 gabarits de kit-charts et ses règles de lisibilité fines (diapositives
  lourdes de suite, même gabarit de suite). Le premier jeu compte huit compositions.
- **Revenir en arrière** : `donnees/` et `rejeu.json` ne changent pas ; un autre moteur peut
  relire `support.json`.

## Amendements aux specs (une ligne chacune, le texte des specs n'est pas réécrit)

- 02 : étapes 4 à 7 (commande `deck`, fichiers d'une version, cadre isolé) remplacées par la
  spec 55 ; `diapositives` compte les diapositives de `support.json`.
- 03 : `marque.json` garde son format ; `brand check` devient le contrôle Python ; la marque
  habille aussi les graphiques.
- 07 : environnement réduit de la commande, CSP posée dans le HTML, revérification par `check` :
  sans objet ; le masquage de `html` devient celui des lignes du support.
- 14 : le rejeu publie `support.json`, sans rendu.
- 15 : l'édition au clic ne passe plus par un script injecté ; changer de composition devient
  possible (spec 55).
- 19, 20 : `brand check` devient le contrôle Python.
- 22 : « aucun lien ni balise fabriqués » se vérifie sur `support.json` et sur l'export.
- 28, 29, 31, décisions 0001 et 0012 : les titres de diapositive sont vérifiés par constat ;
  `outils.kit_charts` devient `outils.rendu` ; la confiance ne dépend plus du rendu vérifié.
- 32 : les codes de règle des refus de support sont ceux de la spec 55.
- 45 : contrôles `kit_charts` et Chrome retirés.
- 47 : plein écran et « Présenter » sur le conteneur ; export HTML statique et PDF par
  impression ; navigation synchronisée par chemin.
- 51 : le repère d'un document est réécrit dans `support.json`.
- 52 : la relecture reçoit les avertissements de la spec 55.
