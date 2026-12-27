// @vitest-environment jsdom
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Composition, Graphique } from "@/features/visionneuse/types";
import { JETONS } from "@/features/visionneuse/theme";
import { definirClient, type AffichageLu } from "@/lib/projets";
import { Affichage } from "./Affichage";

// Spec 109 : la carte d'un affichage. Seul le graphe `projet` est faux.

const ID = "ca-par-mois-0123456789ab";
const ENCODAGE = { categorie: "mois", valeurs: ["ca"], serie: null, unites: { ca: "€" } };
const DONNEES: Partial<Record<Composition, unknown>> = {
  courbe: { categories: ["2026-01", "2026-02"], series: [{ nom: "CA", valeurs: [10, 20] }] },
  chiffre_cle: { libelle: "CA de février", valeur: 20 },
  tableau: { colonnes: ["Mois", "CA (€)"], lignes: [["janv. 2026", "1 234,5"]], restantes: 0 },
};

function lu(composition: Composition, champs: Partial<Graphique> = {}): AffichageLu {
  return {
    id: ID,
    analyse: "ca-par-mois",
    libelle: "CA par mois, en euros",
    graphique: {
      chemin: "",
      analyse: "ca-par-mois",
      composition,
      donnees: DONNEES[composition],
      candidates: ["courbe", "chiffre_cle", "tableau"],
      choisie_par: "regle",
      encodage: ENCODAGE,
      mise_en_avant: null,
      ...champs,
    } as Graphique,
    polarite: null,
    colonnes: ["mois", "ca"],
    lignes: [["2026-01", "1234.5"]],
  };
}

interface Demande {
  action: string;
  forme?: string;
  repondre: (affichage: AffichageLu) => void;
  refuser: (erreur: string) => void;
}
let demandes: Demande[] = [];
const derniere = () => demandes[demandes.length - 1] as Demande;

beforeEach(() => {
  demandes = [];
  definirClient({
    runs: {
      wait: (_fil, _assistant, charge) =>
        new Promise((rendre) => {
          const { action, forme } = charge?.input as { action: string; forme?: string };
          demandes.push({
            action,
            forme,
            repondre: (affichage) => rendre({ ok: true, erreur: null, resultat: { affichage } }),
            refuser: (erreur) => rendre({ ok: false, erreur, resultat: null }),
          });
        }),
    },
  });
  // jsdom ne mesure rien : la colonne fait 616 px.
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private rappel: ResizeObserverCallback) {}
      observe(cible: Element) {
        const entree = { target: cible, contentRect: { width: 616, height: 0 } };
        this.rappel([entree as ResizeObserverEntry], this as unknown as ResizeObserver);
      }
      unobserve() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.hasPointerCapture ??= () => false;
});
afterEach(() => {
  cleanup();
  definirClient(undefined);
  document.documentElement.classList.remove("dark");
  vi.unstubAllGlobals();
});

function monter(champs: { forme?: Composition; lignes?: number } = {}) {
  return render(
    <Affichage
      projet="ventes"
      affichage={ID}
      analyse="ca-par-mois"
      forme={champs.forme ?? "courbe"}
      lignes={champs.lignes ?? 2}
    />,
  );
}
const carte = () => screen.getByRole("figure");
const cadre = () => carte().querySelector<HTMLElement>("[data-cadre]") as HTMLElement;
const dessin = () => carte().querySelector<HTMLElement>("[data-dessin]");
const menu = () => within(carte()).getByRole("button", { name: /^Forme/ });
const recevoir = (affichage: AffichageLu) => act(async () => derniere().repondre(affichage));
async function choisir(forme: string) {
  await userEvent.click(menu());
  await userEvent.click(await screen.findByRole("menuitemradio", { name: forme }));
}

describe("place réservée", () => {
  // Bug attrapé : la conversation saute quand les données arrivent.
  it("garde la même hauteur avant et après la lecture d'un graphique", async () => {
    monter();
    const avant = cadre().style.minHeight;
    expect(Number.parseFloat(avant)).toBeGreaterThan(200);
    expect(dessin()).toBeNull();

    await recevoir(lu("courbe"));

    expect(dessin()).not.toBeNull();
    expect(cadre().style.minHeight).toBe(avant);
  });

  // Bug attrapé : un tableau de deux lignes réserve la place d'un graphique, ou celui de deux
  // cents lignes n'est pas borné par son cadre.
  it("suit le nombre de lignes d'un tableau, jusqu'à la hauteur de son cadre", () => {
    const hauteur = (lignes: number) => {
      const { unmount } = monter({ forme: "tableau", lignes });
      const px = Number.parseFloat(cadre().style.minHeight);
      unmount();
      return px;
    };
    expect(hauteur(2)).toBeLessThan(hauteur(5));
    expect(hauteur(200)).toBe(288);
  });

  // Bug attrapé (échange réel) : une carte de chaleur de deux lignes au-dessus d'un grand vide.
  it("raccourcit une carte de chaleur de peu de lignes, et l'allonge au-delà", () => {
    const hauteur = (lignes: number) => {
      const { unmount } = monter({ forme: "carte_chaleur", lignes });
      const px = Number.parseFloat(cadre().style.minHeight);
      unmount();
      return px;
    };
    expect(hauteur(2)).toBeLessThan(180);
    expect(hauteur(20)).toBeGreaterThan(hauteur(8));
  });

  // Bug attrapé : vingt barres dans la hauteur de huit, leurs étiquettes se chevauchent ; ou la
  // place réservée d'après l'état n'est pas celle du dessin.
  it("allonge la carte avec le nombre de barres, avant comme après la lecture", async () => {
    monter({ forme: "barres", lignes: 20 });
    const avant = cadre().style.minHeight;
    const noms = Array.from({ length: 20 }, (_, i) => `Magasin ${i}`);
    const donnees = { categories: noms, series: [{ nom: "CA", valeurs: noms.map((_, i) => i) }] };

    await recevoir(lu("barres", { donnees } as Partial<Graphique>));

    // 20 px de haut par étiquette, à l'échelle logique.
    expect(Number.parseFloat(dessin()?.style.height ?? "")).toBeGreaterThan(20 * 20);
    expect(cadre().style.minHeight).toBe(avant);
  });
});

describe("dessin", () => {
  // Bug attrapé : les textes rapetissent avec la colonne, l'échelle n'est plus fixe.
  it("suit la largeur de la colonne sans changer l'échelle", async () => {
    monter();
    await recevoir(lu("courbe"));

    expect(dessin()?.style.width).toBe("800px");
    expect(dessin()?.style.transform).toBe("scale(0.77)");
  });

  // Bug attrapé : le graphique garde les couleurs claires quand l'app passe en sombre.
  it("suit un changement de thème en direct", async () => {
    monter();
    await recevoir(lu("courbe"));
    const fond = () => dessin()?.style.getPropertyValue("--color-canvas");
    expect(fond()).toBe(JETONS.clair.canvas);

    act(() => document.documentElement.classList.add("dark"));

    await waitFor(() => expect(fond()).toBe(JETONS.sombre.canvas));
  });

  // Bug attrapé : le tableau montre les données brutes, ou le CSV copie les nombres mis en forme.
  it("montre les cellules mises en forme et copie les données brutes", async () => {
    const ecrire = vi.fn(async () => undefined);
    const utilisateur = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockImplementation(ecrire);
    monter({ forme: "tableau", lignes: 1 });
    await recevoir(lu("tableau"));

    expect(screen.getByRole("columnheader", { name: "CA (€)" })).toBeTruthy();
    expect(screen.getByRole("cell", { name: "1 234,5" })).toBeTruthy();
    await utilisateur.click(screen.getByRole("button", { name: "Copier en CSV" }));

    expect(ecrire).toHaveBeenCalledWith("mois,ca\n2026-01,1234.5");
  });
});

describe("choix de la forme", () => {
  // Bugs attrapés : la carte se vide pendant l'attente ; le focus tombe sur la page.
  it("garde le dessin jusqu'au nouveau, et le focus sur le bouton", async () => {
    monter();
    await recevoir(lu("courbe"));

    await choisir("Tableau");
    expect(derniere()).toMatchObject({ action: "forme_affichage", forme: "tableau" });
    expect(dessin()).not.toBeNull();
    await recevoir(lu("tableau"));

    expect(within(carte()).getByRole("table")).toBeTruthy();
    expect(dessin()).toBeNull();
    expect(document.activeElement).toBe(menu());
    await userEvent.click(menu());
    const cochee = await screen.findByRole("menuitemradio", { checked: true });
    expect(cochee.textContent).toBe("Tableau");
  });

  // Bug attrapé : la réponse d'un premier choix, arrivée en retard, remplace le second.
  it("ignore la réponse d'un choix dépassé", async () => {
    monter();
    await recevoir(lu("courbe"));
    await choisir("Tableau");
    const depassee = derniere();
    await choisir("Chiffre clé");
    await recevoir(lu("chiffre_cle"));

    await act(async () => depassee.repondre(lu("tableau")));

    expect(within(carte()).queryByRole("table")).toBeNull();
    expect(carte().textContent).toContain("CA de février");
  });

  // Bug attrapé : un refus efface le graphique, ou ne se dit pas.
  it("dit un échec sans perdre le dessin", async () => {
    monter();
    await recevoir(lu("courbe"));
    await choisir("Tableau");

    await act(async () => derniere().refuser("Cette forme n'est pas possible."));

    expect(screen.getByRole("alert").textContent).toContain("Cette forme n'est pas possible.");
    expect(dessin()).not.toBeNull();
  });

  // Bug attrapé : un menu d'un seul choix, après le masquage de l'axe.
  it("n'a pas de menu quand une seule forme est possible", async () => {
    monter();
    await recevoir(lu("tableau", { candidates: ["tableau"] }));

    expect(within(carte()).queryByRole("button", { name: /^Forme/ })).toBeNull();
  });
});

describe("erreurs", () => {
  // Bug attrapé : une lecture en échec laisse une carte vide pour toujours.
  it("dit l'erreur de lecture à la place du dessin, et « Réessayer » relit", async () => {
    monter();
    await act(async () => derniere().refuser("Affichage illisible."));
    expect(within(cadre()).getByRole("alert").textContent).toContain("Affichage illisible.");

    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    await recevoir(lu("courbe"));

    expect(screen.queryByRole("alert")).toBeNull();
    expect(dessin()).not.toBeNull();
  });

  // Bug attrapé : des données que le dessin ne sait pas lire démontent toute la conversation.
  it("contient un dessin qui échoue, et une autre forme le remplace", async () => {
    const console_ = vi.spyOn(console, "error").mockImplementation(() => undefined);
    monter();
    await recevoir(lu("courbe", { donnees: {} as never }));
    expect(within(cadre()).getByRole("alert")).toBeTruthy();

    await choisir("Tableau");
    await recevoir(lu("tableau"));

    expect(screen.queryByRole("alert")).toBeNull();
    expect(within(carte()).getByRole("table")).toBeTruthy();
    console_.mockRestore();
  });
});
