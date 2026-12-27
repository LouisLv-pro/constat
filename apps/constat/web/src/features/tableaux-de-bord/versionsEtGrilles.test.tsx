// @vitest-environment jsdom
import { useState } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { nettoyer, preparerDom } from "@/features/projets/harnaisBarre";
import type { TableauLu, VersionTableau } from "@/lib/projets";
import { CATALOGUE_DEMO } from "./galerie/catalogue";
import { agentParAction, mesurer, tableau, vignette, type Entree } from "./harnaisTableaux";
import { TableauDeBord } from "./TableauDeBord";

// Spec 112 : « Mise en page » d'un onglet et versions d'un tableau de bord. Ces écritures passent par la
// file, qu'un tour de l'agent peut retenir : `finir` est la fin de ce tour.

const VERSIONS: VersionTableau[] = [
  { version: 1, titre: "Ventes", cree_le: "2026-12-24T09:12:00+00:00", origine: "agent" },
  { version: 2, titre: "Ventes", cree_le: "2026-12-26T14:02:00+00:00", origine: "agent" },
  { version: 3, titre: "Ventes", cree_le: "2026-12-26T15:30:00+00:00", origine: "grille" },
];
const ERREUR = { code: "colonne", texte: "La colonne a disparu.", demande: "Corrige le CA." };

let recues: Entree[] = [];
let finir: (refus?: string) => Promise<void>;
let rang = 0;
/** La version courante chez l'agent : celle qu'il rend, que le projet l'ait relue ou non. */
let ecrite = 2;

const lectures = () => recues.filter((e) => e.action === "lire_tableau_de_bord");
const envoyees = (action: string) => recues.filter((e) => e.action === action);

/** Le panneau dans son projet : relire le projet après une écriture donne la version écrite. */
function Projet({ id }: { id: string }) {
  const [version, setVersion] = useState(ecrite);
  const [ferme, setFerme] = useState(false);
  return (
    <TooltipProvider>
      <button onClick={() => setVersion((ecrite += 1))}>L'agent modifie le tableau</button>
      <button onClick={() => setFerme(false)}>Rouvrir</button>
      <p>Fiche en version {version}</p>
      {ferme ? null : (
        <TableauDeBord
          projet="ventes"
          tableau={id}
          titre="Ventes"
          version={version}
          donnees="d1"
          agrandi={false}
          onFermer={() => setFerme(true)}
          onCorriger={() => {}}
          onChange={async () => setVersion(ecrite)}
        />
      )}
    </TooltipProvider>
  );
}

async function ouvrir(champs: Partial<TableauLu> = {}) {
  const ecrire = () =>
    new Promise((rendre, refuser) => {
      finir = (refus) =>
        act(async () => (refus ? refuser(new Error(refus)) : rendre({ version: (ecrite += 1) })));
    });
  recues = agentParAction({
    lire_tableau_de_bord: ({ onglet, version }) => ({
      tableau_de_bord: tableau({
        onglet: (onglet as string) ?? "o1",
        version: (version as number) ?? ecrite,
        ...champs,
      }),
    }),
    lire_trames: () => CATALOGUE_DEMO,
    versions_tableau_de_bord: () => VERSIONS.filter((v) => v.version <= ecrite),
    grille_tableau_de_bord: ecrire,
    retablir_tableau_de_bord: ecrire,
  });
  // Un tableau neuf par test : les choix gardés en mémoire ne passent pas de l'un à l'autre.
  render(<Projet id={`vg${(rang += 1)}`} />);
  await screen.findByRole("figure", { name: "CA" });
}

const boutonGrille = () => screen.getByRole("button", { name: /^Mise en page/ });
const boutonVersions = () => screen.getByRole("button", { name: /^Versions du tableau de bord/ });
async function choisirDansLeMenu(bouton: HTMLElement, nom: RegExp) {
  await userEvent.click(bouton);
  await userEvent.click(await screen.findByRole("menuitemradio", { name: nom }));
}

const fermer = () =>
  userEvent.click(screen.getByRole("button", { name: "Fermer le tableau de bord" }));
async function rouvrir() {
  await userEvent.click(screen.getByRole("button", { name: "Rouvrir" }));
  await screen.findByRole("figure", { name: "CA" });
}

beforeEach(() => {
  ecrite = 2;
  preparerDom();
  mesurer(1200);
});
afterEach(() => {
  nettoyer();
  vi.unstubAllGlobals();
});

describe("mise en page d'un onglet", () => {
  // Bugs attrapés : la grille du premier onglet change à la place de celle de l'onglet ouvert ; le dessin
  // disparaît ou s'atténue pendant l'attente ; un second choix part sans qu'on le sache ; la relecture
  // perd l'onglet ou les filtres.
  it("attend la file sans toucher au dessin, puis relit le même onglet, filtré", async () => {
    await ouvrir();
    await userEvent.click(screen.getByRole("tab", { name: "Produits" }));
    await userEvent.click(screen.getByRole("button", { name: /^Ville/ }));
    await userEvent.click(await screen.findByRole("option", { name: /^Lyon/ }));
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(lectures()).toHaveLength(3));

    await userEvent.click(boutonGrille());
    const enPlace = await screen.findByRole("menuitemradio", { name: "Équilibrée" });
    expect(enPlace.getAttribute("aria-checked")).toBe("true");
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Deux colonnes" }));

    expect(envoyees("grille_tableau_de_bord")).toEqual([
      expect.objectContaining({ projet: "ventes", onglet: "o2", grille: "deux_colonnes" }),
    ]);
    const dessin = screen.getByRole("figure", { name: "CA" });
    expect(dessin.closest("[aria-busy]")?.getAttribute("aria-busy")).toBe("false");
    await userEvent.click(boutonGrille());
    const menu = await screen.findByRole("menu");
    expect(menu.textContent).toContain("« Deux colonnes » : en attente");
    for (const choix of within(menu).getAllByRole("menuitemradio"))
      expect(choix.getAttribute("aria-disabled")).toBe("true");
    await userEvent.keyboard("{Escape}");
    expect(lectures()).toHaveLength(3);

    await finir();

    await waitFor(() => expect(lectures()).toHaveLength(4));
    expect(lectures().at(-1)).toMatchObject({
      onglet: "o2",
      filtres: { f1: { valeurs: ["Lyon"] } },
    });
    expect(boutonGrille().getAttribute("aria-busy")).toBe("false");
  });

  // Bug attrapé : un refus passe inaperçu, ou bloque le menu en attente pour toujours.
  it("montre un refus, et accepte un autre choix", async () => {
    await ouvrir();
    await choisirDansLeMenu(boutonGrille(), /^Deux colonnes/);
    await finir("Cet onglet n'existe plus.");

    expect(screen.getByRole("alert").textContent).toContain("Cet onglet n'existe plus.");
    expect(lectures()).toHaveLength(1);

    await choisirDansLeMenu(boutonGrille(), /^Chiffres seuls/);
    expect(envoyees("grille_tableau_de_bord").at(-1)).toMatchObject({ grille: "chiffres_seuls" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  // Bug attrapé : le panneau fermé puis rouvert pendant l'attente l'a oubliée ; un second choix part
  // derrière le premier, et l'écran ne dit plus rien.
  it("en attente, le reste après une fermeture du panneau", async () => {
    await ouvrir();
    await choisirDansLeMenu(boutonGrille(), /^Deux colonnes/);
    await fermer();
    await rouvrir();

    expect(boutonGrille().getAttribute("aria-busy")).toBe("true");
    await userEvent.click(boutonGrille());
    const menu = await screen.findByRole("menu");
    expect(menu.textContent).toContain("« Deux colonnes » : en attente");
    const autre = within(menu).getByRole("menuitemradio", { name: "Chiffres seuls" });
    expect(autre.getAttribute("aria-disabled")).toBe("true");
    await userEvent.keyboard("{Escape}");

    await finir();
    expect(boutonGrille().getAttribute("aria-busy")).toBe("false");
    await waitFor(() => expect(boutonVersions().textContent).toBe("v3"));
    expect(envoyees("grille_tableau_de_bord")).toHaveLength(1);
  });

  // Bugs attrapés : refusée pendant que le panneau est fermé, la mise en page ne change pas et rien ne le
  // dit ; ou le refus revient à chaque ouverture.
  it("dit à la réouverture un refus arrivé panneau fermé, jusqu'à ce qu'on le ferme", async () => {
    await ouvrir();
    await choisirDansLeMenu(boutonGrille(), /^Deux colonnes/);
    await fermer();
    await finir("Cet onglet n'existe plus.");
    await rouvrir();

    const refus = screen.getByRole("alert");
    expect(refus.textContent).toContain("Cet onglet n'existe plus.");
    await userEvent.click(screen.getByRole("button", { name: "Fermer le message" }));
    expect(screen.queryByRole("alert")).toBeNull();
    await fermer();
    await rouvrir();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  // Bug attrapé : avec un seul onglet, la rangée des onglets n'est pas là, et le menu non plus.
  it("reste là avec un seul onglet", async () => {
    await ouvrir({ onglets: [{ id: "o1", titre: "Tout", grille: "equilibree" }] });
    expect(screen.queryByRole("tablist")).toBeNull();
    await choisirDansLeMenu(boutonGrille(), /^Deux colonnes/);
    expect(envoyees("grille_tableau_de_bord")).toHaveLength(1);
  });
});

describe("versions", () => {
  // Bugs attrapés : l'ancienne version lue est la courante ; un filtre en revient à la courante ; on
  // change la mise en page, ou on demande la correction, d'une version qui n'est plus celle du tableau.
  it("lit une ancienne version en lecture seule, filtres compris", async () => {
    await ouvrir({
      vignettes: [vignette("CA", { etat: "erreur", graphique: null, erreur: ERREUR })],
    });
    expect(screen.getByRole("button", { name: /^Demander la correction/ })).toBeTruthy();

    await choisirDansLeMenu(boutonVersions(), /^Version 1/);

    const bandeau = await screen.findByRole("group", { name: "Ancienne version" });
    expect(bandeau.textContent).toContain("Version 1");
    await waitFor(() => expect(lectures().at(-1)?.version).toBe(1));
    expect(screen.queryByRole("button", { name: /^Mise en page/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Demander la correction/ })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /^Ville/ }));
    await userEvent.click(await screen.findByRole("option", { name: /^Paris/ }));
    await userEvent.keyboard("{Escape}");
    expect(lectures().at(-1)).toMatchObject({
      version: 1,
      filtres: { f1: { valeurs: ["Paris"] } },
    });

    await userEvent.click(screen.getByRole("button", { name: "Revenir à l'actuelle" }));
    await waitFor(() => expect(lectures().at(-1)).not.toHaveProperty("version"));
    expect(boutonGrille()).toBeTruthy();
    expect(document.activeElement).toBe(boutonVersions());
  });

  // Bugs attrapés : « Rétablir » part deux fois ; le panneau reste sur l'ancienne version une fois
  // rétablie ; le focus tombe avec le bandeau.
  it("rétablit la version lue, puis montre la version courante", async () => {
    await ouvrir();
    await choisirDansLeMenu(boutonVersions(), /^Version 1/);
    const retablir = await screen.findByRole("button", { name: "Rétablir cette version" });
    await userEvent.click(retablir);
    await userEvent.click(retablir, { pointerEventsCheck: 0 });

    expect(envoyees("retablir_tableau_de_bord")).toEqual([
      expect.objectContaining({ projet: "ventes", version: 1 }),
    ]);
    await finir();

    await waitFor(() => expect(lectures().at(-1)).not.toHaveProperty("version"));
    expect(screen.queryByRole("group", { name: "Ancienne version" })).toBeNull();
    expect(boutonVersions().textContent).toBe("v3");
    expect(document.activeElement).toBe(boutonVersions());
  });

  // Bug attrapé : la dernière version ne se lit plus, celle d'avant passe pour l'actuelle, et ne se
  // rétablit pas.
  it("rétablit la précédente quand la version courante est illisible", async () => {
    recues = agentParAction({
      lire_tableau_de_bord: ({ version }) => {
        if (version === undefined) throw new Error("Version illisible.");
        return { tableau_de_bord: tableau() };
      },
      versions_tableau_de_bord: () => VERSIONS.slice(0, 1),
    });
    render(<Projet id={`vg${(rang += 1)}`} />);
    await screen.findByRole("alert");

    await choisirDansLeMenu(boutonVersions(), /^Version 1/);
    await screen.findByRole("figure", { name: "CA" });
    await userEvent.click(screen.getByRole("button", { name: "Rétablir cette version" }));

    expect(envoyees("retablir_tableau_de_bord")).toEqual([expect.objectContaining({ version: 1 })]);
  });

  // Bugs attrapés : une autre fenêtre a écrit une version ; ses vignettes s'affichent sous l'étiquette de
  // la précédente, et la fiche du projet reste en retard.
  it("une version écrite ailleurs se lit sous son numéro, et fait relire le projet", async () => {
    await ouvrir();
    expect(boutonVersions().textContent).toBe("v2");
    ecrite = 3;

    await userEvent.click(screen.getByRole("tab", { name: "Produits" }));

    await waitFor(() => expect(boutonVersions().textContent).toBe("v3"));
    expect(await screen.findByText("Fiche en version 3")).toBeTruthy();
    await userEvent.click(boutonVersions());
    const actuelle = await screen.findByRole("menuitemradio", { name: /^Version 3 \(actuelle\)/ });
    expect(actuelle.getAttribute("aria-checked")).toBe("true");
  });

  // Bug attrapé : le menu montre une version plus récente que l'écran, et la choisir ne fait rien.
  it("choisir la version actuelle relit le tableau", async () => {
    await ouvrir();
    ecrite = 3;
    expect(lectures()).toHaveLength(1);

    await choisirDansLeMenu(boutonVersions(), /^Version 3 \(actuelle\)/);

    await waitFor(() => expect(boutonVersions().textContent).toBe("v3"));
    expect(lectures().at(-1)).not.toHaveProperty("version");
    expect(screen.queryByRole("group", { name: "Ancienne version" })).toBeNull();
  });

  // Bug attrapé : l'agent modifie le tableau, et l'écran reste sur l'ancienne version qu'on relisait.
  it("une version écrite par l'agent ramène à la version courante", async () => {
    await ouvrir();
    await choisirDansLeMenu(boutonVersions(), /^Version 1/);
    await screen.findByRole("group", { name: "Ancienne version" });

    await userEvent.click(screen.getByRole("button", { name: "L'agent modifie le tableau" }));

    await waitFor(() => expect(lectures().at(-1)).not.toHaveProperty("version"));
    expect(screen.queryByRole("group", { name: "Ancienne version" })).toBeNull();
  });
});
