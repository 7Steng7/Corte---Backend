# Corte: API

Backend de Corte, que prepara el reporte mensual de una empresa: calcula las métricas con sus datos, redacta el análisis con IA y verifica cada cifra antes de publicarlo.

> **Estado:** en desarrollo. Ya funciona todo el recorrido, de subir los datos a publicar el reporte; sigue la puesta en producción.

## Lo que ya está

- **Fuentes:** lee Excel y CSV, detecta los tipos, omite duplicados y avisa qué filas tienen problemas.
- **Métricas sin código:** cada definición se convierte en una consulta de DuckDB con valores parametrizados.
- **Reportes verificados:** Claude redacta a partir de cifras ya calculadas, nunca recibe las filas, y el código comprueba que cada número exista en el cálculo. Si uno no coincide, el reporte no se puede aprobar.
- **Publicación:** al aprobar se crean el PDF, un enlace web de solo lectura y los datos para Power BI o Looker Studio.
- **Preguntas:** Claude reconoce qué pregunta aprobada se hizo y el código calcula y escribe la respuesta.
- **Automatización:** el borrador del mes se genera solo en el día hábil elegido, con los festivos de Colombia, y los datos vencidos se borran.
- **Gasto de IA controlado:** cada empresa tiene un tope mensual; al llegar, el producto sigue sin IA.
- **Sesión en el servidor:** cookie `HttpOnly` que se puede cerrar al instante y límite de intentos de acceso.
- **Contraseñas:** Argon2id con pepper, según la guía NIST SP 800-63B.
- **Empresas separadas:** las consultas de cada empresa pasan por un filtro común, con pruebas que lo verifican.
- **Errores claros:** formato RFC 9457, con mensajes en español.

## Tecnología

Python 3.13 · FastAPI · DuckDB · MongoDB Atlas (Beanie) · Claude · pytest con MongoDB real en Docker

## Correrlo en local

Requiere Python 3.13, [`uv`](https://docs.astral.sh/uv/) y Docker.

```bash
uv sync
cp .env.example .env     # y genera los dos secretos como indica el archivo
docker compose up -d
uv run python -m app.scripts.create_company
uv run uvicorn app.main:create_app --factory --reload
```

Sin `ANTHROPIC_API_KEY` todo funciona igual, pero el texto del reporte lo escribe el código y solo describe las cifras.

La API queda en `http://localhost:8000` y su documentación en `/api/docs`. Para las pruebas: `uv run pytest`.

---

Hecho por Sebastian Moreno · [stengdeveloper.online](https://stengdeveloper.online)
