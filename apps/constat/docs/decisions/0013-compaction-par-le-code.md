# 0013 : La compaction d'un fil se fait par le code, le résumé par modèle reste une option

Date : 2026-11-14. Statut : acceptée. Amende la spec 04 (qui écarte le résumé automatique) et la
spec 07, section E (budget).

## Contexte

Aujourd'hui un fil n'est jamais allégé. Chaque appel renvoie tout l'historique, aperçus de
requêtes compris (4000 caractères chacun au plus). La seule borne est un budget de 300 000
tokens cumulés par fil (`BUDGET_TOKENS_PAR_FIL`) : atteint, le fil répond une phrase fixe et
s'arrête. Par calcul (4 caractères par token, contexte d'environ 28 000 tokens), il tombe vers
18 appels au modèle, bien avant que la fenêtre du modèle soit pleine.

Deux choses changent avec le lot 3 :

- le cache de prompt (spec 23) : un token relu coûte dix à cinquante fois moins. Compter chaque
  token relu pour un rend le budget cumulé beaucoup trop court pour ce qu'il coûte vraiment ;
- le budget en coût (spec 33), qui mesure la vraie dépense.

Un fil pourra donc durer plus longtemps. La taille du contexte d'un appel devient alors la
limite réelle, et avec elle la justesse : sur des fils longs, 52 à 69 % des échecs d'agents
d'analyse viennent d'un état ancien mal réutilisé (LongDS-Bench, arXiv 2605.30434, résumé
seulement), et la justesse baisse avec la longueur du contexte.

Ce que les autres font, lu le 2026-11-14 :

- Anthropic : l'effacement des anciens résultats d'outils est la forme la plus légère de
  compaction et ne coûte aucun appel ; dans un cookbook, un résumé par modèle a perdu 3 valeurs
  fines sur 3.
- Une étude sur des agents de code (arXiv 2508.21433) : masquer les anciens résultats baisse le
  coût de moitié, sans perte nette de réussite ; le résumé par modèle allonge les trajectoires
  de 15 %.
- deepseek-harness : élagage par le code, déclenché seulement au seuil de compaction.
- Pi, à l'origine : aucune compaction, par choix.

Le principe de constat pèse plus lourd que ces mesures : aucun chiffre sans analyse. Un résumé
écrit par un modèle réécrit des nombres, et ces nombres ne sont plus rattachés à rien.

## Décision

1. **La compaction d'un fil est faite par le code, en trois moyens**, du plus léger au plus
   lourd : l'élagage des aperçus anciens, le relais vers un fil neuf, et l'arrêt.
2. **L'élagage** remplace un ancien résultat d'outil par une ligne fixe écrite par le code. Il
   ne résume rien et ne perd rien : l'analyse reste sur disque, relançable par son `id`.
3. **Le relais** vers un fil neuf est écrit par le code depuis l'état du fil et les fichiers du
   projet : des faits et des identifiants, plus les demandes de l'utilisateur telles qu'il les
   a tapées. Aucun texte du modèle n'y est repris.
4. **Le budget d'un fil se compte en coût** quand un prix est connu (spec 33), et la taille du
   contexte d'un appel reçoit son propre plafond. Le budget en tokens cumulés reste le repli.
5. **Un résumé écrit par un modèle est une option, coupée par défaut**, et ne peut entrer dans
   le contexte qu'après le contrôle des chiffres : tout nombre qu'il porte doit se retrouver
   dans une analyse du fil, sinon le résumé est rejeté et le relais du code sert seul.

## Raisons

- L'élagage est gratuit, déterministe et réversible. Le contrôle des chiffres d'un support lit
  les fichiers d'analyse, pas l'historique : il n'est pas touché.
- Un relais écrit par le code ne peut pas inventer une décision ni un chiffre.
- Compter en coût aligne la borne sur ce que l'utilisateur paie, et laisse vivre un fil que le
  cache rend bon marché.
- Garder le résumé par modèle comme option contrôlée, plutôt que de le fermer, permet de le
  mesurer : si l'eval montre qu'un fil relayé par le code perd le fil de la conversation, on
  aura le moyen d'essayer autre chose sans rouvrir une décision.

## Conséquences

- L'élagage réécrit le passé du fil : le cache de prompt est perdu une fois, à partir du premier
  message élagué. Il se fait donc par paliers, en début de tour seulement, jamais au milieu.
- Le modèle ne voit plus les valeurs d'un ancien aperçu. S'il en a besoin, il relance la
  requête. Le risque qu'il cite un nombre de mémoire est couvert par le contrôle des chiffres de
  la conversation (spec 40) et mesuré par une eval.
- L'état du fil garde les messages d'origine : l'élagage se fait à l'envoi, pas dans l'état.
  L'interface affiche toujours le fil entier.
- Revenir en arrière : couper le réglage. Aucun fichier de projet à migrer.

## Alternatives écartées

- Résumer par un modèle dès qu'un seuil est atteint : un appel de plus, des nombres sans analyse,
  et une réécriture du préfixe à chaque résumé.
- Ne rien faire et garder le seul budget cumulé : le fil s'arrête tôt, et l'utilisateur perd
  son contexte à chaque bascule.
- Élaguer à chaque appel : le cache serait perdu en permanence.
- Supprimer les anciens messages de l'état : l'interface et la reprise d'un fil les perdraient.
