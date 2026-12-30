"""Baja las series macro (BCRA) y las guarda en bcra.csv. Lo corre GitHub Actions todos los días.

Uso: python actualizar_macro.py [--desde AAAA-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime

import requests

import datos_macro as dm

def calendarios_a_bajar(hoy: date | None = None) -> list[str]:
    """Semestre actual, el anterior y el siguiente (el del siguiente aparece cuando el INDEC lo publica)."""
    hoy = hoy or date.today()
    s = 1 if hoy.month <= 6 else 2
    sems = [(hoy.year, s), (hoy.year if s == 2 else hoy.year - 1, 1 if s == 2 else 2),
            (hoy.year if s == 1 else hoy.year + 1, 2 if s == 1 else 1)]
    return [f"calendario_{x}sem{y}" for y, x in sems]
TABLAS_MUESTRA = [
    "ipc_nacional", "estimador-mensual-de-actividad-economica-nivel-general",
    "estimador-mensual-de-actividad-economica-sectores", "sipm_precios_mayoristas", "indice_salarios",
    "ipi_manufacturero", "encuesta_supermercados", "encuesta_autoservicios", "centros_compras",
    "mercado_trabajo_eph", "pobreza_eph", "icc_precios_construccion", "valorizacion_canastas_cba_cbt",
]


def bajar_calendarios(estado: dict):
    """PDF del calendario de difusión del INDEC (uno por semestre)."""
    for nombre in calendarios_a_bajar():
        url = f"https://www.indec.gob.ar/ftp/cuadros/publicaciones/{nombre}.pdf"
        try:
            r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 404:
                estado["calendarios"][nombre] = "todavía no publicado"
                continue
            r.raise_for_status()
            (dm.CARPETA / f"indec_{nombre}.pdf").write_bytes(r.content)
            estado["calendarios"][nombre] = f"ok ({len(r.content)} bytes)"
        except Exception as e:
            estado["calendarios"][nombre] = f"error: {e}"


def explorar_comercio(estado: dict):
    """Prueba cómo bajar los totales mensuales de expo e impo (agregados de PostgREST o filas sueltas)."""
    tok = dm.token_indec()
    cab = {"Authorization": f"Bearer {tok}"}
    pruebas = {
        "expo_suma": ("comercio_exterior_exportacion_bienes",
                      {"select": "Periodo,rubro_cod,valor_FOB.sum()", "Anio": "eq.2026", "Mes": "eq.10"}),
        "impo_suma": ("comercio_exterior_importacion_bienes",
                      {"select": "Periodo,uso_economico_cod,valor_CIF.sum()", "Anio": "eq.2026", "Mes": "eq.10"}),
        "expo_filas_mes": ("comercio_exterior_exportacion_bienes", {"Anio": "eq.2026", "Mes": "eq.10", "limit": "5"}),
        "impo_filas_mes": ("comercio_exterior_importacion_bienes", {"Anio": "eq.2026", "Mes": "eq.10", "limit": "5"}),
        "nomenclaturas": ("comercio_exterior_nomenclaturas", {"limit": "60", "nombre_columna": "in.(rubro_cod,uso_economico_cod)"}),
        "emae_sect_tipos": ("estimador-mensual-de-actividad-economica-sectores",
                            {"select": "tipo_de_indicador", "anio": "eq.2026", "mes": "eq.10", "codigo": "eq.D"}),
    }
    for k, (t, q) in pruebas.items():
        try:
            r = requests.get(f"{dm.URL_INDEC}/{t}", headers={**cab, "Prefer": "count=exact"}, params=q, timeout=90)
            estado[k] = {"status": r.status_code, "rango": r.headers.get("Content-Range"),
                         "datos": r.json() if r.ok else r.text[:300]}
        except Exception as e:
            estado[k] = f"error: {e}"


def muestra_indec(estado: dict):
    """Muestra de cada tabla del INDEC (último año): columnas y valores posibles, para armar los filtros."""
    salida = {}
    for t in TABLAS_MUESTRA:
        try:
            df = dm.indec(t, order="anio.desc", max_filas=3000)
            info = {"filas": len(df), "columnas": list(df.columns), "distintos": {}}
            for c in df.columns:
                if c in ("valor",):
                    continue
                vals = df[c].dropna().astype(str).unique().tolist()
                info["distintos"][c] = vals[:80] + ([f"... ({len(vals)} en total)"] if len(vals) > 80 else [])
            info["ejemplo"] = df.head(25).astype(str).to_dict("records")
            salida[t] = info
            estado["indec"][t] = f"ok ({len(df)} filas de muestra)"
        except Exception as e:
            estado["indec"][t] = f"error: {e}"
    (dm.CARPETA / "indec_muestra.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default="2024-01-01")
    ap.add_argument("--explorar", action="store_true",
                    help="Bajar también una muestra de las tablas del INDEC y los PDF del calendario")
    a = ap.parse_args()
    estado = {"corrida": datetime.now().isoformat(timespec="seconds"), "bcra": {}, "indec": {}, "calendarios": {},
              "token_indec": "cargado" if dm.token_indec() else "falta"}
    try:
        nuevo = dm.descargar_bcra(date.fromisoformat(a.desde))
        df = dm.guardar_bcra(nuevo)
        for c in ["cer", "tamar", "badlar", "tc_mayorista", "reservas", "inflacion_mensual"]:
            s = df[c].dropna()
            estado["bcra"][c] = f"último {s.index[-1]} = {s.iloc[-1]:,.4f} ({len(s)} datos)"
            print(f"{c:18s} {estado['bcra'][c]}")
    except Exception as e:
        estado["bcra"]["error"] = str(e)
    bajar_calendarios(estado)
    try:
        cal = dm.armar_calendario()
        estado["calendarios"]["informes"] = len(cal)
    except Exception as e:
        estado["calendarios"]["error_lectura"] = str(e)
    if dm.token_indec():
        df_indec = dm.descargar_indec(estado=estado["indec"])
        if len(df_indec):
            df_indec.to_csv(dm.ARCHIVO_INDEC, index=False, float_format="%.6g")
        try:
            rub = dm.descargar_rubros(date.today().year - 2)
            rub.to_csv(dm.ARCHIVO_RUBROS, index=False, float_format="%.6g")
            estado["indec"]["rubros"] = f"{len(rub)} filas, último {rub.periodo.max()}"
        except Exception as e:
            estado["indec"]["rubros"] = f"error: {e}"
        for nombre, fn, archivo in (("emae_sectores", lambda: dm.descargar_emae_sectores(date.today().year - 3),
                                     dm.ARCHIVO_EMAE_SECTORES),
                                    ("comercio", lambda: dm.descargar_comercio(date.today().year - 3),
                                     dm.ARCHIVO_COMERCIO)):
            try:
                d = fn()
                d.to_csv(archivo, index=False, float_format="%.6g")
                estado["indec"][nombre] = f"{len(d)} filas, último {d.periodo.max()}"
            except Exception as e:
                estado["indec"][nombre] = f"error: {e}"
    estado["rem"] = {}
    dm.bajar_rem(estado["rem"])
    estado["itcrm"] = {}
    dm.bajar_itcrm(estado["itcrm"])
    estado["fiscal"] = {}
    try:
        dm.explorar_fiscal(estado["fiscal"])
    except Exception as e:
        estado["fiscal"]["error"] = str(e)
    estado["tdi"] = {}
    try:
        dm.bajar_tdi(estado["tdi"])
    except Exception as e:
        estado["tdi"]["error"] = str(e)
    if a.explorar or os.environ.get("EXPLORAR") == "1":
        muestra_indec(estado)

    (dm.CARPETA / "macro_estado.json").write_text(json.dumps(estado, ensure_ascii=False, indent=1))
    print(json.dumps(estado, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
