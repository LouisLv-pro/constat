import { describe, expect, it } from "vitest";
import type { OrigineModele } from "@/features/chat/selecteurModele";
import type { ListeModeles, ModeleCatalogue } from "@/lib/projets";

// Spec 94 : ce que l'interface tire de `defaut_etat`, calculé par Python (`lister_modeles`).
// Module pur `features/modeleDefaut/modeleDefaut.ts`, chargé à l'exécution : tant qu'il manque,
// chaque test échoue, pas la compilation.

interface DefautEtat {
  etat: "pret" | "a_choisir" | "indisponible" | "aucun_modele" | "aucun_fournisseur";
  raison: string | null;
  fixe: boolean;
}

type CatalogueTest = ListeModeles & { defaut_etat?: DefautEtat };

interface ModuleModeleDefaut {
  etatDefaut: (catalogue: CatalogueTest | null) => DefautEtat | null;
  raisonEnvoiBloque: (
    catalogue: CatalogueTest | null,
    origine: OrigineModele,
    sensible: boolean,
  ) => string | null;
}

const CHEMIN = "./modeleDefaut";

async function charger(): Promise<ModuleModeleDefaut> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleModeleDefaut;
}

function modele(
  id: string,
  nom: string,
  fournisseur: { id: string; nom: string },
  plus: Partial<ModeleCatalogue> = {},
): ModeleCatalogue {
  return {
    id,
    nom,
    statut: "courant",
    cache: "aucun",
    prix: { entree: 3, sortie: 15 },
    capacites_inconnues: false,
    capacites: {
      appel_outils: true,
      choix_outil: true,
      niveaux_raisonnement: [],
      fenetre: null,
      sortie_max: null,
    },
    permis: true,
    locale: false,
    raisonnement: { niveau: null, ignore: false },
    fournisseur,
    disponible: true,
    raison: null,
    ...plus,
  };
}

const OPUS = modele("anthropic:claude-opus-5-5", "Opus 5.5", { id: "anthropic", nom: "Anthropic" });
const LOCAL = modele(
  "ollama:qwen",
  "Qwen local",
  { id: "ollama", nom: "Ollama" },
  { locale: true },
);
const A_CHOISIR: DefautEtat = { etat: "a_choisir", raison: null, fixe: false };
const PRET: DefautEtat = { etat: "pret", raison: null, fixe: false };

function catalogue(
  modeles: ModeleCatalogue[],
  defaut: string,
  defaut_etat?: DefautEtat,
): CatalogueTest {
  return {
    modeles,
    fichier_utilisateur: "absent",
    defaut,
    niveau_raisonnement: null,
    budget_cout_par_fil: null,
    cles: {},
    ...(defaut_etat ? { defaut_etat } : {}),
  };
}

describe("etatDefaut", () => {
  // Bug attrapé : un ancien serveur, qui ne rend pas `defaut_etat`, affiche la carte sans fin ; ou
  // la carte clignote à l'ouverture, avant l'arrivée du catalogue.
  it("ne rend rien à l'état prêt, sans état et sans catalogue, sinon l'état du serveur", async () => {
    const { etatDefaut } = await charger();

    expect(etatDefaut(catalogue([OPUS], OPUS.id, PRET))).toBeNull();
    expect(etatDefaut(catalogue([OPUS], OPUS.id))).toBeNull();
    expect(etatDefaut(null)).toBeNull();
    expect(etatDefaut(catalogue([OPUS], OPUS.id, A_CHOISIR))).toEqual(A_CHOISIR);
  });
});

describe("raisonEnvoiBloque", () => {
  // Bug attrapé : l'envoi reste bloqué alors qu'un modèle est choisi pour la conversation ; ou un
  // projet sensible sans modèle local reçoit deux messages contradictoires (spec 34).
  it("ne bloque que l'envoi au modèle par défaut quand il reste à choisir", async () => {
    const { raisonEnvoiBloque } = await charger();
    const aChoisir = catalogue([OPUS], OPUS.id, A_CHOISIR);
    const avecLocal = catalogue([OPUS, LOCAL], OPUS.id, A_CHOISIR);

    expect(raisonEnvoiBloque(aChoisir, "defaut", false)).toMatch(/modèle/i);
    expect(raisonEnvoiBloque(avecLocal, "defaut", true)).toMatch(/modèle/i);
    for (const origine of ["fil", "projet", "agent"] as const) {
      expect(raisonEnvoiBloque(aChoisir, origine, false), origine).toBeNull();
    }
    expect(raisonEnvoiBloque(aChoisir, "defaut", true)).toBeNull();
    expect(raisonEnvoiBloque(catalogue([OPUS], OPUS.id, PRET), "defaut", false)).toBeNull();
  });
});
