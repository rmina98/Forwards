"""Baja las series macro (BCRA) y las guarda en bcra.csv. Lo corre GitHub Actions todos los días.

Uso: python actualizar_macro.py [--desde AAAA-MM-DD]
"""
from __future__ import annotations

import argparse
from datetime import date

import datos_macro as dm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default="2024-01-01")
    a = ap.parse_args()
    nuevo = dm.descargar_bcra(date.fromisoformat(a.desde))
    df = dm.guardar_bcra(nuevo)
    for c in ["cer", "tamar", "badlar", "tc_mayorista", "reservas", "inflacion_mensual"]:
        s = df[c].dropna()
        print(f"{c:18s} último {s.index[-1]} = {s.iloc[-1]:,.4f}  ({len(s)} datos)")


if __name__ == "__main__":
    main()
