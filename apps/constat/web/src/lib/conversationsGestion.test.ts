import { afterEach, describe, expect, it, vi, type Mock } from "vitest";
import * as conversations from "@/lib/conversations";
import type { ClientFils, Conversation } from "@/lib/conversations";

// Spec 46, client des fils (`lib/conversations.ts`) : renommer, retitrer au support, épingler,
// archiver, lister paginé, chercher dans les messages (client simulé).
//
// Formes fixées par ces tests (la spec nomme `renommer`, `epingler`, `archiver`, `lister` paginé,
// `chercher`) :
// - `Conversation` porte en plus `titreSaisi?: boolean`, `epingle?: boolean`, `archive?: boolean`,
//   `enCours?: boolean` (lu depuis `status === "busy"`) ;
// - `renommer(id, titre)` : 1 à 80 caractères, une ligne ; appelle `threads.update(id, { metadata:
//   { titre, titre_saisi: true } })` ; refuse vide ou > 80 caractères ;
// - `retitrerDepuisSupport(conversation, titreSupport)` : ne fait rien si `conversation.titreSaisi`
//   est vrai ; sinon appelle `threads.update(id, { metadata: { titre } })` sans poser
//   `titre_saisi: true` ;
// - `epingler(id, epingle)` : appelle `threads.update(id, { metadata: { epingle } })` ;
// - `archiver(id, archive)` : appelle `threads.update(id, { metadata: { archive } })` (jamais
//   `threads.delete`) ;
// - `listerConversations(projet, options?)` : `options = { offset?: number, limite?: number }` ;
//   rend `{ conversations: Conversation[], aPlus: boolean }` ;
// - `chercher(projet, texte)` : refuse < 3 caractères sans appeler le client ; lit au plus les 100
//   fils les plus récents, leurs états 5 à la fois au plus, s'arrête à 20 fils trouvés ; rend
//   `{ id, titre, misAJour, extrait }[]` avec `extrait.length <= 160`.
// Chargées par transtypage du module : tant que les fonctions manquent, chaque test échoue,
// jamais la compilation TypeScript.

interface ConversationEtendue extends Conversation {
  titreSaisi?: boolean;
  epingle?: boolean;
  archive?: boolean;
  enCours?: boolean;
}

interface PageConversations {
  conversations: ConversationEtendue[];
  aPlus: boolean;
}

interface ResultatRecherche {
  id: string;
  titre: string;
  misAJour: string;
  extrait: string;
}

interface ModuleConversations {
  renommer: (id: string, titre: string) => Promise<unknown>;
  retitrerDepuisSupport: (
    conversation: Pick<ConversationEtendue, "id" | "titreSaisi">,
    titreSupport: string,
  ) => Promise<boolean>;
  epingler: (id: string, epingle: boolean) => Promise<void>;
  archiver: (id: string, archive: boolean) => Promise<void>;
  listerConversations: (
    projet: string,
    options?: { offset?: number; limite?: number },
  ) => Promise<PageConversations>;
  chercher: (projet: string, texte: string) => Promise<ResultatRecherche[]>;
}

interface ThreadsSimules {
  create: Mock;
  search: Mock;
  update: Mock;
  getState: Mock;
  delete: Mock;
}

const moduleConv = () =>
  conversations as unknown as Partial<ModuleConversations> as ModuleConversations;

function clientSimule(surcharge: Partial<ThreadsSimules> = {}): ThreadsSimules {
  const threads: ThreadsSimules = {
    create: vi.fn().mockResolvedValue({ thread_id: "fil-1", updated_at: "" }),
    search: vi.fn().mockResolvedValue([]),
    update: vi.fn().mockResolvedValue({ thread_id: "fil-1", updated_at: "" }),
    getState: vi.fn().mockResolvedValue({ values: { messages: [] } }),
    delete: vi.fn().mockResolvedValue(undefined),
    ...surcharge,
  };
  conversations.definirClient({ threads } as unknown as ClientFils);
  return threads;
}

function fil(id: string, index: number, metadata: Record<string, unknown> = {}, status?: string) {
  return {
    thread_id: id,
    updated_at: new Date(Date.UTC(2026, 10, 1, 0, index)).toISOString(),
    metadata: { projet: "ventes", titre: `Fil ${id}`, ...metadata },
    ...(status ? { status } : {}),
  };
}

afterEach(() => conversations.definirClient(undefined));

describe("renommer et titre par le code", () => {
  // Bug attrapé : renommer oublie `titre_saisi: true`, donc le prochain support écrase le titre.
  it("renommer pose titre (une ligne) et titre_saisi: true", async () => {
    const threads = clientSimule();

    await moduleConv().renommer("fil-1", "  Marge par canal,\nT3  ");

    expect(threads.update).toHaveBeenCalledTimes(1);
    expect(threads.update).toHaveBeenCalledWith("fil-1", {
      metadata: { titre: "Marge par canal, T3", titre_saisi: true },
    });
  });

  // Bug attrapé : erreur de borne sur 1 ou 80 caractères, ou acceptation d'un titre vide / de 81 caractères.
  it("renommer accepte 1 à 80 caractères et refuse vide ou plus de 80 sans appeler le serveur", async () => {
    const threads = clientSimule();

    await moduleConv().renommer("fil-1", "A");
    await moduleConv().renommer("fil-1", "a".repeat(80));
    expect(threads.update).toHaveBeenCalledTimes(2);

    threads.update.mockClear();
    await expect(moduleConv().renommer("fil-1", "")).rejects.toThrow();
    await expect(moduleConv().renommer("fil-1", "   \n  ")).rejects.toThrow();
    await expect(moduleConv().renommer("fil-1", "a".repeat(81))).rejects.toThrow();
    expect(threads.update).not.toHaveBeenCalled();
  });

  // Bug attrapé : un support composé écrase un titre renommé manuellement par l'utilisateur.
  it("un support composé ne retouche pas un fil au titre saisi", async () => {
    const threads = clientSimule();

    const modifie = await moduleConv().retitrerDepuisSupport(
      { id: "fil-1", titreSaisi: true },
      "Bilan des ventes T3",
    );

    expect(modifie).toBe(false);
    expect(threads.update).not.toHaveBeenCalled();
  });

  // Bug attrapé : un support composé ne retitre pas un fil automatique, ou pose `titre_saisi: true`
  // par erreur (bloquant un support suivant).
  it("un support composé retitre un fil au titre automatique sans poser titre_saisi", async () => {
    const threads = clientSimule();

    const modifie = await moduleConv().retitrerDepuisSupport(
      { id: "fil-1", titreSaisi: false },
      "Bilan des ventes T3",
    );

    expect(modifie).toBe(true);
    expect(threads.update).toHaveBeenCalledTimes(1);
    const metadata = threads.update.mock.lastCall?.[1]?.metadata;
    expect(metadata).toEqual({ titre: "Bilan des ventes T3" });
    expect(metadata.titre_saisi).toBeUndefined();
  });
});

describe("epingler et archiver", () => {
  // Bug attrapé : épingler ou désépingler n'envoie pas la métadonnée `epingle`.
  it("epingler met à jour la métadonnée epingle", async () => {
    const threads = clientSimule();

    await moduleConv().epingler("fil-2", true);
    await moduleConv().epingler("fil-2", false);

    expect(threads.update.mock.calls).toEqual([
      ["fil-2", { metadata: { epingle: true } }],
      ["fil-2", { metadata: { epingle: false } }],
    ]);
  });

  // Bug attrapé : archiver supprime le fil au lieu de poser `archive: true` en métadonnée.
  it("archiver met à jour la métadonnée archive et ne supprime jamais le fil", async () => {
    const threads = clientSimule();

    await moduleConv().archiver("fil-3", true);
    await moduleConv().archiver("fil-3", false);

    expect(threads.delete).not.toHaveBeenCalled();
    expect(threads.update.mock.calls).toEqual([
      ["fil-3", { metadata: { archive: true } }],
      ["fil-3", { metadata: { archive: false } }],
    ]);
  });
});

describe("listerConversations paginé", () => {
  // Bug attrapé : la pagination n'envoie pas `offset`, ou indique `aPlus: false` quand il reste des fils.
  it("charge une page de 30 conversations, transmet offset et indique s'il en reste", async () => {
    const trenteEtUn = Array.from({ length: 31 }, (_, i) =>
      fil(
        `fil-${i}`,
        100 - i,
        {
          epingle: i === 0,
          archive: i === 1,
          titre_saisi: i === 2,
        },
        i === 3 ? "busy" : "idle",
      ),
    );
    const threads = clientSimule({ search: vi.fn().mockResolvedValue(trenteEtUn) });

    const page1 = await moduleConv().listerConversations("ventes", { offset: 0 });

    const requete1 = threads.search.mock.lastCall?.[0];
    expect(requete1.metadata).toEqual({ projet: "ventes" });
    expect(requete1.offset).toBe(0);
    expect(page1.conversations).toHaveLength(30);
    expect(page1.aPlus).toBe(true);
    expect(page1.conversations[0]).toMatchObject({ id: "fil-0", epingle: true });
    expect(page1.conversations[1]).toMatchObject({ id: "fil-1", archive: true });
    expect(page1.conversations[2]).toMatchObject({ id: "fil-2", titreSaisi: true });
    expect(page1.conversations[3]).toMatchObject({ id: "fil-3", enCours: true });

    const fin = [fil("fil-30", 1), fil("fil-31", 0)];
    threads.search.mockResolvedValueOnce(fin);

    const page2 = await moduleConv().listerConversations("ventes", { offset: 30 });

    expect(threads.search.mock.lastCall?.[0].offset).toBe(30);
    expect(page2.conversations.map((c) => c.id)).toEqual(["fil-30", "fil-31"]);
    expect(page2.aPlus).toBe(false);
  });

  // Bug attrapé : exactement 30 conversations affiche un bouton « Voir plus » inutile.
  it("indique aPlus: false quand il y a exactement 30 conversations", async () => {
    const trente = Array.from({ length: 30 }, (_, i) => fil(`fil-${i}`, 50 - i));
    clientSimule({ search: vi.fn().mockResolvedValue(trente) });

    const page = await moduleConv().listerConversations("ventes");

    expect(page.conversations).toHaveLength(30);
    expect(page.aPlus).toBe(false);
  });
});

describe("chercher", () => {
  // Bug attrapé : une recherche de moins de 3 caractères interroge quand même le serveur.
  it("refuse moins de 3 caractères par une phrase, sans aucun appel réseau", async () => {
    const threads = clientSimule();

    await expect(moduleConv().chercher("ventes", "ca")).rejects.toThrow(/3/);
    await expect(moduleConv().chercher("ventes", "  ")).rejects.toThrow();
    expect(threads.search).not.toHaveBeenCalled();
    expect(threads.getState).not.toHaveBeenCalled();
  });

  // Bug attrapé : la recherche remonte un résultat d'outil, rate un message assistant, ou déborde 160 caractères.
  it("rend les fils dont un message utilisateur ou assistant porte le texte, extrait <= 160, et ignore outils et contexte", async () => {
    const fils = [
      fil("fil-user", 4, { titre: "Question marge" }),
      fil("fil-ai", 3, { titre: "Réponse longue" }),
      fil("fil-outil", 2, { titre: "SQL seul" }),
      fil("fil-contexte", 1, { titre: "Contexte seul" }),
    ];
    const etats: Record<string, unknown> = {
      "fil-user": {
        values: { messages: [{ type: "human", content: "Compare la Marge par canal au T3." }] },
      },
      "fil-ai": {
        values: {
          messages: [
            { type: "human", content: "Analyse le trimestre." },
            {
              type: "ai",
              content:
                "Préambule détaillé sur les ventes. ".repeat(6) +
                "La marge nette atteint 18 %." +
                " Détail par magasin ensuite. ".repeat(6),
            },
          ],
        },
      },
      "fil-outil": {
        values: {
          messages: [
            { type: "human", content: "Donne le CA." },
            { type: "tool", content: "SELECT marge FROM ventes" },
            { type: "ai", content: "Le CA vaut 910." },
          ],
        },
      },
      "fil-contexte": {
        values: {
          messages: [
            {
              type: "human",
              content: "<contexte_projet>Glossaire : la marge est définie ici.</contexte_projet>",
            },
            { type: "human", content: "Bonjour" },
            { type: "ai", content: "Bonjour." },
          ],
        },
      },
    };
    const threads = clientSimule({
      search: vi.fn().mockResolvedValue(fils),
      getState: vi.fn().mockImplementation(async (id: string) => etats[id]),
    });

    const resultats = await moduleConv().chercher("ventes", "marge");

    const requete = threads.search.mock.lastCall?.[0];
    expect(requete.metadata).toEqual({ projet: "ventes" });
    expect(requete.limit).toBe(100);
    expect(requete.sortBy).toBe("updated_at");
    expect(requete.sortOrder).toBe("desc");

    expect(resultats.map((r) => r.id)).toEqual(["fil-user", "fil-ai"]);
    expect(resultats[0]).toMatchObject({
      id: "fil-user",
      titre: "Question marge",
      misAJour: fils[0]!.updated_at,
    });
    for (const r of resultats) {
      expect(r.extrait.length).toBeLessThanOrEqual(160);
      expect(r.extrait.toLowerCase()).toContain("marge");
    }
  });

  // Bug attrapé : les 100 états partent tous en parallèle (saturation du serveur) au lieu de 5 à la fois.
  it("lit au plus 5 états de fils en même temps", async () => {
    const fils = Array.from({ length: 18 }, (_, i) => fil(`fil-${i}`, 20 - i));
    let actifs = 0;
    let maxActifs = 0;

    clientSimule({
      search: vi.fn().mockResolvedValue(fils),
      getState: vi.fn().mockImplementation(async () => {
        actifs += 1;
        maxActifs = Math.max(maxActifs, actifs);
        await new Promise((resolve) => setTimeout(resolve, 5));
        actifs -= 1;
        return { values: { messages: [{ type: "human", content: "Aucun mot visé ici" }] } };
      }),
    });

    const resultats = await moduleConv().chercher("ventes", "marge");

    expect(resultats).toEqual([]);
    expect(maxActifs).toBeLessThanOrEqual(5);
    expect(maxActifs).toBeGreaterThan(1);
  });

  // Bug attrapé : la recherche continue après 20 fils trouvés et renvoie 35 résultats.
  it("s'arrête à 20 fils trouvés sans lire tous les fils restants", async () => {
    const fils = Array.from({ length: 40 }, (_, i) => fil(`fil-${i}`, 50 - i));
    const getState = vi.fn().mockResolvedValue({
      values: { messages: [{ type: "human", content: "Analyse de la marge" }] },
    });
    clientSimule({ search: vi.fn().mockResolvedValue(fils), getState });

    const resultats = await moduleConv().chercher("ventes", "marge");

    expect(resultats).toHaveLength(20);
    // Par lots de 5 au plus : au plus 25 appels (20 suffisent), jamais 40.
    expect(getState.mock.calls.length).toBeLessThanOrEqual(25);
  });
});
