import { afterEach, describe, expect, it, vi } from "vitest";
import {
  octetsDepuisBase64,
  nomFichierSur,
  libelleExportProjet,
} from "@/features/parametres/archive";
import {
  definirClient,
  definirContrat,
  exporterProjet,
  importerContrat,
  type Contrat,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

describe("interopérabilité (spec 53)", () => {
  it("envoie le fichier à importer_contrat avec son nom et son contenu base64", async () => {
    const proposition = { source: {}, colonnes: [], cle: [], tests: [], rejets: [] };
    const wait = clientSimule({ ok: true, erreur: null, resultat: proposition });

    await expect(importerContrat("ventes", "t1", "contrat.yaml", "QUJD")).resolves.toEqual(
      proposition,
    );
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "importer_contrat",
        projet: "ventes",
        table: "t1",
        nom_fichier: "contrat.yaml",
        contenu_b64: "QUJD",
      },
    });
  });

  it("garde le message du serveur quand le fichier est refusé", async () => {
    clientSimule({ ok: false, erreur: "Extension non prise en charge.", resultat: null });

    await expect(importerContrat("ventes", "t1", "x.txt", "QQ==")).rejects.toThrow(
      "Extension non prise en charge.",
    );
  });

  it("appelle exporter_projet et rend l'archive", async () => {
    const archive = { nom_fichier: "ventes-okf.zip", contenu_b64: "UEs=", fiches: 3 };
    const wait = clientSimule({ ok: true, erreur: null, resultat: archive });

    await expect(exporterProjet("ventes")).resolves.toEqual(archive);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "exporter_projet", projet: "ventes" },
    });
  });

  it("envoie origine « import » à definir_contrat, et rien sans elle", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: null });
    const contrat = { table: "t1" } as Contrat;

    await definirContrat("ventes", "t1", contrat, "import");
    await definirContrat("ventes", "t1", contrat);

    expect(wait).toHaveBeenNthCalledWith(1, null, "projet", {
      input: {
        action: "definir_contrat",
        projet: "ventes",
        table: "t1",
        contrat,
        origine: "import",
      },
    });
    expect(wait).toHaveBeenNthCalledWith(2, null, "projet", {
      input: { action: "definir_contrat", projet: "ventes", table: "t1", contrat },
    });
  });

  it("décode l'archive base64 en octets et assainit le nom de fichier", () => {
    expect(Array.from(octetsDepuisBase64("UEsDBA=="))).toEqual([0x50, 0x4b, 0x03, 0x04]);
    expect(nomFichierSur("../../etc/passwd", "x.zip")).toBe(".._.._etc_passwd");
    expect(nomFichierSur("..", "x.zip")).toBe("x.zip");
    expect(libelleExportProjet(1)).toBe("1 fiche exportée, sans les données.");
    expect(libelleExportProjet(4)).toBe("4 fiches exportées, sans les données.");
  });
});
