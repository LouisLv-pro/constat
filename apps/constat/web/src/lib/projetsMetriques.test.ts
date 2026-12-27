import { afterEach, describe, expect, it, vi } from "vitest";
import { texteValeur } from "@/features/parametres/metriques";
import { definirClient, definirMetriques, testerMetrique, type Metrique } from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

const CA_NET: Metrique = {
  id: "ca_net",
  libelle: "CA net",
  description: "",
  table: "ventes",
  expression: "sum(montant_ht)",
  filtre: "statut = 'livree'",
  unite: "k€",
  polarite: "HIGHER_IS_BETTER",
  synonymes: ["CA livré"],
};

describe("métriques (spec 26)", () => {
  it("envoie la liste entière à definir_metriques et rend la liste relue", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: [CA_NET] });

    await expect(definirMetriques("ventes", [CA_NET])).resolves.toEqual([CA_NET]);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "definir_metriques", projet: "ventes", metriques: [CA_NET] },
    });
  });

  it("convertit un refus en erreur qui porte la raison et l'id de la métrique", async () => {
    clientSimule({
      ok: false,
      erreur: "Métrique ca_net : sous-requête interdite.",
      resultat: null,
    });

    await expect(definirMetriques("ventes", [CA_NET])).rejects.toThrow(/ca_net/);
  });

  it("garde tel quel le message « Métrique <id> : <raison>. » du serveur", async () => {
    const message = "Métrique ca_net : colonne montant_ht absente de ventes.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(definirMetriques("ventes", [CA_NET])).rejects.toThrow(
      expect.objectContaining({ message }),
    );
  });

  it("dit qu'aucune ligne ne correspond quand la valeur testée est NULL", () => {
    expect(texteValeur({ id: "ca_net", valeur: null })).toBe(
      "Aucune valeur (aucune ligne ne correspond)",
    );
  });

  it("formate la valeur testée comme les autres nombres de l'interface", () => {
    expect(texteValeur({ id: "ca_net", valeur: 1234.5 })).toBe((1234.5).toLocaleString("fr-FR"));
    expect(texteValeur({ id: "ca_net", valeur: 0 })).toBe("0");
  });

  it("appelle tester_metrique avec le projet et l'id", async () => {
    const wait = clientSimule({
      ok: true,
      erreur: null,
      resultat: { id: "ca_net", valeur: 42 },
    });

    await expect(testerMetrique("ventes", "ca_net")).resolves.toEqual({
      id: "ca_net",
      valeur: 42,
    });
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "tester_metrique", projet: "ventes", id: "ca_net" },
    });
  });
});
