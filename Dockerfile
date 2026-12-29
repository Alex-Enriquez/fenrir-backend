FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Los estaticos (del /admin y de la API) se juntan al construir; las llaves de aqui son solo de relleno.
RUN SECRET_KEY=relleno DB_NAME=x DB_USER=x DB_PASSWORD=x DB_HOST=x DB_PORT=5432 FERNET_KEY=relleno \
    python manage.py collectstatic --noinput
RUN chmod +x deploy/entrada.sh
EXPOSE 8000
ENTRYPOINT ["deploy/entrada.sh"]
