// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Support as VoletSupport } from "@/features/support/Support";
import { definirClient, type FicheSupport } from "@/lib/projets";
import { construirePageExport } from "./export";
import type { BlocPage, Diapositive, Pagination, Support } from "./types";

// Spec 93 : le compte rendu dans le volet du support et à l'export. Python décide des blocs ; ici,
// on vérifie que chacun est dessiné, et que l'onglet, le choix des pages et l'export se suivent.

const constat = (rang: number, titre: string): Diapositive =>
  ({
    gabarit: "chiffre_heros",
    chemin: `sections[0].diapositives[${rang}]`,
    titre,
    commentaire: `Commentaire de ${titre}`,
    cle: false,
    annexe: false,
    polarite: null,
    mesure: null,
    graphiques: [],
    heros: { valeur: 10 + rang, periode: null, ecart: null, evolution_pct: null, unite: "€" },
  }) as Diapositive;

const bloc = (type: BlocPage["type"], chemin: string): BlocPage => ({
  type,
  chemin,
  largeur: 1080,
  hauteur: 200,
  lignes: { titre: 1, sous_titre: 1, commentaire: 2, points: [1, 1] },
});
const page = (...blocs: BlocPage[]) => ({
  rangees: blocs.map((b) => ({ hauteur: b.hauteur, blocs: [b] })),
});
const PREMIER = bloc("constat", "sections[0].diapositives[0]");
const SECOND = bloc("constat", "sections[0].diapositives[1]");
const ENTETE = bloc("entete", "couverture");
const SUITES = bloc("suites", "conclusion");
const UNE_PAGE: Pagination = {
  pages: [page(ENTETE, PREMIER, SUITES)],
  hors_page: [{ chemin: SECOND.chemin, titre: "Les retours baissent" }],
};
const TOUTES: Pagination = { pages: [page(ENTETE, PREMIER), page(SECOND, SUITES)], hors_page: [] };

const SUPPORT: Support = {
  format: 2,
  titre: "Bilan des ventes",
  sous_titre: "CA en euros",
  marque: null,
  diapositives: [
    { gabarit: "couverture", chemin: "couverture", periode: "janvier à juin 2026" },
    constat(0, "Le CA progresse"),
    constat(1, "Les retours baissent"),
    {
      gabarit: "conclusion",
      chemin: "conclusion",
      actions: ["Suivre le CA", "Réduire les retours"],
    },
  ],
  compte_rendu: { demandee: UNE_PAGE, une_page: UNE_PAGE, toutes: TOUTES },
};
const FICHE: FicheSupport = {
  support: "bilan",
  version: 1,
  titre: "Bilan des ventes",
  diapositives: 4,
  avertissements: [],
  confiance: "verifie",
};
const DEMANDE = { ...FICHE, mise_en_page: { forme: "compte_rendu" as const, pages: 1 }, pages: 1 };

function monter(fiche: FicheSupport, support: Support = SUPPORT) {
  definirClient({
    runs: {
      wait: async (_fil, _assistant, charge) => {
        const { action } = charge?.input as { action: string };
        const resultat =
          action === "lire_support"
            ? { support, logo: null }
            : action === "lire_textes"
              ? { textes: [] }
              : {};
        return { ok: true, erreur: null, resultat };
      },
    },
  });
  return render(volet(fiche));
}

function volet(fiche: FicheSupport, champs: Partial<Parameters<typeof VoletSupport>[0]> = {}) {
  return (
    <TooltipProvider>
      <VoletSupport
        projet="p"
        fiche={fiche}
        version={1}
        versions={1}
        onVersion={() => {}}
        onFermer={() => {}}
        onPublie={() => {}}
        onAutomatise={() => {}}
        {...champs}
      />
    </TooltipProvider>
  );
}

const onglet = (nom: string) => screen.getByRole("tab", { name: nom });
const pages = () => screen.findAllByRole("listitem", { name: /^Page \d+$/ });

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  // Le menu de Radix les demande, jsdom ne les a pas.
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.hasPointerCapture ??= () => false;
});
afterEach(() => {
  cleanup();
  definirClient(undefined);
  vi.unstubAllGlobals();
});

describe("onglet « Compte rendu » (spec 93)", () => {
  // Bug attrapé : le compte rendu demandé s'ouvre en diaporama, ou un bloc placé par Python manque.
  it("s'ouvre pour un compte rendu demandé et dessine chaque bloc", async () => {
    monter(DEMANDE);

    const [seule, ...autres] = await pages();
    expect(autres).toEqual([]);
    expect(onglet("Compte rendu").getAttribute("aria-selected")).toBe("true");
    const texte = seule?.textContent ?? "";
    for (const attendu of [
      "Bilan des ventes",
      "janvier à juin 2026",
      "Le CA progresse",
      "Commentaire de Le CA progresse",
      "Prochaines étapes",
      "Réduire les retours",
      "page 1 / 1",
    ]) {
      expect(texte).toContain(attendu);
    }
  });

  // Bug attrapé : un constat écarté de la page sans que rien ne le dise, ou sans moyen de le voir.
  it("nomme les constats hors page, et « Toutes les pages » les montre", async () => {
    monter(DEMANDE);

    expect((await screen.findByRole("note")).textContent).toContain("« Les retours baissent »");
    await userEvent.click(screen.getByRole("button", { name: "Toutes les pages" }));

    expect(screen.queryByRole("note")).toBeNull();
    const toutes = await pages();
    expect(toutes).toHaveLength(2);
    expect(within(toutes[1]!).getByText("Les retours baissent")).toBeTruthy();
  });

  // Bugs attrapés : l'onglet absent d'un diaporama déjà publié, ou ouvert d'office ; l'app qui
  // casse avec un serveur d'avant la spec.
  it("reste à un clic d'un diaporama, et disparaît si le serveur ne rend pas de pages", async () => {
    const { unmount } = monter(FICHE);
    expect(onglet("Diaporama").getAttribute("aria-selected")).toBe("true");
    await userEvent.click(onglet("Compte rendu"));
    expect(await pages()).toHaveLength(1);
    unmount();

    monter(DEMANDE, { ...SUPPORT, compte_rendu: undefined });

    await screen.findByRole("button", { name: "Présenter" });
    expect(screen.queryByRole("tab", { name: "Compte rendu" })).toBeNull();
  });

  // Bug attrapé (relecture) : ⌘⇧F muet sur un compte rendu, l'action oubliée sans rien faire.
  it("« Plein écran » ouvre d'abord le diaporama", async () => {
    const pleinEcran = vi.fn(async () => {});
    Element.prototype.requestFullscreen = pleinEcran;
    const { rerender } = monter(DEMANDE);
    await pages();
    const traitee = vi.fn();

    rerender(
      volet(DEMANDE, { actionDemandee: { action: "plein_ecran", n: 1 }, onActionTraitee: traitee }),
    );

    await waitFor(() => expect(pleinEcran).toHaveBeenCalledTimes(1));
    expect(onglet("Diaporama").getAttribute("aria-selected")).toBe("true");
    expect(traitee).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : « Exporter » propose le diaporama alors qu'on regarde le compte rendu.
  it("l'export suit l'onglet", async () => {
    monter(DEMANDE);
    await pages();

    await userEvent.click(screen.getByRole("button", { name: "Exporter" }));
    expect(screen.getByRole("menuitem", { name: "Compte rendu (HTML)" })).toBeTruthy();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(onglet("Diaporama"));
    await userEvent.click(screen.getByRole("button", { name: "Exporter" }));

    expect(screen.getByRole("menuitem", { name: "Diaporama (HTML)" })).toBeTruthy();
  });
});

describe("export d'un compte rendu (spec 93)", () => {
  // Bugs attrapés : une feuille au format d'une diapositive, une page oubliée, un script.
  it("donne une page A4 portrait par page, sans script", async () => {
    const html = await construirePageExport(SUPPORT, null, TOUTES);

    expect(html).toContain("@page{size:A4 portrait;margin:0}");
    expect(html.match(/<section class="page">/g)).toHaveLength(2);
    expect(html).toContain("Les retours baissent");
    expect(html).not.toContain("<script");
  });

  // Bug attrapé : le diaporama exporté passe lui aussi en A4.
  it("laisse le diaporama au format de ses diapositives", async () => {
    const html = await construirePageExport(SUPPORT, null);

    expect(html).toContain("@page{size:1280px 720px;margin:0}");
    expect(html).not.toContain("A4");
  });
});
