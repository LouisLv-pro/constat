import { useCallback, useContext, useEffect, useRef, useState, type FormEvent } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  definirAgent,
  listerAgents,
  listerModeles,
  listerSkills,
  supprimerAgent,
  type AgentUtilisateur,
  type ListeModeles,
  type PorteeAgent,
  type Skill,
} from "@/lib/projets";
import { NIVEAUX_REFLEXION } from "@/lib/etatInterface";
import { libelleReflexion } from "@/features/chat/reflexion";
import { groupesSelecteur } from "@/features/chat/selecteurModele";
import { defautAChoisir } from "@/features/modeleDefaut/modeleDefaut";
import { messageErreur } from "@/lib/ui";
import { OptionsModeles } from "./OptionsModeles";
import {
  CHAMPS_AGENT,
  MAX_DESCRIPTION_AGENT,
  OUTILS_AGENT,
  basculerOutil,
  brouillonVide,
  problemeAgent,
  type BrouillonAgent,
} from "./agents";
import { ContexteGardeBrouillons, useDeclarerBrouillon } from "./ContexteBrouillons";
import { Chargement } from "./Chargement";
import {
  brouillonEditionAgent,
  donneesAgentAEnregistrer,
  estAgentModifie,
  montrer,
  ouvrirCreation,
  refusDuServeur,
  type EtatFormulaireAgent,
  type RefusFormulaire,
} from "./formulaires";

interface Props {
  /** Id du projet ouvert, ou null : seuls les assistants intégrés se lisent alors. */
  projet: string | null;
}

const ASSISTANTS_INTEGRES = [
  {
    id: "documenter",
    role: "Rédige la documentation d'une table : titre, description, grain, libellés des colonnes.",
    recoit:
      "Pour chaque colonne : nom, type, rôle, unité, trois exemples et l'étendue. Pour une colonne sensible : nom et type seulement. Les termes du glossaire, par leur nom.",
    interdit:
      "Écrire quoi que ce soit, proposer un rôle ou une agrégation, recopier une valeur d'une colonne sensible. Tu relis champ par champ avant d'appliquer.",
  },
  {
    id: "marque",
    role: "Choisit les rôles d'une marque (primaire, fond, texte, accent, titres, corps) à la place des règles.",
    recoit:
      "Les candidats d'une extraction : variables, couleurs et leur fréquence, polices, theme-color.",
    interdit:
      "Proposer une couleur ou une police qui n'est pas un candidat, calculer le contraste (le code le fait), enregistrer la marque.",
  },
];

const champ = "grid gap-1 text-caption text-mute";
const DEFAUT = "__defaut";

/** Rubrique « Agents » du groupe Harnais : assistants intégrés, agents de l'utilisateur (spec 20). */
export function RubriqueAgents({ projet }: Props) {
  const [agents, setAgents] = useState<AgentUtilisateur[] | null>(null);
  const [skills, setSkills] = useState<Skill[]>([]);
  // Spec 73 : le catalogue de `lister_modeles`, pour grouper les modèles par fournisseur.
  const [catalogue, setCatalogue] = useState<ListeModeles | null>(null);
  const groupesModeles = catalogue
    ? groupesSelecteur(catalogue.modeles, { sensible: false, recherche: "" })
    : [];
  const modelesNonPermis = new Set(
    catalogue?.modeles.filter((m) => !m.permis).map((m) => m.id) ?? [],
  );
  const [formulaire, setFormulaire] = useState<EtatFormulaireAgent | null>(null);
  const [initialFormulaire, setInitialFormulaire] = useState<EtatFormulaireAgent | null>(null);
  const [focusDemande, setFocusDemande] = useState(0);
  const [occupe, setOccupe] = useState(false);
  // Erreur de la liste (lecture, suppression) ; `refus` est celui du formulaire.
  const [erreur, setErreur] = useState<string | null>(null);
  const [refus, setRefus] = useState<RefusFormulaire | null>(null);
  const [enregistre, setEnregistre] = useState(false);

  const garde = useContext(ContexteGardeBrouillons);
  const champNomRef = useRef<HTMLInputElement>(null);
  const champDescriptionRef = useRef<HTMLInputElement>(null);

  const brouillon: BrouillonAgent | null = formulaire?.brouillon ?? null;
  const portee: PorteeAgent = formulaire?.portee ?? "projet";

  const relire = useCallback(async () => {
    if (!projet) return;
    try {
      setAgents(await listerAgents(projet));
    } catch (e) {
      setAgents([]);
      setErreur(messageErreur(e));
    }
  }, [projet]);

  useEffect(() => {
    if (!projet) return;
    let annule = false;
    listerAgents(projet)
      .then((liste) => {
        if (!annule) setAgents(liste);
      })
      .catch((e: unknown) => {
        if (annule) return;
        setAgents([]);
        setErreur(messageErreur(e));
      });
    return () => {
      annule = true;
    };
  }, [projet]);

  const modeFormulaire = formulaire?.mode ?? null;
  useEffect(() => {
    if (focusDemande === 0 || modeFormulaire === null) return;
    if (modeFormulaire === "creation") champNomRef.current?.focus();
    else champDescriptionRef.current?.focus();
  }, [focusDemande, modeFormulaire]);

  // Skills et modèles permis ne servent qu'au formulaire : lus à son ouverture.
  // En portée « tous les projets », sans projet : seuls les skills intégrés et globaux, car le
  // serveur refuse un skill du projet.
  const formulaireOuvert = formulaire !== null;
  useEffect(() => {
    if (!formulaireOuvert || !projet) return;
    let annule = false;
    listerSkills(portee === "global" ? null : projet)
      .then((liste) => {
        if (annule) return;
        const triee = [...liste].sort((a, b) => a.nom.localeCompare(b.nom));
        setSkills(triee);
        // Création : le skill choisi n'est plus proposé après un changement de portée, on vide le
        // choix. Édition : la valeur de l'agent est gardée (le brouillon ne devient pas « modifié »
        // à l'ouverture) et la liste la signale comme introuvable.
        setFormulaire((f) =>
          f &&
          f.mode === "creation" &&
          f.brouillon.skill &&
          !triee.some((s) => s.nom === f.brouillon.skill)
            ? { ...f, brouillon: { ...f.brouillon, skill: "" } }
            : f,
        );
      })
      .catch(() => undefined);
    listerModeles()
      .then((liste) => {
        if (!annule) setCatalogue(liste);
      })
      .catch(() => undefined);
    return () => {
      annule = true;
    };
  }, [formulaireOuvert, projet, portee]);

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

  function fermerFormulaire() {
    setFormulaire(null);
    setInitialFormulaire(null);
    setRefus(null);
  }

  async function enregistrerFormulaire(): Promise<boolean> {
    if (!formulaire || !projet) return true;
    const probleme = problemeAgent(formulaire.brouillon);
    if (probleme) {
      setErreur(null);
      setRefus(probleme);
      return false;
    }
    const { portee: porteeCible, agent } = donneesAgentAEnregistrer(formulaire);
    const ok = await agir(
      () => definirAgent(projet, porteeCible, agent, formulaire.mode === "creation"),
      (message) => setRefus(refusDuServeur(message, CHAMPS_AGENT)),
    );
    if (ok) {
      fermerFormulaire();
      setEnregistre(true);
    }
    return ok;
  }

  async function valider(event: FormEvent) {
    event.preventDefault();
    await enregistrerFormulaire();
  }

  const modifie =
    formulaire !== null &&
    initialFormulaire !== null &&
    estAgentModifie(initialFormulaire, formulaire);

  useDeclarerBrouillon("agents", {
    modifie,
    enregistrer: enregistrerFormulaire,
    abandonner: fermerFormulaire,
  });

  // Ouvrir un autre formulaire jetterait celui qui est ouvert : la garde le défend, comme pour un
  // changement de rubrique.
  function remplacerFormulaire(cible: string, ouvrir: () => void) {
    if (garde) garde.demanderSortie("agents", { type: "rubrique", cible }, ouvrir);
    else ouvrir();
  }

  function ouvrirNouvelAgent() {
    setErreur(null);
    setRefus(null);
    setEnregistre(false);
    const ouverture = ouvrirCreation(brouillonVide, champNomRef.current);
    const etat: EtatFormulaireAgent = {
      mode: ouverture.mode,
      nomInitial: null,
      portee: "projet",
      brouillon: ouverture.brouillon,
    };
    setFormulaire(etat);
    setInitialFormulaire({
      ...etat,
      brouillon: { ...etat.brouillon, outils: [...etat.brouillon.outils] },
    });
    setFocusDemande((n) => n + 1);
  }

  function ouvrirEdition(agent: AgentUtilisateur) {
    setErreur(null);
    setRefus(null);
    setEnregistre(false);
    const etat = brouillonEditionAgent(agent);
    setFormulaire(etat);
    setInitialFormulaire(brouillonEditionAgent(agent));
    setFocusDemande((n) => n + 1);
  }

  function majBrouillon(modif: Partial<BrouillonAgent>) {
    setFormulaire((f) => (f ? { ...f, brouillon: { ...f.brouillon, ...modif } } : f));
  }

  const suppression = useSuppression<AgentUtilisateur>(async (agent) => {
    if (!projet) return;
    const porteeAgent = agent.portee ?? "projet";
    const ok = await agir(() => supprimerAgent(projet, porteeAgent, agent.nom));
    // Resté ouvert, son formulaire le recréerait.
    if (ok && formulaire?.nomInitial === agent.nom && portee === porteeAgent) fermerFormulaire();
  });

  /** Marque le champ que le refus vise, et lui seul. */
  const marquer = (nom: string) => ({
    "aria-invalid": refus?.champ === nom,
    "aria-describedby": refus?.champ === nom ? "erreur-agents" : undefined,
  });

  const boutonNouveau = (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={occupe}
      onClick={() => remplacerFormulaire("agent:", ouvrirNouvelAgent)}
    >
      <Plus aria-hidden />
      Nouvel agent
    </Button>
  );

  return (
    <>
      <ConfirmationSuppression suppression={suppression} genre="agent" nom={(a) => a.nom} />
      <p className="text-body-sm text-mute">
        Un agent est un réglage de la conversation : un skill, des outils permis, un modèle. Il ne
        peut que restreindre : les gardes, les plafonds et le contrôle des chiffres restent les
        mêmes.
      </p>

      <h3 className="text-body-sm-strong text-ink">Assistants intégrés</h3>
      <ul aria-label="Assistants intégrés" className="grid gap-2">
        {ASSISTANTS_INTEGRES.map((a) => (
          <li key={a.id} className="grid gap-1 rounded-md border border-hairline p-3">
            <span className="flex items-baseline gap-2">
              <span className="text-body-sm-strong text-ink">{a.id}</span>
              <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-ink">
                lecture seule
              </span>
            </span>
            <p className="text-body-sm text-ink">{a.role}</p>
            <p className="text-caption text-mute">Reçoit : {a.recoit}</p>
            <p className="text-caption text-mute">Ne peut pas : {a.interdit}</p>
          </li>
        ))}
      </ul>

      <h3 className="text-body-sm-strong text-ink">Mes agents</h3>
      {projet ? (
        <>
          {agents && agents.length > 0 ? (
            <div className="flex flex-wrap items-center gap-3">
              {boutonNouveau}
              {enregistre && !modifie ? (
                <span ref={montrer} role="status" className="text-caption text-mute">
                  Enregistré
                </span>
              ) : null}
            </div>
          ) : null}

          {formulaire && brouillon ? (
            <form
              onSubmit={(event) => void valider(event)}
              aria-label={
                formulaire.mode === "creation"
                  ? "Nouvel agent"
                  : `Modifier l'agent ${formulaire.nomInitial}`
              }
              className="grid gap-3 rounded-md border border-hairline p-3"
            >
              <fieldset className="grid gap-1">
                <legend className="text-caption text-mute">Portée</legend>
                <div className="flex gap-4 text-body-sm text-ink">
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="portee-agent"
                      disabled={formulaire.mode === "edition"}
                      aria-describedby={
                        formulaire.mode === "edition" ? "portee-agent-fixe" : undefined
                      }
                      checked={portee === "projet"}
                      onChange={() => setFormulaire((f) => (f ? { ...f, portee: "projet" } : f))}
                    />
                    Ce projet
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="portee-agent"
                      disabled={formulaire.mode === "edition"}
                      aria-describedby={
                        formulaire.mode === "edition" ? "portee-agent-fixe" : undefined
                      }
                      checked={portee === "global"}
                      onChange={() => setFormulaire((f) => (f ? { ...f, portee: "global" } : f))}
                    />
                    Tous les projets
                  </label>
                </div>
                {formulaire.mode === "edition" ? (
                  <p id="portee-agent-fixe" className="text-caption text-mute">
                    La portée d'un agent ne se change pas : changer de portée créerait une copie et
                    laisserait l'original.
                  </p>
                ) : null}
              </fieldset>
              <label className={champ}>
                Nom
                <Input
                  ref={champNomRef}
                  value={brouillon.nom}
                  onChange={(e) => majBrouillon({ nom: e.target.value })}
                  placeholder="analyste-sobre"
                  pattern="[a-z0-9\-]{2,32}"
                  title="Minuscules, chiffres et tirets, 2 à 32 caractères"
                  disabled={formulaire.mode === "edition"}
                  {...marquer("nom")}
                  required
                />
              </label>
              <label className={champ}>
                Description (une phrase)
                <Input
                  ref={champDescriptionRef}
                  value={brouillon.description}
                  onChange={(e) => majBrouillon({ description: e.target.value })}
                  maxLength={MAX_DESCRIPTION_AGENT}
                  {...marquer("description")}
                  required
                />
              </label>
              <div className={champ}>
                <span id="skill-agent">Skill</span>
                <Select value={brouillon.skill} onValueChange={(skill) => majBrouillon({ skill })}>
                  <SelectTrigger size="sm" aria-labelledby="skill-agent" {...marquer("skill")}>
                    <SelectValue placeholder="Choisir un skill" />
                  </SelectTrigger>
                  <SelectContent>
                    {skills.length > 0 &&
                    brouillon.skill &&
                    !skills.some((s) => s.nom === brouillon.skill) ? (
                      <SelectItem value={brouillon.skill}>
                        /{brouillon.skill} (introuvable)
                      </SelectItem>
                    ) : null}
                    {skills.map((s) => (
                      <SelectItem key={s.nom} value={s.nom}>
                        /{s.nom}
                        {s.actif ? "" : " (désactivé)"}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <fieldset
                aria-describedby={refus?.champ === "outil" ? "erreur-agents" : undefined}
                className="grid gap-1"
              >
                <legend className="text-caption text-mute">Outils permis</legend>
                <div className="grid gap-1 text-body-sm text-ink">
                  {OUTILS_AGENT.map((o) => (
                    <label key={o.id} className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={brouillon.outils.includes(o.id)}
                        onChange={(e) =>
                          majBrouillon({
                            outils: basculerOutil(brouillon.outils, o.id, e.target.checked),
                          })
                        }
                      />
                      {o.libelle}
                      <span className="text-caption text-mute">{o.aide}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className={champ}>
                <span id="modele-agent">Modèle</span>
                {groupesModeles.length > 0 ? (
                  <Select
                    value={brouillon.modele || DEFAUT}
                    onValueChange={(m) => majBrouillon({ modele: m === DEFAUT ? "" : m })}
                  >
                    <SelectTrigger size="sm" aria-labelledby="modele-agent" {...marquer("modèle")}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={DEFAUT}>
                        Modèle par défaut{defautAChoisir(catalogue) ? " (à choisir)" : ""}
                      </SelectItem>
                      <OptionsModeles
                        groupes={groupesModeles}
                        valeur={brouillon.modele || null}
                        nomValeur={catalogue?.modeles.find((m) => m.id === brouillon.modele)?.nom}
                        nonPermis={modelesNonPermis}
                      />
                    </SelectContent>
                  </Select>
                ) : (
                  <Input
                    aria-labelledby="modele-agent"
                    {...marquer("modèle")}
                    value={brouillon.modele}
                    onChange={(e) => majBrouillon({ modele: e.target.value })}
                    placeholder={`Vide : modèle par défaut${defautAChoisir(catalogue) ? " (à choisir)" : ""}`}
                  />
                )}
              </div>
              <div className={champ}>
                <span id="reflexion-agent">Réflexion</span>
                <Select
                  value={brouillon.raisonnement || DEFAUT}
                  onValueChange={(n) => majBrouillon({ raisonnement: n === DEFAUT ? "" : n })}
                >
                  <SelectTrigger size="sm" aria-labelledby="reflexion-agent">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={DEFAUT}>L'agent ne fixe rien</SelectItem>
                    {NIVEAUX_REFLEXION.map((n) => (
                      <SelectItem key={n} value={n}>
                        {libelleReflexion(n)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              {refus ? (
                <p
                  ref={montrer}
                  id="erreur-agents"
                  role="alert"
                  className="text-body-sm text-error-deep"
                >
                  {refus.message}
                </p>
              ) : null}
              <div className="flex gap-2">
                <Button type="submit" size="sm" disabled={occupe}>
                  Enregistrer
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={occupe}
                  onClick={fermerFormulaire}
                >
                  Annuler
                </Button>
              </div>
            </form>
          ) : null}

          {agents === null ? (
            <Chargement />
          ) : agents.length === 0 ? (
            <div className="grid justify-items-start gap-2 rounded-md border border-hairline bg-canvas-soft p-3">
              <p className="text-body-sm text-mute">
                Aucun agent : la conversation utilise l'analyste par défaut.
              </p>
              {boutonNouveau}
            </div>
          ) : (
            <ul aria-label="Agents" className="grid gap-1">
              {agents.map((agent) => (
                <li
                  key={`${agent.portee ?? "projet"}:${agent.nom}`}
                  className="flex items-center gap-2 border-t border-hairline py-2 first:border-t-0"
                >
                  <div className="grid min-w-0 flex-1 gap-0.5">
                    <span className="flex items-baseline gap-2">
                      <span className="text-body-sm-strong text-ink">{agent.nom}</span>
                      <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-ink">
                        {agent.portee === "global" ? "global" : "projet"}
                      </span>
                    </span>
                    <span className="text-body-sm text-mute">{agent.description}</span>
                    <span className="text-caption text-mute">
                      /{agent.skill} · {agent.outils.join(", ")} ·{" "}
                      {agent.modele || "modèle par défaut"}
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    disabled={occupe}
                    aria-label={`Modifier l'agent ${agent.nom}`}
                    onClick={() =>
                      remplacerFormulaire(`agent:${agent.nom}`, () => ouvrirEdition(agent))
                    }
                  >
                    <Pencil aria-hidden />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    disabled={occupe}
                    aria-label={`Supprimer l'agent ${agent.nom}`}
                    onClick={() => suppression.demander(agent)}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p className="text-body-sm text-mute">Ouvre un projet pour créer et lister ses agents.</p>
      )}
      {erreur ? (
        <p ref={montrer} role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );
}
