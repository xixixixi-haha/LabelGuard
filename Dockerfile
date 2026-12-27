FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    MODEL_REQUEST_LIMIT=0 \
    VISION_TIMEOUT_SECONDS=60 \
    MODEL_TIMEOUT_SECONDS=30 \
    REQUEST_DEADLINE_SECONDS=90

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY schemas/ ./schemas/
COPY data/ ./data/

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import http.client,json,os; c=http.client.HTTPConnection('127.0.0.1',int(os.environ.get('PORT') or os.environ.get('APP_PORT','8000')),timeout=3); c.request('GET','/healthz'); r=c.getresponse(); assert r.status==200 and json.loads(r.read())=={'status':'ok'}"
CMD ["python", "-m", "app.main"]
