// Spec 83, « Flux vivant du tour » : raisonnement, appels en préparation, progression de
// `composer_support`, tampon du texte et chronomètre de la ligne d'état. Fonctions pures, sans
// minuteur : le temps est un argument (`maintenant`, en millisecondes).

type Bloc = Record<string, unknown>;

function estObjet(valeur: unknown): valeur is Bloc {
  return typeof valeur === "object" && valeur !== null;
}

function blocsDe(message: unknown): Bloc[] {
  if (!estObjet(message) || !Array.isArray(message.content)) return [];
  return message.content.filter(estObjet);
}

/** Le texte du raisonnement d'un message : blocs `reasoning` (DeepSeek, flux) ou `thinking`
 * (Anthropic), sinon `additional_kwargs.reasoning_content` (message relu). `""` s'il n'y en a pas. */
export function raisonnementDe(message: unknown): string {
  const morceaux: string[] = [];
  for (const bloc of blocsDe(message)) {
    if (bloc.type === "reasoning" && typeof bloc.reasoning === "string" && bloc.reasoning !== "") {
      morceaux.push(bloc.reasoning);
    } else if (
      bloc.type === "thinking" &&
      typeof bloc.thinking === "string" &&
      bloc.thinking !== ""
    ) {
      morceaux.push(bloc.thinking);
    }
  }
  if (morceaux.length > 0) return morceaux.join("");
  if (estObjet(message) && estObjet(message.additional_kwargs)) {
    const lu = message.additional_kwargs.reasoning_content;
    if (typeof lu === "string") return lu;
  }
  return "";
}

function aDuTexte(message: unknown): boolean {
  if (!estObjet(message)) return false;
  if (typeof message.content === "string") return message.content.trim() !== "";
  return blocsDe(message).some(
    (bloc) => bloc.type === "text" && typeof bloc.text === "string" && bloc.text.trim() !== "",
  );
}

const TYPES_APPEL = new Set(["tool_call", "tool_use", "tool_call_chunk", "server_tool_call_chunk"]);

function aUnAppel(message: unknown): boolean {
  if (!estObjet(message)) return false;
  for (const cle of ["tool_calls", "tool_call_chunks"] as const) {
    const liste = message[cle];
    if (Array.isArray(liste) && liste.length > 0) return true;
  }
  return blocsDe(message).some(
    (bloc) => typeof bloc.type === "string" && TYPES_APPEL.has(bloc.type),
  );
}

/** Vrai tant que le message n'a que du raisonnement (ni texte, ni appel d'outil, même partiel). */
export function reflexionEnCours(message: unknown): boolean {
  if (raisonnementDe(message) === "") return false;
  return !aDuTexte(message) && !aUnAppel(message);
}

export interface ChronoReflexion {
  /** Dernier état connu du message ; `maintenant` en millisecondes. */
  morceau: (message: unknown, maintenant: number) => void;
  /** Durée en millisecondes, `null` tant que la réflexion continue ou sans raisonnement. */
  dureeMs: () => number | null;
}

/** Mesure la réflexion d'un message : du premier morceau de raisonnement au premier morceau de
 * texte ou d'appel d'outil. Un message vu pour la première fois déjà suivi de texte ou d'un appel
 * (reprise d'un tour, message arrivé d'un bloc) n'a pas de durée mesurable : `null`, pas 0 s. */
export function creerChronoReflexion(): ChronoReflexion {
  let debut: number | null = null;
  let fin: number | null = null;
  let mesurable = true;
  return {
    morceau(message, maintenant) {
      if (fin !== null || !mesurable) return;
      if (raisonnementDe(message) === "") return;
      const suivie = aDuTexte(message) || aUnAppel(message);
      if (debut === null) {
        if (suivie) {
          mesurable = false;
          return;
        }
        debut = maintenant;
      }
      if (suivie) fin = maintenant;
    },
    dureeMs() {
      return debut !== null && fin !== null ? fin - debut : null;
    },
  };
}

/** « A réfléchi pendant 12 s », ou « A réfléchi » sans durée (fil rechargé). */
export function libelleReflexionFinie(dureeMs: number | null): string {
  if (dureeMs === null) return "A réfléchi";
  const secondes = Math.max(0, Math.floor(dureeMs / 1000));
  return `A réfléchi pendant ${secondes} s`;
}

export interface AppelEnPreparation {
  id: string;
  nom: string;
  argsPartiels: string;
}

function chaineArgs(args: unknown): string {
  if (typeof args === "string") return args;
  if (args === undefined || args === null) return "";
  try {
    return JSON.stringify(args);
  } catch {
    return "";
  }
}

/** Les appels dont le nom est connu dans le flux et qui ne sont pas encore dans les appels
 * assemblés (`stream.toolCalls`). Les `tool_calls` du message déjà assemblés mais pas encore
 * exécutés en font partie, pour éviter un trou entre le message et l'outil. */
export function appelsEnPreparation(
  message: unknown,
  assembles: readonly { callId: string }[],
): AppelEnPreparation[] {
  if (!estObjet(message)) return [];
  const dejaAssembles = new Set(assembles.map((appel) => appel.callId));
  const morceaux: unknown[] =
    Array.isArray(message.tool_call_chunks) && message.tool_call_chunks.length > 0
      ? message.tool_call_chunks
      : blocsDe(message).filter((bloc) => bloc.type === "tool_call_chunk");
  const parId = new Map<string, { nom: string; args: string }>();
  for (const brut of morceaux) {
    if (!estObjet(brut)) continue;
    const id = typeof brut.id === "string" && brut.id !== "" ? brut.id : null;
    if (!id) continue;
    const entree = parId.get(id) ?? { nom: "", args: "" };
    const nom = typeof brut.name === "string" && brut.name !== "" ? brut.name : entree.nom;
    parId.set(id, { nom, args: entree.args + chaineArgs(brut.args) });
  }
  const sortie: AppelEnPreparation[] = [];
  for (const [id, { nom, args }] of parId) {
    if (dejaAssembles.has(id) || nom === "") continue;
    sortie.push({ id, nom, argsPartiels: args });
  }
  // Appels déjà assemblés dans le message mais pas encore dans `stream.toolCalls`.
  const vus = new Set(parId.keys());
  const candidats: { id: unknown; name: unknown; args: unknown }[] = [];
  if (Array.isArray(message.tool_calls)) {
    for (const appel of message.tool_calls) {
      if (estObjet(appel)) candidats.push({ id: appel.id, name: appel.name, args: appel.args });
    }
  }
  for (const bloc of blocsDe(message)) {
    if (bloc.type === "tool_call" || bloc.type === "tool_use") {
      candidats.push({ id: bloc.id, name: bloc.name, args: bloc.args ?? bloc.input });
    }
  }
  for (const appel of candidats) {
    const id = typeof appel.id === "string" && appel.id !== "" ? appel.id : null;
    const nom = typeof appel.name === "string" ? appel.name : "";
    if (!id || nom === "" || dejaAssembles.has(id) || vus.has(id)) continue;
    vus.add(id);
    sortie.push({ id, nom, argsPartiels: chaineArgs(appel.args) });
  }
  return sortie;
}

interface CadreJson {
  type: "objet" | "tableau";
  /** La clé sous laquelle ce conteneur est ouvert dans son objet parent, sinon `null`. */
  cle: string | null;
  /** Objet : la dernière clé lue, en attente de sa valeur. */
  cleEnAttente: string | null;
  /** Objet : les clés déjà lues. */
  cles: Set<string>;
}

/** Une diapositive qui dessine une analyse : un graphique (une comparaison compte pour un). */
function estGraphique(diapositive: CadreJson): boolean {
  return diapositive.cles.has("analyse") || diapositive.cles.has("analyses");
}

/**
 * Progression de `composer_support` lue dans des arguments JSON partiels : sections déjà fermées
 * dans le tableau `sections` de premier niveau, graphiques déjà fermés (diapositives de ces
 * sections qui nomment une analyse), taille écrite. Ne lève jamais, même sur un JSON coupé.
 */
export function progressionDetaillee(argsPartiels: string): {
  sections: number;
  graphiques: number;
  caracteres: number;
} {
  const caracteres = argsPartiels.length;
  let sections = 0;
  let graphiques = 0;
  const pile: CadreJson[] = [];
  const ouvrir = (type: CadreJson["type"]) => {
    const parent = pile[pile.length - 1];
    const cle = parent?.type === "objet" ? parent.cleEnAttente : null;
    if (parent?.type === "objet") parent.cleEnAttente = null;
    pile.push({ type, cle, cleEnAttente: null, cles: new Set() });
  };
  let i = 0;
  while (i < argsPartiels.length) {
    const c = argsPartiels[i];
    if (c === '"') {
      let j = i + 1;
      let brute = "";
      let fermee = false;
      while (j < argsPartiels.length) {
        const d = argsPartiels[j];
        if (d === "\\") {
          brute += d;
          j += 1;
          if (j < argsPartiels.length) {
            brute += argsPartiels[j];
            j += 1;
          }
          continue;
        }
        if (d === '"') {
          fermee = true;
          break;
        }
        brute += d;
        j += 1;
      }
      if (!fermee) break;
      let k = j + 1;
      while (k < argsPartiels.length && /\s/.test(argsPartiels[k] ?? "")) k += 1;
      const sommet = pile[pile.length - 1];
      if (sommet?.type === "objet") {
        if (argsPartiels[k] === ":") {
          sommet.cleEnAttente = brute;
          sommet.cles.add(brute);
        } else {
          sommet.cleEnAttente = null;
        }
      }
      i = j + 1;
      continue;
    }
    if (c === "{" || c === "[") {
      ouvrir(c === "{" ? "objet" : "tableau");
      i += 1;
      continue;
    }
    if (c === "}") {
      // Pile attendue : racine, `sections`, section[, `diapositives`, diapositive].
      const [racine, tableauSections, section, tableauDiapositives, diapositive] = pile;
      const dansSections =
        racine?.type === "objet" &&
        tableauSections?.type === "tableau" &&
        tableauSections.cle === "sections" &&
        section?.type === "objet";
      if (dansSections && pile.length === 3) sections += 1;
      if (
        dansSections &&
        pile.length === 5 &&
        tableauDiapositives?.type === "tableau" &&
        tableauDiapositives.cle === "diapositives" &&
        diapositive?.type === "objet" &&
        estGraphique(diapositive)
      ) {
        graphiques += 1;
      }
      pile.pop();
      i += 1;
      continue;
    }
    if (c === "]") {
      pile.pop();
      i += 1;
      continue;
    }
    i += 1;
  }
  return { sections, graphiques, caracteres };
}

/** `progressionDetaillee` sans les graphiques : sections fermées et taille écrite. */
export function progressionComposition(argsPartiels: string): {
  sections: number;
  caracteres: number;
} {
  const { sections, caracteres } = progressionDetaillee(argsPartiels);
  return { sections, caracteres };
}

export interface TamponTexte {
  /** Le texte reçu en entier (cumulé) à l'instant `maintenant`. */
  recevoir: (texteRecu: string, maintenant: number) => void;
  /** Le texte à montrer à l'image `maintenant`. */
  avancer: (maintenant: number) => string;
  /** Fin du flux : tout le texte reçu est montré désormais. */
  finir: () => string;
}

const RATTRAPAGE_MS = 300;
const VITESSE_PLANCHER = 0.06; // caractères par milliseconde
const ECART_MAX_MS = 64;

/** Tampon du texte : ne montre jamais plus que le texte reçu, ne recule jamais, rattrape le
 * retard en environ 300 ms. Le temps est passé en argument, aucune horloge lue ici. `dejaMontre` :
 * le texte déjà à l'écran à la création (reprise d'un tour), montré tel quel, sans être réécrit. */
export function creerTamponTexte(dejaMontre = ""): TamponTexte {
  let recu = dejaMontre;
  let montre = dejaMontre.length;
  let vitesse = VITESSE_PLANCHER;
  let dernierInstant: number | null = null;
  let fini = false;

  function avancer(maintenant: number): string {
    if (fini) return recu;
    const precedent = dernierInstant;
    dernierInstant = maintenant;
    if (montre < recu.length) {
      // Écart borné : un onglet en arrière-plan ne libère pas tout d'un coup à son retour.
      const ecoule =
        precedent === null ? 0 : Math.min(ECART_MAX_MS, Math.max(0, maintenant - precedent));
      const pas = Math.max(vitesse * ecoule, 1);
      montre = Math.min(recu.length, montre + pas);
    }
    return recu.slice(0, Math.floor(montre));
  }

  return {
    recevoir(texteRecu, maintenant) {
      const recuAvant = recu.length;
      recu = texteRecu;
      if (fini) {
        montre = texteRecu.length;
        return;
      }
      const retard = Math.max(0, recu.length - montre);
      vitesse = Math.max(retard / RATTRAPAGE_MS, VITESSE_PLANCHER);
      // L'horloge du tampon repart seulement s'il n'avait plus rien à montrer : sinon un morceau
      // reçu entre deux images effacerait le temps écoulé depuis la dernière image.
      if (dernierInstant === null || montre >= recuAvant) dernierInstant = maintenant;
    },
    avancer,
    finir() {
      fini = true;
      montre = recu.length;
      return recu;
    },
  };
}

/** « Réflexion · 4 s » : secondes entières écoulées depuis `debut`. */
export function texteChronometre(texte: string, debut: number, maintenant: number): string {
  const secondes = Math.max(0, Math.floor((maintenant - debut) / 1000));
  return `${texte} · ${secondes} s`;
}
