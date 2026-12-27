"""Spec 112, précisions venues de l'interface : elle garde les choix de filtres et l'onglet ouvert par id,
d'une version à l'autre, et prépare un message pour l'agent. Ni réseau ni clé.

Le projet et les aides sont ceux de `test_spec_112_moteur.py`, chargés par chemin (mode importlib).
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

_CHEMIN = Path(__file__).with_name("test_spec_112_moteur.py")
_spec = importlib.util.spec_from_file_location("t112_aides_ids", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t112_aides_ids"] = t
_spec.loader.exec_module(t)

base_figee, p = t.base_figee, t.p  # les fixtures du projet


def ids(tableau: Any) -> dict[str, str]:
    """L'id de chaque filtre, onglet et vignette de la version courante, par son nom."""
    lu = tableau._lire()
    noms = {f["libelle"]: f["id"] for f in lu["filtres"]}
    for o in lu["onglets"]:
        noms[o["titre"]] = o["id"]
        noms |= {v["titre"]: v["id"] for v in tableau._lire(onglet=o["id"])["vignettes"]}
    return noms


def test_un_id_suit_ce_qu_il_designe_et_n_est_jamais_redonne(p: Any) -> None:
    # Bug attrapé : les filtres numérotés dans l'ordre de l'appel : Ville retirée, Période devient `f1`
    # et reçoit « Lyon » ; ou une version rétablie qui remet le compteur en arrière, et le nouveau filtre
    # prend l'id d'un filtre retiré entre-temps.
    tableau = p.creer()
    avant = ids(tableau)
    produit = {"libelle": "Produit", "colonnes": ["ventes.produit"]}
    neufs = t.demande(
        t.onglet("Produits", t.vignette("par-produit", "CA par produit")),
        t.onglet("Objectifs", tableau.garder("Ventes et stock")),
        filtres=[produit, {**t.PERIODE, "libelle": "Dates"}],
    )

    tableau.modifier(neufs)

    apres = ids(tableau)
    # Mêmes colonnes, même filtre, sous un autre libellé et à une autre place ; même titre, même onglet.
    assert (apres["Dates"], apres["Objectifs"]) == (avant["Période"], avant["Objectifs"])
    ajoutes = {apres[nom] for nom in ("Produit", "Produits", "CA par produit")}
    assert ajoutes.isdisjoint(avant.values())

    p.moteur.retablir(p.racine, p.id, tableau.id, 1)
    assert ids(tableau) == avant
    tableau.modifier(neufs)

    encore = ids(tableau)
    assert {encore[nom] for nom in ("Produit", "Produits", "CA par produit")}.isdisjoint(
        {*avant.values(), *ajoutes}
    )


def test_un_titre_coupe_pour_le_modele_n_ecrase_pas_le_vrai(p: Any) -> None:
    # Bug attrapé : un grand tableau est montré au modèle avec des titres coupés ; il les recopie en
    # ajoutant un onglet, et « CA par ville » devient « CA par vi… » pour de bon.
    tableau = p.creer(t.une_vignette("par-ville", "CA par ville"))

    tableau.modifier(t.demande(t.onglet("Vue", tableau.garder("CA par ville", titre="CA par vi…"))))
    assert list(t.vignettes(tableau._lire())) == ["CA par ville"]

    tableau.modifier(t.demande(t.onglet("Vue", {"vignette": "v1", "titre": "Ventes…"})))
    assert list(t.vignettes(tableau._lire())) == ["Ventes…"]


def test_le_choix_d_un_filtre_retire_par_une_version_est_ignore(p: Any) -> None:
    # Bug attrapé : l'agent retire le filtre Ville pendant que l'écran montre Lyon : la lecture suivante
    # est refusée, et le tableau reste vide jusqu'au rechargement.
    tableau = p.creer()
    choix = tableau.filtres({"Ville": ["Lyon"], "Période": "3_mois"})
    garder = t.onglet("Vue d'ensemble", tableau.garder("CA par ville"))
    tableau.modifier(t.demande(garder, filtres=[t.PERIODE]))

    lu = tableau._lire(filtres=choix)

    attendu = tableau._lire(filtres={k: v for k, v in choix.items() if "periode" in v})
    assert lu == attendu
    assert t.filtre(lu, "Période")["periode"] == "3_mois"


def test_le_dernier_mois_est_celui_ou_toutes_les_sources_du_filtre_ont_des_donnees(p: Any) -> None:
    # Bug attrapé : des objectifs écrits jusqu'en décembre font de décembre le « dernier mois » : le
    # réalisé est vide, et l'écart à l'objectif total. Ou l'objectif daté du 30 perdu, parce que la
    # période s'arrête à la dernière vente, le 17.
    p.deposer("ventes_jour", ("jour", "ca"), [("2025-10-05", 100), ("2025-11-17", 40)])
    p.deposer("cibles", ("jour", "cible"), [(f"2025-{m}-30", int(m)) for m in ("10", "11", "12")])
    p.interroger("realise", "SELECT sum(ca) AS ca FROM ventes_jour")
    p.interroger("cible", "SELECT sum(cible) AS cible FROM cibles")
    voulue = t.demande(
        t.onglet("Objectifs", t.vignette("realise", "Réalisé"), t.vignette("cible", "Cible")),
        filtres=[{"libelle": "Période", "colonnes": ["ventes_jour.jour", "cibles.jour"]}],
    )
    tableau = p.creer(voulue, analyses_du_fil=["realise", "cible"])

    lu = tableau.lire({"Période": "dernier_mois"})

    assert {nom: v["lignes"] for nom, v in t.vignettes(lu).items()} == {
        "Réalisé": [["40"]],
        "Cible": [["11"]],
    }
    periode = t.filtre(lu, "Période")
    assert (periode["debut"], periode["fin"]) == ("2025-11-01", "2025-11-17")
    assert periode["bornes"]["fin"] == "2025-12-30"


def test_la_demande_de_correction_nomme_le_tableau_et_la_vignette(p: Any) -> None:
    # Bug attrapé : « Corrige cette vignette » envoyé depuis une autre conversation, sans tableau ouvert :
    # l'agent ne sait pas de quoi on parle. Le tableau est nommé comme l'utilisateur le voit.
    tableau = p.creer(t.une_vignette("par-ville", "CA par ville"))
    p.moteur.definir_etat(p.racine, p.id, tableau.id, titre="Suivi du réseau")
    colonnes = ["recette" if c == "montant" else c for c in t.VENTES]

    p.deposer("ventes", colonnes, t.LIGNES)

    (vignette,) = tableau._lire()["vignettes"]
    demande = vignette["erreur"]["demande"]
    assert [n for n in ("Suivi du réseau", "CA par ville", "montant") if n not in demande] == []
