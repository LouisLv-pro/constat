# 0039 : La tête ne montre un ajout de l'agent qu'au tour suivant

Date : 2026-12-27. Statut : acceptée. Amende la décision 0008 (point 1 : la tête ne dépend jamais du
fil).

## Contexte

La tête `<contexte_projet>` est relue à chaque appel du tour. Juste après un enregistrement, elle montre l'ajout comme
un élément établi, avant même le message de l'utilisateur. Le modèle en conclut qu'il y était déjà et annonce des doublons.

Le dire dans le résultat de l'outil ne suffit pas. Mesuré avec Haiku 5.5, cinq messages par passe, une passe par version :

| Version                                      | Réponses justes |
| -------------------------------------------- | --------------- |
| `main`, l'outil répond « Enregistré. »       | 2 sur 5         |
| l'outil ajoute « … qui n'y était pas avant » | 3 sur 5         |

Un cas d'écart sur cinq ne se distingue pas du hasard. Le seuil est de 4 sur 5.

## Décision

1. Pendant le tour, la tête omet les notes, les événements et les termes que l'agent vient d'**ajouter** dans ce tour.
   Ils y entrent au message suivant de l'utilisateur.
2. Le code les reconnaît par l'état `enregistrements` (`objet`, `nature`, `cle`, `etat`), limité aux appels d'outils
   placés après le dernier message de l'utilisateur. Aucun fichier ni état nouveau.
3. Une modification, une métrique et la documentation d'une source restent visibles tout de suite : la suite du tour
   peut en avoir besoin, et un élément modifié existait bien avant.
4. Le résultat de l'outil redevient « Enregistré. » et « Note retenue. ».

## Raisons

- La cause disparaît, au lieu d'être expliquée au modèle.
- Rien ne manque au modèle : le contenu de l'ajout est dans son propre appel d'outil, juste au-dessus.
- La tête reste identique pendant le tour après un ajout : le cache n'est plus réécrit en cours de tour, mais au suivant.

## Conséquences

- La tête dépend du fil pour ces seuls éléments. `tete_projet`, sans fil, garde son texte.
- Le relevé du tour mesure la tête envoyée, donc sans l'ajout.
- Un ajout modifié dans le même tour redevient visible : c'est la version modifiée qui compte.
- Mesuré le 2026-12-28 par la même eval, une passe avec Haiku 5.5 : seuil atteint (4 sur 5 au moins), et un terme
  présent avant le tour reste reconnu.

## Écarté

- **Marquer l'ajout dans la tête** (« ajouté à l'instant ») : encore une explication à suivre, alors que la première n'a
  pas suffi. La ligne changerait aussi au tour suivant, et le cache avec elle.
- **Figer toute la tête pendant le tour** : une métrique approuvée ne servirait pas dans la même réponse.
- **Retirer « ni deux fois » du prompt** : la tête montrerait toujours l'ajout, et le risque de vrais doublons monterait.
