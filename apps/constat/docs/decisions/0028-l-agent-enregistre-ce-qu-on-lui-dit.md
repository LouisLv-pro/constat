# 0028 : L'agent enregistre ce qu'on lui dit

Date : 2026-12-21. Statut : acceptée. Amende les décisions 0003 (validation humaine), 0007
(documentation d'une table) et 0023 (plafond du contexte fixe).

## Contexte

L'agent n'a qu'une écriture durable, `memoriser`, et une carte de validation à chaque fois. Un
événement, une définition, une métrique ou le sens d'une colonne se saisissent à la main dans les
Paramètres. L'auteur veut que l'agent les enregistre lui-même quand il les apprend dans la
conversation.

## Décision

1. **Un outil de plus, `enregistrer(objet, contenu)`**, pour quatre objets : `evenement`, `terme`,
   `metrique`, `source`. `memoriser` reste l'outil des notes. L'outil ajoute ou modifie un élément ;
   il ne remplace jamais une liste entière et ne supprime rien.
2. **Écriture directe pour un ajout tiré de ce que dit l'utilisateur** (note, événement, terme),
   avec « Annuler ». Une carte de validation reste dans quatre cas, décidés par le code :
   modification d'un élément existant ; métrique ; documentation d'une source ; tour où un fichier
   ou un résultat d'`interroger` a été lu.
3. **Jev aiguille, il ne garde pas.** Dans la requête qu'il reçoit déjà à chaque message, deux
   questions : y a-t-il quelque chose à enregistrer (oui ou non), et où. La réponse est donnée au
   modèle dans la queue du tour. Elle n'interdit rien et ne décide pas de la carte.
4. **Une information datée est un événement** du contexte métier (spec 16), pas une note. La
   mémoire garde les préférences et les règles d'analyse.
5. **Contexte fixe.** Le plafond reste à 7000 caractères (mesuré : 6997 avec l'outil et le prompt
   proposés). Il passe à 7900 quand la mesure compilée est active (spec 50, coupée par défaut ;
   mesuré : 7808). Le plafond du prompt seul passe de 3050 à 3250.

## Raisons

- La carte réduit le risque d'un texte piégé dans un fichier, qui dicterait une note relue à
  chaque conversation. Elle se montre quand un contenu de fichier vient d'entrer dans le tour.
- Elle n'annule pas ce risque : le contexte porte à chaque appel quelques valeurs d'exemple des
  colonnes et les textes du projet. Un piège peut donc être lu sans carte. Restent la consigne du
  prompt, l'étape visible et « Annuler ». Une eval le mesure (spec 92).
- Sinon, la carte ne ferait que redemander à l'utilisateur ce qu'il vient de dire.
- Une métrique et le sens d'une colonne changent les chiffres suivants : ils se relisent avant. La
  spec 26 réserve les métriques à l'utilisateur, car celles qu'écrit un modèle sont moins justes :
  l'agent n'en enregistre une que si l'utilisateur en a décrit le calcul.
- Jev reçoit déjà chaque message : l'aiguillage ne coûte aucune requête de plus.

## Mesure de l'aiguillage (2026-12-21)

Prototype jetable : vrai Jev, vrais modèles (DeepSeek Flash et V4 Pro), outils factices, trois
tirages. Bon rangement, sur les messages qui apprennent quelque chose :

| Lot de messages                                 | Prompt d'origine | Prompt précisé | Avec Jev       |
| ----------------------------------------------- | ---------------- | -------------- | -------------- |
| 30 messages variés, dont 10 sans rien           | 110 sur 120      | non mesuré     | 119 sur 120    |
| 22 messages, surtout sur le sens des colonnes   | non mesuré       | 79 sur 108     | 96 sur 108 (1) |
| dont les 8 derniers, jamais vus pendant l'essai | non mesuré       | 25 sur 36      | 24 sur 36 (1)  |

(1) Avec le prompt précisé.

- Le gain porte sur le sens des tables et des colonnes, que le modèle seul range en définition.
  Événements, préférences et définitions sont presque toujours justes sans Jev.
- Jev seul : aucune fausse alerte sur 14 messages sans rien (0,10 au plus, contre 0,21 au moins
  pour les autres), d'où un seuil de 0,3. Destination fausse sur deux messages neufs.
- Le modèle suit Jev même quand Jev se trompe : c'est ce qui annule le gain sur le dernier lot.
- Trois fausses alertes de DeepSeek Flash, avec et sans Jev.
- Non mesuré : Claude, faute de clé OpenRouter. Le seuil est réglé sur ces mêmes messages.

## Conséquences

- La décision 0007 écartait un outil « documente cette table » dans la conversation : contexte au
  plafond, application sans relecture. Le plafond a été relevé depuis, et la documentation d'une
  source garde sa carte. L'assistant `documenter` des Paramètres ne change pas.
- La règle « un fichier a été lu » ne porte que sur le tour en cours. Un contenu lu à un tour
  précédent reste dans l'historique : risque accepté, visible et annulable.
- L'expression d'une métrique est du SQL écrit par le modèle, exécuté hors `requetes.interroger`. Elle
  passe par `metriques.definir`, déjà en service pour l'utilisateur : liste blanche de fonctions,
  puis exécution sur la même connexion verrouillée.
- Les tests qui figent « trois outils » changent (liste dans la spec 92).
- Défaire : retirer `enregistrer` et remettre la carte sur tout `memoriser`. Aucun format de fichier
  du projet ne change.

## Écarté

- **Tout en direct** : un texte caché dans un fichier pourrait entrer en mémoire sans être vu.
- **Une carte à chaque fois** : un clic pour confirmer ce qu'on vient d'écrire.
- **Jev en contrôle avant l'écriture** (« l'utilisateur a-t-il bien dit cela ? ») : écarté par
  l'auteur. Un modèle récent déforme rarement une phrase courte, et l'ajout s'annule.
- **Un outil par objet** : quatre schémas, au-dessus du plafond.
