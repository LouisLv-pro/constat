"""Contrat de données d'une source (specs 08, 25, 32, 39, 53), sans modèle.

Préremplissage par règle (rôle, agrégation, additivité, « sensible »), fusion au redépôt, clé
proposée et choisie, origine de chaque champ, validation de `definir_contrat` (rien d'écrit en cas
de refus), confirmation, export ODCS. Les projets sont construits par l'interface publique.

Source de base, `stocks` (6 lignes) : `date` (1er de chaque mois, 3 mois), `entrepot` (Nord,
Sud), `stock`, `taux_rupture`, `ca`. Seule la paire (`date`, `entrepot`) est unique ; `stock` est
semi-additif sur `date`, `taux_rupture` non additif (moyenne), `ca` additif.

En fin de fichier, des tests que la couverture rattache à ce module : redépôt d'un même fichier
(specs 22 et 27), forme des valeurs et index (spec 24), détection des types `montant` et
`pourcentage` (spec 39), plafond de colonnes d'un dépôt.
"""

import csv
import io
import itertools
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from constat import (
    config,
    connaissances,
    contrats,
    projets,
    relations,
    requetes,
    valeurs,
)
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

ROLES = {"mesure", "dimension", "date", "identifiant", "autre"}
CHAMPS_SUIVIS = ("role", "agregation", "sensible")
CHAMPS_SUIVIS_MESURE = ("role", "agregation", "additivite", "sensible")

STOCKS_ENTETE = ("date", "entrepot", "stock", "taux_rupture", "ca")
STOCKS: list[tuple[Any, ...]] = [
    ("2026-01-01", "Nord", 120, 0.05, 10),
    ("2026-01-01", "Sud", 80, 0.10, 10),
    ("2026-02-01", "Nord", 110, 0.04, 20),
    ("2026-02-01", "Sud", 90, 0.12, 20),
    ("2026-03-01", "Nord", 130, 0.03, 30),
    ("2026-03-01", "Sud", 70, 0.15, 30),
]
CLE_STOCKS = ["date", "entrepot"]

# Ventes : `ca` et `cout_livraison` ont des valeurs répétées.
CSV_VENTES = (
    b"ville,mois,ca,cout_livraison\n"
    b"Paris,2026-01,150,12\n"
    b"Paris,2026-02,150,14\n"
    b"Lyon,2026-01,100,12\n"
    b"Lyon,2026-02,110,9\n"
    b"Lille,2026-01,60,9\n"
    b"Lille,2026-02,60,14\n"
)
CSV_VILLES = b"id,nom_ville\n1,Paris\n2,Lyon\n3,Lille\n4,Nantes\n"
CSV_EXPORT = (
    b"ville_id,jour,commercial,ca\n"
    b"1,2026-01-05,Alice,10\n"
    b"1,2026-01-06,Alice,10\n"
    b"2,2026-01-05,Bruno,20\n"
    b"3,2026-01-06,Bruno,20\n"
)
RELATION = {"de": "ventes.ville_id", "vers": "villes.id"}
DOCUMENTEE = {"libelle": "Libellé", "description": "Description"}


# --- Outils communs -----------------------------------------------------------------------------


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


def csv_de(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def deposer(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> dict:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))


def creer(racine: Path, nom: str = "Ventes", sources: dict[str, bytes] | None = None) -> str:
    """Projet neuf (id dérivé du nom) et ses sources, déposées par `ajouter_source`."""
    id_projet = projets.creer_projet(racine, nom)["id"]
    for table, contenu in (sources or {}).items():
        projets.ajouter_source(racine, id_projet, f"{table}.csv", contenu)
    return id_projet


def dossier(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def profil_ecrit(racine: Path, id_projet: str, table: str) -> dict:
    chemin = dossier(racine, id_projet) / "sources" / f"{table}.profil.json"
    return json.loads(chemin.read_text(encoding="utf-8"))


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def col(contrat: dict, nom: str) -> dict:
    return next(c for c in contrat["colonnes"] if c["nom"] == nom)


def sans_origine_du_libelle(colonne: dict) -> dict:
    """La colonne sans `origines.libelle`, notée par le code quand le libellé change (spec 55)."""
    origines = {k: v for k, v in (colonne.get("origines") or {}).items() if k != "libelle"}
    return {**colonne, "origines": origines}


def vide(valeur: Any) -> bool:
    return valeur in ("", None)


def profil(*colonnes: dict, lignes: int = 10, table: str = "t") -> dict:
    """Profil au format de la spec 01, écrit à la main pour les fonctions pures."""
    return {"table": table, "fichier": f"{table}.csv", "lignes": lignes, "colonnes": list(colonnes)}


def nombre(nom: str, distincts: int = 4) -> dict:
    return {
        "nom": nom,
        "type": "nombre",
        "manquants": 0,
        "distincts": distincts,
        "min": 1,
        "max": 9,
        "moyenne": 4.5,
        "polarite": None,
        "polarite_a_confirmer": False,
    }


def texte(nom: str, distincts: int = 3) -> dict:
    return {
        "nom": nom,
        "type": "texte",
        "manquants": 0,
        "distincts": distincts,
        "exemples": ["a", "b", "c"][:distincts],
    }


def date_(nom: str) -> dict:
    return {
        "nom": nom,
        "type": "date",
        "manquants": 0,
        "distincts": 3,
        "min": "2026-01-01",
        "max": "2026-03-01",
    }


def valeurs_sans_origines(contrat: dict) -> dict:
    """Le contrat sans ses origines : ce que `confirmer` ne doit jamais changer."""
    sans = {k: v for k, v in contrat.items() if k != "origine_cle"}
    sans["colonnes"] = [
        {k: v for k, v in c.items() if k != "origines"} for c in contrat["colonnes"]
    ]
    return sans


def champs_suivis(colonne: dict) -> tuple[str, ...]:
    return CHAMPS_SUIVIS_MESURE if colonne["role"] == "mesure" else CHAMPS_SUIVIS


def origines_de(colonne: dict) -> dict[str, str]:
    return {k: colonne["origines"][k] for k in champs_suivis(colonne)}


def toutes_a(contrat: dict, origine: str) -> bool:
    return contrat["origine_cle"] == origine and all(
        set(origines_de(c).values()) == {origine} for c in contrat["colonnes"]
    )


def reussite(sortie: dict) -> Any:
    assert sortie["ok"] is True, sortie
    assert sortie["erreur"] is None
    return sortie["resultat"]


def proprietes(liste: list[dict]) -> dict[str, Any]:
    return {p["property"]: p["value"] for p in liste}


def champs_vides(valeur: Any, chemin: str = "") -> list[str]:
    if valeur in ("", None) or valeur == [] or valeur == {}:
        return [chemin or "(racine)"]
    if isinstance(valeur, dict):
        return [v for k, s in valeur.items() for v in champs_vides(s, f"{chemin}.{k}")]
    if isinstance(valeur, list):
        return [v for i, s in enumerate(valeur) for v in champs_vides(s, f"{chemin}[{i}]")]
    return []


def cle_unique_du_profil(racine: Path, id_projet: str, table: str = "stocks") -> Any:
    ouvert = projets.ouvrir_projet(racine, id_projet)
    lu = next(s for s in ouvert["sources"] if s["table"] == table)
    assert lu["cle_unique"] == profil_ecrit(racine, id_projet, table)["cle_unique"]
    return lu["cle_unique"]


@pytest.fixture
def stocks(racine: Path) -> str:
    """Projet `stocks` avec la source `stocks` déposée."""
    id_projet = projets.creer_projet(racine, "Stocks")["id"]
    deposer(racine, id_projet, "stocks", STOCKS_ENTETE, STOCKS)
    return id_projet


# --- Préremplissage (fonctions pures) -----------------------------------------------------------


def test_le_role_prerempli_suit_le_type_les_mots_du_nom_et_les_valeurs_distinctes():
    # Bug attrapé : une date hors du rôle `date` ; un nombre aux valeurs toutes distinctes pris
    # pour un identifiant (le nom seul décide) ; un mot cherché comme sous-chaîne (`idee`) ; un
    # texte aux valeurs toutes distinctes laissé en dimension.
    def role(colonne: dict) -> str:
        return col(contrats.preremplir(profil(colonne, lignes=10)), colonne["nom"])["role"]

    assert role(date_("jour")) == "date"
    assert role(nombre("montant", distincts=4)) == "mesure"
    assert role(nombre("ca", distincts=10)) == "mesure"
    assert role(texte("ville", distincts=3)) == "dimension"
    assert role(texte("reference", distincts=10)) == "identifiant"
    for nom in ["id", "code", "num", "annee", "ville_id", "code_postal", "NUM_facture", "Année"]:
        assert role(nombre(nom)) == "identifiant", nom
    for nom in ["idee", "valide", "numerique"]:
        assert role(nombre(nom)) == "mesure", nom


# Mots qui font (True) ou non (False) d'un nombre un identifiant, avec leurs graphies.
MOTS_DU_NOM = {
    "id": True,
    "ID": True,
    "code": True,
    "Code": True,
    "num": True,
    "NUM": True,
    "annee": True,
    "Année": True,
    "ANNÉE": True,
    "idee": False,
    "valide": False,
    "numerique": False,
    "codex": False,
    "annees": False,
    "ville": False,
    "facture": False,
    "postal": False,
    "ca": False,
}


@given(
    mots_du_nom=st.lists(st.sampled_from(sorted(MOTS_DU_NOM)), min_size=1, max_size=3),
    separateur=st.sampled_from(["_", " ", "-", "."]),
)
def test_un_nombre_est_un_identifiant_si_et_seulement_si_un_mot_de_son_nom_en_est_un(
    mots_du_nom, separateur
):
    # Bug attrapé : le mot cherché comme sous-chaîne (`codex`, `annees`), la casse ou l'accent
    # gardés (`ANNÉE`), un seul séparateur reconnu.
    nom = separateur.join(mots_du_nom)
    attendu = "identifiant" if any(MOTS_DU_NOM[m] for m in mots_du_nom) else "mesure"

    contrat = contrats.preremplir(profil(nombre(nom), lignes=10))

    assert col(contrat, nom)["role"] == attendu


def test_l_agregation_suit_le_nom_d_une_mesure_et_hors_mesure_vaut_aucune_sans_additivite():
    # Bug attrapé : `moyenne` oublié pour un mot de la règle ; une agrégation ou une additivité
    # posée sur une colonne qui n'est pas une mesure.
    for nom, attendue in [
        ("ca", "somme"),
        ("taux_marge", "moyenne"),
        ("prix_unitaire", "moyenne"),
        ("panier_moyen", "moyenne"),
        ("pct_retour", "moyenne"),
        ("part_marche", "moyenne"),
    ]:
        colonne = col(contrats.preremplir(profil(nombre(nom), lignes=10)), nom)
        assert (colonne["role"], colonne["agregation"]) == ("mesure", attendue), nom

    contrat = contrats.preremplir(
        profil(texte("ville"), date_("jour"), nombre("id"), texte("taux_label", 10), nombre("ca"))
    )

    assert {c["nom"]: c["agregation"] for c in contrat["colonnes"]} == {
        "ville": "aucune",
        "jour": "aucune",
        "id": "aucune",
        "taux_label": "aucune",
        "ca": "somme",
    }
    assert col(contrat, "ca")["additivite"] == "additive"
    for nom in ("ville", "jour", "id"):
        assert "additivite" not in col(contrat, nom), nom
        assert "non_additive_sur" not in col(contrat, nom), nom


ADDITIVITES_PREREMPLIES: list[tuple[tuple[dict, ...], str, str, str | None]] = [
    ((nombre("taux_marge"),), "taux_marge", "non_additive", None),
    ((nombre("prix_unitaire"),), "prix_unitaire", "non_additive", None),
    ((nombre("ca"),), "ca", "additive", None),
    ((nombre("stock"), date_("jour")), "stock", "semi_additive", "jour"),
    ((date_("jour"), nombre("Stock_final")), "Stock_final", "semi_additive", "jour"),
    ((date_("jour"), nombre("solde_compte")), "solde_compte", "semi_additive", "jour"),
    ((date_("jour"), nombre("encours_clients")), "encours_clients", "semi_additive", "jour"),
    ((date_("jour"), nombre("effectif")), "effectif", "semi_additive", "jour"),
    ((date_("jour"), nombre("inventaire_fin")), "inventaire_fin", "semi_additive", "jour"),
    ((nombre("stock"), date_("livraison"), date_("jour")), "stock", "semi_additive", "livraison"),
    ((nombre("stock"), texte("magasin")), "stock", "additive", None),
    ((date_("jour"), nombre("stockage")), "stockage", "additive", None),
    ((date_("jour"), nombre("stock_moyen")), "stock_moyen", "non_additive", None),
]


def test_le_preremplissage_de_l_additivite_suit_la_regle():
    # Bug attrapé : un mot cherché dans le nom comme sous-chaîne (`stockage`), la date prise sans
    # lire le rôle, la première date du fichier non respectée, `moyenne` testée après `stock`, un
    # mot de stock oublié (`solde`, `encours`, `effectif`, `inventaire`).
    for colonnes, nom, additivite, sur in ADDITIVITES_PREREMPLIES:
        colonne = col(contrats.preremplir(profil(*colonnes)), nom)
        assert colonne["additivite"] == additivite, nom
        if sur is None:
            assert vide(colonne["non_additive_sur"]), nom
        else:
            assert colonne["non_additive_sur"] == sur, nom


def test_le_preremplissage_laisse_vides_les_champs_de_sens_et_la_polarite_dans_le_profil():
    # Bug attrapé : un texte libre inventé par la règle, ou la polarité (fait du profil, spec 05)
    # recopiée dans le contrat.
    ca = {**nombre("ca"), "polarite": "HIGHER_IS_BETTER"}

    contrat = contrats.preremplir(profil(ca, texte("ville"), table="ventes"))

    assert contrat["table"] == "ventes"
    for champ in ("titre", "description", "grain", "proprietaire", "origine", "fraicheur"):
        assert vide(contrat.get(champ)), champ
    assert [c["nom"] for c in contrat["colonnes"]] == ["ca", "ville"]
    for c in contrat["colonnes"]:
        for champ in ("libelle", "description", "unite"):
            assert vide(c.get(champ)), (c["nom"], champ)
        assert c["role"] in ROLES
    assert "polarite" not in col(contrat, "ca")


@pytest.mark.parametrize(
    ("colonne", "attendu"),
    [
        (texte("email"), True),
        (texte("Prénom"), True),
        (texte("adresse_mail"), True),
        (texte("TEL_portable"), True),
        (texte("telephone"), True),
        (texte("adresse"), True),
        (texte("iban"), True),
        (date_("date_naissance"), True),
        (nombre("salaire_brut"), True),
        (texte("telecom"), False),
        (texte("nom_produit"), False),
        (nombre("nombre"), False),
    ],
    ids=lambda v: v["nom"] if isinstance(v, dict) else str(v),
)
def test_sensible_est_propose_par_le_nom_mot_par_mot(colonne, attendu):
    contrat = contrats.preremplir(profil(colonne, lignes=10))

    assert col(contrat, colonne["nom"])["sensible"] is attendu


def test_une_colonne_nom_est_sensible_si_la_table_a_une_colonne_prenom():
    contrat = contrats.preremplir(profil(texte("nom"), texte("prenom"), lignes=10))

    assert col(contrat, "nom")["sensible"] is True


def test_une_colonne_nom_sans_colonne_prenom_n_est_pas_sensible():
    contrat = contrats.preremplir(profil(texte("nom"), texte("ville"), lignes=10))

    assert col(contrat, "nom")["sensible"] is False


# --- Fusion au redépôt (fonction pure) ----------------------------------------------------------


def test_fusionner_garde_tel_quel_le_contrat_des_colonnes_de_meme_nom():
    ancien = contrats.preremplir(profil(nombre("ca"), texte("ville"), nombre("cout")))
    ancien["titre"] = "Ventes mensuelles"
    ancien["grain"] = "une ligne = une ville pour un mois"
    col(ancien, "ca").update(
        libelle="CA", unite="k€", description="hors taxes", agregation="moyenne", sensible=True
    )

    nouveau = contrats.fusionner(ancien, profil(nombre("ca"), texte("ville"), nombre("marge")))

    assert col(nouveau, "ca") == col(ancien, "ca")
    assert col(nouveau, "ville") == col(ancien, "ville")
    assert nouveau["titre"] == "Ventes mensuelles"
    assert nouveau["grain"] == "une ligne = une ville pour un mois"


def test_fusionner_preremplit_une_colonne_nouvelle_et_ne_note_que_les_disparues_du_dernier_depot():
    # Bug attrapé : une colonne nouvelle sans préremplissage ; une colonne disparue gardée ou non
    # signalée ; `colonnes_retirees` qui s'accumule d'un dépôt à l'autre.
    ancien = contrats.preremplir(profil(nombre("ca"), nombre("cout")))
    nouveau_profil = profil(nombre("ca"), nombre("taux_marge"))

    une_fois = contrats.fusionner(ancien, nouveau_profil)
    deux_fois = contrats.fusionner(une_fois, nouveau_profil)

    assert col(une_fois, "taux_marge") == col(contrats.preremplir(nouveau_profil), "taux_marge")
    assert col(une_fois, "taux_marge")["agregation"] == "moyenne"
    assert [c["nom"] for c in une_fois["colonnes"]] == ["ca", "taux_marge"]
    assert une_fois["colonnes_retirees"] == ["cout"]
    assert deux_fois["colonnes_retirees"] == []


# --- Clé proposée (connexion DuckDB) -------------------------------------------------------------


class EspionConnexion:
    """Enveloppe une connexion DuckDB et compte les exécutions de requêtes (pas le temps)."""

    METHODES = frozenset({"execute", "executemany", "sql", "query", "cursor"})

    def __init__(self, con: duckdb.DuckDBPyConnection) -> None:
        self._con = con
        self.appels = 0

    def __getattr__(self, nom: str) -> Any:
        attribut = getattr(self._con, nom)
        if nom not in self.METHODES:
            return attribut

        def compte(*args: Any, **kwargs: Any) -> Any:
            self.appels += 1
            return attribut(*args, **kwargs)

        return compte


def test_proposer_cle_rend_la_plus_petite_combinaison_unique_et_renonce_vite_sans_unicite():
    # Bug attrapé : la paire (a, b) non unique rendue, ou (b, c) avant (a, c) ; 298 combinaisons
    # essayées une à une quand les 12 colonnes ensemble ne sont déjà pas uniques.
    colonnes = [f"c{i:02d}" for i in range(1, 13)]
    lignes = ", ".join(
        "(" + ", ".join(f"'{lettre}'" for _ in colonnes) + ")" for lettre in ("a", "b", "c", "a")
    )
    con = duckdb.connect()
    try:
        con.execute(
            "CREATE TABLE t AS SELECT * FROM (VALUES "
            "('N', 'a', 'p'), ('N', 'a', 'q'), ('S', 'b', 'p'), ('S', 'b', 'q')"
            ") AS t(a, b, c)"
        )
        con.execute(
            f"CREATE TABLE large AS SELECT * FROM (VALUES {lignes}) AS t({', '.join(colonnes)})"
        )
        espion = EspionConnexion(con)

        cle = contrats.proposer_cle(con, "t", ["a", "b", "c"])
        sans = contrats.proposer_cle(espion, "large", colonnes)  # type: ignore[arg-type]
    finally:
        con.close()

    assert cle == ["a", "c"]
    assert sans == []
    assert 1 <= espion.appels <= 5, espion.appels


def test_sans_combinaison_unique_de_trois_colonnes_la_cle_est_vide(racine):
    # Bug attrapé : une clé de 4 colonnes proposée, ou la dernière combinaison essayée gardée.
    # 16 lignes = toutes les combinaisons de 4 colonnes à 2 valeurs : aucun triplet n'est unique.
    id_projet = projets.creer_projet(racine, "Sans cle")["id"]
    lignes = [
        tuple(f"{nom}{v}" for nom, v in zip("abcd", bits, strict=True))
        for bits in itertools.product("01", repeat=4)
    ]

    profil_depose = deposer(racine, id_projet, "grille", ("a", "b", "c", "d"), lignes)

    contrat = contrats.lire_contrat(racine, id_projet, "grille")
    assert contrat["cle"] == []
    assert profil_depose["cle_unique"] is None
    assert profil_ecrit(racine, id_projet, "grille")["cle_unique"] is None


# --- Lecture -------------------------------------------------------------------------------------


def test_un_projet_sans_contrat_se_lit_prerempli_et_une_table_inconnue_est_refusee(projet):
    # Bug attrapé : un projet des specs 01 à 07 (sans `.contrat.json`) illisible, ou un contrat
    # écrit à la lecture ; une table inconnue lue ou enregistrée.
    contrat = contrats.lire_contrat(projet.racine, projet.id, "ventes")

    assert not (projet.dossier / "sources" / "ventes.contrat.json").exists()
    assert {c["nom"]: c["role"] for c in contrat["colonnes"]} == {
        "ville": "dimension",
        "mois": "dimension",
        "ca": "mesure",
    }
    assert col(contrat, "ca")["agregation"] == "somme"
    with pytest.raises(ErreurProjet):
        contrats.lire_contrat(projet.racine, projet.id, "inconnue")
    with pytest.raises(ErreurProjet):
        contrats.definir_contrat(
            projet.racine, projet.id, "clients", {**contrat, "table": "clients"}
        )


# --- definir_contrat : validation, rien d'écrit en cas de refus ---------------------------------


def test_definir_contrat_enregistre_le_contrat_relu_ensuite(racine):
    id_projet = creer(racine, sources={"ventes": CSV_VENTES})
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    contrat.update(grain="une ligne = une ville pour un mois", proprietaire="Équipe ventes")
    col(contrat, "ca").update(libelle="CA", unite="k€", agregation="somme", sensible=False)
    col(contrat, "ville").update(role="dimension", description="Ville du magasin")

    contrats.definir_contrat(racine, id_projet, "ventes", contrat)

    relu = contrats.lire_contrat(racine, id_projet, "ventes")
    assert relu["grain"] == "une ligne = une ville pour un mois"
    assert relu["proprietaire"] == "Équipe ventes"
    # Spec 55 : le libellé changé par l'utilisateur est noté dans `origines` (un libellé
    # prérempli n'est pas pris pour nom d'une série) ; le reste de la colonne est relu tel quel.
    assert sans_origine_du_libelle(col(relu, "ca")) == col(contrat, "ca")
    assert col(relu, "ca")["origines"]["libelle"] == "utilisateur"
    assert col(relu, "ville")["description"] == "Ville du magasin"


def changer(nom: str, **champs: Any) -> Callable[[dict], None]:
    return lambda contrat: col(contrat, nom).update(champs)


def texte_de_source(champ: str, longueur: int) -> Callable[[dict], None]:
    return lambda contrat: contrat.update({champ: "x" * longueur})


# (champ, longueur maximale, modification qui écrit un texte de cette longueur)
TEXTES_LIBRES: dict[str, tuple[int, Callable[[int], Callable[[dict], None]]]] = {
    "libelle": (80, lambda n: changer("ca", libelle="x" * n)),
    "unite": (80, lambda n: changer("ca", unite="x" * n)),
    "description-colonne": (500, lambda n: changer("ca", description="x" * n)),
    "description-source": (500, lambda n: texte_de_source("description", n)),
    "grain": (200, lambda n: texte_de_source("grain", n)),
}


def test_chaque_texte_libre_est_accepte_a_sa_longueur_maximale_et_refuse_au_dela(racine, stocks):
    # Bug attrapé : borne absente, décalée d'un caractère, ou celle d'un autre champ ; un refus
    # qui écrit quand même.
    for champ, (limite, modification) in TEXTES_LIBRES.items():
        trop_long = contrats.lire_contrat(racine, stocks, "stocks")
        modification(limite + 1)(trop_long)
        avant = instantane(dossier(racine, stocks))

        with pytest.raises(ErreurProjet):
            contrats.definir_contrat(racine, stocks, "stocks", trop_long)

        assert instantane(dossier(racine, stocks)) == avant, champ
        contrat = contrats.lire_contrat(racine, stocks, "stocks")
        modification(limite)(contrat)
        contrats.definir_contrat(racine, stocks, "stocks", contrat)
        relu = contrats.lire_contrat(racine, stocks, "stocks")
        assert sans_origine_du_libelle(col(relu, "ca")) == sans_origine_du_libelle(
            col(contrat, "ca")
        ), champ
        assert relu["grain"] == contrat["grain"], champ
        assert relu["description"] == contrat["description"], champ


def message_nomme_colonne_et_champ(message: str) -> bool:
    simple = message.lower().replace("é", "e")
    return "ca" in message and ("agregation" in simple or "additivite" in simple)


REFUS: dict[str, tuple[Callable[[dict], None], Callable[[str], bool] | None]] = {
    "role-inconnu": (changer("ca", role="metrique"), None),
    "agregation-inconnue": (changer("ca", agregation="maximum"), None),
    "colonne-inconnue": (
        lambda c: c.update(colonnes=[{"nom": "inconnue", "description": "x"}]),
        None,
    ),
    "additivite-inconnue": (changer("stock", additivite="semi"), None),
    "semi-additive-sans-colonne": (changer("stock", non_additive_sur=""), None),
    "semi-additive-sur-colonne-inconnue": (changer("stock", non_additive_sur="inexistante"), None),
    "semi-additive-sur-elle-meme": (changer("stock", non_additive_sur="stock"), None),
    "non-additive-avec-somme-inchangee": (
        changer("ca", additivite="non_additive"),
        message_nomme_colonne_et_champ,
    ),
    "agregation-somme-sur-une-non-additive": (changer("taux_rupture", agregation="somme"), None),
    "cle-de-quatre-colonnes": (
        lambda c: c.update(cle=["date", "entrepot", "stock", "taux_rupture"]),
        None,
    ),
    "cle-a-colonne-inconnue": (lambda c: c.update(cle=["date", "magasin"]), None),
}


def test_definir_contrat_refuse_une_valeur_invalide_et_n_ecrit_rien(racine, stocks):
    # Bug attrapé : rôle, agrégation, colonne, additivité ou clé invalides enregistrés ;
    # `semi_additive` sans autre colonne ; la contradiction entre `non_additive` et `somme` non vue
    # (y compris quand c'est `agregation` qui change) ; un refus muet ; un fichier (contrat ou
    # journal, spec 32) écrit avant le refus.
    avant = instantane(dossier(racine, stocks))
    for cas, (modification, verifier_message) in REFUS.items():
        contrat = contrats.lire_contrat(racine, stocks, "stocks")
        modification(contrat)

        try:
            contrats.definir_contrat(racine, stocks, "stocks", contrat)
        except ErreurProjet as erreur:
            message = str(erreur)
        else:
            pytest.fail(f"{cas} : contrat accepté")

        assert instantane(dossier(racine, stocks)) == avant, cas
        if verifier_message is not None:
            assert verifier_message(message), (cas, message)


def test_definir_contrat_refuse_une_cle_qui_cite_une_colonne_retiree(racine, stocks):
    # Bug attrapé : la validation compare au contrat précédent au lieu du profil courant, et laisse
    # passer une colonne disparue au dernier dépôt.
    sans_ca = [ligne[:4] for ligne in STOCKS]
    deposer(racine, stocks, "stocks", STOCKS_ENTETE[:4], sans_ca)
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    assert contrat["colonnes_retirees"] == ["ca"]
    contrat["cle"] = ["date", "ca"]
    avant = instantane(dossier(racine, stocks))

    with pytest.raises(ErreurProjet):
        contrats.definir_contrat(racine, stocks, "stocks", contrat)

    assert instantane(dossier(racine, stocks)) == avant


# --- definir_contrat : origine des champs, additivité, clé ---------------------------------------


def test_renvoyer_le_contrat_lu_ne_confirme_rien_et_garde_la_cle_et_l_additivite(racine, stocks):
    # Bug attrapé : un client qui n'envoie pas `cle` efface la clé ; des origines `utilisateur`
    # poussées par le client confirment tout sans décision ; changer un libellé confirme les champs
    # suivis ; `semi_additive` refusé avec `somme`, alors que le stock prérempli est ainsi.
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    assert (col(contrat, "stock")["agregation"], col(contrat, "stock")["additivite"]) == (
        "somme",
        "semi_additive",
    )
    contrat.pop("cle")
    for colonne in contrat["colonnes"]:
        colonne["origines"] = dict.fromkeys(colonne["origines"], "utilisateur")
    col(contrat, "ca")["libelle"] = "Chiffre d'affaires"

    contrats.definir_contrat(racine, stocks, "stocks", {**contrat, "origine_cle": "utilisateur"})

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert relu["cle"] == CLE_STOCKS
    assert col(relu, "ca")["libelle"] == "Chiffre d'affaires"
    assert toutes_a(relu, "regle")
    stock = col(relu, "stock")
    assert (stock["agregation"], stock["additivite"], stock["non_additive_sur"]) == (
        "somme",
        "semi_additive",
        "date",
    )


def test_definir_contrat_passe_a_utilisateur_le_seul_champ_dont_la_valeur_change(racine, stocks):
    # Bug attrapé : tout le contrat, ou toute la colonne, passe à `utilisateur` à chaque
    # enregistrement ; le champ modifié reste `regle` ; l'origine reçue (`regle`) l'emporte sur la
    # règle « valeur différente : utilisateur ». Un seul champ change par colonne.
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    changements = {
        "ca": ({"agregation": "moyenne"}, {"agregation"}),
        "date": ({"sensible": True}, {"sensible"}),
        "entrepot": ({"role": "identifiant"}, {"role"}),
        "taux_rupture": ({"additivite": "additive"}, {"additivite"}),
        "stock": ({"additivite": "additive", "non_additive_sur": ""}, {"additivite"}),
    }
    for nom, (champs, _) in changements.items():
        col(contrat, nom).update(champs)
    col(contrat, "ca")["origines"]["agregation"] = "regle"

    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    for colonne in relu["colonnes"]:
        _, changes = changements[colonne["nom"]]
        for champ in champs_suivis(colonne):
            attendu = "utilisateur" if champ in changes else "regle"
            assert colonne["origines"][champ] == attendu, (colonne["nom"], champ)
    assert relu["origine_cle"] == "regle"


def test_l_additivite_est_jugee_sur_l_agregation_apres_l_appel(racine, stocks):
    # Bug attrapé : la contradiction est jugée sur l'agrégation (ou l'additivité) enregistrée avant
    # l'appel, et refuse un changement des deux champs dans le même enregistrement.
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    col(contrat, "ca").update(additivite="non_additive", agregation="moyenne")
    col(contrat, "taux_rupture").update(additivite="additive", agregation="somme")

    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert (col(relu, "ca")["additivite"], col(relu, "ca")["agregation"]) == (
        "non_additive",
        "moyenne",
    )
    assert (
        col(relu, "taux_rupture")["additivite"],
        col(relu, "taux_rupture")["agregation"],
    ) == ("additive", "somme")


def test_changer_la_cle_passe_son_origine_a_utilisateur_et_recalcule_cle_unique(racine, stocks):
    # Bug attrapé : l'origine de la clé ne suit pas la clé, ou passe à `utilisateur` quand la même
    # clé est renvoyée ; `cle_unique` reste celui du dépôt ; une clé non unique ou de trois
    # colonnes refusée.
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    contrats.definir_contrat(racine, stocks, "stocks", contrat)
    assert contrats.lire_contrat(racine, stocks, "stocks")["origine_cle"] == "regle"
    assert cle_unique_du_profil(racine, stocks) is True

    contrat["cle"] = ["entrepot", "date"]  # les mêmes colonnes, dans un autre ordre
    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert (relu["cle"], relu["origine_cle"]) == (["entrepot", "date"], "utilisateur")
    assert cle_unique_du_profil(racine, stocks) is True
    contrat["cle"] = ["entrepot"]
    contrats.definir_contrat(racine, stocks, "stocks", contrat)
    assert contrats.lire_contrat(racine, stocks, "stocks")["cle"] == ["entrepot"]
    assert cle_unique_du_profil(racine, stocks) is False
    contrat["cle"] = ["date", "entrepot", "ca"]
    contrats.definir_contrat(racine, stocks, "stocks", contrat)
    assert contrats.lire_contrat(racine, stocks, "stocks")["cle"] == ["date", "entrepot", "ca"]
    assert cle_unique_du_profil(racine, stocks) is True


def test_une_cle_videe_par_l_utilisateur_n_a_pas_d_unicite_et_reste_vide_au_redepot(racine, stocks):
    # Bug attrapé : impossible de vider la clé ; `cle_unique` reste vrai sans clé ; la clé vidée
    # exprès est reproposée au dépôt suivant, ou son origine retombe à `regle`.
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    contrat["cle"] = []

    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    assert contrats.lire_contrat(racine, stocks, "stocks")["origine_cle"] == "utilisateur"
    assert cle_unique_du_profil(racine, stocks) is None
    deposer(racine, stocks, "stocks", STOCKS_ENTETE, STOCKS)
    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert (relu["cle"], relu["origine_cle"]) == ([], "utilisateur")


def test_une_source_illisible_donne_cle_unique_null_quand_la_cle_change(racine, stocks):
    # Bug attrapé : `definir_contrat` lève ou garde l'ancien `cle_unique` quand le CSV ne se
    # relit pas (ici absent) ; un contrôle qui ne sait pas se tait.
    (dossier(racine, stocks) / "sources" / "stocks.csv").unlink()
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    contrat["cle"] = ["entrepot"]

    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    assert contrats.lire_contrat(racine, stocks, "stocks")["cle"] == ["entrepot"]
    assert cle_unique_du_profil(racine, stocks) is None


def test_une_colonne_qui_quitte_mesure_perd_additivite_et_son_origine(racine, stocks):
    # Bug attrapé : une dimension garde `semi_additive` et sa colonne (l'export et la tête
    # annoncent « ne se somme pas sur date » pour ce qui n'est plus une mesure).
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    col(contrat, "stock")["role"] = "dimension"

    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    stock = col(contrats.lire_contrat(racine, stocks, "stocks"), "stock")
    assert stock["role"] == "dimension"
    assert stock["origines"]["role"] == "utilisateur"
    assert "additivite" not in stock
    assert "non_additive_sur" not in stock
    assert "additivite" not in stock["origines"]


def test_une_colonne_qui_devient_mesure_recoit_l_additivite_de_la_regle(racine):
    # Bug attrapé : une colonne qui devient mesure n'a ni `additivite` ni origine `regle` ; ou la
    # règle ignore le nom (`solde`) et la date. `solde_id` et `num_lot` sont des identifiants.
    id_projet = projets.creer_projet(racine, "Soldes")["id"]
    lignes = [(d, e, 100 + i, 900 + i) for i, (d, e, *_reste) in enumerate(STOCKS)]
    deposer(racine, id_projet, "soldes", ("date", "entrepot", "solde_id", "num_lot"), lignes)
    contrat = contrats.lire_contrat(racine, id_projet, "soldes")
    for nom in ("solde_id", "num_lot"):
        assert col(contrat, nom)["role"] == "identifiant"
        col(contrat, nom)["role"] = "mesure"

    contrats.definir_contrat(racine, id_projet, "soldes", contrat)

    relu = contrats.lire_contrat(racine, id_projet, "soldes")
    for nom, additivite, sur in [
        ("solde_id", "semi_additive", "date"),
        ("num_lot", "additive", ""),
    ]:
        colonne = col(relu, nom)
        assert (colonne["additivite"], colonne["non_additive_sur"] or "") == (additivite, sur), nom
        assert colonne["origines"]["additivite"] == "regle", nom
        assert colonne["origines"]["role"] == "utilisateur", nom


def en_contrat_d_avant(racine: Path, id_projet: str, table: str) -> None:
    """Ramène le contrat écrit à la forme d'avant la spec 25, avec un libellé saisi."""
    chemin = dossier(racine, id_projet) / "sources" / f"{table}.contrat.json"
    contrat = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in ("cle", "origine_cle"):
        contrat.pop(cle, None)
    for colonne in contrat["colonnes"]:
        for cle in ("origines", "additivite", "non_additive_sur"):
            colonne.pop(cle, None)
        if colonne["nom"] == "stock":
            colonne["libelle"] = "Stock en fin de mois"
    chemin.write_text(json.dumps(contrat, ensure_ascii=False), encoding="utf-8")


def test_un_contrat_d_avant_la_spec_s_enregistre_sans_rien_confirmer_et_recoit_sa_cle_au_redepot(
    racine, stocks
):
    # Bug attrapé : renvoyer un contrat lu d'avant la spec 25 échoue, ou classe tous ses champs
    # `utilisateur` ; l'enregistrement écrit `cle: []` que le redépôt prend pour un choix de
    # l'utilisateur.
    en_contrat_d_avant(racine, stocks, "stocks")
    contrat = contrats.lire_contrat(racine, stocks, "stocks")

    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert col(relu, "stock")["libelle"] == "Stock en fin de mois"
    for colonne in relu["colonnes"]:
        assert set(origines_de(colonne).values()) == {"regle"}, colonne["nom"]
    deposer(racine, stocks, "stocks", STOCKS_ENTETE, STOCKS)
    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert (relu["cle"], relu["origine_cle"]) == (CLE_STOCKS, "regle")


# --- Confirmer -------------------------------------------------------------------------------------


def test_confirmer_passe_a_utilisateur_les_colonnes_nommees_et_la_cle_sans_changer_de_valeur(
    racine, stocks
):
    # Bug attrapé : un nom inconnu ignoré en silence (ou les colonnes valides écrites avant le
    # refus) ; `colonnes` ignoré ; la clé confirmée seulement sans liste ; une valeur recalculée
    # par règle ; un contrat rendu différent de celui écrit.
    avant = contrats.lire_contrat(racine, stocks, "stocks")
    fichiers = instantane(dossier(racine, stocks))
    with pytest.raises(ErreurProjet):
        contrats.confirmer(racine, stocks, "stocks", ["ca", "inexistante"])
    assert instantane(dossier(racine, stocks)) == fichiers

    contrats.confirmer(racine, stocks, "stocks", ["stock"])

    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert relu["origine_cle"] == "utilisateur"
    assert set(origines_de(col(relu, "stock")).values()) == {"utilisateur"}
    for nom in ("date", "entrepot", "taux_rupture", "ca"):
        assert set(origines_de(col(relu, nom)).values()) == {"regle"}, nom
    assert valeurs_sans_origines(relu) == valeurs_sans_origines(avant)
    rendu = contrats.confirmer(racine, stocks, "stocks")
    relu = contrats.lire_contrat(racine, stocks, "stocks")
    assert toutes_a(relu, "utilisateur")
    assert valeurs_sans_origines(relu) == valeurs_sans_origines(avant)
    assert rendu == relu


def test_les_actions_confirmer_contrat_et_exporter_contrat_du_graphe(racine):
    # Bug attrapé : `colonnes` lu mais jamais transmis à `contrats.confirmer` ; action d'export
    # absente du graphe, ou résultat qui n'est pas le YAML.
    graphe = build_graphe_projet(racine)
    reussite(graphe.invoke({"action": "creer", "nom": "Stocks"}))
    deposer(racine, "stocks", "stocks", STOCKS_ENTETE, STOCKS)

    reussite(
        graphe.invoke(
            {
                "action": "confirmer_contrat",
                "projet": "stocks",
                "table": "stocks",
                "colonnes": ["ca"],
            }
        )
    )
    resultat = reussite(
        graphe.invoke({"action": "exporter_contrat", "projet": "stocks", "table": "stocks"})
    )

    relu = contrats.lire_contrat(racine, "stocks", "stocks")
    assert set(origines_de(col(relu, "ca")).values()) == {"utilisateur"}
    assert set(origines_de(col(relu, "stock")).values()) == {"regle"}
    assert set(resultat) == {"yaml"}
    assert yaml.safe_load(resultat["yaml"])["id"] == "stocks.stocks"


# --- Export ODCS -----------------------------------------------------------------------------------


@pytest.fixture
def projet_exporte(racine, monkeypatch) -> str:
    monkeypatch.setattr(config, "SEUIL_INCLUSION_RELATION", 0.9, raising=False)
    id_projet = creer(racine, sources={"villes": CSV_VILLES, "ventes": CSV_EXPORT})
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    contrat.update(
        titre="Ventes journalières",
        description="Ventes des magasins, extraites de l'ERP",
        grain="une ligne = une vente",
        proprietaire="Équipe ventes",
        origine="ERP",
        fraicheur="",
    )
    col(contrat, "ca").update(
        libelle="Chiffre d'affaires",
        description="Hors taxes",
        unite="k€",
        role="mesure",
        agregation="somme",
        sensible=False,
    )
    col(contrat, "commercial").update(sensible=True)
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    projets.definir_polarite(racine, id_projet, "ventes", "ca", "HIGHER_IS_BETTER")
    relations.definir_relations(
        racine,
        id_projet,
        [
            {**RELATION, "cardinalite": "n-1", "statut": "confirmee"},
            {
                "de": "ventes.commercial",
                "vers": "villes.nom_ville",
                "cardinalite": "n-1",
                "statut": "proposee",
            },
        ],
    )
    return id_projet


def test_l_export_odcs_porte_la_racine_le_schema_les_colonnes_et_la_relation_confirmee(
    racine, projet_exporte
):
    # Bug attrapé : racine ODCS incomplète ; nom métier, description ou grain absents ; une
    # colonne mal typée ou sans ses propriétés ; une relation proposée exportée ; un champ vide.
    doc = yaml.safe_load(contrats.exporter(racine, projet_exporte, "ventes"))

    assert doc["apiVersion"] == "v3.2.0"
    assert doc["kind"] == "DataContract"
    assert doc["id"] == f"{projet_exporte}.ventes"
    assert doc["version"] == "1.0.0"
    assert doc["status"] == "draft"
    assert doc["name"] == "ventes"
    assert proprietes(doc["customProperties"]) == {
        "proprietaire": "Équipe ventes",
        "origine": "ERP",
    }
    assert len(doc["schema"]) == 1
    schema = doc["schema"][0]
    assert schema["name"] == "ventes"
    assert schema["logicalType"] == "object"
    assert schema["businessName"] == "Ventes journalières"
    assert schema["description"] == "Ventes des magasins, extraites de l'ERP"
    assert schema["dataGranularityDescription"] == "une ligne = une vente"
    colonnes = {p["name"]: p for p in schema["properties"]}
    assert set(colonnes) == {"ville_id", "jour", "commercial", "ca"}
    ca = colonnes["ca"]
    assert ca["logicalType"] == "number"
    assert ca["businessName"] == "Chiffre d'affaires"
    assert ca["description"] == "Hors taxes"
    assert proprietes(ca["customProperties"]) == {
        "role": "mesure",
        "unite": "k€",
        "agregation": "somme",
        "polarite": "HIGHER_IS_BETTER",
        "additivite": "additive",
    }
    assert "classification" not in ca
    assert colonnes["commercial"]["logicalType"] == "string"
    assert colonnes["commercial"]["classification"] == "confidential"
    assert colonnes["jour"]["logicalType"] == "date"
    # Spec 53 : la cardinalité de la relation s'ajoute en `customProperties`.
    assert schema["relationships"] == [
        {
            "type": "foreignKey",
            "from": "ventes.ville_id",
            "to": "villes.id",
            "customProperties": [{"property": "cardinalite", "value": "n-1"}],
        }
    ]
    assert champs_vides(doc) == []


def test_l_export_de_la_table_d_arrivee_sans_enrichissement_n_a_ni_relation_ni_champ_vide(
    racine, projet_exporte
):
    # Bug attrapé : la relation exportée aussi depuis sa cible ; des listes vides `quality: []`,
    # `synonyms: []` ou `customProperties: []` écrites pour une table sans tests ni métriques.
    doc = yaml.safe_load(contrats.exporter(racine, projet_exporte, "villes"))

    assert champs_vides(doc) == []
    assert "relationships" not in doc["schema"][0]
    assert "quality" not in doc["schema"][0]


def test_l_export_porte_la_cle_dans_son_ordre_l_additivite_et_le_grain_sans_les_origines(
    racine, stocks
):
    # Bug attrapé : `primaryKey` absent, posé partout, ou positions prises dans l'ordre du fichier ;
    # additivité hors `customProperties`, `non_additive_sur` écrit pour une mesure qui n'en a pas ;
    # grain absent de la date ; `origines` ou `origine_cle` exportés (qui a décidé, pas quoi).
    contrats.confirmer(racine, stocks, "stocks")
    contrat = contrats.lire_contrat(racine, stocks, "stocks")
    contrat["cle"] = ["entrepot", "date"]
    contrats.definir_contrat(racine, stocks, "stocks", contrat)

    texte_yaml = contrats.exporter(racine, stocks, "stocks")

    colonnes = {p["name"]: p for p in yaml.safe_load(texte_yaml)["schema"][0]["properties"]}
    assert (colonnes["entrepot"]["primaryKey"], colonnes["entrepot"]["primaryKeyPosition"]) == (
        True,
        1,
    )
    assert (colonnes["date"]["primaryKey"], colonnes["date"]["primaryKeyPosition"]) == (True, 2)
    for nom in ("stock", "taux_rupture", "ca"):
        assert not colonnes[nom].get("primaryKey"), nom
        assert "primaryKeyPosition" not in colonnes[nom], nom
    stock = proprietes(colonnes["stock"]["customProperties"])
    assert (stock["additivite"], stock["non_additive_sur"]) == ("semi_additive", "date")
    taux = proprietes(colonnes["taux_rupture"]["customProperties"])
    assert taux["additivite"] == "non_additive"
    assert "non_additive_sur" not in taux
    ca = proprietes(colonnes["ca"]["customProperties"])
    assert ca["additivite"] == "additive"
    assert "non_additive_sur" not in ca
    assert proprietes(colonnes["date"]["customProperties"])["grain_temps"] == "mois"
    assert "origines" not in texte_yaml
    assert "origine_cle" not in texte_yaml


def test_un_export_sans_cle_n_ecrit_ni_primarykey_ni_champ_vide(racine):
    # Bug attrapé : `primaryKey: false`, `primaryKeyPosition: null` ou une liste vide écrits pour
    # une source sans clé.
    id_projet = projets.creer_projet(racine, "Mesure")["id"]
    deposer(racine, id_projet, "ventes", ("ville", "ca"), [("P", 1), ("L", 2), ("P", 3), ("L", 4)])

    texte_yaml = contrats.exporter(racine, id_projet, "ventes")

    doc = yaml.safe_load(texte_yaml)
    colonnes = {p["name"]: p for p in doc["schema"][0]["properties"]}
    assert proprietes(colonnes["ca"]["customProperties"])["additivite"] == "additive"
    assert "primaryKey" not in texte_yaml
    assert champs_vides(doc) == []


# --- ouvrir_projet : contrats par table et complétude ---------------------------------------------


def documenter(racine: Path, id_projet: str, colonnes: dict[str, dict]) -> None:
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    for nom, champs in colonnes.items():
        col(contrat, nom).update(champs)
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)


def test_ouvrir_projet_porte_chaque_contrat_sa_completude_et_les_profils_inchanges(racine):
    # Bug attrapé : un contrat ouvert différent de `lire_contrat` ; un libellé seul compté
    # documenté ; le contrat (ou le compte rendu du dépôt) mêlé aux profils de `sources`.
    id_projet = creer(racine)
    profil_depose = projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES)
    projets.ajouter_source(racine, id_projet, "villes.csv", CSV_VILLES)
    documenter(
        racine,
        id_projet,
        {"ca": DOCUMENTEE, "mois": DOCUMENTEE, "ville": {"libelle": "Ville", "unite": "k€"}},
    )

    ouvert = projets.ouvrir_projet(racine, id_projet)

    assert set(ouvert["contrats"]) == {"ventes", "villes"}
    for table in ("ventes", "villes"):
        assert ouvert["contrats"][table]["contrat"] == contrats.lire_contrat(
            racine, id_projet, table
        )
    assert ouvert["contrats"]["ventes"]["completude"] == pytest.approx(0.5)
    sans_compte_rendu = {k: v for k, v in profil_depose.items() if k != "compte_rendu"}
    assert ouvert["sources"][0] == sans_compte_rendu
    documenter(racine, id_projet, dict.fromkeys(["ville", "cout_livraison"], DOCUMENTEE))
    assert projets.ouvrir_projet(racine, id_projet)["contrats"]["ventes"]["completude"] == 1


# --- Journal des corrections (spec 32) -----------------------------------------------------------


def test_definir_contrat_ecrit_contrat_corrige_avec_les_champs_passes_a_l_origine_utilisateur(
    projet,
):
    # Bug attrapé : tout le contrat est noté (y compris les champs restés `regle`), ou la
    # description (donnée du projet) entre dans le journal.
    contrat = contrats.lire_contrat(projet.racine, projet.id, "ventes")
    col(contrat, "ca")["description"] = "Montant en milliers d'euros marqueurdescriptionzz."

    contrats.definir_contrat(projet.racine, projet.id, "ventes", contrat)

    fichier = projet.dossier / "journal.jsonl"
    lignes = fichier.read_text(encoding="utf-8").splitlines()
    (evenement,) = [json.loads(ligne) for ligne in lignes if ligne.strip()]
    assert evenement["type"] == "contrat_corrige"
    assert evenement["details"] == {"table": "ventes", "champs": ["ca.description"]}


# --- Import appliqué (spec 53) ---------------------------------------------------------------------


def csv_ln(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    """CSV aux fins de ligne `\\n` (specs 53 et relecture D)."""
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, lineterminator="\n")
    ecrivain.writerow(entete)
    ecrivain.writerows(lignes)
    return tampon.getvalue().encode("utf-8")


VILLES_53: list[tuple[Any, ...]] = [
    (1, "VALEUR-VILLE-SECRETE-771"),
    (2, "Lyon-882"),
    (3, "Lille-883"),
]
VENTES_53_ENTETE = ("ville_id", "jour", "ca", "statut", "email", "salaire")
VENTES_53: list[tuple[Any, ...]] = [
    (1, "2026-01-01", 150, "livree", "alice.confidentiel-993@exemple.test", 987654321),
    (2, "2026-01-01", 220, "annulee", "bruno.prive-994@exemple.test", 876543210),
    (1, "2026-02-01", 180, "livree", "alice.confidentiel-993@exemple.test", 987654321),
    (3, "2026-02-01", 90, "livree", "bruno.prive-994@exemple.test", 876543210),
]


@pytest.fixture
def projet_53(racine: Path) -> str:
    """Projet `ventes` avec les sources `villes` et `ventes`, relation `ventes.ville_id -> villes.id`
    confirmée, `email` et `salaire` sensibles."""
    identifiant = projets.creer_projet(racine, "Ventes")["id"]
    projets.ajouter_source(
        racine, identifiant, "villes.csv", csv_ln(("id", "nom_ville"), VILLES_53)
    )
    projets.ajouter_source(racine, identifiant, "ventes.csv", csv_ln(VENTES_53_ENTETE, VENTES_53))
    relations.definir_relations(
        racine,
        identifiant,
        [
            {
                "de": "ventes.ville_id",
                "vers": "villes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )
    return identifiant


def test_definir_contrat_origine_import_marque_les_champs_appliques_en_import(racine, projet_53):
    # Bug attrapé : `definir_contrat` passe toujours les champs modifiés à `utilisateur` (ils ne
    # sont plus « à confirmer » après un import), ou bascule aussi les champs inchangés à `import`.
    id_projet = projet_53
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    # `ca` est non sensible d'origine `regle` ; on confirme `role` de `ca` en `utilisateur` avant.
    col(contrat, "statut")["role"] = "autre"
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    assert col(contrat, "statut")["origines"]["role"] == "utilisateur"
    assert col(contrat, "statut")["origines"]["sensible"] == "regle"

    # Application d'un import : `statut.sensible` passe à True et la clé change.
    col(contrat, "statut")["sensible"] = True
    col(contrat, "ca")["libelle"] = "CA importé"
    contrat["cle"] = ["jour", "ville_id"]

    relu = contrats.definir_contrat(racine, id_projet, "ventes", contrat, origine="import")

    assert col(relu, "statut")["sensible"] is True
    assert col(relu, "statut")["origines"]["sensible"] == "import"
    # Les champs non touchés gardent leur origine précédente (`utilisateur` ou `regle`).
    assert col(relu, "statut")["origines"]["role"] == "utilisateur"
    assert col(relu, "ca")["origines"]["sensible"] == "regle"
    assert relu["cle"] == ["jour", "ville_id"]
    assert relu["origine_cle"] == "import"
    assert contrats.lire_contrat(racine, id_projet, "ventes") == relu


LIGNES_VENTES_D = [
    ("Paris", "2026-01", 150, "a@exemple.test"),
    ("Paris", "2026-02", 130, "b@exemple.test"),
    ("Lyon", "2026-01", 100, "c@exemple.test"),
    ("Lille", "2026-01", 60, "d@exemple.test"),
]


@pytest.fixture
def projet_d(racine: Path) -> str:
    """Projet `ventes` (ville, mois, ca, email), analyse `ca-par-ville`, document `plan-2026`."""
    identifiant = projets.creer_projet(racine, "Ventes D")["id"]
    projets.ajouter_source(
        racine, identifiant, "ventes.csv", csv_ln(("ville", "mois", "ca", "email"), LIGNES_VENTES_D)
    )
    sql = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
    resultat = requetes.interroger(racine, identifiant, sql, "ca-par-ville", "CA, en k€")
    assert resultat.ok, resultat.texte
    texte_plan = "Le plan fixe l'objectif annuel à 4,2 M€ sur le périmètre France.\n"
    fiche = connaissances.ajouter_document(
        racine, identifiant, "plan-2026.md", texte_plan.encode("utf-8")
    )
    connaissances.definir_entete(
        racine,
        identifiant,
        fiche["id"],
        {"title": "Plan 2026", "description": "", "tags": [], "tables": [], "status": "stable"},
    )
    return identifiant


def test_un_import_ne_peut_pas_retirer_sensible(racine: Path, projet_d: str):
    # Bug attrapé : `definir_contrat(origine="import")` accepte `sensible` vrai → faux.
    projet = projet_d
    contrat = contrats.lire_contrat(racine, projet, "ventes")
    col(contrat, "email")["sensible"] = True
    contrats.definir_contrat(racine, projet, "ventes", contrat)
    avant = contrats.lire_contrat(racine, projet, "ventes")

    with pytest.raises(ErreurProjet, match="sensible"):
        contrats.definir_contrat(
            racine,
            projet,
            "ventes",
            {"colonnes": [{"nom": "email", "sensible": False}]},
            origine="import",
        )

    assert contrats.lire_contrat(racine, projet, "ventes") == avant
    # L'utilisateur, lui, peut le retirer.
    contrats.definir_contrat(
        racine, projet, "ventes", {"colonnes": [{"nom": "email", "sensible": False}]}
    )
    assert col(contrats.lire_contrat(racine, projet, "ventes"), "email")["sensible"] is False


def test_un_import_ne_peut_pas_changer_un_role(racine: Path, projet_d: str):
    # Bug attrapé : `definir_contrat(origine="import")` accepte un changement de `role`.
    avant = contrats.lire_contrat(racine, projet_d, "ventes")
    assert col(avant, "ville")["role"] == "dimension"

    with pytest.raises(ErreurProjet, match=r"[Rr]ôle"):
        contrats.definir_contrat(
            racine,
            projet_d,
            "ventes",
            {"colonnes": [{"nom": "ville", "role": "autre"}]},
            origine="import",
        )

    assert contrats.lire_contrat(racine, projet_d, "ventes") == avant


# --- Type sémantique `montant` et `pourcentage` (spec 39) ----------------------------------------

PROJET_39 = "inference"
TABLE_39 = "donnees"
LIGNES_39 = 20
NOMS_39 = {"pourcentage": "taux", "montant": "montant"}
VALEURS_39: dict[str, list[Any]] = {
    "pourcentage": [0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5],
    "montant": [120.5, 80, 310.25, 45.9, 1500, 99.99, 12, 640, 275.5, 33],
    "courriel": [f"personne{i}@exemple.fr" for i in range(10)],
}
# Le voisin de chaque type : une colonne qui lui ressemble sans l'être. `None` pour les valeurs :
# mêmes valeurs que la bonne colonne, sous un nom neutre (le nom est obligatoire).
VOISINS_39: dict[str, tuple[str, list[Any] | None]] = {
    "pourcentage": ("taux_ko", [150 + 50 * i for i in range(10)]),
    "montant": ("valeur_x", None),
}
ATTENDU_AU_CONTRAT_39: dict[str, dict[str, Any]] = {
    "pourcentage": {"role": "mesure", "additivite": "non_additive", "unite": "%"},
    "montant": {"role": "mesure", "additivite": "additive"},
}
TYPES_SENSIBLES_39 = ("courriel", "telephone", "iban")
NOM_NEUTRE = "valeur_x"


def a_longueur(valeurs_: Sequence[Any], n: int = LIGNES_39) -> list[Any]:
    """`valeurs_` répétées en rond jusqu'à `n` lignes."""
    return list(itertools.islice(itertools.cycle(valeurs_), n))


def csv_colonnes(colonnes: Mapping[str, Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(list(colonnes))
    ecrivain.writerows(zip(*colonnes.values(), strict=True))
    return f.getvalue().encode("utf-8")


def deposer_39(racine: Path, colonnes: Mapping[str, Sequence[Any]]) -> dict:
    return projets.ajouter_source(racine, PROJET_39, f"{TABLE_39}.csv", csv_colonnes(colonnes))


def colonne(profil_: dict, nom: str) -> dict:
    return next(c for c in profil_["colonnes"] if c["nom"] == nom)


@pytest.fixture
def racine_39(tmp_path: Path) -> Path:
    """Dossier des données, avec le projet `inference` créé."""
    racine = tmp_path / "donnees"
    assert projets.creer_projet(racine, "Inference")["id"] == PROJET_39
    return racine


@pytest.mark.parametrize("type_", ["montant", "pourcentage"])
def test_le_type_exige_le_nom_et_se_tait_sur_la_colonne_voisine(racine_39, type_):
    # Bug attrapé : les valeurs seules (des nombres, des parts) suffisent à poser le type, ou un
    # motif trop large le pose sur la colonne voisine (un taux de 150 à 600).
    bonnes = a_longueur(VALEURS_39[type_])
    colonnes = {NOMS_39[type_]: bonnes, NOM_NEUTRE: bonnes}
    nom_voisin, valeurs_voisines = VOISINS_39[type_]
    if valeurs_voisines is not None:
        colonnes[nom_voisin] = a_longueur(valeurs_voisines)

    profil_ = deposer_39(racine_39, colonnes)

    assert colonne(profil_, NOMS_39[type_])["type_semantique"] == type_
    assert colonne(profil_, NOM_NEUTRE)["type_semantique"] is None
    assert colonne(profil_, nom_voisin)["type_semantique"] != type_


@pytest.mark.parametrize("type_", ["montant", "pourcentage"])
def test_le_contrat_est_prerempli_selon_le_type_retenu_avec_l_origine_regle(racine_39, type_):
    nom = NOM_NEUTRE if type_ in TYPES_SENSIBLES_39 else NOMS_39[type_]
    profil_ = deposer_39(racine_39, {nom: a_longueur(VALEURS_39[type_])})
    assert colonne(profil_, nom)["type_semantique"] == type_

    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)

    c = col(contrat, nom)
    for champ, valeur in ATTENDU_AU_CONTRAT_39[type_].items():
        assert c[champ] == valeur, champ
    assert c["sensible"] is (type_ in TYPES_SENSIBLES_39)
    assert c["libelle"] != ""
    for champ in ("role", "agregation", "sensible"):
        assert c["origines"][champ] == "regle", champ
    if c["role"] == "mesure":
        assert c["origines"]["additivite"] == "regle"


def test_un_pourcentage_est_une_mesure_non_additive_dont_l_agregation_n_est_pas_somme(racine_39):
    # Bug attrapé : `non_additive` avec `agregation` `somme` (la spec 25 refuse cette paire : le
    # contrat prérempli ne passerait plus `definir_contrat`). `ratio` n'est pas un mot de la règle
    # « moyenne » de la spec 08 : seul le type sémantique peut proposer `non_additive` ici.
    deposer_39(racine_39, {"ratio_remise": a_longueur(VALEURS_39["pourcentage"])})

    contrat = contrats.lire_contrat(racine_39, PROJET_39, TABLE_39)

    ratio = col(contrat, "ratio_remise")
    assert ratio["additivite"] == "non_additive"
    assert ratio["agregation"] != "somme"
    contrats.definir_contrat(racine_39, PROJET_39, TABLE_39, contrat)  # ne lève pas


def test_au_redepot_une_colonne_dont_l_utilisateur_a_retire_sensible_reste_non_sensible(
    racine_39,
):
    # Bug attrapé : la détection par les valeurs repose « sensible » à chaque dépôt, malgré le choix
    # de l'utilisateur (la détection ne peut que proposer, jamais l'emporter sur lui).
    racine = racine_39
    colonnes = {
        NOM_NEUTRE: a_longueur(VALEURS_39["courriel"]),
        "ville": a_longueur(["Paris", "Lyon"]),
    }
    deposer_39(racine, colonnes)
    contrat = contrats.lire_contrat(racine, PROJET_39, TABLE_39)
    assert col(contrat, NOM_NEUTRE)["sensible"] is True
    col(contrat, NOM_NEUTRE)["sensible"] = False
    contrats.definir_contrat(racine, PROJET_39, TABLE_39, contrat)

    deposer_39(racine, colonnes)

    relu = contrats.lire_contrat(racine, PROJET_39, TABLE_39)
    assert col(relu, NOM_NEUTRE)["sensible"] is False
    assert col(relu, NOM_NEUTRE)["origines"]["sensible"] == "utilisateur"


# --- Redépôt d'un même fichier (specs 22 et 27) --------------------------------------------------


def test_redeposer_le_meme_fichier_garde_l_empreinte_et_ne_rend_que_identique(racine):
    # Bug attrapé : l'heure du dépôt ou un sel entre dans l'empreinte (tout redépôt périme tout) ;
    # `identique` accompagné d'autres constats, dont « le maximum n'a pas avancé ».
    id_projet = projets.creer_projet(racine, "Qualite")["id"]
    lignes = [(("Paris", "Lyon")[i % 2], 10 + i, f"2026-01-{i + 1:02d}") for i in range(20)]
    premier = deposer(racine, id_projet, "ventes", ("ville", "ca", "jour"), lignes)

    second = deposer(racine, id_projet, "ventes", ("ville", "ca", "jour"), lignes)

    assert second["empreinte"] == premier["empreinte"]
    derive = second["compte_rendu"]["derive"]
    assert derive["etat"] == "faite", derive
    assert [c["type"] for c in derive["constats"]] == ["identique"]


# --- Forme des valeurs et index (spec 24) ---------------------------------------------------------


def test_forme_rend_une_meme_chaine_pour_les_graphies_d_une_valeur():
    # Bug attrapé : accents, casse, tiret ou cédille gardés ; l'apostrophe typographique (U+2019)
    # oubliée ; les espaces multiples gardées.
    for graphie in ["Saint-Étienne", "saint etienne", "SAINT ETIENNE", "Saint  -  Étienne"]:
        assert valeurs.forme(graphie) == "saint etienne", graphie
    assert valeurs.forme("L'Haÿ-les-Roses") == "l hay les roses"
    assert valeurs.forme(f"L{chr(0x2019)}Isle-Adam") == "l isle adam"
    assert valeurs.forme("Besançon") == "besancon"


def csv_24(entete: Sequence[str], lignes: Sequence[Sequence[Any]]) -> bytes:
    def cellule(valeur: Any) -> str:
        texte_ = str(valeur)
        return f'"{texte_}"' if "," in texte_ else texte_

    corps = "\n".join(",".join(cellule(v) for v in ligne) for ligne in lignes)
    return (",".join(entete) + "\n" + corps + "\n").encode("utf-8")


VILLES_24 = [("Lyon", 6), ("Paris", 5), ("Marseille", 4), ("Saint-Étienne", 3), ("Lille", 2)]
VILLES_24 += [("Montpellier", 1)]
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


def lignes_ventes_24() -> list[list[Any]]:
    suite_villes = [ville for ville, n in VILLES_24 for _ in range(n)]
    suite_canaux = [canal for canal, n in CANAUX_24 for _ in range(n)]
    return [
        [
            ville,
            suite_canaux[i % len(suite_canaux)],
            "DE" if i == 20 else "FR",
            f"2026-0{i % 3 + 1}",
            "à revoir" if i in (3, 9) else "",
            10 + i,
        ]
        for i, ville in enumerate(suite_villes)
    ]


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


def test_lire_index_rend_l_index_du_depot_et_un_mot_vide_ou_un_nombre_seul_ne_reconnait_rien(
    racine, reglages_24
):
    # Bug attrapé : `lire_index` lit un autre fichier (le profil), ou perd l'ordre des valeurs ;
    # « 2026 » reconnu comme un mot de « 2026-01 » ou de « Promo 2026 », « entre » rapproché de
    # « Centre ».
    entete = ("ville", "canal", "pays", "mois", "commentaire", "ca")
    id_projet = creer(
        racine,
        "Ventes 24",
        {
            "ventes": csv_24(entete, lignes_ventes_24()),
            "agences": csv_24(("nom", "ville", "region"), AGENCES_24),
        },
    )
    contrat = contrats.lire_contrat(racine, id_projet, "ventes")
    col(contrat, "ville")["role"] = "dimension"
    contrats.definir_contrat(racine, id_projet, "ventes", contrat)

    lu = valeurs.lire_index(dossier(racine, id_projet), "agences")

    fichier = dossier(racine, id_projet) / "sources" / "agences.valeurs.json"
    ecrit = json.loads(fichier.read_text(encoding="utf-8"))
    assert lu["colonnes"]["nom"] == ecrit["colonnes"]["nom"]
    assert lu["colonnes"]["nom"]["valeurs"][:2] == [["Gare Nord", 3], ["Vieux Port", 2]]
    for demande in ("2026", "entre"):
        assert list(valeurs.reconnaitre(racine, id_projet, demande)) == [], demande


# --- Plafond de colonnes d'un dépôt ---------------------------------------------------------------


def test_un_fichier_a_max_colonnes_colonnes_est_accepte(racine, monkeypatch):
    monkeypatch.setattr(config, "MAX_COLONNES", 3)
    id_projet = creer(racine)

    profil_ = projets.ajouter_source(racine, id_projet, "large.csv", b"a,b,c\n1,2,3\n")

    assert len(profil_["colonnes"]) == 3
