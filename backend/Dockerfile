FROM python:3.11-slim

WORKDIR /app

# Dependencies in their own layer so `docker build` only reinstalls them when
# requirements.txt actually changes, not on every source edit.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Non-root user; chown after COPY so it owns everything it needs to write
# (the default SQLite file lands at /app/book_api.db).
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
