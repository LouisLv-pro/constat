// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AnalyseLue, PreuvesDisponibles } from "@/lib/projets";
import { VoletPreuves } from "./VoletPreuves";

// Specs 64 et 65 : dans le volet Preuves d'un support, la requête revient à la ligne, se lit une
// clause par ligne et se copie telle qu'enregistrée (même présentation que la boîte de preuve).
//
// Contrat : celui de `features/chat/preuveNombreLisible.test.tsx` (lignes du `<pre>` séparées par
// `\n`, bouton de copie dont le nom commence par « Copier » sans être « Copier en CSV »).

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(cleanup);

function preuves(sql: string): PreuvesDisponibles {
  const analyse: AnalyseLue = {
    id: "ca-par-ville",
    sql,
    description: "Chiffre d'affaires par ville",
    choix: { filtres: [], agregats: [] },
    avertissements: [],
    lignes: [
      { ville: "Lille", ca: 300 },
      { ville: "Lyon", ca: 1200 },
    ],
  };
  return {
    confiance: "verifie",
    preuves: [],
    provenance: {
      sources: [
        {
          table: "ventes",
          depose_le: "2026-11-02T09:00:00+00:00",
          empreinte: "abc123",
          lignes: 2,
          date_max: null,
        },
      ],
      analyses: [
        {
          id: "ca-par-ville",
          calculee_le: "2026-11-02T09:05:00+00:00",
          certifiee: false,
          avertissements: [],
        },
      ],
      outils: { duckdb: "1.2.0", rendu: "0.4.0" },
    },
    analyses: [analyse],
  };
}

function rendre(sql: string) {
  render(<VoletPreuves lecture={{ etat: "pret", resultat: preuves(sql) }} projet="ventes" />);
  return screen.getByRole("article");
}

async function afficherRequete(carte: HTMLElement): Promise<HTMLPreElement> {
  const declencheur = within(carte).queryByRole("button", { name: /requête SQL/i });
  if (declencheur && declencheur.getAttribute("aria-expanded") === "false") {
    await userEvent.click(declencheur);
  }
  const pre = carte.querySelector("pre");
  if (!pre) throw new Error("aucun <pre> de requête dans la carte d'analyse");
  return pre;
}

function jetons(el: Element): string[] {
  return (el.getAttribute("class") ?? "").split(/\s+/);
}

describe("volet Preuves, requête (specs 64 et 65)", () => {
  it("une requête d'une ligne de 400 caractères revient à la ligne sans défilement horizontal", async () => {
    const sql = `SELECT ville FROM ventes WHERE code = '${"x".repeat(360)}'`;
    const pre = await afficherRequete(rendre(sql));

    expect(jetons(pre)).toContain("whitespace-pre-wrap");
    expect(
      jetons(pre).some((c) =>
        ["break-words", "wrap-break-word", "wrap-anywhere", "break-all"].includes(c),
      ),
    ).toBe(true);
    expect(jetons(pre)).not.toContain("overflow-x-auto");
  });

  it("une requête simple s'affiche avec une clause par ligne", async () => {
    const sql = "SELECT ville, SUM(ca) AS ca FROM ventes WHERE annee = 2025 GROUP BY ville";
    const pre = await afficherRequete(rendre(sql));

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
    ]);
  });

  it("« Copier » place dans le presse-papiers le SQL enregistré, à l'octet près", async () => {
    const sql = "SELECT  ville,\tSUM(ca) AS ca\nFROM ventes  WHERE annee = 2025 GROUP BY ville\n";
    const utilisateur = userEvent.setup();
    const ecrire = vi.spyOn(navigator.clipboard, "writeText");
    const carte = rendre(sql);
    await afficherRequete(carte);

    const bouton = within(carte)
      .getAllByRole("button", { name: /^Copier/ })
      .find((b) => !/CSV/.test(b.textContent ?? ""));
    if (!bouton) throw new Error("aucun bouton « Copier » pour la requête");
    await utilisateur.click(bouton);

    expect(ecrire).toHaveBeenCalledTimes(1);
    expect(ecrire).toHaveBeenCalledWith(sql);
  });
});
