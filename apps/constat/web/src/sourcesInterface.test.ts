import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { describe, expect, it } from "vitest";

// Spec 66 (« jamais `transition: all` ») et spec 68 (infobulles) : règles vérifiées sur toutes les
// sources du front, tests exclus (ils citent ces motifs pour les interdire).
// L'analyse des attributs passe par l'AST de TypeScript : une regex se perd dans `onClick={() => …}`.

const RACINE = fileURLToPath(new URL(".", import.meta.url));

function sources(dossier: string = RACINE): string[] {
  return readdirSync(dossier, { withFileTypes: true }).flatMap((entree) => {
    const chemin = join(dossier, entree.name);
    if (entree.isDirectory()) return sources(chemin);
    if (!/\.(ts|tsx|css)$/.test(entree.name) || /\.test\.tsx?$/.test(entree.name)) return [];
    return [chemin];
  });
}

interface Balise {
  fichier: string;
  ligne: number;
  nom: string;
  attributs: Map<string, ts.JsxAttribute>;
  enfants: readonly ts.JsxChild[];
}

/** Toutes les balises JSX ouvrantes des sources `.tsx`, avec leurs attributs nommés. */
function balises(): Balise[] {
  const trouvees: Balise[] = [];
  for (const fichier of sources().filter((f) => f.endsWith(".tsx"))) {
    const texte = readFileSync(fichier, "utf8");
    const source = ts.createSourceFile(
      fichier,
      texte,
      ts.ScriptTarget.Latest,
      true,
      ts.ScriptKind.TSX,
    );
    const visiter = (noeud: ts.Node) => {
      if (ts.isJsxOpeningElement(noeud) || ts.isJsxSelfClosingElement(noeud)) {
        const attributs = new Map<string, ts.JsxAttribute>();
        for (const attribut of noeud.attributes.properties) {
          if (ts.isJsxAttribute(attribut)) attributs.set(attribut.name.getText(source), attribut);
        }
        trouvees.push({
          fichier: relative(RACINE, fichier),
          ligne: source.getLineAndCharacterOfPosition(noeud.getStart(source)).line + 1,
          nom: noeud.tagName.getText(source),
          attributs,
          enfants: ts.isJsxOpeningElement(noeud) ? noeud.parent.children : [],
        });
      }
      ts.forEachChild(noeud, visiter);
    };
    visiter(source);
  }
  return trouvees;
}

const ou = (b: Balise) => `${b.fichier}:${b.ligne} <${b.nom}>`;

/** Un bouton rendu : `<button>`, `<Button>`, un déclencheur Radix, ou tout élément `role="button"`. */
function estBouton(b: Balise): boolean {
  if (b.nom === "button" || b.nom === "Button" || /Trigger$/.test(b.nom)) return true;
  const role = b.attributs.get("role")?.initializer;
  return role !== undefined && ts.isStringLiteral(role) && role.text === "button";
}

describe("sources du front", () => {
  // Spec 66. Bug attrapé : un composant (nouveau ou ajouté par shadcn) anime toutes ses propriétés,
  // y compris la largeur ou la couleur au moindre changement d'état.
  it("ne contiennent aucune classe `transition-all`", () => {
    const fautifs = sources().flatMap((fichier) =>
      readFileSync(fichier, "utf8")
        .split("\n")
        .flatMap((ligne, i) =>
          /(^|[^\w-])transition-all\b/.test(ligne) ? [`${relative(RACINE, fichier)}:${i + 1}`] : [],
        ),
    );

    expect(fautifs).toEqual([]);
  });

  // Spec 68. Bug attrapé : un `title` oublié lors du remplacement fait apparaître la bulle du
  // système, en plus de l'infobulle au thème, et jamais au focus clavier.
  it("ne posent aucun attribut `title` sur un bouton", () => {
    const fautifs = balises()
      .filter((b) => estBouton(b) && b.attributs.has("title"))
      .map(ou);

    expect(fautifs).toEqual([]);
  });

  // Spec 68. Bug attrapé : en déplaçant le libellé dans l'infobulle, un bouton d'icône perd son
  // `aria-label` et n'a plus de nom pour un lecteur d'écran tant que l'infobulle est fermée.
  // Un texte `sr-only` dans le bouton compte comme nom (bouton « Fermer » des boîtes de shadcn).
  it("donnent à chaque bouton d'icône un nom accessible qui ne dépend pas de l'infobulle", () => {
    const estIcone = (b: Balise) => {
      const taille = b.attributs.get("size")?.initializer;
      return taille !== undefined && ts.isStringLiteral(taille) && taille.text.startsWith("icon");
    };
    const aUnNom = (b: Balise) =>
      b.attributs.has("aria-label") ||
      b.attributs.has("aria-labelledby") ||
      b.enfants.some((enfant) => /className="[^"]*\bsr-only\b/.test(enfant.getText()));
    const fautifs = balises()
      .filter((b) => b.nom === "Button" && estIcone(b) && !aUnNom(b))
      .map(ou);

    expect(balises().filter((b) => b.nom === "Button" && estIcone(b)).length).toBeGreaterThan(10);
    expect(fautifs).toEqual([]);
  });
});
