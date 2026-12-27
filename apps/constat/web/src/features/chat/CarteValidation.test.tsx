import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CarteValidation, type Validation } from "./Validation";

// Spec 22 : à l'ouverture, le focus va sur la carte, pas sur « Enregistrer ». Sans DOM de test, on
// lit le rendu statique : React y écrit `autofocus` pour l'élément qui prend le focus au montage.

const memoire: Validation = {
  demandes: [{ nom: "memoriser", args: { note: "Chiffres en k€" } }],
  permises: ["approve", "reject"],
};

const action: Validation = {
  demandes: [{ nom: "supprimer", args: { id: "x" } }],
  permises: ["approve", "reject"],
};

function boutons(html: string): string[] {
  return html.match(/<button\b[\s\S]*?<\/button>/g) ?? [];
}

function bouton(html: string, libelle: string): string {
  const trouve = boutons(html).find((b) => b.replace(/<[^>]+>/g, "").trim() === libelle);
  if (!trouve) throw new Error(`Bouton « ${libelle} » absent du rendu : ${html}`);
  return trouve;
}

const rendre = (validation: Validation) =>
  renderToStaticMarkup(<CarteValidation validation={validation} onDecider={async () => {}} />);

describe("CarteValidation", () => {
  it("ne donne pas le focus au bouton « Enregistrer » à l'ouverture", () => {
    expect(bouton(rendre(memoire), "Enregistrer")).not.toContain("autofocus");
  });

  it("ne donne le focus à aucun bouton à l'ouverture, « Approuver » compris", () => {
    for (const html of [rendre(memoire), rendre(action)]) {
      for (const b of boutons(html)) expect(b).not.toContain("autofocus");
    }
  });

  // Preuve indirecte : un élément autre qu'un bouton ne reçoit le focus que s'il a un `tabindex`.
  it("rend la carte focalisable pour qu'elle reçoive le focus à l'ouverture", () => {
    const html = rendre(memoire);

    expect(html).toMatch(/<(?!button\b)[a-z]+\b[^>]*\btabindex="-?\d+"/);
  });
});
