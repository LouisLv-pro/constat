import { useRef, useState, type DragEvent } from "react";
import { ImagePlus, Trash2, Upload } from "lucide-react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  definirLogo,
  definirMarque,
  supprimerMarque,
  type Marque as FicheMarque,
  type ResultatMarque,
} from "@/lib/projets";
import { cn } from "@/lib/utils";
import { policeDisponible } from "@/features/visionneuse/polices";
import { MarqueDepuisSite } from "./MarqueDepuisSite";
import { messageErreur } from "@/lib/ui";

interface Props {
  projet: string;
  marque: FicheMarque | null;
  onChange: () => Promise<void>;
}

const FORMAT_COULEUR = /^#[0-9A-Fa-f]{6}$/;

const ROLES: { cle: "primary" | "accent" | "text" | "background"; libelle: string }[] = [
  { cle: "primary", libelle: "Primaire" },
  { cle: "accent", libelle: "Accent" },
  { cle: "text", libelle: "Texte" },
  { cle: "background", libelle: "Fond" },
];

// Les couleurs viennent des données du projet : seul endroit où un style en ligne est permis.
// Le format est validé avant de l'appliquer, une autre valeur donne une pastille vide.
function Pastille({ libelle, couleur }: { libelle: string; couleur: string }) {
  const valide = FORMAT_COULEUR.test(couleur);
  return (
    <li className="flex items-center gap-2">
      <span
        aria-hidden
        className="size-5 shrink-0 rounded-sm border border-hairline-strong"
        style={valide ? { backgroundColor: couleur } : undefined}
      />
      <span className="text-caption text-ink">{libelle}</span>
      <span className="text-caption text-mute">{couleur}</span>
    </li>
  );
}

/** Polices nommées par la marque et absentes du jeu embarqué, sans doublon. */
function policesAbsentes(marque: FicheMarque): string[] {
  const noms = [marque.fonts?.heading, marque.fonts?.body]
    .map((nom) => (typeof nom === "string" ? nom.trim() : ""))
    .filter((nom) => nom !== "" && policeDisponible(nom) === null);
  return [...new Set(noms)];
}

function Apercu({ marque }: { marque: FicheMarque }) {
  const absentes = policesAbsentes(marque);
  return (
    <div className="grid gap-2 rounded-sm bg-canvas-soft p-2">
      <p className="truncate text-body-sm-strong text-ink">{marque.name}</p>
      <ul aria-label="Couleurs de la marque" className="grid grid-cols-2 gap-x-3 gap-y-1">
        {ROLES.map(({ cle, libelle }) => {
          const couleur = marque.colors[cle];
          return couleur ? <Pastille key={cle} libelle={libelle} couleur={couleur} /> : null;
        })}
      </ul>
      {marque.series && marque.series.length > 0 ? (
        // Spec 55 : palette des graphiques, calculée par l'agent depuis la marque.
        <div className="grid gap-1">
          <p className="text-caption text-mute">Séries des graphiques</p>
          <ul aria-label="Palette des séries" className="flex flex-wrap gap-1.5">
            {marque.series.map((couleur, i) => (
              <li key={`${i}-${couleur}`} title={couleur}>
                <span
                  aria-hidden
                  className="block size-5 rounded-sm border border-hairline-strong"
                  style={FORMAT_COULEUR.test(couleur) ? { backgroundColor: couleur } : undefined}
                />
                <span className="sr-only">{couleur}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-caption">
        <dt className="text-mute">Titres</dt>
        <dd className="min-w-0 truncate text-ink">{marque.fonts?.heading ?? "Par défaut"}</dd>
        <dt className="text-mute">Texte</dt>
        <dd className="min-w-0 truncate text-ink">{marque.fonts?.body ?? "Par défaut"}</dd>
        <dt className="text-mute">Mode</dt>
        <dd className="text-ink">{marque.isDark ? "Sombre" : "Clair"}</dd>
        <dt className="text-mute">Logo</dt>
        <dd className="text-ink">{marque.logo?.light ? "Enregistré" : "Aucun"}</dd>
      </dl>
      {absentes.length > 0 ? (
        // Spec 88 : une police hors du jeu embarqué retombe sur Geist dans le support.
        <ul aria-label="Polices non disponibles" className="grid gap-0.5">
          {absentes.map((nom) => (
            <li key={nom} className="text-caption text-body">
              {nom} : police non disponible, Geist la remplace.
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function Marque({ projet, marque, onChange }: Props) {
  const entreeMarque = useRef<HTMLInputElement>(null);
  const entreeLogo = useRef<HTMLInputElement>(null);
  const [survol, setSurvol] = useState(false);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [avertissements, setAvertissements] = useState<string[]>([]);

  async function agir(action: () => Promise<ResultatMarque | null>) {
    setOccupe(true);
    setErreur(null);
    try {
      const resultat = await action();
      setAvertissements(resultat?.avertissements ?? []);
      await onChange();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  function deposerMarque(fichiers: File[]) {
    const fichier = fichiers[0];
    if (fichier) void agir(() => definirMarque(projet, fichier));
  }

  function deposerLogo(fichiers: File[]) {
    const fichier = fichiers[0];
    if (fichier) void agir(() => definirLogo(projet, fichier));
  }

  function surDepot(event: DragEvent) {
    event.preventDefault();
    setSurvol(false);
    deposerMarque([...event.dataTransfer.files]);
  }

  const champs = (
    <>
      <input
        ref={entreeMarque}
        type="file"
        accept=".md,.json"
        hidden
        aria-label="Choisir un fichier design ou un marque.json"
        onChange={(event) => {
          deposerMarque([...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />
      <input
        ref={entreeLogo}
        type="file"
        accept=".svg,.png"
        hidden
        aria-label="Choisir un logo (SVG ou PNG)"
        onChange={(event) => {
          deposerLogo([...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />
    </>
  );

  return (
    <>
      {champs}
      {marque ? (
        <div className="grid items-start gap-6 sm:grid-cols-2">
          <Apercu marque={marque} />
          <div className="grid justify-items-start gap-3">
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="outline"
                disabled={occupe}
                onClick={() => entreeMarque.current?.click()}
              >
                <Upload aria-hidden />
                Remplacer
              </Button>
              <Button
                type="button"
                variant="outline"
                disabled={occupe}
                onClick={() => entreeLogo.current?.click()}
              >
                <ImagePlus aria-hidden />
                {marque.logo?.light ? "Remplacer le logo" : "Ajouter un logo"}
              </Button>
            </div>
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  disabled={occupe}
                  className="justify-self-start"
                >
                  <Trash2 aria-hidden />
                  Retirer la marque
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent size="sm">
                <AlertDialogHeader>
                  <AlertDialogTitle>Retirer la marque ?</AlertDialogTitle>
                  <AlertDialogDescription>
                    « {marque.name} » et son logo seront supprimés. Les prochains supports sortiront
                    en marque neutre. Les supports déjà produits restent.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Annuler</AlertDialogCancel>
                  <AlertDialogAction
                    variant="destructive"
                    onClick={() => void agir(() => supprimerMarque(projet).then(() => null))}
                  >
                    Retirer
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </div>
        </div>
      ) : (
        <>
          <p className="text-body-sm text-mute">
            Aucune marque : les supports sortent en marque neutre.
          </p>
          <div
            onDragOver={(event) => {
              event.preventDefault();
              setSurvol(true);
            }}
            onDragLeave={() => setSurvol(false)}
            onDrop={surDepot}
            className={cn(
              "grid justify-items-start gap-1 rounded-md border border-dashed border-hairline-strong p-3 transition-colors motion-reduce:transition-none",
              survol && "border-ink bg-canvas-soft",
            )}
          >
            <Button
              type="button"
              variant="outline"
              disabled={occupe}
              onClick={() => entreeMarque.current?.click()}
            >
              <Upload aria-hidden />
              {occupe ? "Lecture en cours" : "Ajouter une marque"}
            </Button>
            <p className="text-caption text-mute">
              ou glisse un fichier design (.md) ou un marque.json ici
            </p>
          </div>
        </>
      )}
      <MarqueDepuisSite
        projet={projet}
        aMarque={marque !== null}
        onChange={onChange}
        onResultat={(resultat) => setAvertissements(resultat.avertissements)}
      />
      {avertissements.length > 0 ? (
        <ul role="status" aria-label="Avertissements" className="grid gap-1">
          {avertissements.map((avertissement) => (
            <li key={avertissement} className="text-caption text-body">
              {avertissement}
            </li>
          ))}
        </ul>
      ) : null}
      {erreur ? (
        <p role="alert" className="whitespace-pre-line break-words text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      <p className="text-caption text-mute">
        La marque habille tout le support, graphiques compris. Les couleurs de sens (favorable,
        défavorable) n'en viennent pas.
      </p>
    </>
  );
}
