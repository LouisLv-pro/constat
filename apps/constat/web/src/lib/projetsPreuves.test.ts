import { afterEach, describe, expect, it, vi } from "vitest";
import {
  definirClient,
  estPreuvesNonDisponibles,
  lireAnalyse,
  lirePreuves,
  type AnalyseLue,
  type PreuvesDisponibles,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

const ANALYSE: AnalyseLue = {
  id: "evolution-par-ville",
  sql: "SELECT ville, evolution_pct FROM croissance ORDER BY ville",
  description: "Variation annuelle par ville",
  choix: { filtres: [], agregats: [] },
  avertissements: [],
  lignes: [
    { ville: "Lille", evolution_pct: 3 },
    { ville: "Lyon", evolution_pct: 12 },
  ],
};

const PREUVES: PreuvesDisponibles = {
  confiance: "verifie",
  preuves: [
    {
      chemin: "sections[0].diapositives[0].titre",
      nombres: [
        {
          nombre: "12 %",
          etat: "retrouve",
          cellules: [
            {
              analyse: "evolution-par-ville",
              colonne: "evolution_pct",
              ligne: 2,
              repere: { ville: "Lyon" },
            },
          ],
        },
      ],
    },
  ],
  provenance: {
    sources: [
      {
        table: "croissance",
        depose_le: "2026-11-02T09:00:00+00:00",
        empreinte: "abc123",
        lignes: 3,
        date_max: null,
      },
    ],
    analyses: [
      {
        id: "evolution-par-ville",
        calculee_le: "2026-11-02T09:05:00+00:00",
        certifiee: false,
        avertissements: [],
      },
    ],
    outils: { duckdb: "1.2.0", rendu: "0.4.0" },
  },
  analyses: [ANALYSE],
};

describe("preuves et analyses (spec 29)", () => {
  it("lirePreuves appelle lire_preuves avec projet, support et version", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: PREUVES });

    const resultat = await lirePreuves("ventes", "bilan", 2);

    expect(resultat).toEqual(PREUVES);
    expect(estPreuvesNonDisponibles(resultat)).toBe(false);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_preuves", projet: "ventes", support: "bilan", version: 2 },
    });
  });

  it("lirePreuves rend l'état non_disponibles sans lever pour une ancienne version", async () => {
    clientSimule({ ok: true, erreur: null, resultat: { etat: "non_disponibles" } });

    const resultat = await lirePreuves("ventes", "bilan", 1);

    expect(resultat).toEqual({ etat: "non_disponibles" });
    expect(estPreuvesNonDisponibles(resultat)).toBe(true);
  });

  it("lirePreuves lève le message du serveur sur un refus", async () => {
    clientSimule({ ok: false, erreur: "Version inconnue : v9.", resultat: null });

    await expect(lirePreuves("ventes", "bilan", 9)).rejects.toThrow("Version inconnue : v9.");
  });

  it("lireAnalyse appelle lire_analyse avec projet et analyse", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: ANALYSE });

    await expect(lireAnalyse("ventes", "evolution-par-ville")).resolves.toEqual(ANALYSE);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_analyse", projet: "ventes", analyse: "evolution-par-ville" },
    });
  });

  it("lireAnalyse lève le message du serveur pour une analyse inconnue", async () => {
    clientSimule({ ok: false, erreur: "Analyse inconnue : inconnue.", resultat: null });

    await expect(lireAnalyse("ventes", "inconnue")).rejects.toThrow("Analyse inconnue : inconnue.");
  });
});
