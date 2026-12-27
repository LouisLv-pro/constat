// Une page A4 d'un compte rendu (spec 93). Python a décidé des blocs, de leur taille et du nombre de
// lignes de chaque texte (`compte_rendu.py`) : ce composant dessine, sans règle à lui.

import { memo, type CSSProperties, type ReactNode } from "react";
import { entetesGraphiques, nomsDesSeries } from "../graphiques";
import { PAGE } from "../miseEnPage";
import { formaterValeur, optionsFormat } from "../format";
import type { BlocPage, Diapositive, Encadre, Pagination, Support } from "../types";
import { AnnotationEcart, BlocEncadre, FigureHeros, Logo } from "./gabarits";
import { Graphique } from "./Graphique";
import { RenduStatique } from "./rendu";

type DiapositiveConstat = Exclude<
  Diapositive,
  { gabarit: "couverture" | "sommaire" | "intercalaire" | "conclusion" }
>;

/** Texte coupé au nombre de lignes fixé par Python ; entier au survol. */
function Texte({
  texte,
  lignes = 0,
  className,
  as: Balise = "p",
}: {
  texte: string | null | undefined;
  lignes?: number;
  className: string;
  as?: "p" | "h1" | "h2" | "h3";
}) {
  if (!texte || lignes < 1) return null;
  const style: CSSProperties = {
    display: "-webkit-box",
    WebkitBoxOrient: "vertical",
    WebkitLineClamp: lignes,
    overflow: "hidden",
  };
  return (
    <Balise className={className} style={style} title={texte}>
      {texte}
    </Balise>
  );
}

function Pile({
  children,
  className = "",
  ecart = PAGE.ecart,
  hauteur,
}: {
  children: ReactNode;
  className?: string;
  ecart?: number;
  hauteur?: number;
}) {
  return (
    <div className={`flex flex-col ${className}`} style={{ gap: ecart, height: hauteur }}>
      {children}
    </div>
  );
}

function Encadres({ diapositive }: { diapositive: DiapositiveConstat }) {
  const encadres = diapositive.encadres ?? [];
  if (encadres.length === 0) return null;
  return (
    <div
      className="grid shrink-0"
      style={{
        gap: PAGE.ecartColonnes,
        gridTemplateColumns: `repeat(${encadres.length}, minmax(0, 1fr))`,
      }}
    >
      {encadres.map((encadre, i) => (
        <BlocEncadre key={`${i}-${encadre.colonne}`} encadre={encadre} />
      ))}
    </div>
  );
}

function Entete({
  bloc,
  support,
  logo,
}: {
  bloc: BlocPage;
  support: Support;
  logo: string | null;
}) {
  const couverture = support.diapositives.find((d) => d.gabarit === "couverture");
  const periode = couverture?.gabarit === "couverture" ? couverture.periode : null;
  const image = logo ? <Logo logo={logo} className="h-10 max-w-44" /> : null;
  return (
    <header className="flex h-full items-start justify-between gap-6 border-b border-hairline">
      <Pile className="min-w-0 flex-1" ecart={PAGE.ecartTitre}>
        <Texte
          as="h1"
          texte={support.titre}
          lignes={bloc.lignes?.titre}
          className="font-heading text-slide-title text-ink"
        />
        <div className="flex items-start justify-between gap-6 text-slide-subtitle text-body">
          <Texte texte={support.sous_titre} lignes={bloc.lignes?.sous_titre} className="min-w-0" />
          {periode ? <p className="shrink-0 tabular-nums">{periode}</p> : null}
        </div>
      </Pile>
      {image && couverture?.gabarit === "couverture" && couverture.pastille === true ? (
        <span
          className="inline-flex h-14 shrink-0 items-center rounded-md px-4"
          style={{ background: "var(--couverture-pastille)" }}
        >
          {image}
        </span>
      ) : (
        image
      )}
    </header>
  );
}

function Points({
  textes,
  lignes = [],
  numerotes = false,
}: {
  textes: readonly string[];
  lignes?: number[];
  numerotes?: boolean;
}) {
  const Liste = numerotes ? "ol" : "ul";
  return (
    <Liste className="flex flex-col" style={{ gap: PAGE.ecartPoints }}>
      {textes.map((texte, i) => (
        <li key={`${i}-${texte}`} className="flex items-baseline gap-4">
          {numerotes ? (
            <span className="w-6 shrink-0 text-slide-body font-semibold text-primary tabular-nums">
              {i + 1}
            </span>
          ) : (
            <span aria-hidden className="size-2 shrink-0 -translate-y-1 rounded-full bg-link" />
          )}
          <Texte texte={texte} lignes={lignes[i]} className="text-slide-body text-ink" />
        </li>
      ))}
    </Liste>
  );
}

function Synthese({ bloc, diapositive }: { bloc: BlocPage; diapositive: DiapositiveConstat }) {
  return (
    <Pile>
      <Texte
        as="h2"
        texte={diapositive.titre}
        lignes={bloc.lignes?.titre}
        className="font-heading text-display-md text-ink"
      />
      <Texte
        texte={diapositive.commentaire}
        lignes={bloc.lignes?.commentaire}
        className="text-slide-body text-body"
      />
      <Encadres diapositive={diapositive} />
      <AnnotationEcart ecart={diapositive.ecart_encadres} />
      <Points textes={diapositive.points ?? []} lignes={bloc.lignes?.points} />
    </Pile>
  );
}

function Graphiques({ bloc, diapositive }: { bloc: BlocPage; diapositive: DiapositiveConstat }) {
  if (!bloc.graphique) return null;
  const graphiques = diapositive.graphiques.slice(0, 2);
  const entetes = entetesGraphiques(
    graphiques.map((g) => ({ analyse: g.analyse, libelle: g.libelle, noms: nomsDesSeries(g) })),
    diapositive.mesure,
  );
  return (
    <div className="flex shrink-0" style={{ gap: PAGE.ecartColonnes }}>
      {graphiques.map((graphique, i) => (
        <Graphique
          key={graphique.chemin}
          graphique={graphique}
          mesure={diapositive.mesure}
          titre={graphiques.length > 1 ? (entetes[i] ?? null) : undefined}
          polarite={diapositive.polarite}
          largeur={bloc.graphique?.largeur ?? 0}
          hauteur={bloc.graphique?.hauteur ?? 0}
          echelle={diapositive.gabarit === "comparaison" ? diapositive.echelle : null}
        />
      ))}
    </div>
  );
}

/** Le chiffre d'une action : 64 px, pour que trois actions tiennent dans une page dense. */
function Levier({ encadre }: { encadre: Encadre }) {
  return (
    <p className="flex min-w-0 flex-col items-end">
      <span className="font-heading text-display-lg text-ink tabular-nums">
        {formaterValeur(encadre.valeur, encadre.unite ?? null, optionsFormat(encadre.format))}
      </span>
      {encadre.libelle ? (
        <span className="max-w-full truncate text-slide-axis text-body">{encadre.libelle}</span>
      ) : null}
    </p>
  );
}

/** Chaque action face à son levier chiffré (gabarit `recommandation`). */
function Actions({ bloc, diapositive }: { bloc: BlocPage; diapositive: DiapositiveConstat }) {
  return (
    <ol className="flex flex-col" style={{ gap: PAGE.ecart }}>
      {(diapositive.points ?? []).map((point, i) => {
        const encadre = diapositive.encadres?.[i];
        return (
          <li
            key={`${i}-${point}`}
            className="grid items-center"
            style={{ gap: PAGE.ecartColonnes, gridTemplateColumns: "minmax(0, 1fr) 360px" }}
          >
            <Texte
              texte={point}
              lignes={bloc.lignes?.points?.[i]}
              className="text-slide-body text-ink"
            />
            {encadre ? <Levier encadre={encadre} /> : null}
          </li>
        );
      })}
    </ol>
  );
}

function Constat({ bloc, diapositive }: { bloc: BlocPage; diapositive: DiapositiveConstat }) {
  const repere = [diapositive.annexe ? "Annexe" : null, diapositive.modalite].filter(Boolean);
  const commentaire = (
    <Texte
      texte={diapositive.commentaire}
      lignes={bloc.lignes?.commentaire}
      className="text-slide-body text-body"
    />
  );
  return (
    <Pile>
      <Pile ecart={PAGE.ecartTitre} hauteur={bloc.titres}>
        {repere.length > 0 ? (
          <p className="h-6 truncate text-slide-axis font-semibold text-link">
            {repere.join(" · ")}
          </p>
        ) : null}
        <Texte
          as="h2"
          texte={diapositive.titre}
          lignes={bloc.lignes?.titre}
          className="font-heading text-display-md text-ink"
        />
        <Texte
          texte={diapositive.sous_titre}
          lignes={bloc.lignes?.sous_titre}
          className="text-slide-subtitle text-body"
        />
      </Pile>
      {diapositive.gabarit === "recommandation" ? (
        <>
          <Actions bloc={bloc} diapositive={diapositive} />
          <AnnotationEcart ecart={diapositive.ecart_encadres} />
          {commentaire}
        </>
      ) : diapositive.gabarit === "chiffre_heros" ? (
        <>
          <FigureHeros diapositive={diapositive} />
          {commentaire}
        </>
      ) : bloc.a_cote ? (
        <>
          <div className="flex items-start" style={{ gap: PAGE.ecartColonnes }}>
            <Graphiques bloc={bloc} diapositive={diapositive} />
            <aside
              className="flex shrink-0 flex-col"
              style={{ width: PAGE.colonne, gap: PAGE.ecart }}
            >
              {(diapositive.encadres ?? []).map((encadre, i) => (
                <BlocEncadre key={`${i}-${encadre.colonne}`} encadre={encadre} />
              ))}
              <AnnotationEcart ecart={diapositive.ecart_encadres} />
              {bloc.a_cote === "tout" ? commentaire : null}
            </aside>
          </div>
          {bloc.a_cote === "tout" ? null : commentaire}
        </>
      ) : (
        <>
          <Encadres diapositive={diapositive} />
          <AnnotationEcart ecart={diapositive.ecart_encadres} />
          <Graphiques bloc={bloc} diapositive={diapositive} />
          {commentaire}
        </>
      )}
    </Pile>
  );
}

function Bloc({ bloc, support, logo }: { bloc: BlocPage; support: Support; logo: string | null }) {
  if (bloc.type === "entete") return <Entete bloc={bloc} support={support} logo={logo} />;
  const diapositive = support.diapositives.find(
    (d) =>
      d.chemin === bloc.chemin &&
      ("repetition" in d ? d.repetition : undefined) === bloc.repetition,
  );
  if (!diapositive) return null;
  switch (diapositive.gabarit) {
    case "couverture":
    case "sommaire":
      return null;
    case "intercalaire":
      return (
        <h2 className="truncate border-b border-hairline pb-2 text-slide-subtitle font-semibold text-body">
          {diapositive.titre}
        </h2>
      );
    case "conclusion":
      return (
        <Pile>
          <h2 className="font-heading text-display-md text-ink">Prochaines étapes</h2>
          <Points textes={diapositive.actions} lignes={bloc.lignes?.points} numerotes />
        </Pile>
      );
    case "synthese":
      return <Synthese bloc={bloc} diapositive={diapositive} />;
    default:
      return <Constat bloc={bloc} diapositive={diapositive} />;
  }
}

/** La page `index` de `pagination`, à sa taille logique. `statique` : export. */
export const PageCompteRendu = memo(function PageCompteRendu({
  support,
  logo,
  pagination,
  index,
  variables,
  statique = false,
}: {
  support: Support;
  logo: string | null;
  pagination: Pagination;
  index: number;
  variables: Record<string, string>;
  statique?: boolean;
}) {
  const page = pagination.pages[index];
  if (!page) return null;
  const style = { ...variables, width: PAGE.largeur, height: PAGE.hauteur } as CSSProperties;
  return (
    <RenduStatique value={statique}>
      <div
        data-page-a4
        className="relative overflow-hidden bg-canvas text-left font-sans text-slide-body text-ink antialiased"
        style={style}
      >
        {index === 0 ? <span className="absolute inset-x-0 top-0 h-2 bg-primary" /> : null}
        <div
          className="absolute flex flex-col"
          style={{
            top: PAGE.margeHaut,
            left: PAGE.margeCote,
            right: PAGE.margeCote,
            gap: PAGE.ecartRangees,
          }}
        >
          {page.rangees.map((rangee, r) => (
            <div
              key={r}
              className="flex shrink-0 items-start"
              style={{ height: rangee.hauteur, gap: PAGE.ecartColonnes }}
            >
              {rangee.blocs.map((bloc) => (
                <div
                  key={`${bloc.type}-${bloc.chemin}-${bloc.repetition ?? ""}`}
                  className="shrink-0 overflow-hidden"
                  style={{ width: bloc.largeur, height: bloc.hauteur }}
                >
                  <Bloc bloc={bloc} support={support} logo={logo} />
                </div>
              ))}
            </div>
          ))}
        </div>
        <footer
          className="absolute flex h-5 items-center justify-between gap-8 text-slide-footer text-body"
          style={{ bottom: PAGE.basDePage / 2, left: PAGE.margeCote, right: PAGE.margeCote }}
        >
          <span className="min-w-0 truncate">{support.titre}</span>
          <span className="shrink-0 tabular-nums">
            page {index + 1} / {pagination.pages.length}
          </span>
        </footer>
      </div>
    </RenduStatique>
  );
});
