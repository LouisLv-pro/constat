"""Spec 112 (tableaux de bord), « Trames et grilles » : `constat.trames` et l'action `lire_trames`.
Ni modèle, ni réseau, ni clé.

Hypothèses de ces tests, au-delà de la spec :
- `placer`, `grille_conseillee` et `nommee` parlent par ids : `placer("equilibree", ["chiffre"])`,
  `grille_conseillee([...])` rend l'id d'une grille, `nommee("...")` l'id d'une trame ou `None` ;
- `permises(racine, projet)` se parcourt et donne des ids de trames ;
- `raison` vaut `None` pour une trame possible ; sinon elle nomme ce qui manque (« date », « dimension ») ;
- « toute ligne sauf les dernières occupées est pleine » : les douze colonnes sont prises sur chaque
  ligne située au-dessus de celle où commence la dernière vignette ;
- un graphique prend ses trois lignes même à la place prévue pour un chiffre ;
- `role_de` : la spec nomme quatre rôles sans dire lequel va à chaque composition ; seules les formes
  sans ambiguïté ont ici un rôle fixé, les autres graphiques ne doivent pas passer pour un chiffre ;
- `grille_conseillee` tient compte des rôles : des chiffres seuls et des graphiques seuls diffèrent ;
- `nommee` : un nom de plusieurs mots (« Suivi mensuel ») se reconnaît sans le mot « trame » ;
- un projet sans source ne permet aucune trame.

La forme interne de `TRAMES` et de `GRILLES` n'est pas au contrat : seuls leurs ids sont lus ici, le
reste passe par `catalogue`.
"""

import csv
import hashlib
import importlib
import io
import itertools
import json
import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from starlette.testclient import TestClient

from constat import config, graphe_projet, projets, rendu, routes

ORIGINE = {"Origin": "http://localhost:1420"}
COLONNES = 12

FAMILLES = {
    "Vue d'ensemble": (
        "Synthèse sur une page ; Vue d'ensemble et détail ; Chiffres clés ; Revue de direction ; "
        "Tour de contrôle"
    ),
    "Suivi": (
        "Suivi mensuel ; Suivi hebdomadaire ; Cumul de l'année ; Année contre année ; Saisonnalité ; "
        "Tendances par segment"
    ),
    "Objectifs": "Réalisé et objectif ; Écarts à l'objectif ; Avancement par équipe",
    "Classements": (
        "Palmarès ; Répartition ; Concentration ; Premiers et derniers ; Parts dans le temps"
    ),
    "Comparaisons": (
        "Deux périodes ; Segments face à face ; Matrice croisée ; Positionnement ; "
        "Explication d'un écart"
    ),
    "Métiers": (
        "Ventes ; Produits ; Clients ; Réseau de magasins ; Budget et dépenses ; Stocks ; "
        "Opérations et délais ; Qualité et incidents ; Service client ; Équipe ; Campagnes ; "
        "Abonnements"
    ),
}
TRAMES = {nom: famille for famille, noms in FAMILLES.items() for nom in noms.split(" ; ")}
GRILLES = {
    *("Équilibrée", "Bandeau et évolution", "Évolution et côté", "Grand graphique"),
    *("Colonne de chiffres", "Deux colonnes", "Trois colonnes", "Mosaïque", "Tableau large"),
    *("Classement et détail", "Comparaison", "Sur une page", "Dense", "Croisement", "Récit"),
    "Chiffres seuls",
}
APOSTROPHE_COURBE = chr(0x2019)
# Celles qui n'ont aucun sens sans une date.
DATEES = {
    *("Suivi mensuel", "Suivi hebdomadaire", "Cumul de l'année", "Année contre année"),
    *("Saisonnalité", "Tendances par segment", "Parts dans le temps", "Deux périodes"),
}


def trames() -> Any:
    """`constat.trames`, chargé à l'exécution : tant qu'il manque, chaque test échoue seul."""
    return importlib.import_module("constat.trames")


def sans_accents(texte: str) -> str:
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if not unicodedata.combining(c))


def plat(texte: str) -> str:
    """Un nom comparable : l'apostrophe droite ou courbe ne compte pas."""
    return texte.replace(APOSTROPHE_COURBE, "'")


# --- Projets ------------------------------------------------------------------------------------

JOURS = [f"2026-{mois:02d}-{jour:02d}" for mois in range(1, 7) for jour in (3, 17)]
VILLES = ("Lyon", "Paris", "Lille")
PRODUITS = ("Chaise", "Table", "Lampe")
SOURCES: dict[str, tuple[tuple[str, ...], list[tuple[Any, ...]]]] = {
    "complet": (
        ("jour", "ville", "produit", "ca", "objectif"),
        [
            (j, v, p, 100 + 7 * i, 110 + 5 * i)
            for i, (j, v, p) in enumerate(itertools.product(JOURS, VILLES, PRODUITS))
        ],
    ),
    "sans-date": (
        ("ville", "produit", "ca"),
        [
            (v, p, 100 + 7 * i)
            for i, (v, p) in enumerate(itertools.product(VILLES, PRODUITS))
            for _ in range(2)
        ],
    ),
    "une-dimension": (
        ("ville", "ca"),
        [(v, 100 + 7 * i) for i, (_, v) in enumerate(itertools.product(PRODUITS, VILLES))],
    ),
}


@pytest.fixture(scope="module")
def racine(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Un projet par entrée de `SOURCES`, plus `vide`. Aucun test n'y écrit."""
    racine = tmp_path_factory.mktemp("trames112") / "donnees"
    for nom, (colonnes, lignes) in SOURCES.items():
        assert projets.creer_projet(racine, nom)["id"] == nom
        f = io.StringIO()
        csv.writer(f).writerows([colonnes, *lignes])
        projets.ajouter_source(racine, nom, "ventes.csv", f.getvalue().encode("utf-8"))
    projets.creer_projet(racine, "vide")
    return racine


@pytest.fixture
def catalogue(racine: Path) -> dict[str, Any]:
    return trames().catalogue(racine, "complet")


@pytest.fixture
def noms(catalogue: dict[str, Any]) -> dict[str, str]:
    """Le nom de chaque trame, par id."""
    return {t["id"]: plat(t["nom"]) for t in catalogue["trames"]}


# --- Le catalogue ---------------------------------------------------------------------------------


def test_le_catalogue_porte_les_trames_de_la_spec_chacune_dans_sa_famille(
    catalogue: dict[str, Any],
) -> None:
    # Bug attrapé : une trame oubliée, ou rangée sous une famille qui n'existe pas ; elle ne se
    # trouve alors ni par famille ni par son nom.
    familles = {f["id"]: plat(f["nom"]) for f in catalogue["familles"]}
    lues = {plat(t["nom"]): familles.get(t["famille"]) for t in catalogue["trames"]}

    assert {nom: lues.get(nom) for nom in TRAMES} == TRAMES
    ids = [t["id"] for t in catalogue["trames"]]
    assert len(ids) == len(set(ids)) >= 36
    assert set(ids) == set(trames().TRAMES)


def test_le_catalogue_porte_seize_grilles_toutes_differentes(catalogue: dict[str, Any]) -> None:
    # Bug attrapé : deux grilles recopiées sans changer leurs places ; « Mise en page » ne fait rien.
    grilles = catalogue["grilles"]

    assert {plat(g["nom"]) for g in grilles} >= GRILLES
    assert {g["id"] for g in grilles} == set(trames().GRILLES)
    dessins = {json.dumps(g["places"], sort_keys=True) for g in grilles}
    assert len(dessins) == len(grilles) >= 16
    assert all(g["places"] for g in grilles)


def test_une_trame_entiere_tient_dans_un_tour_meme_une_requete_a_la_fois() -> None:
    # Bug attrapé : une trame de trente vignettes : l'agent atteint son plafond d'appels avant de composer,
    # et l'utilisateur n'a que des requêtes. Il reste ici de quoi composer, répondre et corriger six fois.
    tailles = {
        nom: sum(len(onglet["vignettes"]) for onglet in trame["onglets"])
        for nom, trame in trames().TRAMES.items()
    }
    plafond = min(config.MAX_APPELS_MODELE_PAR_TOUR, config.MAX_APPELS_OUTILS_PAR_TOUR) - 8
    assert {nom: n for nom, n in tailles.items() if n > plafond} == {}


def test_les_ids_du_catalogue_sont_en_snake_case() -> None:
    # Bug attrapé : un id avec un accent ou une espace, que le modèle recopie mal dans `grille`.
    ids = [*trames().TRAMES, *trames().GRILLES]

    assert [i for i in ids if not re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)*", i)] == []


def test_chaque_trame_n_emploie_que_des_grilles_et_des_roles_connus_et_tout_y_a_une_place(
    catalogue: dict[str, Any],
) -> None:
    # Bug attrapé : une faute de frappe dans un id de grille ou un rôle, découverte seulement quand
    # quelqu'un choisit cette trame ; un onglet vide, ou plus de vignettes que l'outil n'en accepte.
    connus = {trames().role_de(c) for c in rendu.COMPOSITIONS}
    ecarts = []
    for trame in catalogue["trames"]:
        if not (trame["pour"].strip() and 1 <= len(trame["onglets"]) <= 6):
            ecarts.append((trame["id"], "pour ou onglets"))
        if len(trame["filtres"]) > 6 or not all(f.strip() for f in trame["filtres"]):
            ecarts.append((trame["id"], "filtres"))
        for onglet in trame["onglets"]:
            roles = [v["role"] for v in onglet["vignettes"]]
            decrites = all(v["montre"].strip() for v in onglet["vignettes"])
            if not (onglet["titre"].strip() and 1 <= len(roles) <= 12 and decrites):
                ecarts.append((trame["id"], onglet["titre"], "vignettes"))
            elif onglet["grille"] not in trames().GRILLES or not set(roles) <= connus:
                ecarts.append((trame["id"], onglet["titre"], onglet["grille"], roles))
            elif len(trames().placer(onglet["grille"], roles)) != len(roles):
                ecarts.append((trame["id"], onglet["titre"], "places"))

    assert ecarts == []


# --- Les rôles ------------------------------------------------------------------------------------

CHIFFRE, EVOLUTION, COMPARAISON, DETAIL = "chiffre", "evolution", "comparaison", "detail"
TOUT_SAUF_CHIFFRE = {EVOLUTION, COMPARAISON, DETAIL}
ROLES_PERMIS: dict[str, set[str]] = {
    "chiffre_cle": {CHIFFRE},
    "rangee_kpi": {CHIFFRE},
    "courbe": {EVOLUTION},
    "aire": {EVOLUTION},
    "barres": {COMPARAISON},
    "barres_groupees": {COMPARAISON},
    "barres_classees": {COMPARAISON},
    "tableau": {DETAIL},
    # La spec ne tranche pas : un graphique, donc plus haut qu'un chiffre.
    "kpi_tendance": {CHIFFRE, EVOLUTION},
    "anneau": TOUT_SAUF_CHIFFRE,
    "barres_courbe": TOUT_SAUF_CHIFFRE,
    "barres_empilees": TOUT_SAUF_CHIFFRE,
    "carte_chaleur": TOUT_SAUF_CHIFFRE,
    "cascade": TOUT_SAUF_CHIFFRE,
    "contributions": TOUT_SAUF_CHIFFRE,
    "nuage": TOUT_SAUF_CHIFFRE,
    "pente": TOUT_SAUF_CHIFFRE,
    "petits_multiples": TOUT_SAUF_CHIFFRE,
    "realise_objectif": TOUT_SAUF_CHIFFRE,
    "escalier": {EVOLUTION},  # spec 113
    "intervalles": {COMPARAISON},
}


def test_chacune_des_vingt_et_une_compositions_a_un_role() -> None:
    # Bug attrapé : une composition absente de la table : `KeyError` à la création, ou une courbe
    # placée comme un chiffre clé, sur une ligne de haut.
    lus = {c: sans_accents(trames().role_de(c)) for c in rendu.COMPOSITIONS}

    assert set(lus) == set(ROLES_PERMIS)
    assert {c: r for c, r in lus.items() if r not in ROLES_PERMIS[c]} == {}


# --- Placer ---------------------------------------------------------------------------------------


def roles_reels() -> dict[str, str]:
    """Les quatre rôles, écrits comme `constat.trames` les écrit."""
    role_de = trames().role_de
    return {
        CHIFFRE: role_de("chiffre_cle"),
        EVOLUTION: role_de("courbe"),
        COMPARAISON: role_de("barres"),
        DETAIL: role_de("tableau"),
    }


suites_de_roles = st.lists(
    st.sampled_from([CHIFFRE, EVOLUTION, COMPARAISON, DETAIL]), min_size=1, max_size=12
)


def placer(rang: int, suite: Sequence[str]) -> tuple[str, list[dict[str, int]]]:
    """La grille de ce rang (modulo leur nombre) et les places qu'elle donne à cette suite."""
    grilles = sorted(trames().GRILLES)
    grille = grilles[rang % len(grilles)]
    roles = roles_reels()
    return grille, trames().placer(grille, [roles[r] for r in suite])


@settings(max_examples=500)
@given(rang=st.integers(0, 47), suite=suites_de_roles)
def test_propriete_toute_vignette_a_sa_place_sans_chevauchement_ni_trou(
    rang: int, suite: list[str]
) -> None:
    # Bug attrapé : la septième vignette d'une grille à six places perdue ou posée sur une autre, une
    # vignette qui dépasse de la page, ou le trou laissé par une place que rien ne remplit.
    grille, places = placer(rang, suite)

    assert len(places) == len(suite), grille
    occupees: dict[tuple[int, int], int] = {}
    for i, place in enumerate(places):
        assert set(place) == {"colonne", "ligne", "largeur", "hauteur"}
        assert min(place.values()) >= 1, (grille, place)
        assert place["colonne"] + place["largeur"] - 1 <= COLONNES, (grille, place)
        for case in itertools.product(
            range(place["ligne"], place["ligne"] + place["hauteur"]),
            range(place["colonne"], place["colonne"] + place["largeur"]),
        ):
            assert case not in occupees, (grille, i, occupees[case], case)
            occupees[case] = i
    dernier_depart = max(place["ligne"] for place in places)
    trous = [
        ligne
        for ligne in range(1, dernier_depart)
        if sum((ligne, c) in occupees for c in range(1, COLONNES + 1)) < COLONNES
    ]
    assert trous == [], (grille, places)


@settings(max_examples=200)
@given(rang=st.integers(0, 47), suite=suites_de_roles)
def test_propriete_un_graphique_prend_au_moins_trois_lignes_quelle_que_soit_sa_place(
    rang: int, suite: list[str]
) -> None:
    # Bug attrapé : la taille suit la place prévue par la grille et non le rôle reçu ; une courbe
    # tombée à la place d'un chiffre clé est écrasée sur une ligne.
    grille, places = placer(rang, suite)

    hauteurs = [
        place["hauteur"]
        for role, place in zip(suite, places, strict=True)
        if role in (EVOLUTION, COMPARAISON)
    ]
    assert [h for h in hauteurs if h < 3] == [], (grille, places)


# --- La grille conseillée -------------------------------------------------------------------------


@given(suite=suites_de_roles)
def test_propriete_la_grille_conseillee_est_au_catalogue(suite: list[str]) -> None:
    # Bug attrapé : `None` ou un id inconnu pour une suite que personne n'a prévue (douze tableaux) ;
    # l'onglet sans grille ne s'ouvre pas.
    roles = roles_reels()

    assert trames().grille_conseillee([roles[r] for r in suite]) in trames().GRILLES


def test_un_onglet_de_chiffres_et_un_onglet_de_graphiques_n_ont_pas_la_meme_grille() -> None:
    # Bug attrapé : la même grille conseillée partout, sans regarder ce que l'onglet contient.
    roles = roles_reels()
    conseils = [trames().grille_conseillee([roles[r]] * 6) for r in (CHIFFRE, COMPARAISON)]

    assert conseils[0] != conseils[1]


# --- Une trame nommée dans un message -------------------------------------------------------------


@pytest.mark.parametrize(
    "ecrire",
    [
        # Le message que prépare le catalogue de l'interface.
        pytest.param(
            lambda nom: f"Crée un tableau de bord avec la trame {nom}.", id="message-prepare"
        ),
        pytest.param(lambda nom: f"utilise la trame {sans_accents(nom).upper()}", id="majuscules"),
        pytest.param(
            lambda nom: f"La trame {nom.replace(chr(39), APOSTROPHE_COURBE)} stp",
            id="apostrophe-courbe",
        ),
        pytest.param(lambda nom: f"Un tableau de bord « {nom} », par ville", id="guillemets"),
        pytest.param(lambda nom: f'Un dashboard "{nom.lower()}"', id="guillemets-droits"),
    ],
)
def test_chaque_trame_du_catalogue_est_reconnue_par_son_nom(
    noms: dict[str, str], ecrire: Any
) -> None:
    # Bug attrapé : un accent, une majuscule ou une apostrophe courbe qui empêche la trame choisie
    # d'arriver au modèle ; « Équipe » reconnue dans « Avancement par équipe ».
    lues = {nom: noms.get(trames().nommee(ecrire(nom)) or "") for nom in noms.values()}

    assert {nom: lue for nom, lue in lues.items() if lue != nom} == {}


@pytest.mark.parametrize(
    ("message", "attendue"),
    [
        ("Fais-moi la trame des ventes", "Ventes"),
        ("Prends la trame du suivi mensuel", "Suivi mensuel"),
        ("Applique la trame de l'équipe à ce projet", "Équipe"),
        # Un nom de plusieurs mots se reconnaît sans le mot « trame ».
        ("Un tableau de bord suivi mensuel du CA par ville", "Suivi mensuel"),
        # Le mot courant d'à côté ne prend pas la place de la trame nommée.
        ("Avec la trame Ventes, ajoute un onglet sur les stocks", "Ventes"),
        ("Des clients et des produits, avec la trame Palmarès", "Palmarès"),
    ],
)
def test_une_trame_se_nomme_avec_un_article_ou_au_milieu_d_une_phrase(
    noms: dict[str, str], message: str, attendue: str
) -> None:
    # Bug attrapé : « la trame des ventes » non reconnue, ou le premier mot du catalogue trouvé dans
    # la phrase retenu à la place de la trame demandée.
    assert noms.get(trames().nommee(message) or "") == attendue


@pytest.mark.parametrize(
    "message",
    [
        "",
        "Fais-moi un tableau de bord des ventes",
        "Un tableau de bord des stocks et des produits par ville",
        "Un dashboard pour l'équipe, avec les clients et les campagnes",
        "Montre la répartition du CA",
        # L'exemple de la spec : ni la trame « Produits », ni « Vue d'ensemble et détail ».
        "Fais-moi un tableau de bord des ventes, un onglet Vue d'ensemble, un onglet Produits, à "
        "filtrer par ville et par période.",
        # Le mot « trame » est là, mais il ne porte pas sur « ventes ».
        "Quelle trame me conseilles-tu pour suivre les ventes ?",
        "Utilise la trame Hologramme",
    ],
)
def test_un_mot_courant_n_est_pas_pris_pour_une_trame(message: str) -> None:
    # Bug attrapé : toute demande sur les ventes ou les stocks impose la trame du même nom, au lieu de
    # laisser l'agent choisir la plus proche.
    assert trames().nommee(message) is None


# --- Ce que les données permettent ----------------------------------------------------------------


def possibles(racine: Path, projet: str) -> dict[str, tuple[bool, str]]:
    """`{nom: (possible, raison)}`, après avoir vérifié que `permises` dit la même chose."""
    lues = trames().catalogue(racine, projet)["trames"]
    assert {t["id"] for t in lues if t["possible"]} == set(trames().permises(racine, projet))
    # Une raison se lit toujours sur une trame grisée, jamais sur une autre.
    assert [t["id"] for t in lues if t["possible"] == bool(t["raison"])] == []
    return {plat(t["nom"]): (t["possible"], t["raison"] or "") for t in lues}


def test_un_projet_date_a_plusieurs_dimensions_permet_les_trames_courantes(racine: Path) -> None:
    # Bug attrapé : un type de colonne mal lu (`date`, `nombre`) qui grise tout le catalogue.
    lues = possibles(racine, "complet")

    attendues = {"Suivi mensuel", "Palmarès", "Répartition", "Matrice croisée", "Ventes"}
    assert {nom for nom in attendues if not lues[nom][0]} == set()


def test_sans_date_les_trames_de_suivi_sont_impossibles_et_disent_qu_il_faut_une_date(
    racine: Path,
) -> None:
    # Bug attrapé : « Suivi mensuel » proposé sur un fichier sans date ; l'agent n'a rien à y mettre.
    # Ou, à l'inverse, un classement refusé avec elle.
    lues = possibles(racine, "sans-date")

    assert {nom for nom in DATEES if lues[nom][0]} == set()
    assert {nom for nom in DATEES if "date" not in lues[nom][1]} == set()
    assert lues["Palmarès"] == (True, "")
    assert lues["Répartition"] == (True, "")


def test_avec_une_seule_dimension_les_trames_qui_en_croisent_deux_disent_ce_qui_manque(
    racine: Path,
) -> None:
    # Bug attrapé : seule la date est contrôlée, une matrice croisée est proposée sur un fichier qui n'a
    # que des villes ; ou la même raison écrite pour toutes les trames.
    deux, une = possibles(racine, "sans-date"), possibles(racine, "une-dimension")

    perdues = {nom: raison for nom, (ok, raison) in une.items() if deux[nom][0] and not ok}
    assert "Matrice croisée" in perdues
    assert {nom: r for nom, r in perdues.items() if "dimension" not in r or "date" in r} == {}
    assert une["Palmarès"] == (True, "")


def test_un_projet_sans_source_ne_permet_aucune_trame_mais_les_montre_toutes(racine: Path) -> None:
    # Bug attrapé : le catalogue vide ou en erreur sur un projet neuf, au lieu de dire quoi déposer.
    lues = possibles(racine, "vide")

    assert set(lues) >= set(TRAMES)
    assert {nom for nom, (possible, _) in lues.items() if possible} == set()


# --- L'action `lire_trames` -----------------------------------------------------------------------


def photo(racine: Path) -> dict[str, str]:
    return {
        str(f.relative_to(racine)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in racine.rglob("*")
        if f.is_file()
    }


def par_la_file(racine: Path, demande: dict[str, Any]) -> dict[str, Any]:
    sortie = graphe_projet.build_graphe_projet(racine).invoke(demande)  # type: ignore[arg-type]
    return json.loads(json.dumps(sortie))


@pytest.fixture
def client(racine: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(config, "DATA_DIR", racine)
    return TestClient(routes.app, base_url="http://localhost:2024")


def test_lire_trames_rend_le_catalogue_par_la_route_et_par_la_file_sans_rien_ecrire(
    racine: Path, client: TestClient
) -> None:
    # Bug attrapé : l'action absente de `LECTURES` (le catalogue attend la fin du tour), un champ
    # renommé que l'interface ne trouve plus, ou un objet Python que le JSON ne sait pas écrire.
    demande = {"action": "lire_trames", "projet": "sans-date"}
    avant = photo(racine)

    reponse = client.post("/constat/projet/lecture", json=demande, headers=ORIGINE)

    assert reponse.status_code == 200, reponse.text
    assert reponse.json() == par_la_file(racine, demande)
    assert reponse.json()["ok"] is True, reponse.json()
    assert photo(racine) == avant
    lu = reponse.json()["resultat"]
    assert lu == json.loads(json.dumps(trames().catalogue(racine, "sans-date")))
    assert set(lu) == {"familles", "grilles", "trames"}
    assert {frozenset(f) for f in lu["familles"]} == {frozenset({"id", "nom"})}
    assert {frozenset(g) for g in lu["grilles"]} == {frozenset({"id", "nom", "places"})}
    champs = {"id", "nom", "famille", "pour", "possible", "raison", "onglets", "filtres"}
    assert {frozenset(t) for t in lu["trames"]} == {frozenset(champs)}
    onglets = [o for t in lu["trames"] for o in t["onglets"]]
    assert {frozenset(o) for o in onglets} == {frozenset({"titre", "grille", "vignettes"})}
    vignettes = {frozenset(v) for o in onglets for v in o["vignettes"]}
    assert vignettes == {frozenset({"role", "montre"})}


def test_lire_trames_d_un_projet_inconnu_est_un_refus_lisible(racine: Path) -> None:
    # Bug attrapé : un catalogue rendu pour un projet qui n'existe pas, ou une erreur du système.
    refus = par_la_file(racine, {"action": "lire_trames", "projet": "absent"})
    temoin = par_la_file(racine, {"action": "ouvrir", "projet": "absent"})

    assert refus["ok"] is False
    assert refus["erreur"] == temoin["erreur"]
