FROM python:3.12-slim
WORKDIR /app

# Copy the shared library first so pip can resolve the local dep.
COPY services/shared /app/shared
COPY services/bff/pyproject.toml /app/

RUN pip install --no-cache-dir -e /app/shared && \
    pip install --no-cache-dir -e .

COPY services/bff/app /app/app
COPY web /app/web

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--reload"]
