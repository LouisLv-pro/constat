// `pnpm bac` : piloter une instance jetable de Constat depuis un terminal (décision 0032).
import { spawn } from "node:child_process";
import { closeSync, existsSync, openSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { ClientBac } from "./client.ts";
import { type AdressesBac, demarrerBac } from "./pile.ts";

const AIDE = `pnpm bac <commande> [--nom <bac>]   instance jetable de Constat : faux modèle, sans clé

  demarrer [--projet ventes|support|riche|vide] [--web <port>] [--agent <port>]
                           lance le bac et rend ses adresses (« support » : ventes avec un support)
  arreter                  arrête le bac et efface ses données
  etat                     adresses du bac
  action <nom> ['<json>']  action du graphe projet, par la file (écritures)
  lire <nom> ['<json>']    lecture hors de la file
  demander <projet> "<message>" [--fil <id>]   un tour complet de l'agent
  accepter <fil> | refuser <fil>               répond à une carte de validation
  scenarios <fichier.json> remplace les scénarios ajoutés au faux modèle
  recu                     dernière requête reçue par le modèle (tête, historique, queue)
  journal                  fin du journal de l'agent

Messages connus du faux modèle : e2e/bac/scenarios.ts (« un support », « compte rendu »…).`;

interface EtatBac extends AdressesBac {
  pid: number;
}

const { values: options, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    nom: { type: "string", default: "defaut" },
    projet: { type: "string", default: "vide" },
    web: { type: "string" },
    agent: { type: "string" },
    fil: { type: "string" },
  },
});
const [commande, ...args] = positionals;
if (!/^[a-z0-9-]{1,32}$/.test(options.nom))
  quitter("Nom de bac : minuscules, chiffres et tirets, 32 caractères au plus.");
const fichierEtat = path.join(tmpdir(), `constat-bac-${options.nom}.json`);
const journalService = path.join(tmpdir(), `constat-bac-${options.nom}.log`);

function quitter(message: string): never {
  console.error(message);
  process.exit(1);
}
const montrer = (valeur: unknown) =>
  console.log(typeof valeur === "string" ? valeur : JSON.stringify(valeur, null, 2));

const vivant = (pid: number) => {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
};

function lireEtat(): EtatBac | null {
  if (!existsSync(fichierEtat)) return null;
  const etat = JSON.parse(readFileSync(fichierEtat, "utf8")) as EtatBac;
  return vivant(etat.pid) ? etat : null;
}
const etatRequis = (): EtatBac =>
  lireEtat() ?? quitter(`Aucun bac « ${options.nom} » : pnpm bac demarrer`);

const port = (valeur: string | undefined) => (valeur === undefined ? undefined : Number(valeur));
const objet = (texte: string | undefined) =>
  texte === undefined ? {} : (JSON.parse(texte) as Record<string, unknown>);

/** Le processus qui porte le bac : il vit jusqu'à `arreter`. */
async function servir() {
  const bac = await demarrerBac({
    ports: { web: port(options.web), agent: port(options.agent) },
    developpement: true,
  });
  const { web, agent, faux, dossier } = bac;
  const client = new ClientBac(bac);
  if (options.projet === "ventes" || options.projet === "support")
    await client.action("creer_exemple");
  if (options.projet === "support") await client.demander("exemple-ventes", "Fais un support");
  if (options.projet === "riche") await client.action("creer_exemple_riche");
  const etat: EtatBac = { web, agent, faux, dossier, pid: process.pid };
  writeFileSync(fichierEtat, JSON.stringify(etat));
  const finir = () =>
    void bac.arreter().then(() => {
      rmSync(fichierEtat, { force: true });
      process.exit(0);
    });
  // Vite pose son propre écouteur, qui quitte avant que l'agent soit arrêté.
  process.removeAllListeners("SIGTERM");
  process.once("SIGTERM", finir);
  process.once("SIGINT", finir);
}

async function demarrer() {
  const deja = lireEtat();
  if (deja) return montrer(deja);
  rmSync(fichierEtat, { force: true });
  const sortie = openSync(journalService, "w");
  const enfant = spawn(
    process.execPath,
    [fileURLToPath(import.meta.url), "servir", ...process.argv.slice(3)],
    { detached: true, stdio: ["ignore", sortie, sortie] },
  );
  closeSync(sortie);
  enfant.unref();
  while (lireEtat() === null) {
    if (enfant.exitCode !== null)
      quitter(`Le bac n'a pas démarré.\n${readFileSync(journalService, "utf8")}`);
    await new Promise((suite) => setTimeout(suite, 200));
  }
  montrer(lireEtat());
}

async function arreter() {
  const etat = etatRequis();
  process.kill(etat.pid, "SIGTERM");
  while (vivant(etat.pid)) await new Promise((suite) => setTimeout(suite, 100));
  montrer(`Bac « ${options.nom} » arrêté, données effacées.`);
}

async function executer() {
  switch (commande) {
    case "servir":
      return servir();
    case "demarrer":
      return demarrer();
    case "arreter":
      return arreter();
    case "etat":
      return montrer(etatRequis());
    case "action":
    case "lire": {
      if (!args[0]) quitter(AIDE);
      return montrer(await new ClientBac(etatRequis())[commande](args[0], objet(args[1])));
    }
    case "demander": {
      if (!args[0] || !args[1]) quitter(AIDE);
      return montrer(await new ClientBac(etatRequis()).demander(args[0], args[1], options.fil));
    }
    case "accepter":
    case "refuser": {
      if (!args[0]) quitter(AIDE);
      return montrer(await new ClientBac(etatRequis()).decider(args[0], commande === "accepter"));
    }
    case "scenarios": {
      if (!args[0]) quitter(AIDE);
      const reponse = await fetch(`${etatRequis().faux}/scenarios`, {
        method: "PUT",
        body: readFileSync(args[0], "utf8"),
      });
      return montrer(await reponse.json());
    }
    case "recu": {
      const recues = (await (await fetch(`${etatRequis().faux}/requetes`)).json()) as unknown[];
      return montrer(recues.at(-1) ?? "Aucune requête reçue.");
    }
    case "journal":
      return montrer(
        readFileSync(path.join(etatRequis().dossier, "agent.log"), "utf8")
          .split("\n")
          .slice(-40)
          .join("\n"),
      );
    default:
      quitter(AIDE);
  }
}

await executer().catch((erreur: unknown) =>
  quitter(erreur instanceof Error ? erreur.message : String(erreur)),
);
