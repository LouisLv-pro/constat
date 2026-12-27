import { useMemo } from "react";
import { Bar, BarChart, Cell, LabelList, XAxis, YAxis } from "recharts";
import { ChartTooltip } from "@/components/ui/chart";
import { SEUIL_COMPACT, decimalesDe, formaterValeur, uniteDe } from "../../format";
import {
  CARACTERE_GRADUATION,
  MAX_VALEURS_ECRITES,
  couleurCategorie,
  couleurSerie,
  domaineAvecZero,
  lignesGraphique,
  margeEtiquettesBarres,
  miseEnAvantPresente,
} from "../../graphiques";
import type { DonneesSeries, Echelle, Encodage } from "../../types";
import { etiquetteFinDeBarre, tickCategorieVertical } from "../etiquettes";
import { CadreGraphique, contenuInfobulle, useStatique } from "../rendu";
import { barreSignee } from "./Contributions";

/** Épaisseur maximale d'une barre (spec 87). */
const EPAISSEUR_MAX = 48;

/**
 * Barres horizontales d'une série : valeurs en bout de barre, la catégorie citée en avant.
 * `onCategorie` (édition, spec 89) : un clic sur une barre remonte sa catégorie.
 */
export function Barres({
  donnees,
  encodage,
  miseEnAvant,
  largeur,
  hauteur,
  echelle = null,
  onCategorie,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
  miseEnAvant: string | null;
  largeur: number;
  hauteur: number;
  echelle?: Echelle | null;
  onCategorie?: (categorie: string) => void;
}) {
  const statique = useStatique();
  const lignes = useMemo(() => lignesGraphique(donnees), [donnees]);
  const serie = donnees.series[0];
  const nom = serie?.nom ?? "";
  const unite = uniteDe(encodage, 0, nom);
  const cite = miseEnAvantPresente(donnees.categories, miseEnAvant);
  const largeurAxe = Math.min(200, Math.round(largeur * 0.26));
  const bande = hauteur / Math.max(1, donnees.categories.length);
  const epaisseur = Math.max(6, Math.min(EPAISSEUR_MAX, Math.round(bande * 0.62)));
  // Spec 87 : valeurs écrites tant qu'il y a 24 barres au plus.
  const avecValeurs =
    (serie?.valeurs ?? []).filter((v) => v !== null).length <= MAX_VALEURS_ECRITES;
  const decimales = decimalesDe(encodage, 0);
  const formater = (v: number | null) =>
    formaterValeur(v, unite, { compactDes: SEUIL_COMPACT, decimales });
  const colonneEtiquette = encodage.etiquette ?? null;
  const uniteEtiquette = colonneEtiquette ? encodage.unites[colonneEtiquette] : null;
  // Spec 86 : une étiquette peut être un montant (« 12,7 % (1,53 M €) ») : compacte, et avec les
  // décimales de sa colonne.
  const decimalesEtiquette = colonneEtiquette ? encodage.decimales?.[colonneEtiquette] : undefined;
  const etiquette = (index: number): string | null => {
    const valeur = donnees.etiquettes?.[index];
    if (valeur === undefined || valeur === null) return null;
    // Un ancien support (sans `decimales`) garde son étiquette d'avant, en entier.
    if (decimalesEtiquette === undefined) return formaterValeur(valeur, uniteEtiquette);
    return formaterValeur(valeur, uniteEtiquette, {
      compactDes: SEUIL_COMPACT,
      decimales: decimalesEtiquette,
    });
  };
  const texteEtiquette = (valeur: number | null, index: number): string => {
    const base = formater(valeur);
    const suffixe = etiquette(index);
    return suffixe ? `${base} (${suffixe})` : base;
  };

  // Les valeurs s'écrivent en bout de barre : la marge droite suit la plus longue.
  const margeDroite = avecValeurs
    ? margeEtiquettesBarres(
        (serie?.valeurs ?? []).map((valeur, index) => texteEtiquette(valeur, index)),
      )
    : 16;

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={{ s0: { label: nom } }}>
      {(dimensions) => (
        <BarChart
          {...dimensions}
          data={lignes}
          layout="vertical"
          margin={{ top: 0, right: margeDroite, bottom: 0, left: 0 }}
          accessibilityLayer={!statique}
        >
          <XAxis
            type="number"
            hide
            domain={
              typeof echelle?.min === "number" && typeof echelle?.max === "number"
                ? [echelle.min, echelle.max]
                : domaineAvecZero(serie?.valeurs ?? [])
            }
          />
          <YAxis
            type="category"
            dataKey="categorie"
            width={largeurAxe}
            axisLine={false}
            tickLine={false}
            interval={0}
            tick={tickCategorieVertical(Math.floor((largeurAxe - 12) / CARACTERE_GRADUATION), cite)}
          />
          {statique ? null : (
            <ChartTooltip
              isAnimationActive={false}
              cursor={{ fill: "var(--color-canvas-soft-2)" }}
              content={contenuInfobulle((v) => formaterValeur(v, unite))}
            />
          )}
          <Bar
            dataKey="s0"
            name={nom}
            barSize={epaisseur}
            shape={barreSignee}
            isAnimationActive={false}
            onClick={
              onCategorie
                ? (_barre, index) => {
                    const categorie = donnees.categories[index];
                    if (categorie !== undefined) onCategorie(categorie);
                  }
                : undefined
            }
          >
            {lignes.map((ligne) => (
              <Cell
                key={ligne.categorie}
                fill={couleurCategorie(ligne.categorie, cite, couleurSerie(0))}
                className={onCategorie ? "cursor-pointer" : undefined}
              />
            ))}
            {avecValeurs ? (
              <LabelList
                dataKey="s0"
                content={etiquetteFinDeBarre(
                  formater,
                  (i) => cite !== null && donnees.categories[i] === cite,
                  etiquette,
                )}
              />
            ) : null}
          </Bar>
        </BarChart>
      )}
    </CadreGraphique>
  );
}
