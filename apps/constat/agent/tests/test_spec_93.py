"""Spec 93 (compte rendu d'une page ou plusieurs), décision 0029, côté agent : lexique, pagination,
publication, lecture, éditions, rejeu, et `composer_support` par `build_agent`. Ni réseau, ni clé.

Ce que la spec laisse ouvert : les annexes viennent après les prochaines étapes, comme dans le
diaporama ; un bloc `section` porte le chemin de son intercalaire (`sections[0]`), et un éventuel
bloc « Annexes » (chemin `annexes`) est ignoré ; un nombre de pages hors de 1 à 20 ne sort pas de
ces bornes, sans dire s'il est ignoré ou ramené ; l'ordre de `hors_page` n'est pas vérifié.
"""

import copy
import csv
import importlib
import io
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat import automatisations, config, contrats, decisions, projets, requetes, supports
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

D0 = "sections[0].diapositives[0]"
UNE_PAGE = {"forme": "compte_rendu", "pages": 1}
DEUX_PAGES = {"forme": "compte_rendu", "pages": 2}
SANS_LIMITE = {"forme": "compte_rendu", "pages": None}
DIAPORAMA = {"forme": "diaporama", "pages": None}
MONTANT_MINIMAL = 50_000  # toute cellule numérique dépasse les pixels d'une page

ANALYSES = {
    f"{mesure}-{nom}": f"SELECT {cle}, sum({mesure}_qzx) AS {mesure}_qzx FROM ventes GROUP BY 1 ORDER BY 1"
    for mesure in ("montant", "marge")
    for nom, cle in (("zone", "zone_qzx"), ("ville", "ville_qzx"), ("mois", "mois_qzx"))
}
ZONE_MOIS = (
    "SELECT zone_qzx, mois_qzx, sum(montant_qzx) AS montant_qzx FROM ventes "
    "GROUP BY 1, 2 ORDER BY 1, 2"
)


# --- Projet et demandes ---------------------------------------------------------------------------
class Projet:
    def __init__(self, racine: Path, id_projet: str | None = None) -> None:
        self.racine = racine
        self.id = id_projet or projets.creer_projet(racine, "Ventes")["id"]

    def sensible(self, nom: str) -> None:
        contrat = contrats.lire_contrat(self.racine, self.id, "ventes")
        for colonne in contrat["colonnes"]:
            colonne["sensible"] = colonne["nom"] == nom
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat)

    def composer(self, demande: dict[str, Any], mise_en_page: Any = None) -> Any:
        options: dict[str, Any] = {"mise_en_page": mise_en_page}
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(demande), **options)
        assert resultat.ok is True, resultat.texte
        return resultat

    def publier(self, demande: dict[str, Any], mise_en_page: Any = None) -> dict[str, Any]:
        return self.composer(demande, mise_en_page).fiche

    def ecrit(self, fiche: dict[str, Any]) -> dict[str, Any]:
        dossier = self.racine / "projets" / self.id / "supports" / fiche["support"]
        return json.loads((dossier / f"v{fiche['version']}" / "support.json").read_text("utf-8"))

    def lire(self, fiche: dict[str, Any]) -> dict[str, Any]:
        lu = supports.lire_support(self.racine, self.id, fiche["support"], fiche["version"])
        return lu["support"]


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> Projet:
    p = Projet(tmp_path_factory.mktemp("base93") / "donnees")
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(("zone_qzx", "ville_qzx", "mois_qzx", "montant_qzx", "marge_qzx"))
    villes = [("Nordqx", "Vaqx"), ("Nordqx", "Vbqx"), ("Sudqx", "Vcqx"), ("Estqx", "Vdqx")]
    for i, (zone, ville) in enumerate(villes):
        for mois in range(1, 5):
            montant = MONTANT_MINIMAL + 1000 * i + 100 * mois
            ecrivain.writerow((zone, ville, f"2026-0{mois}", montant, montant + 7))
    projets.ajouter_source(p.racine, p.id, "ventes.csv", f.getvalue().encode("utf-8"))
    for id_analyse, sql in {**ANALYSES, "zone-mois": ZONE_MOIS}.items():
        assert requetes.interroger(p.racine, p.id, sql, id_analyse, id_analyse).ok
    return p


@pytest.fixture
def p(base: Projet, tmp_path: Path) -> Projet:
    shutil.copytree(base.racine, tmp_path / "donnees")
    return Projet(tmp_path / "donnees", id_projet=base.id)


def diapositive(analyse: str, titre: str = "Le montant progresse", **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": titre, **champs}


def demande_de(*sections: list[dict[str, Any]], titre: str = "Bilan des zones") -> dict[str, Any]:
    parties = [{"titre": f"Partie {'abcd'[i]}", "diapositives": s} for i, s in enumerate(sections)]
    return {"titre": titre, "sections": parties, "conclusion": ["Suivre les ventes"]}


COURTE = demande_de([diapositive("montant-zone"), diapositive("montant-mois", "La marge suit")])


def longue() -> dict[str, Any]:
    """Seize constats aux titres distincts, en quatre sections : trop pour une page."""
    diapos = [
        diapositive(list(ANALYSES)[k % 6], f"Le constat {lettre} progresse")
        for k, lettre in enumerate("abcdefghijklmnop")
    ]
    return demande_de(*(diapos[i : i + 4] for i in range(0, 16, 4)))


# --- Pagination : diapositives faites à la main ---------------------------------------------------
def module() -> Any:
    """`constat.compte_rendu`, chargé à l'exécution : tant qu'il manque, chaque test échoue seul."""
    return importlib.import_module("constat.compte_rendu")


def constat(i: int, composition: str = "barres", taille: int = 3, **champs: Any) -> dict[str, Any]:
    chemin = f"sections[0].diapositives[{i}]"
    noms = [f"Ligne {k}" for k in range(taille)]
    donnees: dict[str, Any] = {
        "categories": noms,
        "series": [{"nom": "A", "valeurs": [7] * taille}],
    }
    if composition == "tableau":
        donnees = {"colonnes": ["Zone", "A"], "lignes": [[n, "7"] for n in noms], "restantes": 0}
    elif composition == "petits_multiples":
        panneaux = [{"nom": n, "valeurs": [7, 8]} for n in noms]
        donnees = {"categories": ["Avant", "Après"], "panneaux": panneaux, "min": 7, "max": 8}
    dessin = {
        "chemin": f"{chemin}.graphiques[0]",
        "analyse": "a",
        "composition": "barres" if composition == "comparaison" else composition,
        "encodage": {"categorie": "zone", "valeurs": ["a"], "serie": None},
        "donnees": donnees,
        "libelle": "Analyse a",
    }
    dispositions = {"comparaison": "deux_graphiques", "petits_multiples": "pleine_largeur"}
    return {
        "gabarit": "comparaison" if composition == "comparaison" else "preuve",
        "chemin": chemin,
        "titre": f"Constat {i}",
        "sous_titre": None,
        "commentaire": None,
        "cle": False,
        "annexe": False,
        "graphiques": [dessin] * (2 if composition == "comparaison" else 1),
        "disposition": dispositions.get(composition, "graphique"),
        **champs,
    }


def encadres(n: int, texte: str = "Montant") -> list[dict[str, Any]]:
    cellule = {"analyse": "a", "colonne": "montant", "valeur": 7, "libelle": texte, "unite": None}
    return [{**cellule, "ligne": i + 1} for i in range(n)]


def support_de(constats: list[dict[str, Any]], texte: str = "Suivre") -> dict[str, Any]:
    annexes = [c for c in constats if c["annexe"]]
    intercalaire = {"gabarit": "intercalaire", "chemin": "annexes", "titre": "Annexes"}
    synthese = constat(99, titre="L'essentiel", points=[texte] * 3, encadres=encadres(4, texte))
    diapositives = [
        {"gabarit": "couverture", "chemin": "couverture", "periode": "janvier à avril 2026"},
        {**synthese, "gabarit": "synthese", "graphiques": [], "disposition": "rangee"},
        *(c for c in constats if not c["annexe"]),
        {"gabarit": "conclusion", "chemin": "conclusion", "actions": [texte] * 5},
        *([intercalaire, *annexes] if annexes else []),
    ]
    return {"format": 2, "titre": texte, "sous_titre": texte, "diapositives": diapositives}


def blocs(pagination: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for page in pagination["pages"] for r in page["rangees"] for b in r["blocs"]]


def chemins(pagination: dict[str, Any], *types: str) -> list[str]:
    return [b["chemin"] for b in blocs(pagination) if b["type"] in (types or ("constat",))]


def hors_page(pagination: dict[str, Any]) -> set[str]:
    return {c["chemin"] for c in pagination["hors_page"]}


# --- Lexique --------------------------------------------------------------------------------------
FORMULES = [
    ("compte_rendu", None, "Fais-moi un compte rendu des ventes | COMPTE-RENDU des ventes"),
    ("compte_rendu", None, "Prépare un rapport sur les ventes | Une note de synthèse des retours"),
    ("compte_rendu", None, "Donne-moi ça en PDF | Mets le bilan au format A4"),
    ("compte_rendu", None, "Un compte rendu en PDF de ma présentation"),
    ("compte_rendu", 1, "Résume les ventes en une page | synthèse d'une page pour la direction"),
    ("compte_rendu", 2, "Le bilan sur 2 pages | Un rapport d'une ou deux pages"),
    ("compte_rendu", 2, "Les ventes par rapport à 2025, en 2 pages"),
    ("compte_rendu", 3, "Un compte rendu de 3 pages | Un rapport de 2 à 3 pages"),
    ("compte_rendu", 20, "Un rapport de 20 pages"),
    ("diaporama", None, "Fais un diaporama des ventes | Une présentation pour lundi"),
    ("diaporama", None, "Des slides sur les ventes | Un PowerPoint des ventes"),
    ("diaporama", None, "Une présentation en PDF | Le rapport entre prix et volume, en diaporama"),
]


@pytest.mark.parametrize(
    ("message", "forme", "pages"), [(m, f, n) for f, n, ms in FORMULES for m in ms.split(" | ")]
)
def test_le_lexique_lit_la_mise_en_page_et_le_nombre_de_pages(
    message: str, forme: str, pages: int | None
) -> None:
    # Bug attrapé : une formule oubliée, la borne basse d'un intervalle retenue, « PDF » qui
    # l'emporte sur « présentation », ou un piège qui masque la vraie demande de la phrase.
    assert decisions.mise_en_page_dans_message(message) == {"forme": forme, "pages": pages}


@pytest.mark.parametrize(
    "message",
    [
        *("", "  \n ", "ajoute la panne", "ajoute une diapositive sur la panne"),
        "Compare les ventes par rapport à l'an dernier",
        "Quel est le rapport entre le prix et le volume ?",
        *("Les visites de la page web", "Les ventes de la page produit"),
        *("Combien de pages vues en mars ?", "le trafic d'une page", "les 3 pages les plus vues"),
        "à partir du PDF, fais un support",
    ],
)
def test_le_lexique_ne_lit_aucune_mise_en_page_dans_un_piege(message: str) -> None:
    # Bug attrapé : un mot cherché seul (« rapport », « page », « PDF » lu en entrée), qui change
    # la mise en page d'un support sans qu'on l'ait demandé.
    assert decisions.mise_en_page_dans_message(message) is None


@pytest.mark.parametrize(
    ("message", "attendu"),
    [
        # Le nombre de pages, dit autrement.
        ("Résume en une page les ventes de mars", ("compte_rendu", 1)),
        ("Mets-moi ça sur une seule page", ("compte_rendu", 1)),
        ("Un one-pager des ventes", ("compte_rendu", 1)),
        ("Synthèse des ventes, 1 page", ("compte_rendu", 1)),
        ("Fais une page de synthèse", ("compte_rendu", 1)),
        ("Réduis le compte rendu à une page", ("compte_rendu", 1)),
        ("Transforme la présentation en rapport", ("compte_rendu", None)),
        ("Fais la présentation des ventes", ("diaporama", None)),
        ("Refais la présentation en compte rendu", ("compte_rendu", None)),
        ("Un compte rendu en 2 pages par région", ("compte_rendu", 2)),
        # Le compte rendu est la source, le diaporama le but.
        ("Fais un diaporama du rapport de ventes", ("diaporama", None)),
        ("Transforme le compte rendu en diaporama", ("diaporama", None)),
        # Une retouche ne demande rien : elle garde la limite de pages en place.
        ("Ajoute la panne au compte rendu", None),
        ("Dans le rapport, corrige le premier titre", None),
        ("Change la présentation des chiffres du tableau", None),
        ("J'ai joint un PDF, fais un support sur les ventes", None),
        ("Quel est le rapport coût bénéfice ?", None),
        ("Refais le rapport en 2 pages", ("compte_rendu", 2)),
        ("Fais un support à partir du bilan de 12 pages", None),
    ],
)
def test_le_lexique_distingue_ce_qu_on_demande_de_ce_dont_on_parle(
    message: str, attendu: tuple[str, int | None] | None
) -> None:
    # Bug attrapé : « ajoute la panne au compte rendu » lu comme un compte rendu sans limite, qui
    # fait passer une page à trois ; ou la source nommée prise pour la forme voulue.
    lu = decisions.mise_en_page_dans_message(message)

    assert (lu and (lu["forme"], lu["pages"])) == attendu


@pytest.mark.parametrize("n", [0, 21, 50])
def test_un_nombre_de_pages_impossible_ne_sort_pas_des_bornes(n: int) -> None:
    # Bug attrapé : `pages: 0` (tout part hors page), ou une borne absente ou décalée d'un.
    lue = decisions.mise_en_page_dans_message(f"Un compte rendu de {n} pages")
    assert lue is not None and lue["forme"] == "compte_rendu"
    assert lue["pages"] in (None, *range(1, 21))


# --- Pagination -----------------------------------------------------------------------------------
def test_les_annexes_sortent_avant_les_constats_ordinaires_et_ceux_ci_par_la_fin() -> None:
    # Bug attrapé : les constats retirés dans l'ordre de lecture ou par la fin du document sans
    # égard aux annexes, ou un point clé retiré tant qu'il reste des constats ordinaires.
    annexes = [constat(90, annexe=True), constat(91, annexe=True)]
    cle = constat(50, cle=True)
    seules_annexes = avec_ordinaires = False
    for n in range(1, 25):
        ordinaires = [constat(i) for i in range(n)]
        support = support_de([*ordinaires, cle, *annexes])

        dehors = hors_page(module().paginer(support, 1))

        sortis = [c["chemin"] in dehors for c in ordinaires]
        assert sortis == sorted(sortis), (n, dehors)  # seulement les derniers
        if any(sortis):
            assert {a["chemin"] for a in annexes} <= dehors, n
        if cle["chemin"] in dehors:
            assert all(sortis), n
        seules_annexes |= bool(dehors) and not any(sortis)
        avec_ordinaires |= any(sortis)
    assert seules_annexes and avec_ordinaires  # les deux paliers ont été traversés


def test_les_points_cles_ne_sortent_qu_en_dernier_et_par_la_fin() -> None:
    # Bug attrapé : le drapeau `cle` ignoré, ou des points clés jamais retirés (page dépassée).
    cles = [constat(i, cle=True) for i in range(30)]
    ordinaires = [constat(40), constat(41)]

    dehors = hors_page(module().paginer(support_de([*ordinaires, *cles]), 1))

    assert {c["chemin"] for c in ordinaires} <= dehors
    sortis = [c["chemin"] in dehors for c in cles]
    assert any(sortis) and sortis == sorted(sortis)


def test_l_en_tete_la_synthese_et_les_prochaines_etapes_restent_sur_une_page_trop_pleine() -> None:
    # Bug attrapé : les prochaines étapes, placées en dernier, poussées hors de la page.
    pagination = module().paginer(support_de([constat(i) for i in range(30)]), 1)

    assert pagination["hors_page"]
    assert len(pagination["pages"]) == 1
    types = [b["type"] for b in blocs(pagination) if b["type"] != "constat"]
    assert types == ["entete", "synthese", "suites"]


def test_un_petit_constat_sorti_trop_tot_revient_si_la_place_suffit() -> None:
    # Bug attrapé (essai réel du 2026-12-22) : le constat ordinaire sort, puis un grand point clé ;
    # le petit tiendrait à sa place, la page garde du blanc et deux constats manquent au lieu d'un.
    grands = [constat(i, "tableau", 12, cle=True, commentaire="Le montant ") for i in (2, 3)]
    support = support_de([constat(0, cle=True), constat(1), *grands])

    pagination = module().paginer(support, 1)

    assert len(pagination["pages"]) == 1
    assert [h["titre"] for h in pagination["hors_page"]] == ["Constat 3"]


def test_un_constat_qui_revient_est_le_plus_important_qui_tient() -> None:
    # Bug attrapé (relecture) : les constats sortis réessayés dans leur ordre de sortie ; l'annexe
    # reprend la place d'un constat ordinaire.
    grands = [constat(i, "tableau", 12, cle=True, commentaire="Le montant ") for i in (1, 2)]
    support = support_de([constat(0), *grands, constat(3, annexe=True)])

    sortis = [h["titre"] for h in module().paginer(support, 1)["hors_page"]]

    assert "Constat 0" not in sortis or "Constat 3" in sortis


def test_une_page_dense_garde_a_un_dessin_la_hauteur_qu_il_demande() -> None:
    # Bug attrapé (relecture) : 180 px pour un indicateur qui en demande 242 (sa variation
    # disparaît), ou pour vingt barres dont les noms se chevauchent.
    indicateur = constat(0)
    indicateur["graphiques"][0]["composition"] = "kpi_tendance"
    autres = [constat(i, cle=True) for i in (2, 3, 4)]
    support = support_de([indicateur, constat(1, taille=20), *autres])

    hauteurs = {
        b["chemin"]: b["graphique"]["hauteur"]
        for b in blocs(module().paginer(support, 2))
        if b["type"] == "constat"
    }

    assert hauteurs["sections[0].diapositives[0]"] >= 242
    assert hauteurs["sections[0].diapositives[1]"] >= 20 * 20


def test_un_chiffre_heros_prend_toute_la_largeur() -> None:
    # Bug attrapé (relecture) : deux chiffres héros côte à côte, la variation rognée à 520 px.
    heros = [constat(i, gabarit="chiffre_heros", graphiques=[], cle=True) for i in range(6)]

    pagination = module().paginer(support_de(heros), 1)

    largeurs = {b["largeur"] for b in blocs(pagination) if b["type"] == "constat"}
    assert largeurs == {module().LARGEUR_UTILE}


def test_le_web_dessine_avec_les_memes_mesures_que_python() -> None:
    # Bug attrapé : une marge changée d'un seul côté ; les blocs débordent ou se chevauchent.
    fichier = Path(__file__).parents[2] / "web/src/features/visionneuse/miseEnPage.ts"
    page = fichier.read_text(encoding="utf-8").split("export const PAGE = {")[1].split("}")[0]
    web = {nom: float(v) for nom, v in re.findall(r"(\w+): ([\d.]+)", page)}
    cr = module()

    assert web == {
        "largeur": cr.LARGEUR_PAGE,
        "hauteur": cr.HAUTEUR_PAGE,
        "margeCote": cr.MARGE_COTE,
        "margeHaut": cr.MARGE_HAUT,
        "basDePage": cr.BAS_DE_PAGE,
        "ecartRangees": cr.ECART_RANGEES,
        "ecartColonnes": cr.ECART_COLONNES,
        "ecart": cr.ECART,
        "ecartTitre": cr.ECART_TITRE,
        "ecartPoints": cr.ECART_POINTS,
        "colonne": cr.COLONNE,
        "impression": web["impression"],
    }


def test_sans_nombre_de_pages_chaque_constat_est_place_une_fois_dans_l_ordre() -> None:
    # Bug attrapé : un constat perdu ou doublé au saut de page, un plafond à 20 pages, ou les
    # annexes laissées avant les prochaines étapes.
    constats = [constat(i) for i in range(70)]
    annexes = [constat(90, annexe=True), constat(91, annexe=True)]

    pagination = module().paginer(support_de([*constats, *annexes]), None)

    assert pagination["hors_page"] == []
    attendu = [c["chemin"] for c in constats] + ["conclusion"] + [c["chemin"] for c in annexes]
    assert chemins(pagination, "constat", "suites") == attendu


@pytest.mark.parametrize("composition", ["tableau", "comparaison", "petits_multiples"])
def test_un_contenu_large_prend_toute_la_largeur_meme_sur_deux_colonnes(composition: str) -> None:
    # Bug attrapé : un tableau serré dans une colonne d'une page dense, illisible.
    cr = module()
    large = constat(0, composition, cle=True)

    pagination = cr.paginer(support_de([large, *(constat(i) for i in range(1, 30))]), 1)

    largeurs = {b["chemin"]: b["largeur"] for b in blocs(pagination) if b["type"] == "constat"}
    assert min(largeurs.values()) < cr.LARGEUR_UTILE  # la page est bien sur deux colonnes
    assert largeurs[large["chemin"]] == cr.LARGEUR_UTILE


def test_une_page_peu_remplie_reste_en_pleine_largeur() -> None:
    # Bug attrapé : la densité la plus serrée prise d'office dès qu'un nombre est demandé.
    cr = module()
    pagination = cr.paginer(support_de([constat(0)]), 1)
    assert [b["largeur"] for b in blocs(pagination) if b["type"] == "constat"] == [cr.LARGEUR_UTILE]


COMPOSITIONS = ("barres", "tableau", "comparaison", "petits_multiples")
CONSTATS = ("preuve", "comparaison")
TEXTES = st.integers(0, 700).map(lambda n: ("Le montant progresse nettement " * 24)[:n])


@st.composite
def supports_varies(tirer: Any) -> dict[str, Any]:
    constats = []
    for i in range(tirer(st.integers(1, 14))):
        texte = tirer(TEXTES)
        champs: dict[str, Any] = {
            "titre": texte or "Constat",
            "sous_titre": tirer(st.sampled_from([None, texte])),
            "commentaire": tirer(st.sampled_from([None, texte])),
            "cle": tirer(st.booleans()),
            "annexe": tirer(st.booleans()),
        }
        if n := tirer(st.integers(0, 4)):
            champs["encadres"] = encadres(n, texte)
            champs["disposition"] = "graphique_encadres"
        composition = tirer(st.sampled_from(COMPOSITIONS))
        constats.append(constat(i, composition, tirer(st.integers(1, 40)), **champs))
    return support_de(constats, tirer(TEXTES))


@settings(max_examples=150, deadline=None)
@given(support=supports_varies(), pages=st.none() | st.integers(1, 6))
def test_propriete_aucune_page_ne_deborde_et_aucun_constat_ne_disparait(
    support: dict[str, Any], pages: int | None
) -> None:
    # Bug attrapé : l'écart entre rangées oublié dans la somme, un bloc plus haut que sa rangée,
    # une page de plus que demandé, ou un constat ni placé ni nommé hors page.
    cr = module()
    pagination = cr.paginer(support, pages)

    assert 1 <= len(pagination["pages"]) <= (pages or 1000)
    for page in pagination["pages"]:
        rangees = page["rangees"]
        total = sum(r["hauteur"] for r in rangees) + cr.ECART_RANGEES * (len(rangees) - 1)
        assert 0 < total <= cr.HAUTEUR_UTILE
        for r in rangees:
            assert max(b["hauteur"] for b in r["blocs"]) <= r["hauteur"]
            assert sum(b["largeur"] for b in r["blocs"]) <= cr.LARGEUR_UTILE
    attendus = [d["chemin"] for d in support["diapositives"] if d["gabarit"] in CONSTATS]
    dehors = [c["chemin"] for c in pagination["hors_page"]]
    assert sorted([*chemins(pagination), *dehors]) == sorted(attendus)


# --- Publication et lecture -----------------------------------------------------------------------
def test_un_compte_rendu_d_une_page_est_publie_et_annonce_comme_tel(p: Projet) -> None:
    # Bug attrapé (essai réel du 2026-12-22) : « ta synthèse d'une page » annoncée pour cinq
    # diapositives ; ou une mise en page dite dans le retour mais pas écrite dans le support.
    resultat = p.composer(COURTE, UNE_PAGE)

    assert resultat.texte.startswith("Compte rendu « Bilan des zones » publié")
    assert "1 page A4" in resultat.texte
    assert (resultat.fiche["mise_en_page"], resultat.fiche["pages"]) == (UNE_PAGE, 1)
    assert p.ecrit(resultat.fiche)["mise_en_page"] == UNE_PAGE


@pytest.mark.parametrize("mise_en_page", [None, DIAPORAMA], ids=["muette", "diaporama"])
def test_un_diaporama_ne_porte_aucune_cle_de_mise_en_page(p: Projet, mise_en_page: Any) -> None:
    # Bug attrapé : le compte rendu devenu la mise en page par défaut, ou des clés écrites partout.
    resultat = p.composer(COURTE, mise_en_page)

    assert resultat.texte.startswith("Support « Bilan des zones » publié")
    assert not {"mise_en_page", "pages"} & set(resultat.fiche)
    assert "mise_en_page" not in p.ecrit(resultat.fiche)


@pytest.mark.parametrize("mise_en_page", [{**UNE_PAGE, "pages": 3}, SANS_LIMITE], ids=["3", "sans"])
def test_le_compte_de_pages_annonce_est_celui_des_pages_lues(p: Projet, mise_en_page: Any) -> None:
    # Bug attrapé : le nombre demandé recopié au lieu du nombre réel, ou « 3 page A4 ».
    resultat = p.composer(longue(), mise_en_page)

    n = len(p.lire(resultat.fiche)["compte_rendu"]["demandee"]["pages"])
    assert 2 <= n <= (mise_en_page["pages"] or 16)
    assert resultat.fiche["pages"] == n
    assert f"{n} pages A4" in resultat.texte


def test_chaque_constat_hors_page_est_nomme_dans_le_retour(p: Projet) -> None:
    # Bug attrapé : des constats retirés en silence, ou seulement comptés.
    resultat = p.composer(longue(), UNE_PAGE)

    pagination = p.lire(resultat.fiche)["compte_rendu"]["demandee"]
    assert "1 page A4" in resultat.texte
    assert len(pagination["pages"]) == 1
    titres = {c["titre"] for c in pagination["hors_page"]}
    assert titres and len(titres) + len(chemins(pagination)) == 16
    assert [t for t in titres if t not in resultat.texte] == []


@pytest.mark.parametrize(
    ("demande", "mise_en_page", "attendus"),
    [
        pytest.param(longue(), SANS_LIMITE, [f"sections[{i}]" for i in range(4)], id="quatre"),
        pytest.param(longue(), {**UNE_PAGE, "pages": 8}, [], id="pages-limitees"),
        pytest.param(COURTE, SANS_LIMITE, [], id="une-seule-section"),
    ],
)
def test_un_titre_de_section_n_apparait_que_sans_limite_et_a_partir_de_deux_sections(
    p: Projet, demande: Any, mise_en_page: Any, attendus: list[str]
) -> None:
    # Bug attrapé : un titre pour une section unique, ou des titres qui mangent la page demandée.
    pagination = p.lire(p.publier(demande, mise_en_page))["compte_rendu"]["demandee"]
    assert [c for c in chemins(pagination, "section") if c != "annexes"] == attendus


def test_un_constat_repete_donne_un_bloc_par_modalite(p: Projet) -> None:
    # Bug attrapé : des blocs retrouvés par le seul chemin, que les trois modalités partagent.
    fiche = p.publier(demande_de([diapositive("zone-mois", repeter_par="zone_qzx")]), SANS_LIMITE)

    places = [b for b in blocs(p.lire(fiche)["compte_rendu"]["toutes"]) if b["type"] == "constat"]
    assert [(b["chemin"], b["repetition"]) for b in places] == [(D0, 0), (D0, 1), (D0, 2)]


def test_un_support_d_avant_la_spec_se_lit_aussi_en_compte_rendu(p: Projet) -> None:
    # Bug attrapé : `support["mise_en_page"]` exigé à la lecture, ou les pages écrites sur le
    # disque, donc absentes des supports déjà publiés.
    fiche = p.publier(longue())
    assert not {"mise_en_page", "compte_rendu"} & set(p.ecrit(fiche))

    lu = p.lire(fiche)["compte_rendu"]

    assert lu["demandee"] == lu["toutes"]
    assert (lu["toutes"]["hors_page"], len(chemins(lu["toutes"]))) == ([], 16)
    assert len(lu["une_page"]["pages"]) == 1


def test_le_compte_rendu_ne_porte_aucune_valeur_de_cellule(p: Projet) -> None:
    # Bug attrapé : les diapositives lues recopiées dans les blocs (données, encadrés, modalité),
    # donc une seconde copie des valeurs à masquer.
    encadre = {"colonne": "montant_qzx", "ligne": 1}
    constats = [
        diapositive("montant-ville", encadres=[encadre]),
        diapositive("zone-mois", "Chaque mois progresse", repeter_par="zone_qzx"),
    ]
    lu = p.lire(p.publier(demande_de(constats), UNE_PAGE))

    cellule = r"\w*qx\w*|2026-0\d|\d{2}\s?\d{3}"  # montants à cinq chiffres, groupés ou non
    assert re.search(cellule, json.dumps(lu["diapositives"], ensure_ascii=False))
    assert re.findall(cellule, json.dumps(lu["compte_rendu"], ensure_ascii=False)) == []


def test_un_graphique_masque_en_tableau_prend_la_largeur_d_un_tableau(p: Projet) -> None:
    # Bug attrapé : les pages calculées avant le masquage ; un graphique dont la colonne est
    # devenue sensible se lit en tableau, serré dans la largeur d'un graphique.
    fiche = p.publier(longue(), UNE_PAGE)
    pleine = module().LARGEUR_UTILE

    def largeur() -> int:
        page = blocs(p.lire(fiche)["compte_rendu"]["une_page"])
        return next(b["largeur"] for b in page if b["chemin"] == D0)

    assert largeur() < pleine
    p.sensible("zone_qzx")
    assert largeur() == pleine


# --- Garder la mise en page -----------------------------------------------------------------------
def test_une_demande_muette_garde_la_mise_en_page_et_une_demande_de_diaporama_la_change(
    p: Projet,
) -> None:
    # Bug attrapé : la version 2 redevenue un diaporama, ou un compte rendu dont on ne sort plus.
    p.publier(COURTE, DEUX_PAGES)

    muette = p.publier(COURTE)
    diaporama = p.publier(COURTE, DIAPORAMA)
    ensuite = p.publier(COURTE)

    assert (muette["version"], muette["mise_en_page"]) == (2, DEUX_PAGES)
    assert "mise_en_page" not in diaporama
    assert (ensuite["version"], ensuite.get("mise_en_page")) == (4, None)


def _restaurer(p: Projet, support: str) -> dict[str, Any]:
    return supports.restaurer(p.racine, p.id, support, 1)


def _modifier(p: Projet, support: str) -> dict[str, Any]:
    textes = [{"chemin": f"{D0}.titre", "texte": "Le montant progresse encore"}]
    return supports.modifier_textes(p.racine, p.id, support, 1, textes)


def _changer(p: Projet, support: str) -> dict[str, Any]:
    return supports.changer_composition(p.racine, p.id, support, f"{D0}.graphiques[0]", "tableau")


def _rejouer(p: Projet, support: str) -> dict[str, Any]:
    recette = automatisations.creer(p.racine, p.id, support, version=1, titre="Suivi")
    resultat = automatisations.rejouer(p.racine, p.id, recette["id"])
    assert resultat["etat"] == "publie", resultat
    return resultat["fiche"]


@pytest.mark.parametrize("operation", [_modifier, _restaurer, _changer, _rejouer])
def test_une_edition_une_restauration_ou_un_rejeu_garde_la_mise_en_page(
    p: Projet, operation: Callable[[Projet, str], dict[str, Any]]
) -> None:
    # Bug attrapé : un des chemins de publication, hors de `composer`, qui perd la clé.
    v1 = p.publier(COURTE, DEUX_PAGES)

    v2 = operation(p, v1["support"])

    assert v2["version"] == 2
    lues = p.lire(v2)["compte_rendu"]["demandee"]["pages"]
    assert (v2["mise_en_page"], v2["pages"]) == (DEUX_PAGES, len(lues))
    assert p.ecrit(v2)["mise_en_page"] == DEUX_PAGES


@pytest.mark.parametrize(
    ("restauree", "derniere", "attendue"),
    [(UNE_PAGE, DIAPORAMA, UNE_PAGE), (DIAPORAMA, UNE_PAGE, None)],
    ids=["compte-rendu", "diaporama"],
)
def test_une_restauration_reprend_la_mise_en_page_de_la_version_restauree(
    p: Projet, restauree: Any, derniere: Any, attendue: Any
) -> None:
    # Bug attrapé : celle de la dernière version gardée, comme pour une demande muette.
    v1 = p.publier(COURTE, restauree)
    p.publier(COURTE, derniere)

    assert _restaurer(p, v1["support"]).get("mise_en_page") == attendue


# --- Par l'agent ----------------------------------------------------------------------------------
@pytest.fixture
def tour(p: Projet, faux_modele: Any, appel_outil: Any) -> Callable[..., tuple[str, Any]]:
    """`tour("en une page", demande)` : retour de `composer_support` et fiche ajoutée au fil."""
    memoire = InMemorySaver()

    def jouer(message: str, demande: dict[str, Any]) -> tuple[str, Any]:
        appel = appel_outil("composer_support", copy.deepcopy(demande))
        modele = faux_modele(appel, AIMessage(content="Fait."))
        agent = build_agent(modele, memoire, racine=p.racine)
        etat = agent.invoke(
            {"messages": [HumanMessage(content=message)], "projet": p.id},
            {"configurable": {"thread_id": "fil-93"}},
        )
        retour = [m for m in etat["messages"] if isinstance(m, ToolMessage)][-1]
        assert retour.status == "success", retour.content
        return str(retour.content), etat["artefacts"][-1]

    return jouer


def test_la_derniere_demande_du_fil_decide_de_la_mise_en_page(tour: Any) -> None:
    # Bug attrapé : le premier message du fil relu à chaque tour, ou la mise en page du dernier
    # support du fil perdue dès que le titre change (« ajoute la panne »).
    texte, fiche = tour("Résume les ventes en une page", COURTE)
    assert "1 page A4" in texte
    assert (fiche["mise_en_page"], fiche["pages"]) == (UNE_PAGE, 1)

    _, fiche = tour("ajoute la panne", {**COURTE, "titre": "Bilan et panne"})
    assert (fiche["version"], fiche["mise_en_page"]) == (1, UNE_PAGE)

    texte, fiche = tour("fais-en un diaporama", {**COURTE, "titre": "Bilan et panne"})
    assert "mise_en_page" not in fiche and "A4" not in texte


def test_une_demande_muette_suit_le_dernier_support_du_fil_avant_la_version_precedente(
    tour: Any,
) -> None:
    # Bug attrapé : un diaporama, dont la fiche ne dit pas la mise en page, pris pour « rien dans
    # le fil » : l'ancienne version du support le ramène en compte rendu.
    _, compte_rendu = tour("Résume les ventes en une page", COURTE)
    _, diaporama = tour("fais un diaporama sur la panne", {**COURTE, "titre": "La panne"})
    assert compte_rendu["mise_en_page"] == UNE_PAGE
    assert "mise_en_page" not in diaporama

    _, fiche = tour("ajoute les retours", COURTE)

    assert (fiche["version"], fiche.get("mise_en_page")) == (2, None)


def test_mettre_en_pdf_garde_la_limite_de_pages_et_un_rapport_neuf_non(tour: Any) -> None:
    # Bug attrapé (relecture) : « mets-le en PDF » lu comme un compte rendu sans limite, qui fait
    # passer une page à trois ; ou la limite d'une page qui colle au rapport suivant.
    tour("Résume les ventes en une page", COURTE)

    _, en_pdf = tour("mets-le en PDF", COURTE)
    _, neuf = tour("fais un rapport complet", {**COURTE, "titre": "Rapport complet"})

    assert (en_pdf["mise_en_page"], neuf["mise_en_page"]) == (UNE_PAGE, SANS_LIMITE)


def test_une_restauration_dans_l_interface_compte_pour_la_demande_suivante(
    p: Projet, tour: Any
) -> None:
    # Bug attrapé (relecture) : la v1, un diaporama, restaurée hors du fil ; le dernier artefact du
    # fil est la v2, et la demande suivante revient au compte rendu.
    _, premiere = tour("fais un diaporama", COURTE)
    tour("fais-en un compte rendu", COURTE)
    supports.restaurer(p.racine, p.id, premiere["support"], 1)

    _, fiche = tour("ajoute la panne", COURTE)

    assert (fiche["version"], fiche.get("mise_en_page")) == (4, None)


def test_dans_un_nouveau_fil_une_demande_muette_garde_celle_de_la_version_precedente(
    p: Projet, tour: Any
) -> None:
    # Bug attrapé : un fil sans support pris pour une demande de diaporama.
    p.publier(COURTE, DEUX_PAGES)

    _, fiche = tour("ajoute la panne", COURTE)

    assert (fiche["version"], fiche["mise_en_page"]) == (2, DEUX_PAGES)


def test_le_contexte_fixe_reste_sous_son_plafond_sans_parametre_de_mise_en_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : un paramètre `forme` ou `pages` ajouté à l'outil (décision 0029), ou une
    # consigne de plus dans le prompt, déjà près de son plafond.
    monkeypatch.setattr(config, "MESURE_COMPILEE", False, raising=False)
    schemas = [convert_to_openai_tool(o) for o in creer_outils(tmp_path)]
    (composer,) = [s["function"] for s in schemas if s["function"]["name"] == "composer_support"]

    champs = {"titre", "sous_titre", "sections", "conclusion", "synthese"}
    assert set(composer["parameters"]["properties"]) == champs
    assert "(présentation, compte rendu, PDF)" in SYSTEM_PROMPT
    taille = len(SYSTEM_PROMPT) + len(json.dumps(schemas, ensure_ascii=False))
    assert taille <= 10_800  # décision 0041 (spec 115)
