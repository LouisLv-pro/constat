// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ContexteEdition, TexteCoupe } from "./composants/rendu";

// Spec 89 : un texte refusé par le serveur (trop long, vide) n'est pas perdu. Le support garde la
// saisie refusée (`saisieRefusee`) ; le champ du texte se rouvre sur elle jusqu'à une nouvelle
// saisie ou l'abandon.

const CHEMIN = "sections[0].diapositives[0].titre";
const ORIGINE = "La Bretagne pèse 12,7 %";
const REFUSEE = "Un titre bien trop long pour la diapositive";

function rendre(saisieRefusee: { chemin: string; saisie: string } | null) {
  const onTexte = vi.fn();
  const onAbandon = vi.fn();
  render(
    <TooltipProvider>
      <ContexteEdition value={{ editables: new Set([CHEMIN]), onTexte, saisieRefusee, onAbandon }}>
        <TexteCoupe texte={ORIGINE} lignes={2} chemin={CHEMIN} />
      </ContexteEdition>
    </TooltipProvider>,
  );
  return { onTexte, onAbandon };
}

afterEach(cleanup);

describe("saisie refusée par le serveur", () => {
  // Bug attrapé : après un refus, le champ se ferme et le texte d'origine revient, la saisie est
  // perdue.
  it("rouvre le champ du texte sur la saisie refusée, marqué invalide", () => {
    rendre({ chemin: CHEMIN, saisie: REFUSEE });

    const champ = screen.getByRole<HTMLTextAreaElement>("textbox");
    expect(champ.value).toBe(REFUSEE);
    expect(champ.getAttribute("aria-invalid")).toBe("true");
    expect(document.activeElement).toBe(champ);
  });

  // Bug attrapé : la saisie refusée d'un texte ouvre le champ d'un autre texte.
  it("n'ouvre pas un autre texte que celui refusé", () => {
    rendre({ chemin: "sections[0].diapositives[1].titre", saisie: REFUSEE });

    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText(ORIGINE)).toBeTruthy();
  });

  // Bug attrapé : la saisie corrigée n'est pas renvoyée, ou l'est avec le texte d'origine.
  it("renvoie la saisie corrigée", async () => {
    const { onTexte, onAbandon } = rendre({ chemin: CHEMIN, saisie: REFUSEE });
    const utilisateur = userEvent.setup();

    await utilisateur.clear(screen.getByRole("textbox"));
    await utilisateur.type(screen.getByRole("textbox"), "La Bretagne mène");
    await utilisateur.keyboard("{Enter}");

    expect(onTexte).toHaveBeenCalledExactlyOnceWith(CHEMIN, "La Bretagne mène");
    expect(onAbandon).not.toHaveBeenCalled();
  });

  // Bug attrapé : Échap renvoie la saisie refusée (nouveau refus) au lieu de l'abandonner.
  it("abandonne la saisie refusée à Échap", async () => {
    const { onTexte, onAbandon } = rendre({ chemin: CHEMIN, saisie: REFUSEE });

    await userEvent.setup().keyboard("{Escape}");

    expect(onAbandon).toHaveBeenCalledTimes(1);
    expect(onTexte).not.toHaveBeenCalled();
  });
});
