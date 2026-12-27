import { useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  controlerQualite,
  definirContrat,
  ouvrirProjet,
  proposerTests,
  type Contrat,
  type ControleQualite,
  type TestContrat,
} from "@/lib/projets";
import { classes, messageErreur } from "@/lib/ui";
import { TEXTE_CHARGEMENT } from "./formulaires";
import { contratSansTest, enregistrerTestsCoches, libelleTest } from "./qualite";

interface Props {
  projet: string;
  table: string;
  /** Contrat enregistré (pas le brouillon) : c'est lui que les tests cochés complètent. */
  contrat: Contrat;
  controle: ControleQualite | undefined;
  onChange: () => Promise<void>;
}

const ETATS = { ok: "réussi", echec: "en échec", erreur: "non exécuté" } as const;

/** Volet « Qualité » d'une source (spec 27) : tests déclarés, tests proposés, dernier contrôle. */
export function VoletQualite({ projet, table, contrat, controle, onChange }: Props) {
  const idTitre = useId();
  const [proposes, setProposes] = useState<TestContrat[] | null>(null);
  const [coches, setCoches] = useState<number[]>([]);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const boutonProposer = useRef<HTMLButtonElement>(null);

  const tests = contrat.tests ?? [];

  async function agir(action: () => Promise<unknown>): Promise<boolean> {
    setOccupe(true);
    setErreur(null);
    try {
      await action();
      await onChange();
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  async function proposer() {
    setOccupe(true);
    setErreur(null);
    try {
      setProposes(await proposerTests(projet, table));
      setCoches([]);
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  async function ajouterCoches() {
    if (!proposes) return;
    const liste = proposes;
    const lot = coches;
    const reussi = await agir(() =>
      enregistrerTestsCoches(contrat, liste, lot, (c) => definirContrat(projet, table, c)),
    );
    if (reussi) {
      setProposes(null);
      setCoches([]);
    }
  }

  async function retirer(test: TestContrat) {
    const reussi = await agir(async () => {
      // Relu : l'import d'un contrat ou un dépôt a pu changer les tests depuis l'affichage.
      const actuel = (await ouvrirProjet(projet)).contrats[table]?.contrat ?? contrat;
      await definirContrat(projet, table, contratSansTest(actuel, test));
    });
    // La ligne et son bouton ne sont plus là : le focus reste dans le volet.
    if (reussi) requestAnimationFrame(() => boutonProposer.current?.focus());
  }

  function basculer(indice: number, coche: boolean) {
    setCoches((liste) => (coche ? [...liste, indice] : liste.filter((i) => i !== indice)));
  }

  const resultats = new Map(controle?.resultats.map((r) => [r.id, r]));

  return (
    <section aria-labelledby={idTitre} className="grid gap-2">
      <h3 id={idTitre} className="text-body-sm-strong text-ink">
        Qualité
      </h3>

      {tests.length === 0 ? (
        <p className="text-body-sm text-mute">Aucun test déclaré pour cette source.</p>
      ) : (
        <ul aria-label="Tests déclarés" className="grid gap-1">
          {tests.map((test, rang) => {
            const resultat = test.id === undefined ? undefined : resultats.get(test.id);
            const bloquantEnEchec = resultat?.etat === "echec" && test.severite === "bloquant";
            return (
              <li
                key={test.id ?? `sans-id-${rang}`}
                className={classes(
                  "flex items-start gap-2 rounded-sm border border-hairline p-2 text-body-sm",
                  bloquantEnEchec && "bg-error-soft",
                )}
              >
                <div className="min-w-0 flex-1">
                  <p
                    className={bloquantEnEchec ? "text-body-sm-strong text-error-deep" : "text-ink"}
                  >
                    {libelleTest(test)}{" "}
                    <span className="text-caption text-mute">({test.severite})</span>
                  </p>
                  <p className="text-caption text-mute">
                    {resultat
                      ? `${bloquantEnEchec ? "Test bloquant en échec" : ETATS[resultat.etat]} : ${resultat.constate}`
                      : "Pas encore contrôlé."}
                  </p>
                </div>
                {test.id === undefined ? null : (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={occupe}
                    aria-label={`Retirer le test « ${libelleTest(test)} »`}
                    onClick={() => void retirer(test)}
                  >
                    Retirer
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button
          ref={boutonProposer}
          type="button"
          variant="outline"
          disabled={occupe}
          onClick={() => void proposer()}
        >
          Proposer des tests
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={occupe}
          onClick={() => void agir(() => controlerQualite(projet, table))}
        >
          Relancer le contrôle
        </Button>
        <span className="text-caption text-mute">
          {controle
            ? `Dernier contrôle : ${new Date(controle.controle_le).toLocaleString("fr-FR")}`
            : "Aucun contrôle encore."}
        </span>
      </div>

      {proposes ? (
        <fieldset className="grid gap-2 rounded-sm border border-hairline p-3">
          <legend className="px-1 text-body-sm-strong text-ink">Tests proposés</legend>
          {proposes.length === 0 ? (
            <p className="text-body-sm text-mute">Aucun test à proposer.</p>
          ) : (
            <>
              <p className="text-caption text-mute">
                Coche ceux à ajouter : rien n'est écrit avant « Ajouter les tests cochés ».
              </p>
              {proposes.map((test, indice) => (
                <label
                  key={`${test.type}-${libelleTest(test)}`}
                  className="flex items-center gap-2 text-body-sm"
                >
                  <input
                    type="checkbox"
                    checked={coches.includes(indice)}
                    disabled={occupe}
                    onChange={(event) => basculer(indice, event.target.checked)}
                    className="size-4 accent-primary"
                  />
                  <span>
                    {libelleTest(test)}{" "}
                    <span className="text-caption text-mute">({test.severite})</span>
                  </span>
                </label>
              ))}
            </>
          )}
          <div className="flex gap-2">
            {proposes.length > 0 ? (
              <Button
                type="button"
                size="sm"
                disabled={occupe || coches.length === 0}
                onClick={() => void ajouterCoches()}
              >
                Ajouter les tests cochés
              </Button>
            ) : null}
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={occupe}
              onClick={() => setProposes(null)}
            >
              Fermer
            </Button>
          </div>
        </fieldset>
      ) : null}

      <div role="status" className="empty:hidden">
        {occupe ? <p className="text-caption text-mute">{TEXTE_CHARGEMENT}</p> : null}
      </div>
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </section>
  );
}
