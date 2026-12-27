// @vitest-environment jsdom
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { nettoyer, preparerDom } from "@/features/projets/harnaisBarre";
import type { Graphique } from "@/features/visionneuse/types";
import type { VignetteLue } from "@/lib/projets";
import {
  chiffre,
  fauxAgent,
  mesurer,
  PERIODE,
  tableau,
  vignette,
  VILLE,
  type Demande,
} from "./harnaisTableaux";
import { TableauDeBord } from "./TableauDeBord";

// Spec 112, critères « Interface » : le panneau d'un tableau de bord. Seul l'agent est faux.

let demandes: Demande[] = [];
const derniere = () => demandes[demandes.length - 1] as Demande;
const corriger = vi.fn<(demande: string) => void>();
let rang = 0;

/** Un tableau neuf par test : les choix gardés en mémoire ne passent pas de l'un à l'autre. */
function monter(champs: { version?: number; donnees?: string | null; tableau?: string } = {}) {
  const id = champs.tableau ?? `t${(rang += 1)}`;
  const element = (suivants: typeof champs = {}) => {
    const { version = 1, donnees = "d1" } = { ...champs, ...suivants };
    return (
      <TooltipProvider>
        <TableauDeBord
          projet="ventes"
          tableau={id}
          titre="Ventes"
          version={version}
          donnees={donnees}
          agrandi={false}
          onAgrandir={() => {}}
          onFermer={() => {}}
          onCorriger={corriger}
        />
      </TooltipProvider>
    );
  };
  const { rerender, unmount } = render(element());
  return { id, unmount, changer: (suivants: typeof champs) => rerender(element(suivants)) };
}

const carte = (titre: string) => screen.getByRole("figure", { name: titre });
const onglet = (titre: string) => screen.getByRole("tab", { name: titre });
const attenue = () => screen.getByRole("figure", { name: "CA" }).closest("[aria-busy]");
const ouvrirVille = () => userEvent.click(screen.getByRole("button", { name: /^Ville/ }));
const cocher = async (ville: string) =>
  userEvent.click(await screen.findByRole("option", { name: new RegExp(`^${ville}`) }));

beforeEach(() => {
  preparerDom();
  mesurer(1200);
  corriger.mockReset();
  demandes = fauxAgent();
});
afterEach(() => {
  nettoyer();
  vi.unstubAllGlobals();
});

describe("recalcul", () => {
  // Bug attrapé : l'écran se vide à chaque clic, ou garde l'air à jour avec les chiffres d'avant.
  it("garde l'ancien dessin, marqué en attente, jusqu'au nouveau", async () => {
    monter();
    await derniere().repondre(
      tableau({ vignettes: [vignette("CA", { graphique: chiffre(100) })] }),
    );
    expect(attenue()?.getAttribute("aria-busy")).toBe("false");

    await ouvrirVille();
    await cocher("Lyon");

    expect(derniere().filtres).toEqual({ f1: { valeurs: ["Lyon"] } });
    expect(carte("CA").textContent).toContain("100");
    expect(attenue()?.getAttribute("aria-busy")).toBe("true");

    await derniere().repondre(tableau({ vignettes: [vignette("CA", { graphique: chiffre(42) })] }));

    expect(carte("CA").textContent).toContain("42");
    expect(attenue()?.getAttribute("aria-busy")).toBe("false");
  });

  // Bug attrapé : la réponse lente du premier choix écrase celle du second, déjà affichée.
  it("affiche le dernier de deux choix rapides, dans n'importe quel ordre d'arrivée", async () => {
    monter();
    await derniere().repondre(tableau());
    await ouvrirVille();
    await cocher("Lyon");
    await cocher("Paris");
    const [premier, second] = demandes.slice(-2) as [Demande, Demande];
    expect(second.filtres).toEqual({ f1: { valeurs: ["Lyon", "Paris"] } });

    await second.repondre(tableau({ vignettes: [vignette("CA", { graphique: chiffre(22) })] }));
    await premier.repondre(tableau({ vignettes: [vignette("CA", { graphique: chiffre(11) })] }));

    expect(carte("CA").textContent).toContain("22");
  });

  // Bug attrapé : un recalcul refusé laisse croire que les chiffres suivent le nouveau filtre.
  it("dit qu'un recalcul a échoué, garde les chiffres d'avant et se relance", async () => {
    monter();
    await derniere().repondre(
      tableau({ vignettes: [vignette("CA", { graphique: chiffre(100) })] }),
    );
    await userEvent.click(onglet("Produits"));
    await derniere().refuser("Lecture impossible.");

    expect(screen.getByRole("alert").textContent).toContain("Lecture impossible.");
    expect(carte("CA").textContent).toContain("100");

    const avant = demandes.length;
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(demandes).toHaveLength(avant + 1);
    expect(derniere().onglet).toBe("o2");
    await derniere().repondre(tableau({ onglet: "o2" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  // Bug attrapé : « Réessayer » et « Revenir au départ » s'en vont sous le clic, et le clavier repart du
  // haut de la page.
  it("garde l'erreur et le focus pendant la relecture, puis rend le focus au panneau", async () => {
    monter();
    await derniere().repondre(tableau());
    await userEvent.click(onglet("Produits"));
    await derniere().refuser("Lecture impossible.");

    for (const nom of ["Réessayer", "Revenir au départ"]) {
      const bouton = screen.getByRole("button", { name: nom });
      await userEvent.click(bouton);
      expect(screen.getByRole("alert").textContent).toContain("Lecture impossible.");
      expect(document.activeElement).toBe(bouton);
      if (nom === "Réessayer") await derniere().refuser("Lecture impossible.");
    }
    await derniere().repondre(tableau());

    expect(screen.queryByRole("alert")).toBeNull();
    const cadre = screen.getByRole("complementary", { name: "Tableau de bord" });
    expect(cadre.contains(document.activeElement)).toBe(true);
  });

  // Bugs attrapés : un dépôt laisse les vieux chiffres ; ou il rend le premier onglet, sans filtre.
  it("relit après un dépôt ou une nouvelle version, avec l'onglet et les filtres", async () => {
    const { changer } = monter();
    await derniere().repondre(tableau());
    await userEvent.click(onglet("Produits"));
    await derniere().repondre(tableau({ onglet: "o2" }));
    await ouvrirVille();
    await cocher("Lyon");
    await derniere().repondre(tableau({ onglet: "o2" }));
    const choix = { onglet: "o2", filtres: { f1: { valeurs: ["Lyon"] } } };

    let avant = demandes.length;
    changer({ donnees: "d1" });
    expect(demandes).toHaveLength(avant);

    changer({ donnees: "d2" });
    expect(demandes).toHaveLength(avant + 1);
    expect(derniere()).toMatchObject(choix);

    avant = demandes.length;
    changer({ donnees: "d2", version: 2 });
    expect(demandes).toHaveLength(avant + 1);
    expect(derniere()).toMatchObject(choix);
  });
});

describe("choix gardés", () => {
  // Bugs attrapés : fermer le panneau perd la sélection ; ou elle est écrite sur le poste, alors que
  // ce sont des valeurs des données.
  it("survivent à la fermeture, en mémoire seulement", async () => {
    const { id, unmount } = monter();
    await derniere().repondre(tableau());
    await ouvrirVille();
    await cocher("Lyon");
    const { filtres } = derniere();
    unmount();

    monter({ tableau: id });

    expect(derniere().filtres).toEqual(filtres);
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain(
      "Lyon",
    );
  });

  // Bug attrapé : « Réinitialiser » envoie des listes vides, qui valent « tout », au lieu de rendre
  // les filtres de départ choisis par l'agent.
  it("« Réinitialiser » n'envoie plus aucun filtre", async () => {
    monter();
    await derniere().repondre(tableau());
    await ouvrirVille();
    await cocher("Lyon");
    await userEvent.keyboard("{Escape}");

    await userEvent.click(screen.getByRole("button", { name: "Réinitialiser" }));

    expect(derniere().filtres).toBeUndefined();
  });

  // Bug attrapé : le seul filtre touché vient d'être désactivé (colonne devenue sensible), et
  // « Réinitialiser » s'offre encore, sans rien pouvoir changer.
  it("« Réinitialiser » ne compte pas un filtre désactivé", async () => {
    const { changer } = monter();
    await derniere().repondre(tableau());
    await ouvrirVille();
    await cocher("Lyon");
    await userEvent.keyboard("{Escape}");
    await derniere().repondre(tableau());
    const reinitialiser = screen.getByRole("button", { name: "Réinitialiser" });
    expect(reinitialiser.getAttribute("aria-disabled")).toBe("false");

    changer({ donnees: "d2" });
    const raison = "La colonne « ville » est devenue sensible.";
    const filtres = [{ ...VILLE, actif: false, raison, options: [] } as typeof VILLE, PERIODE];
    await derniere().repondre(tableau({ filtres }));

    expect(reinitialiser.getAttribute("aria-disabled")).toBe("true");
  });

  // Bug attrapé : un choix gardé que l'agent refuse (le filtre a changé de genre entre deux versions)
  // ferme le tableau pour de bon : « Réessayer » le redemande tel quel.
  it("un choix que l'agent refuse se quitte", async () => {
    const { id, unmount } = monter();
    await derniere().repondre(tableau());
    await ouvrirVille();
    await cocher("Lyon");
    unmount();
    monter({ tableau: id });
    await derniere().refuser("Choix mal formé pour le filtre Ville.");

    await userEvent.click(screen.getByRole("button", { name: "Revenir au départ" }));

    expect(derniere().filtres).toBeUndefined();
  });

  // Bug attrapé : aucun onglet marqué, ou l'ancien, quand une version retire celui qui est ouvert.
  it("un onglet retiré par une version laisse la place à celui que l'agent rend", async () => {
    const { changer } = monter();
    await derniere().repondre(tableau());
    await userEvent.click(onglet("Produits"));
    changer({ version: 2 });
    const [ensemble] = tableau().onglets;
    const clients = { id: "o3", titre: "Clients", grille: "equilibree" };
    await derniere().repondre(tableau({ onglets: [ensemble!, clients], onglet: "o1" }));

    expect(onglet("Vue d'ensemble").getAttribute("aria-selected")).toBe("true");
  });
});

describe("vignettes", () => {
  const CASSE = { ...chiffre(1), donnees: null } as unknown as Graphique;
  const erreur = (texte: string, demande: string | null): Partial<VignetteLue> => ({
    etat: "erreur",
    graphique: null,
    lignes: [],
    erreur: { code: "colonne", texte, demande },
  });

  // Bug attrapé : une colonne retirée, ou une exception au dessin, emporte tout le tableau.
  it("en erreur, elles laissent les autres s'afficher", async () => {
    // React écrit l'exception attendue dans la console.
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { changer } = monter();
    await derniere().repondre(
      tableau({
        vignettes: [
          vignette("Rayons", erreur("La colonne « rayon » a disparu.", "Corrige « Rayons ».")),
          vignette("Cassée", { graphique: CASSE }),
          vignette("CA", { graphique: chiffre(100) }),
        ],
      }),
    );

    expect(carte("CA").textContent).toContain("100");
    expect(carte("Rayons").textContent).toContain("La colonne « rayon » a disparu.");
    expect(within(carte("Cassée")).getByRole("alert")).toBeTruthy();

    // La donnée redevient lisible : la garde se relève.
    changer({ donnees: "d2" });
    await derniere().repondre(
      tableau({ vignettes: [vignette("Cassée", { graphique: chiffre(7) }), vignette("CA")] }),
    );
    expect(carte("Cassée").textContent).toContain("7");
    vi.mocked(console.error).mockRestore();
  });

  // Bug attrapé : le bouton envoie une phrase fabriquée par l'interface, ou reste là quand l'agent n'y
  // peut rien (source supprimée).
  it("« Demander la correction » rend le message de l'agent, quand il y en a un", async () => {
    monter();
    await derniere().repondre(
      tableau({
        vignettes: [
          vignette("Rayons", erreur("Colonne disparue.", "Corrige « Rayons ».")),
          vignette("Clients", erreur("La source « clients » est archivée.", null)),
        ],
      }),
    );
    expect(within(carte("Clients")).queryByRole("button", { name: /correction/ })).toBeNull();

    await userEvent.click(within(carte("Rayons")).getByRole("button", { name: /correction/ }));

    expect(corriger).toHaveBeenCalledExactlyOnceWith("Corrige « Rayons ».");
  });

  // Bug attrapé : une sélection sans ligne passe pour une panne, ou une vignette hors du filtre pour
  // une vignette filtrée.
  it("disent qu'un filtre ne donne rien, ou ne les touche pas", async () => {
    monter();
    const vide: Partial<VignetteLue> = { etat: "vide", graphique: null, lignes: [] };
    const mention = { code: "hors_filtre", texte: "Ne suit pas le filtre Ville" };
    await derniere().repondre(
      tableau({
        vignettes: [vignette("Retours", vide), vignette("Total", { mentions: [mention] })],
      }),
    );

    expect(carte("Retours").textContent).toContain("Aucune donnée pour ces filtres");
    expect(carte("Total").textContent).toContain(mention.texte);
  });
});

describe("Échap, tableau agrandi", () => {
  // Bugs attrapés : après un clic dans le vide, Échap ne rend plus la conversation ; ou il réduit le
  // tableau en même temps qu'il ferme un menu, un filtre ou « Voir le calcul ».
  it("ferme d'abord ce qui est ouvert, puis réduit où que soit le focus", async () => {
    const onAgrandir = vi.fn();
    render(
      <TooltipProvider>
        <TableauDeBord
          projet="ventes"
          tableau={`t${(rang += 1)}`}
          titre="Ventes"
          version={1}
          donnees="d1"
          agrandi
          onAgrandir={onAgrandir}
          onFermer={() => {}}
          onCorriger={corriger}
        />
      </TooltipProvider>,
    );
    await derniere().repondre(tableau());

    const actions = () => userEvent.click(screen.getByRole("button", { name: "Actions : CA" }));
    await ouvrirVille();
    await screen.findByRole("dialog", { name: "Filtre Ville" });
    await userEvent.keyboard("{Escape}");
    await actions();
    await screen.findByRole("menu");
    await userEvent.keyboard("{Escape}");
    await actions();
    await userEvent.click(await screen.findByRole("menuitem", { name: "Voir le calcul" }));
    await screen.findByRole("dialog", { name: "CA" });
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onAgrandir).not.toHaveBeenCalled();

    (document.activeElement as HTMLElement).blur();
    expect(document.activeElement).toBe(document.body);
    await userEvent.keyboard("{Escape}");
    expect(onAgrandir).toHaveBeenCalledExactlyOnceWith(false);
  });
});

describe("onglets et filtres au clavier", () => {
  // Bug attrapé : des onglets en `button` seuls, que les flèches ne parcourent pas.
  it("les flèches changent d'onglet, l'ancien contenu reste", async () => {
    monter();
    await derniere().repondre(tableau());
    await userEvent.click(onglet("Vue d'ensemble"));

    await userEvent.keyboard("{ArrowRight}");

    expect(document.activeElement).toBe(onglet("Produits"));
    expect(onglet("Produits").getAttribute("aria-selected")).toBe("true");
    expect(derniere().onglet).toBe("o2");
    expect(within(screen.getByRole("tabpanel")).getByRole("figure", { name: "CA" })).toBeTruthy();
  });

  it("un tableau d'un seul onglet n'a pas de barre d'onglets", async () => {
    monter();
    await derniere().repondre(tableau({ onglets: tableau().onglets.slice(0, 1) }));

    expect(carte("CA")).toBeTruthy();
    expect(screen.queryByRole("tablist")).toBeNull();
  });

  // Bug attrapé : la liste ne s'ouvre ou ne se coche qu'à la souris, ou « nimes » ne trouve pas Nîmes.
  it("un filtre s'ouvre, se cherche et se coche sans souris", async () => {
    monter();
    await derniere().repondre(tableau());
    screen.getByRole("button", { name: /^Ville/ }).focus();

    await userEvent.keyboard("{Enter}");
    await userEvent.keyboard("nimes");
    expect(screen.getAllByRole("option")).toHaveLength(1);
    await userEvent.keyboard("{Enter}");

    expect(derniere().filtres).toEqual({ f1: { valeurs: ["Nîmes"] } });
    expect(screen.getByRole("option", { name: /^Nîmes/ }).getAttribute("aria-checked")).toBe(
      "true",
    );
    await userEvent.keyboard("{Escape}");
    expect(document.activeElement?.textContent).toBe("Ville : Nîmes");
  });

  // Bug attrapé : `cmdk` remplace nos `aria-label` ; la liste s'annonce « Suggestions » et le champ de
  // recherche porte le nom du filtre.
  it("la liste d'un filtre et sa recherche s'annoncent par leur nom", async () => {
    monter();
    await derniere().repondre(tableau());
    await ouvrirVille();

    expect(await screen.findByRole("listbox", { name: "Ville" })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Chercher dans Ville" })).toBeTruthy();
  });

  // Bug attrapé : la période calculée par l'interface depuis aujourd'hui, au lieu de partir par son nom.
  it("un préréglage de période part par son nom", async () => {
    monter();
    await derniere().repondre(tableau());
    await userEvent.click(screen.getByRole("button", { name: "Période : 12 derniers mois" }));

    await userEvent.click(screen.getByRole("button", { name: "3 derniers mois" }));

    expect(derniere().filtres).toEqual({ f2: { periode: "3_mois" } });
    expect(screen.getByRole("button", { name: "Période : 3 derniers mois" })).toBeTruthy();
  });

  // Bugs attrapés : une plage décalée d'un jour par le fuseau ; un calendrier ouvert sur aujourd'hui,
  // loin des données.
  it("deux dates choisies sur le calendrier partent telles quelles", async () => {
    monter();
    await derniere().repondre(tableau());
    await userEvent.click(screen.getByRole("button", { name: /^Période/ }));

    await userEvent.click(await screen.findByRole("button", { name: /mardi 3 novembre/ }));
    await userEvent.click(screen.getByRole("button", { name: /mardi 17 novembre/ }));
    await userEvent.click(screen.getByRole("button", { name: "Appliquer" }));

    expect(derniere().filtres).toEqual({ f2: { debut: "2026-11-03", fin: "2026-11-17" } });
  });

  // Bug attrapé : un filtre qui ne filtre plus reste ouvrable, ou se grise sans dire pourquoi.
  it("un filtre désactivé ne s'ouvre pas et dit pourquoi ; une valeur retirée se signale", async () => {
    monter();
    const raison = "La colonne « ville » a disparu.";
    await derniere().repondre(
      tableau({
        filtres: [
          { ...VILLE, actif: false, raison, options: [] } as typeof VILLE,
          { ...VILLE, id: "f3", libelle: "Canal", retirees: 2 } as typeof VILLE,
          PERIODE,
        ],
      }),
    );

    const bouton = screen.getByRole("button", { name: "Ville" }) as HTMLButtonElement;
    expect(bouton.disabled).toBe(true);
    const description = document.getElementById(bouton.getAttribute("aria-describedby") ?? "");
    expect(description?.textContent).toContain(raison);
    expect(screen.getByText(/^Filtre Canal : 2 valeurs/)).toBeTruthy();
  });
});
