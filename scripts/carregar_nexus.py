"""
Cria o banco DuckDB da base Nexus Cardiometabólico (uma vez só) e
imprime um resumo da coorte.

Pré-requisito: os .parquet em data/nexus/
Uso:
    python scripts/carregar_nexus.py            # cria o banco (se não existir) + resumo
    python scripts/carregar_nexus.py --recriar  # apaga e recria o banco

Gera: data/nexus/studyathon.duckdb  (fica fora do Git, como os dados)
"""
import argparse
import time
from pathlib import Path

import duckdb

PASTA = Path(__file__).resolve().parent.parent / "data" / "nexus"
BANCO = PASTA / "studyathon.duckdb"


def secao(titulo: str) -> None:
    print("\n" + "=" * 70 + f"\n{titulo}\n" + "=" * 70)


def criar_banco(con: duckdb.DuckDBPyConnection) -> None:
    p = PASTA.as_posix()
    eventos = sorted(PASTA.glob("eventos_*.parquet"))
    if not eventos or not (PASTA / "pacientes.parquet").exists():
        raise SystemExit(f"Arquivos não encontrados em {PASTA}. "
                         "Confira se pacientes.parquet e eventos_*.parquet estão lá.")

    t = time.time()
    print("Criando tabela pacientes...")
    con.execute(f"CREATE OR REPLACE TABLE pacientes AS "
                f"SELECT * FROM read_parquet('{p}/pacientes.parquet')")
    print("Criando tabela eventos (pode levar 1-3 min)...")
    con.execute(f"CREATE OR REPLACE TABLE eventos AS "
                f"SELECT * FROM read_parquet('{p}/eventos_*.parquet', union_by_name=true)")
    if (PASTA / "peso_altura.parquet").exists():
        print("Criando tabela peso_altura...")
        con.execute(f"CREATE OR REPLACE TABLE peso_altura AS "
                    f"SELECT * FROM read_parquet('{p}/peso_altura.parquet')")
    print(f"Banco criado em {time.time() - t:.0f}s: {BANCO}")


def resumo(con: duckdb.DuckDBPyConnection) -> None:
    secao("TABELAS E LINHAS")
    for (tabela,) in con.sql("SHOW TABLES").fetchall():
        n = con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchall()[0][0]
        print(f"{tabela:15s} {n:>14,} linhas")

    for tabela in ("pacientes", "eventos"):
        secao(f"COLUNAS: {tabela}")
        print(con.sql(f"DESCRIBE {tabela}").to_df()[["column_name", "column_type"]].to_string(index=False))

    colunas = {c for (c,) in con.sql(
        "SELECT column_name FROM (DESCRIBE eventos)").fetchall()}

    if "grupo_cardiometabolico" in colunas:
        secao("PACIENTES POR GRUPO CARDIOMETABÓLICO (exemplo oficial)")
        print(con.sql("""
            SELECT grupo_cardiometabolico, COUNT(DISTINCT patient_id) AS pacientes
            FROM eventos WHERE grupo_cardiometabolico IS NOT NULL
            GROUP BY 1 ORDER BY 2 DESC
        """).to_df().to_string(index=False))

    if "base" in colunas:
        secao("REGISTROS POR BASE (SIA x SIH)")
        extra = ", COUNT(DISTINCT atendimento_id) AS atendimentos" if "atendimento_id" in colunas else ""
        print(con.sql(f"""
            SELECT base, COUNT(*) AS linhas{extra}, COUNT(DISTINCT patient_id) AS pacientes
            FROM eventos GROUP BY base ORDER BY linhas DESC
        """).to_df().to_string(index=False))

    # Procedimentos mais comuns no SIA (para achar as consultas especializadas)
    proc = next((c for c in sorted(colunas) if "proc" in c.lower() and "nome" not in c.lower()), None)
    nome = next((c for c in sorted(colunas) if "proc" in c.lower() and "nome" in c.lower()), None)
    if proc and "base" in colunas:
        secao(f"TOP 30 PROCEDIMENTOS NO SIA ({proc})")
        sel_nome = f", ANY_VALUE({nome}) AS nome" if nome else ""
        print(con.sql(f"""
            SELECT {proc} AS procedimento{sel_nome}, COUNT(*) AS registros,
                   COUNT(DISTINCT patient_id) AS pacientes
            FROM eventos WHERE base ILIKE 'sia%'
            GROUP BY 1 ORDER BY registros DESC LIMIT 30
        """).to_df().to_string(index=False))

        secao("CONSULTAS ESPECIALIZADAS USADAS NOS PÔSTERES (0301010072 / 0301010307)")
        print(con.sql(f"""
            SELECT CAST({proc} AS VARCHAR) AS procedimento, COUNT(*) AS registros,
                   COUNT(DISTINCT patient_id) AS pacientes
            FROM eventos
            WHERE CAST({proc} AS VARCHAR) IN ('0301010072', '301010072', '0301010307', '301010307')
            GROUP BY 1
        """).to_df().to_string(index=False))


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--recriar", action="store_true", help="apaga e recria o banco")
    args = a.parse_args()

    if args.recriar and BANCO.exists():
        BANCO.unlink()
    novo = not BANCO.exists()
    con = duckdb.connect(str(BANCO))
    if novo:
        criar_banco(con)
    else:
        print(f"Usando banco existente: {BANCO} (use --recriar para refazer)")
    resumo(con)
    con.close()


if __name__ == "__main__":
    main()