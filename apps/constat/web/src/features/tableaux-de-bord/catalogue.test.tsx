// @vitest-environment jsdom
import { useState } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nettoyer, preparerDom } from "@/features/projets/harnaisBarre";
import CatalogueTrames from "./CatalogueTrames";
import { CATALOGUE_DEMO } from "./galerie/catalogue";
import { agentParAction } from "./harnaisTableaux";

// Spec 112, critère « Interface » du catalogue : familles, recherche, trame impossible, aperçu. Ce que
// choisir une trame fait à la saisie est dans `barreTableaux.test.tsx`, avec l'app entière.

const choisir = vi.fn<(nom: string) => void>();
const fermer = vi.fn();

function Fenetre() {
  const [ouverte, setOuverte] = useState(true);
  return (
    <CatalogueTrames
      projet="ventes"
      open={ouverte}
      sansAnimation
      onFermer={() => {
        fermer();
        setOuverte(false);
      }}
      onChoisir={choisir}
    />
  );
}

async function ouvrir() {
  render(<Fenetre />);
  await screen.findByRole("heading", { name: "Suivi", level: 3 });
}
/** Les noms des trames montrées, dans l'ordre. */
const trames = () => screen.queryAllByRole("heading", { level: 4 }).map((t) => t.textContent);
const famille = (nom: string) =>
  within(screen.getByRole("group", { name: "Familles de trames" })).getByRole("button", {
    name: new RegExp(`^${nom}`),
  });
const chercher = (texte: string) => userEvent.type(screen.getByRole("searchbox"), texte);

beforeEach(() => {
  preparerDom();
  choisir.mockReset();
  fermer.mockReset();
  agentParAction({ lire_trames: () => CATALOGUE_DEMO });
});
afterEach(nettoyer);

describe("catalogue des trames", () => {
  // Bugs attrapés : une trame impossible en tête de sa famille ; la famille choisie sans effet.
  it("montre une famille, les trames possibles d'abord", async () => {
    await ouvrir();
    expect(trames()).toEqual(["Suivi mensuel", "Cumul de l'année", "Clients", "Stocks"]);

    await userEvent.click(famille("Métiers"));
    expect(trames()).toEqual(["Clients", "Stocks"]);
  });

  // Bugs attrapés : recherche sensible à l'accent ou à la casse, ou qui ignore la phrase et les onglets ;
  // une trame trouvée dans une autre famille passe pour introuvable.
  it("cherche dans le nom, la phrase et les onglets, sans accent ni casse", async () => {
    await ouvrir();
    await chercher("fidelite");
    expect(trames()).toEqual(["Clients"]);

    await userEvent.click(famille("Suivi"));
    expect(trames()).toEqual([]);
    await userEvent.click(
      screen.getByRole("button", { name: "Chercher dans toutes les familles" }),
    );
    expect(trames()).toEqual(["Clients"]);

    await userEvent.clear(screen.getByRole("searchbox"));
    await chercher("trop-plein RUPTURES");
    expect(trames()).toEqual(["Stocks"]);
  });

  // Bugs attrapés : une trame grisée se choisit quand même, au clic ou avec Entrée ; sa raison n'est
  // pas reliée à elle, ou elle n'est pas atteignable au clavier.
  it("une trame impossible dit pourquoi et ne se choisit pas", async () => {
    await ouvrir();
    const impossible = screen.getByRole("button", { name: "Cumul de l'année" });
    const decrite = (impossible.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .map((id) => document.getElementById(id)?.textContent);
    expect(decrite).toContain("demande une date");

    await userEvent.click(impossible, { pointerEventsCheck: 0 });
    impossible.focus();
    expect(document.activeElement).toBe(impossible);
    await userEvent.keyboard("{Enter}");
    expect(fermer).not.toHaveBeenCalled();
    expect(choisir).not.toHaveBeenCalled();

    // Témoin : la voisine, elle, se choisit.
    await userEvent.click(screen.getByRole("button", { name: "Suivi mensuel" }));
    await waitFor(() => expect(choisir.mock.calls).toEqual([["Suivi mensuel"]]));
  });

  // Bugs attrapés : l'onglet cliqué, déjà montré par le survol, n'est pas retenu quand la souris s'en
  // va ; les flèches ne changent pas l'aperçu.
  it("l'aperçu suit l'onglet survolé, garde l'onglet cliqué, et suit les flèches", async () => {
    await ouvrir();
    const onglets = screen.getByRole("tablist", { name: "Onglets de la trame Clients" });
    const dessin = () =>
      within(onglets.closest("li")!).getByRole("img").getAttribute("aria-label") ?? "";
    const enBref = within(onglets).getByRole("tab", { name: "En bref" });
    const depart = dessin();
    // Une seule souris : elle quitte l'onglet en allant sur la recherche.
    const user = userEvent.setup();

    await user.hover(enBref);
    expect(dessin()).toBe("Mise en page : 2 chiffres");
    await user.hover(screen.getByRole("searchbox"));
    expect(dessin()).toBe(depart);

    await user.click(enBref);
    await user.hover(screen.getByRole("searchbox"));
    expect(dessin()).toBe("Mise en page : 2 chiffres");

    await user.keyboard("{ArrowLeft}");
    await waitFor(() => expect(dessin()).toBe("Mise en page : 2 évolutions, 2 comparaisons"));
    expect(choisir).not.toHaveBeenCalled();
  });

  // Bug attrapé : une lecture refusée laisse une fenêtre vide, sans issue.
  it("dit qu'il n'a pas pu être lu, et se relit", async () => {
    let refuse = true;
    agentParAction({
      lire_trames: () => {
        if (refuse) throw new Error("Projet illisible.");
        return CATALOGUE_DEMO;
      },
    });
    render(<Fenetre />);
    expect((await screen.findByRole("alert")).textContent).toContain("Projet illisible.");
    refuse = false;
    await userEvent.click(screen.getByRole("button", { name: "Réessayer" }));
    await screen.findByRole("button", { name: "Clients" });
  });
});
