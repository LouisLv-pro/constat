"""Spec 08 : relations entre les sources d'un projet (`constat.relations`), sans modèle.

Le code propose une relation au dépôt quand le nom d'une colonne correspond à la clé d'une autre
table (même nom sans casse ni accent, `x_id`, `id_x` ou `code_x`), que la cible est une clé (sans
doublon ni manquant), que les types concordent et que la part des valeurs incluses atteint
`SEUIL_INCLUSION_RELATION`. L'utilisateur confirme ou écarte ; son choix survit au dépôt suivant.
"""

from pathlib import Path
from typing import Any

import pytest

from constat import config, projets, relations
from constat.projets import ErreurProjet

CSV_VILLES = b"id,nom_ville\n1,Paris\n2,Lyon\n3,Lille\n4,Nantes\n"
CSV_VENTES_VILLES = (
    b"ville_id,mois,ca\n"
    b"1,2026-01,10\n1,2026-02,10\n2,2026-01,20\n2,2026-02,20\n3,2026-01,30\n4,2026-01,30\n"
)
RELATION = {"de": "ventes.ville_id", "vers": "villes.id"}


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    return tmp_path / "donnees"


@pytest.fixture
def seuil_relation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "SEUIL_INCLUSION_RELATION", 0.9, raising=False)


def creer(racine: Path, nom: str = "Ventes", sources: dict[str, bytes] | None = None) -> str:
    """Projet neuf (id dérivé du nom) et ses sources, déposées par `ajouter_source`."""
    id_projet = projets.creer_projet(racine, nom)["id"]
    for table, contenu in (sources or {}).items():
        projets.ajouter_source(racine, id_projet, f"{table}.csv", contenu)
    return id_projet


def instantane(chemin: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def trouver(liste: list[dict[str, Any]], de: str, vers: str) -> list[dict[str, Any]]:
    return [r for r in liste if r.get("de") == de and r.get("vers") == vers]


def ventes_vers(ids: range) -> bytes:
    """`ventes(ville_id, ca)` : chaque id deux fois (A a des doublons, donc `n-1`)."""
    lignes = [f"{i},{10 * (i % 3 + 1)}" for i in ids for _ in range(2)]
    return ("ville_id,ca\n" + "\n".join(lignes) + "\n").encode()


def villes_de(ids: list[int]) -> bytes:
    return ("id,nom_ville\n" + "\n".join(f"{i},V{i}" for i in ids) + "\n").encode()


# --- Proposition au dépôt -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sources", "de", "vers", "cardinalite"),
    [
        pytest.param(
            {"villes": CSV_VILLES, "ventes": CSV_VENTES_VILLES},
            "ventes.ville_id",
            "villes.id",
            "n-1",
            id="x_id-vers-id-d-une-table-au-pluriel",
        ),
        pytest.param(
            {"villes": CSV_VILLES, "fiches": b"ville_id,surface\n1,10\n2,20\n3,30\n4,40\n"},
            "fiches.ville_id",
            "villes.id",
            "1-1",
            id="cle-sans-doublon-1-1",
        ),
        pytest.param(
            {
                "clients": b"code,nom_client\nC1,Alpha\nC2,Beta\nC3,Gamma\n",
                "commandes": b"code_client,ca\nC1,10\nC1,20\nC2,10\nC3,20\n",
            },
            "commandes.code_client",
            "clients.code",
            "n-1",
            id="code_x-vers-code-d-une-table-x",
        ),
        pytest.param(
            {
                "zones": b"region,surface\nNord,10\nSud,20\nEst,30\n",
                "ventes": "Région,ca\nNord,10\nNord,20\nSud,10\nEst,20\n".encode(),
            },
            "ventes.Région",
            "zones.region",
            "n-1",
            id="meme-nom-sans-casse-ni-accent",
        ),
    ],
)
def test_une_colonne_dont_le_nom_designe_la_cle_d_une_autre_table_est_proposee_avec_sa_cardinalite(
    racine, seuil_relation, sources, de, vers, cardinalite
):
    # Bug attrapé : un motif de nom oublié (`code_x`, pluriel, casse ou accent), ou une clé sans
    # doublon rangée `n-1` au lieu de `1-1`.
    id_projet = creer(racine, sources=sources)

    proposees = relations.proposer(racine, id_projet)

    assert trouver(proposees, de, vers) == [
        {"de": de, "vers": vers, "cardinalite": cardinalite, "statut": "proposee"}
    ]


@pytest.mark.parametrize(
    ("sources", "de", "vers"),
    [
        pytest.param(
            {"villes": villes_de([1, 2, 2, 3, 4]), "ventes": CSV_VENTES_VILLES},
            "ventes.ville_id",
            "villes.id",
            id="cible-avec-un-doublon",
        ),
        pytest.param(
            {"villes": b"id,nom_ville\n1,P\n2,L\n,X\n3,Li\n4,N\n", "ventes": CSV_VENTES_VILLES},
            "ventes.ville_id",
            "villes.id",
            id="cible-avec-un-manquant",
        ),
        # ventes.ville_id est du texte (une valeur `x`) ; comparées en texte, 9 valeurs sur 10
        # existent dans villes.id (nombre) : seule la règle du type l'écarte.
        pytest.param(
            {
                "villes": villes_de(list(range(1, 10))),
                "ventes": (
                    "ville_id,ca\n"
                    + "\n".join(f"{v},10" for v in [str(i) for i in range(1, 10) for _ in "ab"])
                    + "\nx,10\n"
                ).encode(),
            },
            "ventes.ville_id",
            "villes.id",
            id="types-differents",
        ),
        # `quantite` (1 à 4, répétées) est entièrement incluse dans villes.id, mais son nom ne
        # correspond pas.
        pytest.param(
            {"villes": CSV_VILLES, "stocks": b"quantite,mois\n1,a\n1,b\n2,a\n3,a\n4,b\n"},
            "stocks.quantite",
            "villes.id",
            id="nom-sans-correspondance",
        ),
    ],
)
def test_une_colonne_qui_ne_remplit_pas_une_condition_n_est_pas_reliee(
    racine, seuil_relation, sources, de, vers
):
    # Bug attrapé : une cible qui n'est pas une clé (doublon, manquant), deux types différents ou
    # deux noms sans rapport reliés quand même parce que les valeurs se recouvrent.
    id_projet = creer(racine, sources=sources)

    assert trouver(relations.proposer(racine, id_projet), de, vers) == []


def test_le_seuil_d_inclusion_est_atteint_a_la_borne_exacte_et_se_regle(racine, monkeypatch):
    # Bug attrapé : `<` et `<=` confondus (9 valeurs sur 10 sous un seuil de 0,9 refusées), ou un
    # seuil figé qui ne lit pas `SEUIL_INCLUSION_RELATION` à l'appel.
    monkeypatch.setattr(config, "SEUIL_INCLUSION_RELATION", 0.9, raising=False)
    neuf_sur_dix = creer(
        racine,
        "Neuf sur dix",
        {"villes": villes_de(list(range(1, 10))), "ventes": ventes_vers(range(1, 11))},
    )
    huit_sur_dix = creer(
        racine,
        "Huit sur dix",
        {"villes": villes_de(list(range(1, 9))), "ventes": ventes_vers(range(1, 11))},
    )

    assert len(trouver(relations.proposer(racine, neuf_sur_dix), **RELATION)) == 1
    assert trouver(relations.proposer(racine, huit_sur_dix), **RELATION) == []
    assert trouver(relations.lire_relations(racine, huit_sur_dix), **RELATION) == []

    monkeypatch.setattr(config, "SEUIL_INCLUSION_RELATION", 0.5, raising=False)

    assert len(trouver(relations.proposer(racine, huit_sur_dix), **RELATION)) == 1


# --- Décision de l'utilisateur ------------------------------------------------------------------


@pytest.mark.parametrize("statut", ["ecartee", "confirmee"])
def test_une_relation_decidee_par_l_utilisateur_garde_son_statut_au_depot_suivant(
    racine, seuil_relation, statut
):
    # Bug attrapé : le dépôt suivant remplace une relation écartée ou confirmée par une proposée
    # (l'utilisateur doit refaire son choix à chaque dépôt).
    id_projet = creer(racine, sources={"villes": CSV_VILLES, "ventes": CSV_VENTES_VILLES})
    relations.definir_relations(
        racine, id_projet, [{**RELATION, "cardinalite": "n-1", "statut": statut}]
    )

    projets.ajouter_source(racine, id_projet, "ventes.csv", CSV_VENTES_VILLES)

    assert trouver(relations.lire_relations(racine, id_projet), **RELATION) == [
        {**RELATION, "cardinalite": "n-1", "statut": statut}
    ]


@pytest.mark.parametrize("de", ["ventes.inconnue", "clients.id", "ville_id"])
def test_definir_relations_refuse_une_colonne_inconnue_et_n_ecrit_rien(racine, seuil_relation, de):
    # Bug attrapé : une colonne absente, une table inconnue ou une référence sans `table.` acceptée
    # (le contexte inviterait à joindre une colonne qui n'existe pas).
    id_projet = creer(racine, sources={"villes": CSV_VILLES, "ventes": CSV_VENTES_VILLES})
    dossier = racine / "projets" / id_projet
    avant = instantane(dossier)

    with pytest.raises(ErreurProjet):
        relations.definir_relations(
            racine,
            id_projet,
            [{"de": de, "vers": "villes.id", "cardinalite": "n-1", "statut": "confirmee"}],
        )

    assert instantane(dossier) == avant
