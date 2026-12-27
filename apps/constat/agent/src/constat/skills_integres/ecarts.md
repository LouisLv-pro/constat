---
name: ecarts
description: "Hausses et chutes les plus fortes d'une mesure, à expliquer."
---

Trouve les hausses et les chutes les plus fortes de la mesure demandée (par défaut : le chiffre d'affaires) entre deux périodes (par défaut : les deux dernières périodes des données).

1. Interroge la mesure par segment (chaque dimension utile : ville, produit, canal) sur les deux périodes, et calcule par requête l'écart en valeur et en part pour chaque segment.
2. Classe les écarts, garde les trois plus fortes hausses et les trois plus fortes chutes.
3. Pour chacun, cherche une explication dans les données (un sous-segment qui porte l'écart) et dans le contexte métier du projet (un événement daté). Sans explication trouvée, dis-le : n'en invente pas.
4. Réponds par une liste courte, de l'écart le plus fort au plus faible.
