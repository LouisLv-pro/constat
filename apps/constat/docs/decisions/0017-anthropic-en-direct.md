# 0017 : Anthropic en direct, et la réflexion des tours passés n'est pas renvoyée

Date : 2026-12-13. Statut : acceptée.

## Contexte

Un modèle d'Anthropic doit pouvoir s'employer sans passer par OpenRouter. Les premières evals avec
`anthropic:claude-haiku-5-5` (2026-12-13) :

- Un tour complet marche : requêtes, support, chiffres vérifiés, 92 % de l'entrée lue en cache.
- Le second tour d'un même fil échoue sans réponse : `400 messages.1.content.0: Invalid
signature in thinking block. The block is bound to a different conversation`.

Cause : depuis Haiku 5.5, Sonnet 5.5 et Opus 5.5, un bloc de réflexion n'est valide que si le
prompt système, les outils et tous les messages qui le précèdent sont ceux de l'appel qui l'a
produit. Or la décision 0008 insère la queue du tour juste avant le dernier message de
l'utilisateur et ne la garde pas dans le fil : d'un tour à l'autre, ce qui précède un bloc
ancien change toujours. Ce n'est pas un défaut du modèle, c'est la forme du contexte.

Le projet Pi (`earendil-works/pi`) a eu la même panne (issues 10324, 10954, 9391, 11610) et
l'a réglée par le réglage `thinking.block_binding.prefix_mismatch_behavior: "drop_block"`,
sous l'en-tête bêta `thinking-binding-controls-2026-08-01` : l'API écarte elle-même les blocs
qui ne sont plus valides. Pi garde ses blocs parce que son historique ne bouge pas. Pi a aussi
vu ce réglage refusé par d'anciens modèles et quand la réflexion est coupée.

## Décision

1. **`anthropic` devient un fournisseur de constat**, à côté d'OpenRouter et de DeepSeek : clé
   `ANTHROPIC_API_KEY`, paquet `langchain-anthropic`, modèle créé par `init_chat_model` comme
   les autres. Le manifeste livré gagne `anthropic:claude-haiku-5-5`. Le modèle par défaut ne
   change pas.
2. **La réflexion des tours passés n'est pas renvoyée à un modèle `anthropic:`.** À l'envoi,
   les blocs `thinking` et `redacted_thinking` des réponses antérieures au dernier message de
   l'utilisateur sont retirés de la requête. Le fil gardé ne change pas. Les blocs du tour en
   cours restent : l'API les exige pendant une suite d'appels d'outils. Raison : chez constat
   ces blocs sont invalides par construction, les envoyer ne sert à rien.
3. **`drop_block` en plus, par modèle.** Une entrée du manifeste peut porter
   `reflexion_liee: true` : la requête reçoit alors le réglage de liaison et son en-tête bêta.
   Il couvre ce que le point 2 ne couvre pas : un préfixe qui change pendant un tour (un
   fichier du projet modifié entre deux appels, donc une tête différente). Par modèle, parce
   que des modèles le refusent.
4. **Rien ne change pour les autres fournisseurs.** Les deux mécanismes ne s'appliquent qu'à
   un identifiant `anthropic:`. Les paquets d'OpenRouter et de DeepSeek rangent la réflexion
   dans `additional_kwargs` (`reasoning_details`, `reasoning_content`), pas dans des blocs
   `thinking` : le retrait ne les toucherait pas de toute façon.

## Alternatives écartées

- **Garder la queue du tour dans le fil** (historique qui ne bouge plus, blocs toujours
  valides) : défait la décision 0008, grossit chaque fil, et la tête change quand même dès
  qu'un fichier du projet change.
- **`drop_block` seul** : une ligne, mais sous bêta, et chaque tour enverrait des blocs que
  l'API jette.
- **Retrait seul** : ne couvre pas un changement de tête pendant un tour.
- **Couper la réflexion** : refusé par l'API au-dessus de l'effort `high`, et une perte de
  qualité sans rapport avec la panne.

## Conséquences

- Une réponse faite seulement de réflexion (sans texte ni appel d'outil) devient vide après
  retrait : `langchain-anthropic` ne l'envoie pas, deux messages de l'utilisateur se suivent,
  ce que l'API accepte.
- Non vérifié : Sonnet 5.5 par OpenRouter (le modèle par défaut) a peut-être la même panne.
  L'API dit que le refus « peut ou non » survenir selon le compte. À vérifier avec une clé
  OpenRouter ; le correctif serait d'étendre le point 2 à `openrouter:anthropic/`.
- Le prix de lecture de cache de Haiku 5.5 n'est pas au manifeste (non relevé) : le coût
  affiché compte ces tokens au prix d'entrée, donc le majore.
