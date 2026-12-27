"""Résultat d'une fonction appelée par un outil du modèle (spec 02), et nettoyage des chemins
de tout message qui sort vers le modèle ou l'interface (spec 07)."""

import contextlib
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LIBELLE_DONNEES = "[dossier des données]"
LIBELLE_TRAVAIL = "[dossier de travail]"
LIBELLE_TEMPORAIRE = "[dossier temporaire]"
LIBELLE_PERSONNEL = "[dossier personnel]"


@dataclass(frozen=True)
class Resultat:
    """`ok` : réussite ; `texte` : ce que lit le modèle ; `fiche` : fiche du support publié ;
    `avertissements` (spec 74) : ceux d'`interroger`, classés (`{code, classe, phrase, detail}`),
    pour l'interface (champ `artifact` du message d'outil, jamais pour le modèle)."""

    ok: bool
    texte: str
    fiche: dict[str, Any] | None = None
    avertissements: list[dict[str, str]] | None = None


def _formes(dossier: Path) -> set[str]:
    """Le chemin tel quel et résolu (`/var` et `/private/var` sur macOS), sans `/` final."""
    formes = {str(dossier)}
    with contextlib.suppress(OSError):
        formes.add(str(dossier.resolve()))
    return {f.rstrip("/") for f in formes if f.rstrip("/")}


def sans_chemins(texte: str, racine: Path | None = None, travail: Path | None = None) -> str:
    """Remplace le dossier des données, le dossier de travail, le dossier temporaire du système
    et le dossier personnel par un libellé neutre. À appliquer avant toute coupe du message.

    Le plus long chemin d'abord : le dossier de travail est sous la racine, et la racine peut
    être sous le dossier temporaire (tests) ou sous le dossier personnel (`~/.constat`).
    """
    remplacements: dict[str, str] = {}
    with contextlib.suppress(RuntimeError, KeyError):
        remplacements.update(dict.fromkeys(_formes(Path.home()), LIBELLE_PERSONNEL))
    for dossier, libelle in (
        (Path(tempfile.gettempdir()), LIBELLE_TEMPORAIRE),
        (racine, LIBELLE_DONNEES),
        (travail, LIBELLE_TRAVAIL),
    ):
        if dossier is not None:
            remplacements.update(dict.fromkeys(_formes(Path(dossier)), libelle))
    for chemin in sorted(remplacements, key=len, reverse=True):
        texte = texte.replace(chemin, remplacements[chemin])
    return texte


def nettoye(resultat: Resultat, racine: Path) -> Resultat:
    """Le même résultat, texte et avertissements de la fiche sans chemin du poste."""
    fiche = resultat.fiche
    if fiche is not None and isinstance(fiche.get("avertissements"), list):
        fiche = {
            **fiche,
            "avertissements": [sans_chemins(str(a), racine) for a in fiche["avertissements"]],
        }
    classes = resultat.avertissements
    if classes is not None:
        classes = [
            {k: sans_chemins(v, racine) if k == "detail" else v for k, v in a.items()}
            for a in classes
        ]
    return Resultat(resultat.ok, sans_chemins(resultat.texte, racine), fiche, classes)
