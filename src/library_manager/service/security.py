"""Security interfaces: password hashing and token encoding (04-interfaces section 6)."""

from __future__ import annotations

from typing import Protocol

from library_manager.dto.app.auth import TokenClaims


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, password: str, password_hash: str) -> bool: ...


class TokenCodec(Protocol):
    def encode(self, claims: TokenClaims) -> str: ...

    def decode(
        self, token: str
    ) -> TokenClaims: ...  # raises Unauthenticated(TOKEN_INVALID / SESSION_EXPIRED)
