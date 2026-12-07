FROM python:3.11-slim AS builder

WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends gcc libffi-dev \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --user --no-cache-dir -r requirements.txt

FROM python:3.11-slim

LABEL maintainer="AI Revit Team"
LABEL description="AI Revit MCP Server (SSE transport for Docker; stdio for local)"

RUN groupadd -r revit && useradd -r -g revit -d /app -s /bin/bash revit
WORKDIR /app

COPY --from=builder /root/.local /home/revit/.local
ENV PATH=/home/revit/.local/bin:$PATH

COPY src/ ./src/
COPY docker/config/ ./config/
COPY docker/entrypoint.sh ./docker/entrypoint.sh
RUN chmod +x ./docker/entrypoint.sh

USER revit
EXPOSE 8000

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["--transport", "sse"]
