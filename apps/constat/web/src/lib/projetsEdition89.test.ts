import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient } from "@/lib/projets";

// Spec 89 : l'édition en cours passe par deux actions du graphe `projet`, `apercu_edition` (rend le
// support sans rien écrire) et `publier_edition` (une seule version), avec
// `projet, support, version, changements`.
// Forme fixée : `apercuEdition(projet, support, version, changements)` et
// `publierEdition(projet, support, version, changements)` dans `lib/projets.ts`, via `appeler`.
// Chargé à l'exécution : tant que ces exports manquent, chaque test échoue, pas la compilation.

type Appel = (
  projet: string,
  support: string,
  version: number,
  changements: Record<string, unknown>[],
) => Promise<unknown>;

interface ModuleEdition {
  apercuEdition: Appel;
  publierEdition: Appel;
}

const CHEMIN = "./projets";

async function charger(): Promise<ModuleEdition> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEdition;
}

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

const CHANGEMENTS = [
  { type: "texte", chemin: "sections[0].diapositives[0].titre", texte: "La Bretagne mène" },
  { type: "gabarit", chemin: "sections[0].diapositives[0]", gabarit: "chiffre_heros" },
  { type: "ordre", chemin: "sections[0].diapositives[1]", vers: "sections[0].diapositives[0]" },
];

afterEach(() => definirClient(undefined));

describe("actions de l'édition en cours", () => {
  // Bug attrapé : un mauvais nom d'action, la version affichée omise (le serveur ne peut plus
  // refuser une version périmée) ou les changements réordonnés.
  it.each([
    ["apercuEdition", "apercu_edition"],
    ["publierEdition", "publier_edition"],
  ] as const)(
    "%s envoie l'action %s avec la version et les changements dans l'ordre",
    async (fonction, action) => {
      const module = await charger();
      const wait = clientSimule({
        ok: true,
        erreur: null,
        resultat: { support: "bilan", version: 4 },
      });

      await module[fonction]("ventes", "bilan", 3, CHANGEMENTS);

      expect(wait.mock.calls[0]?.[2].input).toEqual({
        action,
        projet: "ventes",
        support: "bilan",
        version: 3,
        changements: CHANGEMENTS,
      });
    },
  );

  // Bug attrapé : le refus d'une version plus récente est avalé ; l'interface croit avoir publié.
  it("remonte le refus du serveur à la publication", async () => {
    const { publierEdition } = await charger();
    clientSimule({
      ok: false,
      erreur: "une version plus récente existe : rouvre le support",
      resultat: null,
    });

    await expect(publierEdition("ventes", "bilan", 3, CHANGEMENTS)).rejects.toThrow(
      "une version plus récente existe : rouvre le support",
    );
  });
});
