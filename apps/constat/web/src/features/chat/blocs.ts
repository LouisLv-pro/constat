// Spec 09, « Markdown par blocs » : découpe un message aux lignes vides, hors des blocs de code.

interface Cloture {
  caractere: string;
  longueur: number;
}

const RE_CLOTURE = /^ {0,3}(`{3,}|~{3,})(.*)$/;

/**
 * Une clôture ouvrante ne se ferme que par la même sorte de clôture, au moins aussi longue, sans
 * texte après elle. Une clôture non fermée (message en cours de flux) tient jusqu'à la fin.
 */
export function decouperBlocs(texte: string): string[] {
  const blocs: string[] = [];
  let courant: string[] = [];
  let cloture: Cloture | null = null;

  const finir = () => {
    if (courant.length > 0) blocs.push(courant.join("\n"));
    courant = [];
  };

  for (const ligne of texte.split("\n")) {
    const trouvee = RE_CLOTURE.exec(ligne);
    if (cloture) {
      courant.push(ligne);
      if (
        trouvee?.[1] &&
        trouvee[1].startsWith(cloture.caractere) &&
        trouvee[1].length >= cloture.longueur &&
        (trouvee[2] ?? "").trim() === ""
      ) {
        cloture = null;
      }
      continue;
    }
    if (ligne.trim() === "") {
      finir();
      continue;
    }
    courant.push(ligne);
    if (trouvee?.[1]) {
      cloture = { caractere: trouvee[1].charAt(0), longueur: trouvee[1].length };
    }
  }
  finir();
  return blocs;
}
