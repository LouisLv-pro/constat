// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useLectureFil } from "./useLectureFil";

/** La promesse que le SDK arme à chaque fil attaché. */
function lecture() {
  let finir = () => {};
  let echouer = () => {};
  const promesse = new Promise<void>((ok, ko) => {
    finir = ok;
    echouer = () => ko(new TypeError("Failed to fetch"));
  });
  return { promesse, finir, echouer };
}

const suivre = (promesse: Promise<void> | undefined) =>
  renderHook(({ de, recu }) => useLectureFil(de, recu), {
    initialProps: { de: promesse, recu: false },
  });

describe("useLectureFil", () => {
  it("dit la fin de la lecture, réussie ou non", async () => {
    const reussie = lecture();
    const { result } = suivre(reussie.promesse);
    expect(result.current).toBe("en-cours");
    await act(async () => reussie.finir());
    expect(result.current).toBe("lu");

    const ratee = lecture();
    const autre = suivre(ratee.promesse);
    await act(async () => ratee.echouer());
    expect(autre.result.current).toBe("echec");
  });

  // Bug attrapé : un fil relu garde le résultat de la lecture d'avant.
  it("repart de zéro à chaque lecture", async () => {
    const [ratee, reprise] = [lecture(), lecture()];
    const { result, rerender } = suivre(ratee.promesse);
    await act(async () => ratee.echouer());
    rerender({ de: reprise.promesse, recu: false });
    expect(result.current).toBe("en-cours");
    await act(async () => reprise.finir());
    expect(result.current).toBe("lu");
  });

  // Bug attrapé : après un premier message reçu, le modèle du fil reste inconnu, ou le redevient au
  // premier envoi en échec.
  it("un message reçu vaut lecture, et le reste", async () => {
    const ratee = lecture();
    const { result, rerender } = suivre(ratee.promesse);
    await act(async () => ratee.echouer());
    rerender({ de: ratee.promesse, recu: true });
    expect(result.current).toBe("lu");
    rerender({ de: ratee.promesse, recu: false });
    expect(result.current).toBe("lu");
  });
});
