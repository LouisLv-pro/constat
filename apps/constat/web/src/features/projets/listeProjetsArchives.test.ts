import { describe, expect, it } from "vitest";
import type { FicheProjet } from "@/lib/projets";
import { voirArchivesEffectif } from "./listeProjets";

// Spec 46 : après la suppression du dernier projet archivé, le filtre « Archivés » disparaît
// et la barre revient à la liste active.

function fiche(id: string, archive?: boolean): FicheProjet {
  return { id, nom: id, archive } as unknown as FicheProjet;
}

describe("voirArchivesEffectif", () => {
  it("revient à la liste active quand il ne reste aucun projet archivé", () => {
    expect(voirArchivesEffectif([fiche("a"), fiche("b")], true)).toBe(false);
  });

  it("garde la liste des archivés tant qu'il en reste un", () => {
    expect(voirArchivesEffectif([fiche("a"), fiche("b", true)], true)).toBe(true);
  });

  it("reste sur la liste active quand elle n'est pas demandée", () => {
    expect(voirArchivesEffectif([fiche("a", true)], false)).toBe(false);
  });
});
