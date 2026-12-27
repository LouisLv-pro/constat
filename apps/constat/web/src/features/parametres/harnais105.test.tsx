// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CarteFournisseur, ListeModeles, ProjetOuvert, RapportUsage } from "@/lib/projets";
import { brouillonVide, problemeAgent } from "./agents";
import { refusDuServeur } from "./formulaires";
import { essayerAdresse, etatCarte } from "./fournisseurs";
import { Parametres } from "./Parametres";
import { RubriqueModeles } from "./RubriqueModeles";
import { RubriqueUsage } from "./RubriqueUsage";

// Revue de bout en bout (issue 105), groupe Harnais des Paramètres : ce qui se vérifie sans l'app.
// Seul le réseau est simulé.

const MODELE = {
  statut: "courant",
  cache: "aucun",
  prix: null,
  capacites_inconnues: true,
  capacites: {
    appel_outils: true,
    choix_outil: null,
    niveaux_raisonnement: [],
    fenetre: null,
    sortie_max: null,
  },
  permis: true,
  locale: false,
  raisonnement: { niveau: null, ignore: false },
  fournisseur: { id: "proxy", nom: "Proxy" },
  disponible: true,
  raison: null,
  actif: true,
};
const COUPE = { actif: false, disponible: false, permis: false };
const LISTE = {
  modeles: [
    { ...MODELE, id: "proxy:defaut", nom: "Modèle par défaut" },
    { ...MODELE, id: "proxy:branche", nom: "Modèle branché" },
    { ...MODELE, ...COUPE, id: "proxy:coupe", nom: "Modèle coupé", raison: "modèle désactivé" },
    {
      ...MODELE,
      ...COUPE,
      id: "disparu:reste",
      nom: "Modèle orphelin",
      fournisseur: { id: "disparu", nom: "disparu" },
      raison: "fournisseur retiré",
    },
  ],
  fichier_utilisateur: "lu",
  defaut: "proxy:defaut",
  niveau_raisonnement: null,
  budget_cout_par_fil: null,
  cles: {},
} as unknown as ListeModeles;

const groupe = { entree: 0, sortie: 0, cache_lu: 0, cache_ecrit: 0, cout: null, appels: 0 };
const SANS_APPEL = {
  total: groupe,
  par_jour: {},
  par_modele: {},
  par_projet: {},
  par_support: {},
  part_cache: 0,
  estime: false,
} as unknown as RapportUsage;

const PROXY: CarteFournisseur = {
  id: "proxy",
  nom: "Proxy",
  sorte: "personnalise",
  adresse: "https://ancienne.test/v1",
  locale: false,
  cle_requise: true,
  cle: { presente: true, source: "trousseau", fin: "1234" },
  test: null,
  modeles_actifs: 0,
  connecte: true,
};

vi.mock("@/lib/projets", async (importOriginal) => {
  const original = await importOriginal<Record<string, unknown>>();
  return {
    ...original,
    listerModeles: vi.fn(() => Promise.resolve(LISTE)),
    lireUsage: vi.fn(() => Promise.resolve(SANS_APPEL)),
    listerFournisseurs: vi.fn(() =>
      Promise.resolve({ fournisseurs: [PROXY], tuiles: [], ignores: [] }),
    ),
    catalogueFournisseur: vi.fn(() =>
      Promise.resolve({ fournisseur: "proxy", mis_a_jour: null, modeles: [], erreur: null }),
    ),
  };
});

afterEach(cleanup);

describe("rubrique Modèles : manifeste", () => {
  function rendre(modele: string, ouvrir = vi.fn()) {
    const projet = { id: "ventes", nom: "Ventes", modele } as unknown as ProjetOuvert;
    render(
      <RubriqueModeles
        projet={projet}
        onChange={() => Promise.resolve()}
        onOuvrirRubrique={ouvrir}
      />,
    );
    return ouvrir;
  }

  // Bug attrapé : un modèle désactivé marqué « courant », et ceux d'un fournisseur retiré encore là.
  it("dit « inactif » et masque les modèles d'un fournisseur disparu", async () => {
    rendre("");
    const ligne = (await screen.findByText("Modèle coupé")).closest("li")!;

    expect(ligne.textContent).toContain("inactif");
    expect(ligne.textContent).not.toContain("courant");
    expect(screen.getByText("Modèle branché").closest("li")!.textContent).toContain("courant");
    expect(screen.queryByText("Modèle orphelin")).toBeNull();
  });

  // Bug attrapé : « Réactive-le ci-dessous », où aucune commande n'existe.
  it("mène à Fournisseurs quand le modèle du projet est inactif", async () => {
    const ouvrir = rendre("proxy:coupe");
    const alerte = await screen.findByRole("alert");

    expect(alerte.textContent).not.toContain("ci-dessous");
    fireEvent.click(alerte.querySelector("button")!);
    expect(ouvrir).toHaveBeenCalledWith("fournisseurs");
  });
});

// Bug attrapé : une période sans appel affiche « coût inconnu », réservé à un modèle sans prix.
it("une période sans aucun appel a coûté 0 $", async () => {
  render(<RubriqueUsage />);
  await waitFor(() => expect(screen.getByText("Coût total")).toBeTruthy());

  expect(screen.getByText("Coût total").nextElementSibling?.textContent).toMatch(/^0,00\s\$$/);
});

describe("champ fautif d'un formulaire", () => {
  // Bug attrapé : Nom et Description marqués en rouge alors qu'il manque le skill.
  it("nomme le seul champ que l'agent a de faux", () => {
    const juste = { ...brouillonVide(), nom: "sobre", description: "Bref.", skill: "bilan" };

    expect(problemeAgent({ ...juste, nom: "Sobre !" })?.champ).toBe("nom");
    expect(problemeAgent({ ...juste, description: " " })?.champ).toBe("description");
    expect(problemeAgent({ ...juste, skill: "" })?.champ).toBe("skill");
    expect(problemeAgent({ ...juste, outils: [] })?.champ).toBe("outil");
  });

  it("lit dans la phrase du serveur le premier champ nommé, ou aucun", () => {
    const champ = (message: string) =>
      refusDuServeur(message, ["nom", "description", "skill", "outil", "modèle"]).champ;

    expect(champ("Le nom /usage est réservé à une commande de la saisie.")).toBe("nom");
    expect(champ("Skill inconnu : /nom-perdu.")).toBe("skill");
    expect(champ("Outils : une liste non vide parmi interroger.")).toBe("outil");
    expect(champ("Modèle refusé : d'après son profil, il n'appelle pas d'outils.")).toBe("modèle");
    expect(champ("Le serveur de l'agent ne répond pas.")).toBeNull();
  });
});

// Bug attrapé : la rubrique ouverte par un lien (« Ouvrir Fournisseurs » du sélecteur) se remontait
// au clic sur sa propre ligne du rail, et l'adresse saisie disparaissait sans question.
it("recliquer la rubrique ouverte par un lien garde l'adresse en cours de saisie", async () => {
  render(
    <Parametres
      open
      onOpenChange={vi.fn()}
      projet={null}
      onChange={() => Promise.resolve()}
      retourFocus={{ current: null }}
      rubrique="fournisseurs"
      cible={{ fournisseur: "proxy" }}
    />,
  );
  const champ = await screen.findByLabelText<HTMLInputElement>("Adresse");
  fireEvent.change(champ, { target: { value: "https://neuve.test/v1" } });

  fireEvent.click(screen.getByRole("button", { name: /^Fournisseurs/ }));

  expect((await screen.findByLabelText<HTMLInputElement>("Adresse")).value).toBe(
    "https://neuve.test/v1",
  );
});

describe("essai d'une adresse pas encore enregistrée", () => {
  const carte = PROXY;

  // Bug attrapé : la clé du trousseau ne part pas vers une adresse non enregistrée ; le refus qui
  // s'ensuit s'affichait comme une clé refusée.
  it("n'accuse pas la clé, qui n'a pas été envoyée", async () => {
    const essayer = vi.fn(() => Promise.resolve({ erreur: "cle_refusee", message: "Refusée." }));

    const test = await essayerAdresse("https://neuve.test/v1", essayer);

    expect(essayer).toHaveBeenCalledWith({ adresse: "https://neuve.test/v1" });
    const etat = etatCarte({ ...carte, test }, false);
    expect(etat.texte).not.toMatch(/refusée/i);
    expect(etat.texte).toContain("enregistre l'adresse");
  });

  it("rend l'état d'un serveur qui répond ou qui se tait", async () => {
    const etat = async (reponse: { modeles: number } | { erreur: string; message: string }) =>
      etatCarte(
        { ...carte, test: await essayerAdresse("https://a.test/v1", async () => reponse) },
        false,
      ).texte;

    expect(await etat({ modeles: 2 })).toBe("Prête");
    expect(await etat({ erreur: "reseau", message: "Injoignable." })).toBe(
      "Le serveur ne répond pas",
    );
  });
});
