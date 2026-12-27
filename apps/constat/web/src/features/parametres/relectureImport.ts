// Spec 53 : relecture par champ d'un contrat importé (ODCS ou dbt). Fonctions pures.
// Un import ne s'applique jamais seul : le serveur propose, l'utilisateur coche. Un champ déjà
// rempli ou décidé par l'utilisateur n'est jamais coché par défaut ; `sensible` ne se retire pas
// et un rôle n'est jamais proposé.
import type { TermeGlossaire, TestContrat } from "@/lib/projets";

/** Glossaire du projet et table de la source : sert à ne proposer que les synonymes nouveaux. */
export interface ContexteGlossaire {
  table: string;
  termes: TermeGlossaire[];
}

const SYNONYMES = "synonymes";

function formeTexte(texte: string): string {
  return texte.trim().toLocaleLowerCase("fr");
}

function termesLiesA(contexte: ContexteGlossaire, nom: string): TermeGlossaire[] {
  const lien = `${contexte.table}.${nom}`;
  return contexte.termes.filter((t) => t.colonnes.includes(lien));
}

/** Proposition rendue par `importer_contrat` : seulement ce que le fichier porte. */
export interface PropositionImport {
  source: { titre?: string; description?: string; grain?: string };
  colonnes: {
    nom: string;
    libelle?: string;
    description?: string;
    sensible?: boolean;
    synonymes?: string[];
  }[];
  cle: string[];
  tests: TestContrat[];
  rejets: string[];
}

/** Ce que la relecture lit et écrit du contrat. */
export interface ContratImportable {
  titre: string;
  description: string;
  grain: string;
  cle?: string[];
  origine_cle?: string;
  tests?: TestContrat[];
  colonnes: {
    nom: string;
    libelle: string;
    description: string;
    sensible: boolean;
    origines?: Record<string, string>;
  }[];
}

export interface ElementImport {
  /** `titre`, `description`, `grain`, `cle`, `colonnes.<nom>.<champ>` ou `tests.<index>`. */
  chemin: string;
  actuel: unknown;
  propose: unknown;
  coche: boolean;
}

const CHAMPS_SOURCE = ["titre", "description", "grain"] as const;
const CHAMPS_TEXTE_COLONNE = ["libelle", "description"] as const;

/** Colonne et champ d'un chemin `colonnes.<nom>.<champ>` : le nom peut contenir un point. */
export function decouperCheminImport(chemin: string): { nom: string; champ: string } | null {
  const prefixe = "colonnes.";
  if (!chemin.startsWith(prefixe)) return null;
  const reste = chemin.slice(prefixe.length);
  const point = reste.lastIndexOf(".");
  if (point < 0) return null;
  return { nom: reste.slice(0, point), champ: reste.slice(point + 1) };
}

function vide(valeur: string | null | undefined): boolean {
  return valeur === undefined || valeur === null || valeur === "";
}

function memeListe(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

/**
 * Identité d'un test de qualité : type, colonnes (ou relation) et arguments. Ni `id` ni
 * `severite` n'y entrent : le même test avec une autre sévérité reste le même test.
 */
export function empreinteTest(test: TestContrat): string {
  const colonnes = [
    ...(test.colonne !== undefined ? [test.colonne] : []),
    ...(test.colonnes ?? []),
  ];
  return JSON.stringify([
    test.type,
    colonnes.sort(),
    test.relation ? [test.relation.de, test.relation.vers] : null,
    test.min ?? null,
    test.max ?? null,
    test.valeurs ? [...test.valeurs].sort() : null,
    test.minimum ?? null,
    test.jours ?? null,
  ]);
}

/** Éléments à relire, dans l'ordre : source, clé, colonnes, tests. */
export function elementsImportARelire(
  contrat: ContratImportable,
  proposition: PropositionImport,
  glossaire: ContexteGlossaire = { table: "", termes: [] },
): ElementImport[] {
  const elements: ElementImport[] = [];

  for (const cle of CHAMPS_SOURCE) {
    const propose = proposition.source[cle];
    if (propose === undefined) continue;
    const actuel = contrat[cle] ?? "";
    elements.push({ chemin: cle, actuel, propose, coche: vide(actuel) });
  }

  const cleActuelle = contrat.cle ?? [];
  if (proposition.cle.length > 0 && !memeListe(proposition.cle, cleActuelle)) {
    elements.push({
      chemin: "cle",
      actuel: cleActuelle,
      propose: proposition.cle,
      coche: contrat.origine_cle !== "utilisateur",
    });
  }

  const dejaVues = new Set<string>();
  for (const colonne of proposition.colonnes) {
    const existante = contrat.colonnes.find((c) => c.nom === colonne.nom);
    if (!existante) continue;
    for (const champ of CHAMPS_TEXTE_COLONNE) {
      const propose = colonne[champ];
      const chemin = `colonnes.${colonne.nom}.${champ}`;
      if (propose === undefined || dejaVues.has(chemin)) continue;
      dejaVues.add(chemin);
      const actuel = existante[champ] ?? "";
      elements.push({ chemin, actuel, propose, coche: vide(actuel) });
    }
    const chemin = `colonnes.${colonne.nom}.sensible`;
    if (colonne.sensible === true && !existante.sensible && !dejaVues.has(chemin)) {
      dejaVues.add(chemin);
      elements.push({
        chemin,
        actuel: false,
        propose: true,
        coche: existante.origines?.sensible !== "utilisateur",
      });
    }
    // Synonymes : proposés au glossaire (spec 53), seulement ceux qui n'y sont pas déjà.
    const cheminSynonymes = `colonnes.${colonne.nom}.${SYNONYMES}`;
    if (colonne.synonymes && !dejaVues.has(cheminSynonymes)) {
      const lies = termesLiesA(glossaire, colonne.nom);
      const connus = new Set(lies.flatMap((t) => [t.terme, ...t.synonymes]).map(formeTexte));
      const nouveaux: string[] = [];
      for (const synonyme of colonne.synonymes) {
        const forme = formeTexte(synonyme);
        if (forme === "" || connus.has(forme)) continue;
        connus.add(forme);
        nouveaux.push(synonyme.trim());
      }
      if (nouveaux.length > 0) {
        dejaVues.add(cheminSynonymes);
        elements.push({
          chemin: cheminSynonymes,
          actuel: lies.flatMap((t) => t.synonymes),
          propose: nouveaux,
          coche: true,
        });
      }
    }
  }

  // Un test déjà au contrat (même identité) est montré, décoché, et jamais ajouté deux fois.
  const presents = new Set((contrat.tests ?? []).map(empreinteTest));
  proposition.tests.forEach((test, index) => {
    const doublon = presents.has(empreinteTest(test));
    elements.push({
      chemin: `tests.${index}`,
      actuel: doublon ? test : null,
      propose: test,
      coche: !doublon,
    });
  });

  return elements;
}

/** Vrai si un élément `tests.<i>` n'ajouterait qu'un test déjà au contrat. */
export function estTestDejaPresent(contrat: ContratImportable, element: ElementImport): boolean {
  if (!element.chemin.startsWith("tests.")) return false;
  const presents = new Set((contrat.tests ?? []).map(empreinteTest));
  return presents.has(empreinteTest(element.propose as TestContrat));
}

const CHAMPS_LISIBLES: Record<string, string> = {
  titre: "Titre",
  description: "Description",
  grain: "Grain",
  cle: "Clé",
  libelle: "libellé",
  sensible: "sensible",
  synonymes: "synonymes (glossaire)",
};

/** Libellé lisible d'un chemin : `colonnes.ca.libelle` devient « ca : libellé ». */
export function libelleElementImport(chemin: string): string {
  if (chemin.startsWith("tests.")) return `Test de qualité ${Number(chemin.slice(6)) + 1}`;
  const colonne = decouperCheminImport(chemin);
  if (colonne) return `${colonne.nom} : ${CHAMPS_LISIBLES[colonne.champ] ?? colonne.champ}`;
  return CHAMPS_LISIBLES[chemin] ?? chemin;
}

/** Valeur d'un élément en texte (jamais interprétée) : liste, test, booléen ou texte. */
export function texteValeurImport(valeur: unknown): string {
  if (valeur === null || valeur === undefined || valeur === "") return "(vide)";
  if (typeof valeur === "boolean") return valeur ? "oui" : "non";
  if (Array.isArray(valeur)) return valeur.length === 0 ? "(vide)" : valeur.join(", ");
  if (typeof valeur === "object") return resumeTest(valeur as TestContrat);
  return String(valeur);
}

function resumeTest(test: TestContrat): string {
  const portee = test.relation
    ? `${test.relation.de} vers ${test.relation.vers}`
    : [...(test.colonne !== undefined ? [test.colonne] : []), ...(test.colonnes ?? [])].join(", ");
  const arguments_: string[] = [];
  if (test.min !== undefined) arguments_.push(`min ${test.min}`);
  if (test.max !== undefined) arguments_.push(`max ${test.max}`);
  if (test.valeurs) arguments_.push(`valeurs : ${test.valeurs.join(", ")}`);
  if (test.minimum !== undefined) arguments_.push(`minimum ${test.minimum}`);
  if (test.jours !== undefined) arguments_.push(`${test.jours} jours`);
  return [test.type, portee, ...arguments_, test.severite].filter((p) => p !== "").join(" · ");
}

/** Vrai si le champ a été décidé par l'utilisateur (décoché par défaut pour cette raison). */
export function decideParUtilisateur(contrat: ContratImportable, chemin: string): boolean {
  if (chemin === "cle") return contrat.origine_cle === "utilisateur";
  const colonne = decouperCheminImport(chemin);
  if (colonne?.champ !== "sensible") return false;
  return contrat.colonnes.find((c) => c.nom === colonne.nom)?.origines?.sensible === "utilisateur";
}

/** Vrai si l'élément est une proposition de synonymes (elle va au glossaire, pas au contrat). */
export function estElementSynonymes(element: ElementImport): boolean {
  return decouperCheminImport(element.chemin)?.champ === SYNONYMES;
}

/** Vrai si au moins un élément coché s'écrit dans le contrat (et pas seulement au glossaire). */
export function toucheAuContrat(elements: ElementImport[]): boolean {
  return elements.some((e) => e.coche && !estElementSynonymes(e));
}

/**
 * Glossaire à envoyer à `definir_termes` : les synonymes cochés rejoignent le terme déjà lié à la
 * colonne, sinon le terme du même nom (qui se lie à la colonne), sinon un terme neuf nommé d'après
 * le libellé de la colonne. Rend `null` si rien n'est coché. Ne modifie pas `glossaire`.
 */
export function appliquerSynonymesImport(
  glossaire: ContexteGlossaire,
  elements: ElementImport[],
  libelles: Record<string, string> = {},
): TermeGlossaire[] | null {
  const cochees = elements.filter((e) => e.coche && estElementSynonymes(e));
  if (cochees.length === 0) return null;
  const termes = structuredClone(glossaire.termes);
  for (const element of cochees) {
    const cible = decouperCheminImport(element.chemin);
    if (!cible) continue;
    const lien = `${glossaire.table}.${cible.nom}`;
    const nouveaux = element.propose as string[];
    const nom = libelles[cible.nom]?.trim() || cible.nom;
    let terme =
      termes.find((t) => t.colonnes.includes(lien)) ??
      termes.find((t) => formeTexte(t.terme) === formeTexte(nom));
    if (!terme) {
      terme = { terme: nom, definition: "", synonymes: [], formule: "", colonnes: [] };
      termes.push(terme);
    }
    if (!terme.colonnes.includes(lien)) terme.colonnes.push(lien);
    const connus = new Set([terme.terme, ...terme.synonymes].map(formeTexte));
    for (const synonyme of nouveaux) {
      if (connus.has(formeTexte(synonyme))) continue;
      connus.add(formeTexte(synonyme));
      terme.synonymes.push(synonyme);
    }
  }
  return termes;
}

/** Phrase qui explique pourquoi l'import est bloqué, ou `null` s'il peut se faire. */
export function raisonImportBloque(brouillonModifie: boolean): string | null {
  return brouillonModifie
    ? "La fiche a des modifications non enregistrées. Enregistre-les ou abandonne-les avant d'importer : l'import s'applique au contrat enregistré."
    : null;
}

/** Contrat à envoyer à `definir_contrat` : seuls les éléments cochés sont appliqués. */
export function appliquerSelectionImport<C extends ContratImportable>(
  contrat: C,
  elements: ElementImport[],
): C {
  const resultat = structuredClone(contrat);
  const presents = new Set((resultat.tests ?? []).map(empreinteTest));
  for (const element of elements) {
    if (!element.coche) continue;
    const { chemin, propose } = element;
    if (chemin === "titre" || chemin === "description" || chemin === "grain") {
      resultat[chemin] = propose as string;
    } else if (chemin === "cle") {
      resultat.cle = [...(propose as string[])];
    } else if (chemin.startsWith("tests.")) {
      const test = propose as TestContrat;
      const empreinte = empreinteTest(test);
      if (presents.has(empreinte)) continue;
      presents.add(empreinte);
      const nouveau: TestContrat = { ...test };
      delete nouveau.id;
      resultat.tests = [...(resultat.tests ?? []), nouveau];
    } else {
      const cible = decouperCheminImport(chemin);
      const colonne = cible ? resultat.colonnes.find((c) => c.nom === cible.nom) : undefined;
      if (!cible || !colonne) continue;
      if (cible.champ === "libelle" || cible.champ === "description") {
        colonne[cible.champ] = propose as string;
      } else if (cible.champ === "sensible" && propose === true) {
        colonne.sensible = true;
      }
    }
  }
  return resultat;
}
