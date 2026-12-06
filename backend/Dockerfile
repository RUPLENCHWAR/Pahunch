# Pahunch backend for Cloud Run (us-central1, next to Gemini Live on Vertex AI).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY pyproject.toml ./
RUN python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/req.txt \
 && pip install --no-cache-dir -r /tmp/req.txt
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
# Migrate, seed demo data only if the database is empty, then serve. Cloud Run sets $PORT.
CMD ["sh", "-c", "python -m alembic upgrade head && python -m app.data.seed && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*'"]
