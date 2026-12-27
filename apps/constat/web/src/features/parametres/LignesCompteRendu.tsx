import { classes } from "@/lib/ui";
import type { LigneCompteRendu } from "./qualite";

/** Lignes d'un compte rendu : un test bloquant en échec est dit en toutes lettres. */
export function LignesCompteRendu({ lignes }: { lignes: LigneCompteRendu[] }) {
  return (
    <ul aria-label="Dérive et tests" className="grid gap-0.5">
      {lignes.map((ligne, rang) => (
        <li
          key={`${ligne.genre}-${rang}`}
          className={classes(
            "break-words",
            ligne.bloquantEnEchec ? "text-body-sm-strong text-error-deep" : "text-mute",
          )}
        >
          {ligne.genre === "derive" ? "Dérive : " : "Test : "}
          {ligne.bloquantEnEchec ? "test bloquant en échec, " : ""}
          {ligne.texte}
        </li>
      ))}
    </ul>
  );
}
