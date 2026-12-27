# 0026 : Polices de marque embarquées

## Contexte

Les specs 03 et 19 ne gardent que le **nom** des polices de la marque : aucun fichier n'est
chargé. Une diapositive d'Orvane (Fraunces pour les titres) s'affiche donc dans la police de
l'app, et l'export HTML retombe sur `system-ui`. La marque ne se voit pas dans la typographie.

## Décision

Le web embarque un jeu de douze polices libres, en paquets `@fontsource` figés au lockfile,
chargées à la demande par le support dont la marque les nomme : Inter, Fraunces, Playfair Display,
Lora, Merriweather, Source Serif 4, DM Sans, Montserrat, Poppins, IBM Plex Sans, Space Grotesk,
Work Sans. Deux graisses au plus par police (400 et 600). Une police hors du jeu retombe sur
Geist, et la rubrique Marque le dit. L'export embarque les fichiers utilisés en `data:`.

## Écarté

- **Google Fonts en ligne** : un appel réseau à chaque affichage, et le nom de la police (donc un
  indice sur l'entreprise) qui sort du poste. Contraire au principe « rien ne quitte le poste ».
- **Dépôt d'un fichier de police par l'utilisateur** : couvre toutes les marques, mais demande
  validation des fichiers, licence et taille. À faire dans une spec à part si le jeu ne suffit pas.
- **Rien changer** : la marque reste invisible dans la typographie.

## Conséquences

- Le dépôt grandit des fichiers `woff2` (de l'ordre de 50 à 150 Ko par police et graisse) ; le
  bundle initial ne change pas (chargement à la demande).
- L'export HTML d'un support avec marque grandit des polices embarquées (quelques centaines de Ko).
- Défaire : retirer les paquets et revenir au nom seul, sans migration de données.
