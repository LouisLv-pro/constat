// Spec 72 : logique pure de la rubrique Fournisseurs et de la boîte d'ajout, sans DOM ni réseau
// (les appels sont reçus en paramètre). La valeur d'une clé ne quitte jamais la saisie : ni état
// d'interface, ni brouillon, ni `localStorage`.
import type {
  CarteFournisseur,
  SorteFournisseur,
  TestFournisseur,
  TuileFournisseur,
} from "@/lib/projets";
import type { ReponseEssai } from "@/lib/fournisseurs";
import { messageErreur } from "@/lib/ui";
import { normaliser } from "./rubriques";

export type Pastille = "success" | "mute" | "error" | "warning";

export interface EtatAffiche {
  texte: string;
  pastille: Pastille;
}

export interface CarteAffichee {
  id: string;
  nom: string;
  /** « local », « personnalisé », « fichier » ou null (natif, préréglage distant). */
  mention: string | null;
  etat: EtatAffiche;
  /** « trousseau », « environnement » ou "". */
  source: string;
  /** « …4f2a » ou "". */
  fin: string;
  modelesActifs: string;
}

export const BOUTON_AJOUT = "Ajouter un fournisseur";
export const ENCADRE_VIDE =
  "Aucun fournisseur branché. Sans fournisseur, l'agent ne peut pas répondre.";

const ORDRE_SORTES: readonly SorteFournisseur[] = [
  "natif",
  "prereglage",
  "personnalise",
  "fichier",
];

type CarteLue = Pick<
  CarteFournisseur,
  "id" | "nom" | "sorte" | "locale" | "cle_requise" | "cle" | "test" | "modeles_actifs"
>;

/** Mention de sorte affichée à côté du nom. */
export function mentionSorte(carte: Pick<CarteFournisseur, "sorte" | "locale">): string | null {
  if (carte.sorte === "personnalise") return "personnalisé";
  if (carte.sorte === "fichier") return "fichier";
  if (carte.sorte === "prereglage" && carte.locale) return "local";
  return null;
}

/** « 2 modèles actifs », « 1 modèle actif », « aucun modèle actif ». */
export function texteModelesActifs(nombre: number): string {
  if (nombre === 0) return "aucun modèle actif";
  return nombre === 1 ? "1 modèle actif" : `${nombre} modèles actifs`;
}

/** L'état d'une carte, selon le tableau de la spec : le texte est toujours là. */
export function etatCarte(carte: CarteLue, enCours: boolean): EtatAffiche {
  if (enCours) return { texte: "Test en cours…", pastille: "mute" };
  if (carte.cle_requise && !carte.cle.presente) return { texte: "Clé absente", pastille: "mute" };
  const test = carte.test;
  if (!test || test.etat === "non_testee") return { texte: "Non testée", pastille: "mute" };
  if (test.etat === "prete") return { texte: "Prête", pastille: "success" };
  if (test.etat === "refusee" || test.classe === "cle_refusee") {
    return { texte: "Clé refusée par le fournisseur", pastille: "error" };
  }
  if (test.classe === "quota") return { texte: "Quota ou crédit épuisé", pastille: "warning" };
  if (test.classe === "reseau") {
    const texte = carte.locale
      ? "Le serveur ne répond pas : vérifie qu'il tourne"
      : "Le serveur ne répond pas";
    return { texte, pastille: "warning" };
  }
  if (test.classe === "cle_absente") return { texte: "Clé absente", pastille: "mute" };
  return { texte: test.message || "Échec du dernier test", pastille: "warning" };
}

/** Ce que la ligne repliée d'une carte affiche. */
export function carteAffichee(carte: CarteLue, enCours = false): CarteAffichee {
  return {
    id: carte.id,
    nom: carte.nom,
    mention: mentionSorte(carte),
    etat: etatCarte(carte, enCours),
    source: carte.cle.presente ? (carte.cle.source ?? "") : "",
    fin: carte.cle.presente && carte.cle.fin ? `…${carte.cle.fin}` : "",
    modelesActifs: texteModelesActifs(carte.modeles_actifs),
  };
}

/** Les cartes rangées par sorte (natifs, préréglages, personnalisés, fichier), ordre reçu gardé. */
export function rangerCartes<C extends Pick<CarteFournisseur, "sorte">>(cartes: readonly C[]): C[] {
  return ORDRE_SORTES.flatMap((sorte) => cartes.filter((c) => c.sorte === sorte));
}

/** La rubrique : cartes affichées, encadré de la rubrique vide (sinon null), bouton principal. */
export function rubriqueFournisseurs(cartes: readonly CarteLue[]): {
  cartes: CarteAffichee[];
  encadre: string | null;
  bouton: string;
} {
  return {
    cartes: rangerCartes(cartes).map((c) => carteAffichee(c)),
    encadre: cartes.length === 0 ? ENCADRE_VIDE : null,
    bouton: BOUTON_AJOUT,
  };
}

/**
 * « Tester » d'une carte dont l'adresse affichée n'est pas enregistrée : la route d'essai, qui ne
 * garde rien. La clé du trousseau n'y va pas (seulement à une adresse enregistrée) : un refus de
 * clé dit alors que le serveur répond, pas que la clé est mauvaise.
 */
export async function essayerAdresse(
  adresse: string,
  essayer: (corps: Record<string, unknown>) => Promise<ReponseEssai>,
): Promise<TestFournisseur> {
  const reponse = await essayer({ adresse });
  if ("modeles" in reponse) return { etat: "prete", classe: null, teste_le: null, message: "" };
  if (reponse.erreur === "cle_refusee") {
    const message = "Le serveur répond et demande la clé : enregistre l'adresse, puis teste";
    return { etat: "erreur", classe: null, teste_le: null, message };
  }
  return { etat: "erreur", classe: reponse.erreur, teste_le: null, message: reponse.message };
}

/** Peut-on retirer ce fournisseur depuis l'app ? Personnalisé et préréglage local seulement. */
export function estRetirable(carte: Pick<CarteFournisseur, "sorte" | "locale" | "cle_requise">) {
  return (
    carte.sorte === "personnalise" ||
    (carte.sorte === "prereglage" && carte.locale && !carte.cle_requise)
  );
}

// --- Boîte d'ajout ------------------------------------------------------------------------------

export const ID_COMPATIBLE = "compatible";

export interface TuileAjout {
  id: string;
  nom: string;
  ligne: string;
  /** La tuile du registre, sinon null (« Compatible OpenAI »). */
  registre: TuileFournisseur | null;
}

type TuileLue = Pick<TuileFournisseur, "id" | "nom" | "locale" | "cle_requise"> &
  Partial<TuileFournisseur>;

const TUILE_COMPATIBLE = {
  id: ID_COMPATIBLE,
  nom: "Compatible OpenAI",
  ligne: "Adresse et clé de ton choix",
};

function ligneTuile(tuile: TuileLue): string {
  if (tuile.cle_requise) return "Clé API";
  return tuile.locale ? "Local, sans clé" : "Sans clé";
}

/**
 * Les tuiles de l'étape 1 : sans les fournisseurs déjà configurés, filtrées par la recherche
 * (casse et accents ignorés), « Compatible OpenAI » en dernier.
 */
export function tuilesAjout(
  tuiles: readonly TuileLue[],
  configures: readonly string[],
  recherche: string,
): TuileAjout[] {
  const cherche = normaliser(recherche);
  const garde = (nom: string) => !cherche || normaliser(nom).includes(cherche);
  const liste: TuileAjout[] = tuiles
    .filter((t) => !configures.includes(t.id) && garde(t.nom))
    .map((t) => ({
      id: t.id,
      nom: t.nom,
      ligne: ligneTuile(t),
      registre: {
        sorte: "prereglage",
        adresse: null,
        variable_cle: null,
        page_cles: null,
        ...t,
      },
    }));
  if (garde(TUILE_COMPATIBLE.nom)) liste.push({ ...TUILE_COMPATIBLE, registre: null });
  return liste;
}

/** Identifiant déduit du nom : minuscules sans accent, chiffres, tirets ; 32 caractères au plus. */
export function identifiantDepuisNom(nom: string): string {
  const brut = nom
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return brut.slice(0, 32).replace(/-+$/, "");
}

/** `mon-proxy` → `CONSTAT_CLE_MON_PROXY`, la variable dérivée d'un personnalisé. */
export function variablePersonnalise(id: string): string {
  return `CONSTAT_CLE_${id.toUpperCase().replace(/-/g, "_")}`;
}

/** Saisie de l'étape 2. `cle` ne vit que là, le temps de l'essai ou de l'enregistrement. */
export interface SaisieAjout {
  sorte: SorteFournisseur | "compatible";
  /** Natif ou préréglage : son identifiant dans le registre. */
  fournisseur?: string;
  /** Natif ou préréglage avec clé : sa variable. */
  variable?: string;
  nom?: string;
  id?: string;
  adresse?: string;
  cle: string;
}

export interface Annonce {
  role: "status" | "alert";
  texte: string;
}

function estPersonnalise(saisie: SaisieAjout): boolean {
  return saisie.sorte === "personnalise" || saisie.sorte === "compatible";
}

function corpsEssai(saisie: SaisieAjout): Record<string, unknown> {
  const corps: Record<string, unknown> =
    estPersonnalise(saisie) || (saisie.adresse && !saisie.variable)
      ? { adresse: saisie.adresse ?? "" }
      : { fournisseur: saisie.fournisseur };
  // Une clé vide ne part pas : la route refuserait une valeur vide.
  if (saisie.cle) corps.valeur = saisie.cle;
  return corps;
}

/** « Tester » de l'étape 2 : la route d'essai, rien n'est gardé. */
export async function testerAjout(
  saisie: SaisieAjout,
  essayer: (corps: Record<string, unknown>) => Promise<ReponseEssai>,
): Promise<{ annonce: Annonce }> {
  try {
    const reponse = await essayer(corpsEssai(saisie));
    if ("modeles" in reponse) {
      const n = reponse.modeles;
      return {
        annonce: {
          role: "status",
          texte: `Connexion réussie : ${n} modèle${n > 1 ? "s" : ""}`,
        },
      };
    }
    return { annonce: { role: "alert", texte: reponse.message || reponse.erreur } };
  } catch (e) {
    return { annonce: { role: "alert", texte: messageErreur(e) } };
  }
}

export interface DependancesAjout {
  ajouter: (id: string, nom: string, adresse: string, cleRequise: boolean) => Promise<unknown>;
  enregistrerCle: (nom: string, valeur: string) => Promise<unknown>;
  /** Test d'un natif (un appel d'un token). */
  tester: (id: string) => Promise<unknown>;
  /** Catalogue ; `actualiser` interroge le fournisseur (c'est le test d'un compatible). */
  catalogue: (id: string, actualiser: boolean) => Promise<unknown>;
}

export interface ResultatAjout {
  /** La boîte se ferme. */
  ferme: boolean;
  /** Carte à ouvrir dépliée. */
  carte: string | null;
  /** Section de la carte à montrer. */
  section: "modeles" | "connexion" | null;
  /** Contenu du champ de clé après coup : toujours vide. */
  champ: string;
  erreur: string | null;
}

/** La variable de clé d'un personnalisé ajouté : lue dans la réponse, sinon dérivée. */
function variableAjoutee(reponse: unknown, id: string): string {
  const lue = reponse as {
    variable_cle?: unknown;
    fournisseurs?: { id: string; variable_cle?: unknown }[];
  } | null;
  if (typeof lue?.variable_cle === "string" && lue.variable_cle) return lue.variable_cle;
  const carte = lue?.fournisseurs?.find((c) => c.id === id);
  if (typeof carte?.variable_cle === "string" && carte.variable_cle) return carte.variable_cle;
  return variablePersonnalise(id);
}

/**
 * « Enregistrer » : ajoute le fournisseur (personnalisé, préréglage local), puis pose la clé par
 * la route (jamais avant : le nom n'est dans la liste blanche qu'une fois le fournisseur ajouté),
 * puis teste et charge le catalogue. Ne demande pas d'avoir testé.
 */
export async function enregistrerAjout(
  saisie: SaisieAjout,
  { ajouter, enregistrerCle, tester, catalogue }: DependancesAjout,
): Promise<ResultatAjout> {
  const personnalise = estPersonnalise(saisie);
  const id = personnalise
    ? saisie.id || identifiantDepuisNom(saisie.nom ?? "")
    : (saisie.fournisseur ?? "");
  const cle = saisie.cle.trim();
  let variable = saisie.variable ?? null;

  if (personnalise || !saisie.variable) {
    try {
      const reponse = await ajouter(id, saisie.nom ?? id, saisie.adresse ?? "", cle !== "");
      if (personnalise && cle) variable = variableAjoutee(reponse, id);
    } catch (e) {
      return { ferme: false, carte: null, section: null, champ: "", erreur: messageErreur(e) };
    }
  }
  if (variable && cle) {
    try {
      await enregistrerCle(variable, cle);
    } catch (e) {
      // Le fournisseur personnalisé est déjà ajouté : sa carte s'ouvre sur Connexion avec l'erreur.
      const ferme = personnalise;
      return {
        ferme,
        carte: ferme ? id : null,
        section: ferme ? "connexion" : null,
        champ: "",
        erreur: messageErreur(e),
      };
    }
  }
  try {
    if (saisie.sorte === "natif") {
      await tester(id);
      await catalogue(id, true);
    } else {
      await catalogue(id, true);
    }
  } catch {
    // L'échec du test se lit sur la carte (son état) : l'enregistrement a réussi.
  }
  return { ferme: true, carte: id, section: "modeles", champ: "", erreur: null };
}

/** La saisie après fermeture de la boîte : la clé est vidée. */
export function fermerAjout(saisie: SaisieAjout): SaisieAjout {
  return { ...saisie, cle: "" };
}
