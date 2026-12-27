"""Automatisations (spec 14, décision 0006) : `constat.automatisations`, création, refus et rejeu
arrêté.

Le projet est construit par l'interface publique (`creer_projet`, `ajouter_source`,
`requetes.interroger`, `supports.composer`) : le SQL enregistré est le vrai, et le profil du
redépôt vient du même profileur que celui du premier dépôt.

Données de départ : Paris 420, Lyon 310, Lille 180 ; par mois 310, 290, 310.
"""

import csv
import io
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from constat import automatisations, projets, requetes, supports
from constat.projets import ErreurProjet

ID_PROJET = "ventes"
SUPPORT = "bilan-mensuel"

LIGNES: list[tuple[str, str, int]] = [
    ("Paris", "2026-01", 150),
    ("Paris", "2026-02", 130),
    ("Paris", "2026-03", 140),
    ("Lyon", "2026-01", 100),
    ("Lyon", "2026-02", 110),
    ("Lyon", "2026-03", 100),
    ("Lille", "2026-01", 60),
    ("Lille", "2026-02", 50),
    ("Lille", "2026-03", 70),
]
SANS_LILLE = [ligne for ligne in LIGNES if ligne[0] != "Lille"]

PAR_VILLE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"
PAR_MOIS = "SELECT mois, sum(ca) AS ca FROM ventes GROUP BY mois ORDER BY mois"
LILLE = "SELECT mois, sum(ca) AS ca FROM ventes WHERE ville = 'Lille' GROUP BY mois ORDER BY mois"
ANALYSES = {
    "ventes-par-ville": (PAR_VILLE, "CA par ville, en k€"),
    "ca-mensuel": (PAR_MOIS, "CA par mois, en k€"),
    "ca-lille": (LILLE, "CA de Lille par mois, en k€"),
}

# Textes sans nombre (hors années) : ils se vérifient quelles que soient les données.
DEMANDE: dict[str, Any] = {
    "titre": "Bilan mensuel",
    "sous_titre": "Premier trimestre 2026",
    "sections": [
        {
            "titre": "Ventes",
            "diapositives": [
                {
                    "analyse": "ventes-par-ville",
                    "titre": "Paris mène les ventes",
                    "sous_titre": "CA en k€",
                    "polarite": "HIGHER_IS_BETTER",
                    "commentaire": "Paris reste devant.",
                },
                {
                    "analyse": "ca-mensuel",
                    "titre": "Le CA reste stable",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
                {
                    "analyse": "ca-lille",
                    "titre": "Lille se maintient",
                    "sous_titre": "CA mensuel en k€",
                    "polarite": "HIGHER_IS_BETTER",
                },
            ],
        }
    ],
    "conclusion": ["Renforcer Lille"],
}


def csv_de(lignes: Sequence[Sequence[Any]]) -> bytes:
    f = io.StringIO()
    ecrivain = csv.writer(f)
    ecrivain.writerow(("ville", "mois", "ca"))
    ecrivain.writerows(lignes)
    return f.getvalue().encode("utf-8")


def texte_de(valeur: Any) -> str:
    return valeur if isinstance(valeur, str) else json.dumps(valeur, ensure_ascii=False)


class Projet:
    """Un projet `ventes` construit par l'interface publique, dans `racine`."""

    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.id = projets.creer_projet(racine, "Ventes")["id"]
        assert self.id == ID_PROJET

    @property
    def dossier(self) -> Path:
        return self.racine / "projets" / self.id

    def versions(self, support: str = SUPPORT) -> list[str]:
        dossier = self.dossier / "supports" / support
        return sorted(p.name for p in dossier.glob("v*")) if dossier.exists() else []

    def deposer(self, lignes: Sequence[Sequence[Any]]) -> None:
        projets.ajouter_source(self.racine, self.id, "ventes.csv", csv_de(lignes))

    def octets_analyses(self) -> dict[str, bytes]:
        analyses = self.dossier / "analyses"
        return {p.name: p.read_bytes() for p in sorted(analyses.iterdir()) if p.is_file()}


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def publie(racine: Path) -> Projet:
    """Projet `ventes` : source déposée, trois analyses calculées, `bilan-mensuel` v1 publié."""
    p = Projet(racine)
    p.deposer(LIGNES)
    for id_analyse, (sql, description) in ANALYSES.items():
        resultat = requetes.interroger(p.racine, p.id, sql, id_analyse, description)
        assert resultat.ok, resultat.texte
    publication = supports.composer(p.racine, p.id, DEMANDE)
    assert publication.ok, publication.texte
    return p


def test_sans_titre_l_automatisation_prend_celui_du_support_et_le_meme_id_la_remplace(publie):
    # Bug attrapé : `titre=None` donne un id vide ou `none`, ou une seconde création de même id
    # reçoit un suffixe `-2` au lieu de remplacer la première.
    creee = automatisations.creer(publie.racine, publie.id, SUPPORT)

    assert (creee["titre"], creee["id"]) == ("Bilan mensuel", "bilan-mensuel")

    automatisations.creer(publie.racine, publie.id, SUPPORT, titre="Bilan  mensuel")

    (automatisation,) = automatisations.lister(publie.racine, publie.id)
    assert automatisation["id"] == "bilan-mensuel"
    assert automatisation["titre"] == "Bilan  mensuel"


def test_le_rejeu_d_un_support_supprime_est_refuse_sans_le_recreer(publie):
    # Bug attrapé (spec 70) : le rejeu republie le support parti en corbeille, qui réapparaît
    # dans le projet avec une version neuve.
    automatisations.creer(publie.racine, publie.id, SUPPORT)
    projets.supprimer_support(publie.racine, publie.id, SUPPORT)

    with pytest.raises(ErreurProjet, match="Le support de cette automatisation a été supprimé"):
        automatisations.rejouer(publie.racine, publie.id, "bilan-mensuel")

    assert not (publie.dossier / "supports" / SUPPORT).exists()
    assert publie.versions() == []


def test_une_automatisation_inconnue_ou_sans_recette_est_refusee_sans_rien_creer(racine):
    # Bug attrapé : une automatisation absente donne une exception non prévue, la suppression
    # d'un id inconnu (ou d'un chemin `../`) passe en silence, ou une version publiée avant la
    # spec 14 (sans `rejeu.json`) donne une automatisation vide sans dire quoi faire.
    p = Projet(racine)
    v1 = p.dossier / "supports" / "ancien" / "v1"
    v1.mkdir(parents=True)
    fiche = {"support": "ancien", "version": 1, "titre": "Ancien", "diapositives": 1}
    (v1 / "fiche.json").write_text(json.dumps({**fiche, "avertissements": []}), encoding="utf-8")
    (v1 / "index.html").write_text("<!doctype html><html></html>", encoding="utf-8")

    with pytest.raises(ErreurProjet):
        automatisations.rejouer(p.racine, p.id, "inconnue")
    with pytest.raises(ErreurProjet):
        automatisations.supprimer(p.racine, p.id, "inconnue")
    with pytest.raises(ErreurProjet):
        automatisations.supprimer(p.racine, p.id, "../projet")
    with pytest.raises(ErreurProjet, match=r"(?i)recomposer"):
        automatisations.creer(p.racine, p.id, "ancien", version=1, titre="Ancien")

    assert automatisations.lister(p.racine, p.id) == []


def test_un_rejeu_s_arrete_sans_publier_sur_une_forme_changee_ou_une_requete_en_echec(publie):
    # Bug attrapé : seule la présence des colonnes est contrôlée (pas leur type), une table
    # supprimée passe le contrôle (aucune colonne à comparer), ou l'échec d'une requête est
    # ignoré et l'ancien CSV publié à sa place.
    automatisations.creer(publie.racine, publie.id, SUPPORT, version=1, titre="Bilan mensuel")

    # Colonne `ca` devenue du texte : arrêt avant tout calcul.
    publie.deposer([(v, m, "n/a") for v, m, _ in LIGNES])
    avant = publie.octets_analyses()
    type_change = automatisations.rejouer(publie.racine, publie.id, "bilan-mensuel")

    assert type_change["etat"] == "forme_changee", type_change
    (ecart,) = [texte_de(e) for e in type_change["ecarts"]]
    assert "ca" in ecart and "texte" in ecart and "nombre" in ecart
    assert publie.octets_analyses() == avant

    # Même forme, plus aucune ligne pour Lille : `ca-lille` ne renvoie rien, donc échoue.
    publie.deposer(SANS_LILLE)
    en_echec = automatisations.rejouer(publie.racine, publie.id, "bilan-mensuel")

    assert en_echec["etat"] == "requete_en_echec", en_echec
    assert en_echec["analyse"] == "ca-lille"
    assert isinstance(en_echec["message"], str) and en_echec["message"].strip()

    # Table attendue supprimée.
    projets.supprimer_source(publie.racine, publie.id, "ventes")
    absente = automatisations.rejouer(publie.racine, publie.id, "bilan-mensuel")

    assert absente["etat"] == "forme_changee", absente
    assert any("ventes" in texte_de(e) for e in absente["ecarts"])
    assert publie.versions() == ["v1"]
