# 0007 : Un assistant propose, dans un graphe à part, et rien ne s'applique seul

Date : 2026-11-14. Statut : acceptée.

## Contexte

Deux tâches demandent un modèle hors de la conversation : proposer libellés, descriptions et
grain d'un contrat de données ; décider des rôles d'une marque parmi des couleurs et polices
extraites. Le graphe `projet` est sans modèle (décision 0002) et doit le rester : c'est lui qui
écrit sur le disque, et il se teste sans clé.

## Décision

- Un troisième graphe, `assistant`, déclaré dans `langgraph.json`. C'est un `StateGraph` à trois
  étapes : le code prépare les données, le modèle est appelé une seule fois, le code valide la
  réponse. Pas d'outil, pas de boucle, pas de fil gardé (exécution sans fil, comme `projet`).
- Un assistant ne fait que proposer. Il n'écrit rien : sa sortie est une proposition typée, que
  l'interface montre champ par champ. Ce que l'utilisateur accepte passe par les actions
  existantes du graphe `projet` (`definir_contrat`, `composer_marque`), avec leurs contrôles.
- La réponse du modèle est un appel à un outil fictif, `proposer`, dont le schéma est celui de
  la proposition. C'est la sortie structurée par appel d'outil, la stratégie par défaut de
  LangChain 1.x (doc lue le 2026-11-14), faite à la main : `bind_tools`, puis le code valide
  les arguments (Pydantic) contre des listes fermées : une colonne proposée doit exister, une
  couleur proposée doit être un des candidats. Ce qui ne passe pas est rejeté et listé, jamais
  corrigé par un second appel.
- Ce que le modèle reçoit est une donnée, dans le message et non dans le prompt système. Une
  colonne sensible n'y figure que par son nom et son type.
- La liste des assistants est fermée et dans le code (`documenter`, `marque`). Un agent de
  l'utilisateur n'est pas un assistant : c'est un réglage de la conversation (un skill, des
  outils retirés, un modèle permis), qui ne peut que restreindre.

## Raisons

- Le graphe `projet` reste déterministe et testable sans clé ; un appel au modèle qui échoue ne
  peut pas laisser un projet à moitié écrit.
- Une proposition validée contre une liste fermée ne peut pas faire entrer un texte venu d'un
  fichier dans une écriture non relue : au pire, un libellé maladroit, montré avant d'être appliqué.
- Appel d'outil plutôt que JSON dans du texte : les deux fournisseurs (OpenRouter, DeepSeek)
  savent appeler un outil, le graphe `agent` en dépend déjà, et il n'y a pas de texte à
  fouiller pour y trouver un objet.
- Appel d'outil fait à la main plutôt que `create_agent(response_format=...)` : ce dernier
  rappelle le modèle quand la sortie est invalide. Ici, un seul appel est une garantie testée.

## Conséquences

- Un troisième graphe, sans conversation. L'interface l'appelle
  depuis `web/src/lib/projets.ts`, comme `projet`.
- Un réglage de plus : `MAX_TOKENS_ASSISTANT`. Le plafond du contexte fixe du graphe `agent`
  n'est pas touché.
- Rien n'est prouvé tant qu'un modèle n'a pas tourné : les evals sont écrites, pas lancées.
- Revenir en arrière : retirer le graphe de `langgraph.json`. Les actions du graphe `projet`
  marchent sans lui (le code préremplit, l'utilisateur saisit).

## Alternatives écartées

- Appeler le modèle dans le graphe `projet` : casse la décision 0002 et les tests sans clé.
- Un outil de plus dans le graphe `agent` (« documente cette table ») : grossit le contexte
  fixe, déjà au plafond, et applique sans relecture champ par champ.
- Sortie structurée native du fournisseur (`ProviderStrategy`, schéma JSON imposé côté
  serveur) : dépend du modèle choisi derrière OpenRouter. À reconsidérer quand les clés
  permettront de la mesurer par une eval.
- Un objet JSON écrit dans le texte de la réponse : plus fragile (texte autour, bloc de code),
  sans rien gagner.
