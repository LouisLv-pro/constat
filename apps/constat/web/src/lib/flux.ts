import { AGENT_URL } from "@/lib/agent";

/**
 * L'adresse des flux d'un onglet : un sous-nom de `localhost`, qui mène au même agent.
 *
 * Une conversation ouverte garde deux flux, même au repos, et un navigateur n'ouvre que six connexions
 * à la fois vers un même nom, tous onglets compris. Avec trois onglets, plus une lecture ne passait :
 * les graphiques ne se chargeaient pas ; avec quatre, « L'agent réfléchit » restait affiché alors que
 * le tour était fini. Un nom par onglet lui donne ses connexions, et `localhost` reste libre pour le
 * reste. Un agent qui n'est pas sur ce poste garde son adresse.
 */
export function adresseDOnglet(agent: string, onglet: string): string {
  const url = new URL(agent);
  if (url.hostname !== "localhost" && url.hostname !== "127.0.0.1") return agent;
  url.hostname = `onglet-${onglet}.localhost`;
  return url.origin;
}

let adresse = adresseDOnglet(AGENT_URL, crypto.randomUUID().slice(0, 8));

/** L'adresse à donner à `useStream`, la même tant que l'onglet vit. */
export const adresseDesFlux = (): string => adresse;

/** Le premier rendu n'attend pas plus : l'agent du poste répond d'ordinaire en quelques millisecondes. */
const DELAI_MS = 300;

type Essai = "répond" | "refuse" | "tarde";

const essayer = (agent: string): Promise<Essai> =>
  fetch(`${agent}/ok`, { signal: AbortSignal.timeout(DELAI_MS) }).then(
    () => "répond",
    (erreur: unknown) =>
      erreur instanceof DOMException && erreur.name === "TimeoutError" ? "tarde" : "refuse",
  );

/**
 * À attendre avant le premier rendu. Un système qui ne connaît pas les sous-noms de `localhost`
 * les refuse aussitôt, alors que l'agent répond : l'onglet revient à l'adresse commune. Une réponse
 * qui tarde, sur un poste chargé, ou un agent éteint ne disent rien du système.
 */
export async function verifierAdresseDesFlux(): Promise<void> {
  const [onglet, commune] = await Promise.all([essayer(adresse), essayer(AGENT_URL)]);
  if (onglet === "refuse" && commune !== "refuse") adresse = AGENT_URL;
}
