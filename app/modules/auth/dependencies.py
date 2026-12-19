"""Session check for private endpoints."""

from typing import Annotated

from fastapi import Cookie, Depends

from app.core.config import get_settings
from app.core.errors import Unauthorized
from app.core.security import decode_session_token
from app.modules.auth import service
from app.modules.auth.schemas import CurrentUser

SESSION_COOKIE = "corte_session"


async def get_current_user(
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> CurrentUser:
    """Signature and expiry first, so a forged cookie never reaches the database."""
    if not session_token:
        raise Unauthorized
    secret = get_settings().session_secret.get_secret_value()
    return await service.resolve_session(decode_session_token(session_token, secret))


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
