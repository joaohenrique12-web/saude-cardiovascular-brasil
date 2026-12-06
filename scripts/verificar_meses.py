"""
CardioRadar — os últimos meses da base estão completos?
======================================================
Conta registros por mês (2024–2025) no SIH (internações) e no SIA (ambulatório),
para ver se há queda brusca no fim da série (dados ainda não consolidados).

Uso:
    python scripts/verificar_meses.py
"""
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402

con = duckdb.connect(str(cp.BANCO), read_only=True)
t = con.execute("""
    SELECT strftime(DATE_TRUNC('month', dt_atend), '%Y-%m') AS mes,
           COUNT(DISTINCT CASE WHEN base = 'sih_sp' THEN atendimento_id END) AS internacoes_sih,
           COUNT(DISTINCT CASE WHEN base = 'sih_sp' AND cidpri LIKE 'I50%' THEN atendimento_id END) AS internacoes_ic,
           COUNT(CASE WHEN base LIKE 'sia%' THEN 1 END) AS registros_sia,
           COUNT(CASE WHEN base LIKE 'sia%' AND LPAD(proc_id, 10, '0') IN ('0301010072', '0301010307')
                      THEN 1 END) AS consultas_especializadas
    FROM eventos
    WHERE dt_atend >= DATE '2024-01-01'
    GROUP BY 1 ORDER BY 1
""").df()
con.close()

media = t[t["mes"].between("2024-01", "2024-12")].mean(numeric_only=True)
for c in ["internacoes_sih", "internacoes_ic", "registros_sia", "consultas_especializadas"]:
    t[c + "_vs_2024"] = (100 * t[c] / media[c]).round(0).astype("Int64").astype(str) + "%"
print(t.to_string(index=False))
print("\n*_vs_2024 = volume do mês em relação à média mensal de 2024.")
print("Queda forte (ex.: < 70%) nos últimos meses = dados ainda incompletos.")