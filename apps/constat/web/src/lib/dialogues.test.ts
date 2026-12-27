import { describe, expect, it } from "vitest";
import { echapReplieBarre } from "./dialogues";

const base = { key: "Escape", defaultPrevented: false, dansLaBarre: true, dePortail: false };

describe("echapReplieBarre", () => {
  it("replie la barre sur un Échap venu de la barre", () => {
    expect(echapReplieBarre(base)).toBe(true);
  });
  it("ignore un Échap déjà traité", () => {
    expect(echapReplieBarre({ ...base, defaultPrevented: true })).toBe(false);
  });
  it("ignore un Échap venu d'un menu ou d'une boîte rendus en portail", () => {
    expect(echapReplieBarre({ ...base, dansLaBarre: false })).toBe(false);
    expect(echapReplieBarre({ ...base, dePortail: true })).toBe(false);
  });
  it("ignore les autres touches", () => {
    expect(echapReplieBarre({ ...base, key: "Enter" })).toBe(false);
  });
});
