FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
COPY api ./api
COPY mcp_servers ./mcp_servers
RUN pip install .

COPY content ./content
ENV SAWTI_CONTENT_DIR=/app/content

EXPOSE 8000
CMD ["uvicorn", "sawti.main:app", "--host", "0.0.0.0", "--port", "8000"]
