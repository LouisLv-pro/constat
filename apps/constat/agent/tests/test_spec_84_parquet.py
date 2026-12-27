"""Spec 84 : un Parquet peut dépasser `MAX_LIGNES_CLASSEUR` (200 000) et va jusqu'à
`MAX_LIGNES_PARQUET` (2 000 000). Les feuilles .xlsx gardent leur plafond."""

import tempfile
from pathlib import Path

import duckdb
import pytest

from constat import config, projets
from constat.projets import ErreurProjet


def parquet_de(n: int) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        chemin = Path(tmp) / "source.parquet"
        con = duckdb.connect(":memory:")
        try:
            con.execute(
                f"COPY (SELECT i AS id, i * 2 AS valeur FROM range({n}) t(i)) "
                f"TO '{chemin.as_posix()}' (FORMAT parquet)"
            )
        finally:
            con.close()
        return chemin.read_bytes()


def test_un_parquet_au_dela_de_max_lignes_parquet_est_refuse(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_LIGNES_PARQUET", 10_000)
    racine = tmp_path / "donnees"
    fiche = projets.creer_projet(racine, "Test parquet")

    with pytest.raises(ErreurProjet, match="trop long"):
        projets.ajouter_source(racine, fiche["id"], "donnees.parquet", parquet_de(10_001))


def test_un_parquet_de_250_000_lignes_passe_avec_le_defaut(tmp_path):
    racine = tmp_path / "donnees"
    fiche = projets.creer_projet(racine, "Test parquet")

    source = projets.ajouter_source(racine, fiche["id"], "donnees.parquet", parquet_de(250_000))

    assert source["lignes"] == 250_000
    assert source["origine"]["format"] == "parquet"
