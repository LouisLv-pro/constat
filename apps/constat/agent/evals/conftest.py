"""Aides des evals de support (specs 76 à 80) : la trajectoire d'un fil, pour lire un raté sans
rejouer. Des fixtures, car les evals s'importent en mode importlib (pas de module commun).

Ces aides ne changent ni les cas ni les critères : elles enrichissent seulement le texte des ratés.
"""

import contextlib
import json
import logging
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

CHAMPS_DIAPOSITIVE = (
    "analyse",
    "analyses",
    "gabarit",
    "composition",
    "transformation",
    "n",
    "repeter_par",
)
LONGUEUR_REFUS = 900


def _liste(valeur: Any) -> list[Any]:
    """Une liste, même rendue en chaîne JSON par le modèle."""
    if isinstance(valeur, str):
        with contextlib.suppress(ValueError):
            valeur = json.loads(valeur)
    return valeur if isinstance(valeur, list) else []


def _diapositives(args: dict[str, Any]) -> str:
    """Les leviers de chaque diapositive d'un `composer_support` : `s0d1[gabarit=synthese ...]`."""
    sorties = []
    if isinstance(args.get("sections"), str):
        sorties.append("(sections en chaîne JSON)")
    for i, section in enumerate(_liste(args.get("sections"))):
        diapositives = _liste(section.get("diapositives")) if isinstance(section, dict) else []
        for j, d in enumerate(diapositives):
            if not isinstance(d, dict):
                sorties.append(f"s{i}d{j}[illisible]")
                continue
            champs = [f"{k}={d[k]}" for k in CHAMPS_DIAPOSITIVE if d.get(k) not in (None, "")]
            for cle in ("encadres", "points"):
                if d.get(cle):
                    champs.append(f"{cle}={len(_liste(d[cle]))}")
            sorties.append(f"s{i}d{j}[{' '.join(champs)}]")
    return " ".join(sorties)


def _trajectoire(messages: Sequence[BaseMessage]) -> str:
    """Chaque demande de l'utilisateur, chaque appel d'outil (arguments utiles) et ce qu'il a
    rendu : le refus en entier (tronqué), sinon sa dernière ligne."""
    retours = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    lignes: list[str] = []
    for m in messages:
        if isinstance(m, HumanMessage):
            lignes.append(f"  utilisateur : {m.text[:120]!r}")
            continue
        if not isinstance(m, AIMessage):
            continue
        for appel in m.tool_calls:
            args = appel["args"]
            if appel["name"] == "composer_support":
                detail = _diapositives(args)
            elif appel["name"] == "interroger":
                detail = f"id={args.get('id')} sql={str(args.get('sql'))[:300]!r}"
            else:
                detail = ""
            lignes.append(f"  {appel['name']} {detail}".rstrip())
            retour = retours.get(appel["id"] or "")
            if retour is None:
                continue
            texte = retour.text
            if retour.status == "error":
                lignes.append(f"    refus : {texte[:LONGUEUR_REFUS]!r}")
            elif appel["name"] == "composer_support":
                lignes.append(f"    publié : {texte[-LONGUEUR_REFUS:]!r}")
            else:
                lignes.append(f"    {(texte.splitlines() or [''])[-1][:300]!r}")
        if not m.tool_calls and m.text:
            lignes.append(f"  réponse : {m.text[:200]!r}")
    return "\n".join(lignes)


@pytest.fixture(scope="session")
def trajectoire() -> Callable[[Sequence[BaseMessage]], str]:
    """`trajectoire(messages)` : le fil en lignes lisibles, pour le texte d'un raté."""
    return _trajectoire


class _Releve(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.lignes: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lignes.append(record.getMessage())


@contextlib.contextmanager
def _releve(nom: str) -> Iterator[list[str]]:
    journal = logging.getLogger(nom)
    releve = _Releve()
    journal.addHandler(releve)
    try:
        yield releve.lignes
    finally:
        journal.removeHandler(releve)


@pytest.fixture(scope="session")
def releve_journal() -> Callable[[str], contextlib.AbstractContextManager[list[str]]]:
    """`with releve_journal("constat.compositeur") as lignes:` : les warnings du journal nommé."""
    return _releve
