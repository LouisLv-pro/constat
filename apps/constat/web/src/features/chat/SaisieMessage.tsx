import { Fragment, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { Textarea } from "@/components/ui/textarea";
import { LIENS_DIRECTS } from "@/features/parametres/rubriques";
import { classes, lienRubrique } from "@/lib/ui";
import { BoiteCollage, useCollage } from "./BoiteCollage";
import { insererCommande, requeteCommande, type SkillCommande } from "./commandes";
import { propositionsSlash } from "./commandesSaisie";
import { fichiersColles } from "./pieces";
import { actionTouche, lignesSaisie } from "./saisie";
import {
  filtrerDocuments,
  insererMention,
  motEnCours,
  type DocumentMentionnable,
} from "./mentions";

interface Props {
  value: string;
  onChange: (valeur: string) => void;
  documents: DocumentMentionnable[];
  /** Skills actifs du projet : liste de la complétion de `/` (spec 18). `null` : en lecture. */
  skills?: SkillCommande[] | null;
  disabled?: boolean;
  placeholder?: string;
  /** Lien direct depuis une liste vide (spec 22) : ouvre les Paramètres sur une rubrique. */
  onOuvrirParametres?: (rubrique: string) => void;
  /** Dernier message envoyé du fil : la flèche haut d'une saisie vide le reprend. */
  dernierEnvoye?: string | null;
  /** Entrée : envoie le message. */
  onEnvoyer: () => void;
  /** Spec 94 : pourquoi l'envoi est bloqué ; Entrée garde alors le texte. `null` : permis. */
  raisonBloquee?: string | null;
  /** Projet ouvert : un long collage en forme de tableau peut devenir une source (spec 49). */
  projet?: string;
  /** Une source vient d'être enregistrée depuis un collage : le projet doit être relu. */
  onSourceCollage?: (nomFichier: string) => void;
  /** Spec 91 : des pièces sont jointes, Entrée envoie sans texte. */
  aPieces?: boolean;
  /** Spec 91 : un fichier collé est joint au message. */
  onJoindre?: (fichiers: File[]) => void;
  /** Spec 91 : les pièces sont en cours de dépôt. Le champ garde le focus, son texte ne change pas. */
  lectureSeule?: boolean;
}

const ID_LISTE = "liste-completion";
const ID_AIDE = "aide-saisie";

/**
 * Aide sous le cadre de la saisie (spec 61). Sa hauteur est toujours réservée : l'afficher ou la
 * retirer ne déplace rien. Le champ la référence (`aria-describedby`) quand elle est visible.
 */
export function AideSaisie({ visible }: { visible: boolean }) {
  return (
    <p id={visible ? ID_AIDE : undefined} className="h-4 px-1 text-caption leading-4 text-mute">
      {visible ? "/ skills · @ documents" : null}
    </p>
  );
}

interface Proposition {
  cle: string;
  principal: string;
  secondaire: string;
  entete?: string;
  choisir: () => void;
}

/**
 * Champ du message : `@` ouvre la liste des documents du projet (spec 17), `/` en début de
 * message celle des skills actifs (spec 18). Une seule liste à la fois.
 */
export function SaisieMessage({
  value,
  onChange: changer,
  documents,
  skills = [],
  disabled,
  placeholder,
  onOuvrirParametres,
  dernierEnvoye = null,
  onEnvoyer,
  raisonBloquee = null,
  projet,
  onSourceCollage,
  aPieces,
  onJoindre,
  lectureSeule = false,
}: Props) {
  const onChange = (valeur: string) => {
    if (!lectureSeule) changer(valeur);
  };
  const champ = useRef<HTMLTextAreaElement>(null);
  const collage = useCollage({
    projet,
    champ,
    valeur: value,
    surChangement: onChange,
    surSource: onSourceCollage,
  });
  const [curseur, setCurseur] = useState(0);
  const [actif, setActif] = useState(0);
  // Échap ou un choix ferme la liste jusqu'à la prochaine frappe.
  const [fermee, setFermee] = useState(false);

  // Place du curseur après un texte inséré, posée avec le rendu qui le porte : une frappe rapide
  // arrive toujours après.
  const curseurVoulu = useRef<number | null>(null);
  useLayoutEffect(() => {
    const position = curseurVoulu.current;
    if (position === null) return;
    curseurVoulu.current = null;
    champ.current?.focus();
    champ.current?.setSelectionRange(position, position);
  });

  function placerCurseur(position: number) {
    curseurVoulu.current = position;
    setCurseur(position);
    setFermee(true);
  }

  const requete = requeteCommande(value);
  const suite = motEnCours(value, curseur);
  let propositions: Proposition[] = [];
  let titreListe = "";
  if (requete !== null) {
    titreListe = "Commandes et skills";
    const groupes = propositionsSlash(skills ?? [], requete);
    propositions = groupes.flatMap((groupe) =>
      groupe.elements.map((element, rang) => ({
        cle: `${groupe.titre}:${element.nom}`,
        principal: `/${element.nom}`,
        secondaire: element.description,
        entete: rang === 0 ? groupe.titre : undefined,
        choisir: () => {
          const texte = insererCommande(value, element.nom);
          onChange(texte);
          placerCurseur(texte.length);
        },
      })),
    );
  } else if (suite !== null) {
    titreListe = "Documents du projet";
    propositions = filtrerDocuments(documents, suite).map((d) => ({
      cle: d.id,
      principal: d.titre,
      secondaire: `@${d.id}`,
      choisir: () => {
        const suiv = insererMention(value, curseur, d.id);
        onChange(suiv.texte);
        placerCurseur(suiv.curseur);
      },
    }));
  }
  const ouverte = !fermee && propositions.length > 0;
  const courant = Math.min(actif, Math.max(propositions.length - 1, 0));
  const estCommande = requete !== null;
  // Liste vide : le projet n'a aucun skill actif (liste lue) ou aucun document. Une suite tapée
  // qui ne correspond à rien ne l'ouvre pas.
  const vide =
    !fermee &&
    !ouverte &&
    onOuvrirParametres !== undefined &&
    (estCommande ? skills?.length === 0 : suite !== null && documents.length === 0);

  // L'option active reste visible quand la liste défile.
  useEffect(() => {
    if (ouverte) {
      document.getElementById(`${ID_LISTE}-${courant}`)?.scrollIntoView({ block: "nearest" });
    }
  }, [ouverte, courant]);

  function surTouche(event: KeyboardEvent<HTMLTextAreaElement>) {
    const action = actionTouche(
      { key: event.key, shiftKey: event.shiftKey, isComposing: event.nativeEvent.isComposing },
      { listeOuverte: ouverte, valeur: value, dernierEnvoye, aPieces },
    );
    if (action === "choisir-option") {
      const choix = propositions[courant];
      if (choix) {
        event.preventDefault();
        choix.choisir();
      }
      return;
    }
    if (action === "envoyer") {
      event.preventDefault();
      if (raisonBloquee === null) onEnvoyer();
      return;
    }
    if (action === "rappeler" && dernierEnvoye !== null) {
      event.preventDefault();
      onChange(dernierEnvoye);
      placerCurseur(dernierEnvoye.length);
      return;
    }
    // Pendant une composition (IME), les touches appartiennent au clavier de saisie.
    if (event.nativeEvent.isComposing) return;
    // Entrée sans rien à envoyer ne saute pas de ligne ; Maj+Entrée le fait (comportement natif).
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      return;
    }
    if (!ouverte) {
      if (vide && event.key === "Escape") {
        event.preventDefault();
        setFermee(true);
      }
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActif((courant + 1) % propositions.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActif((courant - 1 + propositions.length) % propositions.length);
    } else if (event.key === "Tab") {
      const choix = propositions[courant];
      if (choix) {
        event.preventDefault();
        choix.choisir();
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      setFermee(true);
    }
  }

  return (
    // L'encre est posée ici : sur le champ, `cn` la confondrait avec la taille `text-body-md`.
    <div className="relative flex-1 text-ink">
      <Textarea
        ref={champ}
        value={value}
        rows={lignesSaisie(value)}
        onChange={(event) => {
          onChange(event.target.value);
          setCurseur(event.target.selectionStart);
          setActif(0);
          setFermee(false);
        }}
        onSelect={(event) => setCurseur(event.currentTarget.selectionStart)}
        onPaste={(event) => {
          const fichiers = onJoindre ? fichiersColles(event.clipboardData) : [];
          if (fichiers.length === 0) return lectureSeule ? undefined : collage.surColler(event);
          event.preventDefault();
          onJoindre?.(fichiers);
        }}
        onKeyDown={surTouche}
        role="combobox"
        aria-expanded={ouverte}
        // Spec 22 : la liste n'est référencée que lorsqu'elle existe.
        aria-controls={ouverte ? ID_LISTE : undefined}
        aria-autocomplete="list"
        aria-activedescendant={ouverte ? `${ID_LISTE}-${courant}` : undefined}
        aria-describedby={value === "" && !disabled ? ID_AIDE : undefined}
        aria-label="Message"
        readOnly={lectureSeule}
        autoComplete="off"
        disabled={disabled}
        placeholder={placeholder}
        // De 1 à 8 lignes affichées (marges comprises dans le plafond), puis la zone défile. Sans
        // `field-sizing`, `rows` compte les retours à la ligne. Sans bordure ni fond : le cadre de la
        // zone de saisie (spec 61) les porte, y compris l'anneau de focus.
        className="field-sizing-content max-h-[calc(8lh+--spacing(4))] min-h-0 resize-none overflow-y-auto rounded-none border-0 bg-transparent px-3 pt-3 pb-1 text-body-md focus-visible:border-0 focus-visible:ring-0 disabled:bg-transparent dark:bg-transparent dark:disabled:bg-transparent"
      />
      <BoiteCollage
        collage={collage.collage}
        occupe={collage.occupe}
        erreur={collage.erreur}
        onQuandMeme={collage.collerQuandMeme}
        onAnnuler={collage.annuler}
        onEnregistrer={(nom) => void collage.enregistrer(nom)}
        onRendreFocus={collage.rendreFocus}
      />
      {ouverte ? (
        <ul
          id={ID_LISTE}
          role="listbox"
          aria-label={titreListe}
          className="absolute right-0 bottom-full left-0 mb-1 grid max-h-56 gap-0.5 overflow-y-auto rounded-md border border-hairline bg-canvas p-1 shadow-level-3"
        >
          {propositions.map((p, index) => (
            <Fragment key={p.cle}>
              {p.entete ? (
                <li
                  role="presentation"
                  className="px-2 pt-1.5 pb-0.5 text-caption text-mute first:pt-1"
                >
                  {p.entete}
                </li>
              ) : null}
              <li
                id={`${ID_LISTE}-${index}`}
                role="option"
                aria-selected={index === courant}
                // Le clic ne doit pas retirer le focus du champ avant le choix.
                onMouseDown={(event) => {
                  event.preventDefault();
                  p.choisir();
                }}
                className={classes(
                  "flex cursor-pointer items-baseline gap-2 rounded-sm px-2 py-1.5 text-body-sm",
                  index === courant && "bg-canvas-soft-2",
                )}
              >
                <span className="min-w-0 flex-1 truncate text-ink">{p.principal}</span>
                <span
                  className={classes(
                    "text-caption text-mute",
                    estCommande ? "min-w-0 flex-[2] truncate" : "shrink-0",
                  )}
                >
                  {p.secondaire}
                </span>
              </li>
            </Fragment>
          ))}
        </ul>
      ) : null}
      {vide ? (
        <p className="absolute right-0 bottom-full left-0 mb-1 rounded-md border border-hairline bg-canvas px-3 py-2 text-body-sm text-mute shadow-level-3">
          {estCommande ? "Aucun skill actif dans ce projet. " : "Aucun document dans ce projet. "}
          <button
            type="button"
            // Le clic ne doit pas retirer le focus du champ avant l'ouverture.
            onMouseDown={(event) => event.preventDefault()}
            onClick={() =>
              onOuvrirParametres?.(
                estCommande ? LIENS_DIRECTS.commandesVides : LIENS_DIRECTS.mentionsVides,
              )
            }
            className={lienRubrique}
          >
            {estCommande ? "Gérer les skills" : "Déposer un document"}
          </button>
        </p>
      ) : null}
    </div>
  );
}
