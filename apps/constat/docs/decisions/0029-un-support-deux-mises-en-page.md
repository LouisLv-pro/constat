# 0029 : Un support, deux mises en page

Complète la décision 0016 (point 8) et suit la 0027.

## Contexte

Un support se lit aujourd'hui seulement en diapositives. Pour envoyer un résultat à quelqu'un, il faut
un document A4, parfois d'une page. Le contexte fixe de l'agent n'a plus de place pour un second outil
ou un paramètre.

## Décision

1. **Le contenu reste unique.** Titres, commentaires, analyses, encadrés et contrôles sont ceux de
   `composer_support`. La mise en page est une propriété du support, pas un second livrable.
2. **La mise en page se lit dans la demande**, par un lexique en Python. Le modèle n'a rien à choisir.
3. **Python pagine, le web dessine.** Les pages sont calculées à la lecture et ne sont pas stockées :
   tout support déjà publié a son compte rendu.
4. **Un nombre de pages demandé est tenu.** Ce qui ne tient pas est dit, jamais retiré en silence.
5. **Le PDF reste l'impression de la page exportée** par le navigateur.

## Écarté

- **Un second outil** `composer_compte_rendu` : double les contrôles, dépasse le plafond du contexte.
- **Un paramètre `forme`** : plafond dépassé, et le modèle choisirait une forme (contraire à la 0027).
- **Laisser déborder sur une page de plus** : plus simple, mais « une page » ne voudrait rien dire.
- **Une bibliothèque de PDF** (jsPDF, WeasyPrint) ou un Chrome piloté : dépendance lourde, second
  moteur de rendu à tenir égal au premier. À revoir pour un envoi planifié sans interface.

## Conséquences

- `support.json` gagne une clé facultative ; aucune migration.
- Une formule hors du lexique donne un diaporama. L'onglet « Compte rendu » reste à un clic.
- Défaire : retirer l'onglet, le module et la clé. Les versions publiées se relisent en diaporama.
