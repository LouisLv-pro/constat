"""Spec 18 (skills et commandes `/skill`), durcissement de la revue du 2026-11-14, noms réservés
de la spec 43 et interrupteur de `/pourquoi` (spec 37) : `constat.skills`, par son interface
publique, par l'action `lister_skills` du graphe `projet` et par un tour de l'agent.

Formes imposées : portées `integre`, `global`, `projet` (aussi la valeur d'`origine`) ; `lister`
rend `{nom, description, origine, actif}` ; un refus lève `ErreurProjet` et n'écrit rien ; un
skill ignoré (illisible, trop gros, nom réservé) vaut absent.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from langchain_core.messages import BaseMessage, SystemMessage

from constat import config, projets, skills
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet
from constat.projets import ErreurProjet

INTEGRES = ["bilan", "comparer", "ecarts", "pourquoi", "synthese"]
RE_NOM = re.compile(r"[a-z0-9-]{2,32}")
NOMS_RESERVES = ("nouveau", "analyses", "usage", "copier")
NOMS_VOISINS = ("nouveau-bilan", "analyses-mensuelles", "usage-client", "copier-synthese")
MAX_DESCRIPTION = 200
MAX_CONSIGNES = 4000
BALISE = "<contexte_projet>"
CONSIGNES_VALIDE = "consignes-valide-marqueur-rtw : plan en deux parties."

# En-têtes qui ne se lisent pas : `yaml.safe_load` lève une `ValueError` (date impossible),
# une `RecursionError` (imbrication) ou une `YAMLError` (YAML faux).
ENTETES_ILLISIBLES = {
    "description-date-impossible": "name: casse\ndescription: 2026-02-30\n",
    "date-impossible-a-cote": "name: casse\ndescription: Méthode cassée.\ndate: 2026-02-30\n",
    "trop-imbrique": "name: casse\ndescription: " + "[" * 5000 + "\n",
    "yaml-faux": "name: casse\ndescription: [pas fermé\n: : :\n",
}


# --- Outils communs -----------------------------------------------------------------------------


def question(texte: str, projet: str) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": texte}], "projet": projet}


def instantane(chemin: Path) -> dict[str, bytes]:
    if not chemin.exists():
        return {}
    return {
        str(p.relative_to(chemin)): p.read_bytes() for p in sorted(chemin.rglob("*")) if p.is_file()
    }


def par_nom(liste: list[dict]) -> dict[str, dict]:
    return {s["nom"]: s for s in liste}


def ecrire_skill(chemin: Path, entete_yaml: str, consignes: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(f"---\n{entete_yaml}---\n{consignes}\n", encoding="utf-8")


def bloc_recu(appel: list[BaseMessage]) -> str:
    (bloc,) = [
        str(m.content)
        for m in appel
        if not isinstance(m, SystemMessage) and BALISE in str(m.content)
    ]
    return bloc


def skills_cites(texte: str) -> list[str]:
    return re.findall(r"/([a-z0-9-]{2,32})", texte.split("Skills disponibles :", 1)[1])


# --- lister : trois origines, la plus forte l'emporte -------------------------------------------


def test_lister_rend_chaque_origine_a_sa_place_et_le_projet_l_emporte_sur_le_global(
    projet, tmp_path
):
    # Bug attrapé : une origine oubliée, un skill écrit dans le mauvais dossier, la fusion qui
    # garde le premier trouvé, ou les skills d'un projet lus dans tous les projets.
    autre = projets.creer_projet(projet.racine, "Autre projet")["id"]
    skills.definir(projet.racine, "global", None, "mensuel", "Version globale.", "Plan global.")
    skills.definir(projet.racine, "projet", projet.id, "trimestre", "Bilan du trimestre.", "Plan.")
    skills.definir(projet.racine, "projet", projet.id, "mensuel", "Version projet.", "Plan projet.")
    skills.definir(projet.racine, "projet", autre, "ailleurs", "Autre projet.", "Plan.")

    liste = skills.lister(projet.racine, projet.id)
    noms = par_nom(liste)

    assert (projet.racine / "skills" / "mensuel.md").is_file()
    assert (projet.dossier / "skills" / "trimestre.md").is_file()
    assert not (projet.racine / "skills" / "trimestre.md").exists()
    assert {nom: noms[nom]["origine"] for nom in INTEGRES} == dict.fromkeys(INTEGRES, "integre")
    assert noms["trimestre"]["origine"] == "projet"
    assert [s["nom"] for s in liste].count("mensuel") == 1
    assert (noms["mensuel"]["origine"], noms["mensuel"]["description"]) == (
        "projet",
        "Version projet.",
    )
    assert skills.lire(projet.racine, projet.id, "mensuel")["consignes"].strip() == "Plan projet."
    assert "ailleurs" not in noms
    assert all(s["actif"] is True for s in liste)

    # Sans projet ni dossier global : les skills intégrés seuls, tous actifs.
    vide = par_nom(skills.lister(tmp_path / "vide"))
    assert {n: (vide[n]["origine"], vide[n]["actif"]) for n in INTEGRES} == dict.fromkeys(
        INTEGRES, ("integre", True)
    )


def test_a_nom_egal_le_skill_global_l_emporte_sur_l_integre(projet):
    # Bug attrapé : le skill intégré masque le skill que l'utilisateur a écrit pour le recouvrir.
    skills.definir(projet.racine, "global", None, "bilan", "Mon bilan.", "Mon plan de bilan.")

    liste = skills.lister(projet.racine, projet.id)

    bilans = [s for s in liste if s["nom"] == "bilan"]
    assert len(bilans) == 1
    assert bilans[0]["origine"] == "global"
    assert skills.lire(projet.racine, projet.id, "bilan")["consignes"].strip() == (
        "Mon plan de bilan."
    )


# --- definir : validation, rien n'est écrit en cas de refus -------------------------------------


NOMS_INVALIDES = st.text(max_size=40).filter(lambda n: not RE_NOM.fullmatch(n))


@given(nom=NOMS_INVALIDES)
def test_definir_refuse_tout_nom_hors_de_la_regle_et_n_ecrit_rien(projet, nom):
    # Bug attrapé : un nom non validé écrit hors du dossier (`../evil`) ou casse l'appel `/nom`.
    avant = instantane(projet.racine)

    with pytest.raises(ErreurProjet):
        skills.definir(projet.racine, "projet", projet.id, nom, "Description.", "Consignes.")

    assert instantane(projet.racine) == avant


@pytest.mark.parametrize("nom", ["a", "x" * 33, "../evil", "été", "mon_skill", ""])
def test_definir_refuse_un_nom_invalide_lisible(projet, nom):
    # Bornes de longueur (1 et 33 caractères), chemin, accent, soulignement, nom vide.
    avant = instantane(projet.racine)

    with pytest.raises(ErreurProjet):
        skills.definir(projet.racine, "projet", projet.id, nom, "Description.", "Consignes.")

    assert instantane(projet.racine) == avant


def test_definir_accepte_un_nom_aux_bornes_ou_voisin_d_un_nom_reserve(projet):
    # Bug attrapé : bornes de longueur décalées d'un caractère, chiffres et tirets refusés, ou un
    # refus des noms réservés par préfixe au lieu d'égalité exacte.
    for nom in ("ab", "x" * 32, "bilan-2026", *NOMS_VOISINS):
        skills.definir(projet.racine, "projet", projet.id, nom, "Description.", "Consignes.")

    noms = {s["nom"] for s in skills.lister(projet.racine, projet.id)}
    assert {"ab", "x" * 32, "bilan-2026", *NOMS_VOISINS} <= noms


def test_definir_refuse_chaque_nom_reserve_dans_les_deux_portees_sans_rien_ecrire(projet):
    # Bug attrapé : `/nouveau`, `/analyses`, `/usage` ou `/copier` acceptés : le skill ne pourrait
    # jamais être appelé depuis la saisie (spec 43).
    avant = instantane(projet.racine)

    for nom in NOMS_RESERVES:
        for portee, id_projet in (("projet", projet.id), ("global", None)):
            with pytest.raises(ErreurProjet):
                skills.definir(projet.racine, portee, id_projet, nom, "Description.", "Consignes.")

    assert instantane(projet.racine) == avant


def test_definir_borne_description_et_consignes_au_plafond_compris(projet):
    # Bug attrapé : plafond absent (un skill géant gonfle chaque message envoyé au modèle), ou
    # comparaison stricte au lieu de « au plus ».
    avant = instantane(projet.racine)
    for description, consignes in (
        ("d" * (MAX_DESCRIPTION + 1), "Consignes."),
        ("Description.", "c" * (MAX_CONSIGNES + 1)),
    ):
        with pytest.raises(ErreurProjet):
            skills.definir(projet.racine, "global", None, "trop-long", description, consignes)
    assert instantane(projet.racine) == avant

    skills.definir(
        projet.racine, "global", None, "plein", "d" * MAX_DESCRIPTION, "c" * MAX_CONSIGNES
    )

    lu = skills.lire(projet.racine, projet.id, "plein")
    assert lu["description"] == "d" * MAX_DESCRIPTION
    assert lu["consignes"].strip() == "c" * MAX_CONSIGNES


def test_un_en_tete_a_cles_inconnues_se_lit_sans_elles(projet):
    # Bug attrapé : un skill qui déclare outils ou modèle les fait passer au code.
    ecrire_skill(
        projet.racine / "skills" / "maison.md",
        "name: maison\n"
        "description: Méthode maison.\n"
        "outils: [supprimer_tout]\n"
        "modele: autre-modele\n"
        "MAX_CONTEXTE_CARACTERES: 999999\n",
        "Consignes maison.",
    )

    lu = skills.lire(projet.racine, projet.id, "maison")

    assert lu["nom"] == "maison"
    assert lu["description"] == "Méthode maison."
    assert lu["consignes"].strip() == "Consignes maison."
    assert {"outils", "modele", "MAX_CONTEXTE_CARACTERES"}.isdisjoint(lu)


def test_creer_un_skill_refuse_un_nom_pris_dans_la_meme_portee_seulement(projet):
    # Bug attrapé : « Nouveau skill » remplace le fichier d'un skill du même nom ; ou le refus
    # s'étend aux autres portées, et un projet ne peut plus recouvrir un skill global ou intégré.
    graphe = build_graphe_projet(projet.racine)
    skills.definir(projet.racine, "global", None, "mensuel", "D'origine.", "Plan global.")

    def creer(portee: str, nom: str, **options: Any) -> dict[str, Any]:
        entree = {"action": "definir_skill", "portee": portee, "projet": projet.id, "nom": nom}
        return graphe.invoke({**entree, "description": "Neuf.", "consignes": "Autre.", **options})

    refus = creer("global", "mensuel", creation=True)
    assert refus["ok"] is False and "déjà pris" in refus["erreur"], refus
    assert skills.lire(projet.racine, None, "mensuel")["consignes"] == "Plan global."

    assert creer("projet", "mensuel", creation=True)["ok"] is True
    assert creer("projet", "bilan", creation=True)["ok"] is True
    # Sans l'argument : une modification, comme avant.
    assert creer("global", "mensuel")["ok"] is True
    assert skills.lire(projet.racine, None, "mensuel")["consignes"] == "Autre."


# --- Skill intégré : lecture seule, désactivable ------------------------------------------------


def test_un_skill_integre_ne_se_modifie_ni_ne_se_supprime_et_supprimer_son_recouvrement_le_rend(
    projet,
):
    # Bug attrapé : `definir` réécrit le fichier livré, `supprimer` l'efface ou le retire sans
    # erreur, ou supprimer le skill qui le recouvre fait disparaître aussi l'intégré.
    avant = skills.lire(projet.racine, projet.id, "bilan")

    with pytest.raises(ErreurProjet):
        skills.definir(projet.racine, "integre", None, "bilan", "Piraté.", "Consignes pirates.")
    for portee in ("integre", "global", "projet"):
        with pytest.raises(ErreurProjet):
            skills.supprimer(
                projet.racine, portee, projet.id if portee == "projet" else None, "bilan"
            )

    assert skills.lire(projet.racine, projet.id, "bilan") == avant
    assert par_nom(skills.lister(projet.racine, projet.id))["bilan"]["origine"] == "integre"

    skills.definir(projet.racine, "global", None, "bilan", "Mon bilan.", "Mon plan.")
    skills.supprimer(projet.racine, "global", None, "bilan")

    assert par_nom(skills.lister(projet.racine, projet.id))["bilan"]["origine"] == "integre"


def test_un_skill_desactive_pour_un_projet_sort_de_l_index_et_ne_s_appelle_plus_jusqu_a_reactivation(
    faux_modele, projet
):
    # Bug attrapé : la désactivation n'est pas écrite ou vaut pour tous les projets, l'index du
    # contexte liste encore le skill, il reste appelable ou proposé, ou `activer(..., True)`
    # n'efface pas le nom de `desactives`.
    autre = projets.creer_projet(projet.racine, "Autre projet")["id"]
    skills.definir(projet.racine, "projet", projet.id, "annuel", "Bilan annuel.", "Plan.")

    skills.activer(projet.racine, projet.id, "bilan", False)

    assert par_nom(skills.lister(projet.racine, projet.id))["bilan"]["actif"] is False
    assert par_nom(skills.lister(projet.racine, autre))["bilan"]["actif"] is True
    desactives = json.loads((projet.dossier / "skills.json").read_text(encoding="utf-8"))
    assert desactives["desactives"] == ["bilan"]

    salut = faux_modele("Bonjour.")
    build_agent(salut, racine=projet.racine).invoke(question("Salut", projet.id))
    bloc = bloc_recu(salut.recus[0])
    assert "/bilan :" not in bloc
    assert "/comparer :" in bloc

    muet = faux_modele("Ne devrait pas être appelé.")
    resultat = build_agent(muet, racine=projet.racine).invoke(
        question("/bilan mars 2026", projet.id)
    )
    assert muet.appels == 0
    texte = str(resultat["messages"][-1].content)
    assert texte.startswith("Skill inconnu : /bilan. Skills disponibles :")
    assert skills_cites(texte) == ["annuel", "comparer", "ecarts", "pourquoi", "synthese"]

    skills.activer(projet.racine, projet.id, "bilan", True)

    retour = faux_modele("Bonjour.")
    build_agent(retour, racine=projet.racine).invoke(question("Salut", projet.id))
    assert "/bilan :" in bloc_recu(retour.recus[0])


def test_un_skill_pourquoi_desactive_repond_skill_inconnu_sans_decomposition(tmp_path, faux_modele):
    # Bug attrapé : `/pourquoi` lance son calcul même désactivé pour le projet (l'effet de code
    # contourne l'interrupteur de la spec 18).
    racine = tmp_path / "donnees"
    id_projet = projets.creer_projet(racine, "Ventes pourquoi")["id"]
    lignes = [
        "date,ville,ca",
        "2026-02-10,Paris,60",
        "2026-02-10,Lyon,50",
        "2026-03-10,Paris,50",
        "2026-03-10,Lyon,20",
    ]
    projets.ajouter_source(racine, id_projet, "ventes.csv", ("\n".join(lignes) + "\n").encode())
    analyses = racine / "projets" / id_projet / "analyses"
    demande = question("/pourquoi ca entre février et mars 2026", id_projet)

    skills.activer(racine, id_projet, "pourquoi", False)
    modele = faux_modele("D'accord.")
    resultat = build_agent(modele, racine=racine).invoke(demande)

    assert modele.appels == 0
    assert str(resultat["messages"][-1].content).startswith("Skill inconnu : /pourquoi.")
    assert list(analyses.glob("pourquoi-*.csv")) == []

    # Témoin : réactivé, le même `/pourquoi` écrit sa décomposition (le refus ci-dessus vient
    # bien de l'interrupteur).
    skills.activer(racine, id_projet, "pourquoi", True)
    build_agent(faux_modele("D'accord."), racine=racine).invoke(demande)
    assert list(analyses.glob("pourquoi-*.csv")) != []


# --- appel --------------------------------------------------------------------------------------


@given(
    nom=st.from_regex(RE_NOM, fullmatch=True),
    separateur=st.sampled_from([" ", "\n", "\t"]),
    demande=st.text(max_size=30),
)
def test_appel_reconnait_tout_nom_en_tete_suivi_d_une_espace(nom, separateur, demande):
    # Bug attrapé : la demande gardée avec son espace de tête, ou coupée à la première ligne.
    assert skills.appel(f"/{nom}{separateur}{demande}") == (nom, demande.strip())


@given(texte=st.text(max_size=40).filter(lambda t: not t.startswith("/")))
def test_un_texte_qui_ne_commence_pas_par_un_slash_n_est_jamais_un_appel(texte):
    # Bug attrapé : une recherche du `/` partout prend un `/bilan` au milieu pour un appel.
    assert skills.appel(texte) is None


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("/bilan mars 2026", ("bilan", "mars 2026")),
        ("/bilan", ("bilan", "")),
        ("voir /bilan", None),
        ("/tmp/x", None),
        ("/Bilan!", None),
        ("/", None),
        ("/bilan/mars", None),
    ],
)
def test_appel_lit_un_nom_en_tete_et_rejette_un_chemin_ou_un_nom_invalide(texte, attendu):
    # Bug attrapé : `/bilan` seul ignoré, ou un chemin collé pris pour un appel de skill.
    assert skills.appel(texte) == attendu


# --- Skills intégrés ----------------------------------------------------------------------------


def test_le_paquet_livre_exactement_les_skills_integres_chacun_sous_les_plafonds(tmp_path):
    # Bug attrapé : un fichier intégré absent du paquet, un brouillon livré, un skill mal nommé ou
    # plus long que les plafonds (coupé en silence par `lire` au milieu d'une phrase).
    dossier = Path(str(skills.__file__)).parent / "skills_integres"
    fichiers = {chemin.stem: chemin for chemin in sorted(dossier.glob("*.md"))}
    assert list(fichiers) == INTEGRES

    for nom, chemin in fichiers.items():
        texte = chemin.read_text(encoding="utf-8")
        assert texte.startswith("---\n"), nom
        entete_brut, consignes = texte[len("---\n") :].split("\n---\n", 1)
        entete = yaml.safe_load(entete_brut)
        assert isinstance(entete, dict), nom
        assert 0 < len(str(entete["description"])) <= MAX_DESCRIPTION, nom
        assert 0 < len(consignes.strip()) <= MAX_CONSIGNES, nom

        lu = skills.lire(tmp_path, None, nom)
        assert (lu["nom"], lu["origine"]) == (nom, "integre")
        assert 0 < len(lu["description"]) <= MAX_DESCRIPTION
        assert 0 < len(lu["consignes"].strip()) <= MAX_CONSIGNES


def test_le_reglage_max_skill_ko_vaut_64_par_defaut():
    # Bug attrapé : réglage absent de `config` (non surchargeable par `CONSTAT_MAX_SKILL_KO`).
    assert getattr(config, "MAX_SKILL_KO", None) == 64


# --- Fichiers ignorés : illisibles, trop gros, nom réservé --------------------------------------


@pytest.mark.parametrize(
    ("cas", "place"),
    [
        ("description-date-impossible", "global"),
        ("date-impossible-a-cote", "projet"),
        ("trop-imbrique", "global"),
        ("yaml-faux", "projet"),
    ],
)
def test_un_skill_illisible_est_ignore_partout_et_les_autres_restent_lus(projet, cas, place):
    # Bug attrapé : `yaml.safe_load` lève une ValueError ou une RecursionError non rattrapée
    # (seule `YAMLError` l'est) : un seul fichier cassé fait tomber la liste, `lire` lève une
    # erreur brute, ou l'action de l'interface répond `ok: False` avec un inventaire vide.
    skills.definir(projet.racine, "global", None, "valide", "Méthode valide.", CONSIGNES_VALIDE)
    dossier = projet.racine / "skills" if place == "global" else projet.dossier / "skills"
    ecrire_skill(dossier / "casse.md", ENTETES_ILLISIBLES[cas], "Plan.")

    noms = {s["nom"] for s in skills.lister(projet.racine, projet.id)}
    sortie = build_graphe_projet(projet.racine).invoke(
        {"action": "lister_skills", "projet": projet.id}
    )

    assert noms == {*INTEGRES, "valide"}
    assert skills.lire(projet.racine, projet.id, "valide")["consignes"].strip() == CONSIGNES_VALIDE
    with pytest.raises(ErreurProjet):
        skills.lire(projet.racine, projet.id, "casse")
    assert sortie["ok"] is True, sortie
    assert {s["nom"] for s in sortie["resultat"]} == {*INTEGRES, "valide"}


def test_un_skill_plus_gros_que_max_skill_ko_est_ignore_par_lister_et_lire(projet, monkeypatch):
    # Bug attrapé : le fichier est lu en entier sans borne, ou `lire` contourne la borne que
    # respecte `lister`.
    monkeypatch.setattr(config, "MAX_SKILL_KO", 1, raising=False)
    ecrire_skill(
        projet.racine / "skills" / "gros.md",
        "name: gros\ndescription: Skill trop gros.\n",
        "Consigne longue. " * 180,  # environ 3000 caractères, sous MAX_CONSIGNES
    )
    ecrire_skill(
        projet.dossier / "skills" / "petit.md",
        "name: petit\ndescription: Skill court.\n",
        "Consigne courte. " * 15,
    )
    assert (projet.racine / "skills" / "gros.md").stat().st_size > 2048

    noms = {s["nom"] for s in skills.lister(projet.racine, projet.id)}

    assert "gros" not in noms
    assert {"petit", *INTEGRES} <= noms
    with pytest.raises(ErreurProjet):
        skills.lire(projet.racine, projet.id, "gros")


def test_un_skill_de_nom_reserve_deja_sur_disque_est_ignore_par_lister_et_lire(projet):
    # Bug attrapé : un fichier `nouveau.md` écrit avant la spec 43 reste listé et lisible.
    for dossier in (projet.dossier / "skills", projet.racine / "skills"):
        for nom in NOMS_RESERVES:
            ecrire_skill(dossier / f"{nom}.md", f"name: {nom}\ndescription: Ancien.\n", "Plan.")
    ecrire_skill(
        projet.dossier / "skills" / "mensuel.md", "name: mensuel\ndescription: Voisin.\n", "Plan."
    )

    noms = {s["nom"] for s in skills.lister(projet.racine, projet.id)}

    assert noms.isdisjoint(NOMS_RESERVES)
    assert "mensuel" in noms  # les autres skills du même dossier restent lus
    for nom in NOMS_RESERVES:
        with pytest.raises(ErreurProjet):
            skills.lire(projet.racine, projet.id, nom)
