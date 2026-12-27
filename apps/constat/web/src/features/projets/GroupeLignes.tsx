// Spec 70 : un groupe de lignes de la barre. Épinglées en tête (décision 0020, point 3), séparées
// des autres par un filet ; leur ordre se règle par glisser-déposer, par ⌥↑ et ⌥↓, ou par Monter
// et Descendre. Glisser une ligne au-dessus du filet l'épingle, en dessous la désépingle.
// Un déplacement s'anime en 150 ms sur 40 px au plus, au-delà la ligne se fond ; rien au clavier
// ni sous `prefers-reduced-motion`.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  closestCenter,
  DndContext,
  PointerSensor,
  pointerWithin,
  useDroppable,
  useSensor,
  useSensors,
  type CollisionDetection,
  type DragEndEvent,
} from "@dnd-kit/core";
import { SortableContext, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { dernierGesteAuClavier } from "@/lib/modalite";
import { classes } from "@/lib/ui";
import { ContexteLigneTriable } from "./LigneBarre";
import {
  cleEntre,
  deplacer,
  ecrituresDeplacement,
  ecrituresOrdre,
  trierLignes,
  type LigneOrdonnable,
} from "./ordre";

export interface EtatClassement {
  epingle?: boolean;
  ordre?: string;
}

export type ResultatClassement = void | boolean | Promise<void | boolean>;

/** La ligne reçue porte déjà ce qu'on attendait d'elle : l'écriture en attente est confirmée. */
function confirmee(ligne: LigneOrdonnable, etat: EtatClassement): boolean {
  if (etat.epingle !== undefined && (ligne.epingle === true) !== etat.epingle) return false;
  if (etat.ordre !== undefined && ligne.ordre !== etat.ordre) return false;
  return true;
}

interface Props<T extends LigneOrdonnable> {
  /** Lignes à afficher (déjà filtrées), dans n'importe quel ordre. */
  lignes: readonly T[];
  /** Date ISO de la dernière activité d'une ligne : l'ordre sous le filet. */
  activite: (ligne: T) => string;
  /** Faux (filtre, lignes archivées) : ni glisser-déposer, ni Monter ni Descendre. */
  triable?: boolean;
  /**
   * Écrit l'épingle et la clé d'ordre d'une ligne (une écriture par appel). Un échec (promesse
   * rejetée, ou résolue à `false`) annule l'écriture affichée d'avance.
   */
  onClasser: (id: string, etat: EtatClassement) => ResultatClassement;
  rendre: (ligne: T) => ReactNode;
  libelle?: string;
}

const ZONE_EPINGLE = "__zone-epingle__";
const ECART_GLISSE_MAX = 40;
const DUREE_DEPLACEMENT = 150;

/** La cible sous le pointeur ; hors de toute cible (filet, bords), la plus proche de la ligne. */
const cibleDuDepot: CollisionDetection = (glisser) => {
  const sousLePointeur = pointerWithin(glisser);
  return sousLePointeur.length > 0 ? sousLePointeur : closestCenter(glisser);
};

function mouvementReduit(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function ElementTriable({
  id,
  actif,
  garderFocus,
  onFocusQuitte,
  onMonter,
  onDescendre,
  onMonterMenu,
  onDescendreMenu,
  children,
}: {
  id: string;
  actif: boolean;
  garderFocus: boolean;
  onFocusQuitte: () => void;
  onMonter?: () => void;
  onDescendre?: () => void;
  onMonterMenu?: () => void;
  onDescendreMenu?: () => void;
  children: ReactNode;
}) {
  const { listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id,
    disabled: !actif,
    transition: mouvementReduit()
      ? null
      : { duration: DUREE_DEPLACEMENT, easing: "cubic-bezier(0.77, 0, 0.175, 1)" },
  });
  const valeur = {
    id,
    refNoeud: setNodeRef,
    style: transform
      ? { transform: `translate3d(0, ${Math.round(transform.y)}px, 0)`, transition }
      : transition
        ? { transition }
        : undefined,
    ecouteurs: actif ? (listeners as Record<string, (event: never) => void>) : undefined,
    glissee: isDragging,
    garderFocus,
    onFocusQuitte,
    onMonter,
    onDescendre,
    onMonterMenu,
    onDescendreMenu,
  };
  return <ContexteLigneTriable.Provider value={valeur}>{children}</ContexteLigneTriable.Provider>;
}

/** Cible du dépôt pour épingler quand aucune ligne ne l'est encore (pas de filet). */
function ZoneEpingle() {
  const { setNodeRef, isOver } = useDroppable({ id: ZONE_EPINGLE });
  return (
    <li
      ref={setNodeRef}
      className={classes(
        "rounded-sm border border-dashed border-hairline-strong px-2 py-1 text-caption text-mute",
        isOver && "bg-canvas-soft-2 text-ink",
      )}
    >
      Déposer ici pour épingler
    </li>
  );
}

export function GroupeLignes<T extends LigneOrdonnable>({
  lignes,
  activite,
  triable = true,
  onClasser,
  rendre,
  libelle,
}: Props<T>) {
  // Écritures en attente du serveur, appliquées tout de suite. Chacune est oubliée, ligne par
  // ligne, quand la ligne reçue porte ce qu'elle attendait ; retirée si l'écriture échoue.
  const [attente, setAttente] = useState<Record<string, EtatClassement>>({});
  const etats: Record<string, EtatClassement> = {};
  for (const ligne of lignes) {
    const etat = attente[ligne.id];
    if (etat && !confirmee(ligne, etat)) etats[ligne.id] = etat;
  }
  if (Object.keys(etats).length !== Object.keys(attente).length) setAttente(etats);
  const triees = trierLignes(
    lignes.map((l) => (etats[l.id] ? { ...l, ...etats[l.id] } : l)),
    activite,
  );
  const epinglees = triees.filter((l) => l.epingle === true);
  const autres = triees.filter((l) => l.epingle !== true);

  const [suivi, setSuivi] = useState<string | null>(null);
  const [glisse, setGlisse] = useState(false);
  const depuisGlisser = useRef(false);

  function ecrire(ecritures: { id: string; etat: EtatClassement }[], parGlisser = false) {
    if (ecritures.length === 0) return;
    // Après un dépôt, la ligne est déjà à sa place : pas de déplacement animé en plus.
    depuisGlisser.current = parGlisser;
    const ecrits: Record<string, EtatClassement> = {};
    for (const { id, etat } of ecritures) ecrits[id] = { ...etats[id], ...etat };
    setAttente((courante) => ({ ...courante, ...ecrits }));
    for (const { id, etat } of ecritures) {
      const attendu = ecrits[id];
      // Échec : on retire l'écriture, sauf si une plus récente l'a déjà remplacée.
      const annuler = () =>
        setAttente((courante) => {
          if (courante[id] !== attendu) return courante;
          const reste = { ...courante };
          delete reste[id];
          return reste;
        });
      let resultat: ResultatClassement;
      try {
        resultat = onClasser(id, etat);
      } catch {
        annuler();
        continue;
      }
      Promise.resolve(resultat)
        .then((reussi) => {
          if (reussi === false) annuler();
        })
        .catch(annuler);
    }
  }

  function deplacerUneLigne(id: string, sens: -1 | 1, auClavier: boolean) {
    const ecritures = ecrituresDeplacement(epinglees, id, sens);
    if (ecritures.length === 0) return;
    if (auClavier) setSuivi(id);
    ecrire(ecritures.map(({ id: cible, ordre }) => ({ id: cible, etat: { ordre } })));
  }

  function finGlisser({ active, over }: DragEndEvent) {
    setGlisse(false);
    if (!over) return;
    const id = String(active.id);
    const ligne = triees.find((l) => l.id === id);
    if (!ligne) return;
    const etaitEpinglee = ligne.epingle === true;
    if (over.id === ZONE_EPINGLE) {
      ecrire([{ id, etat: { epingle: true, ordre: cleEntre() } }], true);
      return;
    }
    const de = triees.findIndex((l) => l.id === id);
    const vers = triees.findIndex((l) => l.id === String(over.id));
    if (vers < 0 || de === vers) return;
    if (vers < epinglees.length) {
      // Au-dessus du filet : épinglée, à cette place parmi les épinglées.
      const ordreVoulu = deplacer(triees, id, vers).filter(
        (l) => l.id === id || l.epingle === true,
      );
      ecrire(
        ecrituresOrdre(ordreVoulu, id).map(({ id: cible, ordre }) => ({
          id: cible,
          etat: cible === id && !etaitEpinglee ? { epingle: true, ordre } : { ordre },
        })),
        true,
      );
    } else if (etaitEpinglee) {
      ecrire([{ id, etat: { epingle: false } }], true);
    }
  }

  // Déplacement animé (FLIP) : chaque ligne part de son ancienne place.
  const liste = useRef<HTMLUListElement>(null);
  const places = useRef(new Map<string, number>());
  const ordreAffiche = triees.map((l) => l.id).join("|");
  useLayoutEffect(() => {
    const conteneur = liste.current;
    const elements = [...(conteneur?.querySelectorAll<HTMLElement>(":scope > li[data-id]") ?? [])];
    const avant = places.current;
    // Places relatives à la liste (un défilement ne déplace rien). Liste non affichée (niveau
    // caché, groupe replié) : pas de mesure, donc pas d'animation au prochain changement.
    const cadre = conteneur?.getBoundingClientRect();
    const apres =
      cadre && cadre.height > 0
        ? new Map(
            elements.map((e) => [e.dataset.id ?? "", e.getBoundingClientRect().top - cadre.top]),
          )
        : new Map<string, number>();
    places.current = apres;
    const memesLignes = avant.size === apres.size && [...apres.keys()].every((k) => avant.has(k));
    const animer =
      memesLignes && !depuisGlisser.current && !dernierGesteAuClavier() && !mouvementReduit();
    depuisGlisser.current = false;
    if (!animer) return;
    for (const element of elements) {
      const ecart =
        (avant.get(element.dataset.id ?? "") ?? 0) - (apres.get(element.dataset.id ?? "") ?? 0);
      if (ecart === 0 || typeof element.animate !== "function") continue;
      element.animate(
        Math.abs(ecart) <= ECART_GLISSE_MAX
          ? [{ transform: `translateY(${ecart}px)` }, { transform: "none" }]
          : [{ opacity: 0 }, { opacity: 1 }],
        {
          duration: DUREE_DEPLACEMENT,
          easing:
            Math.abs(ecart) <= ECART_GLISSE_MAX
              ? "cubic-bezier(0.77, 0, 0.175, 1)"
              : "cubic-bezier(0.23, 1, 0.32, 1)",
        },
      );
    }
  }, [ordreAffiche]);

  const capteurs = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));

  function element(ligne: T, rang: number) {
    const epinglee = ligne.epingle === true;
    const premiere = rang === 0;
    const derniere = rang === epinglees.length - 1;
    const monter = triable && epinglee && !premiere;
    const descendre = triable && epinglee && !derniere;
    return (
      <ElementTriable
        key={ligne.id}
        id={ligne.id}
        actif={triable}
        garderFocus={suivi === ligne.id}
        onFocusQuitte={() => setSuivi((s) => (s === ligne.id ? null : s))}
        onMonter={monter ? () => deplacerUneLigne(ligne.id, -1, true) : undefined}
        onDescendre={descendre ? () => deplacerUneLigne(ligne.id, 1, true) : undefined}
        onMonterMenu={monter ? () => deplacerUneLigne(ligne.id, -1, false) : undefined}
        onDescendreMenu={descendre ? () => deplacerUneLigne(ligne.id, 1, false) : undefined}
      >
        {rendre(ligne)}
      </ElementTriable>
    );
  }

  return (
    <DndContext
      sensors={capteurs}
      collisionDetection={cibleDuDepot}
      onDragStart={() => {
        setSuivi(null);
        setGlisse(true);
      }}
      onDragCancel={() => setGlisse(false)}
      onDragEnd={finGlisser}
    >
      <SortableContext items={triees.map((l) => l.id)} strategy={verticalListSortingStrategy}>
        <ul ref={liste} aria-label={libelle} className="grid grid-cols-1 gap-0.5">
          {glisse && epinglees.length === 0 ? <ZoneEpingle /> : null}
          {epinglees.map((l, i) => element(l, i))}
          {epinglees.length > 0 && autres.length > 0 ? (
            <li aria-hidden className="mx-2 my-1 h-px bg-hairline" />
          ) : null}
          {autres.map((l) => element(l, -1))}
        </ul>
      </SortableContext>
    </DndContext>
  );
}
