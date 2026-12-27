// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EtatLangsmith } from "@/lib/projets";
import { RegionLangsmith, useLangsmith } from "./RegionLangsmith";

// Spec 108 : la ligne LangSmith de la rubrique Services. Choisir une région au clavier ou à la souris
// se vérifie dans l'app (`e2e/parametres-app.e2e.ts`). Seul le réseau est simulé.

const ETAT: EtatLangsmith = {
  region: "eu",
  source: "utilisateur",
  reponse: null,
  regions: [
    { id: "us", nom: "États-Unis", site: "smith.langchain.com" },
    { id: "eu", nom: "Europe", site: "eu.smith.langchain.com" },
  ],
};

function Ligne({ etat, cle = true }: { etat: EtatLangsmith | undefined; cle?: boolean }) {
  return <RegionLangsmith langsmith={useLangsmith(etat, cle)} clePresente={cle} />;
}

function repondre(corps: unknown, status = 200) {
  const appel = vi.fn(async (_url: string, _init?: RequestInit) =>
    Response.json(corps, { status }),
  );
  vi.stubGlobal("fetch", appel);
  return appel;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("région du compte LangSmith", () => {
  it("montre la région et l'adresse du tableau de bord qui lui correspond", () => {
    render(<Ligne etat={ETAT} />);
    expect(screen.getByRole("combobox", { name: "Région du compte" }).textContent).toBe("Europe");
    const lien = screen.getByRole("link", { name: "eu.smith.langchain.com" });
    expect(lien.getAttribute("href")).toBe("https://eu.smith.langchain.com");
  });

  // Bug réel : la clé était refusée à chaque envoi, et la rubrique disait seulement « présente ».
  it.each([
    ["refusee", "LangSmith refuse cette clé. Vérifie la région, ou crée une clé sur eu.smith"],
    ["acceptee", "LangSmith accepte cette clé."],
    ["injoignable", "LangSmith ne répond pas."],
  ] as const)("dit que la clé est %s", (reponse, texte) => {
    render(<Ligne etat={{ ...ETAT, reponse }} />);
    expect(screen.getByRole("status").textContent).toContain(texte);
  });

  it("« Vérifier » demande à l'agent, sans lui envoyer la clé, et montre sa réponse", async () => {
    const appel = repondre({ ...ETAT, reponse: "acceptee" });
    render(<Ligne etat={{ ...ETAT, reponse: "refusee" }} />);
    fireEvent.click(screen.getByRole("button", { name: "Vérifier" }));

    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("accepte"));
    const [url, init] = appel.mock.calls[0]!;
    expect(url).toMatch(/\/constat\/langsmith\/essai$/);
    expect(init).toEqual({ method: "POST" });
  });

  // Bug attrapé : un choix que le serveur refusera ; une adresse privée affichée.
  it("se ferme quand l'environnement décide", () => {
    const { rerender } = render(<Ligne etat={{ ...ETAT, source: "environnement" }} />);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText(/Europe, fixée par LANGSMITH_ENDPOINT/)).toBeTruthy();

    rerender(<Ligne etat={{ ...ETAT, region: null, source: "environnement" }} />);
    expect(screen.getByText(/adresse personnalisée, fixée par LANGSMITH_ENDPOINT/)).toBeTruthy();
  });

  it("sans clé, la région se choisit mais rien n'est à vérifier", () => {
    render(<Ligne etat={{ ...ETAT, reponse: "refusee" }} cle={false} />);
    expect(screen.getByRole("combobox", { name: "Région du compte" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Vérifier" })).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("");
  });

  it("un agent qui ne répond pas se dit, sans perdre l'état affiché", async () => {
    repondre({ erreur: "Origine refusée." }, 403);
    render(<Ligne etat={ETAT} />);
    fireEvent.click(screen.getByRole("button", { name: "Vérifier" }));

    expect((await screen.findByRole("alert")).textContent).toBe("Origine refusée.");
    expect(screen.getByRole("combobox", { name: "Région du compte" }).textContent).toBe("Europe");
  });

  it("un agent d'avant la spec 108 ne montre rien", () => {
    const { container } = render(<Ligne etat={undefined} />);
    expect(container.textContent).toBe("");
  });
});
