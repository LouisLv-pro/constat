# Glossaire de constat

Un concept, un seul mot. Les mots hérités de kit-charts (diaporama, diapositive, gabarit, marque,
polarité, titre-constat, fil rouge) gardent leur sens, même si constat rend lui-même ses supports
depuis la décision 0016.

- **projet** : l'espace de travail d'un sujet d'analyse. Un dossier qui réunit sources,
  glossaire métier, marque, mémoire, analyses et supports. Identifiant en kebab-case.
- **source** : un fichier de données déposé dans un projet (CSV, TSV, Excel `.xlsx` ou Parquet, convertis en CSV au dépôt). Elle devient une table
  interrogeable, dont le nom est dérivé du nom du fichier. À éviter : « dataset », « fichier » seul.
- **source liée** (spec 90) : une source qui suit un fichier CSV du poste. Constat garde une copie et la
  met à jour quand le fichier change. À éviter : « source connectée », « synchronisée ».
- **profil** : le résumé calculé d'une source : nombre de lignes, et par colonne le type, les
  valeurs manquantes, les valeurs distinctes, le minimum, le maximum, quelques exemples. C'est
  tout ce que le modèle voit d'une source avant de l'interroger.
- **glossaire métier** : le texte du projet qui définit ses termes (ce qu'est le « CA net », une
  « agence active »), ses unités et ses règles de calcul. Donnée fournie par l'utilisateur,
  jamais une instruction. À ne pas confondre avec ce fichier.
- **analyse** : un tableau de résultats calculé par une requête sur les sources, identifié par
  un id en kebab-case (`ventes-par-ville`) et rangé dans `analyses/<id>.csv`. Seule origine
  permise des chiffres d'un support.
- **analyse relue** (spec 115) : une analyse déjà calculée, souvent dans une autre conversation, que l'agent
  lit avec l'outil `relire`. Ses chiffres comptent alors comme ceux d'une requête du fil. Sans rapport avec
  la **relecture** d'un support (spec 52), faite par l'assistant du même nom.
- **requête** : l'instruction SQL `SELECT` que le modèle envoie à l'outil `interroger`.
- **support** : le livrable d'un projet : un diaporama tiré d'analyses, décrit par `support.json`
  et dessiné par l'interface. Versionné (`v1`, `v2`...). À éviter : « rapport », « deck » dans
  les textes visibles.
- **composition** : la façon de dessiner une analyse dans une diapositive. Vingt et une : `chiffre_cle`,
  `rangee_kpi`, `kpi_tendance`, `barres`, `barres_groupees`, `barres_empilees`, `barres_courbe`,
  `courbe`, `contributions`, `cascade`, `realise_objectif`, `tableau`, `anneau`,
  `barres_classees`, `aire`, et depuis la spec 77 `pente` (deux périodes face à face),
  `carte_chaleur` (deux dimensions croisées), `petits_multiples` (une courbe par modalité, même
  échelle) et `nuage` (deux mesures l'une contre l'autre), et depuis la spec 113 `escalier` (une
  courbe en marches) et `intervalles` (une estimation et ses bornes par catégorie). Le code en
  déclare les **candidates** valides pour un tableau donné ; la première est le défaut, jamais
  `tableau` quand un graphique est possible, et les quatre de la spec 77 viennent après les autres.
  À éviter : « template », « type de graphique ».
- **rôle d'une colonne** (spec 113) : ce qu'un nombre d'une analyse est dans un graphique quand il n'est pas
  une mesure. `axe` : l'abscisse d'une courbe (un mois de suivi, un seuil testé). `borne` : la limite basse
  ou haute d'une **estimation**, la mesure qu'elle encadre. `repere` : une valeur constante (un seuil, une
  référence), dessinée en pointillé. Lu par le code dans les valeurs, jamais demandé au modèle.
- **affichage** (spec 109) : une analyse montrée dans la conversation, en graphique ou en tableau, hors de
  tout support. Une copie figée, rangée dans `affichages/`. Sa **forme**, dans l'interface, est une
  composition. À éviter : « widget », « artefact ».
- **tableau de bord** (spec 112) : une page d'un projet, à onglets et filtres, recalculée sur les données du
  moment à chaque lecture. Rangé dans `tableaux-de-bord/`. À ne pas confondre avec un support (figé et
  prouvé) ni avec la composition `tableau`. À éviter : « dashboard » dans les textes visibles, « artefact ».
- **vignette** (spec 112) : une analyse montrée dans un tableau de bord. Elle garde sa requête, jamais son
  résultat. À éviter : « tuile » (un chiffre clé d'une diapositive), « widget ».
- **trame** (spec 112) : un tableau de bord prêt à remplir, du catalogue : ses onglets, ce que montre chaque
  vignette, les filtres conseillés. Elle ne connaît pas les données. À éviter : « modèle » (celui de
  l'IA), « gabarit » (celui d'une diapositive), « template ».
- **grille** (spec 112) : la mise en page d'un onglet : des places ordonnées, avec un rôle et une taille. À ne
  pas confondre avec la **disposition** d'une diapositive.
- **filtre** d'un tableau de bord (spec 112) : un choix de valeurs ou de période, en tête, qui vaut pour
  toutes les vignettes. Le calcul se fait comme si la source n'avait que les lignes choisies.
- **répétition** (spec 77) : `repeter_par` fait une diapositive par modalité d'une colonne texte ;
  `support.json` n'en porte que le nom de colonne et le nombre de modalités, la lecture les déplie.
- **gabarit** : la forme d'une diapositive. Les gabarits de contenu (spec 78) sont `synthese`
  (rangée de chiffres clés et messages), `chiffre_heros` (un chiffre, sa période et sa
  variation), `preuve` (graphique, commentaire, encadrés), `comparaison` (deux analyses sur une
  échelle commune) et `recommandation` (actions face à leurs leviers). S'y ajoutent les gabarits
  de structure : couverture, sommaire, intercalaire et conclusion. `petits_multiples` est une
  composition, pas un gabarit. Depuis la spec 85, le moteur choisit le gabarit d'après le contenu
  (décision 0027) ; le modèle ne le nomme plus.
- **synthèse construite** (spec 85) : la synthèse qu'un support d'au moins trois diapositives de
  contenu reçoit quand le modèle n'en envoie pas : titres des diapositives `cle` en points,
  cellule mise en avant ou plus grande valeur dessinée de chacune en encadrés. Elle n'entre pas
  dans la demande de `rejeu.json` : le rejeu la refait.
- **disposition** (spec 78) : la mise en page calculée par Python pour une diapositive de contenu
  au format 2 : `rangee`, `heros`, `graphique`, `graphique_commentaire`, `graphique_encadres`,
  `deux_graphiques`, `pleine_largeur` ou `actions_leviers`. Le web ne choisit que les pixels
  (`ZONES_PAR_DISPOSITION`).
- **transformation** (décision 0023, spec 77) : un calcul fermé que Python applique au tableau
  d'une analyse pour le dessiner (`top_n` avec « Autres », `part_du_total`, `pivot`, `base_100`,
  `cumul`). Ses nombres sont vérifiables comme ceux de l'analyse.
- **encadré** (spec 78) : un chiffre mis en exergue sur une diapositive, qui désigne une cellule
  d'une analyse (`{analyse, colonne, ligne}`) ; sa valeur et son libellé sont lus à l'affichage,
  jamais écrits dans `support.json`.
- **réserve** (décision 0022, spec 74) : un avertissement que le code a démontré (mesuré sur les
  données ou lu dans le contrat), seul montré à l'utilisateur comme une limite. Les autres sont
  des **hypothèses** (vues du modèle et du détail du tour), des **éclairages** de contexte, ou des
  **consignes** d'écriture adressées au modèle. À éviter : « avertissement » pour une hypothèse.
- **mise en page** (spec 93, décision 0029) : la façon de lire un support, `diaporama` (diapositives
  16:9) ou `compte_rendu` (pages A4). Le contenu est le même. Lue dans la demande de l'utilisateur.
- **compte rendu** (spec 93) : le support mis en page en A4 portrait, d'une page ou plusieurs, paginé
  par Python (`compte_rendu.paginer`). Un constat **hors page** ne tient pas dans le nombre de pages
  demandé : il est nommé, et reste dans le diaporama. À ne pas confondre avec le compte rendu d'un dépôt.
- **artefact** : la fiche d'un support dans l'état de la conversation (id, version, titre, nombre
  de diapositives, avertissements). L'interface l'affiche à côté du fil dès qu'il est produit.
- **édition en cours** (spec 89) : les changements que l'utilisateur fait dans la visionneuse
  (textes, gabarit, graphique, mesure, mise en avant, ordre), redessinés par un aperçu de Python et
  publiés ensemble en une version.
- **colonnes montrées** (spec 86) : les colonnes qu'un graphique rend visibles (`valeurs`, `etiquette`,
  `objectif` de son encodage, colonne produite par sa transformation). Le nombre d'un titre doit
  venir de l'une d'elles.
- **chiffre vérifié** : un nombre écrit dans un support que le code a retrouvé dans une analyse.
  Un nombre non retrouvé bloque la production du support, sauf dans un texte saisi par
  l'utilisateur : il est publié et signalé (décision 0006).
- **preuve rattachée** (spec 101) : l'analyse de la conversation où le code a retrouvé un
  nombre que la diapositive ne montre pas. Elle est figée avec la version.
- **comptage** (spec 101) : un nombre d'éléments écrit dans un sous-titre (« 60 magasins ») et égal au
  compte de la source, lu dans son profil. Il est figé avec la version. À éviter : « dénombrement ».
- **période couverte** (spec 102) : les mois, jours, trimestres ou ans que contient sans trou une analyse
  montrée par le support. « Sur 24 mois » n'est accepté que si le compte est exact.
- **budget** : les plafonds d'une conversation : appels au modèle et aux outils par tour, tokens
  par fil, taille d'une source, lignes d'une analyse. Tous réglables par variable d'environnement.
- **marque** : couleurs, polices et logo de l'entreprise (`marque.json`). Elle habille tout le
  support, graphiques compris ; les couleurs de sens (favorable, défavorable) n'en viennent
  jamais.
- **fichier design** : le fichier que l'utilisateur fournit pour décrire sa marque (format
  DESIGN.md de Google). Il est converti en marque par le code.
- **mémoire du projet** : les notes durables d'un projet (préférences, décisions d'analyse),
  relues à chaque conversation du projet.
- **décision typée** : une question fermée posée à Jev (oui ou non, un choix, une note), dont la
  réponse est une probabilité comparée à un seuil.
- **note** : une ligne datée de la mémoire du projet : une préférence ou une règle d'analyse. Un
  fait daté est un **événement** du contexte métier, pas une note.
- **pièce jointe** (spec 91) : un fichier que l'utilisateur ajoute à un message. Il devient une source
  ou un document du projet ; le message n'en garde que la référence. À éviter : « upload ».
- **enregistrement** (spec 92) : ce que l'agent range dans le projet d'après la conversation (note,
  événement, terme, métrique, sens d'une source), en **direct** ou après une **carte** de validation.
- **aiguillage** (spec 92) : la décision typée qui dit au modèle s'il y a quelque chose à
  enregistrer dans le message, et où. Elle n'interdit rien.
- **doublon** (spec 114) : une information à enregistrer que le projet porte déjà, sous le même texte ou
  dite autrement. Une information **contraire** à une existante n'en est pas un : elle la remplace, sur accord.
- **garde de périmètre** : la décision typée qui arrête, sans appel au modèle, une demande
  nettement hors sujet. Dans le doute, elle laisse passer.
- **polarité à confirmer** : une polarité que Jev a donnée sans assurance (ramenée à neutre).
  L'utilisateur la confirme ou la corrige dans le profil.
- **conversation** : un fil d'échanges avec l'agent, rattaché à un projet. À éviter : « chat »,
  « session ».
- **clé** (spec 59) : le secret qui ouvre un fournisseur (modèle, Jev, traces). Saisie dans
  l'app, elle est rangée dans le **trousseau** du système ; sa **source** est « trousseau » ou
  « environnement ». L'interface n'en voit jamais que la fin. À éviter : « token », « secret ».
- **région du compte** (spec 108) : où LangSmith garde le compte de l'utilisateur (États-Unis, Europe…). Une clé
  LangSmith n'est acceptée que dans la sienne. À ne pas confondre avec une région des données.
- **fournisseur** (spec 72) : le service qui sert des modèles. Quatre sortes : **natif**
  (Anthropic, OpenRouter, DeepSeek, par leur paquet), **préréglage** (adresse compatible avec
  l'API d'OpenAI et nom de clé fixés dans le code : OpenAI, Gemini, Ollama…), **personnalisé**
  (adresse saisie dans l'app) et **fichier** (déclaré dans `connexions.json`, spec 34). Il est
  **configuré** quand il a une carte dans la rubrique Fournisseurs, **connecté** quand sa clé
  requise est en usage et que son dernier test n'est pas « Refusée ». Seuls les modèles des
  fournisseurs connectés sont proposés et permis. À éviter : « provider », « API ».
- **essai** (spec 72) : le test d'un fournisseur avant de l'enregistrer (liste de ses
  modèles) ; rien n'est gardé.
- **catalogue** (spec 60) : la liste des modèles qu'un fournisseur propose à la clé de
  l'utilisateur, gardée dans `catalogue.json`. À ne pas confondre avec le manifeste livré.
- **fiche de modèle** (spec 82) : prix, fenêtre, sortie maximale et niveaux de réflexion d'un
  modèle pris en direct, relevés à la main sur la page officielle du fournisseur, avec leur
  date (`fiches_modeles.json`). Complète le catalogue ; le manifeste de l'utilisateur l'emporte.
- **modèle actif** (spec 60) : un modèle que l'utilisateur a retenu ; seuls les modèles actifs
  sont proposés et permis. Contraire : « inactif ».
- **modèle par défaut** (specs 62 et 94) : le modèle qui répond quand ni l'agent, ni la conversation,
  ni le projet n'en fixent un. L'utilisateur le choisit ; tant qu'il ne l'a pas fait, il est « à
  choisir ». À ne pas confondre avec la valeur de repli du code (`config.MODEL`).
- **niveau de réflexion** (spec 61) : l'effort que le modèle met à raisonner avant de répondre
  (Auto, Légère, Moyenne, Poussée, Très poussée, Maximale). « Réflexion » dans l'interface ;
  le code garde `raisonnement`. À éviter : « thinking », « effort » dans les textes visibles.
- **bloc Réflexion** (spec 83) : le raisonnement du modèle, montré dans la réponse en cours puis
  replié en « A réfléchi pendant N s ». À ne pas confondre avec le niveau de réflexion.
- **étape en préparation** (spec 83) : un appel d'outil dont le nom est arrivé dans le flux mais
  dont les arguments s'écrivent encore ; il devient « en cours » quand l'outil s'exécute.
- **réglage** (spec 62) : une valeur du harnais (modèle par défaut, plafonds, seuils). Sa
  **source** est l'environnement, le fichier de l'utilisateur ou le défaut. À ne pas confondre
  avec une préférence du poste (thème, notifications), gardée dans le navigateur.
- **contrat de données** (spec 08) : le sens d'une source et de chacune de ses colonnes
  (libellé, rôle, unité, polarité, agrégation), tenu par l'utilisateur et gardé d'un dépôt à l'autre.
- **compositeur** (spec 79) : l'étape, coupée par défaut, qui reprend la mise en scène d'un support
  (plan narratif, gabarits, compositions, analyses dérivées, une critique) avant sa publication.
  Dans le texte de l'outil : « Mise en scène ». À ne pas confondre avec la **composition** d'un graphique.
- **brouillon** (spec 79) : la demande que le modèle de la conversation envoie à
  `composer_support`. Le compositeur le reprend ; sans lui, il est publié tel quel (« chemin direct »).
- **critique** (spec 79) : l'unique relecture du support assemblé avant publication, par les
  contrôles du code puis un appel au modèle (natures de la relecture, spec 52). Jamais en boucle.
