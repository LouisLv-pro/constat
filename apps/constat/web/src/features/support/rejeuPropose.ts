// Spec 47 : rejeu proposé sous une source redéposée et dans l'en-tête d'un support. Logique pure.
import { nomsSources } from "@/features/parametres/automatisations";

export const MAX_PROPOSITIONS_SOURCE = 3;

export interface AutomatisationRejeu {
  id: string;
  titre: string;
  support: string;
  sources?: unknown;
  derniere_execution: string | null;
  sources_plus_recentes?: boolean;
}

export interface ControleQualiteRejeu {
  controle_le: string;
  empreinte: string;
  resultats: { id: number; etat: "ok" | "echec" | "erreur"; constate: string }[];
}

export interface ContratOuvertRejeu {
  contrat: {
    table: string;
    tests?: { id?: number; type: string; severite: "bloquant" | "avertissement" }[];
  };
}

export interface LigneRejeuSource {
  automatisationId: string;
  titre: string;
  texte: string;
  rejouable: boolean;
  raisonBlocage: string | null;
}

export interface PropositionsSource {
  lignes: LigneRejeuSource[];
  autres: number;
  libelleAutres: string | null;
}

export interface BandeauRejeuSupport {
  automatisationId: string;
  texte: string;
  rejouable: boolean;
  raisonBlocage: string | null;
}

function raisonBlocagePourTables(
  tables: readonly string[],
  qualite?: Record<string, ControleQualiteRejeu>,
  contrats?: Record<string, ContratOuvertRejeu>,
): string | null {
  if (!qualite || !contrats) return null;

  for (const table of tables) {
    const controle = qualite[table];
    const tests = contrats[table]?.contrat.tests;
    if (!controle || !tests || tests.length === 0) continue;

    const bloquants = new Set<number>();
    for (const test of tests) {
      if (test.severite === "bloquant" && test.id !== undefined) {
        bloquants.add(test.id);
      }
    }
    if (bloquants.size === 0) continue;

    const echec = controle.resultats.find((r) => r.etat !== "ok" && bloquants.has(r.id));
    if (echec) {
      return echec.constate || `Test bloquant en échec sur ${table}`;
    }
  }
  return null;
}

/**
 * Automatisations qui attendent `table` : au plus 3 lignes, puis « et n autres ».
 * Un test bloquant de qualité en échec sur l'une des sources attendues remplace le bouton par sa raison.
 */
export function propositionsPourSource(
  table: string,
  automatisations: readonly AutomatisationRejeu[],
  qualite?: Record<string, ControleQualiteRejeu>,
  contrats?: Record<string, ContratOuvertRejeu>,
  /** Spec 71 : tables archivées ; une automatisation qui en lit une n'est pas rejouable. */
  archivees: readonly string[] = [],
): PropositionsSource {
  const correspondantes = automatisations.filter((auto) =>
    nomsSources(auto.sources).includes(table),
  );
  const affichees = correspondantes.slice(0, MAX_PROPOSITIONS_SOURCE);
  const autres = Math.max(0, correspondantes.length - MAX_PROPOSITIONS_SOURCE);

  const lignes: LigneRejeuSource[] = affichees.map((auto) => {
    const tables = nomsSources(auto.sources);
    const raisonBlocage = tables.some((t) => archivees.includes(t))
      ? "source archivée"
      : raisonBlocagePourTables(tables, qualite, contrats);
    return {
      automatisationId: auto.id,
      titre: auto.titre,
      texte: `"${auto.titre}" utilise cette source.`,
      rejouable: raisonBlocage === null,
      raisonBlocage,
    };
  });

  return {
    lignes,
    autres,
    libelleAutres: autres > 0 ? `et ${autres} ${autres === 1 ? "autre" : "autres"}` : null,
  };
}

/**
 * Bandeau de rejeu dans l'en-tête d'un support issu d'une automatisation dont une source a été
 * redéposée (`sources_plus_recentes === true`). `null` sinon.
 */
export function bandeauRejeuSupport(
  fiche: { support: string; automatisation?: string },
  automatisations: readonly AutomatisationRejeu[],
  qualite?: Record<string, ControleQualiteRejeu>,
  contrats?: Record<string, ContratOuvertRejeu>,
): BandeauRejeuSupport | null {
  const auto = fiche.automatisation
    ? automatisations.find((a) => a.id === fiche.automatisation)
    : automatisations.find((a) => a.support === fiche.support && a.sources_plus_recentes);

  if (!auto || !auto.sources_plus_recentes) return null;

  const raisonBlocage = raisonBlocagePourTables(nomsSources(auto.sources), qualite, contrats);
  return {
    automatisationId: auto.id,
    texte: "Données plus récentes disponibles.",
    rejouable: raisonBlocage === null,
    raisonBlocage,
  };
}
