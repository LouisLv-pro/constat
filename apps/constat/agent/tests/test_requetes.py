"""`constat.requetes` : l'outil `interroger` (spec 02, verrou SQL), le masquage d'une colonne
sensible (spec 08, aperçu, erreurs, `requetes.masquage` et `lire_analyse` de la spec 29), l'arbre
de la requête (spec 22), le refus d'un résultat vide (spec 24), le journal (spec 32).

Groupe de garde : les anciens tests sont repris tels quels (mêmes entrées, mêmes assertions),
regroupés par origine, chacun avec ses données. Seuls des cas paramétrés aux chemins identiques
dans `requetes.py` ont été retirés (voir la table de correspondance). Des propriétés Hypothesis
sur `requetes.Masquage` s'y ajoutent.
"""

import calendar
import copy
import csv
import importlib
import io
import json
import shutil
import stat
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest
from hypothesis import given
from hypothesis import strategies as st
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, contrats, projets, relations, requetes, supports
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.middleware import contexte_projet
from constat.projets import ErreurProjet
from constat.requetes import Resultat, interroger
from constat.supports import DemandeSupport

MASQUE = "•••"
LIGNE_MASQUE = "Valeurs masquées (colonne sensible). Agrège plutôt : count, sum, avg."


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


# --- Spec 02 : verrou SQL de `interroger` (ancien test_requetes.py) ----------------------------
# Projet `projet` de conftest.py (source `ventes` : ville, mois, ca ; Paris 420, Lyon 310,
# Lille 180).

PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville"


def lire_csv(chemin):
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


def fichiers_analyses(projet):
    return sorted(p.name for p in projet.analyses.glob("*")) if projet.analyses.exists() else []


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO ventes VALUES ('Nice', '2026-04', 999)",
        "SET threads = 1",
        "CREATE TABLE t AS SELECT * FROM ventes",
        "DELETE FROM ventes",
        "SELECT 1 AS a; SELECT 2 AS b",
        "SELECT 1 AS a; DROP TABLE ventes",
        "",
        "   ",
        ";",
    ],
)
def test_une_instruction_autre_qu_un_seul_select_est_refusee(projet, sql):
    source_avant = projet.source().read_bytes()

    resultat = interroger(projet.racine, projet.id, sql, "refus", "refus")

    assert resultat.ok is False
    assert resultat.texte.strip() != ""
    assert fichiers_analyses(projet) == []
    assert projet.source().read_bytes() == source_avant


def test_copy_to_est_refuse_sans_ecrire_le_fichier(projet, tmp_path):
    cible = tmp_path / "fuite.csv"

    resultat = interroger(
        projet.racine, projet.id, f"COPY ventes TO '{cible}'", "fuite", "copie des ventes"
    )

    assert resultat.ok is False
    assert not cible.exists()
    assert fichiers_analyses(projet) == []


def test_attach_est_refuse_sans_creer_de_base(projet, tmp_path):
    cible = tmp_path / "autre.duckdb"

    resultat = interroger(projet.racine, projet.id, f"ATTACH '{cible}' AS autre", "base", "base")

    assert resultat.ok is False
    assert not cible.exists()
    assert fichiers_analyses(projet) == []


def test_lire_un_fichier_du_poste_est_refuse(projet):
    resultat = interroger(
        projet.racine, projet.id, "SELECT * FROM read_csv('/etc/hosts')", "hosts", "fichier"
    )

    assert resultat.ok is False
    assert fichiers_analyses(projet) == []


def test_lire_un_fichier_hors_des_sources_ne_divulgue_rien(projet, tmp_path):
    secret = tmp_path / "secret.csv"
    secret.write_text("cle\nmot-de-passe-xq7\n", encoding="utf-8")

    resultat = interroger(
        projet.racine, projet.id, f"SELECT * FROM read_csv('{secret}')", "secret", "fichier"
    )

    assert resultat.ok is False
    assert "mot-de-passe-xq7" not in resultat.texte


def test_l_acces_externe_de_la_connexion_est_coupe(projet):
    sql = "SELECT current_setting('enable_external_access') AS acces"
    resultat = interroger(projet.racine, projet.id, sql, "reglage", "réglage de la connexion")

    assert resultat.ok is True
    lignes = lire_csv(projet.analyses / "reglage.csv")
    assert [cellule.lower() for ligne in lignes for cellule in ligne] == ["acces", "false"]


def test_un_resultat_de_201_lignes_est_refuse_sans_fichier(projet):
    resultat = interroger(projet.racine, projet.id, "SELECT range FROM range(201)", "trop", "trop")

    assert resultat.ok is False
    assert "agrège ou filtre" in resultat.texte.lower()
    assert fichiers_analyses(projet) == []


def test_un_resultat_vide_est_refuse_sans_fichier(projet):
    resultat = interroger(
        projet.racine, projet.id, "SELECT * FROM ventes WHERE ca < 0", "vide", "aucune vente"
    )

    assert resultat.ok is False
    assert fichiers_analyses(projet) == []


def test_une_erreur_sql_revient_en_message_sans_exception(projet):
    resultat = interroger(
        projet.racine, projet.id, "SELECT colonne_inconnue FROM ventes", "erreur", "erreur"
    )

    assert resultat.ok is False
    assert "colonne_inconnue" in resultat.texte
    assert fichiers_analyses(projet) == []


def test_un_message_d_erreur_sql_tres_long_est_coupe(projet):
    nom = "c" * 2000
    resultat = interroger(projet.racine, projet.id, f"SELECT {nom} FROM ventes", "erreur", "erreur")

    assert resultat.ok is False
    assert nom not in resultat.texte
    assert len(resultat.texte) < 1000


# Cas gardés : un chemin (`../x`), un caractère hors du kebab-case après un début valide
# (`ventes_ville`) et la borne de longueur (61) : ces deux derniers échouent si `fullmatch`
# devient `match`. `/tmp/x`, `Ventes` et `""` échouent au premier caractère, comme `../x`.
@pytest.mark.parametrize("id_analyse", ["../x", "ventes_ville", "a" * 61])
def test_un_id_d_analyse_invalide_est_refuse(projet, id_analyse):
    resultat = interroger(projet.racine, projet.id, PAR_VILLE, id_analyse, "CA par ville")

    assert resultat.ok is False
    assert fichiers_analyses(projet) == []
    assert not (projet.dossier / "x.csv").exists()


@pytest.mark.parametrize("id_projet", ["../x", "inconnu"])
def test_un_projet_invalide_ou_inconnu_est_refuse(projet, id_projet):
    resultat = interroger(projet.racine, id_projet, PAR_VILLE, "ventes-par-ville", "CA par ville")

    assert resultat.ok is False
    assert list(projet.racine.rglob("ventes-par-ville.*")) == []


def test_une_requete_plus_longue_que_le_delai_est_interrompue(projet):
    debut = time.monotonic()

    resultat = interroger(
        projet.racine,
        projet.id,
        "SELECT count(*) AS n FROM range(100000000000)",
        "lente",
        "requête lente",
        delai_s=0.3,
    )

    assert time.monotonic() - debut < 5
    assert resultat.ok is False
    assert "délai" in resultat.texte.lower()
    assert fichiers_analyses(projet) == []


# --- Spec 07 : aperçu large et chemins dans les erreurs (test_durcissement) --------------------


def ecrire_csv(chemin: Path, lignes: list[dict[str, Any]]) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.DictWriter(f, fieldnames=list(lignes[0]))
        ecrivain.writeheader()
        ecrivain.writerows(lignes)


def ecrire_source_texte(dossier_projet: Path, table: str, lignes: list[dict[str, Any]]) -> None:
    """Source dont toutes les colonnes sont du texte, avec son profil (format de la spec 01)."""
    ecrire_csv(dossier_projet / "sources" / f"{table}.csv", lignes)
    colonnes = [
        {
            "nom": nom,
            "type": "texte",
            "manquants": 0,
            "distincts": len({str(ligne[nom]) for ligne in lignes}),
            "exemples": sorted({str(ligne[nom])[:40] for ligne in lignes})[:5],
        }
        for nom in lignes[0]
    ]
    profil = {
        "table": table,
        "fichier": f"{table}.csv",
        "lignes": len(lignes),
        "colonnes": colonnes,
    }
    (dossier_projet / "sources" / f"{table}.profil.json").write_text(
        json.dumps(profil, ensure_ascii=False), encoding="utf-8"
    )


def chemins_de(racine: Path) -> list[str]:
    return sorted({str(racine), str(racine.resolve())})


def sans_chemin(texte: str, racine: Path) -> bool:
    return all(chemin not in texte for chemin in chemins_de(racine))


NB_COLONNES_LARGES = 150


def colonne_large(i: int) -> str:
    return f"colonne_au_nom_assez_long_{i:03d}"


@pytest.fixture
def projet_large(projet):
    lignes = [
        {colonne_large(i): f"valeur-{i:03d}-ligne-{n}" for i in range(1, NB_COLONNES_LARGES + 1)}
        for n in range(5)
    ]
    ecrire_source_texte(projet.dossier, "large", lignes)
    return projet


@pytest.fixture
def source_illisible(projet):
    """Source sans droit de lecture : DuckDB lève une erreur qui cite le chemin du fichier."""
    chemin = projet.dossier / "sources" / f"{projet.table}.csv"
    chemin.chmod(0)
    yield projet
    chemin.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_un_select_etoile_tres_large_tient_dans_l_apercu_et_le_fichier_reste_complet(
    projet_large,
):
    p = projet_large

    resultat = interroger(p.racine, p.id, "SELECT * FROM large", "tout-large", "Tout")

    assert resultat.ok is True, resultat.texte
    assert len(resultat.texte) <= 4000
    assert "aperçu coupé" in resultat.texte
    with (p.analyses / "tout-large.csv").open(encoding="utf-8", newline="") as f:
        lignes = list(csv.reader(f))
    assert lignes[0] == [colonne_large(i) for i in range(1, NB_COLONNES_LARGES + 1)]
    assert len(lignes) == 1 + 5


def test_un_select_etoile_tres_large_ne_liste_les_colonnes_qu_une_fois(projet_large):
    p = projet_large

    resultat = interroger(p.racine, p.id, "SELECT * FROM large", "tout-large", "Tout")

    assert resultat.ok is True, resultat.texte
    assert resultat.texte.count(colonne_large(1)) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT colonne_inconnue FROM ventes",
        "SELECT * FROM table_inconnue",
        "SELECT * FROM read_csv('sources/ventes.csv')",
    ],
)
def test_une_erreur_sql_ne_contient_pas_le_chemin_de_la_racine(projet, sql):
    resultat = interroger(projet.racine, projet.id, sql, "erreur", "Erreur")

    assert resultat.ok is False
    assert sans_chemin(resultat.texte, projet.racine), resultat.texte


def test_une_source_illisible_ne_fait_pas_sortir_le_chemin_de_la_racine(source_illisible):
    p = source_illisible

    resultat = interroger(p.racine, p.id, f"SELECT count(*) AS n FROM {p.table}", "compte", "N")

    assert resultat.ok is False
    assert sans_chemin(resultat.texte, p.racine), resultat.texte


# --- Spec 22 : l'arbre de la requête (test_spec_22) --------------------------------------------


def lire_arbre(con: duckdb.DuckDBPyConnection, sql: str) -> dict | None:
    return importlib.import_module("constat.requetes").lire_arbre(con, sql)


def test_lire_arbre_rend_l_arbre_d_un_select():
    # Bug attrapé : `lire_arbre` rend le texte JSON brut, ou `None` pour une requête valide.
    arbre = lire_arbre(duckdb.connect(), "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville")

    assert isinstance(arbre, dict)
    assert "ventes" in json.dumps(arbre)


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT 1 AS a; SELECT 2 AS b", id="deux-instructions"),
        pytest.param("SELEC ville FROM ventes", id="illisible"),
        pytest.param("INSERT INTO ventes VALUES ('Nice', '2026-04', 1)", id="pas-un-select"),
        pytest.param("", id="vide"),
    ],
)
def test_lire_arbre_rend_none_quand_l_arbre_ne_se_lit_pas(sql):
    # Bug attrapé : une exception remonte, ou l'arbre de la première instruction seule est rendu.
    assert lire_arbre(duckdb.connect(), sql) is None


# --- Spec 08 : masquage par la requête (ancien test_masquage.py) -------------------------------
# Source `clients` (`email` et `salaire` sensibles) et `villes` sans colonne sensible.

MENTION_COUPE = "[… aperçu coupé"

EMAILS = (
    "zoe.marchal@exemple.fr",
    "leo.brunet@exemple.fr",
    "ines.garnier@exemple.fr",
    "hugo.lemaire@exemple.fr",
)
SALAIRES = ("48213", "51977", "39751", "44059")  # moyenne 46000, somme Quimper 100190
CSV_CLIENTS = (
    "email,ville,salaire,ca\n"
    f"{EMAILS[0]},Quimper,{SALAIRES[0]},10\n"
    f"{EMAILS[1]},Quimper,{SALAIRES[1]},20\n"
    f"{EMAILS[2]},Brest,{SALAIRES[2]},10\n"
    f"{EMAILS[3]},Brest,{SALAIRES[3]},20\n"
).encode()
CSV_VILLES = b"ville,region\nQuimper,Cornouaille\nBrest,Leon\n"

# Fragments d'une valeur sensible, entière ou transformée (casse, calcul, découpe) : comparés
# au texte mis en minuscules. Les quatre premiers chiffres d'un salaire attrapent `salaire + 1`.
FRAGMENTS = ("marchal", "brunet", "garnier", "lemaire", "@exemple", *(s[:4] for s in SALAIRES))


@pytest.fixture
def projet_sensible(racine: Path) -> str:
    """Projet `clients` (email, ville, salaire, ca) et `villes` (ville, region)."""
    id_projet = projets.creer_projet(racine, "Clients")["id"]
    projets.ajouter_source(racine, id_projet, "clients.csv", CSV_CLIENTS)
    projets.ajouter_source(racine, id_projet, "villes.csv", CSV_VILLES)
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    contrat_villes = contrats.lire_contrat(racine, id_projet, "villes")
    for colonne in contrat_villes["colonnes"]:
        colonne["sensible"] = False
    contrats.definir_contrat(racine, id_projet, "villes", contrat_villes)
    return id_projet


def lancer(racine: Path, id_projet: str, sql: str, id: str = "essai") -> Resultat:
    return interroger(racine, id_projet, sql, id, "Essai de masquage")


def apercu(texte: str) -> tuple[list[str], list[list[str]]]:
    """En-têtes et cellules du CSV de l'aperçu, sans la ligne de masque ni la mention de coupe."""
    assert "en CSV :\n" in texte, texte
    # Spec 28 : le bloc « À vérifier : » est sous l'aperçu ; ce n'est pas du CSV.
    corps = texte.split("en CSV :\n", 1)[1].split("\nÀ vérifier :")[0]
    lignes = [
        ligne
        for ligne in corps.split("\n")
        if ligne and ligne != LIGNE_MASQUE and not ligne.startswith(MENTION_COUPE)
    ]
    entetes, *cellules = list(csv.reader(io.StringIO("\n".join(lignes))))
    return entetes, cellules


def fragments_presents(texte: str) -> list[str]:
    bas = texte.lower()
    return [f for f in FRAGMENTS if f in bas]


def assert_entierement_masque(resultat: Resultat) -> None:
    assert resultat.ok, resultat.texte
    _, cellules = apercu(resultat.texte)
    assert cellules, resultat.texte
    valeurs = [c for ligne in cellules for c in ligne]
    assert valeurs == [MASQUE] * len(valeurs), resultat.texte
    assert fragments_presents(resultat.texte) == [], resultat.texte
    # Spec 28 : la ligne de masquage garde sa place sous l'aperçu ; les avertissements viennent après.
    assert resultat.texte.split("\nÀ vérifier :")[0].rstrip().endswith(LIGNE_MASQUE)


def assert_lisible(resultat: Resultat, attendu: list[list[str]]) -> None:
    assert resultat.ok, resultat.texte
    assert MASQUE not in resultat.texte
    assert LIGNE_MASQUE not in resultat.texte
    _, cellules = apercu(resultat.texte)
    assert sorted(cellules) == sorted(attendu), resultat.texte


# Les cas `alias_de_sous_requete`, `alias_reutilise`, `cte_renommee`, `sous_requete_renommee`,
# `table_renommee`, `columns`, `position`, `union` et `fenetre` relèvent du groupe `controles`.
# `unnest_split` retiré : mêmes chemins que `concatenation` (fonction qui calcule sur `email`).
VERROUILLEES = {
    "upper": "SELECT upper(email) AS e FROM clients",
    "addition": "SELECT salaire + 1 AS s FROM clients",
    "concatenation": "SELECT email || '!' AS e FROM clients",
    "string_agg": "SELECT string_agg(email, ',') AS e FROM clients",
    "substr": "SELECT substr(email, 1, 11) AS e FROM clients",
    "division_puis_cast": "SELECT CAST(salaire / 1000 AS VARCHAR) AS s FROM clients",
    "cast_decimal": "SELECT CAST(salaire AS DECIMAL(10, 2)) AS s FROM clients",
    "case_seuil": (
        "SELECT ville, CASE WHEN salaire > 45000 THEN 'haut' ELSE 'bas' END AS niveau FROM clients"
    ),
    "case_valeur": "SELECT CASE WHEN ca = 20 THEN email ELSE ville END AS e FROM clients",
    "max_puis_calcul": "SELECT max(salaire) * 2 AS m FROM clients",
    "etoile_et_calcul": "SELECT *, ca * 2 AS d FROM clients",
    "etoile_replace": "SELECT * REPLACE (upper(email) AS email) FROM clients",
    "table_comme_valeur": "SELECT clients FROM clients",
    "alias_de_table_comme_valeur": "SELECT c FROM clients c",
    "summarize": "SUMMARIZE clients",
    "summarize_en_sous_requete": "SELECT * FROM (SUMMARIZE clients)",
    "describe": "DESCRIBE clients",
}


@pytest.mark.parametrize("sql", list(VERROUILLEES.values()), ids=list(VERROUILLEES))
def test_une_requete_qui_cite_une_donnee_sensible_et_calcule_a_tout_son_apercu_masque(
    racine, projet_sensible, sql
):
    assert_entierement_masque(lancer(racine, projet_sensible, sql))


def test_les_en_tetes_d_un_apercu_masque_ne_portent_aucune_valeur_sensible(racine, projet_sensible):
    resultat = lancer(racine, projet_sensible, "SELECT upper(email) AS e, ville FROM clients")

    assert resultat.ok, resultat.texte
    entetes, cellules = apercu(resultat.texte)
    assert entetes == ["e", "ville"]
    assert fragments_presents(",".join(entetes)) == []
    assert len(cellules) == len(EMAILS)
    assert all(ligne == [MASQUE, MASQUE] for ligne in cellules), resultat.texte


# `count_avec_filtre` et `sum_groupe` relèvent du groupe `controles`.
LISIBLES = {
    "round_avg": ("SELECT round(avg(salaire)) AS moyen FROM clients", [["46000"]]),
    "count_distinct": ("SELECT count(DISTINCT email) AS n FROM clients", [["4"]]),
    "calcul_sur_colonnes_non_sensibles": (
        "SELECT upper(ville) AS v, ca * 2 AS d FROM clients",
        [["QUIMPER", "20"], ["QUIMPER", "40"], ["BREST", "20"], ["BREST", "40"]],
    ),
}


@pytest.mark.parametrize(("sql", "attendu"), list(LISIBLES.values()), ids=list(LISIBLES))
def test_un_agregat_permis_ou_un_calcul_sans_donnee_sensible_reste_lisible(
    racine, projet_sensible, sql, attendu
):
    assert_lisible(lancer(racine, projet_sensible, sql), attendu)


# `where`, `qualify` et `jointure` relèvent du groupe `controles`.
FILTRES = {
    "having": (
        "SELECT ville, sum(ca) * 2 AS d FROM clients GROUP BY ville HAVING max(salaire) > 50000",
        [["Quimper", "60"]],
    ),
    "filter_d_agregat": (
        "SELECT count(*) FILTER (WHERE email LIKE 'zoe%') + 0 AS n FROM clients",
        [["1"]],
    ),
}


@pytest.mark.parametrize(("sql", "attendu"), list(FILTRES.values()), ids=list(FILTRES))
def test_une_donnee_sensible_citee_seulement_dans_un_filtre_laisse_l_apercu_lisible(
    racine, projet_sensible, sql, attendu
):
    assert_lisible(lancer(racine, projet_sensible, sql), attendu)


def test_le_fichier_d_une_analyse_masquee_par_la_requete_garde_les_vraies_valeurs(
    racine, projet_sensible
):
    lancer(racine, projet_sensible, "SELECT upper(email) AS e FROM clients", "contacts")

    fichier = racine / "projets" / projet_sensible / "analyses" / "contacts.csv"
    contenu = fichier.read_text(encoding="utf-8")
    for email in EMAILS:
        assert email.upper() in contenu
    assert MASQUE not in contenu


ERREURS_VERROUILLEES = {
    "upper": "SELECT CAST(upper(email) AS INTEGER) AS n FROM clients",
    "prefixe": "SELECT CAST(upper(substr(email, 1, 3)) AS INTEGER) AS n FROM clients",
    "salaire_transforme": (
        "SELECT CAST(CAST(salaire + 1 AS VARCHAR) || 'x' AS INTEGER) AS n FROM clients"
    ),
}
# Entre apostrophes : DuckDB cite ainsi la valeur, et « LINE 1: » contient « INE ».
PREFIXES = ("'ZOE'", "'LEO'", "'INE'", "'HUG'")


@pytest.mark.parametrize("sql", list(ERREURS_VERROUILLEES.values()), ids=list(ERREURS_VERROUILLEES))
def test_l_erreur_d_execution_d_une_requete_verrouillee_ne_cite_aucune_valeur_transformee(
    racine, projet_sensible, sql
):
    resultat = lancer(racine, projet_sensible, sql)

    assert not resultat.ok
    assert MASQUE in resultat.texte
    assert fragments_presents(resultat.texte) == [], resultat.texte
    for prefixe in PREFIXES:
        assert prefixe not in resultat.texte, resultat.texte


def test_l_erreur_d_execution_d_une_requete_verrouillee_est_un_message_fixe(
    racine, projet_sensible
):
    textes = {lancer(racine, projet_sensible, sql).texte for sql in ERREURS_VERROUILLEES.values()}

    assert len(textes) == 1, textes


def test_une_erreur_de_nom_de_colonne_d_une_requete_verrouillee_reste_lisible(
    racine, projet_sensible
):
    resultat = lancer(racine, projet_sensible, "SELECT upper(email) || emial AS e FROM clients")

    assert not resultat.ok
    assert "emial" in resultat.texte


def test_une_erreur_de_syntaxe_d_une_requete_verrouillee_reste_lisible(racine, projet_sensible):
    resultat = lancer(racine, projet_sensible, "SELECT upper(email) AS e FROM clients WHERE")

    assert not resultat.ok
    assert "syntax error" in resultat.texte.lower()


# Le cas `upper` relève du groupe `middleware`.
@pytest.mark.parametrize(
    "sql",
    [VERROUILLEES["summarize"], VERROUILLEES["table_comme_valeur"]],
    ids=["summarize", "table_comme_valeur"],
)
def test_les_analyses_deja_calculees_du_contexte_ne_citent_aucune_valeur_sensible(
    racine, projet_sensible, sql
):
    assert lancer(racine, projet_sensible, sql, "analyse-verrouillee").ok

    # Spec 23 : les analyses sont dans la queue du tour ; la tête et la queue sont relues.
    queue = importlib.import_module("constat.middleware").queue_du_tour(
        racine, projet_sensible, demande="Salut", documents=[], jour=date(2026, 12, 5)
    )
    bloc = contexte_projet(racine, projet_sensible) + queue
    assert "analyse-verrouillee" in queue
    assert fragments_presents(bloc) == [], bloc


# `sous_requete` relève du groupe `controles`. `sum_plus_un_par_ville` retiré : mêmes chemins
# que `sum_plus_un_par_rowid` (somme d'un salaire suivie d'un calcul).
AGREGAT_PUIS_CALCUL = {
    "sum_plus_un_par_email": ("SELECT email, sum(salaire) + 1 AS s FROM clients GROUP BY email"),
    "sum_plus_un_par_rowid": "SELECT sum(salaire) + 1 AS s FROM clients GROUP BY rowid",
    "avg_fois_deux": "SELECT email, avg(salaire) * 2 AS m FROM clients GROUP BY email",
    "sum_sur_count": "SELECT ville, sum(salaire) / count(*) AS m FROM clients GROUP BY ville",
    "cast_puis_concatenation": (
        "SELECT ville, CAST(sum(salaire) AS VARCHAR) || 'x' AS s FROM clients GROUP BY ville"
    ),
    "cte": (
        "WITH g AS (SELECT ville, sum(salaire) AS s FROM clients GROUP BY ville) "
        "SELECT s + 1 AS t FROM g"
    ),
    "calcul_sur_une_autre_colonne": (
        "SELECT upper(ville) AS v, avg(salaire) AS m FROM clients GROUP BY ville"
    ),
}


@pytest.mark.parametrize("sql", list(AGREGAT_PUIS_CALCUL.values()), ids=list(AGREGAT_PUIS_CALCUL))
def test_un_agregat_d_une_donnee_sensible_dans_une_requete_qui_calcule_a_tout_son_apercu_masque(
    racine, projet_sensible, sql
):
    assert_entierement_masque(lancer(racine, projet_sensible, sql))


# `round_avg_par_ville` et `round_sum_par_ville` relèvent du groupe `controles`.
AGREGATS_LISIBLES = {
    "avg_seul": ("SELECT avg(salaire) AS m FROM clients", [["46000"]]),
    "count_plus_un": ("SELECT count(email) + 1 AS n FROM clients", [["5"]]),
    "sum_non_sensible_plus_un": ("SELECT sum(ca) + 1 AS s FROM clients", [["61"]]),
}


@pytest.mark.parametrize(
    ("sql", "attendu"), list(AGREGATS_LISIBLES.values()), ids=list(AGREGATS_LISIBLES)
)
def test_un_arrondi_un_count_ou_un_calcul_sur_colonne_non_sensible_reste_lisible(
    racine, projet_sensible, sql, attendu
):
    assert_lisible(lancer(racine, projet_sensible, sql), attendu)


SALAIRES_DECIMAUX = ("48213.4", "51977.25", "39751.5", "44059.75")
CSV_CLIENTS_DECIMAUX = (
    "email,ville,salaire\n"
    f"{EMAILS[0]},Quimper,{SALAIRES_DECIMAUX[0]}\n"
    f"{EMAILS[1]},Quimper,{SALAIRES_DECIMAUX[1]}\n"
    f"{EMAILS[2]},Brest,{SALAIRES_DECIMAUX[2]}\n"
    f"{EMAILS[3]},Brest,{SALAIRES_DECIMAUX[3]}\n"
).encode()


@pytest.fixture
def projet_decimal(racine: Path) -> str:
    """Source `clients` dont le salaire (sensible) a des décimales."""
    id_projet = projets.creer_projet(racine, "Paie")["id"]
    projets.ajouter_source(racine, id_projet, "clients.csv", CSV_CLIENTS_DECIMAUX)
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    return id_projet


# Le cas `avg` relève du groupe `controles`.
@pytest.mark.parametrize("agregat", ["sum"])
def test_un_agregat_d_un_groupe_d_une_ligne_est_masque_quelle_que_soit_son_ecriture(
    racine, projet_sensible, agregat
):
    """Salaire entier : `avg` rend un flottant (48213.0), `sum` un entier élargi."""
    sql = f"SELECT email, {agregat}(salaire) AS m FROM clients GROUP BY email"
    resultat = lancer(racine, projet_sensible, sql)

    assert resultat.ok, resultat.texte
    _, cellules = apercu(resultat.texte)
    assert [ligne[1] for ligne in cellules] == [MASQUE] * len(EMAILS), resultat.texte
    assert fragments_presents(resultat.texte) == [], resultat.texte


# Le cas `avg` relève du groupe `controles`.
@pytest.mark.parametrize("agregat", ["sum"])
def test_un_agregat_d_un_salaire_decimal_sur_une_ligne_est_masque(racine, projet_decimal, agregat):
    sql = f"SELECT email, {agregat}(salaire) AS m FROM clients GROUP BY email"
    resultat = lancer(racine, projet_decimal, sql)

    assert resultat.ok, resultat.texte
    _, cellules = apercu(resultat.texte)
    assert [ligne[1] for ligne in cellules] == [MASQUE] * len(EMAILS), resultat.texte
    for salaire in SALAIRES_DECIMAUX:
        assert salaire.split(".")[0] not in resultat.texte, resultat.texte


ERREURS_PAR_FILTRE = {
    "where": "SELECT count(*) AS n FROM clients WHERE CAST(upper(email) AS INTEGER) > 0",
    "having": (
        "SELECT ville, count(*) AS n FROM clients GROUP BY ville "
        "HAVING max(CAST(upper(email) AS INTEGER)) > 0"
    ),
    "jointure": (
        "SELECT count(*) AS n FROM clients c JOIN villes v "
        "ON v.ville = c.ville AND CAST(upper(c.email) AS INTEGER) > 0"
    ),
    "filter_d_agregat": (
        "SELECT count(*) FILTER (WHERE CAST(upper(email) AS INTEGER) > 0) AS n FROM clients"
    ),
}


@pytest.mark.parametrize("sql", list(ERREURS_PAR_FILTRE.values()), ids=list(ERREURS_PAR_FILTRE))
def test_l_erreur_d_execution_d_un_filtre_sur_une_donnee_sensible_est_le_message_fixe(
    racine, projet_sensible, sql
):
    fixe = lancer(racine, projet_sensible, ERREURS_VERROUILLEES["upper"]).texte
    resultat = lancer(racine, projet_sensible, sql)

    assert not resultat.ok
    assert resultat.texte == fixe
    assert MASQUE in resultat.texte
    assert fragments_presents(resultat.texte) == [], resultat.texte


def test_l_erreur_d_execution_d_une_requete_sans_donnee_sensible_reste_lisible(
    racine, projet_sensible
):
    resultat = lancer(racine, projet_sensible, "SELECT CAST(ville AS INTEGER) AS n FROM clients")

    assert not resultat.ok
    assert MASQUE not in resultat.texte
    assert "Quimper" in resultat.texte or "Brest" in resultat.texte, resultat.texte


def test_une_erreur_de_nom_de_colonne_dans_un_filtre_reste_lisible(racine, projet_sensible):
    resultat = lancer(
        racine, projet_sensible, "SELECT count(*) AS n FROM clients WHERE upper(emial) = 'X'"
    )

    assert not resultat.ok
    assert "emial" in resultat.texte


def test_une_erreur_de_syntaxe_dans_un_filtre_reste_lisible(racine, projet_sensible):
    resultat = lancer(racine, projet_sensible, "SELECT count(*) AS n FROM clients WHERE email =")

    assert not resultat.ok
    assert "syntax error" in resultat.texte.lower()


# Six cas relèvent du groupe `controles`. `virgule_par_rowid` retiré : son arbre est celui de
# `cross_join_par_rowid` (même jointure sans condition), à la longueur du texte près.
SOMMES_PAR_JOINTURE = {
    "cross_join_par_rowid": (
        "SELECT sum(salaire) AS s FROM clients CROSS JOIN villes GROUP BY clients.rowid"
    ),
    "jointure_toujours_vraie": (
        "SELECT sum(salaire) AS s FROM clients c JOIN villes v ON true GROUP BY c.rowid"
    ),
}


@pytest.mark.parametrize("sql", list(SOMMES_PAR_JOINTURE.values()), ids=list(SOMMES_PAR_JOINTURE))
def test_la_somme_d_une_donnee_sensible_a_travers_une_jointure_a_tout_son_apercu_masque(
    racine, projet_sensible, sql
):
    # Bug attrapé : deux lignes de `villes` doublent chaque salaire, qui n'est plus égal à une
    # valeur brute et passait donc la règle par la valeur.
    assert_entierement_masque(lancer(racine, projet_sensible, sql))


# Spec 22 : le masquage porte sur toutes les sources, citées ou non. `commandes` recopie les
# emails de `clients.email` (sensible) dans `contact` et dans une colonne `email` non marquée.
CSV_COMMANDES = (
    "id,contact,email,montant\n"
    + "".join(f"{i},{e},{e},{10 * i}\n" for i, e in enumerate(EMAILS, start=1))
).encode()


@pytest.fixture
def projet_commandes(racine: Path, projet_sensible: str) -> str:
    """`projet_sensible` et une source `commandes` (id, contact, email, montant), rien de sensible."""
    projets.ajouter_source(racine, projet_sensible, "commandes.csv", CSV_COMMANDES)
    contrat = contrats.lire_contrat(racine, projet_sensible, "commandes")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = False
    contrats.definir_contrat(racine, projet_sensible, "commandes", contrat)
    return projet_sensible


def test_une_valeur_sensible_recopiee_dans_une_autre_source_est_masquee_sans_citer_sa_source(
    racine, projet_commandes
):
    # Garde. Bug attrapé : les valeurs sensibles ne sont plus relevées que dans les tables citées,
    # `SELECT contact FROM commandes` rend les emails de `clients` en clair.
    resultat = lancer(racine, projet_commandes, "SELECT contact FROM commandes")

    assert resultat.ok, resultat.texte
    _, cellules = apercu(resultat.texte)
    assert cellules, resultat.texte
    assert [c for ligne in cellules for c in ligne] == [MASQUE] * len(cellules)
    assert fragments_presents(resultat.texte) == [], resultat.texte


def test_un_calcul_sur_une_copie_non_marquee_d_une_valeur_sensible_masque_tout_l_apercu(
    racine, projet_commandes
):
    # Garde. Bug attrapé : la règle « cite et calcule » ne voit que les colonnes marquées, la copie
    # `commandes.email` passe transformée (`upper`) sans masque.
    assert_entierement_masque(
        lancer(racine, projet_commandes, "SELECT upper(email) AS e FROM commandes")
    )


def test_une_source_sensible_illisible_verrouille_tout_l_apercu(racine, projet_commandes):
    # Bug attrapé : `clients` illisible, ses valeurs sensibles ne sont plus relevées et la copie
    # `commandes.contact` sort en clair (échec ouvert au lieu d'un échec fermé).
    source = racine / "projets" / projet_commandes / "sources" / "clients.csv"
    source.write_bytes(b"email,ville,salaire,ca\n\xff\xfe\x00Quimper,\x81\x82,1\n")

    assert_entierement_masque(lancer(racine, projet_commandes, "SELECT contact FROM commandes"))


# --- Spec 08 : masquage par la valeur, sous un nom neutre (test_contrats) ----------------------
# Source `clients` : `contact` (nom neutre) et `salaire` marqués sensibles à la main.

CSV_CLIENTS_CONTACT = (
    "contact,ville,salaire,ca\n"
    f"{EMAILS[0]},Quimper,{SALAIRES[0]},10\n"
    f"{EMAILS[1]},Quimper,{SALAIRES[1]},20\n"
    f"{EMAILS[2]},Brest,{SALAIRES[2]},10\n"
    f"{EMAILS[3]},Brest,{SALAIRES[3]},20\n"
).encode()


def col(contrat: dict, nom: str) -> dict:
    return next(c for c in contrat["colonnes"] if c["nom"] == nom)


@pytest.fixture
def projet_contact(racine) -> str:
    """Source `clients` : `contact` (nom neutre) et `salaire` marqués sensibles à la main."""
    id_projet = projets.creer_projet(racine, "Clients")["id"]
    projets.ajouter_source(racine, id_projet, "clients.csv", CSV_CLIENTS_CONTACT)
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    col(contrat, "contact")["sensible"] = True
    col(contrat, "salaire")["sensible"] = True
    col(contrat, "ville")["sensible"] = False
    col(contrat, "ca")["sensible"] = False
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    return id_projet


def test_l_apercu_masque_une_valeur_sensible_meme_sous_un_alias(racine, projet_contact):
    resultat = interroger(
        racine,
        projet_contact,
        "SELECT contact AS e, ville FROM clients ORDER BY e",
        "contacts",
        "Contacts par ville",
    )

    assert resultat.ok, resultat.texte
    for email in EMAILS:
        assert email not in resultat.texte
    assert MASQUE in resultat.texte
    assert "Quimper" in resultat.texte
    assert resultat.texte.rstrip().endswith(LIGNE_MASQUE)


def test_le_maximum_d_une_colonne_sensible_est_masque(racine, projet_contact):
    resultat = interroger(
        racine, projet_contact, "SELECT max(salaire) AS plus_haut FROM clients", "max", "Max"
    )

    assert resultat.ok, resultat.texte
    assert "51977" not in resultat.texte
    assert MASQUE in resultat.texte


def test_avg_et_count_d_une_colonne_sensible_restent_lisibles(racine, projet_contact):
    resultat = interroger(
        racine,
        projet_contact,
        "SELECT avg(salaire) AS moyen, count(*) AS n FROM clients",
        "salaire-moyen",
        "Salaire moyen",
    )

    assert resultat.ok, resultat.texte
    assert "46000,4" in resultat.texte
    assert MASQUE not in resultat.texte
    assert LIGNE_MASQUE not in resultat.texte


def test_le_fichier_de_l_analyse_garde_les_valeurs_sensibles(racine, projet_contact):
    interroger(racine, projet_contact, "SELECT contact FROM clients", "contacts", "Contacts")

    fichier = racine / "projets" / projet_contact / "analyses" / "contacts.csv"
    contenu = fichier.read_text(encoding="utf-8")
    for email in EMAILS:
        assert email in contenu


def test_un_message_d_erreur_ne_cite_pas_une_valeur_sensible(racine, projet_contact):
    resultat = interroger(
        racine,
        projet_contact,
        "SELECT CAST(contact AS INTEGER) AS n FROM clients",
        "conversion",
        "Conversion",
    )

    assert not resultat.ok
    for email in EMAILS:
        assert email not in resultat.texte
    assert MASQUE in resultat.texte


# --- `requetes.Masquage` : propriétés (ajout) --------------------------------------------------
# Alphabet sans `•` : le masque ne peut pas recréer une valeur.

ALPHABET = "abcxyz019 .@-"
VALEURS = st.frozensets(st.text(alphabet=ALPHABET, min_size=3, max_size=8), max_size=5)


def regles(valeurs: frozenset[str], verrouillees: frozenset[str] = frozenset()) -> Any:
    return requetes.Masquage(valeurs=valeurs, verrouillees=verrouillees, choix={})


@given(VALEURS, st.data())
def test_aucune_valeur_sensible_de_trois_caracteres_ne_reste_dans_un_texte_masque(valeurs, data):
    morceaux = st.sampled_from(sorted(valeurs)) | st.text(alphabet=ALPHABET, max_size=5)
    texte = "".join(data.draw(st.lists(morceaux if valeurs else st.text(ALPHABET), max_size=6)))

    masque = regles(valeurs).texte(texte)

    assert not [v for v in valeurs if v in masque], masque


@given(
    VALEURS,
    st.lists(st.lists(st.text(alphabet="abcxyz", max_size=6), min_size=1, max_size=3), max_size=4),
)
def test_une_cellule_egale_a_une_valeur_sensible_est_masquee_et_les_autres_restent(valeurs, lignes):
    if valeurs:
        lignes = [[*ligne, sorted(valeurs)[0]] for ligne in lignes]

    masquees = regles(valeurs).masquer("a", lignes)

    assert len(masquees) == len(lignes)
    for avant, apres in zip(lignes, masquees, strict=True):
        assert len(apres) == len(avant)
        for cellule, sortie in zip(avant, apres, strict=True):
            assert sortie == (MASQUE if cellule in valeurs else cellule)


@given(
    st.integers(min_value=-(10**9), max_value=10**9),
    st.sampled_from(["", ".0", ".00", ".000"]),
    st.sampled_from(["", ".0", ".00"]),
)
def test_un_nombre_sensible_est_masque_quelle_que_soit_son_ecriture(
    nombre, fin_valeur, fin_cellule
):
    masquees = regles(frozenset({f"{nombre}{fin_valeur}"})).masquer(
        "a", [[f"{nombre}{fin_cellule}", "Quimper"]]
    )

    assert masquees == [[MASQUE, "Quimper"]]


@given(st.lists(st.lists(st.text(max_size=6), max_size=3), max_size=4))
def test_une_analyse_verrouillee_a_toutes_ses_cellules_masquees(lignes):
    masquees = regles(frozenset(), verrouillees=frozenset({"a"})).masquer("a", lignes)

    assert masquees == [[MASQUE] * len(ligne) for ligne in lignes]


@given(st.text(max_size=20))
def test_une_source_illisible_masque_tout_texte_non_vide(texte):
    masquage = requetes.Masquage(
        valeurs=frozenset(), verrouillees=frozenset(), choix={}, illisible=True
    )

    assert masquage.texte(texte) == (MASQUE if texte else "")


# --- `requetes.masquage` : source illisible (relectures du lot 3, e et g) ----------------------

CSV_VENTES_E = (
    b"ville,mois,ca,contact,salaire\n"
    b"Paris,2026-01,150,zoe.marchal@exemple.fr,48213\n"
    b"Paris,2026-02,160,leo.brunet@exemple.fr,51977\n"
    b"Lyon,2026-01,100,ines.garnier@exemple.fr,39751\n"
    b"Lyon,2026-02,102,hugo.lemaire@exemple.fr,44059\n"
)


def marquer_sensibles_e(racine: Path, id_projet: str, table: str, *noms: str) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in noms
    contrats.definir_contrat(racine, id_projet, table, contrat)


def projet_sensible_e(racine: Path, nom: str = "Ventes E") -> str:
    id_projet = projets.creer_projet(racine, nom)["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_E)
    marquer_sensibles_e(racine, id_projet, "ventes", "contact", "salaire")
    return id_projet


@pytest.fixture
def racine_e(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", dossier, raising=False)
    return dossier


def _source_illisible(racine: Path, id_projet: str) -> None:
    (racine / "projets" / id_projet / "sources" / "ventes.csv").unlink()


def test_une_source_sensible_illisible_est_signalee_par_le_masquage(racine_e):
    # Bug attrapé : `requetes.masquage` rend des valeurs vides sans le dire : l'appelant croit le
    # texte masqué.
    racine = racine_e
    id_projet = projet_sensible_e(racine)
    dossier = racine / "projets" / id_projet
    assert requetes.masquage(dossier, {}).illisible is False

    _source_illisible(racine, id_projet)

    assert requetes.masquage(dossier, {}).illisible is True


def csv_de_g(entete: list[str], lignes: list[list[Any]]) -> bytes:
    corps = "\n".join(",".join(str(v) for v in ligne) for ligne in lignes)
    return (",".join(entete) + "\n" + corps + "\n").encode("utf-8")


CSV_VENTES_G = csv_de_g(
    ["ville", "email", "ca"],
    [["Quimper", "a@exemple.test", 10], ["Brest", "b@exemple.test", 20]],
)
CSV_AGENCES_G = csv_de_g(["nom", "contact"], [["Gare", "secret-gare@exemple.test"]])


def sensible_g(racine: Path, id_projet: str, table: str, colonne: str) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, table)
    (colonne_,) = [c for c in contrat["colonnes"] if c["nom"] == colonne]
    colonne_["sensible"] = True
    contrats.definir_contrat(racine, id_projet, table, contrat)


@pytest.fixture
def illisible(tmp_path: Path) -> tuple[Path, str]:
    """Projet dont la source `ventes` (colonne sensible) ne se lit plus ; `agences`, lisible,
    porte aussi une colonne sensible. Une analyse a été calculée avant la panne."""
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Illisible")["id"]
    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_G)
    projets.ajouter_source(racine, id_projet, "agences.csv", CSV_AGENCES_G)
    sensible_g(racine, id_projet, "ventes", "email")
    sensible_g(racine, id_projet, "agences", "contact")
    resultat = requetes.interroger(
        racine,
        id_projet,
        "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville",
        "par-ville",
        "Par ville",
    )
    assert resultat.ok, resultat.texte
    dossier = racine / "projets" / id_projet
    meta = dossier / "analyses" / "par-ville.json"
    donnees = json.loads(meta.read_text(encoding="utf-8"))
    donnees["avertissements"] = [{"code": "X", "texte": "attention Quimper"}]
    donnees["choix"] = {
        "tables": [],
        "filtres": ["ville = 'Quimper'"],
        "groupes": [],
        "agregats": [],
    }
    meta.write_text(json.dumps(donnees), encoding="utf-8")
    (dossier / "sources" / "ventes.csv").unlink()
    return racine, id_projet


def test_un_texte_libre_est_masque_en_entier_quand_les_valeurs_sensibles_sont_illisibles(
    illisible,
):
    # Bug attrapé : `texte` ne retire que les valeurs connues, donc laisse passer celles de la
    # source qui ne se lit pas.
    racine, id_projet = illisible

    regles = requetes.masquage(racine / "projets" / id_projet, {"par-ville": "SELECT 1"})

    assert regles.illisible is True
    assert regles.texte("attention Quimper") == requetes.MASQUE
    assert regles.texte("") == ""
    assert regles.choix["par-ville"]["filtres"] == []


def test_lire_analyse_ne_rend_ni_avertissement_ni_filtre_ni_cellule_quand_la_source_est_illisible(
    illisible,
):
    # Bug attrapé : avertissements et filtres de la méta repris tels quels (valeur sensible non
    # connue du masquage).
    racine, id_projet = illisible

    rendue = requetes.lire_analyse(racine, id_projet, "par-ville")

    assert "Quimper" not in json.dumps(rendue["avertissements"])
    assert "Quimper" not in json.dumps(rendue["choix"])
    assert {c for ligne in rendue["lignes"] for c in ligne} <= {requetes.MASQUE}


# --- Règle du lot 3 : aucun SQL lié hors verrou (test_relecture_lot3_b) ------------------------


def test_i2_aucun_get_table_names_dans_le_code_de_l_agent():
    # Bug attrapé : un appel restant (ou réintroduit) qui lie un SQL hors verrou (règle du lot).
    source = Path(supports.__file__).parent
    restes = [f.name for f in sorted(source.glob("*.py")) if "get_table_names" in f.read_text()]
    assert restes == []


# --- Spec 24 : refus d'un résultat vide et valeurs proches (test_spec_24) ----------------------

OUVERTURE_QUEUE = "<contexte_tour>"
PHRASE = "la requête ne renvoie aucune ligne. Vérifie les filtres et valeurs."
REFUS_VIDE = f"Refusé : {PHRASE}"  # la phrase d'aujourd'hui, mesurée le 2026-12-06
JOUR_24 = date(2031, 7, 14)
VILLES_24 = [
    ("Lyon", 6),
    ("Paris", 5),
    ("Marseille", 4),
    ("Saint-Étienne", 3),
    ("Lille", 2),
    ("Montpellier", 1),
]
CANAUX_24 = [("magasin", 11), ("web", 7), ("telephone", 3)]
AGENCES_24 = [
    ("Gare Nord", "Grenoble", "Bretagne"),
    ("Gare Nord", "Grenoble", "Bretagne"),
    ("Gare Nord", "Grenoble", "Bretagne"),
    ("Vieux Port", "Grenoble", "Bretagne"),
    ("Vieux Port", "Grenoble", "Bretagne"),
    ("Lyon Part-Dieu", "Lyon", "Occitanie"),
    ("Centre", "Lyon", "Occitanie"),
    ("Promo 2026", "Grenoble", "Occitanie"),
]


def queue_24(
    racine: Path, id_projet: str, demande: str, documents: Sequence[str] = (), jour: date = JOUR_24
) -> str:
    return importlib.import_module("constat.middleware").queue_du_tour(
        racine, id_projet, demande=demande, documents=list(documents), jour=jour
    )


def interroger_24(racine: Path, id_projet: str, sql: str, id_analyse: str = "essai") -> Any:
    return requetes.interroger(racine, id_projet, sql, id_analyse, "Essai de la spec 24")


def csv_de_24(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    def cellule(valeur: Any) -> str:
        texte_ = str(valeur)
        return f'"{texte_}"' if "," in texte_ else texte_

    corps = "\n".join(",".join(cellule(v) for v in ligne) for ligne in lignes)
    return (",".join(entete) + "\n" + corps + "\n").encode("utf-8")


def lignes_ventes_24(villes: Sequence[tuple[str, int]] = tuple(VILLES_24)) -> list[list[Any]]:
    suite_villes = [ville for ville, n in villes for _ in range(n)]
    suite_canaux = [canal for canal, n in CANAUX_24 for _ in range(n)]
    lignes: list[list[Any]] = []
    for i, ville in enumerate(suite_villes):
        lignes.append(
            [
                ville,
                suite_canaux[i % len(suite_canaux)],
                "DE" if i == 20 else "FR",
                f"2026-0{i % 3 + 1}",
                "à revoir" if i in (3, 9) else "",
                10 + i,
            ]
        )
    return lignes


CSV_VENTES_24 = csv_de_24(
    ("ville", "canal", "pays", "mois", "commentaire", "ca"), lignes_ventes_24()
)
CSV_AGENCES_24 = csv_de_24(("nom", "ville", "region"), AGENCES_24)
CSV_CLIENTS_24 = csv_de_24(
    ("contact", "ville", "ca"),
    [
        ["zoe.marchal@exemple.fr", "Quimper", 10],
        ["leo.brunet@exemple.fr", "Quimper", 20],
        ["ines.garnier@exemple.fr", "Brest", 10],
    ],
)


def definir_colonne(racine: Path, id_projet: str, table: str, colonne: str, **champs: Any) -> None:
    """Change des champs d'une colonne du contrat (rôle, libellé, sensible) par l'interface."""
    contrat = contrats.lire_contrat(racine, id_projet, table)
    (colonne_,) = [c for c in contrat["colonnes"] if c["nom"] == colonne]
    colonne_.update(champs)
    contrats.definir_contrat(racine, id_projet, table, contrat)


def creer_24(racine: Path, nom: str, sources: dict[str, bytes]) -> str:
    id_projet = projets.creer_projet(racine, nom)["id"]
    for table, contenu in sources.items():
        projets.ajouter_source(racine, id_projet, f"{table}.csv", contenu)
    return id_projet


@pytest.fixture
def reglages_24(monkeypatch: pytest.MonkeyPatch) -> None:
    """Réglages de la spec 24 (et budgets voisins), aux valeurs de la spec, posés explicitement."""
    for nom, valeur in {
        "MAX_VALEURS_INDEXEES": 1000,
        "MAX_VALEURS_FERMEES": 12,
        "MAX_VALEURS_RECONNUES": 8,
        "MAX_RECONNUS_CARACTERES": 1500,
        "MAX_SOURCES_CARACTERES": 12_000,
        "MAX_QUEUE_CARACTERES": 6000,
        "MAX_ANALYSES_LISTEES": 50,
        "MAX_GLOSSAIRE_CARACTERES": 8000,
    }.items():
        monkeypatch.setattr(config, nom, valeur, raising=False)


@pytest.fixture
def racine_24(tmp_path: Path, reglages_24: None) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def projet_24(racine_24: Path) -> str:
    id_projet = creer_24(
        racine_24, "Ventes 24", {"ventes": CSV_VENTES_24, "agences": CSV_AGENCES_24}
    )
    definir_colonne(racine_24, id_projet, "ventes", "ville", role="dimension")
    return id_projet


def test_un_arbre_illisible_rend_la_phrase_actuelle(projet_24, racine_24, monkeypatch):
    # Bug attrapé : une exception, ou une recherche faite sur le texte brut de la requête quand
    # l'arbre ne se lit pas (« un contrôle qui ne sait pas se tait »).
    racine = racine_24
    sql = "SELECT ville, sum(ca) AS ca FROM ventes WHERE ville = 'lyon' GROUP BY ville"
    assert "proche" in interroger_24(racine, projet_24, sql).texte  # arbre lisible : la ligne vient

    monkeypatch.setattr(requetes, "lire_arbre", lambda con, sql: None)
    resultat = interroger_24(racine, projet_24, sql)

    assert resultat.ok is False
    assert resultat.texte == REFUS_VIDE


def test_une_requete_verrouillee_par_le_masquage_ne_recoit_aucune_valeur_proche(racine_24):
    # Bug attrapé : le refus d'une requête verrouillée complète quand même les valeurs proches :
    # une requête qui cite une donnée sensible apprend les valeurs du projet.
    racine = racine_24
    id_projet = creer_24(racine, "Clients", {"clients": CSV_CLIENTS_24})
    definir_colonne(racine, id_projet, "clients", "contact", sensible=True)
    libre = interroger_24(racine, id_projet, "SELECT ville FROM clients WHERE ville = 'quimper'")
    assert 'proche : "Quimper"' in libre.texte  # non verrouillée : la ligne vient

    verrouillee = interroger_24(
        racine, id_projet, "SELECT upper(contact) AS e FROM clients WHERE ville = 'quimper'"
    )

    assert verrouillee.ok is False
    assert PHRASE in verrouillee.texte
    assert "proche" not in verrouillee.texte
    assert "Quimper" not in verrouillee.texte


def test_un_projet_sans_index_refuse_un_resultat_vide_et_construit_sa_queue_sans_erreur(
    projet, reglages_24
):
    # Bug attrapé : un projet déposé avant la spec 24 (sans `valeurs.json`) fait lever une
    # exception à `interroger` ou au calcul de la queue.
    resultat = requetes.interroger(
        projet.racine,
        projet.id,
        "SELECT ville FROM ventes WHERE ville = 'lyon' GROUP BY ville",
        "vide",
        "Essai",
    )
    bloc = queue_24(projet.racine, projet.id, "et lyon ?")

    assert resultat.ok is False
    assert PHRASE in resultat.texte
    assert bloc.startswith(OUVERTURE_QUEUE)


# --- Spec 26 : sans métrique (test_spec_26) ----------------------------------------------------

VENTES_ENTETE_26 = (
    "ville",
    "statut",
    "montant_ht",
    "montant_ttc",
    "marge",
    "client_id",
    "remise_max",
    "salaire",
    "mois",
)
VENTES_26: list[tuple[Any, ...]] = [
    ("Paris", "livree", 100, 120, 30, 1, 5, 2000, "2026-01"),
    ("Paris", "annulee", 50, 60, 10, 2, 5, 2100, "2026-01"),
    ("Lyon", "livree", 80, 96, 20, 3, 2, 2200, "2026-02"),
    ("Lyon", "livree", 70, 84, 25, 3, 2, 2300, "2026-02"),
    ("Lille", "annulee", 40, 48, 5, 4, 1, 2400, "2026-03"),
    ("Lille", "livree", 60, 72, 15, 5, 1, 2500, "2026-03"),
]
STOCKS_ENTETE_26 = ("date", "entrepot", "stock", "taux_rupture", "ca")
STOCKS_26: list[tuple[Any, ...]] = [
    ("2026-01-01", "Nord", 120, 0.05, 10),
    ("2026-01-01", "Sud", 80, 0.10, 10),
    ("2026-02-01", "Nord", 110, 0.04, 20),
    ("2026-02-01", "Sud", 90, 0.12, 20),
    ("2026-03-01", "Nord", 130, 0.03, 30),
    ("2026-03-01", "Sud", 70, 0.15, 30),
]
COMMANDES_26: list[tuple[Any, ...]] = [("Paris", 10), ("Lyon", 20), ("Lille", 30), ("Nantes", 40)]
PAR_VILLE_LIVREES = (
    "SELECT ville, sum(montant_ht) AS ca_net FROM ventes WHERE statut = 'livree' "
    "GROUP BY ville ORDER BY ville"
)


def deposer(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> None:
    projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))


@pytest.fixture
def id_projet_26(racine: Path) -> str:
    """Projet avec les sources `ventes`, `stocks` et `commandes`, sans métrique."""
    identifiant = projets.creer_projet(racine, "Ventes métriques")["id"]
    deposer(racine, identifiant, "ventes", VENTES_ENTETE_26, VENTES_26)
    deposer(racine, identifiant, "stocks", STOCKS_ENTETE_26, STOCKS_26)
    deposer(racine, identifiant, "commandes", ("ville", "montant_ht"), COMMANDES_26)
    return identifiant


def interroger_26(racine: Path, id_projet: str, sql: str, id_analyse: str = "analyse") -> str:
    resultat = requetes.interroger(racine, id_projet, sql, id_analyse, "Analyse de test")
    assert resultat.ok, resultat.texte
    return resultat.texte


def meta_metriques(racine: Path, id_projet: str, id_analyse: str = "analyse") -> list[str]:
    chemin = racine / "projets" / id_projet / "analyses" / f"{id_analyse}.json"
    return json.loads(chemin.read_text(encoding="utf-8")).get("metriques", [])


def test_sans_aucune_metrique_une_requete_ne_porte_ni_ligne_ni_champ_de_metrique(
    racine, id_projet_26
):
    # Bug attrapé : `interroger` lève ou écrit des lignes quand le projet n'a pas de
    # `metriques.json`. Garde : vert avant le code.
    texte_ = interroger_26(racine, id_projet_26, PAR_VILLE_LIVREES)

    assert "Métrique" not in texte_ and "diffère" not in texte_
    assert meta_metriques(racine, id_projet_26) == []


# --- Projets sur disque des specs 28 et 38 (construits une fois, copiés par test) --------------

LIGNE_NON_LUE = "Contrôles non faits : requête non lue."


@dataclass(frozen=True)
class ProjetDisque:
    racine: Path
    id: str

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id


def copie(modele: Path, destination: Path) -> ProjetDisque:
    racine = destination / "donnees"
    shutil.copytree(modele, racine)
    (id_projet,) = [p.name for p in (racine / "projets").iterdir()]
    return ProjetDisque(racine, id_projet)


def reussir(p: ProjetDisque, sql: str, id_: str = "essai") -> Resultat:
    resultat = requetes.interroger(p.racine, p.id, sql, id_, "Contrôle de justesse")
    assert resultat.ok is True, resultat.texte
    return resultat


def meta_p(p: ProjetDisque, id_: str = "essai") -> dict[str, Any]:
    chemin = p.dossier / "analyses" / f"{id_}.json"
    return json.loads(chemin.read_text(encoding="utf-8"))


def avertissements(p: ProjetDisque, id_: str = "essai") -> list[dict[str, str]]:
    return meta_p(p, id_)["avertissements"]


def codes(p: ProjetDisque, id_: str = "essai") -> list[str]:
    return [a["code"] for a in avertissements(p, id_)]


def sans_arbre(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remplace la seule lecture de l'arbre : tout contrôle est alors privé de son arbre."""
    monkeypatch.setattr(requetes, "lire_arbre", lambda con, sql: None)


# --- Spec 28 : arbre illisible (test_spec_28) --------------------------------------------------
# Sans arbre, toutes les sources sont chargées : le jeu de la spec 28 est repris en entier.

ENTETE_28 = "À vérifier :"
VILLES_28 = [(1, "Paris", "IDF"), (2, "Lyon", "ARA"), (3, "Lille", "HDF"), (4, "Nice", "PACA")]
RELATION_28 = {
    "de": "ventes.ville_id",
    "vers": "villes.id",
    "cardinalite": "n-1",
    "statut": "confirmee",
}
VENTES_28: list[tuple[Any, ...]] = [
    (
        i,
        1 if i <= 6 else 2 if i <= 11 else 3,
        nom,
        "A" if i % 2 else "B",
        100 + i,
        round(0.1 + i / 100, 2),
    )
    for i in range(1, 16)
    for nom in ["Paris" if i <= 6 else "Lyon" if i <= 11 else "Lille"]
]
LIVRAISONS_28 = [(i, vente, 5 + i) for i, vente in enumerate([1, 1, 2, 2, 3, 3, 4, 4, 5, 5], 1)]
RETOURS_28 = [
    (i, vente, "abime" if i % 2 else "erreur") for i, vente in enumerate([1, 1, 2, 2, 3, 3], 1)
]
PLAN_28 = [("Paris", 700), ("Lyon", 500), ("Lille", 400), ("Nice", 100)]
NOTES_28 = [
    ("L1", 1990, 12), ("L1", 1990, 14), ("L2", 1990, 8),
    ("L3", 2000, 15), ("L3", 2000, 16), ("L4", 2000, 10),
    ("L5", 2010, 9), ("L6", 2010, 11), ("L6", 2010, 13), ("L6", 2010, 17),
]  # fmt: skip
STOCKS_28 = [
    ("2026-01-01", "Nord", 120, 0.05, 10),
    ("2026-01-01", "Sud", 80, 0.10, 10),
    ("2026-02-01", "Nord", 110, 0.04, 20),
    ("2026-02-01", "Sud", 90, 0.12, 20),
    ("2026-03-01", "Nord", 130, 0.03, 30),
    ("2026-03-01", "Sud", 70, 0.15, 30),
]
REMISES_28 = [
    (
        i,
        ("Paris", "Lyon", "Lille", "Nice")[i % 4],
        None if i in (3, 11) else 5 + i,
        None if i == 7 else 2 + i,
        1 + i,
    )
    for i in range(1, 21)
]
ZONES = ("alpha", "bravo", "charlie", "delta", "echo")
INCIDENTS_LONGS_28 = [(i, nom + "x" * (60 - len(nom))) for i, nom in enumerate(ZONES, 1)]
INCIDENTS_COURTS_28 = [(i, f"zone-{nom}") for i, nom in enumerate(ZONES, 1)]


def lignes_mensuel_28(derniere: str) -> list[tuple[str, int]]:
    """Trois ou quatre mois de ventes, la dernière date de la source étant `derniere`."""
    return [("2026-01-10", 10), ("2026-01-20", 20), ("2026-02-10", 30), (derniere, 40)]


NOMS_28 = (
    "marchal",
    "brunet",
    "garnier",
    "lemaire",
    "pelletier",
    "roux",
    "fabre",
    "giraud",
    "perrot",
    "colin",
)
EMAILS_28 = [f"{n}@exemple.fr" for n in NOMS_28]
SALAIRES_28 = [48213, 51977, 39751, 44059, 47310, 52688, 41925, 45532, 50174, 43861]
CLIENTS_28 = [
    (
        EMAILS_28[i],
        "Quimper" if i < 3 else "Brest",
        SALAIRES_28[i],
        None if i in (2, 5) else 1 + i,
        f"2026-01-{5 + i:02d}",
    )
    for i in range(10)
]
VILLES_CLIENTS_28 = [("Quimper", "Cornouaille"), ("Brest", "Leon")]


def csv_de_28(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def deposer_28(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> None:
    projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de_28(entete, lignes))


def construire_base_28(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Controles")["id"]
    deposer_28(racine, id_projet, "villes", ("id", "nom", "region"), VILLES_28)
    deposer_28(
        racine,
        id_projet,
        "ventes",
        ("id", "ville_id", "ville", "produit", "ca", "taux_marge"),
        VENTES_28,
    )
    deposer_28(racine, id_projet, "livraisons", ("id", "vente_id", "poids"), LIVRAISONS_28)
    deposer_28(racine, id_projet, "retours", ("id", "vente_id", "motif"), RETOURS_28)
    deposer_28(racine, id_projet, "plan", ("ville", "objectif"), PLAN_28)
    deposer_28(racine, id_projet, "notes", ("livre", "decennie", "note"), NOTES_28)
    deposer_28(
        racine, id_projet, "stocks", ("date", "entrepot", "stock", "taux_rupture", "ca"), STOCKS_28
    )
    deposer_28(
        racine,
        id_projet,
        "remises",
        ("id", "ville", "montant", "montant_rare", "montant_ok"),
        REMISES_28,
    )
    deposer_28(racine, id_projet, "incidents", ("id", "zone"), INCIDENTS_LONGS_28)
    deposer_28(racine, id_projet, "incidents_courts", ("id", "zone"), INCIDENTS_COURTS_28)
    deposer_28(racine, id_projet, "mensuel_12", ("date", "ca"), lignes_mensuel_28("2026-03-12"))
    deposer_28(racine, id_projet, "mensuel_fin", ("date", "ca"), lignes_mensuel_28("2026-03-31"))
    relations.definir_relations(racine, id_projet, [RELATION_28])
    return id_projet


def construire_sensible_28(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Clients")["id"]
    deposer_28(
        racine, id_projet, "clients", ("email", "ville", "salaire", "remise", "date"), CLIENTS_28
    )
    deposer_28(racine, id_projet, "villes", ("ville", "region"), VILLES_CLIENTS_28)
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    contrat_villes = contrats.lire_contrat(racine, id_projet, "villes")
    for colonne in contrat_villes["colonnes"]:
        colonne["sensible"] = False
    contrats.definir_contrat(racine, id_projet, "villes", contrat_villes)
    return id_projet


@pytest.fixture(scope="module")
def modeles_28(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Les deux projets, construits une fois ; chaque test en reçoit une copie."""
    sortie: dict[str, Path] = {}
    for nom, construire in (("base", construire_base_28), ("sensible", construire_sensible_28)):
        racine = tmp_path_factory.mktemp(nom) / "donnees"
        construire(racine)
        sortie[nom] = racine
    return sortie


@pytest.fixture
def base_28(modeles_28: dict[str, Path], tmp_path: Path) -> ProjetDisque:
    return copie(modeles_28["base"], tmp_path)


@pytest.fixture
def sensible_28(modeles_28: dict[str, Path], tmp_path: Path) -> ProjetDisque:
    return copie(modeles_28["sensible"], tmp_path)


HORS_RELATION = (
    "SELECT v.ville, sum(v.ca) AS ca FROM ventes v JOIN villes vi ON vi.nom = v.ville "
    "GROUP BY v.ville"
)
PETIT_EFFECTIF = "SELECT ville, count(*) AS n FROM ventes GROUP BY ville"


def test_un_arbre_illisible_rend_la_ligne_controles_non_faits_et_la_requete_reussit(
    base_28, monkeypatch
):
    # Bug attrapé : un arbre `None` fait échouer la requête, ou les contrôles s'exécutent quand
    # même (sur un arbre vide), ou la ligne manque et le modèle croit la requête contrôlée.
    base = base_28
    sans_arbre(monkeypatch)

    resultat = reussir(base, HORS_RELATION)

    assert LIGNE_NON_LUE in resultat.texte.split("\n")
    assert ENTETE_28 not in resultat.texte
    assert avertissements(base) == []
    assert meta_p(base)["colonnes_hors_donnees"] == []


def test_un_arbre_illisible_garde_la_regle_de_masquage_apercu_verrouille(sensible_28, monkeypatch):
    # Bug attrapé : la ligne « Contrôles non faits » prend la place de la ligne de masquage, ou
    # l'aperçu n'est plus verrouillé alors que la source porte des colonnes sensibles.
    sans_arbre(monkeypatch)

    resultat = reussir(sensible_28, "SELECT ville, count(*) AS n FROM clients GROUP BY ville")

    texte = resultat.texte
    assert MASQUE in texte
    assert "Quimper" not in texte
    assert "Brest" not in texte
    assert LIGNE_MASQUE in texte.split("\n")
    assert LIGNE_NON_LUE in texte.split("\n")
    assert texte.index(LIGNE_MASQUE) < texte.index(LIGNE_NON_LUE)


def test_un_arbre_illisible_sans_colonne_sensible_laisse_l_apercu_lisible(base_28, monkeypatch):
    # Bug attrapé : un arbre illisible verrouille tout aperçu, même d'un projet sans colonne
    # sensible (le masquage ne verrouille que s'il y a quelque chose à protéger).
    sans_arbre(monkeypatch)

    resultat = reussir(base_28, PETIT_EFFECTIF)

    assert MASQUE not in resultat.texte
    assert LIGNE_MASQUE not in resultat.texte
    assert "Lille,4" in resultat.texte


# --- Spec 38 : garde-fous statistiques et masquage (test_spec_38) ------------------------------
# Sans arbre, toutes les sources sont chargées : le jeu de la spec 38 est repris en entier.


def lignes_simpson(
    *,
    inverser: bool = True,
    baisse_globale: bool = False,
    partiel: bool = False,
    effectif_ordinateur_jan: int = 10,
) -> list[tuple[Any, ...]]:
    """Jeu à deux mois (`2026-01`, `2026-02`) et deux canaux (`mobile`, `ordinateur`).

    Par défaut (`inverser=True`) : le taux global monte (4,17 → 4,87) et chaque canal baisse
    (mobile 3,2 → 3,0 ; ordinateur 6,1 → 5,8).
    """
    if baisse_globale:
        spec = [
            ("2026-01", "mobile", 10, 3.0, 30),
            ("2026-01", "ordinateur", 20, 5.8, 58),
            ("2026-02", "mobile", 20, 3.2, 32),
            ("2026-02", "ordinateur", 10, 6.1, 61),
        ]
    elif partiel:
        spec = [
            ("2026-01", "mobile", 20, 3.2, 32),
            ("2026-01", "ordinateur", 10, 6.0, 60),
            ("2026-02", "mobile", 10, 3.0, 30),
            ("2026-02", "ordinateur", 20, 6.5, 65),
        ]
    elif not inverser:
        spec = [
            ("2026-01", "mobile", 15, 3.0, 30),
            ("2026-01", "ordinateur", 15, 5.5, 55),
            ("2026-02", "mobile", 15, 3.5, 35),
            ("2026-02", "ordinateur", 15, 6.2, 62),
        ]
    else:
        spec = [
            ("2026-01", "mobile", 20, 3.2, 32),
            ("2026-01", "ordinateur", effectif_ordinateur_jan, 6.1, 61),
            ("2026-02", "mobile", 10, 3.0, 30),
            ("2026-02", "ordinateur", 20, 5.8, 58),
        ]
    lignes: list[tuple[Any, ...]] = []
    for mois, canal, n, taux, achats in spec:
        for _ in range(n):
            lignes.append((mois, canal, taux, achats, 1000))
    return lignes


def lignes_mensuelles(
    nb_mois: int,
    *,
    debut: tuple[int, int] = (2025, 1),
    dernier_jour_final: int | None = None,
    decembre_2025_paris: int = 512,
    decembre_2025_lyon: int = 300,
) -> list[tuple[Any, ...]]:
    """Série mensuelle multi-villes (`date`, `ville`, `ca`, `marge`), 2 lignes par ville et mois."""
    annee, mois = debut
    lignes: list[tuple[Any, ...]] = []
    for i in range(nb_mois):
        dernier = calendar.monthrange(annee, mois)[1]
        if i == nb_mois - 1 and dernier_jour_final is not None:
            jour_fin = dernier_jour_final
        else:
            jour_fin = dernier
        d1 = f"{annee:04d}-{mois:02d}-10"
        d2 = f"{annee:04d}-{mois:02d}-{jour_fin:02d}"
        if (annee, mois) == (2025, 12):
            ca_paris, ca_lyon = decembre_2025_paris, decembre_2025_lyon
        else:
            ca_paris, ca_lyon = 200 + 2 * i, 120 + i
        lignes.append((d1, "Paris", ca_paris // 2, 20))
        lignes.append((d2, "Paris", ca_paris - ca_paris // 2, 20))
        lignes.append((d1, "Lyon", ca_lyon // 2, 10))
        lignes.append((d2, "Lyon", ca_lyon - ca_lyon // 2, 10))
        mois += 1
        if mois > 12:
            mois = 1
            annee += 1
    return lignes


VENTES_38: list[tuple[Any, ...]] = [
    (
        i,
        "Paris" if i <= 6 else "Lyon" if i <= 11 else "Lille",
        100 + i,
        10 + i,
        None if i in (1, 8) else 5 + i,  # 2/15 manquants (13,3 % >= 10 %)
    )
    for i in range(1, 16)
]
INCIDENTS_LONGS_38: list[tuple[Any, ...]] = [
    (2 * idx + k, nom + "x" * (60 - len(nom)), 10.0 + k)
    for idx, nom in enumerate(ZONES)
    for k in range(2)
]
INCIDENTS_COURTS_38: list[tuple[Any, ...]] = [
    (2 * idx + k, f"zone-{nom}", 10.0 + k) for idx, nom in enumerate(ZONES) for k in range(2)
]


def lignes_clients_sensibles() -> list[tuple[Any, ...]]:
    """3 lignes à Quimper, 7 à Brest ; `email` et `salaire` sensibles ; `remise` non sensible."""
    return [
        (
            f"client{i}@exemple.fr",
            "Quimper" if i < 3 else "Brest",
            40000 + 1000 * i,
            50 + i,
        )
        for i in range(10)
    ]


def marquer_sensible(p: ProjetDisque, table: str, *noms: str) -> None:
    contrat = contrats.lire_contrat(p.racine, p.id, table)
    for colonne in contrat["colonnes"]:
        if colonne["nom"] in noms:
            colonne["sensible"] = True
    contrats.definir_contrat(p.racine, p.id, table, contrat)


def construire_base_38(racine: Path) -> str:
    id_projet = projets.creer_projet(racine, "Garde fous")["id"]
    conversions = ("mois", "canal", "taux", "achats", "visites")
    deposer(racine, id_projet, "conversions", conversions, lignes_simpson())
    deposer(racine, id_projet, "conversions_saines", conversions, lignes_simpson(inverser=False))
    deposer(
        racine,
        id_projet,
        "canaux_ref",
        ("canal", "equipe"),
        [("mobile", "app"), ("ordinateur", "web")],
    )
    mensuel = ("date", "ville", "ca", "marge")
    deposer(racine, id_projet, "ventes_24m", mensuel, lignes_mensuelles(24))
    deposer(racine, id_projet, "ventes_10m", mensuel, lignes_mensuelles(10, debut=(2026, 1)))
    deposer(racine, id_projet, "ventes_12m", mensuel, lignes_mensuelles(12, debut=(2026, 1)))
    deposer(racine, id_projet, "ventes_13m", mensuel, lignes_mensuelles(13, debut=(2025, 12)))
    deposer(
        racine,
        id_projet,
        "ventes_24m_incomplet",
        mensuel,
        lignes_mensuelles(24, dernier_jour_final=12),
    )
    deposer(racine, id_projet, "ventes", ("id", "ville", "ca", "quantite", "remise"), VENTES_38)
    deposer(racine, id_projet, "incidents_courts", ("id", "zone", "score"), INCIDENTS_COURTS_38)
    deposer(racine, id_projet, "incidents_longs", ("id", "zone", "score"), INCIDENTS_LONGS_38)
    return id_projet


@pytest.fixture(scope="module")
def modele_base_38(tmp_path_factory: pytest.TempPathFactory) -> Path:
    racine = tmp_path_factory.mktemp("base_38") / "donnees"
    construire_base_38(racine)
    return racine


@pytest.fixture
def base_38(modele_base_38: Path, tmp_path: Path) -> ProjetDisque:
    return copie(modele_base_38, tmp_path)


@pytest.fixture
def projet_neuf(tmp_path: Path) -> ProjetDisque:
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Essai 38")["id"]
    return ProjetDisque(racine, id_projet)


class RapportSQL:
    """Enregistre chaque requête SQL lancée sur une connexion DuckDB verrouillée ou non."""

    def __init__(self) -> None:
        self.apres_verrou: list[tuple[str, dict[str, Any]]] = []
        self.hors_verrou: list[str] = []


class ConnexionEspionnee:
    """Enveloppe d'une vraie connexion DuckDB pour observer les requêtes de contrôle."""

    def __init__(self, con: Any, rapport: RapportSQL) -> None:
        self._con = con
        self._rapport = rapport
        self._verrouillee = False

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._con, nom)

    def _observer(self, requete: Any) -> None:
        sql = str(getattr(requete, "query", requete))
        normalise = sql.strip().lower()
        if normalise.startswith("set ") or "json_serialize_sql" in normalise:
            return
        if normalise.startswith("create table "):
            return
        ligne = self._con.execute(
            "SELECT current_setting('enable_external_access'), "
            "current_setting('lock_configuration'), "
            "current_setting('allow_community_extensions')"
        ).fetchone()
        externe, verrou, communautaires = ligne or (True, False, True)
        if verrou:
            self._verrouillee = True
            self._rapport.apres_verrou.append(
                (
                    sql,
                    {
                        "enable_external_access": bool(externe),
                        "lock_configuration": bool(verrou),
                        "allow_community_extensions": bool(communautaires),
                    },
                )
            )
        elif not normalise.startswith("select distinct "):
            # `SELECT DISTINCT` avant le verrou est le préchargement des valeurs sensibles.
            self._rapport.hors_verrou.append(sql)

    def execute(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._observer(requete)
        return self._con.execute(requete, *args, **kwargs)

    def sql(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._observer(requete)
        return self._con.sql(requete, *args, **kwargs)

    def query(self, requete: Any, *args: Any, **kwargs: Any) -> Any:
        self._observer(requete)
        return self._con.query(requete, *args, **kwargs)

    def cursor(self) -> "ConnexionEspionnee":
        return ConnexionEspionnee(self._con.cursor(), self._rapport)

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> "ConnexionEspionnee":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def espionner_duckdb(monkeypatch: pytest.MonkeyPatch) -> RapportSQL:
    rapport = RapportSQL()
    reel = duckdb.connect

    def connect(*args: Any, **kwargs: Any) -> ConnexionEspionnee:
        return ConnexionEspionnee(reel(*args, **kwargs), rapport)

    monkeypatch.setattr(duckdb, "connect", connect)
    return rapport


SIMPSON_AVG = "SELECT mois, avg(taux) AS taux FROM conversions GROUP BY mois ORDER BY mois"


def test_un_arbre_illisible_ne_lance_aucun_controle_statistique(base_38, monkeypatch):
    # Bug attrapé : sans arbre, les contrôles statistiques tournent ou font échouer la requête.
    base = base_38
    monkeypatch.setattr(requetes, "lire_arbre", lambda con, sql: None)
    rapport = espionner_duckdb(monkeypatch)

    resultat = reussir(base, SIMPSON_AVG)

    assert LIGNE_NON_LUE in resultat.texte.split("\n")
    assert avertissements(base) == []
    assert len(rapport.apres_verrou) == 1  # seule la requête de l'utilisateur


# Le cas `saisonnalite` relève du groupe `controles`.
@pytest.mark.parametrize("cas", ["simpson", "effectif"])
def test_une_requete_verrouillee_ne_recoit_aucun_controle_statistique(
    projet_neuf, monkeypatch, cas
):
    # Bug attrapé : les contrôles statistiques tournent sur une requête verrouillée par le masquage
    # (spec 08) et révèlent des segments, des groupes ou des valeurs agrégées dans l'avertissement.
    if cas == "simpson":
        lignes = [(m, c, taux * 1000) for m, c, taux, _, _ in lignes_simpson()]
        deposer(projet_neuf.racine, projet_neuf.id, "t", ("mois", "canal", "salaire"), lignes)
        marquer_sensible(projet_neuf, "t", "salaire")
        sql = "SELECT mois, avg(salaire) * 2 AS s FROM t GROUP BY mois ORDER BY mois"
        interdits = ("mobile", "ordinateur")
    else:
        deposer(
            projet_neuf.racine,
            projet_neuf.id,
            "t",
            ("email", "ville", "salaire", "remise"),
            lignes_clients_sensibles(),
        )
        marquer_sensible(projet_neuf, "t", "email", "salaire")
        sql = "SELECT ville, avg(salaire) * 2 AS s FROM t GROUP BY ville ORDER BY ville"
        interdits = ("Quimper", "Brest")

    rapport = espionner_duckdb(monkeypatch)
    resultat = reussir(projet_neuf, sql)

    assert LIGNE_MASQUE in resultat.texte.split("\n")  # précondition : requête verrouillée
    assert MASQUE in resultat.texte
    assert len(rapport.apres_verrou) == 1, rapport.apres_verrou  # aucune requête de contrôle
    assert {"SENS_INVERSE_PAR_SEGMENT", "SAISONNALITE", "EFFECTIF_ABSENT"}.isdisjoint(
        codes(projet_neuf)
    )
    for mot in interdits:
        assert mot not in resultat.texte, (mot, resultat.texte)


# --- Spec 29 : `lire_analyse` (test_spec_29) ---------------------------------------------------

EVOLUTION = "evolution-par-ville"
ENTETE_CROISSANCE = ("ville", "evolution_pct")
SQL_EVOLUTION = "SELECT ville, evolution_pct FROM croissance ORDER BY ville"
DESCRIPTION_29 = "Variation annuelle par ville"
AVANT_29 = [("Paris", 5.0), ("Lyon", 12.0), ("Lille", 3.0)]
FRAGMENTS_SENSIBLES_29 = ("marchal", "brunet", "garnier", "lemaire", "@exemple")
CSV_CLIENTS_29 = (
    b"email,ville,salaire,ca\n"
    b"zoe.marchal@exemple.fr,Quimper,48213,10\n"
    b"leo.brunet@exemple.fr,Quimper,51977,20\n"
    b"ines.garnier@exemple.fr,Brest,39751,30\n"
    b"hugo.lemaire@exemple.fr,Brest,44059,40\n"
)
SQL_CONTACTS = "SELECT ville, email, ca FROM clients ORDER BY ca"


def lire_analyse(racine: Path, projet: str, analyse: str) -> dict[str, Any]:
    return importlib.import_module("constat.requetes").lire_analyse(racine, projet, analyse)


def csv_de_29(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    sortie = [",".join(entete), *(",".join(str(v) for v in ligne) for ligne in lignes)]
    return ("\n".join(sortie) + "\n").encode("utf-8")


def cellules_du_tableau(analyse: dict[str, Any]) -> list[str]:
    """Toutes les cellules d'un tableau rendu, lignes en dictionnaires ou en listes."""
    sortie: list[str] = []
    for ligne in analyse["lignes"]:
        valeurs = ligne.values() if isinstance(ligne, dict) else ligne
        sortie.extend(str(v) for v in valeurs)
    return sortie


def nombres_du_tableau(analyse: dict[str, Any]) -> set[float]:
    sortie: set[float] = set()
    for cellule in cellules_du_tableau(analyse):
        try:
            sortie.add(float(cellule))
        except ValueError:
            continue
    return sortie


class Projet29:
    """Un projet construit par l'interface publique dans `racine`."""

    def __init__(self, racine: Path, nom: str = "Ventes") -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, nom)["id"]

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def deposer(self, table: str, entete: Sequence[str], valeurs: Sequence[Sequence[Any]]) -> dict:
        contenu = csv_de_29(entete, valeurs)
        return projets.ajouter_source(self.racine, self.id, f"{table}.csv", contenu)

    def interroger(self, id_analyse: str, sql: str, description: str = DESCRIPTION_29) -> None:
        resultat = importlib.import_module("constat.requetes").interroger(
            self.racine, self.id, sql, id_analyse, description
        )
        assert resultat.ok, resultat.texte


def marquer_sensibles_29(p: Projet29, *noms: str, table: str = "clients") -> None:
    contrat = contrats.lire_contrat(p.racine, p.id, table)
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in noms
    contrats.definir_contrat(p.racine, p.id, table, contrat)


@pytest.fixture
def clients_sans_support(tmp_path: Path) -> Projet29:
    """Projet `clients` sans support : de quoi lire des analyses sans kit-charts."""
    p = Projet29(tmp_path / "donnees", "Clients")
    projets.ajouter_source(p.racine, p.id, "clients.csv", CSV_CLIENTS_29)
    marquer_sensibles_29(p, "email", "salaire")
    return p


def sans_fragments(texte: str) -> bool:
    bas = texte.lower()
    return not any(f in bas for f in FRAGMENTS_SENSIBLES_29)


def test_lire_analyse_rend_sql_description_choix_et_tableau_d_une_analyse_du_projet(tmp_path):
    # Bug attrapé : la lecture d'une analyse de la conversation ne rend que le CSV (le lecteur ne
    # voit pas la requête) ou lit une autre analyse.
    p = Projet29(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, AVANT_29)
    p.interroger(EVOLUTION, SQL_EVOLUTION)
    p.interroger("autre", "SELECT ville FROM croissance ORDER BY ville", "Autre")

    resultat = lire_analyse(p.racine, p.id, EVOLUTION)

    assert resultat["id"] == EVOLUTION
    assert resultat["sql"] == SQL_EVOLUTION
    assert resultat["description"] == DESCRIPTION_29
    assert isinstance(resultat["choix"], dict)
    assert nombres_du_tableau(resultat) == {3.0, 12.0, 5.0}


def test_lire_analyse_d_une_analyse_inconnue_est_refuse_sans_chemin(tmp_path):
    # Bug attrapé : FileNotFoundError qui cite un chemin du poste.
    p = Projet29(tmp_path / "donnees")
    p.deposer("croissance", ENTETE_CROISSANCE, AVANT_29)

    with pytest.raises(ErreurProjet) as refus:
        lire_analyse(p.racine, p.id, "inconnue")

    assert str(p.racine) not in str(refus.value)


def test_lire_analyse_masque_les_valeurs_d_une_colonne_sensible(clients_sans_support):
    # Bug attrapé : l'étape « Voir le résultat » de la conversation déplie le CSV entier, adresses
    # comprises.
    p = clients_sans_support
    p.interroger("contacts", SQL_CONTACTS, "Contacts")

    resultat = lire_analyse(p.racine, p.id, "contacts")

    cellules = cellules_du_tableau(resultat)
    assert sans_fragments(json.dumps(resultat, ensure_ascii=False))
    assert MASQUE in cellules
    assert {"Brest", "Quimper", "10", "40"} <= set(cellules)


def test_lire_analyse_verrouille_tout_le_tableau_quand_la_requete_calcule_sur_une_colonne_sensible(
    clients_sans_support,
):
    # Bug attrapé : seules les colonnes citées nommément sont masquées : `upper(email)` sort en
    # clair (même règle que l'aperçu, spec 08).
    p = clients_sans_support
    p.interroger("majuscules", "SELECT upper(email) AS e, ville, ca FROM clients", "Majuscules")

    resultat = lire_analyse(p.racine, p.id, "majuscules")

    cellules = cellules_du_tableau(resultat)
    assert cellules
    assert set(cellules) == {MASQUE}


def test_lire_analyse_masque_une_colonne_devenue_sensible_apres_le_calcul(clients_sans_support):
    # Bug attrapé : le verrou est lu dans la méta de l'analyse au lieu d'être recalculé depuis le
    # SQL et le contrat du moment.
    p = clients_sans_support
    p.interroger("ca-par-ville", "SELECT ville, ca FROM clients ORDER BY ca", "CA")
    marquer_sensibles_29(p, "email", "salaire", "ca")

    resultat = lire_analyse(p.racine, p.id, "ca-par-ville")

    cellules = cellules_du_tableau(resultat)
    assert {"Quimper", "Brest"} <= set(cellules)
    assert not {"10", "20", "30", "40"} & set(cellules)
    assert MASQUE in cellules


def test_lire_analyse_verrouille_le_tableau_quand_la_requete_ne_se_lit_pas(clients_sans_support):
    # Bug attrapé : sans arbre, le tableau sort en clair : la règle de la spec 08 (sans arbre,
    # verrouillé) ne vaut que pour l'aperçu.
    p = clients_sans_support
    (p.dossier / "analyses").mkdir(exist_ok=True)
    (p.dossier / "analyses" / "illisible.csv").write_text("ville,ca\nQuimper,10\nBrest,30\n")
    (p.dossier / "analyses" / "illisible.json").write_text(
        json.dumps({"sql": "SELEC ville, ca FROM clients", "description": "x"})
    )

    resultat = lire_analyse(p.racine, p.id, "illisible")

    assert set(cellules_du_tableau(resultat)) == {MASQUE}


# --- Spec 32 : journal des requêtes (test_spec_32) ---------------------------------------------

ID_PROJET_32 = "journal"
SUPPORT_32 = "bilan-des-ventes"
COMMENTAIRE_32 = "sections[0].diapositives[0].commentaire"
VILLES_32 = ["Quimperlé-7391", "Morlaix-4482", "Vannes-5527"]
CA_32 = {"Quimperlé-7391": [1867530, 1901234], "Morlaix-4482": [2750913, 2688001]}
CA_32["Vannes-5527"] = [3319457, 3250666]
LIGNES_VENTES_32 = [(v, f"2026-0{m + 1}", CA_32[v][m]) for v in VILLES_32 for m in range(2)]
PAR_VILLE_32 = (
    "SELECT ville, sum(ca) AS total_marqueursqlzz FROM ventes GROUP BY ville ORDER BY ville"
)
DESCRIPTION_32 = "Description marqueurdescriptionzz du CA par ville."
SQL_VIDE_32 = "SELECT ville FROM ventes WHERE ville = 'Nulle-part'"
MARQUEURS_DONNEES = [
    *VILLES_32,
    "1867530",
    "3250666",
    "marqueursqlzz",
    "marqueurdescriptionzz",
    "zzcommentairezz",
    "zzconclusionzz",
    "zzreecritzz",
    "marqueuradressezz",
]
DEMANDE_32: dict[str, Any] = {
    "titre": "Bilan des ventes",
    "sous_titre": "Premier trimestre",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ca-par-ville",
                    "titre": "Quimperlé mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Quimperlé reste devant zzcommentairezz.",
                }
            ],
        }
    ],
    "conclusion": ["Renforcer Vannes zzconclusionzz"],
}


class ProjetJournal:
    """Le projet `journal` : une source `ventes` aux données reconnaissables."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Journal")["id"]
        assert self.id == ID_PROJET_32
        projets.ajouter_source(
            self.racine, self.id, "ventes.csv", csv_de(("ville", "mois", "ca"), LIGNES_VENTES_32)
        )

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    @property
    def fichier(self) -> Path:
        return self.dossier / "journal.jsonl"

    def interroger(self, sql: str = PAR_VILLE_32, id_: str = "ca-par-ville") -> Any:
        return requetes.interroger(self.racine, self.id, sql, id_, DESCRIPTION_32)

    def evenements(self) -> list[dict[str, Any]]:
        if not self.fichier.exists():
            return []
        lignes = self.fichier.read_text(encoding="utf-8").splitlines()
        return [json.loads(ligne) for ligne in lignes if ligne.strip()]

    def du_type(self, type_: str) -> list[dict[str, Any]]:
        return [e for e in self.evenements() if e["type"] == type_]

    def composer(self, demande: dict[str, Any] | None = None) -> Any:
        return supports.composer(self.racine, self.id, copy.deepcopy(demande or DEMANDE_32))


@pytest.fixture
def projet_journal(racine: Path) -> ProjetJournal:
    """Une source déposée, aucune analyse, aucun journal."""
    p = ProjetJournal(racine)
    assert not p.fichier.exists()
    return p


def scenario_prive(p: ProjetJournal, avec_support: bool) -> None:
    """Une requête, des refus, un avis, et un support puis une réécriture."""
    assert p.interroger().ok
    p.interroger(SQL_VIDE_32, "refus-vide")
    p.interroger("SELEC ville", "refus-sql")
    p.composer({**DEMANDE_32, "conclusion": ["Quimperlé fait 999 millions zzconclusionzz"]})
    build_graphe_projet(p.racine).invoke(
        {
            "action": "donner_avis",
            "projet": p.id,
            "fil": "fil-prive",
            "message": "message-1",
            "avis": "haut",
            "motif": "",
            "cible": "reponse",
        }  # type: ignore[arg-type]
    )
    if avec_support:
        assert p.composer().ok
        supports.modifier_textes(
            p.racine,
            p.id,
            SUPPORT_32,
            1,
            [{"chemin": COMMENTAIRE_32, "texte": "Quimperlé garde la tête zzreecritzz."}],
        )


def verifier_confidentialite(p: ProjetJournal) -> None:
    brut = p.fichier.read_text(encoding="utf-8")
    for marqueur in MARQUEURS_DONNEES:
        assert marqueur not in brut, marqueur
    assert "SELECT" not in brut.upper()
    assert " FROM " not in brut.upper()


# `lecture_seule` retiré : le journal lève la même `OSError` que pour `dossier`, hors de
# `requetes.py` (même chemin dans `interroger`).
@pytest.fixture(params=["dossier"])
def journal_inecrivable(request, projet_journal: ProjetJournal) -> ProjetJournal:
    """Un `journal.jsonl` sur lequel l'ajout échoue : un dossier."""
    projet_journal.fichier.mkdir()
    return projet_journal


@pytest.mark.parametrize(
    ("motif", "sql", "id_"),
    [
        ("vide", SQL_VIDE_32, "refus-vide"),
        ("sql", "SELEC ville FROM ventes", "refus-sql"),
        ("id", PAR_VILLE_32, "Id Invalide!"),
    ],
)
def test_interroger_refuse_ecrit_refus_requete_avec_son_motif(projet_journal, motif, sql, id_):
    # Bug attrapé : un refus non journalisé, ou un motif libre (texte de l'erreur, qui peut
    # citer une valeur) au lieu du code fixe.
    resultat = projet_journal.interroger(sql, id_)

    assert not resultat.ok
    (evenement,) = projet_journal.evenements()
    assert evenement["type"] == "refus_requete"
    assert evenement["details"] == {"motif": motif}


def test_interroger_trop_de_lignes_ecrit_le_motif_trop_de_lignes(projet_journal, monkeypatch):
    # Bug attrapé : le refus pour trop de lignes est confondu avec `sql` ou n'est pas noté.
    projet = projet_journal
    monkeypatch.setattr(config, "MAX_LIGNES_ANALYSE", 2)

    resultat = projet.interroger("SELECT ville, mois, ca FROM ventes", "trop-de-lignes")

    assert not resultat.ok
    assert [e["details"] for e in projet.du_type("refus_requete")] == [{"motif": "trop_de_lignes"}]


def test_apres_requete_refus_et_avis_le_journal_ne_contient_aucune_donnee_du_projet(
    projet_journal,
):
    # Bug attrapé : une valeur de cellule, un SQL, une description ou un texte de support copiés
    # dans `details` « pour faciliter le rejeu ».
    projet = projet_journal
    scenario_prive(projet, avec_support=False)

    assert {e["type"] for e in projet.evenements()} >= {"requete", "refus_requete", "avis"}
    verifier_confidentialite(projet)


def test_un_journal_inecrivable_ne_fait_pas_echouer_interroger(journal_inecrivable):
    # Bug attrapé : l'`OSError` du journal remonte et fait échouer l'analyse.
    reussite = journal_inecrivable.interroger()
    refus = journal_inecrivable.interroger(SQL_VIDE_32, "refus-vide")

    assert reussite.ok
    assert (journal_inecrivable.dossier / "analyses" / "ca-par-ville.csv").is_file()
    assert not refus.ok
    assert "Refusé" in refus.texte


def test_une_requete_interrompue_par_le_delai_ecrit_le_motif_delai(projet_journal):
    # Bug attrapé : un délai dépassé est noté `sql` ou `autre`, et le journal ne dit plus qu'une
    # requête était trop lente.
    projet = projet_journal
    resultat = requetes.interroger(
        projet.racine,
        projet.id,
        "SELECT count(*) AS n FROM range(100000000000)",
        "lente",
        DESCRIPTION_32,
        delai_s=0.3,
    )

    assert not resultat.ok
    assert [e["details"] for e in projet.du_type("refus_requete")] == [{"motif": "delai"}]


# --- Spec 40 : un refus n'entre pas dans les analyses du fil (test_spec_40) --------------------

SQL_PAR_VILLE_40 = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
SQL_VIDE_40 = "SELECT ville, ca FROM ventes WHERE ville = 'Inexistante'"


def fil(nom: str = "fil-40") -> RunnableConfig:
    return {"configurable": {"thread_id": nom}}


def question(texte: str, id_projet: str | None) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": id_projet}


def ecrire_analyse_sur_disque(
    racine: Path,
    id_projet: str,
    id_analyse: str,
    entete: Sequence[str],
    lignes: Sequence[Sequence[Any]],
    sql: str = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC",
    description: str = "Analyse existante",
) -> None:
    dossier = racine / "projets" / id_projet / "analyses"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{id_analyse}.csv").write_bytes(csv_de(entete, lignes))
    (dossier / f"{id_analyse}.json").write_text(
        json.dumps({"sql": sql, "description": description}, ensure_ascii=False),
        encoding="utf-8",
    )


def etat_du_fil(graphe: Any, config_fil: RunnableConfig) -> dict[str, Any]:
    return dict(graphe.get_state(config_fil).values)


def chiffres_du_tour(graphe: Any, config_fil: RunnableConfig) -> dict[str, Any]:
    etat = etat_du_fil(graphe, config_fil)
    assert "chiffres_du_tour" in etat, f"clé `chiffres_du_tour` absente de l'état : {list(etat)}"
    valeur = etat["chiffres_du_tour"]
    assert isinstance(valeur, dict), f"`chiffres_du_tour` doit être un dict, reçu {valeur!r}"
    return valeur


def appel_interroger(
    appel_outil: Any,
    id_analyse: str = "ca-par-ville",
    sql: str = SQL_PAR_VILLE_40,
    description: str = "CA par ville",
) -> AIMessage:
    return appel_outil("interroger", {"sql": sql, "id": id_analyse, "description": description})


def test_un_interroger_refuse_n_ajoute_rien_a_analyses_du_fil(
    projet, faux_modele, appel_outil, reponse
):
    # Bug attrapé : `analyses_du_fil` enregistre l'id depuis l'appel d'outil sans vérifier le
    # statut de retour : un `interroger` refusé sur un id déjà présent sur disque le ferait entrer
    # dans le fil et prouver ses anciens chiffres.
    ecrire_analyse_sur_disque(
        projet.racine, projet.id, "preexistante", ("ville", "ca"), [("Nice", 777)]
    )
    modele = faux_modele(
        appel_interroger(appel_outil, "preexistante", SQL_VIDE_40, "Vide"),
        appel_interroger(appel_outil, "cassee", "SELEC ville FROM ventes", "Syntaxe invalide"),
        appel_interroger(appel_outil, "ID_INVALIDE", SQL_PAR_VILLE_40, "Id invalide"),
        reponse("Nice fait 777."),
    )
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)

    agent.invoke(question("Cherche Nice.", projet.id), fil())

    etat = etat_du_fil(agent, fil())
    retours = [m for m in etat["messages"] if isinstance(m, ToolMessage)]
    assert len(retours) == 3 and all(m.status == "error" for m in retours)
    assert etat.get("analyses_du_fil", []) == []
    (nombre,) = chiffres_du_tour(agent, fil())["nombres"]
    assert (nombre["nombre"], nombre["etat"]) == ("777", "absent")


# --- Spec 55 : composition d'une analyse masquée (test_spec_55_rendu) --------------------------

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
TITRE_NEUTRE = "Les ventes progressent"


def table(colonnes: list[str], *lignes: list[Any]) -> Table:
    """Une table d'analyse comme le CSV figé : cellules en chaînes, vide pour NULL."""
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def diapo(analyse: str | None = "a", **champs: Any) -> dict[str, Any]:
    return {
        "analyse": analyse,
        "titre": TITRE_NEUTRE,
        "polarite": "HIGHER_IS_BETTER",
        **champs,
    }


def demande(*diapositives: dict[str, Any]) -> DemandeSupport:
    return DemandeSupport.model_validate(
        {
            "titre": "Bilan commercial",
            "sous_titre": "Exercice en cours",
            "sections": [{"titre": "Ventes", "diapositives": list(diapositives)}],
            "conclusion": ["Renforcer le réseau."],
        }
    )


def graphique(tables: dict[str, Table], titre: str = TITRE_NEUTRE, **options: Any) -> dict:
    """Le graphique de la seule analyse de `tables`, sur une diapositive de ce titre."""
    (id_analyse,) = tables
    rendu = importlib.import_module("constat.rendu").resoudre(
        demande=demande(diapo(id_analyse, titre=titre)),
        tables=tables,
        contrats=options.get("contrats") or {},
        metriques=[],
        regles=options.get("regles") or SANS_MASQUE,
        marque=None,
        compositions=options.get("compositions"),
    )
    preuves = [d for d in rendu["diapositives"] if d["gabarit"] == "preuve"]
    return next(g for d in preuves for g in d["graphiques"])


@pytest.fixture
def clients_55(tmp_path: Path) -> Path:
    """Projet dont la source `clients` a une colonne sensible (`prenom`, par le contrat
    prérempli). Les règles se calculent par `requetes.masquage`, sans rien mocker."""
    dossier = tmp_path.resolve() / "projet"
    (dossier / "sources").mkdir(parents=True)
    (dossier / "sources" / "clients.csv").write_text(
        "prenom,ville,ca\nAlice,Lyon,10\nBruno,Paris,20\nChloe,Lille,30\n", encoding="utf-8"
    )
    profil = {
        "table": "clients",
        "fichier": "clients.csv",
        "lignes": 3,
        "colonnes": [
            {"nom": "prenom", "type": "texte", "manquants": 0, "distincts": 3},
            {"nom": "ville", "type": "texte", "manquants": 0, "distincts": 3},
            {"nom": "ca", "type": "nombre", "manquants": 0, "distincts": 3},
        ],
    }
    (dossier / "sources" / "clients.profil.json").write_text(json.dumps(profil), encoding="utf-8")
    assert contrats.colonnes_sensibles(dossier, "clients") == ["prenom"]
    return dossier


def test_une_analyse_verrouillee_passe_en_tableau_sans_mise_en_avant(clients_55: Path) -> None:
    # Bug attrapé : `regles.verrouillees` ignoré, un graphique dessiné sur des valeurs
    # sensibles calculées et la valeur citée par le titre mise en avant.
    clients = clients_55
    sql = "SELECT upper(prenom) AS p, sum(ca) AS ca FROM clients GROUP BY 1"
    regles = requetes.masquage(clients, {"ca-client": sql})
    assert "ca-client" in regles.verrouillees
    t = table(["p", "ca"], ["ALICE", 10], ["BRUNO", 20], ["CHLOE", 30])
    c = {"clients": contrats.contrat_de(clients, "clients")}
    g = graphique({"ca-client": t}, titre="ALICE mène les ventes", regles=regles, contrats=c)
    assert g["candidates"] == ["tableau"]
    assert g["composition"] == "tableau"
    assert g["mise_en_avant"] is None


def test_une_colonne_sensible_renommee_par_un_alias_passe_en_tableau(clients_55: Path) -> None:
    # Bug attrapé : la colonne sensible cherchée par son nom au contrat (`prenom`) ; renommée
    # `client` par la requête, elle échapperait à la règle et son prénom serait mis en avant.
    clients = clients_55
    sql = "SELECT prenom AS client, sum(ca) AS ca FROM clients GROUP BY prenom"
    regles = requetes.masquage(clients, {"ca-par-client": sql})
    assert "ca-par-client" not in regles.verrouillees
    assert "Alice" in regles.valeurs
    t = table(["client", "ca"], ["Alice", 10], ["Bruno", 20], ["Chloe", 30])
    c = {"clients": contrats.contrat_de(clients, "clients")}
    g = graphique({"ca-par-client": t}, titre="Alice mène les ventes", regles=regles, contrats=c)
    assert g["candidates"] == ["tableau"]
    assert g["composition"] == "tableau"
    assert g["mise_en_avant"] is None


def test_une_analyse_sans_colonne_sensible_d_un_projet_sensible_reste_un_graphique(
    clients_55: Path,
) -> None:
    # Bug attrapé : tout passe en `tableau` dès qu'une source du projet a une colonne sensible.
    clients = clients_55
    sql = "SELECT ville, sum(ca) AS ca FROM clients GROUP BY ville"
    regles = requetes.masquage(clients, {"ca-par-ville": sql})
    assert "ca-par-ville" not in regles.verrouillees
    t = table(["ville", "ca"], ["Lyon", 10], ["Paris", 20], ["Lille", 30])
    c = {"clients": contrats.contrat_de(clients, "clients")}
    g = graphique({"ca-par-ville": t}, titre="Lyon mène les ventes", regles=regles, contrats=c)
    assert g["candidates"] == ["barres", "barres_classees", "anneau", "tableau"]
    assert g["mise_en_avant"] == "Lyon"


def test_une_composition_imposee_ne_contourne_pas_le_masquage(clients_55: Path) -> None:
    # Bug attrapé : une composition de rejeu appliquée sans repasser par les candidates.
    clients = clients_55
    sql = "SELECT prenom AS client, sum(ca) AS ca FROM clients GROUP BY prenom"
    regles = requetes.masquage(clients, {"ca-par-client": sql})
    t = table(["client", "ca"], ["Alice", 10], ["Bruno", 20], ["Chloe", 30])
    chemin = "sections[0].diapositives[0].graphiques[0]"
    g = graphique({"ca-par-client": t}, regles=regles, compositions={chemin: "barres"})
    assert g["composition"] == "tableau"
