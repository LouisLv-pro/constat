import { useEffect, useRef, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  definirGlossaire,
  definirTermes,
  ouvrirProjet,
  type ProjetOuvert,
  type TermeGlossaire,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import { ouvrirCreation, remplacerOuAjouter } from "./formulaires";
import {
  brouillonVide,
  enBrouillon,
  enTerme,
  memeBrouillonTerme,
  rangDuTerme,
  termeEnregistre,
  type BrouillonTerme,
} from "./termes";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
}

const champ = "grid gap-1 text-caption text-mute";

/** Rubrique « Glossaire » (notes et termes) avec garde des brouillons et formulaire en tête. */
export function RubriqueGlossaire({ projet, onChange }: Props) {
  const colonnes = projet.sources.flatMap((s) => s.colonnes.map((c) => `${s.table}.${c.nom}`));
  const termes = projet.termes;

  // Formulaire de création / édition d'un terme, placé au-dessus de la liste (spec 48).
  const [brouillonTerme, setBrouillonTerme] = useState<BrouillonTerme | null>(null);
  const [initialTerme, setInitialTerme] = useState<BrouillonTerme | null>(null);
  // `null` : nouveau terme ; sinon le terme modifié, tel qu'il était à l'ouverture.
  const [edite, setEdite] = useState<TermeGlossaire | null>(null);
  const [focusDemande, setFocusDemande] = useState(0);
  const premierChampRef = useRef<HTMLInputElement>(null);

  // Notes libres du glossaire.
  const [notes, setNotes] = useState(projet.glossaire);
  const [notesPrecedentes, setNotesPrecedentes] = useState(projet.glossaire);
  if (projet.glossaire !== notesPrecedentes) {
    const intact = notes === notesPrecedentes;
    setNotesPrecedentes(projet.glossaire);
    if (intact) setNotes(projet.glossaire);
  }

  const [occupe, setOccupe] = useState(false);
  const [erreurTermes, setErreurTermes] = useState<string | null>(null);
  const [enregistreTermes, setEnregistreTermes] = useState(false);
  const [erreurNotes, setErreurNotes] = useState<string | null>(null);
  const [enregistreNotes, setEnregistreNotes] = useState(false);

  useEffect(() => {
    if (focusDemande === 0) return;
    premierChampRef.current?.focus();
  }, [focusDemande]);

  const termeModifie =
    brouillonTerme !== null &&
    (initialTerme === null || !memeBrouillonTerme(initialTerme, brouillonTerme));
  const notesModifiees = notes !== projet.glossaire;

  async function enregistrerTermeCourant(): Promise<boolean> {
    if (!brouillonTerme) return true;
    const pret = enTerme(brouillonTerme);
    if (!pret.terme) {
      setErreurTermes("Saisis le nom du terme.");
      return false;
    }
    setOccupe(true);
    setErreurTermes(null);
    try {
      // Liste relue : l'agent a pu ajouter un terme depuis l'ouverture du formulaire.
      const { termes: courants } = await ouvrirProjet(projet.id);
      const rang = edite === null ? -1 : rangDuTerme(courants, edite);
      const enregistre = termeEnregistre(courants[rang], brouillonTerme);
      await definirTermes(projet.id, remplacerOuAjouter(courants, rang, enregistre));
      await onChange();
      setBrouillonTerme(null);
      setInitialTerme(null);
      setEdite(null);
      setEnregistreTermes(true);
      return true;
    } catch (e) {
      setErreurTermes(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  async function supprimerTerme(terme: TermeGlossaire) {
    setOccupe(true);
    setErreurTermes(null);
    setEnregistreTermes(false);
    try {
      const { termes: courants } = await ouvrirProjet(projet.id);
      const rang = rangDuTerme(courants, terme);
      await definirTermes(
        projet.id,
        courants.filter((_, i) => i !== rang),
      );
      await onChange();
      setEnregistreTermes(true);
    } catch (e) {
      setErreurTermes(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  async function enregistrerNotes(): Promise<boolean> {
    setOccupe(true);
    setErreurNotes(null);
    try {
      await definirGlossaire(projet.id, notes);
      await onChange();
      setEnregistreNotes(true);
      return true;
    } catch (e) {
      setErreurNotes(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  useDeclarerBrouillon("glossaire", {
    modifie: termeModifie || notesModifiees,
    enregistrer: async () => {
      if (termeModifie && !(await enregistrerTermeCourant())) return false;
      if (notesModifiees && !(await enregistrerNotes())) return false;
      return true;
    },
    abandonner: () => {
      setBrouillonTerme(null);
      setInitialTerme(null);
      setEdite(null);
      setNotes(projet.glossaire);
      setErreurTermes(null);
      setErreurNotes(null);
    },
  });

  function ouvrirNouveauTerme() {
    const ouverture = ouvrirCreation(brouillonVide, premierChampRef.current);
    setBrouillonTerme(ouverture.brouillon);
    setInitialTerme(brouillonVide());
    setEdite(null);
    setErreurTermes(null);
    setEnregistreTermes(false);
    setFocusDemande((n) => n + 1);
  }

  function ouvrirEditionTerme(terme: TermeGlossaire) {
    const copie = enBrouillon(terme);
    setBrouillonTerme(copie);
    setInitialTerme(enBrouillon(terme));
    setEdite(terme);
    setErreurTermes(null);
    setEnregistreTermes(false);
    setFocusDemande((n) => n + 1);
  }

  function soumettreTerme(event: FormEvent) {
    event.preventDefault();
    void enregistrerTermeCourant();
  }

  const suppression = useSuppression<TermeGlossaire>(supprimerTerme);
  // Un seul formulaire à la fois : en ouvrir un autre, ou supprimer un terme, attend sa fermeture.
  const lignesBloquees = occupe || brouillonTerme !== null;

  return (
    <>
      <ConfirmationSuppression
        suppression={suppression}
        nom={(t) => t.terme}
        texte={(t) => ({
          titre: `Supprimer le terme « ${t.terme} » ?`,
          perte:
            "Sa définition, sa formule et ses synonymes sont effacés : l'agent ne s'en servira plus.",
        })}
      />
      <section aria-labelledby="titre-termes" className="grid gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 id="titre-termes" className="text-body-sm-strong text-ink">
            Termes
          </h3>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={lignesBloquees}
            onClick={ouvrirNouveauTerme}
          >
            <Plus aria-hidden />
            Nouveau terme
          </Button>
        </div>

        {brouillonTerme ? (
          <form
            onSubmit={soumettreTerme}
            aria-label={edite === null ? "Nouveau terme" : "Modifier le terme"}
            className="grid gap-3 rounded-md border border-hairline p-3"
          >
            <label className={champ}>
              Terme
              <Input
                ref={premierChampRef}
                value={brouillonTerme.terme}
                onChange={(event) =>
                  setBrouillonTerme({ ...brouillonTerme, terme: event.target.value })
                }
                placeholder="CA net"
                aria-invalid={erreurTermes !== null}
                aria-describedby={erreurTermes ? "erreur-termes" : undefined}
                required
              />
            </label>
            <label className={champ}>
              Définition
              <Textarea
                value={brouillonTerme.definition}
                onChange={(event) =>
                  setBrouillonTerme({ ...brouillonTerme, definition: event.target.value })
                }
                placeholder="Définition métier"
                className="min-h-16 text-body-sm"
              />
            </label>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className={champ}>
                Synonymes (séparés par des virgules)
                <Input
                  value={brouillonTerme.synonymes}
                  onChange={(event) =>
                    setBrouillonTerme({ ...brouillonTerme, synonymes: event.target.value })
                  }
                  placeholder="chiffre d'affaires net, revenus"
                />
              </label>
              <label className={champ}>
                Formule
                <Input
                  value={brouillonTerme.formule}
                  onChange={(event) =>
                    setBrouillonTerme({ ...brouillonTerme, formule: event.target.value })
                  }
                  placeholder="montant_ht - remises"
                />
              </label>
            </div>
            {colonnes.length > 0 ? (
              <fieldset className="flex flex-wrap gap-x-3 gap-y-1">
                <legend className="mb-1 text-caption text-mute">Colonnes liées</legend>
                {colonnes.map((colonne) => (
                  <label key={colonne} className="flex items-center gap-1 text-caption text-ink">
                    <input
                      type="checkbox"
                      checked={brouillonTerme.colonnes.includes(colonne)}
                      onChange={(event) =>
                        setBrouillonTerme({
                          ...brouillonTerme,
                          colonnes: event.target.checked
                            ? [...brouillonTerme.colonnes, colonne]
                            : brouillonTerme.colonnes.filter((c) => c !== colonne),
                        })
                      }
                      className="size-4 accent-primary"
                    />
                    {colonne}
                  </label>
                ))}
              </fieldset>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" size="sm" disabled={occupe}>
                Enregistrer
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={occupe}
                onClick={() => {
                  setBrouillonTerme(null);
                  setInitialTerme(null);
                  setEdite(null);
                  setErreurTermes(null);
                }}
              >
                Annuler
              </Button>
            </div>
          </form>
        ) : null}
        {/* Sous le formulaire, pas sous la liste : un refus (terme en double) doit se voir. */}
        {erreurTermes ? (
          <p id="erreur-termes" role="alert" className="text-body-sm text-error-deep">
            {erreurTermes}
          </p>
        ) : null}

        {termes.length === 0 ? (
          <div className="rounded-md border border-hairline bg-canvas-soft p-3">
            <p className="text-body-sm text-mute">
              Aucun terme. Un terme lié à une colonne aide l'agent à la lire.
            </p>
          </div>
        ) : (
          <ul aria-label="Termes du glossaire" className="grid gap-2">
            {termes.map((t, index) => (
              <li
                key={`${t.terme}:${index}`}
                className="flex items-start justify-between gap-2 rounded-md border border-hairline p-3"
              >
                <div className="grid min-w-0 flex-1 gap-0.5">
                  <span className="text-body-sm-strong text-ink">{t.terme}</span>
                  {t.definition ? (
                    <span className="text-body-sm text-body">{t.definition}</span>
                  ) : null}
                  {t.synonymes.length > 0 || t.formule || t.colonnes.length > 0 || t.metrique ? (
                    <span className="text-caption text-mute">
                      {[
                        t.metrique ? `Métrique : ${t.metrique}` : "",
                        t.synonymes.length > 0 ? `Synonymes : ${t.synonymes.join(", ")}` : "",
                        t.formule ? `Formule : ${t.formule}` : "",
                        t.colonnes.length > 0 ? `Colonnes : ${t.colonnes.join(", ")}` : "",
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  ) : null}
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    disabled={lignesBloquees}
                    aria-label={`Modifier le terme ${t.terme}`}
                    onClick={() => ouvrirEditionTerme(t)}
                  >
                    <Pencil aria-hidden />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    disabled={lignesBloquees}
                    aria-label={`Supprimer le terme ${t.terme}`}
                    onClick={() => suppression.demander(t)}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}

        {enregistreTermes && !termeModifie ? (
          <p role="status" className="text-caption text-mute">
            Enregistré
          </p>
        ) : null}
      </section>

      <section aria-labelledby="titre-notes-glossaire" className="grid gap-2">
        <h3 id="titre-notes-glossaire" className="text-body-sm-strong text-ink">
          Notes
        </h3>
        <Textarea
          value={notes}
          onChange={(event) => {
            setNotes(event.target.value);
            setEnregistreNotes(false);
          }}
          aria-label="Notes du glossaire métier"
          aria-invalid={erreurNotes !== null}
          aria-describedby={erreurNotes ? "erreur-notes-glossaire" : undefined}
          placeholder="Définis les termes, les unités et les règles de calcul du projet."
          className="min-h-48 text-body-sm"
        />
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={occupe || !notesModifiees}
            onClick={() => void enregistrerNotes()}
          >
            Enregistrer les notes
          </Button>
          {enregistreNotes && !notesModifiees ? (
            <span role="status" className="text-caption text-mute">
              Enregistré
            </span>
          ) : null}
        </div>
        {erreurNotes ? (
          <p id="erreur-notes-glossaire" role="alert" className="text-body-sm text-error-deep">
            {erreurNotes}
          </p>
        ) : null}
      </section>
    </>
  );
}
