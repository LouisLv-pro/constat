// Spec 70 : une ligne de la barre (projet, conversation, support, source) et son menu, les mêmes
// pour les quatre listes. Le menu s'ouvre par « … », par clic droit et au clavier (touche Menu ou
// Maj+F10). Une action sans objet pour la ligne est absente du menu.
import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import {
  Archive,
  ArchiveRestore,
  ArrowDown,
  ArrowUp,
  MoreHorizontal,
  Pencil,
  Pin,
  PinOff,
  Trash2,
  Unlink2,
} from "lucide-react";
import { ChampRenommage } from "@/components/ChampRenommage";
import { useActionApresMenu } from "@/components/useActionApresMenu";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { repliDuFocus } from "@/lib/repliFocus";
import { classes, focusRing, inactif } from "@/lib/ui";

/** Actions du menu ; une action absente (`undefined`) n'apparaît pas. */
export interface ActionsLigne {
  /** Présent : la ligne s'épingle ; vaut l'état courant. */
  epingle?: boolean;
  onEpingler?: () => void;
  onRenommer?: () => void;
  /** Présent : la ligne s'archive ; vaut l'état courant. */
  archive?: boolean;
  onArchiver?: () => void;
  /** Présent : la source suit un fichier du poste (spec 90). */
  onDelier?: () => void;
  onSupprimer?: () => void;
  /** « Supprimer… » quand une boîte demande de retaper le nom. */
  libelleSupprimer?: string;
}

/** Ce que le groupe triable (`GroupeLignes`) donne à chacune de ses lignes. */
export interface LigneTriable {
  /** Repère du déplacement animé (`data-id` de l'élément de liste). */
  id: string;
  refNoeud: (element: HTMLElement | null) => void;
  style?: CSSProperties;
  ecouteurs?: Record<string, (event: never) => void>;
  glissee: boolean;
  /** La ligne vient d'être déplacée au clavier : son bouton garde le focus. */
  garderFocus: boolean;
  onFocusQuitte: () => void;
  onMonter?: () => void;
  onDescendre?: () => void;
  /** Monter et Descendre du menu (pas de suivi du focus : il revient au bouton « … »). */
  onMonterMenu?: () => void;
  onDescendreMenu?: () => void;
}

export const ContexteLigneTriable = createContext<LigneTriable | null>(null);

interface Renommage {
  libelle: string;
  initial: string;
  maxLength: number;
  onFin: (texte: string | null) => void;
}

interface Props {
  /** Identifiant de la ligne (`data-ligne`), pour lui rendre le focus. */
  id: string;
  /** Nom accessible du bouton « … ». */
  libelleMenu: string;
  courant?: boolean;
  /** Une suppression attend : la ligne se lit et garde le focus, mais aucun geste n'y fait rien. */
  suspendue?: boolean;
  /** Champ de renommage affiché à la place du bouton de la ligne. */
  renommage?: Renommage | null;
  onActiver: () => void;
  /** Attributs de plus sur le bouton de la ligne (`aria-expanded`…). */
  attributs?: ButtonHTMLAttributes<HTMLButtonElement>;
  /** Classes du bouton de la ligne (sa mise en page interne). */
  classeBouton?: string;
  /** Contenu du bouton : son texte commence par le nom de la ligne. */
  children: ReactNode;
  actions: ActionsLigne;
  /** Sous la ligne, dans le même élément de liste (détail d'une source). */
  dessous?: ReactNode;
}

export function LigneBarre({
  id,
  libelleMenu,
  courant = false,
  suspendue = false,
  renommage,
  onActiver,
  attributs,
  classeBouton,
  children,
  actions,
  dessous,
}: Props) {
  const triable = useContext(ContexteLigneTriable);
  const bouton = useRef<HTMLButtonElement>(null);
  const [menuOuvert, setMenuOuvert] = useState(false);
  const { declencheur, apres, surFermeture } = useActionApresMenu();
  const { epingle, onEpingler, onRenommer, archive, onArchiver, onSupprimer } = actions;
  const onMonter = triable?.onMonterMenu;
  const onDescendre = triable?.onDescendreMenu;

  // Un renommage fini au clavier rend le focus au bouton de la ligne. Quitté par un clic ailleurs,
  // il le laisse à l'élément cliqué.
  const rendreFocus = useRef(false);
  const enRenommage = Boolean(renommage);
  useEffect(() => {
    if (enRenommage || !rendreFocus.current) return;
    rendreFocus.current = false;
    bouton.current?.focus();
  }, [enRenommage]);

  // Après ⌥↑ ou ⌥↓, la ligne change de place dans le DOM : son bouton peut perdre le focus. Il le
  // reprend une fois, au rendu du déplacement, puis le suivi s'arrête.
  const garderFocus = triable?.garderFocus === true;
  const onFocusQuitte = triable?.onFocusQuitte;
  useLayoutEffect(() => {
    if (!garderFocus) return;
    const element = bouton.current;
    if (element && document.activeElement !== element) element.focus();
    onFocusQuitte?.();
  }, [garderFocus, onFocusQuitte]);

  // Ligne retirée alors qu'elle a le focus (suppression, archivage) : une autre le prend. Au
  // démontage elle est encore dans la page ; à la microtâche suivante, la liste est à jour.
  useLayoutEffect(() => {
    const element = bouton.current?.closest("li");
    return () => {
      if (!element?.contains(document.activeElement)) return;
      const rendreFocus = repliDuFocus(element);
      queueMicrotask(() => {
        if (document.activeElement === document.body) rendreFocus?.();
      });
    };
  }, []);

  function surTouche(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "F2" && onRenommer) {
      event.preventDefault();
      onRenommer();
    } else if (event.altKey && event.key === "ArrowUp" && triable?.onMonter) {
      event.preventDefault();
      triable.onMonter();
    } else if (event.altKey && event.key === "ArrowDown" && triable?.onDescendre) {
      event.preventDefault();
      triable.onDescendre();
    } else if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
      event.preventDefault();
      setMenuOuvert(true);
    }
  }

  const avecDeplacement = onMonter !== undefined || onDescendre !== undefined;

  return (
    <li
      ref={triable?.refNoeud}
      data-id={triable?.id}
      style={triable?.style}
      onContextMenu={(event) => {
        if (renommage) return;
        event.preventDefault();
        if (!suspendue) setMenuOuvert(true);
      }}
      className={classes(
        "group grid rounded-sm hover:bg-canvas-soft-2 focus-within:bg-canvas-soft-2",
        courant && "bg-canvas-soft-2",
        triable?.glissee && "relative z-10 bg-canvas shadow-level-3",
      )}
    >
      <div className="flex min-w-0 items-center">
        {renommage ? (
          <ChampRenommage
            {...renommage}
            onFin={(texte, auClavier) => {
              if (auClavier) rendreFocus.current = true;
              renommage.onFin(texte);
            }}
          />
        ) : (
          <button
            ref={bouton}
            type="button"
            data-ligne={id}
            aria-current={courant ? "true" : undefined}
            aria-disabled={suspendue || undefined}
            aria-keyshortcuts={
              !suspendue && (triable?.onMonter || triable?.onDescendre)
                ? "Alt+ArrowUp Alt+ArrowDown"
                : undefined
            }
            {...attributs}
            {...(suspendue ? undefined : triable?.ecouteurs)}
            onClick={suspendue ? undefined : onActiver}
            onKeyDown={suspendue ? undefined : surTouche}
            onBlur={(event) => {
              // Focus parti ailleurs (pas un nœud déplacé, dont `relatedTarget` est nul).
              if (event.relatedTarget !== null) triable?.onFocusQuitte();
            }}
            className={classes(
              "flex min-w-0 flex-1 items-center gap-2 rounded-sm px-2 py-1 text-left text-body-sm",
              courant && "font-medium text-ink",
              focusRing,
              inactif,
              classeBouton,
            )}
          >
            {epingle ? <Pin aria-hidden className="size-3 shrink-0 text-mute" /> : null}
            {children}
          </button>
        )}
        <DropdownMenu
          open={menuOuvert && !suspendue}
          onOpenChange={(ouvert) => setMenuOuvert(ouvert && !suspendue)}
        >
          <DropdownMenuTrigger asChild>
            <button
              ref={declencheur}
              type="button"
              aria-label={libelleMenu}
              aria-disabled={suspendue || undefined}
              className={classes(
                "mr-1 rounded-sm p-1 text-mute opacity-0 transition-opacity motion-reduce:transition-none",
                suspendue
                  ? "pointer-events-none focus-visible:opacity-50"
                  : "hover:text-ink focus-visible:opacity-100 data-[state=open]:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100",
                focusRing,
              )}
            >
              <MoreHorizontal aria-hidden className="size-4" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            align="end"
            className="w-48"
            // Le champ de renommage et les boîtes (supprimer, quitter une édition avant d'archiver)
            // s'ouvrent une fois le menu fermé.
            onCloseAutoFocus={surFermeture}
          >
            {onEpingler && epingle !== undefined ? (
              <DropdownMenuItem onSelect={onEpingler}>
                {epingle ? <PinOff aria-hidden /> : <Pin aria-hidden />}
                {epingle ? "Désépingler" : "Épingler"}
              </DropdownMenuItem>
            ) : null}
            {onMonter ? (
              <DropdownMenuItem onSelect={onMonter}>
                <ArrowUp aria-hidden />
                Monter
                <kbd className="ml-auto font-sans text-caption text-mute">⌥↑</kbd>
              </DropdownMenuItem>
            ) : null}
            {onDescendre ? (
              <DropdownMenuItem onSelect={onDescendre}>
                <ArrowDown aria-hidden />
                Descendre
                <kbd className="ml-auto font-sans text-caption text-mute">⌥↓</kbd>
              </DropdownMenuItem>
            ) : null}
            {avecDeplacement && (onRenommer || onArchiver) ? <DropdownMenuSeparator /> : null}
            {onRenommer ? (
              <DropdownMenuItem onSelect={() => apres(onRenommer)}>
                <Pencil aria-hidden />
                Renommer
                <kbd className="ml-auto font-sans text-caption text-mute">F2</kbd>
              </DropdownMenuItem>
            ) : null}
            {onArchiver && archive !== undefined ? (
              <DropdownMenuItem onSelect={() => apres(onArchiver)}>
                {archive ? <ArchiveRestore aria-hidden /> : <Archive aria-hidden />}
                {archive ? "Désarchiver" : "Archiver"}
              </DropdownMenuItem>
            ) : null}
            {actions.onDelier ? (
              <DropdownMenuItem onSelect={actions.onDelier}>
                <Unlink2 aria-hidden />
                Délier
              </DropdownMenuItem>
            ) : null}
            {onSupprimer ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem variant="destructive" onSelect={() => apres(onSupprimer)}>
                  <Trash2 aria-hidden />
                  {actions.libelleSupprimer ?? "Supprimer"}
                </DropdownMenuItem>
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {dessous}
    </li>
  );
}
