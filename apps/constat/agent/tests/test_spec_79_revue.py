"""Spec 79, passes de relecture : un test par défaut trouvé après coup. Les aides sont celles de
test_spec_79.py, chargées par chemin (le module ne s'importe pas : mode importlib)."""

import copy
import importlib.util
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from constat import compositeur as compositeur_mod
from constat import config
from constat.projets import ecrire_json, lire_json

_CHEMIN = Path(__file__).with_name("test_spec_79.py")
_spec = importlib.util.spec_from_file_location("t79_aides", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t79_aides"] = t
_spec.loader.exec_module(t)


class Effet:
    """Un élément du script : la réponse, après un effet de bord (le projet change en route)."""

    def __init__(self, reponse: Any, fait: Callable[[], object]) -> None:
        self.reponse, self.fait = reponse, fait


@pytest.fixture(autouse=True)
def _script_a_effets(monkeypatch: pytest.MonkeyPatch) -> None:
    origine = t.Script.__next__

    def suivant(self: Any) -> Any:
        if self.elements and isinstance(self.elements[0], Effet):
            effet = self.elements.pop(0)
            effet.fait()
            return effet.reponse
        return origine(self)

    monkeypatch.setattr(t.Script, "__next__", suivant)


@pytest.fixture
def p(tmp_path: Path) -> Any:
    return t.creer_projet(tmp_path / "donnees")


@pytest.fixture
def actif(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)


def test_un_id_du_brouillon_qui_sort_du_dossier_des_analyses_n_est_pas_lu(
    p: Any, faux_modele: Callable[..., Any], actif: None
) -> None:
    # Bug attrapé : `analyse: "../secret"` lu hors de `analyses/` et envoyé au modèle.
    (p.dossier / "secret.csv").write_text("pivot\nmarqueur-secret-qzx\n", encoding="utf-8")
    brouillon = copy.deepcopy(t.BROUILLON)
    brouillon["sections"][0]["diapositives"][0]["analyse"] = "../secret"

    echange = t.lancer(p, faux_modele, t.proposer_plan(t.plan()), t.critique(), brouillon=brouillon)

    assert "marqueur-secret-qzx" not in echange.texte_compositeur()
    assert "pivot" not in echange.texte_compositeur()


def test_la_critique_tourne_quand_la_racine_passe_par_un_lien_symbolique(
    tmp_path: Path, faux_modele: Callable[..., Any], actif: None
) -> None:
    # Bug attrapé : `relative_to` sur une racine non résolue, graphe interrompu après le plan.
    reel = tmp_path / "reel"
    reel_p = t.creer_projet(reel)
    lien = tmp_path / "lien"
    lien.symlink_to(reel, target_is_directory=True)
    ps = t.Projet79(lien, reel_p.id)

    echange = t.lancer(ps, faux_modele, t.proposer_plan(t.plan()), t.critique())

    assert echange.appels_compositeur() == ["composer", "critique"]


def test_un_projet_devenu_sensible_en_route_ne_part_plus_vers_le_modele(
    p: Any, faux_modele: Callable[..., Any], actif: None
) -> None:
    # Bug attrapé : le contrôle sensible fait une fois, critique envoyée à un modèle non local.
    p2 = t.creer_projet(p.racine.parent / "autre")
    ps = t.lancer(
        p2,
        faux_modele,
        Effet(t.proposer_plan(t.plan()), lambda: _marquer(p2)),
        t.critique(),
    )
    assert ps.appels_compositeur() == ["composer"]


def _marquer(projet: Any) -> None:
    fichier = projet.dossier / "projet.json"
    ecrire_json(fichier, {**lire_json(fichier), "sensible": True})


def test_un_projet_supprime_pendant_le_tour_donne_le_refus_et_pas_une_exception(
    p: Any, faux_modele: Callable[..., Any], actif: None
) -> None:
    # Bug attrapé : `ErreurProjet` hors du try, l'outil lève au lieu de refuser.
    envoi = Effet(
        t.appels(("composer_support", copy.deepcopy(t.BROUILLON)), usage=(100, 10)),
        lambda: shutil.rmtree(p.dossier),
    )

    echange = t.lancer(p, faux_modele, envoi=envoi)  # type: ignore[arg-type]

    (message,) = echange.retours()
    assert message.status == "error"
    assert echange.appels_compositeur() == []


def test_le_modele_n_est_pas_cree_quand_le_budget_est_atteint(
    p: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : `choisir` crée le modèle avant le contrôle du budget.
    class Fabrique:
        appelee = False

        def choisir(self, racine: Path, state: Any) -> None:
            Fabrique.appelee = True

    monkeypatch.setattr(config, "BUDGET_COUT_PAR_FIL", 0, raising=False)
    monkeypatch.setattr(config, "BUDGET_TOKENS_PAR_FIL", 10, raising=False)
    from constat import requetes

    for i, (sql, d) in t.ANALYSES.items():
        assert requetes.interroger(p.racine, p.id, sql, i, d).ok

    sortie = compositeur_mod.composer(
        p.racine,
        p.id,
        copy.deepcopy(t.BROUILLON),
        state={"projet": p.id, "tokens": 50, "messages": []},
        fabrique=Fabrique(),  # type: ignore[arg-type]
        classifieur=None,
        documents=None,
        plusieurs=False,
    )

    assert Fabrique.appelee is False
    assert sortie.resultat.ok


def test_un_sql_derive_refuse_ne_consomme_pas_le_plafond_et_sa_correction_est_gardee(
    p: Any, faux_modele: Callable[..., Any], actif: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : l'essai raté compté au plafond, la révision qui corrige est refusée.
    monkeypatch.setattr(config, "MAX_ANALYSES_COMPOSITEUR", 1, raising=False)
    mauvaise = {**t.DERIVEE_LYON, "sql": "SELECT nom_inconnu FROM table_inconnue"}
    synthese = t.synthese_sur("ca-par-ville")
    premier = t.plan(t.D_VILLES, t.D_LYON, derivees=[mauvaise], synthese=synthese)
    revise = t.plan(
        {**t.D_VILLES, "titre": t.TITRE_REVISE},
        t.D_LYON,
        derivees=[t.DERIVEE_LYON],
        synthese=synthese,
    )

    echange = t.lancer(
        p, faux_modele, t.proposer_plan(premier), t.critique(t.REMARQUE), t.proposer_plan(revise)
    )

    assert p.fichiers_analyse("ca-lyon-mensuel") != []
    version = t.assert_publie_par_le_compositeur(echange)
    assert "ca-lyon-mensuel" in t.analyses_citees(version)


def test_un_id_ecrit_par_le_compositeur_et_redemande_a_un_autre_sql_garde_ses_diapositives(
    p: Any, faux_modele: Callable[..., Any], actif: None
) -> None:
    # Bug attrapé : le second SQL, refusé (id pris), fait retirer les diapositives de la première.
    autre = {**t.DERIVEE_LYON, "sql": t.SQL_PARIS}
    args = t.plan(
        t.D_VILLES,
        t.D_LYON,
        derivees=[t.DERIVEE_LYON, autre],
        synthese=t.synthese_sur("ca-par-ville"),
    )

    echange = t.lancer(p, faux_modele, t.proposer_plan(args), t.critique())

    version = t.assert_publie_par_le_compositeur(echange)
    assert "ca-lyon-mensuel" in t.analyses_citees(version)


def test_les_rejets_sont_dits_aussi_quand_le_chemin_direct_repli(
    p: Any, faux_modele: Callable[..., Any], actif: None
) -> None:
    # Bug attrapé : `rejets` perdus au repli (analyse dérivée refusée, jamais nommée).
    refusee = {"id": "pourquoi-x", "description": "Essai", "sql": t.SQL_LYON}
    echange = t.lancer(
        p,
        faux_modele,
        t.proposer_plan(t.plan(derivees=[refusee])),
        t.critique(t.REMARQUE),
        t.proposer_plan(t.plan_revise(titre="Paris pèse 999 k€ de ventes")),
    )

    t.assert_brouillon_publie_par_le_chemin_direct(echange)
    assert "pourquoi-x" in echange.retour()
