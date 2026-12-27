# 0014 : Le graphe `assistant` reçoit trois entrées de plus, et sa liste reste fermée

Date : 2026-12-05. Statut : acceptée. Amende la décision 0007, qui ferme la liste des assistants à
deux.

## Contexte

La décision 0007 fixe la liste des assistants dans le code : `documenter` et `marque`
(`assistant.ASSISTANTS`, un prompt, un schéma et un valideur par nom). Le lot 3 demande trois
appels au modèle de plus, hors de la conversation :

- relire un support à la demande (spec 52) ;
- tester une clé de modèle au clic (spec 33) ;
- résumer un fil au moment du relais (spec 54, option coupée par défaut, décision 0013, point 5).

Aucun ne peut aller dans le graphe `projet`, qui reste sans modèle (décision 0002). Aucun n'est
un outil de la conversation : le contexte fixe du graphe `agent` est au plafond.

Ce que le code livré impose aujourd'hui à toute entrée (`agent/src/constat/assistant.py`) : un
`projet` existant (étape `preparer`), un seul modèle, lié à la construction du graphe
(`make_assistant`, `config.MODEL`), l'outil fictif `proposer`, une sortie `{ etat, proposition,
rejets }`.

## Décision

1. La liste des entrées du graphe `assistant` passe de deux à cinq : `documenter`, `marque`,
   `relire`, `resumer`, `tester_cle`. Elle reste fermée et dans le code. Un nom hors liste est
   refusé sans appel au modèle, comme aujourd'hui.
2. `relire` (spec 52) est un assistant au sens de la décision 0007, sans exception : le code
   prépare, le modèle est appelé une fois, il répond par l'outil fictif `proposer`, le code
   valide contre des listes fermées (chemins du support, natures) et nomme ses rejets. Sa
   proposition est une liste de remarques. Une règle de plus : un nombre écrit dans une
   remarque est contrôlé comme un nombre de support, sinon la remarque est rejetée.
3. `resumer` (spec 54) a la même forme. Il est codé, et coupé par défaut
   (`CONSTAT_RESUME_PAR_MODELE` à 0). Ses lignes ne passent pas par une relecture champ par
   champ : après le contrôle des chiffres par le code, elles s'ajoutent au relais, sous une
   ligne fixe qui les dit proposées par le modèle. C'est le seul écart à « l'utilisateur relit
   avant », et il ne joue que si le réglage est posé (décision 0013, point 5).
4. `tester_cle` (spec 33) est une entrée du graphe, pas un assistant : il ne propose rien. Il
   s'écarte de la forme commune sur quatre points, et sur ceux-là seulement :
   - pas de `projet` : il ne lit aucune donnée d'un projet ;
   - pas d'outil `proposer` : un appel minuscule, une sortie d'un token, sans outil ;
   - le modèle appelé est le moins cher du fournisseur de la clé, créé à la demande, et non le
     modèle lié au graphe ;
   - sa sortie est un état de clé (`etat`, `teste_le`, un message court sans la clé), gardé en
     mémoire du serveur, pas une proposition.
5. Ce qui reste fermé, pour les cinq entrées :
   - la liste est dans le code. L'utilisateur n'y ajoute rien ; un agent de l'utilisateur n'est
     toujours pas un assistant ;
   - un seul appel au modèle par exécution, jamais de second appel pour corriger ;
   - pas d'outil exécuté, pas de boucle, pas de fil gardé ;
   - rien ne s'applique seul : aucune entrée n'écrit dans un projet, ne modifie un texte ni ne
     publie une version. Ce que l'utilisateur retient passe par les actions du graphe `projet`
     ou par l'édition des textes (spec 15) ;
   - aucune entrée ne part seule : `relire` et `tester_cle` au clic, `resumer` au relais et
     seulement si son réglage est posé ;
   - ce que le modèle reçoit est une donnée, dans le message, chevrons neutralisés. Une colonne
     sensible n'y figure jamais par ses valeurs.
6. Une seule écriture est admise : la ligne d'usage de la spec 33 (`usage.jsonl`, dans le
   dossier des données, hors de tout projet, sans contenu).

## Raisons

- Le graphe `assistant` est déjà le seul endroit, hors conversation, où un modèle est appelé.
  Y loger ces trois appels garde le graphe `projet` sans modèle et testable sans clé.
- `relire` et `resumer` réemploient tout ce que la décision 0007 garantit : un appel, une sortie
  typée, des rejets nommés, aucune écriture.
- Une liste fermée dans le code se relit en une ligne. Chaque entrée de plus reste une décision
  écrite, pas un réglage.
- `tester_cle` dans ce graphe plutôt que dans `projet` : il coûte un appel au modèle, et la
  règle « `projet` n'appelle jamais un modèle » ne souffre pas d'exception.

## Conséquences

- `preparer` n'exige plus un projet pour toute entrée : `tester_cle` s'en passe. Le graphe ne
  peut plus lier un seul modèle à sa construction : il le reçoit par entrée (spec 33, modèle du
  projet pour `relire`, modèle le moins cher du fournisseur pour `tester_cle`).
- Des tests de la spec 20 sont à relire (`test_assistant.py`, `test_correctifs_revue_20.py`) :
  celui qui fige la sortie du graphe à `etat`, `proposition` et `rejets`, et ceux qui comparent
  l'arbre du dossier des données avant et après (la ligne d'usage s'y ajoute).
- Dans un projet sensible (spec 34), le modèle de `relire` et de `resumer` doit être local,
  comme pour tout assistant.
- Rien n'est prouvé tant qu'un modèle n'a pas tourné : l'utilité de `relire` et de `resumer` se
  juge par leurs evals, avec les clés.
- Revenir en arrière : retirer un nom de la liste. Aucun fichier de projet à migrer.

## Alternatives écartées

- `tester_cle` dans le graphe `projet` : casse la décision 0002.
- Un quatrième graphe pour le test des clés : un point d'entrée de plus à déclarer et à servir,
  pour un appel d'un token.
- `relire` comme outil de la conversation : grossit le contexte fixe, et le modèle jugerait son
  propre texte dans le même fil.
- Une relecture d'office à chaque support : 32 % de tokens et 72 % de latence en plus pour 6 %
  de justesse (mesure d'Anthropic citée par la spec 52). À la demande seulement.
- Une liste d'assistants ouverte à l'utilisateur : un prompt libre hors de la conversation,
  sans les gardes du graphe `agent`. Les agents de l'utilisateur restent des réglages de la
  conversation.
