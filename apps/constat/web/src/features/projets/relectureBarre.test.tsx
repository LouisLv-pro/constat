// @vitest-environment jsdom
import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as conversations from "@/lib/conversations";
import * as projets from "@/lib/projets";
import type { FicheSupport } from "@/lib/projets";
import { GroupeLignes, type ResultatClassement } from "./GroupeLignes";
import { BILAN, boutonMenu, nettoyer, preparerDom } from "./harnaisBarre";
import { LigneBarre } from "./LigneBarre";
import { deplacement, ecrituresDeplacement, LONGUEUR_RENUMEROTATION } from "./ordre";
import { Supports } from "./Supports";
import { useNbConversations } from "./useNbConversations";

// Relecture des specs 69 et 70 (couche web) : écritures affichées d'avance, focus après ⌥↑/⌥↓,
// clés d'ordre sans fin, comptes de conversations, archivage d'un support qui échoue.

interface Ligne {
  id: string;
  epingle?: boolean;
  ordre?: string;
}

const A: Ligne = { id: "a", epingle: true, ordre: "V" };
const B: Ligne = { id: "b", epingle: true, ordre: "k" };
const C: Ligne = { id: "c", epingle: true, ordre: "w" };

function rendreGroupe(
  lignes: Ligne[],
  onClasser: (id: string, etat: object) => ResultatClassement,
) {
  const rendre = (ligne: Ligne) => (
    <LigneBarre
      key={ligne.id}
      id={ligne.id}
      libelleMenu={`Actions pour ${ligne.id}`}
      onActiver={() => {}}
      actions={{}}
    >
      <span>{ligne.id.toUpperCase()}</span>
    </LigneBarre>
  );
  const element = (suivantes: Ligne[]) => (
    <GroupeLignes lignes={suivantes} activite={() => ""} onClasser={onClasser} rendre={rendre} />
  );
  const rendu = render(element(lignes));
  return { remplacer: (suivantes: Ligne[]) => rendu.rerender(element(suivantes)) };
}

function ordre(): string[] {
  return screen.getAllByRole("button", { name: /^[ABC]$/ }).map((b) => b.textContent ?? "");
}

function bouton(nom: string): HTMLElement {
  return screen.getByRole("button", { name: nom });
}

beforeEach(() => preparerDom());
afterEach(nettoyer);

describe("écritures affichées d'avance (GroupeLignes)", () => {
  // Bug attrapé : un échec du serveur laisse la ligne à sa nouvelle place.
  it("un classement refusé remet la ligne à sa place", async () => {
    const user = userEvent.setup();
    rendreGroupe([A, B, C], () => Promise.reject(new Error("refus")));
    bouton("B").focus();

    await user.keyboard("{Alt>}{ArrowUp}{/Alt}");

    await waitFor(() => expect(ordre()).toEqual(["A", "B", "C"]));
  });

  // Bug attrapé : `false` (échec signalé sans rejet) ignoré.
  it("un classement qui rend false est annulé aussi", async () => {
    const user = userEvent.setup();
    rendreGroupe([A, B, C], () => Promise.resolve(false));
    bouton("C").focus();

    await user.keyboard("{Alt>}{ArrowUp}{/Alt}");

    await waitFor(() => expect(ordre()).toEqual(["A", "B", "C"]));
  });

  // Bug attrapé : toute réponse du serveur efface toutes les écritures en attente (clignotement).
  it("une ligne reçue sans rapport ne fait pas oublier l'écriture en attente d'une autre", async () => {
    const user = userEvent.setup();
    const { remplacer } = rendreGroupe([A, B, C], () => new Promise<void>(() => {}));
    bouton("C").focus();
    await user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    expect(ordre()).toEqual(["A", "C", "B"]);

    remplacer([{ ...A, ordre: "U" }, B, C]);

    expect(ordre()).toEqual(["A", "C", "B"]);
  });

  // Bug attrapé : l'écriture confirmée reste appliquée par-dessus un état reçu plus récent.
  it("l'écriture est oubliée quand la ligne reçue porte la clé attendue", async () => {
    const user = userEvent.setup();
    const ecrits: string[] = [];
    const { remplacer } = rendreGroupe([A, B, C], (_id, etat) => {
      ecrits.push((etat as { ordre: string }).ordre);
    });
    bouton("C").focus();
    await user.keyboard("{Alt>}{ArrowUp}{/Alt}");
    const [cle] = ecrits;
    remplacer([A, B, { ...C, ordre: cle }]);
    expect(ordre()).toEqual(["A", "C", "B"]);

    // Plus tard, le serveur rend une autre clé : c'est elle qui compte.
    remplacer([A, B, { ...C, ordre: "z" }]);

    expect(ordre()).toEqual(["A", "B", "C"]);
  });
});

describe("focus après ⌥↓ (LigneBarre)", () => {
  // Bug attrapé : la ligne reprend le focus à chaque rendu tant qu'aucun `blur` avec
  // `relatedTarget` n'est venu (clic dans une zone non focalisable).
  it("le focus n'est repris qu'une fois, au déplacement", async () => {
    const user = userEvent.setup();
    const ecrits: string[] = [];
    const { remplacer } = rendreGroupe([A, B, C], (_id, etat) => {
      ecrits.push((etat as { ordre: string }).ordre);
    });
    bouton("A").focus();
    await user.keyboard("{Alt>}{ArrowDown}{/Alt}");
    expect(document.activeElement).toBe(bouton("A"));

    act(() => bouton("A").blur());
    remplacer([{ ...A, ordre: ecrits[0] }, B, C]);

    expect(document.activeElement).not.toBe(bouton("A"));
  });
});

describe("clés d'ordre sans fin (ordre.ts)", () => {
  // Bug attrapé : plus aucune clé entre deux voisines, `cleEntre` lève et le déplacement cesse.
  it("sans place entre les voisines, le groupe est renuméroté", () => {
    const serrees: Ligne[] = [
      { id: "x", epingle: true, ordre: "a" },
      { id: "y", epingle: true, ordre: "a0" },
      { id: "z", epingle: true, ordre: "b" },
    ];
    const ecritures = ecrituresDeplacement(serrees, "z", -1);
    expect(ecritures.map((e) => e.id)).toEqual(["x", "z", "y"]);
    const cles = ecritures.map((e) => e.ordre);
    expect([...cles].sort()).toEqual(cles);
  });

  // Bug attrapé : la clé s'allonge à chaque déplacement jusqu'à 64 caractères, refusés.
  it("une clé trop longue renumérote le groupe", () => {
    const longue = "V".repeat(LONGUEUR_RENUMEROTATION);
    const lignes: Ligne[] = [
      { id: "x", epingle: true, ordre: longue },
      { id: "y", epingle: true, ordre: `${longue}1` },
      { id: "z", epingle: true, ordre: "w" },
    ];
    const ecritures = ecrituresDeplacement(lignes, "z", -1);
    expect(ecritures).toHaveLength(3);
    for (const e of ecritures) expect(e.ordre.length).toBeLessThanOrEqual(LONGUEUR_RENUMEROTATION);
  });

  // Bug attrapé : après des centaines de déplacements, Monter cesse en silence.
  it("1000 montées de la troisième ligne donnent toujours une écriture", () => {
    let lignes: Ligne[] = [A, B, C];
    for (let i = 0; i < 1000; i++) {
      // Toujours la troisième vers la deuxième place : les clés se resserrent contre la première.
      const ecritures = ecrituresDeplacement(lignes, lignes[2]?.id ?? "", -1);
      expect(ecritures.length).toBeGreaterThan(0);
      const nouvelles = lignes.map((l) => {
        const e = ecritures.find((x) => x.id === l.id);
        return e ? { ...l, ordre: e.ordre } : l;
      });
      lignes = [...nouvelles].sort((p, q) => ((p.ordre ?? "") < (q.ordre ?? "") ? -1 : 1));
    }
    expect(deplacement(lignes, lignes[0]?.id ?? "", -1)).toBeNull();
  });
});

describe("comptes de conversations (useNbConversations)", () => {
  // Bug attrapé : archivées comptées, tous les projets comptés en même temps, recompte inutile.
  it("compte hors archivées, par lots de 4, et seulement quand la version change", async () => {
    let enCours = 0;
    let maximum = 0;
    const count = vi.fn(async ({ metadata }: { metadata: Record<string, unknown> }) => {
      enCours += 1;
      maximum = Math.max(maximum, enCours);
      await new Promise((r) => setTimeout(r, 1));
      enCours -= 1;
      return metadata.archive === true ? 1 : 3;
    });
    conversations.definirClient({
      threads: {
        create: vi.fn(),
        search: vi.fn(async () => []),
        update: vi.fn(),
        getState: vi.fn(),
        delete: vi.fn(),
        count,
      },
    } as unknown as conversations.ClientFils);
    const ids = Array.from({ length: 9 }, (_, i) => `p${i}`);

    const { result, rerender } = renderHook(({ v }) => useNbConversations(ids, v), {
      initialProps: { v: 0 },
    });

    await waitFor(() => expect(Object.keys(result.current)).toHaveLength(9));
    expect(result.current.p0).toBe(2);
    // Deux comptes par projet (tous, archivés) : au plus 4 projets à la fois.
    expect(maximum).toBeLessThanOrEqual(8);
    const appels = count.mock.calls.length;

    rerender({ v: 0 });
    await new Promise((r) => setTimeout(r, 20));
    expect(count.mock.calls.length).toBe(appels);

    rerender({ v: 1 });
    await waitFor(() => expect(count.mock.calls.length).toBe(appels * 2));
  });
});

describe("archiver un support (Supports)", () => {
  // Bug attrapé : la vue du support se ferme avant que l'archivage réussisse.
  it("un archivage refusé ne ferme pas la vue du support", async () => {
    const user = userEvent.setup();
    const wait = vi.fn(async () => ({ ok: false, erreur: "Refus du serveur.", resultat: null }));
    projets.definirClient({ runs: { wait } });
    const onRetire = vi.fn();
    const fiches: FicheSupport[] = [BILAN];
    render(
      <Supports
        projet="ventes"
        supports={fiches}
        supportOuvert="bilan"
        onOuvrir={() => {}}
        onChange={async () => {}}
        onRetire={onRetire}
      />,
    );

    await user.click(boutonMenu(screen.getByRole("button", { name: /^Bilan T3/ })));
    await user.click(
      within(await screen.findByRole("menu")).getByRole("menuitem", { name: /^Archiver/ }),
    );

    await screen.findByRole("alert");
    expect(wait).toHaveBeenCalled();
    expect(onRetire).not.toHaveBeenCalled();
  });
});
