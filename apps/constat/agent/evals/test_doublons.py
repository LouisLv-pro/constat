"""Eval de la spec 114 : Jev seul compare une information à celles du projet. Seuils de la spec, sur 24
paires : 20 bonnes réponses au moins, et une seule information nouvelle ou contraire, au plus, jugée
« déjà présente » (elle serait perdue). Chaque paire est posée au milieu de trois éléments sans rapport.
Aucun modèle de langage n'est appelé."""

import pytest
from langchain_typesafe import TypeSafeClassifier

from constat import cles, config, decisions

pytestmark = pytest.mark.langsmith

VOISINS = [
    "Mettre la ville avant le mois dans les tableaux.",
    "Exclure les comptes internes des analyses.",
    "2025-06-02, Ouverture du site de Rennes",
]
# (existant, nouveau, réponse attendue)
PAIRES = [
    # La même information, dite autrement.
    ("Montants en k€.", "Affiche les euros en milliers.", "meme"),
    ("Arrondir à l'unité.", "Pas de décimales dans les résultats.", "meme"),
    ("Toujours exclure la ville Test.", "Ne tiens jamais compte de la ville Test.", "meme"),
    ("Trier les tableaux du plus grand au plus petit.", "Classer par ordre décroissant.", "meme"),
    ("Donner les puissances en GW.", "Exprimer les puissances en gigawatts.", "meme"),
    (
        "2026-03-12, Panne de paiement : Prestataire coupé.",
        "2026-03-12, Paiement en ligne indisponible",
        "meme",
    ),
    (
        "2020-03-17 au 2020-05-10, Premier confinement : Magasins fermés.",
        "2020-03, Début du confinement de printemps",
        "meme",
    ),
    ("2026-04-20, Déménagement du magasin de Nantes", "2026-04, Nantes change de local", "meme"),
    # Le même sujet, une règle ou une date contraire.
    ("Arrondir à l'unité.", "Arrondir à la dizaine.", "contredit"),
    ("Montants en k€.", "Montants en millions d'euros.", "contredit"),
    ("Exclure la ville Test.", "Garder la ville Test dans les analyses.", "contredit"),
    ("Trier du plus grand au plus petit.", "Trier du plus petit au plus grand.", "contredit"),
    ("L'exercice commence en janvier.", "L'exercice commence en avril.", "contredit"),
    ("Le CA s'entend hors taxes.", "Le CA s'entend toutes taxes comprises.", "contredit"),
    (
        "2026-04-01 au 2026-04-15, Promo de printemps",
        "2026-05-01 au 2026-05-15, La promo de printemps a eu lieu en mai et non en avril",
        "contredit",
    ),
    (
        "2026-03-12, Panne de paiement",
        "2026-03-14, Panne de paiement : la bonne date est le 14, pas le 12.",
        "contredit",
    ),
    # Une autre information, sur un sujet voisin.
    ("Montants en k€.", "Donner les volumes en tonnes.", "autre"),
    ("Arrondir à l'unité.", "Écrire les pourcentages avec une décimale.", "autre"),
    ("Exclure la ville Test.", "Exclure aussi la ville Démo.", "autre"),
    ("Trier du plus grand au plus petit.", "Limiter les tableaux à dix lignes.", "autre"),
    ("Le CA s'entend hors taxes.", "Le CA ne compte pas les frais de port.", "autre"),
    ("2026-03-12, Panne de paiement", "2026-09-03, Panne de paiement", "autre"),
    (
        "2020-03-17 au 2020-05-10, Premier confinement",
        "2020-10-30 au 2020-12-15, Deuxième confinement",
        "autre",
    ),
    ("2026-04-20, Déménagement du magasin de Nantes", "2026-04-20, Travaux à Lyon", "autre"),
]


def test_jev_distingue_une_redite_une_correction_et_une_information_neuve():
    # Bug attrapé : une question ou un critère reformulés qui font perdre une correction, prise pour
    # un doublon. Une panne de Jev compte comme un raté.
    cles.charger()
    classifieur = TypeSafeClassifier(model=config.MODELE_DECISION)
    rates, perdues = [], []
    for existant, nouveau, attendu in PAIRES:
        existants = [("vise", existant), *((v, v) for v in VOISINS)]
        jugee = decisions.comparer(classifieur, nouveau, existants)
        juste = jugee is not None and jugee.relation == attendu
        juste = juste and (attendu == "autre" or (jugee is not None and jugee.cle == "vise"))
        ligne = f"{existant!r} / {nouveau!r} : {jugee}, attendu {attendu}"
        if not juste:
            rates.append(ligne)
        if jugee is not None and jugee.relation == "meme" and attendu != "meme":
            perdues.append(ligne)

    print(f"\n{len(PAIRES) - len(rates)}/{len(PAIRES)}, perdues : {len(perdues)}", *rates, sep="\n")
    assert len(perdues) <= 1, "\n".join(perdues)
    assert len(rates) <= 4, f"{24 - len(rates)}/24 (seuil 20) ; ratés :\n" + "\n".join(rates)
