import { AIMessage, HumanMessage, ToolMessage } from "@langchain/core/messages";
import { describe, expect, it } from "vitest";
import { filPourRelais, messagesPourRelais } from "./relaisFil";

// Spec 54 : la charge envoyée à `preparer_relais` ne porte ni texte de l'assistant ni résultat
// d'outil ; seules les demandes, les appels `memoriser` et l'état de leur résultat partent.

describe("messagesPourRelais (spec 54)", () => {
  it("n'envoie aucun texte de l'assistant, même quand il accompagne un appel memoriser", () => {
    const sortie = messagesPourRelais([
      new HumanMessage("Quel est le CA par ville ?"),
      new AIMessage({
        content: "Paris est en tête avec 420 000.",
        tool_calls: [{ id: "c1", name: "memoriser", args: { note: "CA en euros" } }],
      }),
      new AIMessage("Voici le détail : 420 000, 310 000."),
    ]);
    expect(JSON.stringify(sortie)).not.toContain("420 000");
    expect(sortie).toEqual([
      { type: "human", content: "Quel est le CA par ville ?" },
      {
        type: "ai",
        content: "",
        tool_calls: [{ id: "c1", name: "memoriser", args: { note: "CA en euros" } }],
      },
    ]);
  });

  it("n'envoie que les appels memoriser : les autres outils sont écartés", () => {
    const sortie = messagesPourRelais([
      new AIMessage({
        content: "",
        tool_calls: [
          { id: "q", name: "interroger", args: { sql: "select 1" } },
          { id: "m", name: "memoriser", args: { note: "n" } },
        ],
      }),
    ]);
    expect(sortie).toHaveLength(1);
    expect(sortie[0]).toMatchObject({ tool_calls: [{ id: "m", name: "memoriser" }] });
  });

  it("garde l'état d'un résultat d'outil sans son contenu, pour qu'une note refusée soit exclue", () => {
    const sortie = messagesPourRelais([
      new ToolMessage({ content: "ligne,ca\nParis,420", tool_call_id: "q", status: "success" }),
      new ToolMessage({ content: "Refusé par l'utilisateur", tool_call_id: "m", status: "error" }),
      new ToolMessage({ content: "ok", tool_call_id: "n" }),
    ]);
    expect(sortie).toEqual([
      { type: "tool", content: "", tool_call_id: "q", status: "success" },
      { type: "tool", content: "", tool_call_id: "m", status: "error" },
      { type: "tool", content: "", tool_call_id: "n", status: "success" },
    ]);
  });

  it("reprend les demandes de l'utilisateur telles quelles, dans l'ordre", () => {
    const sortie = messagesPourRelais([
      new HumanMessage("première"),
      new AIMessage("réponse"),
      new HumanMessage("seconde"),
    ]);
    expect(sortie).toEqual([
      { type: "human", content: "première" },
      { type: "human", content: "seconde" },
    ]);
  });
});

describe("filPourRelais (spec 54)", () => {
  it("porte le titre, les analyses et les supports, avec des listes vides par défaut", () => {
    const vide = filPourRelais({ messages: [], valeurs: undefined, titre: "Bilan T3" });
    expect(vide).toEqual({ messages: [], analyses_du_fil: [], artefacts: [], titre: "Bilan T3" });
  });

  // Bug attrapé : une note annulée revient dans la conversation suivante, faute de savoir qu'elle
  // l'est ; ou le contenu d'un contrat part avec le relais.
  it("porte les enregistrements du fil, sans leur contenu (spec 92)", () => {
    const entree = {
      objet: "note" as const,
      nature: "ajout" as const,
      carte: false,
      avant: null,
      apres: { note: "Montants en k€" },
      cle: "- 2026-12-22 : Montants en k€",
      empreinte: "abc",
      libelle: "Montants en k€",
      etat: "fait" as const,
    };
    const fil = filPourRelais({
      messages: [],
      valeurs: { enregistrements: { c1: entree } },
      titre: "Bilan",
    });
    const { c1 } = fil.enregistrements as Record<string, Record<string, unknown>>;
    expect(c1).toMatchObject({ objet: "note", etat: "fait", carte: false, empreinte: "abc" });
    expect(c1).not.toHaveProperty("avant");
    expect(c1).not.toHaveProperty("apres");
  });
});
