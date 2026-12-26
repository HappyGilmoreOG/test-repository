FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY plantmon ./plantmon
RUN pip install --no-cache-dir . && useradd -r -u 1000 plantmon && mkdir -p /data /config && chown plantmon /data /config
COPY config/plant.example.yaml config/demo-plant.yaml /app/config/
USER plantmon
VOLUME ["/data", "/config"]
EXPOSE 8080 8090
# Default: run a plant. Override the command for the corporate server (see docker-compose.yml).
CMD ["plantmon", "plant", "--config", "/config/plant.yaml", "--db", "/data/plant.db", "--port", "8080"]
