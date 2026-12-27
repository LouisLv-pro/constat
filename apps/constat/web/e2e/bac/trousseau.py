"""Trousseau du bac : en mémoire, perdu à l'arrêt. Le vrai trousseau du poste n'est jamais ouvert.

Le trousseau nul de `keyring` ne convient pas : il ne garde rien, donc l'app refuse d'y ranger une
clé (spec 107). Choisi par `PYTHON_KEYRING_BACKEND` dans `pile.ts`.
"""

from typing import override

from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError


class TrousseauDuBac(KeyringBackend):
    priority = 1  # pyright: ignore[reportAssignmentType]

    def __init__(self) -> None:
        super().__init__()
        self._contenu: dict[tuple[str, str], str] = {}

    @override
    def get_password(self, service: str, username: str) -> str | None:
        return self._contenu.get((service, username))

    @override
    def set_password(self, service: str, username: str, password: str) -> None:
        self._contenu[(service, username)] = password

    @override
    def delete_password(self, service: str, username: str) -> None:
        if self._contenu.pop((service, username), None) is None:
            raise PasswordDeleteError("Clé absente du trousseau du bac.")
