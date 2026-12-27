import { describe, expect, it } from "vitest";
import type { Conversation } from "@/lib/conversations";
import { fusionnerRelecture } from "./liste";

function fil(id: string, jour: number, extra: Partial<Conversation> = {}): Conversation {
  return {
    id,
    titre: id,
    misAJour: `2026-11-${String(jour).padStart(2, "0")}T00:00:00Z`,
    ...extra,
  };
}

describe("fusionnerRelecture", () => {
  it("garde les pages suivantes déjà chargées quand la première page est relue", () => {
    const chargees = [fil("a", 30, { enCours: true }), fil("b", 29), fil("c", 20), fil("d", 19)];
    const relue = { conversations: [fil("a", 30), fil("b", 29)], aPlus: true };
    const fusion = fusionnerRelecture(chargees, relue, false);
    expect(fusion.conversations.map((c) => c.id)).toEqual(["a", "b", "c", "d"]);
    expect(fusion.aPlus).toBe(false);
  });

  it("prend le statut à jour de la première page", () => {
    const chargees = [fil("a", 30, { enCours: true }), fil("c", 20)];
    const relue = { conversations: [fil("a", 30, { enCours: false })], aPlus: true };
    expect(fusionnerRelecture(chargees, relue, false).conversations[0]?.enCours).toBe(false);
  });

  it("retire un fil de la première page supprimé ailleurs", () => {
    const chargees = [fil("a", 30), fil("b", 29), fil("c", 20)];
    const relue = { conversations: [fil("a", 30), fil("x", 28)], aPlus: true };
    expect(fusionnerRelecture(chargees, relue, true).conversations.map((c) => c.id)).toEqual([
      "a",
      "x",
      "c",
    ]);
  });

  it("remplace tout quand la première page est la seule", () => {
    const chargees = [fil("a", 30), fil("b", 29)];
    const relue = { conversations: [fil("a", 30)], aPlus: false };
    const fusion = fusionnerRelecture(chargees, relue, true);
    expect(fusion.conversations.map((c) => c.id)).toEqual(["a"]);
    expect(fusion.aPlus).toBe(false);
  });
});
