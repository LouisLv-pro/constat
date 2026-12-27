// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";

// Spec 73 : le sélecteur de modèle de la conversation (`SelecteurModele`, `ChoixModele.tsx`) est un
// menu cherchable (`Popover` + `Command`), groupé par fournisseur.
//
// Forme fixée par ces tests (rôles ARIA, pas la bibliothèque) :
// - le déclencheur est un bouton (ou `combobox`) dont le nom accessible contient « Modèle » ;
// - à l'ouverture, le champ « Chercher un modèle » (nom accessible) a le focus ; la liste porte le
//   rôle `listbox`, chaque modèle le rôle `option` ; la ligne active au clavier porte
//   `aria-selected="true"` ; une ligne grisée porte `aria-disabled="true"` ;
// - props : celles d'aujourd'hui (`catalogue`, `sensible`, `modeleAgent`, `modeleFil`,
//   `modeleProjet`, `nombreMessages`, `onChoisir(id, ligne)`) ; `onOuvrirParametres(rubrique,
//   cible?)` reçoit `"fournisseurs"` et, pour le lien du bandeau, une cible portant
//   `fournisseur: <id de la carte>` ; pour « Ajouter un fournisseur », une cible portant
//   `ajout: true` ;
// - chaque modèle du catalogue porte `fournisseur: { id, nom }`, `disponible` et `raison`.
// Chargé à l'exécution : les nouvelles props ne cassent pas `tsc` avant l'implémentation.

interface Fournisseur {
  id: string;
  nom: string;
}

interface ModeleCatalogueTest {
  id: string;
  nom: string;
  actif?: boolean;
  statut: "courant" | "ancien";
  cache: "explicite" | "automatique" | "aucun";
  prix: { entree: number; sortie: number } | null;
  capacites_inconnues: boolean;
  capacites: { appel_outils: boolean | null };
  permis: boolean;
  locale: boolean;
  raisonnement: { niveau: string | null };
  fournisseur: Fournisseur;
  disponible: boolean;
  raison?: string | null;
}

interface CatalogueTest {
  modeles: ModeleCatalogueTest[];
  fichier_utilisateur: "absent" | "lu" | "illisible";
  defaut: string;
  niveau_raisonnement: string | null;
  budget_cout_par_fil: number | null;
  cles: Record<string, never>;
}

interface CibleFournisseurs {
  fournisseur?: string;
  ajout?: boolean;
}

interface PropsSelecteur {
  catalogue: CatalogueTest | null;
  sensible: boolean;
  modeleAgent: string | null;
  modeleFil: string | null;
  modeleProjet: string | null;
  nombreMessages: number;
  onChoisir: (id: string, ligne: string | null) => void;
  onOuvrirParametres?: (rubrique: string, cible?: CibleFournisseurs) => void;
}

const CHEMIN = "./ChoixModele";

async function composant(): Promise<ComponentType<PropsSelecteur>> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as {
    SelecteurModele?: ComponentType<PropsSelecteur>;
  };
  if (!module.SelecteurModele) throw new Error("SelecteurModele absent de ChoixModele.tsx");
  return module.SelecteurModele;
}

const ANTHROPIC: Fournisseur = { id: "anthropic", nom: "Anthropic" };
const GEMINI: Fournisseur = { id: "gemini", nom: "Google Gemini" };
const DEEPSEEK: Fournisseur = { id: "deepseek", nom: "DeepSeek" };

function modele(
  id: string,
  nom: string,
  fournisseur: Fournisseur,
  plus: Partial<ModeleCatalogueTest> = {},
): ModeleCatalogueTest {
  return {
    id,
    nom,
    statut: "courant",
    cache: "aucun",
    prix: { entree: 3, sortie: 15 },
    capacites_inconnues: false,
    capacites: { appel_outils: true },
    permis: true,
    locale: false,
    raisonnement: { niveau: null },
    fournisseur,
    disponible: true,
    ...plus,
  };
}

const OPUS = modele("anthropic:claude-opus-5-5", "Opus 5.5", ANTHROPIC);
// Grisé (n'appelle pas d'outils) : la navigation au clavier le saute.
const FABLE = modele("anthropic:claude-fable-5-2", "Fable 5.2", ANTHROPIC, {
  capacites: { appel_outils: false },
});
const GEMINI_PRO = modele("gemini:gemini-4-pro", "Gemini 4 Pro", GEMINI);
const DEEPSEEK_CHAT = modele("deepseek:deepseek-chat", "DeepSeek Chat", DEEPSEEK, {
  disponible: false,
  permis: false,
  raison: "clé refusée",
});

function catalogue(modeles: ModeleCatalogueTest[], defaut = OPUS.id): CatalogueTest {
  return {
    modeles,
    fichier_utilisateur: "absent",
    defaut,
    niveau_raisonnement: null,
    budget_cout_par_fil: null,
    cles: {},
  };
}

type Choisir = (id: string, ligne: string | null) => void;
type OuvrirParametres = (rubrique: string, cible?: CibleFournisseurs) => void;

interface Montage {
  onChoisir: ReturnType<typeof vi.fn<Choisir>>;
  onOuvrirParametres: ReturnType<typeof vi.fn<OuvrirParametres>>;
  declencheur: HTMLElement;
}

async function monter(props: Partial<PropsSelecteur> = {}): Promise<Montage> {
  const SelecteurModele = await composant();
  const onChoisir = vi.fn<Choisir>();
  const onOuvrirParametres = vi.fn<OuvrirParametres>();
  render(
    <TooltipProvider>
      <SelecteurModele
        catalogue={catalogue([OPUS, FABLE, GEMINI_PRO, DEEPSEEK_CHAT])}
        sensible={false}
        modeleAgent={null}
        modeleFil={null}
        modeleProjet={null}
        nombreMessages={0}
        onChoisir={onChoisir}
        onOuvrirParametres={onOuvrirParametres}
        {...props}
      />
    </TooltipProvider>,
  );
  const nom = /mod[eè]le/i;
  const declencheur =
    screen.queryByRole("combobox", { name: nom }) ?? screen.getByRole("button", { name: nom });
  return { onChoisir, onOuvrirParametres, declencheur };
}

function champ(): HTMLElement {
  return screen.getByRole("combobox", { name: "Chercher un modèle" });
}

/** Ouvre le menu ; le focus doit être dans le champ de recherche (sinon le menu n'est pas le bon). */
async function ouvrir(user: ReturnType<typeof userEvent.setup>, declencheur: HTMLElement) {
  await user.click(declencheur);
  expect(document.activeElement).toBe(champ());
}

function actif(): HTMLElement | undefined {
  return within(screen.getByRole("listbox"))
    .getAllByRole("option")
    .find((o) => o.getAttribute("aria-selected") === "true");
}

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = vi.fn();
  Element.prototype.hasPointerCapture = vi.fn(() => false);
  Element.prototype.releasePointerCapture = vi.fn();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("SelecteurModele, menu et clavier", () => {
  // Bug attrapé : le focus reste sur le déclencheur (il faut cliquer dans le champ pour
  // chercher) ; ou le menu s'ouvre sur la première ligne au lieu du modèle retenu.
  it("s'ouvre avec le focus dans « Chercher un modèle » et le modèle retenu actif", async () => {
    const user = userEvent.setup();
    const { declencheur } = await monter({ modeleFil: GEMINI_PRO.id });

    await ouvrir(user, declencheur);

    expect(actif()?.textContent).toContain("Gemini 4 Pro");
  });

  // Bug attrapé : ↓ s'arrête sur la ligne grisée (Entrée la choisirait) ou sur un titre de
  // groupe ; Entrée ne choisit pas la ligne active.
  it("↓ saute la ligne grisée et le titre de groupe, Entrée choisit", async () => {
    const user = userEvent.setup();
    const { declencheur, onChoisir } = await monter({ modeleFil: OPUS.id });
    await ouvrir(user, declencheur);
    expect(actif()?.textContent).toContain("Opus 5.5");

    await user.keyboard("{ArrowDown}");

    expect(actif()?.textContent).toContain("Gemini 4 Pro");
    await user.keyboard("{Enter}");
    expect(onChoisir).toHaveBeenCalledTimes(1);
    expect(onChoisir).toHaveBeenCalledWith(GEMINI_PRO.id, null);
  });

  // Bug attrapé : Échap ferme le menu mais laisse le focus sur `body` : au clavier, on perd sa
  // place dans la barre de saisie.
  it("Échap ferme le menu et rend le focus au déclencheur", async () => {
    const user = userEvent.setup();
    const { declencheur, onChoisir } = await monter();
    await ouvrir(user, declencheur);
    expect(screen.getByRole("listbox")).toBeTruthy();

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("listbox")).toBeNull();
    expect(document.activeElement).toBe(declencheur);
    expect(onChoisir).not.toHaveBeenCalled();
  });

  // Bug attrapé : en cours de fil, le nouveau menu appelle `onChoisir` directement et saute la
  // confirmation de la spec 33 (le cache de prompt est perdu sans prévenir).
  it("en cours de fil, Entrée demande la confirmation avant de changer", async () => {
    const user = userEvent.setup();
    const { declencheur, onChoisir } = await monter({ modeleFil: OPUS.id, nombreMessages: 4 });
    await ouvrir(user, declencheur);

    await user.keyboard("{ArrowDown}{Enter}");

    expect(screen.getByRole("alertdialog")).toBeTruthy();
    expect(onChoisir).not.toHaveBeenCalled();
  });
});

describe("SelecteurModele, recherche", () => {
  // Bug attrapé : le champ ne filtre pas la liste affichée, ou un titre de groupe vide reste.
  it("« gem » ne laisse que Gemini 4 Pro", async () => {
    const user = userEvent.setup();
    const { declencheur } = await monter();
    await ouvrir(user, declencheur);

    await user.type(champ(), "gem");

    const options = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(options).toHaveLength(1);
    expect(options[0]?.textContent).toContain("Gemini 4 Pro");
    expect(screen.queryByText("Anthropic")).toBeNull();
  });

  // Bug attrapé : sans résultat, la liste est vide sans un mot (l'utilisateur croit le menu
  // cassé) ; ou le texte diffère de la spec.
  it("dit « Aucun modèle ne correspond. » quand rien ne reste", async () => {
    const user = userEvent.setup();
    const { declencheur } = await monter();
    await ouvrir(user, declencheur);

    await user.type(champ(), "zzz-introuvable");

    expect(screen.getByText("Aucun modèle ne correspond.")).toBeTruthy();
    expect(screen.queryAllByRole("option")).toHaveLength(0);
  });
});

describe("SelecteurModele, cas particuliers", () => {
  // Bug attrapé : le modèle retenu indisponible est remplacé en silence par un autre (le
  // déclencheur ment), ou le bandeau ne dit pas pourquoi ; le lien ouvre Fournisseurs sans viser
  // la carte en cause.
  it("un modèle retenu indisponible le dit sur le déclencheur et dans un bandeau", async () => {
    const user = userEvent.setup();
    const { declencheur, onOuvrirParametres } = await monter({ modeleFil: DEEPSEEK_CHAT.id });

    expect(declencheur.textContent).toContain("DeepSeek Chat");
    expect(declencheur.textContent).toContain("indisponible");
    await ouvrir(user, declencheur);
    // Lu sur tout le texte : le nom peut être mis en valeur dans une balise à part.
    expect(document.body.textContent).toContain(
      "DeepSeek Chat n'est plus disponible : clé refusée. Choisis un autre modèle.",
    );

    await user.click(screen.getByRole("button", { name: "Ouvrir Fournisseurs" }));

    expect(onOuvrirParametres).toHaveBeenCalledTimes(1);
    expect(onOuvrirParametres).toHaveBeenCalledWith(
      "fournisseurs",
      expect.objectContaining({ fournisseur: "deepseek" }),
    );
  });

  // Bug attrapé : sans fournisseur connecté, le déclencheur affiche le nom d'un modèle qui ne
  // répondra pas, et le menu est vide sans issue.
  it("sans fournisseur connecté : « Aucun modèle » et « Ajouter un fournisseur »", async () => {
    const user = userEvent.setup();
    const absent = { disponible: false, permis: false, raison: "clé absente" };
    const tousCoupes = catalogue([
      { ...OPUS, ...absent },
      { ...GEMINI_PRO, ...absent },
      DEEPSEEK_CHAT,
    ]);
    const { declencheur, onOuvrirParametres } = await monter({ catalogue: tousCoupes });

    expect(declencheur.textContent).toContain("Aucun modèle");
    await user.click(declencheur);
    expect(screen.getByText("Aucun fournisseur connecté.")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Ajouter un fournisseur" }));

    expect(onOuvrirParametres).toHaveBeenCalledTimes(1);
    expect(onOuvrirParametres).toHaveBeenCalledWith(
      "fournisseurs",
      expect.objectContaining({ ajout: true }),
    );
  });
});
