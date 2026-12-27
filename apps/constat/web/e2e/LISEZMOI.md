# Essais de bout en bout et bac à sable

Décision 0032, spec 103. Le vrai agent et la vraie interface, un faux modèle, des données jetables.
Jamais les ports 2024 et 1420, ni `~/.constat`, ni le trousseau du poste : une clé saisie dans le bac va dans
un trousseau en mémoire (`bac/trousseau.py`). Ni le vrai LangSmith : le faux modèle en joue un, qui n'accepte une clé
« cle-europe… » qu'en Europe.

## Piloter l'app à la main : `pnpm bac`

```bash
pnpm bac demarrer --nom essai --projet support   # vide, ventes, support ou riche ; rend les adresses
pnpm bac demander exemple-ventes "Fais un compte rendu" --nom essai
pnpm bac lire lister --nom essai
pnpm bac action renommer_projet '{"projet":"exemple-ventes","nom":"Mes ventes"}' --nom essai
pnpm bac recu --nom essai        # ce que le modèle a reçu
pnpm bac arreter --nom essai     # arrête et efface
```

Ouvrir l'adresse `web` avec `playwright-cli -s=<nom>`. L'interface du bac suit les modifications du
code. L'agent, non : relancer le bac après un changement en Python.

Le faux modèle choisit sa réponse d'après le texte du message : la liste est dans
`bac/scenarios.ts`. Pour un cas propre à un essai : `bac.modele.ajouter([...])`, ou
`pnpm bac scenarios fichier.json`.

## Écrire un essai

`pnpm e2e` lance tout ; `pnpm e2e conversation -g "arrêter"` un fichier et un titre.

- Un fichier `<domaine>.e2e.ts` par domaine. `test` et `expect` viennent de `./essai.ts`.
- Un essai suit un geste de l'utilisateur et vérifie son **effet** : l'état après `page.reload()`, le
  fichier écrit (`client.fichier`), la valeur rendue par l'agent (`client.lire`), la valeur
  dessinée. Jamais un texte statique seul.
- Il prépare ses données par `client` (rapide), et crée **son** projet (`client.exemple("…")`) : les
  essais d'un même processus partagent le bac. Il remet en place ce qui est global (réglages,
  fournisseurs, skills de tous les projets).
- Repères par rôle et nom accessible (`getByRole`), portée la plus étroite possible. Pas de
  `waitForTimeout` : attendre un effet visible, ou `expect.poll`.
- Une erreur de console ou une requête hors du bac fait échouer l'essai. Pour une panne jouée
  exprès : `test.use({ erreursAttendues: [/500/] })`.
- Un défaut connu et pas encore corrigé : l'essai écrit le bon comportement et commence par
  `test.fail(true, "raison")`. Il devient rouge le jour de la correction : retirer la ligne.
