// @vitest-environment jsdom
import type { ComponentType } from "react";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient } from "@/lib/projets";
import { Etape } from "./Etape";
import { CarteValidation, lireValidation } from "./Validation";

// Spec 92 : l'étape d'un enregistrement (intitulé, « Annuler ») et la carte de validation (champs
// lisibles, avant et après).
//
// Formes fixées par l'agent principal : une entrée de l'état `enregistrements` vaut `{ objet, nature,
// carte, avant, apres, cle, empreinte, libelle, etat }` ; « Annuler » appelle l'action
// `retirer_enregistrement` du graphe `projet`, qui rend `{ etat }`.
//
// Formes fixées par ces tests (la spec ne les nomme pas) :
// - `Etape` reçoit l'entrée de son appel par la prop `enregistrement` ;
// - `CarteValidation` reçoit `enregistrements`, une entrée par demande, dans le même ordre ;
// - `intituleEnregistrement(entree)` de `enregistrements.ts` rend « Rubrique : libellé ».
// Le module neuf est chargé à l'exécution : tant qu'il manque, son test échoue, pas la compilation.

interface Enregistrement {
  objet: "note" | "evenement" | "terme" | "metrique" | "source";
  nature: "ajout" | "modification";
  carte: boolean;
  avant: Record<string, unknown> | null;
  apres: Record<string, unknown> | null;
  cle: string;
  empreinte: string;
  libelle: string;
  etat: "prevu" | "fait" | "refuse";
}

const EtapeEnregistrement = Etape as unknown as ComponentType<Record<string, unknown>>;
const Carte = CarteValidation as unknown as ComponentType<Record<string, unknown>>;

const PANNE: Enregistrement = {
  objet: "evenement",
  nature: "ajout",
  carte: false,
  avant: null,
  apres: { debut: "2026-03-12", fin: null, titre: "panne de paiement", description: "" },
  cle: "cle-7",
  empreinte: "empreinte-7",
  libelle: "2026-03-12, panne de paiement",
  etat: "fait",
};
const ATTEINTE: Enregistrement = {
  ...PANNE,
  objet: "metrique",
  carte: true,
  apres: {
    id: "taux_atteinte",
    libelle: "Taux d'atteinte",
    table: "ventes",
    expression: "sum(ca) / sum(obj)",
    unite: "%",
  },
  libelle: "Taux d'atteinte",
  etat: "prevu",
};
const VENTES: Enregistrement = {
  ...ATTEINTE,
  objet: "source",
  nature: "modification",
  avant: { table: "ventes", grain: "", colonnes: [{ nom: "ca", libelle: "", unite: "" }] },
  apres: {
    table: "ventes",
    grain: "une ligne = une ville",
    colonnes: [{ nom: "ca", libelle: "Chiffre d'affaires", unite: "k€" }],
  },
  libelle: "ventes",
};
const VILLE_ACTIVE: Enregistrement = {
  ...ATTEINTE,
  objet: "terme",
  nature: "modification",
  avant: { terme: "Ville active", definition: "Au moins 45 commandes." },
  apres: { terme: "Ville active", definition: "Au moins 60 commandes." },
  libelle: "Ville active",
};

function clientSimule(etat: string) {
  const wait = vi.fn().mockResolvedValue({ ok: true, erreur: null, resultat: { etat } });
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => {
  cleanup();
  definirClient(undefined);
});

function rendreEtape(enregistrement: Enregistrement, status = "finished") {
  const appel = {
    callId: "a0",
    name: "enregistrer",
    args: { objet: enregistrement.objet, contenu: enregistrement.apres },
    status,
    output: "Enregistré.",
  };
  return render(
    <ul>
      <EtapeEnregistrement appel={appel} projet="ventes" enregistrement={enregistrement} />
    </ul>,
  );
}

function rendreCarte(...enregistrements: Enregistrement[]) {
  const validation = lireValidation({
    action_requests: enregistrements.map((e) => ({
      name: "enregistrer",
      args: { objet: e.objet, contenu: e.apres },
    })),
    review_configs: enregistrements.map(() => ({ allowed_decisions: ["approve", "reject"] })),
  });
  const onDecider = vi.fn().mockResolvedValue(undefined);
  const { container } = render(
    <ul>
      <Carte validation={validation} enregistrements={enregistrements} onDecider={onDecider} />
    </ul>,
  );
  return { texte: container.textContent ?? "", onDecider };
}

describe("étape d'un enregistrement", () => {
  // Bug attrapé : le nom interne de l'objet (« evenement ») montré à l'utilisateur, ou deux
  // rubriques échangées : il cherche son ajout au mauvais endroit des Paramètres.
  it("nomme la rubrique où l'élément est rangé", async () => {
    const chemin = "./enregistrements";
    const { intituleEnregistrement } = (await import(/* @vite-ignore */ chemin)) as {
      intituleEnregistrement: (entree: Enregistrement) => string;
    };
    const objets = ["note", "evenement", "terme", "metrique", "source"] as const;

    expect(
      objets.map((objet) => intituleEnregistrement({ ...PANNE, objet, libelle: "x" })),
    ).toEqual([
      "Mémoire : x",
      "Contexte métier : x",
      "Glossaire : x",
      "Métrique : x",
      "Source : x",
    ]);
  });

  // Bug attrapé : l'étape affiche « enregistrer », ou un ajout direct sans moyen de le défaire.
  it("montre un ajout direct avec « Annuler »", () => {
    rendreEtape(PANNE);

    expect(screen.getByText("Contexte métier : 2026-03-12, panne de paiement")).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Annuler/ })).toBeTruthy();
  });

  // Bug attrapé : « Annuler » proposé sur une modification approuvée (l'ancienne valeur ne reviendrait
  // pas) ou avant que l'élément soit écrit.
  it.each([
    ["approuvé par une carte", { ...ATTEINTE, etat: "fait" }],
    ["pas encore écrit", { ...PANNE, etat: "prevu" }],
  ] as [string, Enregistrement][])("ne propose pas « Annuler » : %s", (_cas, entree) => {
    rendreEtape(entree);

    expect(screen.getByText(new RegExp(`: ${entree.libelle}$`))).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Annuler/ })).toBeNull();
  });

  // Bugs attrapés : l'empreinte oubliée (une version corrigée serait effacée) ; un ajout modifié
  // depuis, dit « retiré » alors qu'il est resté ; un second clic qui montre une erreur.
  it.each([
    ["retire", /retiré/i],
    ["deja_retire", /déjà retiré/i],
    ["modifie", /Paramètres/],
  ])("« Annuler » retire l'élément et dit l'issue : %s", async (etat, message) => {
    const wait = clientSimule(etat);
    rendreEtape(PANNE);

    await userEvent.click(screen.getByRole("button", { name: /^Annuler/ }));

    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "retirer_enregistrement",
        projet: "ventes",
        objet: "evenement",
        cle: "cle-7",
        empreinte: "empreinte-7",
      },
    });
    await waitFor(() => expect(document.body.textContent).toMatch(message));
  });

  // Bug attrapé : le badge de l'étape dit encore « enregistré » d'un élément que l'on vient d'annuler.
  it("ne dit plus « enregistré » après une annulation", async () => {
    clientSimule("retire");
    rendreEtape(PANNE);
    expect(screen.getByText("enregistré")).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: /^Annuler/ }));

    await waitFor(() => expect(screen.getByText("annulé")).toBeTruthy());
    expect(screen.queryByText("enregistré")).toBeNull();
  });
});

describe("carte d'un enregistrement", () => {
  // Bug attrapé : la polarité montrée par son code (« HIGHER_IS_BETTER »), d'une métrique ou d'une
  // colonne de source.
  it("dit la polarité en clair", () => {
    const { texte } = rendreCarte(
      { ...ATTEINTE, apres: { ...ATTEINTE.apres, polarite: "HIGHER_IS_BETTER" } },
      {
        ...VENTES,
        avant: { table: "ventes", colonnes: [{ nom: "ca", polarite: "NEUTRAL_CATEGORICAL" }] },
        apres: { table: "ventes", colonnes: [{ nom: "ca", polarite: "LOWER_IS_BETTER" }] },
      },
    );

    for (const libelle of ["hausse bonne", "hausse mauvaise", "neutre"]) {
      expect(texte).toContain(libelle);
    }
    expect(texte).not.toMatch(/_IS_BETTER|NEUTRAL/);
  });

  // Bug attrapé : `contenu` rendu par `JSON.stringify` (le repli actuel d'un objet), l'expression
  // d'une métrique omise alors qu'elle change les chiffres, ou une carte par demande.
  it("montre les champs de chaque demande sans JSON, sous une seule paire de boutons", async () => {
    const { texte, onDecider } = rendreCarte(ATTEINTE, VENTES);

    for (const valeur of ["Taux d'atteinte", "sum(ca) / sum(obj)", "une ligne = une ville", "k€"]) {
      expect(texte).toContain(valeur);
    }
    expect(texte).not.toMatch(/[{}[\]"]|null|undefined|object Object/);
    expect(screen.getAllByRole("button").map((b) => b.textContent?.trim())).toEqual([
      "Enregistrer",
      "Ne pas enregistrer",
    ]);
    await userEvent.click(screen.getByRole("button", { name: "Ne pas enregistrer" }));
    expect(onDecider).toHaveBeenCalledWith("reject");
  });

  // Bug attrapé : la carte d'une modification ne montre que la nouvelle valeur : on approuve sans
  // voir ce qu'on écrase.
  it("montre l'ancienne et la nouvelle valeur d'une modification", () => {
    const { texte } = rendreCarte(VILLE_ACTIVE);

    expect(texte).toContain("Au moins 45 commandes.");
    expect(texte).toContain("Au moins 60 commandes.");
    expect(texte.indexOf("Au moins 45")).toBeLessThan(texte.indexOf("Au moins 60"));
  });
});
