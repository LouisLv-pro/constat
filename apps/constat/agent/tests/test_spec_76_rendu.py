"""Spec 76 (composition demandée) : table des candidates, colonne de part et lecture des trois
compositions nouvelles, par `rendu.resoudre` et `rendu.lisible`, sans E/S ni modèle.

Formes que la spec ne fixe pas et que ces tests fixent :
- `anneau`, `barres_classees` et `aire` se lisent comme les autres compositions à séries
  (`DonneesSeries` : `categories`, `series: [{nom, valeurs}]`) ; l'anneau a en plus
  `parts_pct`, alignée sur `categories` ; « Autres » est la dernière catégorie ;
- une colonne de part donne `encodage.etiquette` (son nom) et, à la lecture,
  `donnees.etiquettes` : ses valeurs en nombres, alignées sur `categories` ;
- « additive au contrat » : l'anneau est testé avec un contrat qui dit `additive` (une mesure
  absente du contrat n'est pas tranchée par la spec).
"""

import json
from collections.abc import Sequence
from typing import Any

import pytest

from constat import rendu, requetes
from constat.supports import DemandeSupport

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
TITRE = "Les ventes progressent"
CHEMIN = "sections[0].diapositives[0].graphiques[0]"


# --- Outils (repris de test_rendu.py) ---------------------------------------------------------


def table(colonnes: list[str], *lignes: Sequence[Any]) -> Table:
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def tab(texte: str) -> Table:
    """`"ville ca / Paris 420 / Lyon 310"` : en-tête puis lignes séparées par `/`, `_` pour
    une cellule vide."""
    entete, *lignes = (partie.split() for partie in texte.split("/"))
    return entete, [["" if c == "_" else c for c in ligne] for ligne in lignes]


def serie(nom: str, *periodes: Any) -> Table:
    return table([nom, "ca"], *([p, 100 + k] for k, p in enumerate(periodes)))


def mois(debut_annee: int, debut_mois: int, n: int) -> list[str]:
    debut = debut_annee * 12 + debut_mois - 1
    return [f"{r // 12:04d}-{r % 12 + 1:02d}" for r in range(debut, debut + n)]


def contrat(*colonnes: dict[str, Any]) -> dict[str, dict]:
    return {"ventes": {"table": "ventes", "colonnes": list(colonnes), "cle": []}}


def colonne(nom: str, role: str = "mesure", unite: str = "", **champs: Any) -> dict[str, Any]:
    entree: dict[str, Any] = {"nom": nom, "role": role, "unite": unite, "sensible": False}
    if role == "mesure":
        entree.update({"agregation": "somme", "additivite": "additive", "non_additive_sur": ""})
    entree.update(champs)
    return entree


def additive(nom: str = "ca") -> dict[str, dict]:
    return contrat(colonne(nom))


def non_additive(nom: str = "ca") -> dict[str, dict]:
    return contrat(colonne(nom, additivite="non_additive", agregation="moyenne"))


def masque(*valeurs: str) -> requetes.Masquage:
    return requetes.Masquage(valeurs=frozenset(valeurs), verrouillees=frozenset(), choix={})


def demande(titre: str = TITRE) -> DemandeSupport:
    return DemandeSupport.model_validate(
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
    )


def resolu_de(
    t: Table,
    *,
    titre: str = TITRE,
    contrats: dict | None = None,
    regles: requetes.Masquage = SANS_MASQUE,
    composition: str | None = None,
) -> dict[str, Any]:
    """Le support d'une seule diapositive sur `t` (analyse `a`), composition imposée au besoin
    (choix de l'utilisateur, comme le menu de la spec 55)."""
    return rendu.resoudre(
        demande=demande(titre),
        tables={"a": t},
        contrats=contrats or {},
        metriques=[],
        regles=regles,
        marque=None,
        compositions={CHEMIN: composition} if composition else None,
    )


def graphiques(resolu: dict[str, Any]) -> list[dict[str, Any]]:
    return [g for d in resolu["diapositives"] if d["gabarit"] == "preuve" for g in d["graphiques"]]


def graphique(t: Table, **options: Any) -> dict[str, Any]:
    (g,) = graphiques(resolu_de(t, **options))
    return g


def candidates(t: Table, **options: Any) -> list[str]:
    return graphique(t, **options)["candidates"]


def lu(t: Table, *, lecture: requetes.Masquage = SANS_MASQUE, **options: Any) -> dict[str, Any]:
    """Le graphique tel que `lisible` le rend, sous le masquage `lecture`."""
    contrats = options.get("contrats") or {}
    support = rendu.lisible(resolu_de(t, **options), {"a": t}, contrats, [], lecture)
    (g,) = graphiques(support)
    return g


def valeurs_lues(g: dict[str, Any]) -> list[Any]:
    (s,) = g["donnees"]["series"]
    return s["valeurs"]


# --- Tables types -----------------------------------------------------------------------------

BARRES = table(["ville", "ca"], ["Paris", 420], ["Lyon", 310], ["Lille", 180])
COURBE_SIMPLE = table(
    ["mois", "ca"], ["2026-01", 310], ["2026-02", 290], ["2026-03", 310], ["2026-04", 330]
)
COURBE_MULTIPLE = tab("mois ca objectif / 2026-01 310 300 / 2026-02 290 300 / 2026-03 310 320")
CINQ_MESURES = table(
    ["mois", "m0", "m1", "m2", "m3", "m4"],
    *([f"2026-{r + 1:02d}", *(100 + r + i for i in range(5))] for r in range(3)),
)
COURBE_PAR_SERIE = table(
    ["mois", "ville", "ca"],
    ["2026-01", "Paris", 150],
    ["2026-01", "Lyon", 100],
    ["2026-01", "Lille", 60],
    ["2026-02", "Paris", 130],
    ["2026-02", "Lyon", 110],
    ["2026-02", "Lille", 50],
)
# Une période et trois mesures d'échelles trop éloignées pour un même axe (spec 63).
TROIS_MESURES_MOIS = tab(
    "mois ca taux clients / 2026-01 4200 12 3 / 2026-02 3100 15 2 / 2026-03 3900 14 4"
)
TROIS_MESURES_VILLES = tab("ville ca taux clients / Paris 4200 12 3 / Lyon 3100 15 2")
CONTRAT_TROIS_MESURES = contrat(
    colonne("ca"),
    colonne("taux", unite="%", additivite="non_additive", agregation="moyenne"),
    colonne("clients"),
)


def avec_negatif(t: Table) -> Table:
    colonnes, lignes = t
    return colonnes, [*lignes[:-1], [*lignes[-1][:-1], "-5"]]


# Spec 86 : `ca` dessinée, `taux` et `clients` omises, dans l'ordre de l'analyse.
OMISES_TROIS_MESURES = [{"code": "MESURE_OMISE", "colonnes": ["taux", "clients"]}]
R8 = ["barres", "barres_classees", "anneau", "tableau"]
R8_SANS_ANNEAU = ["barres", "barres_classees", "tableau"]
R5 = ["courbe", "barres", "aire", "kpi_tendance", "tableau"]
R5_SANS_AIRE = ["courbe", "barres", "kpi_tendance", "tableau"]


def cas(id_: str, t: Table, attendues: list[str], **options: Any) -> Any:
    return pytest.param(t, attendues, options, id=id_)


# --- Table des candidates ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("t", "attendues", "options"),
    [
        # Rang 8. Bug attrapé : `barres_classees` ou `anneau` oubliés, `tableau` avant un
        # graphique, l'anneau proposé sur une valeur négative ou une mesure non additive.
        cas("rang8-additive", BARRES, R8, contrats=additive()),
        cas("rang8-negative", avec_negatif(BARRES), R8_SANS_ANNEAU, contrats=additive()),
        cas("rang8-non-additive", BARRES, R8_SANS_ANNEAU, contrats=non_additive()),
        cas(
            "rang8-une-seule-non-nulle",
            tab("ville ca / Paris 420 / Lyon 0 / Lille 0"),
            R8_SANS_ANNEAU,
            contrats=additive(),
        ),
        # Rang 5. Bug attrapé : `aire` oubliée, mal placée, ou proposée sur une série à trou,
        # négative ou non additive ; la borne des barres oubliée pour l'aire.
        cas("rang5", COURBE_SIMPLE, R5),
        cas("rang5-trou", serie("mois", "2026-01", "2026-03", "2026-04"), R5_SANS_AIRE),
        cas("rang5-negative", avec_negatif(COURBE_SIMPLE), R5_SANS_AIRE),
        cas("rang5-non-additive", COURBE_SIMPLE, R5_SANS_AIRE, contrats=non_additive()),
        cas(
            "rang5-13-mois",
            serie("mois", *mois(2025, 1, 13)),
            ["courbe", "aire", "kpi_tendance", "tableau"],
        ),
        cas(
            "rang5-2-points",
            serie("mois", "2026-01", "2026-02"),
            ["courbe", "barres", "aire", "tableau"],
        ),
        # Rang 6. Bug attrapé : l'aire refusée à plusieurs mesures comparables, ou la borne de
        # cinq mesures oubliée.
        cas("rang6", COURBE_MULTIPLE, ["courbe", "tableau"]),
        cas("rang6-5-mesures", CINQ_MESURES, ["courbe", "aire", "tableau"]),
        # Rang 7. Bug attrapé : l'aire placée avant les barres empilées, ou proposée sur une
        # mesure non additive.
        # Spec 77 : `pente` et `carte_chaleur` viennent après `tableau`.
        cas(
            "rang7",
            COURBE_PAR_SERIE,
            ["courbe", "barres_empilees", "aire", "tableau", "pente", "carte_chaleur"],
        ),
        cas(
            "rang7-non-additive",
            COURBE_PAR_SERIE,
            ["courbe", "tableau", "pente", "carte_chaleur"],
            contrats=non_additive(),
        ),
        # Mesure nommée (spec 63). Bug attrapé : `tableau` reste en tête d'une analyse à
        # plusieurs mesures, ou les graphiques de la mesure retenue ne suivent pas son rang.
        # Spec 86 : les mesures non dessinées sont nommées dans `MESURE_OMISE`.
        cas("mesure-retenue-par-mois", TROIS_MESURES_MOIS, R5, avertis=OMISES_TROIS_MESURES),
        cas(
            "mesure-retenue-par-ville",
            TROIS_MESURES_VILLES,
            R8,
            contrats=CONTRAT_TROIS_MESURES,
            avertis=OMISES_TROIS_MESURES,
        ),
    ],
)
def test_la_table_des_candidates_suit_le_tableau_des_rangs_de_la_spec_76(
    t: Table, attendues: list[str], options: dict[str, Any]
) -> None:
    options = dict(options)
    avertis = options.pop("avertis", [])
    resolu = resolu_de(t, **options)
    (g,) = graphiques(resolu)

    assert g["candidates"] == attendues
    assert (g["composition"], g["choisie_par"]) == (attendues[0], "regle")
    assert resolu["avertissements"] == [{"chemin": g["chemin"], **a} for a in avertis]


@pytest.mark.parametrize(
    ("t", "options"),
    [
        pytest.param(TROIS_MESURES_MOIS, {}, id="par-mois"),
        pytest.param(TROIS_MESURES_VILLES, {"contrats": CONTRAT_TROIS_MESURES}, id="par-ville"),
    ],
)
def test_sans_demande_une_analyse_a_trois_mesures_dessine_la_premiere_et_garde_tableau_en_dernier(
    t: Table, options: dict[str, Any]
) -> None:
    # Bug attrapé : une analyse à plusieurs mesures reste un tableau tant
    # que rien n'est demandé.
    g = graphique(t, **options)

    assert g["composition"] != "tableau"
    assert g["choisie_par"] == "regle"
    assert g["encodage"]["valeurs"] == ["ca"]
    assert g["candidates"][-1] == "tableau"
    assert g["candidates"].count("tableau") == 1


# --- Une part du total devient une étiquette --------------------------------------------------

# Parts décimales, distinctes de toute valeur de `ca` (et d'aucune sous-chaîne) : le masquage
# par valeur ne touche qu'elles.
PARTS = tab("region ca part / Nord 520 52.5 / Est 310 30.5 / Sud 170 17")


@pytest.mark.parametrize(
    "parts",
    [
        pytest.param(("52", "31", "17"), id="somme-100"),
        pytest.param(("33.3", "33.3", "33.3"), id="somme-99.9-dans-la-tolerance"),
        pytest.param(("0.52", "0.31", "0.17"), id="somme-1"),
        pytest.param(("0.333", "0.333", "0.333"), id="somme-0.999-dans-la-tolerance"),
    ],
)
def test_une_colonne_qui_somme_a_100_ou_a_1_devient_l_etiquette_de_la_mesure(
    parts: tuple[str, str, str],
) -> None:
    # Bug attrapé : la part dessinée comme une seconde mesure (barres groupées ou barres et
    # courbe), tolérance absente ou fausse, ou seule l'échelle 100 reconnue.
    t = table(
        ["region", "ca", "indice"],
        *zip(["Nord", "Est", "Sud"], [520, 310, 170], parts, strict=True),
    )
    g = graphique(t, contrats=additive())

    assert g["candidates"] == R8
    assert g["encodage"]["valeurs"] == ["ca"]
    assert g["encodage"]["etiquette"] == "indice"


def test_les_donnees_lues_portent_les_etiquettes_alignees_sur_les_categories() -> None:
    # Bug attrapé : étiquettes absentes, en texte, ou dans un autre ordre que les barres.
    g = lu(PARTS, contrats=additive())

    assert g["composition"] == "barres"
    assert g["donnees"]["categories"] == ["Nord", "Est", "Sud"]
    assert valeurs_lues(g) == [520, 310, 170]
    assert g["donnees"]["etiquettes"] == [52.5, 30.5, 17]


@pytest.mark.parametrize(
    "parts",
    [
        pytest.param("40 25 15", id="somme-80"),
        pytest.param("101 0 0", id="somme-101"),
        pytest.param("-10 60 50", id="negative"),
    ],
)
def test_une_colonne_qui_ne_somme_pas_a_100_n_est_pas_une_etiquette_meme_nommee_part(
    parts: str,
) -> None:
    # Bug attrapé : la part devinée sur le nom (`part`) au lieu d'être mesurée sur le tableau,
    # ou une colonne à valeur négative prise pour une part.
    def avec_parts(valeurs: str) -> Table:
        return table(
            ["region", "ca", "part"],
            *zip(["Nord", "Est", "Sud"], [520, 310, 170], valeurs.split(), strict=True),
        )

    assert graphique(avec_parts("52 31 17"), contrats=additive())["encodage"]["etiquette"] == "part"

    g = graphique(avec_parts(parts), contrats=additive())

    assert g["encodage"].get("etiquette") is None


def test_un_taux_qui_ne_somme_pas_a_100_garde_barres_courbe() -> None:
    # Bug attrapé : tout pourcentage pris pour une part ; `barres_courbe` (spec 57) disparaît
    # des tables à taux.
    t = tab("ville ca marge / Paris 420 12 / Lyon 310 15")
    c = contrat(
        colonne("ca", unite="k€"),
        colonne("marge", unite="%", additivite="non_additive", agregation="moyenne"),
    )
    g = graphique(t, contrats=c)

    assert g["candidates"] == ["barres_courbe", "tableau"]
    assert g["composition"] == "barres_courbe"
    assert g["encodage"]["valeurs"] == ["ca", "marge"]
    assert g["encodage"].get("etiquette") is None


def test_une_etiquette_devenue_sensible_a_la_lecture_passe_le_graphique_en_tableau() -> None:
    # Bug attrapé : la colonne de part n'entre pas dans les colonnes encodées ; une part masquée
    # après la publication sort quand même dans les étiquettes.
    assert lu(PARTS, contrats=additive())["composition"] == "barres"

    g = lu(PARTS, contrats=additive(), lecture=masque("30.5"))

    assert g["composition"] == "tableau"
    assert "30.5" not in json.dumps(g["donnees"]["lignes"])


# --- Anneau ------------------------------------------------------------------------------------

# Huit régions dans le désordre : les cinq plus grandes ne sont pas les cinq premières lignes.
HUIT_REGIONS = table(
    ["region", "ca"],
    ["R1", 300],
    ["R2", 800],
    ["R3", 100],
    ["R4", 600],
    ["R5", 200],
    ["R6", 700],
    ["R7", 500],
    ["R8", 400],
)


def test_un_anneau_sur_huit_modalites_se_lit_en_six_parts_dont_autres() -> None:
    # Bug attrapé : les cinq premières lignes gardées au lieu des cinq plus grandes, « Autres »
    # qui ne somme pas le reste, plus de six parts (la palette n'a que cinq couleurs), ou des
    # parts qui ne somment pas à 100.
    g = lu(HUIT_REGIONS, contrats=additive(), composition="anneau")

    assert g["composition"] == "anneau"
    d = g["donnees"]
    assert len(d["categories"]) == 6
    assert d["categories"][-1] == "Autres"
    assert dict(zip(d["categories"], valeurs_lues(g), strict=True)) == {
        "R2": 800,
        "R6": 700,
        "R4": 600,
        "R7": 500,
        "R8": 400,
        "Autres": 600,
    }
    total = 3600
    assert sum(d["parts_pct"]) == pytest.approx(100, abs=0.5)
    attendues = [v / total * 100 for v in valeurs_lues(g)]
    assert d["parts_pct"] == pytest.approx(attendues, abs=0.1)


def test_un_anneau_de_six_modalites_garde_cinq_parts_nommees_et_autres() -> None:
    # Bug attrapé : six parts nommées (palette de cinq couleurs), ou une part « Autres » oubliée
    # au-delà de cinq modalités.
    t = table(["region", "ca"], *([f"R{k}", 100 * (k + 1)] for k in range(6)))
    g = lu(t, contrats=additive(), composition="anneau")

    assert g["composition"] == "anneau"
    d = g["donnees"]
    assert d["categories"] == ["R5", "R4", "R3", "R2", "R1", "Autres"]
    assert valeurs_lues(g) == [600, 500, 400, 300, 200, 100]
    assert sum(valeurs_lues(g)) == 2100
    assert sum(d["parts_pct"]) == pytest.approx(100, abs=0.5)


def regions(n: int, autres: bool = False) -> Table:
    """`n` modalités positives, la dernière nommée « Autres » si `autres`."""
    noms = [f"R{k}" for k in range(n - 1)] + ["Autres" if autres else f"R{n - 1}"]
    return table(["region", "ca"], *([nom, 100 + k] for k, nom in enumerate(noms)))


@pytest.mark.parametrize(
    ("defaut", "contrats_defaut", "temoin"),
    [
        pytest.param(avec_negatif(BARRES), additive(), BARRES, id="valeur-negative"),
        pytest.param(BARRES, non_additive(), BARRES, id="non-additive-au-contrat"),
        pytest.param(regions(7, autres=True), additive(), regions(7), id="sept-dont-autres"),
        pytest.param(
            regions(7, autres=True), additive(), regions(6, autres=True), id="six-dont-autres"
        ),
    ],
)
def test_l_anneau_n_est_pas_candidat_pour_une_negative_un_non_additif_ou_un_second_autres(
    defaut: Table, contrats_defaut: dict, temoin: Table
) -> None:
    # Bug attrapé : un anneau qui ment (parts d'un total faux avec une valeur négative, ou parts
    # de taux), ou deux « Autres » dans le même anneau. Le témoin, même forme sans le défaut,
    # porte l'anneau.
    assert "anneau" in candidates(temoin, contrats=additive())

    assert "anneau" not in candidates(defaut, contrats=contrats_defaut)


# --- Barres classées ---------------------------------------------------------------------------


def test_barres_classees_se_lit_trie_par_valeur_decroissante_vide_en_dernier() -> None:
    # Bug attrapé : tri laissé au web, ordre croissant, valeur vide comptée comme zéro ou en tête,
    # mise en avant perdue au tri.
    t = tab("ville ca / Lyon 310 / Paris 420 / Nice _ / Lille 180")
    g = lu(t, titre="Lyon progresse", composition="barres_classees")

    assert g["composition"] == "barres_classees"
    assert g["donnees"]["categories"] == ["Paris", "Lyon", "Lille", "Nice"]
    assert valeurs_lues(g) == [420, 310, 180, None]
    assert g["mise_en_avant"] == "Lyon"


# --- Aire --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("defaut", "temoin"),
    [
        pytest.param(
            serie("mois", "2026-01", "2026-02", "2026-04", "2026-05"),
            serie("mois", "2026-01", "2026-02", "2026-03", "2026-04"),
            id="trou",
        ),
        pytest.param(avec_negatif(COURBE_SIMPLE), COURBE_SIMPLE, id="mesure-negative"),
        pytest.param(
            table(["mois", "ville", "ca"], *COURBE_PAR_SERIE[1][:-1]),
            COURBE_PAR_SERIE,
            id="serie-a-case-vide",
        ),
    ],
)
def test_aire_n_est_pas_candidate_pour_une_serie_a_trou_ou_une_mesure_negative(
    defaut: Table, temoin: Table
) -> None:
    # Bug attrapé : une aire qui relie un mois absent comme s'il était présent, ou qui empile une
    # valeur négative (total faux). Le témoin, même forme sans le défaut, porte l'aire.
    assert "aire" in candidates(temoin)

    g = graphique(defaut)

    assert g["candidates"][0] == "courbe"
    assert "aire" not in g["candidates"]


# --- support.json ne porte aucune valeur --------------------------------------------------------

SENTINELLES_ANNEAU = table(
    ["region", "ca"],
    ["Zorglub", 987654],
    ["Qwxtown", 876543],
    ["Plxland", 765432],
    ["Vxqbor", 654321],
    ["Kwyjibo", 543219],
    ["Snarfle", 432198],
    ["Blorpia", 321987],
)
SENTINELLES_AIRE = table(
    ["mois", "ca"], ["2026-01", 555111], ["2026-02", 444222], ["2026-03", 777333]
)
SENTINELLES_PARTS = tab("region ca part / Zorglub 987654 61.5 / Qwxtown 876543 38.5")


@pytest.mark.parametrize(
    ("t", "composition"),
    [
        pytest.param(SENTINELLES_ANNEAU, "anneau", id="anneau"),
        pytest.param(SENTINELLES_ANNEAU, "barres_classees", id="barres_classees"),
        pytest.param(SENTINELLES_AIRE, "aire", id="aire"),
        pytest.param(SENTINELLES_PARTS, "barres", id="etiquette"),
    ],
)
def test_support_json_ne_porte_aucune_valeur_des_compositions_nouvelles(
    t: Table, composition: str
) -> None:
    # Bug attrapé : « Autres », `parts_pct`, l'ordre trié ou les étiquettes calculés à la
    # composition et écrits dans `support.json` : ils échapperaient au masquage du moment.
    resolu = resolu_de(t, contrats=additive(), composition=composition)
    (g,) = graphiques(resolu)
    assert g["composition"] == composition
    if t is SENTINELLES_PARTS:
        assert g["encodage"]["etiquette"] == "part"

    texte = json.dumps({k: v for k, v in resolu.items() if k != "marque"}, ensure_ascii=False)
    for cellule in (c for ligne in t[1] for c in ligne):
        assert cellule not in texte, cellule
    for calcule in ("Autres", "parts_pct", "etiquettes"):
        assert calcule not in texte, calcule
