import { useContext, useEffect, useRef, useState, type FormEvent } from "react";
import { Trash2, Upload } from "lucide-react";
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
import { Textarea } from "@/components/ui/textarea";
import {
  ajouterDocument,
  definirEntete,
  lireDocumentEtPassages,
  supprimerDocument,
  type DocumentFiche,
  type PassageDocument,
  type ProjetOuvert,
  type StatutDocument,
} from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { ContexteGardeBrouillons, useDeclarerBrouillon } from "./ContexteBrouillons";
import { Chargement } from "./Chargement";
import { dateDePeremption } from "./peremption";
import { libelleNumeros, sectionsDuDocument, visePassage } from "./passagesDocument";
import type { CibleDocument } from "./rubriques";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
  /** Document et passage à montrer à l'ouverture (« Voir le document » d'une preuve, spec 51). */
  cible?: CibleDocument | null;
}

const STATUTS: { valeur: StatutDocument; libelle: string }[] = [
  { valeur: "stable", libelle: "Stable" },
  { valeur: "draft", libelle: "Brouillon" },
  { valeur: "deprecated", libelle: "Obsolète (hors contexte)" },
];

const FORMATS = ".md,.txt,.pdf,.pptx,.docx";
const APERCU = 1500;
const champ = "grid gap-1 text-caption text-mute";

function liste(texte: string): string[] {
  return texte
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
}

export function RubriqueConnaissances({ projet, onChange, cible = null }: Props) {
  const documents = projet.documents ?? [];
  const [choisi, setChoisi] = useState<string | null>(cible?.document ?? null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  // Le « Enregistré » vit ici : la fiche est remontée dès que l'en-tête change (sa clé), ce qui
  // effacerait un état local au moment même de l'enregistrement.
  const [enregistreId, setEnregistreId] = useState<string | null>(null);
  const entree = useRef<HTMLInputElement>(null);
  const garde = useContext(ContexteGardeBrouillons);
  const fiche = documents.find((d) => d.id === choisi) ?? null;

  function choisirDocument(id: string | null) {
    if (id === choisi) return;
    if (garde) {
      garde.demanderSortie("connaissances", { type: "rubrique", cible: `doc:${id ?? ""}` }, () =>
        setChoisi(id),
      );
    } else {
      setChoisi(id);
    }
  }

  async function deposer(fichiers: File[]) {
    if (fichiers.length === 0) return;
    setOccupe(true);
    setErreur(null);
    const echecs: string[] = [];
    let dernier: DocumentFiche | null = null;
    for (const fichier of fichiers) {
      try {
        dernier = await ajouterDocument(projet.id, fichier);
      } catch (e) {
        echecs.push(`${fichier.name} : ${messageErreur(e)}`);
      }
    }
    try {
      await onChange();
    } catch (e) {
      echecs.push(messageErreur(e));
    }
    if (dernier) choisirDocument(dernier.id);
    if (echecs.length > 0) setErreur(echecs.join(" "));
    setOccupe(false);
  }

  return (
    <>
      <p className="text-body-sm text-mute">
        Notes, PDF, anciens PowerPoint : chaque document porte un en-tête qui dit de quoi il parle.
        Il n'entre dans le contexte que s'il est utile à la demande, ou si tu le cites par{" "}
        <code>@document</code> dans un message.
      </p>
      <div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe}
          onClick={() => entree.current?.click()}
        >
          <Upload aria-hidden />
          Déposer des documents
        </Button>
        <input
          ref={entree}
          type="file"
          multiple
          accept={FORMATS}
          hidden
          aria-label="Choisir des documents (md, txt, pdf, pptx, docx)"
          onChange={(event) => {
            void deposer([...(event.target.files ?? [])]);
            event.target.value = "";
          }}
        />
      </div>

      {documents.length === 0 ? (
        <div className="grid justify-items-start gap-2 rounded-md border border-hairline bg-canvas-soft p-3">
          <p className="text-body-sm text-mute">
            Aucun document. Formats : .md, .txt, .pdf, .pptx, .docx.
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={occupe}
            onClick={() => entree.current?.click()}
          >
            <Upload aria-hidden />
            Déposer des documents
          </Button>
        </div>
      ) : (
        <ul aria-label="Documents du projet" className="grid gap-1">
          {documents.map((d) => (
            <li key={d.id}>
              <button
                type="button"
                aria-pressed={d.id === choisi}
                onClick={() => choisirDocument(d.id === choisi ? null : d.id)}
                className={classes(
                  "flex w-full flex-wrap items-baseline gap-x-3 gap-y-0.5 rounded-sm border border-hairline px-3 py-2 text-left text-body-sm transition-appui hover:bg-canvas-soft-2 motion-reduce:transition-none",
                  focusRing,
                  d.id === choisi && "bg-canvas-soft-2",
                )}
              >
                <span className="min-w-0 flex-1 truncate text-body-sm-strong text-ink">
                  {d.titre}
                </span>
                <span className="text-caption text-mute">{d.type}</span>
                {d.etiquettes.length > 0 ? (
                  <span className="text-caption text-mute">{d.etiquettes.join(", ")}</span>
                ) : null}
                {d.statut === "deprecated" ? (
                  <span className="text-caption text-mute">obsolète</span>
                ) : null}
                {d.perime ? (
                  <span className="rounded-sm bg-warning-soft px-1.5 text-caption text-warning-deep">
                    périmé
                  </span>
                ) : null}
              </button>
            </li>
          ))}
        </ul>
      )}

      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      {occupe ? <Chargement /> : null}

      {fiche ? (
        <FicheDocument
          // Un autre document, ou un en-tête relu, repart de champs à jour.
          key={`${fiche.id}:${fiche.titre}:${fiche.description}:${fiche.statut}`}
          projet={projet}
          fiche={fiche}
          onChange={onChange}
          enregistre={enregistreId === fiche.id}
          onEnregistre={(vrai) => setEnregistreId(vrai ? fiche.id : null)}
          onSupprime={() => setChoisi(null)}
          passageVise={cible?.document === fiche.id ? cible.passage : null}
        />
      ) : null}
      {cible && documents.length > 0 && !documents.some((d) => d.id === cible.document) ? (
        <p role="status" className="text-body-sm text-mute">
          Le document @{cible.document} n'est plus dans le projet.
        </p>
      ) : null}
    </>
  );
}

interface FicheProps {
  projet: ProjetOuvert;
  fiche: DocumentFiche;
  onChange: () => Promise<void>;
  /** L'en-tête vient d'être enregistré (état porté par le parent, qui survit au remontage). */
  enregistre: boolean;
  onEnregistre: (enregistre: boolean) => void;
  onSupprime: () => void;
  /** Numéro du passage cité par un support (spec 51), à montrer dans les sections. */
  passageVise: number | null;
}

function FicheDocument({
  projet,
  fiche,
  onChange,
  enregistre,
  onEnregistre,
  onSupprime,
  passageVise,
}: FicheProps) {
  const [titre, setTitre] = useState(fiche.titre);
  const [description, setDescription] = useState(fiche.description);
  const [etiquettes, setEtiquettes] = useState(fiche.etiquettes.join(", "));
  // Une source supprimée n'a plus de case à décocher : elle ne repart pas vers l'agent.
  const [tables, setTables] = useState(() =>
    fiche.tables.filter((t) => projet.sources.some((s) => s.table === t)),
  );
  const [statut, setStatut] = useState<StatutDocument>(fiche.statut);
  // La fiche rend une date (`AAAA-MM-JJ`) ; le fichier, lui, porte une date-heure (spec 22).
  // `dateDePeremption` accepte aussi une date-heure, au cas où la fiche la rendrait un jour.
  const [peremption, setPeremption] = useState(() => dateDePeremption(fiche.stale_after));
  const [peremptionTouchee, setPeremptionTouchee] = useState(false);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [texte, setTexte] = useState<string | null>(null);
  const [passages, setPassages] = useState<PassageDocument[]>([]);
  const [erreurTexte, setErreurTexte] = useState<string | null>(null);
  const sectionVisee = useRef<HTMLLIElement>(null);

  useEffect(() => {
    let courant = true;
    lireDocumentEtPassages(projet.id, fiche.id)
      .then((lu) => {
        if (!courant) return;
        setTexte(lu.texte);
        setPassages(lu.passages);
      })
      .catch((e: unknown) => {
        if (courant) setErreurTexte(messageErreur(e));
      });
    return () => {
      courant = false;
    };
  }, [projet.id, fiche.id]);

  const tablesInitiales = fiche.tables.filter((t) => projet.sources.some((s) => s.table === t));
  const etiquettesInitiales = fiche.etiquettes.join(", ");
  const peremptionInitiale = dateDePeremption(fiche.stale_after);

  const tablesProjet = projet.sources.map((s) => s.table);

  const modifie =
    titre !== fiche.titre ||
    description !== fiche.description ||
    etiquettes !== etiquettesInitiales ||
    statut !== fiche.statut ||
    peremption !== peremptionInitiale ||
    tables.length !== tablesInitiales.length ||
    tables.some((t, i) => t !== tablesInitiales[i]);

  async function enregistrerEntete(): Promise<boolean> {
    setOccupe(true);
    setErreur(null);
    onEnregistre(false);
    try {
      await definirEntete(projet.id, fiche.id, {
        title: titre.trim(),
        description: description.trim(),
        tags: liste(etiquettes),
        tables,
        status: statut,
        // Non rendue par `ouvrir` : sans saisie, la clé est omise plutôt que vidée.
        ...(peremptionTouchee || fiche.stale_after !== undefined
          ? { stale_after: peremption.trim() || null }
          : {}),
      });
      await onChange();
      onEnregistre(true);
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  async function enregistrer(event: FormEvent) {
    event.preventDefault();
    await enregistrerEntete();
  }

  useDeclarerBrouillon("connaissances", {
    modifie,
    enregistrer: enregistrerEntete,
    abandonner: () => {
      setTitre(fiche.titre);
      setDescription(fiche.description);
      setEtiquettes(etiquettesInitiales);
      setTables(tablesInitiales);
      setStatut(fiche.statut);
      setPeremption(peremptionInitiale);
      setPeremptionTouchee(false);
      setErreur(null);
    },
  });

  async function supprimer() {
    setOccupe(true);
    setErreur(null);
    try {
      await supprimerDocument(projet.id, fiche.id);
      await onChange();
      onSupprime();
    } catch (e) {
      setErreur(messageErreur(e));
      setOccupe(false);
    }
  }
  const suppression = useSuppression<DocumentFiche>(() => supprimer());

  const plan = fiche.plan ?? [];
  const sections = sectionsDuDocument(passages);
  const vise = visePassage(passages, passageVise);
  const sectionDuVise = vise.etat === "trouve" ? vise.section : null;
  useEffect(() => {
    if (sectionDuVise !== null) {
      sectionVisee.current?.scrollIntoView({
        block: "nearest",
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      });
    }
  }, [sectionDuVise, passages]);
  return (
    <section
      aria-label={`Fiche de ${fiche.titre}`}
      className="grid gap-3 rounded-md border border-hairline p-4"
    >
      <p className="text-caption text-mute">
        @{fiche.id} · {fiche.type} · {fiche.taille_texte.toLocaleString("fr-FR")} caractères
      </p>
      <form onSubmit={(event) => void enregistrer(event)} className="grid gap-3">
        <label className={champ}>
          Titre
          <Input
            value={titre}
            onChange={(e) => setTitre(e.target.value)}
            maxLength={120}
            required
          />
        </label>
        <label className={champ}>
          Description (ce que contient le document, 300 caractères au plus)
          <Textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            maxLength={300}
            rows={2}
          />
        </label>
        <label className={champ}>
          Étiquettes, séparées par une virgule (10 au plus)
          <Input value={etiquettes} onChange={(e) => setEtiquettes(e.target.value)} />
        </label>
        {tablesProjet.length > 0 ? (
          <fieldset className="grid gap-1">
            <legend className="text-caption text-mute">Sources dont il est issu</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {tablesProjet.map((table) => (
                <label key={table} className="flex items-center gap-2 text-body-sm text-ink">
                  <input
                    type="checkbox"
                    checked={tables.includes(table)}
                    onChange={(e) =>
                      setTables(
                        e.target.checked ? [...tables, table] : tables.filter((t) => t !== table),
                      )
                    }
                  />
                  {table}
                </label>
              ))}
            </div>
          </fieldset>
        ) : null}
        <div className="grid grid-cols-2 gap-3">
          <div className={champ}>
            <span id={`statut-${fiche.id}`}>Statut</span>
            <Select value={statut} onValueChange={(v) => setStatut(v as StatutDocument)}>
              <SelectTrigger size="sm" aria-labelledby={`statut-${fiche.id}`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {STATUTS.map((s) => (
                  <SelectItem key={s.valeur} value={s.valeur}>
                    {s.libelle}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <label className={champ}>
            Périmé à partir du (facultatif)
            <Input
              type="date"
              value={peremption}
              onChange={(e) => {
                setPeremption(e.target.value);
                setPeremptionTouchee(true);
              }}
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" size="sm" disabled={occupe}>
            Enregistrer l'en-tête
          </Button>
          {enregistre && !modifie ? (
            <span role="status" className="text-body-sm text-mute">
              Enregistré
            </span>
          ) : null}
          <span className="flex-1" />
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={occupe}
            onClick={() => suppression.demander(fiche)}
          >
            <Trash2 aria-hidden />
            Supprimer
          </Button>
        </div>
      </form>
      <ConfirmationSuppression suppression={suppression} genre="document" nom={(d) => d.titre} />
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}

      {plan.length > 0 ? (
        <div className="grid gap-1">
          <h3 className="text-body-sm-strong text-ink">Plan</h3>
          <ol className="grid list-decimal gap-0.5 pl-5 text-body-sm text-mute">
            {plan.map((titrePlan, index) => (
              <li key={`${index}:${titrePlan}`}>{titrePlan}</li>
            ))}
          </ol>
        </div>
      ) : null}

      {vise.etat === "trouve" ? (
        <p role="status" className="text-body-sm text-ink">
          Cité par le support : passage {vise.passage}
          {vise.section ? `, section « ${vise.section} »` : ""}.
        </p>
      ) : null}
      {vise.etat === "absent" ? (
        <p role="status" className="text-body-sm text-mute">
          Le passage {vise.passage} n'existe plus dans ce document (il a été redéposé).
        </p>
      ) : null}

      {sections.length > 0 ? (
        <div className="grid gap-1">
          <h3 className="text-body-sm-strong text-ink">Sections</h3>
          <ul aria-label="Sections du document" className="grid gap-0.5 text-body-sm text-mute">
            {sections.map((s) => {
              const estVisee = vise.etat === "trouve" && s.numeros.includes(vise.passage);
              return (
                <li
                  key={s.section}
                  ref={estVisee ? sectionVisee : undefined}
                  aria-current={estVisee ? "true" : undefined}
                  className={classes(
                    "rounded-sm px-2 py-0.5",
                    estVisee && "bg-link-bg-soft text-ink",
                  )}
                >
                  {/* Titre de document : une donnée, affichée en texte brut. */}
                  {s.section || "Sans titre"}
                  <span className="text-caption text-mute"> · {libelleNumeros(s.numeros)}</span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      <div className="grid gap-1">
        <h3 className="text-body-sm-strong text-ink">Aperçu du texte</h3>
        {erreurTexte ? (
          <p className="text-body-sm text-mute">Aperçu indisponible : {erreurTexte}</p>
        ) : texte === null ? (
          <Chargement />
        ) : (
          // Contenu de document : une donnée, affichée en texte brut.
          <pre className="max-h-60 overflow-auto rounded-sm bg-canvas-soft p-3 text-caption whitespace-pre-wrap text-mute">
            {texte.length > APERCU ? `${texte.slice(0, APERCU)}…` : texte || "Texte vide."}
          </pre>
        )}
      </div>
    </section>
  );
}
