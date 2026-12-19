from datetime import timedelta

from app.core.clock import utcnow
from app.modules.companies.models import Company


async def test_dates_come_back_in_utc(database: None):
    company = await Company(name="Operaciones Ejemplo", timezone="America/Bogota").insert()
    stored = await Company.get(company.id)
    assert stored is not None
    assert stored.created_at.utcoffset() == timedelta(0)
    assert utcnow() - stored.created_at < timedelta(minutes=1)
