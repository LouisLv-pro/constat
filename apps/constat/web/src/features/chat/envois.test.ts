import { AIMessage, HumanMessage, type BaseMessage } from "@langchain/core/messages";
import { describe, expect, it, vi } from "vitest";
import { estReponseFinale, idsPerdus, preparerEnvoi, suiteReessayer, type Envoi } from "./envois";
import { creerMessage } from "./pieces";

const h = (id: string, texte = id) => new HumanMessage({ id, content: texte });
const a = (id: string) => new AIMessage({ id, content: `réponse ${id}` });
const outil = new AIMessage({
  id: "outil",
  content: "Je regarde.",
  tool_calls: [{ name: "interroger", args: {}, id: "appel" }],
});
const parti = (envoi: Envoi) => envoi.messages.map((m) => [m.id, m.text]);

/** `point` : ce que l'historique contient avant la cible. */
function preparer(champs: {
  message?: HumanMessage;
  cible?: string;
  nonRecu?: Envoi;
  affiches: BaseMessage[];
  point?: string[] | null;
}) {
  const lirePoint = vi.fn(async () => (champs.point ? { id: "point", ids: champs.point } : null));
  const envoi = preparerEnvoi({
    message: champs.message ?? h("neuf"),
    cible: champs.cible,
    nonRecu: champs.nonRecu ?? null,
    affiches: champs.affiches,
    lirePoint,
  });
  return { envoi, lirePoint };
}

describe("preparerEnvoi", () => {
  it("ajoute un message à la suite du fil", async () => {
    const { envoi, lirePoint } = preparer({ affiches: [h("h1"), a("a1")] });
    expect(await envoi).toMatchObject({ point: null, tour: 1 });
    expect(parti(await envoi)).toEqual([["neuf", "neuf"]]);
    expect(lirePoint).not.toHaveBeenCalled();
  });

  // Bug attrapé : une modification que l'agent n'a jamais reçue s'ajoute à la fin du fil.
  it("un envoi jamais reçu repart avec le suivant, du même point", async () => {
    const nonRecu = { messages: [h("h1b")], point: "p0", tour: 0 };
    const { envoi } = preparer({ nonRecu, affiches: [h("h1"), a("a1"), h("h1b")] });
    expect(await envoi).toMatchObject({ point: "p0", tour: 1 });
    expect(parti(await envoi)).toEqual([
      ["h1b", "h1b"],
      ["neuf", "neuf"],
    ]);
  });

  it("un message jamais reçu, corrigé, repart à sa place, du même point et avec ses voisins", async () => {
    const nonRecu = { messages: [h("h1b"), h("h2")], point: "p0", tour: 1 };
    const { envoi, lirePoint } = preparer({
      message: h("neuf", "corrigé"),
      cible: "h1b",
      nonRecu,
      affiches: [h("h1"), a("a1"), h("h1b"), h("h2")],
    });
    expect(await envoi).toMatchObject({ point: "p0", tour: 1 });
    expect(parti(await envoi)).toEqual([
      ["h1b", "corrigé"],
      ["h2", "h2"],
    ]);
    expect(lirePoint).not.toHaveBeenCalled();
  });

  // Bug attrapé : deux messages partis dans la même entrée ont le même point ; modifier le second
  // efface le premier, pièces comprises.
  it("renvoie les messages d'avant la cible que le point ne contient pas", async () => {
    const piece = { nature: "source" as const, id: "ventes", nom: "ventes.csv" };
    const { envoi, lirePoint } = preparer({
      cible: "h3",
      affiches: [h("h1"), a("a1"), creerMessage("h2", [piece], "h2"), h("h3"), a("a3")],
      point: ["h1", "a1"],
    });
    expect(await envoi).toMatchObject({ point: "point", tour: 2 });
    expect(parti(await envoi)).toEqual([
      ["h2", "h2"],
      ["neuf", "neuf"],
    ]);
    expect((await envoi).messages[0]?.additional_kwargs).toEqual({ pieces: [piece] });
    expect(lirePoint).toHaveBeenCalledWith("h3", 1);
  });

  // Bug attrapé : l'envoi échoue, y renoncer masque aussi le message du fil parti avec la cible.
  it("distingue ce que le fil a déjà de ce qui est perdu, même après un second envoi", async () => {
    const affiches = [h("h1"), a("a1"), h("h2"), h("h3"), a("a3")];
    const nonRecu = await preparer({ cible: "h3", affiches, point: ["h1", "a1"] }).envoi;
    expect(idsPerdus(nonRecu)).toEqual(["neuf"]);
    const suite = await preparer({ message: h("suivant"), nonRecu, affiches }).envoi;
    expect(idsPerdus(suite)).toEqual(["neuf", "suivant"]);
    // Le message du fil n'est pas un message perdu : le modifier relit son point.
    const { envoi, lirePoint } = preparer({ cible: "h2", nonRecu, affiches, point: ["h1", "a1"] });
    expect(parti(await envoi)).toEqual([["neuf", "neuf"]]);
    expect(lirePoint).toHaveBeenCalled();
    expect(idsPerdus(null)).toEqual([]);
  });

  it("refuse une cible sans point, ou qui n'est plus affichée", async () => {
    const affiches = [h("h1"), a("a1")];
    await expect(preparer({ cible: "h1", affiches, point: null }).envoi).rejects.toThrow(
      "introuvable",
    );
    const { envoi, lirePoint } = preparer({ cible: "parti", affiches, point: [] });
    await expect(envoi).rejects.toThrow("introuvable");
    expect(lirePoint).not.toHaveBeenCalled();
  });
});

describe("suiteReessayer", () => {
  const question = [h("h1")];
  const fini = [h("h1"), a("a1")];
  const recu: Envoi = { messages: [h("h1")], point: null, tour: 0 };
  const modification: Envoi = { messages: [h("h0"), h("h1")], point: "p0", tour: 1 };
  const suite = (champs: Partial<Parameters<typeof suiteReessayer>[0]>) =>
    suiteReessayer({
      nonRecu: null,
      dernier: null,
      lectureEnEchec: false,
      affiches: question,
      ...champs,
    });

  it("renvoie d'abord ce que l'agent n'a jamais reçu, même sur un fil illisible", () => {
    expect(suite({ nonRecu: recu, dernier: recu, lectureEnEchec: true })).toEqual({
      action: "renvoyer",
      envoi: recu,
    });
  });

  // Bug attrapé : un second tour part sur un fil fini, et la réponse se double.
  it("relit le fil après une lecture en échec, ou quand le tour est fini", () => {
    expect(suite({ lectureEnEchec: true })).toEqual({ action: "relire" });
    expect(suite({ affiches: [] })).toEqual({ action: "relire" });
    expect(suite({ dernier: recu, affiches: fini })).toEqual({ action: "relire" });
  });

  it("rejoue le tour d'une question restée sans réponse", () => {
    expect(suite({ dernier: recu })).toEqual({ action: "rejouer" });
    expect(suite({ affiches: [h("h1"), outil] })).toEqual({ action: "rejouer" });
  });

  it("repart du même point, avec tous ses messages, après une modification", () => {
    expect(suite({ dernier: modification })).toEqual({ action: "renvoyer", envoi: modification });
  });
});

describe("estReponseFinale", () => {
  it("ne retient qu'une réponse avec un texte et sans outil", () => {
    expect(estReponseFinale(a("a1"))).toBe(true);
    expect(estReponseFinale(outil)).toBe(false);
    expect(estReponseFinale(new AIMessage({ content: "" }))).toBe(false);
    expect(estReponseFinale(h("h1"))).toBe(false);
    expect(estReponseFinale(undefined)).toBe(false);
  });
});
