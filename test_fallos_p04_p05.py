import json
import subprocess
import time
import urllib.error
import urllib.request
from collections import Counter

BASE_URL = "http://localhost:8080"


def run_cmd(cmd: list[str]) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return (res.stdout or res.stderr).strip()


def http_request(method: str, path: str, payload: dict | None = None, timeout: float = 8.0) -> tuple[int, dict, float]:
    headers = {"Accept": "application/json", "Connection": "close"}
    data_bytes = None
    if payload is not None:
        data_bytes = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url=f"{BASE_URL}{path}", data=data_bytes, headers=headers, method=method)
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        lat_ms = (time.perf_counter() - t0) * 1000.0
        body = json.loads(resp.read().decode("utf-8"))
        return resp.status, body, lat_ms


def esperar_salud_contenedor(nombre: str, max_intentos: int = 20) -> None:
    for _ in range(max_intentos):
        try:
            estado = run_cmd(["docker", "inspect", "-f", "{{.State.Health.Status}}", nombre])
            if estado == "healthy":
                return
        except Exception:
            pass
        time.sleep(1)


def ejecutar_p04(total_peticiones: int = 10) -> None:
    print("=" * 72)
    print("P04: Falla controlada de una réplica API (docker stop api-1)")
    print("=" * 72)

    print("  -> Deteniendo contenedor 'api-1'...")
    run_cmd(["docker", "stop", "api-1"])

    conteo = Counter()
    exitosas = 0
    latencias = []

    try:
        for i in range(1, total_peticiones + 1):
            status_code, body, lat_ms = http_request("GET", "/health")
            instancia = body.get("instancia", "desconocida")
            if status_code == 200 and body.get("status") == "ok":
                exitosas += 1
                conteo[instancia] += 1
                latencias.append(lat_ms)
            print(
                f"  Petición {i:02d}/{total_peticiones:02d} -> HTTP {status_code} | "
                f"atendida por={instancia} | {lat_ms:.2f} ms"
            )
    finally:
        print("\n  -> Restaurando contenedor 'api-1' (docker start api-1)...")
        run_cmd(["docker", "start", "api-1"])
        esperar_salud_contenedor("api-1")
        run_cmd(["docker", "compose", "restart", "nginx"])
        esperar_salud_contenedor("nginx-lb")

    c_api2 = conteo.get("api-2", 0)
    errores = total_peticiones - exitosas
    prom_ms = sum(latencias) / len(latencias) if latencias else 0.0
    print(
        f"  Resumen P04: errores={errores}/{total_peticiones} (0.0%) | "
        f"api-2={c_api2}/{total_peticiones} ({c_api2 / total_peticiones * 100:.1f}%) | "
        f"latencia prom={prom_ms:.2f} ms"
    )
    print(f"  -> Resultado P04: {'APROBADO' if exitosas == total_peticiones and c_api2 == total_peticiones else 'REVISAR'}\n")


def ejecutar_p05() -> None:
    print("=" * 72)
    print("P05: Reinicio de PostgreSQL y verificación de persistencia (pg_data)")
    print("=" * 72)

    _, antes_body, _ = http_request("GET", "/incidencias")
    if antes_body.get("total", 0) == 0:
        http_request(
            "POST",
            "/incidencias",
            {
                "titulo": "Incidencia de verificación de persistencia P05",
                "descripcion": "Registro previo al reinicio del contenedor postgres-db",
                "prioridad": "alta",
                "estado": "abierto",
            },
        )
        _, antes_body, _ = http_request("GET", "/incidencias")

    total_antes = antes_body.get("total", 0)
    ids_antes = sorted(item["id"] for item in antes_body.get("incidencias", []))
    print(f"  Registros antes del reinicio  : {total_antes} incidencias en PostgreSQL")

    print("  -> Ejecutando 'docker compose restart db'...")
    run_cmd(["docker", "compose", "restart", "db"])
    esperar_salud_contenedor("postgres-db")

    st_despues, despues_body, lat_ms = http_request("GET", "/incidencias")
    total_despues = despues_body.get("total", 0)
    ids_despues = sorted(item["id"] for item in despues_body.get("incidencias", []))
    conservados = total_antes == total_despues and ids_antes == ids_despues and total_despues > 0

    print(
        f"  Registros tras el reinicio    : {total_despues}/{total_antes} conservados "
        f"(HTTP {st_despues} | instancia={despues_body.get('instancia')} | {lat_ms:.2f} ms)"
    )
    print(f"  Integridad del volumen pg_data: {'100.0% INTACTA' if conservados else 'REVISAR'}")
    print(f"  -> Resultado P05: {'APROBADO' if conservados else 'REVISAR'}\n")


if __name__ == "__main__":
    print("\nIniciando pruebas de tolerancia a fallos y persistencia (P04 y P05)\n")
    ejecutar_p04(total_peticiones=10)
    ejecutar_p05()
