// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { Marque as FicheMarque } from "@/lib/projets";
import { Marque } from "./Marque";

// Spec 88 : une police de marque hors du jeu embarqué retombe sur Geist, et la rubrique Marque le
// dit en une ligne par police : « <nom> : police non disponible, Geist la remplace. »

const AVERTISSEMENT = /police non disponible, Geist la remplace/;

function fiche(fonts: FicheMarque["fonts"]): FicheMarque {
  return {
    name: "Orvane",
    isDark: false,
    colors: { primary: "#155D4B", accent: "#C98A1B", text: "#1B1F1D", background: "#FFFDF8" },
    fonts,
  };
}

function afficher(fonts: FicheMarque["fonts"]) {
  render(<Marque projet="orvane" marque={fiche(fonts)} onChange={async () => {}} />);
}

afterEach(() => {
  cleanup();
});

describe("rubrique Marque, polices", () => {
  // Bug attrapé : la marque annonce une police que le support ne montrera jamais, sans un mot.
  it("signale une police hors du jeu en une ligne qui la nomme", () => {
    afficher({ heading: "Comic Neue", body: "Inter" });

    const lignes = screen.getAllByText(AVERTISSEMENT);
    expect(lignes).toHaveLength(1);
    expect(lignes[0]?.textContent).toMatch(
      /Comic Neue\s*:\s*police non disponible, Geist la remplace/,
    );
  });

  // Bug attrapé : un avertissement pour une police pourtant embarquée (casse comprise).
  it("ne signale rien pour Fraunces et Inter", () => {
    afficher({ heading: "fraunces", body: "Inter" });

    expect(screen.queryByText(AVERTISSEMENT)).toBeNull();
  });

  // Bug attrapé : seule la police des titres contrôlée.
  it("signale chaque police hors du jeu, titres et texte", () => {
    afficher({ heading: "Comic Neue", body: "Papyrus" });

    const textes = screen.getAllByText(AVERTISSEMENT).map((e) => e.textContent ?? "");
    expect(textes).toHaveLength(2);
    expect(textes.some((t) => t.includes("Comic Neue"))).toBe(true);
    expect(textes.some((t) => t.includes("Papyrus"))).toBe(true);
  });

  // Bug attrapé : un avertissement sans police nommée (marque sans `fonts`).
  it("ne signale rien quand la marque ne nomme aucune police", () => {
    afficher(undefined);

    expect(screen.queryByText(AVERTISSEMENT)).toBeNull();
  });
});
