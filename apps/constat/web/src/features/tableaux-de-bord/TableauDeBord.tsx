// Spec 112, décision 0037 : un tableau de bord, recalculé par l'agent à chaque lecture. Python décide
// de tout (vignettes, formes, places, périodes) ; ici, on dessine et on garde les choix de
// l'utilisateur. À monter avec une clé par projet et tableau.

import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { LoaderCircle, Maximize2, Minimize2, TriangleAlert, X } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useTaille } from "@/features/chat/DessinHorsSupport";
import { echapDejaPris } from "@/lib/dialogues";
import { formaterDateHeure } from "@/lib/format";
import {
  changerGrilleTableau,
  retablirTableau,
  type VersionTableau,
  type VignetteLue,
} from "@/lib/projets";
import { APPARAIT_TARD, classes, focusRing, inactif } from "@/lib/ui";
import { useDernier } from "@/lib/useDernier";
import { BarreFiltres } from "./BarreFiltres";
import { ecrireTableau, oublierRefus, useEcriture } from "./ecritures";
import { resumeFiltre } from "./filtres";
import { colonnesPour, disposer, HAUTEUR_LIGNE } from "./grille";
import { MenuGrille } from "./MenuGrille";
import { MenuVersions } from "./MenuVersions";
import { cleTableau, useTableauDeBord } from "./useTableauDeBord";
import { Vignette } from "./Vignette";

interface Props {
  projet: string;
  tableau: string;
  titre: string;
  /** Une nouvelle version, ou une nouvelle signature des données, fait relire le tableau. */
  version: number;
  donnees: string | null;
  agrandi: boolean;
  /** Absent : le panneau a déjà toute la largeur de la fenêtre. */
  onAgrandir?: (agrandi: boolean) => void;
  onFermer: () => void;
  /** Prépare le message de correction dans la saisie, sans l'envoyer. */
  onCorriger: (demande: string) => void;
  /** Une version vient d'être écrite depuis le panneau : relit le projet, dont `version` vient. */
  onChange?: () => Promise<void>;
}

export function TableauDeBord({
  projet,
  tableau,
  titre,
  version,
  donnees,
  agrandi,
  onAgrandir,
  onFermer,
  onCorriger,
  onChange,
}: Props) {
  // Une nouvelle version, d'ici ou de l'agent, ramène à la version courante.
  const [ancienneLue, setAncienne] = useState<{ pour: number; version: VersionTableau } | null>(
    null,
  );
  const ancienne = ancienneLue?.pour === version ? ancienneLue.version : null;
  const cle = cleTableau(projet, tableau);
  const { attente, refus, faites } = useEcriture(cle);
  const lecture = useTableauDeBord({
    projet,
    tableau,
    version,
    donnees,
    ancienne: ancienne?.version ?? null,
    ecrites: faites,
  });
  const { lu, courante, echec, enAttente, onglet, filtres } = lecture;

  // Une autre fenêtre a écrit une version : la fiche du projet est en retard sur ce qu'on vient de lire.
  const lireOnChange = useDernier(onChange);
  useEffect(() => {
    if (courante === null || courante <= version) return;
    void lireOnChange()?.().catch(() => undefined);
  }, [lu, courante, version, lireOnChange]);

  // Un bandeau qui part avec le bouton qui a le focus : le menu des versions, toujours là, le reprend.
  const bandeau = useRef<HTMLDivElement>(null);
  const boutonVersions = useRef<HTMLButtonElement>(null);
  const prendreFocus = useCallback(() => boutonVersions.current?.focus(), []);
  function rendreFocus() {
    if (bandeau.current?.contains(document.activeElement)) prendreFocus();
  }

  const ecrire = (quoi: string, siRefus: string, envoyer: () => Promise<unknown>) =>
    void ecrireTableau(cle, {
      quoi,
      echec: siRefus,
      envoyer,
      suite: async () => {
        await onChange?.().catch(() => undefined);
        rendreFocus();
        setAncienne(null);
      },
    });

  // Sur la fenêtre et en capture : le focus peut n'être nulle part, et un menu ouvert est encore là
  // quand sa touche arrive.
  const lireOnAgrandir = useDernier(onAgrandir);
  useEffect(() => {
    if (!agrandi) return;
    const surTouche = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !echapDejaPris(event.target)) lireOnAgrandir()?.(false);
    };
    window.addEventListener("keydown", surTouche, true);
    return () => window.removeEventListener("keydown", surTouche, true);
  }, [agrandi, lireOnAgrandir]);

  // Les filtres de la lecture affichée, pas ceux du choix en attente.
  const filtree = lu?.filtres.some((f) => resumeFiltre(f, undefined) !== null) ?? false;

  // Un autre onglet se lit depuis le haut, quand son contenu arrive.
  const defileur = useRef<HTMLDivElement>(null);
  const ongletLu = lu?.onglet;
  useLayoutEffect(() => {
    if (defileur.current) defileur.current.scrollTop = 0;
  }, [ongletLu]);

  const vignettes = lu ? (
    <div
      aria-busy={enAttente}
      className={classes(
        "transition-opacity duration-150 motion-reduce:transition-none",
        // L'ancien dessin reste, atténué ; un recalcul plus court que le délai ne clignote pas.
        (enAttente || echec !== null) && "opacity-50 delay-100",
      )}
    >
      <Grille
        vignettes={lu.vignettes}
        filtree={filtree}
        // L'agent corrige la version courante, pas celle-ci.
        onCorriger={ancienne ? undefined : onCorriger}
      />
    </div>
  ) : null;

  // Dans la rangée des onglets, dont elle ne change que l'ouvert ; avec un seul onglet, dans l'en-tête.
  const ongletOuvert = lu?.onglets.find((o) => o.id === onglet);
  const miseEnPage =
    ongletOuvert && !ancienne ? (
      <MenuGrille
        projet={projet}
        onglet={ongletOuvert}
        attente={attente}
        onChoisir={(grille) =>
          ecrire(`Mise en page « ${grille.nom} »`, "Mise en page inchangée", () =>
            changerGrilleTableau(projet, tableau, ongletOuvert.id, grille.id),
          )
        }
      />
    ) : null;
  const plusieursOnglets = lu !== null && lu.onglets.length > 1;

  return (
    <aside
      aria-label="Tableau de bord"
      className="@container flex h-full flex-col border-l border-hairline bg-canvas"
    >
      <header className="flex shrink-0 items-start gap-2 border-b border-hairline px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 title={titre} className="truncate py-1 text-body-sm-strong text-ink">
            {titre}
          </h2>
          {/* Sa ligne est réservée : l'en-tête ne bouge pas quand la date arrive. */}
          <p className="min-h-4 truncate text-caption text-mute">
            {lu?.donnees_du ? `Données du ${formaterDateHeure(lu.donnees_du)}` : null}
          </p>
        </div>
        {plusieursOnglets ? null : miseEnPage}
        {/* Même quand la version courante ne se lit pas : une précédente se rétablit d'ici. */}
        <MenuVersions
          ref={boutonVersions}
          projet={projet}
          tableau={tableau}
          courante={Math.max(version, courante ?? 0)}
          affichee={ancienne?.version ?? courante ?? version}
          onChoisir={(choisie) => {
            setAncienne(choisie ? { pour: version, version: choisie } : null);
            // Déjà sur l'actuelle, le menu a pu en montrer une plus récente que l'écran.
            if (!choisie) lecture.relire();
          }}
        />
        {onAgrandir ? (
          <Infobulle libelle={agrandi ? "Réduire" : "Agrandir"}>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={agrandi ? "Réduire" : "Agrandir"}
              onClick={() => onAgrandir(!agrandi)}
            >
              {agrandi ? <Minimize2 aria-hidden /> : <Maximize2 aria-hidden />}
            </Button>
          </Infobulle>
        ) : null}
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Fermer le tableau de bord"
          onClick={onFermer}
        >
          <X aria-hidden />
        </Button>
      </header>

      {ancienne ? (
        <div
          ref={bandeau}
          role="group"
          aria-label="Ancienne version"
          className="flex shrink-0 flex-wrap items-center gap-2 border-b border-hairline bg-link-bg-soft px-4 py-2 text-body-sm text-ink"
        >
          <p className="min-w-0 flex-1 basis-60 wrap-break-word">
            {attente ??
              `Version ${ancienne.version} du ${formaterDateHeure(ancienne.cree_le)}, en lecture seule, avec les données d'aujourd'hui.`}
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-disabled={attente !== null || undefined}
            className={inactif}
            onClick={() =>
              ecrire(
                `Rétablir la version ${ancienne.version}`,
                `Version ${ancienne.version} non rétablie`,
                () => retablirTableau(projet, tableau, ancienne.version),
              )
            }
          >
            Rétablir cette version
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => {
              rendreFocus();
              setAncienne(null);
            }}
          >
            Revenir à l'actuelle
          </Button>
        </div>
      ) : null}
      {refus !== null ? (
        <div className="flex shrink-0 items-start gap-2 border-b border-hairline px-4 py-2">
          <p
            role="alert"
            className="min-w-0 flex-1 py-1 text-body-sm wrap-break-word text-error-deep"
          >
            {refus}
          </p>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Fermer le message"
            onClick={() => {
              oublierRefus(cle);
              prendreFocus();
            }}
          >
            <X aria-hidden />
          </Button>
        </div>
      ) : null}

      {lu && lu.alertes.length > 0 ? (
        <ul
          aria-label="Alertes"
          className="grid shrink-0 gap-1 border-b border-hairline bg-warning-soft px-4 py-2"
        >
          {lu.alertes.map(({ code, texte }) => (
            <li key={`${code}-${texte}`} className="flex items-start gap-2 text-body-sm text-ink">
              <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning-deep" />
              <span className="min-w-0 wrap-break-word">{texte}</span>
            </li>
          ))}
        </ul>
      ) : null}

      {lu && lu.filtres.length > 0 ? (
        <BarreFiltres
          filtres={lu.filtres}
          choix={filtres}
          onChoisir={lecture.choisirFiltre}
          onReinitialiser={lecture.reinitialiserFiltres}
        />
      ) : null}

      <p role="status" className="sr-only">
        {attente ??
          (enAttente ? "Calcul en cours" : lu && echec === null ? "Tableau de bord à jour" : "")}
      </p>
      {echec !== null ? (
        <EchecLecture
          texte={lu ? `${echec.texte} Les chiffres affichés datent d'avant.` : echec.texte}
          enAttente={enAttente}
          onRelire={lecture.relire}
          onRepartir={echec.enDepart ? undefined : lecture.repartirDuDepart}
          rendreFocus={prendreFocus}
        />
      ) : null}

      {!lu ? (
        echec === null ? (
          <Attente />
        ) : null
      ) : plusieursOnglets && onglet !== null ? (
        <Tabs value={onglet} onValueChange={lecture.choisirOnglet} className="min-h-0 flex-1">
          <div className="flex shrink-0 items-center border-b border-hairline bg-canvas-soft pr-4">
            <TabsList aria-label="Onglets du tableau de bord" className="min-w-0 flex-1 px-4">
              {lu.onglets.map(({ id, titre: nom }) => (
                <TabsTrigger key={id} value={id}>
                  {nom}
                </TabsTrigger>
              ))}
            </TabsList>
            {miseEnPage}
          </div>
          {/* Un seul panneau pour tous les onglets : l'ancien contenu y reste jusqu'au nouveau. */}
          <TabsContent
            ref={defileur}
            value={onglet}
            className={classes("min-h-0 flex-1", DEFILE, focusRing, "focus-visible:ring-inset")}
          >
            {vignettes}
          </TabsContent>
        </Tabs>
      ) : (
        <div className={classes("min-h-0 flex-1", DEFILE)}>{vignettes}</div>
      )}
    </aside>
  );
}

const DEFILE = "overflow-y-auto overscroll-contain bg-canvas-soft p-4";

/** Une lecture refusée, et comment en sortir. Il reste pendant la relecture, puis rend le focus. */
function EchecLecture({
  texte,
  enAttente,
  onRelire,
  onRepartir,
  rendreFocus,
}: {
  texte: string;
  enAttente: boolean;
  onRelire: () => void;
  /** Absent : la demande refusée n'avait ni onglet ni filtre. */
  onRepartir?: () => void;
  rendreFocus: () => void;
}) {
  const bloc = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = bloc.current;
    return () => {
      if (element?.contains(document.activeElement)) rendreFocus();
    };
  }, [rendreFocus]);
  return (
    <div
      ref={bloc}
      role="alert"
      className="flex shrink-0 flex-wrap items-center gap-2 border-b border-hairline px-4 py-2 text-body-sm text-error-deep"
    >
      <span className="min-w-0 wrap-break-word">{texte}</span>
      <Button
        type="button"
        variant="outline"
        size="sm"
        aria-busy={enAttente}
        className="text-ink"
        onClick={onRelire}
      >
        {enAttente ? <LoaderCircle aria-hidden className="motion-safe:animate-spin" /> : null}
        Réessayer
      </Button>
      {onRepartir ? (
        <Button type="button" variant="outline" size="sm" className="text-ink" onClick={onRepartir}>
          Revenir au départ
        </Button>
      ) : null}
    </div>
  );
}

/** Mémoïsée : un choix en attente change la barre, pas les dessins. */
const Grille = memo(function Grille({
  vignettes,
  filtree,
  onCorriger,
}: {
  vignettes: readonly VignetteLue[];
  filtree: boolean;
  onCorriger?: (demande: string) => void;
}) {
  const cadre = useRef<HTMLDivElement>(null);
  const { largeur } = useTaille(cadre);
  const colonnes = colonnesPour(largeur);
  const placees = useMemo(() => disposer(vignettes, colonnes), [vignettes, colonnes]);
  return (
    <div
      ref={cadre}
      data-colonnes={colonnes}
      className="grid gap-4"
      style={{
        gridTemplateColumns: `repeat(${colonnes}, minmax(0, 1fr))`,
        gridAutoRows: `minmax(${HAUTEUR_LIGNE}px, auto)`,
      }}
    >
      {largeur === 0
        ? null
        : placees.map(({ vignette, gridColumn, gridRow }) => (
            <Vignette
              key={vignette.id}
              vignette={vignette}
              gridColumn={gridColumn}
              gridRow={gridRow}
              filtree={filtree}
              onCorriger={onCorriger}
            />
          ))}
    </div>
  );
});

/** Première lecture : quelques blocs, après un court délai (une lecture rapide ne clignote pas). */
function Attente() {
  return (
    <div className={classes("min-h-0 flex-1", DEFILE)}>
      <div aria-hidden className={classes("grid grid-cols-2 gap-4", APPARAIT_TARD)}>
        {["h-28", "h-28", "col-span-2 h-80"].map((taille, rang) => (
          <div
            key={rang}
            className={classes("rounded-md bg-canvas-soft-2 motion-safe:animate-pulse", taille)}
          />
        ))}
      </div>
    </div>
  );
}
