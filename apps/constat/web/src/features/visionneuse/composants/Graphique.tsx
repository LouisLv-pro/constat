import { decimalesRealiseObjectif, uniteCommune, uniteDe } from "../format";
import { couleurSerie } from "../graphiques";
import { GEOMETRIE } from "../miseEnPage";
import type { Echelle, Graphique as TypeGraphique, Polarite } from "../types";
import { Aire } from "./compositions/Aire";
import { Anneau } from "./compositions/Anneau";
import { Barres } from "./compositions/Barres";
import { BarresCourbe, LegendeBarresCourbe } from "./compositions/BarresCourbe";
import { Cascade } from "./compositions/Cascade";
import { CarteChaleur } from "./compositions/CarteChaleur";
import { BarresEmpilees, BarresGroupees } from "./compositions/Colonnes";
import { Contributions } from "./compositions/Contributions";
import { Courbe } from "./compositions/Courbe";
import { Intervalles } from "./compositions/Intervalles";
import { KpiTendance } from "./compositions/KpiTendance";
import { Nuage } from "./compositions/Nuage";
import { Pente } from "./compositions/Pente";
import { PetitsMultiples } from "./compositions/PetitsMultiples";
import { LegendeRealiseObjectif, RealiseObjectif } from "./compositions/RealiseObjectif";
import { Tableau } from "./compositions/Tableau";
import { ChiffreCle, RangeeKpi } from "./compositions/Tuiles";
import { use } from "react";
import { ContexteEdition, Legende, TexteCoupe, useStatique } from "./rendu";

/**
 * Un graphique d'une preuve, dans une zone de taille fixe. Les compositions à séries ont une
 * ligne de tête (mesure, unité, légende quand il y a plusieurs séries) ; tuiles et tableau
 * prennent toute la zone.
 */
export function Graphique({
  graphique,
  mesure,
  titre: titreImpose,
  polarite,
  largeur,
  hauteur,
  echelle = null,
  legendeAnneau,
  hauteurCaseMax,
}: {
  graphique: TypeGraphique;
  mesure: string | null;
  /** En-tête décidé par la diapositive (deux graphiques) ; absent : mesure ou série unique. */
  titre?: string | null;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
  /** Spec 78 : bornes communes d'une comparaison, décidées par Python. */
  echelle?: Echelle | null;
  /** Spec 112 : dans une vignette étroite, largeur gardée à la légende d'un anneau. */
  legendeAnneau?: number;
  /** Spec 112 : dans une vignette haute, les cases d'une carte de chaleur grandissent jusque-là. */
  hauteurCaseMax?: number;
}) {
  const style = { width: largeur, height: hauteur };
  // Spec 89 : en édition seulement (jamais en statique), un clic sur une barre ou une part la met
  // en avant ; le parent en fait le changement.
  const edition = use(ContexteEdition);
  const statique = useStatique();
  const surMiseEnAvant = edition?.onMiseEnAvant;
  const onCategorie =
    surMiseEnAvant && !statique
      ? (categorie: string) => surMiseEnAvant(graphique.chemin, categorie)
      : undefined;
  switch (graphique.composition) {
    case "chiffre_cle":
      return (
        <div style={style}>
          <ChiffreCle tuile={graphique.donnees} encodage={graphique.encodage} />
        </div>
      );
    case "rangee_kpi":
      return (
        <div style={style}>
          <RangeeKpi tuiles={graphique.donnees} encodage={graphique.encodage} />
        </div>
      );
    case "tableau":
      return (
        <div style={style}>
          <Tableau donnees={graphique.donnees} hauteur={hauteur} />
        </div>
      );
    case "kpi_tendance":
      return (
        <div style={style}>
          <KpiTendance
            donnees={graphique.donnees}
            encodage={graphique.encodage}
            polarite={polarite}
            largeur={largeur}
            hauteur={hauteur}
          />
        </div>
      );
    case "anneau":
      return (
        <div style={style}>
          <Anneau
            donnees={graphique.donnees}
            encodage={graphique.encodage}
            miseEnAvant={graphique.mise_en_avant}
            largeur={largeur}
            hauteur={hauteur}
            legende={legendeAnneau}
            onCategorie={onCategorie}
          />
        </div>
      );
    case "pente":
    case "carte_chaleur":
    case "petits_multiples":
    case "nuage":
    case "intervalles":
      return (
        <GraphiqueCroise
          graphique={graphique}
          titre={titreImpose !== undefined ? titreImpose : mesure}
          largeur={largeur}
          hauteur={hauteur}
          hauteurCaseMax={hauteurCaseMax}
          echelle={echelle}
        />
      );
    case "cascade":
    case "realise_objectif":
      return (
        <GraphiqueSansSeries
          graphique={graphique}
          titre={titreImpose !== undefined ? titreImpose : mesure}
          polarite={polarite}
          largeur={largeur}
          hauteur={hauteur}
        />
      );
    default:
      break;
  }

  const { donnees, encodage } = graphique;
  const noms = donnees.series.map((s) => s.nom);
  const unite = uniteCommune(encodage, noms);
  const titre =
    titreImpose !== undefined
      ? titreImpose
      : (mesure ?? (noms.length === 1 ? (noms[0] ?? null) : null));
  const hauteurDessin = hauteur - GEOMETRIE.legende - GEOMETRIE.ecartLegende;
  const proprietes = {
    donnees,
    encodage,
    miseEnAvant: graphique.mise_en_avant,
    largeur,
    hauteur: hauteurDessin,
  };
  // Seule une courbe (droite ou en escalier) dessine des étiquettes directes à la place de la légende.
  const enCourbe = graphique.composition === "courbe" || graphique.composition === "escalier";
  const directes = enCourbe && graphique.etiquettes === "directes";

  return (
    <div className="flex flex-col" style={{ ...style, gap: GEOMETRIE.ecartLegende }}>
      <div className="flex h-6 min-w-0 items-center justify-between gap-6">
        <p className="flex max-w-1/2 min-w-0 shrink-0 items-baseline gap-1.5 text-slide-axis">
          {titre ? (
            <TexteCoupe as="span" texte={titre} lignes={1} className="font-medium text-ink" />
          ) : null}
          {unite ? <span className="shrink-0 text-body">en {unite}</span> : null}
        </p>
        {graphique.composition === "barres_courbe" ? (
          <LegendeBarresCourbe donnees={donnees} encodage={encodage} />
        ) : noms.length > 1 && graphique.composition !== "contributions" && !directes ? (
          <Legende series={noms.map((nom, i) => ({ nom, couleur: couleurSerie(i) }))} />
        ) : null}
      </div>
      {graphique.composition === "barres_courbe" ? (
        <BarresCourbe
          donnees={donnees}
          encodage={encodage}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      ) : graphique.composition === "barres" || graphique.composition === "barres_classees" ? (
        <Barres {...proprietes} echelle={echelle} onCategorie={onCategorie} />
      ) : graphique.composition === "barres_groupees" ? (
        <BarresGroupees {...proprietes} echelle={echelle} />
      ) : graphique.composition === "barres_empilees" ? (
        <BarresEmpilees {...proprietes} echelle={echelle} />
      ) : enCourbe ? (
        <Courbe
          {...proprietes}
          echelle={echelle}
          etiquettes={graphique.etiquettes}
          marches={graphique.composition === "escalier"}
        />
      ) : graphique.composition === "aire" ? (
        <Aire {...proprietes} echelle={echelle} />
      ) : (
        <Contributions
          donnees={donnees}
          encodage={encodage}
          polarite={polarite}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      )}
    </div>
  );
}

/**
 * `pente`, `carte_chaleur`, `petits_multiples` et `nuage` (spec 77), `intervalles` (spec 113) : leurs
 * données n'ont pas de `series`. La ligne de tête porte la mesure et son unité (le nuage écrit les
 * siennes sur ses axes) ; sans mesure donnée, les intervalles nomment leur estimation.
 */
function GraphiqueCroise({
  graphique,
  titre: titreDonne,
  largeur,
  hauteur,
  hauteurCaseMax,
  echelle,
}: {
  graphique: Extract<
    TypeGraphique,
    { composition: "pente" | "carte_chaleur" | "petits_multiples" | "nuage" | "intervalles" }
  >;
  titre: string | null;
  largeur: number;
  hauteur: number;
  hauteurCaseMax?: number;
  echelle: Echelle | null;
}) {
  const { composition, encodage } = graphique;
  const unite = composition === "nuage" ? null : uniteDe(encodage, 0);
  const estimation = encodage.valeurs[0] ?? "";
  const titre =
    titreDonne ??
    (composition === "intervalles" ? (encodage.libelles?.[estimation] ?? estimation) : null);
  const hauteurDessin = hauteur - GEOMETRIE.legende - GEOMETRIE.ecartLegende;
  return (
    <div
      className="flex flex-col"
      style={{ width: largeur, height: hauteur, gap: GEOMETRIE.ecartLegende }}
    >
      <div className="flex h-6 min-w-0 items-center justify-between gap-6">
        <p className="flex max-w-1/2 min-w-0 shrink-0 items-baseline gap-1.5 text-slide-axis">
          {titre ? (
            <TexteCoupe as="span" texte={titre} lignes={1} className="font-medium text-ink" />
          ) : null}
          {unite ? <span className="shrink-0 text-body">en {unite}</span> : null}
        </p>
      </div>
      {graphique.composition === "pente" ? (
        <Pente
          donnees={graphique.donnees}
          encodage={graphique.encodage}
          miseEnAvant={graphique.mise_en_avant}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      ) : graphique.composition === "carte_chaleur" ? (
        <CarteChaleur
          donnees={graphique.donnees}
          encodage={graphique.encodage}
          largeur={largeur}
          hauteur={hauteurDessin}
          hauteurCaseMax={hauteurCaseMax}
        />
      ) : graphique.composition === "petits_multiples" ? (
        <PetitsMultiples
          donnees={graphique.donnees}
          encodage={graphique.encodage}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      ) : graphique.composition === "intervalles" ? (
        <Intervalles
          donnees={graphique.donnees}
          encodage={graphique.encodage}
          largeur={largeur}
          hauteur={hauteurDessin}
          echelle={echelle}
        />
      ) : (
        <Nuage
          donnees={graphique.donnees}
          encodage={graphique.encodage}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      )}
    </div>
  );
}

/**
 * `cascade` et `realise_objectif` : la ligne de tête porte la mesure et l'unité de la première
 * colonne de valeurs (`encodage.valeurs[0]`), et la légende du réalisé.
 */
function GraphiqueSansSeries({
  graphique,
  titre,
  polarite,
  largeur,
  hauteur,
}: {
  graphique: Extract<TypeGraphique, { composition: "cascade" | "realise_objectif" }>;
  titre: string | null;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
}) {
  const unite = uniteDe(graphique.encodage, 0);
  const hauteurDessin = hauteur - GEOMETRIE.legende - GEOMETRIE.ecartLegende;
  return (
    <div
      className="flex flex-col"
      style={{ width: largeur, height: hauteur, gap: GEOMETRIE.ecartLegende }}
    >
      <div className="flex h-6 min-w-0 items-center justify-between gap-6">
        <p className="flex max-w-1/2 min-w-0 shrink-0 items-baseline gap-1.5 text-slide-axis">
          {titre ? (
            <TexteCoupe as="span" texte={titre} lignes={1} className="font-medium text-ink" />
          ) : null}
          {unite ? <span className="shrink-0 text-body">en {unite}</span> : null}
        </p>
        {graphique.composition === "realise_objectif" ? (
          <LegendeRealiseObjectif polarite={polarite} />
        ) : null}
      </div>
      {graphique.composition === "cascade" ? (
        <Cascade
          donnees={graphique.donnees}
          unite={unite}
          polarite={polarite}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      ) : (
        <RealiseObjectif
          donnees={graphique.donnees}
          unite={unite}
          decimales={decimalesRealiseObjectif(graphique.encodage)}
          polarite={polarite}
          largeur={largeur}
          hauteur={hauteurDessin}
        />
      )}
    </div>
  );
}
