from app.modules.auth import service
from app.modules.auth.models import User
from app.modules.companies.models import Company

EMAIL = "laura@example.com"
PASSWORD = "lluvia de verano en la montaña"


async def make_company(
    name: str = "Operaciones Ejemplo SAS", email: str = EMAIL
) -> tuple[Company, User]:
    return await service.create_company_with_user(
        company_name=name,
        timezone="America/Bogota",
        email=email,
        name="Laura Méndez",
        password=PASSWORD,
    )
