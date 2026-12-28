"""Spec 75 : avertissements mesurés (modes par code, corpus étiqueté, grain de la source, mesures
dans le périmètre de la requête, faux positifs tus, chiffres de la conversation réconciliés).
Phase rouge, écrite depuis la spec seule.

Forme fixée par ces tests (la spec nomme le réglage et le registre, pas leurs accès) :
- `config.AVERT_<CODE>` : le mode en vigueur d'un code (`coupe`, `ombre`, `actif`), lu à
  l'exécution par les contrôles ; chargé de `CONSTAT_AVERT_<CODE>`, sinon du registre.
- `constat.avertissements.mode_defaut(code) -> str` : le mode par défaut écrit dans le registre.
- `constat.avertissements.classe(code)` : celle de la spec 74.
- Événement `requete` du journal : `details.ombre`, liste des codes en ombre, absente si vide.
- `contrats.est_agregee(contrat, profil) -> bool` (nommée par la spec).
- Entrée de `chiffres_du_tour` : `calcul` (`total`, `ecart`, `part`, `variation`, `rapport`)
  sur un nombre `retrouve` par calcul ; `raison` d'un `exempte` : « écrit dans la question » ou
  « nombre de lignes de la source ».

Le module `constat.avertissements` (spec 74) est chargé à l'exécution (`registre()`) : tant qu'il
manque, chaque test qui s'en sert échoue, pas la collecte du fichier.

Une fixture `autouse` pose tous les codes en `actif` : les tests d'un contrôle éprouvent le contrôle,
pas son mode par défaut. Les tests des modes posent eux-mêmes ce qu'ils éprouvent.
"""

import csv
import importlib
import importlib.util
import io
import json
from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import duckdb
import pytest
from langchain_core.messages import ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from constat import config, contrats, controles, projets, relations, requetes, sens, supports
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.resultat import Resultat
from constat.tools import creer_outils

DOSSIER_CORPUS = Path(__file__).parent / "corpus_avertissements"
MODES = ("coupe", "ombre", "actif")
PLAFOND_CONTEXTE_FIXE = 10_800  # décision 0041 (spec 115)

# Codes du registre de la spec 74 (tableau « Registre »), hors contrôles des requêtes.
CODES_DU_REGISTRE = (
    "SAISONNALITE", "DOCUMENT_PERIME", "SENS_DIRECTION", "SENS_SUPERLATIF", "SENS_PIC",
    "SENS_CAUSE", "SENS_JEV", "TITRE_SUJET", "TITRE_LONG", "COMMENTAIRE_LONG", "ACTION_LONGUE",
    "SECTION_LONGUE", "ANALYSE_EN_DOUBLE", "INTENTION_SANS_COMPOSITION",
    "TITLE_NUMBER_UNVERIFIED", "TITRE_TROP_LONG", "COMMENTAIRE_TROP_LONG", "ACTION_TROP_LONGUE",
    "TROP_DE_CLES",
)  # fmt: skip
EFFECTIFS = {"PETIT_EFFECTIF", "MOYENNE_SANS_EFFECTIF", "EFFECTIF_ABSENT"}
NATURES_SENS = ("direction", "superlatif", "pic", "cause")


def registre() -> ModuleType:
    return importlib.import_module("constat.avertissements")


def codes_des_requetes() -> list[str]:
    """Les codes que `requetes.interroger` peut rendre : spec 28 puis spec 38."""
    return [code for code, _ in controles.CONTROLES] + [code for code, _ in controles.STATISTIQUES]


def codes_emis() -> list[str]:
    emis = [*codes_des_requetes(), controles.CODE_INTERROMPU, *config.REGLES_BLOQUANTES]
    return list(dict.fromkeys([*emis, *CODES_DU_REGISTRE]))


def code_de_sens(nature: str) -> str:
    return f"SENS_{nature.upper()}"


def poser_modes(patch: pytest.MonkeyPatch, mode: str, **exceptions: str) -> None:
    for code in codes_emis():
        patch.setattr(config, f"AVERT_{code}", exceptions.get(code, mode), raising=False)


@pytest.fixture(autouse=True)
def tous_actifs(monkeypatch: pytest.MonkeyPatch) -> None:
    poser_modes(monkeypatch, "actif")


# --- Projets construits par l'interface publique ----------------------------------------------


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


class Projet:
    def __init__(self, racine: Path, nom: str = "Avertissements 75") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(
        self,
        table: str,
        entete: Sequence[str],
        lignes: Sequence[Sequence[Any]],
        *,
        cle: list[str] | None = None,
        roles: dict[str, str] | None = None,
        sensibles: Sequence[str] | None = None,
    ) -> None:
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", csv_de(entete, lignes))
        if cle is not None or roles or sensibles is not None:
            self.regler(table, cle=cle, roles=roles, sensibles=sensibles)

    def regler(
        self,
        table: str,
        *,
        cle: list[str] | None = None,
        roles: dict[str, str] | None = None,
        sensibles: Sequence[str] | None = None,
    ) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table)
        for colonne in contrat["colonnes"]:
            if roles and colonne["nom"] in roles:
                colonne["role"] = roles[colonne["nom"]]
            if sensibles is not None:
                colonne["sensible"] = colonne["nom"] in sensibles
        if cle is not None:
            contrat["cle"] = list(cle)
        contrats.definir_contrat(self.racine, self.id, table, contrat)

    def contrat(self, table: str) -> dict[str, Any]:
        return contrats.lire_contrat(self.racine, self.id, table)

    def profil(self, table: str) -> dict[str, Any]:
        chemin = self.dossier / "sources" / f"{table}.profil.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def interroger(self, id_analyse: str, sql: str, description: str = "Analyse") -> Resultat:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte
        return resultat

    def meta(self, id_analyse: str) -> dict[str, Any]:
        chemin = self.dossier / "analyses" / f"{id_analyse}.json"
        return json.loads(chemin.read_text(encoding="utf-8"))

    def codes(self, id_analyse: str) -> list[str]:
        return [a["code"] for a in self.meta(id_analyse).get("avertissements", [])]

    def texte_de(self, id_analyse: str, code: str) -> str:
        (texte,) = [
            a["texte"] for a in self.meta(id_analyse)["avertissements"] if a["code"] == code
        ]
        return texte

    def journal(self) -> list[dict[str, Any]]:
        chemin = self.dossier / "journal.jsonl"
        if not chemin.exists():
            return []
        lignes = chemin.read_text(encoding="utf-8").splitlines()
        return [json.loads(ligne) for ligne in lignes if ligne.strip()]

    def evenement_requete(self, id_analyse: str) -> dict[str, Any]:
        (details,) = [
            e["details"]
            for e in self.journal()
            if e["type"] == "requete" and e["details"].get("analyse") == id_analyse
        ]
        return details

    def composer(self, demande: dict[str, Any]) -> Resultat:
        return supports.composer(self.racine, self.id, demande)


def diapo(analyse: str, titre: str, commentaire: str) -> dict[str, Any]:
    return {
        "analyse": analyse,
        "titre": titre,
        "sous_titre": "CA en k€",
        "polarite": "HIGHER_IS_BETTER",
        "commentaire": commentaire,
    }


def demande(titre: str, *diapositives: dict[str, Any]) -> dict[str, Any]:
    return {
        "titre": titre,
        "sections": [{"titre": "Résultats", "diapositives": list(diapositives)}],
        "conclusion": ["Renforcer la prospection à Lyon."],
    }


# --- Agent : un tour avec le faux modèle -------------------------------------------------------


def tour(
    faux_modele: Any,
    p: Projet,
    *appels: Any,
    reponse_finale: Any,
    messages: list[dict[str, str]] | None = None,
) -> tuple[dict[str, Any], Any]:
    modele = faux_modele(*appels, reponse_finale)
    agent = build_agent(modele, racine=p.racine)
    entree = messages or [{"role": "user", "content": "CA par ville, s'il te plaît."}]
    return agent.invoke({"messages": entree, "projet": p.id}), modele


def messages_outil(sortie: dict[str, Any]) -> list[ToolMessage]:
    return [m for m in sortie["messages"] if isinstance(m, ToolMessage)]


def nombres_du_tour(sortie: dict[str, Any]) -> list[dict[str, Any]]:
    chiffres = sortie.get("chiffres_du_tour")
    assert isinstance(chiffres, dict), f"chiffres_du_tour absent : {chiffres!r}"
    return chiffres["nombres"]


def entree_de(nombres: list[dict[str, Any]], nombre: str) -> dict[str, Any]:
    (entree,) = [n for n in nombres if n["nombre"] == nombre]
    return entree


def operandes(entree: dict[str, Any]) -> list[tuple[str, str, int]]:
    return [(c["analyse"], c["colonne"], c["ligne"]) for c in entree["cellules"]]


# --- Espion DuckDB : chaque requête lancée sur une connexion ------------------------------------


class ConnexionEspionnee:
    def __init__(self, con: Any, vues: list[str]) -> None:
        self._con = con
        self._vues = vues

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._con, nom)

    def _noter(self, requete: Any) -> None:
        self._vues.append(str(getattr(requete, "query", requete)))

    def execute(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._noter(requete)
        return self._con.execute(requete, *args, **kwargs)

    def sql(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._noter(requete)
        return self._con.sql(requete, *args, **kwargs)

    def query(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._noter(requete)
        return self._con.query(requete, *args, **kwargs)

    def cursor(self) -> "ConnexionEspionnee":
        return ConnexionEspionnee(self._con.cursor(), self._vues)

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> "ConnexionEspionnee":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def espionner_duckdb(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    vues: list[str] = []
    reel = duckdb.connect

    def connect(*args: Any, **kwargs: Any) -> ConnexionEspionnee:
        return ConnexionEspionnee(reel(*args, **kwargs), vues)

    monkeypatch.setattr(duckdb, "connect", connect)
    return vues


# --- Données communes ---------------------------------------------------------------------------

VILLES = [(1, "Paris", "IDF"), (2, "Lyon", "ARA"), (3, "Lille", "HDF")]
# Paris 6 lignes, Lyon 5, Lille 4 (seule Lille sous le seuil de 5).
VENTES = [
    (i, 1 if i <= 6 else 2 if i <= 11 else 3, "Paris" if i <= 6 else "Lyon" if i <= 11 else "Lille",
     100 + i)
    for i in range(1, 16)
]  # fmt: skip
LIVRAISONS = [(i, vente, 5 + i) for i, vente in enumerate([1, 1, 2, 2, 3, 3, 4, 4, 5, 5], 1)]
SQL_DEMULTIPLIE = (
    "SELECT v.ville, sum(v.ca) AS ca FROM ventes v "
    "JOIN livraisons l ON l.vente_id = v.id GROUP BY v.ville"
)
TEXTE_DEMULTIPLIE = "répète des lignes"
# 20 remises : `montant` manque 2 fois, toutes deux à Nice (10 % de la source, 13 % hors Paris).
REMISES = [
    (i, ("Paris", "Lyon", "Lille", "Nice")[i % 4], None if i in (3, 11) else 5 + i)
    for i in range(1, 21)
]
# Dernière date le jeudi 12 mars ; la source porte des samedis, mardis et jeudis.
MENSUEL = [("2026-01-10", 10), ("2026-01-20", 20), ("2026-02-10", 30), ("2026-03-12", 40)]
SQL_MENSUEL_FILTRE = (
    "SELECT strftime(date, '%Y-%m') AS mois, sum(ca) AS ca FROM mensuel WHERE ca > 0 "
    "GROUP BY mois ORDER BY mois"
)
VILLES_CA = [("Paris", 420), ("Lyon", 310), ("Lille", 180)]
SQL_VILLES = "SELECT ville, ca FROM ventes ORDER BY ca DESC"


def jours(debut: date, fin: date, garder: Any = lambda _j: True) -> list[date]:
    sortie, jour = [], debut
    while jour <= fin:
        if garder(jour):
            sortie.append(jour)
        jour += timedelta(days=1)
    return sortie


@pytest.fixture
def jointure(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Jointure")
    p.deposer("villes", ("id", "nom", "region"), VILLES)
    p.deposer("ventes", ("id", "ville_id", "ville", "ca"), VENTES)
    p.deposer("livraisons", ("id", "vente_id", "poids"), LIVRAISONS)
    relations.definir_relations(
        p.racine,
        p.id,
        [
            {
                "de": "ventes.ville_id",
                "vers": "villes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )
    return p


@pytest.fixture
def mesures(tmp_path: Path) -> Projet:
    """Une source par contrôle qui lance des requêtes : jointure, effectif, manquants, période."""
    p = Projet(tmp_path / "donnees", "Mesures")
    p.deposer("ventes", ("id", "ville_id", "ville", "ca"), VENTES)
    p.deposer("livraisons", ("id", "vente_id", "poids"), LIVRAISONS)
    p.deposer("remises", ("id", "ville", "montant"), REMISES)
    p.deposer("mensuel", ("date", "ca"), MENSUEL)
    return p


@pytest.fixture
def villes(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Villes")
    p.deposer("ventes", ("ville", "ca"), VILLES_CA)
    return p


# === 1. Trois modes par code ======================================================================


def test_un_code_en_ombre_est_journalise_sous_ombre_et_n_atteint_ni_la_meta_ni_le_texte_ni_l_artefact(
    jointure, faux_modele, appel_outil, reponse, monkeypatch
):
    # Bugs attrapés : le mode `ombre` ignoré (le code reste dans la méta, le bloc « À vérifier : »
    # ou l'artefact) ; ou le contrôle coupé au lieu d'être journalisé, ce qui ôte la mesure dont
    # le corpus a besoin pour le repasser en `actif`.
    jointure.interroger("temoin", SQL_DEMULTIPLIE)
    assert "JOINTURE_DEMULTIPLIE" in jointure.codes("temoin")  # précondition : il parle en actif
    monkeypatch.setattr(config, "AVERT_JOINTURE_DEMULTIPLIE", "ombre", raising=False)

    sortie, _ = tour(
        faux_modele,
        jointure,
        appel_outil("interroger", {"sql": SQL_DEMULTIPLIE, "id": "joint", "description": "CA"}),
        reponse_finale=reponse("Voici."),
    )

    (message,) = messages_outil(sortie)
    assert message.status == "success", message.content
    assert "JOINTURE_DEMULTIPLIE" not in jointure.codes("joint")
    assert TEXTE_DEMULTIPLIE not in str(message.content)
    entrees = (message.artifact or {}).get("avertissements") or []
    assert "JOINTURE_DEMULTIPLIE" not in [e["code"] for e in entrees]
    details = jointure.evenement_requete("joint")
    assert details["ombre"] == ["JOINTURE_DEMULTIPLIE"]
    assert "JOINTURE_DEMULTIPLIE" not in details["avertissements"]


def test_sans_code_en_ombre_l_evenement_requete_n_a_pas_de_cle_ombre(jointure):
    # Bug attrapé : `ombre: []` écrit sur chaque requête (spec 32 : clé présente seulement si non
    # vide), ce qui grossit le journal et change le format lu par le banc.
    jointure.interroger("joint", SQL_DEMULTIPLIE)

    details = jointure.evenement_requete("joint")
    assert "ombre" not in details
    assert "JOINTURE_DEMULTIPLIE" in details["avertissements"]


CAS_DE_MESURE = [
    pytest.param("JOINTURE_DEMULTIPLIE", SQL_DEMULTIPLIE, id="JOINTURE_DEMULTIPLIE"),
    pytest.param(
        "EFFECTIF_ABSENT",
        "SELECT ville, avg(ca) AS ca_moyen FROM ventes GROUP BY ville ORDER BY ville",
        id="EFFECTIF_ABSENT",
    ),
    pytest.param(
        "MANQUANTS",
        "SELECT ville, sum(montant) AS remises FROM remises "
        "WHERE ville IN ('Lyon', 'Lille', 'Nice') GROUP BY ville",
        id="MANQUANTS",
    ),
    pytest.param("PERIODE_INCOMPLETE", SQL_MENSUEL_FILTRE, id="PERIODE_INCOMPLETE"),
]


@pytest.mark.parametrize(("code", "sql"), CAS_DE_MESURE)
def test_un_code_en_coupe_ne_lance_aucune_requete_de_controle_et_n_est_pas_journalise(
    mesures, monkeypatch, code, sql
):
    # Bugs attrapés : `coupe` traité comme `ombre` (la mesure tourne quand même et coûte une
    # requête) ; ou le code coupé encore journalisé, dans `avertissements` ou sous `ombre`.
    vues = espionner_duckdb(monkeypatch)
    poser_modes(monkeypatch, "coupe", **{code: "actif"})
    mesures.interroger("actif", sql)
    lancees_actif = len(vues)
    assert code in mesures.codes("actif")  # précondition : seul ce contrôle mesure, et il parle

    vues.clear()
    poser_modes(monkeypatch, "coupe")
    mesures.interroger("coupe", sql)

    assert len(vues) < lancees_actif, (len(vues), lancees_actif)
    assert code not in mesures.codes("coupe")
    details = mesures.evenement_requete("coupe")
    assert code not in details["avertissements"]
    assert code not in details.get("ombre", [])


def test_colonne_hors_donnees_en_ombre_garde_colonnes_hors_donnees_et_select_999_ne_prouve_pas_999(
    villes, monkeypatch
):
    # Bug attrapé : le mode appliqué aussi à `colonnes_hors_donnees` : `SELECT 999` prouverait
    # alors le « 999 » d'un support (specs 28, 29, 40), la faille que ce champ ferme.
    monkeypatch.setattr(config, "AVERT_COLONNE_HORS_DONNEES", "ombre", raising=False)

    villes.interroger("total-faux", "SELECT 999 AS total")

    assert villes.meta("total-faux")["colonnes_hors_donnees"] == ["total"]
    assert "COLONNE_HORS_DONNEES" not in villes.codes("total-faux")
    assert villes.evenement_requete("total-faux")["ombre"] == ["COLONNE_HORS_DONNEES"]
    refus = villes.composer(
        demande("Bilan total", diapo("total-faux", "Le total des ventes", "Le total atteint 999."))
    )
    assert refus.ok is False
    assert "999" in refus.texte
    assert "non vérifié" in refus.texte


def charger_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **env: str) -> ModuleType:
    """Exécute une copie de `config.py` sous l'environnement donné, sans toucher au module chargé."""
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path / "donnees-config"))
    for code in codes_emis():
        monkeypatch.delenv(f"CONSTAT_AVERT_{code}", raising=False)
    for nom, valeur in env.items():
        monkeypatch.setenv(nom, valeur)
    spec = importlib.util.spec_from_file_location("config_spec_75", config.__file__)
    assert spec is not None and spec.loader is not None
    copie = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copie)
    return copie


def test_sans_reglage_chaque_code_prend_le_mode_ecrit_dans_le_registre(monkeypatch, tmp_path):
    # Bugs attrapés : un défaut unique (`ombre` pour tous : le modèle perdrait toutes ses lignes) ;
    # un code sans réglage ; un défaut lu ailleurs que dans le registre.
    copie = charger_config(monkeypatch, tmp_path)

    modes = {code: vars(copie).get(f"AVERT_{code}") for code in codes_emis()}
    attendus = {code: registre().mode_defaut(code) for code in codes_emis()}
    assert modes == attendus
    assert set(attendus.values()) <= set(MODES)
    assert "actif" in attendus.values()


def test_une_valeur_hors_des_trois_modes_leve_au_chargement_de_la_config(monkeypatch, tmp_path):
    # Bug attrapé : une faute de frappe dans `.env` (`actve`) tombe silencieusement sur un mode
    # par défaut au lieu d'arrêter le démarrage, comme `_mode_jev`.
    with pytest.raises(ValueError, match="CONSTAT_AVERT_PETIT_EFFECTIF"):
        charger_config(monkeypatch, tmp_path, CONSTAT_AVERT_PETIT_EFFECTIF="bavard")


def test_un_reglage_valide_s_ecrit_sans_casse_ni_espaces_comme_jev(monkeypatch, tmp_path):
    # Bug attrapé : `OMBRE` ou ` ombre ` refusé, ou le réglage d'un code appliqué à un autre.
    copie = charger_config(monkeypatch, tmp_path, CONSTAT_AVERT_PETIT_EFFECTIF=" Ombre ")

    assert vars(copie)["AVERT_PETIT_EFFECTIF"] == "ombre"
    assert vars(copie)["AVERT_MANQUANTS"] == registre().mode_defaut("MANQUANTS")


# === 2. Corpus étiqueté ===========================================================================


def lire_corpus(nom: str) -> dict[str, Any]:
    return json.loads((DOSSIER_CORPUS / nom).read_text(encoding="utf-8"))


def lignes_de(source: dict[str, Any]) -> list[list[Any]]:
    """`lignes` telles quelles, ou `blocs` : `{ligne, fois}` répétés."""
    if "lignes" in source:
        return [list(ligne) for ligne in source["lignes"]]
    return [list(b["ligne"]) for b in source["blocs"] for _ in range(b["fois"])]


def construire_jeu(racine: Path, nom: str, jeu: dict[str, Any]) -> Projet:
    p = Projet(racine, f"Corpus {nom}")
    for table, source in jeu["sources"].items():
        reglage = source.get("contrat") or {}
        p.deposer(
            table,
            source["colonnes"],
            lignes_de(source),
            cle=reglage.get("cle"),
            roles=reglage.get("roles"),
            sensibles=reglage.get("sensibles"),
        )
    if jeu.get("relations"):
        relations.definir_relations(p.racine, p.id, jeu["relations"])
    return p


def jouer_requetes(racine: Path) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    corpus = lire_corpus("requetes.json")
    jeux = {nom: construire_jeu(racine, nom, jeu) for nom, jeu in corpus["jeux"].items()}
    rendus: dict[str, list[str]] = {}
    for cas in corpus["requetes"]:
        p = jeux[cas["jeu"]]
        resultat = requetes.interroger(p.racine, p.id, cas["sql"], cas["id"], "Corpus")
        assert resultat.ok, (cas["id"], resultat.texte)
        rendus[cas["id"]] = p.codes(cas["id"])
    return corpus["requetes"], rendus


def jouer_textes() -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    corpus = lire_corpus("textes.json")
    rendus = {
        cas["id"]: [
            code_de_sens(c["nature"])
            for c in sens.controler(cas["texte"], corpus["analyses"][cas["analyse"]], [])
        ]
        for cas in corpus["textes"]
    }
    return corpus["textes"], rendus


@pytest.fixture(scope="module")
def corpus_joue(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Les deux corpus joués une fois : tous les codes en `actif`, batteries Jev coupées."""
    with pytest.MonkeyPatch.context() as patch:
        poser_modes(patch, "actif")
        for decision in ("nature", "memoire", "skill", "sensible", "role", "additivite"):
            patch.setattr(config, f"JEV_{decision.upper()}", "coupe", raising=False)
        racine = tmp_path_factory.mktemp("corpus") / "donnees"
        cas_requetes, rendus_requetes = jouer_requetes(racine)
        cas_textes, rendus_textes = jouer_textes()
    etiquetes = [(c["id"], set(c["attendus"]), rendus_requetes[c["id"]]) for c in cas_requetes]
    etiquetes += [
        (c["id"], {code_de_sens(n) for n in c["constats"]}, rendus_textes[c["id"]])
        for c in cas_textes
    ]
    return {"requetes": cas_requetes, "rendus": rendus_requetes, "etiquetes": etiquetes}


def codes_du_corpus() -> list[str]:
    """Les codes que le corpus mesure : ceux d'`interroger` et les quatre natures de sens lues par
    `sens.controler`. Hors corpus : les consignes de rédaction (règles d'écriture, jouées par
    `supports.composer`, non mesurées ici), `SENS_JEV` (classifieur), `DOCUMENT_PERIME` et
    `CONTROLES_STATISTIQUES_INTERROMPUS` (aucune requête ne les rend sur un projet sain)."""
    return [*codes_des_requetes(), *(code_de_sens(n) for n in NATURES_SENS)]


def mesurer(etiquetes: list[tuple[str, set[str], list[str]]]) -> dict[str, dict[str, Any]]:
    """Par code : avertissements rendus, justes, attendus (rappel) et cas faux (précision)."""
    mesures_ = {
        code: {"rendus": 0, "justes": 0, "attendus": 0, "faux": []} for code in codes_du_corpus()
    }
    for id_cas, attendus, rendus in etiquetes:
        for code in attendus:
            m = mesures_.setdefault(code, {"rendus": 0, "justes": 0, "attendus": 0, "faux": []})
            m["attendus"] += 1
        for code in dict.fromkeys(rendus):
            m = mesures_.setdefault(code, {"rendus": 0, "justes": 0, "attendus": 0, "faux": []})
            m["rendus"] += 1
            if code in attendus:
                m["justes"] += 1
            else:
                m["faux"].append(id_cas)
    return mesures_


def precision(m: dict[str, Any]) -> float | None:
    return m["justes"] / m["rendus"] if m["rendus"] else None


def rappel(m: dict[str, Any]) -> float | None:
    return m["justes"] / m["attendus"] if m["attendus"] else None


def mode_selon_la_regle(m: dict[str, Any]) -> str:
    """Spec 75 : `actif` à 90 % de précision au moins ; sous dix rendus, un faux positif suffit
    pour `ombre`."""
    if m["rendus"] < 10:
        return "actif" if not m["faux"] else "ombre"
    return "actif" if m["justes"] >= 0.9 * m["rendus"] else "ombre"


def ecrire_mesures(mesures_: dict[str, dict[str, Any]]) -> None:
    print(
        "\nCorpus des avertissements (spec 75) : code, rendus, justes, précision, rappel, "
        "faux positifs"
    )
    for code, m in mesures_.items():
        p, r = precision(m), rappel(m)
        lue = "-" if p is None else f"{p:.0%}"
        lu_r = "-" if r is None else f"{r:.0%}"
        print(
            f"  {code:<36} {m['rendus']:>3} {m['justes']:>3} {lue:>5} {lu_r:>5} "
            f"{', '.join(m['faux'])}"
        )


def test_le_corpus_porte_le_constat_trente_requetes_saines_et_des_etiquettes_connues():
    # Bug attrapé : un cas du constat retiré en silence, un corpus sain réduit au point que la
    # part de requêtes saines averties ne mesure plus rien, ou une étiquette mal orthographiée qui
    # compterait un vrai positif comme faux.
    cas = lire_corpus("requetes.json")["requetes"]
    textes = lire_corpus("textes.json")["textes"]

    assert len({c["id"] for c in cas}) == len(cas)
    assert len([c for c in cas if c["origine"] == "constat"]) == 8
    assert all(c["attendus"] == [] for c in cas if c["origine"] == "constat")
    assert len([c for c in cas if c["origine"] == "courante" and not c["attendus"]]) >= 30
    assert {code for c in cas for code in c["attendus"]} <= set(codes_des_requetes())
    assert {n for t in textes for n in t["constats"]} <= set(NATURES_SENS)
    assert any(t["texte"] == "La hausse s'explique par Paris." for t in textes)


def test_chaque_cas_fautif_rend_tous_ses_codes_attendus(corpus_joue):
    # Spec 75 (relecture, point 8) : le corpus mesure le rappel ; un code attendu qui ne sort
    # plus est un faux négatif, jamais masqué par une moyenne de précision.
    manques = {
        id_cas: sorted(attendus - set(rendus))
        for id_cas, attendus, rendus in corpus_joue["etiquetes"]
        if attendus - set(rendus)
    }
    assert manques == {}


def test_chaque_code_du_corpus_a_au_moins_trois_vrais_positifs(corpus_joue):
    # Bug attrapé : un contrôle qui ne parle plus du tout (précision parfaite sur zéro rendu) ou
    # un corpus qui ne l'éprouve pas : sa précision ne dirait rien.
    mesures_ = mesurer(corpus_joue["etiquetes"])
    ecrire_mesures(mesures_)

    peu = {code: m["justes"] for code, m in mesures_.items() if m["justes"] < 3}
    assert peu == {}


def test_le_mode_par_defaut_de_chaque_code_suit_sa_precision_sur_le_corpus(corpus_joue):
    # Bugs attrapés : un code `actif` par défaut sous 90 % de précision (le faux positif signalé
    # par les utilisateurs revient) ; ou un code juste laissé en `ombre` (le modèle perd une ligne
    # utile) ; ou un défaut écrit une fois et jamais revérifié quand le corpus grandit.
    mesures_ = mesurer(corpus_joue["etiquetes"])
    ecrire_mesures(mesures_)

    ecarts = {
        code: (registre().mode_defaut(code), mode_selon_la_regle(m), precision(m), m["faux"])
        for code, m in mesures_.items()
        if registre().mode_defaut(code) != mode_selon_la_regle(m)
    }
    assert ecarts == {}


def test_moins_de_dix_pour_cent_des_requetes_saines_portent_un_avertissement_actif(corpus_joue):
    # Bug attrapé : une analyse simple au SQL juste porte encore une réserve sous les modes par
    # défaut (l'objectif de la spec), par exemple `JOINTURE_HORS_RELATION` laissé en `actif`.
    saines = [c["id"] for c in corpus_joue["requetes"] if not c["attendus"]]
    averties = {
        id_cas: actifs
        for id_cas in saines
        if (
            actifs := [
                code
                for code in corpus_joue["rendus"][id_cas]
                if registre().mode_defaut(code) == "actif"
            ]
        )
    }
    print(f"\nRequêtes saines averties en actif : {len(averties)} sur {len(saines)} {averties}")

    assert len(averties) / len(saines) < 0.10, averties


# === 3. Grain de la source ========================================================================

# Fin de chaque mois, quatre régions : une ligne par (date, région).
AGREGEE = [
    (f"2026-{mois:02d}-{fin}", region, 100 + 10 * k + 7 * mois)
    for mois, fin in ((1, 31), (2, 28), (3, 31))
    for k, region in enumerate(("Nord", "Sud", "Est", "Ouest"))
]
ROLES_AGREGEE = {"date": "date", "region": "dimension", "ca": "mesure"}


@pytest.fixture
def grain(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Grain")
    p.deposer("agregee", ("date", "region", "ca"), AGREGEE, cle=["date", "region"],
              roles=ROLES_AGREGEE)  # fmt: skip
    p.deposer("en_lignes", ("date", "region", "ca"), AGREGEE, cle=[], roles=ROLES_AGREGEE)
    return p


@pytest.mark.parametrize(
    ("cle", "roles", "unique", "agregee"),
    [
        pytest.param(["date", "region"], {}, True, True, id="date-et-dimension-uniques"),
        pytest.param(
            ["date", "region"], {"region": "identifiant"}, True, False, id="cle-a-identifiant"
        ),
        pytest.param([], {}, None, False, id="cle-vide"),
        pytest.param(["date"], {}, False, False, id="cle-non-unique"),
        pytest.param(["date", "region"], {"date": "dimension"}, True, False, id="cle-sans-date"),
    ],
)
def test_une_source_est_agregee_seulement_par_une_cle_unique_de_dates_et_dimensions(
    grain, cle, roles, unique, agregee
):
    # Bugs attrapés : `cle_unique` ignoré (une clé à doublons vaut agrégée) ; une clé à
    # `identifiant` (grain de la ligne) lue comme agrégée ; une clé vide qui passe ; une clé de
    # seules dimensions, sans date, prise pour une agrégation par période.
    grain.regler("agregee", cle=cle, roles={**ROLES_AGREGEE, **roles})
    contrat, profil = grain.contrat("agregee"), grain.profil("agregee")
    assert profil.get("cle_unique") is unique  # précondition : le fait du dépôt suit la clé

    est_agregee = vars(contrats)["est_agregee"]  # nouvelle : absente, le test échoue ici
    assert est_agregee(contrat, profil) is agregee


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "SELECT date, avg(ca) AS ca_moyen FROM {t} GROUP BY date ORDER BY date", id="moyenne"
        ),
        pytest.param(
            "SELECT date, avg(ca) AS ca_moyen, count(*) AS n FROM {t} GROUP BY date ORDER BY date",
            id="moyenne-et-compte",
        ),
        pytest.param(
            "SELECT strftime(date, '%Y-%m') AS mois, avg(ca) AS ca_moyen FROM {t} "
            "GROUP BY mois ORDER BY mois",
            id="moyenne-par-strftime",
        ),
    ],
)
def test_une_moyenne_par_mois_d_une_source_agregee_n_a_aucun_avertissement_d_effectif(grain, sql):
    # Bug attrapé : 4 lignes par mois d'une source déjà agrégée (une par région) lues comme un
    # petit effectif : le constat de la spec (`EFFECTIF_ABSENT`, `PETIT_EFFECTIF`).
    grain.interroger("temoin", sql.format(t="en_lignes"))
    assert EFFECTIFS & set(grain.codes("temoin"))  # précondition : au grain de la ligne, il parle

    grain.interroger("agregee", sql.format(t="agregee"))

    assert EFFECTIFS.isdisjoint(grain.codes("agregee")), grain.codes("agregee")


# Commandes au grain de la ligne : 8 à l'Est (8 clients), 3 à l'Ouest (3 clients).
COMMANDES = [(i, "Est", f"e{i}", 40 + 3 * i, 1 + i % 3) for i in range(1, 9)] + [
    (i, "Ouest", f"o{i}", 30 + 2 * i, 1 + i % 2) for i in range(9, 12)
]


@pytest.fixture
def commandes(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Commandes")
    p.deposer(
        "commandes",
        ("id", "region", "client", "montant", "quantite"),
        COMMANDES,
        cle=["id"],
        roles={"id": "identifiant"},
    )
    return p


@pytest.mark.parametrize(
    ("sql", "avertit"),
    [
        pytest.param(
            "SELECT region, count(DISTINCT client) AS clients FROM commandes GROUP BY region",
            False,
            id="count-distinct",
        ),
        pytest.param(
            "SELECT region, avg(montant) AS m, count(DISTINCT client) AS clients "
            "FROM commandes GROUP BY region",
            False,
            id="count-distinct-et-moyenne",
        ),
        pytest.param(
            "SELECT region, count(*) AS n FROM commandes GROUP BY region", False, id="count-seul"
        ),
        pytest.param(
            "SELECT region, avg(montant) AS m, count(*) AS n FROM commandes GROUP BY region",
            True,
            id="count-et-moyenne",
        ),
        pytest.param(
            "SELECT region, sum(montant) / sum(quantite) AS prix, count(*) AS n "
            "FROM commandes GROUP BY region",
            True,
            id="count-et-ratio",
        ),
    ],
)
def test_petit_effectif_ne_parle_qu_a_cote_d_une_moyenne_ou_d_un_ratio_et_jamais_sur_count_distinct(
    commandes, sql, avertit
):
    # Bugs attrapés : `_petit_effectif` prend tout `count` (un nombre de clients distincts n'est
    # pas un effectif) ; un compte seul, sans moyenne qu'il fragiliserait, averti ; ou la règle
    # resserrée au point de taire le vrai cas (moyenne ou ratio sur 3 lignes).
    commandes.interroger("essai", sql)

    assert ("PETIT_EFFECTIF" in commandes.codes("essai")) is avertit, commandes.codes("essai")


# Grain de la ligne : 6 lignes en janvier et en mars, 3 en février.
MARGES = [
    (f"2026-{mois:02d}-{jour:02d}", "Sud" if k % 2 else "Nord", 20 + k + mois, 100 + 2 * k + 10 * mois)
    for mois, jours_ in ((1, (3, 8, 12, 17, 22, 31)), (2, (5, 12, 28)), (3, (3, 8, 12, 17, 22, 31)))
    for k, jour in enumerate(jours_)
]  # fmt: skip
SQL_RATIO_MENSUEL = (
    "SELECT strftime(jour, '%Y-%m') AS mois, sum(marge) / sum(ca) AS taux FROM marges "
    "GROUP BY mois ORDER BY mois"
)


def test_un_ratio_de_sommes_par_strftime_calcule_l_effectif_et_cite_le_mois_sous_le_seuil(tmp_path):
    # Bug attrapé : `_effectif_absent` ne regroupe pas sur une expression de date : le ratio garde
    # `MOYENNE_SANS_EFFECTIF` (faux positif du constat) et le vrai petit mois n'est jamais cité.
    p = Projet(tmp_path / "donnees", "Marges")
    p.deposer("marges", ("jour", "region", "marge", "ca"), MARGES, cle=[])

    p.interroger("taux", SQL_RATIO_MENSUEL)

    codes = p.codes("taux")
    assert "MOYENNE_SANS_EFFECTIF" not in codes
    assert "EFFECTIF_ABSENT" in codes, codes
    texte = p.texte_de("taux", "EFFECTIF_ABSENT")
    assert "2026-02" in texte
    assert "2026-01" not in texte
    assert "2026-03" not in texte


# === 4. Mesures dans le périmètre de la requête ===================================================

# Deux magasins, trois jours chacun : la clé (mag, jour) est unique, `mag` seul ne l'est pas.
MAGASINS = [
    (mag, f"2026-03-0{j}", base + j)
    for mag, base in (("Rennes", 100), ("Brest", 200))
    for j in (2, 3, 4)
]
OBJECTIFS = [(mag, jour, ca - 10) for mag, jour, ca in MAGASINS]


@pytest.fixture
def magasins(tmp_path: Path) -> Projet:
    p = Projet(tmp_path / "donnees", "Magasins")
    for table, colonne, lignes in (
        ("ventes_mag", "ca", MAGASINS),
        ("objectifs_mag", "objectif", OBJECTIFS),
    ):
        p.deposer(table, ("mag", "jour", colonne), lignes)  # fmt: skip
    return p


def test_une_jointure_sur_la_cle_mag_jour_unique_n_a_pas_jointure_demultiplie(magasins):
    # Bug attrapé : `_egalites` juge chaque égalité seule : `mag` n'est unique d'aucun côté, la
    # jointure sur la clé composite (unique) avertit à tort (constat de la spec).
    magasins.interroger(
        "cle",
        "SELECT v.mag, sum(v.ca) AS ca, sum(o.objectif) AS objectif FROM ventes_mag v "
        "JOIN objectifs_mag o ON v.mag = o.mag AND v.jour = o.jour GROUP BY v.mag",
    )

    assert "JOINTURE_DEMULTIPLIE" not in magasins.codes("cle")


def test_la_meme_jointure_sur_mag_seul_a_jointure_demultiplie(magasins):
    # Bug attrapé : la clé composite jugée unique quelle que soit la jointure (la colonne `jour`
    # lue dans la table au lieu de l'égalité) : la vraie faute, cas témoin de la spec, se tait.
    magasins.interroger(
        "mag",
        "SELECT v.mag, sum(v.ca) AS ca, sum(o.objectif) AS objectif FROM ventes_mag v "
        "JOIN objectifs_mag o ON v.mag = o.mag GROUP BY v.mag",
    )

    assert "JOINTURE_DEMULTIPLIE" in magasins.codes("mag")


@pytest.mark.parametrize("code", ["JOINTURE_DEMULTIPLIE", "MANQUANTS", "PERIODE_INCOMPLETE"])
def test_les_trois_controles_mesures_sont_de_classe_demontre(code):
    # Bug attrapé : la mesure dans le périmètre faite, mais la classe de la spec 74 gardée
    # (`hypothese`) : la réserve démontrée reste cachée à l'utilisateur.
    assert registre().classe(code) == "demontre"


@pytest.mark.parametrize(
    ("sql", "avertit"),
    [
        pytest.param(
            "SELECT sum(montant) AS total FROM remises WHERE montant IS NOT NULL",
            False,
            id="is-not-null",
        ),
        pytest.param("SELECT sum(montant) AS total FROM remises", True, id="sans-filtre"),
    ],
)
def test_manquants_se_compte_sous_le_where_de_la_requete(tmp_path, sql, avertit):
    # Bug attrapé : la part des manquants lue sur le profil entier : un `WHERE montant IS NOT NULL`
    # qui écarte déjà les manquants reste averti (constat de la spec).
    p = Projet(tmp_path / "donnees", "Remises")
    p.deposer("remises", ("id", "ville", "montant"), REMISES)

    p.interroger("essai", sql)

    assert ("MANQUANTS" in p.codes("essai")) is avertit, p.codes("essai")


VENDREDI_30 = date(2026, 10, 30)


@pytest.mark.parametrize(
    ("avec_samedis", "avertit"),
    [pytest.param(False, False, id="jours-ouvres"), pytest.param(True, True, id="avec-samedis")],
)
def test_periode_incomplete_lit_les_jours_de_la_semaine_de_la_source(
    tmp_path, avec_samedis, avertit
):
    # Bugs attrapés : le dernier jour calendaire exigé (un mois de jours ouvrés clos le vendredi
    # est complet) ; ou les jours de la semaine ignorés au point qu'une source qui travaille le
    # samedi, close le même vendredi, ne soit plus avertie.
    assert VENDREDI_30.weekday() == 4  # précondition : vendredi
    assert (VENDREDI_30 + timedelta(days=1)).weekday() == 5  # samedi 31, dernier jour du mois
    derniers = 6 if avec_samedis else 5
    lignes = [
        (j.isoformat(), 100 + k % 7)
        for k, j in enumerate(
            jours(date(2026, 9, 1), VENDREDI_30, lambda j: j.weekday() < derniers)
        )
    ]
    p = Projet(tmp_path / "donnees", "Jours")
    p.deposer("jours", ("jour", "ca"), lignes)

    p.interroger(
        "mensuel",
        "SELECT strftime(jour, '%Y-%m') AS mois, sum(ca) AS ca FROM jours GROUP BY mois ORDER BY mois",
    )

    assert ("PERIODE_INCOMPLETE" in p.codes("mensuel")) is avertit, p.codes("mensuel")


# Relevés quotidiens du 1er février au jeudi 12 mars : 1 montant sur 5 manque ; `salaire` sensible.
RELEVES = [
    (j.isoformat(), "Paris" if k % 2 else "Lyon", None if k % 5 == 0 else 10 + k, 30000 + 100 * k)
    for k, j in enumerate(jours(date(2026, 2, 1), date(2026, 3, 12)))
]
SQL_RELEVES = (
    "SELECT strftime(jour, '%Y-%m') AS mois, sum(montant) AS total FROM {source} {filtre}"
    "GROUP BY mois ORDER BY mois"
)


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "WITH r AS (SELECT * FROM releves) " + SQL_RELEVES.format(source="r", filtre=""),
            id="cte",
        ),
        pytest.param(
            SQL_RELEVES.format(source="releves", filtre="WHERE salaire > 0 "),
            id="where-sensible",
        ),
    ],
)
def test_sans_mesure_possible_ni_manquants_ni_periode_incomplete_et_la_requete_reussit(
    tmp_path, sql
):
    # Bugs attrapés : un repli sur le profil quand la mesure est impossible (une classe par code,
    # décision 0022) ; une mesure sous un filtre sensible, qui dirait quelque chose de la valeur ;
    # ou la mesure impossible qui fait échouer la requête de l'utilisateur.
    p = Projet(tmp_path / "donnees", "Releves")
    p.deposer("releves", ("jour", "ville", "montant", "salaire"), RELEVES, sensibles=["salaire"])
    p.interroger("temoin", SQL_RELEVES.format(source="releves", filtre=""))
    assert {"MANQUANTS", "PERIODE_INCOMPLETE"} <= set(p.codes("temoin"))  # précondition

    resultat = requetes.interroger(p.racine, p.id, sql, "essai", "Relevés")

    assert resultat.ok is True, resultat.texte
    assert {"MANQUANTS", "PERIODE_INCOMPLETE"}.isdisjoint(p.codes("essai")), p.codes("essai")


# === 5. Autres faux positifs ======================================================================


def test_une_constante_de_texte_n_avertit_pas_mais_reste_hors_donnees(villes):
    # Bug attrapé : `'Total' AS region` averti comme une donnée inventée (constat de la spec), ou
    # retiré de `colonnes_hors_donnees` (un « Total » écrit ne prouverait plus rien de faux).
    villes.interroger("total", "SELECT 'Total' AS region, sum(ca) AS ca FROM ventes")

    assert villes.meta("total")["colonnes_hors_donnees"] == ["region"]
    assert "COLONNE_HORS_DONNEES" not in villes.codes("total")


def test_une_constante_numerique_avertit_comme_avant(villes):
    # Bug attrapé : toute constante tue, `1000 AS objectif` compris (un nombre inventé passe).
    villes.interroger(
        "objectif", "SELECT ville, sum(ca) AS ca, 1000 AS objectif FROM ventes GROUP BY ville"
    )

    assert "COLONNE_HORS_DONNEES" in villes.codes("objectif")


TABLE_VILLES = [{"ville": ville, "ca": str(ca)} for ville, ca in VILLES_CA]


def test_une_cause_qui_nomme_un_libelle_de_l_analyse_n_est_pas_un_constat():
    # Bug attrapé : « s'explique par Paris » (Paris, une ligne de l'analyse) rendu comme cause sans
    # événement : une explication arithmétique soulignée à tort (constat de la spec).
    assert sens.controler("La hausse s'explique par Paris.", TABLE_VILLES, []) == []


def test_une_cause_qui_ne_nomme_aucun_libelle_reste_un_constat():
    # Bug attrapé : toute cause tue, y compris une explication extérieure aux données.
    constats = sens.controler("La hausse s'explique par la météo.", TABLE_VILLES, [])

    assert [c["nature"] for c in constats] == ["cause"]


# === 6. Chiffres de la conversation réconciliés ===================================================

REPONSE_CALCULS = (
    "Le total atteint 910. Paris devance Lyon de 110. Paris fait 35 % de plus que Lyon. "
    "Le panier atteint 777."
)


def interroger_villes(appel_outil: Any, sql: str = SQL_VILLES) -> Any:
    return appel_outil("interroger", {"sql": sql, "id": "ca-par-ville", "description": "CA"})


@pytest.mark.parametrize(
    ("nombre", "calcul", "lignes"),
    [
        pytest.param("910", "total", [1], id="total"),
        pytest.param("110", "ecart", [1, 2], id="ecart"),
        pytest.param("35 %", "variation", [1, 2], id="variation"),
    ],
)
def test_un_total_un_ecart_et_une_variation_sont_retrouves_avec_leur_calcul_et_leurs_cellules(
    villes, faux_modele, appel_outil, reponse, nombre, calcul, lignes
):
    # Bugs attrapés : un nombre tiré d'un calcul simple encore souligné (constat de la spec 40) ;
    # le calcul mal nommé ; des opérandes faux (pas la première cellule pour un total, ou une
    # autre paire que Paris et Lyon pour l'écart et la variation).
    sortie, _ = tour(
        faux_modele, villes, interroger_villes(appel_outil), reponse_finale=reponse(REPONSE_CALCULS)
    )

    entree = entree_de(nombres_du_tour(sortie), nombre)
    assert entree["etat"] == "retrouve"
    assert entree["calcul"] == calcul
    assert sorted(operandes(entree)) == [("ca-par-ville", "ca", ligne) for ligne in lignes]


def test_un_nombre_qu_aucun_calcul_permis_ne_donne_reste_absent(
    villes, faux_modele, appel_outil, reponse
):
    # Bug attrapé : la réconciliation trop large (toute combinaison) : un nombre inventé passe.
    sortie, _ = tour(
        faux_modele, villes, interroger_villes(appel_outil), reponse_finale=reponse(REPONSE_CALCULS)
    )

    absent = entree_de(nombres_du_tour(sortie), "777")
    assert absent["etat"] == "absent"
    assert "calcul" not in absent


AUTRES_VILLES = (
    "Brest", "Caen", "Dijon", "Grenoble", "Metz", "Nancy", "Nantes", "Nice", "Reims", "Rouen",
    "Toulouse",
)  # fmt: skip


@pytest.mark.parametrize(
    "n_lignes", [pytest.param(6, id="6-lignes"), pytest.param(7, id="7-lignes")]
)
def test_un_calcul_dont_la_phrase_cite_les_lignes_reste_permis_au_dela_du_plafond(
    tmp_path, faux_modele, appel_outil, reponse, n_lignes
):
    # Spec 75 (quatrième passe) : quand la phrase cite les libellés des lignes opérandes, le
    # calcul est permis quel que soit le nombre de lignes ; le plafond ne borne plus que les
    # calculs sans libellé (aucun hors total).
    assert vars(config).get("MAX_LIGNES_RECONCILIEES") == 6
    lignes = [("Paris", 420), ("Lyon", 310)]
    lignes += [(ville, 500 + k) for k, ville in enumerate(AUTRES_VILLES[: n_lignes - 2])]
    p = Projet(tmp_path / "donnees", "Grande analyse")
    p.deposer("ventes", ("ville", "ca"), lignes)

    sortie, _ = tour(
        faux_modele,
        p,
        interroger_villes(appel_outil, "SELECT ville, ca FROM ventes ORDER BY ville"),
        reponse_finale=reponse("Paris fait 35 % de plus que Lyon."),
    )

    assert entree_de(nombres_du_tour(sortie), "35 %")["etat"] == "retrouve"


HISTORIQUE = [
    {"role": "user", "content": "L'an passé, l'objectif était de 777."},
    {"role": "assistant", "content": "Noté."},
    {"role": "user", "content": "Cette année l'objectif est de 640 : où en est-on ?"},
]
REPONSE_OBJECTIFS = "L'objectif de 640 est atteint par Paris ; celui de 777 ne l'est pas."


def test_un_nombre_de_la_question_du_tour_est_exempte(villes, faux_modele, appel_outil, reponse):
    # Bug attrapé : le nombre que l'utilisateur vient d'écrire souligné comme inventé.
    sortie, _ = tour(
        faux_modele,
        villes,
        interroger_villes(appel_outil),
        reponse_finale=reponse(REPONSE_OBJECTIFS),
        messages=HISTORIQUE,
    )

    entree = entree_de(nombres_du_tour(sortie), "640")
    assert entree["etat"] == "exempte"
    assert entree["raison"] == "écrit dans la question"


def test_un_nombre_ecrit_seulement_dans_la_question_d_un_tour_passe_reste_absent(
    villes, faux_modele, appel_outil, reponse
):
    # Bug attrapé : tout le fil lu comme « la question » : un nombre d'un ancien tour, que plus
    # rien ne relie à ce tour, passe sans contrôle.
    sortie, _ = tour(
        faux_modele,
        villes,
        interroger_villes(appel_outil),
        reponse_finale=reponse(REPONSE_OBJECTIFS),
        messages=HISTORIQUE,
    )

    assert entree_de(nombres_du_tour(sortie), "777")["etat"] == "absent"


# 37 ventes en trois régions (sommes 1 534, 1 410, 1 422) : aucun calcul permis ne donne 37.
VENTES_37 = [(("Nord", "Sud", "Est")[i % 3], 100 + i) for i in range(37)]


def test_le_nombre_de_lignes_de_la_source_ecrit_nu_est_exempte_mais_pas_suivi_d_une_unite(
    tmp_path, faux_modele, appel_outil, reponse
):
    # Bugs attrapés : « 37 ventes » (le nombre de lignes de la source lue) souligné ; ou toute
    # écriture de 37 exemptée, « 37 points » compris, qui n'est plus un nombre de lignes.
    p = Projet(tmp_path / "donnees", "Trente-sept")
    p.deposer("ventes", ("region", "ca"), VENTES_37)
    assert p.profil("ventes")["lignes"] == 37  # précondition : au-delà des rangs exemptés (24)

    sortie, _ = tour(
        faux_modele,
        p,
        interroger_villes(
            appel_outil, "SELECT region, sum(ca) AS ca FROM ventes GROUP BY region ORDER BY region"
        ),
        reponse_finale=reponse("La source compte 37 ventes. L'écart atteint 37 points."),
    )

    # `chiffres.preuves` rend le nombre sans son unité : « 37 », puis « 37 » de « 37 points ».
    nu, suivi_d_une_unite = [n for n in nombres_du_tour(sortie) if n["nombre"] == "37"]
    assert (nu["etat"], nu.get("raison")) == ("exempte", "nombre de lignes de la source")
    assert suivi_d_une_unite["etat"] == "absent"


def test_un_support_qui_ecrit_un_ecart_absent_des_analyses_est_toujours_refuse(villes):
    # Bug attrapé : la réconciliation de la conversation étendue à la preuve d'un support, qui
    # doit rester celle des specs 02 et 29 (cellule écrite, pas calcul).
    villes.interroger("ca-par-ville", SQL_VILLES)

    refus = villes.composer(
        demande(
            "Bilan villes", diapo("ca-par-ville", "Paris devant Lyon", "Paris devance Lyon de 110.")
        )
    )

    assert refus.ok is False
    assert "110" in refus.texte


def test_la_reconciliation_n_appelle_pas_le_modele_de_plus(
    villes, faux_modele, appel_outil, reponse
):
    # Bug attrapé : un nombre non retrouvé renvoyé au modèle pour correction (décision 0022,
    # écarté) : un appel de plus par tour.
    sortie, modele = tour(
        faux_modele, villes, interroger_villes(appel_outil), reponse_finale=reponse(REPONSE_CALCULS)
    )

    assert modele.appels == 2
    assert sortie["messages"][-1].content == REPONSE_CALCULS


def test_le_contexte_fixe_reste_sous_son_plafond(villes):
    # Bug attrapé : les modes, le corpus ou la réconciliation exposés dans le prompt ou les schémas
    # des outils (la spec les garde inchangés).
    outils = creer_outils(villes.racine)
    schemas = sum(len(json.dumps(convert_to_openai_tool(o), ensure_ascii=False)) for o in outils)

    assert len(SYSTEM_PROMPT) + schemas <= PLAFOND_CONTEXTE_FIXE
