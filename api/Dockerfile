FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
COPY api ./api
RUN pip install .

COPY content ./content

EXPOSE 8000
CMD ["uvicorn", "sawti.main:app", "--host", "0.0.0.0", "--port", "8000"]
