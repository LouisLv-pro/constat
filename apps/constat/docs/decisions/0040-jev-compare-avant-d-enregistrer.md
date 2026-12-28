# 0040 : Jev compare une note ou un événement à ceux du projet

Date : 2026-12-28. Statut : acceptée. Amende la décision 0028 (point 3 : « Jev aiguille, il ne garde
pas »).

## Contexte

Redire une information l'enregistre une seconde fois. Le code ne voit que les textes identiques. Or une reformulation
(« montants en k€ », « affiche les euros en milliers ») est un doublon, et une correction (« arrondis à la dizaine »
après « à l'unité ») laisse deux règles contraires, toutes deux relues à chaque conversation.

## Décision

1. **Le code tranche ce qui est certain** : même texte à une autre date, nom déjà pris comme synonyme.
2. **Jev juge le reste**, pour l'ajout d'une note ou d'un événement seulement, avec trois réponses et non deux :
   `autre`, `meme`, `contredit`.
3. **Jev peut arrêter une écriture**, ce que la décision 0028 excluait. En échange : le refus est toujours dit, avec le
   texte existant ; l'utilisateur peut insister, et une carte garde alors les deux.
4. **Une contradiction ne remplace rien sans carte.**
5. **Dans le doute, l'information est gardée** : un doublon se voit et s'efface, une information perdue non.
6. **Jev lit davantage** : jusqu'à 32 notes ou événements du projet, en plus du message. Jamais dans un projet sensible.
   La rubrique Confidentialité le dit.
7. **`actif` dans `langgraph.json`**, l'eval ayant atteint son seuil : 23 paires justes sur 24, aucune information perdue
   (2026-12-28, `jev-1.13.0`, une passe). Les paires sont écrites pour l'eval, pas tirées de conversations réelles.

## Écarté

- **Oui ou non seulement** : une correction ressemble à un doublon, elle serait jetée.
- **Laisser le modèle comparer** : il a déjà les notes sous les yeux et la consigne « ni deux fois », et il enregistre
  quand même.
- **Jev pour les termes** : ils ont un nom, que le code compare. Deux mots de même sens sont souvent voulus.
- **Une carte pour chaque élément proche** : un clic de plus pour confirmer qu'il n'y a rien à faire.
