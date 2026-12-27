// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";
import type { Profil } from "@/lib/projets";
import { texteRequeteEnEchec } from "@/features/support/messageRejeu";
import { propositionsPourSource, type AutomatisationRejeu } from "@/features/support/rejeuPropose";
import { boutonMenu, cache, nettoyer, preparerDom } from "./harnaisBarre";
import { Sources } from "./Sources";

// Spec 71 (interface) : Archiver dans le menu d'une source, « Annuler » pendant 5 secondes, lien
// d'en-tête « 1 archivée » d'où on la désarchive. L'état passe par `etat_source` ; `ouvrir` rend
// la source archivée avec `archive: true`, l'interface la filtre.

const VENTES: Profil = { table: "ventes", fichier: "ventes.csv", lignes: 10, colonnes: [] };
const STOCKS: Profil = { table: "stocks", fichier: "stocks.csv", lignes: 5, colonnes: [] };

function serveur() {
  const etats: Record<string, { archive?: boolean }> = {};
  const appels: Record<string, unknown>[] = [];
  const wait = vi.fn(async (_fil: null, _assistant: string, payload?: { input?: unknown }) => {
    const entree = payload?.input as Record<string, unknown>;
    appels.push(entree);
    if (entree.action === "etat_source") {
      const table = String(entree.table);
      etats[table] = { ...etats[table], archive: entree.archive as boolean };
      return { ok: true, erreur: null, resultat: etats[table] };
    }
    if (entree.action === "ouvrir") {
      const sources = [VENTES, STOCKS].map((p) => ({ ...p, ...etats[p.table] }));
      return { ok: true, erreur: null, resultat: { sources } };
    }
    if (entree.action === "ajouter_source") {
      // Le redépôt remplace le fichier ; l'état de la ligne (archive) reste dans lignes.json.
      const compteRendu = { derive: { etat: "non_faite" }, qualite: { etat: "non_faite" } };
      return { ok: true, erreur: null, resultat: { ...VENTES, compte_rendu: compteRendu } };
    }
    return { ok: true, erreur: null, resultat: null };
  });
  projets.definirClient({ runs: { wait } });
  return { etatsSource: () => appels.filter((a) => a.action === "etat_source") };
}

function Banc() {
  const [sources, setSources] = useState<Profil[]>([VENTES, STOCKS]);
  return (
    <Sources
      projet="p"
      sources={sources}
      onChange={async () => setSources((await projets.ouvrirProjet("p")).sources)}
    />
  );
}

function ligne(nom: string): HTMLElement | undefined {
  return screen.queryAllByRole("button", { name: new RegExp(`^${nom}`) }).find((b) => !cache(b));
}

async function archiverDepuisLeMenu(user: ReturnType<typeof userEvent.setup>, nom: string) {
  await user.click(boutonMenu(ligne(nom)!));
  const menu = await screen.findByRole("menu");
  await user.click(within(menu).getByRole("menuitem", { name: /^(Archiver|Désarchiver)/ }));
}

beforeEach(() => preparerDom());
afterEach(nettoyer);

describe("archiver une source (spec 71)", () => {
  // Bug attrapé : Archiver absent du menu, n'écrit rien, ou laisse la source dans la liste ;
  // « Annuler » ne la désarchive pas.
  it("archiver masque la source et « Annuler » la rétablit", async () => {
    const user = userEvent.setup();
    const { etatsSource } = serveur();
    render(<Banc />);

    await archiverDepuisLeMenu(user, "ventes.csv");

    expect(etatsSource()).toEqual([
      { action: "etat_source", projet: "p", table: "ventes", archive: true },
    ]);
    await waitFor(() => expect(ligne("ventes.csv")).toBeUndefined());
    expect(ligne("stocks.csv")).toBeDefined();

    await user.click(await screen.findByRole("button", { name: /^Annuler/ }));

    await waitFor(() => expect(ligne("ventes.csv")).toBeDefined());
    expect(etatsSource().at(-1)).toEqual(
      expect.objectContaining({ table: "ventes", archive: false }),
    );
  });

  // Bug attrapé : une source archivée n'est plus atteignable (pas de lien, pas de Désarchiver).
  it("le lien « 1 archivée » montre la source, d'où on la désarchive", async () => {
    const user = userEvent.setup();
    const { etatsSource } = serveur();
    render(<Banc />);
    await archiverDepuisLeMenu(user, "ventes.csv");
    await waitFor(() => expect(ligne("ventes.csv")).toBeUndefined());

    await user.click(await screen.findByRole("button", { name: /1 archivée/i }));
    await waitFor(() => expect(ligne("ventes.csv")).toBeDefined());
    expect(ligne("stocks.csv")).toBeUndefined();

    await archiverDepuisLeMenu(user, "ventes.csv");

    await waitFor(() =>
      expect(etatsSource().at(-1)).toEqual(
        expect.objectContaining({ table: "ventes", archive: false }),
      ),
    );
    await waitFor(() => expect(ligne("stocks.csv")).toBeDefined());
    expect(ligne("ventes.csv")).toBeDefined();
  });

  // Bug attrapé : un redépôt dit « ajouté » alors que la source reste archivée et invisible.
  it("redéposer une source archivée le signale dans le compte rendu", async () => {
    const user = userEvent.setup();
    const { etatsSource } = serveur();
    render(<Banc />);
    await archiverDepuisLeMenu(user, "ventes.csv");
    await waitFor(() => expect(ligne("ventes.csv")).toBeUndefined());

    const entree = screen.getByLabelText("Choisir des fichiers à ajouter comme sources");
    await user.upload(entree, new File(["a,b\n1,2\n"], "ventes.csv", { type: "text/csv" }));

    const compteRendu = await screen.findByRole("list", { name: "Compte rendu du dépôt" });
    await waitFor(() =>
      expect(compteRendu.textContent).toContain(
        "La source « ventes » est archivée : désarchive-la pour l'utiliser.",
      ),
    );
    // Pas de désarchivage en silence.
    expect(etatsSource()).toHaveLength(1);
    expect(ligne("ventes.csv")).toBeUndefined();
  });
});

describe("rejeu proposé sous une source (spec 71)", () => {
  // Bug attrapé : une automatisation qui lit une source archivée est proposée au rejeu.
  it("marque non rejouable une automatisation qui lit une source archivée", () => {
    const auto: AutomatisationRejeu = {
      id: "a1",
      titre: "Bilan",
      support: "bilan",
      sources: ["ventes", "stocks"],
      derniere_execution: null,
    };
    const { lignes } = propositionsPourSource("stocks", [auto], undefined, undefined, ["ventes"]);
    expect(lignes[0]).toEqual(
      expect.objectContaining({ rejouable: false, raisonBlocage: "source archivée" }),
    );
    const libres = propositionsPourSource("stocks", [auto]);
    expect(libres.lignes[0]?.rejouable).toBe(true);
  });
});

describe("message d'un rejeu sur une source archivée (spec 71)", () => {
  // Messages réels de la couche agent (`requetes.refus_archivee`, `automatisations.rejouer`).
  const REFUS_ARCHIVEE =
    "Refusé : la source ventes est archivée, elle n'est plus interrogeable. " +
    "Dis à l'utilisateur qu'elle n'est pas disponible ; il peut la désarchiver.";
  const LIGNES_ILLISIBLES =
    "L'état des sources de ce projet (lignes.json) est illisible : réparez ou supprimez ce fichier.";

  // Bug attrapé : la consigne au modèle et « Refusé : » montrés à l'utilisateur.
  it("rédige le refus d'une source archivée en nommant la table", () => {
    expect(texteRequeteEnEchec("ca", REFUS_ARCHIVEE)).toBe(
      "Rejeu arrêté : la source « ventes » est archivée. Désarchive-la pour rejouer.",
    );
  });

  // Bug attrapé : le message réel (préfixé de « Refusé : ») n'est pas reconnu.
  it("affiche lignes.json illisible sans « Refusé : »", () => {
    expect(texteRequeteEnEchec("ca", `Refusé : ${LIGNES_ILLISIBLES}`)).toBe(LIGNES_ILLISIBLES);
  });

  // Bug attrapé : les autres échecs perdent le nom de la requête.
  it("garde le nom de la requête pour les autres échecs", () => {
    expect(texteRequeteEnEchec("ca", "colonne absente")).toBe(
      "La requête « ca » a échoué : colonne absente",
    );
  });
});
