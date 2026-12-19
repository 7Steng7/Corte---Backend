"""Creates a company and its user: uv run python -m app.scripts.create_company"""

import asyncio
import sys
from getpass import getpass

from app.core.config import get_settings
from app.core.db import init_db
from app.core.errors import AppError
from app.modules.auth import service


def ask() -> dict[str, str]:
    return {
        "company_name": input("Nombre de la empresa: ").strip(),
        "timezone": input("Zona horaria [America/Bogota]: ").strip() or "America/Bogota",
        "name": input("Nombre de la persona: ").strip(),
        "email": input("Correo: ").strip(),
        "password": getpass("Contraseña (15 a 128 caracteres): "),
    }


async def create(answers: dict[str, str]) -> bool:
    client = await init_db(get_settings())
    try:
        company, user = await service.create_company_with_user(**answers)
        print(f"Listo: {company.name} ({company.id}), entra con {user.email}.")
        return True
    except AppError as exc:
        print(f"No se creó: {exc.detail}")
        return False
    finally:
        await client.close()


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(create(ask())) else 1)
