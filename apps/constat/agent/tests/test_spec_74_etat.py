"""Spec 74, relecture croisée : les avertissements classés d'`interroger` sont aussi une clé d'état
(`avertissements_outils`, par id d'appel). Le SDK de l'interface reconstruit le message d'outil
reçu en flux sans son `artifact` : la clé d'état, lue dans `stream.values`, ne se perd pas."""

import csv
import io
from collections.abc import Sequence
from pathlib import Path

from langchain_core.messages import ToolMessage

from constat import projets, relations
from constat.graph import build_agent

SQL = (
    "SELECT v.ville, sum(v.ca) AS ca FROM ventes v "
    "JOIN livraisons l ON l.vente_id = v.id GROUP BY v.ville"
)


def _csv(entete: Sequence[str], lignes: Sequence[Sequence[object]]) -> bytes:
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    w.writerow(entete)
    w.writerows(lignes)
    return f.getvalue().encode("utf-8")


def test_la_cle_d_etat_porte_les_avertissements_classes_par_id_d_appel(
    tmp_path: Path, faux_modele, appel_outil, reponse
):
    # Bug attrapé : l'interface n'a que `artifact`, que le SDK perd au flux : l'étape se replie
    # et « Voir l'avertissement » disparaît pour une vraie jointure qui démultiplie.
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Jointure")["id"]
    villes = [[1, "Paris", "IDF"], [2, "Lyon", "ARA"]]
    ventes = [[i, 1 if i <= 6 else 2, "Paris" if i <= 6 else "Lyon", 100 + i] for i in range(1, 12)]
    livraisons = [[i, v, 5 + i] for i, v in enumerate([1, 1, 2, 2, 3, 3, 4, 4], 1)]
    for table, entete, lignes in (
        ("villes", ["id", "nom", "region"], villes),
        ("ventes", ["id", "ville_id", "ville", "ca"], ventes),
        ("livraisons", ["id", "vente_id", "poids"], livraisons),
    ):
        projets.ajouter_source(racine, id_projet, f"{table}.csv", _csv(entete, lignes))
    relations.definir_relations(
        racine,
        id_projet,
        [
            {
                "de": "ventes.ville_id",
                "vers": "villes.id",
                "cardinalite": "n-1",
                "statut": "confirmee",
            }
        ],
    )
    agent = build_agent(
        faux_modele(
            appel_outil("interroger", {"sql": SQL, "id": "joint", "description": "CA"}),
            reponse("Voici."),
        ),
        racine=racine,
    )

    sortie = agent.invoke(
        {"messages": [{"role": "user", "content": "CA par ville"}], "projet": id_projet}
    )

    (message,) = [m for m in sortie["messages"] if isinstance(m, ToolMessage)]
    assert message.artifact is not None
    assert sortie["avertissements_outils"] == {
        message.tool_call_id: message.artifact["avertissements"]
    }
    assert any(
        a["code"] == "JOINTURE_DEMULTIPLIE" and a["classe"] == "demontre"
        for a in message.artifact["avertissements"]
    )
