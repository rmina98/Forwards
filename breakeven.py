"""Break-evens de inflación (Lecap vs CER) y de TAMAR (Lecap vs Letam).

Motor copiado tal cual de app_BE.py (repo Breakevens) para que los números den igual.
Única diferencia: no hay VPV_OVERRIDE; el pago final de cada Lecap sale de 'Inputs FW.xlsx'.
Abajo, adaptador que arma las tablas en el formato que espera el motor a partir de forwards.py.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

VPV_OVERRIDE: dict[str, float] = {}  # el pago final viene de la hoja Lecaps (columna vf)

# ---------------------------------------------------------------- calendario
def es_habil(f, feriados):
    return f.weekday() < 5 and f not in feriados

def proximo_habil(f, feriados):
    actual = f
    while not es_habil(actual, feriados):
        actual += timedelta(days=1)
    return actual

def calcular_fecha_liq(f_op, plazo_t, feriados):
    actual = f_op
    sumados = 0
    while sumados < plazo_t:
        actual += timedelta(days=1)
        if es_habil(actual, feriados):
            sumados += 1
    return proximo_habil(actual, feriados)

def restar_dias_habiles(f, dias_a_restar, feriados):
    actual = f
    restados = 0
    while restados < dias_a_restar:
        actual -= timedelta(days=1)
        if es_habil(actual, feriados):
            restados += 1
    return actual

def contar_dias_habiles(f_inicio, f_fin, feriados):
    """Cuenta días hábiles en el intervalo (f_inicio, f_fin]: excluye inicio, incluye fin."""
    actual = f_inicio
    dias = 0
    while actual < f_fin:
        actual += timedelta(days=1)
        if es_habil(actual, feriados):
            dias += 1
    return dias

def _es_ultimo_dia_feb(f):
    return f.month == 2 and (f + timedelta(days=1)).month == 3

def dias360_excel(f_inicio, f_fin):
    """DAYS360 método US (NASD), igual al default de Excel."""
    d1, m1, y1 = f_inicio.day, f_inicio.month, f_inicio.year
    d2, m2, y2 = f_fin.day, f_fin.month, f_fin.year
    if _es_ultimo_dia_feb(f_inicio) and _es_ultimo_dia_feb(f_fin):
        d2 = 30
    if _es_ultimo_dia_feb(f_inicio):
        d1 = 30
    if d2 == 31 and d1 >= 30:
        d2 = 30
    if d1 == 31:
        d1 = 30
    return (y2 - y1) * 360 + (m2 - m1) * 30 + (d2 - d1)

def normalizar_precio(x):
    """Precios pueden venir como 1.05 o 105. Devuelve base 100. NaN-safe."""
    if x is None or pd.isna(x):
        return np.nan
    x = float(x)
    return x * 100 if x < 10 else x


# ---------------------------------------------------------------- motor CER
def id_periodo_cer(f):
    """(año, mes) del día 16 con que arranca el período CER que contiene a f."""
    if f.day >= 16:
        return (f.year, f.month)
    return (f.year - 1, 12) if f.month == 1 else (f.year, f.month - 1)

def fin_periodo_cer(f):
    """Día 15 con que termina el período CER que contiene a f."""
    if f.day <= 15:
        return date(f.year, f.month, 15)
    return date(f.year + 1, 1, 15) if f.month == 12 else date(f.year, f.month + 1, 15)

def calcular_meses_efectivos_bcra(f_inicio, f_fin):
    """N efectivo según Com. "A" 3507 del BCRA (períodos 16 → 15)."""
    if f_inicio >= f_fin:
        return 0.0

    n_efectivo = 0.0
    actual = f_inicio

    while actual < f_fin:
        if actual.day >= 16:
            inicio_periodo = date(actual.year, actual.month, 16)
            fin_periodo = date(actual.year + 1, 1, 15) if actual.month == 12 else date(actual.year, actual.month + 1, 15)
        else:
            fin_periodo = date(actual.year, actual.month, 15)
            inicio_periodo = date(actual.year - 1, 12, 16) if actual.month == 1 else date(actual.year, actual.month - 1, 16)

        dias_totales_periodo = (fin_periodo - inicio_periodo).days + 1
        fin_tramo = min(f_fin, fin_periodo)
        dias_en_tramo = (fin_tramo - actual).days if actual == f_inicio else (fin_tramo - actual).days + 1

        if dias_en_tramo > 0:
            n_efectivo += dias_en_tramo / dias_totales_periodo

        actual = fin_periodo + timedelta(days=1)

    return n_efectivo

def obtener_limite_cer_historico(f_op):
    """Hasta qué fecha el mercado conocía el CER en f_op (IPC se publica ~ día 14-15)."""
    if f_op.day < 15:
        return date(f_op.year, f_op.month, 15)
    return date(f_op.year + 1, 1, 15) if f_op.month == 12 else date(f_op.year, f_op.month + 1, 15)

def cer_conocido(df_indice, f_corte):
    """
    Último CER publicado <= f_corte. Si los datos terminan antes de f_corte pero dentro del
    mismo período CER, completa extrapolando con la tasa diaria constante observada en ese período.
    Devuelve (fecha, cer) o (None, None).
    """
    d = df_indice[df_indice['Fecha'] <= f_corte]
    if d.empty:
        return None, None
    f_u, c_u = d['Fecha'].iloc[-1], float(d['CER'].iloc[-1])

    if f_u < f_corte and id_periodo_cer(f_u) == id_periodo_cer(f_corte):
        y, m = id_periodo_cer(f_corte)
        base = d[(d['Fecha'] >= date(y, m, 16)) & (d['Fecha'] < f_u)]
        if not base.empty:
            f_b, c_b = base['Fecha'].iloc[0], float(base['CER'].iloc[0])
            dias = (f_u - f_b).days
            if dias > 0 and c_b > 0:
                g = (c_u / c_b) ** (1.0 / dias)
                c_u = c_u * g ** (f_corte - f_u).days
                f_u = f_corte
    return f_u, c_u

def calcular_be_cer(ticker_lec, ticker_cer, p_lec, p_cer, f_op, df_lec, df_cer, df_indice, feriados,
                    plazo_t=1, modo_historico=True, tir_fija=None):
    """
    modo_historico=True : el CER conocido en f_op se limita por la regla de publicación del IPC.
    modo_historico=False: simulación "hoy": se usa todo el CER cargado en el Excel.
    tir_fija: si se pasa (TEA), se usa en lugar de la TIR de una Lecap (ticker_lec y p_lec se ignoran);
              sirve para comparar cada CER contra la curva de Lecaps en su mismo plazo.
    """
    if tir_fija is not None:
        return _be_cer_con_tir(ticker_cer, p_cer, f_op, df_cer, df_indice, feriados, plazo_t,
                               modo_historico, tir_fija)
    if pd.isna(p_lec) or pd.isna(p_cer) or p_lec <= 0 or p_cer <= 0:
        return None

    row_lec = df_lec[df_lec['Ticker'].str.strip().str.upper() == ticker_lec].iloc[0]
    row_cer = df_cer[df_cer['Ticker'].str.strip().str.upper() == ticker_cer].iloc[0]

    f_liq = calcular_fecha_liq(f_op, plazo_t, feriados)

    # --- LECAP ---
    f_vto_lec = pd.to_datetime(row_lec['Vencimiento']).date()
    f_em_lec = pd.to_datetime(row_lec['Emisión']).date()
    tem_lec = row_lec['Tasa']
    d360_lec = dias360_excel(f_em_lec, f_vto_lec)

    if ticker_lec in VPV_OVERRIDE:
        vpv_lec = VPV_OVERRIDE[ticker_lec]
    elif 'VPV' in row_lec.index and pd.notnull(row_lec['VPV']):
        vpv_lec = float(row_lec['VPV'])
    else:
        vpv_lec = 100.0 * ((1 + tem_lec) ** (d360_lec / 30.0))

    f_cobro_lec = proximo_habil(f_vto_lec, feriados)
    dias_cartera_lec = (f_cobro_lec - f_liq).days
    if dias_cartera_lec <= 0:
        return None

    rend_lec = (vpv_lec / p_lec) - 1.0
    tir_lec = ((1.0 + rend_lec) ** (365.0 / dias_cartera_lec)) - 1.0
    return _parte_cer(row_cer, p_cer, f_op, f_liq, df_indice, feriados, modo_historico, tir_lec, vpv_lec)


def _be_cer_con_tir(ticker_cer, p_cer, f_op, df_cer, df_indice, feriados, plazo_t, modo_historico, tir_fija):
    if pd.isna(p_cer) or p_cer <= 0 or pd.isna(tir_fija):
        return None
    row_cer = df_cer[df_cer['Ticker'].str.strip().str.upper() == ticker_cer].iloc[0]
    f_liq = calcular_fecha_liq(f_op, plazo_t, feriados)
    return _parte_cer(row_cer, p_cer, f_op, f_liq, df_indice, feriados, modo_historico, tir_fija, np.nan)


def _parte_cer(row_cer, p_cer, f_op, f_liq, df_indice, feriados, modo_historico, tir_lec, vpv_lec):
    # --- LECER ---
    f_vto_cer = pd.to_datetime(row_cer['Vencimiento']).date()
    f_cobro_cer = proximo_habil(f_vto_cer, feriados)
    dias_cartera_cer = (f_cobro_cer - f_liq).days
    if dias_cartera_cer <= 0:
        return None

    pesos_requeridos_cer = p_cer * ((1.0 + tir_lec) ** (dias_cartera_cer / 365.0))

    cer_inicial_emision = float(row_cer['CER inicial'])
    cupon_cer = row_cer['Tasa']
    vpv_real = 100.0 * (1.0 + cupon_cer)
    cer_vto_req = (pesos_requeridos_cer / vpv_real) * cer_inicial_emision

    # CER de referencia al vencimiento (rezago 10 hábiles)
    f_ref_vto = restar_dias_habiles(f_cobro_cer, 10, feriados)

    # CER de referencia hoy y tasa real (con CER constante)
    f_ref_hoy = restar_dias_habiles(f_liq, 10, feriados)
    df_hist_hoy = df_indice[df_indice['Fecha'] <= f_ref_hoy]
    cer_hoy_ref = float(df_hist_hoy['CER'].iloc[-1]) if not df_hist_hoy.empty else cer_inicial_emision
    factor_real = (vpv_real * cer_hoy_ref) / (p_cer * cer_inicial_emision)
    tir_real_cer = (factor_real ** (365.0 / dias_cartera_cer)) - 1.0 if factor_real > 0 else np.nan

    # ¿Cuánto del CER ya se conoce?
    if modo_historico:
        f_limite = obtener_limite_cer_historico(f_op)
    else:
        f_limite = fin_periodo_cer(df_indice['Fecha'].max())

    f_corte = min(f_ref_vto, f_limite)
    f_cer_ult, cer_ult = cer_conocido(df_indice, f_corte)
    if f_cer_ult is None or cer_ult <= 0:
        return None

    cer_es_conocido = f_ref_vto <= f_limite
    tem_be = tea_be = n_meses = infla_desconocida = tir_cer_fija = np.nan

    if cer_es_conocido:
        if f_cer_ult < f_ref_vto:
            return None  # faltan datos de CER para completar el tramo conocido
        pesos_vto_cer = vpv_real * cer_ult / cer_inicial_emision
        tir_cer_fija = (pesos_vto_cer / p_cer) ** (365.0 / dias_cartera_cer) - 1.0
    else:
        n_meses = calcular_meses_efectivos_bcra(f_cer_ult, f_ref_vto)
        if n_meses <= 0 or cer_vto_req <= 0:
            return None
        infla_desconocida = (cer_vto_req / cer_ult) - 1.0
        tem_be = ((cer_vto_req / cer_ult) ** (1.0 / n_meses)) - 1.0
        tea_be = ((1.0 + tem_be) ** 12.0) - 1.0

    return {
        'fecha_op': f_op, 'vpv_lec': vpv_lec, 'tir_lec': tir_lec,
        'pesos_req_cer': pesos_requeridos_cer, 'cer_hoy_ref': cer_hoy_ref,
        'cer_vto_req': cer_vto_req, 'f_ref_hoy': f_ref_hoy, 'f_ref_vto': f_ref_vto,
        'infla_total': (cer_vto_req / cer_hoy_ref) - 1.0,
        'infla_desconocida': infla_desconocida,
        'f_cer_ult': f_cer_ult, 'cer_ult': cer_ult, 'n_meses': n_meses,
        'tem_be': tem_be, 'tea_be': tea_be, 'tir_real_cer': tir_real_cer,
        'cer_conocido': cer_es_conocido, 'tir_cer_fija': tir_cer_fija,
    }

# ---------------------------------------------------------------- motor TAMAR
def tem_desde_tasa_comb(tasa_comb):
    """TAMAR TEM según prospecto, con tasa_comb = TAMAR + MARGEN (TNA decimal)."""
    return ((1 + tasa_comb / (365 / 32)) ** (365 / 32)) ** (1 / 12) - 1

def calcular_tamar_be(ticker_lec, ticker_let, p_lec, p_let, f_op,
                      df_lec, df_let, df_tamar, feriados, plazo_t=1):
    """Devuelve dict de resultados, o None si el cálculo no es válido para esa fecha."""
    if pd.isna(p_lec) or pd.isna(p_let) or p_lec <= 0 or p_let <= 0:
        return None

    row_lec = df_lec[df_lec['Ticker'] == ticker_lec].iloc[0]
    row_let = df_let[df_let['Ticker'] == ticker_let].iloc[0]
    f_liq = calcular_fecha_liq(f_op, plazo_t, feriados)

    # --- LECAP ---
    f_vto_lec = pd.to_datetime(row_lec['Vencimiento']).date()
    f_em_lec = pd.to_datetime(row_lec['Emisión']).date()
    tem_lec = row_lec['Tasa']
    d360_lec = dias360_excel(f_em_lec, f_vto_lec)

    if ticker_lec in VPV_OVERRIDE:
        vpv_lec = VPV_OVERRIDE[ticker_lec]
    elif 'VPV' in row_lec.index and pd.notnull(row_lec['VPV']):
        vpv_lec = float(row_lec['VPV'])
    else:
        vpv_lec = 100.0 * ((1 + tem_lec) ** (d360_lec / 30.0))

    f_cobro_lec = proximo_habil(f_vto_lec, feriados)
    dias_cartera_lec = (f_cobro_lec - f_liq).days
    if dias_cartera_lec <= 0:
        return None

    rend_lec = (vpv_lec / p_lec) - 1
    tir_lec = ((1 + rend_lec) ** (365 / dias_cartera_lec)) - 1
    tna_lec = rend_lec * (365 / dias_cartera_lec)

    # --- LETAM ---
    f_vto_let = pd.to_datetime(row_let['Vencimiento']).date()
    f_em_let = pd.to_datetime(row_let['Emisión']).date()
    margen_let = row_let['Tasa']
    d360_let = dias360_excel(f_em_let, f_vto_let)
    t_meses_let = (d360_let / 360) * 12
    f_cobro_let = proximo_habil(f_vto_let, feriados)

    dias_cartera_let = (f_cobro_let - f_liq).days
    if dias_cartera_let <= 0:
        return None

    vpv_objetivo = p_let * ((1 + tir_lec) ** (dias_cartera_let / 365))

    tem_cupon_target = ((vpv_objetivo / 100.0) ** (1.0 / t_meses_let)) - 1
    tea_target = (1 + tem_cupon_target) ** 12
    tasa_comb_target = ((tea_target ** (32 / 365)) - 1) * (365 / 32)  # = TAMAR_prom + MARGEN

    # --- FIXING TAMAR: ventana [emisión-10h, vto-10h], ambos inclusive ---
    f_inicio_fixing = restar_dias_habiles(f_em_let, 10, feriados)
    f_fin_fixing = restar_dias_habiles(f_vto_let, 10, feriados)
    n_total = contar_dias_habiles(f_inicio_fixing - timedelta(days=1), f_fin_fixing, feriados)

    f_corte_dev = min(f_op, f_fin_fixing)
    if f_corte_dev >= f_inicio_fixing:
        n_dev = contar_dias_habiles(f_inicio_fixing - timedelta(days=1), f_corte_dev, feriados)
        df_dev = df_tamar[(df_tamar['Fecha'] >= f_inicio_fixing) & (df_tamar['Fecha'] <= f_corte_dev)]
        dev_tna = df_dev['Tamar'].mean() / 100.0 if not df_dev.empty else np.nan
    else:
        n_dev, dev_tna = 0, 0.0

    n_proy = n_total - n_dev

    if n_proy > 0:
        tamar_be = ((tasa_comb_target - margen_let) * n_total - n_dev * dev_tna) / n_proy
    else:
        tamar_be = np.nan

    if n_proy > 0 and np.isnan(tamar_be):
        return None

    df_hist_mercado = df_tamar[df_tamar['Fecha'] <= f_op]
    if df_hist_mercado.empty:
        return None
    tamar_mercado = df_hist_mercado['Tamar'].iloc[-1] / 100.0

    spread = (tamar_mercado - tamar_be) * 100 if n_proy > 0 else 0.0

    tir_let = np.nan
    if n_proy == 0 and not np.isnan(dev_tna):
        tem_fija = tem_desde_tasa_comb(margen_let + dev_tna)
        vpv_let = 100.0 * (1 + tem_fija) ** t_meses_let
        rend_let = vpv_let / p_let - 1
        tir_let = (1 + rend_let) ** (365 / dias_cartera_let) - 1

    return {
        'fecha': f_op, 'tir_lec': tir_lec, 'tna_lec': tna_lec, 'vpv_objetivo': vpv_objetivo,
        'tamar_be': tamar_be, 'tamar_mercado': tamar_mercado, 'spread_pkt': spread,
        'es_fija': n_proy == 0, 'tir_let': tir_let,
        'dias_cartera_let': dias_cartera_let, 't_meses_let': t_meses_let, 'margen_let': margen_let,
        'f_inicio_fixing': f_inicio_fixing, 'f_fin_fixing': f_fin_fixing,
        'n_total': n_total, 'n_dev': n_dev, 'n_proy': n_proy,
    }


# ---------------------------------------------------------------- adaptador
def tablas_be(lecaps: pd.DataFrame, lecer: pd.DataFrame, letam: pd.DataFrame,
              cer: pd.Series, tamar: pd.Series):
    """Tablas en el formato de app_BE a partir de lo que carga forwards.py."""
    df_lec = pd.DataFrame({"Ticker": lecaps.ticker, "Emisión": pd.to_datetime(lecaps.emision),
                           "Vencimiento": pd.to_datetime(lecaps.vencimiento), "Tasa": lecaps.tem,
                           "VPV": lecaps.vf}).reset_index(drop=True)
    df_cer = pd.DataFrame({"Ticker": lecer.ticker, "Vencimiento": pd.to_datetime(lecer.vencimiento),
                           "CER inicial": lecer.cer_ini, "Tasa": lecer.tasa}).reset_index(drop=True)
    df_let = pd.DataFrame({"Ticker": letam.ticker, "Emisión": pd.to_datetime(letam.emision),
                           "Vencimiento": pd.to_datetime(letam.vencimiento),
                           "Tasa": letam.margen}).reset_index(drop=True)
    df_indice = pd.DataFrame({"Fecha": list(cer.index), "CER": cer.values.astype(float)})
    # Limpieza como en app_BE: se descartan filas constantes repetidas al final
    diffs = df_indice["CER"].diff().abs()
    if (diffs > 0).any():
        df_indice = df_indice.loc[:df_indice[diffs > 0].index[-1]].copy()
    t = tamar[tamar > 0]
    df_tamar = pd.DataFrame({"Fecha": list(t.index), "Tamar": t.values * 100})  # en %, como app_BE
    return df_lec, df_cer, df_let, df_indice, df_tamar


def pares_cer(df_lec: pd.DataFrame, df_cer: pd.DataFrame) -> list[dict]:
    """Pares Lecap–LECER con el mismo vencimiento (como app_BE)."""
    pares = []
    for _, rl in df_lec.iterrows():
        vto = rl["Vencimiento"].date()
        for _, rc in df_cer[df_cer["Vencimiento"].dt.date == vto].iterrows():
            pares.append({"label": f"{rl['Ticker']} vs {rc['Ticker']} (Vto: {vto:%d/%m/%Y})",
                          "ticker_lec": rl["Ticker"], "ticker_cer": rc["Ticker"], "vencimiento": vto})
    return sorted(pares, key=lambda p: p["vencimiento"])
