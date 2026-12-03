# Arquitectura de microservicios contenerizados con tolerancia a fallos en la capa de aplicación

Proyecto final del curso Servicios Cloud, Universidad Tecnológica del Perú (UTP).

## Arquitectura

Sistema ligero de gestión de incidencias TI desplegado sobre cuatro servicios contenerizados con Docker Compose conectados en la red bridge `cloud-net`:

- `nginx-lb`: proxy inverso y balanceador HTTP Round-Robin expuesto en el puerto `8080`.
- `api-1` y `api-2`: dos réplicas de la API REST desarrollada con Python 3.11 y FastAPI en el puerto interno `8000`.
- `postgres-db`: base de datos PostgreSQL 16 con almacenamiento persistente mediante el volumen `pg_data`.

## Estructura del proyecto

- `api/main.py`: API REST con inicialización automática de la tabla `incidencias` y endpoints `/health` e `/incidencias`.
- `api/static/index.html` y `api/static/styles.css`: interfaz web para gestionar incidencias y probar el balanceo de carga.
- `api/Dockerfile` y `api/requirements.txt`: empaquetado de la aplicación FastAPI.
- `nginx/nginx.conf`: configuración del balanceador `backend_api` con tolerancia a fallos (`max_fails=2`, `fail_timeout=10s`, `proxy_connect_timeout 2s`).
- `docker-compose.yml`: orquestación completa de los cuatro contenedores y políticas de salud (`service_healthy`).
- `test_pruebas.py`: pruebas P01, P02 y P03 con generación de `figura4_resultados.png`.
- `test_fallos_p04_p05.py`: pruebas P04 de caída controlada de `api-1` y P05 de persistencia tras reiniciar PostgreSQL.

## Ejecución rápida

```bash
docker compose up --build -d
docker compose ps
```

Abrir en el navegador:

- Interfaz web: `http://localhost:8080/`
- Documentación Swagger: `http://localhost:8080/docs`

## Ejecución de pruebas

```bash
python test_pruebas.py
python test_fallos_p04_p05.py
```
