# Corte: API

Backend de Corte, que prepara el reporte mensual de una empresa: calcula las métricas con sus datos, redacta el análisis con IA y verifica cada cifra antes de publicarlo.

> **Estado:** en desarrollo. Ya funcionan las cuentas y la sesión; siguen las fuentes de datos, las métricas y los reportes.

## Lo que ya está

- **Sesión en el servidor:** cookie `HttpOnly` que se puede cerrar al instante y límite de intentos de acceso.
- **Contraseñas:** Argon2id con pepper, según la guía NIST SP 800-63B.
- **Empresas separadas:** las consultas de cada empresa pasan por un filtro común, con pruebas que lo verifican.
- **Errores claros:** formato RFC 9457, con mensajes en español.

## Tecnología

Python 3.13 · FastAPI · MongoDB Atlas (Beanie) · pytest con MongoDB real en Docker

## Correrlo en local

Requiere Python 3.13, [`uv`](https://docs.astral.sh/uv/) y Docker.

```bash
uv sync
cp .env.example .env     # y genera los dos secretos como indica el archivo
docker compose up -d
uv run python -m app.scripts.create_company
uv run uvicorn app.main:create_app --factory --reload
```

La API queda en `http://localhost:8000` y su documentación en `/api/docs`. Para las pruebas: `uv run pytest`.

---

Hecho por Sebastian Moreno · [stengdeveloper.online](https://stengdeveloper.online)
