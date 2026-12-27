// @vitest-environment jsdom
import type { ComponentType } from "react";
import type { AssembledToolCall } from "@langchain/react";
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EtapesTour } from "./EtapesTour";

// Spec 83, « Flux vivant du tour » : rendu du bloc « Réflexion », des étapes en préparation, du
// texte diffusé (tampon) et du chronomètre de la ligne d'état.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `BlocReflexion` (`features/chat/BlocReflexion.tsx`), props `{ texte, enCours, dureeMs }` :
//   pendant la réflexion (`enCours`), un bloc titré « Réflexion » montre `texte` (rendu par
//   `Markdown`) ; sinon une ligne repliée « A réfléchi pendant N s » (« A réfléchi » si `dureeMs`
//   est `null`), bouton à `aria-expanded` qui déplie le texte. Sans `texte`, rien n'est rendu.
// - `EtapesTour` reçoit `enPreparation` : `{ id, nom, argsPartiels }[]` (voir
//   `appelsEnPreparation`). Chaque appel encore non assemblé y apparaît avec son libellé habituel et
//   le libellé d'état « en préparation » (élément à part, comme « en cours ») ; pour
//   `composer_support`, la progression dit « N sections ».
// - `useTexteFluide(texte, enCours)` (`features/chat/useTexteFluide.ts`) : le texte à montrer,
//   libéré image par image (`requestAnimationFrame`) ; tout le texte hors flux ou sous
//   `prefers-reduced-motion: reduce`.
// - `LigneEtat` (`features/chat/LigneEtat.tsx`), props `{ texte, debut }` (`debut` : horodatage
//   `Date.now()` de l'envoi) : « Réflexion · 4 s », mis à jour chaque seconde, hors de toute région
//   `aria-live`.
// Les modules nouveaux sont chargés à l'exécution : tant qu'ils manquent, chaque test échoue, pas
// la compilation.

type Composant = ComponentType<Record<string, unknown>>;
const EtapesTourFlux = EtapesTour as unknown as Composant;

async function composant(chemin: string, nom: string): Promise<Composant> {
  const module = (await import(/* @vite-ignore */ chemin)) as Partial<Record<string, Composant>>;
  const trouve = module[nom];
  if (trouve === undefined) throw new Error(`${chemin} n'exporte pas ${nom}`);
  return trouve;
}
const CHEMIN_BLOC = "./BlocReflexion";
const CHEMIN_LIGNE = "./LigneEtat";
const CHEMIN_TEXTE = "./useTexteFluide";

async function hookTexteFluide(): Promise<(texte: string, enCours: boolean) => string> {
  const module = (await import(/* @vite-ignore */ CHEMIN_TEXTE)) as {
    useTexteFluide: (texte: string, enCours: boolean) => string;
  };
  return module.useTexteFluide;
}

function mouvementReduit(reduit: boolean) {
  vi.stubGlobal("matchMedia", (requete: string) => ({
    matches: reduit && requete.includes("prefers-reduced-motion: reduce"),
    media: requete,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }));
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
  vi.stubGlobal("fetch", () => new Promise(() => {}));
  Element.prototype.scrollIntoView = vi.fn();
  mouvementReduit(false);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** Le texte est à l'écran : présent et hors d'un repliable fermé ou d'un nœud caché. */
function visible(texte: string | RegExp): boolean {
  const element = screen.queryByText(texte);
  return (
    element !== null &&
    element.closest("[hidden], [data-state='closed'], [aria-hidden='true']") === null
  );
}

const RAISONNEMENT = "Je compare les ventes de mars et avril.";

describe("BlocReflexion pendant la réflexion", () => {
  // Critère 1. Bug attrapé : un message qui n'a que du raisonnement n'est pas rendu (silence actuel).
  it("affiche le bloc « Réflexion » avec le texte du raisonnement", async () => {
    const BlocReflexion = await composant(CHEMIN_BLOC, "BlocReflexion");
    render(<BlocReflexion texte={RAISONNEMENT} enCours dureeMs={null} />);
    expect(visible(/^Réflexion$/)).toBe(true);
    expect(visible(RAISONNEMENT)).toBe(true);
  });

  // Spec, « contenu non fiable ». Bug attrapé : raisonnement injecté en HTML brut au lieu de `Markdown`.
  it("rend le raisonnement par Markdown, sans HTML brut", async () => {
    const BlocReflexion = await composant(CHEMIN_BLOC, "BlocReflexion");
    const { container } = render(
      <BlocReflexion
        texte={'Je **compare** <img src="x" onerror="alert(1)"> les mois.'}
        enCours
        dureeMs={null}
      />,
    );
    expect(container.querySelector("strong")?.textContent).toBe("compare");
    expect(container.querySelector("img")).toBeNull();
  });
});

describe("BlocReflexion après la réflexion", () => {
  // Critère 2. Bug attrapé : le bloc reste déplié quand le texte ou un outil suit.
  it("se replie en « A réfléchi pendant 12 s » et cache le raisonnement", async () => {
    const BlocReflexion = await composant(CHEMIN_BLOC, "BlocReflexion");
    render(<BlocReflexion texte={RAISONNEMENT} enCours={false} dureeMs={12_000} />);
    const ligne = screen.getByRole("button", { name: /A réfléchi pendant 12 s/ });
    expect(ligne.getAttribute("aria-expanded")).toBe("false");
    expect(visible(RAISONNEMENT)).toBe(false);
  });

  // Critère 2. Bug attrapé : la ligne repliée n'est pas cliquable, le raisonnement est perdu.
  it("se déplie au clic et montre le raisonnement", async () => {
    const BlocReflexion = await composant(CHEMIN_BLOC, "BlocReflexion");
    render(<BlocReflexion texte={RAISONNEMENT} enCours={false} dureeMs={12_000} />);
    const ligne = screen.getByRole("button", { name: /A réfléchi pendant 12 s/ });
    act(() => fireEvent.click(ligne));
    expect(ligne.getAttribute("aria-expanded")).toBe("true");
    expect(visible(RAISONNEMENT)).toBe(true);
  });

  // Critère 7, fil rechargé. Bug attrapé : « pendant 0 s » ou « null s » à la reprise d'un fil.
  it("dit « A réfléchi » sans durée quand la durée n'est pas connue", async () => {
    const BlocReflexion = await composant(CHEMIN_BLOC, "BlocReflexion");
    render(<BlocReflexion texte={RAISONNEMENT} enCours={false} dureeMs={null} />);
    const ligne = screen.getByRole("button", { name: /A réfléchi/ });
    expect(ligne.textContent).not.toMatch(/pendant|\d/);
  });

  // Critère 7. Bug attrapé : ligne « A réfléchi » ajoutée à un tour sans raisonnement (anthropic: sans
  // réflexion gardée), le rendu du tour fini change.
  it("ne rend rien sans raisonnement", async () => {
    const BlocReflexion = await composant(CHEMIN_BLOC, "BlocReflexion");
    const { container } = render(<BlocReflexion texte="" enCours={false} dureeMs={null} />);
    expect(container.textContent).toBe("");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

function appelEnCours(id: string): AssembledToolCall {
  return {
    name: "interroger",
    callId: id,
    id,
    namespace: [],
    input: { sql: "select ville, sum(ca) from ventes group by ville", description: "CA par ville" },
    args: { sql: "select ville, sum(ca) from ventes group by ville", description: "CA par ville" },
    output: null,
    status: "running",
    error: undefined,
  };
}

const SECTION =
  '{"titre":"Ventes","diapositives":[{"analyse":"ca","titre":"CA par ville","polarite":"neutre"}]}';
const COMPOSITION_PARTIELLE =
  '{"titre":"Bilan de mars","sections":[' + SECTION + "," + SECTION + ',{"titre":"Sto';

function rendreEtapes(props: Record<string, unknown>) {
  return render(
    <EtapesTourFlux
      appels={[]}
      tourFini={false}
      affichage="tout"
      memoireEnAttente={false}
      {...props}
    />,
  );
}

describe("EtapesTour, appels en préparation", () => {
  // Critère 3. Bug attrapé : l'étape n'apparaît qu'à l'appel assemblé (aujourd'hui), ou passe
  // directement « en cours ».
  it("montre l'étape « en préparation » dès que le nom de l'outil est connu", () => {
    rendreEtapes({
      enPreparation: [{ id: "c1", nom: "interroger", argsPartiels: '{"sql":"select vil' }],
    });
    expect(screen.getByText(/Requête/)).toBeTruthy();
    expect(screen.getByText("en préparation")).toBeTruthy();
    expect(screen.queryByText("en cours")).toBeNull();
  });

  // Critère 3. Bug attrapé : la même étape affichée deux fois (préparation et exécution).
  it("ne double pas une étape déjà assemblée", () => {
    rendreEtapes({
      appels: [appelEnCours("c1")],
      enPreparation: [{ id: "c1", nom: "interroger", argsPartiels: '{"sql":"select"}' }],
    });
    expect(screen.getAllByText(/Requête/)).toHaveLength(1);
    expect(screen.queryByText("en préparation")).toBeNull();
  });

  // Critères 3 et 4. Bug attrapé : la composition d'un support reste muette pendant des milliers de
  // caractères d'arguments.
  it("montre la progression de composer_support en sections écrites", () => {
    rendreEtapes({
      enPreparation: [{ id: "c2", nom: "composer_support", argsPartiels: COMPOSITION_PARTIELLE }],
    });
    expect(screen.getByText(/Support/)).toBeTruthy();
    expect(screen.getByText(/\b2 sections\b/)).toBeTruthy();
  });

  // Critère 7. Bug attrapé : la nouvelle prop change le rendu d'un tour fini (résumé des étapes).
  it("rend un tour fini comme avant quand rien n'est en préparation", () => {
    const appel = { ...appelEnCours("c1"), status: "finished", output: { lignes: [] } };
    // Les ids générés (`useId`, Radix) changent d'un rendu à l'autre : on les neutralise.
    const sansIds = (html: string) => html.replace(/(_r_|:r|«r)[0-9a-z]+(_|:|»)/g, "ID");
    const avant = sansIds(rendreEtapes({ appels: [appel], tourFini: true }).container.innerHTML);
    cleanup();
    const apres = sansIds(
      rendreEtapes({ appels: [appel], tourFini: true, enPreparation: [] }).container.innerHTML,
    );
    expect(apres).toBe(avant);
  });
});

const BLOC_2000 = "abcdefghij".repeat(200);

function horlogeFactice() {
  vi.useFakeTimers({
    toFake: [
      "setTimeout",
      "clearTimeout",
      "setInterval",
      "clearInterval",
      "Date",
      "requestAnimationFrame",
      "cancelAnimationFrame",
      "performance",
    ],
  });
}

describe("useTexteFluide", () => {
  // Critère 5. Bug attrapé : le hook rend le texte reçu tel quel, les gros blocs arrivent d'un coup.
  it("libère un gros bloc progressivement puis le montre en entier en moins de 500 ms", async () => {
    const useTexteFluide = await hookTexteFluide();
    horlogeFactice();
    const { result, rerender } = renderHook(
      ({ texte, enCours }: { texte: string; enCours: boolean }) => useTexteFluide(texte, enCours),
      { initialProps: { texte: "", enCours: true } },
    );
    rerender({ texte: BLOC_2000, enCours: true });
    expect(result.current.length).toBeLessThan(2000);
    act(() => vi.advanceTimersByTime(496));
    expect(result.current).toBe(BLOC_2000);
  });

  // Critère 5. Bug attrapé : à la fin du flux, la fin du texte continue de s'écrire.
  it("montre tout le texte dès la fin du flux", async () => {
    const useTexteFluide = await hookTexteFluide();
    horlogeFactice();
    const { result, rerender } = renderHook(
      ({ texte, enCours }: { texte: string; enCours: boolean }) => useTexteFluide(texte, enCours),
      { initialProps: { texte: "", enCours: true } },
    );
    rerender({ texte: BLOC_2000, enCours: true });
    rerender({ texte: BLOC_2000, enCours: false });
    expect(result.current).toBe(BLOC_2000);
  });

  // Critère 7. Bug attrapé : un tour fini (ou un fil rouvert) rejoue l'écriture de sa réponse.
  it("montre tout de suite le texte d'un tour fini", async () => {
    const useTexteFluide = await hookTexteFluide();
    horlogeFactice();
    const { result } = renderHook(() => useTexteFluide(BLOC_2000, false));
    expect(result.current).toBe(BLOC_2000);
  });

  // Critère 6. Bug attrapé : `prefers-reduced-motion` ignoré, le texte s'écrit quand même lettre à lettre.
  it("sous prefers-reduced-motion, montre le texte dès réception", async () => {
    const useTexteFluide = await hookTexteFluide();
    mouvementReduit(true);
    horlogeFactice();
    const { result, rerender } = renderHook(
      ({ texte, enCours }: { texte: string; enCours: boolean }) => useTexteFluide(texte, enCours),
      { initialProps: { texte: "", enCours: true } },
    );
    rerender({ texte: BLOC_2000, enCours: true });
    expect(result.current).toBe(BLOC_2000);
    rerender({ texte: BLOC_2000 + " Fin.", enCours: true });
    expect(result.current).toBe(BLOC_2000 + " Fin.");
  });
});

/** Textes des régions annoncées (`aria-live` actif, ou rôle qui l'implique). */
function regionsAnnoncees(racine: HTMLElement): string[] {
  return [
    ...racine.querySelectorAll(
      "[aria-live]:not([aria-live='off']), [role='status'], [role='log'], [role='alert']",
    ),
  ].map((r) => r.textContent ?? "");
}

describe("LigneEtat", () => {
  // Critère 8. Bug attrapé : chronomètre figé, ou qui n'avance qu'au morceau suivant.
  it("fait avancer le chronomètre chaque seconde", async () => {
    const LigneEtat = await composant(CHEMIN_LIGNE, "LigneEtat");
    horlogeFactice();
    vi.setSystemTime(20_000);
    render(<LigneEtat texte="Réflexion" debut={16_000} />);
    expect(screen.getByText(/Réflexion · 4 s/)).toBeTruthy();
    act(() => vi.advanceTimersByTime(1_000));
    expect(screen.getByText(/Réflexion · 5 s/)).toBeTruthy();
    act(() => vi.advanceTimersByTime(2_000));
    expect(screen.getByText(/Réflexion · 7 s/)).toBeTruthy();
  });

  // Critère 8. Bug attrapé : chronomètre posé dans la région `aria-live`, annoncé à chaque seconde.
  it("ne change pas le texte des régions aria-live quand le chronomètre avance", async () => {
    const LigneEtat = await composant(CHEMIN_LIGNE, "LigneEtat");
    horlogeFactice();
    vi.setSystemTime(20_000);
    const { container } = render(<LigneEtat texte="Réflexion" debut={19_500} />);
    act(() => vi.advanceTimersByTime(1_000));
    const avant = regionsAnnoncees(container);
    const chrono = screen.getByText(/Réflexion · 1 s/);
    act(() => vi.advanceTimersByTime(3_000));
    expect(screen.getByText(/Réflexion · 4 s/)).toBe(chrono);
    expect(regionsAnnoncees(container)).toEqual(avant);
    expect(
      chrono.closest(
        "[aria-live]:not([aria-live='off']), [role='status'], [role='log'], [role='alert']",
      ),
    ).toBeNull();
  });
});
