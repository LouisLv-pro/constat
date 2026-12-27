// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { definirClient, type AnalyseLue } from "@/lib/projets";
import type { NombreConversation } from "./chiffres";
import { PreuveNombre } from "./PreuveNombre";

// Specs 64 et 65 : boîte de preuve d'un nombre, largeur, requête lisible, copie, cellule prouvée.
//
// Contrat fixé par ces tests (la spec ne le nomme pas) :
// - la requête est dans un `<pre>` de la boîte ; ses lignes mises en forme y sont séparées par
//   `\n` (le texte du `<pre>` découpé sur `\n` donne une clause par ligne) ;
// - le bouton de copie de la requête a pour nom accessible « Copier » (distinct de « Copier en
//   CSV ») et écrit le SQL enregistré par `navigator.clipboard.writeText` ;
// - la cellule prouvée porte `data-prouvee="true"`, sa ligne `<tr>` aussi ; aucune autre ;
// - repli du tableau : voir `features/support/tableauAnalyse.test.tsx`.
// Seul le réseau est simulé (client de l'agent par `definirClient`).
//
// jsdom ne calcule pas les largeurs : le critère « la boîte n'est pas plus large que sa largeur
// maximale » est vérifié par les classes qui le garantissent, pas par une mesure.

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  cleanup();
  definirClient(undefined);
});

function lignes(n: number) {
  return Array.from({ length: n }, (_, i) => ({ ville: `Ville ${i + 1}`, ca: (i + 1) * 10 }));
}

function analyse(sql: string, n = 3): AnalyseLue {
  return {
    id: "ca-par-ville",
    sql,
    description: "Chiffre d'affaires par ville",
    choix: {},
    colonnes: ["ville", "ca"],
    lignes: lignes(n),
  };
}

function simulerLecture(lue: AnalyseLue) {
  definirClient({
    runs: { wait: vi.fn().mockResolvedValue({ ok: true, erreur: null, resultat: lue }) },
  } as never);
}

function entree(ligne: number): NombreConversation {
  const cellule = {
    analyse: "ca-par-ville",
    colonne: "ca",
    ligne,
    repere: { ville: `Ville ${ligne}` },
  };
  return { nombre: String(ligne * 10), debut: 0, fin: 3, etat: "retrouve", cellules: [cellule] };
}

async function ouvrir(lue: AnalyseLue, ligne = 2) {
  simulerLecture(lue);
  const e = entree(ligne);
  render(
    <PreuveNombre
      projet="ventes"
      preuve={{ cellule: e.cellules[0]!, entree: e }}
      onFermer={() => undefined}
    />,
  );
  const boite = await screen.findByRole("dialog");
  await within(boite).findByRole("table");
  return boite;
}

/** Déplie la requête si elle est repliée derrière un déclencheur (la spec 65 ne le tranche pas). */
async function afficherRequete(boite: HTMLElement): Promise<HTMLPreElement> {
  const declencheur = within(boite).queryByRole("button", { name: /requête SQL/i });
  if (declencheur && declencheur.getAttribute("aria-expanded") === "false") {
    await userEvent.click(declencheur);
  }
  const pre = boite.querySelector("pre");
  if (!pre) throw new Error("aucun <pre> de requête dans la boîte");
  return pre;
}

function jetons(el: Element): string[] {
  return (el.getAttribute("class") ?? "").split(/\s+/);
}

/** Chaque élément entre `el` et `boite` qui est enfant d'une grille peut rétrécir (`min-w-0`). */
function ancetresNonRetrecissables(el: Element, boite: Element): string[] {
  const fautifs: string[] = [];
  let courant: Element | null = el;
  while (courant && courant !== boite) {
    const parent: Element | null = courant.parentElement;
    if (!parent) break;
    const parentGrille = jetons(parent).some((c) => c === "grid" || c === "inline-grid");
    const parentImpose = jetons(parent).some((c) => c === "[&>*]:min-w-0" || c === "*:min-w-0");
    if (parentGrille && !parentImpose && !jetons(courant).includes("min-w-0")) {
      fautifs.push(
        `<${courant.tagName.toLowerCase()} class="${courant.getAttribute("class") ?? ""}">`,
      );
    }
    courant = parent;
  }
  return fautifs;
}

const SQL_LONG = `SELECT ville FROM ventes WHERE code = '${"x".repeat(360)}'`;

describe("boîte de preuve, largeur (spec 64)", () => {
  it("une requête d'une ligne de 400 caractères revient à la ligne au lieu d'élargir la boîte", async () => {
    expect(SQL_LONG.length).toBeGreaterThanOrEqual(400);
    const boite = await ouvrir(analyse(SQL_LONG));
    const pre = await afficherRequete(boite);

    expect(jetons(pre)).toContain("whitespace-pre-wrap");
    expect(
      jetons(pre).some((c) =>
        ["break-words", "wrap-break-word", "wrap-anywhere", "break-all"].includes(c),
      ),
    ).toBe(true);
    expect(jetons(pre)).not.toContain("overflow-x-auto");
  });

  it("la boîte garde une largeur maximale et ne défile pas de côté", async () => {
    const boite = await ouvrir(analyse(SQL_LONG));

    expect(jetons(boite).some((c) => /(^|:)max-w-/.test(c))).toBe(true);
    for (const interdit of [
      "overflow-x-auto",
      "overflow-x-scroll",
      "overflow-auto",
      "overflow-scroll",
    ]) {
      expect(jetons(boite)).not.toContain(interdit);
    }
  });

  it("les enfants de grille entre la boîte et la requête ou le tableau peuvent rétrécir", async () => {
    const boite = await ouvrir(analyse(SQL_LONG));
    const pre = await afficherRequete(boite);
    const tableau = within(boite).getByRole("table");

    expect(ancetresNonRetrecissables(pre, boite)).toEqual([]);
    expect(ancetresNonRetrecissables(tableau, boite)).toEqual([]);
  });
});

describe("boîte de preuve, requête lisible (spec 65)", () => {
  it("une requête simple sur une ligne s'affiche avec une clause par ligne", async () => {
    const sql =
      "SELECT ville, SUM(ca) AS ca FROM ventes WHERE annee = 2025 GROUP BY ville ORDER BY ca DESC";
    const boite = await ouvrir(analyse(sql));
    const pre = await afficherRequete(boite);

    const affichees = (pre.textContent ?? "")
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean);
    expect(affichees).toEqual([
      "SELECT ville,",
      "SUM(ca) AS ca",
      "FROM ventes",
      "WHERE annee = 2025",
      "GROUP BY ville",
      "ORDER BY ca DESC",
    ]);
  });

  it("« Copier » place dans le presse-papiers le SQL enregistré, à l'octet près", async () => {
    const sql = "SELECT  ville,\tSUM(ca) AS ca\nFROM ventes  WHERE annee = 2025 GROUP BY ville\n";
    const utilisateur = userEvent.setup();
    const ecrire = vi.spyOn(navigator.clipboard, "writeText");
    const boite = await ouvrir(analyse(sql));
    await afficherRequete(boite);

    await utilisateur.click(within(boite).getByRole("button", { name: "Copier" }));

    expect(ecrire).toHaveBeenCalledTimes(1);
    expect(ecrire).toHaveBeenCalledWith(sql);
  });
});

describe("boîte de preuve, cellule prouvée (spec 65)", () => {
  it("la cellule prouvée, et elle seule, porte l'état surligné", async () => {
    const boite = await ouvrir(analyse("SELECT ville, ca FROM ventes", 3), 2);

    const surlignees = boite.querySelectorAll('td[data-prouvee="true"]');
    expect(surlignees).toHaveLength(1);
    expect(surlignees[0]?.textContent).toBe("20");
    expect(surlignees[0]?.closest("tr")?.getAttribute("data-prouvee")).toBe("true");
    expect(boite.querySelectorAll('tr[data-prouvee="true"]')).toHaveLength(1);
  });

  it("reste visible quand le tableau a plus de 6 lignes et que la ligne prouvée est la dernière", async () => {
    const boite = await ouvrir(analyse("SELECT ville, ca FROM ventes", 10), 10);

    const visibles = Array.from(boite.querySelectorAll<HTMLTableRowElement>("tbody tr")).filter(
      (tr) => !tr.hidden && !tr.closest("[hidden]"),
    );
    expect(visibles).toHaveLength(6);
    const cellule = boite.querySelector<HTMLTableCellElement>('td[data-prouvee="true"]');
    expect(cellule?.textContent).toBe("100");
    expect(visibles).toContain(cellule?.closest("tr"));
  });
});
