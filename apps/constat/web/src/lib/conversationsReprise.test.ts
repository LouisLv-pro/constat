import { afterEach, describe, expect, it, vi } from "vitest";
import {
  definirClient,
  lireFilSansMessage,
  pointAvantMessage,
  type ClientFils,
} from "@/lib/conversations";

type Lecture = NonNullable<ClientFils["threads"]["getHistory"]>;
type Point = Awaited<ReturnType<Lecture>>[number];

const point = (id: string, ...messages: string[]): Point => ({
  checkpoint: { checkpoint_id: id },
  values: { messages: messages.map((m) => ({ id: m })) },
});

/** Un serveur qui sert `points` par pages, `max` au plus par page, comme quand il borne sa réponse. */
function servir(points: Point[], max = Infinity) {
  const getHistory = vi.fn<Lecture>(async (_fil, { limit, before }) => {
    const avant = before?.configurable.checkpoint_id;
    const debut = avant ? points.findIndex((p) => p.checkpoint?.checkpoint_id === avant) + 1 : 0;
    return points.slice(debut, debut + Math.min(limit, max));
  });
  definirClient({ threads: { getHistory } as unknown as ClientFils["threads"] });
  return getHistory;
}

afterEach(() => definirClient(undefined));

describe("pointAvantMessage", () => {
  const fil = [point("p3", "h1", "a1", "h2", "a2"), point("p2", "h1", "a1"), point("p1")];

  // Bug attrapé : le fil repart de son dernier point, le message modifié s'ajoute à la fin.
  it("rend le point le plus récent qui ne contient pas encore le message", async () => {
    servir(fil);
    const ids = ["h1", "a1", "h2", "a2"];
    expect(await pointAvantMessage("fil", "h3", 1)).toEqual({ id: "p3", ids });
    expect(await pointAvantMessage("fil", "h2", 2)).toEqual({ id: "p2", ids: ["h1", "a1"] });
    expect(await pointAvantMessage("fil", "h1", 3)).toEqual({ id: "p1", ids: [] });
  });

  // Bug attrapé : la lecture de tout l'historique, états entiers compris, rend « Modifier » lent ;
  // ou des pages d'un point, et autant d'attentes que de tours réessayés.
  it("ne lit que les points d'envoi, vingt au moins, et leurs seuls messages", async () => {
    const lire = servir(fil);
    await pointAvantMessage("fil", "h2", 2);
    await pointAvantMessage("fil", "h2", 45);
    const options = { metadata: { source: "input" }, select: ["checkpoint", "values.messages"] };
    expect(lire.mock.calls).toEqual([
      ["fil", { limit: 20, ...options }],
      ["fil", { limit: 45, ...options }],
    ]);
  });

  // Bug attrapé : après une première modification, la seconde repart de la branche abandonnée (`p3`).
  it("suit la branche courante après une modification", async () => {
    servir([point("p2b", "h1", "a1"), ...fil]);
    expect((await pointAvantMessage("fil", "h2b", 1))?.id).toBe("p2b");
    expect((await pointAvantMessage("fil", "h1", 2))?.id).toBe("p1");
  });

  // Bug attrapé : un tour réessayé ajoute un point, la page prévue ne suffit plus ; ou une page plus
  // courte que demandé passe pour la fin de l'historique.
  it("continue à la page suivante, même quand le serveur les raccourcit", async () => {
    const lire = servir([point("p3bis", "h1", "a1", "h2", "a2"), ...fil], 1);
    expect((await pointAvantMessage("fil", "h2", 2))?.id).toBe("p2");
    expect(lire).toHaveBeenCalledTimes(3);
  });

  it("rend null pour un message dont aucun point n'est gardé", async () => {
    servir([point("p3", "h1", "a1")]);
    expect(await pointAvantMessage("fil", "h1", 1)).toBeNull();
  });
});

describe("lireFilSansMessage", () => {
  const servirFil = (status: string, messages: unknown[]) =>
    definirClient({
      threads: {
        get: async () => ({ thread_id: "f", updated_at: "", status }),
        getState: async () => ({ values: { messages } }),
      } as unknown as ClientFils["threads"],
    });

  // Bug attrapé : un fil qui attend son tour passe pour vide, ou un fil vide est relu sans fin.
  it("distingue un fil qui attend, un fil lisible et un fil vide", async () => {
    servirFil("busy", []);
    expect(await lireFilSansMessage("f")).toBe("attente");
    servirFil("busy", [{ id: "h1" }]);
    expect(await lireFilSansMessage("f")).toBe("lisible");
    servirFil("idle", []);
    expect(await lireFilSansMessage("f")).toBe("vide");
  });
});
