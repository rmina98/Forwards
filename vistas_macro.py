"""Área Macro de la app: calendario de publicaciones del INDEC y cómo salieron los datos.

Datos: indec.csv y calendario_indec.csv (los baja el robot 'Datos macro' de GitHub Actions) y el REM
del BCRA (archivo relevamiento-expectativas-mercado-tablas-AAAA-MM.xlsx del repo).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import datos_macro as dm
import forwards as fw

MESES_CORTO = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
HORA_INDEC = "16:00"

# Nombre corto y cómo se lee cada medida
CORTO = {"ipc": "IPC", "ipc_nucleo": "IPC núcleo", "emae": "EMAE", "mayoristas": "Mayoristas",
         "salarios": "Salarios", "ipi": "Industria", "supermercados": "Supermercados",
         "autoservicios": "Autoserv. mayoristas", "shoppings": "Shoppings", "icc": "Construcción (ICC)",
         "canasta": "Canasta básica", "desempleo": "Desocupación", "pobreza": "Pobreza",
         "balanza": "Balanza comercial", "pib": "PIB", "construccion": "Construcción (ISAC)",
         "balanza_pagos": "Balanza de pagos"}
DESCRIPCION = {"m": "var. mensual", "ia": "var. interanual", "nivel": "tasa"}
DESESTACIONALIZADA = {"emae", "ipi", "supermercados", "autoservicios", "shoppings"}
REM_BLOQUE = {"ipc": "nivel general", "ipc_nucleo": "núcleo"}   # los que tienen esperado en el REM

VERDE, ROJO, AZUL, GRIS, CORAL = "#1a7f4b", "#c0392b", "#2a78d6", "#b3b3b3", "#D85A30"


# ---------------------------------------------------------------- datos
def _mtime(p) -> float:
    return p.stat().st_mtime if p.exists() else 0.0


@st.cache_data(show_spinner=False)
def _datos(m_indec: float, m_cal: float, m_rem: float):
    ind = dm.leer_indec()
    cal = dm.leer_calendario()
    rem = {}
    for clave, bloque in REM_BLOQUE.items():
        try:
            rem[clave] = fw.load_rem_inflacion(bloque=bloque)[0]
        except Exception:
            rem[clave] = pd.Series(dtype=float)
    try:
        titulo_rem = fw.load_rem_tamar()[1]
    except Exception:
        titulo_rem = ""
    return ind, cal, rem, titulo_rem


def cargar():
    rem_p = fw.archivo_rem()
    return _datos(_mtime(dm.ARCHIVO_INDEC), _mtime(dm.ARCHIVO_CALENDARIO), _mtime(rem_p) if rem_p else 0.0)


def _serie(ind: pd.DataFrame, clave: str, medida: str) -> pd.Series:
    d = ind[(ind.indicador == clave) & (ind.medida == medida)]
    return pd.Series(d["valor"].to_numpy(), index=d["periodo"]).sort_index()


def _medida_principal(clave: str) -> str:
    return "nivel" if "nivel" in dm.INDICADORES_INDEC[clave]["medidas"] else "m"


def _periodo_txt(p: date, clave: str) -> str:
    if clave == "desempleo":
        return f"{(p.month - 1) // 3 + 1}T {p.year}"
    if clave == "pobreza":
        return f"{1 if p.month <= 6 else 2}S {p.year}"
    return f"{MESES_CORTO[p.month - 1]} {p.year}"


def _fecha_txt(f: date) -> str:
    return f"{DIAS[f.weekday()]} {f.day}-{MESES_CORTO[f.month - 1]}"


def _hace(f: date, hoy: date) -> str:
    d = (hoy - f).days
    return "salió hoy" if d == 0 else "salió ayer" if d == 1 else f"salió hace {d} días"


def _pct(x: float, signo: bool = False) -> str:
    if x is None or pd.isna(x):
        return "—"
    x = round(float(x), 1) + 0.0  # evita "-0,0%"
    return f"{x:{'+' if signo and x != 0 else ''}.1f}%".replace(".", ",")


def _pct2(x: float) -> str:
    return "—" if x is None or pd.isna(x) else f"{x:.2f}%".replace(".", ",")


def _periodo_del_informe(texto: str) -> str:
    m = re.search(r"\. ([^.]*\d{4})\.?$", texto)
    return m.group(1) if m else ""


def esperado_rem(rem: dict, clave: str, periodo: date) -> float | None:
    s = rem.get(clave)
    if s is None or s.empty:
        return None
    p = pd.Period(periodo, "M")
    return float(s[p]) * 100 if p in s.index else None


def resumen(ind, cal, rem, clave: str, hoy: date) -> dict | None:
    """Último dato de un indicador: valor, anterior, interanual, esperado REM, fecha de publicación."""
    med = _medida_principal(clave)
    s = _serie(ind, clave, med)
    if s.empty:
        return None
    ult, ant = s.index[-1], (s.iloc[-2] if len(s) > 1 else None)
    ia = _serie(ind, clave, "ia")
    pub = cal[(cal.indicador == clave) & (cal.fecha <= hoy)]
    if clave == "ipc_nucleo":  # sale en el mismo informe que el IPC
        pub = cal[(cal.indicador == "ipc") & (cal.fecha <= hoy)]
    esp = esperado_rem(rem, clave, ult) if clave in REM_BLOQUE else None
    v = float(s.iloc[-1])
    return {"clave": clave, "medida": med, "periodo": ult, "valor": v,
            "anterior": None if ant is None else float(ant),
            "ia": float(ia.loc[ult]) if ult in ia.index else None,
            "esperado": esp, "sorpresa": None if esp is None else v - esp,
            "publicado": pub.fecha.max() if len(pub) else None, "serie": s}


def _es_mejor(clave: str, nuevo: float, viejo: float | None, medida: str = "m") -> bool | None:
    """Verde/rojo. Actividad, ventas y salarios: por el signo (crecer es bueno). Precios y tasas
    (desocupación, pobreza): contra el dato anterior (bajar es bueno)."""
    if dm.INDICADORES_INDEC[clave]["bueno"] == "sube" and medida != "nivel":
        return None if abs(nuevo) < 0.05 else nuevo > 0
    if viejo is None or pd.isna(viejo) or abs(nuevo - viejo) < 1e-9:
        return None
    return nuevo < viejo


# ---------------------------------------------------------------- piezas visuales
CSS = """
<style>
.chips {display:flex; flex-wrap:wrap; gap:6px; margin:2px 0 10px;}
.chip {font-size:0.8rem; border:1px solid rgba(128,128,128,.3); border-radius:8px; padding:3px 10px;}
.chip .f {opacity:.6; margin-right:6px;}
.tl {display:flex; flex-wrap:wrap; gap:8px; margin-bottom:6px;}
.tl .it {border:1px solid rgba(128,128,128,.28); border-radius:10px; padding:8px 12px; min-width:170px; flex:1 1 170px;}
.tl .it.imp {border-left:4px solid #2a78d6; border-radius:0 10px 10px 0;}
.tl .d {font-size:0.78rem; opacity:.65;}
.tl .n {font-size:0.92rem; font-weight:600; margin-top:2px;}
.tl .s {font-size:0.78rem; opacity:.7;}
.card-h {display:flex; justify-content:space-between; font-size:0.78rem; opacity:.65;}
.card-t {font-size:1.02rem; font-weight:600; margin:2px 0 0;}
.card-v {font-size:2.3rem; font-weight:700; line-height:1.15;}
.card-d {font-size:0.82rem; opacity:.75; margin-left:8px;}
.tag {font-size:0.75rem; border-radius:6px; padding:2px 8px; margin-right:6px; display:inline-block;}
</style>
"""


def _mini_barras(serie: pd.Series, clave: str, esperado: float | None):
    s = serie.iloc[-13:]
    etiquetas = [MESES_CORTO[p.month - 1][0].upper() if clave not in ("desempleo", "pobreza")
                 else _periodo_txt(p, clave) for p in s.index]
    colores = [GRIS] * (len(s) - 1) + [AZUL]
    fig = go.Figure(go.Bar(x=list(range(len(s))), y=s.values, marker_color=colores,
                           hovertext=[f"{_periodo_txt(p, clave)}: {_pct(v)}" for p, v in s.items()],
                           hoverinfo="text"))
    if esperado is not None:
        n = len(s) - 1
        fig.add_shape(type="line", x0=n - 0.45, x1=n + 0.45, y0=esperado, y1=esperado,
                      line=dict(color=CORAL, width=3, dash="dot"))
    fig.update_layout(height=130, margin=dict(l=0, r=0, t=4, b=0), showlegend=False,
                      xaxis=dict(tickmode="array", tickvals=list(range(len(s))), ticktext=etiquetas,
                                 tickfont=dict(size=10), showgrid=False, fixedrange=True),
                      yaxis=dict(visible=False, fixedrange=True), bargap=0.25,
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
    return fig


def tarjeta(r: dict, hoy: date, ind: pd.DataFrame, clave_ui: str):
    clave, med = r["clave"], r["medida"]
    cfg = dm.INDICADORES_INDEC[clave]
    mejor = _es_mejor(clave, r["valor"], r["anterior"], med)
    color = VERDE if mejor else ROJO if mejor is False else "inherit"
    if med == "nivel":
        desc = f"{'sube' if (r['anterior'] or 0) < r['valor'] else 'baja'} vs {_pct(r['anterior'])}" \
            if r["anterior"] is not None else ""
    else:
        dir_ = "sube" if r["anterior"] is not None and r["valor"] > r["anterior"] else "baja"
        desc = (f"{DESCRIPCION[med]}{' desest.' if clave in DESESTACIONALIZADA else ''} · "
                f"{dir_} vs {_pct(r['anterior'])}") if r["anterior"] is not None else DESCRIPCION[med]
    with st.container(border=True):
        cuando = _hace(r["publicado"], hoy) if r["publicado"] else ""
        st.markdown(f'<div class="card-h"><span>INDEC · {_periodo_txt(r["periodo"], clave)}</span>'
                    f'<span>{cuando}</span></div><div class="card-t">{cfg["nombre"]}</div>'
                    f'<div><span class="card-v" style="color:{color}">{_pct(r["valor"], signo=med != "nivel")}</span>'
                    f'<span class="card-d">{desc}</span></div>', unsafe_allow_html=True)
        if r["esperado"] is not None:
            sorp = r["sorpresa"]
            bien = (sorp < 0) == (cfg["bueno"] == "baja")
            st.markdown(
                        f'<span class="tag" style="background:rgba(128,128,128,.12)">Esperado REM '
                        f'{_pct2(r["esperado"])}</span><span class="tag" style="background:'
                        f'{"rgba(26,127,75,.14)" if bien else "rgba(192,57,43,.14)"};color:'
                        f'{VERDE if bien else ROJO}">Sorpresa {f"{sorp:+.2f}".replace(".", ",")} pp</span>',
                        unsafe_allow_html=True)
        st.plotly_chart(_mini_barras(r["serie"], clave, r["esperado"]), width="stretch",
                        config={"displayModeBar": False}, key=f"mini_{clave_ui}_{clave}")
        if r["ia"] is not None and med != "ia":
            st.markdown(f'<div class="card-h" style="opacity:.85"><span>Interanual</span>'
                        f'<span>{_pct(r["ia"])}</span></div>', unsafe_allow_html=True)
        with st.expander("Ver la serie"):
            _serie_completa(ind, clave, clave_ui)


def _serie_completa(ind: pd.DataFrame, clave: str, clave_ui: str):
    fig = go.Figure()
    for med, nombre, color in (("m", "Mensual", AZUL), ("ia", "Interanual", CORAL), ("nivel", "Tasa", AZUL)):
        s = _serie(ind, clave, med)
        if s.empty:
            continue
        s = s[s.index >= date(s.index[-1].year - 5, 1, 1)]
        if med == "m":
            fig.add_trace(go.Bar(x=list(s.index), y=s.values, name=nombre, marker_color=AZUL, opacity=0.7))
        else:
            fig.add_trace(go.Scatter(x=list(s.index), y=s.values, name=nombre, mode="lines",
                                     line=dict(color=color, width=2),
                                     yaxis="y2" if med == "ia" and "m" in dm.INDICADORES_INDEC[clave]["medidas"]
                                     else "y"))
    fig.update_layout(height=300, margin=dict(l=0, r=0, t=10, b=0), hovermode="x unified",
                      legend=dict(orientation="h", y=1.1),
                      yaxis=dict(ticksuffix="%"),
                      yaxis2=dict(overlaying="y", side="right", ticksuffix="%", showgrid=False))
    st.plotly_chart(fig, width="stretch", key=f"serie_{clave_ui}_{clave}")


# ---------------------------------------------------------------- sección
def vista_calendario():
    st.markdown(CSS, unsafe_allow_html=True)
    ind, cal, rem, titulo_rem = cargar()
    hoy = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    if cal.empty or ind.empty:
        st.warning("Todavía no están los datos del INDEC: los baja el robot 'Datos macro' de GitHub.")
        return
    claves = [k for k in dm.INDICADORES_INDEC]
    res = {k: resumen(ind, cal, rem, k, hoy) for k in claves}
    res = {k: r for k, r in res.items() if r is not None}

    # ---- Últimos publicados (chips)
    publicados = sorted([r for r in res.values() if r["publicado"]], key=lambda r: r["publicado"], reverse=True)
    chips = "".join(f'<span class="chip"><span class="f">{r["publicado"].day}-{MESES_CORTO[r["publicado"].month - 1]}'
                    f'</span>{CORTO[r["clave"]]} {_pct(r["valor"], signo=r["medida"] != "nivel")}</span>'
                    for r in publicados[:10])
    st.markdown(f'<div class="chips">{chips}</div>', unsafe_allow_html=True)

    # ---- Lo que viene
    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    c1.markdown("#### Lo que viene")
    dias = c2.selectbox("Próximos", [14, 30, 60], index=1, format_func=lambda d: f"{d} días",
                        key="cal_dias", label_visibility="collapsed")
    solo = st.toggle("Solo los importantes", value=True, key="cal_solo")
    prox = cal[(cal.fecha >= hoy) & (cal.fecha <= hoy + timedelta(days=dias))]
    if solo:
        prox = prox[prox.indicador != ""]
    if prox.empty:
        st.caption("No hay publicaciones en ese período.")
    else:
        items = []
        for f, inf, k in zip(prox.fecha, prox.informe, prox.indicador):
            nombre = CORTO.get(k) or inf.split(".")[0][:60]
            per = _periodo_del_informe(inf)
            extra = ""
            if k == "ipc":
                m = re.match(r"(\w+) de (\d{4})", per)
                if m:
                    mes = [x.lower() for x in dm.MESES].index(m.group(1).lower()) + 1
                    p = date(int(m.group(2)), mes, 1)
                    e1, e2 = esperado_rem(rem, "ipc", p), esperado_rem(rem, "ipc_nucleo", p)
                    if e1 is not None:
                        extra = f"REM espera {_pct2(e1)}" + (f" (núcleo {_pct2(e2)})" if e2 is not None else "")
            cuando = "hoy" if f == hoy else _fecha_txt(f)
            items.append(f'<div class="it{" imp" if k else ""}"><div class="d">{cuando} · {HORA_INDEC}</div>'
                         f'<div class="n">{nombre}</div><div class="s">{per}{" · " + extra if extra else ""}</div></div>')
        st.markdown(f'<div class="tl">{"".join(items)}</div>', unsafe_allow_html=True)
    st.caption("Fuente: calendario de difusión del INDEC (se actualiza solo cada semestre). Los informes "
               "del INDEC salen a las 16:00.")

    # ---- Cómo salieron: tarjetas
    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    c1.markdown("#### Cómo salieron")
    ventana = c2.selectbox("Publicados en los últimos", [30, 60, 120, 365], index=1,
                           format_func=lambda d: f"{d} días", key="cal_ventana", label_visibility="collapsed")
    recientes = [r for r in publicados if (hoy - r["publicado"]).days <= ventana]
    if not recientes:
        st.caption("No hay datos publicados en ese período.")
    for i in range(0, len(recientes), 3):
        cols = st.columns(3)
        for col, r in zip(cols, recientes[i:i + 3]):
            with col:
                tarjeta(r, hoy, ind, "cal")

    # ---- Cómo salieron: tabla
    st.markdown("#### Resumen")
    filas = []
    for r in publicados:
        filas.append({"Publicado": r["publicado"], "Dato": dm.INDICADORES_INDEC[r["clave"]]["nombre"],
                      "Período": _periodo_txt(r["periodo"], r["clave"]),
                      "Valor": r["valor"], "Anterior": r["anterior"], "Interanual": r["ia"],
                      "Esperado REM": r["esperado"], "Sorpresa (pp)": r["sorpresa"]})
    tabla = pd.DataFrame(filas)
    for c in ["Valor", "Anterior", "Interanual", "Esperado REM", "Sorpresa (pp)"]:
        tabla[c] = pd.to_numeric(tabla[c], errors="coerce")

    # Streamlit muestra los vacíos como "None": la tabla va como texto ya formateado
    vista = pd.DataFrame({
        "Publicado": [f"{d:%d/%m/%Y}" for d in tabla["Publicado"]],
        "Dato": tabla["Dato"], "Período": tabla["Período"],
        "Valor": tabla["Valor"].map(_pct), "Anterior": tabla["Anterior"].map(_pct),
        "Interanual": tabla["Interanual"].map(_pct), "Esperado REM": tabla["Esperado REM"].map(_pct2),
        "Sorpresa (pp)": tabla["Sorpresa (pp)"].map(
            lambda v: "—" if pd.isna(v) else f"{v:+.2f}".replace(".", ","))})

    def _estilo(fila):
        out = [""] * len(fila)
        s_ = tabla.loc[fila.name, "Sorpresa (pp)"]
        if pd.notna(s_):
            clave = next(k for k, c in dm.INDICADORES_INDEC.items() if c["nombre"] == fila["Dato"])
            bien = (s_ < 0) == (dm.INDICADORES_INDEC[clave]["bueno"] == "baja")
            out[list(fila.index).index("Sorpresa (pp)")] = f"color: {VERDE if bien else ROJO}; font-weight: 600"
        return out
    st.dataframe(vista.style.apply(_estilo, axis=1), hide_index=True, width="stretch")
    st.caption(f"Valor: variación mensual (desestacionalizada en EMAE, industria y ventas) o tasa (desocupación "
               f"y pobreza). Esperado: mediana del REM ({titulo_rem.split(' - ')[-1] if titulo_rem else 'BCRA'}) "
               "para IPC general y núcleo; sorpresa = dato − esperado (verde = mejor de lo esperado).")
