"""`constat.resultat` : nettoyage des chemins de tout message qui sort vers le modèle ou
l'interface (spec 07)."""

from pathlib import Path

from constat.resultat import sans_chemins

DOSSIER_PERSONNEL = "[dossier personnel]"


def chemins_de(dossier: Path) -> list[str]:
    return sorted({str(dossier), str(dossier.resolve())})


def sans_chemin(texte: str, *dossiers: Path) -> bool:
    return all(chemin not in texte for d in dossiers for chemin in chemins_de(d))


def test_r17_le_dossier_des_donnees_sous_le_dossier_personnel_garde_son_libelle():
    # Bug attrapé : le dossier personnel est remplacé avant le dossier des données (plus long),
    # « [dossier personnel]/.constat-essai-r17 » sort et révèle l'emplacement des données.
    racine = Path.home() / ".constat-essai-r17"
    texte = f"Fichier {racine / 'projets' / 'ventes' / 'marque.json'} illisible"

    nettoye = sans_chemins(texte, racine)

    assert ".constat-essai-r17" not in nettoye, nettoye
    assert DOSSIER_PERSONNEL not in nettoye, nettoye
    assert sans_chemin(nettoye, Path.home()), nettoye
    assert "marque.json illisible" in nettoye


def test_r17_sans_chemins_retire_le_dossier_personnel():
    # Bug attrapé : une trace d'erreur sous le dossier personnel (cache d'un outil) sort avec le
    # nom de l'utilisateur.
    texte = f"Erreur dans {Path.home() / '.npm/x/cli.js'} ligne 12"

    nettoye = sans_chemins(texte)

    assert sans_chemin(nettoye, Path.home()), nettoye
    assert DOSSIER_PERSONNEL in nettoye
    assert nettoye.endswith("ligne 12")
