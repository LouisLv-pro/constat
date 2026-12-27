"""Spec 82 : fiches des modèles directs (réflexion, tarifs, sortie).

Un fichier livré, `constat/fiches_modeles.json`, donne prix, fenêtre, sortie maximale et niveaux de
réflexion des modèles pris en direct (DeepSeek, Anthropic, préréglages compatibles). Le catalogue
(spec 60) complète chaque modèle listé par sa fiche ; le manifeste de l'utilisateur l'emporte ; le
coût d'un appel (spec 33) prend le prix de la fiche quand le fournisseur n'en rend pas.

Réseau : seul simulé, au niveau des classes de transport de `httpx` et `httpx2` (même moyen que
`test_catalogue.py` et `test_spec_72.py`) ; aucune requête ne sort. `/models` rend la liste dictée
par le test, `/chat/completions` une réponse d'OpenAI ; le corps de chaque requête est gardé.

Le fichier des fiches n'est lu que dans le corps des tests : tant qu'il manque, chaque test échoue
seul, la collecte passe.

Formes fixées par ces tests au-delà de la spec (hypothèses, à suivre à l'implémentation) :
- le fichier est un objet JSON ; ses fiches sont la seule valeur de premier niveau qui soit une
  liste d'objets portant tous `id` ; le reste forme l'en-tête ;
- l'en-tête porte la date de relevé dans un champ de premier niveau dont la valeur est une date ISO
  (`AAAA-MM-JJ`, éventuellement suivie d'une heure), et les adresses des pages de prix lues
  (chaînes `https://`, à n'importe quelle profondeur de l'en-tête) ;
- une entrée du catalogue complétée par une fiche porte `sortie_max` (nom du champ de la fiche) et
  `prix_releve` : la date de relevé du fichier (`AAAA-MM-JJ`) ; un modèle de `lister_modeles`
  dont le prix vient d'une fiche porte le même `prix_releve` (l'interface en tire « prix relevé
  le <date> ») ;
- une entrée du manifeste de l'utilisateur ne l'emporte que par les champs qu'elle porte : sans
  `prix` (entrée écrite par une activation d'avant la spec), le prix de la fiche s'applique ;
- le niveau choisi part dans le corps JSON de la requête `/chat/completions` sous la clé
  `reasoning_effort` (paramètre de `BaseChatOpenAI`, dont hérite `ChatDeepSeek`).
"""

import asyncio
import json
import math
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import Field

from constat import config, fournisseurs, graph, modeles
from constat.graph import build_agent
from constat.graphe_projet import build_graphe_projet

CHEMIN_FICHES = modeles.CHEMIN_LIVRE.with_name("fiches_modeles.json")
FLASH = "deepseek:deepseek-flash"
V4_PRO = "deepseek:deepseek-v4-pro"
NIVEAUX = ("low", "medium", "high", "xhigh", "max")
# Fournisseurs directs de la spec, et domaine attendu de leur page de prix.
DOMAINES = {
    "deepseek": ("deepseek.com",),
    "anthropic": ("anthropic.com", "claude.com"),
    "openai": ("openai.com",),
    "gemini": ("google.dev", "google.com", "googleapis.com"),
    "mistral": ("mistral.ai",),
    "groq": ("groq.com",),
    "xai": ("x.ai",),
}
PREREGLAGES = ("openai", "gemini", "mistral", "groq", "xai")
VARIABLES = (
    "DEEPSEEK_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
    "XAI_API_KEY",
)
# Valeur factice sans mot du français.
CLE = "sk-test-82-Hq7zWv3KpLx9RtB2nM"
ADRESSE_DEEPSEEK_MODELES = "https://api.deepseek.com/models"
RE_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


# --- Fiches livrées ------------------------------------------------------------------------------


def _modeles_du_fichier(brut: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    assert isinstance(brut, dict), "le fichier des fiches doit être un objet JSON"
    listes = [
        (cle, valeur)
        for cle, valeur in brut.items()
        if isinstance(valeur, list)
        and valeur
        and all(isinstance(e, dict) and "id" in e for e in valeur)
    ]
    assert len(listes) == 1, (
        f"une seule liste de fiches attendue, trouvé : {[c for c, _ in listes]}"
    )
    cle, fiches = listes[0]
    entete = {k: v for k, v in brut.items() if k != cle}
    return entete, fiches


def charger_fiches() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """(en-tête, fiches par `id`) du fichier livré."""
    assert CHEMIN_FICHES.is_file(), f"fichier livré absent : {CHEMIN_FICHES}"
    entete, fiches = _modeles_du_fichier(json.loads(CHEMIN_FICHES.read_text(encoding="utf-8")))
    return entete, {f["id"]: f for f in fiches}


def date_de_releve(entete: dict[str, Any]) -> str:
    dates = [v[:10] for v in entete.values() if isinstance(v, str) and RE_DATE.match(v)]
    assert len(dates) == 1, f"une date de relevé ISO attendue en tête du fichier : {entete}"
    return dates[0]


def adresses(valeur: Any) -> list[str]:
    if isinstance(valeur, str):
        return [valeur] if valeur.startswith("https://") else []
    if isinstance(valeur, dict):
        return [a for v in valeur.values() for a in adresses(v)]
    if isinstance(valeur, list):
        return [a for v in valeur for a in adresses(v)]
    return []


def prix_connus(prix: Any) -> dict[str, float]:
    return {k: v for k, v in (prix or {}).items() if v is not None}


# --- Réseau simulé -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Simule:
    statut: int
    corps: bytes


@dataclass(frozen=True)
class Demande:
    methode: str
    url: str
    entetes: dict[str, str]
    corps: bytes


def _json(objet: Any) -> bytes:
    return json.dumps(objet).encode()


def completion(texte: str = "Réponse de DeepSeek.") -> Simule:
    corps = {
        "id": "chatcmpl-essai-82",
        "object": "chat.completion",
        "created": 1,
        "model": "deepseek-flash",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": texte},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200},
    }
    return Simule(200, _json(corps))


@dataclass
class Reseau:
    reponses: dict[str, Simule] = field(default_factory=dict)
    demandes: list[Demande] = field(default_factory=list)

    def repondre(self, url: str, corps: Any, statut: int = 200) -> None:
        self.reponses[url] = Simule(statut, _json(corps))

    def chats(self) -> list[Demande]:
        return [d for d in self.demandes if d.url.endswith("/chat/completions")]

    def servir(self, requete: Any) -> Simule:
        url = str(requete.url).split("?", 1)[0]
        corps = requete.read()
        entetes = {k.lower(): v for k, v in requete.headers.items()}
        self.demandes.append(Demande(requete.method, url, entetes, corps))
        if url in self.reponses:
            return self.reponses[url]
        if url.endswith("/chat/completions"):
            return completion()
        return Simule(404, _json({"error": "adresse inconnue du faux réseau"}))


def _reponse(module: Any, requete: Any, simule: Simule) -> Any:
    entetes = {"content-type": "application/json"}
    return module.Response(simule.statut, content=simule.corps, headers=entetes, request=requete)


@pytest.fixture(autouse=True)
def reseau(monkeypatch: pytest.MonkeyPatch) -> Reseau:
    faux = Reseau()
    for module in (httpx, httpx2):

        async def asynchrone(self: Any, requete: Any, module: Any = module) -> Any:
            return _reponse(module, requete, faux.servir(requete))

        def synchrone(self: Any, requete: Any, module: Any = module) -> Any:
            return _reponse(module, requete, faux.servir(requete))

        monkeypatch.setattr(module.AsyncHTTPTransport, "handle_async_request", asynchrone)
        monkeypatch.setattr(module.HTTPTransport, "handle_request", synchrone)
    return faux


# --- Environnement et aides ----------------------------------------------------------------------


@pytest.fixture(autouse=True)
def environnement(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Clés retirées (le poste peut en porter de vraies), données dans `tmp_path`, aucun niveau
    réglé dans le harnais, liste des modèles permis non imposée, traces coupées."""
    photo = {n: os.environ[n] for n in VARIABLES if n in os.environ}
    for nom in photo:
        os.environ.pop(nom)
    for nom in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "CONSTAT_MODELES_PERMIS"):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("CONSTAT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "MODELES_PERMIS_FIXES", False)
    monkeypatch.setattr(config, "NIVEAU_RAISONNEMENT", "")
    try:
        yield
    finally:
        for nom in VARIABLES:
            os.environ.pop(nom, None)
            modeles.oublier_etat_cle(nom)
        os.environ.update(photo)


class Espion(GenericFakeChatModel):
    """Rend les réponses prévues ; garde les réglages passés à `bind_tools` (où `create_agent`
    range les paramètres d'appel, dont le niveau de réflexion)."""

    reglages: list[dict[str, Any]] = Field(default_factory=list)
    recus: list[list[BaseMessage]] = Field(default_factory=list)

    def bind_tools(self, tools: Any, **kwargs: Any) -> "Espion":
        self.reglages.append(dict(kwargs))
        return self

    def _generate(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> Any:
        self.recus.append(list(messages))
        return super()._generate(messages, *args, **kwargs)


def espion(*reponses: AIMessage) -> Espion:
    return Espion(messages=iter(reponses or (AIMessage(content="Réponse."),)))


def agir(graphe: Any, **entree: Any) -> dict[str, Any]:
    return asyncio.run(graphe.ainvoke(entree))


def reussite(sortie: dict[str, Any]) -> Any:
    assert sortie["ok"] is True, sortie
    return sortie["resultat"]


def catalogue_de(graphe: Any, fournisseur: str) -> dict[str, dict[str, Any]]:
    entree = {"fournisseur": fournisseur, "actualiser": True}
    resultat = reussite(agir(graphe, action="catalogue_fournisseur", **entree))
    assert resultat["erreur"] is None, resultat
    return {e["id"]: e for e in resultat["modeles"]}


def activer(graphe: Any, fournisseur: str, actifs: list[str]) -> dict[str, Any]:
    return reussite(
        agir(graphe, action="definir_modeles_actifs", fournisseur=fournisseur, actifs=actifs)
    )


def question(projet: str, **etat: Any) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": "CA par ville ?"}], "projet": projet, **etat}


def fil(nom: str = "fil-82") -> Any:
    return {"configurable": {"thread_id": nom}}


def releve(resultat: dict[str, Any]) -> dict[str, Any]:
    return resultat["detail_du_tour"]["modele"]["raisonnement"]


def registre() -> dict[str, dict[str, Any]]:
    brut = fournisseurs.REGISTRE
    entrees = brut.values() if isinstance(brut, dict) else brut
    return {e["id"]: dict(e) for e in entrees}


def servir_deepseek(reseau: Reseau) -> None:
    os.environ["DEEPSEEK_API_KEY"] = CLE
    reseau.repondre(
        ADRESSE_DEEPSEEK_MODELES,
        {
            "object": "list",
            "data": [
                {"id": "deepseek-flash", "object": "model", "owned_by": "deepseek"},
                {"id": "deepseek-v4-pro", "object": "model", "owned_by": "deepseek"},
            ],
        },
    )


def activer_flash(tmp_path: Path, reseau: Reseau) -> Any:
    """Le parcours de l'utilisateur : catalogue DeepSeek actualisé, puis Flash activé."""
    servir_deepseek(reseau)
    graphe = build_graphe_projet(tmp_path)
    catalogue_de(graphe, "deepseek")
    activer(graphe, "deepseek", [FLASH])
    return graphe


def ecrire_manifeste(racine: Path, entrees: list[dict[str, Any]]) -> None:
    (racine / "modeles.json").write_text(json.dumps(entrees, ensure_ascii=False), encoding="utf-8")


# --- Fichier livré -------------------------------------------------------------------------------


def test_chaque_fiche_livree_est_valide():
    # Bug attrapé : un prix négatif, nul ou en dollars par token (0,0000003) ; un niveau hors des
    # cinq (`minimal`, `none`) qui serait proposé puis refusé ; un défaut absent des niveaux ; un
    # `id` sans préfixe ou d'un fournisseur inconnu, jamais rapproché du catalogue ; un doublon.
    _, fiches = charger_fiches()
    connus = set(registre())
    erreurs: list[str] = []

    for id_, fiche in fiches.items():
        prefixe = id_.split(":", 1)[0]
        if prefixe not in DOMAINES or prefixe not in connus or not modeles.RE_ID.fullmatch(id_):
            erreurs.append(f"{id_} : préfixe inconnu ou id invalide")
        if not (isinstance(fiche.get("nom"), str) and fiche["nom"].strip()):
            erreurs.append(f"{id_} : nom vide")
        prix = fiche.get("prix")
        if prix is not None:
            if not ({"entree", "sortie"} <= set(prix) <= set(modeles.CHAMPS_PRIX)):
                erreurs.append(f"{id_} : champs de prix {sorted(prix)}")
            for cle, valeur in prix.items():
                ok = isinstance(valeur, int | float) and not isinstance(valeur, bool)
                if not ok or not (0 < valeur < 1000) or not math.isfinite(valeur):
                    erreurs.append(f"{id_} : prix {cle} = {valeur!r}")
        niveaux = fiche.get("niveaux_reflexion") or []
        if any(n not in NIVEAUX for n in niveaux) or len(set(niveaux)) != len(niveaux):
            erreurs.append(f"{id_} : niveaux {niveaux}")
        defaut = fiche.get("reflexion_defaut")
        if defaut is not None and defaut not in niveaux:
            erreurs.append(f"{id_} : défaut {defaut!r} hors des niveaux")
        for cle in ("contexte", "sortie_max"):
            valeur = fiche.get(cle)
            if valeur is not None and not (isinstance(valeur, int) and valeur > 0):
                erreurs.append(f"{id_} : {cle} = {valeur!r}")
        if "outils" in fiche and fiche["outils"] not in (True, False, None):
            erreurs.append(f"{id_} : outils = {fiche['outils']!r}")

    assert erreurs == []
    brut = json.loads(CHEMIN_FICHES.read_text(encoding="utf-8"))
    assert len(_modeles_du_fichier(brut)[1]) == len(fiches), "id en double dans les fiches"


def test_l_en_tete_porte_la_date_de_releve_et_une_page_de_prix_par_fournisseur_present():
    # Bug attrapé : un fichier relevé « de mémoire », sans date ni source ; un fournisseur ajouté
    # aux fiches sans l'adresse de sa page de prix (impossible de revérifier un chiffre).
    entete, fiches = charger_fiches()

    assert RE_DATE.fullmatch(date_de_releve(entete))
    liens = adresses(entete)
    presents = {i.split(":", 1)[0] for i in fiches}
    sans_source = [
        f for f in sorted(presents) if not any(d in lien for lien in liens for d in DOMAINES[f])
    ]
    assert sans_source == []


def test_les_fiches_couvrent_deepseek_anthropic_et_chaque_prereglage_distant():
    # Bug attrapé : un préréglage oublié (ses modèles restent sans prix) ; DeepSeek V4 Pro omis ;
    # Anthropic absent alors que la page de prix est lue.
    _, fiches = charger_fiches()
    par_fournisseur: dict[str, int] = {}
    for id_ in fiches:
        prefixe = id_.split(":", 1)[0]
        par_fournisseur[prefixe] = par_fournisseur.get(prefixe, 0) + 1

    assert {FLASH, V4_PRO} <= set(fiches)
    assert par_fournisseur.get("anthropic", 0) >= 1
    assert {p: par_fournisseur.get(p, 0) >= 2 for p in PREREGLAGES} == dict.fromkeys(
        PREREGLAGES, True
    )


def test_les_fiches_deepseek_portent_les_chiffres_de_la_doc_et_la_note_des_heures_creuses():
    # Bug attrapé : le prix des heures creuses retenu (estimation basse), un chiffre recopié de
    # mémoire (ancien prix de `deepseek-chat`), `medium` déclaré alors que l'API le ramène à
    # `high`, la sortie maximale de 8K des anciens modèles.
    _, fiches = charger_fiches()
    flash, pro = fiches[FLASH], fiches[V4_PRO]

    assert flash["prix"] == pytest.approx({"cache_lu": 0.006, "entree": 0.30, "sortie": 1.20})
    assert pro["prix"] == pytest.approx({"cache_lu": 0.044, "entree": 1.32, "sortie": 3.96})
    for fiche in (flash, pro):
        assert fiche["niveaux_reflexion"] == ["low", "high", "max"]
        assert fiche["reflexion_defaut"] == "high"
        assert 1_000_000 <= fiche["contexte"] <= 1_048_576
        assert 384_000 <= fiche["sortie_max"] <= 393_216
        assert "heures creuses" in str(fiche.get("note", "")).lower()


# --- Catalogue -----------------------------------------------------------------------------------


def test_le_catalogue_deepseek_rend_flash_avec_niveaux_defaut_prix_fenetre_et_sortie_de_la_fiche(
    tmp_path, reseau
):
    # Bug attrapé : `normaliser_deepseek` ignore la fiche (sélecteur « Réflexion » caché, coût
    # nul) ; fusion par nom ou sans le préfixe `deepseek:` ; un champ oublié dans la fusion.
    entete, fiches = charger_fiches()
    servir_deepseek(reseau)

    entrees = catalogue_de(build_graphe_projet(tmp_path), "deepseek")

    flash, fiche = entrees[FLASH], fiches[FLASH]
    assert flash["niveaux_reflexion"] == ["low", "high", "max"]
    assert flash["reflexion_defaut"] == "high"
    assert prix_connus(flash.get("prix")) == pytest.approx(fiche["prix"])
    assert flash["contexte"] == fiche["contexte"]
    assert flash["sortie_max"] == fiche["sortie_max"]
    assert flash["prix_releve"] == date_de_releve(entete)


def test_un_modele_d_un_prereglage_present_dans_les_fiches_recoit_prix_et_niveaux(tmp_path, reseau):
    # Bug attrapé : la fusion n'est branchée que pour DeepSeek, pas pour le pilote `compatible`
    # (OpenAI, Gemini... restent sans prix), ou rapproche par l'id brut sans préfixe.
    _, fiches = charger_fiches()
    candidates = [
        f
        for f in fiches.values()
        if f["id"].split(":", 1)[0] in PREREGLAGES and f.get("prix") and f.get("niveaux_reflexion")
    ]
    assert candidates, "aucune fiche de préréglage avec prix et niveaux"
    fiche = candidates[0]
    prereglage, brut = fiche["id"].split(":", 1)
    carte = registre()[prereglage]
    os.environ[carte["variable_cle"]] = CLE
    reseau.repondre(
        carte["adresse"].rstrip("/") + "/models",
        {"object": "list", "data": [{"id": brut, "object": "model"}]},
    )

    entrees = catalogue_de(build_graphe_projet(tmp_path), prereglage)

    entree = entrees[fiche["id"]]
    assert prix_connus(entree.get("prix")) == pytest.approx(fiche["prix"])
    assert entree["niveaux_reflexion"] == fiche["niveaux_reflexion"]
    assert entree["reflexion_defaut"] == fiche.get("reflexion_defaut")


def test_un_modele_d_un_prereglage_absent_des_fiches_garde_des_capacites_inconnues(
    tmp_path, reseau
):
    # Bug attrapé : un prix ou des niveaux devinés pour un modèle sans fiche (fusion par préfixe
    # d'id, ou fiche du « plus proche »), ou des outils affirmés sans preuve.
    carte = registre()["openai"]
    os.environ[carte["variable_cle"]] = CLE
    inconnu = "gpt-inexistant-82-essai"
    reseau.repondre(
        carte["adresse"].rstrip("/") + "/models",
        {"object": "list", "data": [{"id": inconnu, "object": "model"}]},
    )

    entrees = catalogue_de(build_graphe_projet(tmp_path), "openai")

    entree = entrees[f"openai:{inconnu}"]
    assert entree["outils"] is None
    assert entree["niveaux_reflexion"] == []
    assert entree.get("reflexion_defaut") is None
    assert prix_connus(entree.get("prix")) == {}
    assert entree.get("contexte") is None
    assert entree.get("sortie_max") is None


def test_un_modele_direct_active_porte_le_prix_de_sa_fiche_et_la_date_de_releve_dans_la_liste(
    tmp_path, reseau
):
    # Bug attrapé : la rubrique Modèles affiche « prix inconnu » pour DeepSeek Flash activé, ou
    # ne peut pas dire de quand date le prix (aucune date transmise à l'interface).
    entete, fiches = charger_fiches()
    graphe = activer_flash(tmp_path, reseau)

    liste = reussite(agir(graphe, action="lister_modeles"))

    flash = {m["id"]: m for m in liste["modeles"]}[FLASH]
    assert prix_connus(flash["prix"]) == pytest.approx(fiches[FLASH]["prix"])
    assert flash["prix_releve"] == date_de_releve(entete)
    assert flash["capacites"]["niveaux_raisonnement"] == ["low", "high", "max"]


# --- Manifeste de l'utilisateur ------------------------------------------------------------------


def test_le_prix_du_manifeste_de_l_utilisateur_l_emporte_sur_la_fiche(tmp_path):
    # Bug attrapé : la fiche écrase le prix que l'utilisateur a corrigé dans son `modeles.json`
    # (tarif négocié, prix monté depuis le relevé).
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": FLASH,
                "nom": "Flash à moi",
                "statut": "courant",
                "cache": "automatique",
                "prix": {"entree": 2.0, "sortie": 8.0},
                "niveaux_reflexion": ["high"],
            }
        ],
    )
    cases = {"entree": 1_000_000, "cache_lu": 0, "cache_ecrit": 0, "sortie": 1_000_000}

    assert modeles.cout_estime(FLASH, cases, tmp_path) == pytest.approx(10.0)


def test_les_niveaux_du_manifeste_de_l_utilisateur_l_emportent_sur_la_fiche(
    projet, tmp_path, monkeypatch
):
    # Bug attrapé : les niveaux de la fiche sont fusionnés par-dessus l'entrée de l'utilisateur :
    # `max`, qu'il a retiré, part quand même au fournisseur.
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": FLASH,
                "nom": "Flash à moi",
                "statut": "courant",
                "cache": "automatique",
                "niveaux_reflexion": ["high"],
            }
        ],
    )
    monkeypatch.setattr(config, "MODEL", FLASH)
    faux = espion()

    resultat = build_agent(faux, InMemorySaver(), racine=projet.racine).invoke(
        question(projet.id, raisonnement="max"), fil()
    )

    assert releve(resultat) == {"niveau": None, "ignore": True}
    assert all("reasoning_effort" not in r for r in faux.reglages)


# --- Coût ----------------------------------------------------------------------------------------


def test_le_cout_d_un_appel_deepseek_est_estime_par_le_prix_de_la_fiche(tmp_path):
    # Bug attrapé : `usage_appel` ne lit que le manifeste (coût `None`, origine « inconnu ») ;
    # le cache lu facturé au prix de l'entrée alors que la fiche donne le sien ; le coût marqué
    # « rapporté » alors que DeepSeek n'en rend pas.
    message = AIMessage(
        content="Réponse.",
        usage_metadata={
            "input_tokens": 1_000_000,
            "output_tokens": 500_000,
            "total_tokens": 1_500_000,
            "input_token_details": {"cache_read": 200_000},
        },
    )

    usage = modeles.usage_appel(FLASH, [message], tmp_path)

    # 800 000 en entrée à 0,30 $/M, 200 000 en cache lu à 0,006 $/M, 500 000 en sortie à 1,20 $/M.
    assert usage["cout"] == pytest.approx(0.24 + 0.0012 + 0.60)
    assert usage["origine"] == "estime"


def test_un_flash_active_avant_les_fiches_sans_prix_au_manifeste_prend_le_prix_de_la_fiche(
    tmp_path,
):
    # Bug attrapé : l'entrée écrite par une activation d'avant la spec (sans `prix`) est prise
    # pour un choix de l'utilisateur : le coût reste `None` sur l'installation existante.
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": FLASH,
                "nom": "deepseek-flash",
                "statut": "courant",
                "actif": True,
                "cache": "automatique",
                "reflexion_liee": False,
                "niveaux_reflexion": [],
                "origine": "catalogue",
            }
        ],
    )
    message = AIMessage(
        content="Réponse.",
        usage_metadata={"input_tokens": 1_000_000, "output_tokens": 0, "total_tokens": 1_000_000},
    )

    usage = modeles.usage_appel(FLASH, [message], tmp_path)

    assert usage["cout"] == pytest.approx(0.30)
    assert usage["origine"] == "estime"


def test_un_tour_avec_deepseek_flash_note_un_cout_estime_non_nul_au_journal(
    projet, tmp_path, monkeypatch
):
    # Bug attrapé : le constat de la spec, `usage.jsonl` note `cout: null` pour DeepSeek Flash ;
    # le fil reste alors compté en tokens au lieu de `BUDGET_COUT_PAR_FIL`.
    monkeypatch.setattr(config, "MODEL", FLASH)
    reponse = AIMessage(
        content="Réponse.",
        usage_metadata={"input_tokens": 10_000, "output_tokens": 1_000, "total_tokens": 11_000},
    )

    build_agent(espion(reponse), InMemorySaver(), racine=projet.racine).invoke(
        question(projet.id), fil()
    )

    lignes = [
        json.loads(ligne)
        for ligne in (tmp_path / "usage.jsonl").read_text(encoding="utf-8").splitlines()
        if ligne.strip()
    ]
    (ligne,) = [lg for lg in lignes if lg["modele"] == FLASH]
    assert ligne["cout"] == pytest.approx(10_000 * 0.30 / 1e6 + 1_000 * 1.20 / 1e6)
    assert ligne["origine"] == "estime"


# --- Niveaux de DeepSeek -------------------------------------------------------------------------


def test_avec_flash_et_le_niveau_max_la_requete_du_pilote_porte_reasoning_effort_max(
    projet, tmp_path, reseau
):
    # Bug attrapé : le niveau part sous `reasoning` (forme d'OpenRouter) que l'API de DeepSeek
    # ignore, ou n'est pas transmis par `ChatDeepSeek` : l'utilisateur croit réfléchir en
    # « Maximale » et reçoit le défaut `high`.
    activer_flash(tmp_path, reseau)
    agent = build_agent(espion(), InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(question(projet.id, modele=FLASH, raisonnement="max"), fil())

    chats = reseau.chats()
    assert chats, "aucune requête /chat/completions envoyée à DeepSeek"
    corps = json.loads(chats[-1].corps)
    assert corps["model"] == "deepseek-flash"
    assert corps.get("reasoning_effort") == "max"
    assert "reasoning" not in corps
    assert releve(resultat) == {"niveau": "max", "ignore": False}


def test_un_niveau_que_flash_ne_declare_pas_est_ignore_et_signale(projet, tmp_path, reseau):
    # Bug attrapé : `medium` (ramené à `high` par DeepSeek) envoyé quand même, ou ignoré sans
    # être signalé dans le détail du tour.
    activer_flash(tmp_path, reseau)
    agent = build_agent(espion(), InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(question(projet.id, modele=FLASH, raisonnement="medium"), fil())

    (corps,) = [json.loads(d.corps) for d in reseau.chats()]
    assert "reasoning_effort" not in corps
    assert releve(resultat) == {"niveau": None, "ignore": True}


# --- Ajouté à l'implémentation (catalogue gardé avant les fiches) -------------------------------


def test_un_catalogue_garde_avant_les_fiches_est_complete_a_la_lecture(tmp_path):
    # Bug attrapé : le `catalogue.json` d'une installation existante, gardé avant la spec, montre
    # DeepSeek Flash sans prix ni niveaux tant que l'utilisateur n'a pas cliqué « Actualiser ».
    entete, fiches = charger_fiches()
    os.environ["DEEPSEEK_API_KEY"] = CLE
    ancien = {"id": FLASH, "nom": "deepseek-flash", "contexte": None, "outils": None}
    (tmp_path / "catalogue.json").write_text(
        json.dumps(
            {
                "deepseek": {
                    "mis_a_jour": "2026-12-01T00:00:00+00:00",
                    "modeles": [{**ancien, "niveaux_reflexion": [], "reflexion_defaut": None}],
                }
            }
        ),
        encoding="utf-8",
    )

    resultat = reussite(
        agir(build_graphe_projet(tmp_path), action="catalogue_fournisseur", fournisseur="deepseek")
    )

    (flash,) = resultat["modeles"]
    assert prix_connus(flash.get("prix")) == pytest.approx(fiches[FLASH]["prix"])
    assert flash["prix_releve"] == date_de_releve(entete)
    assert flash["niveaux_reflexion"] == ["low", "high", "max"]


def test_la_sortie_et_la_fenetre_du_manifeste_l_emportent_sur_la_fiche(tmp_path):
    # Bug attrapé : `modeles.valider` écarte `contexte` et `sortie_max` d'une entrée (champs
    # inconnus) : la borne déclarée par l'utilisateur est perdue au profit de la fiche.
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": FLASH,
                "nom": "Flash à moi",
                "statut": "courant",
                "cache": "automatique",
                "contexte": 64_000,
                "sortie_max": 8_000,
            }
        ],
    )

    capacites = modeles.capacites(FLASH)

    assert (capacites["fenetre"], capacites["sortie_max"]) == (64_000, 8_000)


def test_les_modeles_livres_de_claude_ont_une_sortie_maximale_connue():
    # Bug attrapé : Sonnet 5.5 par OpenRouter (modèle par défaut) et Haiku 5.5 en direct sans
    # sortie maximale : aucune borne à poser sur la sortie demandée.
    assert modeles.capacites("openrouter:anthropic/claude-sonnet-5.5")["sortie_max"] == 128_000
    assert modeles.capacites("anthropic:claude-haiku-5-5")["sortie_max"] == 128_000


@pytest.mark.parametrize("valeur", [0, -5, 1.5, True, "8000"])
def test_une_sortie_maximale_invalide_dans_le_manifeste_est_refusee(valeur):
    # Bug attrapé : une sortie de 0, négative ou en texte passe et borne la sortie à rien.
    entree = {"id": FLASH, "nom": "Flash", "statut": "courant", "cache": "automatique"}
    with pytest.raises(ValueError, match="sortie_max"):
        modeles.valider([{**entree, "sortie_max": valeur}])


def test_avec_flash_la_sortie_demandee_est_bornee_par_la_sortie_maximale_de_la_fiche(
    projet, tmp_path, reseau, monkeypatch
):
    # Bug attrapé (spec 81 et 82) : la borne de sortie ne lit que l'entrée du manifeste et le
    # profil, pas la fiche : un réglage de 500 000 part tel quel et DeepSeek refuse l'appel.
    _, fiches = charger_fiches()
    monkeypatch.setattr(config, "MAX_TOKENS_SORTIE", 500_000)
    activer_flash(tmp_path, reseau)
    agent = build_agent(espion(), InMemorySaver(), racine=projet.racine)

    agent.invoke(question(projet.id, modele=FLASH), fil())

    corps = json.loads(reseau.chats()[-1].corps)
    envoye = corps.get("max_tokens", corps.get("max_completion_tokens"))
    assert envoye == fiches[FLASH]["sortie_max"]


def test_un_modele_sans_profil_est_borne_par_sa_fiche():
    # Bug attrapé : sans profil LangChain (préréglage compatible), la borne ignore la fiche et
    # laisse partir le réglage entier ; Grok 4.7 (fenêtre 500 000, sortie inconnue) est borné
    # par la moitié de sa fenêtre.
    _, fiches = charger_fiches()
    gpt_oss = fiches["groq:openai/gpt-oss-120b"]

    assert modeles.profil("groq:openai/gpt-oss-120b") is None
    assert (
        modeles.plafond_sortie_du_modele("groq:openai/gpt-oss-120b", 500_000)
        == gpt_oss["sortie_max"]
    )
    assert modeles.plafond_sortie_du_modele("xai:grok-4.7", 500_000) == 250_000


def test_le_modele_par_defaut_absent_du_manifeste_recoit_sa_fiche_dans_la_liste(
    tmp_path, reseau, monkeypatch
):
    # Bug attrapé (preuve dans le navigateur) : installation neuve avec `CONSTAT_MODEL` à
    # DeepSeek Flash, qu'aucun manifeste ne porte : `lister_modeles` ne le rend pas, le
    # sélecteur « Réflexion » reste inactif et le coût inconnu ; sa case du catalogue est grisée
    # (défaut) et décochée.
    _, fiches = charger_fiches()
    monkeypatch.setattr(config, "MODEL", FLASH)
    servir_deepseek(reseau)
    graphe = build_graphe_projet(tmp_path)

    liste = reussite(agir(graphe, action="lister_modeles"))
    catalogue = catalogue_de(graphe, "deepseek")

    flash = {m["id"]: m for m in liste["modeles"]}[FLASH]
    assert flash["capacites"]["niveaux_raisonnement"] == ["low", "high", "max"]
    assert flash["reflexion_defaut"] == "high"
    assert prix_connus(flash["prix"]) == pytest.approx(fiches[FLASH]["prix"])
    assert (flash["capacites"]["fenetre"], flash["capacites"]["sortie_max"]) == (
        fiches[FLASH]["contexte"],
        fiches[FLASH]["sortie_max"],
    )
    assert flash["permis"] is True
    assert catalogue[FLASH]["actif"] is True
    assert not (tmp_path / "modeles.json").exists()


def test_une_bascule_ecrit_aussi_le_modele_par_defaut_tenu_par_sa_seule_fiche(
    tmp_path, reseau, monkeypatch
):
    # Bug attrapé : sa case est cochée, mais la bascule d'un autre modèle ne l'écrit pas : choisir
    # un autre modèle par défaut le désactive ensuite sans le dire.
    monkeypatch.setattr(config, "MODEL", FLASH)
    servir_deepseek(reseau)
    graphe = build_graphe_projet(tmp_path)
    catalogue_de(graphe, "deepseek")

    activer(graphe, "deepseek", [FLASH, V4_PRO])
    monkeypatch.setattr(config, "MODEL", V4_PRO)

    assert modeles.acceptable(FLASH)


def test_un_modele_par_defaut_sans_fiche_n_est_pas_ajoute_au_manifeste(tmp_path, monkeypatch):
    # Bug attrapé : un défaut inconnu des fiches ajouté quand même, avec des capacités inventées.
    monkeypatch.setattr(config, "MODEL", "deepseek:inconnu-82")

    entrees, _ = modeles.manifeste(tmp_path)

    assert "deepseek:inconnu-82" not in {e["id"] for e in entrees}


# --- Relecture de la PR ---------------------------------------------------------------------------


def test_les_niveaux_vides_ecrits_par_l_utilisateur_l_emportent_sur_la_fiche(tmp_path):
    # Bug attrapé : une liste `niveaux_reflexion: []` écrite à la main (l'utilisateur coupe la
    # réflexion) est prise pour absente : les niveaux de la fiche reviennent et partent au
    # fournisseur.
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": FLASH,
                "nom": "Flash sans réflexion",
                "statut": "courant",
                "cache": "automatique",
                "niveaux_reflexion": [],
            }
        ],
    )

    assert modeles.capacites(FLASH)["niveaux_raisonnement"] == []


def test_une_activation_d_avant_les_fiches_prend_les_niveaux_de_la_fiche(tmp_path):
    # Bug attrapé : l'entrée écrite par une activation d'avant la spec (`[]`, origine
    # `catalogue`) masque les niveaux de la fiche : le sélecteur reste inactif.
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": FLASH,
                "nom": "deepseek-flash",
                "statut": "courant",
                "cache": "automatique",
                "niveaux_reflexion": [],
                "origine": "catalogue",
            }
        ],
    )

    assert modeles.capacites(FLASH)["niveaux_raisonnement"] == ["low", "high", "max"]


def test_les_niveaux_vides_rendus_par_l_api_d_anthropic_restent_vides_apres_activation(tmp_path):
    # Bug attrapé : le catalogue d'Anthropic garde les niveaux de son API même vides, mais après
    # l'activation la fiche les remplace : un effort part vers un modèle que l'API dit sans
    # niveau.
    opus = "anthropic:claude-opus-5-5"
    assert (modeles.fiche(opus) or {}).get("niveaux_reflexion")
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": opus,
                "nom": "Claude Opus 5.5",
                "statut": "courant",
                "cache": "explicite",
                "niveaux_reflexion": [],
                "origine": "catalogue",
            }
        ],
    )

    assert modeles.capacites(opus)["niveaux_raisonnement"] == []


def test_une_activation_sans_niveau_d_un_modele_sans_fiche_ne_prend_pas_ceux_du_profil(tmp_path):
    # Bug attrapé (régression de la spec 61) : un modèle activé sans niveau et sans fiche reçoit
    # les niveaux de son profil LangChain, et un effort part alors que le catalogue n'en montrait
    # aucun.
    gpt5 = "openai:gpt-5"
    assert modeles.fiche(gpt5) is None
    assert (modeles.profil(gpt5) or {}).get("reasoning_effort_levels")
    ecrire_manifeste(
        tmp_path,
        [
            {
                "id": gpt5,
                "nom": "gpt-5",
                "statut": "courant",
                "cache": "automatique",
                "niveaux_reflexion": [],
                "origine": "catalogue",
            }
        ],
    )

    assert modeles.capacites(gpt5)["niveaux_raisonnement"] == []


def _servir_prereglage(reseau: Reseau, prereglage: str, brut: str) -> str:
    carte = registre()[prereglage]
    os.environ[carte["variable_cle"]] = CLE
    base = carte["adresse"].rstrip("/")
    reseau.repondre(base + "/models", {"object": "list", "data": [{"id": brut, "object": "model"}]})
    return base


def test_le_niveau_choisi_part_en_reasoning_effort_par_le_pilote_compatible(
    projet, tmp_path, reseau
):
    # Bug attrapé : le niveau d'un modèle de préréglage (fiche Groq) n'est pas transmis par le
    # pilote `compatible`, ou part sous la forme d'OpenRouter (`reasoning`) que l'API ignore.
    gpt_oss = "groq:openai/gpt-oss-120b"
    base = _servir_prereglage(reseau, "groq", "openai/gpt-oss-120b")
    graphe = build_graphe_projet(tmp_path)
    catalogue_de(graphe, "groq")
    activer(graphe, "groq", [gpt_oss])
    agent = build_agent(espion(), InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(question(projet.id, modele=gpt_oss, raisonnement="high"), fil())

    (demande,) = reseau.chats()
    assert demande.url == base + "/chat/completions"
    corps = json.loads(demande.corps)
    assert corps["model"] == "openai/gpt-oss-120b"
    assert corps.get("reasoning_effort") == "high"
    assert "reasoning" not in corps
    assert releve(resultat) == {"niveau": "high", "ignore": False}


def test_un_modele_de_prereglage_que_sa_fiche_dit_sans_niveau_n_envoie_aucun_effort(
    projet, tmp_path, reseau
):
    # Bug attrapé : la fiche Mistral (`niveaux_reflexion: []`) cède au profil ou à un défaut, et
    # un `reasoning_effort` part vers une API qui ne le documente pas.
    large = "mistral:mistral-large"
    _servir_prereglage(reseau, "mistral", "mistral-large")
    graphe = build_graphe_projet(tmp_path)
    catalogue_de(graphe, "mistral")
    activer(graphe, "mistral", [large])
    agent = build_agent(espion(), InMemorySaver(), racine=projet.racine)

    resultat = agent.invoke(question(projet.id, modele=large, raisonnement="high"), fil())

    (corps,) = [json.loads(d.corps) for d in reseau.chats()]
    assert "reasoning_effort" not in corps
    assert releve(resultat) == {"niveau": None, "ignore": True}


def test_la_premiere_lecture_des_fiches_ne_bloque_pas_la_boucle(
    projet, tmp_path, reseau, monkeypatch
):
    # Bug attrapé (une `BlockingError` vue sous `langgraph dev`) : `fiches_modeles.json`, lu
    # une fois par processus, l'est sur la boucle par une action ou un tour : la première
    # conversation ou le premier affichage du catalogue échoue.
    blockbuster = pytest.importorskip("blockbuster")
    graphe = activer_flash(tmp_path, reseau)
    _servir_prereglage(reseau, "groq", "openai/gpt-oss-120b")
    agent = build_agent(espion(), InMemorySaver(), racine=projet.racine)
    # Le parcours de la preuve : Flash en modèle par défaut, créé au premier appel par
    # `graph.creer_modele` (borne de sortie lue dans la fiche).
    monkeypatch.setattr(config, "MODEL", FLASH)
    par_defaut = build_agent(graph.creer_modele, InMemorySaver(), racine=projet.racine)
    groq = {"action": "catalogue_fournisseur", "fournisseur": "groq", "actualiser": True}
    entrees = [
        lambda: graphe.ainvoke(groq),
        lambda: graphe.ainvoke({"action": "catalogue_fournisseur", "fournisseur": "deepseek"}),
        lambda: graphe.ainvoke({"action": "lister_modeles"}),
        lambda: agent.ainvoke(question(projet.id, modele=FLASH, raisonnement="max"), fil()),
        lambda: par_defaut.ainvoke(question(projet.id, raisonnement="max"), fil("defaut-82")),
    ]

    sorties = []
    for lancer in entrees:
        modeles.fiches.cache_clear()
        surveillant = blockbuster.BlockBuster()
        surveillant.activate()
        try:
            sorties.append(asyncio.run(lancer()))
        finally:
            surveillant.deactivate()

    assert all(s["ok"] is True for s in sorties[:3]), sorties[:3]
    assert sorties[0]["resultat"]["erreur"] is None, sorties[0]
    assert releve(sorties[3]) == {"niveau": "max", "ignore": False}
    assert releve(sorties[4]) == {"niveau": "max", "ignore": False}
    assert json.loads(reseau.chats()[-1].corps).get("reasoning_effort") == "max"


ENTREE_FLASH_DE_LOUIS = {
    "id": FLASH,
    "nom": "deepseek-flash",
    "statut": "courant",
    "actif": True,
    "cache": "automatique",
    "reflexion_liee": False,
    "niveaux_reflexion": [],
    "origine": "catalogue",
}


def test_une_activation_d_avant_les_fiches_est_rendue_resolue_par_lister(tmp_path, reseau):
    # Bug attrapé : `lister` rend l'entrée brute, `niveaux_reflexion`
    # vide, `sortie_max` et `contexte` nuls, alors que `capacites` résout la fiche : une
    # interface qui lit ces champs garde le sélecteur « Réflexion » inactif.
    _, fiches = charger_fiches()
    ecrire_manifeste(tmp_path, [ENTREE_FLASH_DE_LOUIS])
    servir_deepseek(reseau)

    liste = reussite(agir(build_graphe_projet(tmp_path), action="lister_modeles"))

    flash = {m["id"]: m for m in liste["modeles"]}[FLASH]
    assert flash["niveaux_reflexion"] == ["low", "high", "max"]
    assert flash["capacites"]["niveaux_raisonnement"] == ["low", "high", "max"]
    assert flash["reflexion_defaut"] == "high"
    assert (flash["contexte"], flash["sortie_max"]) == (
        fiches[FLASH]["contexte"],
        fiches[FLASH]["sortie_max"],
    )
    assert prix_connus(flash["prix"]) == pytest.approx(fiches[FLASH]["prix"])
    assert flash["prix_releve"] == date_de_releve(charger_fiches()[0])


def test_un_prix_nul_dans_le_manifeste_ne_bloque_pas_le_prix_de_la_fiche(tmp_path, reseau):
    # Bug attrapé : `"prix": null` écrit par une ancienne version compte comme un prix choisi :
    # coût inconnu et « prix inconnu » dans la rubrique Modèles.
    _, fiches = charger_fiches()
    ecrire_manifeste(tmp_path, [{**ENTREE_FLASH_DE_LOUIS, "prix": None}])
    servir_deepseek(reseau)

    liste = reussite(agir(build_graphe_projet(tmp_path), action="lister_modeles"))
    cases = {"entree": 1_000_000, "cache_lu": 0, "cache_ecrit": 0, "sortie": 0}

    flash = {m["id"]: m for m in liste["modeles"]}[FLASH]
    assert prix_connus(flash["prix"]) == pytest.approx(fiches[FLASH]["prix"])
    assert modeles.cout_estime(FLASH, cases, tmp_path) == pytest.approx(
        fiches[FLASH]["prix"]["entree"]
    )


def test_une_liste_vide_ecrite_par_l_utilisateur_reste_vide_dans_lister(tmp_path, reseau):
    # Bug attrapé : la résolution de `lister` remplace un `[]` choisi par l'utilisateur (sans
    # origine catalogue) par les niveaux de la fiche.
    ecrire_manifeste(
        tmp_path,
        [{**ENTREE_FLASH_DE_LOUIS, "origine": "utilisateur"}],
    )
    servir_deepseek(reseau)

    liste = reussite(agir(build_graphe_projet(tmp_path), action="lister_modeles"))

    flash = {m["id"]: m for m in liste["modeles"]}[FLASH]
    assert flash["niveaux_reflexion"] == []
    assert flash["capacites"]["niveaux_raisonnement"] == []
    assert flash["reflexion_defaut"] is None
