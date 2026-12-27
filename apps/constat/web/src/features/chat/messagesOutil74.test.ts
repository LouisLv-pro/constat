import { describe, expect, it } from "vitest";
import { etapeDeAppel, messagesOutilDuFil } from "./etapes";

// Spec 74, relecture croisée : le flux du SDK reconstruit le message d'outil sans `artifact` ; les
// avertissements classés se lisent dans la clé d'état `avertissements_outils` (par id d'appel).

const RESERVE = {
  code: "JOINTURE_DEMULTIPLIE",
  classe: "demontre" as const,
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure répète des lignes",
};
const appel = { callId: "c1", name: "interroger", status: "finished", output: "Résultat." };

describe("messagesOutilDuFil", () => {
  // Bug attrapé : seule `artifact` est lue ; le message du flux n'en a pas, l'étape se replie.
  it("lit la clé d'état quand le message du flux n'a pas d'artifact", () => {
    const flux = [{ type: "tool", tool_call_id: "c1" }];

    const messages = messagesOutilDuFil(flux, { c1: [RESERVE] });

    expect(etapeDeAppel(appel, messages.get("c1")).avertissements).toEqual([RESERVE]);
  });

  // Bug attrapé : un fil rechargé (sans la clé) perd les avertissements que `artifact` portait.
  it("garde artifact en repli sans clé d'état", () => {
    const fil = [{ type: "tool", tool_call_id: "c1", artifact: { avertissements: [RESERVE] } }];

    const messages = messagesOutilDuFil(fil, undefined);

    expect(etapeDeAppel(appel, messages.get("c1")).avertissements).toEqual([RESERVE]);
  });
});
