// Harnais des tests d'un tableau de bord (spec 112) : réponses à la forme du contrat, et un faux
// graphe `projet` dont le test règle l'ordre des réponses. Pas un fichier de test.
import { act } from "@testing-library/react";
import { vi } from "vitest";
import type { Graphique } from "@/features/visionneuse/types";
import {
  definirClient,
  type ChoixFiltre,
  type FiltreLu,
  type TableauLu,
  type VignetteLue,
} from "@/lib/projets";

export function chiffre(valeur: number): Graphique {
  return {
    chemin: "",
    analyse: "ca",
    composition: "chiffre_cle",
    candidates: ["chiffre_cle", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: null, valeurs: ["ca"], serie: null, unites: { ca: null } },
    mise_en_avant: null,
    donnees: { libelle: null, valeur },
  };
}

export function vignette(titre: string, champs: Partial<VignetteLue> = {}): VignetteLue {
  return {
    id: titre,
    titre,
    place: { colonne: 1, ligne: 1, largeur: 6, hauteur: 1 },
    etat: "pret",
    graphique: chiffre(1),
    polarite: null,
    colonnes: ["ca"],
    lignes: [["1"]],
    description: null,
    sql: null,
    mentions: [],
    erreur: null,
    ...champs,
  };
}

export const VILLE: FiltreLu = {
  id: "f1",
  libelle: "Ville",
  genre: "valeurs",
  actif: true,
  raison: null,
  options: ["Lyon", "Paris", "Nîmes"].map((valeur) => ({ valeur, lignes: 10 })),
  valeurs: [],
  retirees: 0,
};
export const PERIODE: FiltreLu = {
  id: "f2",
  libelle: "Période",
  genre: "periode",
  actif: true,
  raison: null,
  periode: "12_mois",
  debut: "2025-12-01",
  fin: "2026-11-30",
  bornes: { debut: "2024-01-01", fin: "2026-11-30" },
};

export function tableau(champs: Partial<TableauLu> = {}): TableauLu {
  return {
    id: "ventes",
    titre: "Ventes",
    version: 1,
    donnees_du: "2026-12-26T14:02:00+00:00",
    alertes: [],
    onglets: [
      { id: "o1", titre: "Vue d'ensemble", grille: "equilibree" },
      { id: "o2", titre: "Produits", grille: "equilibree" },
    ],
    onglet: "o1",
    filtres: [VILLE, PERIODE],
    vignettes: [vignette("CA")],
    ...champs,
  };
}

export interface Demande {
  tableau: string;
  onglet?: string;
  filtres?: Record<string, ChoixFiltre>;
  repondre: (lu: TableauLu) => Promise<void>;
  refuser: (erreur: string) => Promise<void>;
}

/** Chaque lecture attend que le test y réponde, dans l'ordre qu'il veut. */
export function fauxAgent(): Demande[] {
  const demandes: Demande[] = [];
  definirClient({
    runs: {
      wait: (_fil, _assistant, charge) =>
        new Promise((rendre) => {
          demandes.push({
            ...(charge?.input as Pick<Demande, "tableau" | "onglet" | "filtres">),
            repondre: (lu) =>
              act(async () =>
                rendre({ ok: true, erreur: null, resultat: { tableau_de_bord: lu } }),
              ),
            refuser: (erreur) => act(async () => rendre({ ok: false, erreur, resultat: null })),
          });
        }),
    },
  });
  return demandes;
}

export type Entree = Record<string, unknown> & { action: string };

/** Un faux graphe `projet` qui répond par action. Une erreur levée est un refus ; rend ce qu'il reçoit. */
export function agentParAction(reponses: Record<string, (entree: Entree) => unknown>): Entree[] {
  const recues: Entree[] = [];
  definirClient({
    runs: {
      wait: async (_fil, _assistant, charge) => {
        const entree = charge?.input as Entree;
        recues.push(entree);
        try {
          const resultat = (await reponses[entree.action]?.(entree)) ?? null;
          return { ok: true, erreur: null, resultat };
        } catch (e) {
          return { ok: false, erreur: (e as Error).message, resultat: null };
        }
      },
    },
  });
  return recues;
}

/** jsdom ne mesure rien : tout élément observé fait `largeur` sur 300 px. */
export function mesurer(largeur: number) {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private rappel: ResizeObserverCallback) {}
      observe(cible: Element) {
        const entree = { target: cible, contentRect: { width: largeur, height: 300 } };
        this.rappel([entree as ResizeObserverEntry], this as unknown as ResizeObserver);
      }
      unobserve() {}
      disconnect() {}
    },
  );
}
