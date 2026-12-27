// Spec 112 : le catalogue des trames, dans une grande fenêtre. Choisir une trame prépare un message ;
// l'agent la remplit avec les données du projet. Chargé à la demande (`React.lazy`).

import { memo, useEffect, useId, useMemo, useRef, useState } from "react";
import { CircleSlash2 } from "lucide-react";
import { Tabs } from "radix-ui";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useRetourFocus } from "@/components/useRetourFocus";
import { pluriel } from "@/lib/format";
import { lireTrames, type CatalogueTableaux, type GrilleTableau, type Trame } from "@/lib/projets";
import { APPARAIT_TARD, classes, focusRing, messageErreur } from "@/lib/ui";
import { ApercuGrille } from "./ApercuGrille";
import { chercherTrames, rangerParFamille } from "./trames";

interface Props {
  projet: string;
  open: boolean;
  /** Ouvert au clavier : ni entrée ni sortie animées. */
  sansAnimation: boolean;
  onFermer: () => void;
  /** Le nom de la trame choisie, une fois la fenêtre fermée : la saisie peut prendre le focus. */
  onChoisir: (nom: string) => void;
}

export default function CatalogueTrames({
  projet,
  open,
  sansAnimation,
  onFermer,
  onChoisir,
}: Props) {
  const choisie = useRef<string | null>(null);
  const retourFocus = useRetourFocus();
  return (
    <Dialog
      open={open}
      onOpenChange={(ouvert) => {
        if (!ouvert) onFermer();
      }}
    >
      <DialogContent
        sansAnimation={sansAnimation}
        onOpenAutoFocus={retourFocus.onOpenAutoFocus}
        onCloseAutoFocus={(event) => {
          const nom = choisie.current;
          if (nom === null) {
            retourFocus.onCloseAutoFocus(event);
            return;
          }
          // Avant, la fenêtre reprendrait le focus donné à la saisie.
          choisie.current = null;
          event.preventDefault();
          onChoisir(nom);
        }}
        className="flex h-220 max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] flex-col gap-0 overflow-hidden p-0 sm:max-w-300"
      >
        <Catalogue
          projet={projet}
          onChoisir={(nom) => {
            choisie.current = nom;
            onFermer();
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

type Lecture = { catalogue: CatalogueTableaux } | { erreur: string } | null;

/** Monté à chaque ouverture : ce que les données permettent a pu changer depuis la dernière. */
function Catalogue({ projet, onChoisir }: { projet: string; onChoisir: (nom: string) => void }) {
  const [lecture, setLecture] = useState<Lecture>(null);
  const [essai, setEssai] = useState(0);
  useEffect(() => {
    let annule = false;
    lireTrames(projet).then(
      (catalogue) => {
        if (!annule) setLecture({ catalogue });
      },
      (e: unknown) => {
        if (!annule) setLecture({ erreur: messageErreur(e) });
      },
    );
    return () => {
      annule = true;
    };
  }, [projet, essai]);

  const [recherche, setRecherche] = useState("");
  const [famille, setFamille] = useState<string | null>(null);
  const catalogue = lecture && "catalogue" in lecture ? lecture.catalogue : null;
  const grilles = useMemo(
    () => new Map(catalogue?.grilles.map((g) => [g.id, g])),
    [catalogue?.grilles],
  );
  const familles = useMemo(
    () =>
      catalogue
        ? rangerParFamille(catalogue.familles, chercherTrames(catalogue.trames, recherche))
        : [],
    [catalogue, recherche],
  );
  const total = familles.reduce((somme, f) => somme + f.trames.length, 0);
  const montrees = familles.filter(
    (f) => f.trames.length > 0 && (famille === null || f.id === famille),
  );
  const nombre = montrees.reduce((somme, f) => somme + f.trames.length, 0);
  const nomFamille = familles.find((f) => f.id === famille)?.nom;

  return (
    <>
      <div className="grid shrink-0 gap-3 border-b border-hairline p-4 sm:grid-cols-[1fr_auto] sm:items-center sm:pr-12">
        <DialogHeader className="gap-1 pr-8 sm:pr-0">
          <DialogTitle className="leading-6">Nouveau tableau de bord</DialogTitle>
          <DialogDescription>
            Choisis une trame : elle prépare ton message, tu le complètes et tu l'envoies.
          </DialogDescription>
        </DialogHeader>
        <Input
          type="search"
          aria-label="Rechercher une trame"
          placeholder="Rechercher une trame"
          value={recherche}
          onChange={(event) => setRecherche(event.target.value)}
          className="sm:w-64"
        />
      </div>
      <p role="status" className="sr-only">
        {catalogue ? pluriel(nombre, "trame") : ""}
      </p>
      {lecture && "erreur" in lecture ? (
        <div role="alert" className="grid justify-items-start gap-3 p-4">
          <p className="text-body-sm text-error-deep">{lecture.erreur}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setLecture(null);
              setEssai((n) => n + 1);
            }}
          >
            Réessayer
          </Button>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <div
            role="group"
            aria-label="Familles de trames"
            className="flex shrink-0 gap-1 overflow-x-auto overscroll-x-contain border-b border-hairline bg-canvas-soft p-2 md:w-52 md:flex-col md:overflow-y-auto md:border-r md:border-b-0 md:p-3"
          >
            {catalogue ? (
              <>
                <BoutonFamille
                  nom="Toutes"
                  nombre={total}
                  active={famille === null}
                  onChoisir={() => setFamille(null)}
                />
                {familles.map((f) => (
                  <BoutonFamille
                    key={f.id}
                    nom={f.nom}
                    nombre={f.trames.length}
                    active={famille === f.id}
                    onChoisir={() => setFamille(f.id)}
                  />
                ))}
              </>
            ) : null}
          </div>
          <div
            // Une autre famille se lit depuis le haut.
            key={famille ?? "toutes"}
            className="grid min-h-0 flex-1 content-start gap-6 overflow-y-auto overscroll-contain p-4"
          >
            {!catalogue ? <Attente /> : null}
            {montrees.map((f) => (
              <Famille
                key={f.id}
                nom={f.nom}
                trames={f.trames}
                grilles={grilles}
                onChoisir={onChoisir}
              />
            ))}
            {catalogue && nombre === 0 ? (
              <div className="grid justify-items-center gap-3 py-12 text-center">
                <p className="text-body-sm text-body">
                  Aucune trame ne correspond à « {recherche.trim()} »
                  {nomFamille ? ` dans la famille ${nomFamille}` : ""}.
                </p>
                {total > 0 ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setFamille(null)}
                  >
                    Chercher dans toutes les familles
                  </Button>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      )}
    </>
  );
}

function BoutonFamille({
  nom,
  nombre,
  active,
  onChoisir,
}: {
  nom: string;
  nombre: number;
  active: boolean;
  onChoisir: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onChoisir}
      className={classes(
        "flex shrink-0 items-center gap-2 rounded-sm px-2 py-1.5 text-left text-body-sm whitespace-nowrap hover:bg-canvas-soft-2",
        focusRing,
        active ? "bg-canvas-soft-2 font-medium text-ink" : "text-body",
      )}
    >
      {nom} <span className="ml-auto text-caption text-mute tabular-nums">{nombre}</span>
    </button>
  );
}

function Famille({
  nom,
  trames,
  grilles,
  onChoisir,
}: {
  nom: string;
  trames: readonly Trame[];
  grilles: ReadonlyMap<string, GrilleTableau>;
  onChoisir: (nom: string) => void;
}) {
  const idTitre = useId();
  return (
    <section aria-labelledby={idTitre} className="grid gap-3">
      <h3 id={idTitre} className="text-body-sm-strong text-ink">
        {nom}
      </h3>
      <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {trames.map((trame) => (
          <Carte key={trame.id} trame={trame} grilles={grilles} onChoisir={onChoisir} />
        ))}
      </ul>
    </section>
  );
}

/**
 * Toute la carte se clique (le bouton du nom la couvre), sauf les onglets de l'aperçu, posés dessus.
 */
const Carte = memo(function Carte({
  trame,
  grilles,
  onChoisir,
}: {
  trame: Trame;
  grilles: ReadonlyMap<string, GrilleTableau>;
  onChoisir: (nom: string) => void;
}) {
  const { nom, pour, possible, raison } = trame;
  const id = useId();
  return (
    <li
      className={classes(
        "relative flex flex-col gap-3 rounded-md border border-hairline p-3",
        possible
          ? "bg-canvas transition-colors hover:border-hairline-strong motion-reduce:transition-none"
          : "bg-canvas-soft",
      )}
    >
      <Apercu trame={trame} grilles={grilles} />
      <div className="grid gap-1">
        <h4 className={classes("text-body-sm-strong", possible ? "text-ink" : "text-mute")}>
          <button
            type="button"
            aria-disabled={!possible || undefined}
            aria-describedby={classes(`${id}-pour`, !possible && `${id}-raison`)}
            onClick={() => {
              if (possible) onChoisir(nom);
            }}
            // `active:scale-none` : un bouton réduit à l'appui ne couvrirait plus la carte, et le clic
            // se perdrait.
            className={classes(
              "text-left outline-none after:absolute after:inset-0 after:rounded-md focus-visible:after:ring-3 focus-visible:after:ring-ring/50 active:scale-none",
              !possible && "cursor-not-allowed",
            )}
          >
            {nom}
          </button>
        </h4>
        <p
          id={`${id}-pour`}
          className={classes("text-body-sm", possible ? "text-body" : "text-mute")}
        >
          {pour}
        </p>
        {/* Seule la raison garde sa couleur : c'est elle qu'il faut lire. */}
        {possible ? null : (
          <p className="mt-1 flex items-start gap-1.5 text-body-sm text-ink">
            <CircleSlash2 aria-hidden className="mt-0.5 size-4 shrink-0 text-mute" />
            <span id={`${id}-raison`} className="block first-letter:uppercase">
              {raison ?? "Impossible avec les données du projet"}
            </span>
          </p>
        )}
      </div>
    </li>
  );
});

/** La mise en page d'un onglet ; les autres se voient au survol, au clic ou avec les flèches. */
function Apercu({
  trame: { nom, onglets, possible },
  grilles,
}: {
  trame: Trame;
  grilles: ReadonlyMap<string, GrilleTableau>;
}) {
  const [choisi, setChoisi] = useState(0);
  const [survole, setSurvole] = useState<number | null>(null);
  const rang = survole ?? choisi;
  const grille = grilles.get(onglets[rang]?.grille ?? "");
  const dessin = grille ? (
    <ApercuGrille
      grille={grille}
      className={classes("min-h-0 w-full flex-1", !possible && "opacity-50")}
    />
  ) : null;
  // Même hauteur avec ou sans onglets : les noms d'une rangée restent alignés.
  const cadre = "flex aspect-4/3 min-h-0 flex-col gap-2 rounded-sm bg-canvas-soft p-2";
  if (onglets.length < 2) return <div className={cadre}>{dessin}</div>;
  return (
    <Tabs.Root
      value={String(rang)}
      // Les flèches l'emportent sur une souris posée sur un autre onglet.
      onValueChange={(valeur) => {
        setSurvole(null);
        setChoisi(Number(valeur));
      }}
      className={cadre}
    >
      <Tabs.List
        aria-label={`Onglets de la trame ${nom}`}
        onPointerLeave={() => setSurvole(null)}
        className="relative z-10 flex flex-wrap gap-0.5 self-start"
      >
        {onglets.map(({ titre }, i) => (
          <Tabs.Trigger
            key={titre}
            value={String(i)}
            onPointerEnter={(event) => {
              if (event.pointerType === "mouse") setSurvole(i);
            }}
            // Déjà montré par le survol, l'onglet cliqué ne change pas la valeur : il se retient ici.
            onClick={() => setChoisi(i)}
            className={classes(
              "rounded-sm px-1 py-1 text-caption text-body hover:text-ink data-[state=active]:bg-canvas data-[state=active]:text-ink data-[state=active]:shadow-level-1",
              focusRing,
            )}
          >
            {titre}
          </Tabs.Trigger>
        ))}
      </Tabs.List>
      <Tabs.Content value={String(rang)} tabIndex={-1} className="flex min-h-0 flex-1 flex-col">
        {dessin}
      </Tabs.Content>
    </Tabs.Root>
  );
}

/** Quelques cartes vides, après un court délai : une lecture rapide ne clignote pas. */
function Attente() {
  return (
    <div aria-hidden className={classes("grid gap-4 sm:grid-cols-2 lg:grid-cols-3", APPARAIT_TARD)}>
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="h-72 rounded-md bg-canvas-soft-2 motion-safe:animate-pulse" />
      ))}
    </div>
  );
}
