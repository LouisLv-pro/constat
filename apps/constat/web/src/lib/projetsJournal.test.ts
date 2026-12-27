import { afterEach, describe, expect, it, vi } from "vitest";
import {
  definirClient,
  exporterCas,
  lireJournal,
  type EvenementJournal,
  type LectureJournal,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

const EVENEMENT_REFUS: EvenementJournal = {
  quand: "2026-12-01T09:12:03Z",
  type: "refus_support",
  fil: "fil-1",
  details: { motif: "chiffres", regles: [] },
};

const LECTURE: LectureJournal = {
  trente_jours: {
    requetes: 5,
    refus_requetes: 1,
    part_refus_requetes: 0.2,
    supports: 2,
    part_refus_premier_essai: { chiffres: 0.5 },
    textes_reecrits: 1,
    textes_reecrits_par_support: 0.5,
    part_supports_certifies: 0.5,
    avis_hauts: 1,
    avis_bas: 0,
  },
  depuis_le_debut: {
    requetes: 10,
    refus_requetes: 2,
    part_refus_requetes: 0.2,
    supports: 4,
    part_refus_premier_essai: { chiffres: 0.25 },
    textes_reecrits: 3,
    textes_reecrits_par_support: 0.75,
    part_supports_certifies: 0.5,
    avis_hauts: 2,
    avis_bas: 1,
  },
  derniers: [EVENEMENT_REFUS],
};

describe("journal local (spec 32)", () => {
  it("appelle lire_journal avec le projet et rend la lecture", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: LECTURE });

    await expect(lireJournal("ventes")).resolves.toEqual(LECTURE);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_journal", projet: "ventes" },
    });
  });

  it("appelle exporter_cas avec le projet et l'événement et rend le chemin relatif", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: "cas/2026-12-01-1.json" });

    await expect(exporterCas("ventes", EVENEMENT_REFUS)).resolves.toBe("cas/2026-12-01-1.json");
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "exporter_cas", projet: "ventes", evenement: EVENEMENT_REFUS },
    });
  });

  it("remonte le refus du serveur quand une version réécrite n'a pas de rejeu", async () => {
    const message = "Version sans rejeu : impossible d'exporter ce texte réécrit.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(
      exporterCas("ventes", {
        quand: "2026-12-01T10:00:00Z",
        type: "texte_reecrit",
        fil: null,
        details: { support: "bilan", version: 1, chemins: ["titre"] },
      }),
    ).rejects.toThrow(message);
  });
});
