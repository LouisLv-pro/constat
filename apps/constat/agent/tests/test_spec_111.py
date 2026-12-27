"""Spec 111 : le SQL affiché avec une analyse et la liste des analyses que reçoit le modèle ne citent
aucune valeur d'une colonne sensible.

Par l'interface publique (`requetes.lire_analyse`, graphe `projet`, agent, relais), sur un projet
construit dans un dossier temporaire. Ni réseau ni clé.
"""

import csv
import io
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from constat import compaction, contrats, projets, requetes, supports
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

MASQUE = requetes.MASQUE
VENTES = ("mois", "zone", "montant", "prime")
AVANT = ("Estqx", "Nordqx", "L'Ouestqx")
APRES = ("Estqx", "Autreaa", "Autrebb")
PARTIES = ("Nordqx", "nordqx", "Ouestqx")
HORS_NORD = (
    "SELECT mois, sum(montant) AS montant FROM ventes WHERE zone <> 'Nordqx' AND mois >= '2026-01' "
    "GROUP BY 1 ORDER BY 1"
)


class Projet111:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        self.deposer(AVANT)

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, zones: Sequence[str]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(VENTES)
        ecrivain.writerows(
            (mois, zone, 1000 * (rang + 2) + 7 * m, 40 + rang + m)
            for m, mois in enumerate(("2026-01", "2026-02", "2026-03"))
            for rang, zone in enumerate(zones)
        )
        projets.ajouter_source(self.racine, self.id, "ventes.csv", f.getvalue().encode("utf-8"))

    def marquer(self, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def interroger(self, id_analyse: str, sql: str, description: str = "Résultat") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def sql(self, analyse: str) -> str:
        return requetes.lire_analyse(self.racine, self.id, analyse)["sql"]


@pytest.fixture
def p(tmp_path: Path) -> Projet111:
    return Projet111(tmp_path / "donnees")


# --- Le SQL affiché -------------------------------------------------------------------------------

COMPARAISONS = {
    "egalite": (
        "zone <> 'Nordqx' AND mois >= '2026-01'",
        f"zone <> '{MASQUE}' AND mois >= '2026-01'",
    ),
    "liste": ("zone IN ('Nordqx', 'Estqx')", f"zone IN ('{MASQUE}', '{MASQUE}')"),
    "motif": ("lower(zone) LIKE '%nordqx%'", f"lower(zone) LIKE '{MASQUE}'"),
    "apostrophe": ("zone = 'L''Ouestqx'", f"zone = '{MASQUE}'"),
    "dollars": ("zone = $$Nordqx$$", f"zone = '{MASQUE}'"),
    "nombre": ("prime > 41 AND montant > 1000", f"prime > '{MASQUE}' AND montant > 1000"),
    "accents": ("mois <> 'été' AND zone <> 'Nordqx'", f"mois <> 'été' AND zone <> '{MASQUE}'"),
}


@pytest.mark.parametrize(("filtre", "lisible"), COMPARAISONS.values(), ids=COMPARAISONS)
@pytest.mark.parametrize("change", [False, True], ids=["source-inchangee", "source-redeposee"])
def test_le_sql_affiche_masque_la_constante_comparee_et_garde_le_reste(
    p: Projet111, filtre: str, lisible: str, change: bool
) -> None:
    # Bug attrapé : la valeur que le tableau et les filtres masquent se lit dans la requête ; ou la
    # requête entière disparaît alors qu'une seule constante est en cause.
    debut = "SELECT mois, count(*) AS n FROM ventes WHERE "
    p.interroger("filtree", f"{debut}{filtre} GROUP BY 1 ORDER BY 1")
    assert p.sql("filtree") == f"{debut}{filtre} GROUP BY 1 ORDER BY 1"
    p.marquer("zone", "prime")
    if change:
        p.deposer(APRES)

    assert p.sql("filtree") == f"{debut}{lisible} GROUP BY 1 ORDER BY 1"


def test_l_alias_et_le_commentaire_ne_laissent_pas_passer_la_valeur(p: Projet111) -> None:
    # Bug attrapé : la constante est comparée à l'alias d'une colonne sensible, ou répétée dans un
    # commentaire de la requête.
    p.interroger(
        "renommee",
        "SELECT count(*) AS n FROM (SELECT zone AS z FROM ventes) WHERE z = 'Nordqx' -- nordqx seule",
    )
    p.marquer("zone")
    assert p.sql("renommee") == (
        f"SELECT count(*) AS n FROM (SELECT zone AS z FROM ventes) WHERE z = '{MASQUE}' "
        f"-- {MASQUE} seule"
    )


@pytest.mark.parametrize(
    "sql",
    [
        "WITH c AS (SELECT 'Nordqx' AS z) SELECT count(*) AS n FROM ventes JOIN c ON zone = c.z",
        "SELECT count(*) AS n FROM ventes JOIN (VALUES ('Nordqx')) c(z) ON zone = z",
        "WITH c AS (SELECT 'Nordqx' AS z) SELECT count(*) AS n FROM ventes "
        "WHERE zone IN (SELECT z FROM c)",
        "SELECT 'Nordqx' AS nom, count(*) AS n FROM ventes WHERE zone = nom",
        "SELECT count(*) AS \"Nordqx\", max(mois) AS ca_nordqx FROM ventes WHERE zone = 'Nordqx'",
        "SELECT count(*) AS n FROM ventes WHERE CASE zone WHEN 'Nordqx' THEN true ELSE false END",
        "SELECT count(*) AS n FROM ventes WHERE zone IN (SELECT unnest(['Nordqx']))",
        "WITH c AS (SELECT 'Nordqx' AS z) SELECT count(*) AS n FROM ventes JOIN c ON zone <> c.z",
        "WITH c AS (SELECT 'Nordqx') SELECT count(*) AS n FROM ventes WHERE zone IN (SELECT * FROM c)",
        "SELECT count(*) AS n FROM ventes JOIN (VALUES ('Nordqx')) c ON zone LIKE c.col0",
        "WITH c AS (SELECT CASE WHEN mois > '2026-01' THEN 'Nordqx' END AS z FROM ventes) "
        "SELECT count(*) AS n FROM ventes JOIN c ON zone <> c.z",
        "WITH c AS (SELECT 'Nord' || 'qx' || mois AS z FROM ventes) "
        "SELECT count(*) AS n FROM ventes WHERE zone NOT IN (SELECT * FROM c) AND 'nordqx' <> mois",
        "SELECT count(*) AS n FROM ventes JOIN unnest(['Nordqx']) t(z) ON zone <> z",
        "SELECT count(*) AS n FROM ventes JOIN (SELECT 'Nordqx' AS zone) c USING (zone)",
        "SELECT count(*) AS n FROM ventes v JOIN (SELECT 'Nordqx' AS zone) c ON v.zone <> c.zone",
        "SELECT 'Nordqx' AS a FROM ventes INTERSECT SELECT zone FROM ventes",
        "WITH c AS (SELECT mois AS z FROM ventes WHERE mois = 'Nordqx') "
        "SELECT count(*) AS n FROM ventes JOIN c ON zone = c.z",
        "WITH c AS (SELECT mois FROM ventes WHERE mois = 'Nordqx') "
        "SELECT count(*) AS n FROM ventes WHERE zone IN (SELECT * FROM c)",
        "SELECT concat('Nord', 'qx', mois) AS zone FROM ventes",
        "WITH c AS (SELECT mois AS z FROM ventes WHERE mois IN (SELECT mois FROM ventes "
        "WHERE montant::VARCHAR <> 'Nordqx' AND mois = 'Nordqx')) "
        "SELECT count(*) AS n FROM ventes JOIN c ON zone <> c.z",
        "WITH c AS (SELECT zone AS z FROM ventes UNION SELECT mois FROM ventes WHERE mois = 'Nordqx') "
        "SELECT count(*) AS n FROM ventes JOIN c ON zone <> c.z",
    ],
    ids=[
        "with",
        "values",
        "in-with",
        "alias",
        "nom-de-colonne",
        "case",
        "liste",
        "difference",
        "etoile",
        "values-sans-nom",
        "case-sous-un-nom",
        "assemblage",
        "unnest",
        "using",
        "meme-nom",
        "intersect",
        "filtre-lie",
        "filtre-lie-etoile",
        "fonction-sous-le-nom",
        "in-imbrique",
        "union-dans-with",
    ],
)
def test_la_constante_qui_passe_par_un_autre_nom_est_masquee_aussi(p: Projet111, sql: str) -> None:
    # Bug attrapé : la valeur est posée sous un alias, puis comparée. Tant que la source la contient,
    # le masquage par valeur la retire ; elle revient au dépôt suivant.
    p.interroger("detournee", sql)
    p.marquer("zone")
    p.deposer(APRES)
    lu = p.sql("detournee")
    assert "nordqx" not in lu.lower()
    assert "FROM ventes" in lu


def test_un_nombre_arrondi_puis_compare_est_masque(p: Projet111) -> None:
    # Bug attrapé : les nombres passés à `round` sont pris pour un nombre de décimales.
    sql = "WITH c AS (SELECT round(4203.0, 0) AS z) SELECT count(*) AS n FROM ventes JOIN c ON prime <> z"
    p.interroger("arrondie", sql)
    p.marquer("prime")
    assert "4203" not in p.sql("arrondie")


def test_un_nombre_masque_n_entame_pas_un_nombre_plus_long(p: Projet111) -> None:
    # Bug attrapé : `prime > 100` retiré partout, « 1000 clients » devient « •••0 clients ».
    sql = "SELECT count(*) AS n FROM ventes WHERE prime < 100 AND montant > 1000"
    p.interroger("comptes", sql, "Primes sous 100EUR (lot_100), montants au-dessus de 1000")
    p.marquer("prime")
    p.deposer(APRES)
    lue = requetes.lire_analyse(p.racine, p.id, "comptes")
    assert lue["sql"] == sql.replace("< 100", f"< '{MASQUE}'")
    attendue = f"Primes sous {MASQUE}EUR (lot_{MASQUE}), montants au-dessus de 1000"
    assert lue["description"] == attendue


def test_une_constante_sans_rapport_avec_la_colonne_sensible_reste_lisible(p: Projet111) -> None:
    # Bug attrapé : dès qu'une colonne sensible est comparée, tous les libellés posés par la requête
    # disparaissent.
    sql = (
        "SELECT 'Total' AS libelle, count(*) AS n FROM (SELECT zone, 'web' AS canal FROM ventes) "
        "WHERE zone <> 'Nordqx'"
    )
    p.interroger("libellee", sql)
    # Même quand elle est comparée à une autre colonne : tout ce qui ne peut pas être sa valeur reste.
    jointe = (
        "SELECT 'Total' AS libelle, date_trunc('month', (v.mois || '-01')::DATE) AS m, "
        "round(avg(v.montant), 2) AS n FROM ventes v JOIN ventes w ON v.zone = w.zone "
        "WHERE v.mois >= '2026-01' AND v.montant BETWEEN 1000 AND 9000 AND w.zone <> 'Nordqx' "
        "GROUP BY ALL ORDER BY 2 LIMIT 100"
    )
    p.interroger("jointe", jointe)
    # Le format long que l'agent emploie pour deux séries : il ne montre pas la colonne sensible.
    longue = (
        "SELECT mois, 'Réalisé' AS serie, sum(montant) AS ca FROM ventes GROUP BY 1 UNION ALL "
        "SELECT mois, 'Prime' AS serie, sum(prime) AS ca FROM ventes GROUP BY 1 ORDER BY 1, 2"
    )
    p.interroger("longue", longue)
    p.marquer("zone")
    p.deposer(APRES)
    assert p.sql("longue") == longue
    assert p.sql("libellee") == sql.replace("Nordqx", MASQUE)
    assert p.sql("jointe") == jointe.replace("Nordqx", MASQUE)


def test_une_requete_que_le_code_ne_recrit_pas_n_est_pas_affichee(p: Projet111) -> None:
    # Bug attrapé : l'arbre ne dit pas où est écrite la constante de `DATE '…'` ; elle reste en clair.
    p.interroger(
        "datee",
        "SELECT count(*) AS n FROM ventes WHERE (mois || '-01')::DATE = DATE '2026-02-01'",
    )
    p.marquer("mois")
    assert p.sql("datee") == requetes.SQL_NON_AFFICHE


def test_les_preuves_d_un_support_affichent_le_sql_masque(p: Projet111) -> None:
    # Bug attrapé : « Voir le résultat » est protégé, pas l'onglet Preuves ; ou la méthode, qui ne
    # reproduit pas une telle requête, se met à en montrer un morceau.
    p.interroger("hors-nord", HORS_NORD)
    demande = {
        "titre": "Ventes",
        "sections": [
            {
                "titre": "Résultats",
                "diapositives": [
                    {
                        "titre": "Les ventes suivent leur cours",
                        "analyse": "hors-nord",
                        "polarite": "NEUTRAL_CATEGORICAL",
                    }
                ],
            }
        ],
        "conclusion": ["Suivre les zones"],
    }
    fiche = supports.composer(p.racine, p.id, demande).fiche
    assert fiche is not None
    p.marquer("zone")
    cible = {"projet": p.id, "support": fiche["support"], "version": 1}
    sortie = build_graphe_projet(p.racine).invoke({"action": "lire_preuves", **cible})  # type: ignore[arg-type]

    assert sortie["resultat"]["analyses"][0]["sql"] == HORS_NORD.replace("Nordqx", MASQUE)
    methode = supports.methode(p.racine, p.id, fiche["support"], 1)
    assert "SQL non reproduit" in methode and "SELECT" not in methode


# --- Ce que reçoit le modèle ----------------------------------------------------------------------


def contexte(p: Projet111, faux_modele: Callable[..., Any]) -> str:
    """Tout ce que le modèle reçoit pour une question, dans une conversation neuve."""
    faux = faux_modele(AIMessage(content="Bonjour."))
    build_agent(faux, InMemorySaver(), racine=p.racine).invoke(
        {"messages": [HumanMessage(content="Où en est-on ?")], "projet": p.id},  # type: ignore[arg-type]
        {"configurable": {"thread_id": "fil-111"}},
    )
    return "\n".join(str(m.content) for m in faux.recus[-1])


def relais(p: Projet111, *analyses: str) -> str:
    return compaction.relais(p.racine, p.id, {"messages": [], "analyses_du_fil": list(analyses)})


@pytest.mark.parametrize("change", [False, True], ids=["source-inchangee", "source-redeposee"])
def test_le_modele_ne_recoit_aucune_valeur_sensible_par_la_liste_des_analyses(
    p: Projet111, faux_modele: Callable[..., Any], change: bool
) -> None:
    # Bug attrapé : la description, écrite quand la colonne n'était pas sensible, part telle quelle à
    # chaque appel ; ou seulement quand la source a changé, car la valeur n'y est plus.
    p.interroger(
        "par-zone",
        "SELECT zone, sum(montant) AS montant FROM ventes GROUP BY 1",
        "Montant par zone, Nordqx compris",
    )
    p.interroger("hors-nord", HORS_NORD, "Montant hors Nordqx")
    assert "Nordqx compris" in contexte(p, faux_modele)
    p.marquer("zone")
    if change:
        p.deposer(APRES)

    for recu in (contexte(p, faux_modele), relais(p, "par-zone", "hors-nord")):
        assert f"Montant par zone, {MASQUE} compris" in recu
        assert f"Montant hors {MASQUE}" in recu
        assert [v for v in PARTIES if v in recu] == []


def test_sans_colonne_sensible_la_liste_des_analyses_est_inchangee(
    p: Projet111, faux_modele: Callable[..., Any]
) -> None:
    # Bug attrapé : sans rien à masquer, une description ou un filtre disparaît du contexte.
    p.interroger("hors-nord", HORS_NORD, "Montant hors Nordqx")
    recu = contexte(p, faux_modele)
    assert "- hors-nord : mois, montant ; 3 lignes ; Montant hors Nordqx ; filtre : zone " in recu
    assert "> 'Nordqx', mois >= '2026-01'" in recu


def test_des_valeurs_sensibles_illisibles_ne_laissent_partir_aucune_description(
    p: Projet111, faux_modele: Callable[..., Any]
) -> None:
    # Bug attrapé : la source ne se lit plus, on ne sait plus quoi masquer, et le texte part entier.
    p.interroger("hors-nord", HORS_NORD, "Montant hors Nordqx")
    p.marquer("zone")
    (p.dossier / "sources" / "ventes.csv").unlink()

    for recu in (contexte(p, faux_modele), relais(p, "hors-nord")):
        assert "- hors-nord" in recu
        assert [v for v in ("Montant hors", "mois >= ", *PARTIES) if v in recu] == []


def test_la_liste_ne_relit_pas_les_analyses_qu_elle_ne_montre_pas(
    p: Projet111, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : la liste est refaite à chaque appel du modèle ; masquer toutes les analyses d'un
    # projet qui en a des centaines retarderait chaque réponse.
    monkeypatch.setattr("constat.config.MAX_ANALYSES_LISTEES", 2)
    for rang in range(5):
        p.interroger(f"analyse-{rang}", HORS_NORD, "Montant hors Nordqx")
    p.marquer("zone")
    relues: list[list[str]] = []
    reel = requetes.masquage

    def espion(dossier: Path, sqls: Any, *copies: Any) -> requetes.Masquage:
        relues.append(sorted(sqls))
        return reel(dossier, sqls, *copies)

    monkeypatch.setattr(requetes, "masquage", espion)
    recu = contexte(p, faux_modele)

    assert "et 3 autres" in recu
    assert max(map(len, relues)) == 2
    assert json.dumps(recu).count("Nordqx") == 0
