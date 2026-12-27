// @vitest-environment jsdom
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  attendreLigne,
  boutonRetour,
  conversation,
  inerte,
  ligne,
  monterApp,
  nettoyer,
  preparerDom,
  serveurFils,
  serveurProjets,
  supportOuvert,
  tousLesBoutons,
  trouverBoutonRetour,
} from "./harnaisBarre";

// Spec 69 : barre à deux niveaux, éprouvée sur l'app entière. La zone centrale (`Chat`), le
// volet du support, les paramètres, la palette et le dépôt sont remplacés par des faux : seuls la
// barre, `useProjets`, `useConversations` et la confirmation d'édition d'`App` sont réels. Les
// serveurs sont des faux en mémoire (`definirClient`), sans réseau.
//
// Libellés supposés (ceux de la spec) : bouton « Projets » au niveau 2, lignes de projet dont le
// nom accessible commence par le nom du projet.

const montages = vi.hoisted(() => ({ chat: 0 }));

vi.mock("@/features/chat/Chat", async () => {
  const { useEffect } = await import("react");
  return {
    Chat: (props: { projet: string; threadId: string | null; onCree: (fil: string) => void }) => {
      useEffect(() => {
        montages.chat += 1;
      }, []);
      return (
        <section
          aria-label="Conversation"
          data-projet={props.projet}
          data-fil={props.threadId ?? ""}
        >
          <button type="button" onClick={() => props.onCree("fil-1")}>
            Simuler un premier message
          </button>
        </section>
      );
    },
  };
});

vi.mock("@/features/support/Support", () => ({
  Support: (props: { fiche: { support: string }; onEditionModifiee: (m: boolean) => void }) => (
    <section aria-label="Support ouvert" data-support={props.fiche.support}>
      <button type="button" onClick={() => props.onEditionModifiee(true)}>
        Simuler une saisie
      </button>
    </section>
  ),
}));
vi.mock("@/features/parametres/Parametres", () => ({ Parametres: () => null }));
vi.mock("@/features/palette/PilotagePalette", () => ({ PilotagePalette: () => null }));
vi.mock("@/features/depot/DepotFenetre", () => ({ DepotFenetre: () => null }));

async function attendreProjetCentral(id: string) {
  await waitFor(() => expect(conversation().dataset.projet).toBe(id));
}

beforeEach(() => {
  montages.chat = 0;
  serveurFils();
});

afterEach(nettoyer);

describe("barre à deux niveaux (spec 69)", () => {
  // Témoin : le harnais monte l'app et rouvre le dernier projet (vert avant la spec 69). Prouve
  // que les échecs des autres tests viennent de leurs assertions, pas du harnais.
  it("témoin : l'app montée rouvre le dernier projet et liste ses supports", async () => {
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();

    await attendreProjetCentral("ventes");
    await attendreLigne("Bilan T3");
  });

  // Bug attrapé : au lancement, la barre montre la liste des projets (niveau 1) au lieu
  // d'entrer dans le dernier projet, ou montre les deux niveaux à la fois.
  it("au rechargement, l'app rouvre le dernier projet au niveau 2", async () => {
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();

    await attendreProjetCentral("ventes");
    await waitFor(() => expect(boutonRetour()).toBeDefined());
    await attendreLigne("Bilan T3");
    expect(ligne("Stocks")).toBeUndefined();
  });

  // Bug attrapé : sans dernier projet, la barre affiche un niveau 2 vide (« Projets » sans
  // projet) au lieu de la liste.
  it("sans dernier projet, la barre montre la liste des projets", async () => {
    preparerDom();
    serveurProjets();
    await monterApp();

    await waitFor(() => expect(ligne("Stocks")).toBeDefined());
    expect(ligne("Ventes")).toBeDefined();
    expect(boutonRetour()).toBeUndefined();
  });

  // Bug attrapé : cliquer un projet change la zone centrale mais laisse la barre au niveau 1,
  // ou affiche son contenu sous la liste des projets restée visible.
  it("cliquer un projet au niveau 1 affiche son contenu et masque la liste des projets", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();
    await user.click(await trouverBoutonRetour());
    await waitFor(() => expect(ligne("Stocks")).toBeDefined());
    expect(ligne("Bilan T3")).toBeUndefined();

    await user.click(ligne("Stocks")!);

    await attendreProjetCentral("stocks");
    await waitFor(() => expect(boutonRetour()).toBeDefined());
    expect(ligne("Ventes")).toBeUndefined();
    expect(ligne("Stocks")).toBeUndefined();
  });

  // Bug attrapé : « Projets » appelle `onChoisir(null)` ou rouvre une conversation neuve : la
  // conversation et le support ouverts se ferment alors qu'on n'a fait que regarder la liste.
  it("« Projets » ramène au niveau 1 sans fermer la conversation ni le support ouverts", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();
    await attendreProjetCentral("ventes");
    await user.click(screen.getByRole("button", { name: "Simuler un premier message" }));
    await waitFor(() => expect(conversation().dataset.fil).toBe("fil-1"));
    await attendreLigne("Bilan T3");
    await user.click(ligne("Bilan T3")!);
    await waitFor(() => expect(supportOuvert()?.dataset.support).toBe("bilan"));
    const montagesAvant = montages.chat;

    await user.click(await trouverBoutonRetour());

    await waitFor(() => expect(ligne("Stocks")).toBeDefined());
    expect(conversation().dataset.fil).toBe("fil-1");
    expect(conversation().dataset.projet).toBe("ventes");
    expect(montages.chat).toBe(montagesAvant);
    expect(supportOuvert()?.dataset.support).toBe("bilan");
  });

  // Bug attrapé : le focus reste sur un bouton démonté (perdu sur `body`) au changement de
  // niveau, ou va en tête de liste au lieu du projet quitté.
  it("le focus va sur « Projets » à l'entrée et sur la ligne du projet quitté à la sortie", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();

    await user.click(await trouverBoutonRetour());
    await waitFor(() => expect(ligne("Ventes")).toBeDefined());
    await waitFor(() => expect(document.activeElement).toBe(ligne("Ventes")));

    await user.click(ligne("Ventes")!);
    await waitFor(() => expect(boutonRetour()).toBeDefined());
    await waitFor(() => expect(document.activeElement).toBe(boutonRetour()));
  });

  // Bug attrapé : le niveau caché seulement glissé hors champ ou rendu transparent : la
  // tabulation et le lecteur d'écran y entrent encore.
  it("le niveau caché n'est ni lu ni atteignable au clavier", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();
    await waitFor(() => expect(boutonRetour()).toBeDefined());
    await attendreLigne("Bilan T3");

    // Pas de parcours par `user.tab()` : user-event ignore `inert` (vérifié), il entrerait dans
    // un niveau correctement caché. `inerte()` lit l'attribut que le navigateur applique.
    for (const bouton of tousLesBoutons(/^Stocks/)) expect(inerte(bouton)).toBe(true);

    await user.click(boutonRetour()!);
    await waitFor(() => expect(ligne("Stocks")).toBeDefined());
    for (const bouton of tousLesBoutons(/^(Bilan T3|Revue mensuelle)/)) {
      expect(inerte(bouton)).toBe(true);
    }
  });

  // Bug attrapé : la barre entre dans le nouveau projet par un chemin qui contourne
  // `avecConfirmationEdition` : les saisies non publiées du support sont perdues sans question.
  it("avec une édition de support en cours, entrer dans un autre projet demande confirmation", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();
    await attendreLigne("Bilan T3");
    await user.click(ligne("Bilan T3")!);
    await user.click(await screen.findByRole("button", { name: "Simuler une saisie" }));
    await user.click(await trouverBoutonRetour());
    await waitFor(() => expect(ligne("Stocks")).toBeDefined());

    await user.click(ligne("Stocks")!);

    await screen.findByRole("alertdialog", { name: /Quitter la modification/ });
    expect(conversation().dataset.projet).toBe("ventes");
    await user.click(screen.getByRole("button", { name: "Quitter sans publier" }));
    await attendreProjetCentral("stocks");
    expect(supportOuvert()).toBeNull();
    await waitFor(() => expect(boutonRetour()).toBeDefined());
  });

  // Témoin : la confirmation d'édition existe avant la spec 69 (liste et contenu côte à côte).
  // Vert aujourd'hui : prouve que le harnais lit la boîte, la zone centrale et le support même
  // sous l'`aria-hidden` que Radix pose pendant la boîte modale.
  it("témoin : la confirmation d'édition s'affiche et se lit dans le harnais", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();
    await user.click(await attendreLigne("Bilan T3"));
    await user.click(await screen.findByRole("button", { name: "Simuler une saisie" }));
    const stocks = tousLesBoutons(/^Stocks/).find((b) => !inerte(b));
    if (!stocks) return; // niveau 1 caché (spec 69 livrée) : les tests ci-dessus couvrent le cas

    await user.click(stocks);

    await screen.findByRole("alertdialog", { name: /Quitter la modification/ });
    expect(conversation().dataset.projet).toBe("ventes");
    expect(supportOuvert()?.dataset.support).toBe("bilan");
    await user.click(screen.getByRole("button", { name: "Quitter sans publier" }));
    await attendreProjetCentral("stocks");
    expect(supportOuvert()).toBeNull();
  });

  // Bug attrapé : annuler la confirmation entre quand même dans l'autre projet, ou ferme le
  // support dont l'édition devait être gardée.
  it("refuser la confirmation garde le projet, la conversation et le support ouverts", async () => {
    const user = userEvent.setup();
    preparerDom({ dernierProjet: "ventes" });
    serveurProjets();
    await monterApp();
    await attendreLigne("Bilan T3");
    await user.click(ligne("Bilan T3")!);
    await user.click(await screen.findByRole("button", { name: "Simuler une saisie" }));
    await user.click(await trouverBoutonRetour());
    await waitFor(() => expect(ligne("Stocks")).toBeDefined());
    await user.click(ligne("Stocks")!);

    await user.click(await screen.findByRole("button", { name: "Continuer la modification" }));

    expect(conversation().dataset.projet).toBe("ventes");
    expect(supportOuvert()?.dataset.support).toBe("bilan");
  });
});
