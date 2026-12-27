import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient, donnerAvis, type ResultatAvis } from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

describe("avis de l'utilisateur (spec 32)", () => {
  it("appelle donner_avis pour une réponse avec le fil, le message et le motif", async () => {
    const resultat: ResultatAvis = {
      avis: "bas",
      motif: "Le total est faux",
      message: "msg-42",
      cible: "reponse",
    };
    const wait = clientSimule({ ok: true, erreur: null, resultat });

    await expect(
      donnerAvis({
        projet: "ventes",
        avis: "bas",
        cible: "reponse",
        fil: "fil-7",
        message: "msg-42",
        motif: "Le total est faux",
      }),
    ).resolves.toEqual(resultat);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "donner_avis",
        projet: "ventes",
        avis: "bas",
        cible: "reponse",
        fil: "fil-7",
        message: "msg-42",
        motif: "Le total est faux",
      },
    });
  });

  it("omet fil pour une réponse quand il est absent et passe un motif vide pour un avis haut", async () => {
    const resultat: ResultatAvis = {
      avis: "haut",
      motif: "",
      message: "msg-1",
      cible: "reponse",
    };
    const wait = clientSimule({ ok: true, erreur: null, resultat });

    await expect(
      donnerAvis({
        projet: "ventes",
        avis: "haut",
        cible: "reponse",
        fil: null,
        message: "msg-1",
      }),
    ).resolves.toEqual(resultat);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "donner_avis",
        projet: "ventes",
        avis: "haut",
        cible: "reponse",
        message: "msg-1",
        motif: "",
      },
    });
  });

  it("appelle donner_avis pour un support avec support et version", async () => {
    const resultat: ResultatAvis = {
      avis: "bas",
      motif: "Titre imprécis",
      message: null,
      cible: "support",
      support: "bilan-mensuel",
      version: 2,
    };
    const wait = clientSimule({ ok: true, erreur: null, resultat });

    await expect(
      donnerAvis({
        projet: "ventes",
        avis: "bas",
        cible: "support",
        support: "bilan-mensuel",
        version: 2,
        motif: "Titre imprécis",
      }),
    ).resolves.toEqual(resultat);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "donner_avis",
        projet: "ventes",
        avis: "bas",
        cible: "support",
        support: "bilan-mensuel",
        version: 2,
        motif: "Titre imprécis",
      },
    });
  });

  it("remonte le refus du serveur quand ok vaut false", async () => {
    const message = "Avis refusé : un avis bas demande un motif.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(
      donnerAvis({
        projet: "ventes",
        avis: "bas",
        cible: "reponse",
        message: "msg-1",
        motif: "",
      }),
    ).rejects.toThrow(message);
  });
});
