import { useEffect, useRef, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2, Upload } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  definirEvenements,
  importerEvenements,
  ouvrirProjet,
  type Evenement,
  type LigneRefusee,
  type ProjetOuvert,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import { ouvrirCreation, remplacerOuAjouter } from "./formulaires";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
}

interface Brouillon {
  debut: string;
  fin: string;
  titre: string;
  mesures: string;
  description: string;
}

const VIDE: Brouillon = { debut: "", fin: "", titre: "", mesures: "", description: "" };

function enBrouillon(e: Evenement): Brouillon {
  return {
    debut: e.debut,
    fin: e.fin ?? "",
    titre: e.titre,
    mesures: e.mesures.join(", "),
    description: e.description,
  };
}

function enEvenement(b: Brouillon, id?: number): Evenement {
  return {
    ...(id === undefined ? {} : { id }),
    debut: b.debut.trim(),
    fin: b.fin.trim() || null,
    titre: b.titre.trim(),
    description: b.description.trim(),
    mesures: b.mesures
      .split(",")
      .map((m) => m.trim())
      .filter(Boolean),
  };
}

function libellePeriode(e: Evenement): string {
  return e.fin && e.fin !== e.debut ? `${e.debut} → ${e.fin}` : e.debut;
}

const champ = "grid gap-1 text-caption text-mute";

export function RubriqueEvenements({ projet, onChange }: Props) {
  // Spec 107 : du plus récent au plus ancien, à l'écran seulement (dates ISO, complètes ou non).
  const evenements = [...(projet.evenements ?? [])].sort((a, b) => b.debut.localeCompare(a.debut));
  const [brouillon, setBrouillon] = useState<Brouillon | null>(null);
  const [initialBrouillon, setInitialBrouillon] = useState<Brouillon | null>(null);
  // `null` : nouvel événement ; sinon celui de la ligne modifiée, retrouvé par son `id`.
  const [edite, setEdite] = useState<Evenement | null>(null);
  const [focusDemande, setFocusDemande] = useState(0);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enregistre, setEnregistre] = useState(false);
  const [refusees, setRefusees] = useState<LigneRefusee[] | null>(null);
  const [importees, setImportees] = useState<string | null>(null);
  const entree = useRef<HTMLInputElement>(null);
  const champDebutRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (focusDemande === 0) return;
    champDebutRef.current?.focus();
  }, [focusDemande]);

  /** `changer` reçoit le journal relu : l'agent a pu y ajouter un événement depuis l'ouverture. */
  async function enregistrer(changer: (courants: Evenement[]) => Evenement[]): Promise<boolean> {
    setOccupe(true);
    setErreur(null);
    try {
      const { evenements: courants = [] } = await ouvrirProjet(projet.id);
      await definirEvenements(projet.id, changer(courants));
      await onChange();
      setEnregistre(true);
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  async function enregistrerFormulaire(): Promise<boolean> {
    if (!brouillon) return true;
    const nouveau = enEvenement(brouillon, edite?.id);
    const ok = await enregistrer((courants) => {
      const rang = edite === null ? -1 : courants.findIndex((e) => e.id === edite.id);
      return remplacerOuAjouter(courants, rang, nouveau);
    });
    if (ok) {
      setBrouillon(null);
      setInitialBrouillon(null);
      setEdite(null);
    }
    return ok;
  }

  async function valider(event: FormEvent) {
    event.preventDefault();
    await enregistrerFormulaire();
  }

  const modifie =
    brouillon !== null &&
    initialBrouillon !== null &&
    (brouillon.debut !== initialBrouillon.debut ||
      brouillon.fin !== initialBrouillon.fin ||
      brouillon.titre !== initialBrouillon.titre ||
      brouillon.mesures !== initialBrouillon.mesures ||
      brouillon.description !== initialBrouillon.description);

  useDeclarerBrouillon("contexte-metier", {
    modifie,
    enregistrer: enregistrerFormulaire,
    abandonner: () => {
      setBrouillon(null);
      setInitialBrouillon(null);
      setEdite(null);
      setErreur(null);
    },
  });

  function ouvrirNouvelEvenement() {
    setErreur(null);
    setEnregistre(false);
    const ouverture = ouvrirCreation(() => ({ ...VIDE }), champDebutRef.current);
    setBrouillon(ouverture.brouillon);
    setInitialBrouillon({ ...VIDE });
    setEdite(null);
    setFocusDemande((n) => n + 1);
  }

  async function importer(fichiers: File[]) {
    const fichier = fichiers[0];
    if (!fichier) return;
    setOccupe(true);
    setErreur(null);
    setRefusees(null);
    setImportees(null);
    try {
      const compte = await importerEvenements(projet.id, fichier);
      await onChange();
      setRefusees(compte.refusees);
      setImportees(`${fichier.name} : ${compte.ajoutees} ajouté${compte.ajoutees > 1 ? "s" : ""}`);
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  const suppression = useSuppression<Evenement>(({ id }) =>
    enregistrer((courants) => courants.filter((e) => e.id !== id)),
  );
  // Un seul formulaire à la fois : en ouvrir un autre, ou supprimer une ligne, attend sa fermeture.
  const lignesBloquees = occupe || brouillon !== null;

  return (
    <>
      <ConfirmationSuppression suppression={suppression} genre="evenement" nom={(e) => e.titre} />
      <p className="text-body-sm text-mute">
        Le journal des événements datés du métier (promotion, panne, règle resserrée). Devant une
        hausse ou une chute, l'agent voit ceux de la période et peut les citer. Dates au format
        AAAA-MM-JJ ou AAAA-MM.
      </p>

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={lignesBloquees}
          onClick={ouvrirNouvelEvenement}
        >
          <Plus aria-hidden />
          Ajouter un événement
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe}
          onClick={() => entree.current?.click()}
        >
          <Upload aria-hidden />
          Importer un CSV
        </Button>
        <input
          ref={entree}
          type="file"
          accept=".csv"
          hidden
          aria-label="Choisir un fichier CSV d'événements"
          onChange={(event) => {
            void importer([...(event.target.files ?? [])]);
            event.target.value = "";
          }}
        />
      </div>

      {brouillon ? (
        <form
          onSubmit={(event) => void valider(event)}
          aria-label={edite === null ? "Nouvel événement" : "Modifier l'événement"}
          className="grid gap-3 rounded-md border border-hairline p-3"
        >
          <div className="grid grid-cols-2 gap-3">
            <label className={champ}>
              Début
              <Input
                ref={champDebutRef}
                value={brouillon.debut}
                onChange={(e) => setBrouillon({ ...brouillon, debut: e.target.value })}
                placeholder="2026-03-01"
                aria-invalid={erreur !== null}
                aria-describedby={erreur ? "erreur-evenements" : undefined}
                required
              />
            </label>
            <label className={champ}>
              Fin (facultative)
              <Input
                value={brouillon.fin}
                onChange={(e) => setBrouillon({ ...brouillon, fin: e.target.value })}
                placeholder="2026-03-15"
              />
            </label>
          </div>
          <label className={champ}>
            Titre
            <Input
              value={brouillon.titre}
              onChange={(e) => setBrouillon({ ...brouillon, titre: e.target.value })}
              maxLength={120}
              required
            />
          </label>
          <label className={champ}>
            Mesures concernées, séparées par une virgule
            <Input
              value={brouillon.mesures}
              onChange={(e) => setBrouillon({ ...brouillon, mesures: e.target.value })}
              placeholder="ca, ventes.montant"
            />
          </label>
          <label className={champ}>
            Description
            <Textarea
              value={brouillon.description}
              onChange={(e) => setBrouillon({ ...brouillon, description: e.target.value })}
              maxLength={500}
              rows={3}
            />
          </label>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={occupe}>
              Enregistrer
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={occupe}
              onClick={() => {
                setBrouillon(null);
                setInitialBrouillon(null);
                setEdite(null);
                setErreur(null);
              }}
            >
              Annuler
            </Button>
          </div>
        </form>
      ) : null}

      {evenements.length === 0 ? (
        <div className="grid justify-items-start gap-2 rounded-md border border-hairline bg-canvas-soft p-3">
          <p className="text-body-sm text-mute">
            Aucun événement. Exemple : « 2026-03-01 au 2026-03-15, Promotion de printemps, mesure ca
            ».
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={lignesBloquees}
            onClick={ouvrirNouvelEvenement}
          >
            <Plus aria-hidden />
            Ajouter un événement
          </Button>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-body-sm">
            <caption className="sr-only">Journal des événements</caption>
            <thead className="text-caption text-mute">
              <tr>
                <th scope="col" className="py-1 pr-3 font-normal">
                  Période
                </th>
                <th scope="col" className="py-1 pr-3 font-normal">
                  Titre
                </th>
                <th scope="col" className="py-1 pr-3 font-normal">
                  Mesures
                </th>
                <th scope="col" className="py-1 pr-3 font-normal">
                  Description
                </th>
                <th scope="col" className="py-1 font-normal">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {evenements.map((e, index) => (
                <tr key={e.id ?? index} className="border-t border-hairline align-top">
                  <td className="py-2 pr-3 whitespace-nowrap text-ink">{libellePeriode(e)}</td>
                  <td className="py-2 pr-3 text-ink">{e.titre}</td>
                  <td className="py-2 pr-3 text-mute">{e.mesures.join(", ")}</td>
                  <td className="max-w-48 py-2 pr-3 text-mute">{e.description}</td>
                  <td className="py-1 whitespace-nowrap">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      disabled={lignesBloquees}
                      aria-label={`Modifier ${e.titre}`}
                      onClick={() => {
                        const b = enBrouillon(e);
                        setBrouillon(b);
                        setInitialBrouillon({ ...b });
                        setEdite(e);
                        setEnregistre(false);
                        setFocusDemande((n) => n + 1);
                      }}
                    >
                      <Pencil aria-hidden />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      disabled={lignesBloquees}
                      aria-label={`Supprimer ${e.titre}`}
                      onClick={() => suppression.demander(e)}
                    >
                      <Trash2 aria-hidden />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {importees ? (
        <p role="status" className="text-body-sm text-mute">
          {refusees && refusees.length > 0
            ? `${importees}, ${refusees.length} ${refusees.length > 1 ? "lignes refusées" : "ligne refusée"}.`
            : `${importees}.`}
        </p>
      ) : null}
      {refusees && refusees.length > 0 ? (
        <ul className="grid list-disc gap-1 rounded-sm bg-warning-soft p-3 pl-8 text-body-sm text-warning-deep">
          {refusees.map((r) => (
            <li key={`${r.ligne}:${r.raison}`}>
              Ligne {r.ligne} : {r.raison}
            </li>
          ))}
        </ul>
      ) : null}
      {enregistre && !modifie ? (
        <p role="status" className="text-caption text-mute">
          Enregistré
        </p>
      ) : null}
      {erreur ? (
        <p id="erreur-evenements" role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );
}
