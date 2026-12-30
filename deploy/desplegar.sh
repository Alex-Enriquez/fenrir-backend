#!/bin/bash
# Despliega (o actualiza) Fenrir en este servidor.
#   ./deploy/desplegar.sh            -> primera vez o actualizacion normal
#   ./deploy/desplegar.sh --sin-git  -> no baja cambios de GitHub, solo reconstruye
# Requiere: docker (con compose), git. Variables opcionales:
#   FENRIR_FRONTEND=/ruta/al/frontend   (por defecto ../fenrir-frontend, se clona si no existe)
#   FENRIR_DOCKER="sudo docker"         (si tu usuario no esta en el grupo docker)
set -e
cd "$(dirname "${BASH_SOURCE[0]}")/.."
BACK="$(pwd)"
FRONT="${FENRIR_FRONTEND:-$BACK/../fenrir-frontend}"
DOCKER="${FENRIR_DOCKER:-docker}"
COMPOSE="$DOCKER compose -f docker-compose.prod.yml --env-file .env"
FRONT_REPO="https://github.com/Alex-Enriquez/fenrir-frontend.git"

ok()   { echo -e "\033[32m✔\033[0m $*"; }
paso() { echo -e "\n\033[1m== $* ==\033[0m"; }
alto() { echo -e "\033[31m✘ $*\033[0m"; exit 1; }

paso "1. Comprobaciones"
$DOCKER info >/dev/null 2>&1 || alto "Docker no responde. Si necesita sudo:  FENRIR_DOCKER=\"sudo docker\" ./deploy/desplegar.sh"
$DOCKER compose version >/dev/null 2>&1 || alto "Falta el plugin «docker compose»."
ok "Docker listo"

paso "2. Configuracion (.env)"
if [ ! -f .env ]; then
  [ -f .env.produccion.example ] || alto "Falta .env.produccion.example"
  cp .env.produccion.example .env && chmod 600 .env
  gen() { python3 -c "import secrets;print(secrets.token_urlsafe(${1:-48}))"; }
  SK="$(gen 60)"; DBP="$(gen 24)"
  FK="$($DOCKER run --rm python:3.13-slim sh -c 'pip install -q cryptography >/dev/null 2>&1 && python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"')"
  [ -n "$FK" ] || alto "No pude generar la FERNET_KEY"
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$SK|; s|^DB_PASSWORD=.*|DB_PASSWORD=$DBP|; s|^FERNET_KEY=.*|FERNET_KEY=$FK|" .env
  ok "Se creo .env con llaves nuevas."
  echo -e "\033[33m  IMPORTANTE: guarda FERNET_KEY y DB_PASSWORD (están en $BACK/.env) en tu gestor de contraseñas."
  echo -e "  Sin FERNET_KEY no se pueden leer las contraseñas guardadas dentro de Fenrir.\033[0m"
  echo "  Revisa ALLOWED_HOSTS / CSRF_TRUSTED_ORIGINS / WEB_PORT en .env y vuelve a correr este script si los cambias."
else
  ok ".env ya existe (no se toca)"
fi
grep -v '^#' .env | grep -q '=GENERAR' && alto ".env aun tiene valores GENERAR; ponles valor o borra .env para que se cree de nuevo."

if [ "$1" != "--sin-git" ]; then
  paso "3. Codigo"
  git pull --ff-only || alto "No pude actualizar el backend (¿cambios locales?)."
  if [ -d "$FRONT/.git" ]; then (cd "$FRONT" && git pull --ff-only) || alto "No pude actualizar el frontend."
  else git clone "$FRONT_REPO" "$FRONT" || alto "No pude clonar el frontend."; fi
  ok "Codigo al dia"
fi
[ -d "$FRONT" ] || alto "No encuentro el frontend en $FRONT"

paso "4. Compilar la aplicacion web"
# Se vacía la carpeta SIN borrarla: si se borrara, nginx se quedaría apuntando a la carpeta vieja.
mkdir -p deploy/web && find deploy/web -mindepth 1 -delete
$DOCKER run --rm -v "$FRONT":/app -w /app -e VITE_API_URL=/api -e HOME=/tmp -e npm_config_cache=/tmp/.npm -u "$(id -u):$(id -g)" node:22-alpine \
  sh -c "npm ci --no-audit --no-fund && npm run build" || alto "Fallo la compilacion del frontend."
cp -r "$FRONT/dist/." deploy/web/
ok "Aplicacion compilada"

paso "5. Levantar servicios"
mkdir -p "$(grep -E '^BACKUP_DIR=' .env | cut -d= -f2- | sed "s|^\.\./|$BACK/../|")" 2>/dev/null || true
$COMPOSE up -d --build
# nginx guarda la direccion del backend al arrancar; si el backend se recrea, hay que reiniciarlo para evitar el 502.
$COMPOSE restart web
ok "Contenedores arriba"

paso "6. Verificar"
PUERTO="$(grep -E '^WEB_PORT=' .env | cut -d= -f2)"; PUERTO="${PUERTO:-8080}"
for i in $(seq 1 30); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PUERTO/api/" || true)"
  [ "$code" = "401" ] || [ "$code" = "200" ] && break; sleep 2
done
[ "$code" = "401" ] || [ "$code" = "200" ] || { $COMPOSE logs --tail 40 backend; alto "La API no respondio (codigo $code)."; }
ok "La API responde (codigo $code)"
curl -s "http://127.0.0.1:$PUERTO/" | grep -q '<div id="root"' && ok "La pagina carga" || alto "La pagina no carga."
echo -e "\nListo.  Abre:  http://IP-DEL-SERVIDOR:$PUERTO"
echo "Primera vez: crea tu usuario administrador con:"
echo "  $DOCKER exec -it fenrir_backend python manage.py createsuperuser"
