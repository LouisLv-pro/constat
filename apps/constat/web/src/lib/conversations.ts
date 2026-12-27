import { Client } from "@langchain/langgraph-sdk";
import { AGENT_URL, ASSISTANT_ID } from "@/lib/agent";
import {
  extraireExtrait,
  validerRecherche,
  type MessageRecherche,
} from "@/lib/rechercheConversations";

// Seul fichier qui appelle l'API des fils du SDK (décision 0002, spec 06). Les fils et leurs
// métadonnées (`projet`, `titre`, `titre_saisi`, `epingle`, `archive`) sont ceux du serveur
// LangGraph : aucune règle métier ici.

export interface Conversation {
  /** Identifiant du fil. */
  id: string;
  titre: string;
  /** Date ISO de la dernière activité du fil. */
  misAJour: string;
  /** Titre posé par l'utilisateur (spec 46) : le code n'y touche plus. */
  titreSaisi?: boolean;
  epingle?: boolean;
  archive?: boolean;
  /** Décision 0020 : clé d'ordre base 62 d'une conversation épinglée (métadonnée `ordre`). */
  ordre?: string;
  /** Le tour du fil n'est pas fini (statut `busy` du serveur). */
  enCours?: boolean;
  /** Spec 54 : id du fil dont celui-ci est la suite (relais), s'il en a un. */
  suiteDe?: string;
}

export const LONGUEUR_TITRE = 60;
export const LONGUEUR_TITRE_SAISI = 80;
export const MAX_CONVERSATIONS = 30;
export const MAX_EPINGLEES = 100;
export const MAX_FILS_RECHERCHE = 100;
export const MAX_RESULTATS_RECHERCHE = 20;
export const LECTURES_PARALLELES = 5;
export const PAGE_POINTS = 20;
const DELAI_ARRET_MS = 5000;

interface FilServeur {
  thread_id: string;
  updated_at: string;
  metadata?: Record<string, unknown> | null;
  status?: string;
}

interface EtatFil {
  values?: { messages?: unknown } | null;
}

interface PointFil extends EtatFil {
  checkpoint?: { checkpoint_id?: string | null } | null;
}

/** Ce que le front utilise du client du SDK : permet de le simuler dans les tests. */
export interface ClientFils {
  threads: {
    create(payload: { metadata: Record<string, unknown> }): Promise<FilServeur>;
    search(query: {
      metadata: Record<string, unknown>;
      ids?: string[];
      limit: number;
      offset?: number;
      sortBy: "updated_at";
      sortOrder: "desc";
      select: ("thread_id" | "updated_at" | "metadata" | "status")[];
    }): Promise<FilServeur[]>;
    update(threadId: string, payload: { metadata: Record<string, unknown> }): Promise<unknown>;
    getState(threadId: string): Promise<EtatFil>;
    delete(threadId: string): Promise<void>;
    /** Un fil par son id (le client du SDK l'a toujours ; absent des clients simulés anciens). */
    get?(threadId: string): Promise<FilServeur>;
    /** Nombre de fils (le client du SDK l'a toujours ; absent des clients simulés). */
    count?(query: { metadata: Record<string, unknown> }): Promise<number>;
    /** Points de reprise d'un fil, du plus récent au plus ancien (absent des clients simulés). */
    getHistory?(
      threadId: string,
      options: {
        limit: number;
        metadata: Record<string, unknown>;
        select: ("checkpoint" | "values.messages")[];
        before?: { configurable: { checkpoint_id: string } };
      },
    ): Promise<PointFil[]>;
  };
  /** Tours d'un fil (le client du SDK les a toujours ; absents des clients simulés). */
  runs?: {
    list(
      threadId: string,
      options: { signal: AbortSignal },
    ): Promise<{ run_id: string; status: string }[]>;
    cancel(
      threadId: string,
      runId: string,
      wait: boolean,
      action: "interrupt",
      options: { signal: AbortSignal },
    ): Promise<void>;
    create?(
      threadId: string,
      assistantId: string,
      options: { input: Record<string, unknown>; checkpointId?: string },
    ): Promise<unknown>;
  };
}

export interface PageConversations {
  conversations: Conversation[];
  /** Il reste des fils après cette page. */
  aPlus: boolean;
}

export interface ResultatRecherche {
  id: string;
  titre: string;
  misAJour: string;
  /** Extrait de 160 caractères au plus : du texte, jamais du HTML. */
  extrait: string;
}

export class ErreurConversation extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ErreurConversation";
  }
}

let client: ClientFils | undefined;

export function definirClient(autre: ClientFils | undefined) {
  client = autre;
}

function obtenirClient(): ClientFils {
  client ??= new Client({ apiUrl: AGENT_URL });
  return client;
}

async function appeler<T>(action: string, appel: () => Promise<T>): Promise<T> {
  try {
    return await appel();
  } catch {
    throw new ErreurConversation(
      `${action} impossible : le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur ${AGENT_URL}.`,
    );
  }
}

/** Premier message ramené à une ligne et coupé à 60 caractères. */
export function titreDepuis(message: string): string {
  const ligne = message.replace(/\s+/g, " ").trim();
  if (ligne.length <= LONGUEUR_TITRE) return ligne;
  return ligne.slice(0, LONGUEUR_TITRE - 1).trimEnd() + "…";
}

/** Crée le fil d'une conversation, avec le projet et le titre en métadonnées. */
export async function creerConversation(projet: string, message: string): Promise<string> {
  const fil = await appeler("Création de la conversation", () =>
    obtenirClient().threads.create({
      metadata: { projet, titre: titreDepuis(message) },
    }),
  );
  return fil.thread_id;
}

/**
 * Spec 54 : fil neuf ouvert par un relais. Les métadonnées `relais` (texte écrit par le code) et
 * `suite_de` (fil quitté) sont lues par le serveur à chaque tour ; le texte n'est jamais un message.
 */
export async function creerConversationRelais(metadata: {
  projet: string;
  titre: string;
  relais: string;
  suite_de: string;
}): Promise<string> {
  const fil = await appeler("Création de la conversation", () =>
    obtenirClient().threads.create({ metadata }),
  );
  return fil.thread_id;
}

function conversationDe(fil: FilServeur): Conversation {
  const metadata = fil.metadata ?? {};
  return {
    id: fil.thread_id,
    titre: typeof metadata.titre === "string" ? metadata.titre : "Sans titre",
    misAJour: fil.updated_at,
    titreSaisi: metadata.titre_saisi === true,
    epingle: metadata.epingle === true,
    archive: metadata.archive === true,
    ordre: typeof metadata.ordre === "string" ? metadata.ordre : undefined,
    enCours: fil.status === "busy",
    suiteDe: typeof metadata.suite_de === "string" ? metadata.suite_de : undefined,
  };
}

/**
 * Un fil par son id, pour les liens « Suite de » quand il n'est pas dans la première page de la
 * liste (spec 54). `null` si le fil est introuvable ou illisible.
 */
export async function lireFil(id: string): Promise<Conversation | null> {
  const client = obtenirClient();
  if (!client.threads.get) return null;
  try {
    return conversationDe(await client.threads.get(id));
  } catch {
    return null;
  }
}

/**
 * Les fils de ces ids qui existent encore : le serveur rend une liste plus courte, là où une lecture
 * par id d'un fil supprimé laisse une erreur 404 dans la console.
 */
export async function chercherFils(ids: string[]): Promise<Conversation[]> {
  const fils = await appeler("Lecture des conversations liées", () =>
    obtenirClient().threads.search({
      metadata: {},
      ids,
      limit: ids.length,
      sortBy: "updated_at",
      sortOrder: "desc",
      select: ["thread_id", "updated_at", "metadata", "status"],
    }),
  );
  return fils.map(conversationDe);
}

function messagesDe(etat: EtatFil): { id?: unknown }[] {
  const messages = etat.values?.messages;
  return Array.isArray(messages) ? (messages as { id?: unknown }[]) : [];
}

/** Un point de reprise du fil, et les ids des messages qu'il contient. */
export interface PointReprise {
  id: string;
  ids: string[];
}

/**
 * Point de reprise d'avant un message de l'utilisateur, pour relancer le fil de là : le plus récent
 * qui ne contient pas encore ce message. `null` s'il est introuvable.
 *
 * Chaque envoi pose un point `input`, avant d'ajouter ses messages : seuls ceux-là sont lus. `rang` :
 * nombre de messages de l'utilisateur depuis celui-ci, lui compris. Sans tour réessayé, c'est la
 * place du point cherché : la première page suffit. Les tours réessayés ajoutent des points : une
 * page en lit au moins `PAGE_POINTS`. Elle peut être plus courte que demandé (le serveur borne sa
 * taille) : seule une page vide finit la lecture.
 */
export async function pointAvantMessage(
  fil: string,
  message: string,
  rang: number,
): Promise<PointReprise | null> {
  let avant: string | undefined;
  for (;;) {
    const page = await appeler(
      "Lecture de la conversation",
      async () =>
        (await obtenirClient().threads.getHistory?.(fil, {
          limit: Math.max(rang, PAGE_POINTS),
          metadata: { source: "input" },
          select: ["checkpoint", "values.messages"],
          ...(avant ? { before: { configurable: { checkpoint_id: avant } } } : {}),
        })) ?? [],
    );
    const trouve = page.find((point) => !messagesDe(point).some((m) => m.id === message));
    if (trouve) {
      const id = trouve.checkpoint?.checkpoint_id;
      return id ? { id, ids: messagesDe(trouve).map((m) => String(m.id)) } : null;
    }
    avant = page.at(-1)?.checkpoint?.checkpoint_id ?? undefined;
    if (!avant) return null;
  }
}

/**
 * Lance un tour sans le suivre : l'utilisateur a quitté la conversation pendant que son message se
 * préparait. `point` : le point de reprise d'où repart le fil, `null` pour la suite.
 */
export async function lancerTour(
  fil: string,
  entree: Record<string, unknown>,
  point: string | null,
): Promise<void> {
  await appeler("Envoi du message", async () => {
    await obtenirClient().runs?.create?.(fil, ASSISTANT_ID, {
      input: entree,
      ...(point === null ? {} : { checkpointId: point }),
    });
  });
}

/**
 * Un fil ouvert sans message : son tour attend le sien (`attente`), il y a maintenant des messages à
 * lire (`lisible`), ou il est vraiment vide. Le statut se lit avant l'état : un tour qui finit entre
 * les deux lectures n'est pas pris pour un fil vide.
 */
export async function lireFilSansMessage(id: string): Promise<"attente" | "lisible" | "vide"> {
  const { threads } = obtenirClient();
  const statut = (await threads.get?.(id))?.status;
  if (messagesDe(await threads.getState(id)).length > 0) return "lisible";
  return statut === "busy" ? "attente" : "vide";
}

/**
 * Le tour d'un fil qui a déjà des messages : aucun (`repos`), pas encore commencé (`attente` : l'état
 * est encore celui du tour d'avant), ou `commence`.
 */
export async function lireTourDuFil(id: string): Promise<"repos" | "attente" | "commence"> {
  const { threads } = obtenirClient();
  if ((await threads.get?.(id))?.status !== "busy") return "repos";
  const etat = (await threads.getState(id)) as { next?: readonly string[] };
  return etat.next && etat.next.length > 0 ? "commence" : "attente";
}

/**
 * Une page de conversations du projet, de la plus récente à la plus ancienne (30 au plus).
 * Le serveur est interrogé pour un fil de plus : sa présence dit s'il reste une page.
 */
export async function listerConversations(
  projet: string,
  { offset = 0, limite = MAX_CONVERSATIONS }: { offset?: number; limite?: number } = {},
): Promise<PageConversations> {
  const fils = await appeler("Lecture des conversations", () =>
    obtenirClient().threads.search({
      metadata: { projet },
      limit: limite + 1,
      offset,
      sortBy: "updated_at",
      sortOrder: "desc",
      select: ["thread_id", "updated_at", "metadata", "status"],
    }),
  );
  const conversations = fils
    .map(conversationDe)
    .sort((a, b) => Date.parse(b.misAJour) - Date.parse(a.misAJour))
    .slice(0, limite);
  return { conversations, aPlus: fils.length > limite };
}

/** Les conversations épinglées du projet, lues à part : elles peuvent être loin dans les pages. */
export async function listerEpinglees(projet: string): Promise<Conversation[]> {
  const fils = await appeler("Lecture des conversations épinglées", () =>
    obtenirClient().threads.search({
      metadata: { projet, epingle: true },
      limit: MAX_EPINGLEES,
      sortBy: "updated_at",
      sortOrder: "desc",
      select: ["thread_id", "updated_at", "metadata", "status"],
    }),
  );
  return fils.map(conversationDe).filter((c) => c.epingle === true);
}

/** Renomme un fil : 1 à 80 caractères sur une ligne ; le titre ne sera plus touché par le code. */
export async function renommer(id: string, titre: string): Promise<void> {
  const propre = titre.replace(/\s+/g, " ").trim();
  if (propre === "") throw new ErreurConversation("Le titre ne peut pas être vide.");
  if (propre.length > LONGUEUR_TITRE_SAISI) {
    throw new ErreurConversation(
      `Le titre ne peut pas dépasser ${LONGUEUR_TITRE_SAISI} caractères.`,
    );
  }
  await appeler("Renommage de la conversation", () =>
    obtenirClient().threads.update(id, { metadata: { titre: propre, titre_saisi: true } }),
  );
}

/**
 * Un support vient d'être composé : le fil prend son titre, sauf si l'utilisateur l'a saisi.
 * Rend vrai quand le titre a changé.
 */
export async function retitrerDepuisSupport(
  conversation: Pick<Conversation, "id" | "titreSaisi">,
  titreSupport: string,
): Promise<boolean> {
  if (conversation.titreSaisi) return false;
  const titre = titreDepuis(titreSupport);
  if (titre === "") return false;
  await appeler("Retitrage de la conversation", () =>
    obtenirClient().threads.update(conversation.id, { metadata: { titre } }),
  );
  return true;
}

export async function epingler(id: string, epingle: boolean): Promise<void> {
  await appeler("Épinglage de la conversation", () =>
    obtenirClient().threads.update(id, { metadata: { epingle } }),
  );
}

/** Spec 70 : épingle et clé d'ordre (décision 0020) écrites ensemble dans les métadonnées. */
export async function definirEtatFil(
  id: string,
  etat: { epingle?: boolean; ordre?: string },
): Promise<void> {
  const metadata = Object.fromEntries(Object.entries(etat).filter(([, v]) => v !== undefined));
  await appeler("Classement de la conversation", () =>
    obtenirClient().threads.update(id, { metadata }),
  );
}

/**
 * Spec 69 : nombre de conversations non archivées d'un projet (fils dont la métadonnée `projet`
 * le désigne, moins ceux marqués `archive`), comme le compteur du groupe au niveau 2. `null` si
 * le serveur ne sait pas compter ou ne répond pas : la ligne n'affiche alors rien.
 */
export async function compterConversations(projet: string): Promise<number | null> {
  const threads = obtenirClient().threads;
  if (!threads.count) return null;
  try {
    const [tous, archives] = await Promise.all([
      threads.count({ metadata: { projet } }),
      threads.count({ metadata: { projet, archive: true } }),
    ]);
    return Math.max(0, tous - archives);
  } catch {
    return null;
  }
}

/** Archive ou désarchive : le fil reste sur le serveur (jamais de suppression). */
export async function archiver(id: string, archive: boolean): Promise<void> {
  await appeler("Archivage de la conversation", () =>
    obtenirClient().threads.update(id, { metadata: { archive } }),
  );
}

/**
 * Cherche `texte` dans les messages de l'utilisateur et de l'assistant des 100 fils les plus
 * récents du projet. Les états sont lus 5 à la fois ; la recherche s'arrête à 20 fils trouvés.
 * Aucune action de l'agent : rien ne part dans les traces.
 */
export async function chercher(projet: string, texte: string): Promise<ResultatRecherche[]> {
  const validation = validerRecherche(texte);
  if (!validation.ok) throw new ErreurConversation(validation.message);
  const fils = await appeler("Recherche dans les conversations", () =>
    obtenirClient().threads.search({
      metadata: { projet },
      limit: MAX_FILS_RECHERCHE,
      sortBy: "updated_at",
      sortOrder: "desc",
      select: ["thread_id", "updated_at", "metadata"],
    }),
  );
  const trouves: ResultatRecherche[] = [];
  for (let debut = 0; debut < fils.length; debut += LECTURES_PARALLELES) {
    const lot = fils.slice(debut, debut + LECTURES_PARALLELES);
    const extraits = await Promise.all(
      lot.map(async (fil) => {
        try {
          const etat = await obtenirClient().threads.getState(fil.thread_id);
          const messages = etat.values?.messages;
          return Array.isArray(messages)
            ? extraireExtrait(messages as MessageRecherche[], validation.requete)
            : null;
        } catch {
          // Un fil illisible ne casse pas la recherche.
          return null;
        }
      }),
    );
    lot.forEach((fil, rang) => {
      const extrait = extraits[rang];
      if (extrait && trouves.length < MAX_RESULTATS_RECHERCHE) {
        const { id, titre, misAJour } = conversationDe(fil);
        trouves.push({ id, titre, misAJour, extrait });
      }
    });
    if (trouves.length >= MAX_RESULTATS_RECHERCHE) break;
  }
  return trouves;
}

/** Arrête les tours d'un fil : sans cela, ils occupent la file de l'agent jusqu'à leur fin. */
export async function arreterTours(id: string): Promise<void> {
  const runs = obtenirClient().runs;
  if (!runs) return;
  // Un serveur qui tarde à arrêter un tour ne retient pas la suppression plus longtemps.
  const options = { signal: AbortSignal.timeout(DELAI_ARRET_MS) };
  const actifs = (await runs.list(id, options)).filter((r) =>
    ["pending", "running"].includes(r.status),
  );
  await Promise.all(actifs.map((r) => runs.cancel(id, r.run_id, true, "interrupt", options)));
}

/** Supprime un fil, ses tours arrêtés d'abord. Un arrêt impossible n'empêche pas la suppression. */
export async function supprimerConversation(id: string): Promise<void> {
  await arreterTours(id).catch(() => undefined);
  await appeler("Suppression de la conversation", () => obtenirClient().threads.delete(id));
}
