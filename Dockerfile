FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependências de sistema mínimas (build + curl para healthcheck)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copia metadados e código-fonte
COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY examples/ ./examples/

# Instala a lib com todos os extras (postgres, knowledge, rerank, mcp, api)
RUN pip install --upgrade pip && \
    pip install -e ".[all]"

EXPOSE 8000

CMD ["uvicorn", "lkthink_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]