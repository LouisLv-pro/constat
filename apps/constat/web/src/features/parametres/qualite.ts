import type { CompteRenduQualite, Contrat, TestContrat } from "@/lib/projets";

// Spec 27 (interface) : compte rendu d'un dépôt et tests proposés, en logique pure.

export interface LigneCompteRendu {
  genre: "derive" | "test";
  texte: string;
  /** Un test bloquant en échec : l'interface le dit en toutes lettres, pas seulement en couleur. */
  bloquantEnEchec: boolean;
}

const NON_FAIT = {
  derive: "dérive non faite (délai dépassé)",
  test: "tests non faits (délai dépassé)",
};

/** Dérive d'abord, puis résultats des tests, puis tests retirés. */
export function lignesCompteRendu(
  compteRendu: CompteRenduQualite,
  tests: TestContrat[],
): LigneCompteRendu[] {
  const lignes: LigneCompteRendu[] = [];
  const { derive, qualite } = compteRendu;

  if (derive.etat === "non_faite") {
    lignes.push({ genre: "derive", texte: NON_FAIT.derive, bloquantEnEchec: false });
  } else {
    for (const constat of derive.constats ?? []) {
      lignes.push({ genre: "derive", texte: constat.detail, bloquantEnEchec: false });
    }
    if (derive.etat === "erreur") {
      lignes.push({
        genre: "derive",
        texte: "dérive non calculée (erreur)",
        bloquantEnEchec: false,
      });
    }
  }

  if (qualite.etat === "non_faite") {
    lignes.push({ genre: "test", texte: NON_FAIT.test, bloquantEnEchec: false });
  } else if (qualite.etat === "erreur") {
    lignes.push({ genre: "test", texte: "tests non lancés (erreur)", bloquantEnEchec: false });
  } else {
    const bloquants = new Set(tests.filter((t) => t.severite === "bloquant").map((t) => t.id));
    for (const resultat of qualite.resultats) {
      lignes.push({
        genre: "test",
        texte: resultat.constate,
        bloquantEnEchec: resultat.etat === "echec" && bloquants.has(resultat.id),
      });
    }
    for (const retire of qualite.retires) {
      lignes.push({ genre: "test", texte: retire.raison, bloquantEnEchec: false });
    }
  }
  return lignes;
}

/** Copie du contrat : tests déclarés, puis tests proposés cochés (ordre de la proposition). */
export function contratAvecTestsCoches<C extends Pick<Contrat, "tests">>(
  contrat: C,
  proposes: TestContrat[],
  coches: readonly number[],
): C {
  const ajoutes = proposes.filter((_, indice) => coches.includes(indice));
  return { ...contrat, tests: [...(contrat.tests ?? []), ...ajoutes] };
}

/** Copie du contrat sans ce test (spec 107) : retrouvé par son `id`, donné à l'enregistrement. */
export function contratSansTest<C extends Pick<Contrat, "tests">>(
  contrat: C,
  test: TestContrat,
): C {
  const tests = (contrat.tests ?? []).filter((t) => t.id === undefined || t.id !== test.id);
  return { ...contrat, tests };
}

/** Envoie les tests cochés ; sans test coché, n'appelle rien. */
export async function enregistrerTestsCoches<C extends Pick<Contrat, "tests">>(
  contrat: C,
  proposes: TestContrat[],
  coches: readonly number[],
  definirContrat: (contrat: C) => Promise<unknown>,
): Promise<unknown> {
  const nouveau = contratAvecTestsCoches(contrat, proposes, coches);
  if (nouveau.tests?.length === contrat.tests?.length) return undefined;
  return definirContrat(nouveau);
}

/** Libellé lisible d'un test : « unique sur id », « valeurs admises de ville »… */
export function libelleTest(test: TestContrat): string {
  const colonne = test.colonne ?? "";
  switch (test.type) {
    case "non_nul":
      return `non nul sur ${colonne}`;
    case "unique":
      return `unique sur ${(test.colonnes ?? []).join(", ")}`;
    case "plage": {
      const bornes = [
        test.min !== undefined ? `min ${test.min}` : "",
        test.max !== undefined ? `max ${test.max}` : "",
      ].filter(Boolean);
      return `plage de ${colonne} (${bornes.join(", ")})`;
    }
    case "valeurs_admises":
      return `valeurs admises de ${colonne} (${(test.valeurs ?? []).join(", ")})`;
    case "lignes_min":
      return `au moins ${test.minimum ?? 0} lignes`;
    case "fraicheur":
      return `${colonne} vieille de ${test.jours ?? 0} jours au plus`;
    case "reference":
      return `${test.relation?.de ?? ""} existe dans ${test.relation?.vers ?? ""}`;
  }
}

export const LIBELLE_SEVERITE: Record<TestContrat["severite"], string> = {
  bloquant: "bloquant",
  avertissement: "avertissement",
};
