import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { definirCalendrier, type Calendrier, type ProjetOuvert } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import {
  calendrierModifie,
  DEBUTS_SEMAINE,
  lireCalendrier,
  NOMS_MOIS,
  phraseExercice,
} from "./calendrier";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import type { DeclarationBrouillon } from "./gardeBrouillons";

/**
 * Brouillon du calendrier du projet (spec 50). L'état et la déclaration à la garde des brouillons
 * (spec 48) sont tenus par la rubrique Données, qui fusionne cette déclaration avec celle de la
 * fiche de source : la garde ne connaît qu'une déclaration par rubrique.
 */
export function useCalendrierProjet(projet: ProjetOuvert, onChange: () => Promise<void>) {
  const serveur = lireCalendrier(projet.calendrier);
  const cleServeur = `${projet.id}:${serveur.debut_exercice_mois}:${serveur.debut_semaine}`;
  const [initial, setInitial] = useState<Calendrier>(serveur);
  const [brouillon, setBrouillon] = useState<Calendrier>(serveur);
  const [precedente, setPrecedente] = useState(cleServeur);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enregistre, setEnregistre] = useState(false);

  // Le calendrier change côté serveur (autre projet, relecture) : le brouillon suit s'il était intact.
  if (precedente !== cleServeur) {
    const intact = !calendrierModifie(initial, brouillon);
    setPrecedente(cleServeur);
    setInitial(serveur);
    if (intact) setBrouillon(serveur);
  }

  const modifie = calendrierModifie(initial, brouillon);

  function modifier(suite: Partial<Calendrier>) {
    setBrouillon((b) => ({ ...b, ...suite }));
    setEnregistre(false);
    setErreur(null);
  }

  async function enregistrer(): Promise<boolean> {
    if (!modifie) return true;
    setOccupe(true);
    setErreur(null);
    try {
      const ecrit = lireCalendrier(await definirCalendrier(projet.id, brouillon));
      setInitial(ecrit);
      setBrouillon(ecrit);
      await onChange();
      setEnregistre(true);
      return true;
    } catch (e) {
      // Un refus du serveur s'affiche : le brouillon reste, rien n'est perdu.
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  function abandonner() {
    setBrouillon(initial);
    setErreur(null);
  }

  const declaration: DeclarationBrouillon = { modifie, enregistrer, abandonner };
  return {
    brouillon,
    modifie,
    occupe,
    erreur,
    enregistre,
    modifier,
    enregistrer,
    abandonner,
    declaration,
  };
}

type EtatCalendrier = ReturnType<typeof useCalendrierProjet>;

/** Sans source, aucune fiche ne déclare la rubrique : le calendrier le fait seul. */
export function DeclarationCalendrier({ etat }: { etat: EtatCalendrier }) {
  useDeclarerBrouillon("donnees", etat.declaration);
  return null;
}

/** Bloc « Calendrier du projet » en tête de la rubrique Données (spec 50). */
export function CalendrierProjet({ etat }: { etat: EtatCalendrier }) {
  const { brouillon, modifie, occupe, erreur, enregistre, modifier, enregistrer, abandonner } =
    etat;
  return (
    <section
      aria-labelledby="titre-calendrier"
      className="grid gap-3 rounded-md border border-hairline bg-canvas-soft p-3"
    >
      <div className="grid gap-0.5">
        <h3 id="titre-calendrier" className="text-body-sm-strong text-ink">
          Calendrier du projet
        </h3>
        <p className="text-caption text-mute">
          Ces réglages fixent « exercice 2026 », « T1 exercice 2026 » et « depuis le début de
          l'exercice », ainsi que le jour où commence une semaine quand une mesure est regroupée par
          semaine. « Trimestre dernier » reste civil.
        </p>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="grid gap-1">
          <span className="text-caption text-mute">Début de l'exercice</span>
          <Select
            value={String(brouillon.debut_exercice_mois)}
            onValueChange={(v) => modifier({ debut_exercice_mois: Number(v) })}
          >
            <SelectTrigger size="sm" aria-label="Mois de début de l'exercice">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {NOMS_MOIS.map((nom, rang) => (
                <SelectItem key={nom} value={String(rang + 1)}>
                  {nom}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1">
          <span className="text-caption text-mute">Début de la semaine</span>
          <Select
            value={brouillon.debut_semaine}
            onValueChange={(v) => modifier({ debut_semaine: v as Calendrier["debut_semaine"] })}
          >
            <SelectTrigger size="sm" aria-label="Jour de début de la semaine">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {DEBUTS_SEMAINE.map((s) => (
                <SelectItem key={s.valeur} value={s.valeur}>
                  {s.libelle}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <Button
          type="button"
          size="sm"
          disabled={!modifie || occupe}
          onClick={() => void enregistrer()}
        >
          Enregistrer le calendrier
        </Button>
        {modifie ? (
          <Button type="button" variant="ghost" size="sm" disabled={occupe} onClick={abandonner}>
            Annuler
          </Button>
        ) : null}
      </div>
      <p className="text-caption text-mute">{phraseExercice(brouillon.debut_exercice_mois)}</p>
      {enregistre && !modifie ? (
        <p role="status" className="text-body-sm text-ink">
          Calendrier enregistré.
        </p>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </section>
  );
}
