// @vitest-environment jsdom
import type { ComponentType } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";
import { Etape } from "./Etape";
import { etapeDeAppel, organiserEtapes, refusCorriges, type EtapeLue } from "./etapes";
import { etatDesEtapes, suitesDuTour } from "./suggestions";

// Spec 115 : une analyse relue (outil `relire`, argument `analyse`) se lit comme une requête, sans
// son SQL : résultat, certification, avertissements et suites portent sur la bonne analyse.

const EtapeLibre = Etape as unknown as ComponentType<Record<string, unknown>>;
const RESERVE = {
  code: "JOINTURE_DEMULTIPLIE",
  classe: "demontre" as const,
  phrase: "Une jointure répète des lignes.",
};
const appel = {
  callId: "c1",
  name: "relire",
  args: { analyse: "ca-par-ville" },
  status: "finished",
  output: "Analyse « ca-par-ville » relue : 2 ligne(s), 2 colonne(s).",
};
const avec = (artifact: unknown) => ({
  type: "tool" as const,
  tool_call_id: "c1",
  content: "",
  artifact,
});

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("étape d'une analyse relue", () => {
  // Bug attrapé : l'id lu dans `args.id`, vide pour `relire` ; ni résultat ni certification.
  it("nomme l'analyse, montre son résultat et la dit certifiée", async () => {
    const lire = vi.spyOn(projets, "lireAnalyse").mockResolvedValue({
      id: "ca-par-ville",
      sql: "",
      description: "",
      choix: { tables: [], filtres: [], groupes: [], agregats: [] },
      avertissements: [],
      colonnes: ["ville", "ca"],
      lignes: [["Lyon", "42"]],
    } as unknown as projets.AnalyseLue);
    const certifiees = [{ id: "ca-par-ville", question: "CA par ville ?", etat: "a_jour" }];
    render(<EtapeLibre appel={appel} projet="ventes" certifiees={certifiees} />);

    expect(screen.getByText("Analyse relue : ca-par-ville")).toBeTruthy();
    expect(screen.getByText("Certifiée")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Copier le SQL" })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Voir le résultat" }));
    expect(lire).toHaveBeenCalledWith("ventes", "ca-par-ville");
    expect(await screen.findByText("Lyon")).toBeTruthy();
  });

  // Bug attrapé : l'avertissement d'une analyse relue disparaît, alors qu'il pèse sur la réponse.
  it("garde ses avertissements, et reste dépliée s'ils sont démontrés", () => {
    const lue = etapeDeAppel(appel, avec({ avertissements: [RESERVE], requete: "ab12" }));

    expect(lue.avertissements).toEqual([RESERVE]);
    const sortie = organiserEtapes([lue, { ...lue, id: "c2", avertissements: [] }], {
      tourFini: true,
      affichage: "resumer",
    });
    expect(sortie.map((e) => e.type)).toEqual(["etape", "etape"]);
  });
});

describe("tour qui relit une analyse", () => {
  const relue = (id: string): EtapeLue => ({ id, nom: "relire", etat: "reussi" });

  it("se résume en comptant les analyses relues à part des requêtes", () => {
    const etapes: EtapeLue[] = [
      relue("a"),
      relue("b"),
      { id: "c", nom: "interroger", etat: "reussi" },
    ];
    const [resume] = organiserEtapes(etapes, { tourFini: true, affichage: "resumer" });

    expect(resume).toMatchObject({ libelle: "2 analyses relues, 1 requête" });
  });

  // Bug attrapé : l'analyse prise pour une table reste « refusé » en rouge, alors que la relecture
  // qui suit a répondu. L'inverse n'est pas vrai : une requête ne corrige pas une relecture refusée.
  it("dit corrigée une requête refusée que la relecture a remplacée", () => {
    const refus = (id: string, nom: string): EtapeLue => ({ id, nom, etat: "refuse" });

    expect([...refusCorriges([refus("a", "interroger"), relue("b")], () => true)]).toEqual(["a"]);
    const requete: EtapeLue = { id: "b", nom: "interroger", etat: "reussi" };
    expect([...refusCorriges([refus("a", "relire"), requete], () => true)]).toEqual([]);
  });

  // Bug attrapé : après une relecture, plus rien n'est proposé.
  it("propose d'en faire un support", () => {
    const suites = suitesDuTour({
      enCours: false,
      saisie: "",
      actif: true,
      certifiee: true,
      ...etatDesEtapes([relue("a")], false),
    });

    expect(suites.map((s) => s.action)).toEqual(["faire_support"]);
  });
});
