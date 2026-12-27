// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";
import { DepotFenetre as Composant } from "./DepotFenetre";
import { ouvrirSelecteurDepot } from "./pontDepot";

// Spec 91 : lâcher un fichier dans un projet le joint au message (`onJoindre`) au lieu de le
// déposer. L'accueil et le sélecteur ouvert par la palette ou l'état vide déposent comme avant.
//
// Forme fixée par l'agent principal : `DepotFenetre` reçoit `onJoindre(fichiers: File[])`. Les
// props sont redites ici : tant que `onJoindre` manque, le test échoue, pas la compilation.

interface Props {
  projet: string | null;
  onProjetCree: (fiche: unknown, suite: unknown) => void;
  onDepose: () => void;
  onJoindre: (fichiers: File[]) => void;
}
const DepotFenetre = Composant as unknown as ComponentType<Props>;

const FICHE = { id: "ventes", nom: "Ventes", cree_le: "2026-12-21T09:00:00Z" };
const SOURCE = { table: "ventes", fichier: "ventes.csv", lignes: 2, colonnes: [] };

const wait = vi.fn(async (_fil: null, _assistant: string, charge?: { input?: unknown }) => {
  const { action } = charge?.input as { action: string };
  const resultat = action === "creer_depuis_fichier" ? { projet: FICHE, source: SOURCE } : SOURCE;
  return { ok: true, erreur: null, resultat };
});
const actions = () =>
  wait.mock.calls.map(([, , charge]) => (charge?.input as { action: string }).action);

function monter(projet: string | null) {
  const rappels = { onProjetCree: vi.fn(), onDepose: vi.fn(), onJoindre: vi.fn() };
  render(<DepotFenetre projet={projet} {...rappels} />);
  return rappels;
}

function lacher(fichiers: File[]) {
  fireEvent.drop(window, { dataTransfer: { types: ["Files"], files: fichiers, items: [] } });
}

const ventes = () => new File(["ville,ca\nParis,420\n"], "ventes.csv");

beforeEach(() => {
  wait.mockClear();
  projets.definirClient({ runs: { wait } });
});

afterEach(() => {
  cleanup();
  projets.definirClient(undefined);
});

describe("DepotFenetre (spec 91)", () => {
  // Bug attrapé : le fichier est joint et déposé, donc créé deux fois ; ou un fichier refusé est
  // filtré ici, et l'utilisateur ne voit jamais pourquoi.
  it("dans un projet, remet tous les fichiers lâchés à onJoindre sans rien déposer", async () => {
    const { onJoindre, onDepose } = monter("ventes");
    const fichiers = [ventes(), new File(["PK"], "archive.zip")];

    lacher(fichiers);

    await waitFor(() => expect(onJoindre).toHaveBeenCalledTimes(1));
    expect(onJoindre).toHaveBeenCalledWith(fichiers);
    expect(wait).not.toHaveBeenCalled();
    expect(onDepose).not.toHaveBeenCalled();
  });

  // Garde de régression (vert avant la spec 91). Bug attrapé : sur l'accueil, le fichier est joint à
  // un message qui n'existe pas, et aucun projet n'est créé.
  it("sur l'accueil, crée un projet depuis le fichier comme avant", async () => {
    const { onJoindre, onProjetCree } = monter(null);

    lacher([ventes()]);

    await waitFor(() => expect(onProjetCree).toHaveBeenCalledTimes(1));
    expect(onProjetCree.mock.calls[0]?.[0]).toEqual(FICHE);
    expect(actions()).toEqual(["creer_depuis_fichier"]);
    expect(onJoindre).not.toHaveBeenCalled();
  });

  // Garde de régression (vert avant la spec 91). Bug attrapé : le sélecteur de la palette et de
  // l'état vide, qui partage ce composant, se met à joindre lui aussi.
  it("le sélecteur de la palette et de l'état vide dépose tout de suite", async () => {
    const { onJoindre, onDepose } = monter("ventes");
    const champ = screen.getByLabelText("Choisir des fichiers à déposer dans le projet");
    const clic = vi.spyOn(champ, "click");

    expect(ouvrirSelecteurDepot()).toBe(true);
    expect(clic).toHaveBeenCalledTimes(1);
    fireEvent.change(champ, { target: { files: [ventes()] } });

    await waitFor(() => expect(onDepose).toHaveBeenCalledTimes(1));
    expect(actions()).toEqual(["ajouter_source"]);
    expect(onJoindre).not.toHaveBeenCalled();
  });
});
