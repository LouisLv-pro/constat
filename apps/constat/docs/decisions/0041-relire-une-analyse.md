# 0041 : L'agent relit une analyse par un outil, pas par SQL

Date : 2026-12-28. Statut : acceptée. Amende les décisions 0031 (ce qui prouve un chiffre) et 0037
(plafond du contexte fixe).

## Contexte

L'agent reçoit la liste des analyses du projet et la consigne de les réutiliser. Il n'avait aucun moyen de les lire : il
essayait `SELECT * FROM "<analyse>"`, refusé à chaque fois. Une question certifiée au SQL long restait sans réponse.

## Décision

1. **Un septième outil, `relire(analyse)`.** Il lit `analyses/`, où le résultat est déjà rangé. Rien n'est recalculé si les
   sources n'ont pas changé.
2. **Une analyse relue prouve un chiffre dans ce fil.** La décision 0031 écarte « toutes les analyses du projet », qui
   prouveraient un nombre par accident. Ici l'agent en désigne une et la lit : c'est le cas « relue » que la spec 40 prévoyait.
3. **Une analyse périmée est recalculée par le code.** Sa requête complète est dans sa méta. L'agent ne la voit pas : lui dire
   de la relancer le laisserait dans la même impasse.
4. **Le masquage est celui du moment**, par `requetes.lire_analyse`, déjà utilisée par l'interface.
5. **L'empreinte de la requête relue** est gardée dans l'artefact du message, jamais la requête. `afficher` et
   `composer_tableau_de_bord` voient ainsi qu'une autre conversation a refait l'analyse autrement.
6. **Plafond du contexte fixe** : de 10 400 à 10 800 caractères, et de 11 200 à 11 600 avec la mesure compilée.

## Écarté

- **Charger les analyses comme des tables dans DuckDB.** Le modèle l'essaie tout seul, et il pourrait filtrer. Mais leurs CSV
  gardent les valeurs sensibles en clair, le masquage juge une requête sur les colonnes des sources, et une analyse tirée
  d'une analyse perdrait son lien avec ses sources : ni péremption, ni preuve.
- **Montrer le SQL certifié en entier.** Jusqu'à 4 187 caractères par requête, pour une queue du tour de 6 000. Le modèle
  devrait le recopier sans faute, et DuckDB refaire un calcul déjà fait.
- **`interroger` sans SQL, avec le seul id.** Un outil de moins, mais un outil dont un argument obligatoire devient
  facultatif, et une requête relancée pour rien.
- **Mettre les résultats dans la queue du tour.** Payés à chaque tour, utiles ou non.
- **Ouvrir `afficher` aux analyses d'autres conversations.** L'agent commenterait un graphique dont il n'a pas lu les valeurs.

## Conséquences

- Environ 100 jetons de plus en tête de chaque appel, en cache. Un appel au modèle de moins quand une analyse répond déjà.
- Une question certifiée se relit au lieu d'être relancée. Le code la relance déjà à chaque dépôt (spec 30).
- Comme `afficher`, la lecture n'attend pas les autres conversations : si l'une réécrit la même analyse au même instant, un
  aperçu peut mêler l'ancienne requête et le nouveau résultat. Le masquage par valeur s'applique quand même.
- Revenir en arrière : retirer l'outil et sa ligne du prompt. Aucune donnée n'en dépend.
