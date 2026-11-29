FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
ENV PYTHONUTF8=1 DEMO_MODE=1 PRESENTATION_MODE=1 REMINDERS_ENABLED=0
CMD ["sh", "-c", "python -m app.core.seed && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
