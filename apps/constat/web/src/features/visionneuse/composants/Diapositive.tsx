import { memo } from "react";
import type { Diapositive as TypeDiapositive } from "../types";
import {
  CadreDiapo,
  ChiffreHeros,
  Comparaison,
  Conclusion,
  Couverture,
  Intercalaire,
  Preuve,
  Recommandation,
  Sommaire,
  Synthese,
  type ContexteDiapo,
} from "./gabarits";
import { RenduStatique } from "./rendu";

/**
 * Une diapositive à sa taille logique (1280 × 720 px). `statique` : pellicule et export
 * (graphiques à taille fixe, sans infobulle).
 */
export const Diapositive = memo(function Diapositive({
  diapositive,
  contexte,
  variables,
  statique = false,
}: {
  diapositive: TypeDiapositive;
  contexte: ContexteDiapo;
  variables: Record<string, string>;
  statique?: boolean;
}) {
  return (
    <RenduStatique value={statique}>
      <CadreDiapo variables={variables}>
        {diapositive.gabarit === "couverture" ? (
          <Couverture diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "sommaire" ? (
          <Sommaire diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "intercalaire" ? (
          <Intercalaire diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "preuve" ? (
          <Preuve diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "synthese" ? (
          <Synthese diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "chiffre_heros" ? (
          <ChiffreHeros diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "comparaison" ? (
          <Comparaison diapositive={diapositive} contexte={contexte} />
        ) : diapositive.gabarit === "recommandation" ? (
          <Recommandation diapositive={diapositive} contexte={contexte} />
        ) : (
          <Conclusion diapositive={diapositive} contexte={contexte} />
        )}
      </CadreDiapo>
    </RenduStatique>
  );
});
