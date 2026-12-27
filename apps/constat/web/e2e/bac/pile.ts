// Bac à sable (décision 0032) : le vrai agent, la vraie interface et un faux modèle, sur des ports
// libres et des données jetables. Ni clé, ni réseau, ni trousseau du poste, ni `~/.constat`.
import { type ChildProcess, spawn } from "node:child_process";
import { closeSync, openSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { build, createServer, preview } from "vite";
import { demarrerFauxModele, type FauxModele, MODELES } from "./fauxModele.ts";

const WEB = fileURLToPath(new URL("../..", import.meta.url));
const APP = path.resolve(WEB, "..");
const RACINE = path.resolve(APP, "../..");
/** Ports de l'app en usage normal : le bac n'y touche jamais. */
export const PORTS_INTERDITS = [2024, 1420];
const DELAI_AGENT_MS = 120_000;

export interface AdressesBac {
  web: string;
  agent: string;
  faux: string;
  /** Dossier jetable : `donnees/`, `maison/`, `agent.log`. */
  dossier: string;
}

export interface Bac extends AdressesBac {
  modele: FauxModele;
  arreter: () => Promise<void>;
}

function portLibre(): Promise<number> {
  return new Promise((suite, echec) => {
    const serveur = net.createServer();
    serveur.on("error", echec);
    serveur.listen(0, "127.0.0.1", () => {
      const { port } = serveur.address() as net.AddressInfo;
      serveur.close(() => suite(port));
    });
  });
}

/** `langgraph.json` de l'app, chemins absolus et traçage coupé, écrit dans le dossier jetable. */
async function ecrireConfig(dossier: string): Promise<string> {
  const lu = JSON.parse(await readFile(path.join(APP, "langgraph.json"), "utf8")) as {
    graphs: Record<string, string>;
    http: { app: string };
    env: Record<string, string>;
  };
  const absolu = (chemin: string) => path.join(APP, chemin);
  const config = {
    ...lu,
    dependencies: [absolu("agent")],
    graphs: Object.fromEntries(Object.entries(lu.graphs).map(([nom, c]) => [nom, absolu(c)])),
    http: { ...lu.http, app: absolu(lu.http.app) },
    env: { ...lu.env, LANGSMITH_TRACING: "false" },
  };
  const chemin = path.join(dossier, "langgraph.json");
  await writeFile(chemin, JSON.stringify(config, null, 2));
  return chemin;
}

/** Environnement de l'agent, écrit en entier : aucune clé du terminal n'y passe. */
const environnement = (dossier: string, faux: string): NodeJS.ProcessEnv => ({
  PATH: process.env.PATH,
  LANG: "fr_FR.UTF-8",
  TMPDIR: process.env.TMPDIR,
  HOME: path.join(dossier, "maison"),
  // En mémoire (`trousseau.py`) : une clé saisie dans le bac est gardée jusqu'à son arrêt.
  PYTHON_KEYRING_BACKEND: "trousseau.TrousseauDuBac",
  PYTHONPATH: path.join(WEB, "e2e/bac"),
  LANGSMITH_TRACING: "false",
  // Spec 108 : même sans traçage, le client LangSmith appelle son serveur. Ici, un faux.
  CONSTAT_ADRESSE_LANGSMITH: `${faux}/langsmith/{prefixe}api`,
  CONSTAT_DATA_DIR: path.join(dossier, "donnees"),
  CONSTAT_LIENS_ACTIFS: "0",
  // Le modèle par défaut se choisit dans `reglages.json`, pas ici : une variable le figerait.
});

async function attendreAgent(adresse: string, processus: ChildProcess, journal: string) {
  const fin = Date.now() + DELAI_AGENT_MS;
  while (Date.now() < fin) {
    if (processus.exitCode !== null) break;
    const pret = await fetch(`${adresse}/ok`).then(
      (r) => r.ok,
      () => false,
    );
    if (pret) return;
    await new Promise((suite) => setTimeout(suite, 200));
  }
  const lignes = (await readFile(journal, "utf8")).split("\n").slice(-15).join("\n");
  throw new Error(`L'agent du bac n'a pas démarré.\n${lignes}`);
}

export interface OptionsBac {
  /** Ports fixes ; libres par défaut (les essais). */
  ports?: { web?: number; agent?: number; faux?: number };
  /** Interface servie par le serveur de développement, qui suit les modifications du code
   * Sinon la version de production, plus rapide à charger (les essais). */
  developpement?: boolean;
}

async function servirInterface(dossier: string, port: number, developpement: boolean) {
  const commun = {
    root: WEB,
    configFile: path.join(WEB, "vite.config.ts"),
    cacheDir: path.join(dossier, "vite"),
    logLevel: "error" as const,
  };
  const ecoute = { port, strictPort: true, host: "127.0.0.1" };
  if (developpement) {
    const serveur = await createServer({ ...commun, server: ecoute });
    return serveur.listen();
  }
  const outDir = path.join(dossier, "dist");
  await build({ ...commun, build: { outDir, emptyOutDir: true } });
  return preview({ ...commun, build: { outDir }, preview: ecoute });
}

export async function demarrerBac(options: OptionsBac = {}): Promise<Bac> {
  const portAgent = options.ports?.agent ?? (await portLibre());
  const portWeb = options.ports?.web ?? (await portLibre());
  for (const port of [portAgent, portWeb])
    if (PORTS_INTERDITS.includes(port))
      throw new Error(`Port ${port} réservé à l'instance de travail de Constat.`);

  const dossier = await mkdtemp(path.join(tmpdir(), "constat-bac-"));
  const donnees = path.join(dossier, "donnees");
  await mkdir(donnees);
  await mkdir(path.join(dossier, "maison"));
  const modele = await demarrerFauxModele(options.ports?.faux ?? 0);
  await writeFile(
    path.join(donnees, "connexions.json"),
    JSON.stringify([
      {
        nom: "faux",
        adresse: `${modele.adresse}/v1`,
        modeles: MODELES.map((id) => ({
          id,
          nom: id === "scenario" ? "Faux modèle" : "Faux modèle bis",
          outils: true,
          fenetre: 200_000,
        })),
      },
    ]),
  );
  await writeFile(
    path.join(donnees, "reglages.json"),
    JSON.stringify({ MODEL: `faux:${MODELES[0]}` }),
  );

  const agent = `http://127.0.0.1:${portAgent}`;
  const journal = path.join(dossier, "agent.log");
  const sortie = openSync(journal, "a");
  const processus = spawn(
    path.join(RACINE, ".venv/bin/langgraph"),
    [
      "dev",
      "--no-browser",
      "--no-reload",
      "--port",
      String(portAgent),
      "--config",
      await ecrireConfig(dossier),
    ],
    // Son propre groupe : l'arrêt emporte aussi ses enfants.
    {
      cwd: dossier,
      env: environnement(dossier, modele.adresse),
      stdio: ["ignore", sortie, sortie],
      detached: true,
    },
  );
  closeSync(sortie);

  let vite: { close: () => Promise<void> } | null = null;
  const arreter = async () => {
    await vite?.close();
    if (processus.pid !== undefined && processus.exitCode === null) {
      const arrete = new Promise((suite) => processus.once("exit", suite));
      process.kill(-processus.pid, "SIGTERM");
      const force = setTimeout(() => process.kill(-processus.pid!, "SIGKILL"), 5000);
      await arrete;
      clearTimeout(force);
    }
    await modele.arreter();
    await rm(dossier, { recursive: true, force: true });
  };

  try {
    process.env.VITE_AGENT_URL = agent;
    vite = await servirInterface(dossier, portWeb, options.developpement === true);
    await attendreAgent(agent, processus, journal);
  } catch (erreur) {
    await arreter();
    throw erreur;
  }
  return {
    web: `http://127.0.0.1:${portWeb}`,
    agent,
    faux: modele.adresse,
    dossier,
    modele,
    arreter,
  };
}
