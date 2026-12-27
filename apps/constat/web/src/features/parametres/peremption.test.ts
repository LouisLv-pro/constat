import { describe, expect, it } from "vitest";
import { dateDePeremption } from "./peremption";

// Spec 22 (partie D) : le serveur rend `stale_after` en date-heure à décalage ; le champ de
// l'interface continue d'afficher une date.

describe("dateDePeremption", () => {
  it("garde la partie date d'une date-heure à décalage", () => {
    expect(dateDePeremption("2026-12-31T00:00:00Z")).toBe("2026-12-31");
    expect(dateDePeremption("2026-12-31T23:30:00+02:00")).toBe("2026-12-31");
  });

  it("garde telle quelle une date seule (document d'avant la spec)", () => {
    expect(dateDePeremption("2026-12-31")).toBe("2026-12-31");
  });

  it("ne décale pas le jour selon le fuseau du navigateur", () => {
    expect(dateDePeremption("2027-01-01T00:00:00-05:00")).toBe("2027-01-01");
  });

  it("rend un champ vide sans date lisible", () => {
    expect(dateDePeremption(undefined)).toBe("");
    expect(dateDePeremption(null)).toBe("");
    expect(dateDePeremption("")).toBe("");
    expect(dateDePeremption("bientôt")).toBe("");
    expect(dateDePeremption("2026-12-31 garbage")).toBe("");
  });
});
