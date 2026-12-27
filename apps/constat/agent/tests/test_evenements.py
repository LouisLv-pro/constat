"""Spec 16 : journal d'événements du métier (`evenements.json`), import CSV, période d'un résultat
et événements sous l'aperçu d'une requête datée.

Interface publique : `constat.evenements`, `requetes.interroger`, `supports.composer` et le graphe
`projet`. Un refus lève `ErreurProjet` (graphe : `ok: false`) et n'écrit rien : chaque refus
compare un instantané du disque.
"""

import base64
import csv
import io
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from constat import config, contrats, evenements, projets, requetes
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet
from constat.requetes import interroger
from constat.supports import composer

SOUS_APERCU = "Événements sur la période"
PAR_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"
PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville"


def evt(debut: str, titre: str, fin: str | None = None, description: str = "", **autres: Any):
    return {"debut": debut, "fin": fin, "titre": titre, "description": description, **autres}


PROMOTION = evt("2026-03-01", "Promotion de printemps", fin="2026-03-15", mesures=["ca"])
SOLDES = evt("2025-06-01", "Soldes marqueur-hors-periode-wxk", fin="2025-06-30", mesures=["ca"])
PANNE = evt(
    "2026-02-14",
    "Panne de paiement",
    fin="2026-02-16",
    description="Le prestataire de paiement était coupé.",
    mesures=["ventes.ca"],
)
# Lignes du fichier : 1 en-tête, 2 valide, 3 date illisible, 4 valide, 5 début manquant.
CSV_IMPORT = (
    "debut,fin,titre,description,mesures\n"
    "2026-03-01,2026-03-15,Promotion de printemps,Remise sur tout le catalogue,ca|ventes.ca\n"
    "2026-13-01,,Date fausse,,ca\n"
    "2026-04,,Panne de paiement,,ca\n"
    ",,Sans début,,\n"
)
IMPORTES = [
    ("2026-03-01", "2026-03-15", "Promotion de printemps"),
    ("2026-04", None, "Panne de paiement"),
]


def cle(e: dict[str, Any]) -> tuple[str, str | None, str]:
    return (e["debut"], e.get("fin") or None, e["titre"])


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def lus(projet) -> list[dict[str, Any]]:
    return evenements.lire(projet.racine, projet.id)


def apercu(projet, sql: str = PAR_MOIS, id_: str = "ca-mensuel") -> str:
    resultat = interroger(projet.racine, projet.id, sql, id_, "CA")
    assert resultat.ok is True, resultat.texte
    return resultat.texte


def section_sous_apercu(texte: str) -> str:
    assert SOUS_APERCU in texte, texte
    return texte[texte.find(SOUS_APERCU) :]


# --- `definir` et `lire` -------------------------------------------------------------------------


def test_definir_puis_lire_garde_chaque_champ_et_donne_un_id_par_evenement(projet):
    # Bug attrapé : `mesures`, `description` ou `fin` perdus, id absent ou répété, le format
    # `AAAA-MM` refusé, une fin au mois du début comparée comme texte, une mesure absente des
    # sources refusée, ou des bornes de longueur exclusives (120 et 500 acceptés).
    journal = [
        PROMOTION,
        PANNE,
        evt("2026-03", "Inventaire"),
        evt("2026-03-10", "Fermeture du dépôt", fin="2026-03"),
        evt("2026-03-01", "Lancement", mesures=["marge", "commandes.panier"]),
        evt("2026-03-02", "t" * 120, description="d" * 500),
    ]
    evenements.definir(projet.racine, projet.id, journal)

    lu = lus(projet)

    assert [cle(e) for e in lu] == [cle(e) for e in journal]
    assert [e["mesures"] for e in lu[:2]] == [["ca"], ["ventes.ca"]]
    assert lu[1]["description"] == PANNE["description"]
    assert lu[2]["fin"] is None
    assert lu[4]["mesures"] == ["marge", "commandes.panier"]
    assert (lu[5]["titre"], lu[5]["description"]) == ("t" * 120, "d" * 500)
    ids = [e["id"] for e in lu]
    assert None not in ids
    assert len(set(ids)) == len(journal)


def test_definir_accepte_max_evenements_et_refuse_un_de_plus_sans_rien_ecrire(projet):
    # Bug attrapé : plafond absent (le contexte grossit sans limite) ou off-by-one qui refuse le
    # 200e événement.
    jour = date(2025, 1, 1)
    liste = [evt((jour + timedelta(days=i)).isoformat(), f"E{i}") for i in range(201)]
    evenements.definir(projet.racine, projet.id, liste[: config.MAX_EVENEMENTS])
    assert len(lus(projet)) == config.MAX_EVENEMENTS == 200
    avant = instantane(projet.dossier)

    with pytest.raises(ErreurProjet):
        evenements.definir(projet.racine, projet.id, liste)

    assert instantane(projet.dossier) == avant


INVALIDES = {
    "date en lettres": evt("mars 2026", "Événement"),
    "mois 13": evt("2026-13", "Événement"),
    "jour inexistant": evt("2026-02-30", "Événement"),
    "début vide": evt("", "Événement"),
    "fin illisible": evt("2026-02-14", "Événement", fin="bientôt"),
    "fin avant le début": evt("2026-02-14", "Événement", fin="2026-02-10"),
    "fin au mois précédent": evt("2026-02-14", "Événement", fin="2026-01"),
    "titre blanc": evt("2026-02-14", "   "),
    "titre trop long": evt("2026-02-14", "t" * 121),
    "description trop longue": evt("2026-02-14", "Événement", description="d" * 501),
}


@pytest.mark.parametrize("invalide", list(INVALIDES.values()), ids=list(INVALIDES))
def test_definir_refuse_un_evenement_invalide_en_nommant_sa_ligne_sans_rien_ecrire(
    projet, invalide
):
    # Bug attrapé : une date illisible, une fin avant le début ou un titre hors bornes écrit quand
    # même, le journal précédent tronqué avant la validation, ou un refus qui ne dit pas quel
    # événement corriger.
    evenements.definir(projet.racine, projet.id, [PROMOTION])
    avant = instantane(projet.dossier)

    with pytest.raises(ErreurProjet) as refus:
        evenements.definir(projet.racine, projet.id, [PROMOTION, PANNE, invalide])

    assert re.search(r"(?<![\d-])3(?![\d-])", str(refus.value)), str(refus.value)
    assert instantane(projet.dossier) == avant


def test_un_id_absent_du_journal_est_nouveau_et_prend_les_entiers_qui_suivent(projet):
    # Bug attrapé : l'`id` venu de l'interface recopié tel quel, deux lignes neuves qui gardent
    # le même `id` inconnu, ou un `id` envoyé égal au prochain qui double un nouvel événement.
    evenements.definir(projet.racine, projet.id, [evt("2026-01-10", "Soldes"), PANNE])
    journal = lus(projet)
    plus_grand = max(e["id"] for e in journal)

    evenements.definir(projet.racine, projet.id, [*journal, evt("2026-03-01", "A", id=99)])
    ids = {e["titre"]: e["id"] for e in lus(projet)}
    assert ids["A"] == plus_grand + 1
    assert [ids["Soldes"], ids[PANNE["titre"]]] == [e["id"] for e in journal]

    doubles = [evt("2026-03-20", "B", id=500), evt("2026-03-21", "C", id=500)]
    evenements.definir(projet.racine, projet.id, [*lus(projet), *doubles])
    assert len({e["id"] for e in lus(projet)}) == 5

    journal = lus(projet)
    prochain = max(e["id"] for e in journal) + 1
    nouveaux = [evt("2026-04-01", "D", id=prochain), evt("2026-04-02", "E")]
    evenements.definir(projet.racine, projet.id, [*journal, *nouveaux])
    assert len({e["id"] for e in lus(projet)}) == len(lus(projet)) == 7


def test_un_meme_id_connu_envoye_deux_fois_ne_donne_jamais_deux_evenements_de_meme_id(projet):
    # Bug attrapé : en assouplissant le contrôle de doublon pour les `id` inconnus, deux lignes
    # gardent le même `id` connu (la spec admet le refus, sans écriture, ou la réattribution).
    evenements.definir(projet.racine, projet.id, [evt("2026-01-10", "Soldes"), PANNE])
    journal = lus(projet)
    avant = instantane(projet.dossier)

    try:
        evenements.definir(
            projet.racine,
            projet.id,
            [*journal, evt("2026-03-01", "Promotion", id=journal[0]["id"])],
        )
    except ErreurProjet:
        assert instantane(projet.dossier) == avant
        return
    ids = [e["id"] for e in lus(projet)]
    assert len(ids) == len(set(ids)) == 3


# --- Import d'un CSV -----------------------------------------------------------------------------


def test_l_import_ajoute_les_lignes_valides_au_journal_et_rend_les_refus_numerotes(projet):
    # Bug attrapé : une ligne refusée qui annule l'import, `mesures` non découpées sur `|`, le
    # journal remplacé au lieu d'être complété, des refus muets ou numérotés sans l'en-tête, un
    # doublon détecté sur le seul titre, ou un réimport qui double chaque événement.
    annuel = evt("2025-03-01", "Promotion de printemps", fin="2025-03-15")
    evenements.definir(projet.racine, projet.id, [PANNE, annuel])

    compte_rendu = evenements.importer_csv(projet.racine, projet.id, CSV_IMPORT.encode())

    lu = lus(projet)
    assert [cle(e) for e in lu] == [cle(PANNE), cle(annuel), *IMPORTES]
    assert lu[2]["mesures"] == ["ca", "ventes.ca"]
    assert lu[2]["description"] == "Remise sur tout le catalogue"
    assert [r["ligne"] for r in compte_rendu["refusees"]] == [3, 5]
    for r in compte_rendu["refusees"]:
        assert re.search(r"(?i)date|d[ée]but", r["raison"]), r

    avant = instantane(projet.dossier)
    evenements.importer_csv(projet.racine, projet.id, CSV_IMPORT.encode())

    assert instantane(projet.dossier) == avant


def test_l_import_accepte_le_point_virgule(projet):
    # Bug attrapé : séparateur `,` imposé, un export de tableur français tient en une colonne.
    contenu = CSV_IMPORT.replace(",", ";").encode()

    compte_rendu = evenements.importer_csv(projet.racine, projet.id, contenu)

    assert [cle(e) for e in lus(projet)] == IMPORTES
    assert [r["ligne"] for r in compte_rendu["refusees"]] == [3, 5]


# --- `sur_periode` et `periode_du_resultat` ------------------------------------------------------

# Période de référence : du 1er au 28 février 2026.
JOURNAL_FEVRIER = [
    evt("2026-02-10", "dedans", fin="2026-02-12"),
    evt("2026-01-01", "englobe", fin="2026-04-30"),
    evt("2026-01-20", "chevauche le debut", fin="2026-02-03"),
    evt("2026-01-25", "finit le premier jour", fin="2026-02-01"),
    evt("2026-02", "mois entier"),
    evt("2026-02-20", "sans fin"),
    evt("2026-01-05", "precede", fin="2026-01-20"),
    evt("2026-03-02", "suit", fin="2026-03-10"),
    evt("2026-01", "mois precedent"),
]


def titres(liste: list[dict[str, Any]]) -> set[str]:
    return {e["titre"] for e in liste}


def test_sur_periode_rend_les_evenements_qui_recoupent_la_periode_et_eux_seuls():
    # Bug attrapé : recoupement confondu avec inclusion, borne exclue, un événement qui précède
    # ou suit cité, `2026-03` lu comme le seul 1er mars, une fin `2026-02` lue comme le 1er
    # février, ou une erreur sur un journal vide.
    rendus = titres(evenements.sur_periode(JOURNAL_FEVRIER, "2026-02-01", "2026-02-28"))
    assert rendus == {
        "dedans",
        "englobe",
        "chevauche le debut",
        "finit le premier jour",
        "mois entier",
        "sans fin",
    }
    mars = [evt("2026-03", "mois de mars"), evt("2026-03-01", "premier mars", fin="2026-03-01")]
    assert titres(evenements.sur_periode(mars, "2026-03-20", "2026-03-25")) == {"mois de mars"}
    fevrier = [evt("2026-01-10", "jusqu a fevrier", fin="2026-02")]
    assert titres(evenements.sur_periode(fevrier, "2026-02-20", "2026-02-25")) == {
        "jusqu a fevrier"
    }
    assert evenements.sur_periode([], "2026-01-01", "2026-12-31") == []


JOURS = st.dates(min_value=date(2025, 1, 1), max_value=date(2027, 12, 31))


@given(st.lists(JOURS, min_size=4, max_size=4))
def test_un_evenement_est_rendu_si_et_seulement_s_il_recoupe_la_periode(jours):
    # Règle générale du recoupement : début de l'un avant la fin de l'autre, dans les deux sens.
    debut, fin = sorted(jours[:2])
    premier, dernier = sorted(jours[2:])
    journal = [evt(debut.isoformat(), "e", fin=fin.isoformat())]

    rendus = evenements.sur_periode(journal, premier.isoformat(), dernier.isoformat())

    assert (rendus == journal) is (debut <= dernier and fin >= premier)


def test_la_periode_d_un_resultat_se_lit_dans_une_colonne_datee_ou_annee_et_mois():
    # Bug attrapé : la période s'arrête au 1er du dernier mois, prise sur la première et la
    # dernière ligne au lieu du min et du max, les colonnes `annee` et `mois` ignorées, ou une
    # ligne « total » et un résultat vide qui donnent une période inventée.
    cas: list[tuple[list[str], list[list[str]], tuple[str, str] | None]] = [
        (["mois", "ca"], [["2026-01", "310"], ["2026-02", "290"], ["2026-03", "310"]], ("2026-01-01", "2026-03-31")),
        (["jour", "ventes"], [["2026-02-10", "5"], ["2026-01-03", "8"], ["2026-03-07", "2"]], ("2026-01-03", "2026-03-07")),
        (["annee", "mois", "ca"], [["2025", "11", "40"], ["2025", "12", "45"], ["2026", "2", "30"]], ("2025-11-01", "2026-02-28")),
        (["ville", "ca"], [["Paris", "420"], ["Lyon", "310"]], None),
        (["mois", "ca"], [["2026-01", "310"], ["total", "910"]], None),
        (["mois", "ca"], [], None),
    ]  # fmt: skip
    for colonnes, lignes, attendue in cas:
        assert evenements.periode_du_resultat(colonnes, lignes) == attendue, colonnes


# --- Sous l'aperçu d'une requête -----------------------------------------------------------------


def test_l_apercu_d_une_requete_datee_porte_les_evenements_de_sa_periode_et_eux_seuls(projet):
    # Bug attrapé : événements absents de l'aperçu, tout le journal recopié sans filtre sur la
    # période, ou des événements ajoutés à une requête sans date (classement par ville).
    evenements.definir(projet.racine, projet.id, [PROMOTION, SOLDES])

    texte = apercu(projet)
    par_ville = apercu(projet, PAR_VILLE, "ca-par-ville")

    assert "Événements sur la période :" in texte
    assert "2026-03-01 → 2026-03-15 Promotion de printemps (ca)" in texte
    assert "marqueur-hors-periode-wxk" not in texte
    assert SOUS_APERCU not in par_ville
    assert "Promotion de printemps" not in par_ville


def test_l_apercu_garde_les_cinq_evenements_les_plus_longs(projet):
    # Bug attrapé : plus de 5 événements sous l'aperçu, ou les plus courts gardés à la place.
    durees = {"90j": 89, "60j": 59, "30j": 29, "20j": 19, "10j": 9, "3j": 2, "2j": 1}
    journal = [
        evt("2026-01-01", f"Durée-{nom}", fin=(date(2026, 1, 1) + timedelta(days=d)).isoformat())
        for nom, d in reversed(durees.items())
    ]
    evenements.definir(projet.racine, projet.id, journal)

    section = section_sous_apercu(apercu(projet))

    positions = [section.find(f"Durée-{nom}") for nom in ("90j", "60j", "30j", "20j", "10j")]
    assert -1 not in positions, section
    assert positions == sorted(positions), section
    assert "Durée-3j" not in section
    assert "Durée-2j" not in section


def test_les_evenements_sous_l_apercu_tiennent_en_600_caracteres(projet):
    # Bug attrapé : cinq titres de 120 caractères ajoutés sans plafond à chaque aperçu.
    journal = [
        evt("2026-01-01", f"{i}" + "t" * 119, fin=f"2026-0{1 + i % 3}-28", mesures=["ca"])
        for i in range(5)
    ]
    evenements.definir(projet.racine, projet.id, journal)

    section = section_sous_apercu(apercu(projet))

    assert "t" * 50 in section
    assert len(section) <= 600 + len(SOUS_APERCU + " : ")


def test_un_nombre_lu_dans_un_evenement_et_cite_dans_le_titre_du_support_est_refuse(projet):
    # Bug attrapé : les nombres du journal ajoutés aux valeurs vérifiées, un chiffre métier non
    # calculé passe dans le support.
    panne = evt("2026-03-01", "Panne de paiement : 4817 commandes perdues", fin="2026-03-15")
    evenements.definir(projet.racine, projet.id, [panne])
    assert "4817" in apercu(projet)
    diapositive = {
        "analyse": "ca-mensuel",
        "titre": "Le CA recule en mars",
        "sous_titre": "CA mensuel en k€",
        "polarite": "HIGHER_IS_BETTER",
    }
    demande = {
        "titre": "4817 commandes perdues en mars",
        "sections": [{"titre": "Ventes", "diapositives": [diapositive]}],
        "conclusion": ["Sécuriser le paiement"],
    }

    resultat = composer(projet.racine, projet.id, demande)

    assert resultat.ok is False
    assert "4817" in resultat.texte


# Projet sensible de la spec 28 : `email` et `salaire` sensibles, `remise` manque 2 fois sur 10.
CLIENTS = [
    (f"client{i}@exemple.fr", 40000 + i, None if i in (2, 5) else 1 + i, f"2026-01-{5 + i:02d}")
    for i in range(10)
]
LIGNE_MASQUE = "Valeurs masquées (colonne sensible). Agrège plutôt : count, sum, avg."


def test_le_bloc_est_apres_la_ligne_de_masquage_et_avant_les_evenements(tmp_path):
    # Bug attrapé : avertissements placés avant la ligne de masquage, ou après les événements de
    # la période (le modèle lit les événements comme une suite de l'avertissement).
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Clients")["id"]
    f = io.StringIO()
    csv.writer(f).writerows([("email", "salaire", "remise", "date"), *CLIENTS])
    projets.ajouter_source(racine, id_projet, "clients.csv", f.getvalue().encode())
    contrat = contrats.lire_contrat(racine, id_projet, "clients")
    for colonne in contrat["colonnes"]:
        colonne["sensible"] = colonne["nom"] in {"email", "salaire"}
    contrats.definir_contrat(racine, id_projet, "clients", contrat)
    soldes = evt("2026-01-01", "Soldes", fin="2026-01-31", mesures=[])
    evenements.definir(racine, id_projet, [soldes])

    sql = "SELECT email, date, sum(remise) AS r FROM clients GROUP BY email, date ORDER BY date"
    resultat = requetes.interroger(racine, id_projet, sql, "essai", "Contrôle de justesse")

    assert resultat.ok is True, resultat.texte
    meta = (racine / "projets" / id_projet / "analyses" / "essai.json").read_text(encoding="utf-8")
    assert '"MANQUANTS"' in meta
    texte = resultat.texte
    assert LIGNE_MASQUE in texte.split("\n")
    assert "Soldes" in texte
    assert texte.index(LIGNE_MASQUE) < texte.index("À vérifier :") < texte.index(SOUS_APERCU)


# --- Graphe `projet` et projet ouvert ------------------------------------------------------------


def test_les_actions_du_graphe_ecrivent_importent_et_ouvrir_rend_le_journal(projet):
    # Bug attrapé : actions absentes du graphe, refus qui fait planter le graphe au lieu d'un
    # `ok: false` lisible, `id` de l'interface transmis sans réattribution, base64 non décodé,
    # compte rendu des refus perdu, ou journal jamais rendu à l'ouverture.
    graphe = build_graphe_projet(projet.racine)

    def agir(**entree: Any) -> dict[str, Any]:
        return graphe.invoke({"projet": projet.id, **entree})  # type: ignore[arg-type]

    assert agir(action="definir_evenements", evenements=[PANNE])["ok"] is True
    ouvert = agir(action="ouvrir")["resultat"]
    assert [cle(e) for e in ouvert["evenements"]] == [cle(PANNE)]
    avant = instantane(projet.dossier)
    refus = agir(action="definir_evenements", evenements=[INVALIDES["fin avant le début"]])
    assert refus["ok"] is False and refus["erreur"].strip()
    assert "inconnue" not in refus["erreur"].lower()
    assert instantane(projet.dossier) == avant

    plus_grand = ouvert["evenements"][0]["id"]
    nouveau = evt("2026-03-01", "Promotion", id=plus_grand + 40)
    assert agir(action="definir_evenements", evenements=[*ouvert["evenements"], nouveau])["ok"]
    ids = {e["titre"]: e["id"] for e in agir(action="ouvrir")["resultat"]["evenements"]}
    assert ids["Promotion"] == plus_grand + 1

    contenu_b64 = base64.b64encode(CSV_IMPORT.encode()).decode("ascii")
    importe = agir(action="importer_evenements", nom_fichier="e.csv", contenu_b64=contenu_b64)
    assert importe["ok"] is True, importe
    assert [r["ligne"] for r in importe["resultat"]["refusees"]] == [3, 5]
    ouvert = agir(action="ouvrir")["resultat"]
    assert [cle(e) for e in ouvert["evenements"]][-2:] == IMPORTES
    assert ouvert["evenements"] == projets.ouvrir_projet(projet.racine, projet.id)["evenements"]
    assert ouvert["evenements"] == lus(projet)
