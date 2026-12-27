// Logique pure de la spec 25 (interface) : champs « à confirmer » et additivité d'une mesure.

interface ColonneEnrichie {
  nom: string;
  role: string;
  additivite?: string;
  non_additive_sur?: string;
  origines?: Record<string, string>;
}

interface ContratEnrichi {
  cle?: string[];
  origine_cle?: string;
  colonnes: ColonneEnrichie[];
}

/** Chemins des champs dont l'origine n'est pas `utilisateur` : `cle`, puis `colonnes.<nom>.<champ>`. */
export function champsAConfirmer(contrat: ContratEnrichi): string[] {
  const chemins: string[] = [];
  if ((contrat.cle?.length ?? 0) > 0 && (contrat.origine_cle ?? "regle") !== "utilisateur") {
    chemins.push("cle");
  }
  for (const colonne of contrat.colonnes) {
    for (const [champ, origine] of Object.entries(colonne.origines ?? {})) {
      if (origine !== "utilisateur") chemins.push(`colonnes.${colonne.nom}.${champ}`);
    }
  }
  return chemins;
}

/** Copie du contrat où chaque origine vaut `utilisateur`, valeurs inchangées. */
export function toutConfirmer<T extends ContratEnrichi>(contrat: T): T {
  return {
    ...contrat,
    origine_cle: "utilisateur",
    colonnes: contrat.colonnes.map((colonne) => ({
      ...colonne,
      origines: Object.fromEntries(
        Object.keys(colonne.origines ?? {}).map((champ) => [champ, "utilisateur"]),
      ),
    })),
  };
}

/** `semi_additive` exige la colonne sur laquelle la mesure ne se somme pas. */
export function erreurAdditivite(colonne: ColonneEnrichie): string | null {
  if (colonne.additivite === "semi_additive" && !colonne.non_additive_sur) {
    return `Choisis la colonne sur laquelle ${colonne.nom} ne se somme pas.`;
  }
  return null;
}

/**
 * Unicité à afficher près de la clé du brouillon. `cle_unique` du profil porte sur la clé
 * enregistrée : si le brouillon la change, l'unicité n'est vérifiée qu'à l'enregistrement.
 */
export function uniciteDeLaCle(
  cleBrouillon: string[],
  cleEnregistree: string[],
  cleUnique: boolean | null | undefined,
): "unique" | "non_unique" | "a_verifier" | null {
  if (cleBrouillon.length === 0) return null;
  const identique =
    cleBrouillon.length === cleEnregistree.length &&
    cleBrouillon.every((nom, i) => nom === cleEnregistree[i]);
  if (!identique) return "a_verifier";
  if (cleUnique === true) return "unique";
  if (cleUnique === false) return "non_unique";
  return null;
}

/** Faux tant qu'une mesure a une erreur d'additivité. */
export function enregistrable(contrat: ContratEnrichi): boolean {
  return contrat.colonnes.every((c) => c.role !== "mesure" || erreurAdditivite(c) === null);
}
