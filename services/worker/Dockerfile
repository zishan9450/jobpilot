FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY config ./config
RUN pip install --no-cache-dir ".[worker]"

EXPOSE 8000
CMD ["uvicorn", "jobpilot.worker.app:app", "--host", "0.0.0.0", "--port", "8000"]
