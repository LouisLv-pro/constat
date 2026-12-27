import { describe, expect, it } from "vitest";
import { lireValidation } from "./Validation";

describe("lireValidation", () => {
  it("lit la demande de mémorisation du middleware", () => {
    const validation = lireValidation({
      action_requests: [{ name: "memoriser", args: { note: "Chiffres en k€" } }],
      review_configs: [{ allowed_decisions: ["approve", "reject"] }],
    });

    expect(validation).toEqual({
      demandes: [{ nom: "memoriser", args: { note: "Chiffres en k€" }, description: undefined }],
      permises: ["approve", "reject"],
    });
  });

  it("ne propose que les décisions permises par toutes les demandes", () => {
    const validation = lireValidation({
      action_requests: [
        { name: "a", args: {} },
        { name: "b", args: {} },
      ],
      review_configs: [
        { allowed_decisions: ["approve", "reject"] },
        { allowed_decisions: ["approve"] },
      ],
    });

    expect(validation?.permises).toEqual(["approve"]);
  });

  it("refuse une valeur qui n'a pas la forme d'une validation", () => {
    expect(lireValidation("texte")).toBeNull();
    expect(lireValidation({ action_requests: [] })).toBeNull();
    expect(lireValidation({ action_requests: [{ args: {} }] })).toBeNull();
  });
});
