import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";

describe("Markdown", () => {
  it("ne produit aucune balise img pour une image en markdown", () => {
    const html = renderToStaticMarkup(<Markdown>{"![x](https://exemple.test/a.png)"}</Markdown>);

    expect(html).not.toContain("<img");
    expect(html).not.toContain("exemple.test/a.png");
  });

  it("ne produit aucune balise img pour une image par référence", () => {
    const html = renderToStaticMarkup(
      <Markdown>{"Voir ![logo][l].\n\n[l]: https://exemple.test/b.png"}</Markdown>,
    );

    expect(html).not.toContain("<img");
  });

  // Spec 22 : un lien écrit par le modèle n'est pas cliquable ; son texte, puis l'adresse entre
  // parenthèses, en texte simple. Le texte se compare sans balises (un `<span>` est permis).
  const texteSeul = (html: string) => html.replace(/<[^>]+>/g, "");

  it("rend un lien markdown en texte suivi de son adresse, sans élément cliquable", () => {
    const html = renderToStaticMarkup(
      <Markdown>{"Voir [le rapport](https://exemple.test/rapport) pour le détail."}</Markdown>,
    );

    expect(html).not.toContain("<a");
    expect(html).not.toContain("href");
    expect(texteSeul(html)).toContain(
      "Voir le rapport (https://exemple.test/rapport) pour le détail.",
    );
  });

  it("rend un lien par référence en texte suivi de son adresse", () => {
    const html = renderToStaticMarkup(
      <Markdown>{"Voir [le rapport][r].\n\n[r]: https://exemple.test/ref"}</Markdown>,
    );

    expect(html).not.toContain("<a");
    expect(texteSeul(html)).toContain("le rapport (https://exemple.test/ref)");
  });

  it("rend une adresse nue en texte, sans lien automatique", () => {
    const html = renderToStaticMarkup(
      <Markdown>{"Source : https://exemple.test/brut et www.exemple.test"}</Markdown>,
    );

    expect(html).not.toContain("<a");
    expect(html).toContain("https://exemple.test/brut");
    expect(html).toContain("www.exemple.test");
  });

  it("rend toujours le texte autour de l'image", () => {
    const html = renderToStaticMarkup(
      <Markdown>{"Avant ![x](https://exemple.test/a.png) après"}</Markdown>,
    );

    expect(html).toContain("Avant");
    expect(html).toContain("après");
  });
});
