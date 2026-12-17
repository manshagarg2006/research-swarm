# Optional container. The native macOS install is the primary target; inside Docker,
# Ollama on the host is reachable at http://host.docker.internal:11434.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RS_HOME=/app \
    RS_DASHBOARD__HOST=0.0.0.0 RS_OLLAMA__BASE_URL=http://host.docker.internal:11434
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md ./
COPY research_swarm ./research_swarm
RUN pip install --no-cache-dir ".[pdf]"
COPY config ./config
RUN mkdir -p data runs && useradd -m rs && chown -R rs /app
USER rs
EXPOSE 8765
CMD ["research-swarm", "dashboard"]
