import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Pencil, Play, Plus, Trash2 } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  definirMetriques,
  ouvrirProjet,
  testerMetrique,
  type Additivite,
  type Metrique,
  type ProjetOuvert,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import { ouvrirCreation, remplacerOuAjouter } from "./formulaires";
import {
  creerFiche,
  enBrouillon,
  enMetrique,
  raisonDeLaMetrique,
  texteValeur,
  type BrouillonMetrique,
  type Fiche,
} from "./metriques";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
}

const POLARITES = [
  { valeur: "HIGHER_IS_BETTER", libelle: "hausse bonne" },
  { valeur: "LOWER_IS_BETTER", libelle: "hausse mauvaise" },
  { valeur: "TARGET_BASED", libelle: "cible" },
  { valeur: "NEUTRAL_CATEGORICAL", libelle: "neutre" },
];

const ADDITIVITES: Record<Additivite, string> = {
  additive: "additive",
  semi_additive: "semi-additive",
  non_additive: "non additive",
};

const champ = "grid gap-1 text-caption text-mute";

export function RubriqueMetriques({ projet, onChange }: Props) {
  const metriques = projet.metriques ?? [];
  const tables = projet.sources.map((s) => s.table);
  const idErreur = useId();
  // Fiche ouverte : `fiche` non nul. `edite` : id de la métrique modifiée, `null` pour un ajout.
  const [fiche, setFiche] = useState<Fiche<BrouillonMetrique> | null>(null);
  const [initialBrouillon, setInitialBrouillon] = useState<BrouillonMetrique | null>(null);
  const [edite, setEdite] = useState<string | null>(null);
  const [focusDemande, setFocusDemande] = useState(0);
  // La fiche est un objet impératif : ce compteur redessine le composant après chaque appel.
  const [, setVersion] = useState(0);
  const redessiner = () => setVersion((v) => v + 1);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enregistre, setEnregistre] = useState(false);
  const [test, setTest] = useState<{ id: string; texte: string; refus: boolean } | null>(null);
  // Élément stable qui reprend le focus à la fermeture de la fiche.
  const ajout = useRef<HTMLButtonElement>(null);
  const premierChampRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (focusDemande === 0) return;
    premierChampRef.current?.focus();
  }, [focusDemande]);

  function ouvrir(m: Metrique | null) {
    const ancienne = m?.id ?? null;
    setEdite(ancienne);
    setTest(null);
    setEnregistre(false);
    const depart =
      m === null
        ? ouvrirCreation(() => enBrouillon(null, tables[0] ?? ""), premierChampRef.current)
            .brouillon
        : enBrouillon(m, tables[0] ?? "");
    setInitialBrouillon({ ...depart });
    setFiche(
      creerFiche(depart, async (b) => {
        // Liste relue : l'agent a pu ajouter une métrique depuis l'ouverture de la fiche.
        const { metriques: courantes = [] } = await ouvrirProjet(projet.id);
        const rang = courantes.findIndex((x) => x.id === ancienne);
        await definirMetriques(projet.id, remplacerOuAjouter(courantes, rang, enMetrique(b)));
        await onChange();
      }),
    );
    setFocusDemande((n) => n + 1);
  }

  async function enregistrerFiche(): Promise<boolean> {
    if (!fiche) return true;
    const fin = fiche.soumettre();
    redessiner();
    await fin;
    if (!fiche.etat().ouverte) {
      setFiche(null);
      setInitialBrouillon(null);
      setEdite(null);
      setEnregistre(true);
      ajout.current?.focus();
      return true;
    }
    redessiner();
    return false;
  }

  async function valider(event: FormEvent) {
    event.preventDefault();
    await enregistrerFiche();
  }

  const brouillon = fiche?.brouillon();
  const modifie =
    fiche !== null &&
    brouillon !== undefined &&
    initialBrouillon !== null &&
    (brouillon.id !== initialBrouillon.id ||
      brouillon.libelle !== initialBrouillon.libelle ||
      brouillon.table !== initialBrouillon.table ||
      brouillon.expression !== initialBrouillon.expression ||
      brouillon.filtre !== initialBrouillon.filtre ||
      brouillon.unite !== initialBrouillon.unite ||
      brouillon.polarite !== initialBrouillon.polarite ||
      brouillon.description !== initialBrouillon.description ||
      brouillon.synonymes !== initialBrouillon.synonymes);

  useDeclarerBrouillon("metriques", {
    modifie,
    enregistrer: enregistrerFiche,
    abandonner: () => {
      setFiche(null);
      setInitialBrouillon(null);
      setEdite(null);
    },
  });

  async function supprimerMetrique(id: string) {
    setOccupe(true);
    setErreur(null);
    try {
      const { metriques: courantes = [] } = await ouvrirProjet(projet.id);
      await definirMetriques(
        projet.id,
        courantes.filter((m) => m.id !== id),
      );
      await onChange();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  async function tester(id: string) {
    setOccupe(true);
    setTest(null);
    try {
      setTest({ id, texte: texteValeur(await testerMetrique(projet.id, id)), refus: false });
    } catch (e) {
      setTest({ id, texte: messageErreur(e), refus: true });
    } finally {
      setOccupe(false);
    }
  }

  const suppression = useSuppression<Metrique>(({ id }) => supprimerMetrique(id));
  const etat = fiche?.etat();

  return (
    <>
      <ConfirmationSuppression
        suppression={suppression}
        nom={(m) => m.libelle}
        texte={(m) => ({
          titre: `Supprimer la métrique « ${m.libelle} » ?`,
          perte:
            "Sa définition est effacée : l'agent ne la reprend plus. Un terme du glossaire qui la citait est à relier à une autre métrique.",
        })}
      />
      <p className="text-body-sm text-mute">
        Une métrique dit une fois comment se calcule une mesure : une expression SQL d'agrégat sur
        une source, et un filtre facultatif. L'agent reprend ta définition ; le code vérifie qu'elle
        s'exécute.
      </p>

      <div>
        <Button
          ref={ajout}
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe || fiche !== null || tables.length === 0}
          onClick={() => ouvrir(null)}
        >
          <Plus aria-hidden />
          Ajouter une métrique
        </Button>
        {tables.length === 0 ? (
          <p className="mt-2 text-caption text-mute">Dépose d'abord une source dans Données.</p>
        ) : null}
      </div>

      {fiche && brouillon && etat ? (
        <form
          onSubmit={(event) => void valider(event)}
          aria-label={edite === null ? "Nouvelle métrique" : "Modifier la métrique"}
          aria-describedby={etat.erreur ? idErreur : undefined}
          className="grid gap-3 rounded-md border border-hairline p-3"
        >
          {(
            [
              ["id", "Identifiant (minuscules, chiffres et _)", 40],
              ["libelle", "Libellé", 80],
            ] as const
          ).map(([nom, libelle, max]) => (
            <label key={nom} className={champ}>
              {libelle}
              <Input
                ref={nom === "id" ? premierChampRef : undefined}
                value={brouillon[nom]}
                onChange={(e) => {
                  fiche.modifier(nom, e.target.value);
                  redessiner();
                }}
                maxLength={max}
                required
                aria-invalid={etat.erreur ? true : undefined}
                aria-describedby={etat.erreur ? idErreur : undefined}
              />
            </label>
          ))}
          <div className="grid grid-cols-2 gap-3">
            <label className={champ}>
              Source
              <Select
                value={brouillon.table}
                onValueChange={(v) => {
                  fiche.modifier("table", v);
                  redessiner();
                }}
              >
                <SelectTrigger size="sm" aria-label="Source de la métrique">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {tables.map((t) => (
                    <SelectItem key={t} value={t}>
                      {t}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </label>
            <label className={champ}>
              Sens d'une hausse
              <Select
                value={brouillon.polarite}
                onValueChange={(v) => {
                  fiche.modifier("polarite", v);
                  redessiner();
                }}
              >
                <SelectTrigger size="sm" aria-label="Sens d'une hausse">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {POLARITES.map((p) => (
                    <SelectItem key={p.valeur} value={p.valeur}>
                      {p.libelle}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </label>
          </div>
          <label className={champ}>
            Expression SQL d'agrégat
            <Input
              value={brouillon.expression}
              onChange={(e) => {
                fiche.modifier("expression", e.target.value);
                redessiner();
              }}
              maxLength={300}
              placeholder="sum(montant_ht)"
              required
              aria-invalid={etat.erreur ? true : undefined}
              aria-describedby={etat.erreur ? idErreur : undefined}
            />
          </label>
          <label className={champ}>
            Filtre (facultatif)
            <Input
              value={brouillon.filtre}
              onChange={(e) => {
                fiche.modifier("filtre", e.target.value);
                redessiner();
              }}
              maxLength={300}
              placeholder="statut = 'livree'"
            />
          </label>
          <label className={champ}>
            Unité
            <Input
              value={brouillon.unite}
              onChange={(e) => {
                fiche.modifier("unite", e.target.value);
                redessiner();
              }}
              maxLength={80}
              placeholder="k€"
            />
          </label>
          <label className={champ}>
            Synonymes, séparés par une virgule
            <Input
              value={brouillon.synonymes}
              onChange={(e) => {
                fiche.modifier("synonymes", e.target.value);
                redessiner();
              }}
              placeholder="CA livré"
            />
          </label>
          <label className={champ}>
            Description
            <Textarea
              value={brouillon.description}
              onChange={(e) => {
                fiche.modifier("description", e.target.value);
                redessiner();
              }}
              maxLength={300}
              rows={2}
            />
          </label>
          {(() => {
            const actuelle = metriques.find((m) => m.id === edite);
            if (!actuelle) return null;
            const raison = raisonDeLaMetrique(actuelle);
            return (
              <div className="grid gap-1 text-body-sm">
                {actuelle.additivite ? (
                  <p className="text-mute">
                    Additivité (calculée) : {ADDITIVITES[actuelle.additivite]}
                    {actuelle.non_additive_sur
                      ? `, ne se somme pas sur ${actuelle.non_additive_sur}`
                      : ""}
                  </p>
                ) : null}
                {raison ? (
                  <p className="rounded-sm bg-warning-soft p-2 text-warning-deep">
                    Métrique cassée : {raison}
                  </p>
                ) : null}
              </div>
            );
          })()}
          {etat.erreur ? (
            <p id={idErreur} role="alert" className="text-body-sm text-error-deep">
              {etat.erreur}
            </p>
          ) : null}
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={etat.enCours}>
              Enregistrer
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={etat.enCours}
              onClick={() => {
                setFiche(null);
                setInitialBrouillon(null);
                setEdite(null);
                ajout.current?.focus();
              }}
            >
              Annuler
            </Button>
          </div>
        </form>
      ) : null}

      {metriques.length === 0 ? (
        <div className="grid justify-items-start gap-2 rounded-md border border-hairline bg-canvas-soft p-3">
          <p className="text-body-sm text-mute">
            Aucune métrique. Exemple : « ca_net », CA net, source ventes, expression
            sum(montant_ht), filtre statut = 'livree', unité k€.
          </p>
          {tables.length > 0 ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={occupe || fiche !== null}
              onClick={() => ouvrir(null)}
            >
              <Plus aria-hidden />
              Ajouter une métrique
            </Button>
          ) : null}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-body-sm">
            <caption className="sr-only">Métriques du projet</caption>
            <thead className="text-caption text-mute">
              <tr>
                {["Libellé", "Identifiant", "Source", "État"].map((t) => (
                  <th key={t} scope="col" className="py-1 pr-3 font-normal">
                    {t}
                  </th>
                ))}
                <th scope="col" className="py-1 font-normal">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {metriques.map((m) => {
                const raison = raisonDeLaMetrique(m);
                return (
                  <tr key={m.id} className="border-t border-hairline align-top">
                    <td className="py-2 pr-3 text-ink">{m.libelle}</td>
                    <td className="py-2 pr-3 text-mute">{m.id}</td>
                    <td className="py-2 pr-3 text-mute">{m.table}</td>
                    <td className="py-2 pr-3">
                      {raison ? (
                        <span className="text-warning-deep">
                          <strong className="font-medium">Cassée</strong>
                          <span className="block text-caption">{raison}</span>
                        </span>
                      ) : (
                        <span className="text-mute">
                          Valide
                          {m.additivite ? `, ${ADDITIVITES[m.additivite]}` : ""}
                        </span>
                      )}
                      {test?.id === m.id ? (
                        <span
                          role={test.refus ? "alert" : "status"}
                          className={
                            test.refus
                              ? "block text-caption text-error-deep"
                              : "block text-caption text-ink"
                          }
                        >
                          {test.refus ? test.texte : `Valeur : ${test.texte}`}
                        </span>
                      ) : null}
                    </td>
                    <td className="py-1 whitespace-nowrap">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        disabled={occupe || raison !== null}
                        aria-label={`Tester ${m.libelle}`}
                        onClick={() => void tester(m.id)}
                      >
                        <Play aria-hidden />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        disabled={occupe || fiche !== null}
                        aria-label={`Modifier ${m.libelle}`}
                        onClick={() => ouvrir(m)}
                      >
                        <Pencil aria-hidden />
                      </Button>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        disabled={occupe || fiche !== null}
                        aria-label={`Supprimer ${m.libelle}`}
                        onClick={() => suppression.demander(m)}
                      >
                        <Trash2 aria-hidden />
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {enregistre && !modifie ? (
        <p role="status" className="text-caption text-mute">
          Enregistré
        </p>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );
}
