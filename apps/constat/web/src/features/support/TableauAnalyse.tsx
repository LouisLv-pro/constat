import { useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";
import { LibellesAlternes } from "@/components/LibellesAlternes";
import { Button } from "@/components/ui/button";
import { classes } from "@/lib/ui";
import { normaliserTableau, tableauEnCsv, type LigneTableau } from "./preuves";

interface Props {
  lignes: LigneTableau[];
  colonnes?: string[];
  /** Libellé accessible du tableau. */
  legende?: string;
  /** Masque la barre d'action si le parent affiche son propre bouton « Copier en CSV ». */
  avecCopie?: boolean;
  /** Cellule prouvée (colonne par nom, ligne en base 1) : surlignée et toujours visible. */
  prouvee?: { colonne: string; ligne: number };
  /**
   * Repli à 6 lignes (spec 65, boîte de preuve et volet Preuves). Désactivé : toutes les lignes
   * dans un cadre de hauteur limitée, en-tête collant (« Voir le résultat » dans le fil).
   */
  replie?: boolean;
  /**
   * Avec `replie` désactivé : le cadre prend la hauteur que lui laisse son parent, une colonne flex,
   * au lieu d'une hauteur limitée (vignette d'un tableau de bord, spec 112).
   */
  remplit?: boolean;
}

/** Bouton « Copier en CSV » : le libellé passe à « Copié » un instant. */
export function BoutonCopierCsv({
  lignes,
  colonnes,
}: {
  lignes: LigneTableau[];
  colonnes?: string[];
}) {
  const [copie, setCopie] = useState(false);
  const minuteur = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(minuteur.current), []);

  function copier() {
    const csv = tableauEnCsv(lignes, colonnes);
    if (!csv) return;
    void navigator.clipboard
      .writeText(csv)
      .then(() => {
        setCopie(true);
        window.clearTimeout(minuteur.current);
        minuteur.current = window.setTimeout(() => setCopie(false), 1500);
      })
      .catch(() => undefined);
  }

  return (
    <Button type="button" variant="ghost" size="sm" disabled={lignes.length === 0} onClick={copier}>
      <LibellesAlternes
        actif={copie ? 1 : 0}
        etats={[
          { icone: <Copy aria-hidden />, libelle: "Copier en CSV" },
          { icone: <Check aria-hidden />, libelle: "Copié" },
        ]}
      />
    </Button>
  );
}

/** Au-delà de ce nombre de lignes, le tableau s'affiche replié (spec 65). */
const LIGNES_REPLIEES = 6;

const RE_NOMBRE = /^[-+−]?\d[\d\s.,]*%?$/;

/** Une colonne est numérique si toutes ses valeurs non vides sont des nombres. */
function colonnesNumeriques(lignes: string[][], largeur: number): boolean[] {
  return Array.from({ length: largeur }, (_, col) => {
    const valeurs = lignes.map((l) => (l[col] ?? "").trim()).filter(Boolean);
    return valeurs.length > 0 && valeurs.every((v) => RE_NOMBRE.test(v));
  });
}

/** Rangs (base 0) des lignes visibles : les 6 premières, ou 5 premières et la ligne prouvée. */
function rangsVisibles(total: number, deplie: boolean, rangProuve: number): number[] {
  const tous = Array.from({ length: total }, (_, i) => i);
  if (deplie || total <= LIGNES_REPLIEES) return tous;
  if (rangProuve < LIGNES_REPLIEES) return tous.slice(0, LIGNES_REPLIEES);
  return [...tous.slice(0, LIGNES_REPLIEES - 1), rangProuve];
}

/** Tableau d'une analyse (utilisé dans l'onglet Preuves et dans « Voir le résultat »). */
export function TableauAnalyse({
  lignes,
  colonnes,
  legende,
  avecCopie = true,
  prouvee,
  replie = true,
  remplit = false,
}: Props) {
  const tableau = useMemo(() => normaliserTableau(lignes, colonnes), [lignes, colonnes]);
  const numeriques = useMemo(
    () => colonnesNumeriques(tableau.lignes, tableau.colonnes.length),
    [tableau],
  );
  const [deplie, setDeplie] = useState(false);
  const celluleProuvee = useRef<HTMLTableCellElement>(null);
  const cadre = useRef<HTMLDivElement>(null);

  const colonneProuvee = prouvee ? tableau.colonnes.indexOf(prouvee.colonne) : -1;
  const rangProuve =
    prouvee && colonneProuvee !== -1 && prouvee.ligne >= 1 && prouvee.ligne <= tableau.lignes.length
      ? prouvee.ligne - 1
      : -1;

  // La cellule prouvée est amenée dans la vue en ne faisant défiler que le cadre du tableau, de
  // côté : jamais un ancêtre (la boîte de preuve garderait sinon son titre hors de la vue).
  useEffect(() => {
    const cellule = celluleProuvee.current;
    const conteneur = cadre.current;
    if (rangProuve === -1 || !cellule || !conteneur) return;
    const c = conteneur.getBoundingClientRect();
    const r = cellule.getBoundingClientRect();
    if (r.right > c.right) conteneur.scrollLeft += r.right - c.right;
    else if (r.left < c.left) conteneur.scrollLeft -= c.left - r.left;
  }, [rangProuve, colonneProuvee]);

  if (tableau.colonnes.length === 0 || tableau.lignes.length === 0) {
    return <p className="text-body-sm text-mute">Aucune ligne.</p>;
  }

  const visibles = rangsVisibles(tableau.lignes.length, deplie || !replie, rangProuve);

  return (
    <div className={remplit ? "flex min-h-0 flex-col" : "grid gap-1.5 *:min-w-0"}>
      {avecCopie ? (
        <div className="flex items-center justify-between gap-2">
          <span className="text-caption text-mute">
            {tableau.lignes.length} {tableau.lignes.length === 1 ? "ligne" : "lignes"}
          </span>
          <BoutonCopierCsv lignes={lignes} colonnes={colonnes} />
        </div>
      ) : null}
      {/* `relative` : la légende `sr-only` (absolue) est rognée avec le cadre (spec 64). */}
      <div
        ref={cadre}
        className={classes(
          "relative overscroll-x-contain rounded-sm border border-hairline bg-canvas",
          replie
            ? "overflow-x-auto"
            : remplit
              ? "min-h-0 overflow-auto overscroll-contain"
              : "max-h-72 overflow-auto",
        )}
      >
        <table className="w-full border-collapse text-left">
          {legende ? <caption className="sr-only">{legende}</caption> : null}
          <thead className={classes("bg-canvas-soft", !replie && "sticky top-0")}>
            <tr>
              {tableau.colonnes.map((colonne, col) => (
                <th
                  key={colonne}
                  scope="col"
                  className={classes(
                    "border-b border-hairline px-2.5 py-1.5 font-mono text-caption-mono whitespace-nowrap text-mute",
                    numeriques[col] && "text-right",
                  )}
                >
                  {colonne}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visibles.map((rang) => {
              const ligne = tableau.lignes[rang] ?? [];
              const ligneProuvee = rang === rangProuve;
              return (
                <tr
                  key={rang}
                  data-prouvee={ligneProuvee ? "true" : undefined}
                  className={classes(
                    "border-b border-hairline last:border-b-0",
                    ligneProuvee && "bg-link-bg-soft/50",
                  )}
                >
                  {ligne.map((cellule, col) => {
                    const prouveeIci = ligneProuvee && col === colonneProuvee;
                    return (
                      <td
                        key={col}
                        ref={prouveeIci ? celluleProuvee : undefined}
                        data-prouvee={prouveeIci ? "true" : undefined}
                        className={classes(
                          "px-2.5 py-1.5 text-body-sm whitespace-nowrap text-ink tabular-nums",
                          numeriques[col] && "text-right",
                          prouveeIci &&
                            "bg-link-bg-soft font-medium text-link-deep shadow-[inset_0_0_0_1px_var(--color-link)]",
                        )}
                      >
                        {cellule}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {visibles.length < tableau.lignes.length ? (
        <div>
          <Button type="button" variant="ghost" size="sm" onClick={() => setDeplie(true)}>
            Voir les {tableau.lignes.length} lignes
          </Button>
        </div>
      ) : null}
    </div>
  );
}
