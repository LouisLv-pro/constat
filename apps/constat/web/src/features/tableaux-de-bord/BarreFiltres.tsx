import { lazy, Suspense, useState } from "react";
import { Check, ChevronDown, TriangleAlert } from "lucide-react";
import type { DateRange } from "react-day-picker";
import { Button } from "@/components/ui/button";
import {
  Command,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { ChoixFiltre, FiltreLu, FiltrePeriode, FiltreValeurs } from "@/lib/projets";
import { classes, inactif } from "@/lib/ui";
import {
  basculerValeur,
  chercherOptions,
  ecrireJour,
  lireJour,
  noteFiltre,
  periodeChoisie,
  PERIODES,
  plageLisible,
  resumeFiltre,
  valeursCochees,
} from "./filtres";
import { EchecChargement, GardeChargement } from "./GardeChargement";

// Chargé à la première ouverture d'une période : la bibliothèque du calendrier ne sert qu'ici.
const CalendrierPlage = lazy(() => import("./CalendrierPlage"));

type Choisir = (id: string, valeur: ChoixFiltre) => void;

/** Les filtres du tableau, sur une rangée au-dessus de ce qu'ils règlent, et ce qui ne va pas. */
export function BarreFiltres({
  filtres,
  choix,
  onChoisir,
  onReinitialiser,
}: {
  filtres: readonly FiltreLu[];
  choix: Readonly<Record<string, ChoixFiltre>>;
  onChoisir: Choisir;
  onReinitialiser: () => void;
}) {
  // Un choix gardé peut viser un filtre retiré ou désactivé depuis : il ne compte pas.
  const touches = filtres.some((filtre) => filtre.actif && choix[filtre.id] !== undefined);
  const notes = filtres.flatMap((filtre) => {
    const texte = noteFiltre(filtre);
    return texte ? [{ id: filtre.id, texte }] : [];
  });
  return (
    <div className="grid shrink-0 gap-2 border-b border-hairline px-4 py-2">
      <div role="group" aria-label="Filtres" className="flex flex-wrap items-center gap-2">
        {filtres.map((filtre) =>
          filtre.genre === "valeurs" ? (
            <ChoixValeurs
              key={filtre.id}
              filtre={filtre}
              choix={choix[filtre.id]}
              onChoisir={onChoisir}
            />
          ) : (
            <ChoixPeriode
              key={filtre.id}
              filtre={filtre}
              choix={choix[filtre.id]}
              onChoisir={onChoisir}
            />
          ),
        )}
        {/* Toujours là, inactif sans choix : il ne s'en va pas sous le focus. */}
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-disabled={!touches}
          className={inactif}
          onClick={() => {
            if (touches) onReinitialiser();
          }}
        >
          Réinitialiser
        </Button>
      </div>
      {notes.length > 0 ? (
        <ul className="grid gap-1">
          {notes.map(({ id, texte }) => (
            <li
              key={id}
              id={`note-filtre-${id}`}
              className="flex items-start gap-1.5 text-caption text-body"
            >
              <TriangleAlert aria-hidden className="mt-px size-3.5 shrink-0 text-warning-deep" />
              <span className="min-w-0 wrap-break-word">{texte}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Le bouton d'un filtre : son libellé et ce qu'il retient. */
function Declencheur({ filtre, resume }: { filtre: FiltreLu; resume: string | null }) {
  return (
    <PopoverTrigger asChild>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={!filtre.actif}
        aria-describedby={filtre.actif ? undefined : `note-filtre-${filtre.id}`}
        className="max-w-full"
      >
        <span className="min-w-0 truncate">
          {resume ? `${filtre.libelle} : ${resume}` : filtre.libelle}
        </span>
        <ChevronDown aria-hidden />
      </Button>
    </PopoverTrigger>
  );
}

/** Liste à cocher, avec recherche. Chaque case s'applique tout de suite. */
function ChoixValeurs({
  filtre,
  choix,
  onChoisir,
}: {
  filtre: FiltreValeurs;
  choix: ChoixFiltre | undefined;
  onChoisir: Choisir;
}) {
  const [requete, setRequete] = useState("");
  const cochees = valeursCochees(filtre, choix);
  const ensemble = new Set(cochees);
  const options = chercherOptions(filtre.options, requete);
  return (
    <Popover onOpenChange={(ouvert) => ouvert && setRequete("")}>
      <Declencheur filtre={filtre} resume={resumeFiltre(filtre, choix)} />
      <PopoverContent
        align="start"
        aria-label={`Filtre ${filtre.libelle}`}
        className="overflow-hidden p-0 dark:border dark:border-hairline"
      >
        {/* La recherche ignore les accents : la nôtre, pas celle de `cmdk`. */}
        {/* `label`, pas `aria-label`, que `cmdk` remplace : celui de `Command` nomme le champ. */}
        <Command
          shouldFilter={false}
          label={`Chercher dans ${filtre.libelle}`}
          className="bg-transparent"
        >
          <CommandInput value={requete} onValueChange={setRequete} placeholder="Chercher" />
          <CommandList
            label={filtre.libelle}
            aria-multiselectable
            className="max-h-72 overscroll-contain p-1"
          >
            {options.length === 0 ? (
              <p className="px-2 py-1.5 text-body-sm text-mute">Aucune valeur.</p>
            ) : (
              <CommandGroup>
                {options.map(({ valeur, lignes }) => (
                  <CommandItem
                    key={valeur}
                    // Entre guillemets : `cmdk` ôte les espaces des bouts, deux valeurs se confondraient.
                    value={JSON.stringify(valeur)}
                    aria-checked={ensemble.has(valeur)}
                    onSelect={() =>
                      onChoisir(filtre.id, { valeurs: basculerValeur(cochees, valeur) })
                    }
                  >
                    <Case cochee={ensemble.has(valeur)} />
                    <span className="min-w-0 flex-1 text-body-sm wrap-break-word text-ink">
                      {valeur}
                    </span>
                    <span className="text-caption text-mute tabular-nums">
                      {lignes.toLocaleString("fr-FR")}
                      <span className="sr-only">{lignes > 1 ? " lignes" : " ligne"}</span>
                    </span>
                  </CommandItem>
                ))}
              </CommandGroup>
            )}
          </CommandList>
        </Command>
        <div className="border-t border-hairline p-1">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-disabled={cochees.length === 0}
            className={classes("w-full justify-start", inactif)}
            onClick={() => {
              if (cochees.length > 0) onChoisir(filtre.id, { valeurs: [] });
            }}
          >
            Tout afficher
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** Case dessinée : la ligne entière est l'option, son état est dit par `aria-checked`. */
function Case({ cochee }: { cochee: boolean }) {
  return (
    <span
      aria-hidden
      className={classes(
        "grid size-4 shrink-0 place-items-center rounded-xs border",
        cochee ? "border-primary bg-primary text-on-primary" : "border-hairline-strong bg-canvas",
      )}
    >
      {cochee ? <Check className="size-3" /> : null}
    </span>
  );
}

/** Préréglages, appliqués d'un clic, et « du… au… » choisi sur un calendrier. */
function ChoixPeriode({
  filtre,
  choix,
  onChoisir,
}: {
  filtre: FiltrePeriode;
  choix: ChoixFiltre | undefined;
  onChoisir: Choisir;
}) {
  const [ouvert, setOuvert] = useState(false);
  const [plage, setPlage] = useState<DateRange | undefined>(undefined);
  const choisie = periodeChoisie(filtre, choix);
  const prereglage = "periode" in choisie ? choisie.periode : null;

  function basculer(suivant: boolean) {
    // Le calendrier part de la période en place : celle que l'agent a calculée, dates comprises.
    if (suivant) {
      const [debut, fin] =
        "debut" in choisie ? [choisie.debut, choisie.fin] : [filtre.debut, filtre.fin];
      const du = lireJour(debut);
      setPlage(du ? { from: du, to: lireJour(fin) } : undefined);
    }
    setOuvert(suivant);
  }
  function appliquer(valeur: ChoixFiltre) {
    setOuvert(false);
    onChoisir(filtre.id, valeur);
  }

  const complete = plage?.from && plage.to ? { debut: plage.from, fin: plage.to } : null;
  return (
    <Popover open={ouvert} onOpenChange={basculer}>
      <Declencheur filtre={filtre} resume={resumeFiltre(filtre, choix)} />
      <PopoverContent
        align="start"
        aria-label={`Filtre ${filtre.libelle}`}
        className="max-h-(--radix-popover-content-available-height) w-auto max-w-(--radix-popover-content-available-width) flex-row flex-wrap overflow-y-auto p-0 dark:border dark:border-hairline"
      >
        <div role="group" aria-label="Périodes" className="grid flex-1 content-start gap-0.5 p-1">
          {PERIODES.map(({ id, libelle }) => (
            <Button
              key={id}
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={prereglage === id}
              className="justify-between gap-4"
              onClick={() => appliquer({ periode: id })}
            >
              {libelle}
              <Check aria-hidden className={prereglage === id ? undefined : "invisible"} />
            </Button>
          ))}
        </div>
        {filtre.bornes ? (
          <div className="grid content-start gap-2 border-l border-hairline p-3">
            <GardeChargement echec={<EchecChargement quoi="Le calendrier" />}>
              <Suspense fallback={<div aria-hidden className="h-64 w-56" />}>
                <CalendrierPlage bornes={filtre.bornes} plage={plage} onPlage={setPlage} />
              </Suspense>
            </GardeChargement>
            <div className="flex items-center justify-between gap-2">
              <p role="status" className="text-caption text-body first-letter:uppercase">
                {complete
                  ? plageLisible(ecrireJour(complete.debut), ecrireJour(complete.fin))
                  : "Choisis un début et une fin."}
              </p>
              <Button
                type="button"
                size="sm"
                disabled={!complete}
                onClick={() => {
                  if (!complete) return;
                  appliquer({ debut: ecrireJour(complete.debut), fin: ecrireJour(complete.fin) });
                }}
              >
                Appliquer
              </Button>
            </div>
          </div>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}
