import { useCallback, useContext, useEffect, useRef, useState, type FormEvent } from "react";
import { Copy, Plus, Trash2 } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  activerSkill,
  definirSkill,
  lireSkill,
  listerSkills,
  supprimerSkill,
  type OrigineSkill,
  type PorteeSkill,
  type Skill,
} from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { ContexteGardeBrouillons, useDeclarerBrouillon } from "./ContexteBrouillons";
import { Chargement } from "./Chargement";
import { montrer, ouvrirCreation, refusDuServeur, type RefusFormulaire } from "./formulaires";

interface Props {
  /** Id du projet ouvert, ou null : seuls les skills intégrés et globaux se gèrent alors. */
  projet: string | null;
}

interface Brouillon {
  portee: PorteeSkill;
  nom: string;
  description: string;
  consignes: string;
  /** Nom du skill modifié ; `null` pour un nouveau skill. */
  edite: string | null;
}

const ORIGINES: Record<OrigineSkill, string> = {
  integre: "intégré",
  global: "global",
  projet: "projet",
};

const MAX_DESCRIPTION = 200;
const MAX_CONSIGNES = 4000;
const CHAMPS = ["nom", "description", "consignes"];
const champ = "grid gap-1 text-caption text-mute";

function trier(liste: Skill[]): Skill[] {
  return [...liste].sort((a, b) => a.nom.localeCompare(b.nom));
}

/** Rubrique « Skills » du groupe Harnais : inventaire, interrupteur, création, fiche (spec 18). */
export function RubriqueSkills({ projet }: Props) {
  const [skills, setSkills] = useState<Skill[] | null>(null);
  const [brouillon, setBrouillon] = useState<Brouillon | null>(null);
  const [initialBrouillon, setInitialBrouillon] = useState<Brouillon | null>(null);
  const [focusDemande, setFocusDemande] = useState(0);
  const [occupe, setOccupe] = useState(false);
  // Erreur de la liste (lecture, bascule, suppression) ; `refus` est celui du formulaire.
  const [erreur, setErreur] = useState<string | null>(null);
  const [refus, setRefus] = useState<RefusFormulaire | null>(null);
  const [enregistre, setEnregistre] = useState(false);

  const garde = useContext(ContexteGardeBrouillons);
  const champNomRef = useRef<HTMLInputElement>(null);
  const champDescriptionRef = useRef<HTMLInputElement>(null);

  const relire = useCallback(async () => {
    try {
      const liste = await listerSkills(projet);
      setSkills(trier(liste));
    } catch (e) {
      setSkills([]);
      setErreur(messageErreur(e));
    }
  }, [projet]);

  useEffect(() => {
    let annule = false;
    listerSkills(projet)
      .then((liste) => {
        if (!annule) setSkills(trier(liste));
      })
      .catch((e: unknown) => {
        if (annule) return;
        setSkills([]);
        setErreur(messageErreur(e));
      });
    return () => {
      annule = true;
    };
  }, [projet]);

  const modeCreation = brouillon !== null && brouillon.edite === null;
  useEffect(() => {
    if (focusDemande === 0) return;
    if (modeCreation) champNomRef.current?.focus();
    else champDescriptionRef.current?.focus();
  }, [focusDemande, modeCreation]);

  async function agir(
    action: () => Promise<unknown>,
    dire: (message: string) => void = setErreur,
  ): Promise<boolean> {
    setOccupe(true);
    setErreur(null);
    setRefus(null);
    try {
      await action();
      await relire();
      return true;
    } catch (e) {
      dire(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  const suppression = useSuppression<Skill>((skill) => {
    const portee: PorteeSkill = skill.origine === "global" ? "global" : "projet";
    return agir(() => supprimerSkill(projet, portee, skill.nom)).then(() => {
      setBrouillon((b) => (b?.edite === skill.nom ? null : b));
      setInitialBrouillon((b) => (b?.edite === skill.nom ? null : b));
    });
  });

  // Ouvrir un autre formulaire jetterait celui qui est ouvert : la garde le défend, comme pour un
  // changement de rubrique.
  function remplacerFormulaire(cible: string, ouvrir: () => void) {
    if (garde) garde.demanderSortie("skills", { type: "rubrique", cible }, ouvrir);
    else ouvrir();
  }

  function fermerFormulaire() {
    setBrouillon(null);
    setInitialBrouillon(null);
    setRefus(null);
  }

  async function ouvrirFiche(skill: Skill) {
    setErreur(null);
    setRefus(null);
    setEnregistre(false);
    let consignes = skill.consignes;
    if (consignes === undefined) {
      try {
        consignes = await lireSkill(projet, skill.nom);
      } catch (e) {
        setErreur(messageErreur(e));
        return;
      }
    }
    const fiche: Brouillon = {
      // Un skill intégré ne s'écrit pas : le brouillon sert à le lire.
      portee: skill.origine === "global" || !projet ? "global" : "projet",
      nom: skill.nom,
      description: skill.description,
      consignes,
      edite: skill.nom,
    };
    setBrouillon(fiche);
    setInitialBrouillon({ ...fiche });
    setFocusDemande((n) => n + 1);
  }

  function nouveau() {
    setErreur(null);
    setRefus(null);
    setEnregistre(false);
    const ouverture = ouvrirCreation<Brouillon>(
      () => ({
        portee: projet ? "projet" : "global",
        nom: "",
        description: "",
        consignes: "",
        edite: null,
      }),
      champNomRef.current,
    );
    setBrouillon(ouverture.brouillon);
    setInitialBrouillon({ ...ouverture.brouillon });
    setFocusDemande((n) => n + 1);
  }

  async function dupliquer(skill: Skill) {
    await ouvrirFiche(skill);
    setBrouillon((b) => {
      if (!b) return b;
      const copie = { ...b, nom: `${skill.nom}-copie`.slice(0, 32), edite: null };
      setInitialBrouillon({ ...b, nom: "", edite: null });
      return copie;
    });
    setFocusDemande((n) => n + 1);
  }

  const edite = brouillon?.edite ? skills?.find((s) => s.nom === brouillon.edite) : undefined;
  const lectureSeule = edite?.origine === "integre";

  async function enregistrerSkill(): Promise<boolean> {
    if (!brouillon || lectureSeule) return true;
    const ok = await agir(
      () =>
        definirSkill(
          projet,
          brouillon.portee,
          brouillon.nom.trim(),
          brouillon.description.trim(),
          brouillon.consignes.trim(),
          brouillon.edite === null,
        ),
      (message) => setRefus(refusDuServeur(message, CHAMPS)),
    );
    if (ok) {
      fermerFormulaire();
      setEnregistre(true);
    }
    return ok;
  }

  async function valider(event: FormEvent) {
    event.preventDefault();
    await enregistrerSkill();
  }

  const modifie =
    brouillon !== null &&
    initialBrouillon !== null &&
    !lectureSeule &&
    (brouillon.portee !== initialBrouillon.portee ||
      brouillon.nom !== initialBrouillon.nom ||
      brouillon.description !== initialBrouillon.description ||
      brouillon.consignes !== initialBrouillon.consignes);

  useDeclarerBrouillon("skills", {
    modifie,
    enregistrer: enregistrerSkill,
    abandonner: fermerFormulaire,
  });

  /** Marque le champ que le refus vise, et lui seul. */
  const marquer = (nom: string) => ({
    "aria-invalid": refus?.champ === nom,
    "aria-describedby": refus?.champ === nom ? "erreur-skills" : undefined,
  });

  const boutonNouveau = (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={occupe}
      onClick={() => remplacerFormulaire("skill:", nouveau)}
    >
      <Plus aria-hidden />
      Nouveau skill
    </Button>
  );

  return (
    <>
      <ConfirmationSuppression suppression={suppression} genre="skill" nom={(s) => `/${s.nom}`} />
      <p className="text-body-sm text-mute">
        Un skill est une méthode d'analyse écrite une fois, appelée par <code>/nom</code> au début
        d'un message. Il guide le tour, sans relâcher aucune garde. Un skill de projet l'emporte sur
        un skill global, qui l'emporte sur un skill intégré de même nom.
      </p>

      <div className="flex flex-wrap items-center gap-3">
        {boutonNouveau}
        {enregistre && !modifie ? (
          <span ref={montrer} role="status" className="text-caption text-mute">
            Enregistré
          </span>
        ) : null}
      </div>

      {brouillon ? (
        <form
          onSubmit={(event) => void valider(event)}
          aria-label={brouillon.edite === null ? "Nouveau skill" : `Skill ${brouillon.nom}`}
          className="grid gap-3 rounded-md border border-hairline p-3"
        >
          {brouillon.edite === null ? (
            <fieldset className="grid gap-1">
              <legend className="text-caption text-mute">Portée</legend>
              <div className="flex gap-4 text-body-sm text-ink">
                {projet ? (
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="portee-skill"
                      checked={brouillon.portee === "projet"}
                      onChange={() => setBrouillon({ ...brouillon, portee: "projet" })}
                    />
                    Ce projet
                  </label>
                ) : null}
                <label className="flex items-center gap-2">
                  <input
                    type="radio"
                    name="portee-skill"
                    checked={brouillon.portee === "global"}
                    onChange={() => setBrouillon({ ...brouillon, portee: "global" })}
                  />
                  Tous les projets
                </label>
              </div>
            </fieldset>
          ) : (
            <p className="text-caption text-mute">
              Origine : {edite ? ORIGINES[edite.origine] : ""}
              {lectureSeule ? ". Un skill intégré est en lecture seule." : ""}
            </p>
          )}
          <label className={champ}>
            Nom
            <Input
              ref={champNomRef}
              value={brouillon.nom}
              onChange={(e) => setBrouillon({ ...brouillon, nom: e.target.value })}
              placeholder="mensuel"
              pattern="[a-z0-9\-]{2,32}"
              title="Minuscules, chiffres et tirets, 2 à 32 caractères"
              disabled={brouillon.edite !== null}
              {...marquer("nom")}
              required
            />
          </label>
          <label className={champ}>
            Description (une phrase)
            <Input
              ref={champDescriptionRef}
              value={brouillon.description}
              onChange={(e) => setBrouillon({ ...brouillon, description: e.target.value })}
              maxLength={MAX_DESCRIPTION}
              readOnly={lectureSeule}
              {...marquer("description")}
              required
            />
          </label>
          <label className={champ}>
            Consignes
            <Textarea
              value={brouillon.consignes}
              onChange={(e) => setBrouillon({ ...brouillon, consignes: e.target.value })}
              maxLength={MAX_CONSIGNES}
              readOnly={lectureSeule}
              rows={10}
              {...marquer("consignes")}
              required
            />
            <span className="text-right">
              {brouillon.consignes.length} / {MAX_CONSIGNES}
            </span>
          </label>
          {refus ? (
            <p
              ref={montrer}
              id="erreur-skills"
              role="alert"
              className="text-body-sm text-error-deep"
            >
              {refus.message}
            </p>
          ) : null}
          <div className="flex gap-2">
            {lectureSeule ? null : (
              <Button type="submit" size="sm" disabled={occupe}>
                Enregistrer
              </Button>
            )}
            {edite && lectureSeule ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={occupe}
                onClick={() => void dupliquer(edite)}
              >
                <Copy aria-hidden />
                Dupliquer pour le modifier
              </Button>
            ) : null}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={occupe}
              onClick={fermerFormulaire}
            >
              {lectureSeule ? "Fermer" : "Annuler"}
            </Button>
          </div>
        </form>
      ) : null}

      {skills === null ? (
        <Chargement />
      ) : skills.length === 0 ? (
        <div className="grid justify-items-start gap-2 rounded-md border border-hairline bg-canvas-soft p-3">
          <p className="text-body-sm text-mute">Aucun skill disponible.</p>
          {boutonNouveau}
        </div>
      ) : (
        <ul aria-label="Skills" className="grid gap-1">
          {skills.map((skill) => (
            <li
              key={skill.nom}
              className="flex items-center gap-3 border-t border-hairline py-2 first:border-t-0"
            >
              <button
                type="button"
                onClick={() =>
                  remplacerFormulaire(`skill:${skill.nom}`, () => void ouvrirFiche(skill))
                }
                className={classes(
                  "grid min-w-0 flex-1 gap-0.5 rounded-sm px-1 text-left hover:bg-canvas-soft-2",
                  focusRing,
                )}
              >
                <span className="flex items-baseline gap-2">
                  <span className="text-body-sm-strong text-ink">/{skill.nom}</span>
                  <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-ink">
                    {ORIGINES[skill.origine]}
                  </span>
                </span>
                <span className="text-body-sm text-mute">{skill.description}</span>
              </button>
              {projet ? (
                <label className="flex shrink-0 items-center gap-2 text-caption text-mute">
                  <input
                    type="checkbox"
                    role="switch"
                    checked={skill.actif}
                    // Pas `disabled` pendant l'écriture : la case perdrait le focus du clavier.
                    aria-busy={occupe}
                    aria-label={`Activer /${skill.nom} pour ce projet`}
                    onChange={(e) => {
                      const actif = e.target.checked;
                      if (!occupe) void agir(() => activerSkill(projet, skill.nom, actif));
                    }}
                  />
                  Actif
                </label>
              ) : null}
              {skill.origine === "integre" ? null : (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  disabled={occupe}
                  aria-label={`Supprimer /${skill.nom}`}
                  onClick={() => suppression.demander(skill)}
                >
                  <Trash2 aria-hidden />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {erreur ? (
        <p ref={montrer} role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );
}
