"""Calculadora de tasas forward – Lecaps (tasa fija) y CER (LECER / Boncer)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import breakeven as be
import datos_macro as dm
import forwards as fw
from api_1816 import get_live_prices

st.set_page_config(page_title="Calculadoras", page_icon="📈", layout="wide",
                   initial_sidebar_state="collapsed")
TZ = ZoneInfo("America/Argentina/Buenos_Aires")


# ---------------------------------------------------------------- datos
@st.cache_data
def base(mtime_excel: float, mtime_cierres: float, mtime_bcra: float = 0.0):
    # mtime_bcra: si GitHub Actions actualiza bcra.csv (CER, TAMAR), se recarga solo.
    # Si cambia el Excel o el CSV de cierres de 1816, se recarga solo.
    lecaps = fw.load_lecaps()
    lecer = fw.load_lecer()
    flujos = fw.load_flujos_hd()
    hd = fw.bonos_hd(flujos)
    letam = fw.load_letam()
    duales = fw.load_duales()
    tickers = (lecaps.ticker.tolist() + lecer.ticker.tolist() + letam.ticker.tolist()
               + duales.ticker.tolist() + [t + s for t in hd.ticker for s in ("D", "C")])
    return (lecaps, lecer, flujos, hd, fw.load_cer(), fw.load_feriados(),
            fw.load_precios(tickers), letam, fw.load_tamar(), duales)


@st.cache_data(ttl=60, show_spinner=False)
def _vivo(tickers: tuple[str, ...]):
    # Si falla lanza excepción, así el error no queda cacheado.
    p = get_live_prices(list(tickers))
    s = fw.normalizar_precios(pd.DataFrame([p])).iloc[0]
    return s, datetime.now(TZ), (list(get_live_prices.rechazados), list(get_live_prices.errores))


def vivo(tickers: tuple[str, ...]):
    try:
        s, ts, rech = _vivo(tickers)
        return s, ts, None, rech
    except Exception as e:  # sin API → se usa el último cierre
        return None, None, str(e), ([], [])


def _mtime_cierres() -> float:
    p = fw.CARPETA / fw.ARCHIVO_CIERRES
    return p.stat().st_mtime if p.exists() else 0.0


try:
    (lecaps, lecer, flujos, hd, cer, feriados, hist, letam,
     tamar, duales) = base(fw.ruta_inputs().stat().st_mtime, _mtime_cierres(),
                           dm.ARCHIVO_BCRA.stat().st_mtime if dm.ARCHIVO_BCRA.exists() else 0.0)
except FileNotFoundError as e:
    st.error(str(e))
    st.stop()
hoy = datetime.now(TZ).date()
hd_d = [t + "D" for t in hd.ticker]
hd_c = [t + "C" for t in hd.ticker]
todos = (lecaps.ticker.tolist() + lecer.ticker.tolist() + letam.ticker.tolist()
         + duales.ticker.tolist() + hd_d + hd_c)
be_lec, be_cer, be_let, be_indice, be_tamar = be.tablas_be(lecaps, lecer, letam, cer, tamar)
duales_cer = fw.duales_como_cer(duales)      # pata CER, formato LECER
duales_tamar = fw.duales_como_tamar(duales)  # pata TAMAR, formato Letam
es_dual = set(duales.ticker)
tipo_de = {**{t: "Lecap" for t in lecaps.ticker}, **{t: "CER" for t in lecer.ticker},
           **{t: "Letam" for t in letam.ticker}, **{t: "Dual CER-TAMAR" for t in duales.ticker},
           **{t: "HD MEP" for t in hd_d}, **{t: "HD Cable" for t in hd_c}}
venc_hd = hd.set_index("ticker").vencimiento

# ---------------------------------------------------------------- navegación y parámetros
# Dos niveles: área (Renta fija, Macro, ...) → sección. Solo se calcula la sección elegida.
AREAS = {
    "Renta fija": ["Monitor", "Forwards", "Curvas", "Break-even", "Swap", "Opción duales", "Canje MEP/Cable"],
    "Macro": ["Resumen", "Calendario", "Inflación", "Dólar", "Actividad", "Liquidez", "Fiscal"],
}
ICONOS_AREA = {"Renta fija": "📈", "Macro": "🌎"}
ICONOS_SECCION = {"Resumen": "🧭", "Fiscal": "🏛️", "Calendario": "📅", "Inflación": "🔥", "Dólar": "💵", "Actividad": "🏭", "Liquidez": "💧", "Monitor": "📋", "Forwards": "⏩", "Curvas": "〰️", "Break-even": "⚖️", "Swap": "🔁",
                  "Opción duales": "🎯", "Canje MEP/Cable": "💱"}
TITULOS = {"Resumen": "Resumen macro", "Fiscal": "Resultado fiscal del Sector Público Nacional", "Calendario": "Calendario y datos del INDEC", "Inflación": "Inflación", "Dólar": "Dólar, reservas y tipo de cambio real", "Actividad": "Actividad, salarios, consumo y sector externo", "Liquidez": "Liquidez del sistema", "Forwards": "Forwards implícitas", "Curvas": "Curvas de rendimiento",
           "Opción duales": "Opción TAMAR de los duales", "Canje MEP/Cable": "Canje MEP / Cable",
           "Monitor": "Monitor de pesos", "Break-even": "Break-evens", "Swap": "Swap entre bonos"}

st.markdown("""
<style>
.block-container {padding-top: 3.6rem;}
div[data-testid="stSegmentedControl"] button p {font-size: 0.92rem;}
.barra-estado {font-size: 0.82rem; opacity: 0.75; padding-bottom: 0.55rem;}
</style>
""", unsafe_allow_html=True)


def selector(etiqueta: str, opciones: list, clave: str, por_defecto=None, iconos: dict | None = None,
             en_url: bool = False, **kw):
    """Botonera de una opción que nunca queda vacía (si se des-selecciona vuelve a la anterior).
    Con en_url=True la elección queda en la dirección de la página (links directos a una sección)."""
    por_defecto = por_defecto if por_defecto is not None else opciones[0]
    if clave not in st.session_state:
        desde_url = st.query_params.get(clave) if en_url else None
        st.session_state[clave] = desde_url if desde_url in opciones else por_defecto
    if st.session_state[clave] not in opciones:
        st.session_state[clave] = por_defecto
    st.session_state[f"{clave}__ult"] = st.session_state[clave]

    def _no_vacio():
        if st.session_state[clave] is None:
            st.session_state[clave] = st.session_state[f"{clave}__ult"]

    fmt = (lambda o: f"{iconos.get(o, '')} {o}".strip()) if iconos else str
    st.segmented_control(etiqueta, opciones, key=clave, format_func=fmt, on_change=_no_vacio, **kw)
    valor = st.session_state[clave] or st.session_state[f"{clave}__ult"]
    if en_url:
        st.query_params[clave] = valor
    return valor


area = selector("Área", list(AREAS), "area", iconos=ICONOS_AREA, en_url=True, label_visibility="collapsed")

seccion = selector("Sección", AREAS[area], "seccion" if area == "Renta fija" else f"seccion_{area}",
                   iconos=ICONOS_SECCION, en_url=True, label_visibility="collapsed")

if area == "Macro":  # no necesita precios de 1816: se dibuja y termina acá
    import vistas_macro as vm
    st.subheader(f"{ICONOS_SECCION[seccion]} {TITULOS[seccion]}")
    if seccion == "Resumen":
        vm.vista_resumen()
    elif seccion == "Calendario":
        vm.vista_calendario()
    elif seccion == "Inflación":
        vm.vista_inflacion()
    elif seccion == "Dólar":
        vm.vista_dolar()
    elif seccion == "Actividad":
        vm.vista_actividad()
    elif seccion == "Liquidez":
        vm.vista_liquidez()
    elif seccion == "Fiscal":
        vm.vista_fiscal()
    st.stop()

# Barra de parámetros: estado de precios a la izquierda, controles a la derecha
c_estado, c_tipo, c_plazo, c_precios = st.columns([4, 1.6, 1.3, 1.3], vertical_alignment="bottom")
with c_tipo:
    tipo = selector("Tasas en", ["TEM", "TNA", "TEA"], "tipo_tasa", por_defecto="TEA")
with c_plazo:
    plazo = 1 if selector("Liquidación", ["T+1", "T+0"], "plazo_liq", por_defecto="T+1") == "T+1" else 0
pop = c_precios.popover("⚙️ Precios", width="stretch")
with pop:
    usar_api = st.checkbox("Usar precios en vivo (API 1816)", value=True, key="usar_api")
    if usar_api and st.button("🔄 Actualizar precios", width="stretch"):
        _vivo.clear()

if usar_api:
    with st.spinner("Trayendo precios de 1816 (máx. 1 pedido por segundo)..."):
        live, ts_api, err, (rechazados, errores_api) = vivo(tuple(todos))
else:
    live, ts_api, err, (rechazados, errores_api) = None, None, None, ([], [])

avisos = []
if live is not None:
    n_lec = live.reindex(lecaps.ticker).notna().sum()
    n_cer = live.reindex(lecer.ticker).notna().sum()
    n_hd = live.reindex(hd_d + hd_c).notna().sum()
    n_ltm = live.reindex(letam.ticker).notna().sum()
    n_dua = live.reindex(duales.ticker).notna().sum()
    ahora = datetime.now(TZ)
    abierto = fw.es_habil(hoy, feriados) and (10, 30) <= (ahora.hour, ahora.minute) < (17, 0)
    estado = (f"🟢 1816 en vivo · {ts_api:%H:%M:%S}" + ("" if abierto else " · mercado cerrado (puede ser el último cierre)"))
    with pop:
        st.success(f"1816 conectado: {n_lec} Lecaps, {n_cer} CER, {n_ltm} Letam, {n_dua} duales y "
                   f"{n_hd} precios HD (D/C), consulta de las {ts_api:%H:%M:%S}")
        if not abierto:
            st.warning("Mercado cerrado: los precios pueden ser del último cierre.")
    if rechazados:
        avisos.append(f"1816 rechazó: {', '.join(rechazados)} (cargalos a mano en ⚙️ Precios)")
        with pop:
            for msg in errores_api:
                st.caption(f"Respuesta de 1816: `{msg}`")
elif usar_api:
    estado = "🔴 Falló 1816: usando el último cierre"
    with pop:
        st.error(f"Falló la API: {err}. Usando Excel.")
else:
    estado = "⚪ Sin precios en vivo: último cierre"

# Precios del día: en vivo si hay API, si no el último cierre del histórico.
if live is not None:
    precios_hoy, fecha_px, fuente = live.reindex(todos), hoy, "1816 en vivo"
else:
    precios_hoy, fecha_px, fuente = hist.iloc[-1], hist.index[-1], "último cierre (Excel)"

# Precios en vivo editables a mano (se resetean al traer precios nuevos de 1816)
if live is not None:
    st.session_state.setdefault("reset_editor", 0)
    with pop:
        st.markdown("**✏️ Precios de hoy (editables)**")
        venc = pd.concat([lecaps.set_index("ticker").vencimiento, lecer.set_index("ticker").vencimiento,
                          letam.set_index("ticker").vencimiento, duales.set_index("ticker").vencimiento,
                          venc_hd.rename(lambda t: t + "D"), venc_hd.rename(lambda t: t + "C")])
        base_px = pd.DataFrame({
            "Tipo": [tipo_de[t] for t in todos],
            "Vencimiento": venc.reindex(todos).values,
            "1816": live.reindex(todos).values,
            "Precio": live.reindex(todos).values,
        }, index=pd.Index(todos, name="Ticker"))
        ed = st.data_editor(
            base_px,
            key=f"editor_{ts_api:%H%M%S}_{st.session_state.reset_editor}",
            disabled=["Tipo", "Vencimiento", "1816"],
            column_config={
                "Vencimiento": st.column_config.DateColumn(format="DD-MM-YYYY"),
                "1816": st.column_config.NumberColumn("Precio 1816", format="%.3f"),
                "Precio": st.column_config.NumberColumn("Precio usado ✏️", format="%.3f",
                                                        min_value=0.0, step=0.001),
            },
            width="stretch",
        )
        st.caption("Precio cada 100 VN (en HD, cada 100 VN original, en dólares). Lo que cambies acá se usa en las tablas y en el punto de hoy "
                   "de los gráficos. Si una especie no tiene precio de 1816, podés cargarlo a mano.")
        if st.button("↩️ Volver a precios de 1816"):
            st.session_state.reset_editor += 1
            st.rerun()
    precios_hoy = fw.normalizar_precios(ed[["Precio"]])["Precio"]

    def _distinto(a, b):
        if pd.isna(a) and pd.isna(b):
            return False
        return pd.isna(a) or pd.isna(b) or abs(a - b) > 1e-9

    editados = [t for t in ed.index if _distinto(ed.at[t, "Precio"], ed.at[t, "1816"])]
    if editados:
        fuente = f"1816 en vivo + manual ({', '.join(editados)})"

c_estado.markdown(f'<div class="barra-estado">{estado}' + (f" · ✏️ {len(editados)} precio(s) a mano"
                  if live is not None and editados else "") + "".join(f"<br>⚠️ {x}" for x in avisos)
                  + "</div>", unsafe_allow_html=True)
st.subheader(f"{ICONOS_SECCION[seccion]} {TITULOS[seccion]}")

# El histórico + el punto de hoy para los gráficos
hist_full = hist.copy()
if live is not None:
    hist_full.loc[hoy] = precios_hoy.reindex(hist.columns)
    hist_full = hist_full.sort_index()


def coef_cer(liq: date) -> float:
    return fw.cer_referencia(liq, cer, feriados)[1]


# ---------------------------------------------------------------- vistas
def estilo_matriz(m: pd.DataFrame):
    sty = (m.style.format(lambda v: "" if pd.isna(v) else f"{v:.2%}")
           .background_gradient(cmap="RdYlGn", axis=None)
           .highlight_null(color="#e6e6e6"))
    # Diagonal destacada en blanco (como en el Excel)
    return sty.apply(lambda df: pd.DataFrame(
        [["background-color: white; color: black; font-weight: 600" if i == j else ""
          for j in range(df.shape[1])] for i in range(df.shape[0])],
        index=df.index, columns=df.columns), axis=None)


def vista_tabla(clave: str, bonos: pd.DataFrame, es_cer: bool):
    c1, c2 = st.columns([1, 3])
    opciones = [fecha_px] + [d for d in reversed(hist.index) if d != fecha_px]
    fecha_sel = c1.selectbox("Fecha", opciones, key=f"fecha_{clave}",
                             format_func=lambda d: f"{d:%d-%m-%Y}" + (" (hoy)" if d == fecha_px else ""))
    px = precios_hoy if fecha_sel == fecha_px else hist.loc[fecha_sel]
    liq = fw.sumar_habiles(fecha_sel, plazo, feriados) if plazo else fecha_sel

    info = (f"**Precios:** {fuente if fecha_sel == fecha_px else 'cierre histórico'} · "
            f"**Liquidación:** {liq:%d-%m-%Y}")
    fijos = []
    if es_cer:
        # Las que ya conocen el CER del vencimiento pasaron a ser tasa fija: afuera
        fijos = fw.cer_ya_fijo(bonos, fecha_sel, cer, feriados)
        bonos = bonos[~bonos.ticker.isin(fijos)]
        f_ref, cer_ref = fw.cer_referencia(liq, cer, feriados)
        bonos = fw.lecer_a_fecha(bonos, cer_ref)
        info += f" · **CER ref.** ({f_ref:%d-%m-%Y}, 10 hábiles antes): {cer_ref:,.4f}"
    c2.markdown(info)
    if fijos:
        st.caption(f"ℹ️ Fuera de la tabla por tener ya conocido el CER al vencimiento "
                   f"(ahora son tasa fija): {', '.join(fijos)}")

    faltan = [t for t in bonos.ticker if t in px.index and pd.isna(px.get(t))
              and bonos.set_index("ticker").vencimiento[t] > liq]
    if fecha_sel == fecha_px and faltan:
        st.caption(f"⚠️ Sin precio para: {', '.join(faltan)}")

    m = fw.tabla_forward(px, bonos, liq, tipo)
    m.index.name = f"{fecha_sel:%d-%b}"
    st.caption("Diagonal: TIR " + ("**real** " if es_cer else "") + "de cada bono. Fila i, columna j: "
               "tasa forward " + ("real " if es_cer else "") + "implícita entre el vencimiento de i y el de j.")
    st.dataframe(estilo_matriz(m), width="stretch", height=36 * (len(m) + 1) + 3)

    with st.expander("Detalle por bono"):
        r = fw.resumen(px, bonos, liq)
        r = r.rename(columns={"vf": "pago final (CER hoy)" if es_cer else "pago final"})
        st.dataframe(r.style.format({"precio": "{:.3f}", r.columns[4]: "{:.3f}",
                                     "TEM": "{:.2%}", "TNA": "{:.2%}", "TEA": "{:.2%}"}),
                     width="stretch", hide_index=True)


def vista_historica(clave: str, bonos: pd.DataFrame, es_cer: bool):
    vivas = bonos[bonos.vencimiento > hoy].ticker.tolist()
    if es_cer:
        fijos_hoy = fw.cer_ya_fijo(bonos, hoy, cer, feriados)
        vivas = [t for t in vivas if t not in fijos_hoy]
    c1, c2, c3 = st.columns(3)
    a = c1.selectbox("Bono corto", vivas, index=0, key=f"a_{clave}")
    resto = [t for t in vivas if t != a]
    b = c2.selectbox("Bono largo", resto, index=min(len(resto) - 1, 2), key=f"b_{clave}")
    ver_tir = c3.checkbox("Mostrar TIR de cada uno", value=True, key=f"tir_{clave}")

    s = fw.forward_historica(hist_full, bonos, a, b, feriados, plazo, tipo,
                             coef=coef_cer if es_cer else None)
    if es_cer and not s.empty:
        # Se cortan los días en que alguno de los dos ya tenía el CER del vencimiento conocido
        s = s[[not ({a, b} & set(fw.cer_ya_fijo(bonos[bonos.ticker.isin([a, b])], d.date(), cer,
                                                 feriados))) for d in s.index]]
    if s.empty:
        st.info("No hay precios en común para ese par.")
        return
    corto, largo = [c.replace("TIR ", "") for c in s.columns[:2]]
    f = s["Forward"]
    k = st.columns(4)
    k[0].metric("Forward actual", f"{f.iloc[-1]:.2%}",
                f"{(f.iloc[-1] - f.iloc[-2]) * 1e4:+.0f} pb" if len(f) > 1 else None)
    k[1].metric("Promedio", f"{f.mean():.2%}")
    k[2].metric("Mínimo", f"{f.min():.2%}", f"{f.idxmin():%d-%m-%y}", delta_color="off")
    k[3].metric("Máximo", f"{f.max():.2%}", f"{f.idxmax():%d-%m-%y}", delta_color="off")

    fig = go.Figure()
    fig.add_scatter(x=s.index, y=f, name=f"Forward {corto} → {largo}",
                    line=dict(width=2.5, color="#1f6feb"))
    if ver_tir:
        fig.add_scatter(x=s.index, y=s.iloc[:, 0], name=f"TIR {corto}",
                        line=dict(width=1.2, dash="dot", color="#8b949e"))
        fig.add_scatter(x=s.index, y=s.iloc[:, 1], name=f"TIR {largo}",
                        line=dict(width=1.2, dash="dash", color="#d29922"))
    fig.update_layout(height=480, hovermode="x unified", yaxis_tickformat=".2%",
                      yaxis_title=f"{tipo} {'real' if es_cer else ''}".strip(),
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")

    st.download_button("Descargar serie (CSV)", s.to_csv().encode(),
                       f"forward_{corto}_{largo}.csv", "text/csv", key=f"dl_{clave}")


# ---------------------------------------------------------------- Letam (TAMAR)
def input_tamar() -> float:
    """TAMAR proyectada para la parte de la ventana que todavía no se publicó (TNA)."""
    ult_f, ult = tamar.index[-1], float(tamar.iloc[-1])
    c1, c2 = st.columns([1, 3])
    v = c1.number_input("TAMAR proyectada (TNA %)", min_value=0.0, max_value=200.0,
                        value=round(ult * 100, 4), step=0.25, format="%.4f", key="tamar_proy")
    c2.markdown(f"Última TAMAR publicada en la hoja Tamar: **{ult:.4%}** ({ult_f:%d-%m-%Y}). "
                "La parte de la ventana que todavía no se publicó se completa con la TAMAR proyectada. "
                "Por defecto es la última publicada, o sea TAMAR constante.")
    return v / 100


@st.cache_data(show_spinner=False)
def rem_tamar(mtime: float):
    return fw.load_rem_tamar()


def _editor_rem(nombre: str, lugar: str, rem: pd.Series, meses_extra, defecto_extra: float,
                col: str, fmt: str, paso: float, minimo: float, maximo: float,
                otras_claves: tuple = ()) -> dict:
    """Tabla editable: meses del REM + meses siguientes. Columna 'REM' de referencia (fija) y columna
    editable. Los valores se guardan en la sesión (compartidos entre secciones) y un botón vuelve al
    REM original. Devuelve {Period: valor en %} de todos los meses."""
    clave, nclave = f"{nombre}_vals", f"{nombre}_reset"
    guardados = st.session_state.setdefault(clave, {})
    n = st.session_state.setdefault(nclave, 0)
    meses = list(rem.index) + list(meses_extra)
    original = {m: round(float(rem[m]) * 100, 4) for m in rem.index}
    original.update({m: round(defecto_extra * 100, 4) for m in meses_extra})
    tabla = pd.DataFrame({
        "Mes": [m.strftime("%b-%y") for m in meses],
        "REM": [original[m] if m in rem.index else np.nan for m in meses],
        col: [guardados.get(str(m), original[m]) for m in meses],
    })
    ed = st.data_editor(tabla, key=f"{nombre}_ed_{lugar}_{n}", hide_index=True, disabled=["Mes", "REM"],
                        width="stretch",
                        column_config={"REM": st.column_config.NumberColumn("REM (original)", format=fmt),
                                       col: st.column_config.NumberColumn(col, min_value=minimo,
                                                                          max_value=maximo, step=paso,
                                                                          format=fmt)})
    valores = {m: v for m, v in zip(meses, ed[col]) if pd.notna(v)}
    st.session_state[clave] = {str(m): v for m, v in valores.items()}
    if st.button("↩️ Volver al REM original", key=f"{nombre}_btn_{lugar}_{n}"):
        st.session_state[clave] = {}
        for k in otras_claves:
            st.session_state.pop(k, None)
        st.session_state[nclave] = n + 1
        st.rerun()
    cambiados = [m.strftime("%b-%y") for m in meses if abs(valores.get(m, original[m]) - original[m]) > 1e-9]
    if cambiados:
        st.caption(f"✏️ Modificados: {', '.join(cambiados)}")
    return valores


@st.cache_data(show_spinner=False)
def rem_tamar(mtime: float):
    return fw.load_rem_tamar()


def editor_tamar_esperada(lugar: str = "ltm"):
    """Curva de TAMAR esperada: REM (mediana) + meses siguientes, todo editable."""
    p = fw.archivo_rem()
    if p is None:
        return None
    rem, titulo = rem_tamar(p.stat().st_mtime)
    if rem.empty:
        return None
    ultimo = rem.index[-1]
    hasta = pd.Period(f"{ultimo.year + (1 if ultimo.month == 12 else 0)}-12", "M")
    meses_man = pd.period_range(ultimo + 1, hasta, freq="M")
    with st.expander(f"TAMAR esperada ({titulo or p.name}): REM hasta {ultimo.strftime('%b-%y')} + tus "
                     f"supuestos hasta {hasta.strftime('%b-%y')}"):
        vals = _editor_rem("tamar_manual", lugar, rem, meses_man, float(rem.iloc[-1]), "TAMAR (TNA %)",
                           "%.2f", 0.25, 0.0, 200.0)
        st.caption(f"Los meses después de {ultimo.strftime('%b-%y')} arrancan con su valor. "
                   f"Después de {hasta.strftime('%b-%y')} se mantiene el último.")
    return fw.curva_tamar_esperada(rem.iloc[:0], {m: v / 100 for m, v in vals.items()})


@st.cache_data(show_spinner=False)
def rem_inflacion(mtime: float):
    return fw.load_rem_inflacion(top10=True), fw.load_rem_inflacion(top10=False)


def editor_inflacion(lugar: str = "curva"):
    """Inflación esperada: REM Top 10 (IPC nivel general, mediana) + meses siguientes, todo editable."""
    p = fw.archivo_rem()
    if p is None:
        return None
    (rem, anual, doce), (_, anual_gral, _) = rem_inflacion(p.stat().st_mtime)
    if rem.empty:
        return None
    ultimo = rem.index[-1]
    hasta = pd.Period(f"{ultimo.year + (1 if ultimo.month == 12 else 0)}-12", "M")
    meses_man = pd.period_range(ultimo + 1, hasta, freq="M")

    def prod(meses):
        return float(np.prod([1 + rem[m] for m in meses if m in rem.index]))
    # Por defecto, en orden: cerrar el año en la anual del Top 10; si no está, que los 12 meses del
    # Top 10 den lo que dice; si no, repetir el último mes.
    if hasta.year in anual and len(meses_man):
        del_anio = [m for m in rem.index if m.year == hasta.year]
        defecto = ((1 + anual[hasta.year]) / prod(del_anio)) ** (1 / len(meses_man)) - 1
        origen = f"cierran {hasta.year} en la anual del Top 10 ({anual[hasta.year]:.1%})"
    elif doce is not None and doce[0] > ultimo:
        fin, val = doce
        ventana = pd.period_range(fin - 11, fin, freq="M")
        faltan = [m for m in ventana if m not in rem.index]
        defecto = ((1 + val) / prod(ventana)) ** (1 / len(faltan)) - 1 if faltan else float(rem.iloc[-1])
        origen = (f"hacen que los 12 meses a {fin.strftime('%b-%y')} den el {val:.1%} del Top 10 "
                  f"(próx. 12 meses)")
    else:
        defecto = float(rem.iloc[-1])
        origen = f"repiten el último mes del Top 10"
    anio_largo = hasta.year + 1
    if anio_largo in anual:
        defecto_largo, origen_largo = anual[anio_largo], f"la del Top 10 para {anio_largo}"
    elif anio_largo in anual_gral:
        defecto_largo, origen_largo = anual_gral[anio_largo], f"la del REM general para {anio_largo} (el Top 10 no la trae)"
    else:
        defecto_largo, origen_largo = (1 + defecto) ** 12 - 1, "la de los meses anteriores, anualizada"
    with st.expander(f"Inflación esperada para el CER: REM Top 10 hasta {ultimo.strftime('%b-%y')} + tus supuestos"):
        vals = _editor_rem("infl_manual", lugar, rem, meses_man, defecto, "Inflación (% mensual)",
                           "%.3f", 0.05, -5.0, 50.0, otras_claves=("infl_largo_val",))
        n = st.session_state.get("infl_manual_reset", 0)
        largo = st.number_input(f"Inflación de {anio_largo} en adelante (% anual)", min_value=-10.0,
                                max_value=500.0, step=0.5, format="%.2f",
                                value=float(st.session_state.get("infl_largo_val", round(defecto_largo * 100, 2))),
                                key=f"infl_largo_{lugar}_{n}")
        st.session_state["infl_largo_val"] = largo
        st.caption(f"REM Top 10 (mediana). Por defecto, los meses después de {ultimo.strftime('%b-%y')} "
                   f"{origen}; {anio_largo} en adelante usa {origen_largo}.")
    return fw.curva_inflacion(rem.iloc[:0], {m: v / 100 for m, v in vals.items()}, largo / 100)


def vista_tabla_letam(proy_hoy: float, en_margen: bool, base_ltm: pd.DataFrame, curva_rem=None):
    c1, c2 = st.columns([1, 3])
    opciones = [fecha_px] + [d for d in reversed(hist.index) if d != fecha_px]
    fecha_sel = c1.selectbox("Fecha", opciones, key="fecha_ltm",
                             format_func=lambda d: f"{d:%d-%m-%Y}" + (" (hoy)" if d == fecha_px else ""))
    px = precios_hoy if fecha_sel == fecha_px else hist.loc[fecha_sel]
    liq = fw.sumar_habiles(fecha_sel, plazo, feriados) if plazo else fecha_sel
    proy = proy_hoy if fecha_sel == fecha_px else fw.tamar_al(fecha_sel, tamar)
    bonos = fw.letam_a_fecha(base_ltm, fecha_sel, tamar, proy, feriados)
    c2.markdown(f"**Precios:** {fuente if fecha_sel == fecha_px else 'cierre histórico'} · "
                f"**Liquidación:** {liq:%d-%m-%Y} · **TAMAR proyectada:** {proy:.2%}"
                + ("" if fecha_sel == fecha_px else " (la publicada ese día)"))

    faltan = [t for t in bonos.ticker if pd.isna(px.get(t))
              and bonos.set_index("ticker").vencimiento[t] > liq
              and bonos.set_index("ticker").emision[t] <= fecha_sel]
    if fecha_sel == fecha_px and faltan:
        st.caption(f"⚠️ Sin precio para: {', '.join(faltan)}")

    m = fw.tabla_forward(px, bonos, liq, "TEA" if en_margen else tipo)
    if m.empty:
        st.info("No hay Letam con precio en esa fecha.")
        return
    if en_margen:
        m = fw.margen_tamar(m, proy)
    m.index.name = f"{fecha_sel:%d-%b}"
    if en_margen:
        st.caption("Margen sobre TAMAR = 12 × ((1 + TEA)^(1/12) − 1) − TAMAR proyectada. Diagonal: margen "
                   "de cada Letam. Fila i, columna j: margen de la forward entre el vencimiento de i y el de j.")
    else:
        st.caption("Diagonal: TIR (tasa directa) de cada Letam con la TAMAR proyectada. Fila i, columna j: "
                   "tasa forward implícita entre el vencimiento de i y el de j.")
    st.dataframe(estilo_matriz(m), width="stretch", height=36 * (len(m) + 1) + 3)

    with st.expander("Detalle por Letam"):
        r = fw.resumen(px, bonos, liq).merge(
            bonos[["ticker", "margen", "tamar_prom", "conocido"]], on="ticker")
        # Spread como en tu planilla: TIR.NO.PER (TEA, base 365) llevada a TNA de capitalización
        # mensual, menos la TAMAR proyectada: 12·((1+TIR)^(1/12) − 1) − TAMAR
        r["spread"] = ((1 + r.TEA) ** (1 / 12) - 1) * 12 - proy
        extrap = []
        if curva_rem is not None:
            z = fw.zdm_tabla(px, bonos, fecha_sel, tamar, curva_rem, feriados, plazo)
            if not z.empty:
                r = r.merge(z[["ticker", "zdm", "extrapolado"]], on="ticker", how="left")
                extrap = r.loc[r.extrapolado.fillna(False).astype(bool), "ticker"].tolist()
        if "zdm" not in r:
            r["zdm"] = np.nan
        r = r[["ticker", "vencimiento", "dias", "precio", "margen", "tamar_prom", "conocido", "vf",
               "TEM", "TNA", "TEA", "spread", "zdm"]]
        r.columns = ["Ticker", "Vencimiento", "Días", "Precio", "Margen", "TAMAR prom. ventana",
                     "% ventana publicada", "Pago final est.", "TEM", "TNA", "TEA", "Spread vs TAMAR",
                     "ZDM (REM)"]
        r["Ticker"] = [t + (" *" if t in extrap else "") for t in r["Ticker"]]
        st.dataframe(r.style.format({"Precio": "{:.3f}", "Margen": "{:.2%}", "TAMAR prom. ventana": "{:.2%}",
                                     "% ventana publicada": "{:.0%}", "Pago final est.": "{:.3f}",
                                     "TEM": "{:.2%}", "TNA": "{:.2%}", "TEA": "{:.2%}",
                                     "Spread vs TAMAR": "{:+.2%}", "ZDM (REM)": "{:+.2%}"}, na_rep=""),
                     width="stretch", hide_index=True)
        st.caption("ZDM (REM) = Z tal que precio = pago proyectado / Π (1 + (TAMAR esperada del mes + Z)/12)"
                   "^(días·12/365); el pago también se proyecta con esa curva. Con TAMAR constante coincide "
                   "con el Spread vs TAMAR."
                   + (f" * {', '.join(extrap)}: vencen después del último mes de la curva, se usa tu último "
                      "valor plano." if extrap else ""))
        st.caption("Pago final = 100 × (1 + TEM)^(meses 30/360 desde la emisión), con "
                   "TEM = [(1 + (TAMAR prom. + margen) × 32/365)^(365/32)]^(1/12) − 1. La TAMAR promedio "
                   "es la de la ventana [emisión − 10 hábiles, vencimiento − 10 hábiles]: lo publicado "
                   "sale de la hoja Tamar y lo que falta, de la TAMAR proyectada. "
                   "Spread vs TAMAR = 12 × ((1 + TEA)^(1/12) − 1) − TAMAR proyectada, con TEA = "
                   "TIR.NO.PER (base 365).")


def vista_historica_letam(proy_hoy: float, en_margen: bool, base_ltm: pd.DataFrame):
    vivas = base_ltm[base_ltm.vencimiento > hoy].ticker.tolist()
    if len(vivas) < 2:
        st.info("Hacen falta al menos dos Letam vivas.")
        return
    c1, c2, c3 = st.columns(3)
    a = c1.selectbox("Letam corta", vivas, index=0, key="a_ltm")
    resto = [t for t in vivas if t != a]
    b = c2.selectbox("Letam larga", resto, index=len(resto) - 1, key="b_ltm")
    ver_tir = c3.checkbox("Mostrar cada Letam", value=True, key="tir_ltm")

    proy_vivo = proy_hoy if live is not None else None
    s = fw.forward_historica_letam(hist_full, base_ltm, a, b, tamar, feriados, plazo,
                                   "TEA" if en_margen else tipo, proyectada_hoy=proy_vivo, hoy=hoy)
    if s.empty:
        st.info("No hay precios en común para ese par.")
        return
    if en_margen:  # cada día contra la TAMAR proyectada de ese día
        proys = pd.Series([proy_vivo if (proy_vivo is not None and d.date() == hoy)
                           else fw.tamar_al(d.date(), tamar) for d in s.index], index=s.index)
        s = s.apply(lambda col: fw.margen_tamar(col, proys))
    corto, largo = [c.replace("TIR ", "") for c in s.columns[:2]]
    nombre_fwd = f"Forward {corto} → {largo}"
    kpis(s["Forward"])
    s_graf = s.rename(columns={"Forward": nombre_fwd})[[nombre_fwd, f"TIR {corto}", f"TIR {largo}"]]
    grafico_serie(s_graf if ver_tir else s_graf[[nombre_fwd]],
                  "Margen sobre TAMAR" if en_margen else tipo)
    st.caption("Cada día se proyecta la TAMAR futura igual a la última publicada ese día "
               "(hoy, la TAMAR proyectada de arriba)"
               + (". En modo margen, las líneas de cada Letam son su margen sobre TAMAR." if en_margen else "."))
    st.download_button("Descargar serie (CSV)", s.to_csv().encode(),
                       f"forward_{corto}_{largo}.csv", "text/csv", key="dl_ltm")


# ---------------------------------------------------------------- hard dollar
def filtro_ley(clave: str) -> list[str]:
    ley = st.radio("Bonos", ["Globales (ley NY)", "Bonares (ley ARG)", "Todos"], horizontal=True,
                   key=f"ley_{clave}")
    if ley.startswith("Globales"):
        return hd[hd.ley == "NY"].ticker.tolist()
    if ley.startswith("Bonares"):
        return hd[hd.ley == "ARG"].ticker.tolist()
    return hd.ticker.tolist()


def vista_tabla_hd(clave: str, sufijo: str):
    sel = filtro_ley(clave)
    c1, c2 = st.columns([1, 3])
    opciones = [fecha_px] + [d for d in reversed(hist.index) if d != fecha_px]
    fecha_sel = c1.selectbox("Fecha", opciones, key=f"fecha_{clave}",
                             format_func=lambda d: f"{d:%d-%m-%Y}" + (" (hoy)" if d == fecha_px else ""))
    px = precios_hoy if fecha_sel == fecha_px else hist.loc[fecha_sel]
    liq = fw.sumar_habiles(fecha_sel, plazo, feriados) if plazo else fecha_sel
    c2.markdown(f"**Precios:** {fuente if fecha_sel == fecha_px else 'cierre histórico'} "
                f"(especie {sufijo}) · **Liquidación:** {liq:%d-%m-%Y}")

    met = fw.metricas_hd(px, flujos[flujos.ticker.isin(sel)], liq, sufijo)
    faltan = met[met.precio.isna()].ticker.tolist()
    if faltan:
        st.caption(f"⚠️ Sin precio para: {', '.join(t + sufijo for t in faltan)}")

    m = fw.tabla_forward_hd(met, tipo)
    m.index.name = f"{fecha_sel:%d-%b}"
    st.caption("Ordenada por duration. Diagonal: TIR de cada bono. Fila i, columna j: forward implícita "
               "entre la duration de i y la de j: ((1+TIR j)^Dj / (1+TIR i)^Di)^(1/(Dj−Di)) − 1, "
               "con duration de Macaulay. Vacío si las durations difieren menos de 3 meses.")
    st.dataframe(estilo_matriz(m), width="stretch", height=36 * (len(m) + 1) + 3)

    with st.expander("Detalle por bono"):
        r = met.sort_values("duration").assign(TIR=lambda d: tasa_fmt(d.TIR))
        st.dataframe(r.rename(columns={"TIR": f"TIR ({tipo})", "dur_mod": "dur. mod."})
                     .style.format({"precio": "{:.3f}", "residual": "{:.2f}", f"TIR ({tipo})": "{:.2%}",
                                    "duration": "{:.2f}", "dur. mod.": "{:.2f}"}),
                     width="stretch", hide_index=True)
        st.caption("Precio sucio cada 100 VN original. TIR efectiva anual (act/365) sobre los flujos "
                   "de la hoja 'Flujo HD'.")


def tasa_fmt(y):
    return fw.tasa_hd(y, tipo)


def grafico_serie(s: pd.DataFrame, ytitulo: str, pct: bool = True):
    fig = go.Figure()
    colores = ["#1f6feb", "#8b949e", "#d29922"]
    estilos = [dict(width=2.5), dict(width=1.2, dash="dot"), dict(width=1.2, dash="dash")]
    for i, c in enumerate(s.columns):
        fig.add_scatter(x=s.index, y=s[c], name=c, line=dict(color=colores[i % 3], **estilos[i % 3]))
    fig.update_layout(height=480, hovermode="x unified",
                      yaxis_tickformat=".2%" if pct else ".2f", yaxis_title=ytitulo,
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")


def kpis(f: pd.Series, pct: bool = True, unidad: str = ""):
    fmt = (lambda v: f"{v:.2%}") if pct else (lambda v: f"{v:.2f}{unidad}")
    k = st.columns(4)
    if len(f) > 1:
        dif = (f.iloc[-1] - f.iloc[-2]) * (1e4 if pct else 1)
        delta = f"{dif:+.0f} pb" if pct else f"{dif:+.2f}{unidad}"
    else:
        delta = None
    k[0].metric("Actual", fmt(f.iloc[-1]), delta)
    k[1].metric("Promedio", fmt(f.mean()))
    k[2].metric("Mínimo", fmt(f.min()), f"{f.idxmin():%d-%m-%y}", delta_color="off")
    k[3].metric("Máximo", fmt(f.max()), f"{f.idxmax():%d-%m-%y}", delta_color="off")


def vista_historica_hd(clave: str, sufijo: str):
    sel = filtro_ley(clave + "_h")
    vivos = [t for t in hd.ticker if t in sel and venc_hd[t] > hoy]
    c1, c2, c3 = st.columns(3)
    a = c1.selectbox("Bono 1", vivos, index=0, key=f"a_{clave}")
    resto = [t for t in vivos if t != a]
    b = c2.selectbox("Bono 2", resto, index=min(len(resto) - 1, 2), key=f"b_{clave}")
    ver_tir = c3.checkbox("Mostrar TIR de cada uno", value=True, key=f"tir_{clave}")

    with st.spinner("Calculando TIR día por día..."):
        s = serie_hd(a, b, sufijo, plazo, tipo, hist_full.index[-1],
                     tuple(hist_full.iloc[-1].reindex([a + sufijo, b + sufijo]).fillna(-1)))
    if s.empty or s["Forward"].dropna().empty:
        st.info("No hay precios en común para ese par, o sus durations son demasiado parecidas.")
        return
    s = s.dropna(subset=["Forward"])
    corto, largo = [c.replace("TIR ", "") for c in s.columns[:2]]
    kpis(s["Forward"])
    nombre_fwd = f"Forward {corto} → {largo}"
    s_graf = s.rename(columns={"Forward": nombre_fwd})
    # Primero la forward (línea azul llena); después las TIR (punteadas)
    s_graf = s_graf[[nombre_fwd, f"TIR {corto}", f"TIR {largo}"]]
    grafico_serie(s_graf if ver_tir else s_graf[[nombre_fwd]], tipo)
    st.download_button("Descargar serie (CSV)", s.to_csv().encode(),
                       f"forward_{corto}{sufijo}_{largo}{sufijo}.csv", "text/csv", key=f"dl_{clave}")


@st.cache_data(show_spinner=False)
def serie_hd(a, b, sufijo, plazo_, tipo_, ultima_fecha, ultimo_px):
    # ultima_fecha/ultimo_px solo sirven para invalidar el cache cuando cambian los precios de hoy
    return fw.forward_historica_hd(hist_full, flujos, a, b, sufijo, feriados, plazo_, tipo_)


def vista_canje():
    st.caption("Canje MEP/cable por bono: (precio D / precio C − 1) × 100. Positivo = el cable "
               "vale más que el MEP.")
    t1, t2 = st.tabs(["Hoy", "Histórico"])
    with t1:
        c = fw.canje(precios_hoy, hd.ticker.tolist())
        df = pd.DataFrame({"Ley": hd.set_index("ticker").ley, "Vencimiento": venc_hd,
                           "Precio D": [precios_hoy.get(t + "D") for t in hd.ticker],
                           "Precio C": [precios_hoy.get(t + "C") for t in hd.ticker],
                           "Canje %": c}).sort_values("Vencimiento")
        st.markdown(f"**Precios:** {fuente}")
        st.dataframe(df.style.format({"Precio D": "{:.3f}", "Precio C": "{:.3f}", "Canje %": "{:.2f}%"})
                     .background_gradient(subset=["Canje %"], cmap="RdYlGn_r"),
                     width="stretch")
    with t2:
        hc = fw.canje(hist_full, hd.ticker.tolist()).dropna(how="all")
        elegidos = st.multiselect("Bonos", hc.columns.tolist(),
                                  default=[t for t in ("GD30", "AL30") if t in hc.columns])
        if not elegidos:
            st.info("Elegí al menos un bono.")
            return
        if len(elegidos) == 1:
            kpis(hc[elegidos[0]].dropna(), pct=False, unidad="%")
        fig = go.Figure()
        for t in elegidos:
            fig.add_scatter(x=pd.to_datetime(hc.index), y=hc[t], name=t)
        fig.update_layout(height=460, hovermode="x unified", yaxis_title="Canje %",
                          yaxis_ticksuffix="%", margin=dict(l=10, r=10, t=30, b=10),
                          legend=dict(orientation="h", y=1.08))
        st.plotly_chart(fig, width="stretch")
        st.download_button("Descargar canje (CSV)", hc[elegidos].to_csv().encode(), "canje.csv",
                           "text/csv", key="dl_canje")


# ---------------------------------------------------------------- curvas ajustadas
AZUL, GRIS, NARANJA, VERDE = "#1f6feb", "#8b949e", "#d29922", "#2da44e"


def precios_de(fecha):
    return precios_hoy if fecha == fecha_px else hist.loc[fecha]


def puntos_curva(curva: str, fecha, sel_hd: list[str], eje: str = "Tasa directa",
                 con_duales: bool = False, curva_rem=None, curva_infl=None,
                 familias: tuple = ("Letam", "CER")) -> pd.DataFrame:
    px = precios_de(fecha)
    liq = fw.sumar_habiles(fecha, plazo, feriados) if plazo else fecha
    if curva == "Tasa fija":
        p = fw.puntos_cero_cupon(px, lecaps, liq)
    elif curva == "CER":
        base_c = pd.concat([lecer, duales_cer], ignore_index=True) if con_duales else lecer
        fijos = fw.cer_ya_fijo(base_c, fecha, cer, feriados)
        vivas = base_c[~base_c.ticker.isin(fijos)]
        p = fw.puntos_cero_cupon(px, fw.lecer_a_fecha(vivas, coef_cer(liq)), liq)
    elif curva == "TAMAR":
        # Hoy: la TAMAR proyectada de la solapa Letam (si se tocó); otra fecha: la publicada ese día
        proy = (st.session_state["tamar_proy"] / 100
                if fecha == fecha_px and "tamar_proy" in st.session_state else fw.tamar_al(fecha, tamar))
        base_t = pd.concat([letam, duales_tamar], ignore_index=True) if con_duales else letam
        p = fw.puntos_cero_cupon(px, fw.letam_a_fecha(base_t, fecha, tamar, proy, feriados), liq)
        if eje == "Margen sobre TAMAR":  # TIR (TEA) → margen, sin pasar por la unidad de la barra lateral
            p = p.dropna(subset=["TIR", "duration"]).copy()
            p["TIR"] = fw.margen_tamar(p["TIR"], proy)
            return p.sort_values("duration").reset_index(drop=True)
        if eje == "ZDM (REM)" and curva_rem is not None:
            z = fw.zdm_tabla(px, base_t, fecha, tamar, curva_rem, feriados, plazo)
            p = p.drop(columns="TIR").merge(z[["ticker", "zdm"]].rename(columns={"zdm": "TIR"}), on="ticker")
            p = p.dropna(subset=["TIR", "duration"])
            return p.sort_values("duration").reset_index(drop=True)
    elif curva == "Pesos (fija + TAMAR + CER)":
        # Lecaps + Letam con su TIR nominal: el pago de las Letam se proyecta con tu curva de TAMAR
        # (REM + tus meses); sin REM, con la TAMAR publicada ese día constante.
        partes = [fw.puntos_cero_cupon(px, lecaps, liq)]
        if "Letam" in familias:
            proy = curva_rem if curva_rem is not None else fw.tamar_al(fecha, tamar)
            partes.append(fw.puntos_cero_cupon(px, fw.letam_a_fecha(letam, fecha, tamar, proy, feriados), liq))
        if "CER" in familias and curva_infl is not None:
            # CER con su TIR nominal: CER proyectado al día de referencia del pago con tu inflación
            partes.append(fw.puntos_cero_cupon(px, fw.lecer_nominal(lecer, cer, curva_infl, feriados), liq))
        p = pd.concat(partes, ignore_index=True)
    else:
        p = fw.puntos_hd(px, flujos, liq, "D" if curva == "HD MEP" else "C", sel_hd)
    p = p.dropna(subset=["TIR", "duration"]).copy()
    p["TIR"] = fw.tasa_hd(p["TIR"], tipo)  # misma unidad que el resto de la app
    return p.sort_values("duration").reset_index(drop=True)


def plana_fuera_de_rango(fn, duraciones):
    """La curva ajustada fuera del rango de los bonos del ajuste sigue plana (no extrapola la forma)."""
    if fn is None or len(duraciones) == 0:
        return fn
    lo, hi = float(np.min(duraciones)), float(np.max(duraciones))
    return lambda x: fn(np.clip(np.asarray(x, dtype=float), lo, hi))


def fecha_anterior(objetivo):
    previas = [d for d in hist.index if d <= objetivo]
    return previas[-1] if previas else None


def vista_curvas():
    c1, c2 = st.columns([3, 1])
    curva = c1.radio("Curva", ["Tasa fija", "CER", "TAMAR", "Pesos (fija + TAMAR + CER)", "HD MEP", "HD Cable"],
                     horizontal=True, key="curva_tipo")
    modelo = c2.selectbox("Ajuste", ["Nelson-Siegel", "Logarítmica"], key="curva_modelo")
    sel_hd = filtro_ley("curva") if curva.startswith("HD") else []
    eje = st.radio("Eje vertical", ["Tasa directa", "Margen sobre TAMAR", "ZDM (REM)"], horizontal=True,
                   key="curva_tamar_eje") if curva == "TAMAR" else "Tasa directa"
    en_margen = eje != "Tasa directa"
    curva_rem = None
    if curva == "Pesos (fija + TAMAR + CER)" or eje == "ZDM (REM)":
        curva_rem = editor_tamar_esperada("curva")
        if curva_rem is None and eje == "ZDM (REM)":
            st.info("Para el ZDM hace falta el REM en el repo (relevamiento-expectativas-mercado-tablas-AAAA-MM.xlsx).")
            return
    curva_infl, familias = None, ()
    if curva == "Pesos (fija + TAMAR + CER)":
        familias = tuple(st.multiselect("Sumar a las Lecaps", ["Letam", "CER"], default=["Letam", "CER"],
                                        key="curva_pesos_familias"))
        if "CER" in familias:
            curva_infl = editor_inflacion("curva")
    solo_fija = curva == "Pesos (fija + TAMAR + CER)" and st.radio(
        "Ajustar la curva con", ["Solo tasa fija", "Todos los incluidos"], horizontal=True,
        key="curva_pesos_ajuste") == "Solo tasa fija"
    if curva == "Pesos (fija + TAMAR + CER)":
        st.caption("Todo en TIR nominal. Letam: pago proyectado con la TAMAR esperada (REM + tus meses). "
                   "CER: pago proyectado con la inflación esperada (REM + tus meses). "
                   + ("La curva se ajusta solo con Lecaps: el spread de cada Letam o CER dice si está rico o "
                      "barato contra la tasa fija, según tu visión de TAMAR e inflación." if solo_fija else
                      "La curva se ajusta con todos los incluidos."))
    con_duales = curva in ("CER", "TAMAR") and eje != "ZDM (REM)" and (not duales.empty) and st.checkbox(
        f"Incluir duales CER-TAMAR (pata {curva})", key="curva_duales")
    if con_duales:
        st.caption(f"ℹ️ Duales con ◆. Pagan el máximo entre CER y TAMAR: su tasa por la pata {curva} es un "
                   "piso. Si no querés que muevan la curva, sacalos del ajuste.")

    c1, c2, c3 = st.columns([1, 1, 2])
    opciones = [fecha_px] + [d for d in reversed(hist.index) if d != fecha_px]
    fecha = c1.selectbox("Fecha", opciones, key="curva_fecha",
                         format_func=lambda d: f"{d:%d-%m-%Y}" + (" (hoy)" if d == fecha_px else ""))
    comp = c2.selectbox("Comparar con", ["Sin comparar", "1 semana antes", "1 mes antes",
                                         "3 meses antes", "Otra fecha"], index=2, key="curva_comp")
    fecha_c = None
    if comp == "Otra fecha":
        fecha_c = c3.selectbox("Fecha de comparación", [d for d in reversed(hist.index) if d < fecha],
                               key="curva_fecha_c", format_func=lambda d: f"{d:%d-%m-%Y}")
    elif comp != "Sin comparar":
        dias = {"1 semana antes": 7, "1 mes antes": 30, "3 meses antes": 91}[comp]
        fecha_c = fecha_anterior(fecha - timedelta(days=dias))

    p = puntos_curva(curva, fecha, sel_hd, eje, con_duales, curva_rem, curva_infl, familias)
    anios_disp = sorted({v.year for v in p.vencimiento}) if len(p) else []
    sacar_anios = st.multiselect("Sacar vencimientos de (del ajuste, del gráfico y de la tabla)",
                                 anios_disp, key=f"curva_anios_{curva}")
    if sacar_anios:
        p = p[~p.vencimiento.map(lambda v: v.year).isin(sacar_anios)].reset_index(drop=True)
    if len(p) < 2:
        st.info("No hay suficientes bonos con precio para armar la curva en esa fecha.")
        return
    excluir = st.multiselect("Excluir del ajuste (se siguen mostrando)", p.ticker.tolist(),
                             key=f"curva_excl_{curva}_{int(con_duales)}")
    es_letam = p.ticker.isin(set(letam.ticker))
    es_cer = p.ticker.isin(set(lecer.ticker))
    usar = ~p.ticker.isin(excluir)
    if solo_fija:
        usar = usar & ~es_letam & ~es_cer
    fn, desc = fw.ajustar_curva(p.duration[usar], p.TIR[usar], modelo)
    fn = plana_fuera_de_rango(fn, p.duration[usar])
    extrap = p.loc[(p.duration > p.duration[usar].max() + 1e-9) | (p.duration < p.duration[usar].min() - 1e-9),
                   "ticker"].tolist() if fn is not None else []
    if fn is None:
        st.info(desc)
        return
    p["curva"] = fn(p.duration)
    p["spread"] = (p.TIR - p.curva) * 1e4

    pc, fn_c = None, None
    if fecha_c is not None:
        pc = puntos_curva(curva, fecha_c, sel_hd, eje, con_duales, curva_rem, curva_infl, familias)
        if sacar_anios:
            pc = pc[~pc.vencimiento.map(lambda v: v.year).isin(sacar_anios)]
        pc = pc[~pc.ticker.isin(excluir)]
        if len(pc) >= 2:
            usar_c = (~pc.ticker.isin(set(letam.ticker) | set(lecer.ticker)) if solo_fija
                      else pc.ticker.notna())
            fn_c, _ = fw.ajustar_curva(pc.duration[usar_c], pc.TIR[usar_c], modelo)
            fn_c = plana_fuera_de_rango(fn_c, pc.duration[usar_c])
            p = p.merge(pc[["ticker", "TIR"]].rename(columns={"TIR": "TIR_c"}), on="ticker", how="left")
            p["var"] = (p.TIR - p.TIR_c) * 1e4

    unidad = "s/TAMAR" if en_margen else f"{tipo}{' real' if curva == 'CER' else ''}"
    nom = {"Margen sobre TAMAR": "Margen", "ZDM (REM)": "ZDM"}.get(eje, "TIR")
    if curva == "TAMAR":
        st.caption("Letam: TIR con el pago final estimado con la TAMAR proyectada (hoy, la de la solapa "
                   "Letam; en otras fechas, la publicada ese día). Con menos de 6 especies el ajuste "
                   "pasa a logarítmico.")
    if eje == "Margen sobre TAMAR":
        st.caption("Margen sobre TAMAR = 12 × ((1 + TEA)^(1/12) − 1) − TAMAR proyectada.")
    elif eje == "ZDM (REM)":
        st.caption("ZDM = spread sobre la TAMAR esperada mes a mes (REM + tus meses). Letam que vencen "
                   "después del último mes de la curva usan tu último valor plano.")
    st.caption(f"{desc}. Ajuste sobre {nom} ({unidad}) contra duration en años. Spread = {nom} − curva: "
               "positivo = el bono rinde más que la curva (**barato**); negativo = **rico**.")
    if extrap:
        st.caption(f"⚠️ {', '.join(extrap)}: fuera del rango de los bonos del ajuste; la curva se extiende "
                   "plana, así que su spread depende de ese supuesto.")

    # ---- gráfico
    xs = np.linspace(max(p.duration.min() * 0.9, 1e-3), p.duration.max() * 1.03, 200)
    fig = go.Figure()
    if fn_c is not None:
        fig.add_scatter(x=xs, y=fn_c(xs), mode="lines", name=f"Curva {fecha_c:%d-%m-%y}",
                        line=dict(color=GRIS, width=2, dash="dash"), hoverinfo="skip")
        fig.add_scatter(x=pc.duration, y=pc.TIR, mode="markers", name=f"Bonos {fecha_c:%d-%m-%y}",
                        marker=dict(color=GRIS, size=8, symbol="circle-open"),
                        customdata=pc[["ticker"]],
                        hovertemplate="%{customdata[0]}<br>Duration %{x:.2f}<br>" + nom
                                      + " %{y:.2%}<extra></extra>")
    fig.add_scatter(x=xs, y=fn(xs), mode="lines", name=f"Curva {fecha:%d-%m-%y}",
                    line=dict(color=AZUL, width=2), hoverinfo="skip")
    dual = p.ticker.isin(es_dual)
    pesos = curva == "Pesos (fija + TAMAR + CER)"
    otros = pesos & (es_letam | es_cer)
    grupos = [(usar & ~dual & ~otros, "Lecaps" if pesos else f"Bonos {fecha:%d-%m-%y}", "circle", AZUL),
              (usar & dual, "Duales CER-TAMAR", "diamond", AZUL),
              (es_letam & pesos, "Letam (TAMAR esperada)" + (" · fuera del ajuste" if solo_fija else ""),
               "square", NARANJA),
              (es_cer & pesos, "CER (inflación esperada)" + (" · fuera del ajuste" if solo_fija else ""),
               "triangle-up", VERDE),
              (~usar & ~otros, "Excluidos del ajuste", "x", AZUL)]
    for incl, nombre, simbolo, color in grupos:
        q = p[incl]
        if q.empty:
            continue
        fig.add_scatter(x=q.duration, y=q.TIR, mode="markers+text", name=nombre, text=q.ticker,
                        textposition="top center", textfont=dict(size=11),
                        marker=dict(color=color, size=9, symbol=simbolo,
                                    line=dict(color="white", width=1)),
                        customdata=np.column_stack([q.ticker, q.spread]),
                        hovertemplate="%{customdata[0]}<br>Duration %{x:.2f}<br>" + nom
                                      + " %{y:.2%}<br>Spread %{customdata[1]:+.0f} pb<extra></extra>")
    fig.update_layout(height=520, xaxis_title="Duration (años)",
                      yaxis_title="Margen sobre TAMAR" if en_margen else unidad,
                      yaxis_tickformat=".1%", hovermode="closest",
                      margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")

    # ---- tabla
    cols = {"ticker": "Ticker", "vencimiento": "Vencimiento", "duration": "Duration",
            "precio": "Precio", "TIR": f"{nom} ({unidad})", "curva": f"{nom} curva",
            "spread": "Spread (pb)"}
    if "var" in p:
        cols["var"] = f"Δ {nom} vs {fecha_c:%d-%m} (pb)"
    t = p[list(cols)].rename(columns=cols)
    lim = max(float(p.spread.abs().max()), 1.0)
    fmt = {"Duration": "{:.2f}", "Precio": "{:.3f}", f"{nom} ({unidad})": "{:.2%}",
           f"{nom} curva": "{:.2%}", "Spread (pb)": "{:+.0f}"}
    if "var" in p:
        fmt[cols["var"]] = "{:+.0f}"
    st.dataframe(t.style.format(fmt, na_rep="")
                 .background_gradient(subset=["Spread (pb)"], cmap="RdYlGn", vmin=-lim, vmax=lim),
                 width="stretch", hide_index=True)
    st.download_button("Descargar tabla (CSV)", t.to_csv(index=False).encode(),
                       f"curva_{curva.replace(' ', '_')}_{fecha:%Y%m%d}.csv", "text/csv",
                       key="dl_curva")


# ---------------------------------------------------------------- opción TAMAR de los duales
@st.cache_data(show_spinner=False)
def serie_opcion(modelo_, excluir_, plazo_, firma_precios):
    # firma_precios: invalida el cache cuando cambian el histórico o los precios de hoy
    return fw.opcion_duales_historica(hist_full, lecer, duales, cer, feriados, plazo_, modelo_,
                                      list(excluir_))


def vista_opcion_duales():
    if duales.empty:
        st.info("No hay duales en la hoja 'Duales CER-TAMAR'.")
        return
    st.markdown(
        "Un dual paga el máximo entre su pata CER y su pata TAMAR, o sea: **dual = bono CER + opción "
        "de pasarse a TAMAR**. Sin modelo de opciones, el valor implícito de esa opción es "
        "**precio del dual − valor de su pata CER**, con la pata CER descontada a la TIR real que da "
        "la curva CER (solo CER puros) para ese plazo.")
    c1, c2, c3 = st.columns([1, 1, 2])
    opciones = [fecha_px] + [d for d in reversed(hist.index) if d != fecha_px]
    fecha_sel = c1.selectbox("Fecha", opciones, key="opc_fecha",
                             format_func=lambda d: f"{d:%d-%m-%Y}" + (" (hoy)" if d == fecha_px else ""))
    modelo = c2.selectbox("Ajuste de la curva CER", ["Nelson-Siegel", "Logarítmica"], key="opc_modelo")
    excluir = c3.multiselect("Excluir CER del ajuste", lecer.ticker.tolist(), key="opc_excl")

    t1, t2 = st.tabs(["Hoy", "Histórico"])
    with t1:
        px = precios_de(fecha_sel)
        t, desc = fw.opcion_duales(px, fecha_sel, lecer, duales, cer, feriados, plazo, modelo, excluir)
        if t.empty:
            st.info(f"No hay duales con precio en esa fecha. {desc}")
        else:
            st.caption(desc + ".")
            tabla = t.assign(extrapolado=t.extrapolado.map({True: "sí", False: ""}))
            tabla.columns = ["Dual", "Vencimiento", "Plazo (años)", "Precio", "Pago CER hoy",
                             "TIR real curva", "Valor pata CER", "Opción ($ c/100 VN)",
                             "Opción (% precio)", "TIR real del dual", "TIR que resigna (pb)",
                             "Curva extrapolada"]
            st.dataframe(tabla.style.format({
                "Plazo (años)": "{:.2f}", "Precio": "{:.2f}", "Pago CER hoy": "{:.2f}",
                "TIR real curva": "{:.2%}", "Valor pata CER": "{:.2f}", "Opción ($ c/100 VN)": "{:.2f}",
                "Opción (% precio)": "{:.1%}", "TIR real del dual": "{:.2%}",
                "TIR que resigna (pb)": "{:.0f}"}),
                width="stretch", hide_index=True)
            st.caption("TIR que resigna = TIR real de la curva − TIR real del dual por su pata CER: lo que "
                       "el mercado cede en rendimiento real a cambio de la opción. 'Curva extrapolada': el "
                       "dual vence después del CER puro más largo, así que su valor depende de suponer la "
                       "curva plana; tomalo con más cuidado.")
    with t2:
        firma = (str(hist_full.index[-1]), float(hist_full.reindex(columns=duales.ticker).iloc[-1].fillna(0).sum()),
                 len(hist_full))
        with st.spinner("Recalculando la curva CER de cada día..."):
            h = serie_opcion(modelo, tuple(excluir), plazo, firma)
        if h.empty:
            st.info("No hay histórico de precios de los duales.")
            return
        c1, c2 = st.columns([2, 1])
        elegidos = c1.multiselect("Duales", duales.ticker.tolist(), default=duales.ticker.tolist(),
                                  key="opc_duales")
        medida = c2.radio("Medida", ["% del precio", "$ cada 100 VN", "TIR que resigna (pb)"],
                          horizontal=True, key="opc_medida")
        col = {"% del precio": "opcion_pct", "$ cada 100 VN": "opcion",
               "TIR que resigna (pb)": "resigna_pb"}[medida]
        if not elegidos:
            st.info("Elegí al menos un dual.")
            return
        p = h[h.ticker.isin(elegidos)].pivot(index="fecha", columns="ticker", values=col)
        if len(elegidos) == 1:
            kpis(p[elegidos[0]].dropna(), pct=(col == "opcion_pct"),
                 unidad="" if col == "opcion" else " pb")
        fig = go.Figure()
        for tk in elegidos:
            if tk in p:
                fig.add_scatter(x=p.index, y=p[tk], name=tk, mode="lines", line=dict(width=2))
        fig.update_layout(height=460, hovermode="x unified", yaxis_title=medida,
                          yaxis_tickformat=".1%" if col == "opcion_pct" else ".2f",
                          margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=1.08))
        st.plotly_chart(fig, width="stretch")
        st.caption("Cada día se ajusta la curva CER con los CER puros de ese día y se valúa la pata CER de "
                   "cada dual. Los duales que vencen después del CER puro más largo usan la curva plana "
                   "desde ese punto.")
        st.download_button("Descargar serie (CSV)",
                           h.pivot(index="fecha", columns="ticker", values=col).to_csv().encode(),
                           "opcion_duales.csv", "text/csv", key="dl_opc")


# ---------------------------------------------------------------- monitor
def tasas_monitor(vf, precio, dias):
    """Convenciones de la planilla: TNA lineal, TIR compuesta (365) y TEM = (1+TIR)^(1/12) − 1."""
    f = np.asarray(vf, dtype=float) / np.asarray(precio, dtype=float)
    d = np.asarray(dias, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        tna_lineal = (f - 1) * 365 / d
        tir = f ** (365 / d) - 1
        tem = (1 + tir) ** (1 / 12) - 1
    return tna_lineal, tir, tem


def tabla_monitor(nombre: str, bonos: pd.DataFrame, liq, columnas: dict, calcular,
                  azules: set | None = None, violetas: set | None = None):
    """Tabla con el precio editable: al cambiarlo se recalculan las tasas de esa fila.
    bonos: ticker, vencimiento, vf. calcular(df) agrega las columnas de tasas."""
    clave = f"mon_px_{nombre}"
    manual = st.session_state.setdefault(clave, {})
    df = bonos[bonos.vencimiento > liq][["ticker", "vencimiento", "vf"]].copy()
    df["mercado"] = df.ticker.map(precios_hoy)
    df = df.dropna(subset=["mercado"]) if not manual else df[df.mercado.notna() | df.ticker.isin(manual)]
    if df.empty:
        st.info(f"No hay {nombre} con precio.")
        return
    df["precio"] = [manual.get(t, m) for t, m in zip(df.ticker, df.mercado)]
    df["dias"] = [(v - liq).days for v in df.vencimiento]
    df["var"] = df.precio / df.ticker.map(precios_ayer) - 1
    df = calcular(df)
    vista = df[["ticker", "precio", "var"] + list(columnas)].rename(columns={
        "ticker": "Ticker", "precio": "Precio ✏️", "var": "Var. %",
        **{k: v for k, v in columnas.items()}})
    vista["Ticker"] = [t + (" ✏️" if t in manual else "") for t in vista["Ticker"]]
    cfg = {"Precio ✏️": st.column_config.NumberColumn(format="%.4f", min_value=0.0, step=0.0001),
           "Var. %": st.column_config.NumberColumn(format="%+.2f%%")}
    cfg.update({v: st.column_config.NumberColumn(format="%.2f%%") for v in columnas.values()})
    vista_pct = vista.copy()
    for v in ["Var. %", *columnas.values()]:
        vista_pct[v] = vista_pct[v] * 100
    n = st.session_state.get(f"{clave}_n", 0)
    def color_var(v):
        if pd.isna(v) or abs(v) < 0.005:
            return ""
        return "color: #16a34a" if v > 0 else "color: #dc2626"
    azules, violetas = azules or set(), violetas or set()
    def color_fila(fila):  # duales en azul, CER ya fijos en violeta (menos la variación: verde/rojo)
        t = fila["Ticker"].replace(" ✏️", "")
        color = "color: #2563eb" if t in azules else "color: #9333ea" if t in violetas else ""
        return [color if c not in ("Var. %", "Precio ✏️") else "" for c in fila.index]
    estilo = (vista_pct.style.apply(color_fila, axis=1)
              .map(color_var, subset=["Var. %"]).set_uuid(clave))
    ed = st.data_editor(estilo, key=f"{clave}_ed_{n}", hide_index=True, width="stretch",
                        disabled=[c for c in vista_pct.columns if c != "Precio ✏️"], column_config=cfg)
    cambios = False
    for t, p_ed, p_mer in zip(df.ticker, ed["Precio ✏️"], df.mercado):
        if pd.notna(p_ed) and abs(p_ed - manual.get(t, p_mer)) > 1e-12:
            if pd.notna(p_mer) and abs(p_ed - p_mer) < 1e-12:
                manual.pop(t, None)
            else:
                manual[t] = float(p_ed)
            cambios = True
    if cambios:
        st.session_state[clave] = manual
        st.session_state[f"{clave}_n"] = n + 1
        st.rerun()
    if manual and st.button(f"↩️ Volver a precios de mercado ({', '.join(manual)})", key=f"{clave}_reset"):
        st.session_state[clave] = {}
        st.session_state[f"{clave}_n"] = n + 1
        st.rerun()


def cierre_anterior():
    """Último cierre de cada bono anterior a la fecha de los precios (para la variación diaria)."""
    previo = hist[hist.index < fecha_px]
    if previo.empty:
        return pd.Series(dtype=float), None
    return previo.ffill().iloc[-1], previo.index[-1]


precios_ayer, fecha_ayer = cierre_anterior()


def vista_monitor():
    liq = fw.sumar_habiles(fecha_px, plazo, feriados) if plazo else fecha_px
    tamar_hoy = float(tamar.iloc[-1])
    ayer = f" · **Var. %** contra el cierre del {fecha_ayer:%d-%m-%Y}" if fecha_ayer else ""
    st.caption(f"**Precios:** {fuente} ({fecha_px:%d-%m-%Y}) · **Liquidación:** {liq:%d-%m-%Y}{ayer} · "
               "Precio cada 100 VN; tocá un precio para recalcular esa fila.")

    st.subheader("Tasa fija")
    def calc_lecaps(df):
        df["tna"], df["tir"], df["tem"] = tasas_monitor(df.vf, df.precio, df.dias)
        return df
    # CER (y duales) que ya conocen el CER del vencimiento: pago nominal fijo → van con las Lecaps
    base_cer_todos = pd.concat([lecer, duales_cer[duales_cer.emision <= fecha_px]], ignore_index=True)
    cer_fijos = fw.cer_fijos_como_lecap(base_cer_todos, fecha_px, cer, feriados)
    base_fija = (pd.concat([lecaps, cer_fijos], ignore_index=True)
                 .sort_values("vencimiento", kind="stable"))
    tabla_monitor("lecaps", base_fija, liq, {"tna": "TNA", "tir": "TIR", "tem": "TEM"}, calc_lecaps,
                  violetas=set(cer_fijos.ticker))
    st.caption("TNA = (pago / precio − 1) × 365 / días · TIR = (pago / precio)^(365/días) − 1 · "
               "TEM = (1 + TIR)^(1/12) − 1"
               + (" · :violet[**En violeta: CER con el CER del vencimiento ya publicado**] "
                  "(pago nominal conocido, ahora son tasa fija)" if len(cer_fijos) else ""))

    st.subheader("TAMAR")
    c1, c2 = st.columns([1, 3])
    tamar_ref = c1.number_input("TAMAR para el spread (TNA %)", min_value=0.0, max_value=200.0,
                                value=round(tamar_hoy * 100, 4), step=0.25, format="%.4f",
                                key="mon_tamar") / 100
    c2.markdown(f"Última TAMAR publicada: **{tamar_hoy:.4%}** ({tamar.index[-1]:%d-%m-%Y}). El pago de "
                "cada Letam se proyecta con esa TAMAR constante para lo que falta publicar.")
    dua_t = duales_tamar[duales_tamar.emision <= fecha_px]
    base_ltm = (fw.letam_a_fecha(pd.concat([letam, dua_t], ignore_index=True), fecha_px, tamar,
                                 tamar_ref, feriados).sort_values("vencimiento", kind="stable"))
    def calc_letam(df):
        _, tir, tem = tasas_monitor(df.vf, df.precio, df.dias)
        df["tna"], df["tem"] = tem * 12, tem
        df["spread"] = df.tna - tamar_ref
        return df
    tabla_monitor("letam", base_ltm, liq, {"tna": "TNA", "spread": "Spread", "tem": "TEM"}, calc_letam,
                  azules=set(dua_t.ticker))
    st.caption("TEM = (1 + TIR)^(1/12) − 1 · TNA = 12 × TEM · Spread = TNA − TAMAR · "
               ":blue[**En azul: duales**], valuados por su pata TAMAR (TAMAR + margen).")

    st.subheader("CER")
    _, cer_ref = fw.cer_referencia(liq, cer, feriados)
    dua_c = duales_cer[duales_cer.emision <= fecha_px]
    base_cer = (fw.lecer_a_fecha(pd.concat([lecer, dua_c], ignore_index=True), cer_ref)
                .sort_values("vencimiento", kind="stable"))
    base_cer = base_cer[~base_cer.ticker.isin(cer_fijos.ticker)]
    def calc_cer(df):
        df["tea"], df["tir"], _ = tasas_monitor(df.vf, df.precio, df.dias)
        return df
    tabla_monitor("cer", base_cer, liq, {"tea": "TEA real", "tir": "TIR real"}, calc_cer,
                  azules=set(dua_c.ticker))
    st.caption(f"Pago con el CER de referencia ({cer_ref:,.4f}). TEA real = (pago / precio − 1) × 365 / "
               "días (lineal, como en tu planilla) · TIR real = (pago / precio)^(365/días) − 1 · "
               ":blue[**En azul: duales**], valuados por su pata CER (CER + tasa).")


# ---------------------------------------------------------------- break-evens (réplica de app_BE)
BE_COLORES = {"be": {"claro": "#2a78d6", "oscuro": "#3987e5"},
              "comp": {"claro": "#eb6834", "oscuro": "#d95926"}}
BE_SUPERFICIE = {"claro": "#ffffff", "oscuro": "#0e1117"}
BE_CSS = """
<style>
.kpi, .kpi * {font-family: system-ui, -apple-system, "Segoe UI", sans-serif;}
.kpi {border: 1px solid rgba(128,128,128,.28); border-radius: 12px; padding: 12px 16px;}
.kpi .lbl {font-size: .78rem; opacity: .72;}
.kpi .val {font-size: 1.35rem; font-weight: 600; line-height: 1.25; margin-top: 2px;}
.kpi .sub {font-size: .78rem; opacity: .65; margin-top: 2px;}
.kpi.hero {padding: 18px 24px; border-left: 6px solid var(--kpi-accent, #2a78d6);}
.kpi.hero .lbl {font-size: .95rem;}
.kpi.hero .val {font-size: 3.6rem; font-weight: 700; line-height: 1.1; letter-spacing: -.01em;}
.kpi.hero .sub {font-size: .9rem; margin-top: 6px;}
</style>
"""


def _be_modo():
    try:
        return "oscuro" if st.context.theme.type == "dark" else "claro"
    except Exception:
        return "claro"


def _be_color(nombre):
    return BE_COLORES[nombre][_be_modo()]


def _be_pct(x, d=2, signo=False):
    if x is None or pd.isna(x):
        return "—"
    return f"{x * 100:{'+' if signo else ''}.{d}f}%"


def _be_kpi(label, valor, sub="", hero=False):
    cls = "kpi hero" if hero else "kpi"
    accent = f' style="--kpi-accent:{_be_color("be")}"' if hero else ""
    sub_html = f'<div class="sub">{sub}</div>' if sub else ""
    st.markdown(f'<div class="{cls}"{accent}><div class="lbl">{label}</div>'
                f'<div class="val">{valor}</div>{sub_html}</div>', unsafe_allow_html=True)


def _be_fig(titulo, y_dec=1, leyenda=True, alto=420):
    grilla = "rgba(128,128,128,.18)"
    fig = go.Figure()
    fig.update_layout(title=dict(text=f"<b>{titulo}</b>", x=0, xanchor="left", font=dict(size=16)),
                      height=alto, hovermode="x unified", showlegend=leyenda,
                      margin=dict(l=10, r=70, t=70, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    fig.update_xaxes(title=None, showgrid=False, showline=True, linecolor=grilla, tickformat="%d/%m/%y")
    fig.update_yaxes(title=None, ticksuffix="%", tickformat=f".{y_dec}f", gridcolor=grilla,
                     gridwidth=1, zeroline=False)
    return fig


def _be_linea(fig, x, y, nombre, clave_color, etiqueta_final=False, eje_derecho=False):
    d = pd.DataFrame({"x": list(x), "y": list(y)}).dropna()
    if d.empty:
        return
    c = _be_color(clave_color)
    fig.add_trace(go.Scatter(x=d["x"], y=d["y"], mode="lines", name=nombre, line=dict(color=c, width=2),
                             yaxis="y2" if eje_derecho else "y",
                             hovertemplate=f"{nombre}: %{{y:.2f}}%<extra></extra>"))
    if etiqueta_final:
        fig.add_trace(go.Scatter(x=[d["x"].iloc[-1]], y=[d["y"].iloc[-1]], mode="markers+text",
                                 text=[f"{d['y'].iloc[-1]:.2f}%"], textposition="middle right",
                                 cliponaxis=False, showlegend=False, hoverinfo="skip",
                                 marker=dict(size=9, color=c,
                                             line=dict(width=2, color=BE_SUPERFICIE[_be_modo()]))))


def _be_px(ticker):
    """Precio de hoy (1816 en vivo / editado / último cierre), base 100."""
    v = precios_hoy.get(ticker) if ticker in precios_hoy.index else np.nan
    return be.normalizar_precio(v)


def _be_rango(clave):
    fmin, fmax = hist_full.index.min(), hist_full.index.max()
    r = st.date_input("Período a graficar", value=(fmin, fmax), min_value=fmin, max_value=fmax,
                      key=f"be_rango_{clave}", format="DD/MM/YYYY")
    return r if isinstance(r, (tuple, list)) and len(r) == 2 else (fmin, fmax)


def _be_precio(ticker, clave):
    d = _be_px(ticker)
    d = 100.0 if pd.isna(d) else float(d)
    return st.number_input(f"Precio {ticker}", value=d, step=0.10, format="%.2f",
                           key=f"be_{clave}_{ticker}_{d:.4f}")


def vista_be_cer():
    pares = [p for p in be.pares_cer(be_lec, be_cer) if p["vencimiento"] > fecha_px]  # solo vivos
    if not pares:
        st.error("No se encontraron pares de Lecap y LECER con el mismo vencimiento.")
        return
    fecha_sim = fecha_px
    st.caption(f"Lecap (tasa fija) vs LECER (CER) · Al {fecha_sim:%d/%m/%Y} · T+{plazo} · "
               f"Precios: {fuente} · Último CER cargado: {be_indice['Fecha'].max():%d/%m/%Y}")

    # ---- Resumen de mercado ----
    filas, excluidos = [], []
    for p in pares:
        t_lec, t_cer = p["ticker_lec"], p["ticker_cer"]
        venc = p["vencimiento"].strftime("%d/%m/%Y")
        px_l, px_c = _be_px(t_lec), _be_px(t_cer)
        if pd.isna(px_l) or pd.isna(px_c):
            faltan = [t for t, px in ((t_lec, px_l), (t_cer, px_c)) if pd.isna(px)]
            excluidos.append({"Tasa Fija": t_lec, "CER": t_cer, "Vencimiento": venc,
                              "Motivo": "Sin precio para " + ", ".join(faltan)})
            continue
        r = be.calcular_be_cer(t_lec, t_cer, px_l, px_c, fecha_sim, be_lec, be_cer, be_indice, feriados,
                               plazo_t=plazo, modo_historico=False)
        if not r:
            excluidos.append({"Tasa Fija": t_lec, "CER": t_cer, "Vencimiento": venc,
                              "Motivo": "No se pudo calcular: ya venció, precio inválido o faltan datos de CER"})
            continue
        filas.append({"Vencimiento": venc, "Tasa Fija": t_lec, "CER": t_cer,
                      "TEM BE (%)": r["tem_be"] * 100, "TEA BE (%)": r["tea_be"] * 100,
                      "N meses": r["n_meses"]})
    st.subheader("Resumen de mercado")
    st.caption("Break-even por vencimiento. Si el CER del vencimiento ya está publicado no hay inflación "
               "que implicar (se indica 'CER conocido').")
    if filas:
        st.dataframe(pd.DataFrame(filas).style.format(
            {"TEM BE (%)": "{:.2f}%", "TEA BE (%)": "{:.2f}%", "N meses": "{:.2f}"}, na_rep="CER conocido"),
            hide_index=True)
    else:
        st.warning("No se pudo calcular ningún par (¿faltan precios o ya vencieron?).")
    if excluidos:
        with st.expander(f"Pares sin calcular ({len(excluidos)})"):
            st.dataframe(pd.DataFrame(excluidos), hide_index=True)
    st.markdown("---")

    # ---- Par a analizar ----
    labels = [p["label"] for p in pares]
    c1, c2, c3 = st.columns([2, 1, 1])
    con_px = [i for i, p in enumerate(pares) if pd.notna(_be_px(p["ticker_lec"])) and pd.notna(_be_px(p["ticker_cer"]))]
    par_label = c1.selectbox("Par (Lecap vs LECER)", labels, index=con_px[0] if con_px else 0, key="be_par_cer")
    par = next(p for p in pares if p["label"] == par_label)
    lec_ticker, cer_ticker = par["ticker_lec"], par["ticker_cer"]
    with c2:
        p_lec = _be_precio(lec_ticker, "cer")
    with c3:
        p_cer = _be_precio(cer_ticker, "cer")

    res = be.calcular_be_cer(lec_ticker, cer_ticker, p_lec, p_cer, fecha_sim, be_lec, be_cer, be_indice,
                             feriados, plazo_t=plazo, modo_historico=False)
    st.subheader(f"Detalle: {lec_ticker} vs {cer_ticker}")
    st.caption(f"Vencimiento {par['vencimiento']:%d/%m/%Y}")
    if res is None:
        st.warning("No se pudo calcular el par: revisá precios, que no haya vencido, y que el CER cargado "
                   "cubra hasta el último dato conocido.")
    elif res["cer_conocido"]:
        c = st.columns([2, 1, 1])
        with c[0]:
            _be_kpi(f"TIR {cer_ticker} (CER ya conocido)", _be_pct(res["tir_cer_fija"]),
                    sub=f"El CER de referencia al vencimiento ({res['f_ref_vto']:%d/%m/%Y}) ya está publicado: "
                        "la LECER opera como tasa fija y se comparan las TIR", hero=True)
        with c[1]:
            _be_kpi(f"TEA fija {lec_ticker}", _be_pct(res["tir_lec"]))
        with c[2]:
            _be_kpi("TIR CER − TIR fija", f"{(res['tir_cer_fija'] - res['tir_lec']) * 100:+.2f} pp")
    else:
        c = st.columns([2, 1, 1, 1])
        with c[0]:
            _be_kpi("Inflación mensual implícita (TEM BE)", _be_pct(res["tem_be"]),
                    sub=f"TEA BE {_be_pct(res['tea_be'])} · tramo desconocido de {res['n_meses']:.2f} meses",
                    hero=True)
        with c[1]:
            _be_kpi(f"TEA fija {lec_ticker}", _be_pct(res["tir_lec"]))
        with c[2]:
            _be_kpi(f"Tasa real CER {cer_ticker}", _be_pct(res["tir_real_cer"]))
        with c[3]:
            _be_kpi(f"Pesos target {cer_ticker}", f"${res['pesos_req_cer']:.2f}")
        st.caption(f"Tramo desconocido: desde {res['f_cer_ult']:%d/%m/%Y} hasta {res['f_ref_vto']:%d/%m/%Y}. "
                   f"Inflación acumulada implícita en ese tramo: {res['infla_desconocida'] * 100:.2f}%.")
        if res["n_meses"] < 1.0:
            st.warning("El tramo desconocido es menor a 1 mes: la TEM BE se calcula elevando a 1/N con N chico, "
                       "por lo que pequeñas diferencias de precio la mueven mucho. Mirá la inflación acumulada "
                       "implícita del tramo como referencia más estable.")

    # ---- Serie histórica ----
    st.markdown("---")
    st.subheader("Evolución histórica")
    f_desde, f_hasta = _be_rango("cer")
    serie = hist_full.loc[f_desde:f_hasta].reindex(columns=[lec_ticker, cer_ticker]).dropna()
    historico = []
    for f_o, row in serie.iterrows():
        r = be.calcular_be_cer(lec_ticker, cer_ticker, row[lec_ticker], row[cer_ticker], f_o, be_lec, be_cer,
                               be_indice, feriados, plazo_t=plazo, modo_historico=True)
        if r:
            t_sub = tamar.loc[:f_o]
            r["tamar"] = float(t_sub.iloc[-1]) * 100 if len(t_sub) else np.nan
            historico.append(r)
    dh = pd.DataFrame(historico)
    if dh.empty or not dh["tem_be"].notna().any():
        st.warning("No hay datos con inflación break-even para el rango seleccionado "
                   "(o el CER de todo el período ya era conocido al vencimiento).")
        return
    dh["tem_be_pct"], dh["tea_be_pct"] = dh["tem_be"] * 100, dh["tea_be"] * 100
    dh["tir_real_cer_pct"] = dh["tir_real_cer"] * 100
    st.caption("Los días en que el CER del vencimiento ya era conocido no se grafican (no hay break-even).")
    t1, t2, t3 = st.tabs(["Inflación mensual (TEM)", "TEA BE vs tasa real CER", "TEA BE vs TAMAR"])
    with t1:
        fig = _be_fig(f"Inflación mensual implícita (TEM BE): {lec_ticker} vs {cer_ticker}", y_dec=2,
                      leyenda=False)
        _be_linea(fig, dh["fecha_op"], dh["tem_be_pct"], "TEM BE", "be", etiqueta_final=True)
        st.plotly_chart(fig, width="stretch")
    with t2:
        fig = _be_fig(f"Inflación anualizada implícita (TEA BE) vs tasa real CER ({cer_ticker})")
        _be_linea(fig, dh["fecha_op"], dh["tea_be_pct"], "TEA BE", "be")
        _be_linea(fig, dh["fecha_op"], dh["tir_real_cer_pct"], f"Tasa real CER ({cer_ticker})", "comp",
                  eje_derecho=True)
        fig.update_layout(
            margin=dict(l=10, r=10, t=70, b=10),
            yaxis=dict(title=dict(text="TEA BE", font=dict(size=12)), automargin=True,
                       showline=True, linewidth=2, linecolor=_be_color("be")),
            yaxis2=dict(title=dict(text="Tasa real CER", font=dict(size=12)), automargin=True,
                        overlaying="y", side="right", showgrid=False, zeroline=False,
                        ticksuffix="%", tickformat=".1f", showline=True, linewidth=2,
                        linecolor=_be_color("comp")))
        st.plotly_chart(fig, width="stretch")
    with t3:
        fig = _be_fig("Inflación anualizada implícita (TEA BE) vs TAMAR")
        _be_linea(fig, dh["fecha_op"], dh["tea_be_pct"], "TEA BE", "be", etiqueta_final=True)
        _be_linea(fig, dh["fecha_op"], dh["tamar"], "TAMAR", "comp")
        st.plotly_chart(fig, width="stretch")


def vista_be_tamar():
    c1, c2 = st.columns(2)
    vivas = lambda d: d[d["Vencimiento"].dt.date > fecha_px].sort_values("Vencimiento")["Ticker"].tolist()
    def primero_con_precio(ts):
        return next((i for i, t in enumerate(ts) if pd.notna(_be_px(t))), 0)
    op_lec, op_let = vivas(be_lec), vivas(be_let)
    lecap = c1.selectbox("Tasa fija (Lecap/Boncap)", op_lec, index=primero_con_precio(op_lec),
                         key="be_lecap_tamar")
    letam_t = c2.selectbox("Tasa variable (Letam)", op_let, index=primero_con_precio(op_let),
                           key="be_letam_tamar")
    c3, c4, _ = st.columns([1, 1, 2])
    with c3:
        p_lec = _be_precio(lecap, "tamar")
    with c4:
        p_let = _be_precio(letam_t, "tamar")
    fecha_sim = fecha_px
    st.caption(f"Lecap (tasa fija) vs Letam (tasa variable) · Al {fecha_sim:%d/%m/%Y} · T+{plazo} · "
               f"Precios: {fuente}")

    res = be.calcular_tamar_be(lecap, letam_t, p_lec, p_let, fecha_sim, be_lec, be_let, be_tamar, feriados,
                               plazo_t=plazo)
    if res is None:
        st.error("No se pudo calcular la simulación: revisá que las especies no hayan vencido a la fecha "
                 "y que haya datos de TAMAR para la ventana de fixing.")
        return
    if res["es_fija"]:
        c = st.columns([2, 1, 1, 1])
        with c[0]:
            _be_kpi(f"TIR {letam_t} (ya conocida)", _be_pct(res["tir_let"]),
                    sub="El fixing finalizó: la Letam ya devengó toda la TAMAR y opera como tasa fija, "
                        "por lo que no corresponde calcular un break-even futuro", hero=True)
        with c[1]:
            _be_kpi(f"TIR {lecap}", _be_pct(res["tir_lec"]))
        with c[2]:
            _be_kpi(f"TNA {lecap}", _be_pct(res["tna_lec"]))
        with c[3]:
            _be_kpi(f"VPV requerido {letam_t}", f"${res['vpv_objetivo']:.2f}")
    else:
        c = st.columns([2, 1, 1, 1, 1])
        with c[0]:
            _be_kpi("TAMAR Break-Even", _be_pct(res["tamar_be"]),
                    sub="TNA constante sobre los días a proyectar que iguala la TIR de la Lecap", hero=True)
        with c[1]:
            _be_kpi("TAMAR mercado hoy", _be_pct(res["tamar_mercado"]))
        with c[2]:
            _be_kpi("Spread BE vs mercado", f"{res['spread_pkt']:+.2f} pkt")
        with c[3]:
            _be_kpi(f"TNA {lecap}", _be_pct(res["tna_lec"]))
        with c[4]:
            _be_kpi(f"VPV requerido {letam_t}", f"${res['vpv_objetivo']:.2f}")
        st.caption(f"Ventana de fixing: {res['f_inicio_fixing']:%d/%m/%Y} a {res['f_fin_fixing']:%d/%m/%Y} "
                   f"({res['n_total']} hábiles; {res['n_dev']} conocidos, {res['n_proy']} a proyectar). "
                   "Supone reinversión a la TIR de la Lecap si ésta vence antes que la Letam.")

    st.markdown("---")
    st.subheader("Evolución histórica")
    f_desde, f_hasta = _be_rango("tamar")
    serie = hist_full.loc[f_desde:f_hasta].reindex(columns=[lecap, letam_t]).dropna()
    historico = []
    for f_o, row in serie.iterrows():
        r = be.calcular_tamar_be(lecap, letam_t, row[lecap], row[letam_t], f_o, be_lec, be_let, be_tamar,
                                 feriados, plazo_t=plazo)
        if r is not None:
            historico.append(r)
    dh = pd.DataFrame(historico)
    if dh.empty:
        st.warning("No hay datos válidos en el rango de fechas seleccionado.")
        return
    dh = dh[~dh["es_fija"]].copy()
    if dh.empty:
        st.warning("Todos los datos en este rango corresponden al período donde la Letam ya operaba "
                   "como tasa fija (cierre de fixing).")
        return
    st.caption("Los días en que el fixing ya había cerrado no se grafican (no hay break-even).")
    fig = _be_fig(f"TAMAR Break-Even vs TAMAR de mercado: {lecap} vs {letam_t}")
    _be_linea(fig, dh["fecha"], dh["tamar_be"] * 100, "TAMAR Break-Even", "be", etiqueta_final=True)
    _be_linea(fig, dh["fecha"], dh["tamar_mercado"] * 100, "TAMAR de mercado", "comp")
    st.plotly_chart(fig, width="stretch")


def vista_be():
    st.markdown(BE_CSS, unsafe_allow_html=True)
    t1, t2 = st.tabs(["Inflación BE (CER)", "TAMAR BE"])
    with t1:
        vista_be_cer()
    with t2:
        vista_be_tamar()


# ---------------------------------------------------------------- calculadora manual de forwards
def vista_calcu_fw():
    st.caption("Cargá vencimiento y tasa (o spread sobre TAMAR) de los bonos que quieras, aunque no estén "
               "en la app (corporativos, provinciales, etc.), y te da la tasa forward entre cada par de "
               "vencimientos consecutivos.")
    liq_def = fw.sumar_habiles(fecha_px, plazo, feriados) if plazo else fecha_px
    c1, c2, c3 = st.columns(3)
    tipo = c1.radio("Cargo", ["Tasa", "Spread sobre TAMAR"], horizontal=True, key="cfw_tipo")
    convs = ["TIR (TEA)", "TNA cap. mensual (12 × TEM)", "TNA lineal"]
    conv = c2.radio("Las tasas están en", convs, index=1 if tipo == "Spread sobre TAMAR" else 0,
                    key=f"cfw_conv_{tipo}",
                    help="TIR (TEA): (1 + TIR)^(días/365) · TNA cap. mensual: (1 + TNA/12)^(días×12/365), "
                         "como el spread de las Letam en la app · TNA lineal: 1 + TNA × días/365, como "
                         "la TNA de las Lecaps.")
    liq = c3.date_input("Liquidación", value=liq_def, key="cfw_liq", format="DD/MM/YYYY")
    es_tamar = tipo == "Spread sobre TAMAR"
    tamar_base = 0.0
    if es_tamar:
        tamar_base = st.number_input("TAMAR de referencia (%)", value=round(float(tamar.iloc[-1]) * 100, 2),
                                     step=0.25, format="%.2f", key="cfw_tamar",
                                     help="Tasa de cada bono = TAMAR + spread (en la convención elegida). "
                                          "El spread forward casi no depende de este nivel.") / 100
    col_tasa = "Spread (%)" if es_tamar else "Tasa (%)"
    clave_base = f"cfw_base_{tipo}"
    if clave_base not in st.session_state:
        st.session_state[clave_base] = pd.DataFrame({
            "Bono": ["Corto", "Largo"],
            "Vencimiento": [liq_def + timedelta(days=90), liq_def + timedelta(days=180)],
            "Tasa": [3.0, 5.0] if es_tamar else [30.0, 32.0]})
    base = st.session_state[clave_base].rename(columns={"Tasa": col_tasa})
    ed = st.data_editor(base, num_rows="dynamic", hide_index=True, key=f"cfw_ed_{tipo}",
                        column_config={
                            "Bono": st.column_config.TextColumn(help="Nombre libre"),
                            "Vencimiento": st.column_config.DateColumn(format="DD/MM/YYYY"),
                            col_tasa: st.column_config.NumberColumn(format="%.2f", step=0.01)})
    st.session_state[clave_base] = ed.rename(columns={col_tasa: "Tasa"})

    df = ed.rename(columns={col_tasa: "tasa"}).dropna(subset=["Vencimiento", "tasa"]).copy()
    df["Vencimiento"] = [pd.Timestamp(v).date() for v in df["Vencimiento"]]
    df["dias"] = [(v - liq).days for v in df["Vencimiento"]]
    df = df[df.dias > 0].sort_values("dias").reset_index(drop=True)
    if len(df) < 2:
        st.info("Cargá al menos dos bonos con vencimiento posterior a la liquidación.")
        return
    df["r"] = df.tasa / 100 + tamar_base
    if conv == convs[0]:
        df["factor"] = (1 + df.r) ** (df.dias / 365)
    elif conv == convs[1]:
        df["factor"] = (1 + df.r / 12) ** (df.dias * 12 / 365)
    else:
        df["factor"] = 1 + df.r * df.dias / 365

    filas = []
    for a, b in zip(df.index[:-1], df.index[1:]):
        ra, rb = df.loc[a], df.loc[b]
        dd = int(rb.dias - ra.dias)
        if dd <= 0:
            continue
        f = rb.factor / ra.factor
        tea = f ** (365 / dd) - 1
        tem = (1 + tea) ** (1 / 12) - 1
        tna_lineal = (f - 1) * 365 / dd
        en_conv = {convs[0]: tea, convs[1]: 12 * tem, convs[2]: tna_lineal}[conv]
        fila = {"Tramo": f"{ra.Bono} → {rb.Bono}", "Desde": ra.Vencimiento, "Hasta": rb.Vencimiento,
                "Días": dd, "FW TEA": tea * 100, "FW TNA (12×TEM)": 12 * tem * 100,
                "FW TNA lineal": tna_lineal * 100, "FW TEM": tem * 100}
        if es_tamar:
            fila["Spread FW"] = (en_conv - tamar_base) * 100
        filas.append(fila)
    if not filas:
        st.info("Los bonos tienen que tener vencimientos distintos.")
        return
    res = pd.DataFrame(filas)
    fmt = {c: "{:.2f}%" for c in res.columns if c.startswith(("FW", "Spread"))}
    st.dataframe(res.style.format({**fmt, "Desde": "{:%d/%m/%Y}", "Hasta": "{:%d/%m/%Y}"}), hide_index=True)
    if es_tamar:
        st.caption(f"Spread FW = tasa forward (en {conv}) − TAMAR "
                   f"({tamar_base * 100:.2f}%): el margen sobre TAMAR que te tiene que pagar el tramo entre "
                   "los dos vencimientos para quedar indiferente.")
    st.caption("Forward = factor del largo / factor del corto, pasado a cada convención (FW TEA = "
               "factor^(365/días) − 1 · FW TEM = (1 + FW TEA)^(1/12) − 1 · FW TNA lineal = (factor − 1) × "
               "365 / días). Ojo: la convención en la que cargás las tasas cambia el resultado, sobre todo "
               "con TNA lineal entre plazos distintos. Podés agregar filas abajo de la tabla; se ordenan "
               "solas por vencimiento.")


# ---------------------------------------------------------------- swap entre dos bonos
FAM_SWAP = {"Tasa fija": "Lecap", "CER": "CER", "TAMAR": "Letam"}


def _swap_universo():
    """Bonos en pesos vivos para el swap: ticker → familia."""
    u = {}
    for df, fam in ((lecaps, "Tasa fija"), (lecer, "CER"), (letam[letam.emision <= fecha_px], "TAMAR")):
        for t, v in zip(df.ticker, df.vencimiento):
            if v > fecha_px:
                u[t] = (fam, v)
    return dict(sorted(u.items(), key=lambda kv: (list(FAM_SWAP).index(kv[1][0]), kv[1][1])))


def _swap_valuar(ticker, fam, precio, f_op, tamar_proy=None):
    """(pago final, días, TIR) de un bono a una fecha. CER: pago con el CER de referencia → TIR real.
    TAMAR: pago con la TAMAR publicada + la proyectada constante para lo que falta."""
    liq = fw.sumar_habiles(f_op, plazo, feriados) if plazo else f_op
    if fam == "Tasa fija":
        fila = lecaps[lecaps.ticker == ticker].iloc[0]
        vf = float(fila.vf)
    elif fam == "CER":
        fila = lecer[lecer.ticker == ticker].iloc[0]
        vf = float(fila.vf_base) * fw.cer_referencia(liq, cer, feriados)[1]
    else:
        fila = letam[letam.ticker == ticker].iloc[0]
        tp = tamar_proy if tamar_proy is not None else float(tamar.loc[:f_op].iloc[-1])
        vf = float(fw.letam_a_fecha(letam[letam.ticker == ticker], f_op, tamar, tp, feriados).vf.iloc[0])
    dias = (fila.vencimiento - liq).days
    if dias <= 0 or not precio or pd.isna(precio):
        return vf, dias, np.nan
    return vf, dias, (vf / precio) ** (365 / dias) - 1


def _spread_tamar(tir, tamar_ref):
    """Spread sobre TAMAR de una Letam: 12 × TEM − TAMAR (TEM sacada de la TIR)."""
    return 12 * ((1 + tir) ** (1 / 12) - 1) - tamar_ref


def vista_swap():
    uni = _swap_universo()
    etiqueta = {t: f"{t} · {FAM_SWAP[f]} · vto {v:%d/%m/%y}" for t, (f, v) in uni.items()}
    tickers = list(uni)
    con_px = [t for t in tickers if pd.notna(precios_hoy.get(t, np.nan))]
    c1, c2 = st.columns(2)
    a = c1.selectbox("🔴 Vendo", tickers, index=tickers.index(con_px[0]) if con_px else 0,
                     format_func=etiqueta.get, key="sw_a")
    b = c2.selectbox("🟢 Compro", tickers, index=tickers.index(con_px[1]) if len(con_px) > 1 else 0,
                     format_func=etiqueta.get, key="sw_b")
    if a == b:
        st.info("Elegí dos bonos distintos.")
        return
    fa, fb = uni[a][0], uni[b][0]

    def precio_def(t):
        v = precios_hoy.get(t, np.nan)
        return 100.0 if pd.isna(v) else float(v)
    pa0, pb0 = precio_def(a), precio_def(b)
    c1, c2, c3, c4 = st.columns(4)
    pa = c1.number_input(f"Precio {a}", value=pa0, step=0.01, format="%.4f", key=f"sw_pa_{a}_{pa0:.4f}")
    pb = c2.number_input(f"Precio {b}", value=pb0, step=0.01, format="%.4f", key=f"sw_pb_{b}_{pb0:.4f}")
    modo = c3.radio("Monto en", ["Pesos", f"VN de {a}"], horizontal=True, key="sw_modo")
    monto = c4.number_input("Monto", value=100_000_000.0, step=1_000_000.0, format="%.0f", key="sw_monto")
    tamar_proy = None
    if "TAMAR" in (fa, fb):
        tamar_proy = st.number_input("TAMAR para proyectar las Letam (TNA %)", value=round(float(tamar.iloc[-1]) * 100, 2),
                                     step=0.25, format="%.2f", key="sw_tamar") / 100
    st.caption(f"Precios: {fuente} ({fecha_px:%d/%m/%Y}) · T+{plazo} · Precio cada 100 VN.")

    vfa, da, ya = _swap_valuar(a, fa, pa, fecha_px, tamar_proy)
    vfb, db, yb = _swap_valuar(b, fb, pb, fecha_px, tamar_proy)
    mda, mdb = (da / 365) / (1 + ya), (db / 365) / (1 + yb)

    # ---- Los dos bonos ----
    def tasa_txt(fam, y):
        return f"{y * 100:.2f}%" + (" real" if fam == "CER" else "")
    dos_tamar = fa == fb == "TAMAR"
    if dos_tamar:  # entre dos Letam solo interesa el spread sobre TAMAR (12 × TEM − TAMAR)
        col_tasa, tasas = "Spread s/TAMAR", [f"{_spread_tamar(y, tamar_proy) * 100:.2f}%" for y in (ya, yb)]
    else:
        col_tasa, tasas = "TIR", [tasa_txt(fa, ya), tasa_txt(fb, yb)]
    st.dataframe(pd.DataFrame({
        "": ["🔴 Vendo", "🟢 Compro"], "Bono": [a, b], "Familia": [FAM_SWAP[fa], FAM_SWAP[fb]],
        "Vencimiento": [uni[a][1].strftime("%d/%m/%Y"), uni[b][1].strftime("%d/%m/%Y")],
        "Días": [da, db], "Precio": [pa, pb], col_tasa: tasas,
        "Duration mod.": [mda, mdb]}).style.format({"Precio": "{:.4f}", "Duration mod.": "{:.3f}"}),
        hide_index=True)
    if dos_tamar:
        st.caption("Spread = 12 × TEM − TAMAR (como en el Monitor). Con la TAMAR constante casi no depende "
                   "del nivel de TAMAR que pongas arriba.")

    # ---- Nominales ----
    st.subheader("Cuánto comprar")
    efec_a = monto if modo == "Pesos" else monto * pa / 100
    vn_a = efec_a / pa * 100
    vn_b_monto = efec_a / pb * 100
    efec_b_dur = efec_a * mda / mdb if mdb > 0 else np.nan
    vn_b_dur = efec_b_dur / pb * 100
    caja = efec_a - efec_b_dur
    st.dataframe(pd.DataFrame({
        "Criterio": ["Mismo monto", "Duration neutral"],
        f"Vendo VN {a}": [vn_a, vn_a], f"Compro VN {b}": [vn_b_monto, vn_b_dur],
        "Efectivo vendo $": [efec_a, efec_a], "Efectivo compro $": [efec_a, efec_b_dur],
        "Te sobra (+) / falta (−) $": [0.0, caja]}).style.format(
        {c: "{:,.0f}" for c in [f"Vendo VN {a}", f"Compro VN {b}", "Efectivo vendo $", "Efectivo compro $",
                                "Te sobra (+) / falta (−) $"]}), hide_index=True)
    st.caption("Duration neutral: efectivo de B = efectivo de A × duration A / duration B, así un movimiento "
               "paralelo de tasas mueve igual las dos patas y solo jugás el spread.")
    if fa != fb:
        st.warning("Son de familias distintas: cada duration es contra su propia tasa (la Lecap contra la "
                   "tasa fija, el CER contra la tasa real, la Letam contra el spread sobre TAMAR). La "
                   "neutralidad no te cubre de que se muevan distinto.")

    # ---- Forward o break-even ----
    st.subheader("Forward" if fa == fb else "Break-even")
    if fa == fb:
        (tc, vc, pc, dc), (tl, vl, pl, dl) = sorted([(a, vfa, pa, da), (b, vfb, pb, db)], key=lambda x: x[3])
        dd = dl - dc
        if dd <= 0:
            st.info("Vencen el mismo día: no hay tramo forward.")
        else:
            f = (vl / pl) / (vc / pc)
            tea = f ** (365 / dd) - 1
            tem = (1 + tea) ** (1 / 12) - 1
            cols = st.columns(4)
            real = " real" if fa == "CER" else ""
            cols[0].metric(f"Forward {tc} → {tl}{real} (TEA)", f"{tea * 100:.2f}%")
            cols[1].metric("TEM", f"{tem * 100:.2f}%")
            if fa == "TAMAR":
                cols[2].metric("Spread forward (12×TEM − TAMAR)", f"{(12 * tem - tamar_proy) * 100:.2f}%")
            else:
                cols[2].metric("TNA lineal", f"{(f - 1) * 365 / dd * 100:.2f}%")
            cols[3].metric("Días del tramo", f"{dd}")
            st.caption(f"Es la tasa{real} que tiene que rendir la plata del {tc} al vencer, durante los {dd} "
                       f"días hasta el {tl}, para que quedarte en el corto y reinvertir dé lo mismo que el largo.")
    else:
        fams = {fa: (a, pa), fb: (b, pb)}
        if set(fams) == {"Tasa fija", "CER"}:
            (l, pl), (c, pc) = fams["Tasa fija"], fams["CER"]
            r = be.calcular_be_cer(l, c, pl, pc, fecha_px, be_lec, be_cer, be_indice, feriados,
                                   plazo_t=plazo, modo_historico=False)
            if r is None:
                st.warning("No se pudo calcular el break-even (revisá precios y CER cargado).")
            elif r["cer_conocido"]:
                st.info(f"El CER del pago de {c} ya está publicado: es tasa fija. TIR {c} "
                        f"{r['tir_cer_fija'] * 100:.2f}% vs {l} {r['tir_lec'] * 100:.2f}%.")
            else:
                cols = st.columns(3)
                cols[0].metric("Inflación BE (TEM)", f"{r['tem_be'] * 100:.2f}%")
                cols[1].metric("Inflación BE (TEA)", f"{r['tea_be'] * 100:.2f}%")
                cols[2].metric("Tramo desconocido", f"{r['n_meses']:.2f} meses")
                st.caption(f"Inflación mensual promedio (del {r['f_cer_ult']:%d/%m/%Y} al "
                           f"{r['f_ref_vto']:%d/%m/%Y}) con la que {c} rinde igual que {l}. Si la inflación "
                           "es mayor gana el CER; si es menor, la Lecap.")
        elif set(fams) == {"Tasa fija", "TAMAR"}:
            (l, pl), (t, pt) = fams["Tasa fija"], fams["TAMAR"]
            r = be.calcular_tamar_be(l, t, pl, pt, fecha_px, be_lec, be_let, be_tamar, feriados, plazo_t=plazo)
            if r is None:
                st.warning("No se pudo calcular el break-even (revisá precios y TAMAR cargada).")
            elif r["es_fija"]:
                st.info(f"La ventana de TAMAR de {t} ya cerró: es tasa fija. TIR {t} {r['tir_let'] * 100:.2f}% "
                        f"vs {l} {r['tir_lec'] * 100:.2f}%.")
            else:
                cols = st.columns(3)
                cols[0].metric("TAMAR BE", f"{r['tamar_be'] * 100:.2f}%")
                cols[1].metric("TAMAR hoy", f"{r['tamar_mercado'] * 100:.2f}%")
                cols[2].metric("BE − TAMAR hoy", f"{r['spread_pkt']:+.2f} pp")
                st.caption(f"TAMAR promedio (para los {r['n_proy']} hábiles que faltan de la ventana) con la "
                           f"que {t} rinde igual que {l}. Si la TAMAR queda arriba gana la Letam; abajo, la Lecap.")
        else:
            st.info("CER contra TAMAR no tiene un break-even directo: cada uno se compara contra la tasa "
                    "fija (sección Break-even). Abajo tenés el ratio de precios histórico.")
        if uni[a][1] != uni[b][1] and {fa, fb} != {"CER", "TAMAR"}:
            st.caption("⚠️ Vencen en fechas distintas: el break-even supone que la plata del que vence antes "
                       "se reinvierte a la misma TIR de la Lecap.")

    # ---- Histórico ----
    st.subheader("Histórico")
    misma = fa == fb
    c1, c2 = st.columns([1, 3])
    ventana = c1.radio("Ventana", ["30 días", "60 días", "90 días", "Todo"], index=3, horizontal=False,
                       key="sw_ventana")
    serie = hist_full.reindex(columns=[a, b]).dropna()
    if ventana != "Todo":
        serie = serie[serie.index >= fecha_px - timedelta(days=int(ventana.split()[0]))]
    if len(serie) < 3:
        st.info("Todavía no hay suficiente historia de precios de los dos bonos juntos.")
        return
    if misma:
        # entre dos Letam se compara el spread sobre TAMAR; si no, la TIR
        medida = (lambda y: _spread_tamar(y, 0.0)) if fa == "TAMAR" else (lambda y: y)
        vals = []
        for f_o, fila in serie.iterrows():
            _, _, y1 = _swap_valuar(a, fa, fila[a], f_o)
            _, _, y2 = _swap_valuar(b, fb, fila[b], f_o)
            vals.append((medida(y2) - medida(y1)) * 1e4)
        s = pd.Series(vals, index=serie.index).dropna()
        hoy = (medida(yb) - medida(ya)) * 1e4
        que = "Spread s/TAMAR" if fa == "TAMAR" else "Spread TIR"
        nombre, unidad, fmt = f"{que} {b} − {a}", " pb", "{:.0f}"
    else:
        s = (serie[b] / serie[a]).dropna()
        hoy = pb / pa
        nombre, unidad, fmt = f"Ratio de precios {b} / {a}", "", "{:.4f}"
    media, desvio = float(s.mean()), float(s.std())
    z = (hoy - media) / desvio if desvio > 0 else np.nan
    pctl = float((s <= hoy).mean() * 100)
    with c2:
        cols = st.columns(4)
    cols[0].metric("Hoy", fmt.format(hoy) + unidad)
    cols[1].metric("Promedio", fmt.format(media) + unidad)
    cols[2].metric("Z-score", f"{z:+.2f}")
    cols[3].metric("Percentil", f"{pctl:.0f}")
    fig = go.Figure()
    x = list(s.index)
    for k, estilo in ((2, "dot"), (1, "dash")):
        for sg in (1, -1):
            fig.add_trace(go.Scatter(x=x, y=[media + sg * k * desvio] * len(x), mode="lines",
                                     line=dict(color="rgba(128,128,128,.6)", dash=estilo, width=1),
                                     name=f"±{k}σ", showlegend=sg == 1, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=[media] * len(x), mode="lines", name="Promedio",
                             line=dict(color="gray", width=1)))
    fig.add_trace(go.Scatter(x=x, y=list(s.values), mode="lines", name=nombre,
                             line=dict(color="#2a78d6", width=2)))
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=40, b=10), hovermode="x unified",
                      title=dict(text=f"<b>{nombre}</b>", x=0, font=dict(size=15)),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    fig.update_xaxes(tickformat="%d/%m/%y")
    st.plotly_chart(fig, width="stretch")
    if misma:
        st.caption("Spread positivo = el que comprás rinde más. Z-score alto = el spread está ancho contra su "
                   "historia (el que comprás está barato relativo); bajo = angosto.")
    else:
        st.caption("Entre familias distintas no se comparan TIR: se mira el ratio de precios. Z-score alto = "
                   "el que comprás está caro relativo a su historia; bajo = barato.")


if seccion == "Monitor":
    vista_monitor()

elif seccion == "Swap":
    vista_swap()

elif seccion == "Break-even":
    vista_be()

elif seccion == "Curvas":
    vista_curvas()

elif seccion == "Opción duales":
    vista_opcion_duales()

elif seccion == "Canje MEP/Cable":
    vista_canje()

else:  # Forwards
    tab_lec, tab_cer, tab_ltm, tab_mep, tab_ccl, tab_man = st.tabs(
        ["Lecaps (tasa fija)", "CER (tasa real)", "Letam (TAMAR)", "Hard dollar · MEP",
         "Hard dollar · Cable", "🧮 Calculadora manual"])

    with tab_lec:
        t1, t2 = st.tabs(["Tabla de forwards", "Forward histórica"])
        with t1:
            vista_tabla("lec", lecaps, es_cer=False)
        with t2:
            vista_historica("lec", lecaps, es_cer=False)

    with tab_cer:
        incl = (not duales.empty) and st.checkbox(
            "Incluir duales CER-TAMAR (pata CER)", key="dual_cer")
        if incl:
            st.caption("ℹ️ Los duales pagan el máximo entre CER y TAMAR: su TIR real por la pata CER es un "
                       "piso, no se compara uno a uno con un CER puro.")
        base_cer = pd.concat([lecer, duales_cer], ignore_index=True) if incl else lecer
        t1, t2 = st.tabs(["Tabla de forwards", "Forward histórica"])
        with t1:
            vista_tabla("cer", base_cer, es_cer=True)
        with t2:
            vista_historica("cer", base_cer, es_cer=True)

    with tab_ltm:
        proy = input_tamar()
        curva_rem = editor_tamar_esperada()
        en_margen = st.radio("Mostrar", ["Tasa directa", "Margen sobre TAMAR"], horizontal=True,
                             key="ltm_vista") == "Margen sobre TAMAR"
        incl = (not duales.empty) and st.checkbox(
            "Incluir duales CER-TAMAR (pata TAMAR: TAMAR + margen del dual)", key="dual_ltm")
        if incl:
            st.caption("ℹ️ Los duales pagan el máximo entre CER y TAMAR: su tasa por la pata TAMAR es un "
                       "piso, no se compara uno a uno con una Letam pura.")
        base_ltm = pd.concat([letam, duales_tamar], ignore_index=True) if incl else letam
        t1, t2 = st.tabs(["Tabla de forwards", "Forward histórica"])
        with t1:
            vista_tabla_letam(proy, en_margen, base_ltm, curva_rem)
        with t2:
            vista_historica_letam(proy, en_margen, base_ltm)

    with tab_mep:
        t1, t2 = st.tabs(["Tabla de forwards", "Forward histórica"])
        with t1:
            vista_tabla_hd("mep", "D")
        with t2:
            vista_historica_hd("mep", "D")

    with tab_ccl:
        t1, t2 = st.tabs(["Tabla de forwards", "Forward histórica"])
        with t1:
            vista_tabla_hd("ccl", "C")
        with t2:
            vista_historica_hd("ccl", "C")

    with tab_man:
        vista_calcu_fw()
