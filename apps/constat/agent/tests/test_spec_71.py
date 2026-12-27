"""Spec 71 : archiver une source.

Une source archivée n'est plus proposée au modèle (tête, queue, messages reçus) et
`requetes.interroger` la refuse par le code, avec un message qui nomme la table et dit
« archivée ». Ses analyses et les preuves des supports existants restent lisibles ; un rejeu qui
en dépend échoue sans publier ; une requête certifiée qui la lit reste enregistrée mais n'est
plus proposée ; désarchiver rétablit tout, sans toucher au fichier, au profil ni au contrat.

Contrat supposé (spec 70, décision 0020) : l'état d'une source vit dans `<projet>/lignes.json`,
`{"sources": {"<table>": {"archive": true, ...}}, "supports": {...}}`. L'entrée `etat_source`
du graphe `projet` n'existe pas sur cette branche : l'archive est posée ici en écrivant ce
fichier directement (`poser_archive`, lecture, fusion, écriture), comme le ferait l'entrée.

Le projet est construit par l'interface publique (`creer_projet`, `ajouter_source`,
`requetes.interroger`, `supports.composer`) : profils, contrats et recettes sont les vrais.
"""

import csv
import io
import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import ToolMessage

from constat import (
    automatisations,
    certifiees,
    config,
    contrats,
    middleware,
    projets,
    requetes,
    supports,
)
from constat.graph import build_agent
from constat.projets import ErreurProjet

JOUR = date(2031, 7, 14)
RE_ARCHIVEE = re.compile(r"archivée", re.IGNORECASE)

LIGNES_VENTES: list[tuple[str, str, int]] = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Paris", "2026-03", 140),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
    ("Lyon", "2026-03", 100),
    ("Lille", "2026-01", 60),
    ("Lille", "2026-02", 50),
    ("Lille", "2026-03", 70),
]
LIGNES_MAGASINS: list[tuple[str, int]] = [("Paris", 1200), ("Lyon", 900), ("Lille", 600)]

# Source aux marqueurs rares (nom de table, de colonne, valeurs) : leur absence de ce que le
# modèle reçoit ne peut pas venir d'un autre texte du contexte.
LIGNES_INVENTAIRE: list[tuple[str, int]] = [
    ("Entrepot-Zorglub", 41),
    ("Entrepot-Quasimodo", 17),
]
TABLE_RARE = "inventaire_qzx"
TABLE_ACTIVE = "boutiques_qzy"
MARQUEURS_RARES = (TABLE_RARE, "reliquat_qzx", "Zorglub", "Quasimodo")

# Colonne sensible par son nom (`salaire`, spec 08).
SALAIRES: list[tuple[str, int]] = [("Paris", 7771), ("Lyon", 8882), ("Lille", 9993)]
VALEURS_SENSIBLES = ("7771", "8882", "9993")

PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
SURFACES = "SELECT ville, surface FROM magasins ORDER BY surface DESC"

# Textes vérifiables : 420 est le CA de Paris dans `ca-par-ville`.
DEMANDE: dict[str, Any] = {
    "titre": "Bilan trimestriel",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris fait 420 k€ sur le trimestre.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}
SUPPORT = "bilan-trimestriel"


# --- Outils communs -----------------------------------------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def poser_archive(racine: Path, projet: str, table: str, archive: bool, **autres: Any) -> None:
    """Écrit `archive` (et d'autres clés) pour `table` dans `lignes.json`, en gardant le reste."""
    chemin = racine / "projets" / projet / "lignes.json"
    contenu: dict[str, Any] = (
        json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else {}
    )
    contenu.setdefault("supports", {})
    entree = contenu.setdefault("sources", {}).setdefault(table, {})
    entree.update(archive=archive, **autres)
    chemin.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")


class Projet:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, nom: str = "Atelier") -> None:
        # Ni l'id du projet, ni ceux des analyses et du support ne contiennent le nom d'une
        # table : « le message nomme la table » ne peut pas passer grâce à eux.
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, fichier: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        projets.ajouter_source(self.racine, self.id, fichier, csv_de(entete, lignes))

    def deposer_ventes(self) -> None:
        self.deposer("ventes.csv", ("ville", "mois", "ca"), LIGNES_VENTES)

    def deposer_magasins(self) -> None:
        self.deposer("magasins.csv", ("ville", "surface"), LIGNES_MAGASINS)

    def interroger(self, id_: str, sql: str, description: str = "Essai spec 71") -> Any:
        return requetes.interroger(self.racine, self.id, sql, id_, description)

    def archiver(self, table: str) -> None:
        poser_archive(self.racine, self.id, table, True)

    def desarchiver(self, table: str, **autres: Any) -> None:
        poser_archive(self.racine, self.id, table, False, **autres)

    def fichiers_source(self, table: str) -> dict[str, bytes]:
        sources = self.dossier / "sources"
        return {
            nom: (sources / nom).read_bytes()
            for nom in (f"{table}.csv", f"{table}.profil.json", f"{table}.contrat.json")
            if (sources / nom).is_file()
        }

    def analyses(self) -> dict[str, bytes]:
        dossier = self.dossier / "analyses"
        if not dossier.is_dir():
            return {}
        return {p.name: p.read_bytes() for p in sorted(dossier.iterdir()) if p.is_file()}

    def versions(self, support: str = SUPPORT) -> list[str]:
        dossier = self.dossier / "supports" / support
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []

    def tete(self) -> str:
        return middleware.tete_projet(self.racine, self.id)

    def queue(self, demande: str) -> str:
        return middleware.queue_du_tour(
            self.racine, self.id, demande=demande, documents=[], jour=JOUR
        )


def assert_refus_archivee(resultat: Any, table: str) -> None:
    assert resultat.ok is False, resultat.texte
    assert table in resultat.texte.lower(), resultat.texte
    assert RE_ARCHIVEE.search(resultat.texte), resultat.texte


@pytest.fixture
def racine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Dossier des données temporaire (`CONSTAT_DATA_DIR`), jamais `~/.constat`."""
    dossier = tmp_path / "donnees"
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(dossier))
    monkeypatch.setattr(config, "DATA_DIR", dossier, raising=False)
    return dossier


@pytest.fixture
def deux_sources(racine: Path) -> Projet:
    """Projet `ventes` : sources `ventes` (ville, mois, ca) et `magasins` (ville, surface)."""
    p = Projet(racine)
    p.deposer_ventes()
    p.deposer_magasins()
    return p


@pytest.fixture
def avec_source_rare(racine: Path) -> Projet:
    """Projet : `boutiques_qzy` active et `inventaire_qzx` (entrepot, reliquat_qzx), à archiver.
    Les deux noms sont absents du prompt système : leur présence vient de la seule source."""
    p = Projet(racine)
    p.deposer(f"{TABLE_ACTIVE}.csv", ("ville", "surface_qzy"), LIGNES_MAGASINS)
    p.deposer(f"{TABLE_RARE}.csv", ("entrepot", "reliquat_qzx"), LIGNES_INVENTAIRE)
    return p


# --- Ce que le modèle reçoit ------------------------------------------------------------------


def test_une_source_archivee_est_absente_de_la_tete_et_de_la_queue(avec_source_rare):
    # Bug attrapé : la tête filtre les sources archivées mais la queue redonne leurs colonnes
    # reconnues dans la demande (ou l'inverse), ou le filtre retire aussi la source active.
    p = avec_source_rare
    demande = "quel est le reliquat par entrepot"
    # Les marqueurs sont rendus (tête et queue) tant que la source est active.
    assert TABLE_RARE in p.tete()
    assert "Zorglub" in p.queue(demande)

    p.archiver(TABLE_RARE)

    tete, queue = p.tete(), p.queue(demande)
    assert TABLE_ACTIVE in tete and "surface_qzy" in tete
    for marqueur in MARQUEURS_RARES:
        assert marqueur not in tete, marqueur
        assert marqueur not in queue, marqueur


def test_le_modele_ne_recoit_rien_de_la_source_archivee(avec_source_rare, faux_modele):
    # Bug attrapé : `tete_projet` filtre, mais un autre chemin du contexte (profils relus par le
    # middleware, colonnes redonnées, relevé) passe encore la source archivée au modèle.
    p = avec_source_rare
    p.archiver(TABLE_RARE)
    modele = faux_modele("Je regarde.")

    build_agent(modele, racine=p.racine).invoke(
        {"messages": [{"role": "user", "content": "Que contient le projet ?"}], "projet": p.id}
    )

    assert modele.appels == 1
    recu = "\n".join(str(m.content) for appel in modele.recus for m in appel)
    assert TABLE_ACTIVE in recu and "surface_qzy" in recu
    for marqueur in MARQUEURS_RARES:
        assert marqueur not in recu, marqueur


# --- Refus par le code ------------------------------------------------------------------------

SQL_LISANT_VENTES = [
    pytest.param("SELECT sum(ca) AS ca FROM ventes", id="directe"),
    pytest.param(
        "SELECT m.ville, sum(v.ca) AS ca FROM ventes v JOIN magasins m USING (ville) "
        "GROUP BY m.ville",
        id="jointure-avec-active",
    ),
    pytest.param(
        "SELECT ville, surface FROM magasins WHERE ville IN (SELECT ville FROM ventes)",
        id="sous-requete",
    ),
    pytest.param(
        "WITH t AS (SELECT * FROM ventes) SELECT count(*) AS n FROM t",
        id="cte",
    ),
    pytest.param('SELECT count(*) AS n FROM "VENTES"', id="guillemets-autre-casse"),
]


@pytest.mark.parametrize("sql", SQL_LISANT_VENTES)
def test_interroger_refuse_une_requete_qui_lit_une_table_archivee_en_la_nommant(deux_sources, sql):
    # Bug attrapé : seule la table du FROM principal est contrôlée (jointure, sous-requête, CTE
    # ou casse différente passent), le refus est générique (« table inconnue ») sans dire
    # « archivée », ou il écrit quand même l'analyse.
    p = deux_sources
    assert p.interroger("avant-archive", sql).ok is True  # la requête est valide
    analyses = p.analyses()

    p.archiver("ventes")
    refus = p.interroger("apres-archive", sql)

    assert_refus_archivee(refus, "ventes")
    assert p.analyses() == analyses
    # La table active reste interrogeable : le refus vise la seule table archivée.
    assert p.interroger("surfaces", SURFACES).ok is True


def test_le_refus_revient_au_modele_comme_resultat_de_l_outil(
    deux_sources, faux_modele, appel_outil
):
    # Bug attrapé : le refus est fait par le prompt (le modèle est prié de ne pas lire la
    # table) mais l'outil exécute la requête quand le modèle l'appelle quand même.
    p = deux_sources
    p.archiver("ventes")
    modele = faux_modele(
        appel_outil("interroger", {"sql": PAR_VILLE, "id": "ca-par-ville", "description": "x"}),
        "Cette source est archivée.",
    )

    sortie = build_agent(modele, racine=p.racine).invoke(
        {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": p.id}
    )

    (retour,) = [m for m in sortie["messages"] if isinstance(m, ToolMessage)]
    assert "ventes" in str(retour.content).lower()
    assert RE_ARCHIVEE.search(str(retour.content)), retour.content
    assert not (p.dossier / "analyses" / "ca-par-ville.csv").exists()


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT ville, salaire FROM paie WHERE salaire = 7771", id="constante"),
        pytest.param("SELECT * FROM paie", id="toutes-colonnes"),
        pytest.param("SELECT ville, salaire FROM paie WHERE salaire > 'x'", id="erreur-de-type"),
    ],
)
def test_le_refus_d_une_table_archivee_ne_cite_aucune_valeur_sensible(racine, sql):
    # Bug attrapé : le refus recopie le SQL (et sa constante), l'erreur brute de DuckDB, un
    # aperçu des lignes ou les exemples du profil pour aider le modèle à reformuler.
    p = Projet(racine, "Personnel")
    p.deposer("paie.csv", ("ville", "salaire"), SALAIRES)
    assert contrats.colonnes_sensibles(p.dossier, "paie") == ["salaire"]

    p.archiver("paie")
    refus = p.interroger("salaires", sql)

    assert_refus_archivee(refus, "paie")
    for valeur in VALEURS_SENSIBLES:
        assert valeur not in refus.texte, refus.texte


# --- Ce qui était déjà calculé ----------------------------------------------------------------


def test_une_analyse_et_les_preuves_d_un_support_restent_lisibles_apres_archivage(deux_sources):
    # Bug attrapé : la lecture d'une analyse ou des preuves passe par le chargement des sources
    # (ou par leur contrat filtré) et lève, ou rend un tableau vide, pour une source archivée.
    p = deux_sources
    assert p.interroger("ca-par-ville", PAR_VILLE, "CA par ville, en k€").ok
    publication = supports.composer(p.racine, p.id, DEMANDE)
    assert publication.ok, publication.texte
    analyse_avant = requetes.lire_analyse(p.racine, p.id, "ca-par-ville")
    preuves_avant = supports.lire_preuves(p.racine, p.id, SUPPORT, 1)
    assert "420" in json.dumps(preuves_avant["preuves"], ensure_ascii=False)

    p.archiver("ventes")
    assert_refus_archivee(p.interroger("autre", PAR_VILLE), "ventes")

    assert requetes.lire_analyse(p.racine, p.id, "ca-par-ville") == analyse_avant
    assert supports.lire_preuves(p.racine, p.id, SUPPORT, 1) == preuves_avant


def test_rejouer_une_automatisation_sur_une_source_archivee_echoue_sans_publier(deux_sources):
    # Bug attrapé : le rejeu contourne le refus (il appelle DuckDB lui-même), publie une v2 avec
    # les anciens CSV, ou échoue en « forme changée » sans dire que la source est archivée.
    p = deux_sources
    assert p.interroger("ca-par-ville", PAR_VILLE, "CA par ville, en k€").ok
    assert supports.composer(p.racine, p.id, DEMANDE).ok
    automatisation = automatisations.creer(p.racine, p.id, SUPPORT)["id"]
    analyses = p.analyses()

    p.archiver("ventes")
    try:
        resultat: Any = automatisations.rejouer(p.racine, p.id, automatisation)
    except ErreurProjet as erreur:
        resultat = str(erreur)

    texte = resultat if isinstance(resultat, str) else json.dumps(resultat, ensure_ascii=False)
    assert isinstance(resultat, str) or resultat.get("etat") != "publie", texte
    assert "ventes" in texte and RE_ARCHIVEE.search(texte), texte
    assert p.versions() == ["v1"]
    assert p.analyses() == analyses
    (resume,) = automatisations.lister(p.racine, p.id)
    assert resume["derniere_execution"] is None


# --- Désarchiver ------------------------------------------------------------------------------


def test_desarchiver_rend_la_source_interrogeable_sans_toucher_fichier_profil_ni_contrat(
    deux_sources,
):
    # Bug attrapé : archiver déplace ou réécrit le fichier, le profil ou le contrat (marque
    # `archive` dedans, recalcul du profil) ; désarchiver exige un redépôt, ou seule l'absence
    # de la clé (pas `archive: false`) rétablit la source.
    p = deux_sources
    avant = p.fichiers_source("ventes")
    assert set(avant) == {"ventes.csv", "ventes.profil.json", "ventes.contrat.json"}

    p.archiver("ventes")
    assert_refus_archivee(p.interroger("ca-par-ville", PAR_VILLE), "ventes")
    assert p.fichiers_source("ventes") == avant

    p.desarchiver("ventes", epingle=True)
    rendu = p.interroger("ca-par-ville", PAR_VILLE)

    assert rendu.ok is True, rendu.texte
    lu = requetes.lire_analyse(p.racine, p.id, "ca-par-ville")
    assert ["Paris", "420"] in [[str(c) for c in ligne] for ligne in lu["lignes"]]
    assert p.fichiers_source("ventes") == avant
    assert "ventes" in p.tete()


# --- Requêtes certifiées ----------------------------------------------------------------------

QUESTION_VENTES = "quel est le chiffre affaires par ville"
QUESTION_MAGASINS = "quelle est la surface des magasins par ville"
DEMANDE_PROCHE = "chiffre affaires et surface des magasins par ville"


def test_une_requete_certifiee_sur_une_source_archivee_reste_enregistree_mais_n_est_plus_proposee(
    deux_sources,
):
    # Bug attrapé : la requête certifiée reste proposée comme exemple (le modèle relancerait un
    # SQL refusé), elle est supprimée ou cassée à l'archivage, ou elle ne revient pas au
    # désarchivage.
    p = deux_sources
    assert p.interroger("ca-par-ville", PAR_VILLE).ok
    assert p.interroger("surfaces", SURFACES).ok
    certifiees.certifier(p.racine, p.id, "ca-par-ville", QUESTION_VENTES)
    certifiees.certifier(p.racine, p.id, "surfaces", QUESTION_MAGASINS)
    proposees = {r["id"] for r in certifiees.proches(p.racine, p.id, DEMANDE_PROCHE)}
    assert proposees == {"ca-par-ville", "surfaces"}
    assert QUESTION_VENTES in p.queue(DEMANDE_PROCHE)

    p.archiver("ventes")

    assert [r["id"] for r in certifiees.proches(p.racine, p.id, DEMANDE_PROCHE)] == ["surfaces"]
    queue = p.queue(DEMANDE_PROCHE)
    assert "surfaces" in queue and QUESTION_VENTES not in queue
    enregistrees = {r["id"]: r for r in certifiees.lister(p.racine, p.id)}
    assert set(enregistrees) == {"ca-par-ville", "surfaces"}
    assert enregistrees["ca-par-ville"]["question"] == QUESTION_VENTES
    assert enregistrees["ca-par-ville"]["sql"] == PAR_VILLE

    p.desarchiver("ventes")

    proposees = {r["id"] for r in certifiees.proches(p.racine, p.id, DEMANDE_PROCHE)}
    assert proposees == {"ca-par-ville", "surfaces"}


# --- Mesure compilée (spec 50) ----------------------------------------------------------------


def test_une_mesure_sur_une_source_archivee_est_refusee_avant_la_compilation(
    deux_sources, monkeypatch
):
    # Bug attrapé : la mesure est compilée avant le contrôle de l'archive, et le refus d'un
    # filtre à valeur absente propose les valeurs proches de la source archivée (« Paris »).
    monkeypatch.setattr(config, "MESURE_COMPILEE", True, raising=False)
    p = deux_sources
    contrat = contrats.lire_contrat(p.racine, p.id, "ventes")
    (ville,) = [c for c in contrat["colonnes"] if c["nom"] == "ville"]
    ville["role"] = "dimension"
    contrats.definir_contrat(p.racine, p.id, "ventes", contrat)
    metrique = {
        "id": "ca",
        "libelle": "CA",
        "description": "Chiffre d'affaires.",
        "table": "ventes",
        "expression": "sum(ca)",
        "filtre": "",
        "unite": "k€",
        "polarite": "HIGHER_IS_BETTER",
        "synonymes": [],
    }
    from constat import metriques

    metriques.definir(p.racine, p.id, [metrique])
    mesure = {"metrique": "ca", "filtres": [{"colonne": "ville", "valeurs": ["Parix"]}]}
    avant = requetes.interroger(p.racine, p.id, None, "ca-parix", "x", mesure=mesure)
    assert avant.ok is False and "Paris" in avant.texte, avant.texte

    p.archiver("ventes")
    refus = requetes.interroger(p.racine, p.id, None, "ca-parix", "x", mesure=mesure)

    assert_refus_archivee(refus, "ventes")
    assert "Paris" not in refus.texte, refus.texte
    assert p.analyses() == {}


# --- Relecture : suggestions, état illisible, noms des métriques ------------------------------


def test_les_suggestions_ne_proposent_plus_une_source_archivee(deux_sources):
    # Bug attrapé : la requête certifiée sur la source archivée revient en suggestion, ou les
    # gabarits, métriques et skills lisent encore son profil et son index.
    from constat import suggestions

    p = deux_sources
    assert p.interroger("surfaces", SURFACES).ok
    certifiees.certifier(p.racine, p.id, "surfaces", QUESTION_MAGASINS)
    assert QUESTION_MAGASINS in [s["texte"] for s in suggestions.suggerer(p.racine, p.id)]

    p.archiver("magasins")

    textes = " ".join(s["texte"] for s in suggestions.suggerer(p.racine, p.id)).lower()
    assert QUESTION_MAGASINS not in textes
    assert "surface" not in textes and "magasins" not in textes


def test_un_etat_des_lignes_illisible_ferme_les_sources_sans_rien_citer(deux_sources):
    # Bug attrapé : un `lignes.json` abîmé se lit comme vide, et la source archivée redevient
    # interrogeable et visible du modèle en silence ; ou l'écriture lève une erreur JSON brute.
    p = deux_sources
    p.archiver("ventes")
    (p.dossier / "lignes.json").write_text('{"sources": {"ventes": ', encoding="utf-8")
    message = (
        "L'état des sources de ce projet (lignes.json) est illisible : réparez ou supprimez ce "
        "fichier."
    )

    for id_, sql in (("ca-par-ville", PAR_VILLE), ("surfaces", SURFACES)):
        refus = p.interroger(id_, sql)
        assert refus.ok is False
        assert message in refus.texte, refus.texte
        assert "Paris" not in refus.texte and "420" not in refus.texte
    assert p.analyses() == {}
    tete = p.tete()
    assert "ventes" not in tete and "magasins" not in tete
    with pytest.raises(ErreurProjet) as erreur:
        projets.definir_etat_source(p.racine, p.id, "ventes", archive=False)
    assert str(erreur.value) == message


def test_les_noms_des_metriques_d_une_source_archivee_ne_sont_plus_cites(deux_sources, monkeypatch):
    # Bug attrapé : le refus d'une métrique inconnue (mesure compilée) ou la réponse d'un
    # `/pourquoi` refusé liste encore la métrique de la source archivée.
    from constat import decomposition, metriques

    monkeypatch.setattr(config, "MESURE_COMPILEE", True, raising=False)
    p = deux_sources
    metrique = {
        "id": "ca_qzw",
        "libelle": "CA qzw",
        "description": "Chiffre d'affaires.",
        "table": "ventes",
        "expression": "sum(ca)",
        "filtre": "",
        "unite": "k€",
        "polarite": "HIGHER_IS_BETTER",
        "synonymes": [],
    }
    metriques.definir(p.racine, p.id, [metrique])
    mesure = {"metrique": "inconnue"}

    def refus_mesure() -> str:
        return requetes.interroger(p.racine, p.id, None, "essai", "x", mesure=mesure).texte

    assert "ca_qzw" in refus_mesure()
    assert "ca_qzw" in decomposition.reponse_de_refus(p.racine, p.id, "essai")

    p.archiver("ventes")

    assert "ca_qzw" not in refus_mesure()
    assert "ca_qzw" not in decomposition.reponse_de_refus(p.racine, p.id, "essai")


# --- Dernière source --------------------------------------------------------------------------


def test_archiver_la_derniere_source_rend_la_tete_d_un_projet_sans_source(racine):
    # Bug attrapé : archiver la dernière source est refusé, ou laisse une section des sources
    # vide (en-tête sans table) au lieu de dire qu'aucune source n'est disponible.
    p = Projet(racine)
    tete_sans_source = p.tete()
    p.deposer_ventes()
    assert p.tete() != tete_sans_source

    p.archiver("ventes")

    assert p.tete() == tete_sans_source
    assert_refus_archivee(p.interroger("ca-par-ville", PAR_VILLE), "ventes")
