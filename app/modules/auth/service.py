"""Login, sessions and users."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymongo.errors import DuplicateKeyError

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import Conflict, Unauthorized, Unprocessable
from app.core.security import (
    check_password_policy,
    hash_password,
    hash_session_id,
    needs_rehash,
    new_session_id,
    spend_password_check_time,
    verify_password,
)
from app.modules.auth.models import Session, User
from app.modules.auth.schemas import CurrentUser
from app.modules.companies.models import Company

SESSION_LIFETIME = timedelta(hours=4)
WRONG_CREDENTIALS = "El correo o la contraseña no son correctos."


@dataclass(frozen=True)
class LoginResult:
    user: User
    company: Company
    session_id: str
    issued_at: datetime
    expires_at: datetime


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _pepper() -> str:
    return get_settings().password_pepper.get_secret_value()


async def _hash(password: str) -> str:
    # Argon2 takes tens of milliseconds of CPU: off the event loop.
    return await asyncio.to_thread(hash_password, password, _pepper())


async def login(email: str, password: str) -> LoginResult:
    # The only lookup without a company filter: the company comes from the user found here.
    user = await User.find_one(User.email == normalize_email(email))
    if user is None or not user.is_active:
        await asyncio.to_thread(spend_password_check_time, password, _pepper())
        raise Unauthorized(WRONG_CREDENTIALS)
    if not await asyncio.to_thread(verify_password, user.password_hash, password, _pepper()):
        raise Unauthorized(WRONG_CREDENTIALS)
    if needs_rehash(user.password_hash):
        await user.set({User.password_hash: await _hash(password)})

    company = await Company.get(user.company_id)
    if company is None:
        raise Unauthorized(WRONG_CREDENTIALS)

    session_id = new_session_id()
    issued_at = utcnow()
    expires_at = issued_at + SESSION_LIFETIME
    await Session(
        company_id=user.company_id,
        user_id=user.id,
        token_hash=hash_session_id(session_id),
        created_at=issued_at,
        expires_at=expires_at,
    ).insert()
    return LoginResult(user, company, session_id, issued_at, expires_at)


async def resolve_session(session_id: str) -> CurrentUser:
    """For every private request. Raises Unauthorized if the session is no longer valid."""
    session = await Session.find_one(Session.token_hash == hash_session_id(session_id))
    # The TTL index deletes expired sessions about once a minute: check the date as well.
    if session is None or session.expires_at <= utcnow():
        raise Unauthorized
    user = await User.get_scoped(session.company_id, session.user_id)
    if user is None or not user.is_active:
        raise Unauthorized
    return CurrentUser(session_id=session.id, user_id=user.id, company_id=user.company_id)


async def get_session(current: CurrentUser) -> tuple[User, Company]:
    user = await User.get_scoped(current.company_id, current.user_id)
    company = await Company.get(current.company_id)
    if user is None or company is None:
        raise Unauthorized
    return user, company


async def logout(current: CurrentUser) -> None:
    await Session.scoped(current.company_id, Session.id == current.session_id).delete()


async def create_user(company: Company, *, email: str, name: str, password: str) -> User:
    assert company.id is not None  # noqa: S101  # already stored
    email = normalize_email(email)
    if "@" not in email:
        raise Unprocessable("El correo no es válido.")
    check_password_policy(password, context=[email, name, company.name])
    user = User(company_id=company.id, email=email, name=name, password_hash=await _hash(password))
    try:
        return await user.insert()
    except DuplicateKeyError as exc:
        raise Conflict("Ese correo ya tiene una cuenta.") from exc


async def create_company_with_user(
    *, company_name: str, timezone: str, email: str, name: str, password: str
) -> tuple[Company, User]:
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise Unprocessable("La zona horaria no existe. Ejemplo: America/Bogota.") from exc
    company = await Company(name=company_name, timezone=timezone).insert()
    try:
        user = await create_user(company, email=email, name=name, password=password)
    except Exception:
        await company.delete()
        raise
    return company, user
