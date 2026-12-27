// Gabarits de diapositive : couverture, sommaire, intercalaire, preuve (un ou deux graphiques :
// la comparaison), conclusion. Chaque diapositive est mise en page à 1280 × 720 px logiques.

import type { CSSProperties, ReactNode } from "react";
import { cn } from "../classes";
import {
  flecheEcart,
  formaterValeur,
  libelleCategorie,
  optionsFormat,
  texteEcart,
  texteEvolution,
} from "../format";
import { couleurSens, entetesGraphiques, nomsDesSeries } from "../graphiques";
import {
  GEOMETRIE,
  HAUTEUR_CORPS,
  HAUTEUR_DIAPO,
  LARGEUR_DIAPO,
  LARGEUR_UTILE,
  ZONES_PAR_DISPOSITION,
  bandeBas,
  hauteurCorps,
  hauteurEntete,
  zonesPreuve,
} from "../miseEnPage";
import { numeroDeSection } from "../navigation";
import {
  CHEMIN_SOUS_TITRE,
  CHEMIN_TITRE,
  cheminAction,
  cheminPoint,
  cheminTextePreuve,
  cheminTitreIntercalaire,
  cheminTitreSection,
} from "../textes";
import type {
  DiapositiveChiffreHeros,
  DiapositiveCouverture,
  DiapositiveComparaison,
  DiapositiveConclusion,
  DiapositiveIntercalaire,
  DiapositivePreuve,
  DiapositiveRecommandation,
  DiapositiveSommaire,
  DiapositiveSynthese,
  EcartEncadres,
  Encadre,
  Support,
} from "../types";
import { Graphique } from "./Graphique";
import { TexteCoupe } from "./rendu";

const G = GEOMETRIE;

/** Contexte commun d'une diapositive : support, logo, position, section. */
export interface ContexteDiapo {
  support: Support;
  logo: string | null;
  numero: number;
  total: number;
  section: string | null;
}

/** Cadre d'une diapositive : taille logique fixe, couleurs et polices du support. */
export function CadreDiapo({
  variables,
  className,
  children,
}: {
  variables: Record<string, string>;
  className?: string;
  children: ReactNode;
}) {
  const style = { ...variables, width: LARGEUR_DIAPO, height: HAUTEUR_DIAPO } as CSSProperties;
  return (
    <div
      data-diapo
      className={cn(
        // Spec 87 : la taille de base d'une diapositive est celle de son texte courant (20 px).
        "relative overflow-hidden bg-canvas text-left font-sans text-slide-body text-ink antialiased",
        className,
      )}
      style={style}
    >
      {children}
    </div>
  );
}

export function Logo({ logo, className }: { logo: string; className?: string }) {
  return <img src={logo} alt="" className={cn("object-contain object-left", className)} />;
}

/** Pied : logo et titre du support à gauche, section au centre, numéro à droite. */
function Pied({ contexte }: { contexte: ContexteDiapo }) {
  return (
    <footer
      className="absolute inset-x-16 flex items-center justify-between gap-8 text-slide-footer text-body"
      style={{ bottom: G.margeBas, height: G.pied }}
    >
      <div className="flex min-w-0 items-center gap-3">
        {contexte.logo ? <Logo logo={contexte.logo} className="h-5 max-w-28" /> : null}
        <TexteCoupe as="span" texte={contexte.support.titre} lignes={1} className="max-w-md" />
        {contexte.section ? (
          <>
            <span aria-hidden className="h-3 w-px shrink-0 bg-hairline" />
            <TexteCoupe as="span" texte={contexte.section} lignes={1} className="max-w-xs" />
          </>
        ) : null}
      </div>
      <span className="shrink-0 tabular-nums">
        {contexte.numero} / {contexte.total}
      </span>
    </footer>
  );
}

/**
 * Couverture (spec 88) : fond et encre du support, bande de la primaire au bord gauche, logo de
 * 40 px posé sans pastille (pastille seulement quand Python l'a décidé), période des données.
 */
export function Couverture({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveCouverture;
  contexte: ContexteDiapo;
}) {
  const { support, logo } = contexte;
  const periode = typeof diapositive.periode === "string" ? diapositive.periode.trim() : "";
  const image = logo ? <Logo logo={logo} className="h-10 max-w-60" /> : null;
  return (
    <div className="relative flex h-full flex-col justify-between bg-canvas pt-14 pr-16 pb-12 pl-20 text-ink">
      <span aria-hidden className="absolute inset-y-0 left-0 w-3 bg-primary" />
      <div className="flex h-14 items-center">
        {image && diapositive.pastille === true ? (
          <span
            data-pastille
            className="inline-flex h-14 items-center rounded-md px-4"
            style={{ background: "var(--couverture-pastille)" }}
          >
            {image}
          </span>
        ) : (
          image
        )}
      </div>
      <div className="flex max-w-5xl flex-col gap-6">
        <TexteCoupe
          as="h1"
          texte={support.titre}
          chemin={CHEMIN_TITRE}
          lignes={3}
          className="font-heading text-figure-lg text-balance"
        />
        {support.sous_titre ? (
          <TexteCoupe
            texte={support.sous_titre}
            chemin={CHEMIN_SOUS_TITRE}
            lignes={2}
            className="max-w-3xl text-display-sm font-normal text-body"
          />
        ) : null}
      </div>
      <div className="flex h-7 items-center justify-between gap-8 text-slide-subtitle text-body">
        <span className="truncate">{support.marque?.nom ?? ""}</span>
        {periode ? <span className="shrink-0 tabular-nums">{periode}</span> : null}
      </div>
    </div>
  );
}

export function Sommaire({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveSommaire;
  contexte: ContexteDiapo;
}) {
  const deuxColonnes = diapositive.sections.length > 5;
  return (
    <>
      <div className="flex h-full flex-col px-16 pt-14">
        <h2 className="font-heading text-slide-title">Sommaire</h2>
        <ol
          className={cn(
            "mt-10 grid gap-x-12",
            deuxColonnes ? "grid-cols-2" : "max-w-3xl grid-cols-1",
          )}
        >
          {diapositive.sections.map((section, i) => (
            <li
              key={`${i}-${section}`}
              className="flex items-baseline gap-6 border-t border-hairline py-4"
            >
              <span className="w-8 shrink-0 font-heading text-display-md text-primary tabular-nums">
                {i + 1}
              </span>
              <TexteCoupe
                texte={section}
                chemin={cheminTitreSection(i)}
                lignes={2}
                className="font-heading text-display-md"
              />
            </li>
          ))}
        </ol>
      </div>
      <Pied contexte={contexte} />
    </>
  );
}

export function Intercalaire({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveIntercalaire;
  contexte: ContexteDiapo;
}) {
  const numero = numeroDeSection(diapositive.chemin);
  return (
    <>
      <div className="flex h-full flex-col justify-center px-16 pb-16">
        <div className="flex max-w-5xl items-baseline gap-10">
          {numero === null ? null : (
            <span className="shrink-0 font-heading text-figure-xl text-primary">{numero}</span>
          )}
          <TexteCoupe
            as="h2"
            texte={diapositive.titre}
            chemin={cheminTitreIntercalaire(diapositive.chemin)}
            lignes={3}
            className="font-heading text-figure-lg text-balance"
          />
        </div>
      </div>
      <Pied contexte={{ ...contexte, section: null }} />
    </>
  );
}

export function BlocEncadre({ encadre }: { encadre: Encadre }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 border-t border-hairline pt-3">
      <span className="font-heading text-figure-lg tabular-nums text-ink">
        {formaterValeur(encadre.valeur, encadre.unite ?? null, optionsFormat(encadre.format))}
      </span>
      {encadre.libelle ? (
        <TexteCoupe
          as="span"
          texte={encadre.libelle}
          lignes={2}
          className="text-slide-axis text-body"
        />
      ) : null}
    </div>
  );
}

export function AnnotationEcart({ ecart }: { ecart?: EcartEncadres }) {
  if (!ecart || ecart.valeur === null) return null;
  const fleche = flecheEcart(ecart.valeur);
  return (
    <p className="text-slide-axis text-body tabular-nums">
      Écart : {fleche ? <span aria-hidden>{fleche} </span> : null}
      {texteEcart(ecart.valeur, ecart.unite ?? null)}
    </p>
  );
}

interface DiapositiveTextee {
  chemin: string;
  titre: string;
  sous_titre?: string | null;
  commentaire?: string | null;
}

/**
 * En-tête d'une diapositive de contenu (spec 87) : titre sur deux lignes de 48 px, sous-titre
 * dessous s'il y en a un. Sa hauteur suit la présence du sous-titre (96 ou 128 px).
 */
function EnteteDiapo({
  chemin,
  titre,
  sousTitre,
}: {
  chemin: string;
  titre: string;
  sousTitre?: string | null;
}) {
  return (
    <header
      className="flex shrink-0 flex-col gap-1"
      style={{ height: hauteurEntete(Boolean(sousTitre)) }}
    >
      <TexteCoupe
        as="h2"
        texte={titre}
        chemin={cheminTextePreuve(chemin, "titre")}
        lignes={2}
        className="font-heading text-slide-title text-pretty text-ink"
      />
      {sousTitre ? (
        <TexteCoupe
          texte={sousTitre}
          chemin={cheminTextePreuve(chemin, "sous_titre")}
          lignes={1}
          className="text-slide-subtitle text-body"
        />
      ) : null}
    </header>
  );
}

/**
 * Cadre d'une diapositive narrative : en-tête, puis la zone de contenu, de la hauteur du corps.
 * `centre` : héros et synthèse y sont centrés verticalement (spec 87). Le commentaire ouvre la
 * zone de contenu.
 */
function CadreNarratif({
  diapositive,
  contexte,
  centre,
  children,
}: {
  diapositive: DiapositiveTextee;
  contexte: ContexteDiapo;
  centre: boolean;
  children: ReactNode;
}) {
  return (
    <>
      <div className="absolute inset-x-16 flex flex-col" style={{ top: G.margeHaut }}>
        <EnteteDiapo
          chemin={diapositive.chemin}
          titre={diapositive.titre}
          sousTitre={diapositive.sous_titre}
        />
        <div
          className={cn("flex flex-col gap-8 overflow-hidden", centre && "justify-center-safe")}
          style={{
            marginTop: G.ecartEntete,
            height: hauteurCorps(Boolean(diapositive.sous_titre)),
          }}
        >
          {diapositive.commentaire ? (
            <TexteCoupe
              texte={diapositive.commentaire}
              chemin={cheminTextePreuve(diapositive.chemin, "commentaire")}
              lignes={2}
              className="max-w-5xl text-slide-body text-body"
            />
          ) : null}
          {children}
        </div>
      </div>
      <Pied contexte={contexte} />
    </>
  );
}

/** Spec 78 : synthèse, une rangée de chiffres clés et ses messages, centrés dans le corps. */
export function Synthese({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveSynthese;
  contexte: ContexteDiapo;
}) {
  const encadres = diapositive.encadres ?? [];
  const points = diapositive.points ?? [];
  return (
    <CadreNarratif diapositive={diapositive} contexte={contexte} centre>
      <div
        className="grid gap-x-12 gap-y-4"
        style={{ gridTemplateColumns: `repeat(${Math.max(1, encadres.length)}, minmax(0, 1fr))` }}
      >
        {encadres.map((encadre, i) => (
          <BlocEncadre key={`${i}-${encadre.colonne}`} encadre={encadre} />
        ))}
      </div>
      <AnnotationEcart ecart={diapositive.ecart_encadres} />
      {points.length > 0 ? (
        <ul className="grid max-w-5xl gap-3">
          {points.map((point, i) => (
            <li
              key={`${i}-${point}`}
              className="flex items-baseline gap-4 text-slide-body text-body"
            >
              <span aria-hidden className="size-2 shrink-0 -translate-y-1 rounded-full bg-link" />
              <TexteCoupe
                texte={point}
                chemin={cheminPoint(diapositive.chemin, i)}
                lignes={2}
                className="text-slide-body text-body"
              />
            </li>
          ))}
        </ul>
      ) : null}
    </CadreNarratif>
  );
}

/** Le chiffre héros, sa période et sa variation (diapositive et compte rendu). */
export function FigureHeros({ diapositive }: { diapositive: DiapositiveChiffreHeros }) {
  const heros = diapositive.heros ?? {
    valeur: null,
    periode: null,
    ecart: null,
    evolution_pct: null,
  };
  const unite = heros.unite ?? null;
  const fleche = flecheEcart(heros.ecart);
  return (
    <div className="flex items-end gap-12">
      <span className="font-heading text-figure-xl text-ink tabular-nums">
        {formaterValeur(heros.valeur, unite, optionsFormat(heros.format))}
      </span>
      <div className="flex flex-col gap-2 pb-3">
        {heros.periode ? (
          <span className="text-slide-subtitle text-body">{libelleCategorie(heros.periode)}</span>
        ) : null}
        <span
          className="text-display-sm font-medium tabular-nums"
          style={{ color: couleurSens(heros.ecart, diapositive.polarite) }}
        >
          {fleche ? <span aria-hidden>{fleche} </span> : null}
          {texteEvolution(heros.evolution_pct)}
        </span>
        {heros.ecart !== null ? (
          <span className="text-slide-axis text-body tabular-nums">
            {texteEcart(heros.ecart, unite)}
          </span>
        ) : null}
      </div>
    </div>
  );
}

/** Spec 78 : chiffre héros, centré dans le corps. */
export function ChiffreHeros({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveChiffreHeros;
  contexte: ContexteDiapo;
}) {
  return (
    <CadreNarratif diapositive={diapositive} contexte={contexte} centre>
      <FigureHeros diapositive={diapositive} />
    </CadreNarratif>
  );
}

/** Spec 78 : recommandation, chaque action face à son levier chiffré. */
export function Recommandation({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveRecommandation;
  contexte: ContexteDiapo;
}) {
  const points = diapositive.points ?? [];
  const encadres = diapositive.encadres ?? [];
  const largeurLevier = ZONES_PAR_DISPOSITION.actions_leviers.largeurLevier ?? 360;
  return (
    <CadreNarratif diapositive={diapositive} contexte={contexte} centre={false}>
      <ol className="grid gap-4">
        {points.map((point, i) => {
          const encadre = encadres[i];
          return (
            <li
              key={`${i}-${point}`}
              className="grid items-center gap-12 border-t border-hairline pt-3 pb-3"
              style={{ gridTemplateColumns: `minmax(0, 1fr) ${largeurLevier}px` }}
            >
              <div className="flex items-baseline gap-6">
                <span className="w-6 shrink-0 text-slide-body font-semibold text-primary tabular-nums">
                  {i + 1}
                </span>
                <TexteCoupe
                  texte={point}
                  chemin={cheminPoint(diapositive.chemin, i)}
                  lignes={3}
                  className="text-slide-body text-ink"
                />
              </div>
              {encadre ? <BlocEncadre encadre={encadre} /> : null}
            </li>
          );
        })}
      </ol>
      <AnnotationEcart ecart={diapositive.ecart_encadres} />
    </CadreNarratif>
  );
}

/** Spec 78 : comparaison, deux graphiques sur une échelle commune. */
export function Comparaison({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveComparaison;
  contexte: ContexteDiapo;
}) {
  return <PreuveNarrative diapositive={diapositive} contexte={contexte} />;
}

interface PreuveEntete {
  chemin: string;
  titre: string;
  sous_titre?: string | null;
  cle: boolean;
  annexe: boolean;
  modalite?: string | null;
}

/**
 * En-tête d'une preuve. Le repère (« Point clé », « Annexe », modalité) est posé dans la marge
 * haute, au-dessus de l'en-tête (spec 87) : l'en-tête ne tient que le titre et le sous-titre.
 */
function EntetePreuve({ diapositive }: { diapositive: PreuveEntete }) {
  const repere = diapositive.cle ? "Point clé" : diapositive.annexe ? "Annexe" : null;
  return (
    <>
      {repere || diapositive.modalite ? (
        <p
          className={cn(
            "absolute inset-x-0 flex items-center gap-2 text-slide-axis font-semibold",
            diapositive.cle ? "text-link" : "text-body",
          )}
          style={{ top: G.repereHaut - G.margeHaut, height: G.repere }}
        >
          {repere ? (
            <>
              {diapositive.cle ? (
                <span aria-hidden className="size-2 shrink-0 rounded-full bg-link" />
              ) : null}
              {repere}
            </>
          ) : null}
          {diapositive.modalite ? (
            <span className="min-w-0 truncate text-ink" title={diapositive.modalite}>
              {repere ? `· ${diapositive.modalite}` : diapositive.modalite}
            </span>
          ) : null}
        </p>
      ) : null}
      <EnteteDiapo
        chemin={diapositive.chemin}
        titre={diapositive.titre}
        sousTitre={diapositive.sous_titre}
      />
    </>
  );
}

function PreuveNarrative({
  diapositive,
  contexte,
}: {
  diapositive: DiapositivePreuve | DiapositiveComparaison;
  contexte: ContexteDiapo;
}) {
  const graphiques = diapositive.graphiques.slice(0, 2);
  const encadres = diapositive.encadres ?? [];
  const disposition =
    diapositive.disposition ??
    (diapositive.gabarit === "comparaison" ? "deux_graphiques" : "graphique");
  const zones = ZONES_PAR_DISPOSITION[disposition];
  const commentaireBas = Boolean(diapositive.commentaire) && zones.commentaire === "bas";
  const commentaireCote = Boolean(diapositive.commentaire) && zones.commentaire === "cote";
  const largeurGraphique =
    commentaireCote && zones.largeurGraphiqueCommentaire !== undefined
      ? zones.largeurGraphiqueCommentaire
      : (zones.largeurGraphique ?? LARGEUR_UTILE);
  // La table des zones vaut sans sous-titre : un sous-titre reprend sa place au corps.
  const decalage = HAUTEUR_CORPS - hauteurCorps(Boolean(diapositive.sous_titre));
  // Avec un sous-titre, la bande du commentaire n'a qu'une ligne (`bandeBas`).
  const bande = bandeBas(Boolean(diapositive.sous_titre));
  const rendue = G.bandeCommentaire + G.ecartBande - bande.hauteur - bande.ecart;
  const hauteurGraphique =
    (commentaireBas && zones.hauteurGraphiqueCommentaire !== undefined
      ? zones.hauteurGraphiqueCommentaire + rendue
      : (zones.hauteurGraphique ?? HAUTEUR_CORPS)) - decalage;
  const entetes = entetesGraphiques(
    graphiques.map((g) => ({
      analyse: g.analyse,
      libelle: g.libelle,
      noms: nomsDesSeries(g),
    })),
    diapositive.mesure,
  );
  return (
    <>
      <div className="absolute inset-x-16 flex flex-col" style={{ top: G.margeHaut }}>
        <EntetePreuve diapositive={diapositive} />
        <div
          className="flex flex-col"
          style={{ marginTop: G.ecartEntete, gap: commentaireBas ? bande.ecart : G.ecartBande }}
        >
          <div className="flex items-start" style={{ gap: G.ecartColonnes }}>
            {graphiques.map((graphique, i) => (
              <div key={graphique.chemin} className="shrink-0">
                <Graphique
                  graphique={graphique}
                  mesure={diapositive.mesure}
                  titre={graphiques.length > 1 ? (entetes[i] ?? null) : undefined}
                  polarite={diapositive.polarite}
                  largeur={largeurGraphique}
                  hauteur={hauteurGraphique}
                  echelle={diapositive.gabarit === "comparaison" ? diapositive.echelle : null}
                />
              </div>
            ))}
            {commentaireCote && diapositive.commentaire ? (
              <aside
                className="flex shrink-0 flex-col border-l border-hairline pl-8"
                style={{
                  width: zones.largeurCommentaire ?? G.colonneCommentaire,
                  height: hauteurGraphique,
                }}
              >
                <TexteCoupe
                  texte={diapositive.commentaire}
                  chemin={cheminTextePreuve(diapositive.chemin, "commentaire")}
                  lignes={14}
                  className="text-slide-body text-body"
                />
              </aside>
            ) : null}
            {encadres.length > 0 && zones.largeurEncadres ? (
              <aside
                className="flex shrink-0 flex-col gap-4"
                style={{ width: zones.largeurEncadres, height: hauteurGraphique }}
              >
                {encadres.map((encadre, i) => (
                  <BlocEncadre key={`${i}-${encadre.colonne}`} encadre={encadre} />
                ))}
                <AnnotationEcart ecart={diapositive.ecart_encadres} />
              </aside>
            ) : null}
          </div>
          {commentaireBas && diapositive.commentaire ? (
            <div style={{ width: zones.largeurCommentaire ?? LARGEUR_UTILE }}>
              <TexteCoupe
                texte={diapositive.commentaire}
                chemin={cheminTextePreuve(diapositive.chemin, "commentaire")}
                lignes={bande.lignes}
                className="max-w-5xl text-slide-body text-body"
              />
            </div>
          ) : null}
        </div>
      </div>
      <Pied contexte={contexte} />
    </>
  );
}

export function Preuve({
  diapositive,
  contexte,
}: {
  diapositive: DiapositivePreuve;
  contexte: ContexteDiapo;
}) {
  if (diapositive.disposition !== undefined || (diapositive.encadres ?? []).length > 0) {
    return <PreuveNarrative diapositive={diapositive} contexte={contexte} />;
  }
  const graphiques = diapositive.graphiques.slice(0, 2);
  const zones = zonesPreuve(
    graphiques.length,
    Boolean(diapositive.commentaire),
    Boolean(diapositive.sous_titre),
  );
  const entetes = entetesGraphiques(
    graphiques.map((g) => ({
      analyse: g.analyse,
      libelle: g.libelle,
      noms: nomsDesSeries(g),
    })),
    diapositive.mesure,
  );
  return (
    <>
      <div className="absolute inset-x-16 flex flex-col" style={{ top: G.margeHaut }}>
        <EntetePreuve diapositive={diapositive} />
        <div
          className="flex flex-col"
          style={{
            marginTop: G.ecartEntete,
            gap: bandeBas(Boolean(diapositive.sous_titre)).ecart,
          }}
        >
          <div className="flex" style={{ gap: G.ecartColonnes }}>
            {graphiques.map((graphique, i) => (
              <Graphique
                key={graphique.chemin}
                graphique={graphique}
                mesure={diapositive.mesure}
                titre={graphiques.length > 1 ? (entetes[i] ?? null) : undefined}
                polarite={diapositive.polarite}
                largeur={zones.largeur}
                hauteur={zones.hauteur}
              />
            ))}
            {zones.commentaire === "cote" && diapositive.commentaire ? (
              <aside
                className="flex shrink-0 flex-col border-l border-hairline pl-8"
                style={{ width: G.colonneCommentaire, height: zones.hauteur }}
              >
                <TexteCoupe
                  texte={diapositive.commentaire}
                  chemin={cheminTextePreuve(diapositive.chemin, "commentaire")}
                  lignes={14}
                  className="text-slide-body text-body"
                />
              </aside>
            ) : null}
          </div>
          {zones.commentaire === "bas" && diapositive.commentaire ? (
            <TexteCoupe
              texte={diapositive.commentaire}
              chemin={cheminTextePreuve(diapositive.chemin, "commentaire")}
              lignes={bandeBas(Boolean(diapositive.sous_titre)).lignes}
              className="max-w-5xl text-slide-body text-body"
            />
          ) : null}
        </div>
      </div>
      <Pied contexte={contexte} />
    </>
  );
}

export function Conclusion({
  diapositive,
  contexte,
}: {
  diapositive: DiapositiveConclusion;
  contexte: ContexteDiapo;
}) {
  const deuxColonnes = diapositive.actions.length > 3;
  return (
    <>
      <div className="flex h-full flex-col px-16 pt-14">
        <h2 className="font-heading text-slide-title">Prochaines étapes</h2>
        <ol
          className={cn(
            "mt-10 grid gap-x-12 gap-y-2",
            deuxColonnes ? "grid-cols-2" : "max-w-4xl grid-cols-1",
          )}
        >
          {diapositive.actions.map((action, i) => (
            <li
              key={`${i}-${action}`}
              className="flex items-baseline gap-5 border-t border-hairline pt-4 pb-3"
            >
              <span className="w-6 shrink-0 text-slide-body font-semibold text-primary tabular-nums">
                {i + 1}
              </span>
              <TexteCoupe
                texte={action}
                chemin={cheminAction(i)}
                lignes={3}
                className="text-slide-body text-ink"
              />
            </li>
          ))}
        </ol>
      </div>
      <Pied contexte={contexte} />
    </>
  );
}
