// @vitest-environment jsdom
import { AIMessageChunk } from "@langchain/core/messages";
import { act, cleanup, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EtapesTour } from "./EtapesTour";
import { creerChronoReflexion, progressionDetaillee } from "./fluxTour";
import { useTexteFluide } from "./useTexteFluide";

// Spec 83, corrections de relecture : reprise d'un tour (chrono et tampon) et graphiques comptés
// dans la progression de `composer_support` (« nombre de sections et de graphiques »).

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

type Bloc = Record<string, unknown>;
const message = (blocs: Bloc[]) => {
  const morceaux = blocs.filter((b) => b.type === "tool_call_chunk");
  return new AIMessageChunk({
    content: blocs as never,
    ...(morceaux.length > 0 ? { tool_call_chunks: morceaux as never } : {}),
  });
};
const reflexion: Bloc = { type: "reasoning", reasoning: "Je compare." };
const texte: Bloc = { type: "text", text: "Voici" };
const outil: Bloc = { type: "tool_call_chunk", id: "c1", name: "memoriser", args: "{}", index: 0 };

describe("creerChronoReflexion à la reprise d'un tour", () => {
  // Bug attrapé : le message complet vu pour la première fois (reprise après une validation) donne
  // début = fin, soit « A réfléchi pendant 0 s » au lieu de « A réfléchi ».
  it("n'a pas de durée quand le raisonnement arrive déjà suivi de texte", () => {
    const chrono = creerChronoReflexion();
    chrono.morceau(message([reflexion, texte]), 5_000);
    chrono.morceau(message([reflexion, texte]), 9_000);
    expect(chrono.dureeMs()).toBeNull();
  });

  it("n'a pas de durée quand le raisonnement arrive déjà suivi d'un appel", () => {
    const chrono = creerChronoReflexion();
    chrono.morceau(message([reflexion, outil]), 5_000);
    expect(chrono.dureeMs()).toBeNull();
  });
});

function horlogeFactice() {
  vi.useFakeTimers({
    toFake: ["Date", "requestAnimationFrame", "cancelAnimationFrame", "performance"],
  });
}

describe("useTexteFluide à la reprise d'un tour", () => {
  const REPONSE = "Je note cette préférence pour la suite. ".repeat(20);

  // Bug attrapé : la réponse déjà affichée s'efface puis se réécrit lettre à lettre quand le tour
  // reprend (après `decider`, le même message redevient le dernier d'un flux en cours).
  it("montre tout de suite le texte déjà là au montage", () => {
    horlogeFactice();
    const { result } = renderHook(() => useTexteFluide(REPONSE, true));
    expect(result.current).toBe(REPONSE);
  });

  // Bug attrapé : le texte amorcé désactive le tampon pour la suite.
  it("fait passer la suite par le tampon", () => {
    horlogeFactice();
    const { result, rerender } = renderHook(({ t }: { t: string }) => useTexteFluide(t, true), {
      initialProps: { t: REPONSE },
    });
    const suite = REPONSE + "x".repeat(2000);
    rerender({ t: suite });
    act(() => vi.advanceTimersByTime(16));
    expect(result.current.length).toBeGreaterThanOrEqual(REPONSE.length);
    expect(result.current.length).toBeLessThan(suite.length);
    act(() => vi.advanceTimersByTime(496));
    expect(result.current).toBe(suite);
  });
});

const GRAPHIQUE = '{"analyse":"ca","titre":"CA par ville","polarite":"neutre"}';
const NARRATIVE = '{"gabarit":"points","titre":"A retenir","points":["a"],"polarite":"neutre"}';
const COMPARAISON = '{"analyses":["ca","marge"],"titre":"CA et marge","polarite":"neutre"}';
const DEBUT = '{"titre":"Bilan","sections":[';

describe("progressionDetaillee", () => {
  // Bug attrapé : seuls les sections sont comptées (la spec demande aussi les graphiques).
  it("compte les graphiques fermés, pas les diapositives narratives ni celle en cours", () => {
    const args =
      DEBUT +
      `{"titre":"Ventes","diapositives":[${GRAPHIQUE},${NARRATIVE},${COMPARAISON}]},` +
      `{"titre":"Stocks","diapositives":[${GRAPHIQUE},{"analyse":"st","titre":"Rup`;
    expect(progressionDetaillee(args)).toEqual({
      sections: 1,
      graphiques: 3,
      caracteres: args.length,
    });
  });

  // Bug attrapé : un objet imbriqué plus bas (encadré) compté comme graphique.
  it("ne compte pas les objets imbriqués dans une diapositive", () => {
    const args =
      DEBUT +
      '{"titre":"S","diapositives":[{"gabarit":"synthese","titre":"T","polarite":"neutre",' +
      '"encadres":[{"analyse":"ca","valeur":"total"}]}]}]}';
    expect(progressionDetaillee(args).graphiques).toBe(0);
    expect(progressionDetaillee(args).sections).toBe(1);
  });

  it("ne lève pas sur des arguments coupés n'importe où", () => {
    const complet = DEBUT + `{"titre":"S","diapositives":[${GRAPHIQUE}]}],"conclusion":["x"]}`;
    for (let i = 0; i <= complet.length; i++) {
      expect(() => progressionDetaillee(complet.slice(0, i))).not.toThrow();
    }
    expect(progressionDetaillee(complet)).toMatchObject({ sections: 1, graphiques: 1 });
  });
});

describe("EtapesTour, progression de composer_support", () => {
  // Bug attrapé : pendant l'écriture de la première section (souvent longue), seule la taille
  // s'affiche alors que des graphiques sont déjà écrits.
  it("montre les graphiques écrits avant la fin de la première section", () => {
    const args = DEBUT + `{"titre":"Ventes","diapositives":[${GRAPHIQUE},${GRAPHIQUE},{"ana`;
    render(
      <EtapesTour
        appels={[]}
        tourFini={false}
        affichage="tout"
        memoireEnAttente={false}
        enPreparation={[{ id: "c1", nom: "composer_support", argsPartiels: args }]}
      />,
    );
    expect(screen.getByText("2 graphiques")).toBeTruthy();
    expect(screen.queryByText(/caractères? écrits?/)).toBeNull();
  });
});
