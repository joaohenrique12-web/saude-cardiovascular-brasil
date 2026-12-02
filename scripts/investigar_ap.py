"""
Investiga os alertas de volume do SIH consolidado (AP 2023/2024, AC 2023, PB 2024).

Uso (no PyCharm): botão direito no arquivo -> Run 'investigar_ap'
Ou no terminal:   python scripts/investigar_ap.py
"""
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parent.parent
t = f"read_parquet('{RAIZ / 'data' / 'final' / 'sih_cv.parquet'}')"
casos = ("(uf_arquivo, ano_arquivo) IN (('AP',2022),('AP',2023),('AP',2024),"
         "('AC',2022),('AC',2023),('PB',2023),('PB',2024))")

print("1) Duplicados (mesmo número de AIH):")
duckdb.sql(f"""
    SELECT uf_arquivo, ano_arquivo, COUNT(*) AS total, COUNT(DISTINCT n_aih) AS aih_unicas
    FROM {t} WHERE {casos} GROUP BY 1, 2 ORDER BY 1, 2
""").show()

print("2) Ano da internação x ano do arquivo (cobrança atrasada?):")
duckdb.sql(f"""
    SELECT uf_arquivo, ano_arquivo, ano_internacao, COUNT(*) AS n
    FROM {t} WHERE {casos} GROUP BY 1, 2, 3 HAVING COUNT(*) > 200 ORDER BY 1, 2, 3
""").show(max_rows=100)

print("3) UF de residência dos pacientes:")
duckdb.sql(f"""
    SELECT uf_arquivo, ano_arquivo, uf_res, COUNT(*) AS n
    FROM {t} WHERE uf_arquivo IN ('AP', 'AC') AND ano_arquivo BETWEEN 2022 AND 2024
    GROUP BY 1, 2, 3 HAVING COUNT(*) > 100 ORDER BY 1, 2, 4 DESC
""").show(max_rows=100)

print("4) Grupos de CID no AP:")
duckdb.sql(f"""
    SELECT ano_arquivo, grupo_cid, COUNT(*) AS n
    FROM {t} WHERE uf_arquivo = 'AP' AND ano_arquivo BETWEEN 2022 AND 2024
    GROUP BY 1, 2 ORDER BY 1, 3 DESC
""").show(max_rows=100)