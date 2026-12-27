"""Spec 112 et décision 0037, le moteur des tableaux de bord : une définition sans résultat, recalculée
et filtrée à chaque lecture. Créer, modifier, lire, filtrer et ranger, par `constat.tableaux_de_bord` et
par le graphe `projet` (la file et les routes). Ni réseau ni clé.

« Ne pas casser » est dans `test_spec_112_donnees.py`.

Hypothèses de ces tests, au-delà de la spec :
- un onglet demandé est `{titre, grille?, vignettes}` ;
- `lire` rend l'objet entier du contrat, clé `tableau_de_bord` comprise, comme l'action ;
- `onglet` est l'id rendu dans `onglets` ; sans lui, le premier onglet est lu ;
- une demande de filtre mal formée est refusée (`ErreurProjet`), jamais ignorée ;
- un refus de `composer` nomme ce qu'il refuse (titre, colonne, table ou id), et l'avertissement d'un
  filtre écrit en dur est dans `Resultat.texte` ;
- une forme impossible est acceptée à la création, et remplacée à la lecture avec une mention ;
- rétablir et changer de grille écrivent une version de plus ;
- `donnees_du` vient du `depose_le` des profils, et la dernière date est celle des données entières, pas
  de la sélection ;
- « Deux colonnes » a pour id `deux_colonnes`, et la même analyse peut servir à deux vignettes ;
- le moteur ouvre DuckDB par `duckdb.connect`, comme tout le reste de l'agent (`Connexion`).

Le module est chargé par `Projet112.moteur`, pas en tête : la préparation du projet tourne d'abord.
"""

import copy
import csv
import hashlib
import importlib
import io
import itertools
import json
import re
import shutil
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import date, datetime, time
from functools import cached_property
from pathlib import Path
from typing import Any

import duckdb
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from starlette.testclient import TestClient

from constat import config, contrats, projets, relations, requetes, routes
from constat.graph import build_agent
from constat.graphe_projet import ERREUR_GENERIQUE, build_graphe_projet

ORIGINE = {"Origin": "http://localhost:1420"}
LECTURE = "/constat/projet/lecture"
GESTE = "/constat/projet/geste"
DOSSIER = "tableaux-de-bord"

# --- Données -------------------------------------------------------------------------------------

# Deux villes portent une apostrophe, dont une a la forme d'une injection : ce sont des données.
APOSTROPHE = "Villeneuve d'Ascq"
HOSTILE = "x' OR '1'='1"
VILLES = ("Lyon", "Nice", "Brest", APOSTROPHE, HOSTILE)
PRODUITS = ("Vélo", "Casque", "Gant")
VENTES = ("jour", "ville", "produit", "montant")
Vente = tuple[str, str, str, int]


def ventes(jusqu_a: tuple[int, int], dernier_jour: int) -> list[Vente]:
    """Une vente par ville et par mois depuis janvier 2024, les 5, 8, 11, 14 et 17. Le dernier mois
    s'arrête à `dernier_jour`. Brest ne vend plus après juin 2025 : la dernière date des données n'est
    pas la sienne."""
    lignes: list[Vente] = []
    for annee, mois in itertools.product((2024, 2025, 2026), range(1, 13)):
        for rang, ville in enumerate(VILLES):
            if (annee, mois) > jusqu_a or (ville == "Brest" and (annee, mois) > (2025, 6)):
                continue
            jour = dernier_jour if (annee, mois) == jusqu_a else 5 + 3 * rang
            produit = PRODUITS[(rang + mois) % 3]
            montant = 10_000 + 137 * len(lignes)
            lignes.append((f"{annee}-{mois:02}-{jour:02}", ville, produit, montant))
    return lignes


LIGNES = ventes(jusqu_a=(2025, 11), dernier_jour=17)
OBJECTIFS = [(ville, 500_000 + 1_000 * rang) for rang, ville in enumerate(VILLES)]
STOCKS = [("Nord", 7310), ("Sud", 7420), ("Est", 7530)]

PAR_VILLE = "SELECT ville, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 1"
PAR_PRODUIT = "SELECT produit, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 1"
PAR_MOIS = (
    "SELECT date_trunc('month', jour) AS mois, sum(montant) AS ca FROM ventes GROUP BY 1 ORDER BY 1"
)
ANALYSES = {
    "par-ville": PAR_VILLE,
    "par-produit": PAR_PRODUIT,
    "par-mois": PAR_MOIS,
    "stock": "SELECT entrepot, sum(stock) AS stock FROM stocks GROUP BY 1 ORDER BY 1",
    "atteinte": (
        "SELECT o.ville, o.objectif, sum(v.montant) AS ca FROM ventes v JOIN objectifs o "
        "ON v.ville = o.ville GROUP BY 1, 2 ORDER BY 1"
    ),
    # Une moitié suit les filtres, l'autre non.
    "inventaire": (
        "SELECT 'ventes' AS origine, sum(montant) AS total FROM ventes UNION ALL "
        "SELECT 'stocks' AS origine, sum(stock) AS total FROM stocks ORDER BY 1"
    ),
    "deux-mesures": (
        "SELECT ville, sum(montant) AS ca, count(*) AS commandes FROM ventes GROUP BY 1 ORDER BY 1"
    ),
    "podium": f"{PAR_PRODUIT.replace('ORDER BY 1', 'ORDER BY 2 DESC')} LIMIT 3",
    "annee-close": "SELECT ville, sum(montant) AS ca FROM ventes WHERE year(jour) = 2025 GROUP BY 1",
    "a-lyon": "SELECT produit, sum(montant) AS ca FROM ventes WHERE ville = 'Lyon' GROUP BY 1",
    "depuis-mars": (
        "SELECT ville, sum(montant) AS ca FROM ventes WHERE jour >= '2025-03-01' GROUP BY 1"
    ),
}


def par_ville(lignes: Sequence[Vente], garder: Callable[[Vente], bool] = lambda _: True) -> Any:
    """Ce que doit rendre `PAR_VILLE`, compté sans le moteur."""
    sommes: Counter[str] = Counter()
    for ligne in filter(garder, lignes):
        sommes[ligne[1]] += ligne[3]
    return [[ville, str(sommes[ville])] for ville in sorted(sommes)]


# --- Demandes ------------------------------------------------------------------------------------

VILLE = {"libelle": "Ville", "colonnes": ["ventes.ville", "objectifs.ville"]}
PERIODE = {"libelle": "Période", "colonnes": ["ventes.jour"]}


def vignette(analyse: str, titre: str, **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre, **champs}


def onglet(titre: str, *vignettes: dict[str, Any], **champs: Any) -> dict[str, Any]:
    return {"titre": titre, "vignettes": list(vignettes), **champs}


def demande(
    *onglets: dict[str, Any], titre: str = "Ventes", filtres: Sequence[Any] = (VILLE, PERIODE)
) -> dict[str, Any]:
    """Les arguments de l'outil `composer_tableau_de_bord`."""
    return {"titre": titre, "onglets": list(onglets), "filtres": list(filtres)}


def une_vignette(analyse: str, titre: str, filtres: Sequence[Any] = (VILLE, PERIODE)) -> Any:
    return demande(onglet("Vue d'ensemble", vignette(analyse, titre)), filtres=filtres)


ENSEMBLE = onglet(
    "Vue d'ensemble",
    vignette("par-ville", "CA par ville"),
    vignette("par-mois", "CA par mois"),
    vignette("stock", "Stock par entrepôt"),
)
STANDARD = demande(
    ENSEMBLE,
    onglet(
        "Objectifs",
        vignette("atteinte", "CA et objectif par ville"),
        vignette("inventaire", "Ventes et stock"),
    ),
)
TITRES = [v["titre"] for o in STANDARD["onglets"] for v in o["vignettes"]]


# --- Projet --------------------------------------------------------------------------------------


class Projet112:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]
        self._appels = itertools.count(1)

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def moteur(self) -> Any:
        return importlib.import_module("constat.tableaux_de_bord")

    def deposer(self, table: str, colonnes: Sequence[str], lignes: Sequence[Sequence[Any]]) -> None:
        f = io.StringIO()
        ecrivain = csv.writer(f)
        ecrivain.writerow(colonnes)
        ecrivain.writerows(lignes)
        projets.ajouter_source(self.racine, self.id, f"{table}.csv", f.getvalue().encode("utf-8"))

    def marquer(self, table: str, *noms: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, table)
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, table, contrat)

    def interroger(self, id_analyse: str, sql: str, description: str = "CA en euros") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def composer(self, voulue: dict[str, Any], **options: Any) -> tuple[Any, Any]:
        """Un appel de l'outil, dans une conversation qui a calculé toutes les analyses."""
        options.setdefault("analyses_du_fil", list(ANALYSES))
        options.setdefault("appel", f"appel-{next(self._appels)}")
        return self.moteur.composer(self.racine, self.id, copy.deepcopy(voulue), **options)

    def creer(self, voulue: dict[str, Any] = STANDARD, **options: Any) -> "Tableau":
        resultat, reference = self.composer(voulue, **options)
        assert resultat.ok, resultat.texte
        return Tableau(self, reference["tableau"])

    def refuser(self, voulue: dict[str, Any], **options: Any) -> str:
        """Le texte d'un refus, qui n'a rien écrit."""
        avant = self.definitions()
        resultat, reference = self.composer(voulue, **options)
        assert (resultat.ok, reference) == (False, None), resultat.texte
        assert self.definitions() == avant
        return resultat.texte

    def definitions(self) -> dict[str, str]:
        """Tout ce que contient `tableaux-de-bord/`, fichiers de travail oubliés compris."""
        dossier = self.dossier / DOSSIER
        return {
            str(f.relative_to(dossier)): f.read_text("utf-8")
            for f in sorted(dossier.rglob("*"))
            if f.is_file()
        }

    def versions_ecrites(self) -> dict[str, str]:
        """Les seules définitions, `<id>/v<N>.json` : l'état d'une ligne peut être rangé à côté."""
        return {
            chemin: texte
            for chemin, texte in self.definitions().items()
            if re.fullmatch(r"[^/]+/v\d+\.json", chemin)
        }

    def lister(self) -> list[dict[str, Any]]:
        return self.moteur.lister(self.racine, self.id)

    def demande(self, action: str, tableau: str, **arguments: Any) -> dict[str, Any]:
        return {"action": action, "projet": self.id, "tableau": tableau, **arguments}

    def file(self, voulue: dict[str, Any]) -> dict[str, Any]:
        """Ce que rend le graphe `projet`, tel que l'interface le reçoit (en JSON)."""
        sortie = build_graphe_projet(self.racine).invoke(voulue)  # type: ignore[arg-type]
        return json.loads(json.dumps(sortie))

    def photo(self) -> dict[str, str]:
        """L'empreinte de chaque fichier du dossier des données."""
        return {
            str(f.relative_to(self.racine)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in self.racine.rglob("*")
            if f.is_file()
        }


Choix = Mapping[str, Any]


class Tableau:
    """Un tableau de bord composé, lu et modifié par ses titres et ses libellés."""

    def __init__(self, p: Projet112, id_tableau: str) -> None:
        self.p = p
        self.id = id_tableau

    def _lire(self, **arguments: Any) -> dict[str, Any]:
        lu = self.p.moteur.lire(self.p.racine, self.p.id, self.id, **arguments)
        return json.loads(json.dumps(lu["tableau_de_bord"]))

    @cached_property
    def ids(self) -> dict[str, str]:
        """L'id de chaque onglet, filtre et vignette de la première version, par son nom."""
        lu = self._lire()
        ids = {f["libelle"]: f["id"] for f in lu["filtres"]}
        for o in lu["onglets"]:
            ids[o["titre"]] = o["id"]
            ids |= {v["titre"]: v["id"] for v in self._lire(onglet=o["id"])["vignettes"]}
        return ids

    def filtres(self, choix: Choix) -> dict[str, Any]:
        """`{"Ville": ["Lyon"], "Période": "12_mois"}`, ou un couple de dates, dans la forme du
        contrat."""
        formes = {
            self.ids[libelle]: {"valeurs": voulu}
            if isinstance(voulu, list)
            else {"periode": voulu}
            if isinstance(voulu, str)
            else {"debut": voulu[0], "fin": voulu[1]}
            for libelle, voulu in choix.items()
        }
        return formes

    def lire(
        self, choix: Choix | None = None, onglet: str | None = None, version: int | None = None
    ) -> dict[str, Any]:
        arguments: dict[str, Any] = {}
        if choix is not None:
            arguments["filtres"] = self.filtres(choix)
        if onglet is not None:
            arguments["onglet"] = self.ids[onglet]
        if version is not None:
            arguments["version"] = version
        return self._lire(**arguments)

    def versions(self) -> list[dict[str, Any]]:
        rendues = self.p.moteur.versions(self.p.racine, self.p.id, self.id)
        return sorted(rendues, key=lambda v: v["version"])

    def garder(self, nom: str, **champs: Any) -> dict[str, Any]:
        """La vignette dont le titre était `nom`, par son id ; `champs` : ce que l'agent change."""
        return {"vignette": self.ids[nom], **champs}

    def modifier(self, voulue: dict[str, Any], **options: Any) -> Any:
        resultat, reference = self.p.composer({**voulue, "tableau": self.id}, **options)
        assert resultat.ok, resultat.texte
        return reference


def vignettes(lu: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {v["titre"]: v for v in lu["vignettes"]}


def filtre(lu: dict[str, Any], libelle: str) -> dict[str, Any]:
    (trouve,) = [f for f in lu["filtres"] if f["libelle"] == libelle]
    return trouve


def mentions(lu: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    return {v["titre"]: [(m["code"], m["texte"]) for m in v["mentions"]] for v in lu["vignettes"]}


def fuites(donnees: Any, valeurs: Sequence[str]) -> list[str]:
    texte = json.dumps(donnees, ensure_ascii=False, default=str)
    return [v for v in valeurs if v in texte]


@pytest.fixture(scope="module")
def base_figee(tmp_path_factory: pytest.TempPathFactory) -> Projet112:
    p = Projet112(tmp_path_factory.mktemp("base112") / "donnees")
    p.deposer("ventes", VENTES, LIGNES)
    p.deposer("objectifs", ("ville", "objectif"), OBJECTIFS)
    p.deposer("stocks", ("entrepot", "stock"), STOCKS)
    for id_analyse, sql in ANALYSES.items():
        p.interroger(id_analyse, sql)
    return p


@pytest.fixture
def p(base_figee: Projet112, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Projet112:
    racine = tmp_path / "donnees"
    shutil.copytree(base_figee.racine, racine)
    monkeypatch.setattr(config, "DATA_DIR", racine)  # lu par les routes
    return Projet112(racine, id_projet=base_figee.id)


@pytest.fixture
def client(p: Projet112) -> TestClient:
    return TestClient(routes.app, base_url="http://localhost:2024")


# --- Créer ---------------------------------------------------------------------------------------


def test_composer_ecrit_une_definition_et_aucun_resultat(p: Projet112) -> None:
    # Bug attrapé : les lignes de l'analyse, ou la liste des villes du filtre, copiées dans la
    # définition ou rendues au modèle ; elles vieilliraient, et partiraient dans les traces.
    resultat, reference = p.composer(STANDARD)

    assert resultat.ok, resultat.texte
    assert reference == {"tableau": reference["tableau"], "version": 1, "titre": "Ventes"}
    # Jamais tiré du titre : un nom devenu sensible y resterait.
    assert re.fullmatch(r"tb-[0-9a-z]{12}", reference["tableau"])
    assert list(p.versions_ecrites()) == [f"{reference['tableau']}/v1.json"]
    valeurs = [*VILLES, *(ca for _, ca in par_ville(LIGNES))]
    assert fuites([p.definitions(), resultat.texte, resultat.fiche], valeurs) == []
    lu = Tableau(p, reference["tableau"]).lire()
    assert vignettes(lu)["CA par ville"]["lignes"] == par_ville(LIGNES)


def test_la_reponse_de_l_outil_donne_les_ids_a_citer_pour_modifier(p: Projet112) -> None:
    # Bug attrapé : le modèle ne sait pas quel id garder, et recompose tout depuis les analyses.
    resultat, reference = p.composer(STANDARD)

    assert reference["tableau"] in resultat.texte
    assert {"v1", "v2", "v3", "v4", "v5"} <= set(re.findall(r"\w+", resultat.texte))


@pytest.mark.parametrize(
    "cas",
    ["inconnue", "autre-conversation", "source-redeposee", "meme-message", "refaite-ailleurs"],
)
def test_une_analyse_que_la_conversation_n_a_pas_lue_a_jour_est_refusee(
    p: Projet112, cas: str
) -> None:
    # Bug attrapé : le fichier trouvé dans `analyses/` suffit, et le tableau prend la requête d'une
    # autre conversation, ou une requête dont l'agent n'a pas vu le résultat.
    voulue = une_vignette("par-ville", "CA par ville")
    p.creer(voulue)
    options: dict[str, Any] = {}
    if cas == "inconnue":
        voulue = une_vignette("jamais-calculee", "CA par ville")
        options = {"analyses_du_fil": ["jamais-calculee"]}
    elif cas == "autre-conversation":
        options = {"analyses_du_fil": ["par-mois"]}
    elif cas == "source-redeposee":
        p.deposer("ventes", VENTES, LIGNES[:-1])
    elif cas == "meme-message":
        options = {"recalculees": ("par-ville",)}
    else:
        options = {"sql_du_fil": {"par-ville": PAR_PRODUIT}}

    texte = p.refuser(voulue, **options)

    assert voulue["onglets"][0]["vignettes"][0]["analyse"] in texte


@pytest.mark.parametrize(
    ("colonnes", "nomme"),
    [
        pytest.param(["ventes.produit"], "produit", id="sensible"),
        pytest.param(
            ["ventes.ville", "objectifs.objectif"], "objectifs.objectif", id="types-meles"
        ),
        pytest.param(["ventes.ville"], "objectifs", id="oublie-une-table"),
        pytest.param(["ventes.absente"], "absente", id="colonne-inconnue"),
    ],
)
def test_un_filtre_qui_ne_peut_pas_filtrer_est_refuse(
    p: Projet112, colonnes: list[str], nomme: str
) -> None:
    # Bug attrapé : la liste d'une colonne sensible à l'écran ; ou le réalisé de Lyon comparé à
    # l'objectif de toute la France, parce qu'une table porte la même colonne et que rien ne le dit.
    p.marquer("ventes", "produit")
    voulue = une_vignette("atteinte", "CA et objectif par ville", filtres=[VILLE])
    p.creer(voulue)

    texte = p.refuser({**voulue, "filtres": [{"libelle": "Choix", "colonnes": colonnes}]})

    assert nomme in texte


@pytest.mark.parametrize("statut", ["proposee", "confirmee"])
def test_un_filtre_qui_oublie_une_table_reliee_n_est_refuse_que_si_la_relation_est_confirmee(
    p: Projet112, statut: str
) -> None:
    # Bug attrapé : seules les colonnes du même nom comptent ; ou une relation que personne n'a
    # confirmée bloque l'agent.
    p.deposer("villes", ("commune", "habitants"), [(v, 9000 + n) for n, v in enumerate(VILLES)])
    lien = {"de": "ventes.ville", "vers": "villes.commune", "cardinalite": "n-1", "statut": statut}
    relations.definir_relations(p.racine, p.id, [lien])
    p.interroger("habitants", "SELECT commune, habitants FROM villes ORDER BY 1")
    voulue = demande(
        onglet("Villes", vignette("habitants", "Habitants"), vignette("par-ville", "CA par ville"))
    )
    fil = {"analyses_du_fil": ["habitants", "par-ville"]}

    if statut == "proposee":
        p.creer(voulue, **fil)
        return
    assert "villes" in p.refuser(voulue, **fil)
    complet = {**VILLE, "colonnes": [*VILLE["colonnes"], "villes.commune"]}
    p.creer({**voulue, "filtres": [complet]}, **fil)


def test_un_filtre_a_plus_de_mille_valeurs_est_refuse(p: Projet112) -> None:
    # Bug attrapé : la borne décalée d'un, ou une liste de cinquante mille clients envoyée à l'écran.
    voulue = une_vignette("tickets", "Tickets", [{"libelle": "Code", "colonnes": ["tickets.code"]}])
    for nombre in (1000, 1001):
        p.deposer("tickets", ("code", "duree"), [(f"T{n:04}", n) for n in range(nombre)])
        p.interroger("tickets", "SELECT count(*) AS n FROM tickets")
        if nombre == 1000:
            p.creer(voulue, analyses_du_fil=["tickets"])
    assert "code" in p.refuser(voulue, analyses_du_fil=["tickets"]).lower()


@pytest.mark.parametrize(
    ("analyse", "titre", "permis"),
    [
        ("par-ville", "CA en hausse de 12 %", False),
        ("podium", "Les 3 premiers produits", True),
        ("podium", "Les 5 premiers produits", False),
        ("annee-close", "CA 2025", True),
        # « 20 » est dans « 2025 », pas dans la requête.
        ("annee-close", "Les 20 premières villes", False),
        ("par-ville", "CA 2025", False),
    ],
)
def test_un_titre_ne_porte_un_nombre_que_s_il_est_dans_la_requete(
    p: Projet112, analyse: str, titre: str, permis: bool
) -> None:
    # Bug attrapé : « CA en hausse de 12 % » reste affiché quand le CA baisse ; ou « Les 3 premiers
    # produits » refusé.
    voulue = une_vignette(analyse, titre)
    p.creer(une_vignette(analyse, "CA"))

    if permis:
        assert list(vignettes(p.creer(voulue).lire())) == [titre]
    else:
        assert titre in p.refuser(voulue)


@pytest.mark.parametrize("quoi", ["onglets", "vignettes", "filtres"])
def test_les_bornes_d_un_tableau_de_bord(p: Projet112, quoi: str) -> None:
    # Bug attrapé : la borne décalée d'un, ou un tableau que l'écran ne sait pas montrer.
    lettres = "abcdefg"
    p.deposer("fiches", [f"choix_{c}" for c in lettres], [["bleu"] * 7, ["vert"] * 7])
    p.interroger("fiches", "SELECT choix_a, count(*) AS n FROM fiches GROUP BY 1 ORDER BY 1")

    def faire(nombre: int) -> dict[str, Any]:
        une = vignette("fiches", "Fiches")
        if quoi == "onglets":
            return demande(*(onglet(f"Onglet {c}", une) for c in lettres[:nombre]), filtres=())
        if quoi == "vignettes":
            return demande(onglet("Fiches", *[une] * nombre), filtres=())
        choix = [{"libelle": f"Choix {c}", "colonnes": [f"fiches.choix_{c}"]} for c in lettres]
        return demande(onglet("Fiches", une), filtres=choix[:nombre])

    plein = 12 if quoi == "vignettes" else 6
    lu = p.creer(faire(plein), analyses_du_fil=["fiches"]).lire()
    assert len(lu[quoi]) == plein

    p.refuser(faire(plein + 1), analyses_du_fil=["fiches"])
    if quoi != "filtres":  # un tableau sans filtre est permis
        p.refuser(faire(0), analyses_du_fil=["fiches"])


@pytest.mark.parametrize(
    ("analyse", "nommes"),
    [
        pytest.param("a-lyon", ("ville",), id="une-ville"),
        pytest.param("depuis-mars", ("période", "jour"), id="une-date"),
    ],
)
def test_l_agent_est_averti_quand_la_requete_fixe_ce_que_le_filtre_choisit(
    p: Projet112, analyse: str, nommes: tuple[str, ...]
) -> None:
    # Bug attrapé : `ville = 'Lyon'` reste dans la requête ; choisir Nice vide la vignette, et
    # personne ne sait pourquoi. C'est un avertissement, pas un refus.
    def lignes_rendues(id_analyse: str) -> list[str]:
        resultat, reference = p.composer(une_vignette(id_analyse, "CA"))
        assert resultat.ok, resultat.texte
        return resultat.texte.replace(reference["tableau"], "ID").splitlines()

    propres = lignes_rendues("par-produit")
    ajout = " ".join(li for li in lignes_rendues(analyse) if li not in propres).lower()

    assert any(nom in ajout for nom in nommes), ajout


# --- Modifier ------------------------------------------------------------------------------------


def suite(v: dict[str, Any]) -> tuple[Any, ...]:
    """Ce qui suit une vignette d'une version à l'autre."""
    return v["id"], v["sql"], v["description"], v["lignes"]


def test_modifier_garde_les_requetes_et_cree_une_version(p: Projet112) -> None:
    # Bug attrapé : la première version réécrite, une vignette gardée recalculée depuis `analyses/`,
    # ou l'id d'une vignette retirée redonné à une autre.
    t = p.creer()
    avant = t.lire()
    anciens = {t.ids[titre] for titre in TITRES}

    reference = t.modifier(
        demande(
            onglet(
                "Vue d'ensemble",
                t.garder("CA par ville"),
                t.garder("CA par mois", titre="Évolution du CA"),
                vignette("par-produit", "CA par produit"),
            )
        ),
        # Une autre conversation : elle n'a calculé que la nouvelle analyse.
        analyses_du_fil=["par-produit"],
    )

    assert reference == {"tableau": t.id, "version": 2, "titre": "Ventes"}
    lu = t.lire()
    assert [o["titre"] for o in lu["onglets"]] == ["Vue d'ensemble"]
    apres, d_avant = vignettes(lu), vignettes(avant)
    assert list(apres) == ["CA par ville", "Évolution du CA", "CA par produit"]
    assert suite(apres["CA par ville"]) == suite(d_avant["CA par ville"])
    assert suite(apres["Évolution du CA"]) == suite(d_avant["CA par mois"])
    assert apres["CA par produit"]["id"] not in anciens
    assert [(v["version"], v["origine"]) for v in t.versions()] == [(1, "agent"), (2, "agent")]
    assert t.lire(version=1) == avant


@pytest.mark.parametrize("geste", ["recalculer", "supprimer"])
def test_toucher_a_l_analyse_d_origine_ne_change_ni_le_tableau_ni_une_vignette_gardee(
    p: Projet112, geste: str
) -> None:
    # Bug attrapé : le tableau relit `analyses/`, partagé par tout le projet : une autre conversation
    # refait `par-ville` à sa façon, et la vignette montre autre chose.
    t = p.creer()
    avant = t.lire()
    garder = demande(onglet("Vue d'ensemble", *(t.garder(titre) for titre in TITRES[:3])))

    if geste == "recalculer":
        p.interroger("par-ville", PAR_PRODUIT, "CA par produit")
    else:
        for fichier in (p.dossier / "analyses").glob("par-ville.*"):
            fichier.unlink()

    assert t.lire() == avant
    t.modifier(garder, analyses_du_fil=[], recalculees=("par-ville",))
    assert [suite(v) for v in t.lire()["vignettes"]] == [suite(v) for v in avant["vignettes"]]


def test_une_vignette_ne_change_de_requete_que_si_l_appel_lui_donne_une_analyse(
    p: Projet112,
) -> None:
    # Bug attrapé : changer la forme ou le titre efface la description ou les mesures ; ou donner une
    # analyse crée une autre vignette, et la place de l'ancienne se perd.
    t = p.creer(une_vignette("deux-mesures", "Commandes par ville"))
    origine = vignettes(t.lire())["Commandes par ville"]

    t.modifier(
        demande(onglet("Vue d'ensemble", t.garder("Commandes par ville", mesures=["commandes"])))
    )
    (mesuree,) = t.lire()["vignettes"]
    assert mesuree["graphique"]["encodage"]["valeurs"] == ["commandes"]
    t.modifier(
        demande(onglet("Vue d'ensemble", t.garder("Commandes par ville", forme="barres_classees")))
    )
    (formee,) = t.lire()["vignettes"]
    assert formee["titre"] == "Commandes par ville"
    assert suite(formee) == suite(origine)
    assert formee["graphique"]["composition"] == "barres_classees"
    assert formee["graphique"]["encodage"]["valeurs"] == ["commandes"]

    # `mesures` vide : la nouvelle requête n'a plus de colonne `commandes`.
    autre_requete = t.garder("Commandes par ville", analyse="par-produit", mesures=[])
    t.modifier(demande(onglet("Vue d'ensemble", autre_requete)))
    (changee,) = t.lire()["vignettes"]
    assert (changee["id"], changee["sql"]) == (origine["id"], PAR_PRODUIT)


def test_enlever_un_filtre_ou_un_onglet_laisse_le_reste(p: Projet112) -> None:
    # Bug attrapé : la demande fusionnée avec l'ancienne structure : « enlève le filtre ville » ne
    # retire rien.
    t = p.creer()

    t.modifier(demande(onglet("Vue d'ensemble", t.garder("CA par ville")), filtres=[PERIODE]))

    lu = t.lire()
    assert [f["libelle"] for f in lu["filtres"]] == ["Période"]
    assert (len(lu["onglets"]), list(vignettes(lu))) == (1, ["CA par ville"])


@pytest.mark.parametrize("cas", ["vignette", "tableau", "analyse"])
def test_modifier_ce_qui_n_existe_pas_est_refuse(p: Projet112, cas: str) -> None:
    # Bug attrapé : un id inventé par le modèle crée un second tableau, ou une vignette vide.
    t = p.creer()
    bonne = {**demande(onglet("Vue d'ensemble", t.garder("CA par ville"))), "tableau": t.id}
    assert p.composer(bonne)[0].ok

    if cas == "vignette":
        mauvaise = {**demande(onglet("Vue d'ensemble", {"vignette": "v99"})), "tableau": t.id}
    elif cas == "tableau":
        mauvaise = {**bonne, "tableau": "jamais-compose"}
    else:
        gardee = t.garder("CA par ville", analyse="jamais-calculee")
        mauvaise = {**demande(onglet("Vue d'ensemble", gardee)), "tableau": t.id}

    citee = {"vignette": "v99", "tableau": "jamais-compose", "analyse": "jamais-calculee"}[cas]
    assert citee in p.refuser(mauvaise)


def test_un_titre_deja_pris_cree_un_autre_tableau(p: Projet112) -> None:
    # Bug attrapé : l'id tiré du titre seul : « fais-moi un tableau des ventes » dans une autre
    # conversation remplace celui qui existe.
    premier = p.creer()
    avant = premier.lire()

    second = p.creer(une_vignette("par-produit", "CA par produit"))

    assert second.id != premier.id
    assert premier.lire() == avant
    assert {f["tableau"]: f["version"] for f in p.lister()} == {premier.id: 1, second.id: 1}


def test_rejouer_le_meme_appel_retrouve_sa_version(p: Projet112) -> None:
    # Bug attrapé : un tour repris au point de reprise crée un second tableau, ou une version de plus.
    creations = [p.composer(STANDARD, appel="fil-1:appel-1")[1] for _ in range(2)]
    t = Tableau(p, creations[0]["tableau"])
    voulue = {**demande(onglet("Vue d'ensemble", t.garder("CA par ville"))), "tableau": t.id}
    modifications = [p.composer(voulue, appel="fil-1:appel-2")[1] for _ in range(2)]
    # Le premier appel, rejoué après une modification, ne revient pas en arrière.
    tardif = p.composer(STANDARD, appel="fil-1:appel-1")[1]

    assert creations[0] == creations[1] == tardif
    assert modifications == [{"tableau": t.id, "version": 2, "titre": "Ventes"}] * 2
    assert list(p.versions_ecrites()) == [f"{t.id}/v1.json", f"{t.id}/v2.json"]
    assert len(t.lire()["vignettes"]) == 1


def test_retablir_une_version_la_rend_courante_sans_perdre_les_autres(p: Projet112) -> None:
    # Bug attrapé : la version 2 effacée par le retour à la 1, ou un retour qui ne garde que les
    # titres et perd les filtres.
    t = p.creer()
    premiere = t.lire()
    t.modifier(demande(onglet("Ville", t.garder("CA par ville")), titre="Villes", filtres=()))
    seconde = t.lire()

    p.moteur.retablir(p.racine, p.id, t.id, 1)

    lu = t.lire()
    assert {**lu, "version": 1} == premiere
    assert t.lire(version=2) == seconde
    origines = [v["origine"] for v in t.versions()]
    assert origines == ["agent", "agent", "retablie"]
    assert [v["titre"] for v in t.versions()] == ["Ventes", "Villes", "Ventes"]


def test_retablir_une_version_absente_est_refuse(p: Projet112) -> None:
    # Bug attrapé : une version vide devient courante, et le tableau ne s'ouvre plus.
    t = p.creer()
    avant = p.definitions()

    for version in (0, 7):
        with pytest.raises(projets.ErreurProjet):
            p.moteur.retablir(p.racine, p.id, t.id, version)
    assert p.definitions() == avant


def test_la_structure_dit_ce_que_l_agent_peut_citer_sans_requete_ni_donnee(p: Projet112) -> None:
    # Bug attrapé : la queue du tour porte le SQL ou des valeurs ; ou elle oublie un onglet, et
    # l'agent le supprime en renvoyant « la structure entière ».
    t = p.creer()

    texte = p.moteur.structure(p.racine, p.id, t.id)

    cites = [t.id, "Vue d'ensemble", "Objectifs", *TITRES, "Ville", "Période"]
    assert [c for c in cites if c not in texte] == []
    assert {t.ids[titre] for titre in TITRES} <= set(re.findall(r"\w+", texte))
    assert not re.search(r"\bselect\b|sum\(", texte, re.IGNORECASE)
    assert fuites(texte, [*VILLES, *(ca for _, ca in par_ville(LIGNES))]) == []


# --- Lire ----------------------------------------------------------------------------------------


def test_la_reponse_a_la_forme_du_contrat(p: Projet112) -> None:
    # Bug attrapé : une clé renommée ou absente ; l'interface, écrite d'après la spec, n'affiche rien.
    lu = p.creer().lire({"Ville": ["Lyon"], "Période": "12_mois"})

    assert set(lu) == {
        *("id", "titre", "version", "donnees_du", "alertes"),
        *("onglets", "onglet", "filtres", "vignettes"),
    }
    assert all(set(o) == {"id", "titre", "grille"} for o in lu["onglets"])
    assert lu["onglet"] == lu["onglets"][0]["id"]
    assert lu["alertes"] == []
    commun = {"id", "libelle", "genre", "actif", "raison"}
    ville, periode = lu["filtres"]
    assert set(ville) == commun | {"options", "valeurs", "retirees"}
    assert set(periode) == commun | {"periode", "debut", "fin", "bornes"}
    assert [(f["genre"], f["actif"], f["raison"]) for f in lu["filtres"]] == [
        ("valeurs", True, None),
        ("periode", True, None),
    ]
    assert (ville["valeurs"], ville["retirees"], periode["periode"]) == (["Lyon"], 0, "12_mois")
    for v in lu["vignettes"]:
        assert set(v) == {
            *("id", "titre", "place", "etat", "graphique", "polarite", "colonnes", "lignes"),
            *("description", "sql", "mentions", "erreur"),
        }
        assert set(v["place"]) == {"colonne", "ligne", "largeur", "hauteur"}
    ca = vignettes(lu)["CA par ville"]
    assert (ca["etat"], ca["erreur"], ca["colonnes"]) == ("pret", None, ["ville", "ca"])
    assert (ca["description"], ca["sql"]) == ("CA en euros", PAR_VILLE)


def test_la_forme_et_les_mesures_demandees_sont_celles_dessinees(p: Projet112) -> None:
    # Bug attrapé : la forme demandée oubliée à la lecture ; ou une forme impossible remplacée sans
    # le dire.
    lu = p.creer(
        demande(
            onglet(
                "Formes",
                vignette("par-ville", "CA par ville", forme="camembert"),
                vignette("deux-mesures", "Commandes", forme="barres", mesures=["commandes"]),
                vignette("par-produit", "CA par produit", forme="courbe"),
                vignette("par-mois", "CA par mois"),
            )
        )
    ).lire()

    dessins = {t: v["graphique"] for t, v in vignettes(lu).items()}
    assert dessins["CA par ville"]["composition"] == "anneau"
    assert dessins["Commandes"]["composition"] == "barres"
    assert dessins["Commandes"]["encodage"]["valeurs"] == ["commandes"]
    assert dessins["CA par produit"]["composition"] != "courbe"
    assert dessins["CA par mois"]["composition"] == "courbe"
    codes = {t: [code for code, _ in liste] for t, liste in mentions(lu).items()}
    assert codes == {
        "CA par ville": [],
        "Commandes": [],
        "CA par produit": ["forme_remplacee"],
        "CA par mois": [],
    }


def test_la_date_des_donnees_est_la_plus_ancienne_des_sources_lues(p: Projet112) -> None:
    # Bug attrapé : la date du jour, la plus récente, ou celle d'une source que le tableau ne lit pas.
    dates = {"ventes": "2026-03-01T08:00:00+00:00", "stocks": "2026-01-02T08:00:00+00:00"}
    ventes_seules = p.creer(une_vignette("par-ville", "CA par ville"))
    les_deux = p.creer(une_vignette("inventaire", "Ventes et stock"))
    for table, depose_le in dates.items():
        profil = p.dossier / "sources" / f"{table}.profil.json"
        projets.ecrire_json(profil, {**projets.lire_json(profil), "depose_le": depose_le})

    assert ventes_seules.lire()["donnees_du"] == dates["ventes"]
    assert les_deux.lire()["donnees_du"] == dates["stocks"]


class Connexion:
    """Une vraie connexion DuckDB, qui passe chaque instruction exécutée à `noter`."""

    def __init__(self, con: Any, noter: Callable[[str], None]) -> None:
        self._con = con
        self._noter = noter

    def __enter__(self) -> "Connexion":
        return self

    def __exit__(self, *_: object) -> None:
        self._con.close()

    def cursor(self) -> "Connexion":
        return Connexion(self._con.cursor(), self._noter)

    def __getattr__(self, nom: str) -> Any:
        attribut = getattr(self._con, nom)
        if nom not in {"execute", "executemany", "sql", "query"}:
            return attribut

        def appeler(instruction: Any, *args: Any, **options: Any) -> Any:
            try:
                return attribut(instruction, *args, **options)
            finally:
                self._noter(str(getattr(instruction, "query", instruction)))

        return appeler


def test_seul_l_onglet_demande_est_calcule(p: Projet112, monkeypatch: pytest.MonkeyPatch) -> None:
    # Bug attrapé : les six onglets calculés à chaque clic sur un filtre, et cinq résultats jetés.
    p.interroger("lent", PAR_PRODUIT.replace("AS ca", "AS ca_du_second_onglet"))
    t = p.creer(
        demande(ENSEMBLE, onglet("Produits", vignette("lent", "CA par produit"))),
        analyses_du_fil=[*ANALYSES, "lent"],
    )
    assert t.ids["Produits"]
    executees: list[str] = []
    ouvrir = duckdb.connect
    monkeypatch.setattr(
        duckdb, "connect", lambda *a, **o: Connexion(ouvrir(*a, **o), executees.append)
    )

    def lues(onglet_lu: str) -> bool:
        executees.clear()
        assert t.lire(onglet=onglet_lu)["onglet"] == t.ids[onglet_lu]
        assert executees
        return any("ca_du_second_onglet" in sql for sql in executees)

    assert (lues("Vue d'ensemble"), lues("Produits")) == (False, True)


# --- Filtrer -------------------------------------------------------------------------------------

# Chaque requête deux fois : sans filtre pour le moteur, et avec le `WHERE` là où elle lit la table.
GABARITS = {
    "Simple": "SELECT ville, sum(montant) AS ca FROM {ventes} GROUP BY 1 ORDER BY 1",
    "Jointure": (
        "SELECT o.ville, o.objectif, sum(v.montant) AS ca FROM {ventes} v JOIN {objectifs} o "
        "ON v.ville = o.ville GROUP BY 1, 2 ORDER BY 1"
    ),
    # Une ville sans vente reste : seul le filtre sur `objectifs` l'écarte.
    "Jointure externe": (
        "SELECT o.ville, coalesce(sum(v.montant), 0) AS ca FROM {objectifs} o LEFT JOIN {ventes} v "
        "ON v.ville = o.ville GROUP BY 1 ORDER BY 1"
    ),
    "Avec with": (
        "WITH m AS (SELECT date_trunc('month', jour) AS mois, montant FROM {ventes}) "
        "SELECT mois, sum(montant) AS ca FROM m GROUP BY 1 ORDER BY 1"
    ),
    "Part du total": (
        "SELECT produit, 1000 * sum(montant) // (SELECT sum(montant) FROM {ventes}) AS part "
        "FROM {ventes} GROUP BY 1 ORDER BY 1"
    ),
    "Au-dessus de la moyenne": (
        "SELECT ville, count(*) AS n FROM {ventes} WHERE montant > "
        "(SELECT avg(montant) FROM {ventes}) GROUP BY 1 ORDER BY 1"
    ),
    "Rang": (
        "SELECT ville, rank() OVER (ORDER BY sum(montant) DESC) AS rang FROM {ventes} "
        "GROUP BY 1 ORDER BY 2, 1"
    ),
}
# La dernière vente est du 17 novembre 2025.
DEBUTS = {
    "dernier_mois": "2025-11-01",
    "3_mois": "2025-09-01",
    "12_mois": "2024-12-01",
    "annee": "2025-01-01",
}


def ecrite(valeur: Any) -> str:
    """Une cellule comme dans le CSV d'une analyse."""
    if isinstance(valeur, datetime) and valeur.time() == time.min:
        valeur = valeur.date()
    return valeur.isoformat() if isinstance(valeur, date) else str(valeur)


class Oracle:
    """DuckDB seul, sur les fichiers de `sources/`, sans une ligne du moteur."""

    def __init__(self, p: Projet112) -> None:
        self.con = duckdb.connect(":memory:")
        for table in ("ventes", "objectifs"):
            fichier = str(p.dossier / "sources" / f"{table}.csv")
            self.con.execute(
                f"CREATE TABLE {table} AS FROM read_csv(?, header=true, sample_size=-1)", [fichier]
            )

    def lignes(self, gabarit: str, choix: Choix) -> list[list[str]]:
        villes, periode = choix.get("Ville"), choix.get("Période", "tout")
        ou_ville = "true"
        if villes:
            ou_ville = f"ville IN ({', '.join(f"'{v.replace("'", "''")}'" for v in villes)})"
        ou_jour = "true"
        if isinstance(periode, tuple):
            ou_jour = f"jour BETWEEN '{periode[0]}' AND '{periode[1]}'"
        elif periode != "tout":
            ou_jour = f"jour >= '{DEBUTS[periode]}'"
        sql = gabarit.format(
            ventes=f"(SELECT * FROM ventes WHERE {ou_ville} AND {ou_jour})",
            objectifs=f"(SELECT * FROM objectifs WHERE {ou_ville})",
        )
        return [[ecrite(v) for v in ligne] for ligne in self.con.execute(sql).fetchall()]


@pytest.fixture(scope="module")
def filtrable(
    base_figee: Projet112, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Tableau, Oracle]:
    racine = tmp_path_factory.mktemp("filtrable112") / "donnees"
    shutil.copytree(base_figee.racine, racine)
    p = Projet112(racine, id_projet=base_figee.id)
    for rang, gabarit in enumerate(GABARITS.values()):
        p.interroger(f"gabarit-{rang}", gabarit.format(ventes="ventes", objectifs="objectifs"))
    oracle = Oracle(p)
    assert all(oracle.lignes(g, {"Ville": ["Lyon"], "Période": "annee"}) for g in GABARITS.values())
    fil = [f"gabarit-{rang}" for rang in range(len(GABARITS))]
    toutes = [vignette(id_analyse, titre) for id_analyse, titre in zip(fil, GABARITS, strict=True)]
    return p.creer(demande(onglet("Requêtes", *toutes)), analyses_du_fil=fil), oracle


jours = st.dates(date(2023, 12, 1), date(2025, 12, 31)).map(date.isoformat)
periodes = st.one_of(
    st.sampled_from(["tout", *DEBUTS]),
    st.tuples(jours, jours).map(lambda bornes: (min(bornes), max(bornes))),
)
selections = st.fixed_dictionaries(
    {},
    optional={
        "Ville": st.lists(st.sampled_from(VILLES), max_size=4, unique=True),
        "Période": periodes,
    },
)


@settings(max_examples=25)
@given(choix=selections)
@example(choix={"Ville": ["Brest"], "Période": "dernier_mois"})  # aucune vente
@example(choix={"Ville": ["Brest", "Lyon"], "Période": "3_mois"})
@example(choix={"Ville": [HOSTILE, APOSTROPHE], "Période": "12_mois"})
@example(choix={"Ville": [], "Période": "annee"})
def test_une_vignette_filtree_rend_ce_que_rend_sa_requete_avec_le_where_equivalent(
    filtrable: tuple[Tableau, Oracle], choix: dict[str, Any]
) -> None:
    # Bug attrapé : le filtre appliqué au résultat (une part ou un rang reste celui de toutes les
    # villes), oublié dans un `WITH`, une sous-requête ou l'autre table d'une jointure ; une période
    # comptée depuis aujourd'hui ou depuis la dernière vente de la ville choisie ; `[]` pris pour
    # « aucune ville » ; un dernier jour exclu.
    t, oracle = filtrable

    lues = vignettes(t.lire(choix))

    for titre, gabarit in GABARITS.items():
        attendues = oracle.lignes(gabarit, choix)
        assert lues[titre]["lignes"] == attendues, titre
        assert lues[titre]["etat"] == ("pret" if attendues else "vide"), titre


def test_une_valeur_hostile_est_une_donnee(p: Projet112) -> None:
    # Bug attrapé : la valeur collée dans le SQL : une ville à apostrophe donne une erreur, et
    # `x' OR '1'='1` rend toutes les villes.
    t = p.creer()
    injection = "Lyon'); DROP TABLE ventes; --"

    for ville in (APOSTROPHE, HOSTILE):
        lu = t.lire({"Ville": [ville]})
        attendues = par_ville(LIGNES, lambda ligne, v=ville: ligne[1] == v)
        assert vignettes(lu)["CA par ville"]["lignes"] == attendues
        assert (filtre(lu, "Ville")["valeurs"], filtre(lu, "Ville")["retirees"]) == ([ville], 0)

    lu = t.lire({"Ville": [injection, "Nice"]})
    assert vignettes(lu)["CA par ville"]["lignes"] == par_ville(LIGNES, lambda li: li[1] == "Nice")
    assert (filtre(lu, "Ville")["valeurs"], filtre(lu, "Ville")["retirees"]) == (["Nice"], 1)


def test_les_options_d_un_filtre_sont_toutes_les_valeurs_des_donnees(p: Projet112) -> None:
    # Bug attrapé : Vélo choisi, la liste ne propose plus que Vélo ; ou le nombre de lignes d'une
    # autre colonne.
    choix = {"libelle": "Produit", "colonnes": ["ventes.produit"]}
    t = p.creer(une_vignette("par-ville", "CA par ville", filtres=[choix]))
    compte = Counter(produit for _, _, produit, _ in LIGNES)

    for voulu in ([], ["Vélo"]):
        lu = filtre(t.lire({"Produit": voulu}), "Produit")
        assert {o["valeur"]: o["lignes"] for o in lu["options"]} == compte
        assert len(lu["options"]) == len(compte)
        assert lu["valeurs"] == voulu


def mois_lus(lu: dict[str, Any]) -> tuple[str, str]:
    lignes = vignettes(lu)["CA par mois"]["lignes"]
    return lignes[0][0], lignes[-1][0]


def test_la_periode_se_compte_depuis_la_derniere_date_des_donnees_et_avance_avec_elles(
    p: Projet112,
) -> None:
    # Bug attrapé : la période comptée depuis aujourd'hui : un fichier de novembre lu en janvier est
    # vide ; ou « 3 derniers mois » qui en compte quatre.
    t = p.creer()
    for periode, debut in DEBUTS.items():
        lu = t.lire({"Période": periode})
        assert (filtre(lu, "Période")["periode"], filtre(lu, "Période")["debut"]) == (
            periode,
            debut,
        )
        assert mois_lus(lu) == (debut, "2025-11-01")
    bornes = filtre(t.lire(), "Période")["bornes"]
    assert (bornes["debut"][:7], bornes["fin"][:7]) == ("2024-01", "2025-11")

    p.deposer("ventes", VENTES, ventes(jusqu_a=(2026, 2), dernier_jour=3))

    suivants = {
        "dernier_mois": "2026-02-01",
        "3_mois": "2025-12-01",
        "12_mois": "2025-03-01",
        "annee": "2026-01-01",
    }
    for periode, debut in suivants.items():
        lu = t.lire({"Période": periode})
        assert filtre(lu, "Période")["debut"] == debut
        assert mois_lus(lu) == (debut, "2026-02-01")


def test_le_dernier_jour_d_une_periode_compte_en_entier(p: Projet112) -> None:
    # Bug attrapé : `moment <= '2025-03-08'` compare à minuit : l'après-midi du dernier jour disparaît.
    moments = ["2025-03-07 09:30:00", "2025-03-08 15:45:00", "2025-03-09 00:00:00"]
    p.deposer("appels", ("moment", "duree"), [(m, 10**n) for n, m in enumerate(moments)])
    p.interroger("appels", "SELECT duree, count(*) AS n FROM appels GROUP BY 1 ORDER BY 1")
    jour = {"libelle": "Jour", "colonnes": ["appels.moment"]}
    t = p.creer(une_vignette("appels", "Appels", filtres=[jour]), analyses_du_fil=["appels"])

    def durees(debut: str, fin: str) -> list[str]:
        return [li[0] for li in vignettes(t.lire({"Jour": (debut, fin)}))["Appels"]["lignes"]]

    assert durees("2025-03-07", "2025-03-08") == ["1", "10"]
    assert durees("2025-03-08", "2025-03-08") == ["10"]


def test_un_filtre_absent_garde_son_depart(p: Projet112) -> None:
    # Bug attrapé : le départ choisi par l'agent ignoré à l'ouverture, ou imposé même à « tout ».
    depart = {**PERIODE, "defaut": "12_mois"}
    t = p.creer(demande(ENSEMBLE, filtres=[VILLE, depart]))

    for choix in (None, {"Ville": ["Lyon"]}):
        lu = t.lire(choix)
        assert filtre(lu, "Période")["periode"] == "12_mois"
        assert mois_lus(lu) == ("2024-12-01", "2025-11-01")
    assert mois_lus(t.lire({"Période": "tout"})) == ("2024-01-01", "2025-11-01")


@pytest.mark.parametrize(
    ("libelle", "forme"),
    [
        ("Période", {"periode": "hier"}),
        ("Période", {"debut": "le 3 mars", "fin": "2025-03-31"}),
        ("Période", {"debut": "2025-03-31", "fin": "2025-03-01"}),
        ("Ville", {"valeurs": "Lyon"}),
        ("Ville", {"valeurs": [["Lyon"]]}),
    ],
)
def test_un_choix_mal_forme_est_refuse(p: Projet112, libelle: str, forme: dict[str, Any]) -> None:
    # Bug attrapé : le choix ignoré, et tout le réseau affiché comme si c'était la sélection ; ou une
    # erreur interne à la place d'un message.
    t = p.creer()
    demandee = p.demande("lire_tableau_de_bord", t.id, filtres={t.ids[libelle]: forme})
    assert p.file({**demandee, "filtres": {}})["ok"] is True

    sortie = p.file(demandee)

    assert sortie["ok"] is False
    assert sortie["erreur"] != ERREUR_GENERIQUE


def test_une_vignette_qui_ne_suit_pas_le_filtre_actif_le_dit(p: Projet112) -> None:
    # Bug attrapé : le stock de tout le réseau à côté du CA de Lyon, sans un mot.
    t = p.creer(
        demande(
            onglet(
                "Vue d'ensemble",
                vignette("par-ville", "CA par ville"),
                vignette("atteinte", "CA et objectif"),
                vignette("stock", "Stock"),
                vignette("inventaire", "Ventes et stock"),
                vignette("par-produit", "CA du réseau", hors_filtres=["Ville"]),
            ),
            filtres=[VILLE],
        )
    )
    sans_filtre = vignettes(t.lire())

    lu = t.lire({"Ville": ["Lyon"]})

    dites = mentions(lu)
    assert (dites["CA par ville"], dites["CA et objectif"]) == ([], [])
    assert dites["Stock"] == [("hors_filtre", "Ne suit pas le filtre Ville")]
    for titre, code in {"Ventes et stock": "filtre_partiel", "CA du réseau": "exclue"}.items():
        ((dit, texte),) = dites[titre]
        assert (dit, "Ville" in texte) == (code, True)
    # L'exclusion est un choix de l'agent : la vignette garde tout le réseau.
    filtrees = vignettes(lu)
    assert filtrees["CA du réseau"]["lignes"] == sans_filtre["CA du réseau"]["lignes"]
    assert filtrees["Stock"]["lignes"] == sans_filtre["Stock"]["lignes"]


# --- Places et grilles ---------------------------------------------------------------------------


def cases(place: dict[str, int]) -> set[tuple[int, int]]:
    return set(
        itertools.product(
            range(place["ligne"], place["ligne"] + place["hauteur"]),
            range(place["colonne"], place["colonne"] + place["largeur"]),
        )
    )


def test_filtrer_change_la_forme_d_une_vignette_pas_les_places(p: Projet112) -> None:
    # Bug attrapé : la place tirée de la forme dessinée : une seule ville donne un chiffre, et toute
    # la page saute.
    t = p.creer()
    avant = t.lire()

    lu = t.lire({"Ville": ["Lyon"], "Période": "dernier_mois"})

    formes = [vignettes(x)["CA par ville"]["graphique"]["composition"] for x in (avant, lu)]
    assert formes == ["barres", "chiffre_cle"]
    assert [v["place"] for v in lu["vignettes"]] == [v["place"] for v in avant["vignettes"]]
    assert lu["onglets"] == avant["onglets"]


def test_chaque_grille_garde_toutes_les_vignettes_sans_chevauchement(p: Projet112) -> None:
    # Bug attrapé : une vignette au-delà des places de la grille n'est plus rendue, ou se pose sur une
    # autre.
    titres = {
        "par-ville": "CA par ville",
        "par-mois": "CA par mois",
        "stock": "Stock",
        "atteinte": "CA et objectif",
        "deux-mesures": "Commandes",
        "par-produit": "CA par produit",
        "podium": "Podium",
    }
    voulue = demande(onglet("Tout", *(vignette(a, titre) for a, titre in titres.items())))
    t = p.creer(voulue)
    avant = t.lire()
    grilles = importlib.import_module("constat.trames").GRILLES
    assert len(grilles) >= 16

    # Sauf celle du départ : « rien à changer » peut être un refus.
    for grille in [g for g in grilles if g != avant["onglets"][0]["grille"]]:
        p.moteur.changer_grille(p.racine, p.id, t.id, avant["onglet"], grille)
        lu = t.lire()
        assert lu["onglets"][0]["grille"] == grille
        occupees = [case for v in lu["vignettes"] for case in cases(v["place"])]
        assert len(occupees) == len(set(occupees)), grille
        assert {colonne for _, colonne in occupees} <= set(range(1, 13)), grille
        sans_place = [[{**v, "place": None} for v in x["vignettes"]] for x in (avant, lu)]
        assert sans_place[0] == sans_place[1], grille


def test_changer_de_grille_cree_une_version_et_ne_touche_que_son_onglet(p: Projet112) -> None:
    # Bug attrapé : la version courante réécrite (rien à rétablir), ou la grille de tous les onglets.
    grandes = {**ENSEMBLE, "grille": "equilibree"}
    t = p.creer({**STANDARD, "onglets": [grandes, STANDARD["onglets"][1]]})
    avant = t.lire()
    assert avant["onglets"][0]["grille"] == "equilibree"

    p.moteur.changer_grille(p.racine, p.id, t.id, t.ids["Vue d'ensemble"], "deux_colonnes")

    lu = t.lire()
    assert (lu["version"], lu["onglets"][0]["grille"]) == (2, "deux_colonnes")
    assert lu["onglets"][1] == avant["onglets"][1]
    assert [v["origine"] for v in t.versions()] == ["agent", "grille"]
    assert t.lire(version=1) == avant
    apres = p.definitions()
    with pytest.raises(projets.ErreurProjet):
        p.moteur.changer_grille(p.racine, p.id, t.id, t.ids["Vue d'ensemble"], "zigzag")
    assert p.definitions() == apres


# --- Par la file et par les routes ---------------------------------------------------------------


def test_lire_rend_la_meme_reponse_par_la_route_et_par_la_file_sans_rien_ecrire(
    p: Projet112, client: TestClient
) -> None:
    # Bug attrapé : l'action absente de `LECTURES` (un filtre attend la fin du tour), ou une lecture
    # qui écrit une analyse ou un cache hors de la file.
    t = p.creer()
    filtres = t.filtres({"Ville": ["Lyon", APOSTROPHE], "Période": "3_mois"})
    demandee = p.demande("lire_tableau_de_bord", t.id, onglet=t.ids["Objectifs"], filtres=filtres)
    avant = p.photo()

    reponse = client.post(LECTURE, json=demandee, headers=ORIGINE)

    assert reponse.status_code == 200, reponse.text
    lu = reponse.json()["resultat"]["tableau_de_bord"]
    assert lu["onglet"] == t.ids["Objectifs"]
    assert [ligne[0] for ligne in lu["vignettes"][0]["lignes"]] == ["Lyon", APOSTROPHE]
    assert reponse.json() == p.file(demandee)
    assert lu == t.lire({"Ville": ["Lyon", APOSTROPHE], "Période": "3_mois"}, "Objectifs")
    assert p.photo() == avant


def test_un_filtre_marche_pendant_que_la_reponse_de_l_agent_s_ecrit(
    p: Projet112, client: TestClient, faux_modele: Any
) -> None:
    # Bug attrapé : le tableau dépend de `analyses/`, que le tour est en train de réécrire ; ou la
    # lecture attend la fin du tour.
    t = p.creer()
    demandee = p.demande(
        "lire_tableau_de_bord", t.id, filtres=t.filtres({"Ville": ["Lyon"]}), version=1
    )
    attendue = p.file(demandee)
    assert attendue["ok"] is True
    pendant: list[Any] = []

    def tour() -> Iterator[AIMessage]:
        args = {"sql": PAR_PRODUIT, "id": "par-ville", "description": "CA par produit"}
        appel = {"name": "interroger", "args": args, "id": "c1", "type": "tool_call"}
        yield AIMessage(content="", tool_calls=[appel])
        pendant.append(client.post(LECTURE, json=demandee, headers=ORIGINE).json())
        yield AIMessage(content="Voici.")

    build_agent(faux_modele(tour()), InMemorySaver(), racine=p.racine).invoke(
        {"messages": [HumanMessage(content="Et par produit ?")], "projet": p.id},  # type: ignore[arg-type]
        {"configurable": {"thread_id": "fil-112"}},
    )

    assert pendant == [attendue]


def test_une_longue_selection_passe_par_la_route(p: Projet112, client: TestClient) -> None:
    # Bug attrapé : le corps borné à 4 Ko comme une clé : au-delà de deux cents villes cochées, le
    # filtre attend la file. Et la borne de 64 Ko, elle, tient.
    t = p.creer()

    def poster(nombre: int) -> Any:
        villes = ["Lyon", *(f"Ville absente {n:05}" for n in range(nombre))]
        demandee = p.demande("lire_tableau_de_bord", t.id, filtres=t.filtres({"Ville": villes}))
        return client.post(LECTURE, json=demandee, headers=ORIGINE)

    longue = poster(900)
    assert longue.status_code == 200, longue.text
    ville = filtre(longue.json()["resultat"]["tableau_de_bord"], "Ville")
    assert (ville["valeurs"], ville["retirees"]) == (["Lyon"], 900)
    assert poster(4000).status_code == 422


def test_un_geste_range_le_tableau_hors_de_la_file_sans_toucher_a_ses_versions(
    p: Projet112, client: TestClient
) -> None:
    # Bug attrapé : l'action absente de `GESTES`, un champ qui efface les autres, ou renommer qui
    # crée une version pendant qu'un tour écrit la sienne.
    t, voisin = p.creer(), p.creer(une_vignette("stock", "Stock"))
    definitions, contenu = p.versions_ecrites(), t.lire()["vignettes"]
    champs = {"titre": "Ventes du réseau", "epingle": True, "archive": True, "ordre": "a5"}

    for champ, valeur in champs.items():
        demandee = p.demande("etat_tableau_de_bord", t.id, **{champ: valeur})
        rendu = client.post(GESTE, json=demandee, headers=ORIGINE)
        assert (rendu.status_code, rendu.json()["ok"]) == (200, True), champ

    fiches = {f["tableau"]: f for f in p.lister()}
    assert {champ: fiches[t.id][champ] for champ in champs} == champs
    assert not fiches[voisin.id]["epingle"] and not fiches[voisin.id]["archive"]
    assert (t.lire()["titre"], t.lire()["vignettes"]) == ("Ventes du réseau", contenu)
    assert p.versions_ecrites() == definitions
    vide = client.post(
        GESTE, json=p.demande("etat_tableau_de_bord", t.id, titre="  "), headers=ORIGINE
    )
    assert vide.json()["ok"] is False
    assert t.lire()["titre"] == "Ventes du réseau"


def deux_versions(p: Projet112) -> tuple[Tableau, dict[str, dict[str, Any]]]:
    """Un tableau à deux versions, et de quoi appeler chaque action qui écrit une définition."""
    t = p.creer({**STANDARD, "onglets": [{**ENSEMBLE, "grille": "equilibree"}]})
    garde = {**onglet("Vue d'ensemble", t.garder("CA par ville")), "grille": "equilibree"}
    t.modifier(demande(garde))
    return t, {
        "grille_tableau_de_bord": {"onglet": t.lire()["onglet"], "grille": "deux_colonnes"},
        "retablir_tableau_de_bord": {"version": 1},
        "supprimer_tableau_de_bord": {},
    }


@pytest.mark.parametrize(
    "action",
    ["retablir_tableau_de_bord", "grille_tableau_de_bord", "supprimer_tableau_de_bord"],
)
def test_ce_qui_ecrit_une_definition_passe_par_la_file(
    p: Projet112, client: TestClient, action: str
) -> None:
    # Bug attrapé : la grille changée hors de la file pendant que l'agent modifie le même tableau :
    # deux versions 3, dont une perdue.
    t, ecritures = deux_versions(p)
    demandee = p.demande(action, t.id, **ecritures[action])
    avant = p.photo()

    for route in (GESTE, LECTURE):
        assert client.post(route, json=demandee, headers=ORIGINE).status_code == 422
    assert p.photo() == avant

    assert p.file(demandee)["ok"] is True
    assert len(p.versions_ecrites()) == (0 if action == "supprimer_tableau_de_bord" else 3)


def test_supprimer_range_le_tableau_dans_la_corbeille(p: Projet112) -> None:
    # Bug attrapé : le tableau effacé pour de bon, ses anciennes versions perdues, ou un voisin emporté.
    t, autre = p.creer(), p.creer(une_vignette("stock", "Stock"))
    t.modifier(demande(onglet("Vue d'ensemble", t.garder("CA par ville"))))
    textes = {v for chemin, v in p.versions_ecrites().items() if chemin.startswith(f"{t.id}/")}
    intact = autre.lire()

    p.moteur.supprimer(p.racine, p.id, t.id)

    assert [f["tableau"] for f in p.lister()] == [autre.id]
    corbeille = p.racine / "corbeille"
    assert {f.read_text("utf-8") for f in corbeille.rglob("v*.json")} == textes
    with pytest.raises(projets.ErreurProjet):
        t.lire()
    assert autre.lire() == intact


def test_la_liste_des_tableaux_est_aussi_dans_l_ouverture_du_projet(p: Projet112) -> None:
    # Bug attrapé : la barre du projet lit une autre fiche que `lister`, ou la première version.
    t = p.creer()
    t.modifier({**STANDARD, "titre": "Ventes du réseau"})

    (fiche,) = p.lister()

    assert set(fiche) == {
        *("tableau", "titre", "version", "modifie_le"),
        *("epingle", "archive", "ordre"),
    }
    assert (fiche["tableau"], fiche["titre"], fiche["version"]) == (t.id, "Ventes du réseau", 2)
    ouvert = p.file({"action": "ouvrir", "projet": p.id})["resultat"]
    assert ouvert["tableaux_de_bord"] == [fiche]
    versions = p.file(p.demande("versions_tableau_de_bord", t.id))["resultat"]
    assert sorted(versions, key=lambda v: v["version"]) == t.versions()
    assert all(set(v) == {"version", "titre", "cree_le", "origine"} for v in versions)


@pytest.mark.parametrize(
    "piege",
    [
        pytest.param("../tableaux-de-bord/{id}", id="remonte"),
        pytest.param("{dossier}/tableaux-de-bord/{id}", id="absolu"),
        pytest.param("inconnu", id="inconnu"),
    ],
)
def test_un_id_piege_est_refuse_sans_montrer_un_chemin_du_poste(p: Projet112, piege: str) -> None:
    # Bug attrapé : l'id collé à un chemin sans contrôle (les deux premiers mènent à un vrai
    # tableau), ou une erreur du système rendue telle quelle.
    t, ecritures = deux_versions(p)
    actions: dict[str, dict[str, Any]] = {
        "lire_tableau_de_bord": {},
        "versions_tableau_de_bord": {},
        "etat_tableau_de_bord": {"epingle": True},
        **ecritures,
    }
    avant = p.photo()

    for action, arguments in actions.items():
        faux = piege.format(id=t.id, dossier=p.dossier)
        sortie = p.file(p.demande(action, faux, **arguments))
        assert sortie["ok"] is False, action
        assert sortie["erreur"] != ERREUR_GENERIQUE, action
        assert not any(
            str(chemin) in sortie["erreur"]
            for chemin in (p.racine, p.racine.resolve(), Path.home())
        )
    assert p.photo() == avant
    for action, arguments in actions.items():
        assert p.file(p.demande(action, t.id, **arguments))["ok"] is True, action
