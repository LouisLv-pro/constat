"""Spec 84 : exemple riche « Orvane » (marque complète, neuf sources liées, plus d'un million de
lignes), par l'interface publique : l'action `creer_exemple_riche` du graphe `projet`, puis les
fonctions de lecture de `constat.projets`, `contrats`, `relations`, `metriques` et `marque`.

Sans modèle ni réseau. Une création génère environ 1,6 million de lignes (cible : moins de
30 secondes) : elle est faite deux fois, une seule fois pour tout le module, dans la même racine
(fixture `riche`). Les tests qui la lisent ne la modifient pas. Tant que l'action manque, ils
sortent en erreur de mise en place (ERROR), pas en échec (FAILED).

Formes fixées par ces tests (la spec ne les nomme pas) :
- les sources déposées s'appellent comme dans le tableau de la spec (`magasins.csv`,
  `clients.parquet`...) et passent par `constat.projets.ajouter_source` (attribut du module,
  appelé par son nom qualifié ou depuis `projets.py`), qui est espionné ;
- la colonne d'adresse de `clients` s'appelle `email` (nommée par la spec) ;
- « chaque clé étrangère trouve sa ligne, hors défauts plantés » : au plus `MAX_ORPHELINS` valeurs
  sans ligne par relation (une poignée de défauts plantés), pour des centaines de milliers de clés.
"""

import fcntl
import json
import math
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pytest
from langchain_core.messages import BaseMessage, SystemMessage

from constat import config, contrats, marque, metriques, projets, relations
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.middleware import contexte_projet
from constat.projets import ErreurProjet

NOM = "Exemple : Orvane"
ACTION = {"action": "creer_exemple_riche"}

# Le tableau de la spec : table, fichier déposé, lignes (ordre de grandeur).
TABLEAU: dict[str, tuple[str, int]] = {
    "magasins": ("magasins.csv", 60),
    "fournisseurs": ("fournisseurs.csv", 80),
    "produits": ("produits.csv", 1_200),
    "clients": ("clients.parquet", 80_000),
    "commandes": ("commandes.parquet", 400_000),
    "lignes_commande": ("lignes_commande.parquet", 1_000_000),
    "retours": ("retours.parquet", 40_000),
    "campagnes": ("campagnes.csv", 150),
    "objectifs": ("objectifs.csv", 2_160),
}
TABLES = set(TABLEAU)
# Les liens entre tables que le tableau décrit (table de la clé étrangère, table visée).
LIAISONS = {
    ("commandes", "clients"),
    ("commandes", "magasins"),
    ("lignes_commande", "commandes"),
    ("lignes_commande", "produits"),
    ("produits", "fournisseurs"),
    ("retours", "lignes_commande"),
    ("objectifs", "magasins"),
}
# Métriques nommées de la spec, reconnues par leur libellé (minuscules, sans accents).
METRIQUES_ATTENDUES = {
    "chiffre d'affaires": "chiffre d",
    "marge": "marge",
    "panier moyen": "panier moyen",
    "taux de retour": "taux de retour",
    "atteinte de l'objectif": "objectif",
}
MAX_ORPHELINS = 20
RE_COURRIEL_FICTIF = r"client[0-9]+@exemple\.test"
RE_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
ELEMENTS_DESSIN = {"path", "circle", "ellipse", "rect", "polygon", "polyline", "line", "text", "g"}
# Les décisions Jev coupées par l'autouse `sans_batteries_jev` du conftest : la fixture de module
# tourne avant les fixtures autouse de fonction, elle les coupe elle-même.
DECISIONS_JEV = (
    "nature",
    "memoire",
    "skill",
    "sensible",
    "role",
    "additivite",
    "composition",
    "gabarit",
    "composition_demandee",
    "repetition_demandee",
)


# --- Outils -------------------------------------------------------------------------------------


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFKD", texte.lower().replace(chr(0x2019), "'"))
    return "".join(c for c in decompose if not unicodedata.combining(c))


def dossier_projet(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def fichier_source(racine: Path, id_projet: str, table: str) -> Path:
    """Le fichier stocké d'une source : un CSV, même pour un `.parquet` déposé (spec 21)."""
    chemin = dossier_projet(racine, id_projet) / "sources" / f"{table}.csv"
    assert chemin.is_file(), f"source {table} absente : {chemin}"
    return chemin


def lire_csv(chemin: Path) -> str:
    return f"read_csv_auto('{chemin.as_posix()}', header = true, all_varchar = true)"


def empreinte_contenu(chemin: Path) -> tuple[int, int]:
    """(lignes, somme des empreintes de ligne) : égale pour deux fichiers de même contenu, dans
    n'importe quel ordre ; une ligne de plus, de moins ou changée la fait varier."""
    with duckdb.connect() as con:
        ligne = con.execute(
            f"SELECT count(*), coalesce(sum(hash(t)::HUGEINT), 0) FROM {lire_csv(chemin)} t"
        ).fetchone()
    assert ligne is not None
    return int(ligne[0]), int(ligne[1])


def separer(reference: str) -> tuple[str, str]:
    table, _, colonne = reference.partition(".")
    assert table and colonne, reference
    return table, colonne


def textes_vus(appel: list[BaseMessage]) -> list[str]:
    return [str(m.content) for m in appel if not isinstance(m, SystemMessage)]


@dataclass
class Riche:
    """Deux créations de l'exemple riche dans la même racine, et les dépôts espionnés."""

    racine: Path
    premier: dict[str, Any]
    second: dict[str, Any]
    depots: list[tuple[str, str, int]] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.premier["id"]

    def ouvert(self) -> dict[str, Any]:
        return projets.ouvrir_projet(self.racine, self.id)

    def profils(self, id_projet: str | None = None) -> dict[str, dict[str, Any]]:
        ouvert = projets.ouvrir_projet(self.racine, id_projet or self.id)
        return {s["table"]: s for s in ouvert["sources"]}


def espionner_depots(
    mp: pytest.MonkeyPatch, depots: list[tuple[str, str, int]], casser_au: int | None = None
) -> None:
    """Enveloppe `projets.ajouter_source` : note (projet, fichier, octets), puis dépose pour de vrai ;
    au dépôt numéro `casser_au` (à partir de 1), lève `ErreurProjet` à la place."""
    original = projets.ajouter_source

    def ajouter_source(
        racine: Path, id_projet: str, nom_fichier: str, contenu: bytes, feuille: str | None = None
    ) -> dict:
        depots.append((id_projet, nom_fichier, len(contenu)))
        if casser_au is not None and len(depots) == casser_au:
            raise ErreurProjet("boum dépôt 84")
        return original(racine, id_projet, nom_fichier, contenu, feuille)

    mp.setattr(projets, "ajouter_source", ajouter_source)


def sans_modele_ni_jev(mp: pytest.MonkeyPatch) -> None:
    def interdit(*args: object, **kwargs: object) -> None:
        raise AssertionError("la création de l'exemple riche n'appelle aucun modèle")

    mp.setattr("langchain.chat_models.init_chat_model", interdit)
    mp.setattr(config, "POINT_DE_CACHE", "non", raising=False)
    for decision in DECISIONS_JEV:
        mp.setattr(config, f"JEV_{decision.upper()}", "coupe", raising=False)


def creer_deux_fois(racine: Path) -> Riche:
    depots: list[tuple[str, str, int]] = []
    with pytest.MonkeyPatch.context() as mp:
        sans_modele_ni_jev(mp)
        espionner_depots(mp, depots)
        graphe = build_graphe_projet(racine)
        premier = reussite(graphe.invoke(dict(ACTION)))
        second = reussite(graphe.invoke(dict(ACTION)))
    return Riche(racine, premier, second, depots)


@pytest.fixture(scope="module")
def riche(tmp_path_factory: pytest.TempPathFactory, worker_id: str) -> Riche:
    """Les deux créations, faites une seule fois pour toute la session : sous pytest-xdist
    (`-n 4` par défaut), le premier processus crée sous verrou, les autres relisent."""
    base = tmp_path_factory.getbasetemp()
    if worker_id != "master":
        base = base.parent  # dossier commun aux processus de la même session
    dossier = base / "spec-84"
    dossier.mkdir(exist_ok=True)
    with (base / "spec-84.verrou").open("w") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        fiche = dossier / "riche.json"
        if fiche.is_file():
            lu = json.loads(fiche.read_text("utf-8"))
            depots = [(i, n, o) for i, n, o in lu["depots"]]
            return Riche(dossier / "donnees", lu["premier"], lu["second"], depots)
        cree = creer_deux_fois(dossier / "donnees")
        fiche.write_text(
            json.dumps({"premier": cree.premier, "second": cree.second, "depots": cree.depots}),
            "utf-8",
        )
        return cree


# --- Le projet et ses neuf sources --------------------------------------------------------------


def test_creer_exemple_riche_cree_exemple_orvane_marque_exemple_avec_les_neuf_sources(riche):
    # Bug attrapé : nom différent de la spec, pastille « exemple » oubliée, source manquante ou
    # en trop (une table oubliée par le générateur, un fichier temporaire déposé).
    ouvert = riche.ouvert()

    assert riche.premier["nom"] == NOM
    assert ouvert["nom"] == NOM
    assert {s["table"] for s in ouvert["sources"]} == TABLES
    assert len(ouvert["sources"]) == 9
    par_id = {f["id"]: f for f in projets.lister_projets(riche.racine)}
    assert par_id[riche.id].get("exemple") is True


def test_chaque_source_est_deposee_par_ajouter_source_sous_max_source_mo(riche):
    # Bug attrapé : un fichier trop gros (lignes_commande en CSV, plus de 20 Mo) déposé en relevant
    # la limite ou en écrivant directement dans `sources/` sans passer par le dépôt de l'utilisateur.
    depots = [(nom, octets) for id_, nom, octets in riche.depots if id_ == riche.id]
    limite = config.MAX_SOURCE_MO * 1024 * 1024

    assert sorted(nom for nom, _ in depots) == sorted(f for f, _ in TABLEAU.values())
    for nom, octets in depots:
        assert 0 < octets <= limite, (nom, octets, limite)
    profils = riche.profils()
    for table, (fichier, _) in TABLEAU.items():
        if fichier.endswith(".parquet"):
            assert profils[table].get("origine", {}).get("format") == "parquet", table


def test_un_second_exemple_riche_prend_le_suffixe_sans_toucher_au_premier(riche):
    # Bug attrapé : la seconde création écrase la première ou garde le même nom.
    assert riche.second["nom"] == f"{NOM} 2"
    assert riche.second["id"] != riche.id
    assert {s["table"] for s in riche.ouvert()["sources"]} == TABLES


def test_deux_creations_donnent_des_donnees_identiques(riche):
    # Bug attrapé : graine oubliée ou horloge lue (date du jour) : deux créations divergent, une
    # analyse refaite sur un autre exemple ne retrouve pas les mêmes chiffres.
    for table in sorted(TABLES):
        premiere = empreinte_contenu(fichier_source(riche.racine, riche.id, table))
        seconde = empreinte_contenu(fichier_source(riche.racine, riche.second["id"], table))
        assert premiere == seconde, table


def test_les_lignes_suivent_les_ordres_de_grandeur_du_tableau(riche):
    # Bug attrapé : générateur tronqué (une table à 1 000 lignes au lieu d'un million), ou
    # multiplié (jointure qui duplique), ou bouton « plus d'un million de lignes » mensonger.
    profils = riche.profils()

    for table, (_, attendu) in TABLEAU.items():
        lignes = profils[table]["lignes"]
        assert 0.5 * attendu <= lignes <= 1.5 * attendu, (table, lignes, attendu)
    assert sum(p["lignes"] for p in profils.values()) > 1_000_000


def test_le_projet_porte_contrats_confirmes_glossaire_et_evenements(riche):
    # Section « Le projet » de la spec. Bug attrapé : contrats laissés à confirmer (pastilles
    # partout à l'ouverture), glossaire ou événements plantés (campagnes, hausse de prix,
    # rupture, ouvertures) oubliés.
    ouvert = riche.ouvert()

    assert set(ouvert["contrats"]) == TABLES
    for table, entree in ouvert["contrats"].items():
        for colonne in entree["contrat"]["colonnes"]:
            assert str(colonne.get("description", "")).strip(), (table, colonne["nom"])
            assert colonne["origines"], (table, colonne["nom"])
            assert set(colonne["origines"].values()) == {"utilisateur"}, (table, colonne["nom"])
    assert len(ouvert["termes"]) >= 1
    assert all(t["terme"].strip() and t["definition"].strip() for t in ouvert["termes"])
    assert len(ouvert["evenements"]) >= 4
    assert all(e["debut"] and e["titre"] for e in ouvert["evenements"])


# --- Relations ----------------------------------------------------------------------------------


def test_toutes_les_relations_sont_confirmees_et_relient_les_tables_du_tableau(riche):
    # Bug attrapé : relations laissées « proposées » (l'agent ne joint pas sans confirmation), ou
    # un lien oublié (retours sans ligne de commande, objectifs sans magasin).
    liste = relations.lire_relations(riche.racine, riche.id)

    assert liste, "aucune relation"
    assert [r for r in liste if r["statut"] != "confirmee"] == []
    paires = {(separer(r["de"])[0], separer(r["vers"])[0]) for r in liste}
    assert paires >= LIAISONS, LIAISONS - paires


def test_chaque_cle_etrangere_trouve_sa_ligne(riche):
    # Bug attrapé : identifiants tirés au hasard hors de la table visée (client 80 001, produit
    # inexistant) : la jointure perd des lignes et le chiffre d'affaires par région est faux.
    liste = [
        r for r in relations.lire_relations(riche.racine, riche.id) if r["statut"] == "confirmee"
    ]
    assert liste

    with duckdb.connect() as con:
        for relation in liste:
            table_de, colonne_de = separer(relation["de"])
            table_vers, colonne_vers = separer(relation["vers"])
            de = lire_csv(fichier_source(riche.racine, riche.id, table_de))
            vers = lire_csv(fichier_source(riche.racine, riche.id, table_vers))
            ligne = con.execute(
                f"""
                SELECT count(*) FROM {de} d
                WHERE nullif(trim(d."{colonne_de}"), '') IS NOT NULL
                  AND trim(d."{colonne_de}") NOT IN (
                    SELECT trim(v."{colonne_vers}") FROM {vers} v
                    WHERE v."{colonne_vers}" IS NOT NULL
                  )
                """
            ).fetchone()
            assert ligne is not None
            assert ligne[0] <= MAX_ORPHELINS, (relation, ligne[0])


# --- Marque -------------------------------------------------------------------------------------


def test_la_marque_orvane_a_tous_ses_champs(riche):
    # Bug attrapé : marque minimale (primaire seule, sans accent ni polices), mode sombre au lieu
    # de clair, ou palette de séries retombée sur la palette neutre.
    m = riche.ouvert()["marque"]

    assert isinstance(m, dict)
    assert m["name"] == "Orvane"
    assert m["isDark"] is False
    for role in ("primary", "accent", "text", "background"):
        assert RE_HEX.fullmatch(str(m["colors"].get(role, ""))), (role, m["colors"])
    for role in ("heading", "body"):
        assert marque.nom_de_police_valide(m["fonts"].get(role)), (role, m["fonts"])
    series = m["series"]
    assert len(series) == 5 and len(set(series)) == 5, series
    assert all(RE_HEX.fullmatch(s) for s in series), series
    assert series != list(marque.PALETTE_NEUTRE)


def test_le_logo_est_un_svg_valide_sous_max_logo_ko(riche):
    # Bug attrapé : logo absent ou non relié à la marque (`logo.light`), trop gros, SVG mal formé ou
    # vide (aucun dessin), ou refusé par le contrôle de la marque (contenu actif).
    dossier = dossier_projet(riche.racine, riche.id) / "marque"
    ecrite = json.loads((dossier / "marque.json").read_text("utf-8"))
    logo = dossier / "logo.svg"

    assert logo.is_file()
    assert (dossier / ecrite["logo"]["light"]).resolve() == logo.resolve()
    contenu = logo.read_bytes()
    assert 0 < len(contenu) <= config.MAX_LOGO_KO * 1024
    # Fichier écrit par l'app elle-même, sous la limite de taille : le parseur standard suffit.
    racine_svg = ET.fromstring(contenu)
    assert racine_svg.tag.rsplit("}", 1)[-1] == "svg"
    noms = {e.tag.rsplit("}", 1)[-1] for e in racine_svg.iter()}
    assert noms & ELEMENTS_DESSIN, noms
    assert "script" not in noms
    marque.controler(ecrite, dossier)  # lève `ErreurProjet` sur un refus


# --- Colonne sensible ---------------------------------------------------------------------------


def test_email_est_sensible_dans_le_contrat_et_reste_fictif(riche):
    # Bug attrapé : `email` non marqué sensible (il partirait au modèle), ou adresses qui
    # ressemblent à de vraies adresses au lieu du domaine réservé `exemple.test`.
    contrat = contrats.lire_contrat(riche.racine, riche.id, "clients")
    (email,) = [c for c in contrat["colonnes"] if c["nom"] == "email"]

    assert email["sensible"] is True
    source = lire_csv(fichier_source(riche.racine, riche.id, "clients"))
    with duckdb.connect() as con:
        ligne = con.execute(
            f"SELECT count(*), count(*) FILTER (WHERE NOT regexp_full_match(email, ?)) "
            f"FROM {source} WHERE email IS NOT NULL",
            [RE_COURRIEL_FICTIF],
        ).fetchone()
    assert ligne is not None
    assert ligne[0] > 0
    assert ligne[1] == 0


def test_aucune_adresse_ne_sort_dans_le_contexte_rendu_au_modele(riche):
    # Bug attrapé : les exemples de valeurs du profil de `clients` (ou une étendue min/max)
    # citent une adresse dans la tête du contexte.
    bloc = contexte_projet(riche.racine, riche.id)

    assert "email" in bloc  # la colonne est décrite, ses valeurs non
    assert "@exemple.test" not in bloc
    assert re.search(RE_COURRIEL_FICTIF, bloc) is None


def test_un_tour_de_l_agent_ne_montre_aucune_adresse_au_modele(riche, faux_modele):
    # Bug attrapé : une adresse atteint le modèle par la queue du tour (profil, qualité,
    # suggestions) alors que la tête est propre.
    modele = faux_modele("D'accord.")

    build_agent(modele, racine=riche.racine).invoke(
        {"messages": [{"role": "user", "content": "Que contient ce projet ?"}], "projet": riche.id}
    )

    assert modele.appels == 1
    vus = "\n".join(t for appel in modele.recus for t in textes_vus(appel))
    assert "clients" in vus  # le projet a bien été montré
    assert "@exemple.test" not in vus


# --- Métriques nommées --------------------------------------------------------------------------


def test_chaque_metrique_nommee_est_valide_et_s_execute(riche):
    # Bug attrapé : métrique écrite sur une colonne qui n'existe pas (jugée cassée), sur la
    # mauvaise table, ou dont l'agrégat ne rend rien ; une des cinq métriques de la spec oubliée.
    lues = metriques.lire(riche.racine, riche.id)

    libelles = [sans_accents(m["libelle"]) for m in lues]
    for nom, motif in METRIQUES_ATTENDUES.items():
        assert any(motif in libelle for libelle in libelles), (nom, libelles)
    for m in lues:
        assert m["etat"] == "valide", m
        valeur = metriques.tester(riche.racine, riche.id, m["id"])["valeur"]
        assert isinstance(valeur, int | float) and not isinstance(valeur, bool), (m["id"], valeur)
        assert math.isfinite(valeur), (m["id"], valeur)


# --- Échec en cours de création -----------------------------------------------------------------


def test_un_echec_en_cours_de_creation_retire_le_projet_et_lui_seul(tmp_path, monkeypatch):
    # Bug attrapé : projet « Exemple : Orvane 2 » laissé à moitié rempli (trois sources, sans
    # relations) quand un dépôt échoue, ou nettoyage qui retire le projet homonyme de
    # l'utilisateur au lieu de celui en cours de création.
    racine = tmp_path / "donnees"
    homonyme = projets.creer_projet(racine, NOM)
    depots: list[tuple[str, str, int]] = []
    sans_modele_ni_jev(monkeypatch)
    espionner_depots(monkeypatch, depots, casser_au=4)

    sortie = build_graphe_projet(racine).invoke(dict(ACTION))

    assert len(depots) == 4  # l'échec est bien survenu au milieu des dépôts
    assert sortie["ok"] is False, sortie
    assert isinstance(sortie["erreur"], str) and sortie["erreur"]
    assert [f["id"] for f in projets.lister_projets(racine)] == [homonyme["id"]]
    assert sorted(p.name for p in (racine / "projets").iterdir()) == [homonyme["id"]]
    assert projets.ouvrir_projet(racine, homonyme["id"])["nom"] == NOM
