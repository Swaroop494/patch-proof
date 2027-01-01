"""Who is calling: a user, an admin, or another service of the shop."""

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from app.common.errors import ShopError
from app.common.tokens import InvalidToken, verify


@dataclass(frozen=True)
class User:
    id: int
    admin: bool


def current_user(request: Request) -> User:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme != "Bearer":
        raise ShopError(401, "sign in first")
    try:
        claims = verify(token, request.app.state.settings.token_secret)
    except InvalidToken:
        raise ShopError(401, "the token is not valid") from None
    return User(claims["sub"], claims["admin"])


def admin_user(user: Annotated[User, Depends(current_user)]) -> User:
    if not user.admin:
        raise ShopError(403, "admins only")
    return user


def service_caller(request: Request) -> None:
    given = request.headers.get("X-Service-Secret", "")
    if not hmac.compare_digest(given.encode(), request.app.state.settings.service_secret.encode()):
        raise ShopError(403, "internal endpoint")


CurrentUser = Annotated[User, Depends(current_user)]
AdminUser = Annotated[User, Depends(admin_user)]
ServiceCaller = Depends(service_caller)
