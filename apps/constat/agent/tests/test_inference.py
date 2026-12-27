"""Inférence au dépôt (specs 24, 25, 39), sans modèle.

Ce que le code comprend seul d'une source au dépôt : contrat prérempli par règle (clé,
additivité, origines), grain de temps, index des valeurs, types sémantiques à clé de contrôle
(SIREN, SIRET, IBAN), alertes, colonnes dérivées et délai de l'inférence. Tout passe par
l'interface publique : `projets.ajouter_source`, le profil qu'il rend et écrit, et le contrat
relu par `contrats.lire_contrat`.

Source de base, `stocks` (6 lignes) : `date` (1er de chaque mois, 3 mois), `entrepot` (Nord,
Sud), `stock`, `taux_rupture`, `ca`. Seule la paire (`date`, `entrepot`) est unique ; `stock` est
semi-additif sur `date`, `taux_rupture` non additif (moyenne), `ca` additif.
"""

import csv
import io
import itertools
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from constat import config, contrats, inference, projets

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
CHAMPS_SUIVIS = ("role", "agregation", "sensible")
CHAMPS_SUIVIS_MESURE = ("role", "agregation", "additivite", "sensible")

LIGNES = 20  # assez pour que 1 valeur sur 20 pèse 5 %
NOM_NEUTRE = "valeur_x"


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


def csv_colonnes(colonnes: Mapping[str, Sequence[Any]]) -> bytes:
    return csv_de(list(colonnes), list(zip(*colonnes.values(), strict=True)))


def creer(racine: Path, nom: str) -> str:
    return projets.creer_projet(racine, nom)["id"]


def deposer(
    racine: Path, id_projet: str, table: str, entete: Sequence[str], lignes: Sequence[Sequence[Any]]
) -> dict:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_de(entete, lignes))


def deposer_colonnes(
    racine: Path, id_projet: str, table: str, colonnes: Mapping[str, Sequence[Any]]
) -> dict:
    return projets.ajouter_source(racine, id_projet, f"{table}.csv", csv_colonnes(colonnes))


def dossier(racine: Path, id_projet: str) -> Path:
    return racine / "projets" / id_projet


def profil_ecrit(racine: Path, id_projet: str, table: str) -> dict:
    chemin = dossier(racine, id_projet) / "sources" / f"{table}.profil.json"
    return json.loads(chemin.read_text(encoding="utf-8"))


def col(contrat: dict, nom: str) -> dict:
    return next(c for c in contrat["colonnes"] if c["nom"] == nom)


def origines_de(colonne: dict) -> dict[str, str]:
    champs = CHAMPS_SUIVIS_MESURE if colonne["role"] == "mesure" else CHAMPS_SUIVIS
    return {k: colonne["origines"][k] for k in champs}


def a_longueur(valeurs: Sequence[Any], n: int = LIGNES) -> list[Any]:
    """`valeurs` répétées en rond jusqu'à `n` lignes."""
    return list(itertools.islice(itertools.cycle(valeurs), n))


# --- Contrat prérempli par règle (spec 25) ------------------------------------------------------


def test_au_depot_le_contrat_est_prerempli_par_regle_et_un_contrat_sans_origines_se_relit_pareil(
    racine,
):
    # Bug attrapé : clé absente, non unique ou dans le désordre ; additivité absente (le dépôt
    # n'appelle pas la règle) ; origines absentes ou `utilisateur` d'office ; `cle_unique` absent
    # du profil rendu ou du fichier ; un contrat d'avant la spec (sans origines ni additivité)
    # lève, se lit `utilisateur` ou perd une valeur saisie.
    id_projet = creer(racine, "Stocks")

    depose = deposer(racine, id_projet, "stocks", STOCKS_ENTETE, STOCKS)

    assert depose["cle_unique"] is True
    assert profil_ecrit(racine, id_projet, "stocks")["cle_unique"] is True
    contrat = contrats.lire_contrat(racine, id_projet, "stocks")
    assert contrat["cle"] == CLE_STOCKS
    assert contrat["origine_cle"] == "regle"
    for colonne in contrat["colonnes"]:
        assert set(origines_de(colonne).values()) == {"regle"}, colonne["nom"]
    assert "additivite" in col(contrat, "stock")["origines"]
    assert "additivite" not in col(contrat, "entrepot")["origines"]

    chemin = dossier(racine, id_projet) / "sources" / "stocks.contrat.json"
    ecrit = json.loads(chemin.read_text(encoding="utf-8"))
    for cle in ("cle", "origine_cle"):
        ecrit.pop(cle, None)
    for colonne in ecrit["colonnes"]:
        for cle in ("origines", "additivite", "non_additive_sur"):
            colonne.pop(cle, None)
        if colonne["nom"] == "stock":
            colonne["libelle"] = "Stock en fin de mois"
    chemin.write_text(json.dumps(ecrit, ensure_ascii=False), encoding="utf-8")

    for relu in (contrat, contrats.lire_contrat(racine, id_projet, "stocks")):
        assert col(relu, "stock")["additivite"] == "semi_additive"
        assert col(relu, "stock")["non_additive_sur"] == "date"
        assert col(relu, "taux_rupture")["additivite"] == "non_additive"
        assert col(relu, "ca")["additivite"] == "additive"
    d_avant = contrats.lire_contrat(racine, id_projet, "stocks")
    for colonne in d_avant["colonnes"]:
        assert set(origines_de(colonne).values()) == {"regle"}, colonne["nom"]
    assert col(d_avant, "stock")["libelle"] == "Stock en fin de mois"


def test_deux_lignes_entierement_identiques_donnent_une_cle_vide(racine):
    # Bug attrapé : une clé est proposée alors que deux lignes sont identiques (la combinaison
    # « unique » ne compte pas les doublons exacts), ou `cle_unique` n'est pas `None`.
    id_projet = creer(racine, "Doublon")

    depose = deposer(racine, id_projet, "stocks", STOCKS_ENTETE, [*STOCKS, STOCKS[0]])

    assert contrats.lire_contrat(racine, id_projet, "stocks")["cle"] == []
    assert depose["cle_unique"] is None


def test_une_colonne_vide_n_a_ni_grain_ni_type_et_porte_l_alerte_vide_une_constante_la_sienne(
    racine,
):
    # Bug attrapé : division par zéro ou grain arbitraire sur une colonne sans aucune date ; type
    # sémantique posé sur une colonne vide (part des valeurs non vides) ; `constante` posée aussi
    # sur une colonne vide (0 valeur distincte), `vide` oubliée, ou une colonne ordinaire alertée.
    id_projet = creer(racine, "Vide")
    colonnes = {
        "jour": [f"2026-0{i}-01" for i in range(1, 7)],
        "courriel": [None] * 6,
        "statut": ["export"] * 6,
        "ville": a_longueur(["Paris", "Lyon", "Lille"], 6),
        "ca": [1, 2, 3, 4, 5, 6],
    }

    depose = deposer_colonnes(racine, id_projet, "ventes", colonnes)

    assert col(depose, "jour")["grain_temps"] == "mois"
    assert col(depose, "courriel").get("grain_temps") is None
    assert col(depose, "courriel")["type_semantique"] is None
    assert col(depose, "courriel")["alertes"] == ["vide"]
    assert col(depose, "statut")["alertes"] == ["constante"]
    assert col(depose, "ville")["alertes"] == []


# --- Index des valeurs (spec 24) ----------------------------------------------------------------

VILLES = [
    ("Lyon", 6),
    ("Paris", 5),
    ("Marseille", 4),
    ("Saint-Étienne", 3),
    ("Lille", 2),
    ("Montpellier", 1),
]
CANAUX = [("magasin", 11), ("web", 7), ("telephone", 3)]


def lignes_ventes() -> list[list[Any]]:
    suite_villes = [ville for ville, n in VILLES for _ in range(n)]
    suite_canaux = [canal for canal, n in CANAUX for _ in range(n)]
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


def test_au_depot_l_index_porte_les_valeurs_distinctes_de_chaque_colonne_de_texte_par_frequence(
    racine,
):
    # Bug attrapé : valeurs rangées par ordre alphabétique (l'ordre des `exemples`), fréquences
    # absentes ou fausses, colonne de nombres indexée, cellule vide comptée comme une valeur.
    id_projet = creer(racine, "Index")
    entete = ("ville", "canal", "pays", "mois", "commentaire", "ca")

    profil = deposer(racine, id_projet, "ventes", entete, lignes_ventes())

    chemin = dossier(racine, id_projet) / "sources" / "ventes.valeurs.json"
    index = json.loads(chemin.read_text(encoding="utf-8"))
    textes = {c["nom"] for c in profil["colonnes"] if c["type"] == "texte"}
    assert {"ville", "canal", "pays", "commentaire"} <= textes
    assert set(index["colonnes"]) == textes
    assert "ca" not in index["colonnes"]
    assert index["colonnes"]["ville"] == {
        "complet": True,
        "valeurs": [[ville, n] for ville, n in VILLES],
    }
    assert index["colonnes"]["canal"] == {
        "complet": True,
        "valeurs": [["magasin", 11], ["web", 7], ["telephone", 3]],
    }
    assert index["colonnes"]["pays"] == {"complet": True, "valeurs": [["FR", 20], ["DE", 1]]}
    assert index["colonnes"]["commentaire"] == {"complet": True, "valeurs": [["à revoir", 2]]}


# --- Types sémantiques à clé de contrôle (spec 39) ----------------------------------------------


def luhn(base: str) -> str:
    """`base` suivie du chiffre qui rend le nombre valide pour la clé de Luhn."""
    total = 0
    for i, c in enumerate(reversed(base)):
        chiffre = int(c) * (2 if i % 2 == 0 else 1)
        total += chiffre - 9 if chiffre > 9 else chiffre
    return base + str((10 - total % 10) % 10)


def cle_fausse(numero: str) -> str:
    """Le même numéro avec un dernier chiffre qui casse la clé de contrôle."""
    return numero[:-1] + str((int(numero[-1]) + 1) % 10)


def iban_fr(i: int) -> str:
    """Un IBAN français à la clé modulo 97 valide (BBAN de 23 chiffres)."""
    bban = "3000400001" + f"{i:011d}" + "00"
    return f"FR{98 - int(bban + '152700') % 97:02d}{bban}"


VALEURS_A_CLE = {
    "siren": [luhn(str(12345678 + 7919 * i)) for i in range(10)],
    "siret": [luhn(str(1234567890123 + 104729 * i)) for i in range(10)],
    "iban": [iban_fr(i) for i in range(10)],
}


def test_siren_siret_et_iban_sont_reconnus_par_leur_cle_de_controle_meme_sous_un_nom_neutre(racine):
    # Bug attrapé : motif faux ou clé de contrôle mal calculée (le type n'est jamais détecté) ;
    # une clé fausse qui passe (la voisine `_ko` prend le type) ; le nom exigé pour un type à
    # format fixe (la spec ne l'exige que pour annee, mois, pourcentage, montant et identifiant).
    id_projet = creer(racine, "Inference")
    colonnes: dict[str, list[Any]] = {}
    for type_, valeurs in VALEURS_A_CLE.items():
        colonnes[type_] = a_longueur(valeurs)
        colonnes[f"{type_}_ko"] = a_longueur([cle_fausse(v) for v in valeurs])
        colonnes[f"valeur_{type_}"] = a_longueur(valeurs)

    profil = deposer_colonnes(racine, id_projet, "donnees", colonnes)

    for type_ in VALEURS_A_CLE:
        assert col(profil, type_)["type_semantique"] == type_, type_
        assert col(profil, f"{type_}_ko")["type_semantique"] != type_, type_
        assert col(profil, f"valeur_{type_}")["type_semantique"] == type_, type_


ATTENDU_AU_CONTRAT: dict[str, dict[str, Any]] = {
    "siren": {"role": "identifiant"},
    "siret": {"role": "identifiant"},
    "iban": {},
}
TYPES_SENSIBLES = ("courriel", "telephone", "iban")


@pytest.mark.parametrize("type_", ["iban", "siren", "siret"])
def test_le_contrat_est_prerempli_selon_le_type_retenu_avec_l_origine_regle(racine, type_):
    # Bug attrapé : le type est détecté mais le préremplissage l'ignore, ou une colonne sensible
    # par ses valeurs n'est pas proposée sensible. Les types sensibles sont posés sous un nom
    # neutre : leur nom ne doit pas faire le travail.
    id_projet = creer(racine, "Inference")
    nom = NOM_NEUTRE if type_ in TYPES_SENSIBLES else type_
    profil = deposer_colonnes(racine, id_projet, "donnees", {nom: a_longueur(VALEURS_A_CLE[type_])})
    assert col(profil, nom)["type_semantique"] == type_

    contrat = contrats.lire_contrat(racine, id_projet, "donnees")

    c = col(contrat, nom)
    for champ, valeur in ATTENDU_AU_CONTRAT[type_].items():
        assert c[champ] == valeur, champ
    assert c["sensible"] is (type_ in TYPES_SENSIBLES)
    assert c["libelle"] != ""
    for champ in ("role", "agregation", "sensible"):
        assert c["origines"][champ] == "regle", champ
    if c["role"] == "mesure":
        assert c["origines"]["additivite"] == "regle"


# --- Colonnes dérivées (spec 39) ----------------------------------------------------------------

PRIX = [10, 20, 15, 8, 12, 30, 25, 5]
QUANTITE = [3, 2, 4, 5, 1, 2, 3, 7]
TOTAL = [30, 40, 60, 40, 12, 60, 75, 35]
FORMULE_TOTAL = {"colonne": "total", "formule": "total = prix * quantite"}


def test_un_produit_une_somme_et_une_difference_sont_trouves_malgre_un_manquant(racine):
    # Bug attrapé : produit non détecté, formule écrite autrement que dans la spec ou opérandes
    # dans le désordre (ni `prix` ni `quantite` dérivées) ; un manquant qui casse la détection ou
    # compte comme zéro ; seul le produit reconnu ; `reste = sortie - entree` (opérandes
    # inversés). `ht = ttc - tva` et `entree = reste + sortie` sont aussi vrais : la spec ne les
    # exclut pas, le test n'y regarde pas.
    id_projet = creer(racine, "Derivees")
    ht = [100, 200, 150, 80, 120, 300, 250, 55]
    tva = [20, 45, 30, 16, 24, 60, 50, 10]
    entree = [100, 200, 150, 80, 120, 300, 250, 50]
    sortie = [30, 50, 40, 20, 90, 100, 60, 10]

    produit = deposer_colonnes(
        racine,
        id_projet,
        "produit",
        {"prix": [*PRIX[:2], None, *PRIX[3:]], "quantite": QUANTITE, "total": TOTAL},
    )
    somme = deposer_colonnes(
        racine,
        id_projet,
        "somme",
        {"ht": ht, "tva": tva, "ttc": [a + b for a, b in zip(ht, tva, strict=True)]},
    )
    difference = deposer_colonnes(
        racine,
        id_projet,
        "difference",
        {
            "entree": entree,
            "sortie": sortie,
            "reste": [a - b for a, b in zip(entree, sortie, strict=True)],
        },
    )

    assert produit["derivees"] == [FORMULE_TOTAL]
    sommes = [d for d in somme["derivees"] if d["colonne"] == "ttc"]
    assert len(sommes) == 1
    assert sommes[0]["formule"] in ("ttc = ht + tva", "ttc = tva + ht")
    assert {"colonne": "reste", "formule": "reste = entree - sortie"} in difference["derivees"]


def test_la_tolerance_est_d_un_centieme_relatif_et_une_colonne_sans_rapport_n_est_pas_derivee(
    racine,
):
    # Bug attrapé : égalité exacte exigée (un total arrondi échappe, écarts de 0,05 à 0,3 en
    # valeur, moins de 1 % en relatif) ou tolérance absolue ; tolérance trop large ou une seule
    # ligne conforme qui suffit (dernière ligne à 3 %) ; faux positifs sur un hasard de lignes.
    id_projet = creer(racine, "Tolerance")
    total_arrondi = [30.1, 39.9, 60.2, 39.8, 12.04, 60.3, 74.8, 35.1]
    cas = {
        "arrondi": (total_arrondi, "total", [FORMULE_TOTAL]),
        "ecart": ([*TOTAL[:-1], 36.05], "total", []),
        "bruit": ([7, 13, 2, 41, 9, 5, 17, 23], "bruit", []),
    }

    for table, (troisieme, nom, attendu) in cas.items():
        profil = deposer_colonnes(
            racine, id_projet, table, {"prix": PRIX, "quantite": QUANTITE, nom: troisieme}
        )
        assert profil["derivees"] == attendu, table


def test_la_formule_est_proposee_dans_la_description_quand_elle_est_vide(racine):
    # Bug attrapé : la formule n'entre pas dans le contrat ; ou écrase la description de
    # l'utilisateur au redépôt (« la règle de fusion ne change pas »).
    id_projet = creer(racine, "Inference")
    colonnes = {"prix": PRIX, "quantite": QUANTITE, "total": TOTAL}
    deposer_colonnes(racine, id_projet, "donnees", colonnes)
    contrat = contrats.lire_contrat(racine, id_projet, "donnees")
    assert "total = prix * quantite" in col(contrat, "total")["description"]
    assert col(contrat, "prix")["description"] == ""
    col(contrat, "total")["description"] = "Total TTC, remise comprise"
    contrats.definir_contrat(racine, id_projet, "donnees", contrat)

    deposer_colonnes(racine, id_projet, "donnees", colonnes)

    relu = contrats.lire_contrat(racine, id_projet, "donnees")
    assert col(relu, "total")["description"] == "Total TTC, remise comprise"


# --- Délai et réglages (spec 39) ----------------------------------------------------------------


def test_au_dela_du_delai_le_depot_reussit_et_le_profil_porte_inference_partielle(
    racine, monkeypatch
):
    # Bug attrapé : l'inférence dépasse le délai sans le dire, ou fait échouer le dépôt (les
    # calculs restants doivent être sautés, pas le dépôt refusé). Le délai est déjà dépassé.
    monkeypatch.setattr(config, "DELAI_INFERENCE_S", -1, raising=False)
    id_projet = creer(racine, "Inference")
    cps = [75001, 69001, 13001, 33000, 59000, 31000, 44000, 67000, 35000, 34000]
    colonnes = {"cp": a_longueur(cps), "ville": a_longueur(["Paris", "Lyon"])}

    profil = deposer_colonnes(racine, id_projet, "donnees", colonnes)

    assert profil["inference_partielle"] is True
    assert profil["lignes"] == LIGNES
    assert [c["nom"] for c in profil["colonnes"]] == ["cp", "ville"]
    assert (dossier(racine, id_projet) / "sources" / "donnees.csv").is_file()
    assert profil_ecrit(racine, id_projet, "donnees")["inference_partielle"] is True
    assert [c["nom"] for c in contrats.lire_contrat(racine, id_projet, "donnees")["colonnes"]] == [
        "cp",
        "ville",
    ]


def test_les_reglages_de_l_inference_ont_leur_valeur_par_defaut_et_ses_quatre_calculs_existent():
    # Bug attrapé : seuil en pourcentage (95) au lieu d'une part (0,95), délai oublié ; ou l'une
    # des quatre fonctions que la spec nomme manque au module `constat.inference`.
    assert getattr(config, "SEUIL_TYPE_SEMANTIQUE", None) == 0.95
    assert getattr(config, "DELAI_INFERENCE_S", None) == 20
    for nom in ("types_semantiques", "alertes", "dependances", "derivees"):
        assert callable(getattr(inference, nom, None)), nom
