import { describe, expect, it } from "vitest";
import { ErreurProjet } from "@/lib/projets";
import { etatTextes, injoignable, messageRelectureIndisponible } from "./etatTextes";

describe("état des textes d'une version (spec 52)", () => {
  it("distingue chargement, textes lus, version sans textes et serveur injoignable", () => {
    expect(etatTextes(null, "a")).toBe("chargement");
    expect(etatTextes({ cle: "b", valeur: [] }, "a")).toBe("chargement");
    expect(etatTextes({ cle: "a", valeur: [] }, "a")).toBe("ok");
    expect(etatTextes({ cle: "a", valeur: null }, "a")).toBe("absent");
    expect(etatTextes({ cle: "a", valeur: null, injoignable: true }, "a")).toBe("erreur");
  });

  it("classe un refus du serveur en absence et une panne réseau en erreur", () => {
    expect(injoignable(new ErreurProjet("Version sans rejeu."))).toBe(false);
    expect(injoignable(new ErreurProjet("Le serveur ne répond pas.", true))).toBe(true);
    expect(injoignable(new Error("réseau"))).toBe(true);
  });

  it("ne dit « pas de textes enregistrés » que pour une version sans rejeu", () => {
    expect(messageRelectureIndisponible("absent")).toMatch(/pas de textes enregistrés/);
    expect(messageRelectureIndisponible("erreur")).not.toMatch(/pas de textes enregistrés/);
    expect(messageRelectureIndisponible("chargement")).not.toMatch(/pas de textes enregistrés/);
    expect(messageRelectureIndisponible("ok")).toBeNull();
  });
});
