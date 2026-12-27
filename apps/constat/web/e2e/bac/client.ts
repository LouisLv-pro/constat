// Appels directs à l'agent du bac, sans interface : préparer un projet ou vérifier un effet.
import { readFile } from "node:fs/promises";
import path from "node:path";
import type { AdressesBac } from "./pile.ts";

interface ReponseProjet {
  ok: boolean;
  erreur: string | null;
  resultat: unknown;
}

export interface EtapeTour {
  type: string;
  texte: string;
  outils: string[];
  statut?: string;
}

export interface Tour {
  fil: string;
  etapes: EtapeTour[];
  /** Carte de validation en attente (`memoriser`, `enregistrer`). */
  interruption: boolean;
  erreur: { classe: string; message: string } | null;
  supports: { support: string; version: number }[];
}

interface EtatFil {
  messages?: {
    type: string;
    content: unknown;
    tool_calls?: { name: string }[];
    status?: string;
  }[];
  erreur?: Tour["erreur"];
  artefacts?: Tour["supports"];
  __interrupt__?: unknown[];
}

export class ClientBac {
  private readonly adresses: Pick<AdressesBac, "agent" | "dossier">;

  constructor(adresses: Pick<AdressesBac, "agent" | "dossier">) {
    this.adresses = adresses;
  }

  private async poster<T>(chemin: string, corps: unknown): Promise<T> {
    const reponse = await fetch(`${this.adresses.agent}${chemin}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(corps),
    });
    if (!reponse.ok) throw new Error(`${chemin} : ${reponse.status} ${await reponse.text()}`);
    return (await reponse.json()) as T;
  }

  private rendre<T>(action: string, reponse: ReponseProjet): T {
    if (!reponse.ok) throw new Error(`${action} : ${reponse.erreur}`);
    return reponse.resultat as T;
  }

  /** Une action du graphe `projet`, par la file des runs comme l'interface. */
  async action<T = unknown>(action: string, args: Record<string, unknown> = {}): Promise<T> {
    const input = { action, ...args };
    return this.rendre<T>(
      action,
      await this.poster("/runs/wait", { assistant_id: "projet", input }),
    );
  }

  /** Une lecture, par la route hors de la file (spec 96). */
  async lire<T = unknown>(action: string, args: Record<string, unknown> = {}): Promise<T> {
    return this.rendre<T>(
      action,
      await this.poster("/constat/projet/lecture", { action, ...args }),
    );
  }

  /** Un tour complet de l'agent, attendu jusqu'au bout. */
  async demander(projet: string, texte: string, fil?: string): Promise<Tour> {
    const id =
      fil ??
      (
        await this.poster<{ thread_id: string }>("/threads", {
          metadata: { projet, graph_id: "agent" },
        })
      ).thread_id;
    const etat = await this.poster<EtatFil>(`/threads/${id}/runs/wait`, {
      assistant_id: "agent",
      input: { projet, messages: [{ role: "user", content: texte }] },
    });
    return this.tour(id, etat);
  }

  /** Répond à une carte de validation. */
  async decider(fil: string, accord: boolean): Promise<Tour> {
    const etat = await this.poster<EtatFil>(`/threads/${fil}/runs/wait`, {
      assistant_id: "agent",
      command: { resume: { decisions: [{ type: accord ? "approve" : "reject" }] } },
    });
    return this.tour(fil, etat);
  }

  private tour(fil: string, etat: EtatFil): Tour {
    return {
      fil,
      etapes: (etat.messages ?? []).map((m) => ({
        type: m.type,
        texte: typeof m.content === "string" ? m.content : JSON.stringify(m.content),
        outils: (m.tool_calls ?? []).map((o) => o.name),
        ...(m.status ? { statut: m.status } : {}),
      })),
      interruption: Boolean(etat.__interrupt__?.length),
      erreur: etat.erreur ?? null,
      supports: etat.artefacts ?? [],
    };
  }

  /** Un projet neuf avec un fichier CSV déposé. */
  async projetAvec(nom: string, fichier: string, contenu: string): Promise<string> {
    const { id } = await this.action<{ id: string }>("creer", { nom });
    await this.action("ajouter_source", {
      projet: id,
      nom_fichier: fichier,
      contenu_b64: Buffer.from(contenu, "utf8").toString("base64"),
    });
    return id;
  }

  /** Un projet d'exemple neuf, renommé pour qu'un essai le retrouve sans ambiguïté. */
  async exemple(nom: string): Promise<string> {
    const { id } = await this.action<{ id: string }>("creer_exemple");
    await this.action("renommer_projet", { projet: id, nom });
    return id;
  }

  /** Le contenu d'un fichier du projet, lu sur le disque du bac. */
  fichier(projet: string, ...chemin: string[]): Promise<string> {
    return readFile(
      path.join(this.adresses.dossier, "donnees", "projets", projet, ...chemin),
      "utf8",
    );
  }
}
