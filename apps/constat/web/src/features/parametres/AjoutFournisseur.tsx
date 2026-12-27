import { useId, useState, type RefObject } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { enregistrerCle } from "@/lib/cles";
import { essayerFournisseur } from "@/lib/fournisseurs";
import {
  ajouterFournisseur,
  catalogueFournisseur,
  testerCle,
  type TuileFournisseur,
} from "@/lib/projets";
import { useDernier } from "@/lib/useDernier";
import {
  enregistrerAjout,
  fermerAjout,
  identifiantDepuisNom,
  ID_COMPATIBLE,
  testerAjout,
  tuilesAjout,
  variablePersonnalise,
  type Annonce,
  type ResultatAjout,
  type SaisieAjout,
  type TuileAjout,
} from "./fournisseurs";
import { PastilleFournisseur } from "./PastilleFournisseur";

const SAISIE_VIDE: SaisieAjout = { sorte: "compatible", cle: "" };
const NOM_MIN = 2;
const NOM_MAX = 32;

/** La saisie de départ de l'étape 2, selon la tuile choisie. */
function saisieDepuis(tuile: TuileAjout): SaisieAjout {
  const registre = tuile.registre;
  if (!registre) return { sorte: "personnalise", nom: "", id: "", adresse: "", cle: "" };
  if (registre.variable_cle) {
    return {
      sorte: registre.sorte,
      fournisseur: registre.id,
      variable: registre.variable_cle,
      cle: "",
    };
  }
  return {
    sorte: registre.sorte,
    fournisseur: registre.id,
    nom: registre.nom,
    adresse: registre.adresse ?? "",
    cle: "",
  };
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tuiles: TuileFournisseur[];
  configures: readonly string[];
  /** Noms des natifs et préréglages déjà branchés, cités sous la grille. */
  dejaBranches: readonly string[];
  onEnregistre: (resultat: ResultatAjout) => void;
  /** Reprend le focus à la fermeture : la boîte n'a pas de déclencheur à elle. */
  retourFocus: RefObject<HTMLElement | null>;
}

/**
 * Boîte « Ajouter un fournisseur » (spec 72) : étape 1, choisir une tuile ; étape 2, connecter,
 * tester (rien n'est gardé) et enregistrer. La clé saisie reste dans l'état local de la boîte et
 * en est vidée à la fermeture, à l'enregistrement et à l'échec.
 */
export function AjoutFournisseur({
  open,
  onOpenChange,
  tuiles,
  configures,
  dejaBranches,
  onEnregistre,
  retourFocus,
}: Props) {
  const [recherche, setRecherche] = useState("");
  const [choix, setChoix] = useState<TuileAjout | null>(null);
  const [saisie, setSaisie] = useState<SaisieAjout>(SAISIE_VIDE);
  const lireSaisie = useDernier(saisie);
  const [idModifie, setIdModifie] = useState(false);
  const [annonce, setAnnonce] = useState<Annonce | null>(null);
  const [enTest, setEnTest] = useState(false);
  const [enregistrement, setEnregistrement] = useState(false);
  const idRecherche = useId();
  const idCle = useId();
  const idNom = useId();
  const idIdentifiant = useId();
  const idAdresse = useId();

  const visibles = tuilesAjout(tuiles, configures, recherche);

  function reinitialiser() {
    setSaisie((s) => fermerAjout(s));
    setRecherche("");
    setChoix(null);
    setIdModifie(false);
    setAnnonce(null);
  }

  function changerOuverture(suivant: boolean) {
    if (!suivant) reinitialiser();
    onOpenChange(suivant);
  }

  function choisir(tuile: TuileAjout) {
    setChoix(tuile);
    setSaisie(saisieDepuis(tuile));
    setIdModifie(false);
    setAnnonce(null);
  }

  function retour() {
    setSaisie((s) => fermerAjout(s));
    setChoix(null);
    setAnnonce(null);
  }

  async function tester() {
    setEnTest(true);
    setAnnonce(null);
    const { annonce: suivante } = await testerAjout(saisie, essayerFournisseur);
    // Le résultat ne vaut que pour ce qui a été essayé.
    const { adresse, cle } = lireSaisie();
    if (adresse === saisie.adresse && cle === saisie.cle) setAnnonce(suivante);
    setEnTest(false);
  }

  async function enregistrer() {
    setEnregistrement(true);
    setAnnonce(null);
    const variable = saisie.variable;
    const resultat = await enregistrerAjout(saisie, {
      ajouter: ajouterFournisseur,
      enregistrerCle,
      tester: () => (variable ? testerCle(variable) : Promise.resolve(null)),
      catalogue: catalogueFournisseur,
    });
    setEnregistrement(false);
    setSaisie((s) => ({ ...s, cle: resultat.champ }));
    if (resultat.ferme) {
      reinitialiser();
      onOpenChange(false);
      onEnregistre(resultat);
    } else if (resultat.erreur) {
      setAnnonce({ role: "alert", texte: resultat.erreur });
    }
  }

  const personnalise = saisie.sorte === "personnalise";
  const avecCle = Boolean(saisie.variable);
  const nomValide =
    !personnalise ||
    ((saisie.nom ?? "").trim().length >= NOM_MIN && (saisie.nom ?? "").trim().length <= NOM_MAX);
  const adresseRequise = personnalise || !avecCle;
  const complet =
    nomValide &&
    (!personnalise || Boolean(saisie.id)) &&
    (!adresseRequise || Boolean(saisie.adresse?.trim())) &&
    (!avecCle || saisie.cle.trim() !== "");
  const occupe = enTest || enregistrement;
  const registre = choix?.registre ?? null;

  return (
    <Dialog open={open} onOpenChange={changerOuverture}>
      <DialogContent
        className="gap-4 p-6 sm:max-w-xl"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          retourFocus.current?.focus();
        }}
      >
        {choix === null ? (
          <div className="grid gap-4 animate-in fade-in-0 duration-150 motion-reduce:animate-none">
            <div className="grid gap-1">
              <p className="font-mono text-caption-mono text-mute uppercase">Étape 1 sur 2</p>
              <DialogTitle className="text-display-sm text-ink">Ajouter un fournisseur</DialogTitle>
              <DialogDescription className="sr-only">
                Choisis un fournisseur à brancher.
              </DialogDescription>
            </div>
            <label htmlFor={idRecherche} className="sr-only">
              Chercher un fournisseur
            </label>
            <Input
              id={idRecherche}
              type="search"
              value={recherche}
              onChange={(e) => setRecherche(e.target.value)}
              placeholder="Chercher un fournisseur"
            />
            {visibles.length === 0 ? (
              <p className="text-body-sm text-mute">Aucun fournisseur ne correspond.</p>
            ) : (
              <ul className="grid grid-cols-1 gap-2 min-[400px]:grid-cols-2 sm:grid-cols-3">
                {visibles.map((tuile) => (
                  <li key={tuile.id}>
                    <button
                      type="button"
                      onClick={() => choisir(tuile)}
                      className={`grid h-full w-full gap-0.5 rounded-md border px-3 py-2.5 text-left outline-none hover:bg-canvas-soft-2 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 ${
                        tuile.id === ID_COMPATIBLE
                          ? "border-dashed border-hairline-strong"
                          : "border-hairline"
                      }`}
                    >
                      <span className="text-body-sm-strong text-ink">{tuile.nom}</span>
                      <span className="text-caption text-mute">{tuile.ligne}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {dejaBranches.length > 0 ? (
              <p className="text-caption text-mute">
                Déjà branchés, absents de la liste : {dejaBranches.join(", ")}.
              </p>
            ) : null}
            <div className="flex justify-end">
              <Button type="button" variant="outline" onClick={() => changerOuverture(false)}>
                Annuler
              </Button>
            </div>
          </div>
        ) : (
          <form
            className="grid gap-4 animate-in fade-in-0 duration-150 motion-reduce:animate-none"
            onSubmit={(event) => {
              event.preventDefault();
              if (complet && !occupe) void enregistrer();
            }}
          >
            <div className="grid gap-1">
              <p className="font-mono text-caption-mono text-mute uppercase">Étape 2 sur 2</p>
              <DialogTitle className="text-display-sm text-ink">
                {registre ? `Connecter ${registre.nom}` : "Compatible OpenAI"}
              </DialogTitle>
              <DialogDescription className="sr-only">
                Renseigne la connexion, teste-la si tu veux, puis enregistre.
              </DialogDescription>
            </div>

            {personnalise ? (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="grid gap-1.5">
                    <label htmlFor={idNom} className="text-body-sm-strong text-ink">
                      Nom
                    </label>
                    <Input
                      id={idNom}
                      value={saisie.nom ?? ""}
                      maxLength={NOM_MAX}
                      autoFocus
                      onChange={(e) => {
                        const nom = e.target.value;
                        setSaisie((s) => ({
                          ...s,
                          nom,
                          id: idModifie ? s.id : identifiantDepuisNom(nom),
                        }));
                      }}
                    />
                  </div>
                  <div className="grid gap-1.5">
                    <label htmlFor={idIdentifiant} className="text-body-sm-strong text-ink">
                      Identifiant
                    </label>
                    <Input
                      id={idIdentifiant}
                      value={saisie.id ?? ""}
                      maxLength={NOM_MAX}
                      spellCheck={false}
                      className="font-mono"
                      onChange={(e) => {
                        setIdModifie(true);
                        const id = e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "");
                        setSaisie((s) => ({ ...s, id }));
                      }}
                    />
                  </div>
                </div>
              </>
            ) : null}

            {adresseRequise ? (
              <div className="grid gap-1.5">
                <label htmlFor={idAdresse} className="text-body-sm-strong text-ink">
                  Adresse
                </label>
                <Input
                  id={idAdresse}
                  value={saisie.adresse ?? ""}
                  spellCheck={false}
                  placeholder="https://exemple.com/v1"
                  className="font-mono"
                  onChange={(e) => {
                    const adresse = e.target.value;
                    setAnnonce(null);
                    setSaisie((s) => ({ ...s, adresse }));
                  }}
                />
              </div>
            ) : null}

            {avecCle || personnalise ? (
              <div className="grid gap-1.5">
                <label htmlFor={idCle} className="text-body-sm-strong text-ink">
                  Clé{" "}
                  {saisie.variable ? (
                    <span className="font-mono text-caption-mono text-mute">{saisie.variable}</span>
                  ) : (
                    <span className="text-body-sm text-mute">(facultative)</span>
                  )}
                </label>
                <Input
                  id={idCle}
                  type="password"
                  autoComplete="new-password"
                  spellCheck={false}
                  autoFocus={avecCle}
                  value={saisie.cle}
                  placeholder="Colle la clé ici"
                  onChange={(e) => {
                    const cle = e.target.value;
                    setAnnonce(null);
                    setSaisie((s) => ({ ...s, cle }));
                  }}
                />
                {registre?.page_cles ? (
                  <a
                    href={registre.page_cles}
                    target="_blank"
                    rel="noreferrer"
                    className="justify-self-start text-caption text-link-deep underline-offset-2 hover:underline"
                  >
                    Où trouver cette clé ?
                  </a>
                ) : null}
                {personnalise && saisie.id ? (
                  <p className="text-caption text-mute">
                    Rangée sous <span className="font-mono">{variablePersonnalise(saisie.id)}</span>{" "}
                    dans le trousseau.
                  </p>
                ) : null}
              </div>
            ) : null}

            {annonce ? (
              <p
                role={annonce.role}
                className={`flex items-center gap-2 text-body-sm ${
                  annonce.role === "alert" ? "text-error-deep" : "text-ink"
                }`}
              >
                <PastilleFournisseur pastille={annonce.role === "alert" ? "error" : "success"} />
                {annonce.texte}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-2">
              <Button type="button" variant="ghost" disabled={occupe} onClick={retour}>
                Retour
              </Button>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={occupe || (adresseRequise && !saisie.adresse?.trim())}
                  onClick={() => void tester()}
                >
                  {enTest ? "Test en cours…" : "Tester"}
                </Button>
                <Button type="submit" disabled={!complet || occupe}>
                  {enregistrement ? "Enregistrement…" : "Enregistrer"}
                </Button>
              </div>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
