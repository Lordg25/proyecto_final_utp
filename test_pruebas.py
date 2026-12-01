import json
import os
import statistics
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

BASE_URL = "http://localhost:8080"
OUTPUT_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figura4_resultados.png")


def http_request(method: str, path: str, payload: dict | None = None, timeout: float = 10.0) -> tuple[int, dict, float]:
    url = f"{BASE_URL}{path}"
    headers = {"Accept": "application/json", "Connection": "close"}
    data_bytes = None
    if payload is not None:
        data_bytes = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url=url, data=data_bytes, headers=headers, method=method)
    inicio = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            latencia_ms = (time.perf_counter() - inicio) * 1000.0
            raw = resp.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
            return resp.status, body, latencia_ms
    except urllib.error.HTTPError as exc:
        latencia_ms = (time.perf_counter() - inicio) * 1000.0
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {"error": raw}
        return exc.code, body, latencia_ms


def ejecutar_p01() -> bool:
    print("=" * 70)
    print("P01: Operación normal CRUD (POST, GET y PATCH en /incidencias)")
    print("=" * 70)

    # 1. POST /incidencias
    nueva_incidencia = {
        "titulo": "Caída de enlace WAN en sede principal",
        "descripcion": "Sin salida a internet en el piso 3 por pérdida de enlace con proveedor",
        "prioridad": "alta",
        "estado": "abierto",
    }
    status_post, body_post, lat_post = http_request("POST", "/incidencias", nueva_incidencia)
    incidencia_creada = body_post.get("incidencia", {})
    inc_id = incidencia_creada.get("id")
    print(
        f"  [POST /incidencias]        HTTP {status_post} | "
        f"instancia={body_post.get('instancia')} | id={inc_id} | {lat_post:.2f} ms"
    )

    # 2. GET /incidencias
    status_get, body_get, lat_get = http_request("GET", "/incidencias")
    lista = body_get.get("incidencias", [])
    encontrada = any(item.get("id") == inc_id for item in lista)
    print(
        f"  [GET /incidencias]         HTTP {status_get} | "
        f"instancia={body_get.get('instancia')} | total={body_get.get('total')} | "
        f"id_encontrado={encontrada} | {lat_get:.2f} ms"
    )

    # 3. PATCH /incidencias/{id}
    status_patch, body_patch, lat_patch = http_request(
        "PATCH", f"/incidencias/{inc_id}", {"estado": "en_proceso"}
    )
    estado_actualizado = body_patch.get("incidencia", {}).get("estado")
    print(
        f"  [PATCH /incidencias/{inc_id}]     HTTP {status_patch} | "
        f"instancia={body_patch.get('instancia')} | nuevo_estado={estado_actualizado} | {lat_patch:.2f} ms"
    )

    aprobado = (
        status_post == 201
        and status_get == 200
        and encontrada
        and status_patch == 200
        and estado_actualizado == "en_proceso"
    )
    print(f"  -> Resultado P01: {'APROBADO' if aprobado else 'FALLIDO'}\n")
    return aprobado


def ejecutar_p02(total_peticiones: int = 10) -> Counter:
    print("=" * 70)
    print(f"P02: Balanceo de carga ({total_peticiones} peticiones consecutivas a GET /health)")
    print("=" * 70)

    conteo = Counter()
    exitosas = 0
    for i in range(1, total_peticiones + 1):
        status_code, body, lat_ms = http_request("GET", "/health")
        instancia = body.get("instancia", "desconocida")
        db_estado = body.get("db", "desconocida")
        if status_code == 200 and body.get("status") == "ok":
            exitosas += 1
            conteo[instancia] += 1
        print(
            f"  Petición {i:02d}/{total_peticiones:02d} -> HTTP {status_code} | "
            f"instancia={instancia} | db={db_estado} | {lat_ms:.2f} ms"
        )

    c_api1 = conteo.get("api-1", 0)
    c_api2 = conteo.get("api-2", 0)
    print(
        f"\n  Resumen P02: exitosas={exitosas}/{total_peticiones} | "
        f"api-1={c_api1} ({c_api1 / total_peticiones * 100:.1f}%) | "
        f"api-2={c_api2} ({c_api2 / total_peticiones * 100:.1f}%)"
    )
    aprobado = exitosas == total_peticiones and c_api1 > 0 and c_api2 > 0
    print(f"  -> Resultado P02: {'APROBADO' if aprobado else 'REVISAR'}\n")
    return conteo


def _tarea_concurrente(indice: int) -> dict:
    try:
        if indice % 5 == 0:
            payload = {
                "titulo": f"Incidencia prueba concurrente #{indice}",
                "descripcion": "Generada automáticamente durante prueba de carga P03",
                "prioridad": "media",
                "estado": "abierto",
            }
            status_code, body, latencia_ms = http_request("POST", "/incidencias", payload)
            ok = status_code == 201
        else:
            status_code, body, latencia_ms = http_request("GET", "/incidencias")
            ok = status_code == 200

        return {
            "indice": indice,
            "ok": ok,
            "status": status_code,
            "instancia": body.get("instancia", "desconocida"),
            "latencia_ms": latencia_ms,
        }
    except Exception as exc:
        return {
            "indice": indice,
            "ok": False,
            "status": 0,
            "instancia": "error",
            "latencia_ms": 0.0,
            "error": str(exc),
        }


def generar_grafica(conteo_instancias: Counter, resultados_ordenados: list[dict], prom_ms: float, max_ms: float) -> None:
    instancias = ["api-1", "api-2"]
    valores = [conteo_instancias.get(inst, 0) for inst in instancias]
    total = sum(valores) if sum(valores) > 0 else 1

    indices = [r["indice"] for r in resultados_ordenados]
    latencias = [r["latencia_ms"] for r in resultados_ordenados]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.8), dpi=200, facecolor="#ffffff")
    fig.suptitle(
        "Resultados de Balanceo y Latencia en Prueba Concurrente",
        fontsize=12.5,
        fontweight="bold",
        color="#1e293b",
    )

    # Izquierda: barras de reparto de carga
    colores = ["#2563eb", "#16a34a"]
    barras = ax1.bar(instancias, valores, color=colores, width=0.45, edgecolor="#1e293b", linewidth=0.7, zorder=3)
    ax1.set_title("Reparto de carga por instancia", fontsize=11, color="#1e293b", pad=10)
    ax1.set_xlabel("Instancia", fontsize=10, color="#334155")
    ax1.set_ylabel("Peticiones atendidas", fontsize=10, color="#334155")
    ax1.set_ylim(0, max(valores + [30]) * 1.2)
    ax1.grid(axis="y", linestyle="--", color="#cbd5e1", alpha=0.8, zorder=0)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    for barra, valor in zip(barras, valores):
        porcentaje = (valor / total) * 100.0
        ax1.text(
            barra.get_x() + barra.get_width() / 2,
            barra.get_height() + 0.7,
            f"{valor} - {porcentaje:.1f}%",
            ha="center",
            va="bottom",
            fontsize=10,
            fontweight="bold",
            color="#0f172a",
        )

    # Derecha: latencia por peticion con linea de promedio
    ax2.plot(
        indices,
        latencias,
        marker="o",
        markersize=3.8,
        linewidth=1.4,
        color="#2563eb",
        label="Latencia en ms",
        zorder=3,
    )
    ax2.axhline(
        prom_ms,
        color="#dc2626",
        linestyle="--",
        linewidth=1.7,
        label=f"Promedio: {prom_ms:.2f} ms | Máximo: {max_ms:.2f} ms",
        zorder=4,
    )
    ax2.set_title("Latencia por petición", fontsize=11, color="#1e293b", pad=10)
    ax2.set_xlabel("Número de petición", fontsize=10, color="#334155")
    ax2.set_ylabel("Tiempo de respuesta en ms", fontsize=10, color="#334155")
    ax2.set_xlim(1, len(indices))
    ax2.set_ylim(0, max(latencias + [10.0]) * 1.28)
    ax2.grid(True, linestyle="--", color="#cbd5e1", alpha=0.8, zorder=0)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(loc="upper right", fontsize=9)

    plt.tight_layout()
    if os.path.exists(OUTPUT_PNG):
        os.remove(OUTPUT_PNG)
    plt.savefig(OUTPUT_PNG)
    plt.close(fig)


def ejecutar_p03(total_peticiones: int = 50, hilos: int = 10) -> bool:
    print("=" * 70)
    print(f"P03: Prueba de concurrencia ({total_peticiones} peticiones con {hilos} hilos)")
    print("=" * 70)

    resultados = []
    with ThreadPoolExecutor(max_workers=hilos) as executor:
        futuros = [executor.submit(_tarea_concurrente, i) for i in range(1, total_peticiones + 1)]
        for futuro in as_completed(futuros):
            resultados.append(futuro.result())

    resultados_ordenados = sorted(resultados, key=lambda r: r["indice"])
    exitosos = [r for r in resultados_ordenados if r["ok"]]
    latencias = [r["latencia_ms"] for r in exitosos]

    tasa_exito = (len(exitosos) / total_peticiones) * 100.0
    lat_promedio = statistics.mean(latencias) if latencias else 0.0
    lat_maxima = max(latencias) if latencias else 0.0
    lat_minima = min(latencias) if latencias else 0.0

    reparto = Counter(r["instancia"] for r in exitosos)
    c_api1 = reparto.get("api-1", 0)
    c_api2 = reparto.get("api-2", 0)

    print(f"  Peticiones exitosas : {len(exitosos)}/{total_peticiones} ({tasa_exito:.2f}%)")
    print(f"  Latencia promedio   : {lat_promedio:.2f} ms")
    print(f"  Latencia mínima     : {lat_minima:.2f} ms")
    print(f"  Latencia máxima     : {lat_maxima:.2f} ms")
    print(
        f"  Reparto instancias  : api-1={c_api1} ({c_api1 / total_peticiones * 100:.1f}%) | "
        f"api-2={c_api2} ({c_api2 / total_peticiones * 100:.1f}%)"
    )

    generar_grafica(reparto, resultados_ordenados, lat_promedio, lat_maxima)
    print(f"  Gráfica generada    : {OUTPUT_PNG}")

    aprobado = len(exitosos) == total_peticiones and lat_promedio < 300.0
    print(f"  -> Resultado P03: {'APROBADO' if aprobado else 'REVISAR'}\n")
    return aprobado


if __name__ == "__main__":
    print("\nIniciando batería de pruebas contra", BASE_URL, "\n")
    ejecutar_p01()
    ejecutar_p02(total_peticiones=10)
    ejecutar_p03(total_peticiones=50, hilos=10)
