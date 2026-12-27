import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 48 (client du graphe `projet`) : `lib/projets.ts` gagne `apercuSource(projet, table)` pour
// le volet « Aperçu » de la rubrique Données (action `apercu_source`).
// Chargé par transtypage du module : tant que la fonction manque, les tests échouent à l'exécution
// sans casser `tsc`.

interface ApercuSource {
  colonnes: string[];
  lignes: (Record<string, unknown> | unknown[])[];
}

interface ModuleClientApercu {
  apercuSource: (projet: string, table: string) => Promise<ApercuSource>;
}

const client = () => projets as unknown as Partial<ModuleClientApercu> as ModuleClientApercu;

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  projets.definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => projets.definirClient(undefined));

describe("apercuSource côté client (spec 48)", () => {
  // Bug attrapé : mauvais nom d'action ou arguments mal nommés vers le graphe `projet`.
  it("appelle apercu_source avec projet et table et rend colonnes et lignes", async () => {
    const apercu: ApercuSource = {
      colonnes: ["ville", "ca"],
      lignes: [
        ["Paris", "150"],
        ["Lyon", "110"],
      ],
    };
    const wait = clientSimule({ ok: true, erreur: null, resultat: apercu });

    await expect(client().apercuSource("ventes", "commandes")).resolves.toEqual(apercu);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "apercu_source", projet: "ventes", table: "commandes" },
    });
  });

  // Bug attrapé : un refus du serveur (table inconnue) est avalé au lieu d'être remonté à l'écran.
  it("propage le message d'erreur quand le serveur refuse la table", async () => {
    clientSimule({ ok: false, erreur: "Source inconnue : absente.", resultat: null });

    await expect(client().apercuSource("ventes", "absente")).rejects.toThrow(
      "Source inconnue : absente.",
    );
  });
});
