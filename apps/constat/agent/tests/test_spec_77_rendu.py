"""Spec 77 (transformations et répétition) : ce que `rendu.resoudre` et `rendu.lisible` font
d'une diapositive qui porte `transformation`, `n` ou `repeter_par`, et les quatre compositions
nouvelles (`pente`, `carte_chaleur`, `petits_multiples`, `nuage`). Sans E/S ni modèle.

Les transformations sont lues par l'interface publique de `rendu` (la table transformée est
celle que dessine `lisible`), pas par `transformations.py`, dont la spec ne fixe pas les
signatures.

Formes que la spec ne fixe pas et que ces tests fixent :
- la colonne produite (`<mesure>_part_pct`, `<mesure>_base_100`, `<mesure>_cumul`) est la
  colonne dessinée (`encodage.valeurs`), la mesure d'origine passe en `encodage.etiquette` ;
- `top_n` : « Autres » est la dernière catégorie ; l'ordre des lignes gardées n'est pas fixé ;
- les parts sont comparées à 0,5 près (arrondi de l'affichage) ;
- un tableau croisé par `pivot` a une colonne par modalité de la dimension passée en séries ;
  une case absente y vaut `""` ;
- `nuage` : `x` est la première mesure de l'analyse, `y` la seconde ;
- `repetition` d'une diapositive dépliée est un rang entier, distinct pour chaque modalité.
"""

import json
from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from constat import config, decisions, rendu, requetes
from constat.supports import DemandeSupport

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
VERROUILLEE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset({"a"}), choix={})
TITRE = "Les ventes progressent"
CHEMIN = "sections[0].diapositives[0].graphiques[0]"
NOUVELLES = ("pente", "carte_chaleur", "petits_multiples", "nuage")
ALIAS_77 = {
    "avant_apres": "pente",
    "slope": "pente",
    "heatmap": "carte_chaleur",
    "chaleur": "carte_chaleur",
    "small_multiples": "petits_multiples",
    "multiples": "petits_multiples",
    "scatter": "nuage",
    "dispersion": "nuage",
    "correlation": "nuage",
}


# --- Outils ------------------------------------------------------------------------------------


def table(colonnes: list[str], *lignes: Sequence[Any]) -> Table:
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def contrat(*colonnes: dict[str, Any]) -> dict[str, dict]:
    return {"ventes": {"table": "ventes", "colonnes": list(colonnes), "cle": []}}


def colonne(nom: str, role: str = "mesure", unite: str = "", **champs: Any) -> dict[str, Any]:
    entree: dict[str, Any] = {"nom": nom, "role": role, "unite": unite, "sensible": False}
    if role == "mesure":
        entree.update({"agregation": "somme", "additivite": "additive", "non_additive_sur": ""})
    entree.update(champs)
    return entree


def additive(nom: str = "ca", **champs: Any) -> dict[str, dict]:
    return contrat(colonne(nom, **champs))


def demande(titre: str = TITRE, **champs: Any) -> dict[str, Any]:
    """La demande d'une diapositive sur l'analyse `a`, en dict : les champs de la spec 77 sont
    ajoutés après la validation du schéma (ils n'existent pas encore dans `Diapositive`)."""
    d = DemandeSupport.model_validate(
        {
            "titre": "Bilan commercial",
            "sections": [
                {
                    "titre": "Ventes",
                    "diapositives": [
                        {"analyse": "a", "titre": titre, "polarite": "HIGHER_IS_BETTER"}
                    ],
                }
            ],
            "conclusion": ["Renforcer le réseau."],
        }
    ).model_dump(mode="json")
    d["sections"][0]["diapositives"][0].update(champs)
    return d


def resolu_de(
    t: Table,
    *,
    titre: str = TITRE,
    contrats: dict | None = None,
    regles: requetes.Masquage = SANS_MASQUE,
    composition: str | None = None,
    **champs: Any,
) -> dict[str, Any]:
    """Le support d'une diapositive sur `t` ; `champs` : `transformation`, `n`,
    `repeter_par`, `mesure`. `composition` est imposée comme un choix repris."""
    return rendu.resoudre(
        demande=demande(titre, **champs),
        tables={"a": t},
        contrats=contrats if contrats is not None else additive(),
        metriques=[],
        regles=regles,
        marque=None,
        compositions={CHEMIN: composition} if composition else None,
    )


def preuves(support: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in support["diapositives"] if d["gabarit"] == "preuve"]


def graphiques(support: dict[str, Any]) -> list[dict[str, Any]]:
    return [g for d in preuves(support) for g in d["graphiques"]]


def graphique(t: Table, **options: Any) -> dict[str, Any]:
    (g,) = graphiques(resolu_de(t, **options))
    return g


def candidates(t: Table, **options: Any) -> list[str]:
    return graphique(t, **options)["candidates"]


def lu_support(
    t: Table, *, lecture: requetes.Masquage = SANS_MASQUE, **options: Any
) -> dict[str, Any]:
    contrats = options.get("contrats")
    contrats = contrats if contrats is not None else additive()
    return rendu.lisible(resolu_de(t, **options), {"a": t}, contrats, [], lecture)


def lu(t: Table, **options: Any) -> dict[str, Any]:
    (g,) = graphiques(lu_support(t, **options))
    return g


def series_lues(g: dict[str, Any]) -> dict[str, list[Any]]:
    return {s["nom"]: s["valeurs"] for s in g["donnees"]["series"]}


def valeurs_lues(g: dict[str, Any]) -> list[Any]:
    (s,) = g["donnees"]["series"]
    return s["valeurs"]


def par_categorie(g: dict[str, Any]) -> dict[str, Any]:
    return dict(zip(g["donnees"]["categories"], valeurs_lues(g), strict=True))


def mois(n: int, debut: int = 1) -> list[str]:
    return [f"{2026 + (debut - 1 + k) // 12}-{(debut - 1 + k) % 12 + 1:02d}" for k in range(n)]


def noms(prefixe: str, n: int) -> list[str]:
    return [f"{prefixe}{k:02d}" for k in range(n)]


# --- top_n -------------------------------------------------------------------------------------

# Huit villes dans le désordre : les trois plus fortes ne sont pas les trois premières lignes.
HUIT_VILLES = table(
    ["ville", "ca"],
    ["Zorg", 300],
    ["Qwxa", 800],
    ["Plxb", 100],
    ["Vxqc", 600],
    ["Kwyd", 200],
    ["Snfe", 700],
    ["Blpf", 500],
    ["Trmg", 400],
)
TROIS_VILLES = table(["ville", "ca"], ["Paris", 420], ["Lyon", 310], ["Lille", 180])


def test_top_n_garde_les_n_plus_fortes_lignes_et_somme_le_reste_dans_autres() -> None:
    # Bug attrapé : les n premières lignes du CSV gardées au lieu des n plus fortes ; « Autres »
    # qui compte une ligne gardée, ou oublie une ligne du reste.
    g = lu(HUIT_VILLES, transformation="top_n", n=3)

    assert g["donnees"]["categories"][-1] == "Autres"
    assert par_categorie(g) == {"Qwxa": 800, "Snfe": 700, "Vxqc": 600, "Autres": 1500}


def test_top_n_sans_n_garde_cinq_lignes() -> None:
    # Bug attrapé : défaut de `n` absent (rien n'est coupé) ou différent de 5.
    g = lu(HUIT_VILLES, transformation="top_n")

    assert par_categorie(g) == {
        "Qwxa": 800,
        "Snfe": 700,
        "Vxqc": 600,
        "Blpf": 500,
        "Trmg": 400,
        "Autres": 600,
    }


def test_top_n_departage_deux_egales_par_l_ordre_du_csv() -> None:
    # Bug attrapé : tri instable, la ligne gardée à égalité change d'un appel à l'autre (et la
    # preuve d'« Autres » avec elle).
    t = table(["ville", "ca"], ["Aaaa", 500], ["Bbbb", 300], ["Cccc", 300], ["Dddd", 100])

    g = lu(t, transformation="top_n", n=2)

    assert par_categorie(g) == {"Aaaa": 500, "Bbbb": 300, "Autres": 400}


@pytest.mark.parametrize("n", [3, 5], ids=["n-egal-aux-lignes", "n-au-dela"])
def test_top_n_avec_n_superieur_ou_egal_aux_lignes_laisse_la_table_inchangee(n: int) -> None:
    # Bug attrapé : une ligne « Autres » à zéro ajoutée quand il n'y a rien à regrouper.
    assert "Autres" in lu(HUIT_VILLES, transformation="top_n", n=n)["donnees"]["categories"]
    sans = lu(TROIS_VILLES)

    g = lu(TROIS_VILLES, transformation="top_n", n=n)

    assert "Autres" not in g["donnees"]["categories"]
    assert par_categorie(g) == par_categorie(sans) == {"Paris": 420, "Lyon": 310, "Lille": 180}


# --- Propriétés --------------------------------------------------------------------------------

VALEURS = st.integers(min_value=0, max_value=100_000)


@given(
    valeurs=st.lists(VALEURS, min_size=2, max_size=config.MAX_CATEGORIES),
    n=st.integers(min_value=2, max_value=config.MAX_CATEGORIES - 1),
)
def test_propriete_top_n_garde_la_somme_de_la_mesure(valeurs: list[int], n: int) -> None:
    # Bug attrapé : « Autres » qui oublie la dernière ligne, ou compte deux fois la n-ième.
    t = table(["ville", "ca"], *zip(noms("V", len(valeurs)), valeurs, strict=True))

    g = lu(t, transformation="top_n", n=n)

    assert len(g["donnees"]["categories"]) == min(len(valeurs), n + 1)
    assert sum(v or 0 for v in valeurs_lues(g)) == sum(valeurs)


@given(
    valeurs=st.lists(VALEURS, min_size=2, max_size=12),
    ordre=st.randoms(use_true_random=False),
)
def test_propriete_la_derniere_valeur_du_cumul_est_la_somme_de_la_periode(
    valeurs: list[int], ordre: Any
) -> None:
    # Bug attrapé : cumul dans l'ordre des lignes du CSV, ou qui saute la première période.
    lignes = list(zip(mois(len(valeurs)), valeurs, strict=True))
    ordre.shuffle(lignes)
    t = table(["mois", "ca"], *lignes)

    g = lu(t, transformation="cumul")

    assert g["encodage"]["valeurs"][0].startswith("ca_cumul")
    assert valeurs_lues(g)[-1] == sum(valeurs)


@given(
    valeurs=st.lists(st.integers(min_value=1, max_value=100_000), min_size=2, max_size=12),
)
def test_propriete_les_parts_somment_cent(valeurs: list[int]) -> None:
    # Bug attrapé : part calculée sur un autre total (la première ligne, le maximum).
    t = table(["region", "ca"], *zip(noms("R", len(valeurs)), valeurs, strict=True))

    g = lu(t, transformation="part_du_total")

    assert sum(valeurs_lues(g)) == pytest.approx(100, abs=0.5)


@given(
    grille=st.lists(
        st.lists(st.integers(min_value=1, max_value=10_000), min_size=3, max_size=3),
        min_size=2,
        max_size=6,
    )
)
def test_propriete_les_parts_somment_cent_par_periode(grille: list[list[int]]) -> None:
    # Bug attrapé : part du total de toutes les périodes au lieu du total de sa période.
    t = table(
        ["mois", "canal", "ca"],
        *(
            [periode, canal, valeur]
            for periode, ligne in zip(mois(len(grille)), grille, strict=True)
            for canal, valeur in zip(["Web", "Magasin", "Gros"], ligne, strict=True)
        ),
    )

    g = lu(t, transformation="part_du_total")

    series = list(series_lues(g).values())
    assert len(series) == 3
    for k in range(len(grille)):
        assert sum(s[k] for s in series) == pytest.approx(100, abs=0.5), k


# --- part_du_total, base_100, cumul : valeurs ---------------------------------------------------

PARTS = table(["region", "ca"], ["Nord", 435], ["Sud", 365], ["Est", 200])


def test_part_du_total_dessine_la_part_et_garde_la_mesure_en_etiquette() -> None:
    # Bug attrapé : la mesure d'origine retirée de la table (le lecteur perd le montant), ou la
    # part dessinée comme seconde mesure.
    g = lu(PARTS, transformation="part_du_total")

    assert g["encodage"]["valeurs"] == ["ca_part_pct"]
    assert g["encodage"]["etiquette"] == "ca"
    assert valeurs_lues(g) == pytest.approx([43.5, 36.5, 20.0], abs=0.05)
    assert g["donnees"]["etiquettes"] == [435, 365, 200]


def test_cumul_suit_l_ordre_des_periodes_d_un_csv_non_trie() -> None:
    # Bug attrapé : somme courante dans l'ordre du CSV (trié par CA, pas par mois).
    t = table(["mois", "ca"], ["2026-03", 30], ["2026-01", 10], ["2026-02", 20])

    g = lu(t, transformation="cumul")

    assert g["donnees"]["categories"] == ["2026-01", "2026-02", "2026-03"]
    assert valeurs_lues(g) == [10, 30, 60]


def test_base_100_vaut_100_a_la_premiere_periode_de_chaque_serie() -> None:
    # Bug attrapé : base prise sur la première ligne du CSV (pas la première période), ou une
    # seule base pour toutes les séries.
    t = table(
        ["mois", "canal", "ca"],
        ["2026-02", "Web", 300],
        ["2026-01", "Magasin", 50],
        ["2026-03", "Web", 150],
        ["2026-01", "Web", 200],
        ["2026-03", "Magasin", 75],
        ["2026-02", "Magasin", 40],
    )

    g = lu(t, transformation="base_100")

    assert g["encodage"]["valeurs"] == ["ca_base_100"]
    assert g["donnees"]["categories"] == ["2026-01", "2026-02", "2026-03"]
    lues = series_lues(g)
    assert lues["Web"] == pytest.approx([100, 150, 75])
    assert lues["Magasin"] == pytest.approx([100, 80, 150])


def test_une_colonne_produite_dont_le_nom_est_pris_recoit_un_suffixe() -> None:
    # Bug attrapé : la colonne produite écrase une colonne de l'analyse qui porte déjà son nom.
    t = table(
        ["mois", "ca", "ca_cumul"],
        ["2026-01", 10, 999],
        ["2026-02", 20, 998],
        ["2026-03", 30, 997],
    )

    g = lu(t, transformation="cumul", mesure="ca")

    produites = [
        v for v in g["encodage"]["valeurs"] if v.startswith("ca_cumul") and v != "ca_cumul"
    ]
    assert len(produites) == 1
    assert [10, 30, 60] in list(series_lues(g).values())


@pytest.mark.parametrize(
    ("transformation", "t", "forme"),
    [
        pytest.param("part_du_total", PARTS, "Part de {}", id="part"),
        pytest.param(
            "base_100",
            table(["mois", "ca"], ["2026-01", 10], ["2026-02", 20], ["2026-03", 30]),
            "{} (base 100)",
            id="base-100",
        ),
        pytest.param(
            "cumul",
            table(["mois", "ca"], ["2026-01", 10], ["2026-02", 20], ["2026-03", 30]),
            "{} cumulé",
            id="cumul",
        ),
    ],
)
def test_la_serie_d_une_colonne_produite_porte_le_libelle_de_la_spec(
    transformation: str, t: Table, forme: str
) -> None:
    # Bug attrapé : la série nommée par le nom technique (`ca_cumul`) au lieu d'un libellé.
    g = lu(t, transformation=transformation, contrats=additive(libelle="Chiffre d'affaires"))

    (nom,) = [s["nom"] for s in g["donnees"]["series"]]
    assert nom.lower() == forme.format("Chiffre d'affaires").lower()


def test_cumul_garde_l_unite_de_sa_source() -> None:
    # Bug attrapé : la colonne produite perd l'unité (l'axe n'affiche plus « k€ »).
    t = table(["mois", "ca"], ["2026-01", 10], ["2026-02", 20], ["2026-03", 30])

    g = graphique(t, transformation="cumul", contrats=additive(unite="k€"))

    (dessinee,) = g["encodage"]["valeurs"]
    assert dessinee == "ca_cumul"
    assert g["encodage"]["unites"][dessinee] == "k€"


# --- pivot -------------------------------------------------------------------------------------

# Deux textes, le premier a le moins de modalités ; `Magasin` manque pour `R3`.
CROISEE = table(
    ["canal", "region", "ca"],
    ["Web", "R1", 10],
    ["Magasin", "R1", 20],
    ["Web", "R2", 30],
    ["Magasin", "R2", 40],
    ["Web", "R3", 50],
    ["Web", "R4", 70],
    ["Magasin", "R4", 80],
)


def test_pivot_passe_en_series_la_dimension_au_moins_de_modalites_et_laisse_vide_la_case_absente() -> (
    None
):
    # Bug attrapé : la dimension aux quatre régions en séries ; une case absente comptée 0 (une
    # baisse à zéro qui n'existe pas).
    g = lu(CROISEE, transformation="pivot")

    assert g["encodage"]["serie"] == "canal"
    assert g["encodage"]["categorie"] == "region"
    assert g["donnees"]["categories"] == ["R1", "R2", "R3", "R4"]
    assert series_lues(g) == {"Web": [10, 30, 50, 70], "Magasin": [20, 40, None, 80]}


def test_pivot_croise_le_tableau_et_laisse_vide_la_case_absente() -> None:
    # Bug attrapé : le tableau reste en lignes longues ; une case absente écrite « 0 ».
    g = lu(CROISEE, transformation="pivot", composition="tableau")

    assert g["composition"] == "tableau"
    d = g["donnees"]
    assert len(d["colonnes"]) == 3
    assert set(d["colonnes"][1:]) == {"Web", "Magasin"}
    assert [ligne[0] for ligne in d["lignes"]] == ["R1", "R2", "R3", "R4"]
    r3 = d["lignes"][2]
    assert r3[d["colonnes"].index("Magasin")] == ""
    assert r3[d["colonnes"].index("Web")] == "50"


# --- Candidates sur la table transformée --------------------------------------------------------


def test_les_candidates_viennent_de_la_table_transformee() -> None:
    # Bug attrapé : la règle lit la table d'origine : 25 villes ne donnent qu'un tableau, même
    # pliées en six lignes par `top_n`.
    t = table(["ville", "ca"], *([v, 100 + k] for k, v in enumerate(noms("V", 25))))
    assert "anneau" not in candidates(t)

    g = graphique(t, transformation="top_n", n=5)

    assert g["candidates"][:3] == ["barres", "barres_classees", "anneau"]
    assert g["candidates"][-1] == "tableau"


# --- Répétition : dépliage à la lecture --------------------------------------------------------

# Trois zones, dans un ordre d'apparition qui n'est pas l'ordre alphabétique.
PAR_ZONE = table(
    ["zone", "mois", "ca"],
    ["Zorglub", "2026-01", 11],
    ["Zorglub", "2026-02", 12],
    ["Zorglub", "2026-03", 13],
    ["Blorpia", "2026-01", 21],
    ["Blorpia", "2026-02", 22],
    ["Blorpia", "2026-03", 23],
    ["Kwyjibo", "2026-01", 31],
    ["Kwyjibo", "2026-02", 32],
    ["Kwyjibo", "2026-03", 33],
)
ZONES = ["Zorglub", "Blorpia", "Kwyjibo"]


def test_support_json_porte_la_repetition_sans_aucune_modalite() -> None:
    # Bug attrapé : les modalités écrites dans `support.json` (elles échapperaient au masquage
    # du moment), ou une diapositive par modalité dès la résolution.
    resolu = resolu_de(PAR_ZONE, repeter_par="zone")

    (diapositive,) = preuves(resolu)
    assert diapositive["repetition"] == {"colonne": "zone", "modalites": 3}
    texte = json.dumps(resolu, ensure_ascii=False)
    for zone in ZONES:
        assert zone not in texte


def test_la_lecture_deplie_une_diapositive_par_modalite_dans_l_ordre_du_csv() -> None:
    # Bug attrapé : modalités triées par ordre alphabétique, graphique qui mêle toutes les zones,
    # ou colonne de répétition gardée en série.
    support = lu_support(PAR_ZONE, repeter_par="zone")

    diapositives = preuves(support)
    assert [d["modalite"] for d in diapositives] == ZONES
    rangs = [d["repetition"] for d in diapositives]
    assert all(isinstance(r, int) for r in rangs)
    assert len(set(rangs)) == 3
    assert {d["titre"] for d in diapositives} == {TITRE}
    attendues_par_zone = ([11, 12, 13], [21, 22, 23], [31, 32, 33])
    for diapositive, attendues in zip(diapositives, attendues_par_zone, strict=True):
        (g,) = diapositive["graphiques"]
        assert g["encodage"]["serie"] is None
        assert "zone" not in g["encodage"]["valeurs"]
        assert g["donnees"]["categories"] == ["2026-01", "2026-02", "2026-03"]
        assert valeurs_lues(g) == attendues


def test_une_diapositive_repetee_applique_la_transformation_a_chaque_modalite() -> None:
    # Bug attrapé : transformation appliquée à la table entière avant le filtre (le cumul d'une
    # zone porte les ventes des autres).
    support = lu_support(PAR_ZONE, repeter_par="zone", transformation="cumul")

    lues = [valeurs_lues(g) for g in graphiques(support)]

    assert lues == [[11, 23, 36], [21, 43, 66], [31, 63, 96]]


# Deux zones de trois villes ; la zone Sud a une valeur négative, qui interdit l'anneau.
ZONES_VILLES = table(
    ["zone", "ville", "ca"],
    ["Nord", "Lille", 40],
    ["Nord", "Arras", 30],
    ["Nord", "Douai", 20],
    ["Sud", "Nice", 50],
    ["Sud", "Arles", 25],
    ["Sud", "Sete", -5],
)


def test_une_composition_n_est_candidate_d_une_repetition_que_si_chaque_modalite_la_permet() -> (
    None
):
    # Bug attrapé : candidates de la première modalité seulement : l'anneau dessiné sur une zone
    # à valeur négative.
    positives = table(ZONES_VILLES[0], *ZONES_VILLES[1][:-1], ["Sud", "Sete", 5])
    assert "anneau" in candidates(positives, repeter_par="zone")

    g = graphique(ZONES_VILLES, repeter_par="zone")

    assert "anneau" not in g["candidates"]
    assert "barres" in g["candidates"]
    assert g["candidates"][-1] == "tableau"


def test_une_diapositive_repetee_n_a_pas_de_mise_en_avant() -> None:
    # Bug attrapé : la mise en avant d'une ville tirée du titre, qui n'existe que dans une zone.
    support = lu_support(ZONES_VILLES, repeter_par="zone", titre="Lille mène le Nord")

    assert [g["mise_en_avant"] for g in graphiques(support)] == [None, None]


# --- Format ------------------------------------------------------------------------------------


def test_format_vaut_2_avec_une_transformation_ou_une_repetition_1_sinon() -> None:
    # Bug attrapé : format 2 posé partout (un ancien lecteur refuse tout support), ou oublié.
    variantes: list[dict[str, Any]] = [{}, {"transformation": "cumul"}, {"repeter_par": "zone"}]
    formats = [resolu_de(PAR_ZONE, **champs)["format"] for champs in variantes]

    assert formats == [1, 2, 2]


# --- Quatre compositions : candidates et bornes ---------------------------------------------------


def deux_periodes(n_modalites: int) -> Table:
    return table(
        ["mois", "zone", "ca"],
        *([p, z, 100 + k] for p in mois(2) for k, z in enumerate(noms("Z", n_modalites))),
    )


def croisee(n_lignes: int, n_colonnes: int) -> Table:
    return table(
        ["mois", "canal", "ca"],
        *([p, c, 10 + k] for p in mois(n_lignes) for k, c in enumerate(noms("C", n_colonnes))),
    )


def multiples(n_periodes: int, n_modalites: int) -> Table:
    return table(
        ["mois", "zone", "ca"],
        *([p, z, 50 + k] for p in mois(n_periodes) for k, z in enumerate(noms("Z", n_modalites))),
    )


def nuage(n_points: int, mesures: int = 2, unique: bool = True) -> Table:
    libelles = noms("V", n_points)
    if not unique:
        libelles[-1] = libelles[0]
    entete = ["ville", "ca", "marge", "clients"][: 1 + mesures]
    return table(
        entete, *([v, *(10 * (k + 1) + m for m in range(mesures))] for k, v in enumerate(libelles))
    )


def deux_mesures() -> dict[str, dict]:
    return contrat(colonne("ca", unite="k€"), colonne("marge", unite="%"))


def cas_bornes() -> list[Any]:
    """(composition, table au contrat tenu, table à un de plus que la borne) ; les bornes sont
    lues à l'appel, après l'import de la spec."""
    gr = config.MAX_CATEGORIES_GROUPEES
    return [
        pytest.param("pente", deux_periodes(gr), deux_periodes(gr + 1), id="pente-modalites"),
        pytest.param(
            "pente",
            deux_periodes(3),
            table(["mois", "zone", "ca"], *([p, z, 1] for p in mois(3) for z in ("A", "B"))),
            id="pente-trois-periodes",
        ),
        pytest.param("carte_chaleur", croisee(4, gr), croisee(4, gr + 1), id="carte-colonnes"),
        pytest.param(
            "carte_chaleur",
            croisee(config.MAX_CATEGORIES, 2),
            croisee(config.MAX_CATEGORIES + 1, 2),
            id="carte-lignes",
        ),
        pytest.param(
            "carte_chaleur",
            croisee(3, 2),
            table(["mois", "canal", "ca"], *croisee(3, 2)[1], ["2026-01", "C00", 5]),
            id="carte-couples-en-double",
        ),
        pytest.param(
            "petits_multiples",
            multiples(rendu.MIN_POINTS_TENDANCE, 2),
            multiples(rendu.MIN_POINTS_TENDANCE - 1, 2),
            id="multiples-periodes",
        ),
        pytest.param("nuage", nuage(5), nuage(4), id="nuage-points"),
        pytest.param("nuage", nuage(5), nuage(5, mesures=3), id="nuage-trois-mesures"),
        pytest.param("nuage", nuage(5), nuage(5, unique=False), id="nuage-libelle-en-double"),
    ]


@pytest.mark.parametrize(("composition", "tenu", "hors"), cas_bornes())
def test_chaque_composition_nouvelle_est_candidate_quand_son_contrat_tient_jamais_en_tete(
    composition: str, tenu: Table, hors: Table
) -> None:
    # Bug attrapé : une composition nouvelle jamais proposée, mise en tête (le défaut des specs
    # 55, 63 et 76 change), ou proposée au-delà de sa borne (pente à treize lignes, nuage à
    # quatre points, carte aux couples en double).
    contrats = deux_mesures() if composition == "nuage" else additive()
    g = graphique(tenu, contrats=contrats)
    assert composition in g["candidates"]
    assert g["candidates"][0] not in NOUVELLES
    assert (g["composition"], g["choisie_par"]) == (g["candidates"][0], "regle")

    assert composition not in candidates(hors, contrats=contrats)


def test_petits_multiples_ne_l_est_plus_a_une_modalite_de_plus_que_max_repetitions() -> None:
    # Bug attrapé : la borne de `petits_multiples` prise sur `MAX_SERIES` ou
    # `MAX_CATEGORIES_GROUPEES` au lieu de `MAX_REPETITIONS`.
    borne = vars(config)["MAX_REPETITIONS"]
    assert "petits_multiples" in candidates(multiples(4, borne))

    assert "petits_multiples" not in candidates(multiples(4, borne + 1))


def test_nuage_demande_min_points_nuage_lignes() -> None:
    # Bug attrapé : la constante absente ou différente de la spec (5).
    assert vars(rendu).get("MIN_POINTS_NUAGE") == 5


@pytest.mark.parametrize(
    ("composition", "t"),
    [
        pytest.param("pente", deux_periodes(3), id="pente"),
        pytest.param("carte_chaleur", croisee(3, 2), id="carte_chaleur"),
        pytest.param("petits_multiples", multiples(4, 3), id="petits_multiples"),
        pytest.param("nuage", nuage(6), id="nuage"),
    ],
)
def test_une_analyse_verrouillee_ne_propose_que_le_tableau(composition: str, t: Table) -> None:
    # Bug attrapé : les compositions nouvelles ajoutées après le verrou de la spec 55.
    contrats = deux_mesures() if composition == "nuage" else additive()
    assert composition in candidates(t, contrats=contrats)

    assert candidates(t, contrats=contrats, regles=VERROUILLEE) == ["tableau"]


# --- Quatre compositions : données lues ---------------------------------------------------------


def test_pente_se_lit_en_debut_fin_et_une_ligne_par_categorie() -> None:
    # Bug attrapé : périodes inversées quand le CSV donne la fin en premier ; valeurs croisées
    # entre catégories.
    t = table(
        ["mois", "zone", "ca"],
        ["2026-06", "Nord", 140],
        ["2026-06", "Sud", 90],
        ["2026-01", "Nord", 120],
        ["2026-01", "Sud", 110],
    )

    g = lu(t, composition="pente")

    assert g["composition"] == "pente"
    d = g["donnees"]
    assert (d["debut"], d["fin"]) == ("2026-01", "2026-06")
    assert sorted(d["lignes"], key=lambda ligne: ligne["categorie"]) == [
        {"categorie": "Nord", "debut": 120, "fin": 140},
        {"categorie": "Sud", "debut": 110, "fin": 90},
    ]


def test_pente_met_en_avant_la_modalite_citee_par_le_titre() -> None:
    # Bug attrapé : la mise en avant cherchée dans la colonne des périodes (jamais une modalité).
    t = table(
        ["mois", "zone", "ca"],
        ["2026-01", "Nordique", 120],
        ["2026-01", "Sudiste", 110],
        ["2026-06", "Nordique", 140],
        ["2026-06", "Sudiste", 90],
    )

    g = lu(t, composition="pente", titre="Nordique creuse l'écart")

    assert g["mise_en_avant"] == "Nordique"


def test_une_part_d_une_mesure_hors_contrat_garde_l_anneau() -> None:
    # Bug attrapé : la colonne produite entre au contrat sans additivité : l'anneau disparaît.
    g = graphique(PARTS, transformation="part_du_total", contrats=contrat())

    assert "anneau" in g["candidates"]


def test_cumul_donne_la_mesure_d_origine_en_etiquette() -> None:
    # Bug attrapé : la mesure d'origine perdue au dessin (spec : elle devient une étiquette).
    t = table(["mois", "ca"], ["2026-01", 10], ["2026-02", 20], ["2026-03", 30])

    g = lu(t, transformation="cumul")

    assert g["encodage"]["etiquette"] == "ca"
    assert g["donnees"]["etiquettes"] == [10, 20, 30]


def test_une_date_a_espace_de_bord_ne_scinde_pas_la_periode() -> None:
    # Bug attrapé : « 2026-01 » et « 2026-01 » suivi d'un espace comptés comme deux périodes.
    t = table(
        ["mois", "canal", "ca"],
        ["2026-01", "Web", 30],
        ["2026-01 ", "Magasin", 70],
        ["2026-02", "Web", 50],
        ["2026-02", "Magasin", 50],
    )

    g = lu(t, transformation="part_du_total")

    assert sum(s["valeurs"][0] for s in g["donnees"]["series"]) == pytest.approx(100, abs=0.5)


def test_carte_chaleur_se_lit_en_grille_case_absente_null() -> None:
    # Bug attrapé : une case absente à 0 (une couleur de zéro qui ment), grille transposée, ou
    # échelle calculée par le web.
    t = table(
        ["mois", "canal", "ca"],
        ["2026-01", "Web", 10],
        ["2026-01", "Magasin", 40],
        ["2026-02", "Web", 25],
        ["2026-03", "Web", 30],
        ["2026-03", "Magasin", 5],
    )

    g = lu(t, composition="carte_chaleur")

    assert g["composition"] == "carte_chaleur"
    d = g["donnees"]
    assert d["lignes"] == ["2026-01", "2026-02", "2026-03"]
    assert set(d["colonnes"]) == {"Web", "Magasin"}

    def case(ligne: str, colonne_: str) -> Any:
        return d["valeurs"][d["lignes"].index(ligne)][d["colonnes"].index(colonne_)]

    assert case("2026-01", "Web") == 10
    assert case("2026-01", "Magasin") == 40
    assert case("2026-02", "Magasin") is None
    assert case("2026-03", "Magasin") == 5
    assert (d["min"], d["max"]) == (5, 40)


def test_petits_multiples_se_lit_en_panneaux_a_echelle_commune() -> None:
    # Bug attrapé : une échelle par panneau (deux panneaux de même hauteur pour 10 et 1000).
    t = table(
        ["mois", "zone", "ca"],
        ["2026-01", "Nord", 1000],
        ["2026-01", "Sud", 10],
        ["2026-02", "Nord", 900],
        ["2026-02", "Sud", 12],
        ["2026-03", "Nord", 950],
        ["2026-03", "Sud", 8],
    )

    g = lu(t, composition="petits_multiples")

    assert g["composition"] == "petits_multiples"
    d = g["donnees"]
    assert d["categories"] == ["2026-01", "2026-02", "2026-03"]
    assert {p["nom"]: p["valeurs"] for p in d["panneaux"]} == {
        "Nord": [1000, 900, 950],
        "Sud": [10, 12, 8],
    }
    assert (d["min"], d["max"]) == (8, 1000)


def test_nuage_se_lit_en_points_libelle_x_y() -> None:
    # Bug attrapé : axes inversés, ou une ligne perdue.
    t = table(
        ["ville", "ca", "marge"],
        ["Paris", 420, 12.5],
        ["Lyon", 310, 15],
        ["Lille", 180, 9],
        ["Nice", 150, 11],
        ["Metz", 90, 7.5],
    )

    g = lu(t, composition="nuage", contrats=deux_mesures())

    assert g["composition"] == "nuage"
    assert g["donnees"]["points"] == [
        {"libelle": "Paris", "x": 420, "y": 12.5},
        {"libelle": "Lyon", "x": 310, "y": 15},
        {"libelle": "Lille", "x": 180, "y": 9},
        {"libelle": "Nice", "x": 150, "y": 11},
        {"libelle": "Metz", "x": 90, "y": 7.5},
    ]


def test_un_graphique_nouveau_masque_a_la_lecture_passe_en_tableau() -> None:
    # Bug attrapé : la carte de chaleur dessinée avec une modalité devenue sensible.
    t = croisee(3, 2)
    assert lu(t, composition="carte_chaleur")["composition"] == "carte_chaleur"
    masque = requetes.Masquage(valeurs=frozenset({"C01"}), verrouillees=frozenset(), choix={})

    g = lu(t, composition="carte_chaleur", lecture=masque)

    assert g["composition"] == "tableau"
    assert "C01" not in json.dumps(g, ensure_ascii=False)


# --- Alias et Jev -------------------------------------------------------------------------------


@pytest.mark.parametrize(("alias", "cible"), list(ALIAS_77.items()))
def test_chaque_alias_designe_sa_composition(alias: str, cible: str) -> None:
    # Bug attrapé : un alias oublié (« heatmap » refusé) ou qui désigne une autre composition.
    assert rendu.composition_canonique(alias) == cible
    assert rendu.composition_canonique(alias.upper()) == cible
    assert rendu.composition_canonique(cible) == cible


def test_jev_a_une_phrase_fixe_et_distincte_pour_chaque_composition_nouvelle() -> None:
    # Bug attrapé : une composition nouvelle sans phrase (la `KeyError` avalée fait taire Jev
    # pour tout le support), ou deux options décrites par la même phrase.
    phrases = decisions.CRITERES_COMPOSITION

    for composition in NOUVELLES:
        assert isinstance(phrases.get(composition), str) and phrases[composition].strip()
    assert len(set(phrases.values())) == len(phrases)
