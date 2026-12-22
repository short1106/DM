from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class User:
    id: str
    email: str | None
    display_name: str | None
    role: str = "user"
    # False for a verified identity that still has to use an invite.
    registered: bool = True

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class AuthProvider(Protocol):
    def get_current_user(self, request) -> User: ...
