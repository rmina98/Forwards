"""Área Macro de la app: calendario de publicaciones del INDEC y cómo salieron los datos.

Datos: indec.csv y calendario_indec.csv (los baja el robot 'Datos macro' de GitHub Actions) y el REM
del BCRA (archivo relevamiento-expectativas-mercado-tablas-AAAA-MM.xlsx del repo).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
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
            rem[clave] = fw.load_rem_inflacion(top10=True, bloque=bloque)[0]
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
    """La que muestra la tarjeta: la variación mensual; si no hay (desocupación, pobreza), la tasa."""
    return "m" if "m" in dm.INDICADORES_INDEC[clave]["medidas"] else "nivel"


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
def _graf(fig, **kw):
    """st.plotly_chart con números en castellano (1.234,5)."""
    fig.update_layout(separators=",.")
    return st.plotly_chart(fig, **kw)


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
        if False and r["esperado"] is not None:  # la sorpresa vs REM está en la sección Inflación
            sorp = r["sorpresa"]
            bien = (sorp < 0) == (cfg["bueno"] == "baja")
            st.markdown(
                        f'<span class="tag" style="background:rgba(128,128,128,.12)">Esperado REM '
                        f'{_pct2(r["esperado"])}</span><span class="tag" style="background:'
                        f'{"rgba(26,127,75,.14)" if bien else "rgba(192,57,43,.14)"};color:'
                        f'{VERDE if bien else ROJO}">Sorpresa {f"{sorp:+.2f}".replace(".", ",")} pp</span>',
                        unsafe_allow_html=True)
        _graf(_mini_barras(r["serie"], clave, None), width="stretch",
                        config={"displayModeBar": False}, key=f"mini_{clave_ui}_{clave}")
        if r["ia"] is not None and med != "ia":
            st.markdown(f'<div class="card-h" style="opacity:.85"><span>Interanual</span>'
                        f'<span>{_pct(r["ia"])}</span></div>', unsafe_allow_html=True)
        with st.expander("Ver la serie"):
            _serie_completa(ind, clave, clave_ui)


def _serie_completa(ind: pd.DataFrame, clave: str, clave_ui: str):
    fig = go.Figure()
    tiene_m = "m" in dm.INDICADORES_INDEC[clave]["medidas"]
    for med, nombre, color in (("m", "Mensual", AZUL), ("ia", "Interanual", CORAL), ("nivel", "Tasa", AZUL)):
        if med == "nivel" and tiene_m:
            continue  # el índice va en la sección Actividad, no en la serie de la tarjeta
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
    _graf(fig, width="stretch", key=f"serie_{clave_ui}_{clave}")


def _items_proximos(prox: pd.DataFrame, rem: dict, hoy: date) -> str:
    """Tarjetitas de las próximas publicaciones (con lo que espera el REM para el IPC)."""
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
                    extra = f"REM Top 10 espera {_pct2(e1)}" + (f" (núcleo {_pct2(e2)})" if e2 is not None else "")
        cuando = "hoy" if f == hoy else _fecha_txt(f)
        items.append(f'<div class="it{" imp" if k else ""}"><div class="d">{cuando} · {HORA_INDEC}</div>'
                     f'<div class="n">{nombre}</div><div class="s">{per}{" · " + extra if extra else ""}</div></div>')
    return "".join(items)


# ---------------------------------------------------------------- sección
def vista_calendario():
    st.markdown(CSS, unsafe_allow_html=True)
    ind, cal, rem, titulo_rem = cargar()
    hoy = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    if cal.empty or ind.empty:
        st.warning("Todavía no están los datos del INDEC: los baja el robot 'Datos macro' de GitHub.")
        return
    claves = [k for k, c in dm.INDICADORES_INDEC.items() if not c.get("solo_datos")]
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
        st.markdown(f'<div class="tl">{_items_proximos(prox, rem, hoy)}</div>', unsafe_allow_html=True)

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
                      "Valor": r["valor"], "Anterior": r["anterior"], "Interanual": r["ia"]})
    tabla = pd.DataFrame(filas)
    for c in ["Valor", "Anterior", "Interanual"]:
        tabla[c] = pd.to_numeric(tabla[c], errors="coerce")

    # Streamlit muestra los vacíos como "None": la tabla va como texto ya formateado
    vista = pd.DataFrame({
        "Publicado": [f"{d:%d/%m/%Y}" for d in tabla["Publicado"]],
        "Dato": tabla["Dato"], "Período": tabla["Período"],
        "Valor": tabla["Valor"].map(_pct), "Anterior": tabla["Anterior"].map(_pct),
        "Interanual": tabla["Interanual"].map(_pct)})
    st.dataframe(vista, hide_index=True, width="stretch")
    st.caption("Valor: variación mensual (desestacionalizada en EMAE, industria y ventas) o tasa (desocupación "
               "y pobreza). La sorpresa del IPC contra el REM está en la sección Inflación.")


# ================================================================ INFLACIÓN
@st.cache_data(show_spinner=False)
def _rem_hist(m_hist: float):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        h = dm.leer_rem_historico(top10=True)
    return (dm.rem_esperado_mensual(h, "nivel general"), dm.rem_esperado_mensual(h, "núcleo"),
            dm.rem_proximos_12m(h))


@st.cache_data(show_spinner=False)
def _mercado_vs_rem(m_excel: float, m_cierres: float, m_bcra: float, m_rem: float):
    """Break-even de cada CER contra la curva de Lecaps en su mismo plazo (último cierre) y lo que
    espera el REM (mediana) para ese mismo tramo."""
    import breakeven as be
    lecaps, lecer, letam = fw.load_lecaps(), fw.load_lecer(), fw.load_letam()
    cer, tamar, fer = fw.load_cer(), fw.load_tamar(), fw.load_feriados()
    hist = fw.load_precios(lecaps.ticker.tolist() + lecer.ticker.tolist())
    px = hist.ffill().iloc[-1]
    f_op = hist.index[-1]
    liq = fw.sumar_habiles(f_op, 1, fer)
    # Curva de Lecaps (Nelson-Siegel, plana fuera del rango)
    pts = fw.puntos_cero_cupon(px, lecaps[lecaps.vencimiento > liq], liq).dropna(subset=["TIR"])
    fn, _ = fw.ajustar_curva(pts.duration, pts.TIR, "Nelson-Siegel")
    lo, hi = float(pts.duration.min()), float(pts.duration.max())
    # Inflación esperada: REM mediana mes a mes; después, la anual del REM pasada a mensual
    rem_m, anual, _ = fw.load_rem_inflacion(top10=False)
    ult = rem_m.index[-1]
    meses = dict(rem_m.items())
    resto = pd.period_range(ult + 1, pd.Period(f"{ult.year}-12", "M"), freq="M")
    if len(resto) and ult.year in anual:
        hecho = float(pd.Series([1 + v for m, v in meses.items() if m.year == ult.year]).prod())
        mens = ((1 + anual[ult.year]) / hecho) ** (1 / len(resto)) - 1
        meses.update({m: mens for m in resto})
    largo = anual.get(ult.year + 1, (1 + float(rem_m.iloc[-1])) ** 12 - 1)
    curva = fw.curva_inflacion(pd.Series(meses).sort_index(), None, largo)
    _, df_cer, _, df_indice, _ = be.tablas_be(lecaps, lecer, letam, cer, tamar)
    filas = []
    for t, v in zip(lecer.ticker, lecer.vencimiento):
        p = px.get(t)
        if v <= liq or p is None or pd.isna(p):
            continue
        plazo = (v - liq).days / 365
        tir = float(fn(np.clip(np.array([plazo]), lo, hi))[0])
        r = be.calcular_be_cer(None, t, None, p, f_op, None, df_cer, df_indice, fer, plazo_t=1,
                               modo_historico=False, tir_fija=tir)
        if not r or r["cer_conocido"] or pd.isna(r["tem_be"]):
            continue
        cer_rem = fw.proyectar_cer(r["f_ref_vto"], cer, curva)
        tem_rem = (cer_rem / r["cer_ult"]) ** (1 / r["n_meses"]) - 1
        filas.append({"ticker": t, "vencimiento": v, "tem_mercado": r["tem_be"] * 100,
                      "tem_rem": tem_rem * 100, "extrapolado": not (lo - 1e-9 <= plazo <= hi + 1e-9),
                      "meses": r["n_meses"], "tir_fija": tir})
    return pd.DataFrame(filas), f_op, pts.ticker.iloc[-1] if len(pts) else ""


def _caja(titulo: str, valor: str, sub: str = "", color: str = "inherit"):
    return (f'<div style="border:1px solid rgba(128,128,128,.28);border-radius:10px;padding:10px 14px;">'
            f'<div style="font-size:.78rem;opacity:.65">{titulo}</div>'
            f'<div style="font-size:1.7rem;font-weight:700;line-height:1.2;color:{color}">{valor}</div>'
            f'<div style="font-size:.78rem;opacity:.7">{sub}</div></div>')


def _meses_es(fig, fechas, cada: int = 3):
    """Etiquetas del eje x en castellano (ene-26, abr-26, ...), una cada `cada` meses."""
    fechas = sorted({f for f in fechas})
    if not fechas:
        return fig
    marcas = [f for f in fechas if (f.month - 1) % cada == 0]
    fig.update_xaxes(tickmode="array", tickvals=marcas,
                     ticktext=[f"{MESES_CORTO[f.month - 1]}-{f.year % 100:02d}" for f in marcas])
    return fig


def _layout(fig, alto=340, pct=True):
    fig.update_layout(separators=",.", height=alto, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                      legend=dict(orientation="h", y=1.12, x=0), plot_bgcolor="rgba(0,0,0,0)")
    if pct:
        fig.update_yaxes(ticksuffix="%", gridcolor="rgba(128,128,128,.18)")
    return fig


def vista_inflacion():
    st.markdown(CSS, unsafe_allow_html=True)
    ind, cal, rem, titulo_rem = cargar()
    if ind.empty:
        st.warning("Todavía no están los datos del INDEC: los baja el robot 'Datos macro' de GitHub.")
        return
    esp_gral, esp_nuc, (f12, rem12) = _rem_hist(_mtime(dm.ARCHIVO_REM_HISTORICO))
    ipc_m, ipc_ia = _serie(ind, "ipc", "m"), _serie(ind, "ipc", "ia")
    nuc_m = _serie(ind, "ipc_nucleo", "m")
    ult = ipc_m.index[-1]
    sorp = (ipc_m - esp_gral.reindex(ipc_m.index)).dropna()
    sorp_n = (nuc_m - esp_nuc.reindex(nuc_m.index)).dropna()
    acum = (np.prod([1 + v / 100 for p, v in ipc_m.items() if p.year == ult.year]) - 1) * 100

    # ---- 1. Tarjetas
    st.caption(f"Último dato: **{_periodo_txt(ult, 'ipc')}** (INDEC). Esperado: REM del BCRA, Top 10 "
               "(mediana), del relevamiento de ese mismo mes.")
    cajas = [
        _caja("IPC mensual", _pct(ipc_m.iloc[-1]), f"{_periodo_txt(ipc_m.index[-2], 'ipc')}: {_pct(ipc_m.iloc[-2])}",
              VERDE if ipc_m.iloc[-1] < ipc_m.iloc[-2] else ROJO),
        _caja("Interanual", _pct(ipc_ia.iloc[-1]), f"mes anterior: {_pct(ipc_ia.iloc[-2])}",
              VERDE if ipc_ia.iloc[-1] < ipc_ia.iloc[-2] else ROJO),
        _caja(f"Acumulado {ult.year}", _pct(acum), f"{ult.month} meses"),
        _caja("Núcleo mensual", _pct(nuc_m.iloc[-1]), f"mes anterior: {_pct(nuc_m.iloc[-2])}",
              VERDE if nuc_m.iloc[-1] < nuc_m.iloc[-2] else ROJO),
    ]
    if ult in sorp.index:
        s1 = sorp.loc[ult]
        sub = f"esp. {_pct2(esp_gral.loc[ult])}"
        if ult in sorp_n.index:
            sub += f" · núcleo {f'{sorp_n.loc[ult]:+.2f}'.replace('.', ',')}"
        cajas.append(_caja("Sorpresa vs REM", f"{f'{s1:+.2f}'.replace('.', ',')} pp", sub, VERDE if s1 < 0 else ROJO))
    if rem12 is not None:
        cajas.append(_caja("REM Top 10 próx. 12 meses", _pct(rem12),
                           f"relevamiento {MESES_CORTO[f12.month - 1]}-{f12.year % 100}"))
    cols = st.columns(len(cajas))
    for c, h in zip(cols, cajas):
        c.markdown(h, unsafe_allow_html=True)

    # ---- 2. Pasado y esperado
    st.markdown("#### Pasado y esperado")
    desde = date(ult.year - 2, ult.month, 1)
    pas = ipc_m[ipc_m.index > desde]
    fut = esp_gral[esp_gral.index > ult]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=list(pas.index), y=pas.values, name="IPC mensual", marker_color=AZUL,
                         hovertemplate="%{y:.1f}%"))
    fig.add_trace(go.Bar(x=list(fut.index), y=fut.values, name="Esperado REM Top 10", marker_color="rgba(216,90,48,.25)",
                         marker_line=dict(color=CORAL, width=1.5), hovertemplate="%{y:.2f}%"))
    n = nuc_m[nuc_m.index > desde]
    fig.add_trace(go.Scatter(x=list(n.index), y=n.values, name="Núcleo", mode="lines+markers",
                             line=dict(color="#555", width=2), marker=dict(size=4), hovertemplate="%{y:.1f}%"))
    _meses_es(fig, list(pas.index) + list(fut.index))
    _graf(_layout(fig), width="stretch", key="infl_pasado")

    # ---- 3. Mercado vs REM: sacado por ahora (pocos puntos); _mercado_vs_rem queda para más adelante

    # ---- 4. Núcleo, regulados y estacionales
    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    c1.markdown("#### Núcleo, regulados y estacionales")
    med = c2.selectbox("Medida", ["Interanual", "Mensual"], key="infl_comp_med", label_visibility="collapsed")
    mk = "ia" if med == "Interanual" else "m"
    desde_c = date(ult.year - 1, ult.month, 1) - timedelta(days=1)   # 12 meses: lo de antes aplasta la escala
    fig = go.Figure()
    for clave, nombre, color, ancho in (("ipc", "Nivel general", "#222", 3), ("ipc_nucleo", "Núcleo", AZUL, 2),
                                        ("ipc_regulados", "Regulados", CORAL, 2),
                                        ("ipc_estacional", "Estacionales", "#1D9E75", 2)):
        s = _serie(ind, clave, mk)
        s = s[s.index > desde_c]
        fig.add_trace(go.Scatter(x=list(s.index), y=s.values, name=nombre, mode="lines+markers",
                                 line=dict(color=color, width=ancho), marker=dict(size=4), hovertemplate="%{y:.1f}%"))
    _meses_es(fig, list(s.index), cada=2)
    _graf(_layout(fig), width="stretch", key="infl_comp")

    # ---- 5. Rubros del último mes (el INDEC publica incidencias solo por región, no nacional)
    rub = dm.leer_rubros()
    if not rub.empty:
        u = rub.periodo.max()
        d = rub[rub.periodo == u].sort_values("var_m")
        gral = ipc_m.get(u)
        st.markdown(f"#### Rubros en {_periodo_txt(u, 'ipc')}")
        colores = [ROJO if gral is not None and v > gral else AZUL for v in d.var_m]
        fig = go.Figure(go.Bar(x=d.var_m, y=d.descripcion, orientation="h", marker_color=colores,
                               text=[_pct(v) for v in d.var_m], textposition="outside",
                               hovertemplate="%{y}: %{x:.1f}%<extra></extra>"))
        if gral is not None:
            fig.add_vline(x=gral, line=dict(color="#222", dash="dot", width=1.5),
                          annotation_text=f"Nivel general {_pct(gral)}", annotation_position="top")
        fig.update_layout(height=400, margin=dict(l=0, r=40, t=30, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          xaxis=dict(ticksuffix="%", gridcolor="rgba(128,128,128,.18)"))
        _graf(fig, width="stretch", key="infl_rubros")
        st.caption("Variación mensual de cada una de las 12 divisiones del IPC nacional. En rojo, las que "
                   "subieron más que el nivel general.")

    # ---- 6. Mayoristas vs minoristas
    st.markdown("#### Mayoristas vs minoristas")
    may = _serie(ind, "mayoristas", "m")
    fig = go.Figure()
    for s, nombre, color in ((ipc_m, "IPC (minoristas)", AZUL), (may, "IPIM (mayoristas)", CORAL)):
        s = s[s.index > desde]
        fig.add_trace(go.Scatter(x=list(s.index), y=s.values, name=nombre, mode="lines+markers",
                                 line=dict(color=color, width=2), marker=dict(size=4), hovertemplate="%{y:.1f}%"))
    _meses_es(fig, [p for p in ipc_m.index if p > desde])
    _graf(_layout(fig, 300), width="stretch", key="infl_may")
    st.caption("Variación mensual. Los mayoristas suelen adelantar a los minoristas.")

    # ---- 7. Historial de sorpresas
    st.markdown("#### Sorpresas vs REM")
    s1 = sorp[sorp.index > desde]
    s2 = sorp_n[sorp_n.index > desde]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=list(s1.index), y=s1.values, name="Nivel general",
                         marker_color=[VERDE if v < 0 else ROJO for v in s1.values], hovertemplate="%{y:+.2f} pp"))
    fig.add_trace(go.Scatter(x=list(s2.index), y=s2.values, name="Núcleo", mode="markers",
                             marker=dict(color="#222", size=7, symbol="diamond"), hovertemplate="%{y:+.2f} pp"))
    _meses_es(fig, list(s1.index))
    fig.update_yaxes(ticksuffix=" pp", zeroline=True, zerolinecolor="rgba(128,128,128,.6)")
    _graf(_layout(fig, 300, pct=False), width="stretch", key="infl_sorp")
    n12 = sorp.iloc[-12:]
    st.caption(f"Dato − REM Top 10 (mediana) de ese mismo mes. Verde: salió por debajo de lo esperado. En los últimos "
               f"12 meses la sorpresa promedio fue {f'{n12.mean():+.2f}'.replace('.', ',')} pp "
               f"({int((n12 < 0).sum())} de {len(n12)} por debajo).")


# ================================================================ DÓLAR
def _num(x: float, dec: int = 0) -> str:
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


@st.cache_data(show_spinner=False)
def _datos_dolar(m_bcra: float, m_itcrm: float):
    b = dm.leer_bcra()
    return b, dm.leer_itcrm()


def vista_dolar():
    st.markdown(CSS, unsafe_allow_html=True)
    b, itcrm = _datos_dolar(_mtime(dm.ARCHIVO_BCRA), _mtime(dm.ARCHIVO_ITCRM))
    if b.empty or "banda_superior" not in b:
        st.warning("Todavía no están los datos del BCRA: los baja el robot 'Datos macro' de GitHub.")
        return
    may = b["tc_mayorista"].dropna()
    mino = b["tc_minorista"].dropna()
    piso, techo = b["banda_inferior"].dropna(), b["banda_superior"].dropna()
    res = b["reservas"].dropna()
    comp = b["compras_divisas"].dropna()
    f = may.index[-1]
    v, v_ant = float(may.iloc[-1]), float(may.iloc[-2])
    fin_mes_ant = may[may.index < date(f.year, f.month, 1)]
    t_hoy = float(techo.loc[:f].iloc[-1]) if len(techo.loc[:f]) else None
    p_hoy = float(piso.loc[:f].iloc[-1]) if len(piso.loc[:f]) else None

    # ---- Tarjetas
    st.caption(f"Datos del BCRA al {f:%d/%m/%Y} (tipo de cambio mayorista, Com. A 3500).")
    cajas = [_caja("Dólar mayorista", f"$ {_num(v, 2)}",
                   f"día: {f'{(v / v_ant - 1) * 100:+.2f}'.replace('.', ',')}%"
                   + (f" · mes: {f'{(v / float(fin_mes_ant.iloc[-1]) - 1) * 100:+.1f}'.replace('.', ',')}%"
                      if len(fin_mes_ant) else ""))]
    if t_hoy and p_hoy:
        cajas.append(_caja("Distancia al techo", f"{_num((t_hoy / v - 1) * 100, 1)}%",
                           f"techo $ {_num(t_hoy, 2)}", VERDE if t_hoy / v - 1 > 0.05 else ROJO))
        cajas.append(_caja("Distancia al piso", f"{_num((v / p_hoy - 1) * 100, 1)}%", f"piso $ {_num(p_hoy, 2)}"))
    if len(res):
        r_ult = float(res.iloc[-1])
        r_mes = res[res.index < date(res.index[-1].year, res.index[-1].month, 1)]
        cajas.append(_caja("Reservas brutas", f"US$ {_num(r_ult)} M",
                           f"en el mes: {f'{r_ult - float(r_mes.iloc[-1]):+,.0f}'.replace(',', '.')} M"
                           if len(r_mes) else f"al {res.index[-1]:%d/%m}"))
    if len(comp):
        u = comp.index[-1]
        mes = comp[(comp.index >= date(u.year, u.month, 1))].sum()
        anio = comp[(comp.index >= date(u.year, 1, 1))].sum()
        cajas.append(_caja("Compras del BCRA", f"US$ {_num(mes)} M",
                           f"en {MESES_CORTO[u.month - 1]} · en {u.year}: US$ {_num(anio)} M",
                           VERDE if mes > 0 else ROJO if mes < 0 else "inherit"))
    if len(itcrm):
        prom = float(itcrm[itcrm.index >= date(2016, 1, 1)].mean())
        cajas.append(_caja("Tipo de cambio real (ITCRM)", _num(itcrm.iloc[-1], 1),
                           f"{f'{(itcrm.iloc[-1] / prom - 1) * 100:+.0f}'}% vs promedio 2016-hoy"))
    cols = st.columns(len(cajas))
    for c, h in zip(cols, cajas):
        c.markdown(h, unsafe_allow_html=True)

    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    periodo = c2.selectbox("Período", ["3 meses", "6 meses", "1 año", "2 años"], index=2,
                           key="dolar_periodo", label_visibility="collapsed")
    meses = int(periodo.split()[0]) * (12 if "año" in periodo else 1)
    desde = f - timedelta(days=int(meses * 30.5))

    # ---- Dólar dentro de las bandas
    c1.markdown("#### Dólar dentro de las bandas")
    fig = go.Figure()
    t_, p_ = techo[techo.index >= desde], piso[piso.index >= desde]
    fig.add_trace(go.Scatter(x=list(t_.index), y=t_.values, name="Techo", mode="lines",
                             line=dict(color=ROJO, width=1.5), hovertemplate="$%{y:,.2f}"))
    fig.add_trace(go.Scatter(x=list(p_.index), y=p_.values, name="Piso", mode="lines", fill="tonexty",
                             fillcolor="rgba(42,120,214,.07)", line=dict(color=VERDE, width=1.5),
                             hovertemplate="$%{y:,.2f}"))
    m_ = may[may.index >= desde]
    fig.add_trace(go.Scatter(x=list(m_.index), y=m_.values, name="Mayorista", mode="lines",
                             line=dict(color=AZUL, width=2.5), hovertemplate="$%{y:,.2f}"))
    mi_ = mino[mino.index >= desde]
    fig.add_trace(go.Scatter(x=list(mi_.index), y=mi_.values, name="Minorista", mode="lines",
                             line=dict(color="#888", width=1, dash="dot"), hovertemplate="$%{y:,.2f}",
                             visible="legendonly"))
    fig.update_yaxes(tickprefix="$", gridcolor="rgba(128,128,128,.18)")
    fig.update_layout(height=380, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                      legend=dict(orientation="h", y=1.1, x=0), plot_bgcolor="rgba(0,0,0,0)")
    _meses_es(fig, [date(x.year, x.month, 1) for x in m_.index], cada=1 if meses <= 6 else 2 if meses <= 12 else 3)
    _graf(fig, width="stretch", key="dolar_bandas")
    st.caption("Régimen de bandas cambiarias del BCRA. Tocá 'Minorista' en la leyenda para sumarlo.")

    # ---- Reservas y compras
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Reservas brutas")
        r_ = res[res.index >= desde] / 1000
        fig = go.Figure(go.Scatter(x=list(r_.index), y=r_.values, mode="lines", line=dict(color=AZUL, width=2),
                                   fill="tozeroy", fillcolor="rgba(42,120,214,.06)",
                                   hovertemplate="US$ %{y:,.1f} mil M<extra></extra>"))
        if len(r_):
            fig.update_yaxes(range=[float(r_.min()) * 0.95, float(r_.max()) * 1.03])
        fig.update_yaxes(ticksuffix=" mil M", gridcolor="rgba(128,128,128,.18)")
        fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          showlegend=False)
        _meses_es(fig, [date(x.year, x.month, 1) for x in r_.index], cada=2 if meses <= 12 else 3)
        _graf(fig, width="stretch", key="dolar_reservas")
        st.caption("Millones de US$ divididos por mil (US$ mil millones).")
    with c2:
        st.markdown("#### Compras diarias del BCRA")
        c_ = comp[comp.index >= desde]
        acum = c_.groupby([pd.Index([d.year for d in c_.index])]).cumsum()
        fig = go.Figure()
        fig.add_trace(go.Bar(x=list(c_.index), y=c_.values, name="Diaria",
                             marker_color=[VERDE if x >= 0 else ROJO for x in c_.values],
                             hovertemplate="US$ %{y:,.0f} M"))
        fig.add_trace(go.Scatter(x=list(acum.index), y=acum.values, name="Acumulado del año", mode="lines",
                                 line=dict(color="#222", width=2), yaxis="y2", hovertemplate="US$ %{y:,.0f} M"))
        fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          hovermode="x unified", legend=dict(orientation="h", y=1.12, x=0),
                          yaxis=dict(ticksuffix=" M", gridcolor="rgba(128,128,128,.18)", tickformat=",.0f"),
                          yaxis2=dict(overlaying="y", side="right", ticksuffix=" M", showgrid=False,
                                      tickformat=",.0f", rangemode="tozero"))
        _meses_es(fig, [date(x.year, x.month, 1) for x in c_.index], cada=2 if meses <= 12 else 3)
        _graf(fig, width="stretch", key="dolar_compras")
        st.caption("Variación de reservas por compra de divisas (millones de US$). El acumulado arranca de cero "
                   "cada 1 de enero.")

    # ---- Tipo de cambio real multilateral
    if len(itcrm):
        c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
        c1.markdown("#### Tipo de cambio real multilateral (ITCRM)")
        desde_r = c2.selectbox("Desde", [2016, 2003, 1997], key="itcrm_desde", label_visibility="collapsed",
                               format_func=lambda a: f"Desde {a}")
        s = itcrm[itcrm.index >= date(desde_r, 1, 1)]
        s_sem = s.groupby([pd.Index([date(d.year, d.month, 1) for d in s.index])]).mean() if desde_r < 2016 else s
        prom = float(s.mean())
        fig = go.Figure(go.Scatter(x=list(s_sem.index), y=s_sem.values, mode="lines", line=dict(color=AZUL, width=2),
                                   hovertemplate="%{y:.1f}<extra></extra>"))
        fig.add_hline(y=prom, line=dict(color="#888", dash="dot"),
                      annotation_text=f"promedio desde {desde_r}: {_num(prom, 1)}", annotation_position="top left")
        fig.add_trace(go.Scatter(x=[s.index[-1]], y=[s.iloc[-1]], mode="markers+text", text=[_num(s.iloc[-1], 1)],
                                 textposition="middle right", marker=dict(size=9, color=AZUL), cliponaxis=False,
                                 hoverinfo="skip"))
        fig.update_layout(height=320, margin=dict(l=0, r=40, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          showlegend=False, yaxis=dict(gridcolor="rgba(128,128,128,.18)"))
        _graf(fig, width="stretch", key="dolar_itcrm")
        st.caption("Índice base 17-12-2015 = 100 (BCRA). Más alto = peso más depreciado en términos reales "
                   "(más competitivo); más bajo = peso más apreciado.")


# ================================================================ ACTIVIDAD
@st.cache_data(show_spinner=False)
def _datos_actividad(m1: float, m2: float, m3: float):
    return dm.leer_indec(), dm.leer_csv_fechas(dm.ARCHIVO_EMAE_SECTORES), dm.leer_csv_fechas(dm.ARCHIVO_COMERCIO)


SECTOR_CORTO = {"A": "Agro", "B": "Pesca", "C": "Minería", "D": "Industria", "E": "Electricidad, gas y agua",
                "F": "Construcción", "G": "Comercio", "H": "Hoteles y restaurantes", "I": "Transporte y comunic.",
                "J": "Finanzas", "K": "Inmobiliarias y empresariales", "L": "Administración pública",
                "M": "Enseñanza", "N": "Salud", "O": "Otros servicios", "T_S": "Impuestos netos de subsidios"}


def _base100(s: pd.Series) -> pd.Series:
    return s / float(s.iloc[0]) * 100 if len(s) else s


def vista_actividad():
    st.markdown(CSS, unsafe_allow_html=True)
    ind, sect, com = _datos_actividad(_mtime(dm.ARCHIVO_INDEC), _mtime(dm.ARCHIVO_EMAE_SECTORES),
                                      _mtime(dm.ARCHIVO_COMERCIO))
    if ind.empty or _serie(ind, "emae", "nivel").empty:
        st.warning("Todavía no están los datos del INDEC: los baja el robot 'Datos macro' de GitHub.")
        return
    anios = int(st.session_state.get("act_periodo", "2 años").split()[0])

    emae_n, emae_m, emae_ia = (_serie(ind, "emae", k) for k in ("nivel", "m", "ia"))
    sal_n, ipc_n = _serie(ind, "salarios", "nivel"), _serie(ind, "ipc", "nivel")
    real = (sal_n / ipc_n.reindex(sal_n.index)).dropna()
    real_ia = (real / real.shift(12) - 1).dropna() * 100
    real_m = (real / real.shift(1) - 1).dropna() * 100
    u = emae_n.index[-1]
    desde = date(u.year - anios, u.month, 1)

    # ---- Tarjetas
    cajas = [_caja(f"EMAE {_periodo_txt(u, 'emae')}", _pct(emae_m.iloc[-1], signo=True),
                   f"mensual desest. · interanual {_pct(emae_ia.iloc[-1], signo=True)}",
                   VERDE if emae_m.iloc[-1] > 0.05 else ROJO if emae_m.iloc[-1] < -0.05 else "inherit")]
    if len(real_m):
        cajas.append(_caja(f"Salario real {_periodo_txt(real.index[-1], 'salarios')}", _pct(real_m.iloc[-1], signo=True),
                           f"mensual · interanual {_pct(real_ia.iloc[-1], signo=True)}",
                           VERDE if real_m.iloc[-1] > 0 else ROJO))
    for clave, nombre in (("supermercados", "Supermercados"), ("autoservicios", "Mayoristas"), ("shoppings", "Shoppings")):
        m_, ia_ = _serie(ind, clave, "m"), _serie(ind, clave, "ia")
        if len(m_):
            cajas.append(_caja(f"{nombre} {_periodo_txt(m_.index[-1], clave)}", _pct(m_.iloc[-1], signo=True),
                               f"mensual desest. · interanual {_pct(ia_.iloc[-1], signo=True)}",
                               VERDE if m_.iloc[-1] > 0.05 else ROJO if m_.iloc[-1] < -0.05 else "inherit"))
    if not com.empty:
        tot = com.groupby(["periodo", "flujo"]).valor.sum().unstack()
        ult = tot.index[-1]
        saldo = (tot.expo - tot.impo) / 1e6
        acum = saldo[[p.year == ult.year for p in saldo.index]].sum()
        cajas.append(_caja(f"Balanza comercial {_periodo_txt(ult, 'ipc')}", f"US$ {_num(saldo.iloc[-1])} M",
                           f"acumulado {ult.year}: US$ {_num(acum)} M", VERDE if saldo.iloc[-1] > 0 else ROJO))
    cols = st.columns(len(cajas))
    for c, h in zip(cols, cajas):
        c.markdown(h, unsafe_allow_html=True)

    # ---- EMAE
    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    c2.selectbox("Período", ["1 año", "2 años", "3 años"], index=1, key="act_periodo", label_visibility="collapsed")
    c1.markdown("#### Actividad (EMAE)")
    n = emae_n[emae_n.index >= desde]
    ia = emae_ia[emae_ia.index >= desde]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=list(ia.index), y=ia.values, name="Interanual (original)", yaxis="y2",
                         marker_color=[VERDE if x >= 0 else ROJO for x in ia.values], opacity=0.35,
                         hovertemplate="%{y:+.1f}%"))
    fig.add_trace(go.Scatter(x=list(n.index), y=n.values, name="Nivel desestacionalizado", mode="lines+markers",
                             line=dict(color=AZUL, width=2.5), marker=dict(size=4), hovertemplate="%{y:.1f}"))
    fig.update_layout(height=360, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                      legend=dict(orientation="h", y=1.1, x=0), plot_bgcolor="rgba(0,0,0,0)",
                      yaxis=dict(gridcolor="rgba(128,128,128,.18)", title=None),
                      yaxis2=dict(overlaying="y", side="right", ticksuffix="%", showgrid=False, zeroline=True,
                                  tickformat=".0f"))
    _meses_es(fig, list(n.index), cada=2 if anios == 1 else 3 if anios == 2 else 6)
    _graf(fig, width="stretch", key="act_emae")
    st.caption("Línea: índice desestacionalizado (base 2004 = 100). Barras: variación interanual de la serie original.")

    # ---- Sectores
    if not sect.empty:
        us = sect.periodo.max()
        d = sect[(sect.periodo == us) & ~sect.codigo.isin(["B", "T_S"])].copy()  # sin pesca ni impuestos
        d["nombre"] = [SECTOR_CORTO.get(c, x) for c, x in zip(d.codigo, d.descripcion)]
        d = d.sort_values("valor")
        st.markdown(f"#### Sectores en {_periodo_txt(us, 'emae')} (interanual)")
        fig = go.Figure(go.Bar(x=d.valor, y=d.nombre, orientation="h",
                               marker_color=[VERDE if x >= 0 else ROJO for x in d.valor],
                               text=[_pct(x, signo=True) for x in d.valor], textposition="outside",
                               hovertemplate="%{y}: %{x:+.1f}%<extra></extra>"))
        fig.update_layout(height=400, margin=dict(l=0, r=40, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          xaxis=dict(ticksuffix="%", gridcolor="rgba(128,128,128,.18)", zeroline=True))
        _graf(fig, width="stretch", key="act_sectores")
        st.caption("Variación interanual de cada sector del EMAE (serie original). Sin pesca (muy chica y volátil) "
                   "ni impuestos netos de subsidios.")

    # ---- Salario real y consumo
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Salario real")
        r = _base100(real[real.index >= desde])
        fig = go.Figure(go.Scatter(x=list(r.index), y=r.values, mode="lines+markers", line=dict(color=AZUL, width=2.5),
                                   marker=dict(size=4), hovertemplate="%{y:.1f}<extra></extra>"))
        fig.add_hline(y=100, line=dict(color="#888", dash="dot"))
        fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          yaxis=dict(gridcolor="rgba(128,128,128,.18)"))
        _meses_es(fig, list(r.index), cada=3 if anios <= 2 else 6)
        _graf(fig, width="stretch", key="act_salario")
        if len(r):
            st.caption(f"Índice de salarios (nivel general) dividido por el IPC, base {_periodo_txt(r.index[0], 'ipc')} "
                       f"= 100. Hoy: {_num(r.iloc[-1], 1)}.")
    with c2:
        st.markdown("#### Consumo")
        fig = go.Figure()
        ref = None
        for clave, nombre, color in (("supermercados", "Supermercados", AZUL), ("autoservicios", "Mayoristas", CORAL),
                                     ("shoppings", "Shoppings", "#1D9E75")):
            s = _base100(_serie(ind, clave, "nivel").loc[lambda x: x.index >= desde])
            ref = ref or (s.index[0] if len(s) else None)
            fig.add_trace(go.Scatter(x=list(s.index), y=s.values, name=nombre, mode="lines",
                                     line=dict(color=color, width=2), hovertemplate="%{y:.1f}"))
        fig.add_hline(y=100, line=dict(color="#888", dash="dot"))
        fig.update_layout(height=320, margin=dict(l=0, r=0, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)",
                          hovermode="x unified", legend=dict(orientation="h", y=1.12, x=0),
                          yaxis=dict(gridcolor="rgba(128,128,128,.18)"))
        _meses_es(fig, [p for p in emae_n.index if p >= desde], cada=3 if anios <= 2 else 6)
        _graf(fig, width="stretch", key="act_consumo")
        if ref:
            st.caption(f"Ventas a precios constantes, desestacionalizadas, base {_periodo_txt(ref, 'ipc')} = 100.")

    # ---- Sector externo
    if not com.empty:
        c1, c2 = st.columns([4, 2], vertical_alignment="bottom")
        c1.markdown("#### Sector externo")
        vista = c2.selectbox("Ver", ["Exportaciones, importaciones y saldo", "Exportaciones por rubro",
                                     "Importaciones por uso"], key="act_ext", label_visibility="collapsed")
        cm = com[com.periodo >= desde]
        fig = go.Figure()
        if vista.startswith("Exportaciones,"):
            t = cm.groupby(["periodo", "flujo"]).valor.sum().unstack() / 1e6
            fig.add_trace(go.Bar(x=list(t.index), y=t.expo, name="Exportaciones", marker_color=AZUL,
                                 hovertemplate="US$ %{y:,.0f} M"))
            fig.add_trace(go.Bar(x=list(t.index), y=t.impo, name="Importaciones", marker_color=CORAL,
                                 hovertemplate="US$ %{y:,.0f} M"))
            fig.add_trace(go.Scatter(x=list(t.index), y=t.expo - t.impo, name="Saldo", mode="lines+markers",
                                     line=dict(color="#222", width=2), hovertemplate="US$ %{y:,.0f} M"))
            fig.update_layout(barmode="group")
        else:
            flujo = "expo" if vista.startswith("Exportaciones") else "impo"
            d = cm[cm.flujo == flujo]
            for desc, g in d.groupby("descripcion"):
                g = g.groupby("periodo").valor.sum() / 1e6
                fig.add_trace(go.Bar(x=list(g.index), y=g.values, name=desc.capitalize()[:40],
                                     hovertemplate="US$ %{y:,.0f} M"))
            fig.update_layout(barmode="stack")
        fig.update_layout(height=380, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                          legend=dict(orientation="h", y=1.15, x=0), plot_bgcolor="rgba(0,0,0,0)",
                          yaxis=dict(ticksuffix=" M", tickformat=",.0f", gridcolor="rgba(128,128,128,.18)"))
        _meses_es(fig, sorted(set(cm.periodo)), cada=2 if anios == 1 else 3 if anios == 2 else 6)
        _graf(fig, width="stretch", key="act_externo")
        st.caption("Millones de US$ por mes: exportaciones FOB e importaciones CIF de bienes (INDEC). Son las "
                   "sumas de la base del INDEC por país y producto; pueden diferir levemente del informe ICA por "
                   "los datos bajo secreto estadístico.")
        _externo_por_sector(com)
    _terminos_intercambio()


def _terminos_intercambio():
    """Términos del intercambio: índice trimestral (base 2004=100) y, mes a mes, cuánto de la variación
    interanual de exportaciones e importaciones fue precio y cuánto cantidad."""
    tr, me = dm.leer_tdi()
    if tr.empty and me.empty:
        return
    st.markdown("#### Términos del intercambio")
    if len(me):
        u = me.index[-1]
        t_ = me.iloc[-1]
        cajas = [_caja(f"Términos del intercambio {_periodo_txt(u, 'ipc')}", _pct(t_.tdi, signo=True),
                       "interanual · precios de lo que vendemos vs. lo que compramos",
                       VERDE if t_.tdi > 0 else ROJO),
                 _caja("Exportaciones", f"precio {_pct(t_.expo_precio, signo=True)}",
                       f"cantidad {_pct(t_.expo_cantidad, signo=True)} · valor {_pct(t_.expo_valor, signo=True)} (i.a.)"),
                 _caja("Importaciones", f"precio {_pct(t_.impo_precio, signo=True)}",
                       f"cantidad {_pct(t_.impo_cantidad, signo=True)} · valor {_pct(t_.impo_valor, signo=True)} (i.a.)")]
        if len(tr):
            ut = tr.index[-1]
            prom = float(tr.loc[tr.index >= date(2004, 1, 1), "tdi"].mean())
            cajas.append(_caja(f"Índice {(ut.month - 1) // 3 + 1}T-{ut.year % 100} (base 2004 = 100)",
                               _num(float(tr.tdi.iloc[-1]), 1),
                               f"{f'{(tr.tdi.iloc[-1] / prom - 1) * 100:+.0f}'}% vs promedio 2004-hoy"))
        for c, h in zip(st.columns(len(cajas)), cajas):
            c.markdown(h, unsafe_allow_html=True)
    g1, g2 = st.columns(2)
    with g1:
        st.markdown("##### Índices de precios (trimestral, base 2004 = 100)")
        if len(tr):
            d = tr[tr.index >= date(2004, 1, 1)]
            fig = go.Figure()
            for c, nombre, color, ancho in (("tdi", "Términos del intercambio", "#222", 2.6),
                                            ("expo_precio", "Precios de exportación", AZUL, 1.6),
                                            ("impo_precio", "Precios de importación", CORAL, 1.6)):
                fig.add_trace(go.Scatter(x=list(d.index), y=d[c].values, name=nombre, mode="lines",
                                         line=dict(color=color, width=ancho), hovertemplate="%{y:.1f}"))
            fig.add_hline(y=100, line=dict(color="rgba(128,128,128,.5)", width=1, dash="dot"))
            fig.update_layout(height=360, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                              legend=dict(orientation="h", y=1.14, x=0), plot_bgcolor="rgba(0,0,0,0)",
                              yaxis=dict(gridcolor="rgba(128,128,128,.18)"))
            marcas = [x for x in d.index if x.month == 1 and x.year % 2 == 0]
            fig.update_xaxes(tickmode="array", tickvals=marcas, ticktext=[str(x.year) for x in marcas])
            _graf(fig, width="stretch", key="act_tdi_hist")
            st.caption("Términos del intercambio = precios de exportación / precios de importación. Arriba de 100: "
                       "con lo que exportamos compramos más que en 2004.")
    with g2:
        c1_, c2_ = st.columns([3, 2], vertical_alignment="bottom")
        c1_.markdown("##### ¿Precio o cantidad? (interanual)")
        fl = c2_.segmented_control("Flujo", ["Exportaciones", "Importaciones"], default="Exportaciones",
                                   key="act_tdi_flujo", label_visibility="collapsed") or "Exportaciones"
        if len(me):
            p = "expo" if fl == "Exportaciones" else "impo"
            x = [_periodo_txt(i, "ipc").replace(" 20", "-") for i in me.index]
            fig = go.Figure()
            fig.add_trace(go.Bar(x=x, y=me[f"{p}_precio"], name="Precio", marker_color=AZUL,
                                 hovertemplate="%{y:+.1f}%"))
            fig.add_trace(go.Bar(x=x, y=me[f"{p}_cantidad"], name="Cantidad", marker_color="#1D9E75",
                                 hovertemplate="%{y:+.1f}%"))
            fig.add_trace(go.Scatter(x=x, y=me[f"{p}_valor"], name="Valor (US$)", mode="lines+markers",
                                     line=dict(color="#222", width=2), hovertemplate="%{y:+.1f}%"))
            fig.add_trace(go.Scatter(x=x, y=me["tdi"], name="Términos del intercambio", mode="lines",
                                     line=dict(color=CORAL, width=1.6, dash="dot"), hovertemplate="%{y:+.1f}%"))
            fig.update_layout(height=360, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified", barmode="group",
                              legend=dict(orientation="h", y=1.14, x=0), plot_bgcolor="rgba(0,0,0,0)",
                              yaxis=dict(ticksuffix="%", gridcolor="rgba(128,128,128,.18)", zeroline=True,
                                         zerolinecolor="rgba(128,128,128,.6)"))
            _graf(fig, width="stretch", key="act_tdi_mes")
            st.caption("Variación interanual de cada mes, según el informe del ICA (INDEC). El valor en dólares "
                       "≈ precio × cantidad: si sube por precio, mejoró el contexto; si sube por cantidad, se "
                       "vendió (o compró) más volumen.")


RUBRO_CORTO = {"PRODUCTOS PRIMARIOS": "Primarios", "MANUFACTURAS DE ORIGEN AGROPECUARIO (MOA)": "MOA",
               "MANUFACTURAS DE ORIGEN INDUSTRIAL (MOI)": "MOI", "COMBUSTIBLE Y ENERGIA": "Energía",
               "CONFIDENCIAL": "Confidencial", "Bienes de Capital": "Bienes de capital",
               "Bienes Intermedios": "Bienes intermedios", "Combustibles y Lubricantes": "Combustibles",
               "Piezas y Accesorios para Bienes de Capital": "Piezas y accesorios",
               "Bienes de Consumo": "Bienes de consumo", "Vehiculos Automotores de Pasajeros": "Autos",
               "Resto": "Resto"}
COLORES_RUBRO = ["#2a78d6", "#D85A30", "#1D9E75", "#7F77DD", "#BA7517", "#D4537E", "#878787"]


def _externo_por_sector(com: pd.DataFrame):
    """Qué sectores exportan / importan más y cómo variaron contra el año anterior."""
    if "sub_descripcion" not in com:
        return
    st.markdown("#### Sector externo por sector")
    c1, c2 = st.columns(2)
    flujo_txt = c1.radio("Flujo", ["Exportaciones", "Importaciones"], horizontal=True, key="ext_flujo",
                         label_visibility="collapsed")
    comp = c2.radio("Comparación", ["Último mes", "Acumulado del año"], horizontal=True, key="ext_comp",
                    label_visibility="collapsed")
    flujo = "expo" if flujo_txt == "Exportaciones" else "impo"
    d = com[com.flujo == flujo].copy()
    u = d.periodo.max()
    if comp == "Último mes":
        act = d[d.periodo == u]
        ant = d[d.periodo == date(u.year - 1, u.month, 1)]
        txt = f"{_periodo_txt(u, 'ipc')} vs {_periodo_txt(date(u.year - 1, u.month, 1), 'ipc')}"
    else:
        act = d[[(p.year == u.year and p.month <= u.month) for p in d.periodo]]
        ant = d[[(p.year == u.year - 1 and p.month <= u.month) for p in d.periodo]]
        txt = f"ene-{MESES_CORTO[u.month - 1]} {u.year} vs mismo período de {u.year - 1}"
    claves = ["descripcion", "sub_descripcion"]
    t = pd.concat([act.groupby(claves).valor.sum().rename("act"), ant.groupby(claves).valor.sum().rename("ant")],
                  axis=1).fillna(0.0).reset_index() 
    t["rubro"] = t.descripcion.map(lambda x: RUBRO_CORTO.get(x, x.capitalize()))
    t["act"], t["ant"] = t.act / 1e6, t.ant / 1e6
    t["dif"] = t.act - t.ant
    t["var"] = np.where(t.ant > 0, (t.act / t.ant.where(t.ant > 0) - 1) * 100, np.nan)
    corto = [x if len(x) <= 40 else x[:38] + "…" for x in t.sub_descripcion]
    rep = pd.Series(corto).duplicated(keep=False).to_numpy()
    t["sector"] = [f"{c} ({r})" if d else c for c, r, d in zip(corto, t.rubro, rep)]  # mismo nombre en 2 rubros
    tot_a, tot_b = t.act.sum(), t.ant.sum()
    conf = t[t.rubro == "Confidencial"].act.sum()
    nota_conf = (f" Incluye US$ {_num(conf)} M confidenciales ({_num(conf / tot_a * 100, 0)}%): productos que el "
                 "INDEC no detalla por secreto estadístico; no aparecen en los gráficos." if conf > 0 else "")
    st.caption(f"{flujo_txt} {txt}: US$ {_num(tot_a)} M ({f'{(tot_a / tot_b - 1) * 100:+.1f}'.replace('.', ',')}% "
               f"· {f'{tot_a - tot_b:+,.0f}'.replace(',', '.')} M).{nota_conf}")
    tg = t[t.rubro != "Confidencial"]  # para los gráficos
    colores = {r: COLORES_RUBRO[i % len(COLORES_RUBRO)] for i, r in enumerate(sorted(t.rubro.unique()))}

    g1, g2 = st.columns(2)
    with g1:
        st.markdown(f"**Los que más {'exportan' if flujo == 'expo' else 'se importan'}**")
        top = tg.sort_values("act", ascending=False).head(15).iloc[::-1]
        fig = go.Figure()
        for r in top.rubro.unique():
            x = top[top.rubro == r]
            fig.add_trace(go.Bar(x=x.act, y=x.sector, orientation="h", name=r, marker_color=colores[r],
                                 text=[f"{_num(a)} · {_pct(v, signo=True)}" for a, v in zip(x.act, x["var"])],
                                 textposition="outside", cliponaxis=False,
                                 hovertemplate="%{y}: US$ %{x:,.0f} M<extra></extra>"))
        fig.update_layout(height=520, margin=dict(l=0, r=90, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)", separators=",.",
                          legend=dict(orientation="h", y=-0.08, x=0), barmode="stack",
                          yaxis=dict(categoryorder="array", categoryarray=list(top.sector)),
                          xaxis=dict(ticksuffix=" M", tickformat=",.0f", gridcolor="rgba(128,128,128,.18)"))
        _graf(fig, width="stretch", key="ext_top")
        st.caption("Millones de US$ y variación contra el año anterior. Color: gran rubro.")
    with g2:
        st.markdown("**Qué explicó la variación**")
        mov = pd.concat([tg.nlargest(8, "dif"), tg.nsmallest(8, "dif")]).drop_duplicates()
        mov = mov[mov.dif.abs() > 0.5].sort_values("dif")
        fig = go.Figure(go.Bar(x=mov.dif, y=mov.sector, orientation="h",
                               marker_color=[VERDE if x >= 0 else ROJO for x in mov.dif],
                               text=[f"{f'{x:+,.0f}'.replace(',', '.')} M · {_pct(v, signo=True)}"
                                     for x, v in zip(mov.dif, mov["var"])],
                               textposition=["inside" if x < 0 and abs(x) > 0.45 * mov.dif.abs().max() else "outside"
                                             for x in mov.dif],
                               insidetextanchor="start", cliponaxis=False,
                               hovertemplate="%{y}: %{x:+,.0f} M<extra></extra>"))
        fig.update_layout(height=520, margin=dict(l=0, r=110, t=10, b=0), plot_bgcolor="rgba(0,0,0,0)", separators=",.",
                          xaxis=dict(ticksuffix=" M", tickformat=",.0f", gridcolor="rgba(128,128,128,.18)",
                                     zeroline=True))
        _graf(fig, width="stretch", key="ext_mov")
        st.caption("Diferencia en millones de US$ contra el año anterior: los 8 que más subieron y los 8 que "
                   "más bajaron.")
    with st.expander("Ver todos los sectores"):
        tab = t.sort_values("act", ascending=False)
        st.dataframe(pd.DataFrame({
            "Rubro": tab.rubro, "Sector": tab.sub_descripcion,
            "US$ M": tab.act.map(lambda x: _num(x)), "Año anterior": tab.ant.map(lambda x: _num(x)),
            "Var. %": tab["var"].map(lambda v: _pct(v, signo=True)),
            "Var. US$ M": tab.dif.map(lambda x: f"{x:+,.0f}".replace(",", "."))}),
            hide_index=True, width="stretch")


# ================================================================ LIQUIDEZ
def _bn(x: float) -> str:
    """Millones de $ → billones con 1 decimal."""
    return f"$ {_num(x / 1e6, 1)} bn"


def _ult(s: pd.Series):
    s = s.dropna()
    return (s.index[-1], float(s.iloc[-1])) if len(s) else (None, None)


def _hace_n(s: pd.Series, dias: int):
    s = s.dropna()
    if s.empty:
        return None
    ref = s.index[-1] - timedelta(days=dias)
    a = s.loc[:ref]
    return float(a.iloc[-1]) if len(a) else None


def vista_liquidez():
    st.markdown(CSS, unsafe_allow_html=True)
    b, _ = _datos_dolar(_mtime(dm.ARCHIVO_BCRA), _mtime(dm.ARCHIVO_ITCRM))
    if b.empty or "pases_1d_tasa" not in b:
        st.warning("Todavía no están los datos de liquidez: los baja el robot 'Datos macro' de GitHub.")
        return
    col = lambda c: b[c].dropna() if c in b else pd.Series(dtype=float)
    cer = col("cer")
    def real(s):  # a pesos de hoy, con el CER diario
        c = cer.reindex(s.index).ffill()
        return (s * float(cer.loc[:s.index[-1]].iloc[-1]) / c).dropna()

    def prom30(s):  # promedio móvil de 30 días: saca el ruido de fin de mes y aguinaldo
        s = s.dropna()
        x = pd.Series(s.to_numpy(), index=pd.to_datetime(list(s.index))).rolling("30D").mean()
        return pd.Series(x.to_numpy(), index=s.index)

    # ---- aviso: el BCRA prestando pesos a los bancos
    f_pa, pa = _ult(col("pases_activos_bcra"))
    if pa and pa > 0:
        st.error(f"⚠️ Pases activos del BCRA: $ {_num(pa)} M el {f_pa:%d/%m} — el BCRA está asistiendo con "
                 "liquidez a los bancos.")

    # ---- Tarjetas
    f_p, p_t = _ult(col("pases_1d_tasa"))
    _, p_m = _ult(col("pases_1d_monto"))
    _, bb = _ult(col("baibar_tasa"))
    _, ca = _ult(col("call_tasa"))
    _, ad = _ult(col("adelantos_1_7"))
    _, tam = _ult(col("tamar"))
    f_e, enc = _ult(col("encajes"))
    enc_7 = _hace_n(col("encajes"), 7)
    f_t, tes = _ult(col("tesoro_pesos_bcra"))
    tes_30 = _hace_n(col("tesoro_pesos_bcra"), 30)
    vista_priv = (col("dep_privados") - col("dep_plazo_priv") - col("dep_plazo_uva_priv") - col("dep_otros_priv")).dropna()
    dep_r, pre_r = prom30(real(col("dep_privados"))), prom30(real(col("prestamos_privados")))
    st.caption(f"Datos diarios del BCRA (se publican con 1 o 2 días hábiles de atraso). Tasas al {f_p:%d/%m}; "
               f"saldos al {f_e:%d/%m}. Montos en billones de pesos (bn = millón de millones).")
    def var_txt(a, b_, pct=True):
        if a is None or b_ is None:
            return ""
        return (f"{f'{(a / b_ - 1) * 100:+.1f}'.replace('.', ',')}%" if pct else f"{f'{(a - b_) / 1e6:+.1f}'.replace('.', ',')} bn")
    cajas = [
        _caja("Pases a 1 día", _pct(p_t), f"monto {_bn(p_m)} · TAMAR {_pct(tam)}"),
        _caja("Call (BAIBAR / total)", f"{_pct(bb)} / {_pct(ca)}", "préstamos entre bancos a 1 día"),
        _caja("Adelantos 1–7 días", _pct(ad), "empresas, $10 M o más"),
        _caja("Encajes en el BCRA", _bn(enc), f"en 7 días: {var_txt(enc, enc_7, pct=False)}"),
        _caja("Tesoro en el BCRA ($)", _bn(tes), f"en 30 días: {var_txt(tes, tes_30, pct=False)}"),
        _caja("Depósitos / préstamos reales", f"{var_txt(dep_r.iloc[-1], _hace_n(dep_r, 30))} / "
              f"{var_txt(pre_r.iloc[-1], _hace_n(pre_r, 30))}", "privados en pesos, prom. 30 días vs mes anterior"),
    ]
    cols = st.columns(len(cajas))
    for c, h in zip(cols, cajas):
        c.markdown(h, unsafe_allow_html=True)

    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    periodo = c2.selectbox("Período", ["3 meses", "6 meses", "1 año", "2 años"], index=1, key="liq_periodo",
                           label_visibility="collapsed")
    meses = int(periodo.split()[0]) * (12 if "año" in periodo else 1)
    hasta = max(f_p, f_e)
    desde = hasta - timedelta(days=int(meses * 30.5))
    cada = 1 if meses <= 6 else 2 if meses <= 12 else 3
    rec = lambda s: s[s.index >= desde]

    # ---- Termómetro diario
    c1.markdown("#### Termómetro de liquidez a 1 día")
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.68, 0.32], vertical_spacing=0.06)
    for c, nombre, color, ancho, dash in (("pases_1d_tasa", "Pases a 1 día", AZUL, 2.5, None),
                                          ("baibar_tasa", "Call BAIBAR", "#1D9E75", 1.8, None),
                                          ("call_tasa", "Call total", "#7F77DD", 1.2, None),
                                          ("adelantos_1_7", "Adelantos 1–7 días", CORAL, 1.8, None),
                                          ("tamar", "TAMAR", "#222", 1.5, "dot")):
        s = rec(col(c))
        fig.add_trace(go.Scatter(x=list(s.index), y=s.values, name=nombre, mode="lines",
                                 line=dict(color=color, width=ancho, dash=dash), hovertemplate="%{y:.2f}%"),
                      row=1, col=1)
    for c, nombre, color in (("pases_1d_monto", "Monto pases", AZUL), ("call_monto", "Monto call", "#7F77DD")):
        s = rec(col(c)) / 1e6
        fig.add_trace(go.Bar(x=list(s.index), y=s.values, name=nombre, marker_color=color, opacity=0.55,
                             hovertemplate="$ %{y:.2f} bn"), row=2, col=1)
    fig.update_layout(height=480, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified", barmode="stack",
                      legend=dict(orientation="h", y=1.08, x=0), plot_bgcolor="rgba(0,0,0,0)")
    fig.update_yaxes(ticksuffix="%", gridcolor="rgba(128,128,128,.18)", row=1, col=1)
    fig.update_yaxes(ticksuffix=" bn", gridcolor="rgba(128,128,128,.18)", row=2, col=1)
    _meses_es(fig, [date(x.year, x.month, 1) for x in rec(col("pases_1d_tasa")).index], cada=cada)
    _graf(fig, width="stretch", key="liq_termometro")
    st.caption("Tasas nominales anuales. Cuando faltan pesos, la tasa de 1 día se despega hacia arriba de la "
               "TAMAR. Abajo, el monto operado por día (billones de $).")

    # ---- Crédito al sector privado: en pesos (real) y en dólares
    st.markdown("#### Crédito al sector privado")
    lineas = {"tarjetas": "Tarjetas", "personales": "Personales", "documentos": "Documentos",
              "adelantos": "Adelantos", "hipotecarios": "Hipotecarios", "prendarios": "Prendarios", "otros": "Otros"}
    ars_r = prom30(real(col("prestamos_privados")))
    usd = prom30(col("cred_usd_total"))
    if len(usd):
        def var_n(s_, dias):
            a = _hace_n(s_, dias)
            return None if a is None else (float(s_.iloc[-1]) / a - 1) * 100
        k1, k2 = st.columns(2)
        k1.markdown(_caja("En pesos", _bn(float(col("prestamos_privados").iloc[-1])),
                          f"real (CER, prom. 30 días): 30 días {_pct(var_n(ars_r, 30), signo=True)} · interanual "
                          f"{_pct(var_n(ars_r, 365), signo=True)}",
                          VERDE if (var_n(ars_r, 30) or 0) > 0 else ROJO), unsafe_allow_html=True)
        k2.markdown(_caja("En dólares (prom. 30 días)", f"US$ {_num(float(col('cred_usd_total').iloc[-1]))} M",
                          f"30 días {_pct(var_n(usd, 30), signo=True)} · interanual {_pct(var_n(usd, 365), signo=True)}",
                          VERDE if (var_n(usd, 30) or 0) > 0 else ROJO), unsafe_allow_html=True)
        g1, g2 = st.columns(2)
        with g1:
            st.markdown("##### Evolución (base 100 al inicio del período)")
            fig = go.Figure()
            for s_, nombre, color in ((ars_r, "En pesos, real", AZUL), (usd, "En dólares", "#1D9E75")):
                r_ = rec(s_)
                if len(r_):
                    r_ = r_ / float(r_.iloc[0]) * 100
                    fig.add_trace(go.Scatter(x=list(r_.index), y=r_.values, name=nombre, mode="lines",
                                             line=dict(color=color, width=2.4), hovertemplate="%{y:.1f}"))
            fig.add_hline(y=100, line=dict(color="rgba(128,128,128,.5)", width=1, dash="dot"))
            fig.update_layout(height=340, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                              legend=dict(orientation="h", y=1.14, x=0), plot_bgcolor="rgba(0,0,0,0)",
                              yaxis=dict(gridcolor="rgba(128,128,128,.18)"))
            _meses_es(fig, [date(x.year, x.month, 1) for x in rec(usd).index], cada=cada if meses <= 6 else cada + 1)
            _graf(fig, width="stretch", key="liq_credito")
            st.caption("Promedio móvil de 30 días. En pesos, a pesos de hoy con el CER; en dólares, sin ajustar.")
        with g2:
            c1_, c2_ = st.columns([3, 2], vertical_alignment="bottom")
            c1_.markdown("##### Qué línea empuja")
            mon = c2_.segmented_control("Moneda", ["Pesos (real)", "Dólares"], default="Pesos (real)",
                                        key="liq_cred_moneda", label_visibility="collapsed") or "Pesos (real)"
            pre = "cred_ars_" if mon.startswith("Pesos") else "cred_usd_"
            filas = []
            for k, nombre in lineas.items():
                s_ = col(pre + k)
                if s_.empty:
                    continue
                s_ = prom30(real(s_) if pre == "cred_ars_" else s_)
                r_ = rec(s_)
                if len(r_) < 2 or float(r_.iloc[0]) == 0:
                    continue
                filas.append((nombre, (float(r_.iloc[-1]) / float(r_.iloc[0]) - 1) * 100,
                              float(r_.iloc[-1]) - float(r_.iloc[0]), float(s_.iloc[-1])))
            tot = sum(f_[3] for f_ in filas)
            filas = [f_ for f_ in filas if f_[3] / tot > 0.002]  # saca líneas casi vacías (personales en US$)
            filas.sort(key=lambda f_: f_[1])
            vals = [f_[1] for f_ in filas]
            ancho = max(max(vals), 0) - min(min(vals), 0) or 1
            fig = go.Figure(go.Bar(
                y=[f"{f_[0]} · {f_[3] / tot * 100:.0f}%" for f_ in filas], x=vals, orientation="h",
                marker_color=[VERDE if v >= 0 else ROJO for v in vals],
                text=[_pct(v, signo=True) for v in vals], textposition="outside", cliponaxis=False,
                hovertemplate="%{y}: %{x:.1f}%<extra></extra>"))
            fig.update_layout(height=340, margin=dict(l=0, r=10, t=30, b=0), plot_bgcolor="rgba(0,0,0,0)",
                              xaxis=dict(ticksuffix="%", gridcolor="rgba(128,128,128,.18)", zeroline=True,
                                         zerolinecolor="rgba(128,128,128,.6)",
                                         range=[min(min(vals), 0) - 0.25 * ancho, max(max(vals), 0) + 0.2 * ancho]),
                              showlegend=False)
            _graf(fig, width="stretch", key="liq_cred_lineas")
            st.caption("Variación en el período elegido (prom. 30 días" +
                       (", real por CER)." if pre == "cred_ars_" else ", en dólares).") +
                       " Al lado del nombre, el peso de cada línea en el total. Tarjetas y personales = consumo; "
                       "documentos y adelantos = empresas" + ("; en dólares, documentos es sobre todo "
                       "prefinanciación de exportaciones." if pre == "cred_usd_" else "."))

    # ---- Tesoro
    g2 = st.container()
    with g2:
        st.markdown("#### Pesos del Tesoro en el BCRA")
        t = rec(col("tesoro_pesos_bcra")) / 1e6
        dif = t.diff().dropna()
        fig = go.Figure()
        fig.add_trace(go.Bar(x=list(dif.index), y=dif.values, name="Cambio diario", yaxis="y2",
                             marker_color=[ROJO if x > 0 else VERDE for x in dif.values], opacity=0.45,
                             hovertemplate="%{y:+.2f} bn"))
        fig.add_trace(go.Scatter(x=list(t.index), y=t.values, name="Saldo", mode="lines",
                                 line=dict(color=AZUL, width=2.5), hovertemplate="$ %{y:.2f} bn"))
        fig.update_layout(height=340, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                          legend=dict(orientation="h", y=1.14, x=0), plot_bgcolor="rgba(0,0,0,0)",
                          yaxis=dict(ticksuffix=" bn", gridcolor="rgba(128,128,128,.18)"),
                          yaxis2=dict(overlaying="y", side="right", ticksuffix=" bn", showgrid=False, zeroline=True,
                                      tickformat=".1f"))
        _meses_es(fig, [date(x.year, x.month, 1) for x in t.index], cada=cada if meses <= 6 else cada + 1)
        _graf(fig, width="stretch", key="liq_tesoro")
        st.caption("Depósitos del Tesoro en el BCRA en pesos. Sube (barra roja): el Tesoro saca pesos del mercado, "
                   "por ejemplo con rollover arriba de 100%. Baja (verde): los devuelve.")

    # ---- Factores de la base monetaria: balance de fuentes y usos
    st.markdown("#### Qué crea y qué absorbe pesos")
    f = b[[c for c in b.columns if c.startswith("fbm_")]].copy()
    if not f.empty:
        f.index = pd.to_datetime(list(f.index))
        ult_dato = f.dropna(how="all").index.max()
        frec = "ME" if meses <= 12 else "QE"
        m = f.resample(frec).sum() / 1e6
        m = m[m.index.to_period("M" if frec == "ME" else "Q").start_time <= ult_dato]
        m = m[m.index.to_period("M" if frec == "ME" else "Q").start_time >= pd.Timestamp(date(desde.year, desde.month, 1))]
        if frec == "ME":
            etiquetas = [f"{MESES_CORTO[x.month - 1]}-{x.year % 100:02d}" for x in m.index]
        else:
            etiquetas = [f"{(x.month - 1) // 3 + 1}T-{x.year % 100:02d}" for x in m.index]
        etiquetas[-1] += "*"
        filas = [  # (nombre, columnas, es subtotal)
            ("FUENTES (qué crea o absorbe pesos)", None, "titulo"),
            ("Compras de dólares", ["fbm_divisas_privado", "fbm_divisas_tesoro"], "grupo"),
            ("   · al sector privado", ["fbm_divisas_privado"], ""),
            ("   · al Tesoro", ["fbm_divisas_tesoro"], ""),
            ("Tesoro", ["fbm_adelantos_tesoro", "fbm_utilidades", "fbm_resto_tesoro"], "grupo"),
            ("   · adelantos transitorios", ["fbm_adelantos_tesoro"], ""),
            ("   · utilidades del BCRA", ["fbm_utilidades"], ""),
            ("   · resto (cuenta del Tesoro)", ["fbm_resto_tesoro"], ""),
            ("Pases, LELIQ y LEFI", ["fbm_pases", "fbm_leliq", "fbm_intereses", "fbm_lefi"], "grupo"),
            ("Redescuentos", ["fbm_redescuentos"], "grupo"),
            ("Otros", ["fbm_lebac", "fbm_cuasimonedas", "fbm_otros"], "grupo"),
            ("VARIACIÓN DE LA BASE MONETARIA", ["fbm_total"], "total"),
            ("USOS (dónde quedaron)", None, "titulo"),
            ("Billetes en poder del público", ["fbm_uso_publico"], "grupo"),
            ("Billetes en los bancos", ["fbm_uso_bancos"], "grupo"),
            ("Cuentas de los bancos en el BCRA", ["fbm_uso_ctacte"], "grupo"),
        ]
        datos, tipos = [], []
        for nombre, cs, tipo in filas:
            if cs is None:
                datos.append([nombre] + [None] * (len(m) + 1))
            else:
                v = m[[c for c in cs if c in m]].sum(axis=1)
                if tipo == "" and v.abs().max() < 0.005:
                    continue  # subrubro siempre en cero
                datos.append([nombre] + list(v.values) + [float(v.sum())])
            tipos.append(tipo)
        tabla = pd.DataFrame(datos, columns=["Billones de $"] + etiquetas + ["Total"])

        def fmt(v):
            return "" if v is None or pd.isna(v) else ("–" if abs(v) < 0.005 else f"{v:+.2f}".replace(".", ","))

        vista = tabla.copy()
        for c in vista.columns[1:]:
            vista[c] = tabla[c].map(fmt)

        def estilo(fila):
            t = tipos[fila.name]
            base = {"titulo": "font-weight:700; background-color:rgba(128,128,128,.10)",
                    "total": "font-weight:700; border-top:1px solid #888",
                    "grupo": "font-weight:600", "": "opacity:.75"}[t]
            out = []
            for c in fila.index:
                v = tabla.loc[fila.name, c] if c != "Billones de $" else None
                color = "" if v is None or pd.isna(v) or abs(v) < 0.005 else (f"color:{VERDE}" if v > 0 else f"color:{ROJO}")
                out.append(f"{base};{color}")
            return out
        st.dataframe(vista.style.apply(estilo, axis=1), hide_index=True, width="stretch",
                     height=min(36 * (len(vista) + 1) + 4, 640))
        st.caption(("Por mes" if frec == "ME" else "Por trimestre") + ", en billones de $ (* período en curso, "
                   "parcial). Verde: el BCRA emitió pesos; rojo: los absorbió. Las fuentes suman la variación de la "
                   "base y los usos muestran dónde quedó. Pases, LELIQ y LEFI fueron el canal entre los bancos y el "
                   "BCRA hasta 2024-25; hoy están en cero.")

    # ---- Depósitos y préstamos reales
    st.markdown("#### Depósitos y préstamos privados en términos reales")
    fig = go.Figure()
    series = (("Depósitos a la vista", vista_priv, AZUL),
              ("Plazo fijo", col("dep_plazo_priv") + col("dep_plazo_uva_priv"), CORAL),
              ("Préstamos", col("prestamos_privados"), "#1D9E75"))
    for nombre, s, color in series:
        r_ = _base100(rec(prom30(real(s.dropna()))))
        fig.add_trace(go.Scatter(x=list(r_.index), y=r_.values, name=nombre, mode="lines",
                                 line=dict(color=color, width=2), hovertemplate="%{y:.1f}"))
    fig.add_hline(y=100, line=dict(color="#888", dash="dot"))
    fig.update_layout(height=340, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                      legend=dict(orientation="h", y=1.1, x=0), plot_bgcolor="rgba(0,0,0,0)",
                      yaxis=dict(gridcolor="rgba(128,128,128,.18)"))
    _meses_es(fig, [date(x.year, x.month, 1) for x in rec(vista_priv).index], cada=cada)
    _graf(fig, width="stretch", key="liq_real")
    m2 = col("m2_privado_ia")
    st.caption(f"Saldos en pesos del sector privado, descontada la inflación con el CER diario y en promedio "
               f"móvil de 30 días (para sacar el ruido de fin de mes y aguinaldo); base 100 = "
               f"{desde:%d/%m/%Y}. Vista = cuentas corrientes y cajas de ahorro. M2 privado: "
               f"{_pct(m2.iloc[-1])} interanual (nominal)." if len(m2) else "")


# ---------------------------------------------------------------- Resumen
def _ir_a(seccion: str):
    st.session_state["seccion_Macro"] = seccion


def _flecha(a, b_, dec: int = 1, suf: str = "%", pp: bool = False) -> str:
    """'▲ 0,3 pp' / '▼ 1,2%' contra un valor anterior."""
    if a is None or b_ is None or pd.isna(a) or pd.isna(b_):
        return ""
    d = (a - b_) if pp else (a / b_ - 1) * 100
    if round(d, dec) == 0:
        return "= sin cambios"
    return f"{'▲' if d > 0 else '▼'} {_num(abs(d), dec)}{' pp' if pp else suf}"


def _spark(series: list, tipo: str = "linea", colores=None, ref: float | None = None):
    """Minigráfico de la tarjeta: líneas (diarias) o barras (mensuales, la última resaltada)."""
    fig = go.Figure()
    colores = colores or [AZUL, CORAL]
    for i, s in enumerate(series):
        s = s.dropna()
        x = list(s.index)
        if tipo == "barras":
            c = [VERDE if v >= 0 else ROJO for v in s.values] if colores == "signo" else \
                [GRIS] * (len(s) - 1) + [AZUL]
            fig.add_trace(go.Bar(x=x, y=s.values, marker_color=c, hoverinfo="skip"))
        else:
            fig.add_trace(go.Scatter(x=x, y=s.values, mode="lines", hoverinfo="skip",
                                     line=dict(color=colores[i % len(colores)], width=1.8 if i == 0 else 1.2,
                                               dash=None if i == 0 else "dot")))
    if ref is not None:
        fig.add_hline(y=ref, line=dict(color="rgba(128,128,128,.5)", width=1, dash="dot"))
    fig.update_layout(height=70, margin=dict(l=0, r=0, t=2, b=0), showlegend=False, bargap=0.25,
                      xaxis=dict(visible=False, fixedrange=True), yaxis=dict(visible=False, fixedrange=True),
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
    return fig


def _tarjeta_resumen(col, grupo: str, titulo: str, valor: str, sub: str, color: str, fig, destino: str, key: str,
                     fecha: str = ""):
    with col.container(border=True):
        st.markdown(f'<div class="card-h"><span>{grupo}</span><span>{fecha}</span></div>'
                    f'<div style="font-size:.95rem;font-weight:600">{titulo}</div>'
                    f'<div style="font-size:1.75rem;font-weight:700;line-height:1.2;color:{color}">{valor}</div>'
                    f'<div style="font-size:.8rem;opacity:.75;min-height:2.4em">{sub}</div>', unsafe_allow_html=True)
        if fig is not None:
            _graf(fig, width="stretch", config={"displayModeBar": False, "staticPlot": True}, key=f"res_{key}")
        st.button(f"Ver {destino} →", key=f"ir_{key}", on_click=_ir_a, args=(destino,), type="tertiary")


def vista_resumen():
    st.markdown(CSS, unsafe_allow_html=True)
    ind, cal, rem, _ = cargar()
    b, _itc = _datos_dolar(_mtime(dm.ARCHIVO_BCRA), _mtime(dm.ARCHIVO_ITCRM))
    _, _, com = _datos_actividad(_mtime(dm.ARCHIVO_INDEC), _mtime(dm.ARCHIVO_EMAE_SECTORES),
                                 _mtime(dm.ARCHIVO_COMERCIO))
    hoy = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    if ind.empty or b.empty:
        st.warning("Todavía no están los datos macro: los baja el robot 'Datos macro' de GitHub.")
        return
    col = lambda c: b[c].dropna() if c in b else pd.Series(dtype=float)
    hace_1a = lambda s: s[s.index >= (s.index[-1] - timedelta(days=365))] if len(s) else s
    st.caption("Último dato de cada indicador. Flechas: contra el dato anterior (verde = mejor, rojo = peor). "
               "Minigráficos: últimos 12 meses.")

    fila1, fila2 = st.columns(4), st.columns(4)

    # ---- Precios: IPC y sorpresa
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hist = dm.leer_rem_historico(top10=True)
    esp = dm.rem_esperado_mensual(hist, "nivel general")
    ipc_m, ipc_ia = _serie(ind, "ipc", "m"), _serie(ind, "ipc", "ia")
    u = ipc_m.index[-1]
    sub = f"interanual {_pct(ipc_ia.iloc[-1])} · {_flecha(ipc_m.iloc[-1], ipc_m.iloc[-2], pp=True)} vs mes ant."
    color = VERDE if ipc_m.iloc[-1] < ipc_m.iloc[-2] else ROJO if ipc_m.iloc[-1] > ipc_m.iloc[-2] else "inherit"
    if u in esp.index:
        sorp = ipc_m.iloc[-1] - esp.loc[u]
        sub = f"REM Top 10 esperaba {_pct2(esp.loc[u])} → sorpresa {f'{sorp:+.2f}'.replace('.', ',')} pp<br>" + \
              f"interanual {_pct(ipc_ia.iloc[-1])}"
        color = VERDE if sorp < 0 else ROJO if sorp > 0 else "inherit"
    _tarjeta_resumen(fila1[0], "Precios · INDEC", f"IPC {_periodo_txt(u, 'ipc')}", _pct(ipc_m.iloc[-1]), sub, color,
                     _spark([ipc_m.iloc[-12:]], "barras"), "Inflación", "ipc")

    # ---- Precios: REM 12 meses (cómo vienen cambiando las expectativas)
    d12 = hist[(hist["Variable"] == "Precios minoristas (IPC nivel general; INDEC)")
               & hist["Período texto"].str.contains("12 meses", na=False)] if not hist.empty else hist
    if len(d12):
        r12 = d12.sort_values("Fecha de pronóstico").groupby("Fecha de pronóstico")["Mediana"].last().astype(float)
        r12.index = [x.date() for x in r12.index]
        f12 = r12.index[-1]
        ant = r12.iloc[-2] if len(r12) > 1 else None
        _tarjeta_resumen(fila1[1], "Precios · REM BCRA", "Inflación esperada 12 meses", _pct(r12.iloc[-1]),
                         f"Top 10, relevamiento {MESES_CORTO[f12.month - 1]}-{f12.year % 100}<br>"
                         f"{_flecha(r12.iloc[-1], ant, pp=True)} vs relevamiento anterior",
                         VERDE if ant is not None and r12.iloc[-1] < ant else ROJO if ant is not None and r12.iloc[-1] > ant
                         else "inherit", _spark([r12.iloc[-12:]]), "Inflación", "rem12")

    # ---- Dólar: mayorista vs techo
    may, techo = col("tc_mayorista"), col("banda_superior")
    if len(may):
        f, v = may.index[-1], float(may.iloc[-1])
        t = techo.loc[:f]
        dist = (float(t.iloc[-1]) / v - 1) * 100 if len(t) else None
        mes_ant = may[may.index < date(f.year, f.month, 1)]
        sub = (f"a {_num(dist, 1)}% del techo ($ {_num(float(t.iloc[-1]), 0)})<br>" if dist is not None else "") + \
              (f"en el mes: {_flecha(v, float(mes_ant.iloc[-1]))}" if len(mes_ant) else "")
        _tarjeta_resumen(fila1[2], "Dólar · BCRA", "Mayorista y banda", f"$ {_num(v, 0)}", sub,
                         "inherit" if dist is None else VERDE if dist > 5 else ROJO,
                         _spark([hace_1a(may), hace_1a(techo.loc[:f])], colores=[AZUL, ROJO]), "Dólar", "may",
                         f"{f:%d/%m}")

    # ---- Dólar: reservas y compras
    res, comp = col("reservas"), col("compras_divisas")
    if len(res):
        f, r = res.index[-1], float(res.iloc[-1])
        r_mes = res[res.index < date(f.year, f.month, 1)]
        sub = f"en el mes: {f'{r - float(r_mes.iloc[-1]):+,.0f}'.replace(',', '.')} M" if len(r_mes) else ""
        color = VERDE if len(r_mes) and r > float(r_mes.iloc[-1]) else ROJO if len(r_mes) else "inherit"
        if len(comp):
            uc = comp.index[-1]
            c_mes = comp[comp.index >= date(uc.year, uc.month, 1)].sum()
            c_anio = comp[comp.index >= date(uc.year, 1, 1)].sum()
            sub += f"<br>compras {MESES_CORTO[uc.month - 1]}: US$ {_num(c_mes)} M · {uc.year}: US$ {_num(c_anio)} M"
        _tarjeta_resumen(fila1[3], "Dólar · BCRA", "Reservas brutas", f"US$ {_num(r)} M", sub, color,
                         _spark([hace_1a(res)]), "Dólar", "res", f"{f:%d/%m}")

    # ---- Actividad: EMAE
    em_m, em_ia = _serie(ind, "emae", "m"), _serie(ind, "emae", "ia")
    if len(em_m):
        ue, x = em_m.index[-1], float(em_m.iloc[-1])
        _tarjeta_resumen(fila2[0], "Actividad · INDEC", f"EMAE {_periodo_txt(ue, 'emae')}", _pct(x, signo=True),
                         f"mensual desestacionalizado<br>interanual {_pct(em_ia.iloc[-1], signo=True)}",
                         VERDE if x > 0.05 else ROJO if x < -0.05 else "inherit",
                         _spark([em_m.iloc[-12:]], "barras", colores="signo"), "Actividad", "emae")

    # ---- Actividad: balanza comercial
    if not com.empty:
        tot = com.groupby(["periodo", "flujo"]).valor.sum().unstack()
        saldo = (tot.expo - tot.impo) / 1e6
        ub = saldo.index[-1]
        acum = saldo[[p.year == ub.year for p in saldo.index]].sum()
        ant = saldo[[p.year == ub.year - 1 and p.month <= ub.month for p in saldo.index]].sum()
        _tarjeta_resumen(fila2[1], "Actividad · INDEC", f"Balanza comercial {_periodo_txt(ub, 'ipc')}",
                         f"US$ {_num(saldo.iloc[-1])} M",
                         f"acumulado {ub.year}: US$ {_num(acum)} M<br>mismo período {ub.year - 1}: US$ {_num(ant)} M",
                         VERDE if saldo.iloc[-1] > 0 else ROJO, _spark([saldo.iloc[-12:]], "barras", colores="signo"),
                         "Actividad", "bal")

    # ---- Liquidez: pases y call
    pas, call = col("pases_1d_tasa"), col("baibar_tasa")
    if len(pas):
        f = pas.index[-1]
        p30 = _hace_n(pas, 30)
        c30 = _hace_n(call, 30) if len(call) else None
        val = f"{_pct(pas.iloc[-1])} / {_pct(call.iloc[-1]) if len(call) else '—'}"
        sub = (f"pases / call BAIBAR, tasa a 1 día<br>hace 30 días: {_pct(p30)} / {_pct(c30)}")
        _tarjeta_resumen(fila2[2], "Liquidez · BCRA", "Tasas a 1 día", val, sub, "inherit",
                         _spark([hace_1a(pas), hace_1a(call)], colores=[AZUL, "#1D9E75"]), "Liquidez", "pases",
                         f"{f:%d/%m}")

    # ---- Liquidez: depósitos y préstamos reales
    cer = col("cer")
    dep, pre = col("dep_privados"), col("prestamos_privados")
    if len(dep) and len(pre) and len(cer):
        def real(s):
            c = cer.reindex(s.index).ffill()
            return (s * float(cer.loc[:s.index[-1]].iloc[-1]) / c).dropna()

        def prom30(s):
            x = pd.Series(s.to_numpy(), index=pd.to_datetime(list(s.index))).rolling("30D").mean()
            return pd.Series(x.to_numpy(), index=s.index)
        dr, pr = prom30(real(dep)), prom30(real(pre))
        vd, vp = (dr.iloc[-1] / _hace_n(dr, 30) - 1) * 100, (pr.iloc[-1] / _hace_n(pr, 30) - 1) * 100
        b100 = lambda s: hace_1a(s) / float(hace_1a(s).iloc[0]) * 100
        _tarjeta_resumen(fila2[3], "Liquidez · BCRA", "Depósitos / préstamos reales",
                         f"{_pct(vd, signo=True)} / {_pct(vp, signo=True)}",
                         "privados en pesos, prom. 30 días<br>vs mes anterior, a pesos de hoy (CER)",
                         VERDE if vd > 0 and vp > 0 else ROJO if vd < 0 and vp < 0 else "inherit",
                         _spark([b100(dr), b100(pr)], colores=[AZUL, "#1D9E75"]), "Liquidez", "dep",
                         f"{dr.index[-1]:%d/%m}")

    # ---- Lo que viene
    st.markdown("#### Lo que viene")
    prox = cal[(cal.fecha >= hoy) & (cal.indicador != "")].head(4) if not cal.empty else cal
    if prox.empty:
        st.caption("No hay publicaciones cargadas en el calendario.")
    else:
        st.markdown(f'<div class="tl">{_items_proximos(prox, rem, hoy)}</div>', unsafe_allow_html=True)
        st.button("Ver el calendario completo →", key="ir_cal", on_click=_ir_a, args=("Calendario",), type="tertiary")


# ---------------------------------------------------------------- Fiscal
NOMBRES_FISCAL = {
    "jubilaciones": "Jubilaciones y pensiones", "auh": "AUH", "prestaciones": "Prestaciones sociales (total)",
    "subsidios": "Subsidios económicos", "salarios": "Salarios", "funcionamiento": "Funcionamiento (total)",
    "provincias": "Transferencias a provincias", "universidades": "Universidades", "capital": "Obra pública (capital)",
    "intereses": "Intereses",
    "iva": "IVA", "ganancias": "Ganancias", "aportes": "Aportes y contribuciones", "cheque": "Débitos y créditos",
    "der_expo": "Derechos de exportación", "der_impo": "Derechos de importación", "tributarios": "Tributarios (total)",
}


@st.cache_data(show_spinner=False)
def _datos_fiscal(m_fiscal: float, m_indec: float):
    return dm.leer_fiscal(), dm.leer_indec()


def vista_fiscal():
    st.markdown(CSS, unsafe_allow_html=True)
    f, ind = _datos_fiscal(_mtime(dm.ARCHIVO_FISCAL), _mtime(dm.ARCHIVO_INDEC))
    if f.empty:
        st.warning("Todavía no están los datos fiscales: los baja el robot 'Datos macro' de GitHub.")
        return
    ipc = _serie(ind, "ipc", "nivel")
    f = f[f.index.isin(ipc.index)]
    u = f.index[-1]
    deflactor = float(ipc.loc[u]) / ipc.reindex(f.index)
    real = f.mul(deflactor, axis=0) / 1e6          # billones de $ de este mes
    hace12 = lambda p: date(p.year - 1, p.month, 1)

    def var_real(serie_real, meses):
        """Variación real de la suma de esos meses contra los mismos meses del año anterior."""
        s_ = serie_real.dropna()
        meses = [p for p in meses if p in s_.index and hace12(p) in s_.index]  # solo meses con dato en ambos años
        if not meses:
            return None
        a, b = s_.reindex(meses).sum(), s_.reindex([hace12(p) for p in meses]).sum()
        return None if b == 0 else (a / b - 1) * 100

    mes_txt = _periodo_txt(u, "ipc")
    meses_anio = [p for p in f.index if p.year == u.year]
    faltan = [MESES_CORTO[m - 1] for m in range(1, u.month + 1) if date(u.year, m, 1) not in f.index]
    st.caption(f"Sector Público Nacional, base caja (Secretaría de Hacienda). Último dato: **{mes_txt}**. "
               f"Montos en billones de pesos de {mes_txt} (ajustados por IPC)."
               + (f" Falta el Excel de {', '.join(faltan)}: el acumulado no lo incluye." if faltan else "")
               + (" Abril 2026 salió solo en .rar: están los totales del comunicado, no el detalle por partida."
                  if u.year == 2026 else ""))

    # ---- Tarjetas
    def bn(x):
        return f"$ {_num(x, 2)} bn"
    prim, fin = real["primario"], real["financiero"]
    cajas = [
        _caja(f"Resultado primario {mes_txt}", bn(prim.loc[u]),
              f"mismo mes {u.year - 1}: {bn(prim.get(hace12(u), float('nan')))}" if hace12(u) in prim.index else "",
              VERDE if prim.loc[u] > 0 else ROJO),
        _caja(f"Resultado financiero {mes_txt}", bn(fin.loc[u]), f"después de intereses por {bn(real['intereses'].loc[u])}",
              VERDE if fin.loc[u] > 0 else ROJO),
        _caja(f"Acumulado {u.year}", f"{bn(prim.reindex(meses_anio).sum())}",
              f"primario · financiero {bn(fin.reindex(meses_anio).sum())}",
              VERDE if prim.reindex(meses_anio).sum() > 0 else ROJO),
    ]
    vi, vg = var_real(real["ingresos"], meses_anio), var_real(real["gasto_primario"], meses_anio)
    if vi is not None and vg is not None:
        cajas.append(_caja(f"Ingresos / gasto primario {u.year}", f"{_pct(vi, signo=True)} / {_pct(vg, signo=True)}",
                           "variación real del acumulado vs. mismos meses del año anterior",
                           VERDE if vi > vg else ROJO))
    for c, h in zip(st.columns(len(cajas)), cajas):
        c.markdown(h, unsafe_allow_html=True)

    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
    periodo = c2.selectbox("Período", ["1 año", "2 años", "3 años"], index=1, key="fis_periodo",
                           label_visibility="collapsed")
    anios = int(periodo.split()[0])
    desde = date(u.year - anios, u.month, 1)
    r = real[real.index > desde]

    # ---- Resultado mes a mes
    c1.markdown("#### Resultado mes a mes")
    x = list(r.index)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=x, y=r["primario"], name="Primario", marker_color=[VERDE if v >= 0 else ROJO for v in r["primario"]],
                         opacity=0.75, hovertemplate="$ %{y:.2f} bn"))
    fig.add_trace(go.Scatter(x=x, y=r["financiero"], name="Financiero (con intereses)", mode="lines+markers",
                             line=dict(color="#222", width=2), hovertemplate="$ %{y:.2f} bn"))
    full = real["primario"].rolling(12, min_periods=11).mean().reindex(r.index)
    fig.add_trace(go.Scatter(x=x, y=full, name="Primario, promedio 12 meses", mode="lines",
                             line=dict(color=AZUL, width=2, dash="dot"), hovertemplate="$ %{y:.2f} bn"))
    fig.update_layout(height=380, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                      legend=dict(orientation="h", y=1.12, x=0), plot_bgcolor="rgba(0,0,0,0)",
                      yaxis=dict(ticksuffix=" bn", gridcolor="rgba(128,128,128,.18)", zeroline=True,
                                 zerolinecolor="rgba(128,128,128,.6)"))
    _meses_es(fig, x, cada=2 if anios == 1 else 3 if anios == 2 else 6)
    _graf(fig, width="stretch", key="fis_resultado")
    st.caption("Diciembre suele dar déficit por el aguinaldo; por eso sirve mirar el promedio de 12 meses.")

    g1, g2 = st.columns(2)
    # ---- Ingresos vs gastos
    with g1:
        st.markdown("#### Ingresos vs. gasto primario")
        fig = go.Figure()
        for c, nombre, color in (("ingresos", "Ingresos", AZUL), ("gasto_primario", "Gasto primario", CORAL)):
            s3 = real[c].rolling(3, min_periods=3).sum()
            ia = ((s3 / s3.shift(12)) - 1) * 100
            ia = ia[(ia.index > desde)]
            # solo si los 12 meses previos están completos (si falta un mes, el shift no es interanual)
            ok = [p for p in ia.index if hace12(p) in real.index]
            ia = ia.reindex(ok).dropna()
            fig.add_trace(go.Scatter(x=list(ia.index), y=ia.values, name=nombre, mode="lines+markers",
                                     line=dict(color=color, width=2.2), hovertemplate="%{y:+.1f}%"))
        fig.update_layout(height=340, margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                          legend=dict(orientation="h", y=1.14, x=0), plot_bgcolor="rgba(0,0,0,0)",
                          yaxis=dict(ticksuffix="%", gridcolor="rgba(128,128,128,.18)", zeroline=True,
                                     zerolinecolor="rgba(128,128,128,.6)"))
        _meses_es(fig, x, cada=2 if anios == 1 else 3 if anios == 2 else 6)
        _graf(fig, width="stretch", key="fis_ing_gas")
        st.caption("Variación real interanual de los últimos 3 meses (suaviza vencimientos y aguinaldo). Si los "
                   "ingresos crecen más que el gasto, el superávit sale de recaudar más; si no, de gastar menos.")

    # ---- En qué se gasta / de dónde vienen los ingresos
    with g2:
        c1_, c2_ = st.columns([3, 2], vertical_alignment="bottom")
        lado = c2_.segmented_control("Lado", ["Gastos", "Ingresos"], default="Gastos", key="fis_lado",
                                     label_visibility="collapsed") or "Gastos"
        c1_.markdown("#### En qué se gasta" if lado == "Gastos" else "#### De dónde vienen los ingresos")
        claves = ["jubilaciones", "auh", "subsidios", "salarios", "provincias", "universidades", "capital",
                  "intereses"] if lado == "Gastos" else ["iva", "ganancias", "aportes", "cheque", "der_expo", "der_impo"]
        total = real["gasto_primario"] + real["intereses"] if lado == "Gastos" else real["ingresos"]
        filas = []
        for k in claves:
            if k not in real:
                continue
            v = var_real(real[k], meses_anio)
            if v is None:
                continue
            m_ok = [p for p in meses_anio if not pd.isna(real[k].get(p, float("nan")))]
            peso = real[k].reindex(m_ok).sum() / total.reindex(m_ok).sum() * 100
            filas.append((NOMBRES_FISCAL[k], v, peso))
        filas.sort(key=lambda t: t[1])
        if filas:
            vals = [t[1] for t in filas]
            ancho = max(max(vals), 0) - min(min(vals), 0) or 1
            fig = go.Figure(go.Bar(
                y=[f"{t[0]} · {t[2]:.0f}%" for t in filas], x=vals, orientation="h",
                marker_color=[(ROJO if v < 0 else VERDE) if lado == "Ingresos" else (VERDE if v < 0 else ROJO)
                              for v in vals],
                text=[_pct(v, signo=True) for v in vals], textposition="outside", cliponaxis=False,
                hovertemplate="%{y}: %{x:+.1f}%<extra></extra>"))
            fig.update_layout(height=340, margin=dict(l=0, r=10, t=30, b=0), plot_bgcolor="rgba(0,0,0,0)",
                              showlegend=False,
                              xaxis=dict(ticksuffix="%", gridcolor="rgba(128,128,128,.18)", zeroline=True,
                                         zerolinecolor="rgba(128,128,128,.6)",
                                         range=[min(min(vals), 0) - 0.25 * ancho, max(max(vals), 0) + 0.2 * ancho]))
            _graf(fig, width="stretch", key="fis_partidas")
        st.caption(f"Variación real del acumulado {u.year} contra los mismos meses de {u.year - 1}. Al lado del "
                   "nombre, el peso en el total" + (" del gasto (primario + intereses)." if lado == "Gastos"
                                                    else " de los ingresos.") +
                   (" Rojo: gasto que crece; verde: gasto que baja." if lado == "Gastos" else ""))
