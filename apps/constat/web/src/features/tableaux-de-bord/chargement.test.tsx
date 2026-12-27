// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "@/App";
import { TooltipProvider } from "@/components/ui/tooltip";
import {
  nettoyer,
  preparerDom,
  serveurFils,
  serveurProjets,
} from "@/features/projets/harnaisBarre";
import { fauxAgent, mesurer, tableau } from "./harnaisTableaux";
import { TableauDeBord } from "./TableauDeBord";

// Spec 112 : le catalogue et le calendrier se chargent à la demande. L'app mise à jour pendant qu'elle
// est ouverte, leurs fichiers n'existent plus.

vi.mock("./CatalogueTrames", () => {
  throw new Error("Failed to fetch dynamically imported module");
});
vi.mock("./CalendrierPlage", () => {
  throw new Error("Failed to fetch dynamically imported module");
});
vi.mock("@/features/chat/Chat", () => ({ Chat: () => <textarea aria-label="Message" /> }));

beforeEach(() => {
  // React écrit l'échec attendu dans la console.
  vi.spyOn(console, "error").mockImplementation(() => {});
  preparerDom({ dernierProjet: "ventes" });
  mesurer(1200);
});
afterEach(() => {
  nettoyer();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// Bug attrapé : la page devient blanche, conversation comprise.
it("sans le fichier du catalogue, l'app reste et propose de recharger", async () => {
  serveurProjets();
  serveurFils();
  render(
    <TooltipProvider>
      <App />
    </TooltipProvider>,
  );
  const nouveau = await screen.findByRole("button", { name: "Nouveau tableau de bord" });
  await userEvent.click(nouveau);

  const fenetre = await screen.findByRole("dialog", { name: "Nouveau tableau de bord" });
  expect(within(fenetre).getByRole("alert").textContent).toContain("Le catalogue");
  expect(within(fenetre).getByRole("button", { name: "Recharger la page" })).toBeTruthy();

  await userEvent.keyboard("{Escape}");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByRole("textbox", { name: "Message" })).toBeTruthy();
  await waitFor(() => expect(document.activeElement).toBe(nouveau));
});

// Bug attrapé : ouvrir une période emporte le tableau, et toute l'app avec lui.
it("sans le fichier du calendrier, les périodes toutes faites marchent encore", async () => {
  const demandes = fauxAgent();
  render(
    <TooltipProvider>
      <TableauDeBord
        projet="ventes"
        tableau="chargement"
        titre="Ventes"
        version={1}
        donnees="d1"
        agrandi={false}
        onFermer={() => {}}
        onCorriger={() => {}}
      />
    </TooltipProvider>,
  );
  await demandes[0]?.repondre(tableau());
  await userEvent.click(screen.getByRole("button", { name: /^Période/ }));

  const filtre = await screen.findByRole("dialog", { name: "Filtre Période" });
  expect((await within(filtre).findByRole("alert")).textContent).toContain("Le calendrier");
  expect(within(filtre).getByRole("button", { name: "Recharger la page" })).toBeTruthy();
  await userEvent.click(within(filtre).getByRole("button", { name: "3 derniers mois" }));
  expect(demandes.at(-1)?.filtres).toEqual({ f2: { periode: "3_mois" } });
});
