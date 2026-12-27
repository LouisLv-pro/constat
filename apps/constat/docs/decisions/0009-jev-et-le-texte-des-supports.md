# 0009 : Jev peut lire le texte d'un support, sans ses nombres

Date : 2026-11-14. Statut : acceptée.

## Contexte

La spec 05 fixe ce qui part chez Jev : le dernier message de l'utilisateur, et des noms de
colonnes et de tables. La spec 17 y ajoute les fiches des documents (titre, description,
étiquettes), jamais leur texte.

La spec 31 contrôle le sens d'une phrase d'un support contre son analyse : « Lyon recule » doit
correspondre à une baisse. Le code le fait avec un lexique fermé de verbes. Une tournure hors
lexique (« Lyon marque le pas », « l'activité se tasse ») lui échappe.

Jev sait classer une phrase parmi des étiquettes fermées (`Choice`). Sa doc cite la vérification
de citations (soutient, contredit, ne dit rien). Elle ne mesure pas le sens d'une variation, et ne
dit rien du français : à vérifier avec la clé.

## Décision

1. Quand le lexique ne reconnaît aucun verbe dans un titre ou un commentaire, et seulement alors,
   Jev peut classer la phrase : hausse, baisse, stable, aucun sens affirmé.
2. Ce qui part chez Jev : la phrase, où chaque nombre est remplacé par `N`, et le libellé de la
   mesure. Rien d'autre : ni valeur de cellule, ni résultat, ni nom de fichier.
3. Le code compare la réponse au signe qu'il a calculé lui-même. Jev ne voit jamais les nombres
   à comparer.
4. Jev ne relâche rien : une réponse de Jev ne peut qu'ajouter un avertissement. Sans clé, en
   panne ou sous le seuil de confiance : rien ne se passe.
5. Réglage `CONSTAT_SENS_PAR_JEV`, à 0 par défaut.

## Raisons

- Le texte d'un titre est écrit par le modèle à partir de résultats déjà partis chez le
  fournisseur du modèle. Sans ses nombres, il en dit moins que ce qui est déjà sorti du poste.
- Le lexique reste la voie rapide et gratuite. Jev ne juge que le reste.
- La règle « Jev durcit ou propose, il ne relâche jamais une garde du code » garde le contrôle
  des chiffres hors de portée d'une erreur de classement.

## Conséquences

- Nouvelle catégorie de données envoyée à TypeSafe : des phrases de supports, sans nombres. À
  écrire dans la rubrique « Clés » des Paramètres (ce que la clé `TYPESAFE_API_KEY` permet).
- Un libellé de dimension (« Lyon », un nom de client) reste dans la phrase. Si une colonne
  sensible fournit ce libellé, la phrase n'est pas envoyée.
- `supports.composer` reçoit le classifieur par injection, comme `build_agent`. Les tests le
  remplacent par un faux.
- Revenir en arrière : remettre le réglage à 0. Aucun fichier de projet à migrer.

## Alternatives écartées

- Envoyer la phrase avec ses nombres : inutile au jugement, et plus de données sorties.
- Faire juger la phrase par le modèle : un appel de plus, et le modèle jugerait son propre texte.
- Élargir le lexique sans fin : chaque ajout crée des faux positifs (« gagne » un marché).
