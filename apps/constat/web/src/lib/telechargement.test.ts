import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DELAI_REVOCATION_MS, telechargerBlob } from "./telechargement";

describe("téléchargement d'un fichier", () => {
  const lien = { href: "", download: "", click: vi.fn() };
  const revoquer = vi.fn();

  beforeEach(() => {
    vi.useFakeTimers();
    lien.click.mockClear();
    revoquer.mockClear();
    vi.stubGlobal("window", { setTimeout: globalThis.setTimeout });
    vi.stubGlobal("document", { createElement: () => lien });
    vi.stubGlobal("URL", { createObjectURL: () => "blob:test", revokeObjectURL: revoquer });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("clique d'abord, et ne libère l'adresse qu'après le délai", () => {
    telechargerBlob(new Blob(["x"]), "export.zip");

    expect(lien.href).toBe("blob:test");
    expect(lien.download).toBe("export.zip");
    expect(lien.click).toHaveBeenCalledOnce();
    expect(revoquer).not.toHaveBeenCalled();

    vi.advanceTimersByTime(DELAI_REVOCATION_MS);
    expect(revoquer).toHaveBeenCalledWith("blob:test");
  });
});
