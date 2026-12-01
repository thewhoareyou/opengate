FROM python:3.14-slim

WORKDIR /app

# tzdata is required: all app timestamps are server-local time and TZ must work
RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY opengate/ opengate/
COPY run.py .

ENV OPENGATE_DB_PATH=/data/opengate.db
VOLUME /data

EXPOSE 8000

# single worker is deliberate: SQLite + one community = no concurrency problem to solve
CMD ["uvicorn", "opengate.main:app", "--host", "0.0.0.0", "--port", "8000"]
