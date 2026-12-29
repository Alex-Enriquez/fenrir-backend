#!/bin/sh
# Arranque del backend en el contenedor: espera a la base, aplica migraciones y levanta gunicorn.
set -e
python - <<'PY'
import os, time, psycopg2
for i in range(60):
    try:
        psycopg2.connect(dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
                         host=os.environ["DB_HOST"], port=os.environ["DB_PORT"]).close()
        break
    except Exception as e:
        print("esperando a la base de datos...", e.__class__.__name__); time.sleep(2)
else:
    raise SystemExit("la base de datos no responde")
PY
python manage.py migrate --noinput
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers "${GUNICORN_WORKERS:-3}" --timeout 120 --access-logfile -
