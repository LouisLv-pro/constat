// @vitest-environment jsdom
import { act, cleanup, render, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Context } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Diapositive } from "./composants/Diapositive";
import { ContexteEdition } from "./composants/rendu";
import type { Diapositive as TypeDiapositive, Support } from "./types";

// Spec 89, « Éditer la mise en scène », dans la diapositive même :
// - un clic sur une barre ou une part la met en avant (le parent en fait le changement
//   `mise_en_avant` par `changementMiseEnAvant`, testé dans `support/editionEnCours.test.ts`) ;
// - un texte modifiable devient éditable en place au clic.
//
// Forme fixée par ces tests :
// - `ContexteEdition` porte `onMiseEnAvant?: (cheminGraphique, categorie) => void` ; en édition, un
//   clic sur une barre (`barres`, `barres_classees`) ou une part (`anneau`) l'appelle avec le
//   chemin du graphique et la catégorie ;
// - `onTexte: (chemin, texte) => void` ; un clic sur un texte de `editables` le remplace par un
//   champ focalisé dans la diapositive (input, textarea ou contenteditable ; seul le textarea a été
//   éprouvé contre un prototype) ; Entrée sans Maj ou la
//   perte du focus valide et appelle `onTexte(chemin, texte)` ; Échap annule sans rien appeler ; un
//   texte inchangé n'appelle rien.
//
// Rendu : diapositive non statique (celle du diaporama en édition), sous `TooltipProvider` (les
// textes modifiables passent par une infobulle). En jsdom, Recharts dessine bien les barres à
// taille fixe : une `g.recharts-bar-rectangle` par catégorie, dans l'ordre des catégories. Le clic
// vise le tracé le plus profond de la barre : il remonte jusqu'au gestionnaire, qu'il soit posé sur
// `Bar`, `Cell` ou la forme. L'anneau est un SVG maison (`svg[role="img"]`), un `path` par part
// dans l'ordre des catégories (hypothèse prise sur le rendu actuel).

type ValeurEdition = typeof ContexteEdition extends Context<infer T> ? T : never;

const D0 = "sections[0].diapositives[0]";
const G0 = `${D0}.graphiques[0]`;
const G1 = `${D0}.graphiques[1]`;
const TITRE = "La Bretagne pèse 12,7 %";
const CHEMIN_TITRE = `${D0}.titre`;
const REGIONS = ["Bretagne", "Normandie", "Alsace"];
const VILLES = ["Lyon", "Lille", "Nantes"];

function graphique(
  chemin: string,
  composition: string,
  categories: string[],
): Record<string, unknown> {
  return {
    chemin,
    analyse: chemin === G0 ? "ca-par-region" : "ca-par-ville",
    composition,
    candidates: ["barres", "barres_classees", "anneau", "tableau"],
    choisie_par: "regle",
    mise_en_avant: null,
    encodage: { categorie: "region", valeurs: ["ca"], serie: null, unites: { ca: "€" } },
    donnees: {
      categories,
      series: [{ nom: "CA", valeurs: [310, 245, 120] }],
      parts_pct: [45.9, 36.3, 17.8],
    },
  };
}

function preuve(graphiques: Record<string, unknown>[]): TypeDiapositive {
  return {
    gabarit: "preuve",
    chemin: D0,
    titre: TITRE,
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: null,
    mesure: null,
    graphiques,
  } as unknown as TypeDiapositive;
}

function rendre(diapositive: TypeDiapositive) {
  const onTexte = vi.fn();
  const onMiseEnAvant = vi.fn();
  const support = {
    format: 1,
    titre: "Bilan régional",
    sous_titre: null,
    marque: null,
    diapositives: [diapositive],
  } as unknown as Support;
  const edition = {
    editables: new Set([CHEMIN_TITRE]),
    onTexte,
    onMiseEnAvant,
  } as unknown as ValeurEdition;
  const { container } = render(
    <TooltipProvider>
      <ContexteEdition value={edition}>
        <Diapositive
          diapositive={diapositive}
          contexte={{ support, logo: null, numero: 1, total: 1, section: null }}
          variables={{}}
        />
      </ContexteEdition>
    </TooltipProvider>,
  );
  const diapo = container.querySelector<HTMLElement>("[data-diapo]");
  if (!diapo) throw new Error("diapositive non rendue");
  return { diapo, onTexte, onMiseEnAvant };
}

/** Le tracé le plus profond de la barre d'index `i` (toutes barres de la diapositive confondues). */
function barre(diapo: HTMLElement, i: number): Element {
  const rectangle = diapo.querySelectorAll(".recharts-bar-rectangle")[i];
  if (!rectangle) throw new Error(`barre ${i} absente`);
  return rectangle.querySelector("path") ?? rectangle;
}

function part(diapo: HTMLElement, i: number): Element {
  const trace = diapo.querySelectorAll('svg[role="img"] path')[i];
  if (!trace) throw new Error(`part ${i} absente`);
  return trace;
}

afterEach(cleanup);

describe("clic de mise en avant en édition", () => {
  // Bug attrapé (critère web) : le clic sur une barre n'est pas branché, ou envoie la première
  // catégorie, le nom de la série (« CA ») ou le chemin de la diapositive au lieu du graphique.
  it.each(["barres", "barres_classees"])(
    "un clic sur une barre %s envoie le chemin du graphique et sa catégorie",
    async (composition) => {
      const { diapo, onMiseEnAvant } = rendre(preuve([graphique(G0, composition, REGIONS)]));

      await userEvent.setup().click(barre(diapo, 1));

      expect(onMiseEnAvant).toHaveBeenCalledTimes(1);
      expect(onMiseEnAvant).toHaveBeenCalledWith(G0, "Normandie");
    },
  );

  // Bug attrapé : sur une preuve à deux graphiques, le clic sur le second est attribué au premier
  // (chemin `graphiques[0]` figé).
  it("attribue le clic au graphique cliqué quand la preuve en a deux", async () => {
    const { diapo, onMiseEnAvant } = rendre(
      preuve([graphique(G0, "barres", REGIONS), graphique(G1, "barres", VILLES)]),
    );

    await userEvent.setup().click(barre(diapo, REGIONS.length + 1));

    expect(onMiseEnAvant).toHaveBeenCalledWith(G1, "Lille");
    expect(onMiseEnAvant).not.toHaveBeenCalledWith(G0, expect.anything());
  });

  // Bug attrapé : seul `Barres` est branché ; une part de l'anneau ne se met pas en avant.
  it("un clic sur une part de l'anneau envoie le chemin du graphique et sa catégorie", async () => {
    const { diapo, onMiseEnAvant } = rendre(preuve([graphique(G0, "anneau", REGIONS)]));

    await userEvent.setup().click(part(diapo, 2));

    expect(onMiseEnAvant).toHaveBeenCalledTimes(1);
    expect(onMiseEnAvant).toHaveBeenCalledWith(G0, "Alsace");
  });
});

/** Le champ de saisie focalisé, s'il est dans la diapositive. */
function champEnPlace(diapo: HTMLElement): HTMLElement | null {
  const actif = document.activeElement;
  if (!(actif instanceof HTMLElement) || !diapo.contains(actif)) return null;
  const editable =
    actif instanceof HTMLInputElement ||
    actif instanceof HTMLTextAreaElement ||
    actif.isContentEditable ||
    ["true", "plaintext-only"].includes(actif.getAttribute("contenteditable") ?? "");
  return editable ? actif : null;
}

function valeurDe(champ: HTMLElement): string {
  return champ instanceof HTMLInputElement || champ instanceof HTMLTextAreaElement
    ? champ.value
    : (champ.textContent ?? "");
}

function champsOuverts(diapo: HTMLElement): Element[] {
  return [
    ...diapo.querySelectorAll(
      'input, textarea, [contenteditable="true"], [contenteditable="plaintext-only"]',
    ),
  ];
}

async function ouvrirTitre() {
  const rendu = rendre(preuve([graphique(G0, "barres", REGIONS)]));
  const utilisateur = userEvent.setup();
  await utilisateur.click(within(rendu.diapo).getByText(TITRE));
  const champ = champEnPlace(rendu.diapo);
  if (!champ) throw new Error("aucun champ focalisé dans la diapositive après le clic");
  return { ...rendu, utilisateur, champ };
}

describe("texte modifié en place", () => {
  // Bug attrapé : le clic ouvre encore le champ dans la liste à côté (spec 15) au lieu de rendre
  // le texte éditable dans la diapositive, ou le champ ne reçoit pas le focus.
  it("remplace le texte cliqué par un champ focalisé dans la diapositive, sans rien envoyer", async () => {
    const { diapo, onTexte } = rendre(preuve([graphique(G0, "barres", REGIONS)]));

    await userEvent.setup().click(within(diapo).getByText(TITRE));

    const champ = champEnPlace(diapo);
    expect(champ).not.toBeNull();
    expect(valeurDe(champ as HTMLElement)).toBe(TITRE);
    expect(onTexte).not.toHaveBeenCalled();
  });

  // Bug attrapé : Entrée ne valide pas, ou `onTexte` reçoit l'ancienne signature (chemin seul),
  // ou valide deux fois (Entrée puis perte du focus à la fermeture du champ).
  it("valide à Entrée avec le chemin et le nouveau texte", async () => {
    const { diapo, champ, utilisateur, onTexte } = await ouvrirTitre();

    await utilisateur.clear(champ);
    await utilisateur.type(champ, "La Bretagne mène le réseau");
    await utilisateur.keyboard("{Enter}");

    expect(onTexte).toHaveBeenCalledTimes(1);
    expect(onTexte).toHaveBeenCalledWith(CHEMIN_TITRE, "La Bretagne mène le réseau");
    expect(champsOuverts(diapo)).toEqual([]);
  });

  // Bug attrapé : Maj+Entrée valide comme Entrée ; impossible d'aller à la ligne dans un
  // commentaire.
  it("ne valide pas à Maj+Entrée", async () => {
    const { champ, utilisateur, onTexte } = await ouvrirTitre();

    await utilisateur.type(champ, " fort");
    await utilisateur.keyboard("{Shift>}{Enter}{/Shift}");

    expect(onTexte).not.toHaveBeenCalled();
  });

  // Bug attrapé : quitter le champ sans Entrée perd la saisie.
  it("valide à la perte du focus", async () => {
    const { champ, utilisateur, onTexte } = await ouvrirTitre();

    await utilisateur.clear(champ);
    await utilisateur.type(champ, "La Bretagne tient");
    act(() => champ.blur());

    expect(onTexte).toHaveBeenCalledTimes(1);
    expect(onTexte).toHaveBeenCalledWith(CHEMIN_TITRE, "La Bretagne tient");
  });

  // Bug attrapé : Échap envoie la saisie (ou la perte du focus qui suit la fermeture la valide),
  // ou laisse le champ ouvert avec la saisie abandonnée.
  it("annule à Échap sans rien envoyer et rend le texte d'origine", async () => {
    const { diapo, champ, utilisateur, onTexte } = await ouvrirTitre();

    await utilisateur.clear(champ);
    await utilisateur.type(champ, "Saisie abandonnée");
    await utilisateur.keyboard("{Escape}");

    expect(onTexte).not.toHaveBeenCalled();
    expect(champsOuverts(diapo)).toEqual([]);
    expect(within(diapo).getByText(TITRE)).toBeTruthy();
    expect(within(diapo).queryByText("Saisie abandonnée")).toBeNull();
  });

  // Bug attrapé : un clic puis Entrée sans rien changer ajoute un changement vide à l'édition en
  // cours (et un retour arrière de plus pour rien).
  it("n'envoie rien pour un texte validé sans changement", async () => {
    const { diapo, utilisateur, onTexte } = await ouvrirTitre();

    await utilisateur.keyboard("{Enter}");

    expect(onTexte).not.toHaveBeenCalled();
    expect(champsOuverts(diapo)).toEqual([]);
  });
});
