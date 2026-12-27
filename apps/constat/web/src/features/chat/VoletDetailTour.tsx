import { useId, useRef, useState, type ReactNode } from "react";
import {
  Check,
  ChevronRight,
  CircleAlert,
  Copy,
  Database,
  Eye,
  EyeOff,
  TriangleAlert,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { libelleNiveauTour } from "./reflexion";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { lireContexte } from "@/lib/projets";
import { classes, focusRing, lienRubrique, messageErreur } from "@/lib/ui";
import {
  libelleDecisionPerimetre,
  classeLisible,
  libelleOrigineDocument,
  libelleOrigineModele,
  libelleSectionTete,
  marqueSection,
  ORDRE_SECTIONS_TETE,
  texteCache,
  type DetailDuTour,
  type SectionDetail,
} from "./detailTour";

interface Props {
  projet: string;
  detail: DetailDuTour;
  /** Budget et taille du contexte de tout le fil (spec 107 : il quitte l'en-tête). */
  conversation?: string;
  /** Bloc `<contexte_tour>` du dernier tour, lu dans l'état du fil (spec 23). */
  contexteTour?: string;
}

type EtatContexteBrut =
  | { statut: "inactif" }
  | { statut: "chargement" }
  | { statut: "pret"; contexte: string }
  | { statut: "erreur"; message: string };

function formaterNombre(valeur: number): string {
  return valeur.toLocaleString("fr-FR");
}

function formaterDuree(secondes?: number): string {
  if (typeof secondes !== "number" || !Number.isFinite(secondes)) return "0 s";
  return `${secondes.toLocaleString("fr-FR", { maximumFractionDigits: 2 })} s`;
}

function formaterProbabilite(probabilite: number | null): string {
  if (typeof probabilite !== "number" || !Number.isFinite(probabilite)) return "inconnue";
  return probabilite.toFixed(2).replace(".", ",");
}

function sectionsOrdonnees(sections: Record<string, SectionDetail>): [string, SectionDetail][] {
  const vues = new Set<string>();
  const resultat: [string, SectionDetail][] = [];
  for (const nom of ORDRE_SECTIONS_TETE) {
    const sec = sections[nom];
    if (sec) {
      resultat.push([nom, sec]);
      vues.add(nom);
    }
  }
  for (const [nom, sec] of Object.entries(sections)) {
    if (!vues.has(nom)) resultat.push([nom, sec]);
  }
  return resultat;
}

function BlocRepliable({
  titre,
  resume,
  ouvertParDefaut = false,
  children,
}: {
  titre: string;
  resume?: string;
  ouvertParDefaut?: boolean;
  children: ReactNode;
}) {
  const [ouvert, setOuvert] = useState(ouvertParDefaut);

  return (
    <Collapsible
      open={ouvert}
      onOpenChange={setOuvert}
      className="rounded-md border border-hairline bg-canvas"
    >
      <CollapsibleTrigger
        className={classes(
          "group flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left hover:bg-canvas-soft",
          focusRing,
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5 text-body-sm-strong text-ink">
          <ChevronRight
            aria-hidden
            className="size-3.5 shrink-0 text-mute transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
          />
          <span>{titre}</span>
        </span>
        {resume ? (
          <span className="shrink-0 text-caption text-mute tabular-nums">{resume}</span>
        ) : null}
      </CollapsibleTrigger>
      <CollapsibleContent anime>
        <div className="border-t border-hairline px-3 py-2.5">{children}</div>
      </CollapsibleContent>
    </Collapsible>
  );
}

function BadgeSection({ nom, section }: { nom: string; section: SectionDetail }) {
  const marque = marqueSection(section, nom);
  if (!marque) return null;

  if (section.etat === "coupee") {
    return (
      <span className="inline-flex items-center gap-1 rounded-sm bg-error-soft px-1.5 py-0.5 text-caption text-error-deep">
        <CircleAlert aria-hidden className="size-3 shrink-0" />
        <span>{marque}</span>
      </span>
    );
  }
  if (section.etat === "reduite") {
    return (
      <span className="inline-flex items-center gap-1 rounded-sm bg-warning-soft px-1.5 py-0.5 text-caption text-warning-deep">
        <TriangleAlert aria-hidden className="size-3 shrink-0" />
        <span>{marque}</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-mute">
      {marque}
    </span>
  );
}

function BlocTexteBrut({
  titre,
  texte,
  idCopie,
  copieActive,
  onCopier,
}: {
  titre: string;
  texte: string;
  idCopie: string;
  copieActive: boolean;
  onCopier: (id: string, valeur: string) => void;
}) {
  return (
    <div className="grid gap-1.5">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-caption text-mute">{titre}</h4>
        <Button
          type="button"
          variant="outline"
          size="xs"
          aria-label={`Copier : ${titre}`}
          onClick={() => onCopier(idCopie, texte)}
        >
          {copieActive ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copieActive ? "Copié" : "Copier"}
        </Button>
      </div>
      <pre className="max-h-64 overflow-auto rounded-md border border-hairline bg-canvas-soft p-2.5 font-mono text-code break-words whitespace-pre-wrap text-body">
        {texte}
      </pre>
    </div>
  );
}

/**
 * Lien « Détail du tour » sous la dernière réponse et volet repliable du relevé local (spec 41).
 * Affiche uniquement des tailles, des comptes, des codes et des noms ; le texte brut du contexte
 * n'est chargé qu'à la demande sur « Voir le contexte du projet ».
 */
export function LienDetailTour({ projet, detail, conversation, contexteTour }: Props) {
  const [ouvert, setOuvert] = useState(false);
  const [contexteVisible, setContexteVisible] = useState(false);
  const [etatContexte, setEtatContexte] = useState<EtatContexteBrut>({ statut: "inactif" });
  const [copieId, setCopieId] = useState<string | null>(null);
  const [annonce, setAnnonce] = useState("");
  const boutonRef = useRef<HTMLButtonElement>(null);
  const requeteCourante = useRef(0);
  const idContexte = useId();

  const partCache = texteCache(detail.appels.modele);
  const tourArreteTot = detail.tete === null;

  async function basculerContexte() {
    if (contexteVisible) {
      setContexteVisible(false);
      return;
    }
    setContexteVisible(true);
    if (etatContexte.statut === "pret" || etatContexte.statut === "chargement") return;
    const numero = requeteCourante.current + 1;
    requeteCourante.current = numero;
    setEtatContexte({ statut: "chargement" });
    try {
      const lu = await lireContexte(projet);
      if (requeteCourante.current === numero) {
        setEtatContexte({ statut: "pret", contexte: lu.contexte });
      }
    } catch (e) {
      if (requeteCourante.current === numero) {
        setEtatContexte({ statut: "erreur", message: messageErreur(e) });
      }
    }
  }

  async function copierTexte(id: string, texte: string) {
    try {
      await navigator.clipboard.writeText(texte);
      setCopieId(id);
      setAnnonce("Texte copié dans le presse-papiers.");
    } catch {
      setAnnonce("Impossible de copier dans le presse-papiers.");
    }
  }

  const nbModele = detail.appels.modele.length;
  const nbOutils = detail.appels.outils.length;
  const resumeAppels = `${nbModele} modèle, ${nbOutils} ${nbOutils > 1 ? "outils" : "outil"}`;
  const resumeTete = detail.tete
    ? `${formaterNombre(detail.tete.caracteres)} car. (~${formaterNombre(detail.tete.tokens)} tokens)`
    : "non construite";
  const resumeQueue =
    detail.queue && typeof detail.queue.caracteres === "number"
      ? `${formaterNombre(detail.queue.caracteres)} car.`
      : detail.queue
        ? "partielle"
        : "non construite";
  const resumeFixe = detail.contexte_fixe
    ? `${formaterNombre(detail.contexte_fixe.prompt + detail.contexte_fixe.schemas)} car.`
    : "non mesuré";

  return (
    <>
      <button
        ref={boutonRef}
        type="button"
        onClick={() => {
          setOuvert(true);
          setContexteVisible(false);
          setEtatContexte({ statut: "inactif" });
          setCopieId(null);
        }}
        className={classes("justify-self-start text-caption", lienRubrique)}
      >
        Détail du tour
      </button>

      <Dialog open={ouvert} onOpenChange={setOuvert}>
        <DialogContent
          className="max-h-[85dvh] overflow-y-auto sm:max-w-2xl"
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (boutonRef.current?.isConnected) boutonRef.current.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle>Détail du tour</DialogTitle>
            <DialogDescription>
              Relevé local du dernier tour : tailles, comptes et décisions du code, sans contenu.
            </DialogDescription>
          </DialogHeader>

          <span role="status" aria-live="polite" className="sr-only">
            {annonce}
          </span>

          {conversation ? (
            <p className="text-body-sm text-body tabular-nums">Conversation : {conversation}</p>
          ) : null}

          {partCache ? (
            <div className="flex items-center gap-2 rounded-md border border-hairline bg-link-bg-soft px-3 py-2 text-body-sm text-link-deep">
              <Database aria-hidden className="size-4 shrink-0" />
              <span className="font-medium tabular-nums">{partCache}</span>
            </div>
          ) : null}

          <div className="grid gap-2">
            <BlocRepliable
              titre="Gardes"
              resume={detail.gardes.projet_valide ? "projet valide" : "projet invalide"}
              ouvertParDefaut={tourArreteTot}
            >
              <dl className="grid gap-1.5 text-body-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-body">Projet valide</dt>
                  <dd className="text-ink">{detail.gardes.projet_valide ? "oui" : "non"}</dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-body">Garde de périmètre</dt>
                  <dd className="text-right text-ink tabular-nums">
                    {detail.gardes.perimetre.classee
                      ? `${libelleDecisionPerimetre(detail.gardes.perimetre.decision)} (${formaterProbabilite(detail.gardes.perimetre.probabilite)})`
                      : "non classée"}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-body">Skill appelé</dt>
                  <dd className="text-ink">
                    {detail.gardes.skill.nom ? (
                      <span className="font-mono text-caption-mono">
                        /{detail.gardes.skill.nom}
                        {detail.gardes.skill.inconnu ? " (inconnu)" : ""}
                      </span>
                    ) : (
                      "aucun"
                    )}
                  </dd>
                </div>
              </dl>
            </BlocRepliable>

            <BlocRepliable titre="Tête" resume={resumeTete} ouvertParDefaut={!tourArreteTot}>
              {detail.tete === null ? (
                <p className="text-body-sm text-mute">
                  Tête non construite (tour arrêté avant l'appel au modèle).
                </p>
              ) : (
                <div className="grid gap-2.5">
                  <div className="flex flex-wrap items-baseline justify-between gap-2 text-body-sm">
                    <span className="text-body">Taille totale</span>
                    <span className="font-medium text-ink tabular-nums">
                      {formaterNombre(detail.tete.caracteres)} caractères (~
                      {formaterNombre(detail.tete.tokens)} tokens)
                    </span>
                  </div>

                  {detail.tete.ablations.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-1.5 text-caption">
                      <span className="text-mute">Ablations actives :</span>
                      {detail.tete.ablations.map((ablation) => (
                        <span
                          key={ablation}
                          className="rounded-sm bg-warning-soft px-1.5 py-0.5 font-mono text-caption-mono text-warning-deep"
                        >
                          {ablation}
                        </span>
                      ))}
                    </div>
                  ) : null}

                  <ul aria-label="Sections de la tête" className="grid gap-1.5">
                    {sectionsOrdonnees(detail.tete.sections).map(([nom, section]) => (
                      <li
                        key={nom}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-sm bg-canvas-soft px-2.5 py-1.5 text-body-sm"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-ink">{libelleSectionTete(nom)}</span>
                          <BadgeSection nom={nom} section={section} />
                        </div>
                        <span className="text-caption text-mute tabular-nums">
                          {formaterNombre(section.caracteres ?? 0)} car.
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </BlocRepliable>

            <BlocRepliable titre="Queue" resume={resumeQueue}>
              {detail.queue === null ? (
                <p className="text-body-sm text-mute">
                  Queue non construite (tour arrêté avant l'appel au modèle).
                </p>
              ) : (
                <dl className="grid gap-2 text-body-sm">
                  {typeof detail.queue.caracteres === "number" ? (
                    <div className="flex items-baseline justify-between gap-3">
                      <dt className="text-body">Taille</dt>
                      <dd className="text-ink tabular-nums">
                        {formaterNombre(detail.queue.caracteres)} caractères
                      </dd>
                    </div>
                  ) : null}

                  {detail.queue.analyses ? (
                    <div className="flex items-baseline justify-between gap-3">
                      <dt className="text-body">Analyses</dt>
                      <dd className="text-ink tabular-nums">
                        {formaterNombre(detail.queue.analyses.listees)} listées,{" "}
                        {formaterNombre(detail.queue.analyses.perimees)} périmées
                      </dd>
                    </div>
                  ) : null}

                  {detail.queue.reconnu ? (
                    <div className="grid gap-1">
                      <div className="flex items-baseline justify-between gap-3">
                        <dt className="text-body">Reconnu dans la demande</dt>
                        <dd className="text-ink tabular-nums">
                          {formaterNombre(detail.queue.reconnu.valeurs)}{" "}
                          {detail.queue.reconnu.valeurs > 1 ? "valeurs" : "valeur"},{" "}
                          {formaterNombre(detail.queue.reconnu.termes)}{" "}
                          {detail.queue.reconnu.termes > 1 ? "termes" : "terme"},{" "}
                          {formaterNombre(detail.queue.reconnu.colonnes)}{" "}
                          {detail.queue.reconnu.colonnes > 1 ? "colonnes" : "colonne"}
                        </dd>
                      </div>
                      {detail.queue.reconnu.noms_termes.length > 0 ? (
                        <p className="text-caption text-mute">
                          Termes : {detail.queue.reconnu.noms_termes.join(", ")}
                        </p>
                      ) : null}
                      {detail.queue.reconnu.noms_colonnes.length > 0 ? (
                        <p className="text-caption text-mute">
                          Colonnes :{" "}
                          <span className="font-mono text-caption-mono">
                            {detail.queue.reconnu.noms_colonnes.join(", ")}
                          </span>
                        </p>
                      ) : null}
                    </div>
                  ) : null}

                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Requêtes certifiées proposées</dt>
                    <dd className="text-right text-ink">
                      {detail.queue.certifiees && detail.queue.certifiees.length > 0 ? (
                        <span className="font-mono text-caption-mono">
                          {detail.queue.certifiees.join(", ")}
                        </span>
                      ) : (
                        "aucune"
                      )}
                    </dd>
                  </div>

                  <div className="grid gap-1">
                    <dt className="text-body">Documents chargés</dt>
                    <dd>
                      {detail.queue.documents && detail.queue.documents.length > 0 ? (
                        <ul className="grid gap-1">
                          {detail.queue.documents.map((doc) => (
                            <li
                              key={`${doc.id}-${doc.origine}`}
                              className="flex flex-wrap items-baseline justify-between gap-2 rounded-sm bg-canvas-soft px-2 py-1 text-caption"
                            >
                              <span className="font-mono text-caption-mono text-ink">{doc.id}</span>
                              <span className="text-mute tabular-nums">
                                {libelleOrigineDocument(doc.origine)}
                                {doc.probabilite !== null
                                  ? ` (probabilité ${formaterProbabilite(doc.probabilite)})`
                                  : ""}
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <span className="text-caption text-mute">aucun</span>
                      )}
                    </dd>
                  </div>
                </dl>
              )}
            </BlocRepliable>

            <BlocRepliable titre="Modèle" resume={detail.modele ? detail.modele.id : "aucun"}>
              {detail.modele === null ? (
                <p className="text-body-sm text-mute">Aucun modèle appelé sur ce tour.</p>
              ) : (
                <dl className="grid gap-1.5 text-body-sm">
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Identifiant</dt>
                    <dd className="font-mono text-caption-mono text-ink">{detail.modele.id}</dd>
                  </div>
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Origine du choix</dt>
                    <dd className="text-ink">{libelleOrigineModele(detail.modele.origine)}</dd>
                  </div>
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Raisonnement</dt>
                    <dd className="text-ink">
                      {detail.modele.raisonnement.niveau
                        ? `${libelleNiveauTour(detail.modele.raisonnement.niveau)}${detail.modele.raisonnement.ignore ? " (ignoré)" : ""}`
                        : detail.modele.raisonnement.ignore
                          ? "ignoré par ce modèle"
                          : "aucun"}
                    </dd>
                  </div>
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Agent</dt>
                    <dd className="text-ink">{detail.modele.agent ?? "Analyste par défaut"}</dd>
                  </div>
                </dl>
              )}
            </BlocRepliable>

            <BlocRepliable titre="Appels" resume={resumeAppels} ouvertParDefaut={nbModele > 0}>
              <div className="grid gap-3">
                <div className="grid gap-1.5">
                  <h3 className="text-caption text-mute">Appels au modèle</h3>
                  {nbModele === 0 ? (
                    <p className="text-body-sm text-mute">Aucun appel au modèle.</p>
                  ) : (
                    <div className="overflow-x-auto rounded-sm border border-hairline">
                      <table className="w-full text-left text-caption">
                        <caption className="sr-only">Appels au modèle sur ce tour</caption>
                        <thead className="bg-canvas-soft text-caption-mono text-mute">
                          <tr>
                            <th
                              scope="col"
                              className="border-b border-hairline px-2 py-1 font-normal"
                            >
                              #
                            </th>
                            <th
                              scope="col"
                              className="border-b border-hairline px-2 py-1 text-right font-normal"
                            >
                              Entrée
                            </th>
                            <th
                              scope="col"
                              className="border-b border-hairline px-2 py-1 text-right font-normal"
                            >
                              Cache lu
                            </th>
                            <th
                              scope="col"
                              className="border-b border-hairline px-2 py-1 text-right font-normal"
                            >
                              Cache écrit
                            </th>
                            <th
                              scope="col"
                              className="border-b border-hairline px-2 py-1 text-right font-normal"
                            >
                              Sortie
                            </th>
                            <th
                              scope="col"
                              className="border-b border-hairline px-2 py-1 text-right font-normal"
                            >
                              Durée
                            </th>
                          </tr>
                        </thead>
                        <tbody className="tabular-nums">
                          {detail.appels.modele.map((appel, i) => (
                            <tr key={i} className="border-t border-hairline">
                              <td className="px-2 py-1 text-mute">{i + 1}</td>
                              <td className="px-2 py-1 text-right text-ink">
                                {formaterNombre(appel.entree)}
                              </td>
                              <td className="px-2 py-1 text-right text-ink">
                                {formaterNombre(appel.cache_lu)}
                              </td>
                              <td className="px-2 py-1 text-right text-ink">
                                {formaterNombre(appel.cache_ecrit)}
                              </td>
                              <td className="px-2 py-1 text-right text-ink">
                                {formaterNombre(appel.sortie)}
                              </td>
                              <td className="px-2 py-1 text-right text-mute">
                                {formaterDuree(appel.duree_s)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                <div className="grid gap-1.5">
                  <h3 className="text-caption text-mute">Appels d'outils</h3>
                  {nbOutils === 0 ? (
                    <p className="text-body-sm text-mute">Aucun appel d'outil.</p>
                  ) : (
                    <ul className="grid gap-1.5">
                      {detail.appels.outils.map((outil, i) => {
                        const refuse = outil.etat === "refuse";
                        return (
                          <li
                            key={`${outil.nom}-${i}`}
                            className="grid gap-1 rounded-sm bg-canvas-soft px-2.5 py-1.5 text-caption"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-mono text-caption-mono text-ink">
                                {outil.nom}
                              </span>
                              <div className="flex items-center gap-2 tabular-nums">
                                <span
                                  className={classes(
                                    "inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5",
                                    refuse
                                      ? "bg-error-soft text-error-deep"
                                      : "bg-canvas-soft-2 text-body",
                                  )}
                                >
                                  {refuse ? (
                                    <CircleAlert aria-hidden className="size-3 shrink-0" />
                                  ) : (
                                    <Check aria-hidden className="size-3 shrink-0" />
                                  )}
                                  {refuse ? "refusé" : "réussi"}
                                </span>
                                <span className="text-mute">{formaterDuree(outil.duree_s)}</span>
                              </div>
                            </div>
                            {outil.avertissements.length > 0 ? (
                              <div className="flex flex-wrap items-center gap-1">
                                <span className="text-mute">Avertissements :</span>
                                {outil.avertissements.map((avertissement, rang) =>
                                  typeof avertissement === "string" ? (
                                    <span
                                      key={`${avertissement}-${rang}`}
                                      className="rounded-sm bg-warning-soft px-1.5 py-0.5 font-mono text-caption-mono text-warning-deep"
                                    >
                                      {avertissement}
                                    </span>
                                  ) : (
                                    <span
                                      key={`${avertissement.code}-${rang}`}
                                      className="rounded-sm bg-warning-soft px-1.5 py-0.5 text-caption text-warning-deep"
                                    >
                                      {avertissement.phrase} ({classeLisible(avertissement.classe)})
                                    </span>
                                  ),
                                )}
                              </div>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              </div>
            </BlocRepliable>

            <BlocRepliable titre="Contexte fixe" resume={resumeFixe}>
              {detail.contexte_fixe === null ? (
                <p className="text-body-sm text-mute">
                  Non mesuré (aucun appel au modèle sur ce tour).
                </p>
              ) : (
                <dl className="grid gap-1.5 text-body-sm tabular-nums">
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Prompt système</dt>
                    <dd className="text-ink">
                      {formaterNombre(detail.contexte_fixe.prompt)} caractères
                    </dd>
                  </div>
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-body">Schémas d'outils</dt>
                    <dd className="text-ink">
                      {formaterNombre(detail.contexte_fixe.schemas)} caractères
                    </dd>
                  </div>
                </dl>
              )}
            </BlocRepliable>
          </div>

          <div className="grid gap-2.5 border-t border-hairline pt-3">
            <div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-expanded={contexteVisible}
                aria-controls={idContexte}
                onClick={() => void basculerContexte()}
              >
                {contexteVisible ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
                {contexteVisible ? "Masquer le contexte du projet" : "Voir le contexte du projet"}
              </Button>
            </div>

            {contexteVisible ? (
              <div id={idContexte} className="grid gap-3">
                {etatContexte.statut === "chargement" ? (
                  <p role="status" className="text-body-sm text-mute">
                    Chargement…
                  </p>
                ) : etatContexte.statut === "erreur" ? (
                  <p role="alert" className="text-body-sm text-error-deep">
                    {etatContexte.message}
                  </p>
                ) : etatContexte.statut === "pret" ? (
                  <BlocTexteBrut
                    titre="Tête du projet (texte brut)"
                    texte={etatContexte.contexte}
                    idCopie="tete"
                    copieActive={copieId === "tete"}
                    onCopier={(id, valeur) => void copierTexte(id, valeur)}
                  />
                ) : null}

                {contexteTour ? (
                  <BlocTexteBrut
                    titre="Queue du dernier tour (texte brut)"
                    texte={contexteTour}
                    idCopie="queue"
                    copieActive={copieId === "queue"}
                    onCopier={(id, valeur) => void copierTexte(id, valeur)}
                  />
                ) : (
                  <p className="text-caption text-mute">Aucune queue enregistrée pour ce tour.</p>
                )}
              </div>
            ) : null}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
