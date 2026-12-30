
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/pulsedeploy.db

WORKDIR /app

COPY requirements.txt .

# Upgrade pip and setuptools to patched versions
RUN python -m pip install --no-cache-dir --upgrade pip "setuptools>=84.1.0" \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Create non-root application user
RUN useradd --uid 10001 --no-create-home app \
    && mkdir /data \
    && chown app /data

USER 10001

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

