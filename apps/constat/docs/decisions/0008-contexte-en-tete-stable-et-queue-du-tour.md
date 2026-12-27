# 0008 : Le contexte en tête stable et queue du tour

Date : 2026-11-14. Statut : acceptée.

## Contexte

Le bloc `<contexte_projet>` est reconstruit à chaque appel au modèle et placé en tête des
messages (specs 02, 07, 08). Ses sections suivent un ordre fixe : mémoire, glossaire, contexte
métier, analyses, relations, sources, index des skills, index des documents, puis les documents
cités (`middleware.SECTIONS`).

Constat fait dans le code le 2026-11-14 :

- la section des analyses (rang 4) précède les relations et les sources. Chaque `interroger`
  réussi écrit une analyse, donc change le milieu du premier message. Tout ce qui suit, sources
  et historique compris, sort du préfixe que les fournisseurs gardent en cache ;
- les documents cités changent à chaque tour, en fin de bloc, donc avant tout l'historique ;
- aucun point de cache n'est posé, aucun token lu en cache n'est compté.

Les fournisseurs facturent un préfixe déjà vu bien moins cher : 0,1 fois le prix d'entrée chez
Anthropic (doc lue), cache automatique par préfixe chez DeepSeek (doc lue). OpenRouter exige un
`cache_control` explicite pour les modèles d'Anthropic (doc lue). Rien de cela n'a été mesuré ici :
aucun modèle n'a tourné.

## Décision

1. Le contexte du projet est servi en trois zones.
   - **Tête** : le premier message, bloc `<contexte_projet>`. Elle ne dépend que des fichiers du
     projet, jamais de la demande ni du fil. Même projet, mêmes fichiers : même texte, à l'octet.
   - **Historique** : les messages de l'état, inchangés.
   - **Queue du tour** : un message, bloc `<contexte_tour>`, inséré juste avant le dernier message
     de l'utilisateur. Elle porte ce qui dépend du moment ou de la demande : date du jour, analyses
     déjà calculées, ce que le code reconnaît dans la demande, requêtes certifiées proches,
     documents cités. Elle est calculée une fois, au début du tour, et reste la même pour tous les
     appels du tour.
2. Dans la tête, l'ordre va de ce qui change le moins à ce qui change le plus : relations,
   sources, glossaire, métriques, index des skills, index des documents, contexte métier, mémoire.
3. La règle de coupe ne change pas de sens : au plafond, la coupe tombe sur les sources, pas sur
   les relations ni les termes. Elle se décide par section, pas par position.
4. Dans la tête, chaque section a son budget propre, et la taille d'une section ne change jamais
   le rendu d'une autre. Les relations et les sources reçoivent `MAX_SOURCES_CARACTERES`
   (12 000). Le plafond commun `MAX_CONTEXTE_CARACTERES` et les réductions croisées
   disparaissent. Une exception, posée par la spec 24 : les termes du glossaire liés à une
   colonne donnent leurs noms à la ligne de cette colonne dans les sources (« synonymes : »),
   120 caractères au plus par colonne, retirés dès le premier niveau de réduction des sources.
5. La queue du tour est gardée dans l'état (`contexte_tour`), remplacée à chaque tour. La tête
   n'est jamais dans l'état.
6. Un point de cache est posé en fin de tête quand le fournisseur l'exige. Les tokens lus en cache
   sont comptés à part.

## Raisons

- Le préfixe d'un appel devient le préfixe du suivant, dans un tour comme d'un tour à l'autre
  pour la tête.
- La queue est figée pour le tour parce qu'un point de cache posé sur un bloc qui change à chaque
  requête écrit une entrée neuve à chaque fois, au prix fort, sans jamais être relu.
- Garder la queue dans l'état est le seul moyen sûr de la rendre identique après une reprise
  (validation d'une note en mémoire). Ce qu'elle contient part déjà au modèle : l'état n'apprend
  rien de plus aux traces.
- Séparer ce qui est stable de ce que la demande choisit donne une place aux specs 24 et 30
  (valeurs reconnues, requêtes proches) sans toucher au cache.

## Conséquences

- Écart aux specs 02, 07, 08, 16, 17 et 18, qui fixent l'ordre et le plafond actuels. Une
  vingtaine de tests sont à faire évoluer, dans neuf fichiers, à refaire par recherche avant de coder :
  - **ordre des sections** : `test_le_bloc_de_contexte_donne_glossaire_puis_analyses_puis_sources`
    (`test_durcissement.py`),
    `test_le_contexte_suit_l_ordre_memoire_notes_termes_analyses_relations_sources`
    (`test_contrats.py`),
    `test_le_contexte_recu_porte_la_section_contexte_metier_entre_glossaire_et_analyses`
    (`test_evenements.py`),
    `test_les_consignes_du_skill_arrivent_dans_un_message_entre_le_contexte_et_la_demande`
    (`test_skills.py`) ;
  - **analyses hors de la tête** : `test_le_contexte_liste_les_analyses_deja_calculees`
    (`test_agent.py`),
    `test_les_analyses_deja_calculees_du_contexte_ne_citent_aucune_valeur_sensible`
    (`test_masquage.py`) ;
  - **queue dans l'état** : `test_le_contexte_du_projet_n_est_pas_enregistre_dans_l_etat`
    (`test_agent.py`) ;
  - **documents cités dans la queue** : les tests de `test_connaissances.py` et de
    `test_correctifs_revue_17.py` qui passent `documents` à `contexte_projet`
    (`test_documents_cites_est_la_derniere_section_et_commence_par_la_ligne_fixe`,
    `test_un_document_cite_est_coupe_a_max_document_caracteres`,
    `test_trois_documents_cites_tiennent_ensemble_sous_max_documents_caracteres`,
    `test_un_contexte_sature_ne_coupe_pas_les_documents_cites`,
    `test_chaque_ligne_du_corps_d_un_document_cite_est_prefixee`) ;
  - **plafond commun et réductions croisées** :
    `test_un_contexte_sature_remplace_l_index_par_une_ligne` (`test_connaissances.py`),
    `test_un_bloc_qui_deborde_ne_garde_que_les_cinq_evenements_les_plus_recents`
    (`test_correctifs_revue_17.py`), les trois `test_toutes_sections_pleines_…`
    (`test_correctifs_revue_18.py`, `test_skills.py`),
    `test_sans_source_un_bloc_trop_plein_est_coupe_sans_erreur_sous_la_limite`
    (`test_correctifs_revue_18.py`),
    `test_au_plafond_la_coupe_tombe_sur_les_sources_pas_sur_relations_ni_termes` et
    `test_le_contexte_d_un_projet_documente_tient_sous_le_plafond` (`test_contrats.py`).
- Le pire cas de la tête monte de 16 000 à 28 600 caractères (environ 7000 tokens), quand toutes
  les sections sont pleines. Un projet courant ne grossit pas. Lue en cache, la tête coûte un
  dixième de son prix ; mais un contexte long peut dégrader la justesse : à mesurer par le banc
  de la spec 32, et réglable par `CONSTAT_MAX_SOURCES_CARACTERES`.
- L'ordre des sections peut changer ce que le modèle lit le mieux : les modèles pèsent davantage
  la fin du contexte. À mesurer avec les clés, en relançant les evals des specs 02, 08, 16 et 18.
- D'un tour à l'autre, la queue du tour précédent disparaît : l'historique est réécrit une fois
  par tour. La tête reste lue en cache si le tour suit de près.
- Une note approuvée en cours de fil change la mémoire, donc la fin de la tête : le cache est
  perdu une fois, à partir de la mémoire seulement (elle est en dernier pour cela).
- Changer de modèle ou de liste d'outils en cours de fil vide le cache (agents de la spec 20).
- Revenir en arrière : remettre les sections dans un seul bloc en tête (`middleware.SECTIONS`).
  Aucun fichier de projet à migrer.

## Alternatives écartées

- Garder un seul bloc et n'en changer que l'ordre : les documents cités et la date y restent, et
  changent à chaque tour.
- Poser un point de cache sans changer l'ordre : tout est réécrit à 1,25 fois le prix à chaque
  appel, donc plus cher qu'aujourd'hui (calcul, non mesuré).
- Recalculer la queue à chaque appel : une analyse écrite pendant le tour la changerait, et le
  cache du tour serait perdu.
- Mettre la partie stable dans le prompt système : contraire au principe « les données ne sont
  jamais dans le prompt système » (spec 02).
