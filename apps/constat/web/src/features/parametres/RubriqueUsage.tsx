import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { lireUsage, type GroupeUsage, type RapportUsage } from "@/lib/projets";
import { partEnPourcent } from "@/lib/format";
import { messageErreur } from "@/lib/ui";
import { Chargement } from "./Chargement";
import { libelleCout, notePrixEstimes, type OrigineUsage } from "./usageCout";

const formatNombre = new Intl.NumberFormat("fr-FR");

function dateLocaleISO(date: Date): string {
  const annee = date.getFullYear();
  const mois = String(date.getMonth() + 1).padStart(2, "0");
  const jour = String(date.getDate()).padStart(2, "0");
  return `${annee}-${mois}-${jour}`;
}

function ilYaJours(jours: number): string {
  const d = new Date();
  d.setDate(d.getDate() - jours);
  return dateLocaleISO(d);
}

function debutDuMois(): string {
  const d = new Date();
  d.setDate(1);
  return dateLocaleISO(d);
}

// Le serveur ne rend qu'un indicateur global `estime` : aucune ligne n'est marquée « (estimé) »,
// la note `notePrixEstimes` le dit pour toute la période.
function origineLigne(cout: number | null): OrigineUsage {
  return cout === null ? "inconnu" : "rapporte";
}

interface TableauProps {
  titre: string;
  enteteCle: string;
  entrees: [string, GroupeUsage][];
}

function TableauRepartition({ titre, enteteCle, entrees }: TableauProps) {
  return (
    <section className="grid gap-1.5">
      <h3 className="text-body-sm-strong text-ink">{titre}</h3>
      {entrees.length === 0 ? (
        <p className="text-caption text-mute">Aucune donnée sur cette période.</p>
      ) : (
        <div className="overflow-x-auto rounded-md border border-hairline">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-hairline bg-canvas-soft text-caption-mono text-mute uppercase">
                <th className="px-3 py-2 font-normal">{enteteCle}</th>
                <th className="px-3 py-2 text-right font-normal">Appels</th>
                <th className="px-3 py-2 text-right font-normal">Entrée</th>
                <th className="px-3 py-2 text-right font-normal">Cache lu</th>
                <th className="px-3 py-2 text-right font-normal">Sortie</th>
                <th className="px-3 py-2 text-right font-normal">Coût</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline text-body-sm text-ink">
              {entrees.map(([cle, groupe]) => (
                <tr key={cle}>
                  <td className="px-3 py-1.5 break-all">{cle}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNombre.format(groupe.appels)}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNombre.format(groupe.entree)}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNombre.format(groupe.cache_lu)}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNombre.format(groupe.sortie)}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {libelleCout(groupe.cout, origineLigne(groupe.cout))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/**
 * Rubrique « Usage et coût » (spec 33) : période choisie, totaux par jour, modèle, projet et
 * support, part de l'entrée lue en cache et mention des prix estimés d'après `modeles.json`.
 */
export function RubriqueUsage() {
  const [depuis, setDepuis] = useState(() => ilYaJours(29));
  const [jusquA, setJusquA] = useState(() => dateLocaleISO(new Date()));
  const [etat, setEtat] = useState<{
    cle: string;
    rapport: RapportUsage | null;
    erreur: string | null;
  }>({ cle: "", rapport: null, erreur: null });

  const periodeInvalide = Boolean(depuis && jusquA && depuis > jusquA);
  const cleCourante = `${depuis}:${jusquA}`;
  const chargement = Boolean(depuis && jusquA && !periodeInvalide && etat.cle !== cleCourante);
  const rapport = etat.rapport;
  const erreur = etat.cle === cleCourante ? etat.erreur : null;

  useEffect(() => {
    if (!depuis || !jusquA || periodeInvalide) return;
    let actif = true;
    const cle = `${depuis}:${jusquA}`;
    lireUsage(depuis, jusquA).then(
      (donnees) => {
        if (!actif) return;
        setEtat({ cle, rapport: donnees, erreur: null });
      },
      (e: unknown) => {
        if (!actif) return;
        setEtat((precedent) => ({ cle, rapport: precedent.rapport, erreur: messageErreur(e) }));
      },
    );
    return () => {
      actif = false;
    };
  }, [depuis, jusquA, periodeInvalide]);

  // Sans appel, le serveur rend un coût nul : rien n'a été dépensé, ce n'est pas un prix inconnu.
  const coutTotal = rapport?.total.appels === 0 ? 0 : (rapport?.total.cout ?? null);
  const note = rapport ? notePrixEstimes(rapport.estime) : null;
  const partCache = rapport ? partEnPourcent(rapport.part_cache) : 0;

  return (
    <div className="grid gap-5">
      <div className="grid gap-2">
        <div className="flex flex-wrap items-end gap-3">
          <div className="grid gap-1">
            <label htmlFor="usage-depuis" className="text-caption text-mute">
              Du
            </label>
            <Input
              id="usage-depuis"
              type="date"
              value={depuis}
              onChange={(e) => setDepuis(e.target.value)}
              aria-invalid={periodeInvalide}
              aria-describedby={periodeInvalide ? "erreur-periode-usage" : undefined}
              className="w-40"
            />
          </div>
          <div className="grid gap-1">
            <label htmlFor="usage-jusqua" className="text-caption text-mute">
              Au
            </label>
            <Input
              id="usage-jusqua"
              type="date"
              value={jusquA}
              onChange={(e) => setJusquA(e.target.value)}
              aria-invalid={periodeInvalide}
              aria-describedby={periodeInvalide ? "erreur-periode-usage" : undefined}
              className="w-40"
            />
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setDepuis(ilYaJours(6));
                setJusquA(dateLocaleISO(new Date()));
              }}
            >
              7 jours
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setDepuis(ilYaJours(29));
                setJusquA(dateLocaleISO(new Date()));
              }}
            >
              30 jours
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setDepuis(debutDuMois());
                setJusquA(dateLocaleISO(new Date()));
              }}
            >
              Ce mois
            </Button>
          </div>
        </div>
        {periodeInvalide ? (
          <p id="erreur-periode-usage" role="alert" className="text-caption text-error-deep">
            La date de début doit précéder la date de fin.
          </p>
        ) : null}
      </div>

      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}

      {chargement && !rapport ? <Chargement /> : null}

      {rapport ? (
        <div className="grid gap-5">
          <dl className="grid grid-cols-2 gap-3 rounded-md border border-hairline bg-canvas-soft p-3 sm:grid-cols-4">
            <div className="grid gap-0.5">
              <dt className="text-caption text-mute">Coût total</dt>
              <dd className="text-body-md-strong text-ink tabular-nums">
                {libelleCout(coutTotal, origineLigne(coutTotal))}
              </dd>
            </div>
            <div className="grid gap-0.5">
              <dt className="text-caption text-mute">Appels</dt>
              <dd className="text-body-md-strong text-ink tabular-nums">
                {formatNombre.format(rapport.total.appels)}
              </dd>
            </div>
            <div className="grid gap-0.5">
              <dt className="text-caption text-mute">Entrée lue en cache</dt>
              <dd className="text-body-md-strong text-ink tabular-nums">{partCache} %</dd>
            </div>
            <div className="grid gap-0.5">
              <dt className="text-caption text-mute">Tokens (entrée / sortie)</dt>
              <dd className="text-body-sm-strong text-ink tabular-nums">
                {formatNombre.format(
                  rapport.total.entree + rapport.total.cache_lu + rapport.total.cache_ecrit,
                )}{" "}
                / {formatNombre.format(rapport.total.sortie)}
              </dd>
            </div>
          </dl>

          <TableauRepartition
            titre="Par jour"
            enteteCle="Jour"
            entrees={Object.entries(rapport.par_jour).sort(([a], [b]) => b.localeCompare(a))}
          />
          <TableauRepartition
            titre="Par modèle"
            enteteCle="Modèle"
            entrees={Object.entries(rapport.par_modele)}
          />
          <TableauRepartition
            titre="Par projet"
            enteteCle="Projet"
            entrees={Object.entries(rapport.par_projet)}
          />
          <TableauRepartition
            titre="Par support"
            enteteCle="Support"
            entrees={Object.entries(rapport.par_support)}
          />

          {note ? <p className="text-caption text-mute">{note}</p> : null}
        </div>
      ) : null}
    </div>
  );
}
