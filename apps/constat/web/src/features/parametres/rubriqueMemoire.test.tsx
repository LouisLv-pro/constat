// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { definirMemoire, ouvrirProjet, type ProjetOuvert } from "@/lib/projets";
import { RubriqueMemoire } from "./RubriqueMemoire";

// La mémoire change sur le serveur pendant la saisie. Le calcul du texte : `memoire.test.ts`.

vi.mock("@/lib/projets", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  definirMemoire: vi.fn(() => Promise.resolve(null)),
  ouvrirProjet: vi.fn(),
}));

const NOTE = "- 2026-12-24 : Livraison comprise.\n";
const projet = (memoire: string) => ({ id: "ventes", memoire }) as ProjetOuvert;
const zone = () => screen.getByLabelText<HTMLTextAreaElement>("Mémoire du projet");
const enregistrer = () => screen.getByRole("button", { name: "Enregistrer la mémoire" });

/** Monte la rubrique ; `serveur` rejoue une relecture du projet. */
function monter(memoire: string, onChange = () => Promise.resolve()) {
  vi.mocked(ouvrirProjet).mockResolvedValue(projet(memoire));
  const vue = (texte: string) => <RubriqueMemoire projet={projet(texte)} onChange={onChange} />;
  const { rerender } = render(vue(memoire));
  return { serveur: (texte: string) => rerender(vue(texte)) };
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

// Bug attrapé : un texte remplacé ailleurs est écrasé sans que rien ne le dise.
it("avertit quand la mémoire a été remplacée, et peut reprendre la version enregistrée", () => {
  const { serveur } = monter("- a\n");
  fireEvent.change(zone(), { target: { value: "- a\n- ma saisie" } });
  serveur("- autre\n");

  expect(zone().value).toBe("- a\n- ma saisie");
  expect(screen.getByRole("alert").textContent).toMatch(/a changé/);

  // Un ajout de l'agent ne fait pas oublier le conflit.
  serveur(`- autre\n${NOTE}`);
  expect(screen.getByRole("alert")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Reprendre la version enregistrée" }));
  expect(zone().value).toBe(`- autre\n${NOTE}`);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(enregistrer()).toHaveProperty("disabled", true);
});

// Bug attrapé : un texte remplacé ailleurs, et découvert à l'enregistrement, est écrasé sans avis.
it("ne remplace pas une version que l'utilisateur n'a pas encore vue", async () => {
  const relu = vi.fn(() => Promise.resolve());
  const { serveur } = monter("- a\n", relu);
  fireEvent.change(zone(), { target: { value: "- ma saisie" } });
  vi.mocked(ouvrirProjet).mockResolvedValue(projet("- autre\n"));
  await act(async () => {
    fireEvent.click(enregistrer());
    await Promise.resolve();
  });
  expect(definirMemoire).not.toHaveBeenCalled();
  expect(relu).toHaveBeenCalled();
  serveur("- autre\n");
  expect(screen.getByRole("alert").textContent).toMatch(/a changé/);

  // L'avis est affiché : le même clic remplace.
  await act(async () => {
    fireEvent.click(enregistrer());
    await Promise.resolve();
  });
  expect(definirMemoire).toHaveBeenCalledWith("ventes", "- ma saisie");
});

// Bug attrapé : son propre enregistrement, relu, pris pour un ajout de l'agent et écrit deux fois.
it("continuer à écrire pendant l'enregistrement ne double pas le texte", async () => {
  const relu = vi.fn(() => Promise.resolve());
  const { serveur } = monter("", relu);
  fireEvent.change(zone(), { target: { value: "Montants" } });
  await act(async () => {
    fireEvent.click(enregistrer());
    await Promise.resolve();
  });
  expect(definirMemoire).toHaveBeenCalledWith("ventes", "Montants");
  fireEvent.change(zone(), { target: { value: "Montants en k€" } });
  serveur("Montants");

  expect(zone().value).toBe("Montants en k€");
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});
