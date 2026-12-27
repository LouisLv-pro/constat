import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient, texteDiagnostic } from "@/lib/projets";

// Spec 45 : « Copier le diagnostic » lit le texte fabriqué par l'agent (action `texte_diagnostic`).

function clientSimule(resultat: unknown) {
  const wait = vi.fn().mockResolvedValueOnce({ ok: true, erreur: null, resultat });
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

describe("texteDiagnostic", () => {
  it("rend le texte de l'agent, par l'action texte_diagnostic", async () => {
    // Bug attrapé : le texte est refabriqué côté front (avec des chemins ou des clés possibles).
    const wait = clientSimule("constat 1.0\nduckdb : ok");

    expect(await texteDiagnostic()).toBe("constat 1.0\nduckdb : ok");

    const entree = (wait.mock.calls[0]?.[2] as { input: unknown }).input;
    expect(entree).toEqual({ action: "texte_diagnostic" });
  });

  it("rejette quand l'agent ne fournit pas de texte, au lieu de copier du vide", async () => {
    // Bug attrapé : « Copié » affiché alors que le presse-papiers reçoit une chaîne vide.
    clientSimule("  ");

    await expect(texteDiagnostic()).rejects.toThrow();
  });
});
