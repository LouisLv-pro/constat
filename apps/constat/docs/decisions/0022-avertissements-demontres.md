# 0022 : Un avertissement visible est démontré ; le modèle voit tout

Date : 2026-12-15. Statut : acceptée. Amende les specs 28, 31, 38, 40 et 55 (affichage et
confiance), et la spec 29 (`_confiance`).

## Contexte

Même une analyse simple porte des avertissements de donnée non vérifiée, alors que le SQL est bon :

- Quinze contrôles environ (specs 28, 38, 31, 55, 63) écrivent dans le même canal : le bloc
  « À vérifier : » rendu au modèle, que l'interface relit dans le texte de l'outil
  (`avertissementsDeSortie`), l'étape dépliée, la suggestion « Voir l'avertissement », la fiche
  du support et son badge.
- `_confiance` passe tout le support en « À vérifier » dès qu'une seule analyse citée porte un
  avertissement, quel qu'il soit (une saisonnalité suffit).
- La plupart des contrôles devinent sur la forme du SQL ou sur le profil entier : faux positifs
  reproduits (ratio de sommes par mois, source déjà agrégée à 4 lignes par mois). Aucun seuil
  n'a de précision mesurée.
- Des codes destinés au modèle (`INTENTION_SANS_COMPOSITION : sections[0]…`) s'affichent tels
  quels à l'utilisateur.

## Décision

1. **Trois classes d'avertissement.** `demontre` : le code a mesuré le défaut sur les données
   ou le lit dans le contrat de la source (jointure qui démultiplie mesurée, somme d'une colonne
   déclarée non additive, sens inversé par segment calculé). `hypothese` : lecture du SQL ou du
   profil, sans mesure. `contexte` : une information neutre (même mois de l'an passé). Chaque
   code a une classe fixe, écrite dans un registre unique (`avertissements.py`).
2. **Deux destinataires.** Le modèle reçoit tout, comme aujourd'hui, pour corriger dans le tour.
   L'utilisateur ne voit, comme réserve, que le `demontre`, en phrase claire sans code interne ;
   le `contexte` devient une note neutre ; l'`hypothese` ne s'affiche que dans le détail du tour
   (spec 41). Les règles d'écriture d'un support (`TITRE_SUJET`, longueurs, `SECTION_LONGUE`,
   `ANALYSE_EN_DOUBLE`, `INTENTION_SANS_COMPOSITION`) sont des consignes au modèle : jamais dans
   la fiche ni le badge.
3. **Une source structurée pour l'interface.** `interroger` rend ses avertissements classés
   dans l'artefact du message d'outil ; l'interface ne lit plus le texte rendu au modèle.
4. **Deux axes de confiance.** La preuve (chaque chiffre retrouvé, spec 29) reste binaire et
   bloquante : `verifie`, `verifie_avec_citations`, `non_verifie`. La prudence se compte en
   réserves : `a_verifier` ne vient plus que d'une réserve démontrée sur une diapositive hors
   annexe, ou d'une contradiction de sens mesurée (spec 31).
5. **Un code devient visible par sa précision mesurée** (spec 75) : registre à trois modes
   (`coupe`, `ombre`, `actif`, comme les décisions de Jev, spec 42) ; un code `hypothese` ne
   passe `demontre` qu'avec une mesure, et un corpus étiqueté de requêtes saines et fautives,
   joué par pytest sans modèle, fixe sa précision.

## Écarté

- **Corriger les règles une à une** : chaque correction laisse le canal unique et le badge
  binaire ; le prochain faux positif refait le même dégât.
- **Tout masquer à l'utilisateur** : une vraie jointure qui démultiplie doit rester visible.
- **Rappeler le modèle pour qu'il corrige les nombres du chat (spec 40)** : un appel de plus par
  tour. Possible plus tard, coupé par défaut, sur décision de l'auteur.

## Conséquences

- Des tests existants des specs 28, 29, 31, 40, 55 et 63 changent (affichage, confiance,
  fiche).
- Le texte rendu au modèle ne change pas à l'étape 1 : aucune eval à rejouer pour elle.
- Les journaux (spec 32) gardent les codes ; ils gagnent la classe.
