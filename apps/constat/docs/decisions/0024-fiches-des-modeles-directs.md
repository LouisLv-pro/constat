# 0024 : Fiches livrées des modèles directs

Date : 2026-12-17. Statut : acceptée. Amende la décision 0021, point 7.

## Contexte

Les fournisseurs directs (DeepSeek, préréglages compatibles) ne rendent que des identifiants :
pas de prix, pas de niveaux de réflexion, pas de sortie maximale. Avec DeepSeek Flash, le
sélecteur « Réflexion » est caché et le coût est inconnu.

## Décision

Un fichier livré, `fiches_modeles.json`, donne prix, niveaux, fenêtre et sortie maximale des
modèles connus des fournisseurs directs, relevés à la main sur les pages officielles, avec date
et adresses. Le catalogue complète un modèle listé par son fournisseur avec sa fiche, par `id`
exact. Le manifeste de l'utilisateur l'emporte. Sans fiche : capacités inconnues, comme avant.

## Écarté

- Interroger une API de prix tierce : dépendance réseau et confiance douteuse.
- Laisser l'utilisateur tout saisir dans `modeles.json` : c'est le cas actuel, et il n'est pas
  fait.
- Calculer le prix selon l'heure (DeepSeek) : la fiche garde le prix des heures pleines,
  estimation haute.

## Conséquences

Les prix vieillissent : le fichier porte sa date de relevé, affichée dans la rubrique Modèles.
