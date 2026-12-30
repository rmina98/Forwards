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
    "banda_inferior": 1187,      # régimen de bandas cambiarias, $ por USD
    "banda_superior": 1188,
    "compras_divisas": 78,       # variación de reservas por compra de divisas, millones de USD (diario)
    # --- liquidez (montos y stocks en millones de $; tasas en % TNA)
    "pases_1d_tasa": 150,        # pases entre terceros a 1 día
    "pases_1d_monto": 151,
    "baibar_tasa": 146,          # call entre bancos privados
    "baibar_monto": 147,
    "call_tasa": 148,            # préstamos entre entidades financieras locales
    "call_monto": 149,
    "adelantos_1_7": 145,        # adelantos en cta. cte. 1-7 días, $10 M o más, empresas
    "pases_activos_bcra": 154,   # el BCRA presta pesos a los bancos
    "pases_pasivos_bcra": 152,
    "encajes": 19,               # depósitos de las entidades en cuenta corriente en el BCRA
    "efectivo_bancos": 18,
    "circulacion": 16,
    "tesoro_pesos_bcra": 1265,   # depósitos del gobierno en el BCRA en pesos
    "dep_privados": 100,         # depósitos en pesos del sector privado no financiero (total)
    "dep_plazo_priv": 96,        # plazo fijo tradicional (no ajustable) del sector privado, pesos
    "dep_plazo_uva_priv": 97,    # plazo fijo UVA del sector privado
    "dep_otros_priv": 98,        # otros depósitos del sector privado (vista = total − plazo − otros)
    "prestamos_privados": 117,   # préstamos en pesos al sector privado
    # crédito al sector privado por línea: en pesos (millones de $) y en dólares (millones de US$)
    "cred_ars_adelantos": 110, "cred_ars_documentos": 111, "cred_ars_hipotecarios": 112,
    "cred_ars_prendarios": 113, "cred_ars_personales": 114, "cred_ars_tarjetas": 115, "cred_ars_otros": 116,
    "cred_usd_adelantos": 118, "cred_usd_documentos": 119, "cred_usd_hipotecarios": 120,
    "cred_usd_prendarios": 121, "cred_usd_personales": 122, "cred_usd_tarjetas": 123, "cred_usd_otros": 124,
    "cred_usd_total": 125,
    "m2_privado_ia": 25,         # var. interanual del promedio móvil 30 días del M2 privado
    # --- dónde tienen los pesos los bancos (stocks, millones de $)
    "dep_pesos_total": 91,       # depósitos en pesos de los sectores público y privado no financieros
    "titulos_bancos": 1273,      # títulos valores en cartera de las entidades
    "prestamos_total": 1275,     # préstamos al total de sectores
    # --- factores de explicación de la base monetaria (efecto diario, millones de $)
    "fbm_total": 46, "fbm_divisas_privado": 47, "fbm_divisas_tesoro": 48, "fbm_adelantos_tesoro": 49,
    "fbm_utilidades": 50, "fbm_resto_tesoro": 51, "fbm_pases": 52, "fbm_leliq": 53, "fbm_redescuentos": 54,
    "fbm_intereses": 55, "fbm_lebac": 56, "fbm_cuasimonedas": 57, "fbm_lefi": 58, "fbm_otros": 59,
    # usos: en qué se convirtió la variación de la base
    "fbm_uso_publico": 60, "fbm_uso_bancos": 61, "fbm_uso_cheques": 62, "fbm_uso_ctacte": 63,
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


# ---------------------------------------------------------------- INDEC: indicadores principales
# Cada indicador: tabla de la API, filtros comunes y, por medida, filtros propios.
# Medidas: "m" = variación mensual (desestacionalizada si existe), "ia" = interanual, "nivel" = tasa.
# "bueno": qué dirección es buena noticia ("baja" para precios, "sube" para actividad).
INDICADORES_INDEC = {
    "ipc": dict(nombre="Inflación (IPC)", tabla="ipc_nacional", bueno="baja",
                base={"region": "Nacional", "descripcion": "Nivel General"},
                medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"},
                         "nivel": {"tipo_de_indicador": "Indice"}}),
    "ipc_nucleo": dict(nombre="Inflación núcleo", tabla="ipc_nacional", bueno="baja",
                       base={"region": "Nacional", "descripcion": "Núcleo"},
                       medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"}}),
    "ipc_regulados": dict(nombre="Inflación regulados", tabla="ipc_nacional", bueno="baja", solo_datos=True,
                          base={"region": "Nacional", "descripcion": "Regulados"},
                          medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"}}),
    "ipc_estacional": dict(nombre="Inflación estacionales", tabla="ipc_nacional", bueno="baja", solo_datos=True,
                           base={"region": "Nacional", "descripcion": "Estacional"},
                           medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"}}),
    "emae": dict(nombre="Actividad (EMAE)", tabla="estimador-mensual-de-actividad-economica-nivel-general",
                 bueno="sube", base={},
                 medidas={"m": {"tipo_de_indicador_descripcion": "Var % mensual serie desestacionalizada"},
                          "ia": {"tipo_de_indicador_descripcion": "Var % interanual serie original"},
                          "nivel": {"tipo_de_indicador_descripcion": "Índice serie desestacionalizada"}}),
    "mayoristas": dict(nombre="Precios mayoristas (IPIM)", tabla="sipm_precios_mayoristas", bueno="baja",
                       base={"indicador": "IPIM", "nivel": "Nivel general"},
                       medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"}}),
    "salarios": dict(nombre="Salarios", tabla="indice_salarios", bueno="sube",
                     base={"descripcion": "Nivel general"},
                     medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"},
                              "nivel": {"tipo_de_indicador": "Indice"}}),
    "ipi": dict(nombre="Industria (IPI manufacturero)", tabla="ipi_manufacturero", bueno="sube",
                base={"descripcion": "IPI Manufacturero - Nivel general"},
                medidas={"m": {"serie": "Serie desestacionalizada", "tipo_de_indicador": "Variación intermensual"},
                         "ia": {"serie": "Serie original", "tipo_de_indicador": "Variación interanual"}}),
    "supermercados": dict(nombre="Ventas en supermercados", tabla="encuesta_supermercados", bueno="sube",
                          base={"jurisdiccion_nom": "Total del país", "grupo_de_articulos": "Todos",
                                "canal_de_venta": "Todos", "medio_de_pago": "Todos",
                                "tipo_de_precios": "Precios Constantes"},
                          medidas={"m": {"serie": "Desestacionalizada",
                                         "tipo_de_indicador": "Variación porcentual intermensual"},
                                   "ia": {"serie": "Original", "tipo_de_indicador": "Variación porcentual interanual"},
                                   "nivel": {"serie": "Desestacionalizada", "tipo_de_indicador": "Índice"}}),
    "autoservicios": dict(nombre="Ventas en mayoristas", tabla="encuesta_autoservicios", bueno="sube",
                          base={"area_geografica_nom": "Total del país", "grupo_de_articulos": "Todos",
                                "canal_de_venta": "Todos", "medio_de_pago": "Todos",
                                "tipo_de_precios": "Precios Constantes"},
                          medidas={"m": {"serie": "Desestacionalizada",
                                         "tipo_de_indicador": "Variación porcentual intermensual"},
                                   "ia": {"serie": "Original", "tipo_de_indicador": "Variación porcentual interanual"},
                                   "nivel": {"serie": "Desestacionalizada", "tipo_de_indicador": "Índice"}}),
    "shoppings": dict(nombre="Ventas en shoppings", tabla="centros_compras", bueno="sube",
                      base={"area_geografica_nom": "Total del país", "rubro": "Todos",
                            "tipo_de_precios": "Precios Constantes"},
                      medidas={"m": {"serie": "Desestacionalizada",
                                     "tipo_de_indicador": "Variación porcentual intermensual"},
                               "ia": {"serie": "Original", "tipo_de_indicador": "Variación porcentual interanual"},
                                   "nivel": {"serie": "Desestacionalizada", "tipo_de_indicador": "Índice"}}),
    "icc": dict(nombre="Costo de la construcción (ICC)", tabla="icc_precios_construccion", bueno="baja",
                base={"descripcion": "Nivel general"},
                medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"}}),
    "canasta": dict(nombre="Canasta básica total (CBT)", tabla="valorizacion_canastas_cba_cbt", bueno="baja",
                    base={"nivel": "Adulto equivalente", "codigo": "CBT"},
                    medidas={"m": {"tipo_de_indicador": "v_m"}, "ia": {"tipo_de_indicador": "v_ia"}}),
    "desempleo": dict(nombre="Desocupación (EPH)", tabla="mercado_trabajo_eph", bueno="baja", base={},
                      columna="tasa_de_desocupacion", medidas={"nivel": {}}),
    "pobreza": dict(nombre="Pobreza (personas, EPH)", tabla="pobreza_eph", bueno="baja", base={},
                    columna="tasa_pobreza_personas", medidas={"nivel": {}}),
}
ARCHIVO_INDEC = CARPETA / "indec.csv"


def _periodo_a_fecha(p) -> date | None:
    """'202611' → 1-nov-2026 · '20263T' → 1-jul-2026 (inicio del trimestre) · '20261S' → 1-ene-2026."""
    p = str(p).strip().split(".")[0]
    try:
        if p.endswith("T"):
            return date(int(p[:4]), 3 * int(p[4]) - 2, 1)
        if p.endswith("S"):
            return date(int(p[:4]), 6 * int(p[4]) - 5, 1)
        return date(int(p[:4]), int(p[4:6]), 1)
    except (ValueError, IndexError):
        return None


def descargar_indec(token: str | None = None, estado: dict | None = None) -> pd.DataFrame:
    """Series principales del INDEC en formato largo: indicador, medida, periodo, valor."""
    estado = estado if estado is not None else {}
    filas = []
    for clave, cfg in INDICADORES_INDEC.items():
        for medida, filtros in cfg["medidas"].items():
            q = {k: f"eq.{v}" for k, v in {**cfg["base"], **filtros}.items()}
            try:
                df = indec(cfg["tabla"], token=token, order="periodo", **q)
                col = cfg.get("columna", "valor")
                df["fecha"] = df["periodo"].map(_periodo_a_fecha)
                df["v"] = pd.to_numeric(df[col], errors="coerce")
                df = df.dropna(subset=["fecha", "v"])
                dup = int(df.duplicated("fecha").sum())
                df = df.drop_duplicates("fecha", keep="first")
                for f, v in zip(df["fecha"], df["v"]):
                    filas.append((clave, medida, f, v))
                ult = df.iloc[-1] if len(df) else None
                estado[f"{clave}.{medida}"] = (f"{len(df)} datos, último {ult['fecha']} = {ult['v']:.2f}"
                                               if ult is not None else "sin datos") + (
                    f" · ⚠️ {dup} filas repetidas" if dup else "")
            except Exception as e:
                estado[f"{clave}.{medida}"] = f"error: {e}"
    return pd.DataFrame(filas, columns=["indicador", "medida", "periodo", "valor"])


def leer_indec(archivo: Path = ARCHIVO_INDEC) -> pd.DataFrame:
    if not archivo.exists():
        return pd.DataFrame(columns=["indicador", "medida", "periodo", "valor"])
    df = pd.read_csv(archivo, parse_dates=["periodo"])
    df["periodo"] = df["periodo"].dt.date
    return df


def serie_indec(indicador: str, medida: str, archivo: Path = ARCHIVO_INDEC) -> pd.Series:
    df = leer_indec(archivo)
    d = df[(df.indicador == indicador) & (df.medida == medida)]
    return pd.Series(d["valor"].to_numpy(), index=d["periodo"]).sort_index()


# ---------------------------------------------------------------- calendario de difusión del INDEC
ARCHIVO_CALENDARIO = CARPETA / "calendario_indec.csv"
MESES = {m: i + 1 for i, m in enumerate(["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio",
                                         "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"])}
# Palabras clave → indicador (para marcar los importantes y unirlos con los datos)
CLAVES_CALENDARIO = [
    ("Índice de precios al consumidor (IPC)", "ipc"),
    ("Estimador mensual de actividad económica", "emae"),
    ("Sistema de índices de precios mayoristas", "mayoristas"),
    ("Índice de salarios", "salarios"),
    ("Índice de producción industrial manufacturero", "ipi"),
    ("Encuesta de supermercados", "supermercados"),
    ("Encuesta de autoservicios mayoristas", "autoservicios"),
    ("centros de compras", "shoppings"),
    ("Índice del costo de la construcción", "icc"),
    ("canasta básica alimentaria", "canasta"),
    ("Mercado de trabajo", "desempleo"),
    ("Incidencia de la pobreza", "pobreza"),
    ("Intercambio comercial argentino", "balanza"),
    ("Informe de avance del nivel de actividad", "pib"),
    ("Indicadores de coyuntura de la actividad de la construcción", "construccion"),
    ("Balanza de pagos", "balanza_pagos"),
]


def _indicador_de(texto: str) -> str:
    t = texto.lower()
    for clave, ind in CLAVES_CALENDARIO:
        if clave.lower() in t and not t.startswith("bases de microdatos"):
            return ind
    return ""


def leer_calendario_pdf(ruta: Path) -> pd.DataFrame:
    """Calendario semestral del INDEC (PDF a dos columnas) → fecha, informe, indicador."""
    import re
    import pdfplumber
    m = re.search(r"(\d)sem(\d{4})", ruta.name)
    anio = int(m.group(2))
    filas = []
    with pdfplumber.open(ruta) as pdf:
        for pag in pdf.pages:
            w, h = pag.width, pag.height
            for x0, x1 in ((0, w / 2), (w / 2, w)):
                texto = pag.crop((x0, 0, x1, h)).extract_text() or ""
                mes = dia = None
                actual = ""

                def cerrar():
                    nonlocal actual
                    if actual and mes and dia:
                        filas.append((date(anio, mes, dia), actual.strip()))
                    actual = ""
                for linea in texto.splitlines():
                    linea = linea.strip()
                    if not linea or linea.startswith("CALENDARIO"):
                        continue
                    if linea in MESES:
                        cerrar()
                        mes = MESES[linea]
                        continue
                    md = re.match(r"^(\d{1,2}) (LU|MA|MI|JU|VI|SA|DO) (.*)$", linea)
                    if md:
                        cerrar()
                        dia, linea = int(md.group(1)), md.group(3)
                    elif actual and re.search(r"(\d{4}|INDEC Informa)\.?$", actual):
                        cerrar()  # la línea anterior ya estaba completa: arranca otro informe del mismo día
                    actual = f"{actual} {linea}".strip()
                cerrar()
    df = pd.DataFrame(filas, columns=["fecha", "informe"])
    df["indicador"] = df["informe"].map(_indicador_de)
    return df.sort_values("fecha").reset_index(drop=True)


def armar_calendario(archivo: Path = ARCHIVO_CALENDARIO) -> pd.DataFrame:
    """Une todos los PDF de calendario del repo (indec_calendario_*.pdf) en calendario_indec.csv."""
    partes = [leer_calendario_pdf(p) for p in sorted(CARPETA.glob("indec_calendario_*sem*.pdf"))]
    if not partes:
        return pd.DataFrame(columns=["fecha", "informe", "indicador"])
    df = pd.concat(partes).drop_duplicates().sort_values("fecha")
    df.to_csv(archivo, index=False)
    return df


def leer_calendario(archivo: Path = ARCHIVO_CALENDARIO) -> pd.DataFrame:
    if not archivo.exists():
        return pd.DataFrame(columns=["fecha", "informe", "indicador"])
    df = pd.read_csv(archivo, parse_dates=["fecha"], keep_default_na=False)
    df["fecha"] = df["fecha"].dt.date
    return df


# ---------------------------------------------------------------- IPC por rubro (12 divisiones)
ARCHIVO_RUBROS = CARPETA / "indec_rubros.csv"


def descargar_rubros(desde_anio: int, token: str | None = None) -> pd.DataFrame:
    """Variación mensual e incidencia de cada división del IPC nacional (desde un año)."""
    df = indec("ipc_nacional", token=token, order="periodo", region="eq.Nacional", nivel="eq.División",
               tipo_de_indicador="in.(v_m,Incidencia_m)", anio=f"gte.{desde_anio}")
    df["periodo"] = df["periodo"].map(_periodo_a_fecha)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    t = df.pivot_table(index=["periodo", "codigo", "descripcion"], columns="tipo_de_indicador",
                       values="valor", aggfunc="first").reset_index()
    return t.rename(columns={"v_m": "var_m", "Incidencia_m": "incidencia"})


def leer_rubros(archivo: Path = ARCHIVO_RUBROS) -> pd.DataFrame:
    if not archivo.exists():
        return pd.DataFrame(columns=["periodo", "codigo", "descripcion", "var_m", "incidencia"])
    df = pd.read_csv(archivo, parse_dates=["periodo"], dtype={"codigo": str, "sub_codigo": str})
    df["periodo"] = df["periodo"].dt.date
    return df


# ---------------------------------------------------------------- REM del BCRA (tablas del mes e histórico)
URL_REM = "https://www.bcra.gob.ar/archivos/Pdfs/PublicacionesEstadisticas/informes"
ARCHIVO_REM_HISTORICO = CARPETA / "rem_historico.csv"   # solo las filas de IPC (general y núcleo)


def bajar_rem(estado: dict, hoy: date | None = None):
    """Baja el histórico del REM y la última tabla mensual (si es más nueva que la del repo)."""
    hoy = hoy or date.today()
    cab = {"User-Agent": "Mozilla/5.0"}
    try:
        import io
        r = requests.get(f"{URL_REM}/relevamiento-expectativas-mercado-historico.xlsx", headers=cab, timeout=90)
        r.raise_for_status()
        partes = []
        for top10, hoja in ((True, "Base Completa TOP-10"), (False, "Base de Datos Completa")):
            d = pd.read_excel(io.BytesIO(r.content), sheet_name=hoja, header=1)
            d = d[d["Variable"].astype(str).str.startswith("Precios minoristas")]
            d = d[["Fecha de pronóstico", "Variable", "Referencia", "Período", "Mediana"]].copy()
            d.insert(0, "top10", top10)
            partes.append(d)
        pd.concat(partes).to_csv(ARCHIVO_REM_HISTORICO, index=False)
        estado["historico"] = f"ok ({sum(len(x) for x in partes)} filas de IPC)"
    except Exception as e:
        estado["historico"] = f"error: {e}"
    # Tabla mensual: el REM de un mes se publica a principios del siguiente
    existentes = sorted(CARPETA.glob("relevamiento-expectativas-mercado-tablas-*.xlsx"))
    for k in (1, 2):
        y, m = hoy.year, hoy.month - k
        if m <= 0:
            y, m = y - 1, m + 12
        nombre = f"relevamiento-expectativas-mercado-tablas-{y}-{m:02d}.xlsx"
        if existentes and existentes[-1].name >= nombre:
            estado["tablas"] = f"ya está la última ({existentes[-1].name})"
            break
        try:
            r = requests.get(f"{URL_REM}/{nombre}", headers=cab, timeout=90)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            (CARPETA / nombre).write_bytes(r.content)
            for viejo in existentes:  # deja solo la más nueva
                viejo.unlink()
            estado["tablas"] = f"bajada {nombre}"
            break
        except Exception as e:
            estado["tablas"] = f"error {nombre}: {e}"


def leer_rem_historico(archivo: Path = ARCHIVO_REM_HISTORICO, top10: bool = True) -> pd.DataFrame:
    """Histórico del REM (una fila por relevamiento, variable y período). top10=True: hoja del Top 10
    (los que mejor pronostican), como usa el resto de la app; si no, la del total de participantes."""
    if not archivo.exists():
        return pd.DataFrame()
    df = pd.read_csv(archivo)
    df = df[df["top10"] == top10].copy()
    df["Fecha de pronóstico"] = pd.to_datetime(df["Fecha de pronóstico"], errors="coerce")
    df["Período texto"] = df["Período"].astype(str)
    df["Período"] = pd.to_datetime(df["Período"], errors="coerce")
    return df.dropna(subset=["Fecha de pronóstico"])


def rem_proximos_12m(hist: pd.DataFrame) -> tuple[date | None, float | None]:
    """Inflación esperada para los próximos 12 meses (mediana) en el último relevamiento: (fecha, %)."""
    if hist.empty:
        return None, None
    d = hist[(hist["Variable"] == "Precios minoristas (IPC nivel general; INDEC)")
             & hist["Período texto"].str.contains("12 meses", na=False)]
    if d.empty:
        return None, None
    u = d.sort_values("Fecha de pronóstico").iloc[-1]
    return u["Fecha de pronóstico"].date(), float(u["Mediana"])


def rem_esperado_mensual(hist: pd.DataFrame, bloque: str = "nivel general") -> pd.Series:
    """Para cada mes M, la mediana del último REM que lo pronosticó antes del dato (el relevamiento
    de fines de M). bloque: 'nivel general' o 'núcleo'. Valores en %."""
    if hist.empty:
        return pd.Series(dtype=float)
    var = "Precios minoristas (IPC nivel general; INDEC)" if bloque == "nivel general" \
        else "Precios minoristas (IPC núcleo; INDEC)"
    d = hist[(hist["Variable"] == var) & (hist["Referencia"] == "var. % mensual")].dropna(subset=["Período"])
    d = d[d["Fecha de pronóstico"] <= d["Período"] + pd.offsets.MonthEnd(0)]
    d = d.sort_values("Fecha de pronóstico").groupby("Período").last()
    return pd.Series(d["Mediana"].to_numpy(dtype=float), index=[p.date() for p in d.index]).sort_index()


# ---------------------------------------------------------------- ITCRM (tipo de cambio real multilateral, BCRA)
URL_ITCRM = "https://www.bcra.gob.ar/archivos/Pdfs/PublicacionesEstadisticas/itcrm-serie.xlsx"
ARCHIVO_ITCRM = CARPETA / "itcrm.csv"


def bajar_itcrm(estado: dict):
    """Baja la serie diaria del ITCRM (base 17-12-15 = 100) y la guarda como itcrm.csv (fecha, itcrm)."""
    import io
    try:
        r = requests.get(URL_ITCRM, headers={"User-Agent": "Mozilla/5.0"}, timeout=90)
        r.raise_for_status()
        xl = pd.ExcelFile(io.BytesIO(r.content))
        estado["hojas"] = xl.sheet_names
        df = None
        for hoja in xl.sheet_names:
            crudo = pd.read_excel(xl, sheet_name=hoja, header=None)
            # fila de encabezado: la primera que dice "ITCRM" en alguna celda
            for i in range(min(30, len(crudo))):
                fila = [str(v).strip().upper() for v in crudo.iloc[i].tolist()]
                cols = [j for j, v in enumerate(fila) if v == "ITCRM" or v.startswith("ITCRM ")]
                if cols:
                    estado.setdefault("encabezado", fila[:8])
                    d = crudo.iloc[i + 1:, [0, cols[0]]].copy()
                    d.columns = ["fecha", "itcrm"]
                    d["fecha"] = pd.to_datetime(d["fecha"], errors="coerce", dayfirst=True)
                    d["itcrm"] = pd.to_numeric(d["itcrm"], errors="coerce")
                    d = d.dropna()
                    if len(d) > 100:
                        df = d
                        estado["hoja_usada"] = hoja
                    break
            if df is not None:
                break
        if df is None:
            estado["error"] = "no encontré la columna ITCRM"
            return
        df["fecha"] = df["fecha"].dt.date
        df.to_csv(ARCHIVO_ITCRM, index=False, float_format="%.4f")
        estado["itcrm"] = f"{len(df)} datos, último {df.fecha.iloc[-1]} = {df.itcrm.iloc[-1]:.2f}"
    except Exception as e:
        estado["error"] = str(e)


def leer_itcrm(archivo: Path = ARCHIVO_ITCRM) -> pd.Series:
    if not archivo.exists():
        return pd.Series(dtype=float)
    df = pd.read_csv(archivo, parse_dates=["fecha"])
    return pd.Series(df["itcrm"].to_numpy(), index=df["fecha"].dt.date).sort_index()


# ---------------------------------------------------------------- EMAE por sector y comercio exterior
ARCHIVO_EMAE_SECTORES = CARPETA / "indec_emae_sectores.csv"
ARCHIVO_COMERCIO = CARPETA / "indec_comercio.csv"


def descargar_emae_sectores(desde_anio: int, token: str | None = None) -> pd.DataFrame:
    df = indec("estimador-mensual-de-actividad-economica-sectores", token=token, order="periodo",
               tipo_de_indicador="eq.Variación porcentual interanual", anio=f"gte.{desde_anio}")
    df["periodo"] = df["periodo"].map(_periodo_a_fecha)
    df["valor"] = pd.to_numeric(df["valor"], errors="coerce")
    return df[["periodo", "codigo", "descripcion", "valor"]].dropna()


def descargar_comercio(desde_anio: int, token: str | None = None) -> pd.DataFrame:
    """Totales mensuales (US$) sumados en la API (las filas con secreto estadístico 's' no suman):
    exportaciones FOB por gran rubro y subrubro; importaciones CIF por uso económico y gran categoría
    económica. Columnas: periodo, flujo, codigo/descripcion (nivel 1), sub_codigo/sub_descripcion (nivel 2)."""
    nom = indec("comercio_exterior_nomenclaturas", token=token,
                nombre_columna="in.(rubro_cod,subrubro_cod,uso_economico_cod,gce_cod)")
    nombres = {(r.nombre_columna, str(r.codigo)): str(r.codigo_descripcion).strip() for r in nom.itertuples()}
    partes = []
    for flujo, tabla, cod, sub, val in (
            ("expo", "comercio_exterior_exportacion_bienes", "rubro_cod", "subrubro_cod", "valor_FOB"),
            ("impo", "comercio_exterior_importacion_bienes", "uso_economico_cod", "gce_cod", "valor_CIF")):
        d = indec(tabla, token=token, select=f"Periodo,{cod},{sub},{val}.sum()", Anio=f"gte.{desde_anio}")
        d["periodo"] = d["Periodo"].map(_periodo_a_fecha)
        d["codigo"] = d[cod].astype(str)
        d["descripcion"] = [nombres.get((cod, c), c) for c in d["codigo"]]
        d["sub_codigo"] = d[sub].astype(str)
        d["sub_descripcion"] = [nombres.get((sub, c), c) for c in d["sub_codigo"]]
        d["valor"] = pd.to_numeric(d["sum"], errors="coerce")
        d["flujo"] = flujo
        partes.append(d[["periodo", "flujo", "codigo", "descripcion", "sub_codigo", "sub_descripcion", "valor"]])
    return pd.concat(partes).dropna(subset=["periodo"]).sort_values(["periodo", "flujo", "codigo", "sub_codigo"])


def leer_csv_fechas(archivo: Path) -> pd.DataFrame:
    if not archivo.exists():
        return pd.DataFrame()
    df = pd.read_csv(archivo, parse_dates=["periodo"], dtype={"codigo": str, "sub_codigo": str})
    df["periodo"] = df["periodo"].dt.date
    return df


# ---------------------------------------------------------------- Términos del intercambio (INDEC, Excel)
URL_TDI_HIST = "https://www.indec.gob.ar/ftp/cuadros/economia/sh_indices_comext_04.xls"
URL_ICA_CUADROS = "https://www.indec.gob.ar/ftp/cuadros/economia/ica_cuadros_{d:%d_%m_%y}.xls"
ARCHIVO_TDI_TRIM = CARPETA / "indec_tdi_trimestral.csv"   # índices base 2004=100, trimestrales desde 1986
ARCHIVO_TDI_MENSUAL = CARPETA / "indec_tdi_mensual.csv"   # variación % i.a. del mes, de cada informe del ICA
SERIES_TDI = ["expo_valor", "expo_precio", "expo_cantidad", "impo_valor", "impo_precio", "impo_cantidad", "tdi"]


def leer_tdi_historico(contenido: bytes) -> pd.DataFrame:
    """sh_indices_comext_04.xls → periodo (primer día del trimestre) × índices de valor, precio,
    cantidad (expo e impo) y términos del intercambio."""
    import io
    import re
    df = pd.read_excel(io.BytesIO(contenido), header=None)
    filas, anio = [], None
    for r in df.itertuples(index=False):
        a = str(r[0]).strip()
        m = re.match(r"(\d{4})", a)
        if m:
            anio = int(m.group(1))
        t = re.search(r"(\d)\s*º\s*trim", a)
        if not t or anio is None:
            continue
        vals = [r[1], r[2], r[3], r[5], r[6], r[7], r[8]]
        try:
            vals = [float(v) for v in vals]
        except (TypeError, ValueError):
            continue
        filas.append([date(anio, 3 * (int(t.group(1)) - 1) + 1, 1)] + vals)
    return pd.DataFrame(filas, columns=["periodo"] + SERIES_TDI)


def leer_tdi_mes(contenido: bytes) -> tuple[date | None, dict]:
    """Cuadros del ICA → (mes del informe, variaciones % i.a. del mes: precio, cantidad y valor de
    expo e impo, y términos del intercambio). Busca la hoja por su contenido (el número cambia)."""
    import io
    import re
    xl = pd.ExcelFile(io.BytesIO(contenido))
    periodo = None
    titulo = " ".join(str(v) for v in xl.parse(xl.sheet_names[0], header=None, nrows=3).values.ravel() if pd.notna(v))
    m = re.search(r"(" + "|".join(MESES) + r") de (\d{4})", titulo, flags=re.I)
    if m:
        periodo = date(int(m.group(2)), [x.lower() for x in MESES].index(m.group(1).lower()) + 1, 1)
    import unicodedata

    def norm(v):
        return unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().strip().lower()

    def numeros(fila):
        out = []
        for v in list(fila)[1:]:
            try:
                x = float(v)
                if not pd.isna(x):
                    out.append(x)
            except (TypeError, ValueError):
                pass
        return out
    # el formato cambió con los años (Exportación/Exportaciones, Términos/Terminos, columnas corridas):
    # se busca la hoja con las tres filas y se toman los números en orden (valor, precio, cantidad)
    for hoja in xl.sheet_names[1:]:
        df = xl.parse(hoja, header=None)
        col0 = df.iloc[:, 0].map(norm)
        ex, im, ti = (df[col0.str.startswith(k)] for k in ("exportac", "importac", "terminos del intercambio"))
        if ex.empty or im.empty or ti.empty:
            continue
        ne, ni, nt = numeros(ex.iloc[0]), numeros(im.iloc[0]), numeros(ti.iloc[0])
        if len(ne) < 3 or len(ni) < 3 or not nt:
            continue
        return periodo, {"expo_valor": ne[0], "expo_precio": ne[1], "expo_cantidad": ne[2],
                         "impo_valor": ni[0], "impo_precio": ni[1], "impo_cantidad": ni[2], "tdi": nt[0]}
    return periodo, {}


# informes del ICA de 2025 (antes de los calendarios que tenemos)
FECHAS_ICA_EXTRA = [date(2025, 7, 17), date(2025, 8, 20), date(2025, 9, 18), date(2025, 10, 20),
                    date(2025, 11, 19), date(2025, 12, 18)]


def bajar_tdi(estado: dict, cal: pd.DataFrame | None = None):
    """Histórico trimestral (Excel fijo) + variación interanual mensual de cada informe del ICA.
    Lo mensual se va acumulando: solo baja los informes que todavía no están en el CSV."""
    h = {"User-Agent": "Mozilla/5.0"}
    try:
        r = requests.get(URL_TDI_HIST, headers=h, timeout=90)
        r.raise_for_status()
        tr = leer_tdi_historico(r.content)
        tr.to_csv(ARCHIVO_TDI_TRIM, index=False, float_format="%.6g")
        estado["trimestral"] = f"{len(tr)} trimestres, último {tr.periodo.max()}"
    except Exception as e:
        estado["trimestral"] = f"error: {e}"
    viejo = pd.read_csv(ARCHIVO_TDI_MENSUAL) if ARCHIVO_TDI_MENSUAL.exists() else pd.DataFrame()
    hechos = set(viejo["publicado"]) if len(viejo) else set()
    cal = leer_calendario() if cal is None else cal
    fechas = sorted(set(FECHAS_ICA_EXTRA) | {f for f, k in zip(cal.fecha, cal.indicador)
                                             if k == "balanza" and f <= date.today()})
    nuevos, errores = [], {}
    for f in fechas:
        if f.isoformat() in hechos:
            continue
        try:
            r = requests.get(URL_ICA_CUADROS.format(d=f), headers=h, timeout=90)
            r.raise_for_status()
            per, vals = leer_tdi_mes(r.content)
            if per is None or not vals:
                errores[f.isoformat()] = f"no encontré el cuadro (mes {per}, valores {bool(vals)})"
                (CARPETA / "crudos_indec").mkdir(exist_ok=True)  # para revisar el formato
                (CARPETA / "crudos_indec" / f"ica_cuadros_{f:%d_%m_%y}.xls").write_bytes(r.content)
                continue
            nuevos.append({"periodo": per.isoformat(), "publicado": f.isoformat(), **vals})
        except Exception as e:
            errores[f.isoformat()] = str(e)[:120]
        time.sleep(0.5)
    df = pd.concat([viejo, pd.DataFrame(nuevos)], ignore_index=True) if nuevos else viejo
    if len(df):
        df = df.sort_values("publicado").drop_duplicates("periodo", keep="last").sort_values("periodo")
        df.to_csv(ARCHIVO_TDI_MENSUAL, index=False, float_format="%.6g")
        estado["mensual"] = f"{len(df)} meses, último {df.periodo.max()} ({len(nuevos)} nuevos)"
    if errores:
        estado["errores"] = errores


def leer_tdi() -> tuple[pd.DataFrame, pd.DataFrame]:
    """(trimestral, mensual) con periodo como date. Vacíos si no están."""
    out = []
    for p in (ARCHIVO_TDI_TRIM, ARCHIVO_TDI_MENSUAL):
        if p.exists():
            d = pd.read_csv(p)
            d["periodo"] = pd.to_datetime(d["periodo"]).dt.date
            out.append(d.set_index("periodo").sort_index())
        else:
            out.append(pd.DataFrame())
    return out[0], out[1]


# ---------------------------------------------------------------- Fiscal (Secretaría de Hacienda)
URL_HACIENDA = "https://www.argentina.gob.ar/economia/sechacienda/infoestadistica"
URL_NOTICIAS_HACIENDA = "https://www.argentina.gob.ar/node/85786/noticias"
ARCHIVO_FISCAL = CARPETA / "fiscal_spn.csv"   # periodo, concepto, valor (millones de $ corrientes), archivo
# concepto → cómo empieza el renglón en la hoja del informe mensual de ingresos y gastos (sin tildes)
CONCEPTOS_FISCAL = {
    "ingresos": "ingresos totales", "tributarios": "tributarios", "iva": "iva neto", "ganancias": "ganancias",
    "aportes": "aportes y contribuciones", "cheque": "debitos y creditos", "der_expo": "derechos de exportacion",
    "der_impo": "derechos de importacion",
    "gasto_primario": "gastos primarios", "prestaciones": "prestaciones sociales",
    "jubilaciones": "jubilaciones y pensiones contributivas", "auh": "asignacion universal",
    "subsidios": "subsidios economicos", "funcionamiento": "gastos de funcionamiento", "salarios": "salarios",
    "provincias": "transferencias corrientes a provincias", "universidades": "transferencias a universidades",
    "capital": "gastos de capital",
    "primario": "resultado primario", "intereses": "intereses netos", "financiero": "resultado financiero",
}


def _norm_txt(v) -> str:
    import unicodedata
    return " ".join(unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().lower().split())


def leer_fiscal_excel(contenido: bytes) -> dict:
    import datetime as _dt
    """Excel 'Sector Público Base Caja' → {periodo: {concepto: valor}} para el mes del informe y el mismo
    mes del año anterior (hoja del informe mensual de ingresos y gastos: renglón + dos columnas de fecha)."""
    import io
    xl = pd.ExcelFile(io.BytesIO(contenido))
    candidatos = []
    for hoja in xl.sheet_names:
        df = xl.parse(hoja, header=None)
        if df.shape[1] < 8:
            continue
        # fila de encabezado con dos fechas en columnas vecinas
        cols = None
        for r in range(min(12, len(df))):
            fila = list(df.iloc[r])
            for c in range(len(fila) - 1):
                a, b = fila[c], fila[c + 1]
                if isinstance(a, (_dt.datetime, pd.Timestamp)) and isinstance(b, (_dt.datetime, pd.Timestamp)) \
                        and a.month == b.month and a.year == b.year + 1:
                    cols = (c, c + 1, pd.Timestamp(a).date().replace(day=1), pd.Timestamp(b).date().replace(day=1))
                    break
            if cols:
                break
        if not cols:
            continue
        ca, cb, pa, pb = cols
        etiquetas = df.iloc[:, :ca].apply(lambda f: _norm_txt(" ".join(str(x) for x in f if pd.notna(x))), axis=1)
        out = {pa: {}, pb: {}}
        for k, inicio in CONCEPTOS_FISCAL.items():
            filas = df[etiquetas.str.startswith(inicio)]
            if filas.empty:
                continue
            f = filas.iloc[0]
            for col, per in ((ca, pa), (cb, pb)):
                try:
                    out[per][k] = float(f[col])
                except (TypeError, ValueError):
                    pass
        if not pd.isna(out[pa].get("primario", float("nan"))) and not pd.isna(out[pa].get("ingresos", float("nan"))):
            candidatos.append((pa, {p_: {k: v for k, v in d_.items() if not pd.isna(v)} for p_, d_ in out.items()}))
    # hay hojas viejas que quedaron en el archivo (ej. 2020 vs 2019): vale la del mes más reciente
    return max(candidatos, key=lambda c: c[0])[1] if candidatos else {}


def _links_fiscales(h: dict) -> list[str]:
    """Excel del Sector Público base caja: los de la página de información estadística y los que vienen
    en los comunicados mensuales de Hacienda (que tienen los meses más nuevos)."""
    import re
    links = set()
    r = requests.get(URL_HACIENDA, headers=h, timeout=60)
    links |= set(re.findall(r'href="([^"]+\.xlsx?)"', r.text, flags=re.I))
    for pag in range(3):
        try:
            r = requests.get(URL_NOTICIAS_HACIENDA, params={"page": pag}, headers=h, timeout=60)
            notas = set(re.findall(r'href="(/noticias/[^"]*sector-publico[^"]*)"', r.text, flags=re.I))
            for n in notas:
                rr = requests.get("https://www.argentina.gob.ar" + n, headers=h, timeout=60)
                links |= set(re.findall(r'href="([^"]+\.xlsx?)"', rr.text, flags=re.I))
                time.sleep(0.3)
        except Exception:
            pass
    for n in NOTAS_FISCAL_EXTRA:  # comunicados que no aparecen en el listado
        try:
            rr = requests.get(n, headers=h, timeout=60)
            links |= set(re.findall(r'href="([^"]+\.xlsx?)"', rr.text, flags=re.I))
        except Exception:
            pass
    links = {l if l.startswith("http") else "https://www.argentina.gob.ar" + l for l in links}
    return sorted(links)


NOTAS_FISCAL_EXTRA = []
# meses que Hacienda publicó solo en .rar: los totales del comunicado (millones de $), sin el detalle por partida
FISCAL_MANUAL = {
    "2026-04-01": {"ingresos": 13411787, "gasto_primario": 12778943, "primario": 632844, "intereses": 364741,
                   "financiero": 268103},   # https://www.argentina.gob.ar/node/501781
}


def bajar_fiscal(estado: dict, desde: int = 2023):
    """Arma fiscal_spn.csv con cada Excel mensual (solo baja los que todavía no leyó)."""
    import re
    h = {"User-Agent": "Mozilla/5.0"}
    viejo = pd.read_csv(ARCHIVO_FISCAL) if ARCHIVO_FISCAL.exists() else pd.DataFrame(
        columns=["periodo", "concepto", "valor", "archivo"])
    leidos = set(viejo["archivo"]) if len(viejo) else set()
    links = _links_fiscales(h)
    # solo los de los últimos años (por la carpeta /AAAA/MM/ o por el año en el nombre)
    def anio(l):
        m = re.search(r"/(20\d\d)/\d\d/", l) or re.search(r"(20\d\d)", l.rsplit("/", 1)[-1])
        return int(m.group(1)) if m else 0
    links = [l for l in links if anio(l) >= desde]
    estado["links"] = len(links)
    filas, errores = [], {}
    for l in links:
        nombre = l.rsplit("/", 1)[-1]
        if nombre in leidos:
            continue
        try:
            r = requests.get(l, headers=h, timeout=90)
            r.raise_for_status()
            d = leer_fiscal_excel(r.content)
            if not d:
                errores[nombre] = "sin la hoja mensual"
                continue
            for per, vals in d.items():
                for k, v in vals.items():
                    # el mes del informe pesa más que el "año anterior" de otro informe
                    filas.append({"periodo": per.isoformat(), "concepto": k, "valor": v, "archivo": nombre,
                                  "principal": per == max(d)})
        except Exception as e:
            errores[nombre] = str(e)[:100]
        time.sleep(0.3)
    for per, vals in FISCAL_MANUAL.items():
        tiene = set(viejo.loc[viejo["periodo"] == per, "concepto"]) if len(viejo) else set()
        tiene |= {f_["concepto"] for f_ in filas if f_["periodo"] == per}
        for k, v in vals.items():
            if k not in tiene:
                filas.append({"periodo": per, "concepto": k, "valor": float(v), "archivo": "comunicado",
                              "principal": False})
    nuevo = pd.DataFrame(filas)
    if len(nuevo):
        if "principal" not in viejo:
            viejo["principal"] = True
        df = pd.concat([viejo, nuevo], ignore_index=True)
        df = df.sort_values(["principal"]).drop_duplicates(["periodo", "concepto"], keep="last")
        # deja anotados los archivos ya leídos aunque no hayan aportado datos nuevos
        df = df.sort_values(["periodo", "concepto"])
        df.to_csv(ARCHIVO_FISCAL, index=False, float_format="%.10g")
        estado["meses"] = f"{df.periodo.nunique()} meses, último {df.periodo.max()}"
    estado["nuevos_archivos"] = len({f["archivo"] for f in filas})
    if errores:
        estado["errores"] = errores


def leer_fiscal() -> pd.DataFrame:
    """fiscal_spn.csv como tabla mensual: índice periodo (date), una columna por concepto (millones de $)."""
    if not ARCHIVO_FISCAL.exists():
        return pd.DataFrame()
    d = pd.read_csv(ARCHIVO_FISCAL)
    d["periodo"] = pd.to_datetime(d["periodo"]).dt.date
    return d.pivot_table(index="periodo", columns="concepto", values="valor", aggfunc="last").sort_index()
