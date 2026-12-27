"""Spec 76, corrections de relecture : composition canonique, anneau à cinq parts nommées,
aire sans pair réalisé/objectif, cellule vide ou jours irréguliers, additivité de l'anneau,
étiquettes de part en fraction et phrase de composition impossible au rejeu."""

import json
from typing import Any

import pytest

from constat import rendu, requetes
from constat.supports import DemandeSupport, Diapositive

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
CHEMIN = "sections[0].diapositives[0].graphiques[0]"
TITRE = "Les ventes progressent"


def table(colonnes: list[str], *lignes: list[Any]) -> Table:
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def tab(texte: str) -> Table:
    entete, *lignes = (partie.split() for partie in texte.split("/"))
    return entete, [["" if c == "_" else c for c in ligne] for ligne in lignes]


def demande() -> DemandeSupport:
    return DemandeSupport.model_validate(
        {
            "titre": "Bilan commercial",
            "sections": [
                {
                    "titre": "Ventes",
                    "diapositives": [
                        {"analyse": "a", "titre": TITRE, "polarite": "HIGHER_IS_BETTER"}
                    ],
                }
            ],
            "conclusion": ["Renforcer le réseau."],
        }
    )


def resoudre(
    t: Table, *, contrats: dict | None = None, composition: str | None = None
) -> dict[str, Any]:
    return rendu.resoudre(
        demande=demande(),
        tables={"a": t},
        contrats=contrats or {},
        metriques=[],
        regles=SANS_MASQUE,
        marque=None,
        compositions={CHEMIN: composition} if composition else None,
    )


def graphique(t: Table, **options: Any) -> dict[str, Any]:
    resolu = resoudre(t, **options)
    (g,) = [g for d in resolu["diapositives"] if d["gabarit"] == "preuve" for g in d["graphiques"]]
    return g


def lu(t: Table, **options: Any) -> dict[str, Any]:
    contrats = options.get("contrats") or {}
    resolu = resoudre(t, **options)
    support = rendu.lisible(resolu, {"a": t}, contrats, [], SANS_MASQUE)
    (g,) = [g for d in support["diapositives"] if d["gabarit"] == "preuve" for g in d["graphiques"]]
    return g


def contrat(*colonnes: dict[str, Any]) -> dict[str, dict]:
    return {"ventes": {"table": "ventes", "colonnes": list(colonnes), "cle": []}}


def colonne(nom: str, **champs: Any) -> dict[str, Any]:
    entree = {
        "nom": nom,
        "role": "mesure",
        "unite": "",
        "sensible": False,
        "agregation": "somme",
        "additivite": "additive",
        "non_additive_sur": "",
    }
    entree.update(champs)
    return entree


@pytest.mark.parametrize(
    ("saisie", "attendue"),
    [
        ("Barres classées", "barres_classees"),
        ("barres classees", "barres_classees"),
        ("Barres-classées", "barres_classees"),
        ("barres_classees", "barres_classees"),
        ("Chiffre clé", "chiffre_cle"),
        ("kpi tendance", "kpi_tendance"),
        ("kpi-tendance", "kpi_tendance"),
        ("réalisé objectif", "realise_objectif"),
        ("Réalisé-objectif", "realise_objectif"),
        ("Camembert", "anneau"),
    ],
)
def test_composition_canonique_accepte_espaces_tirets_et_soulignes(
    saisie: str, attendue: str
) -> None:
    # Bug attrapé : seuls les noms à soulignés sont reconnus ; « Barres classées » ou « Chiffre
    # clé » sont refusés en forme.
    assert rendu.composition_canonique(saisie) == attendue
    diapositive = Diapositive.model_validate(
        {
            "analyse": "a",
            "titre": "Les ventes progressent",
            "polarite": "HIGHER_IS_BETTER",
            "composition": saisie,
        }
    )
    assert diapositive.composition == attendue


def test_un_anneau_garde_autres_en_derniere_et_trie_les_parts_nommees() -> None:
    # Bug attrapé : une modalité « autres » minuscule n'est ni renommée ni reconnue, part avant
    # d'autres parts, ou les parts nommées ne sont pas triées par valeur décroissante.
    t = table(
        ["region", "ca"],
        *[[nom, 100 + k] for k, nom in enumerate(["R0", "R1", "autres", "R3", "R4", "R5"])],
    )
    g = lu(t, contrats=contrat(colonne("ca")), composition="anneau")

    assert g["donnees"]["categories"] == ["R5", "R4", "R3", "R1", "R0", "Autres"]
    assert g["donnees"]["series"][0]["valeurs"] == [105, 104, 103, 101, 100, 102]
    assert g["donnees"]["categories"].count("Autres") == 1


@pytest.mark.parametrize(
    ("t", "air"),
    [
        pytest.param(
            tab("mois ca objectif / 2026-01 310 300 / 2026-02 290 300 / 2026-03 310 320"),
            False,
            id="realise-objectif",
        ),
        pytest.param(
            tab("mois ca / 2026-01 310 / 2026-02 _ / 2026-03 310"),
            False,
            id="cellule-vide",
        ),
        pytest.param(
            tab("jour ca / 2026-01-01 310 / 2026-01-03 290 / 2026-01-05 310"),
            False,
            id="jours-irreguliers",
        ),
        pytest.param(
            tab("jour ca / 2026-01-01 310 / 2026-01-02 290 / 2026-01-03 310"),
            True,
            id="jours-consecutifs",
        ),
        pytest.param(
            tab("semestre ca / 2025-S1 310 / 2025-S2 290 / 2026-S2 310"),
            False,
            id="semestre-a-trou",
        ),
        pytest.param(
            tab("semestre ca / 2025-S1 310 / 2025-S2 290 / 2026-S1 310"),
            True,
            id="semestres-consecutifs",
        ),
    ],
)
def test_aire_exclue_pour_un_objectif_une_cellule_vide_ou_des_dates_irregulieres(
    t: Table, air: bool
) -> None:
    # Bug attrapé : l'aire empile un réalisé et son objectif, une valeur absente, ou relie des
    # jours ou des semestres espacés irrégulièrement comme un pas régulier.
    assert ("aire" in graphique(t)["candidates"]) is air


@pytest.mark.parametrize(
    "nom",
    [
        "moyen",
        "moyenne",
        "avg",
        "average",
        "mean",
        "median",
        "taux",
        "ratio",
        "pct",
        "percent",
        "pourcent",
        "pourcentage",
        "part",
        "share",
        "prix_unitaire",
    ],
)
def test_un_anneau_sans_contrat_refuse_une_mesure_qui_evoque_une_moyenne_ou_un_taux(
    nom: str,
) -> None:
    # Bug attrapé : une colonne absente du contrat est supposée additive, même nommée « taux »
    # ou « prix_unitaire ».
    t = tab(f"region {nom} / Nord 10 / Est 20 / Sud 30")

    assert "anneau" not in graphique(t)["candidates"]
    assert "anneau" in graphique(t, contrats=contrat(colonne(nom)))["candidates"]


def test_un_anneau_sans_contrat_reste_candidat_sur_un_nom_additif() -> None:
    t = tab("region ca / Nord 10 / Est 20 / Sud 30")

    assert "anneau" in graphique(t)["candidates"]


def test_une_part_en_fraction_s_affiche_en_pourcentage_dans_l_etiquette() -> None:
    # Bug attrapé : les valeurs 0,52 / 0,31 / 0,17 restent des fractions dans l'étiquette.
    t = tab("region ca part / Nord 520 0.52 / Est 310 0.31 / Sud 170 0.17")
    g = lu(t, contrats=contrat(colonne("ca")))

    assert g["encodage"]["etiquette"] == "part"
    assert g["encodage"]["unites"]["part"] == "%"
    assert g["donnees"]["etiquettes"] == [52, 31, 17]


@pytest.mark.parametrize(
    "contrat_part",
    [
        pytest.param(colonne("indice", unite="%"), id="unite-pourcent"),
        pytest.param(colonne("indice", unite=""), id="sans-unite"),
    ],
)
def test_une_part_en_fraction_reste_en_pourcentage_quelle_que_soit_son_unite(
    contrat_part: dict[str, Any],
) -> None:
    # Bug attrapé : une colonne de part déjà d'unité `%` mais en fraction (0,52 %) garde 0,52.
    t = tab("region ca indice / Nord 520 0.52 / Est 310 0.31 / Sud 170 0.17")
    g = lu(t, contrats=contrat(colonne("ca"), contrat_part))

    assert g["encodage"]["etiquette"] == "indice"
    assert g["encodage"]["unites"]["indice"] == "%"
    assert g["donnees"]["etiquettes"] == [52, 31, 17]


def test_au_rejeu_le_texte_porte_la_composition_impossible_sans_nom_de_colonne(tmp_path) -> None:
    # Bug attrapé : au rejeu, la composition devenue impossible n'est que dans `support.json` ;
    # le texte rendu ne dit ni le chemin ni les compositions possibles.
    import csv
    import io

    from constat import automatisations, projets, supports

    racine = tmp_path / "donnees"
    racine.mkdir()
    id_projet = projets.creer_projet(racine, "Ventes")["id"]

    def deposer(lignes: list[tuple[str, str, int]]) -> None:
        flux = io.StringIO()
        ecrivain = csv.writer(flux)
        ecrivain.writerow(("ville", "mois_facture", "ca_facture"))
        ecrivain.writerows(lignes)
        projets.ajouter_source(racine, id_projet, "ventes.csv", flux.getvalue().encode())

    lignes = [
        ("Paris", "2026-01", 150),
        ("Paris", "2026-02", 130),
        ("Paris", "2026-03", 140),
        ("Lyon", "2026-01", 100),
        ("Lyon", "2026-02", 110),
        ("Lyon", "2026-03", 100),
    ]
    deposer(lignes)
    sql = "SELECT mois_facture, sum(ca_facture) AS ca_facture FROM ventes GROUP BY mois_facture ORDER BY mois_facture"
    resultat = requetes.interroger(racine, id_projet, sql, "ca-mensuel", "CA mensuel")
    assert resultat.ok, resultat.texte
    publication = supports.composer(
        racine,
        id_projet,
        {
            "titre": "Bilan mensuel",
            "sections": [
                {
                    "titre": "Ventes",
                    "diapositives": [
                        {
                            "analyse": "ca-mensuel",
                            "titre": "Le chiffre mensuel",
                            "polarite": "HIGHER_IS_BETTER",
                        }
                    ],
                }
            ],
            "conclusion": ["Suivre le chiffre"],
        },
    )
    assert publication.ok, publication.texte
    # Spec 85 : le modèle ne nomme plus la composition ; l'aire est choisie par l'utilisateur.
    choisie = supports.changer_composition(
        racine, id_projet, "bilan-mensuel", "sections[0].diapositives[0].graphiques[0]", "aire"
    )
    automate = automatisations.creer(
        racine, id_projet, "bilan-mensuel", version=choisie["version"], titre="Bilan"
    )
    deposer([ligne for ligne in lignes if ligne[1] != "2026-02"])

    rejoue = automatisations.rejouer(racine, id_projet, automate["id"])

    assert rejoue["etat"] == "publie", rejoue
    message = rejoue.get("message", "")
    assert "COMPOSITION_IMPOSSIBLE" in message
    assert "sections[0].diapositives[0].graphiques[0]" in message
    assert "aire n'est pas possible pour cette analyse" in message
    assert "(possibles : courbe, barres, kpi_tendance, tableau)" in message
    assert "mois_facture" not in message and "ca_facture" not in message
    fiche = json.loads(
        (
            racine
            / "projets"
            / id_projet
            / "supports"
            / rejoue["fiche"]["support"]
            / f"v{rejoue['fiche']['version']}"
            / "fiche.json"
        ).read_text(encoding="utf-8")
    )
    texte_fiche = json.dumps(fiche, ensure_ascii=False)
    for interdit in ("COMPOSITION_IMPOSSIBLE", "n'est pas possible", "analyse dédiée"):
        assert interdit not in texte_fiche, interdit
        assert not [a for a in fiche["avertissements"] if interdit in a], interdit
