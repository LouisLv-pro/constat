// @vitest-environment jsdom
import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { definirClient, type Profil, type SourceVerifiee } from "@/lib/projets";
import { boutonMenu, nettoyer, preparerDom } from "./harnaisBarre";
import { Sources } from "./Sources";
import { useSourcesLiees } from "./useSourcesLiees";

// Spec 90 (interface) : quand les sources liées sont vérifiées, et ce que la barre en montre.

const VENTES: Profil = { table: "ventes", fichier: "ventes.csv", lignes: 10, colonnes: [] };
const LIENS = { ventes: { chemin_fichier: "/Users/moi/exports/ventes.csv" } };
const COMPTE_RENDU = { derive: { etat: "non_faite" }, qualite: { etat: "non_faite" } };
const ACTUALISEE = {
  table: "ventes",
  etat: "actualisee",
  message: "mise à jour depuis le fichier lié",
  source: { ...VENTES, compte_rendu: COMPTE_RENDU },
} as unknown as SourceVerifiee;
const A_JOUR: SourceVerifiee = { table: "ventes", etat: "a_jour", message: "" };
const INTROUVABLE: SourceVerifiee = {
  table: "ventes",
  etat: "introuvable",
  message: "« ventes.csv » : fichier introuvable. Les données du 14/12/2026 sont gardées.",
};

/** Serveur dont chaque vérification rend la réponse suivante (la dernière se répète). */
function serveur(...reponses: SourceVerifiee[][]) {
  let rang = 0;
  const appels: Record<string, unknown>[] = [];
  definirClient({
    runs: {
      wait: async (_fil, _assistant, payload) => {
        const entree = payload?.input as Record<string, unknown>;
        appels.push(entree);
        const resultat =
          entree.action === "actualiser_sources"
            ? reponses[Math.min(rang++, reponses.length - 1)]
            : { ...VENTES, compte_rendu: COMPTE_RENDU };
        return { ok: true, erreur: null, resultat };
      },
    },
  });
  return (action: string) => appels.filter((a) => a.action === action);
}

function monter(initial: { aDesLiens?: boolean; enPause?: boolean; projet?: string } = {}) {
  let relectures = 0;
  const onActualisees = async () => {
    relectures += 1;
  };
  const rendu = renderHook(
    (props: { aDesLiens: boolean; enPause: boolean; projet: string }) =>
      useSourcesLiees({ ...props, onActualisees }),
    { initialProps: { aDesLiens: true, enPause: false, projet: "p", ...initial } },
  );
  return { ...rendu, relectures: () => relectures };
}

async function revenir() {
  await act(async () => {
    window.dispatchEvent(new Event("focus"));
  });
}

beforeEach(() => preparerDom());
afterEach(nettoyer);

describe("moments de vérification des sources liées (spec 90)", () => {
  it("vérifie à l'ouverture du projet et au retour sur la fenêtre", async () => {
    const actions = serveur([A_JOUR]);
    monter();
    await waitFor(() => expect(actions("actualiser_sources")).toHaveLength(1));

    await revenir();

    await waitFor(() => expect(actions("actualiser_sources")).toHaveLength(2));
  });

  it("n'appelle pas le serveur pour un projet sans source liée", async () => {
    const actions = serveur([]);
    monter({ aDesLiens: false });

    await revenir();

    expect(actions("actualiser_sources")).toHaveLength(0);
  });

  it("attend la fin de la réponse de l'agent, puis vérifie une seule fois", async () => {
    const actions = serveur([A_JOUR]);
    const { rerender } = monter({ enPause: true });
    await revenir();
    await revenir();
    expect(actions("actualiser_sources")).toHaveLength(0);

    rerender({ aDesLiens: true, enPause: false, projet: "p" });

    await waitFor(() => expect(actions("actualiser_sources")).toHaveLength(1));
  });

  it("ne vérifie pas à la fin d'une réponse si rien ne l'a demandé pendant", async () => {
    const actions = serveur([A_JOUR]);
    const { rerender } = monter();
    await waitFor(() => expect(actions("actualiser_sources")).toHaveLength(1));

    rerender({ aDesLiens: true, enPause: true, projet: "p" });
    rerender({ aDesLiens: true, enPause: false, projet: "p" });
    await act(async () => {});

    expect(actions("actualiser_sources")).toHaveLength(1);
  });

  it("relit le projet seulement quand une source a changé", async () => {
    serveur([A_JOUR], [ACTUALISEE]);
    const { result, relectures } = monter();
    await waitFor(() => expect(result.current.verifiees).toEqual([A_JOUR]));
    expect(relectures()).toBe(0);

    await revenir();

    await waitFor(() => expect(relectures()).toBe(1));
  });

  it("garde le compte rendu d'une mise à jour, mais efface une erreur réparée", async () => {
    serveur([ACTUALISEE], [A_JOUR], [INTROUVABLE], [A_JOUR]);
    const { result } = monter();
    const etat = () => result.current.verifiees[0]?.etat;
    await waitFor(() => expect(etat()).toBe("actualisee"));

    await revenir();
    expect(etat()).toBe("actualisee");
    await revenir();
    await waitFor(() => expect(etat()).toBe("introuvable"));
    await revenir();
    await waitFor(() => expect(etat()).toBe("a_jour"));
  });

  it("ne montre pas dans un projet le résultat d'un autre", async () => {
    serveur([INTROUVABLE], []);
    const { result, rerender } = monter();
    await waitFor(() => expect(result.current.verifiees).toHaveLength(1));

    rerender({ aDesLiens: true, enPause: false, projet: "autre" });

    expect(result.current.verifiees).toEqual([]);
  });
});

describe("sources liées dans la barre (spec 90)", () => {
  function afficher(props: Partial<Parameters<typeof Sources>[0]> = {}) {
    render(
      <TooltipProvider>
        <Sources projet="p" sources={[VENTES]} onChange={async () => {}} {...props} />
      </TooltipProvider>,
    );
  }

  it("lie le fichier dont le chemin est collé", async () => {
    const user = userEvent.setup();
    const actions = serveur([]);
    afficher();

    await user.click(screen.getByRole("button", { name: "Lier un fichier de ce poste" }));
    await user.type(screen.getByLabelText("Chemin du fichier CSV"), "~/exports/ventes.csv");
    await user.click(screen.getByRole("button", { name: "Lier" }));

    await waitFor(() =>
      expect(actions("lier_source")).toEqual([
        { action: "lier_source", projet: "p", chemin_fichier: "~/exports/ventes.csv" },
      ]),
    );
    const compteRendu = await screen.findByRole("list", { name: "Compte rendu du dépôt" });
    expect(compteRendu.textContent).toContain("ventes.csv : lié");
  });

  it("propose « Délier » pour une source liée seulement", async () => {
    const user = userEvent.setup();
    const actions = serveur([]);
    const stocks = { ...VENTES, table: "stocks", fichier: "stocks.csv" };
    afficher({ sources: [VENTES, stocks], liens: LIENS });

    await user.click(boutonMenu(screen.getByRole("button", { name: /^stocks\.csv/ })));
    expect(within(await screen.findByRole("menu")).queryByText("Délier")).toBeNull();
    await user.keyboard("{Escape}");
    await user.click(boutonMenu(screen.getByRole("button", { name: /^ventes\.csv/ })));
    await user.click(within(await screen.findByRole("menu")).getByText("Délier"));

    await waitFor(() =>
      expect(actions("delier_source")).toEqual([
        { action: "delier_source", projet: "p", table: "ventes" },
      ]),
    );
  });

  it("montre le chemin d'une source liée dans son détail", async () => {
    const user = userEvent.setup();
    serveur([]);
    afficher({ liens: LIENS });

    await user.click(screen.getByRole("button", { name: /^ventes\.csv/ }));

    expect(screen.getByText("/Users/moi/exports/ventes.csv")).toBeDefined();
  });

  it("dit la mise à jour et l'erreur d'une source liée, pas une source à jour", () => {
    serveur([]);
    const stocks = { ...VENTES, table: "stocks", fichier: "stocks.csv" };
    const avoirs = { ...VENTES, table: "avoirs", fichier: "avoirs.csv" };
    afficher({
      sources: [VENTES, stocks, avoirs],
      verifiees: [{ ...ACTUALISEE, table: "stocks" }, INTROUVABLE, { ...A_JOUR, table: "avoirs" }],
    });

    // Enfants directs : le détail d'un compte rendu porte ses propres listes.
    const lignes = screen.getByRole("list", { name: "Compte rendu du dépôt" }).children;
    expect(lignes).toHaveLength(2);
    expect(lignes[0]?.textContent).toContain("stocks.csv : mise à jour depuis le fichier lié");
    expect(lignes[1]?.textContent).toBe(INTROUVABLE.message);
  });

  // Bug attrapé : « lié » et « mise à jour » s'accumulent pour la même source, ou un ancien
  // message survit à l'action suivante de l'utilisateur.
  it("ne garde que le dernier message d'une source", async () => {
    const user = userEvent.setup();
    serveur([]);
    const barre = (verifiees: SourceVerifiee[]) => (
      <TooltipProvider>
        <Sources
          projet="p"
          sources={[VENTES]}
          onChange={async () => {}}
          liens={LIENS}
          verifiees={verifiees}
        />
      </TooltipProvider>
    );
    const { rerender } = render(barre([]));
    const messages = () =>
      [...(screen.queryByRole("list", { name: "Compte rendu du dépôt" })?.children ?? [])].map(
        // Sans le détail replié du compte rendu.
        (l) => l.textContent?.split("Dérive")[0],
      );
    await user.click(screen.getByRole("button", { name: "Lier un fichier de ce poste" }));
    await user.type(screen.getByLabelText("Chemin du fichier CSV"), "/ventes.csv");
    await user.click(screen.getByRole("button", { name: "Lier" }));
    await waitFor(() => expect(messages()).toEqual(["ventes.csv : lié"]));

    rerender(barre([ACTUALISEE]));
    expect(messages()).toEqual(["ventes.csv : mise à jour depuis le fichier lié"]);

    await user.click(boutonMenu(screen.getByRole("button", { name: /^ventes\.csv/ })));
    await user.click(within(await screen.findByRole("menu")).getByText("Délier"));
    await waitFor(() => expect(messages()).toEqual([]));
  });

  // Bug attrapé : un fichier joint dans la conversation remplace la source et retire son lien, mais
  // la barre affiche encore « lié » ou « mise à jour depuis le fichier lié ».
  it("retire « lié » et « mise à jour » quand la source n'est plus liée", async () => {
    const user = userEvent.setup();
    serveur([]);
    const barre = (liens: typeof LIENS | Record<string, never>, verifiees: SourceVerifiee[]) => (
      <TooltipProvider>
        <Sources
          projet="p"
          sources={[VENTES]}
          onChange={async () => {}}
          liens={liens}
          verifiees={verifiees}
        />
      </TooltipProvider>
    );
    const compteRendu = () => screen.queryByRole("list", { name: "Compte rendu du dépôt" });
    const { rerender } = render(barre(LIENS, []));
    await user.click(screen.getByRole("button", { name: "Lier un fichier de ce poste" }));
    await user.type(screen.getByLabelText("Chemin du fichier CSV"), "/ventes.csv");
    await user.click(screen.getByRole("button", { name: "Lier" }));
    await waitFor(() => expect(compteRendu()?.textContent).toContain("ventes.csv : lié"));

    rerender(barre({}, []));
    expect(compteRendu()).toBeNull();

    rerender(barre(LIENS, [ACTUALISEE]));
    expect(compteRendu()?.textContent).toContain("mise à jour depuis le fichier lié");
    rerender(barre({}, [ACTUALISEE]));
    expect(compteRendu()).toBeNull();
  });
});
