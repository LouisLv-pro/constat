import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

// Spec 40 : chiffres de la conversation, signalés côté interface.
//
// Forme fixée par ces tests (la spec ne nomme pas les fonctions du front) :
// - `features/chat/chiffres.ts` (module pur) :
//   - `BULLE_ABSENT` : `"Ce nombre ne vient d'aucune analyse de cette conversation."` ;
//   - `chiffresDuMessage(chiffresDuTour, idMessage)` : `NombreConversation[] | null` (`null` si
//     le contrôle ne correspond pas à ce message) ;
//   - `ligneChiffres(chiffresDuTour, idMessage, estAncien?)` : `string | null`. Rend
//     `"1 nombre non retrouvé dans les analyses"` (ou au pluriel) quand au moins un nombre est
//     `absent`, `null` quand aucun n'est `absent`, `"Contrôle non rejoué pour les anciens messages"`
//     pour un ancien message sans marques (`estAncien` vrai), `null` sinon ;
//   - `decouperTexteChiffres(texte, nombres, decalage?)` : découpe une tranche de texte commençant
//     à `decalage` en segments `{ type: "texte" | "absent" | "retrouve", texte, entree? }` selon
//     `debut`/`fin` ; les nombres `exempte` restent en texte simple ;
//   - `preuveDeNombre(entree)` : première cellule `{ analyse, colonne, ligne, repere }` pour un
//     nombre `retrouve`, `null` sinon ;
//   - `ouvrirPreuveNombre(entree, onOuvrir)` : appelle `onOuvrir(cellule, entree)` pour un nombre
//     `retrouve` (et rend `true`), rien (`false`) pour `absent` ou `exempte`.
// - `features/chat/Markdown.tsx` : `Markdown` accepte les props optionnelles `chiffres` et
//   `onOuvrirPreuve` : un nombre `absent` est marqué à sa position (même dans `**gras**` ou une
//   liste) avec la bulle `BULLE_ABSENT` (`title`), un nombre `retrouve` est un `<button>` cliquable
//   pour ouvrir sa preuve, un nombre `exempte` reste en texte simple.
// Chargés à l'exécution : tant que le code manque, chaque test échoue, pas la compilation.

type EtatChiffre = "retrouve" | "exempte" | "absent";

interface CelluleChiffre {
  analyse: string;
  colonne: string;
  ligne: number;
  repere: Record<string, string>;
}

interface NombreConversation {
  nombre: string;
  debut: number;
  fin: number;
  etat: EtatChiffre;
  cellules: CelluleChiffre[];
  plusieurs?: boolean;
  raison?: string;
}

interface ChiffresDuTour {
  message: string;
  nombres: NombreConversation[];
}

type SegmentChiffre =
  | { type: "texte"; texte: string }
  | { type: "absent"; texte: string; entree: NombreConversation }
  | { type: "retrouve"; texte: string; entree: NombreConversation };

interface ModuleChiffres {
  BULLE_ABSENT: string;
  chiffresDuMessage: (
    chiffresDuTour: ChiffresDuTour | null | undefined,
    idMessage: string | undefined,
  ) => NombreConversation[] | null;
  ligneChiffres: (
    chiffresDuTour: ChiffresDuTour | null | undefined,
    idMessage: string | undefined,
    estAncien?: boolean,
  ) => string | null;
  decouperTexteChiffres: (
    texte: string,
    nombres: readonly NombreConversation[],
    decalage?: number,
  ) => SegmentChiffre[];
  preuveDeNombre: (entree: NombreConversation) => CelluleChiffre | null;
  ouvrirPreuveNombre: (
    entree: NombreConversation,
    onOuvrir: (cellule: CelluleChiffre, entree: NombreConversation) => void,
  ) => boolean;
}

interface ModuleMarkdown {
  Markdown: (props: {
    children: string;
    chiffres?: readonly NombreConversation[] | null;
    onOuvrirPreuve?: (cellule: CelluleChiffre, entree: NombreConversation) => void;
  }) => ReactNode;
}

const CHEMIN_CHIFFRES = "./chiffres";
const CHEMIN_MARKDOWN = "./Markdown";

async function chiffres(): Promise<ModuleChiffres> {
  return (await import(/* @vite-ignore */ CHEMIN_CHIFFRES)) as ModuleChiffres;
}

async function markdown(): Promise<ModuleMarkdown> {
  return (await import(/* @vite-ignore */ CHEMIN_MARKDOWN)) as ModuleMarkdown;
}

const BULLE = "Ce nombre ne vient d'aucune analyse de cette conversation.";

const CELLULE_PARIS: CelluleChiffre = {
  analyse: "ca-par-ville",
  colonne: "ca",
  ligne: 1,
  repere: { ville: "Paris" },
};

const CELLULE_LYON: CelluleChiffre = {
  analyse: "ca-par-ville",
  colonne: "ca",
  ligne: 2,
  repere: { ville: "Lyon" },
};

function entreeDans(
  texte: string,
  nombre: string,
  etat: EtatChiffre,
  options: { cellules?: CelluleChiffre[]; raison?: string; aPartirDe?: number } = {},
): NombreConversation {
  const debut = texte.indexOf(nombre, options.aPartirDe ?? 0);
  if (debut === -1) throw new Error(`« ${nombre} » introuvable dans ${texte}`);
  return {
    nombre,
    debut,
    fin: debut + nombre.length,
    etat,
    cellules: options.cellules ?? [],
    ...(options.raison ? { raison: options.raison } : {}),
  };
}

function decoderEntites(html: string): string {
  return html
    .replace(/&#x27;|&apos;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");
}

function texteSeul(html: string): string {
  return decoderEntites(html.replace(/<[^>]+>/g, ""));
}

describe("chiffresDuMessage", () => {
  // Bug attrapé : les marques du dernier tour s'affichent sur un autre message du fil.
  it("rend les nombres uniquement pour le message qui correspond à son id", async () => {
    const { chiffresDuMessage } = await chiffres();
    const n = entreeDans("Paris fait 420.", "420", "retrouve", { cellules: [CELLULE_PARIS] });
    const etat: ChiffresDuTour = { message: "msg-2", nombres: [n] };

    expect(chiffresDuMessage(etat, "msg-2")).toEqual([n]);
    expect(chiffresDuMessage(etat, "msg-1")).toBeNull();
    expect(chiffresDuMessage(etat, undefined)).toBeNull();
    expect(chiffresDuMessage(null, "msg-2")).toBeNull();
    expect(chiffresDuMessage(undefined, "msg-2")).toBeNull();
  });
});

describe("ligneChiffres", () => {
  // Bug attrapé : la ligne « 0 nombre non retrouvé » apparaît même quand tout est vérifié.
  it("n'affiche aucune ligne quand tous les nombres sont retrouvés ou exemptés", async () => {
    const { ligneChiffres } = await chiffres();
    const texte = "En 2026, Paris réalise 420.";
    const etat: ChiffresDuTour = {
      message: "msg-1",
      nombres: [
        entreeDans(texte, "2026", "exempte", { raison: "année" }),
        entreeDans(texte, "420", "retrouve", { cellules: [CELLULE_PARIS] }),
      ],
    };

    expect(ligneChiffres(etat, "msg-1")).toBeNull();
    expect(ligneChiffres({ message: "msg-1", nombres: [] }, "msg-1")).toBeNull();
  });

  // Bug attrapé : le singulier « 1 nombre non retrouvé » n'apparaît pas ou accorde mal.
  it("affiche « 1 nombre non retrouvé dans les analyses » pour un seul absent", async () => {
    const { ligneChiffres } = await chiffres();
    const texte = "Paris fait 420, hausse de 8 %.";
    const etat: ChiffresDuTour = {
      message: "msg-1",
      nombres: [
        entreeDans(texte, "420", "retrouve", { cellules: [CELLULE_PARIS] }),
        entreeDans(texte, "8 %", "absent"),
      ],
    };

    expect(ligneChiffres(etat, "msg-1")).toBe("1 nombre non retrouvé dans les analyses");
  });

  // Bug attrapé : compte tous les nombres (retrouvés et exemptés compris) au lieu des seuls
  // absents, ou laisse « nombre » au singulier au-delà de 1.
  it("compte les seuls nombres absents au pluriel", async () => {
    const { ligneChiffres } = await chiffres();
    const texte = "En 2026, Paris fait 420, hausse de 8 % et marge de 15 %.";
    const etat: ChiffresDuTour = {
      message: "msg-1",
      nombres: [
        entreeDans(texte, "2026", "exempte", { raison: "année" }),
        entreeDans(texte, "420", "retrouve", { cellules: [CELLULE_PARIS] }),
        entreeDans(texte, "8 %", "absent"),
        entreeDans(texte, "15 %", "absent"),
      ],
    };

    expect(ligneChiffres(etat, "msg-1")).toBe("2 nombres non retrouvés dans les analyses");
  });

  // Bug attrapé : sur un fil rouvert, les anciens messages affichent « non vérifié » ou rien
  // au lieu de « contrôle non rejoué pour les anciens messages ».
  it("dit « contrôle non rejoué pour les anciens messages » pour un ancien tour sans marques", async () => {
    const { ligneChiffres } = await chiffres();
    const etat: ChiffresDuTour = { message: "msg-2", nombres: [] };

    const ligne = ligneChiffres(etat, "msg-1", true);

    expect(ligne).not.toBeNull();
    expect(ligne?.toLowerCase()).toContain("contrôle non rejoué pour les anciens messages");
    expect(ligneChiffres(etat, "msg-1", false)).toBeNull();
    expect(ligneChiffres(null, "msg-2", false)).toBeNull();
  });
});

describe("decouperTexteChiffres", () => {
  // Bug attrapé : découpe perdue, `exempte` souligné comme absent, ou perte de caractères.
  it("sépare retrouvés et absents à leurs positions et laisse les exemptés en texte simple", async () => {
    const { decouperTexteChiffres } = await chiffres();
    const texte = "En 2026, Paris fait 420, hausse de 8 %.";
    const n2026 = entreeDans(texte, "2026", "exempte", { raison: "année" });
    const n420 = entreeDans(texte, "420", "retrouve", { cellules: [CELLULE_PARIS] });
    const n8 = entreeDans(texte, "8 %", "absent");

    const segments = decouperTexteChiffres(texte, [n2026, n420, n8]);

    expect(segments.map((s) => s.texte).join("")).toBe(texte);
    expect(segments.filter((s) => s.type === "retrouve").map((s) => s.texte)).toEqual(["420"]);
    expect(segments.filter((s) => s.type === "absent").map((s) => s.texte)).toEqual(["8 %"]);
    expect(segments.every((s) => s.texte !== "2026")).toBe(true);
  });

  // Bug attrapé : le décalage d'un nœud dans `**gras**` ou une liste est ignoré : les positions
  // globales du message tombent à côté dans la tranche.
  it("applique le décalage d'une tranche interne (ex. texte à l'intérieur d'un gras)", async () => {
    const { decouperTexteChiffres } = await chiffres();
    const brut = "Hausse de **8 %** cette année.";
    const n8 = entreeDans(brut, "8 %", "absent");
    const decalage = brut.indexOf("8 %");

    const segments = decouperTexteChiffres("8 %", [n8], decalage);

    expect(segments).toEqual([{ type: "absent", texte: "8 %", entree: n8 }]);
  });

  // Bug attrapé : recherche par sous-chaîne (`indexOf`) au lieu de `debut`/`fin` : quand le même
  // nombre apparaît deux fois, la mauvaise occurrence est marquée.
  it("distingue deux occurrences du même nombre grâce à debut et fin", async () => {
    const { decouperTexteChiffres } = await chiffres();
    const texte = "Mesuré : 8 %, estimé : 8 %.";
    const premier = entreeDans(texte, "8 %", "retrouve", { cellules: [CELLULE_LYON] });
    const second = entreeDans(texte, "8 %", "absent", { aPartirDe: premier.fin });

    const segments = decouperTexteChiffres(texte, [premier, second]);

    expect(segments).toEqual([
      { type: "texte", texte: "Mesuré : " },
      { type: "retrouve", texte: "8 %", entree: premier },
      { type: "texte", texte: ", estimé : " },
      { type: "absent", texte: "8 %", entree: second },
      { type: "texte", texte: "." },
    ]);
  });

  // Bug attrapé : bornes incohérentes ou hors tranche font lever ou tronquent le texte.
  it("ignore les bornes invalides ou hors tranche sans altérer le texte", async () => {
    const { decouperTexteChiffres } = await chiffres();
    const texte = "Paris mène.";
    const invalides: NombreConversation[] = [
      { nombre: "1", debut: -5, fin: 2, etat: "absent", cellules: [] },
      { nombre: "2", debut: 5, fin: 3, etat: "absent", cellules: [] },
      { nombre: "3", debut: 100, fin: 105, etat: "absent", cellules: [] },
    ];

    const segments = decouperTexteChiffres(texte, invalides);

    expect(segments.map((s) => s.texte).join("")).toBe(texte);
    expect(segments.every((s) => s.type === "texte")).toBe(true);
  });
});

describe("preuveDeNombre et ouvrirPreuveNombre", () => {
  // Bug attrapé : cliquer un nombre `retrouve` n'ouvre pas sa cellule, ou cliquer un `absent`
  // ouvre une preuve vide.
  it("ouvre la cellule d'un nombre retrouvé et ignore absent ou exempté", async () => {
    const { preuveDeNombre, ouvrirPreuveNombre } = await chiffres();
    const onOuvrir = vi.fn();
    const retrouve = entreeDans("Paris fait 420.", "420", "retrouve", {
      cellules: [CELLULE_PARIS, CELLULE_LYON],
    });
    const absent = entreeDans("Hausse de 8 %.", "8 %", "absent");
    const exempte = entreeDans("En 2026.", "2026", "exempte", { raison: "année" });

    expect(preuveDeNombre(retrouve)).toEqual(CELLULE_PARIS);
    expect(preuveDeNombre(absent)).toBeNull();
    expect(preuveDeNombre(exempte)).toBeNull();

    expect(ouvrirPreuveNombre(retrouve, onOuvrir)).toBe(true);
    expect(onOuvrir).toHaveBeenCalledTimes(1);
    expect(onOuvrir).toHaveBeenCalledWith(CELLULE_PARIS, retrouve);

    expect(ouvrirPreuveNombre(absent, onOuvrir)).toBe(false);
    expect(ouvrirPreuveNombre(exempte, onOuvrir)).toBe(false);
    expect(onOuvrir).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : `BULLE_ABSENT` ne reprend pas le libellé exact de la spec.
  it("expose le texte exact de la bulle d'un nombre absent", async () => {
    const { BULLE_ABSENT } = await chiffres();

    expect(BULLE_ABSENT).toBe(BULLE);
  });
});

describe("Markdown avec chiffres marqués", () => {
  // Bug attrapé : un nombre absent dans une phrase en gras (`**8 %**`) n'est pas marqué ou casse
  // le rendu du gras (marqueurs `**` affichés en clair).
  it("marque un nombre absent à sa position dans une phrase en gras avec sa bulle", async () => {
    const { Markdown } = await markdown();
    const texte = "Lyon est en hausse de **8 %** cette année.";
    const n8 = entreeDans(texte, "8 %", "absent");

    const html = decoderEntites(renderToStaticMarkup(<Markdown chiffres={[n8]}>{texte}</Markdown>));

    expect(html).toContain("<strong>");
    expect(html).not.toContain("**");
    expect(html).toContain(BULLE);
    expect(html).toMatch(
      /<strong>[\s\S]*title="Ce nombre ne vient d'aucune analyse de cette conversation\."[\s\S]*8 %[\s\S]*<\/strong>/,
    );
    expect(texteSeul(html)).toContain("Lyon est en hausse de 8 % cette année.");
  });

  // Bug attrapé : dans une liste Markdown, les positions sont décalées par les puces `- ` ou les
  // nombres retrouvés ne sont pas rendus cliquables (`<button>`).
  it("marque un absent et rend un retrouvé cliquable dans une liste à puces", async () => {
    const { Markdown } = await markdown();
    const texte = "Synthèse :\n- Paris réalise **420 k€**\n- Hausse estimée à 8 %";
    const n420 = entreeDans(texte, "420 k", "retrouve", { cellules: [CELLULE_PARIS] });
    const n8 = entreeDans(texte, "8 %", "absent");

    const html = decoderEntites(
      renderToStaticMarkup(
        <Markdown chiffres={[n420, n8]} onOuvrirPreuve={() => {}}>
          {texte}
        </Markdown>,
      ),
    );

    expect(html).toContain("<ul>");
    expect(html).toContain("<li>");
    expect(html).toMatch(/<button\b[^>]*>[\s\S]*420 k[\s\S]*<\/button>/);
    expect(html).toContain(BULLE);
    expect(html).toMatch(
      /<li>[\s\S]*title="Ce nombre ne vient d'aucune analyse de cette conversation\."[\s\S]*8 %[\s\S]*<\/li>/,
    );
  });

  // Bug attrapé : quand un même nombre apparaît deux fois, l'interface marque la première
  // occurrence au lieu de celle désignée par `debut`/`fin`.
  it("ne marque que la bonne occurrence quand le même nombre apparaît deux fois", async () => {
    const { Markdown } = await markdown();
    const texte = "Mesuré : 8 %, estimé : 8 %.";
    const premier = entreeDans(texte, "8 %", "retrouve", { cellules: [CELLULE_LYON] });
    const second = entreeDans(texte, "8 %", "absent", { aPartirDe: premier.fin });

    const html = decoderEntites(
      renderToStaticMarkup(
        <Markdown chiffres={[premier, second]} onOuvrirPreuve={() => {}}>
          {texte}
        </Markdown>,
      ),
    );

    const bulles = html.match(/Ce nombre ne vient d'aucune analyse de cette conversation\./g) ?? [];
    const boutons = html.match(/<button\b[\s\S]*?<\/button>/g) ?? [];
    expect(bulles).toHaveLength(1);
    expect(boutons).toHaveLength(1);
    expect(html.indexOf("<button")).toBeLessThan(html.indexOf(BULLE));
  });

  // Bug attrapé : un nombre exempté (année) est marqué comme absent ou cliquable, ou les règles
  // de sécurité de `Markdown` (pas d'image, lien inerte) disparaissent quand `chiffres` est passé.
  it("laisse un nombre exempté en texte simple et conserve la sécurité de Markdown", async () => {
    const { Markdown } = await markdown();
    const texte =
      "En 2026, hausse de 8 %, voir [le lien](https://exemple.test/r) et ![x](https://exemple.test/a.png).";
    const n2026 = entreeDans(texte, "2026", "exempte", { raison: "année" });
    const n8 = entreeDans(texte, "8 %", "absent");

    const html = decoderEntites(
      renderToStaticMarkup(<Markdown chiffres={[n2026, n8]}>{texte}</Markdown>),
    );

    const bulles = html.match(/Ce nombre ne vient d'aucune analyse de cette conversation\./g) ?? [];
    expect(bulles).toHaveLength(1);
    expect(html).not.toMatch(/title="[^"]*"[^>]*>2026/);
    expect(html).not.toContain("<button");
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<a ");
    expect(html).not.toContain("href=");
    expect(texteSeul(html)).toContain("2026");
  });
});
