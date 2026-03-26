FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY scripts/ scripts/
COPY data/ data/
COPY config/ config/
COPY server.py .
COPY frontend/ frontend/

RUN mkdir -p /app/output

EXPOSE 8000

# Default: run the FastAPI dashboard server
CMD ["python", "server.py"]
