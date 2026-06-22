FROM python:3.12-slim
WORKDIR /app

COPY services/shared /app/shared
COPY services/access/pyproject.toml /app/

RUN pip install --no-cache-dir -e /app/shared && \
    pip install --no-cache-dir -e .

COPY services/access/app /app/app

EXPOSE 8083
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8083", "--reload"]
