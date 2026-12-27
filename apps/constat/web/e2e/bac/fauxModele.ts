// Faux modèle du bac à sable (décision 0032) : un serveur compatible avec l'API d'OpenAI, sans
// réseau ni clé. Sans état de conversation : l'étape à jouer se déduit des messages reçus.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { ASSISTANTS, SCENARIOS } from "./scenarios.ts";

export interface AppelOutil {
  nom: string;
  args: unknown;
  /** Texte brut des arguments, pour jouer un appel illisible (spec 97). */
  brut?: string;
}

/** Une réponse du modèle : du texte, des appels d'outils, ou une panne. */
export interface Etape {
  texte?: string;
  /** Réflexion diffusée avant le texte (`reasoning_content`). */
  reflexion?: string;
  outils?: AppelOutil[];
  /** Réponse HTTP d'erreur au lieu d'une réponse du modèle. */
  erreur?: { statut: number; message: string };
  /** Pause entre deux morceaux, en millisecondes. */
  pause?: number;
  /** Attente avant le premier morceau. */
  attente?: number;
  /** Premier morceau vide, comme en envoient de vrais fournisseurs, puis cette attente. */
  vide?: number;
  /** Coupe la connexion après ce nombre de morceaux. */
  coupeApres?: number;
}

export interface Scenario {
  /** Texte cherché dans le dernier message de l'utilisateur (sans la casse). */
  quand: string;
  etapes: Etape[];
}

interface Message {
  role: string;
  content: string | { type: string; text?: string }[] | null;
}
interface Demande {
  model: string;
  stream?: boolean;
  messages: Message[];
  tools?: { function: { name: string } }[];
}

export interface RequeteRecue {
  modele: string;
  outils: string[];
  messages: { role: string; texte: string }[];
}

export interface FauxModele {
  adresse: string;
  /** Les scénarios ajoutés passent avant ceux du fichier `scenarios.ts`. */
  ajouter: (scenarios: Scenario[]) => void;
  retirerAjouts: () => void;
  requetes: () => RequeteRecue[];
  arreter: () => Promise<void>;
}

export const MODELES = ["scenario", "scenario-bis"];
const PAUSE_MS = 12;

const texteDe = (contenu: Message["content"]): string =>
  typeof contenu === "string" ? contenu : (contenu ?? []).map((bloc) => bloc.text ?? "").join("");

/** Le dernier message écrit par l'utilisateur : ni la tête, ni la queue du tour. */
function derniereDemande(messages: Message[]): { texte: string; rang: number } {
  const i = messages
    .map((m) => m.role === "user" && !texteDe(m.content).trimStart().startsWith("<contexte_"))
    .lastIndexOf(true);
  return {
    texte: i < 0 ? "" : texteDe(messages[i]!.content),
    rang: messages.slice(i + 1).filter((m) => m.role === "assistant").length,
  };
}

export function choisirEtape(demande: Demande, scenarios: Scenario[]): Etape {
  const systeme = texteDe(demande.messages.find((m) => m.role === "system")?.content ?? "");
  const assistant = ASSISTANTS.find((a) => systeme.startsWith(a.systeme));
  if (assistant) return { outils: [{ nom: "proposer", args: assistant.args }] };
  const { texte, rang } = derniereDemande(demande.messages);
  const minuscule = texte.toLowerCase();
  const scenario = scenarios.find((s) => minuscule.includes(s.quand.toLowerCase()));
  if (!scenario) return { texte: "Réponse du faux modèle, sans scénario." };
  return scenario.etapes[Math.min(rang, scenario.etapes.length - 1)]!;
}

const dormir = (ms: number) => new Promise<void>((suite) => setTimeout(suite, ms));
const json = (reponse: http.ServerResponse, statut: number, corps: unknown) => {
  reponse.writeHead(statut, { "content-type": "application/json" });
  reponse.end(JSON.stringify(corps));
};
let compteurAppels = 0;
const appelsOutils = (etape: Etape) =>
  (etape.outils ?? []).map((outil, index) => ({
    index,
    id: `appel_${Date.now()}_${++compteurAppels}`,
    type: "function" as const,
    function: { name: outil.nom, arguments: outil.brut ?? JSON.stringify(outil.args) },
  }));

const morceaux = (texte: string, taille: RegExp) => texte.match(taille) ?? [];

async function repondre(demande: Demande, etape: Etape, reponse: http.ServerResponse) {
  if (etape.attente) await dormir(etape.attente);
  if (etape.erreur) {
    json(reponse, etape.erreur.statut, { error: { message: etape.erreur.message, type: "essai" } });
    return;
  }
  const appels = appelsOutils(etape);
  const fin = appels.length ? "tool_calls" : "stop";
  const usage = { prompt_tokens: 1200, completion_tokens: 40, total_tokens: 1240 };
  const base = { id: `essai-${Date.now()}`, created: 1, model: demande.model };
  if (!demande.stream) {
    json(reponse, 200, {
      ...base,
      object: "chat.completion",
      choices: [
        {
          index: 0,
          finish_reason: fin,
          message: {
            role: "assistant",
            content: etape.texte ?? null,
            ...(appels.length ? { tool_calls: appels } : {}),
          },
        },
      ],
      usage,
    });
    return;
  }
  reponse.writeHead(200, { "content-type": "text/event-stream" });
  const envoyer = (corps: object) =>
    reponse.write(
      `data: ${JSON.stringify({ ...base, object: "chat.completion.chunk", ...corps })}\n\n`,
    );
  const deltas: object[] = [
    ...morceaux(etape.reflexion ?? "", /\S+\s*/g).map((m) => ({ reasoning_content: m })),
    ...morceaux(etape.texte ?? "", /\S+\s*|\s+/g).map((m) => ({ content: m })),
    ...appels.flatMap(({ index, id, type, function: { name, arguments: args } }) => [
      { tool_calls: [{ index, id, type, function: { name, arguments: "" } }] },
      ...morceaux(args, /[\s\S]{1,60}/g).map((m) => ({
        tool_calls: [{ index, function: { arguments: m } }],
      })),
    ]),
  ];
  if (etape.vide !== undefined) {
    envoyer({
      choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }],
    });
    await dormir(etape.vide);
  }
  for (const [i, delta] of deltas.entries()) {
    if (reponse.destroyed) return;
    if (etape.coupeApres !== undefined && i >= etape.coupeApres) {
      reponse.destroy();
      return;
    }
    envoyer({
      choices: [{ index: 0, delta: { role: "assistant", ...delta }, finish_reason: null }],
    });
    await dormir(etape.pause ?? PAUSE_MS);
  }
  envoyer({ choices: [{ index: 0, delta: {}, finish_reason: fin }] });
  envoyer({ choices: [], usage });
  reponse.end("data: [DONE]\n\n");
}

const corpsDe = (requete: http.IncomingMessage): Promise<string> =>
  new Promise((suite, echec) => {
    let corps = "";
    requete.on("data", (morceau) => (corps += morceau));
    requete.on("end", () => suite(corps));
    requete.on("error", echec);
  });

/**
 * Démarre le faux modèle sur `127.0.0.1`. En plus de l'API d'OpenAI : `PUT /scenarios` remplace les
 * scénarios ajoutés, `GET /requetes` rend ce que le modèle a reçu, `/langsmith/…` joue LangSmith.
 */
export async function demarrerFauxModele(port = 0): Promise<FauxModele> {
  let ajouts: Scenario[] = [];
  const recues: RequeteRecue[] = [];
  const serveur = http.createServer((requete, reponse) => {
    void (async () => {
      const chemin = requete.url ?? "";
      const corps = await corpsDe(requete);
      if (chemin === "/v1/models")
        return json(reponse, 200, {
          object: "list",
          data: MODELES.map((id) => ({ id, object: "model" })),
        });
      if (chemin === "/scenarios" && requete.method === "PUT") {
        ajouts = JSON.parse(corps) as Scenario[];
        return json(reponse, 200, { ajoutes: ajouts.length });
      }
      if (chemin === "/requetes") return json(reponse, 200, recues);
      // Spec 108 : un faux LangSmith. Une clé « cle-europe… » n'est acceptée qu'en Europe.
      if (chemin.startsWith("/langsmith/")) {
        if (requete.method !== "POST") return json(reponse, 200, {});
        const europe = String(requete.headers["x-api-key"]).startsWith("cle-europe");
        const bonne = europe && chemin.startsWith("/langsmith/eu.api/");
        return json(reponse, bonne ? 422 : 403, { error: bonne ? "empty batch" : "Forbidden" });
      }
      if (chemin !== "/v1/chat/completions")
        return json(reponse, 404, { error: { message: `Chemin inconnu : ${chemin}` } });
      const demande = JSON.parse(corps) as Demande;
      recues.push({
        modele: demande.model,
        outils: (demande.tools ?? []).map((o) => o.function.name),
        messages: demande.messages.map((m) => ({ role: m.role, texte: texteDe(m.content) })),
      });
      await repondre(demande, choisirEtape(demande, [...ajouts, ...SCENARIOS]), reponse);
    })().catch((erreur: unknown) => {
      if (!reponse.headersSent) json(reponse, 500, { error: { message: String(erreur) } });
      else reponse.destroy();
    });
  });
  await new Promise<void>((suite) => serveur.listen(port, "127.0.0.1", suite));
  const { port: retenu } = serveur.address() as AddressInfo;
  return {
    adresse: `http://127.0.0.1:${retenu}`,
    ajouter: (scenarios) => (ajouts = [...scenarios, ...ajouts]),
    retirerAjouts: () => (ajouts = []),
    requetes: () => [...recues],
    arreter: () =>
      new Promise((suite) => {
        serveur.close(() => suite());
        serveur.closeAllConnections();
      }),
  };
}
