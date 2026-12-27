import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Spec 09, « Markdown par blocs » : le message en cours est découpé en blocs aux lignes vides,
// hors des blocs de code ; seul le dernier bloc est rendu à nouveau à chaque morceau.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `features/chat/blocs.ts` : `decouperBlocs(texte): string[]`. Les blocs sont séparés par une
//   ou plusieurs lignes vides (aucun bloc vide) ; une ligne vide dans un bloc de code (clôture
//   ``` ou ~~~, fermée ou non) ne coupe pas ; chaque bloc garde ses retours à la ligne internes,
//   sans ligne vide de bord ; `""` donne `[]` ;
// - `features/chat/Markdown.tsx` exporte `MarkdownEnCours({ children })` : rend le texte par
//   blocs avec les mêmes règles que `Markdown` (pas d'image, lien inerte).
// Chargés à l'exécution : tant que les modules manquent, chaque test échoue, pas la compilation.

interface ModuleBlocs {
  decouperBlocs: (texte: string) => string[];
}
interface ModuleMarkdown {
  MarkdownEnCours: (props: { children: string }) => React.ReactNode;
}

const CHEMIN_BLOCS = "./blocs";
const CHEMIN_MARKDOWN = "./Markdown";

async function blocs(): Promise<ModuleBlocs> {
  return (await import(/* @vite-ignore */ CHEMIN_BLOCS)) as ModuleBlocs;
}
async function markdown(): Promise<ModuleMarkdown> {
  return (await import(/* @vite-ignore */ CHEMIN_MARKDOWN)) as ModuleMarkdown;
}

const CODE = "```sql\nSELECT 1\n\nFROM ventes\n```";

describe("decouperBlocs", () => {
  // Bug attrapé : tout le message est un seul bloc, donc rendu en entier à chaque morceau.
  it("coupe aux lignes vides", async () => {
    const { decouperBlocs } = await blocs();

    expect(decouperBlocs("Premier paragraphe.\n\nSecond paragraphe.\n\nTroisième.")).toEqual([
      "Premier paragraphe.",
      "Second paragraphe.",
      "Troisième.",
    ]);
  });

  // Bug attrapé : les lignes d'une liste ou d'un paragraphe sont séparées par un simple retour.
  it("ne coupe pas à un simple retour à la ligne", async () => {
    const { decouperBlocs } = await blocs();

    expect(decouperBlocs("- un\n- deux\n- trois")).toEqual(["- un\n- deux\n- trois"]);
  });

  // Bug attrapé : un bloc de code est coupé à sa ligne vide (deux blocs de code cassés).
  it("ne coupe pas un bloc de code à une ligne vide qu'il contient", async () => {
    const { decouperBlocs } = await blocs();

    expect(decouperBlocs(`Avant.\n\n${CODE}\n\nAprès.`)).toEqual(["Avant.", CODE, "Après."]);
  });

  // Bug attrapé : pendant le flux, la clôture n'est pas encore fermée : le code est coupé à
  // sa première ligne vide, puis le rendu saute quand la clôture arrive.
  it("garde en un bloc un code dont la clôture n'est pas encore fermée", async () => {
    const { decouperBlocs } = await blocs();

    expect(decouperBlocs("Avant.\n\n```sql\nSELECT 1\n\nFROM ventes")).toEqual([
      "Avant.",
      "```sql\nSELECT 1\n\nFROM ventes",
    ]);
  });

  // Bug attrapé : seule la clôture à trois accents graves est reconnue.
  it("reconnaît la clôture à tildes", async () => {
    const { decouperBlocs } = await blocs();
    const code = "~~~\nligne\n\nautre ligne\n~~~";

    expect(decouperBlocs(`${code}\n\nSuite.`)).toEqual([code, "Suite."]);
  });

  // Bug attrapé : après un code, le texte qui suit est avalé comme du code (clôture non fermée).
  it("reprend la coupe aux lignes vides après la clôture fermante", async () => {
    const { decouperBlocs } = await blocs();

    expect(decouperBlocs("```\na\n```\n\nb\n\nc")).toEqual(["```\na\n```", "b", "c"]);
  });

  // Bug attrapé : des blocs vides (plusieurs lignes vides, bords) deviennent des composants.
  it("ne rend aucun bloc vide", async () => {
    const { decouperBlocs } = await blocs();

    expect(decouperBlocs("\n\nA\n\n\n\nB\n\n")).toEqual(["A", "B"]);
    expect(decouperBlocs("")).toEqual([]);
    expect(decouperBlocs("\n\n")).toEqual([]);
  });

  // Bug attrapé : un morceau reçu change un bloc fini (la coupe n'est pas stable : le rendu
  // des blocs précédents se refait, ou saute).
  it("ne change pas les blocs finis quand le texte s'allonge morceau par morceau", async () => {
    const { decouperBlocs } = await blocs();
    const texte = `Intro.\n\n${CODE}\n\n- a\n- b\n\n~~~\nx\n\ny\n~~~\n\nFin.`;

    for (let coupe = 1; coupe <= texte.length; coupe++) {
      const avant = decouperBlocs(texte.slice(0, coupe));
      const apres = decouperBlocs(texte.slice(0, coupe + 1 > texte.length ? coupe : coupe + 1));
      // Tout sauf le dernier bloc d'avant se retrouve à l'identique au début d'après.
      expect(apres.slice(0, Math.max(avant.length - 1, 0))).toEqual(
        avant.slice(0, Math.max(avant.length - 1, 0)),
      );
    }
  });

  // Bug attrapé : la coupe perd du texte (un caractère visible disparaît entre deux blocs).
  it("ne perd aucun texte : les blocs rassemblés redonnent le message sans ses lignes vides de séparation", async () => {
    const { decouperBlocs } = await blocs();
    const texte = `Intro.\n\n${CODE}\n\nFin.`;

    expect(decouperBlocs(texte).join("\n\n")).toBe(texte);
  });
});

describe("MarkdownEnCours", () => {
  // Bug attrapé : la coupe par blocs casse un bloc de code : deux `<pre>`, ou du code rendu
  // comme du texte.
  it("rend un bloc de code à ligne vide comme un seul bloc de code", async () => {
    const { MarkdownEnCours } = await markdown();

    const html = renderToStaticMarkup(
      <MarkdownEnCours>{`Avant.\n\n${CODE}\n\nAprès.`}</MarkdownEnCours>,
    );

    expect(html.match(/<pre/g)).toHaveLength(1);
    expect(html).toContain("SELECT 1");
    expect(html).toContain("FROM ventes");
    expect(html).toContain("Avant.");
    expect(html).toContain("Après.");
  });

  // Bug attrapé : le rendu par blocs oublie les règles de sécurité du composant `Markdown`
  // (image qui déclenche une requête, lien cliquable écrit par le modèle).
  it("garde les règles de `Markdown` : pas d'image, lien inerte", async () => {
    const { MarkdownEnCours } = await markdown();

    const html = renderToStaticMarkup(
      <MarkdownEnCours>
        {"![x](https://exemple.test/a.png)\n\nVoir [le rapport](https://exemple.test/r)."}
      </MarkdownEnCours>,
    );

    expect(html).not.toContain("<img");
    expect(html).not.toContain("<a");
    expect(html).not.toContain("href");
    expect(html.replace(/<[^>]+>/g, "")).toContain("le rapport (https://exemple.test/r)");
  });

  // Bug attrapé : un message vide fait lever le rendu.
  it("rend un message vide sans erreur", async () => {
    const { MarkdownEnCours } = await markdown();

    expect(() => renderToStaticMarkup(<MarkdownEnCours>{""}</MarkdownEnCours>)).not.toThrow();
  });
});
