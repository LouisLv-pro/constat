# 0012 : Un chiffre tiré d'un document est permis s'il est cité et retrouvé

Date : 2026-11-14. Statut : acceptée.

## Contexte

Principe de l'app : aucun chiffre d'un support sans analyse, le code le vérifie et bloque sinon.
La base de connaissances (spec 17) apporte des documents : un rapport de l'an passé, un ancien
support, une note de cadrage. L'utilisateur veut parfois les citer : « l'objectif fixé était de
4,2 M€ ». Ce nombre n'est dans aucune source du projet. Aujourd'hui il est bloqué.

La décision 0006 a déjà ouvert une exception : un texte saisi par l'utilisateur est signalé,
pas bloqué.

## Décision

1. Un nombre d'un texte de support peut venir d'un document de la base de connaissances, à
   trois conditions, toutes vérifiées par le code :
   - le texte porte un repère vers le document (`@id`) ;
   - le document a été chargé dans le tour (spec 17), donc choisi par l'utilisateur ou par Jev ;
   - le nombre figure tel quel dans le texte extrait du document.
2. Un tel nombre n'est jamais mêlé aux nombres calculés : la fiche de la version le range à
   part, l'interface l'affiche « d'après <document> », et le niveau de confiance du support
   (spec 29) le dit.
3. Sans repère valide, ou si le nombre n'est pas retrouvé dans le document : bloqué, comme
   aujourd'hui.
4. Un nombre d'un document ne prouve rien d'autre : il ne sert ni aux graphiques, ni aux titres
   de diapositive (kit-charts les vérifie contre les données), ni à un calcul.

## Raisons

- Le code ne peut pas vérifier qu'un nombre d'un document est vrai. Il peut vérifier qu'il y
  est, et le dire. C'est la même promesse que pour les analyses : on voit d'où vient chaque
  chiffre.
- Bloquer pousse l'utilisateur à saisir le nombre à la main (décision 0006), sans trace de sa
  source : c'est moins sûr que de le citer.
- Le modèle ne gagne pas d'échappatoire : sans le repère et sans le nombre dans le texte
  extrait, le blocage reste entier.

## Conséquences

- Un support peut porter un chiffre que constat n'a pas calculé, toujours marqué et sourcé.
- Un document piégé peut fournir un faux chiffre « retrouvé ». La parade est l'affichage de la
  source, et le fait que le document a été déposé et choisi par l'utilisateur.
- Au rejeu (spec 14), un nombre cité d'un document reste valide tant que le document porte
  encore ce nombre ; sinon le texte est à revoir.
- Revenir en arrière : retirer la lecture des repères dans le contrôle des chiffres. Les
  supports déjà publiés gardent leur fiche.

## Alternatives écartées

- Autoriser tout nombre dès qu'un document est chargé : le modèle pourrait inventer et se
  couvrir d'un document quelconque.
- Demander une validation humaine à chaque nombre cité : lourd, et l'affichage sourcé rend le
  même service.
- L'API de citations d'un fournisseur : liée à un fournisseur et à ses blocs de documents ; la
  même garantie se refait par le code.
