import {
  createContext,
  useContext,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Input } from "@/components/ui/input";
import { repliDuFocus } from "@/lib/repliFocus";
import {
  confirmationSuppression,
  creerSuppression,
  type Confirmation,
  type GenreSuppression,
  type Suppression,
} from "@/lib/suppression";

/**
 * Confirmation d'une suppression (spec 22) : `demander(objet)` ouvre la boîte, rien n'est
 * supprimé avant « Supprimer ». `supprimer` peut changer d'un rendu à l'autre.
 */
export function useSuppression<T>(supprimer: (objet: T) => unknown): Suppression<T> {
  // La dernière fonction reçue : `confirmer` l'appelle, pas celle du premier rendu.
  const action = useRef(supprimer);
  useLayoutEffect(() => {
    action.current = supprimer;
  });
  // L'objet en attente est recopié dans l'état pour que la boîte se redessine.
  const [attente, setAttente] = useState<{ objet: T } | null>(null);
  const instance = useRef<Suppression<T> | null>(null);
  // Créée au premier clic, hors rendu : les refs ne se lisent que dans les gestionnaires.
  const obtenir = () => {
    const creee =
      instance.current ??
      creerSuppression<T>(
        (objet) => action.current(objet),
        () => {
          const objet = creee.enAttente();
          setAttente(objet === null ? null : { objet });
        },
      );
    instance.current = creee;
    return creee;
  };
  return {
    demander: (objet) => obtenir().demander(objet),
    annuler: () => obtenir().annuler(),
    confirmer: () => obtenir().confirmer(),
    enAttente: () => (attente === null ? null : attente.objet),
  };
}

/**
 * Élément stable qui reprend le focus quand le bouton d'origine n'est plus utilisable : le titre
 * de la rubrique des Paramètres. Rendu focalisable (`tabIndex={-1}`) par la vue qui le fournit.
 */
export const RetourSuppression = createContext<RefObject<HTMLElement | null> | null>(null);

interface Props<T> {
  suppression: Suppression<T>;
  genre?: GenreSuppression;
  /** Texte propre, pour un objet qui n'a pas de genre dans `lib/suppression.ts` (spec 26). */
  texte?: (objet: T) => Confirmation;
  /** Nom de l'objet tel que l'interface l'affiche. */
  nom: (objet: T) => string;
  /**
   * Spec 46 : texte exact à retaper pour activer « Supprimer » (nom d'un projet). Sans cette
   * prop, la boîte ne demande rien de plus.
   */
  retaper?: (objet: T) => string;
}

/** La boîte commune à toutes les suppressions : elle nomme l'objet et dit ce qui est perdu. */
export function ConfirmationSuppression<T>({
  suppression,
  genre,
  texte: propre,
  nom,
  retaper,
}: Props<T>) {
  const objet = suppression.enAttente();
  // Saisie de confirmation : repartie de zéro à chaque nouvel objet en attente.
  const attendu = objet !== null && retaper ? retaper(objet) : null;
  const [saisie, setSaisie] = useState({ pour: attendu, texte: "" });
  if (saisie.pour !== attendu) setSaisie({ pour: attendu, texte: "" });
  const idSaisie = useId();
  const courante =
    objet === null
      ? null
      : propre
        ? propre(objet)
        : genre
          ? confirmationSuppression(genre, nom(objet))
          : null;
  // Le texte reste affiché pendant la fermeture de la boîte.
  const [affichee, setAffichee] = useState<Confirmation | null>(courante);
  if (courante && courante.titre !== affichee?.titre) setAffichee(courante);
  const texte = courante ?? affichee;
  // Sans déclencheur Radix, la boîte rend elle-même le focus : au bouton qui l'a ouverte s'il est
  // encore là et actif, sinon à l'élément stable de la vue (sous WebKit un clic ne donne pas le
  // focus au bouton, et après suppression il a disparu ou attend, désactivé). Une ligne de la
  // barre partie avant la fermeture le laisse à sa voisine ; partie après, `LigneBarre` s'en charge.
  const stable = useContext(RetourSuppression);
  const origine = useRef<HTMLElement | null>(null);
  const repli = useRef<(() => void) | null>(null);

  return (
    <AlertDialog
      open={objet !== null}
      onOpenChange={(ouverte) => {
        if (!ouverte) suppression.annuler();
      }}
    >
      <AlertDialogContent
        size="sm"
        onOpenAutoFocus={() => {
          const actif = document.activeElement;
          origine.current = actif instanceof HTMLElement && actif !== document.body ? actif : null;
          repli.current = repliDuFocus(origine.current);
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          const bouton = origine.current;
          const utilisable = bouton?.isConnected && !bouton.matches(":disabled");
          if (!utilisable && repli.current) repli.current();
          else (utilisable ? bouton : stable?.current)?.focus();
        }}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>{texte?.titre}</AlertDialogTitle>
          <AlertDialogDescription>{texte?.perte}</AlertDialogDescription>
        </AlertDialogHeader>
        {attendu !== null ? (
          <div className="grid gap-1.5">
            <label htmlFor={idSaisie} className="text-body-sm text-ink">
              Pour confirmer, retape le nom exact : <strong className="break-all">{attendu}</strong>
            </label>
            <Input
              id={idSaisie}
              value={saisie.texte}
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => setSaisie({ pour: attendu, texte: event.target.value })}
            />
          </div>
        ) : null}
        <AlertDialogFooter>
          <AlertDialogCancel>Annuler</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={attendu !== null && saisie.texte !== attendu}
            onClick={() => void suppression.confirmer()}
          >
            Supprimer
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
