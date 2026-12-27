"""Spec 55 et 57 : `rendu.resoudre` (structure de `support.json`, sans E/S), `rendu.lisible` (données
prêtes à dessiner, masquées par le contrat du moment), `rendu.libelle`, et la lecture d'un support
publié (`supports.composer`, action `lire_support` du graphe `projet`). Ni modèle, ni réseau.

Formes que la spec ne fixe pas et que ces tests fixent :
- `tables` : `{id d'analyse: (colonnes, lignes)}`, cellules en chaînes comme le CSV figé ;
- `contrats` : `{table: contrat}` ; une colonne d'analyse reçoit le contrat de la colonne qui porte
  son nom, et l'unité de la métrique dont l'`id` est son nom ;
- avertissements : `avertissements` à la racine, liste de `{code, chemin du graphique}` ;
- ordre de fin : conclusion, intercalaire `annexes`, puis les annexes (chemin d'origine gardé) ;
- deux analyses : une `preuve` à deux `graphiques` ; `annexe` vaut `false` sans la demande ;
- `marque` du rendu : `nom`, `sombre`, `series` (= `marque.palette`) ;
- `cascade` : `encodage.valeurs` vaut `[contribution, valeur_a, valeur_b]` ; `contributions` garde
  `[contribution]` ; `realise_objectif` d'une seule ligne : `categories` vaut le libellé du réalisé ;
- `evolution_pct` et `atteinte_pct` en pour cent, l'évolution rapportée à la valeur absolue de la
  précédente ; un mot d'objectif se cherche parmi les mots du nom.
"""

import copy
import csv
import json
import re
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from constat import (
    config,
    contrats,
    decisions,
    decomposition,
    metriques,
    projets,
    rendu,
    requetes,
    supports,
)
from constat import marque as marque_mod
from constat.graphe_projet import build_graphe_projet
from constat.supports import DemandeSupport

Table = tuple[list[str], list[list[str]]]
SANS_MASQUE = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset(), choix={})
TITRE = "Les ventes progressent"
CHEMIN = "sections[0].diapositives[0].graphiques[0]"
FINE = chr(0x202F)


# --- Outils : résolution et lecture sans E/S --------------------------------------------------


def table(colonnes: list[str], *lignes: list[Any]) -> Table:
    """Une table d'analyse comme le CSV figé : cellules en chaînes, vide pour NULL."""
    return list(colonnes), [["" if c is None else str(c) for c in ligne] for ligne in lignes]


def tab(texte: str) -> Table:
    """`"ville ca / Paris 420 / Lyon 310"` : en-tête puis lignes séparées par `/`, cellules par
    des blancs, `_` pour une cellule vide."""
    entete, *lignes = (partie.split() for partie in texte.split("/"))
    return entete, [["" if c == "_" else c for c in ligne] for ligne in lignes]


def serie(nom: str, *periodes: Any) -> Table:
    """Une colonne `nom` de périodes et une mesure `ca`."""
    return table([nom, "ca"], *([p, 100 + k] for k, p in enumerate(periodes)))


def diapo(analyse: str | None = "a", **champs: Any) -> dict[str, Any]:
    return {"analyse": analyse, "titre": TITRE, "polarite": "HIGHER_IS_BETTER", **champs}


def demande(*diapositives: dict[str, Any], sections: list[dict] | None = None) -> DemandeSupport:
    if sections is None:
        sections = [{"titre": "Ventes", "diapositives": list(diapositives)}]
    return DemandeSupport.model_validate(
        {
            "titre": "Bilan commercial",
            "sous_titre": "Exercice en cours",
            "sections": sections,
            "conclusion": ["Renforcer le réseau."],
        }
    )


def resoudre(
    tables: dict[str, Table],
    dem: DemandeSupport | None = None,
    *,
    contrats: dict[str, dict] | None = None,
    metriques: list[dict] | None = None,
    regles: requetes.Masquage = SANS_MASQUE,
    marque: dict | None = None,
    compositions: dict[str, str] | None = None,
) -> dict[str, Any]:
    if dem is None:
        dem = demande(*(diapo(id_analyse) for id_analyse in tables))
    return rendu.resoudre(
        demande=dem,
        tables=tables,
        contrats=contrats or {},
        metriques=metriques or [],
        regles=regles,
        marque=marque,
        compositions=compositions,
    )


def preuves(resolu: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in resolu["diapositives"] if d["gabarit"] == "preuve"]


def graphiques(resolu: dict[str, Any]) -> list[dict[str, Any]]:
    return [g for d in preuves(resolu) for g in d["graphiques"]]


def resolu_de(
    t: Table,
    id_analyse: str = "a",
    *,
    titre: str = TITRE,
    composition: str | None = None,
    imposee: str | None = None,
    **options: Any,
) -> dict[str, Any]:
    """Le support d'une seule diapositive sur `t`, `composition` demandée par le modèle ou
    `imposee` par le rejeu ou l'utilisateur."""
    champs = {"composition": composition} if composition else {}
    dem = demande(diapo(id_analyse, titre=titre, **champs))
    compositions = {CHEMIN: imposee} if imposee else None
    return resoudre({id_analyse: t}, dem, compositions=compositions, **options)


def graphique(t: Table, id_analyse: str = "a", **options: Any) -> dict[str, Any]:
    return graphiques(resolu_de(t, id_analyse, **options))[0]


def candidates(t: Table, id_analyse: str = "a", **options: Any) -> list[str]:
    return graphique(t, id_analyse, **options)["candidates"]


def lu(
    t: Table,
    id_analyse: str = "a",
    *,
    lecture: requetes.Masquage = SANS_MASQUE,
    descriptions: dict[str, str] | None = None,
    contrats: dict | None = None,
    metriques: list | None = None,
    **options: Any,
) -> dict[str, Any]:
    """Le graphique tel que `lisible` le rend, sous le masquage `lecture`."""
    resolu = resolu_de(t, id_analyse, contrats=contrats, metriques=metriques, **options)
    support = rendu.lisible(
        resolu, {id_analyse: t}, contrats or {}, metriques or [], lecture, descriptions
    )
    return graphiques(support)[0]


def masque(*valeurs: str) -> requetes.Masquage:
    return requetes.Masquage(valeurs=frozenset(valeurs), verrouillees=frozenset(), choix={})


def contrat(*colonnes: dict[str, Any], cle: list[str] | None = None) -> dict[str, dict]:
    return {"ventes": {"table": "ventes", "colonnes": list(colonnes), "cle": cle or []}}


def colonne(nom: str, role: str = "mesure", unite: str = "", **champs: Any) -> dict[str, Any]:
    entree: dict[str, Any] = {"nom": nom, "role": role, "unite": unite, "sensible": False}
    if role == "mesure":
        entree.update({"agregation": "somme", "additivite": "additive", "non_additive_sur": ""})
    entree.update(champs)
    return entree


def unites(**par_nom: str) -> dict[str, dict]:
    """Un contrat de mesures additives, d'unité donnée (`""` : inconnue)."""
    return contrat(*(colonne(nom, unite=unite) for nom, unite in par_nom.items()))


def additivite(nom: str, valeur: str) -> dict[str, dict]:
    sur = "mois" if valeur == "semi_additive" else ""
    return contrat(colonne(nom, additivite=valeur, non_additive_sur=sur))


def role(nom: str, role_: str, cle: list[str] | None = None) -> dict[str, dict]:
    """Un contrat où `nom` a le rôle donné, à côté de la mesure `ca`."""
    return contrat(colonne(nom, role=role_), colonne("ca"), cle=cle)


def mois(debut_annee: int, debut_mois: int, n: int) -> list[str]:
    """`n` mois consécutifs à partir de `debut_annee-debut_mois`, au format `AAAA-MM`."""
    debut = debut_annee * 12 + debut_mois - 1
    return [f"{r // 12:04d}-{r % 12 + 1:02d}" for r in range(debut, debut + n)]


# --- Tables types -------------------------------------------------------------------------------

DECOMPOSITION_5 = table(
    ["ville", "valeur_a", "valeur_b", "contribution", "part_ecart_pct"],
    ["Lyon", 100, 130, 30, 75.0],
    ["Paris", 200, 210, 10, 25.0],
    ["Lille", 80, 80, 0, 0.0],
)
DECOMPOSITION_7 = table(
    [
        "ville",
        "valeur_a",
        "valeur_b",
        "contribution",
        "part_ecart_pct",
        "effet_niveau",
        "effet_structure",
    ],
    ["Lyon", 0.10, 0.12, 0.015, 75.0, 0.01, 0.005],
    ["Paris", 0.20, 0.21, 0.005, 25.0, 0.004, 0.001],
)
CHIFFRE_CLE = table(["perimetre", "ca"], ["France", 910])
RANGEE_KPI = table(["ca", "marge", "clients"], [910, 120, 45])
COURBE_SIMPLE = table(
    ["mois", "ca"], ["2026-01", 310], ["2026-02", 290], ["2026-03", 310], ["2026-04", 330]
)
COURBE_MULTIPLE = tab("mois ca objectif / 2026-01 310 300 / 2026-02 290 300 / 2026-03 310 320")
COURBE_PAR_SERIE = table(
    ["mois", "ville", "ca"],
    ["2026-01", "Paris", 150],
    ["2026-01", "Lyon", 100],
    ["2026-01", "Lille", 60],
    ["2026-02", "Paris", 130],
    ["2026-02", "Lyon", 110],
    ["2026-02", "Lille", 50],
)
BARRES = table(["ville", "ca"], ["Paris", 420], ["Lyon", 310], ["Lille", 180])
BARRES_GROUPEES = table(
    ["ville", "ca", "objectif"], ["Paris", 420, 400], ["Lyon", 310, 330], ["Lille", 180, 200]
)
DEUX_TEXTES = table(
    ["region", "canal", "ca"],
    ["Nord", "web", 120],
    ["Nord", "magasin", 200],
    ["Sud", "web", 90],
    ["Sud", "magasin", 150],
    ["Est", "web", 60],
    ["Est", "magasin", 80],
)
TOUT_TEXTE = tab("ville canal vendeur / Paris web Ana / Lyon magasin Bob")
SERIE_3 = table(["mois", "ca"], ["2026-01", 310], ["2026-02", 290], ["2026-03", 330])
SERIE_2 = table(["mois", "ca"], ["2026-01", 310], ["2026-02", 290])
# Le CA en milliers, le taux de marge en pour cent : rapport d'échelle supérieur à 10.
CA_ET_TAUX = table(["ville", "ca", "taux"], ["Paris", 4200, 12], ["Lyon", 3100, 15])
CA_ET_TAUX_MENSUEL = table(
    ["mois", "ca", "taux"], ["2026-01", 4200, 12], ["2026-02", 3100, 15], ["2026-03", 3900, 14]
)
REALISE = table(
    ["ville", "objectif_ca", "ca"], ["Paris", 400, 420], ["Lyon", 330, 310], ["Lille", 0, 180]
)
REGIONS = table(["region", "ca"], ["Nord", 420], ["Est", 310], ["Sud", 180])
MAGASINS = tab("magasin ca / 101 120 / 102 90 / 103 300")
CA_OBJECTIF = tab("ville ca objectif / Paris 420 400 / Lyon 310 330")
POURQUOI = "ville valeur_a valeur_b contribution part_ecart_pct"


def identifiants(nom: str) -> Table:
    return tab(f"{nom} ca / 69001 120 / 69002 90 / 75011 300")


def deux_mesures(colonnes: str) -> Table:
    """`"ville ca objectif"` : deux lignes, Paris 420 et 400, Lyon 310 et 330."""
    return tab(f"{colonnes} / Paris 420 400 / Lyon 310 330")


def villes(n: int, valeurs: int = 1) -> Table:
    # `objectif` ferait de ces tables des réalisés face à leur objectif : une mesure neutre.
    colonnes = ["ville", "ca", "marge"][: 1 + valeurs]
    return table(colonnes, *([f"Ville{i:02d}", *[100 + i] * valeurs] for i in range(n)))


def par_serie(n_series: int) -> Table:
    lignes = ([m, f"canal{s}", 100 + s] for m in ("2026-01", "2026-02") for s in range(n_series))
    return table(["mois", "canal", "ca"], *lignes)


def deux_textes(n_categories: int, n_series: int) -> Table:
    lignes = (
        [f"Region{c:02d}", f"canal{s}", 100 + s]
        for c in range(n_categories)
        for s in range(n_series)
    )
    return table(["region", "canal", "ca"], *lignes)


def nombres(n_lignes: int, n_nombres: int, premiere: str | None = None) -> Table:
    """`n_nombres` colonnes de mesures comparables, précédées d'une colonne `premiere`."""
    colonnes = ([premiere] if premiere else []) + [f"m{i}" for i in range(n_nombres)]
    lignes = []
    for r in range(n_lignes):
        tete = [f"2026-{r + 1:02d}" if premiere == "mois" else f"Ville{r}"] if premiere else []
        lignes.append([*tete, *(100 + r + i for i in range(n_nombres))])
    return table(colonnes, *lignes)


def avec_negatif(t: Table) -> Table:
    colonnes, lignes = t
    return colonnes, [*lignes[:-1], [*lignes[-1][:-1], "-5"]]


def objectifs(n: int) -> Table:
    return table(["ville", "ca", "objectif"], *([f"V{k}", 400, 420] for k in range(n)))


# --- Table des candidates ------------------------------------------------------------------------


def cas(id_: str, t: Table, attendues: str, **options: Any) -> Any:
    """Un cas de la table : `attendues` séparées par des blancs ; options de `resolu_de`, plus
    `analyse` (id), et l'encodage attendu : `cat`, `val` (séparées par des blancs), `serie`,
    `unites`."""
    return pytest.param(t, attendues.split(), options, id=id_)


def omise(*colonnes: str) -> dict[str, Any]:
    """Spec 86 : l'avertissement d'un graphique qui omet `colonnes` (ordre de l'analyse)."""
    return {"code": "MESURE_OMISE", "colonnes": list(colonnes)}


def ecarts(colonne_: str) -> dict[str, Any]:
    """Spec 86 : l'avertissement de barres à moins de 5 % d'écart sur `colonne_`."""
    return {"code": "ECARTS_INVISIBLES", "colonne": colonne_}


def _code(avertissement: dict[str, Any]) -> str:
    return str(avertissement.get("code"))


Q = "courbe barres aire kpi_tendance tableau"
SB = "courbe kpi_tendance tableau"
SB_AIRE = "courbe aire kpi_tendance tableau"
BC = "barres_courbe tableau"
BA = "barres barres_classees anneau tableau"
BG = "barres_groupees tableau"
RO = "realise_objectif barres_groupees tableau"
# Spec 77 : `pente` et `carte_chaleur` (deux périodes, deux dimensions) et `nuage` (un texte,
# deux mesures, cinq lignes) viennent après les candidates existantes, `tableau` compris.
CE = "courbe barres_empilees aire tableau pente carte_chaleur"
GE = "barres_groupees barres_empilees tableau carte_chaleur"
BG_CC = "barres_groupees tableau carte_chaleur"
BA_NU = "barres barres_classees anneau tableau nuage"
T_PC = "tableau pente carte_chaleur"
T_CC = "tableau carte_chaleur"
T_NU = "tableau nuage"
CASC = "cascade contributions tableau"
CONTRIB = "contributions tableau"
T = "tableau"
# Spec 76 : une analyse à plusieurs mesures dessine la première, tableau en dernier.
T_UNE_BARRES = BA
EN_CONTRIBUTIONS = {"imposee": "contributions", "cat": "ville", "val": "contribution"}


@pytest.mark.parametrize(
    ("t", "attendues", "options"),
    [
        # Un cas par rang. Bug attrapé : une règle mal ordonnée, une candidate oubliée ou
        # permutée, un défaut qui n'est pas la première ; série et catégorie inversées (rangs 7
        # et 10), valeurs triées ou réduites à la première ; une cascade sans ses deux totaux.
        cas(
            "rang2",
            DECOMPOSITION_5,
            CASC,
            analyse="pourquoi-ca-ville",
            cat="ville",
            val="contribution valeur_a valeur_b",
        ),
        cas("rang3", CHIFFRE_CLE, "chiffre_cle", analyse="ca-total", cat="perimetre", val="ca"),
        cas("rang4", RANGEE_KPI, "rangee_kpi tableau", cat=None, val="ca marge clients"),
        cas("rang5", COURBE_SIMPLE, Q, analyse="ca-mensuel", cat="mois", val="ca", serie=None),
        cas("rang6", COURBE_MULTIPLE, "courbe tableau", cat="mois", val="ca objectif"),
        cas("rang7", COURBE_PAR_SERIE, CE, cat="mois", val="ca", serie="ville"),
        cas("rang8", BARRES, BA, analyse="ca-par-ville", cat="ville", val="ca", serie=None),
        cas("rang9", BARRES_GROUPEES, RO, cat="ville", val="ca objectif"),
        cas("rang10", DEUX_TEXTES, GE, cat="region", val="ca", serie="canal"),
        cas("rang11", TOUT_TEXTE, T, analyse="vendeurs", cat=None, val="ville canal vendeur"),
        # Type d'une colonne. Bug attrapé : un identifiant numérique (nom, rôle, clé du contrat)
        # lu comme une mesure ; une forme de période non reconnue, ou jugée sur sa première
        # valeur ; le rôle `date` ignoré ; une colonne vide comptée comme un nombre par vacuité.
        cas("identifiant-prefixe-id", identifiants("id_magasin"), BA, cat="id_magasin"),
        cas("identifiant-prefixe-code", identifiants("code_region"), BA, cat="code_region"),
        cas("identifiant-suffixe-id", identifiants("magasin_id"), BA, cat="magasin_id"),
        cas("identifiant-nom-id", identifiants("id"), BA, cat="id", val="ca"),
        cas(
            "identifiant-role", MAGASINS, BA, contrats=role("magasin", "identifiant"), cat="magasin"
        ),
        cas("identifiant-cle", MAGASINS, BA, contrats=role("magasin", "dimension", ["magasin"])),
        cas("periode-AAAA-MM", serie("periode", "2026-01", "2026-02", "2026-03"), Q, cat="periode"),
        cas("periode-AAAA-MM-JJ", serie("periode", "2026-03-01", "2026-03-02", "2026-03-03"), Q),
        cas("periode-AAAA-Tn", serie("periode", "2025-T1", "2025-T2", "2025-T3"), Q),
        cas("periode-AAAA-Sn", serie("periode", "2025-S1", "2025-S2", "2026-S1"), Q),
        cas(
            "une-valeur-hors-periode",
            serie("periode", "2026-01", "2026-02", "Total"),
            BA,
            avertis=[ecarts("ca")],
        ),
        cas(
            "annees-role-date",
            serie("periode", 2023, 2024, 2025),
            Q,
            contrats=role("periode", "date"),
        ),
        cas("colonne-vide", tab("libelle ca / _ 910"), "chiffre_cle"),
        # Clés uniques. Bug attrapé : une requête non agrégée dessinée en graphique, dont le
        # pivot écraserait des lignes ; une modalité `autres` et la ligne de reste en deux barres.
        cas("cle-repetee-rang8", tab("ville ca / Paris 150 / Paris 130 / Lyon 100"), T),
        cas("cle-repetee-rang5", serie("mois", "2026-01", "2026-01", "2026-02"), T),
        cas(
            "cle-repetee-rang7-couple",
            tab(
                "mois ville ca / 2026-01 Paris 150 / 2026-01 Paris 130 / 2026-01 Lyon 100"
                " / 2026-02 Paris 140 / 2026-02 Lyon 110"
            ),
            T,
        ),
        cas(
            "cle-repetee-rang10-couple",
            tab("region canal ca / Nord web 120 / Nord web 200 / Sud web 90 / Sud magasin 150"),
            T,
        ),
        cas(
            "cle-repetee-decomposition-autres",
            tab(f"{POURQUOI} / Nord 10 20 10 50 / autres 5 9 4 20 / autres 3 9 6 30"),
            T,
            analyse="pourquoi-ca",
        ),
        # Date incomplète. Bug attrapé : la ligne sans date disparaît de la courbe.
        cas("date-vide-annees", serie("annee", "2022", "2023", ""), T),
        cas("date-vide-mois", serie("annee", "2026-01", "2026-02", ""), T),
        # Comparables. Bug attrapé : des euros et des kilos (ou une unité inconnue face à une
        # connue) sur un même axe ; une métrique ignorée ; un seuil d'échelle absent, inversé ou
        # signé ; une série nulle qui fait un rapport infini ; `barres_courbe` proposé à deux
        # mesures comparables, à trois mesures ou au-delà de sa borne.
        cas(
            "unites-differentes",
            deux_mesures("ville ca volume"),
            BC,
            contrats=unites(ca="€", volume="kg"),
        ),
        cas("une-seule-unite-connue", CA_OBJECTIF, BC, contrats=unites(ca="€", objectif="")),
        cas("meme-unite-au-contrat", CA_OBJECTIF, RO, contrats=unites(ca="€", objectif="€")),
        cas(
            "unite-d-une-metrique",
            tab("ville panier volume / Paris 42 40 / Lyon 31 33"),
            BC,
            contrats=unites(volume="kg"),
            metriques=[{"id": "panier", "libelle": "Panier", "unite": "€"}],
        ),
        cas(
            "unites-differentes-par-date",
            tab("mois ca volume / 2026-01 420 400 / 2026-02 310 330"),
            BC,
            contrats=unites(ca="€", volume="kg"),
            cat="mois",
        ),
        cas("rapport-10", tab("ville ca objectif / Paris 1000 100 / Lyon 500 40"), RO),
        cas("rapport-au-dela-de-10", tab("ville ca objectif / Paris 1000 99 / Lyon 500 40"), BC),
        cas("rapport-absolu", tab("ville ecart objectif / Paris -900 10 / Lyon 5 20"), BC),
        cas(
            "serie-entierement-nulle",
            tab("ville ca retours / Paris 420 0 / Lyon 310 0 / Lille 180 0"),
            BG,
            val="ca retours",
        ),
        cas("echelles-eloignees-par-date", CA_ET_TAUX_MENSUEL, BC, cat="mois"),
        cas(
            "trois-incomparables",
            tab("ville ca taux clients / Paris 4200 12 3 / Lyon 3100 15 2"),
            T_UNE_BARRES,  # spec 63 : le tableau par défaut, la première mesure en option
            avertis=[omise("taux", "clients")],
        ),
        cas(
            "incomparables-13-categories",
            table(["ville", "ca", "taux"], *([f"V{k}", 4000 + k, 12] for k in range(13))),
            BA_NU,
            avertis=[omise("taux"), ecarts("ca")],
        ),
        # Ordre de `barres_courbe`. Bug attrapé : la courbe (seconde valeur) donnée à la mesure
        # additive, ou l'ordre des colonnes changé sans indice.
        cas(
            "barres-courbe-additive-puis-pourcent",
            tab("ville ca marge / Paris 420 12 / Lyon 310 15"),
            BC,
            contrats=contrat(
                colonne("ca", unite="k€"), colonne("marge", unite="%", additivite="non_additive")
            ),
            val="ca marge",
            unites={"ca": "k€", "marge": "%"},
        ),
        cas(
            "barres-courbe-non-additive-en-premiere",
            tab("ville panier ca / Paris 42 4200 / Lyon 31 3100"),
            BC,
            contrats=contrat(colonne("panier", additivite="non_additive"), colonne("ca")),
            val="ca panier",
        ),
        cas(
            "barres-courbe-pourcent-en-premiere",
            tab("ville taux ca / Paris 12 4200 / Lyon 15 3100"),
            BC,
            metriques=[{"id": "taux", "unite": "%"}, {"id": "ca", "unite": "€"}],
            val="ca taux",
        ),
        cas(
            "barres-courbe-sans-indice",
            tab("ville clients ca / Paris 4 4200 / Lyon 3 3100"),
            BC,
            val="clients ca",
        ),
        # Empilement. Bug attrapé : un total faux (valeur négative), des taux ou des stocks
        # empilés ; ou toute mesure présente au contrat exclue de l'empilement.
        cas("empile-negative-rang10", avec_negatif(DEUX_TEXTES), BG_CC),
        cas(
            "empile-non-additive-rang7",
            COURBE_PAR_SERIE,
            "courbe tableau pente carte_chaleur",
            contrats=additivite("ca", "non_additive"),
        ),
        cas(
            "empile-semi-additive-rang10",
            DEUX_TEXTES,
            BG_CC,
            contrats=additivite("ca", "semi_additive"),
        ),
        cas("empile-additive-rang7", COURBE_PAR_SERIE, CE, contrats=additivite("ca", "additive")),
        # Points d'une série. Bug attrapé : `barres` au-delà de 12 points, `kpi_tendance` sous 3,
        # bornes décalées d'un ; les points comptés sur les lignes et non sur la série complétée
        # (mois, trimestres, années) ; une série complétée au-delà de 200 lignes dessinée.
        cas("points-12-mois", serie("mois", *mois(2025, 1, 12)), Q),
        cas("points-13-mois", serie("mois", *mois(2025, 1, 13)), SB_AIRE),
        cas("points-2", SERIE_2, "courbe barres aire tableau"),
        cas("points-3", SERIE_3, Q),
        cas(
            "points-kpi-tendance-apres-completion",
            serie("mois", "2026-01", "2026-03"),
            "courbe barres kpi_tendance tableau",
        ),
        cas("points-mois-13-apres-completion", serie("periode", "2025-01", "2026-01"), SB),
        cas(
            "points-trimestres-12",
            serie("periode", "2020-T1", "2022-T4"),
            "courbe barres kpi_tendance tableau",
        ),
        cas("points-trimestres-13", serie("periode", "2020-T1", "2023-T1"), SB),
        cas("points-annees-13-apres-completion", serie("annee", 2000, 2012), SB),
        cas("points-200-mois", serie("mois", "2010-01", "2026-08"), SB),
        cas("points-201-mois", serie("mois", "2010-01", "2026-09"), T),
        # Décomposition. Bug attrapé : le rang 4 (une ligne) testé avant elle ; le préfixe ou la
        # colonne `contribution` qui suffit seul ; une valeur vide sommée comme zéro ; le ratio
        # (effets) pris pour une cascade ; `contributions` qui hérite des colonnes de la cascade.
        cas(
            "decomposition-une-seule-modalite",
            table(DECOMPOSITION_5[0], DECOMPOSITION_5[1][0]),
            CASC,
            analyse="pourquoi-ca-ville",
        ),
        cas(
            "decomposition-sans-prefixe",
            tab("ville contribution / Paris 30 / Lyon 10"),
            BA,
            analyse="ecarts",
        ),
        cas("decomposition-sans-contribution", BARRES, BA, analyse="pourquoi-tout"),
        cas(
            "decomposition-valeur-vide",
            tab(f"{POURQUOI} / Lyon _ 130 30 75 / Paris 200 210 10 25"),
            CONTRIB,
            analyse="pourquoi-ca-ville",
        ),
        cas(
            "decomposition-5-colonnes-en-contributions",
            DECOMPOSITION_5,
            CASC,
            analyse="pourquoi-ca-ville",
            serie=None,
            **EN_CONTRIBUTIONS,
        ),
        cas(
            "decomposition-7-colonnes-en-contributions",
            DECOMPOSITION_7,
            CONTRIB,
            analyse="pourquoi-ca-ville",
            serie=None,
            **EN_CONTRIBUTIONS,
        ),
        # realise_objectif. Bug attrapé : deux objectifs ou aucun pris pour un réalisé face à son
        # objectif ; un mot cherché en sous-chaîne (`plancher`) ; `barres_groupees` proposé
        # au-delà de sa propre borne, ou `realise_objectif` au-delà de `MAX_CATEGORIES`.
        cas("deux-objectifs", deux_mesures("ville objectif budget"), BG),
        cas("aucun-objectif", deux_mesures("ville ca ca_n1"), BG),
        cas("objectif-en-mot-entier", deux_mesures("ville ca ca_plancher"), BG),
        cas("objectif-15-categories", objectifs(15), "realise_objectif tableau nuage"),
        cas("objectif-21-categories", objectifs(21), T_NU),
        # Bornes par défaut. Bug attrapé : une borne décalée d'un, ou celle d'une composition
        # appliquée à une autre ; cinq tuiles, six courbes ou cinq barres par groupe.
        cas("borne-rang8-20", villes(20), BA),
        cas("borne-rang8-21", villes(21), T),
        cas("borne-rang9-12", villes(12, valeurs=2), "barres_groupees tableau nuage"),
        cas("borne-rang9-13", villes(13, valeurs=2), BA_NU, avertis=[omise("marge")]),
        cas("borne-rang7-5-series", par_serie(5), CE),
        cas("borne-rang7-6-series", par_serie(6), T_PC),
        cas("borne-rang10-12-categories", deux_textes(12, 2), GE, avertis=[ecarts("ca")]),
        cas("borne-rang10-13-categories", deux_textes(13, 2), T_CC),
        cas("borne-rang10-5-series", deux_textes(3, 5), GE, avertis=[ecarts("ca")]),
        cas("borne-rang10-6-series", deux_textes(3, 6), T_CC),
        cas("borne-rang4-4-mesures", nombres(1, 4), "rangee_kpi tableau"),
        cas("borne-rang4-5-mesures", nombres(1, 5), T),
        cas("borne-rang6-5-mesures", nombres(3, 5, "mois"), "courbe aire tableau"),
        cas(
            "borne-rang6-6-mesures",
            nombres(3, 6, "mois"),
            Q,
            avertis=[omise("m1", "m2", "m3", "m4", "m5")],
        ),
        cas("borne-rang9-4-mesures", nombres(3, 4, "ville"), BG, avertis=[ecarts("m0")]),
        cas(
            "borne-rang9-5-mesures",
            nombres(3, 5, "ville"),
            T_UNE_BARRES,
            avertis=[omise("m1", "m2", "m3", "m4"), ecarts("m0")],
        ),
    ],
)
def test_la_table_des_candidates_suit_les_regles_de_la_spec(
    t: Table, attendues: list[str], options: dict[str, Any]
) -> None:
    options = dict(options)
    id_analyse = options.pop("analyse", "a")
    avertis = options.pop("avertis", [])
    encodage = {k: options.pop(c) for c, k in CLES_ENCODAGE.items() if c in options}
    resolu = resolu_de(t, id_analyse, **options)
    (g,) = graphiques(resolu)
    assert g["candidates"] == attendues
    assert g["analyse"] == id_analyse
    imposee = options.get("imposee")
    attendu = (imposee, "utilisateur") if imposee else (attendues[0], "regle")
    assert (g["composition"], g["choisie_par"]) == attendu
    # Spec 86 : une mesure omise (`MESURE_OMISE`) ou des barres à moins de 5 % d'écart
    # (`ECARTS_INVISIBLES`) sont nommées ; tout autre avertissement reste exclu.
    assert sorted(resolu["avertissements"], key=_code) == sorted(
        ({"chemin": g["chemin"], **a} for a in avertis), key=_code
    )
    for cle, valeur in encodage.items():
        assert g["encodage"][cle] == (valeur.split() if cle == "valeurs" else valeur), cle


CLES_ENCODAGE = {"cat": "categorie", "val": "valeurs", "serie": "serie", "unites": "unites"}


NOMS_D_ANNEE = (
    "annee an year exercice annee_commande year_start exercice_fiscal date_annee order_year"
)


@given(annees=st.lists(st.integers(1990, 2030), min_size=2, max_size=6, unique=True))
@example(annees=[2023, 2024, 2025])
@example(annees=[1950, 2010, 1999])
def test_des_entiers_d_annees_sont_une_date_seulement_quand_le_nom_le_confirme(
    annees: list[int],
) -> None:
    # Bug attrapé : une colonne d'années (nom simple, préfixé ou suffixé) lue comme une mesure ;
    # ou tout entier de 1900 à 2100 pris pour une année, sans confirmation (un montant).
    lignes = [[a, 100 + k] for k, a in enumerate(annees)]
    for nom in NOMS_D_ANNEE.split():
        g = graphique(table([nom, "ca"], *lignes))
        assert g["candidates"][0] == "courbe", nom
        assert g["encodage"]["categorie"] == nom
    montants = graphique(table(["ville", "montant"], *([f"V{k}", a] for k, a in enumerate(annees))))
    assert montants["candidates"] == BA.split()
    assert montants["encodage"]["valeurs"] == ["montant"]


def test_un_ecart_hors_tolerance_garde_contributions(monkeypatch: pytest.MonkeyPatch) -> None:
    # Somme des contributions : 41 pour un écart des totaux de 40 (1 sur 420, 0,24 %).
    t = tab(f"{POURQUOI} / Lyon 100 130 31 75 / Paris 200 210 10 25 / Lille 80 80 0 0")
    assert candidates(t, "pourquoi-ca-ville")[0] == "cascade"  # 0,24 % : dans les 0,5 %
    monkeypatch.setattr(config, "TOLERANCE_CASCADE", 0.001)  # lu à l'appel
    assert candidates(t, "pourquoi-ca-ville") == ["contributions", "tableau"]


def test_objectif_ca_a_cote_de_ca_donne_realise_objectif_qui_seul_encode_l_objectif() -> None:
    # Bug attrapé : réalisé et objectif inversés, ou `barres_groupees` choisie qui garde la clé
    # `objectif` de `realise_objectif`.
    g = graphique(REALISE)
    assert g["candidates"] == ["realise_objectif", "barres_groupees", "tableau"]
    assert g["composition"] == "realise_objectif"
    assert g["encodage"]["valeurs"] == ["ca", "objectif_ca"]
    assert g["encodage"]["objectif"] == "objectif_ca"
    assert g["encodage"]["categorie"] == "ville"
    groupees = graphique(REALISE, imposee="barres_groupees")
    assert groupees["composition"] == "barres_groupees"
    assert "objectif" not in groupees["encodage"]


def test_chaque_mot_d_objectif_est_reconnu_et_la_liste_est_lue_a_l_appel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Bug attrapé : un mot de `MOTS_OBJECTIF` oublié ou cherché en début de nom seulement ; la
    # liste copiée à l'import.
    for nom in ("cible", "budget_ca", "ca_prevu", "prevision", "plan", "target"):
        assert candidates(deux_mesures(f"ville ca {nom}"))[0] == "realise_objectif", nom
    quota = deux_mesures("ville ca quota_ca")
    assert candidates(quota)[0] == "barres_groupees"
    monkeypatch.setattr(config, "MOTS_OBJECTIF", ["quota"])
    assert candidates(quota)[0] == "realise_objectif"


def test_les_reglages_par_defaut_des_compositions() -> None:
    # Bug attrapé : borne écrite en dur dans `rendu.py`, ou valeur par défaut de la spec changée.
    assert vars(config).get("MAX_CATEGORIES") == 20
    assert vars(config).get("MAX_CATEGORIES_GROUPEES") == 12
    assert vars(config).get("MAX_SERIES") == 5
    assert config.TOLERANCE_CASCADE == 0.005
    assert config.MOTS_OBJECTIF == [
        "objectif",
        "cible",
        "budget",
        "prevu",
        "prevision",
        "plan",
        "target",
    ]


@pytest.mark.parametrize(
    ("nom", "dedans", "dehors", "attendues", "au_dela"),
    [
        pytest.param("MAX_CATEGORIES", villes(3), villes(4), BA, T, id="MAX_CATEGORIES"),
        # Spec 63 : au-delà de la borne des barres groupées, une seule mesure reste dessinable.
        pytest.param(
            "MAX_CATEGORIES_GROUPEES",
            villes(3, 2),
            villes(4, 2),
            BG,
            T_UNE_BARRES,
            id="MAX_CATEGORIES_GROUPEES",
        ),
        pytest.param("MAX_SERIES", par_serie(3), par_serie(4), CE, T_PC, id="MAX_SERIES"),
    ],
)
def test_une_borne_surchargee_dans_la_config_est_respectee(
    monkeypatch: pytest.MonkeyPatch,
    nom: str,
    dedans: Table,
    dehors: Table,
    attendues: str,
    au_dela: str,
) -> None:
    # Bug attrapé : réglage copié dans une constante du module à l'import.
    monkeypatch.setattr(config, nom, 3)
    assert candidates(dedans) == attendues.split()
    assert candidates(dehors) == au_dela.split()


# --- Intention du modèle et compositions imposées ------------------------------------------------


def test_une_composition_demandee_choisit_la_candidate_qu_elle_nomme() -> None:
    # Bug attrapé : la composition demandée ignorée, mal traduite (alias), choisie au nom de la
    # règle, ou un avertissement à tort.
    for composition, id_analyse, t, attendue in (
        ("chiffre_cle", "a", CHIFFRE_CLE, "chiffre_cle"),
        ("rangee_kpi", "a", RANGEE_KPI, "rangee_kpi"),
        ("kpi_tendance", "a", SERIE_3, "kpi_tendance"),
        ("barres", "a", COURBE_SIMPLE, "barres"),
        ("realise_objectif", "a", BARRES_GROUPEES, "realise_objectif"),
        ("barres_empilees", "a", COURBE_PAR_SERIE, "barres_empilees"),
        ("courbe", "a", COURBE_PAR_SERIE, "courbe"),
        ("cascade", "pourquoi-ca-ville", DECOMPOSITION_5, "cascade"),
        ("contributions", "pourquoi-taux-ville", DECOMPOSITION_7, "contributions"),
        ("tableau", "a", BARRES, "tableau"),
        ("camembert", "a", BARRES, "anneau"),
    ):
        resolu = resolu_de(t, id_analyse, composition=composition)
        (g,) = graphiques(resolu)
        assert (composition, g["composition"], g["choisie_par"]) == (
            composition,
            attendue,
            "modele",
        )
        assert resolu["avertissements"] == []
    t = tab("ville valeur_a valeur_b contribution / Lyon 100 130 60 / Paris 200 210 10")
    g = graphique(t, "pourquoi-x", composition="contributions")
    assert (g["composition"], g["candidates"]) == ("contributions", ["contributions", "tableau"])


def test_une_composition_demandee_sans_candidate_garde_le_defaut_et_avertit() -> None:
    # Bug attrapé : une composition demandée sans candidate qui force une composition inventée
    # ou passe sous silence.
    for composition, t, defaut in (
        ("anneau", COURBE_SIMPLE, "courbe"),
        ("barres_empilees", BARRES, "barres"),
        ("cascade", COURBE_SIMPLE, "courbe"),
    ):
        resolu = resolu_de(t, composition=composition)
        (g,) = graphiques(resolu)
        assert (g["composition"], g["choisie_par"]) == (defaut, "regle")
        avertissement = {"code": "COMPOSITION_IMPOSSIBLE", "chemin": g["chemin"]}
        assert resolu["avertissements"] == [avertissement]


def test_jev_a_une_phrase_fixe_pour_chaque_composition_nouvelle() -> None:
    for composition in (
        "kpi_tendance",
        "barres_courbe",
        "cascade",
        "realise_objectif",
        "anneau",
        "barres_classees",
        "aire",
    ):
        phrase = decisions.CRITERES_COMPOSITION[composition]
        assert isinstance(phrase, str) and phrase.strip()
    assert len(set(decisions.CRITERES_COMPOSITION.values())) == len(decisions.CRITERES_COMPOSITION)


def test_une_composition_imposee_n_est_respectee_que_sur_son_chemin_et_encore_candidate() -> None:
    # Bug attrapé : le rejeu ou l'édition perdent la composition d'origine ou son auteur ; une
    # composition appliquée à des données qui ne la permettent plus, à un autre graphique, ou un
    # chemin périmé qui fait échouer la résolution.
    for t, imposee in (
        (COURBE_SIMPLE, "barres"),
        (BARRES, "tableau"),
        (COURBE_PAR_SERIE, "barres_empilees"),
    ):
        g = graphique(t, imposee=imposee)
        assert (g["composition"], g["choisie_par"]) == (imposee, "utilisateur")
    g = graphique(BARRES, imposee="courbe")
    assert (g["composition"], g["candidates"]) == ("barres", BA.split())
    perime = {"sections[4].diapositives[0].graphiques[0]": "tableau"}
    assert graphiques(resoudre({"a": BARRES}, compositions=perime))[0]["composition"] == "barres"
    dem = demande(diapo(None, analyses=["a", "b"]))
    second = {"sections[0].diapositives[0].graphiques[1]": "barres"}
    resolu = resoudre({"a": COURBE_SIMPLE, "b": COURBE_SIMPLE}, dem, compositions=second)
    assert [g["composition"] for g in graphiques(resolu)] == ["courbe", "barres"]


# --- Encodage et mise en avant -------------------------------------------------------------------


def test_l_unite_d_une_valeur_vient_de_la_metrique_ou_du_contrat_et_vaut_null_sinon() -> None:
    # Bug attrapé : unité perdue ou mal attribuée, métriques ignorées, unité vide du contrat
    # prérempli (`""`) rendue au lieu de null.
    c = contrat(colonne("ville", role="dimension"), colonne("ca", unite="€"))
    # Spec 87 : l'encodage porte aussi le libellé de chaque colonne dessinée ; spec 86 : les
    # décimales de chaque mesure dessinée.
    attendu = {
        "categorie": "ville",
        "valeurs": ["ca"],
        "serie": None,
        "unites": {"ca": "€"},
        "libelles": {"ca": "CA"},
        "decimales": {"ca": 0},
    }
    assert graphique(BARRES, contrats=c)["encodage"] == attendu
    vide = contrat(colonne("ville", role="dimension"), colonne("ca", unite=""))
    assert graphique(BARRES, contrats=vide)["encodage"]["unites"] == {"ca": None}
    metrique = {"id": "panier_moyen", "libelle": "Panier moyen", "unite": "€"}
    g = graphique(tab("ville panier_moyen / Paris 42 / Lyon 31"), metriques=[metrique])
    assert g["encodage"]["unites"] == {"panier_moyen": "€"}
    g = graphique(BARRES_GROUPEES, contrats=unites(ca="k€", objectif="k€"))
    assert g["encodage"]["unites"] == {"ca": "k€", "objectif": "k€"}


def test_la_mise_en_avant_compare_les_formes_normalisees() -> None:
    # Bug attrapé : comparaison sensible aux accents, à la casse ou aux tirets ; ou modalité
    # rendue sous la forme du titre au lieu de celle des données.
    t = table(["ville", "ca"], ["Paris", 420], ["Saint-Étienne", 310], ["Lille", 180])
    g = graphique(t, titre="SAINT ETIENNE dépasse les attentes")
    assert g["mise_en_avant"] == "Saint-Étienne"


def test_seule_une_modalite_unique_de_la_categorie_citee_par_le_titre_est_mise_en_avant() -> None:
    # Bug attrapé : la première modalité citée mise en avant alors que le titre en cite deux ou
    # aucune ; la modalité cherchée dans toutes les colonnes de texte (ici la série).
    for titre in ("Paris et Lyon portent la croissance", "Le réseau progresse partout"):
        assert graphique(BARRES, titre=titre)["mise_en_avant"] is None, titre
    g = graphique(COURBE_PAR_SERIE, titre="Lyon accélère en février")
    assert g["encodage"]["categorie"] == "mois"
    assert g["mise_en_avant"] is None


def test_une_modalite_courte_doit_paraitre_a_l_identique_et_decoupee_comme_le_titre() -> None:
    # Bug attrapé : la région « Est » citée par le verbe « est » (comparaison sans la casse) ;
    # « R&D » découpé par les blancs et le titre par mots : jamais mise en avant.
    for titre, attendue in (
        ("Le Nord est en tête", "Nord"),
        ("Le Nord est en tête, l'Est suit", None),
        ("L'Est rattrape le Nord", None),
        ("L'Est rattrape son retard", "Est"),
        ("La région EST rattrape son retard", None),
    ):
        assert graphique(REGIONS, titre=titre)["mise_en_avant"] == attendue, titre
    t = tab("service cout / R&D 420 / RH 310 / Achats 180")
    assert graphique(t, titre="La R&D pèse le plus lourd")["mise_en_avant"] == "R&D"


def test_une_cellule_de_balise_ou_d_adresse_ne_produit_ni_balise_ni_lien() -> None:
    # Bug attrapé : une cellule recopiée dans la structure (balise exécutable une fois en HTML),
    # une adresse transformée en lien, ou une modalité mise en avant enrobée d'une balise.
    t = table(
        ["ville", "ca"],
        ["<img src=x onerror=alert(1)>", 420],
        ["http://piege.exemple/x", 310],
        ["Lille", 180],
    )
    texte = json.dumps(resoudre({"a": t}), ensure_ascii=False)
    for interdit in ("<img", "onerror", "http", "href"):
        assert interdit not in texte
    t = table(["site", "visites"], ["http://exemple.test", 420], ["Lille", 310], ["Lens", 180])
    resolu = resolu_de(t, titre="http://exemple.test domine les visites")
    assert graphiques(resolu)[0]["mise_en_avant"] == "http://exemple.test"
    texte = json.dumps(resolu, ensure_ascii=False)
    assert "<a" not in texte
    assert "href" not in texte


# --- Structure du support ------------------------------------------------------------------------

RE_CHEMIN = re.compile(
    r"couverture|sommaire|conclusion|annexes|sections\[\d+\](\.diapositives\[\d+\])?"
)


def test_deux_analyses_donnent_une_preuve_a_deux_graphiques_resolus_chacun_seul() -> None:
    # Bug attrapé : seule la première analyse dessinée, ou la composition de la première
    # appliquée à la seconde, ou deux graphiques au même chemin.
    dem = demande(diapo(None, analyses=["ca-par-ville", "ca-mensuel"]))
    resolu = resoudre({"ca-par-ville": BARRES, "ca-mensuel": COURBE_SIMPLE}, dem)
    (preuve,) = preuves(resolu)
    base = "sections[0].diapositives[0]"
    assert preuve["chemin"] == base
    assert [g["chemin"] for g in preuve["graphiques"]] == [
        f"{base}.graphiques[0]",
        f"{base}.graphiques[1]",
    ]
    assert [g["analyse"] for g in preuve["graphiques"]] == ["ca-par-ville", "ca-mensuel"]
    assert [g["composition"] for g in preuve["graphiques"]] == ["barres", "courbe"]


def test_une_seule_section_n_a_ni_sommaire_ni_intercalaire() -> None:
    # Bug attrapé : sommaire et intercalaire ajoutés pour une seule section.
    dem = demande(diapo("a"), diapo("b"))
    resolu = resoudre({"a": BARRES, "b": COURBE_SIMPLE}, dem)
    gabarits = [d["gabarit"] for d in resolu["diapositives"]]
    assert gabarits == ["couverture", "preuve", "preuve", "conclusion"]
    assert [d["chemin"] for d in resolu["diapositives"]] == [
        "couverture",
        "sections[0].diapositives[0]",
        "sections[0].diapositives[1]",
        "conclusion",
    ]


def test_deux_sections_ont_un_sommaire_et_un_intercalaire_chacune() -> None:
    # Bug attrapé : sommaire absent, intercalaire mal placé ou sans le titre de sa section.
    dem = demande(
        sections=[
            {"titre": "Réseau", "diapositives": [diapo("a")]},
            {"titre": "Saisonnalité", "diapositives": [diapo("b")]},
        ]
    )
    resolu = resoudre({"a": BARRES, "b": COURBE_SIMPLE}, dem)
    diapositives = resolu["diapositives"]
    assert [d["gabarit"] for d in diapositives] == (
        ["couverture", "sommaire", "intercalaire", "preuve", "intercalaire", "preuve", "conclusion"]
    )
    assert [d["chemin"] for d in diapositives] == [
        "couverture",
        "sommaire",
        "sections[0]",
        "sections[0].diapositives[0]",
        "sections[1]",
        "sections[1].diapositives[0]",
        "conclusion",
    ]
    assert diapositives[1]["sections"][:2] == ["Réseau", "Saisonnalité"]
    assert diapositives[2]["titre"] == "Réseau"
    assert diapositives[4]["titre"] == "Saisonnalité"


def test_les_annexes_vont_a_la_fin_apres_un_intercalaire_annexes() -> None:
    # Bug attrapé : une annexe laissée à sa place dans la section, ou sans intercalaire.
    dem = demande(diapo("a", annexe=True), diapo("b"))
    resolu = resoudre({"a": BARRES, "b": COURBE_SIMPLE}, dem)
    diapositives = resolu["diapositives"]
    assert [d["gabarit"] for d in diapositives] == (
        ["couverture", "preuve", "conclusion", "intercalaire", "preuve"]
    )
    assert diapositives[1]["chemin"] == "sections[0].diapositives[1]"
    assert diapositives[3]["chemin"] == "annexes"
    assert diapositives[3]["titre"] == "Annexes"
    assert diapositives[4]["chemin"] == "sections[0].diapositives[0]"
    assert diapositives[4]["annexe"] is True


def test_la_racine_porte_format_titres_conclusion_et_la_palette_de_la_marque() -> None:
    # Bug attrapé : actions de la conclusion perdues, titre absent, format oublié ; séries du
    # support calculées à part de `marque.palette` (deux palettes).
    couleurs = {"primary": "#2D2D2D", "text": "#1A1A1A", "background": "#FFFFFF"}
    marque = {"name": "Acme", "isDark": False, "colors": couleurs}
    resolu = resoudre({"a": BARRES}, marque=marque)
    assert (resolu["format"], resolu["titre"]) == (1, "Bilan commercial")
    assert resolu["sous_titre"] == "Exercice en cours"
    conclusion = resolu["diapositives"][-1]
    assert conclusion["gabarit"] == "conclusion"
    assert conclusion["actions"] == ["Renforcer le réseau."]
    assert (resolu["marque"]["nom"], resolu["marque"]["sombre"]) == ("Acme", False)
    assert resolu["marque"]["series"] == marque_mod.palette(marque)


def test_une_preuve_porte_les_champs_de_sa_diapositive() -> None:
    # Bug attrapé : polarité, mesure ou drapeau `cle` perdus en route (l'interface en tire la
    # couleur de sens d'une contribution).
    dem = demande(
        diapo(
            "a",
            titre="Lyon tire la croissance",
            sous_titre="CA en k€, 2026",
            commentaire="Hausse portée par le web.",
            cle=True,
            polarite="LOWER_IS_BETTER",
            mesure="CA",
        )
    )
    (preuve,) = preuves(resoudre({"a": BARRES}, dem))
    assert preuve["titre"] == "Lyon tire la croissance"
    assert preuve["sous_titre"] == "CA en k€, 2026"
    assert preuve["commentaire"] == "Hausse portée par le web."
    assert preuve["cle"] is True
    assert preuve["annexe"] is False
    assert preuve["polarite"] == "LOWER_IS_BETTER"
    assert preuve["mesure"] == "CA"


def test_chaque_chemin_est_unique_et_de_la_forme_de_la_spec() -> None:
    # Bug attrapé : deux diapositives au même chemin (l'édition et la comparaison de versions
    # visent alors la mauvaise), ou un chemin de graphique qui ne prolonge pas sa diapositive.
    dem = demande(
        sections=[
            {"titre": "Réseau", "diapositives": [diapo("a"), diapo("b", annexe=True)]},
            {
                "titre": "Saisonnalité",
                "diapositives": [diapo(None, analyses=["a", "c"]), diapo("c")],
            },
        ]
    )
    resolu = resoudre({"a": BARRES, "b": DEUX_TEXTES, "c": COURBE_SIMPLE}, dem)
    chemins = [d["chemin"] for d in resolu["diapositives"]]
    assert len(chemins) == len(set(chemins))
    assert all(RE_CHEMIN.fullmatch(c) for c in chemins), chemins
    tous = [g["chemin"] for g in graphiques(resolu)]
    assert len(tous) == len(set(tous))
    for preuve in preuves(resolu):
        for i, g in enumerate(preuve["graphiques"]):
            assert g["chemin"] == f"{preuve['chemin']}.graphiques[{i}]"


# --- Aucune valeur de cellule dans support.json, masquage ----------------------------------------


def test_le_rendu_ne_contient_aucune_valeur_de_cellule() -> None:
    # Bug attrapé : `support.json` qui embarque les lignes (ou une modalité, un total, un
    # libellé de tuile) : elles échapperaient au masquage du contrat du moment.
    tables = {
        "ca-par-ville": table(
            ["ville", "ca"], ["Zorglubville", 987654.321], ["Qwxtown", 123457.89]
        ),
        "ca-mensuel": table(["mois", "ca"], ["2026-01", 555111.7], ["2026-02", 444222.3]),
        "indicateurs": table(["ca", "marge", "clients"], [777333.1, 66111.9, 4242]),
        "ca-total": table(["perimetre", "ca"], ["Plxgrandpays", 999888.7]),
        "pourquoi-ca-ville": table(
            ["ville", "valeur_a", "valeur_b", "contribution", "part_ecart_pct"],
            ["Vxqborough", 31337.1, 31338.2, 1.1, 73.31],
        ),
        "detail": table(["ville", "canal", "vendeur"], ["Zorglubville", "Kwyjibo", "Snarfleur"]),
    }
    resolu = resoudre(tables)
    # `marque` est retirée : ses couleurs (`#424242`…) contiendraient des sentinelles numériques.
    texte = json.dumps({k: v for k, v in resolu.items() if k != "marque"}, ensure_ascii=False)
    for valeur in [
        "Zorglubville",
        "Qwxtown",
        "Plxgrandpays",
        "Vxqborough",
        "Kwyjibo",
        "Snarfleur",
        "987654",
        "123457",
        "555111",
        "444222",
        "777333",
        "66111",
        "4242",
        "999888",
        "31337",
        "73.31",
    ]:
        assert valeur not in texte, valeur
    assert all(g["mise_en_avant"] is None for g in graphiques(resolu))


# Les quatre compositions de la spec 57 : (id, table, composition, une valeur qu'elle encode).
NOUVELLES = [
    ("a", SERIE_3, "kpi_tendance", "2026-02"),
    ("a", CA_ET_TAUX, "barres_courbe", "Lyon"),
    ("pourquoi-ca-ville", DECOMPOSITION_5, "cascade", "Lille"),
    ("a", REALISE, "realise_objectif", "Lyon"),
]
IDS = ["kpi_tendance", "barres_courbe", "cascade", "realise_objectif"]


def test_support_json_ne_porte_aucune_valeur_de_cellule_des_compositions_nouvelles() -> None:
    for id_analyse, t, composition, _ in NOUVELLES:
        resolu = resolu_de(t, id_analyse, imposee=composition)
        assert graphiques(resolu)[0]["composition"] == composition
        # Spec 86 : `decimales` (des entiers de 0 à 3) n'est pas une cellule ; retiré avant la
        # recherche, sinon la cellule « 0 » se confond avec « "ca": 0 ».
        for g in graphiques(resolu):
            g["encodage"].pop("decimales", None)
        texte = json.dumps(resolu, ensure_ascii=False)
        for cellule in (c for ligne in t[1] for c in ligne):
            assert f'"{cellule}"' not in texte, (composition, cellule)
            assert f": {cellule}," not in texte, (composition, cellule)


@pytest.mark.parametrize(("id_analyse", "t", "composition", "valeur"), NOUVELLES, ids=IDS)
def test_une_colonne_masquee_a_la_composition_donne_un_tableau(
    id_analyse: str, t: Table, composition: str, valeur: str
) -> None:
    imposee = composition if composition == "kpi_tendance" else None
    assert composition in candidates(t, id_analyse, imposee=imposee)
    g = graphique(t, id_analyse, regles=masque(valeur), imposee=composition)
    assert (g["composition"], g["candidates"]) == ("tableau", ["tableau"])


@pytest.mark.parametrize(("id_analyse", "t", "composition", "valeur"), NOUVELLES[:2], ids=IDS[:2])
def test_une_analyse_verrouillee_donne_un_tableau(
    id_analyse: str, t: Table, composition: str, valeur: str
) -> None:
    verrou = requetes.Masquage(valeurs=frozenset(), verrouillees=frozenset({id_analyse}), choix={})
    g = graphique(t, id_analyse, regles=verrou, imposee=composition)
    assert g["composition"] == "tableau"


@pytest.mark.parametrize(("id_analyse", "t", "composition", "valeur"), NOUVELLES, ids=IDS)
def test_une_colonne_masquee_a_la_lecture_donne_un_tableau(
    id_analyse: str, t: Table, composition: str, valeur: str
) -> None:
    g = lu(t, id_analyse, lecture=masque(valeur), imposee=composition)
    assert g["composition"] == "tableau"
    assert set(g["donnees"]) == {"colonnes", "lignes", "restantes"}
    assert valeur not in json.dumps(g["donnees"])


def test_une_valeur_de_depart_masquee_a_la_lecture_passe_la_cascade_en_tableau() -> None:
    # Bug attrapé : seule `contribution` encodée, un `valeur_a` devenu sensible nourrit le départ.
    g = lu(DECOMPOSITION_5, "pourquoi-ca-ville", lecture=masque("200"))
    assert g["composition"] == "tableau"


def test_un_objectif_masque_a_la_lecture_passe_realise_objectif_en_tableau() -> None:
    g = lu(REALISE, lecture=masque("330"))
    assert g["composition"] == "tableau"


# --- Lecture : données des compositions ----------------------------------------------------------


def test_les_donnees_de_kpi_tendance_donnent_la_derniere_valeur_la_precedente_et_l_ecart() -> None:
    # Mars manque (ajouté à valeur nulle) : la précédente d'avril est février.
    t = table(["mois", "chiffre_affaires"], ["2026-04", 100], ["2026-01", 90], ["2026-02", 80])
    g = lu(t, composition="kpi_tendance")
    assert g["composition"] == "kpi_tendance"
    assert g["donnees"] == {
        "libelle": "Chiffre affaires",
        "periode": "2026-04",
        "valeur": 100,
        "precedente": 80,
        "ecart": 20,
        "evolution_pct": 25,
        "categories": ["2026-01", "2026-02", "2026-03", "2026-04"],
        "valeurs": [90, 80, None, 100],
    }
    # Bug attrapé : la dernière période (vide) prise pour la valeur à mettre en avant.
    t = tab("mois ca / 2026-01 90 / 2026-02 120 / 2026-03 _")
    d = lu(t, composition="kpi_tendance")["donnees"]
    assert (d["periode"], d["valeur"], d["precedente"]) == ("2026-02", 120, 90)


def test_l_evolution_se_rapporte_a_la_valeur_absolue_de_la_precedente_et_nulle_si_elle_vaut_0():
    # Bug attrapé : division par zéro, une précédente à 0 sautée comme absente, ou une évolution
    # rapportée à une précédente négative (signe inversé).
    t = tab("mois ca / 2026-01 50 / 2026-02 0 / 2026-03 40")
    d = lu(t, composition="kpi_tendance")["donnees"]
    assert (d["valeur"], d["precedente"], d["ecart"], d["evolution_pct"]) == (40, 0, 40, None)
    t = tab("mois resultat / 2026-01 5 / 2026-02 -100 / 2026-03 -50")
    d = lu(t, composition="kpi_tendance")["donnees"]
    assert (d["ecart"], d["evolution_pct"]) == (50, 50)


def test_le_libelle_de_kpi_tendance_vient_de_la_metrique() -> None:
    metrique = {"id": "ca", "libelle": "Chiffre d'affaires", "unite": "k€"}
    g = lu(SERIE_3, metriques=[metrique], composition="kpi_tendance")
    assert g["donnees"]["libelle"] == "Chiffre d'affaires"


def test_les_series_de_barres_courbe_suivent_l_ordre_de_l_encodage_et_les_periodes() -> None:
    # Bug attrapé : séries dans l'ordre des colonnes au lieu de celui de l'encodage ; mois
    # manquant sauté.
    t = tab("ville taux ca / Paris 12 4200 / Lyon 15 3100")
    c = contrat(colonne("taux", unite="%", additivite="non_additive"), colonne("ca", unite="€"))
    g = lu(t, contrats=c)
    assert g["composition"] == "barres_courbe"
    assert g["donnees"] == {
        "categories": ["Paris", "Lyon"],
        # Spec 87 : le libellé tiré du nom écrit le sigle en capitales (« CA »).
        "series": [{"nom": "CA", "valeurs": [4200, 3100]}, {"nom": "Taux", "valeurs": [12, 15]}],
    }
    d = lu(tab("mois ca taux / 2026-03 3900 14 / 2026-01 4200 12"))["donnees"]
    assert d["categories"] == ["2026-01", "2026-02", "2026-03"]
    assert d["series"][0]["valeurs"] == [4200, None, 3900]


def test_les_donnees_de_cascade_vont_du_depart_a_l_arrivee_par_les_contributions() -> None:
    description = "Décomposition de Chiffre et marge entre 2026-02 et 2026-03, par ville."
    g = lu(DECOMPOSITION_5, "pourquoi-ca-ville", descriptions={"pourquoi-ca-ville": description})
    assert g["composition"] == "cascade"
    d = g["donnees"]
    assert d == {
        "depart": {"libelle": "2026-02", "valeur": 380},
        "etapes": [
            {"categorie": "Lyon", "valeur": 30},
            {"categorie": "Paris", "valeur": 10},
            {"categorie": "Lille", "valeur": 0},
        ],
        "arrivee": {"libelle": "2026-03", "valeur": 420},
    }
    assert d["depart"]["valeur"] + sum(e["valeur"] for e in d["etapes"]) == d["arrivee"]["valeur"]
    # Bug attrapé : des totaux à artefact de virgule flottante (0,1 + 0,2).
    t = tab(f"{POURQUOI} / Lyon 0.1 0.3 0.2 50 / Paris 0.2 0.4 0.2 50")
    d = lu(t, "pourquoi-x")["donnees"]
    assert (d["depart"]["valeur"], d["arrivee"]["valeur"]) == (0.3, 0.7)


def test_les_libelles_de_cascade_sont_les_periodes_de_la_description_sinon_depart_et_arrivee():
    # Bug attrapé : une période en intervalle mal lue, ou une description sans périodes qui
    # donne des libellés vides.
    description = "Décomposition de CA entre 2025-01..2025-06 et 2026-01..2026-06, par ville."
    d = lu(DECOMPOSITION_5, "pourquoi-x", descriptions={"pourquoi-x": description})["donnees"]
    libelles = (d["depart"]["libelle"], d["arrivee"]["libelle"])
    assert libelles == ("2025-01..2025-06", "2026-01..2026-06")
    for descriptions in (None, {"pourquoi-x": "Écart du CA par ville."}):
        d = lu(DECOMPOSITION_5, "pourquoi-x", descriptions=descriptions)["donnees"]
        assert (d["depart"]["libelle"], d["arrivee"]["libelle"]) == ("Départ", "Arrivée")


def test_les_donnees_de_realise_objectif_portent_le_taux_d_atteinte() -> None:
    # Bug attrapé : division par un objectif nul ou vide, réalisé et objectif inversés, une
    # seule ligne sans catégorie lisible.
    assert lu(REALISE)["donnees"] == {
        "categories": ["Paris", "Lyon", "Lille"],
        "realise": [420, 310, 180],
        "objectif": [400, 330, 0],
        "atteinte_pct": [105, pytest.approx(93.9393939), None],
    }
    d = lu(tab("ville ca budget / Paris 420 _ / Lyon 310 300"))["donnees"]
    assert d["atteinte_pct"][0] is None
    assert d["objectif"] == [None, 300]
    g = lu(tab("ca objectif / 420 400"))
    assert g["candidates"] == ["realise_objectif", "tableau"]
    assert g["donnees"] == {
        "categories": ["CA"],  # spec 87 : sigle en capitales
        "realise": [420],
        "objectif": [400],
        "atteinte_pct": [105],
    }


def _lu_seul(resolu: dict[str, Any], t: Table) -> dict[str, Any]:
    support = rendu.lisible(resolu, {"a": t}, {}, [], SANS_MASQUE)
    return next(d["graphiques"][0] for d in support["diapositives"] if d["gabarit"] == "preuve")


def test_a_la_lecture_une_date_vide_rend_le_graphique_en_tableau() -> None:
    complet = table(["mois", "ca"], ["2026-01", 10], ["2026-02", 12], ["2026-03", 9])
    resolu = resoudre({"a": complet})
    assert graphique(complet)["composition"] == "courbe"
    troue = table(["mois", "ca"], ["2026-01", 10], ["", 12], ["2026-03", 9])
    g = _lu_seul(resolu, troue)
    assert g["composition"] == "tableau"
    assert "colonnes" in g["donnees"]


def test_les_petites_valeurs_gardent_deux_chiffres_significatifs_dans_un_tableau() -> None:
    # Bug attrapé : 0.0035 affiché « 0 ».
    valeurs = [0.0035, 0.118, 0.5, 0, 0.2431, -0.0035, 12.5, 1234.5678]
    t = table(["ville", "taux"], *([f"v{k}", v] for k, v in enumerate(valeurs)))
    resolu = resoudre({"a": t}, compositions={CHEMIN: "tableau"})
    g = _lu_seul(resolu, t)
    assert [ligne[1] for ligne in g["donnees"]["lignes"]] == [
        "0,0035",
        "0,12",
        "0,5",
        "0",
        "0,24",
        "-0,0035",
        "12,5",
        f"1{FINE}234,57",
    ]


def test_un_tableau_est_coupe_a_douze_lignes_par_defaut() -> None:
    # Bug attrapé : python rend 30 lignes et le web recoupe.
    t = table(["ville", "taux"], *([f"v{k}", k] for k in range(20)))
    resolu = resoudre({"a": t}, compositions={CHEMIN: "tableau"})
    g = _lu_seul(resolu, t)
    assert len(g["donnees"]["lignes"]) == 12
    assert g["donnees"]["restantes"] == 8


def _contrat_libelle(libelle: str, origine: str | None) -> dict[str, Any]:
    entree: dict[str, Any] = {"nom": "ca", "libelle": libelle}
    if origine is not None:
        entree["origines"] = {"libelle": origine}
    return {"ventes": {"colonnes": [entree]}}


def test_le_libelle_vient_de_la_metrique_puis_du_contrat_saisi_puis_du_nom_lisible() -> None:
    # Bug attrapé : toutes les séries « Montant » (libellé prérempli par une règle) ; le libellé
    # saisi, importé ou d'un contrat d'avant le suivi perdu ; la règle du contrat avant la métrique.
    # Spec 87 : le nom lisible écrit les sigles en capitales (« CA »).
    assert rendu.libelle("ca", _contrat_libelle("Montant", "regle"), []) == "CA"
    assert rendu.libelle("taux_de_marge", {}, []) == "Taux de marge"
    saisi = _contrat_libelle("Chiffre d'affaires", "utilisateur")
    assert rendu.libelle("ca", saisi, []) == "Chiffre d'affaires"
    assert rendu.libelle("ca", _contrat_libelle("Montant", "import"), []) == "Montant"
    assert rendu.libelle("ca", _contrat_libelle("Montant", None), []) == "CA"
    ancien = _contrat_libelle("Chiffre d'affaires", None)
    assert rendu.libelle("ca", ancien, []) == "Chiffre d'affaires"
    metrique = [{"id": "ca", "libelle": "CA net"}]
    assert rendu.libelle("ca", saisi, metrique) == "CA net"
    assert rendu.libelle("ca", _contrat_libelle("Montant", "regle"), metrique) == "CA net"


# --- Lecture d'un support publié -----------------------------------------------------------------


class Projet:
    """Un projet construit par l'interface publique dans `racine`, une source par argument."""

    def __init__(self, racine: Path, **sources: bytes) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        self.support = ""
        for table_, contenu_ in sources.items():
            projets.ajouter_source(racine, self.id, f"{table_}.csv", contenu_)

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def interroger(self, id_analyse: str, sql: str, description: str = "Analyse") -> None:
        resultat = requetes.interroger(self.racine, self.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte

    def composer(self, demande_: dict[str, Any]) -> None:
        resultat = supports.composer(self.racine, self.id, copy.deepcopy(demande_))
        assert resultat.ok, resultat.texte
        assert resultat.fiche is not None
        self.support = resultat.fiche["support"]

    def version(self, numero: int = 1) -> Path:
        return self.dossier / "supports" / self.support / f"v{numero}"

    def graphe(self, **entree: Any) -> dict[str, Any]:
        return build_graphe_projet(self.racine).invoke({"projet": self.id, **entree})

    def lire(self, numero: int = 1) -> dict[str, Any]:
        sortie = self.graphe(action="lire_support", support=self.support, version=numero)
        assert sortie["ok"], sortie["erreur"]
        return sortie["resultat"]

    def sensible(self, table_: str, *noms: str) -> None:
        contrat_ = contrats.lire_contrat(self.racine, self.id, table_)
        for entree in contrat_["colonnes"]:
            entree["sensible"] = entree["nom"] in noms
        contrats.definir_contrat(self.racine, self.id, table_, contrat_)

    def libelles(self, **par_nom: str) -> None:
        """Les libellés du contrat de `ventes` (vides par défaut : le prérempli dit le type)."""
        contrat_ = contrats.lire_contrat(self.racine, self.id, "ventes")
        for entree in contrat_["colonnes"]:
            entree["libelle"] = par_nom.get(entree["nom"], "")
        contrats.definir_contrat(self.racine, self.id, "ventes", contrat_)


def csv_de(entete: tuple[str, ...], lignes: list[tuple[Any, ...]]) -> bytes:
    sortie = [",".join(entete), *(",".join(str(v) for v in ligne) for ligne in lignes)]
    return ("\n".join(sortie) + "\n").encode("utf-8")


VENTES_PAR_VILLE = {"Paris": (150, 130, 140), "Lyon": (100, 110, 100), "Lille": (60, 50, 70)}


def csv_ventes(*mois_: str) -> bytes:
    """`ville,mois,ca` : les ventes de chaque ville aux premiers mois donnés, ville par ville."""
    lignes = [
        (v, m, c)
        for v, ventes in VENTES_PAR_VILLE.items()
        for m, c in zip(mois_, ventes[: len(mois_)], strict=True)
    ]
    return csv_de(("ville", "mois", "ca"), lignes)


def contenu(titre: str, *diapositives: dict, conclusion: str = "Renforcer Lille", **champs: Any):
    """Le contenu d'une demande de support d'une section, polarité `HIGHER_IS_BETTER`."""
    section = champs.pop("section", "Ventes")
    liste = [{"polarite": "HIGHER_IS_BETTER", **d} for d in diapositives]
    return {
        "titre": titre,
        **champs,
        "sections": [{"titre": section, "diapositives": liste}],
        "conclusion": [conclusion],
    }


def graphiques_lus(support: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {g["chemin"]: g for g in graphiques(support)}


def chemin_de(diapositive: int) -> str:
    return f"sections[0].diapositives[{diapositive}].graphiques[0]"


SQL_VILLES = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
# Mois dans l'ordre du CA, mars absent : le tri et la période manquante sont faits à la lecture.
SQL_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY ca"
SQL_DETAIL = "SELECT ville, mois, ca FROM ventes ORDER BY ville, mois"
PARIS_MENE = {
    "analyse": "ventes-par-ville",
    "titre": "Paris mène les ventes",
    "sous_titre": "CA en k€",
    "commentaire": "Paris fait 420, loin devant Lille.",
}
CA_AVRIL = {
    "analyse": "ca-mensuel",
    "titre": "Le CA progresse en avril",
    "sous_titre": "CA mensuel en k€",
}
DEMANDE = contenu("Bilan des ventes", PARIS_MENE, CA_AVRIL, sous_titre="Premier trimestre 2026")


@pytest.fixture
def p(tmp_path: Path) -> Projet:
    """Ventes de janvier, février et avril, libellés vides ; `ventes-par-ville`, `ca-mensuel`."""
    projet_ = Projet(tmp_path / "donnees", ventes=csv_ventes("2026-01", "2026-02", "2026-04"))
    projet_.libelles()
    projet_.interroger("ventes-par-ville", SQL_VILLES)
    projet_.interroger("ca-mensuel", SQL_MOIS)
    return projet_


def test_la_lecture_rend_les_donnees_de_chaque_composition_avec_des_libelles_lisibles(p) -> None:
    # Bug attrapé : la série porte le nom de colonne brut malgré le libellé du contrat ; l'ordre
    # de la requête gardé pour des dates, ou mars sauté ; un pivot qui mêle les modalités ; des
    # tuiles sans libellé ni valeur ; un logo inventé quand la marque n'en a pas.
    p.libelles(ca="Chiffre d'affaires")
    p.interroger("detail", SQL_DETAIL)
    p.interroger("total", "SELECT sum(ca) AS ca FROM ventes")
    p.interroger("kpi", "SELECT sum(ca) AS ca, count(*) AS lignes FROM ventes")
    pivot = {**PARIS_MENE, "analyse": "detail", "commentaire": "Paris fait 150 en janvier."}
    total = {"analyse": "total", "titre": "Le CA atteint 910"}
    kpi = {"analyse": "kpi", "titre": "Le CA atteint 910 en 9 lignes"}
    p.composer(contenu("Bilan des ventes", PARIS_MENE, CA_AVRIL, pivot, total, kpi))
    lu_ = p.lire()
    assert lu_["logo"] is None
    barres, courbe, par_ville, cle, rangee = graphiques(lu_["support"])
    ca = "Chiffre d'affaires"
    assert (barres["composition"], barres["mise_en_avant"]) == ("barres", "Paris")
    assert barres["donnees"] == {
        "categories": ["Paris", "Lyon", "Lille"],
        "series": [{"nom": ca, "valeurs": [420, 310, 180]}],
    }
    mois_lus = ["2026-01", "2026-02", "2026-03", "2026-04"]
    assert courbe["composition"] == "courbe"
    assert courbe["donnees"] == {
        "categories": mois_lus,
        "series": [{"nom": ca, "valeurs": [310, 290, None, 310]}],
    }
    assert (par_ville["composition"], par_ville["encodage"]["serie"]) == ("courbe", "ville")
    assert par_ville["donnees"] == {
        "categories": mois_lus,
        "series": [
            {"nom": "Lille", "valeurs": [60, 50, None, 70]},
            {"nom": "Lyon", "valeurs": [100, 110, None, 100]},
            {"nom": "Paris", "valeurs": [150, 130, None, 140]},
        ],
    }
    assert cle["composition"] == "chiffre_cle"
    assert cle["donnees"] == {"libelle": ca, "valeur": 910}
    assert rangee["composition"] == "rangee_kpi"
    assert rangee["donnees"] == [{"libelle": ca, "valeur": 910}, {"libelle": "Lignes", "valeur": 9}]


SQL_CHIFFRES = (
    "SELECT * FROM (VALUES ('Paris', 1234567, 2184300, 0.2431, 12.5, '2026-01'),"
    " ('Lyon', 7654321, 98, 0.5, 3.0, '2026-02')) AS t(ville, id_client, ca, taux, note, mois)"
)
TABLEAU_DETAIL = {"analyse": "detail", "commentaire": "Paris fait 150."}


def test_un_tableau_lu_est_coupe_formate_en_francais_et_distingue_deux_libelles_egaux(
    p, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : un tableau de plus de `MAX_LIGNES_TABLEAU_SUPPORT` lignes part entier ;
    # « 2184300 » et « 0.2431 » affichés tels quels ; deux colonnes toutes deux « Montant ».
    monkeypatch.setattr(config, "MAX_LIGNES_TABLEAU_SUPPORT", 4)
    p.libelles(ville="Montant", ca="Montant")
    p.interroger("detail", SQL_DETAIL)
    p.interroger("chiffres", SQL_CHIFFRES)
    chiffres = {**CA_AVRIL, "analyse": "chiffres", "commentaire": "Paris mène."}
    p.composer(contenu("Bilan des ventes", {**PARIS_MENE, **TABLEAU_DETAIL}, chiffres))
    # Spec 85 : le modèle ne nomme plus la composition ; le tableau est choisi par l'utilisateur.
    supports.changer_composition(p.racine, p.id, p.support, chemin_de(0), "tableau")
    fiche = supports.changer_composition(p.racine, p.id, p.support, chemin_de(1), "tableau")
    detail, lus = graphiques(p.lire(fiche["version"])["support"])
    assert detail["composition"] == "tableau"
    assert detail["donnees"]["colonnes"] == ["ville", "Mois", "ca"]
    assert detail["donnees"]["lignes"][0] == ["Lille", "2026-01", "60"]
    assert len(detail["donnees"]["lignes"]) == 4
    assert detail["donnees"]["restantes"] == 5
    lignes = lus["donnees"]["lignes"]
    # Identifiant : texte ; date : telle quelle.
    assert lignes[0] == ["Paris", "1234567", f"2{FINE}184{FINE}300", "0,24", "12,5", "2026-01"]
    assert lignes[1][2:5] == ["98", "0,5", "3"]


def test_une_cellule_masquee_d_un_tableau_reste_masquee(p) -> None:
    # Bug attrapé : le formatage touche ou dévoile une cellule masquée.
    p.interroger("detail", SQL_DETAIL)
    demande_ = copy.deepcopy(DEMANDE)
    diapositive = demande_["sections"][0]["diapositives"][0]
    diapositive.update(analyse="detail", composition="tableau", commentaire="Paris fait 150.")
    p.composer(demande_)
    p.sensible("ventes", "ca")
    lignes = graphiques_lus(p.lire()["support"])[CHEMIN]["donnees"]["lignes"]
    assert {ligne[2] for ligne in lignes} == {requetes.MASQUE}


def test_une_colonne_devenue_sensible_passe_le_graphique_en_tableau_masque_sans_reecrire(p) -> None:
    # Bug attrapé : la lecture montre une valeur devenue sensible, ou réécrit `support.json`.
    p.composer(DEMANDE)
    avant = (p.version() / "support.json").read_bytes()
    p.sensible("ventes", "ville")
    lu_ = p.lire()["support"]
    graphique_ = graphiques_lus(lu_)[CHEMIN]
    assert graphique_["composition"] == "tableau"
    assert graphique_["candidates"] == ["tableau"]
    assert graphique_["mise_en_avant"] is None
    assert graphique_["encodage"]["categorie"] is None
    assert {ligne[0] for ligne in graphique_["donnees"]["lignes"]} == {requetes.MASQUE}
    texte = json.dumps(lu_, ensure_ascii=False)
    assert "Paris" not in texte and "Lille" not in texte
    assert (p.version() / "support.json").read_bytes() == avant


def test_une_source_sensible_illisible_masque_tout_le_support(p) -> None:
    # Bug attrapé : une source illisible laisse sortir des textes ou des cellules (échec fermé).
    p.composer(DEMANDE)
    p.sensible("ventes", "ville")
    (p.dossier / "sources" / "ventes.csv").write_bytes(b"\xff\xfe\x00illisible")
    lu_ = p.lire()["support"]
    for graphique_ in graphiques_lus(lu_).values():
        assert graphique_["composition"] == "tableau"
        assert graphique_["mise_en_avant"] is None
        cellules = {c for ligne in graphique_["donnees"]["lignes"] for c in ligne}
        assert cellules <= {requetes.MASQUE}
    assert lu_["titre"] == requetes.MASQUE


def test_une_cellule_masquee_par_la_valeur_passe_le_graphique_en_tableau(tmp_path: Path) -> None:
    # Bug attrapé : une seule cellule d'un axe non sensible masquée donne une catégorie `•••`
    # en double, ou une mise en avant qui désigne une valeur devenue secrète.
    p = Projet(tmp_path / "donnees", ventes=csv_ventes("2026-01", "2026-02", "2026-03"))
    p.interroger("ventes-par-ville", SQL_VILLES)
    lyon = {"analyse": "ventes-par-ville", "titre": "Lyon résiste face à la baisse"}
    p.composer(contenu("Bilan des ventes", lyon))
    avant = json.loads((p.version() / "support.json").read_text(encoding="utf-8"))
    g0 = next(d["graphiques"][0] for d in avant["diapositives"] if d["gabarit"] == "preuve")
    assert (g0["composition"], g0["mise_en_avant"]) == ("barres", "Lyon")
    projets.ajouter_source(p.racine, p.id, "clients.csv", b"nom,age\nLyon,30\nZoe,41\n")
    p.sensible("clients", "nom")
    lu_ = p.lire()["support"]
    g = next(d["graphiques"][0] for d in lu_["diapositives"] if d["gabarit"] == "preuve")
    assert g["composition"] == "tableau"
    assert g["mise_en_avant"] is None
    assert g["encodage"]["categorie"] is None
    assert "categories" not in g["donnees"]
    assert [ligne[0] for ligne in g["donnees"]["lignes"]].count(requetes.MASQUE) == 1
    assert "Lyon" not in json.dumps(lu_, ensure_ascii=False)


# --- Lecture : libellé de chaque graphique -------------------------------------------------------

DEUX_GRAPHIQUES = contenu(
    "Bilan des ventes",
    {"analyses": ["ventes-par-ville", "ca-mensuel"], "titre": "Paris mène, le CA suit"},
)
SQL_MOIS_ORDONNES = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"


def projet_decrit(racine: Path, description_villes: str) -> Projet:
    p = Projet(racine, ventes=csv_ventes("2026-01", "2026-02"))
    p.interroger("ventes-par-ville", SQL_VILLES, description_villes)
    p.interroger("ca-mensuel", SQL_MOIS_ORDONNES, "CA mensuel")
    p.composer(DEUX_GRAPHIQUES)
    return p


def libelles_lus(p: Projet) -> list[Any]:
    return [g.get("libelle", "absent") for g in graphiques(p.lire()["support"])]


def test_chaque_graphique_lu_porte_la_description_figee_de_son_analyse_coupee_a_60(
    tmp_path: Path,
) -> None:
    # Bug attrapé : `libelle` absent, celui d'une autre analyse, non coupé, relu dans le projet
    # (la description a pu changer depuis la publication) ; une version sans recette qui casse.
    longue = "Chiffre d'affaires cumulé par ville sur tout le périmètre du trimestre écoulé"
    assert len(longue) > 60
    p = projet_decrit(tmp_path / "donnees", longue)
    assert libelles_lus(p) == [longue[:60].rstrip(), "CA mensuel"]
    p.interroger("ventes-par-ville", SQL_VILLES, "Une autre description")
    assert libelles_lus(p) == [longue[:60].rstrip(), "CA mensuel"]
    (p.version() / "rejeu.json").unlink()
    assert libelles_lus(p) == [None, None]


def test_une_description_qui_nomme_une_valeur_devenue_sensible_est_masquee(tmp_path: Path) -> None:
    # Bug attrapé : la description, texte libre, laisse sortir une valeur sensible.
    p = projet_decrit(tmp_path / "donnees", "CA par ville, Paris en tête")
    p.sensible("ventes", "ville")
    premier, _ = libelles_lus(p)
    assert isinstance(premier, str)
    assert "Paris" not in premier
    assert premier.startswith("CA par ville")


# --- Lecture : cellules hostiles et chemins (projet de `conftest`) -------------------------------

CELLULE_HTML = "<img src=x onerror=alert(1)>"


def sans_chemin(texte: str, racine: Path) -> bool:
    return all(chemin not in texte for chemin in {str(racine), str(racine.resolve())})


def test_un_support_publie_ne_sort_ni_chemin_ni_balise_et_lit_ses_cellules_comme_du_texte(
    projet_avec_analyses: Any,
) -> None:
    # Bug attrapé : le chemin de la racine dans le texte rendu au modèle, la fiche ou la
    # lecture ; une cellule copiée dans `support.json`, ou transformée (balise, lien) à la lecture.
    p = projet_avec_analyses
    villes_lues = ["Paris", CELLULE_HTML, "https://exemple.com", "Lille"]
    lignes = [["ville", "ca"], *zip(villes_lues, [420, 310, 250, 180], strict=True)]
    with (p.analyses / "ventes-par-ville.csv").open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(lignes)
    resultat = supports.composer(p.racine, p.id, copy.deepcopy(DEMANDE))
    assert resultat.ok is True, resultat.texte
    assert sans_chemin(resultat.texte, p.racine), resultat.texte
    assert sans_chemin(json.dumps(resultat.fiche, ensure_ascii=False), p.racine)
    v1 = p.supports / "bilan-des-ventes" / "v1"
    assert "onerror" not in (v1 / "support.json").read_text(encoding="utf-8")
    lu_ = supports.lire_support(p.racine, p.id, "bilan-des-ventes", 1)
    assert sans_chemin(json.dumps(lu_, ensure_ascii=False), p.racine)
    graphique_ = lu_["support"]["diapositives"][1]["graphiques"][0]
    assert graphique_["donnees"]["categories"] == villes_lues


# --- Lecture : support d'avant la spec 29 --------------------------------------------------------

EVOLUTION = "evolution-par-ville"
JOURS_ID = "ca-par-jour"
DEMANDE_NOMINALE = contenu(
    "Évolution des ventes",
    {
        "analyse": EVOLUTION,
        "titre": "Lyon gagne 12 %",
        "sous_titre": "Évolution en %, année 2026",
        "commentaire": "Paris progresse de 5 %.",
    },
    {"analyse": JOURS_ID, "titre": "Lyon devance Paris", "sous_titre": "CA en k€"},
    conclusion="Lille progresse de 3 %.",
    section="Villes",
)


def construire_nominal(racine: Path) -> Projet:
    """Trois sources (`croissance`, `jours` datée, `stocks` lue par aucune analyse), deux
    analyses, un support v1 dont les textes portent des nombres retrouvés (spec 29)."""
    p = Projet(
        racine,
        croissance=csv_de(
            ("ville", "evolution_pct"), [("Paris", 5.0), ("Lyon", 12.0), ("Lille", 3.0)]
        ),
        jours=csv_de(
            ("date", "ville", "ca"), [("2026-03-12", "Paris", 5), ("2026-02-10", "Lyon", 7)]
        ),
        stocks=csv_de(
            ("ville", "article", "quantite"), [("Paris", "pull", 12), ("Lyon", "pull", 7)]
        ),
    )
    sql_evolution = "SELECT ville, evolution_pct FROM croissance ORDER BY ville"
    p.interroger(EVOLUTION, sql_evolution, "Variation annuelle par ville")
    sql_jours = "SELECT ville, sum(ca) AS ca FROM jours GROUP BY ville ORDER BY ville"
    p.interroger(JOURS_ID, sql_jours, "CA par ville")
    p.composer(DEMANDE_NOMINALE)
    return p


def test_un_support_d_avant_la_spec_se_lit_sans_erreur(tmp_path: Path) -> None:
    # Garde, verte avant la spec 29 : le badge et la liste des supports lisent la fiche ; une
    # fiche sans `confiance` ne doit casser ni l'ouverture du projet ni la lecture du support.
    nominal = construire_nominal(tmp_path / "donnees")
    chemin = nominal.version() / "fiche.json"
    fiche_ = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in ("preuves", "provenance", "confiance"):
        fiche_.pop(cle, None)
    chemin.write_text(json.dumps(fiche_, ensure_ascii=False), encoding="utf-8")

    (fiche,) = projets.ouvrir_projet(nominal.racine, nominal.id)["supports"]

    assert fiche["support"] == nominal.support
    lu_ = supports.lire_support(nominal.racine, nominal.id, nominal.support, 1)
    assert lu_["support"]["titre"] == "Évolution des ventes"


# --- Publication d'une décomposition réelle (spec 57) --------------------------------------------

CSV_VENTES_DATEES = (
    b"date,ville,ca\n"
    b"2026-01-10,Paris,150\n2026-01-10,Lyon,100\n"
    b"2026-02-10,Paris,130\n2026-02-10,Lyon,110\n2026-02-10,Lille,50\n"
    b"2026-03-10,Paris,170\n2026-03-10,Lyon,100\n2026-03-10,Lille,70\n"
)
CA = {
    "id": "ca",
    "libelle": "Chiffre d'affaires",
    "description": "Métrique de test.",
    "table": "ventes",
    "expression": "sum(ca)",
    "filtre": "",
    "unite": "k€",
    "polarite": "HIGHER_IS_BETTER",
    "synonymes": [],
}


def test_une_decomposition_reelle_se_publie_en_cascade_libellee_par_ses_periodes(
    tmp_path: Path,
) -> None:
    mensuel = b"mois,ca\n2026-01,250\n2026-02,290\n2026-03,340\n"
    p = Projet(tmp_path / "donnees", ventes=CSV_VENTES_DATEES, mensuel=mensuel)
    sql = "SELECT mois, sum(ca) AS ca FROM mensuel GROUP BY mois ORDER BY mois"
    p.interroger("ca-mensuel", sql, "CA par mois")
    metriques.definir(p.racine, p.id, [CA])
    decomposition.decomposer(p.racine, p.id, "ca", "2026-02", "2026-03", ["ville"])
    p.composer(
        contenu("Bilan", {"analyse": "pourquoi-ca-ville", "titre": TITRE}, conclusion="Agir.")
    )
    (g,) = graphiques(p.lire(1)["support"])
    assert g["composition"] == "cascade"
    d = g["donnees"]
    assert d["depart"] == {"libelle": "2026-02", "valeur": 290}
    assert d["arrivee"] == {"libelle": "2026-03", "valeur": 340}
    assert {e["categorie"]: e["valeur"] for e in d["etapes"]} == {
        "Paris": 40,
        "Lyon": -10,
        "Lille": 20,
    }
    # L'utilisateur repasse en contributions : l'encodage suit.
    sortie = p.graphe(
        action="changer_composition", support=p.support, chemin=CHEMIN, composition="contributions"
    )
    assert sortie["ok"], sortie["erreur"]
    resolu = json.loads((p.version(2) / "support.json").read_text(encoding="utf-8"))
    assert graphiques(resolu)[0]["encodage"]["valeurs"] == ["contribution"]
