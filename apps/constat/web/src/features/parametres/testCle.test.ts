import { describe, expect, it } from "vitest";
import { ErreurProjet } from "@/lib/projets";
import { annonceDuTest, statutDEchec, statutDuResultat } from "./testCle";

describe("test d'une connexion ou d'une clé (specs 33 et 34)", () => {
  it("garde l'état, la date et le message du serveur, sans les rejets", () => {
    expect(
      statutDuResultat({
        etat: "prete",
        teste_le: "2026-12-07T10:00:00Z",
        message: "ok",
        rejets: ["x"],
      }),
    ).toEqual({ etat: "prete", teste_le: "2026-12-07T10:00:00Z", message: "ok" });
  });

  it("classe un test qui n'a pas pu partir en erreur, avec le message de l'échec", () => {
    const statut = statutDEchec(
      new ErreurProjet("Le serveur de l'agent ne répond pas.", true),
      new Date("2026-12-07T10:00:00Z"),
    );
    expect(statut).toEqual({
      etat: "erreur",
      teste_le: "2026-12-07T10:00:00.000Z",
      message: "Le serveur de l'agent ne répond pas.",
    });
  });

  it("annonce le nom, l'état puis le message", () => {
    expect(
      annonceDuTest("local", { etat: "refusee", teste_le: null, message: "Clé refusée." }),
    ).toBe("local : Refusée. Clé refusée.");
    expect(annonceDuTest("local", { etat: "prete", teste_le: null, message: "" })).toBe(
      "local : Prête.",
    );
  });
});
