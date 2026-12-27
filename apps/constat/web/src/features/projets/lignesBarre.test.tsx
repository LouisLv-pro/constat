// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FicheProjet } from "@/lib/projets";
import {
  attendreLigne,
  boutonMenu,
  ligne,
  monterApp,
  nettoyer,
  preparerDom,
  serveurFils,
  serveurProjets,
  supportOuvert,
  type FicheListee,
} from "./harnaisBarre";
import { ListeProjets } from "./PanneauProjets";

// Spec 70 : gestion des lignes de la barre.
// - Ordre des projets épinglés : `ListeProjets`, props existantes (spec 46). Contrat supposé :
//   l'ordre passe par `onDefinirEtat(id, { ordre })`, comme `definir_etat_projet` (décision 0020).
// - Archive et suppression d'un support : l'app entière, faux serveurs en mémoire. Contrat
//   supposé : `etat_support` (`projet`, `support`, `archive`) et `supprimer_support` (`projet`,
//   `support`) ; `ouvrir` rend l'état fusionné dans la fiche de chaque support.

vi.mock("@/features/chat/Chat", () => ({
  Chat: (props: { projet: string }) => (
    <section aria-label="Conversation" data-projet={props.projet} />
  ),
}));
vi.mock("@/features/support/Support", () => ({
  Support: (props: { fiche: { support: string } }) => (
    <section aria-label="Support ouvert" data-support={props.fiche.support} />
  ),
}));
vi.mock("@/features/parametres/Parametres", () => ({ Parametres: () => null }));
vi.mock("@/features/palette/PilotagePalette", () => ({ PilotagePalette: () => null }));
vi.mock("@/features/depot/DepotFenetre", () => ({ DepotFenetre: () => null }));

afterEach(nettoyer);

// --- Ordre des épinglés (projets) ----------------------------------------------------------------

const ALPHA: FicheListee = {
  id: "alpha",
  nom: "Alpha",
  cree_le: "2026-11-01T09:00:00Z",
  epingle: true,
  ordre: "V",
};
const BETA: FicheListee = {
  id: "beta",
  nom: "Beta",
  cree_le: "2026-11-02T09:00:00Z",
  epingle: true,
  ordre: "k",
};
const GAMMA: FicheListee = { id: "gamma", nom: "Gamma", cree_le: "2026-11-03T09:00:00Z" };

function rendreListe(projets: FicheListee[]) {
  const onDefinirEtat = vi.fn();
  const props = {
    projetId: null,
    onChoisir: vi.fn(),
    onRenommer: vi.fn(async () => true),
    onDefinirEtat,
    onSupprimer: vi.fn(async () => true),
  };
  const rendu = render(<ListeProjets projets={projets as FicheProjet[]} {...props} />);
  const remplacer = (suivants: FicheListee[]) =>
    rendu.rerender(<ListeProjets projets={suivants as FicheProjet[]} {...props} />);
  return { onDefinirEtat, remplacer };
}

function ordreAffiche(): string[] {
  return screen
    .getAllByRole("button", { name: /^(Alpha|Beta|Gamma)/ })
    .map((b) => /^(Alpha|Beta|Gamma)/.exec(b.textContent ?? "")?.[0] ?? "");
}

/** La seule écriture faite : un appel, un projet, et le seul champ `ordre`. */
function seuleEcriture(onDefinirEtat: ReturnType<typeof vi.fn>, id: string): string {
  expect(onDefinirEtat).toHaveBeenCalledTimes(1);
  const [appele, etat] = onDefinirEtat.mock.calls[0] as [string, Record<string, unknown>];
  expect(appele).toBe(id);
  expect(Object.keys(etat)).toEqual(["ordre"]);
  expect(etat.ordre).toMatch(/^[0-9A-Za-z]{1,64}$/);
  return etat.ordre as string;
}

async function ouvrirMenu(user: ReturnType<typeof userEvent.setup>, nom: string) {
  await user.click(screen.getByRole("button", { name: `Actions pour le projet « ${nom} »` }));
  return screen.findByRole("menu");
}

describe("ordre des lignes épinglées (spec 70)", () => {
  beforeEach(() => preparerDom());

  // Témoin : épinglés en tête, vert avant la spec 70 (spec 46).
  it("témoin : une ligne épinglée est en tête de la liste", () => {
    rendreListe([GAMMA, ALPHA]);
    expect(ordreAffiche()).toEqual(["Alpha", "Gamma"]);
  });

  // Témoin : ouvrir un menu, le fermer par Échap, en ouvrir un autre (vert avant la spec 70).
  // Prouve que les échecs des tests de menu viennent des articles absents, pas du harnais.
  it("témoin : deux menus de ligne s'ouvrent l'un après l'autre", async () => {
    const user = userEvent.setup();
    rendreListe([ALPHA, BETA, GAMMA]);

    let menu = await ouvrirMenu(user, "Alpha");
    expect(within(menu).getByRole("menuitem", { name: /^Renommer/ })).toBeDefined();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());

    menu = await ouvrirMenu(user, "Beta");
    expect(within(menu).getByRole("menuitem", { name: /^Désépingler/ })).toBeDefined();
  });

  // Bug attrapé : les épinglées gardent l'ordre du serveur (date) au lieu de leur clé d'ordre,
  // ou la clé est comparée par `localeCompare`.
  it("les épinglées sont triées par leur clé d'ordre, en tête du groupe", () => {
    rendreListe([GAMMA, BETA, ALPHA]);
    expect(ordreAffiche()).toEqual(["Alpha", "Beta", "Gamma"]);
  });

  // Bug attrapé : Monter échange les clés des deux lignes (deux écritures), ou réécrit l'épingle.
  it("Monter place la ligne avant sa voisine en n'écrivant que sa clé", async () => {
    const user = userEvent.setup();
    const { onDefinirEtat } = rendreListe([ALPHA, BETA, GAMMA]);

    const menu = await ouvrirMenu(user, "Beta");
    await user.click(within(menu).getByRole("menuitem", { name: /^Monter/ }));

    expect(seuleEcriture(onDefinirEtat, "beta") < "V").toBe(true);
  });

  // Bug attrapé : Descendre calcule la clé avec la mauvaise voisine (reste en place).
  it("Descendre place la ligne après sa voisine en n'écrivant que sa clé", async () => {
    const user = userEvent.setup();
    const { onDefinirEtat } = rendreListe([ALPHA, BETA, GAMMA]);

    const menu = await ouvrirMenu(user, "Alpha");
    await user.click(within(menu).getByRole("menuitem", { name: /^Descendre/ }));

    expect(seuleEcriture(onDefinirEtat, "alpha") > "k").toBe(true);
  });

  // Bug attrapé : Monter proposé à la première épinglée ou à une ligne non épinglée (sans effet,
  // ou qui l'épinglerait), au lieu d'être absent du menu.
  it("Monter et Descendre n'apparaissent que là où ils ont un sens", async () => {
    const user = userEvent.setup();
    rendreListe([ALPHA, BETA, GAMMA]);

    let menu = await ouvrirMenu(user, "Alpha");
    expect(within(menu).queryByRole("menuitem", { name: /^Monter/ })).toBeNull();
    expect(within(menu).getByRole("menuitem", { name: /^Descendre/ })).toBeDefined();
    await user.keyboard("{Escape}");

    menu = await ouvrirMenu(user, "Beta");
    expect(within(menu).getByRole("menuitem", { name: /^Monter/ })).toBeDefined();
    expect(within(menu).queryByRole("menuitem", { name: /^Descendre/ })).toBeNull();
    await user.keyboard("{Escape}");

    menu = await ouvrirMenu(user, "Gamma");
    expect(within(menu).queryByRole("menuitem", { name: /^(Monter|Descendre)/ })).toBeNull();
  });

  // Bug attrapé : ⌥↑ non branché, ou la ligne déplacée perd le focus (nœud recréé ou déplacé
  // dans le DOM par la nouvelle clé de liste).
  it("⌥↑ monte la ligne qui a le focus et le lui garde", async () => {
    const user = userEvent.setup();
    const { onDefinirEtat, remplacer } = rendreListe([ALPHA, BETA, GAMMA]);
    screen.getByRole("button", { name: /^Beta/ }).focus();

    await user.keyboard("{Alt>}{ArrowUp}{/Alt}");

    const ordre = seuleEcriture(onDefinirEtat, "beta");
    expect(ordre < "V").toBe(true);
    remplacer([ALPHA, { ...BETA, ordre }, GAMMA]);
    expect(ordreAffiche()).toEqual(["Beta", "Alpha", "Gamma"]);
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole("button", { name: /^Beta/ })),
    );
  });

  // Bug attrapé : ⌥↓ traité comme ⌥↑, ou focus rendu au document.
  it("⌥↓ descend la ligne qui a le focus et le lui garde", async () => {
    const user = userEvent.setup();
    const { onDefinirEtat, remplacer } = rendreListe([ALPHA, BETA, GAMMA]);
    screen.getByRole("button", { name: /^Alpha/ }).focus();

    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");

    const ordre = seuleEcriture(onDefinirEtat, "alpha");
    expect(ordre > "k").toBe(true);
    remplacer([{ ...ALPHA, ordre }, BETA, GAMMA]);
    expect(ordreAffiche()).toEqual(["Beta", "Alpha", "Gamma"]);
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole("button", { name: /^Alpha/ })),
    );
  });
});

// --- Archiver et supprimer un support -----------------------------------------------------------

describe("archiver et supprimer un support (spec 70)", () => {
  beforeEach(() => {
    preparerDom({ dernierProjet: "ventes" });
    serveurFils();
  });

  async function actionDuSupport(
    user: ReturnType<typeof userEvent.setup>,
    titre: string,
    action: RegExp,
  ) {
    await user.click(boutonMenu(await attendreLigne(titre)));
    const menu = await screen.findByRole("menu");
    await user.click(within(menu).getByRole("menuitem", { name: action }));
  }

  // Bug attrapé : archiver n'écrit rien (état perdu au rechargement), laisse la ligne affichée,
  // ou « Annuler » ne désarchive pas.
  it("archiver un support le masque et « Annuler » le rétablit", async () => {
    const user = userEvent.setup();
    const serveur = serveurProjets();
    await monterApp();

    await actionDuSupport(user, "Bilan T3", /^Archiver/);

    expect(serveur.actions("etat_support")).toEqual([
      expect.objectContaining({ projet: "ventes", support: "bilan", archive: true }),
    ]);
    await waitFor(() => expect(ligne("Bilan T3")).toBeUndefined());
    expect(ligne("Revue mensuelle")).toBeDefined();

    await user.click(await screen.findByRole("button", { name: /^Annuler/ }));

    await waitFor(() => expect(ligne("Bilan T3")).toBeDefined());
    expect(serveur.actions("etat_support").at(-1)).toEqual(
      expect.objectContaining({ projet: "ventes", support: "bilan", archive: false }),
    );
  });

  // Bug attrapé : un support archivé n'est plus atteignable nulle part (ni lien « 1 archivé »
  // dans l'en-tête du groupe, ni moyen de le désarchiver).
  it("le lien d'en-tête « 1 archivé » montre le support archivé", async () => {
    const user = userEvent.setup();
    serveurProjets();
    await monterApp();
    await actionDuSupport(user, "Bilan T3", /^Archiver/);
    await waitFor(() => expect(ligne("Bilan T3")).toBeUndefined());

    const lien = await screen.findByText(/1 archivé/i);
    await user.click(lien.closest("button, a") ?? lien);

    await waitFor(() => expect(ligne("Bilan T3")).toBeDefined());
  });

  // Bug attrapé : supprimer sans confirmation, ou le support affiché reste ouvert sur une
  // version partie à la corbeille.
  it("supprimer le support affiché demande confirmation puis ferme sa vue", async () => {
    const user = userEvent.setup();
    const serveur = serveurProjets();
    await monterApp();
    await user.click(await attendreLigne("Bilan T3"));
    await waitFor(() => expect(supportOuvert()?.dataset.support).toBe("bilan"));

    await actionDuSupport(user, "Bilan T3", /^Supprimer/);
    const confirmation = await screen.findByRole("alertdialog");
    expect(serveur.actions("supprimer_support")).toEqual([]);
    await user.click(within(confirmation).getByRole("button", { name: /^Supprimer/ }));

    await waitFor(() =>
      expect(serveur.actions("supprimer_support")).toEqual([
        expect.objectContaining({ projet: "ventes", support: "bilan" }),
      ]),
    );
    await waitFor(() => expect(supportOuvert()).toBeNull());
    // Assertion positive d'abord : la boîte refermée, la barre est de nouveau lisible.
    await waitFor(() => expect(ligne("Revue mensuelle")).toBeDefined());
    expect(ligne("Bilan T3")).toBeUndefined();
  });
});
