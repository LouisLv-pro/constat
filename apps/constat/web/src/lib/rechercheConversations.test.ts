import { describe, expect, it } from "vitest";

// Spec 46, « Filtre et recherche » : fonction pure d'extraction d'extrait et de normalisation,
// testée sans réseau (demandée à part par la spec).
//
// Forme fixée par ces tests, module pur `lib/rechercheConversations.ts` :
// - `LONGUEUR_MIN_RECHERCHE` : 3 ;
// - `LONGUEUR_EXTRAIT` : 160 ;
// - `normaliserTexte(texte)` : minuscules, sans accent ni diacritique ;
// - `validerRecherche(texte)` : `{ ok: true, requete }` si au moins 3 caractères utiles après
//   trim, sinon `{ ok: false, message }` (phrase non vide pour l'utilisateur) ;
// - `extraireExtrait(messages, texte)` : parcourt les messages de l'utilisateur (`human` / `user`)
//   et de l'assistant (`ai` / `assistant`), ignore les résultats d'outils (`tool`), les messages
//   système (`system`) et les blocs `<contexte_projet>...</contexte_projet>` /
//   `<contexte_tour>...</contexte_tour>`. Compare sans casse ni accent. Rend un extrait d'au plus
//   160 caractères autour de la première occurrence, ou `null` si absent.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface BlocTexte {
  type: string;
  text?: string;
}

interface MessageRecherche {
  type?: string;
  role?: string;
  content: string | readonly BlocTexte[];
}

type ValidationRecherche = { ok: true; requete: string } | { ok: false; message: string };

interface ModuleRecherche {
  LONGUEUR_MIN_RECHERCHE: number;
  LONGUEUR_EXTRAIT: number;
  normaliserTexte: (texte: string) => string;
  validerRecherche: (texte: string) => ValidationRecherche;
  extraireExtrait: (messages: readonly MessageRecherche[], texte: string) => string | null;
}

const CHEMIN = "./rechercheConversations";

async function charger(): Promise<ModuleRecherche> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleRecherche;
}

describe("constantes et normalisation", () => {
  // Bug attrapé : bornes différentes de celles de la spec (3 caractères minimum, extrait de 160).
  it("expose les bornes de la spec", async () => {
    const { LONGUEUR_MIN_RECHERCHE, LONGUEUR_EXTRAIT } = await charger();

    expect(LONGUEUR_MIN_RECHERCHE).toBe(3);
    expect(LONGUEUR_EXTRAIT).toBe(160);
  });

  // Bug attrapé : une recherche sans accent (« region ») rate « Région » ou « RÉGION ».
  it("normalise sans casse ni accent", async () => {
    const { normaliserTexte } = await charger();

    expect(normaliserTexte("Ventes Région ÉTÉ")).toBe("ventes region ete");
    expect(normaliserTexte("Chiffre d'affaires œuvre")).toBe(
      normaliserTexte("CHIFFRE D'AFFAIRES œuvre"),
    );
  });
});

describe("validerRecherche", () => {
  // Bug attrapé : une recherche de 1 ou 2 caractères lance la lecture de 100 fils inutilement.
  it.each(["", "   ", "a", "ca", "  ca  "])(
    "refuse « %s » (moins de 3 caractères utiles) avec une phrase",
    async (texte) => {
      const { validerRecherche } = await charger();

      const resultat = validerRecherche(texte);

      expect(resultat.ok).toBe(false);
      if (!resultat.ok) {
        expect(resultat.message.trim()).not.toBe("");
        expect(resultat.message).toMatch(/3/);
      }
    },
  );

  // Bug attrapé : une recherche exactement longue de 3 caractères est refusée par une erreur `<` vs `<=`.
  it("accepte 3 caractères ou plus après retrait des espaces de bord", async () => {
    const { validerRecherche } = await charger();

    expect(validerRecherche("  tva  ")).toEqual({ ok: true, requete: "tva" });
    expect(validerRecherche("marge")).toEqual({ ok: true, requete: "marge" });
  });
});

describe("extraireExtrait", () => {
  // Bug attrapé : la recherche ne lit que les messages de l'utilisateur et manque les réponses.
  it("trouve dans un message utilisateur ou assistant, sans casse ni accent", async () => {
    const { extraireExtrait } = await charger();

    const depuisUtilisateur = extraireExtrait(
      [{ type: "human", content: "Quelle est la marge par région au T3 ?" }],
      "REGION",
    );
    expect(depuisUtilisateur).not.toBeNull();
    expect(depuisUtilisateur).toContain("région");

    const depuisAssistant = extraireExtrait(
      [
        { type: "human", content: "Montre les ventes." },
        { type: "ai", content: "La marge nette progresse de 4 points en Bretagne." },
      ],
      "marge",
    );
    expect(depuisAssistant).not.toBeNull();
    expect(depuisAssistant).toContain("marge");
  });

  // Bug attrapé : un message stocké sous forme de blocs (`[{ type: "text", text }]`) est ignoré.
  it("lit aussi les messages en tableau de blocs et accepte la forme role user/assistant", async () => {
    const { extraireExtrait } = await charger();

    const extrait = extraireExtrait(
      [
        {
          role: "assistant",
          content: [
            { type: "text", text: "Analyse terminée : " },
            { type: "text", text: "le canal web dépasse le magasin." },
          ],
        },
      ],
      "canal web",
    );

    expect(extrait).not.toBeNull();
    expect(extrait).toContain("canal web");
  });

  // Bug attrapé : un long message déborde de 160 caractères ou coupe avant l'occurrence trouvée.
  it("rend un extrait d'au plus 160 caractères autour de la première occurrence", async () => {
    const { extraireExtrait, LONGUEUR_EXTRAIT } = await charger();
    const avant = "Début du commentaire sur le trimestre écoulé. ".repeat(8);
    const apres = "Suite détaillée des observations par agence. ".repeat(8);
    const message = `${avant}marge brute par canal${apres}`;

    const extrait = extraireExtrait([{ type: "ai", content: message }], "marge brute");

    expect(extrait).not.toBeNull();
    expect(extrait!.length).toBeLessThanOrEqual(LONGUEUR_EXTRAIT);
    expect(extrait!.toLowerCase()).toContain("marge brute");
  });

  // Bug attrapé : un mot présent uniquement dans un résultat d'outil remonte dans les résultats.
  it("ignore les résultats d'outils", async () => {
    const { extraireExtrait } = await charger();

    const extrait = extraireExtrait(
      [
        { type: "human", content: "Donne le total." },
        { type: "tool", content: "ville,marge\nParis,420\n" },
        { role: "tool", content: "marge calculée par SQL" },
        { type: "ai", content: "Le total vaut 420." },
      ],
      "marge",
    );

    expect(extrait).toBeNull();
  });

  // Bug attrapé : le contexte injecté (`<contexte_projet>` ou `<contexte_tour>`) dans un message
  // `human` fait remonter tous les fils du projet pour n'importe quel nom de colonne ou terme.
  it("ignore les messages système et les blocs de contexte projet ou tour", async () => {
    const { extraireExtrait } = await charger();

    const extrait = extraireExtrait(
      [
        { type: "system", content: "Tu es un analyste de marge." },
        {
          type: "human",
          content: "<contexte_projet>\nGlossaire : la marge brute.\n</contexte_projet>",
        },
        {
          type: "human",
          content: "<contexte_tour>\nDate du jour : marge du mois.\n</contexte_tour>",
        },
        { type: "human", content: "Compare Paris et Lyon." },
        { type: "ai", content: "Paris devance Lyon." },
      ],
      "marge",
    );

    expect(extrait).toBeNull();
  });

  // Bug attrapé : un message utilisateur contenant un bloc de contexte suivi de la vraie question
  // est entièrement jeté au lieu d'ignorer le bloc de contexte seulement, ou le résultat d'outil
  // masque l'occurrence suivante dans un vrai message.
  it("ignore l'occurrence d'un outil et retient celle du message utilisateur qui suit", async () => {
    const { extraireExtrait } = await charger();

    const extrait = extraireExtrait(
      [
        { type: "tool", content: "colonne: marge_brute_sql" },
        { type: "human", content: "Explique la marge en Bretagne." },
      ],
      "marge",
    );

    expect(extrait).not.toBeNull();
    expect(extrait).toContain("Bretagne");
    expect(extrait).not.toContain("marge_brute_sql");
  });

  // Bug attrapé : `extraireExtrait` rend une chaîne vide au lieu de `null` quand rien ne correspond.
  it("rend null quand aucun message ne porte le texte", async () => {
    const { extraireExtrait } = await charger();

    expect(
      extraireExtrait(
        [
          { type: "human", content: "Ventes de janvier" },
          { type: "ai", content: "120 milliers d'euros." },
        ],
        "stock",
      ),
    ).toBeNull();
  });
});
