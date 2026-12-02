FROM python:3.12-slim

# UTC+5 (Qazaqstan) without installing tzdata
ENV TZ="<+05>-5" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE=/data/orderflow.sqlite

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

RUN useradd --create-home appuser && mkdir /data && chown appuser /data
USER appuser
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["sh", "-c", "flask --app app seed ${SEED_DEMO:+--demo} && gunicorn -w 2 -b 0.0.0.0:8000 'app:create_app()'"]
