// La conversation ouverte dans cet onglet, pour la rouvrir après un rechargement. Dans le stockage de
// l'onglet, pas du poste : une nouvelle fenêtre s'ouvre, comme avant, sur une nouvelle conversation.

const CLE = "constat:fil-ouvert:v1";

export function lireFilOuvert(projet: string): string | null {
  try {
    const lu: unknown = JSON.parse(globalThis.sessionStorage.getItem(CLE) ?? "null");
    if (typeof lu !== "object" || lu === null) return null;
    const { projet: garde, fil } = lu as { projet?: unknown; fil?: unknown };
    return garde === projet && typeof fil === "string" && fil !== "" ? fil : null;
  } catch {
    return null;
  }
}

export function retenirFilOuvert(projet: string | null, fil: string | null): void {
  try {
    if (projet === null || fil === null) globalThis.sessionStorage.removeItem(CLE);
    else globalThis.sessionStorage.setItem(CLE, JSON.stringify({ projet, fil }));
  } catch {
    // Stockage indisponible : le rechargement repart d'une nouvelle conversation.
  }
}
