"""Spec 80 (le modèle se sert des leviers du support) : prompt système, retours d'outils et lecture
du plan du compositeur. Faux modèle, ni réseau ni clé.

Formes que la spec ne fixe pas et que ces tests fixent :
- le bloc du prompt s'intitule « Forme du support » et suit « Écriture d'un support » ;
- la phrase ajoutée à « Graphiques possibles » commence par « Une analyse à une seule mesure
  ouvrirait aussi : » et liste des noms de compositions ;
- spec 85 : le bloc « Forme du support » dit que le modèle décrit le fond et que le moteur choisit
  la forme ; la forme attendue d'une composition impossible (« <composition> demande … ») est dite
  dans le retour de l'outil quand l'utilisateur l'a demandée, sans refus ;
- la forme « réelle » relevée chez Haiku n'a pas pu être observée (les evals ne tournent pas ici) :
  les formes plausibles d'arguments de `proposer_plan` sont toutes lues, et un plan illisible est
  journalisé au niveau warning, sans valeur.

Les aides du compositeur sont celles de test_spec_79.py, chargées par chemin (mode importlib).
"""

import copy
import importlib.util
import json
import logging
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver

from constat import config, rendu, requetes
from constat.graph import build_agent
from constat.prompts import SYSTEM_PROMPT
from constat.tools import creer_outils

_CHEMIN = Path(__file__).with_name("test_spec_79.py")
_spec = importlib.util.spec_from_file_location("t79_aides_80", _CHEMIN)
assert _spec is not None and _spec.loader is not None
t: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["t79_aides_80"] = t
_spec.loader.exec_module(t)

PLAFOND_CONTEXTE_FIXE = 10_400  # décision 0037 (spec 112)
PLAFOND_CONTEXTE_FIXE_MESURE = 11_200  # mesure compilée active (décision 0037, spec 112)
OUVERTURE = "Une analyse à une seule mesure ouvrirait aussi : "


# --- Prompt système ------------------------------------------------------------------------------


@pytest.mark.parametrize("mesure_compilee", [False, True], ids=["mesure-coupee", "mesure-active"])
def test_le_contexte_fixe_reste_sous_son_plafond_avec_le_bloc_forme_du_support(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mesure_compilee: bool
) -> None:
    # Bug attrapé : le bloc ajouté sans rien retirer ailleurs : le contexte fixe passe le plafond
    # (la mesure compilée active ne laisse presque aucune marge).
    monkeypatch.setattr(config, "MESURE_COMPILEE", mesure_compilee, raising=False)
    schemas = [convert_to_openai_tool(o) for o in creer_outils(tmp_path)]

    taille = len(SYSTEM_PROMPT) + len(json.dumps(schemas, ensure_ascii=False))
    plafond = PLAFOND_CONTEXTE_FIXE_MESURE if mesure_compilee else PLAFOND_CONTEXTE_FIXE
    assert taille <= plafond, taille


def _bloc_forme_du_support() -> str:
    debut = SYSTEM_PROMPT.index("\nForme du support\n")
    fin = SYSTEM_PROMPT.index("\n\n", debut + 1)
    return SYSTEM_PROMPT[debut:fin]


def test_le_prompt_dit_que_le_moteur_choisit_la_forme_et_nomme_transformation_et_repeter_par() -> (
    None
):
    # Bug attrapé (spec 85) : le bloc pousse encore le modèle à nommer une composition ou un
    # gabarit (qu'il ne peut plus envoyer), ou oublie les leviers de fond qui lui restent.
    bloc = _bloc_forme_du_support()

    assert SYSTEM_PROMPT.index("Écriture d'un support") < SYSTEM_PROMPT.index(bloc)
    for levier in ("transformation", "repeter_par"):
        assert re.search(rf"(?<![a-z_]){levier}(?![a-z_])", bloc), levier
    for retire in ("composition", "gabarit"):
        assert not re.search(rf"(?<![a-z_]){retire}(?![a-z_])", bloc), retire
    assert "moteur" in bloc
    # Relecture du 2026-12-16 : le modèle écrit de tête la part qu'une transformation calcule.
    assert "n'en écris un chiffre que lu dans une analyse" in bloc
    assert "—" not in SYSTEM_PROMPT


def test_la_regle_du_calcul_en_sql_vaut_pour_les_reponses_pas_pour_les_supports() -> None:
    # Bug attrapé : « total, part… se calculent dans le SQL » sans réserve : le modèle écrit lui-même
    # parts, top 5 et reste dans une analyse large que la composition ne sait pas dessiner.
    chiffres = SYSTEM_PROMPT[SYSTEM_PROMPT.index("Chiffres\n") :].split("\n\n")[0]
    phrase = next(p for p in chiffres.split(".") if "dans le SQL" in p)
    assert "réponse" in phrase
    bloc = _bloc_forme_du_support()
    assert re.search(r"transformation, pas en SQL", bloc.replace("\n", " "))


# --- « Graphiques possibles » d'une analyse à plusieurs mesures ----------------------------------

SQL_DEUX_MESURES = (
    "SELECT ville AS lieu_vente, sum(ca) AS montant_total, count(*) AS nb_releves "
    "FROM ventes GROUP BY ville ORDER BY montant_total DESC"
)
SQL_UNE_MESURE = "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC"


def _retour_d_interroger(projet: Any, sql: str, faux_modele, appel_outil, reponse) -> str:
    modele = faux_modele(
        appel_outil("interroger", {"sql": sql, "id": "essai-80", "description": "Essai"}),
        reponse("Fait."),
    )
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)
    resultat = agent.invoke(
        {"messages": [{"role": "user", "content": "Calcule."}], "projet": projet.id},
        {"configurable": {"thread_id": "fil-80"}},
    )
    (message,) = [m for m in resultat["messages"] if isinstance(m, ToolMessage)]
    return str(message.content)


def test_plusieurs_mesures_la_ligne_dit_ce_qu_une_seule_mesure_ouvrirait_sans_nom_de_colonne(
    projet: Any, faux_modele, appel_outil, reponse
) -> None:
    # Bug attrapé : le modèle garde son analyse large (deux mesures) et se fait refuser l'anneau
    # ou le classement, faute de savoir qu'une analyse étroite les ouvrirait ; ou la phrase cite
    # les colonnes de l'analyse.
    texte = _retour_d_interroger(projet, SQL_DEUX_MESURES, faux_modele, appel_outil, reponse)

    derniere = texte.splitlines()[-1]
    assert derniere.startswith("Graphiques possibles : ")
    assert OUVERTURE in derniere and derniere.endswith(".")
    possibles, ouvertes = derniere.removeprefix("Graphiques possibles : ").split(OUVERTURE)
    noms = ouvertes.removesuffix(".").split(", ")
    assert set(noms) <= set(rendu.COMPOSITIONS)
    assert {"barres_classees", "anneau"} <= set(noms)
    assert not set(noms) & set(possibles.removesuffix(" ").removesuffix(".").split(", "))
    for colonne in ("lieu_vente", "montant_total", "nb_releves"):
        assert colonne not in derniere, colonne


def test_une_seule_mesure_la_ligne_n_ajoute_rien(
    projet: Any, faux_modele, appel_outil, reponse
) -> None:
    # Bug attrapé : la phrase ajoutée à toute analyse, même étroite (elle serait fausse).
    texte = _retour_d_interroger(projet, SQL_UNE_MESURE, faux_modele, appel_outil, reponse)

    assert OUVERTURE not in texte


# --- Refus COMPOSITION_IMPOSSIBLE ----------------------------------------------------------------

SQL_PAR_MOIS = (
    "SELECT mois AS periode_vente, sum(ca) AS montant_facture FROM ventes "
    "GROUP BY mois ORDER BY mois"
)


def test_un_camembert_impossible_est_explique_par_la_forme_attendue_sans_colonne_ni_valeur(
    projet: Any, faux_modele: Any, appel_outil: Any
) -> None:
    # Bug attrapé (spec 85) : le retour ne dit pas pourquoi le camembert demandé n'est pas
    # dessiné ; le modèle ne peut pas l'expliquer à l'utilisateur, ou la phrase cite les
    # colonnes et les valeurs de l'analyse.
    ecrite = requetes.interroger(projet.racine, projet.id, SQL_PAR_MOIS, "ca-par-mois", "CA")
    assert ecrite.ok, ecrite.texte
    demande = {
        "titre": "Bilan",
        "sections": [
            {
                "titre": "Ventes",
                "diapositives": [{"analyse": "ca-par-mois", "titre": "Le chiffre tient"}],
            }
        ],
        "conclusion": ["Suivre le chiffre"],
    }
    modele = faux_modele(appel_outil("composer_support", demande), AIMessage(content="Fait."))
    agent = build_agent(modele, InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(
        {
            "messages": [{"role": "user", "content": "Un camembert du CA par mois."}],
            "projet": projet.id,
        },
        {"configurable": {"thread_id": "fil-80-camembert"}},
    )

    (retour,) = [
        m
        for m in resultat["messages"]
        if isinstance(m, ToolMessage) and m.name == "composer_support"
    ]
    assert retour.status == "success", retour.content
    texte = str(retour.content)
    (forme,) = [ligne for ligne in texte.splitlines() if "anneau demande" in ligne]
    assert "anneau demande une catégorie, une mesure additive" in forme
    assert "2 à 6 parts" in forme
    csv = (projet.analyses / "ca-par-mois.csv").read_text(encoding="utf-8").splitlines()
    cellules = {c for ligne in csv[1:] for c in ligne.split(",")}
    for interdit in ("periode_vente", "montant_facture", *cellules):
        assert interdit not in texte, interdit


# --- Compositeur : le plan aux formes plausibles d'un modèle Anthropic ---------------------------


def _en_chaines(args: dict[str, Any]) -> dict[str, Any]:
    """Chaque liste imbriquée rendue en chaîne JSON, à chaque niveau."""
    sections = []
    for s in args["sections"]:
        diapositives = []
        for d in s["diapositives"]:
            d = dict(d)
            for cle in ("encadres", "points"):
                if cle in d:
                    d[cle] = json.dumps(d[cle], ensure_ascii=False)
            diapositives.append(d)
        sections.append({**s, "diapositives": json.dumps(diapositives, ensure_ascii=False)})
    return {"sections": json.dumps(sections, ensure_ascii=False)}


def _sans_polarite_avec_extras(args: dict[str, Any]) -> dict[str, Any]:
    copie = copy.deepcopy(args)
    for s in copie["sections"]:
        for d in s["diapositives"]:
            d["polarite"] = ["HIGHER_IS_BETTER"]  # mauvais type, et non hachable
            d["intention"] = "montrer"
            d["mesure"] = None
            d["transformation"] = ""
            for e in d.get("encadres") or []:
                e["libelle"] = "Chiffre clé"
    synthese = copie["sections"][0]["diapositives"][0]
    synthese["analyse"] = "ca-par-ville"
    return copie


def _deux_appels() -> AIMessage:
    sections = t.plan()["sections"]
    return t.appels(
        ("proposer_plan", {"sections": sections[:1]}),
        ("proposer_plan", {"sections": sections[1:]}),
        usage=(400, 80),
    )


def _deux_plans_entiers() -> AIMessage:
    return t.appels(("proposer_plan", t.plan()), ("proposer_plan", t.plan()), usage=(400, 80))


def _appel_invalide() -> AIMessage:
    return AIMessage(
        content="",
        invalid_tool_calls=[
            {
                "name": "proposer_plan",
                "args": json.dumps(t.plan(), ensure_ascii=False),
                "id": "appel-80-invalide",
                "error": "arguments illisibles",
                "type": "invalid_tool_call",
            }
        ],
        usage_metadata=t._usage((400, 80)),
    )


def _plan_dans_le_texte() -> AIMessage:
    corps = json.dumps(t.plan(), ensure_ascii=False)
    return t.texte(f"Voici le plan :\n```json\n{corps}\n```", usage=(400, 80))


@pytest.mark.parametrize(
    "reponse_plan",
    [
        pytest.param(lambda: t.proposer_plan(_en_chaines(t.plan())), id="listes-en-chaines-json"),
        pytest.param(
            lambda: t.proposer_plan({"sections": json.dumps(t.plan()["sections"])}),
            id="sections-en-chaine-json",
        ),
        pytest.param(
            lambda: t.proposer_plan(
                {"sections": "\n  " + json.dumps(t.plan()["sections"], indent=2) + "\n\n"}
            ),
            id="sections-en-chaine-json-entouree-d-espaces-et-de-retours",
        ),
        pytest.param(
            lambda: t.proposer_plan(
                {"sections": json.dumps(t.plan()["sections"]) + '", "analyses_derivees": "[]'}
            ),
            id="sections-en-chaine-suivie-du-reste-des-arguments",
        ),
        pytest.param(
            lambda: t.proposer_plan(
                {"sections": json.dumps(t.plan()["sections"]).replace("}]", "},]")}
            ),
            id="sections-en-chaine-avec-virgules-finales",
        ),
        pytest.param(
            lambda: t.proposer_plan({"sections": repr(t.plan()["sections"])}),
            id="sections-en-litteral-python",
        ),
        pytest.param(
            lambda: t.proposer_plan(
                {"sections": repr(t.plan()["sections"])[:-1] + ", {'titre': 'x', 'cle': true}]"}
            ),
            id="sections-guillemets-simples-et-true",
        ),
        pytest.param(
            lambda: t.proposer_plan({"plan": json.dumps(t.plan(), ensure_ascii=False)}),
            id="plan-enveloppe",
        ),
        pytest.param(_deux_appels, id="un-appel-par-section"),
        pytest.param(_deux_plans_entiers, id="deux-plans-entiers-le-premier-seul"),
        pytest.param(
            lambda: t.proposer_plan(_sans_polarite_avec_extras(t.plan())),
            id="polarite-absente-champs-en-trop-synthese-avec-analyse",
        ),
        pytest.param(_appel_invalide, id="arguments-illisibles-pour-le-fournisseur"),
        pytest.param(_plan_dans_le_texte, id="plan-ecrit-dans-le-texte"),
    ],
)
def test_un_plan_aux_formes_plausibles_d_un_modele_anthropic_est_lu(
    tmp_path: Path,
    faux_modele: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    reponse_plan: Callable[[], AIMessage],
) -> None:
    # Bug attrapé : des arguments imbriqués rendus en chaîne JSON, un plan enveloppé, en deux appels,
    # sans polarité, ou hors de l'appel d'outil : jugé illisible, le brouillon part par le chemin
    # direct. Formes plausibles, pas relevées : l'eval du 2026-12-16 (0/5) n'avait pas de journal.
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")

    echange = t.lancer(p, faux_modele, reponse_plan(), t.critique())

    version = t.assert_publie_par_le_compositeur(echange)
    assert t.rejeu(version)["gabarits"]["sections[0].diapositives[0]"] == "synthese"
    assert t.titres(version) == [t.TITRE_SYNTHESE, t.D_VILLES["titre"], t.D_MOIS["titre"]]


def test_la_polarite_vient_du_projet_pas_du_brouillon(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : une polarité inventée par un modèle (plan ou brouillon) publiée. Spec 85 : la
    # polarité est celle que le projet connaît pour la mesure, sinon neutre.
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")
    brouillon = copy.deepcopy(t.BROUILLON)
    brouillon["sections"][0]["diapositives"][0]["polarite"] = "LOWER_IS_BETTER"
    args = _sans_polarite_avec_extras(t.plan())

    echange = t.lancer(p, faux_modele, t.proposer_plan(args), t.critique(), brouillon=brouillon)

    version = t.assert_publie_par_le_compositeur(echange)
    polarites = {
        d.get("analyse"): d["polarite"] for d in t.diapositives(t.demande_publiee(version))
    }
    assert polarites["ca-par-ville"] == "NEUTRAL_CATEGORICAL"
    assert polarites["ca-mensuel"] == "NEUTRAL_CATEGORICAL"


def test_une_chaine_json_illisible_est_journalisee_avec_l_erreur_sans_contenu(
    tmp_path: Path,
    faux_modele: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Bug attrapé (eval du 2026-12-16) : « str-json » sans dire pourquoi la chaîne ne se lit pas,
    # ou un journal qui recopie la chaîne (titres, nombres du projet).
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")
    cassee = '[{"titre": "Paris porte 420", "diapositives": [{"titre": "Lyon progre'

    with caplog.at_level(logging.WARNING, logger="constat.compositeur"):
        echange = t.lancer(p, faux_modele, t.proposer_plan({"sections": cassee}))

    t.assert_brouillon_publie_par_le_chemin_direct(echange)
    (trace,) = [r.getMessage() for r in caplog.records if "Plan du compositeur" in r.getMessage()]
    diagnostic = json.loads(trace.split(" : ", 1)[1])
    (forme,) = diagnostic["forme"]
    assert re.fullmatch(r"str-json\(Unterminated string starting at@\d+/\d+\)", forme["sections"])
    for interdit in ("Paris", "420", "Lyon"):
        assert interdit not in trace, interdit


def test_un_plan_illisible_est_journalise_avec_sa_forme_sans_valeur(
    tmp_path: Path,
    faux_modele: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Bug attrapé : un plan illisible sans trace (rien pour comprendre l'eval à 0/5), ou une trace
    # qui recopie le texte du modèle (données du projet dans le journal).
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")
    secret = "Paris porte 420 de chiffre"

    with caplog.at_level(logging.WARNING, logger="constat.compositeur"):
        echange = t.lancer(p, faux_modele, t.proposer_plan({"sections": secret, "Lyon": 310}))

    t.assert_brouillon_publie_par_le_chemin_direct(echange)
    (trace,) = [r.getMessage() for r in caplog.records if "Plan du compositeur" in r.getMessage()]
    assert "illisible" in trace
    diagnostic = json.loads(trace.split(" : ", 1)[1])
    assert diagnostic["forme"] == [{"sections": "str", "?1": "int"}]
    assert diagnostic["appels"] == ["proposer_plan"]
    assert {"arret", "invalides", "texte", "erreurs"} <= set(diagnostic)
    for interdit in (secret, "Paris", "Lyon", "310"):
        assert interdit not in trace, interdit


# --- Compositeur : un plan refusé à la publication passe par la révision -------------------------


def test_un_plan_refuse_a_l_essai_est_revise_avec_le_refus_puis_publie_par_le_compositeur(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé (eval du 2026-12-16, 6 replis sur 8) : un plan au nombre introuvable fait
    # publier le brouillon par le chemin direct, sans que la révision ait vu le refus ; ou la
    # critique payée sur un support que rien ne publie ; ou plus de trois appels.
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")
    refuse = t.plan({**t.D_VILLES, "titre": "Paris pèse 999 k€ de ventes"}, t.D_MOIS)

    echange = t.lancer(p, faux_modele, t.proposer_plan(refuse), t.proposer_plan(t.plan()))

    assert echange.appels_compositeur() == ["composer", "composer"]
    revision = echange.messages_compositeur()[1]
    donnees = "\n".join(t._texte_de(m) for m in revision)
    assert "Refus de la publication" in donnees and "999" in donnees
    version = t.assert_publie_par_le_compositeur(echange)
    assert "999" not in json.dumps(t.demande_publiee(version), ensure_ascii=False)


def test_une_revision_encore_refusee_fait_publier_le_brouillon(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : une boucle de révisions (appels au-delà du budget), ou le plan refusé publié.
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")
    refuse = t.plan({**t.D_VILLES, "titre": "Paris pèse 999 k€ de ventes"}, t.D_MOIS)

    echange = t.lancer(p, faux_modele, t.proposer_plan(refuse), t.proposer_plan(refuse))

    assert echange.appels_compositeur() == ["composer", "composer"]
    t.assert_brouillon_publie_par_le_chemin_direct(echange)


def test_le_journal_dit_pourquoi_une_diapositive_est_ecartee_sans_valeur(
    tmp_path: Path,
    faux_modele: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Bug attrapé : « value_error » seul (eval du 2026-12-16) : impossible de savoir quelle règle
    # écarte la diapositive ; ou le journal recopie le message pydantic, qui peut porter une valeur.
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    p = t.creer_projet(tmp_path / "donnees")
    double = {**t.D_MOIS, "analyses": ["ca-par-ville", "ca-mensuel"]}  # analyse et analyses

    with caplog.at_level(logging.WARNING, logger="constat.compositeur"):
        t.lancer(p, faux_modele, t.proposer_plan(t.plan(t.D_VILLES, double)), t.critique())

    (trace,) = [r.getMessage() for r in caplog.records if "compositeur retouché" in r.getMessage()]
    erreurs = json.loads(trace.split(" : ", 1)[1])["erreurs"]
    assert "sections.1.diapositives.1:value_error:analyse_et_analyses" in erreurs
    for erreur in erreurs:  # chemin, type, code fixe : aucun texte libre
        assert re.fullmatch(r"[a-z_0-9.?]+:[a-z_]+(:[a-z_]+)?", erreur), erreur
    for interdit in ("ca-mensuel", "ca-par-ville", "pas les deux", "Value error"):
        assert interdit not in trace, interdit


# --- Relecture du 2026-12-16 ---------------------------------------------------------------------


def _actif(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setattr(config, "COMPOSITEUR", True, raising=False)
    return t.creer_projet(tmp_path / "donnees")


def _donnees_de_la_revision(echange: Any) -> str:
    return "\n".join(t._texte_de(m) for m in echange.messages_compositeur()[-1])


def test_deux_appels_qui_se_recoupent_ne_se_mettent_pas_bout_a_bout(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : deux plans entiers sans synthèse mis bout à bout : chaque diapositive en double.
    p = _actif(monkeypatch, tmp_path)
    plan = t.plan(t.D_VILLES, t.D_MOIS)
    plan["sections"] = plan["sections"][1:]
    double = t.appels(("proposer_plan", plan), ("proposer_plan", copy.deepcopy(plan)))

    echange = t.lancer(p, faux_modele, double, t.critique())

    assert t.titres(t.seule_version(p)) == [t.D_VILLES["titre"], t.D_MOIS["titre"]]
    assert len(t.ligne_qui_dit(echange.retour(), "compositeur")) == 1


def _avec_double_source(d: dict[str, Any]) -> dict[str, Any]:
    return {**d, "analyses": ["ca-par-ville", "ca-mensuel"]}  # `analyse` et `analyses`


def test_une_diapositive_ecartee_est_passee_a_la_revision_qui_la_corrige(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : la diapositive écartée perdue sans que la révision la voie ; ou la ligne
    # « écartés » restée dans le texte alors que la révision a tout repris.
    p = _actif(monkeypatch, tmp_path)
    abime = t.plan(
        t.D_VILLES, _avec_double_source(t.D_MOIS), synthese=t.synthese_sur("ca-par-ville")
    )

    echange = t.lancer(
        p, faux_modele, t.proposer_plan(abime), t.critique(), t.proposer_plan(t.plan())
    )

    assert echange.appels_compositeur() == ["composer", "critique", "composer"]
    donnees = _donnees_de_la_revision(echange)
    assert "Diapositives du plan écartées" in donnees
    assert "sections.1.diapositives.1:value_error:analyse_et_analyses" in donnees
    version = t.assert_publie_par_le_compositeur(echange)
    assert t.titres(version) == [t.TITRE_SYNTHESE, t.D_VILLES["titre"], t.D_MOIS["titre"]]
    assert "écarté" not in echange.retour()


def test_plus_de_la_moitie_du_plan_ecartee_fait_publier_le_brouillon_sans_ligne_d_ecart(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : un support réduit à une diapositive publié comme mise en scène ; ou le
    # brouillon publié avec une ligne sur un plan qu'il ne contient pas.
    p = _actif(monkeypatch, tmp_path)
    abime = t.plan(_avec_double_source(t.D_VILLES), _avec_double_source(t.D_MOIS))

    echange = t.lancer(p, faux_modele, t.proposer_plan(abime))

    assert echange.appels_compositeur() == ["composer"]
    t.assert_brouillon_publie_par_le_chemin_direct(echange)
    assert "écarté" not in echange.retour()


def test_une_composition_inconnue_retiree_est_journalisee_par_un_code_fixe(
    tmp_path: Path,
    faux_modele: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Bug attrapé : une composition inventée retirée en silence (rien dans le journal).
    p = _actif(monkeypatch, tmp_path)
    plan = t.plan({**t.D_VILLES, "composition": "radar_qzx"}, t.D_MOIS)

    with caplog.at_level(logging.WARNING, logger="constat.compositeur"):
        t.lancer(p, faux_modele, t.proposer_plan(plan), t.critique())

    trace = "\n".join(r.getMessage() for r in caplog.records)
    assert "sections.1.diapositives.0.composition:valeur_inconnue" in trace
    assert "radar_qzx" not in trace


def test_un_point_qui_commence_par_du_json_reste_un_texte(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : « ["Paris"] reste en tête » lu comme une liste : la synthèse écartée.
    p = _actif(monkeypatch, tmp_path)
    synthese = t.synthese_sur("ca-par-ville", "ca-mensuel")
    synthese["points"] = ['["Paris"] reste en tête', "Le chiffre d'affaires tient"]

    echange = t.lancer(p, faux_modele, t.proposer_plan(t.plan(synthese=synthese)), t.critique())

    version = t.assert_publie_par_le_compositeur(echange)
    premiere = t.diapositives(t.demande_publiee(version))[0]
    assert premiere["points"][0] == '["Paris"] reste en tête'


def test_les_reparations_du_json_ne_touchent_pas_les_textes(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : « , ] » retiré et « null » remplacé jusque dans les titres.
    p = _actif(monkeypatch, tmp_path)
    villes = {**t.D_VILLES, "titre": "Paris devance les Villes, ] du réseau"}
    mois = {**t.D_MOIS, "titre": "Le taux null baisse au trimestre"}
    sections = t.plan(villes, mois)["sections"]
    virgules = json.dumps(sections, ensure_ascii=False).replace("}]", "},]")
    litteral = repr(sections)[:-1] + ", {'titre': 'x', 'diapositives': [], 'cle': true}]"

    for chaine in (virgules, litteral):
        echange = t.lancer(p, faux_modele, t.proposer_plan({"sections": chaine}), t.critique())
        version = t.assert_publie_par_le_compositeur(echange)
        assert t.titres(version)[1:] == [villes["titre"], mois["titre"]]
        p = _actif(monkeypatch, tmp_path / f"autre-{len(chaine)}")


def test_le_refus_reinjecte_donne_la_voie_du_compositeur(
    tmp_path: Path, faux_modele: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bug attrapé : le compositeur invité à « calculer avec interroger », un outil qu'il n'a pas.
    # Spec 85 : une composition ne refuse plus ; le refus vient d'un nombre introuvable.
    p = _actif(monkeypatch, tmp_path)
    impossible = t.plan(t.D_VILLES, {**t.D_MOIS, "commentaire": "Le taux atteint 987654."})

    echange = t.lancer(p, faux_modele, t.proposer_plan(impossible), t.proposer_plan(t.plan()))

    donnees = _donnees_de_la_revision(echange)
    assert "Refus de la publication" in donnees
    assert "ajoute dans analyses_derivees une analyse" in donnees
    assert "calcule avec interroger" not in donnees
    assert "`interroger` pour le calculer" not in donnees
    t.assert_publie_par_le_compositeur(echange)


def test_une_chaine_trop_profonde_est_journalisee_par_un_code_fixe(
    tmp_path: Path,
    faux_modele: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Bug attrapé : une RecursionError qui interrompt la lecture sans dire pourquoi.
    p = _actif(monkeypatch, tmp_path)
    profonde = "[" * 100_000 + "]" * 100_000

    with caplog.at_level(logging.WARNING, logger="constat.compositeur"):
        echange = t.lancer(p, faux_modele, t.proposer_plan({"sections": profonde}))

    t.assert_brouillon_publie_par_le_chemin_direct(echange)
    assert any("str-json(trop profond)" in r.getMessage() for r in caplog.records)
