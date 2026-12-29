"""Datos macro desde las API públicas del BCRA y del INDEC.

- BCRA, Estadísticas Monetarias v4.0 (sin clave): https://api.bcra.gob.ar/estadisticas/v4.0/monetarias
- INDEC, Catálogo API-INDEC (token JWT gratis, vence a los 180 días): https://api.indec.gob.ar/v1/
  El token se lee de st.secrets["INDEC_API_TOKEN"] o de la variable de entorno INDEC_API_TOKEN.

actualizar_macro.py (GitHub Actions, todos los días) baja las series y las guarda en bcra.csv;
la app lee ese archivo. Así la página no depende de que las API respondan en el momento.
"""
from __future__ import annotations

import os
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

CARPETA = Path(__file__).parent
ARCHIVO_BCRA = CARPETA / "bcra.csv"

URL_BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"
URL_INDEC = "https://api.indec.gob.ar/v1"

# Variables del BCRA que guardamos (nombre de columna → idVariable de la API v4)
VARIABLES_BCRA = {
    "cer": 30,                   # CER (base 2.2.02=1), diario, publicado hasta el 15 del mes siguiente
    "tamar": 44,                 # TAMAR bancos privados, % TNA
    "tamar_tea": 45,             # TAMAR bancos privados, % TEA
    "badlar": 7,                 # BADLAR bancos privados, % TNA
    "tm20": 8,                   # TM20 bancos privados, % TNA
    "plazo_fijo_30d": 12,        # Depósitos a 30 días, % TNA
    "tc_mayorista": 5,           # Com. A 3500
    "tc_minorista": 4,           # promedio vendedor
    "reservas": 1,               # millones de USD
    "base_monetaria": 15,        # millones de $
    "inflacion_mensual": 27,     # %, mensual
    "inflacion_interanual": 28,  # %, mensual
    "rem_12m": 29,               # mediana REM próximos 12 meses, %
}


# ---------------------------------------------------------------- BCRA
def bcra_serie(id_variable: int, desde: date | None = None, hasta: date | None = None,
               sesion: requests.Session | None = None) -> pd.Series:
    """Serie de una variable del BCRA (fecha → valor), paginando de a 3000 datos."""
    sesion = sesion or requests.Session()
    params = {"limit": 3000, "offset": 0}
    if desde:
        params["desde"] = f"{desde:%Y-%m-%d}"
    if hasta:
        params["hasta"] = f"{hasta:%Y-%m-%d}"
    datos = {}
    while True:
        r = sesion.get(f"{URL_BCRA}/{id_variable}", params=params, timeout=60)
        r.raise_for_status()
        j = r.json()
        res = j.get("results") or []
        detalle = res[0].get("detalle", []) if res else []
        for x in detalle:
            datos[pd.Timestamp(x["fecha"]).date()] = float(x["valor"])
        total = (j.get("metadata") or {}).get("resultset", {}).get("count", 0)
        params["offset"] += params["limit"]
        if not detalle or params["offset"] >= total:
            break
    return pd.Series(datos, dtype=float).sort_index()


def descargar_bcra(desde: date = date(2024, 1, 1), variables: dict[str, int] | None = None) -> pd.DataFrame:
    """Todas las variables en una tabla (fecha × variable). El CER se pide hasta 60 días adelante
    porque el BCRA lo publica por anticipado (hasta el día 15 del mes siguiente)."""
    variables = variables or VARIABLES_BCRA
    sesion = requests.Session()
    hasta = date.today() + timedelta(days=60)
    cols = {}
    for nombre, idv in variables.items():
        cols[nombre] = bcra_serie(idv, desde, hasta, sesion)
        time.sleep(0.3)  # sin apuro: no saturar la API
    df = pd.DataFrame(cols)
    df.index.name = "fecha"
    return df.sort_index()


def guardar_bcra(nuevo: pd.DataFrame, archivo: Path = ARCHIVO_BCRA) -> pd.DataFrame:
    """Mezcla con lo que ya había (lo nuevo pisa) y guarda."""
    if archivo.exists():
        viejo = leer_bcra(archivo)
        nuevo = nuevo.combine_first(viejo)
    nuevo = nuevo.sort_index()
    nuevo.to_csv(archivo, float_format="%.10g")
    return nuevo


def leer_bcra(archivo: Path = ARCHIVO_BCRA) -> pd.DataFrame:
    """bcra.csv como tabla (índice: fecha como date). Vacía si no existe."""
    if not archivo.exists():
        return pd.DataFrame()
    df = pd.read_csv(archivo, parse_dates=["fecha"]).set_index("fecha")
    df.index = df.index.date
    df.index.name = "fecha"
    return df


def serie_bcra(nombre: str, archivo: Path = ARCHIVO_BCRA) -> pd.Series:
    """Una columna de bcra.csv sin vacíos (vacía si no está)."""
    df = leer_bcra(archivo)
    if nombre not in df:
        return pd.Series(dtype=float)
    return df[nombre].dropna()


# ---------------------------------------------------------------- INDEC
def token_indec() -> str | None:
    try:
        import streamlit as st
        t = st.secrets.get("INDEC_API_TOKEN")
        if t:
            return t
    except Exception:
        pass
    return os.environ.get("INDEC_API_TOKEN")


def indec(tabla: str, token: str | None = None, max_filas: int | None = None, **filtros) -> pd.DataFrame:
    """Una tabla del Catálogo API-INDEC (filtros estilo PostgREST, ej. region='eq.Nacional',
    order='periodo'). Pagina de a 1000 filas (hasta max_filas si se indica)."""
    token = token or token_indec()
    if not token:
        raise RuntimeError("Falta INDEC_API_TOKEN (en st.secrets o variable de entorno).")
    cab = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    filas, offset = [], 0
    while True:
        r = requests.get(f"{URL_INDEC}/{tabla}", headers=cab,
                         params={**filtros, "limit": 1000, "offset": offset}, timeout=60)
        r.raise_for_status()
        lote = r.json()
        if isinstance(lote, dict):  # algunas respuestas vienen envueltas
            lote = lote.get("data") or lote.get("results") or []
        filas += lote
        if len(lote) < 1000 or (max_filas and len(filas) >= max_filas):
            break
        offset += 1000
    return pd.DataFrame(filas)
