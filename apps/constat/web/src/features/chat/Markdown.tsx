import {
  isValidElement,
  memo,
  useId,
  useMemo,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { classes, focusRing } from "@/lib/ui";
import { decouperBlocs } from "./blocs";
import {
  BULLE_ABSENT,
  BULLE_VERIFIE,
  bulleCalcul,
  decouperTexteChiffres,
  memesDonnees,
  ouvrirPreuveNombre,
  positionsUtf16,
  preuveDeNombre,
  type CelluleChiffre,
  type NombreConversation,
} from "./chiffres";

/**
 * Adresse à ne pas répéter entre parenthèses : celle d'un lien automatique (adresse nue), ou une
 * ancre interne (renvoi de note de GFM).
 */
function adresseSuperflue(texte: string, adresse: string): boolean {
  return (
    adresse.startsWith("#") ||
    adresse === texte ||
    adresse === `http://${texte}` ||
    adresse === `mailto:${texte}`
  );
}

function texteDe(enfants: ReactNode): string {
  if (typeof enfants === "string" || typeof enfants === "number") return String(enfants);
  if (Array.isArray(enfants)) return enfants.map(texteDe).join("");
  if (isValidElement<{ children?: ReactNode }>(enfants)) return texteDe(enfants.props.children);
  return "";
}

// Spec 22 : un lien écrit par le modèle n'est pas cliquable. Son texte, puis l'adresse entre
// parenthèses, en texte simple.
const COMPOSANTS: Components = {
  a: ({ children, href }) => (
    <span>
      {children}
      {href && !adresseSuperflue(texteDe(children), href) ? ` (${href})` : null}
    </span>
  ),
  // Un tableau large défile dans son cadre : il n'élargit pas la colonne du chat.
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-body-sm tabular-nums">{children}</table>
    </div>
  ),
  th: ({ children, style }) => (
    <th
      style={style}
      className="border-b border-hairline px-3 py-1.5 text-left align-bottom text-body-sm-strong first:pl-0 last:pr-0"
    >
      {children}
    </th>
  ),
  td: ({ children, style }) => (
    <td
      style={style}
      className="border-b border-hairline px-3 py-1.5 text-left align-top first:pl-0 last:pr-0"
    >
      {children}
    </td>
  ),
};

const PLUGINS_REMARK = [remarkGfm];

interface NoeudHast {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: NoeudHast[];
  position?: {
    start?: { offset?: number };
    end?: { offset?: number };
  };
}

function segmentsDuNoeud(
  valeur: string,
  debutNoeud: number,
  finNoeud: number | undefined,
  nombres: readonly NombreConversation[],
) {
  if (finNoeud === undefined || finNoeud - debutNoeud === valeur.length) {
    return decouperTexteChiffres(valeur, nombres, debutNoeud);
  }
  // Cas rare (caractères échappés ou retours à la ligne indentés) : projette les entrées comprises
  // dans le nœud sur le texte décodé sans dépasser ni déplacer une occurrence.
  const origines = new Map<NombreConversation, NombreConversation>();
  const ajustees: NombreConversation[] = [];
  let curseur = 0;
  const dansNoeud = nombres
    .filter(
      (n) =>
        (n.etat === "absent" || n.etat === "retrouve") &&
        n.debut >= debutNoeud &&
        n.fin <= finNoeud,
    )
    .sort((a, b) => a.debut - b.debut);
  for (const entree of dansNoeud) {
    const direct = entree.debut - debutNoeud;
    const position =
      direct >= curseur && valeur.slice(direct, direct + entree.nombre.length) === entree.nombre
        ? direct
        : valeur.indexOf(entree.nombre, curseur);
    if (position === -1) continue;
    const copie: NombreConversation = {
      ...entree,
      debut: position,
      fin: position + entree.nombre.length,
    };
    origines.set(copie, entree);
    ajustees.push(copie);
    curseur = position + entree.nombre.length;
  }
  return decouperTexteChiffres(valeur, ajustees, 0).map((s) =>
    s.type === "texte" ? s : { ...s, entree: origines.get(s.entree) ?? s.entree },
  );
}

/**
 * Plugin rehype (spec 40) : découpe les nœuds texte d'après `debut`/`fin` sur le texte brut du
 * message, en conservant toute la structure Markdown (gras, listes, tableaux, liens).
 */
function pluginChiffres(
  nombres: readonly NombreConversation[],
): NonNullable<ComponentProps<typeof ReactMarkdown>["rehypePlugins"]>[number] {
  const indexParEntree = new Map<NombreConversation, number>();
  nombres.forEach((n, i) => indexParEntree.set(n, i));

  function visiter(noeud: NoeudHast) {
    // Le code n'est pas exclu : tout nombre `absent` doit être marqué, sinon le compte « n nombres
    // non retrouvés » sous la réponse dépasserait ce qu'on voit.
    if (!Array.isArray(noeud.children)) return;
    let modifie = false;
    const suivants: NoeudHast[] = [];
    for (const enfant of noeud.children) {
      const debut = enfant.position?.start?.offset;
      if (enfant.type === "text" && typeof enfant.value === "string" && debut !== undefined) {
        const segments = segmentsDuNoeud(
          enfant.value,
          debut,
          enfant.position?.end?.offset,
          nombres,
        );
        if (segments.length === 1 && segments[0]?.type === "texte") {
          suivants.push(enfant);
          continue;
        }
        modifie = true;
        for (const segment of segments) {
          if (segment.type === "texte") {
            suivants.push({ type: "text", value: segment.texte });
          } else {
            const index = indexParEntree.get(segment.entree);
            suivants.push({
              type: "element",
              tagName: "span",
              properties: { "data-chiffre-index": index !== undefined ? String(index) : "" },
              children: [{ type: "text", value: segment.texte }],
            });
          }
        }
      } else {
        visiter(enfant);
        suivants.push(enfant);
      }
    }
    if (modifie) noeud.children = suivants;
  }

  return () => (arbre: NoeudHast) => {
    visiter(arbre);
  };
}

/**
 * Nombre `absent` : focalisable (clavier, tactile), annoncé avec sa bulle, bulle visible au survol
 * (`title`), au focus et au toucher. Échap la referme. Aucune animation.
 */
function NombreAbsent({ children }: { children: ReactNode }) {
  const [ouvert, setOuvert] = useState(false);
  const idBulle = useId();
  return (
    <span
      role="mark"
      tabIndex={0}
      title={BULLE_ABSENT}
      // Le nom dit « non retrouvé » ; la bulle complète est la description (`title`, puis le
      // `tooltip` quand il est ouvert). Pas de doublon : un lecteur d'écran lit la bulle une fois.
      aria-label={`${texteDe(children)}, nombre non retrouvé`}
      aria-describedby={ouvert ? idBulle : undefined}
      onFocus={() => setOuvert(true)}
      onBlur={() => setOuvert(false)}
      onClick={() => setOuvert((o) => !o)}
      onKeyDown={(evenement) => {
        if (evenement.key === "Escape" && ouvert) {
          evenement.stopPropagation();
          setOuvert(false);
        }
      }}
      className={classes(
        "relative cursor-help rounded-sm underline decoration-warning-deep decoration-dotted decoration-2 underline-offset-4",
        focusRing,
      )}
    >
      {children}
      {ouvert ? (
        <span
          id={idBulle}
          role="tooltip"
          className="absolute top-full left-0 z-10 mt-1 block w-max max-w-64 rounded-sm border border-hairline bg-canvas px-2 py-1 text-caption font-normal text-ink no-underline shadow-level-3"
        >
          {BULLE_ABSENT}
        </span>
      ) : null}
    </span>
  );
}

const CLASSES =
  "grid gap-3 text-body-md [&_code]:font-mono [&_code]:text-code [&_ol]:list-decimal [&_ol]:pl-5 [&_pre]:overflow-x-auto [&_pre]:rounded-sm [&_pre]:bg-canvas-soft [&_pre]:p-3 [&_ul]:list-disc [&_ul]:pl-5";

interface PropsRendu {
  children: string;
  chiffres?: readonly NombreConversation[] | null;
  onOuvrirPreuve?: (cellule: CelluleChiffre, entree: NombreConversation) => void;
}

// react-markdown produit des éléments React : pas de HTML injecté, donc rien à assainir.
// Pas d'image : une URL écrite par le modèle déclencherait une requête vers l'extérieur.
function Rendu({ children, chiffres, onOuvrirPreuve }: PropsRendu) {
  // Positions du serveur (points de code) converties en UTF-16, entrées mal placées écartées.
  const actifs = useMemo(() => {
    if (!chiffres || chiffres.length === 0) return null;
    const utiles = positionsUtf16(children, chiffres);
    return utiles.length > 0 ? utiles : null;
  }, [children, chiffres]);
  const rehypePlugins = useMemo(() => (actifs ? [pluginChiffres(actifs)] : undefined), [actifs]);
  const components = useMemo<Components>(() => {
    if (!actifs) return COMPOSANTS;
    return {
      ...COMPOSANTS,
      span: ({ children: contenu, ...props }) => {
        const indexBrut = (props as Record<string, unknown>)["data-chiffre-index"];
        if (typeof indexBrut !== "string" || indexBrut === "") return <span>{contenu}</span>;
        const entree = actifs[Number(indexBrut)];
        if (!entree) return <span>{contenu}</span>;
        if (entree.etat === "absent") return <NombreAbsent>{contenu}</NombreAbsent>;
        const cellule = preuveDeNombre(entree);
        const bulle = entree.calcul ? bulleCalcul(entree.calcul) : undefined;
        // Nombre retrouvé sans cellule citable (colonne sensible) : un indice discret qu'il est
        // vérifié, sans rien révéler de la source.
        if (!cellule) {
          return (
            <span
              title={bulle ?? BULLE_VERIFIE}
              className="underline decoration-hairline decoration-1 underline-offset-4"
            >
              {contenu}
            </span>
          );
        }
        const bouton = (
          <button
            type="button"
            onClick={() => onOuvrirPreuve && ouvrirPreuveNombre(entree, onOuvrirPreuve)}
            aria-label={`Voir la preuve de ${entree.nombre} dans l'analyse ${cellule.analyse}`}
            className={classes(
              "inline cursor-pointer rounded-sm underline decoration-link decoration-1 underline-offset-4 hover:text-link-deep",
              focusRing,
            )}
          >
            {contenu}
          </button>
        );
        // Spec 75 : la bulle du calcul, portée par le nombre (pas de `title` sur un bouton,
        // spec 68).
        return bulle ? <span title={bulle}>{bouton}</span> : bouton;
      },
    };
  }, [actifs, onOuvrirPreuve]);

  return (
    <ReactMarkdown
      remarkPlugins={PLUGINS_REMARK}
      rehypePlugins={rehypePlugins}
      disallowedElements={["img"]}
      unwrapDisallowed
      components={components}
    >
      {children}
    </ReactMarkdown>
  );
}

// Un bloc fini ne change plus : `memo` compare le texte et saute son rendu.
const Bloc = memo(Rendu);

function MarkdownBrut({ children, chiffres, onOuvrirPreuve }: PropsRendu) {
  return (
    <div className={CLASSES}>
      <Rendu chiffres={chiffres} onOuvrirPreuve={onOuvrirPreuve}>
        {children}
      </Rendu>
    </div>
  );
}

// Pendant le flux, `stream.values` change à chaque morceau : une réponse ancienne ne se reparse que
// si son texte, ses marques (comparées par valeur) ou son rappel changent.
export const Markdown = memo(
  MarkdownBrut,
  (avant, apres) =>
    avant.children === apres.children &&
    avant.onOuvrirPreuve === apres.onOuvrirPreuve &&
    memesDonnees(avant.chiffres, apres.chiffres),
);

/**
 * Message en cours de flux (spec 09) : découpé en blocs, seul le dernier est rendu à nouveau à
 * chaque morceau reçu. Mêmes règles que `Markdown`.
 */
export function MarkdownEnCours({ children }: { children: string }) {
  const blocs = decouperBlocs(children);
  return (
    <div className={CLASSES}>
      {blocs.map((bloc, index) => (
        // Les blocs ne se réordonnent pas : l'index est une clé stable.
        <Bloc key={index}>{bloc}</Bloc>
      ))}
    </div>
  );
}
