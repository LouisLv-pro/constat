---
name: bilan
description: "Bilan d'une mesure sur une période : son niveau, son évolution, une conclusion."
---

Fais le bilan de la mesure demandée sur la période demandée (par défaut : le chiffre d'affaires, le dernier mois des données).

1. Interroge d'abord. Chaque requête filtre la période demandée dans son `WHERE` (par exemple `mois = '2026-03'`). Calcule aussi la même mesure sur la période précédente, de même durée, pour l'évolution.
2. Puis compose un support d'au moins deux diapositives :
   - le niveau de la mesure sur la période, au besoin détaillé par l'axe le plus parlant (ville, produit, canal) ;
   - son évolution par rapport à la période précédente (écart et part calculés par une requête, jamais de tête).
3. Termine par une conclusion : deux ou trois points, chacun appuyé sur une analyse du support.

Si la période demandée n'est pas dans les données, dis-le et cite les périodes disponibles au lieu de composer.
