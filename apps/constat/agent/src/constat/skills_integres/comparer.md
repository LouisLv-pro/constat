---
name: comparer
description: "Comparaison de segments (villes, produits, canaux) sur une même mesure."
---

Compare les segments nommés dans la demande (par exemple deux villes) sur la mesure demandée (par défaut : le chiffre d'affaires).

1. Repère la colonne qui porte ces segments, puis interroge avec un `GROUP BY` sur cette colonne, filtré sur les segments demandés (`WHERE ville IN (...)`) et sur la période demandée s'il y en a une.
2. Calcule par requête l'écart entre les segments, en valeur et en part. Si les données sont datées, ajoute l'évolution de chaque segment dans le temps (`GROUP BY` sur le segment et la période).
3. Réponds en commençant par le constat (quel segment mène, de combien), puis les chiffres qui l'appuient. Ne compose un support que si l'utilisateur le demande.
