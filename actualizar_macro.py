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

CALENDARIOS = ["calendario_2sem2026", "calendario_1sem2027"]
TABLAS_MUESTRA = [
    "ipc_nacional", "estimador-mensual-de-actividad-economica-nivel-general",
    "estimador-mensual-de-actividad-economica-sectores", "sipm_precios_mayoristas", "indice_salarios",
    "ipi_manufacturero", "encuesta_supermercados", "encuesta_autoservicios", "centros_compras",
    "mercado_trabajo_eph", "pobreza_eph", "icc_precios_construccion", "valorizacion_canastas_cba_cbt",
]


def bajar_calendarios(estado: dict):
    """PDF del calendario de difusión del INDEC (uno por semestre)."""
    for nombre in CALENDARIOS:
        url = f"https://www.indec.gob.ar/ftp/cuadros/publicaciones/{nombre}.pdf"
        try:
            r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            (dm.CARPETA / f"indec_{nombre}.pdf").write_bytes(r.content)
            estado["calendarios"][nombre] = f"ok ({len(r.content)} bytes)"
        except Exception as e:
            estado["calendarios"][nombre] = f"error: {e}"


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
    if a.explorar or os.environ.get("EXPLORAR") == "1":
        bajar_calendarios(estado)
        muestra_indec(estado)
    (dm.CARPETA / "macro_estado.json").write_text(json.dumps(estado, ensure_ascii=False, indent=1))
    print(json.dumps(estado, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
