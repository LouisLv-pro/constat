import { afterEach, describe, expect, it, vi } from "vitest";
import {
  comparerVersions,
  definirClient,
  exporterMethode,
  restaurerVersion,
  type ComparaisonVersions,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

const COMPARAISON: ComparaisonVersions = {
  version_a: 1,
  version_b: 2,
  textes: [
    {
      chemin: "sections[0].diapositives[0].titre",
      etat: "modifie",
      avant: "Lyon gagne 12 %",
      apres: "Lyon gagne 9 %",
    },
  ],
  analyses: [{ id: "ca-par-ville", etat: "changee", lignes_avant: 3, lignes_apres: 4 }],
  structure: {
    sections_avant: 1,
    sections_apres: 1,
    diapositives_avant: 2,
    diapositives_apres: 2,
  },
};

describe("versions et finitions du support (spec 47)", () => {
  it("appelle comparer_versions avec version_a et version_b et rend la comparaison", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: COMPARAISON });

    await expect(comparerVersions("ventes", "bilan", 1, 2)).resolves.toEqual(COMPARAISON);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "comparer_versions",
        projet: "ventes",
        support: "bilan",
        version_a: 1,
        version_b: 2,
      },
    });
  });

  it("relaye la raison du serveur quand comparer_versions refuse (version sans rejeu.json)", async () => {
    const message = "Version 1 sans rejeu.json : comparaison impossible.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(comparerVersions("ventes", "bilan", 1, 2)).rejects.toThrow(
      expect.objectContaining({ message }),
    );
  });

  it("appelle restaurer_version et rend la fiche de la nouvelle version restaurée", async () => {
    const fiche = {
      support: "bilan",
      version: 3,
      titre: "Bilan",
      diapositives: 4,
      avertissements: [],
      origine: "restauration" as const,
      publie_le: "2026-11-14T12:00:00+00:00",
    };
    const wait = clientSimule({ ok: true, erreur: null, resultat: fiche });

    await expect(restaurerVersion("ventes", "bilan", 1)).resolves.toEqual(fiche);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "restaurer_version", projet: "ventes", support: "bilan", version: 1 },
    });
  });

  it("relaye le refus de restaurer_version quand la version ne peut pas être restaurée", async () => {
    const message = "Version 1 sans rejeu.json : restauration impossible.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(restaurerVersion("ventes", "bilan", 1)).rejects.toThrow(
      expect.objectContaining({ message }),
    );
  });

  it("appelle exporter_methode et extrait le texte Markdown", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: { markdown: "# Méthode\n" } });

    await expect(exporterMethode("ventes", "bilan", 2)).resolves.toBe("# Méthode\n");
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "exporter_methode", projet: "ventes", support: "bilan", version: 2 },
    });
  });

  it("relaye le refus de exporter_methode quand la méthode est indisponible", async () => {
    const message = "Version 1 sans rejeu.json : méthode indisponible.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(exporterMethode("ventes", "bilan", 1)).rejects.toThrow(
      expect.objectContaining({ message }),
    );
  });
});
