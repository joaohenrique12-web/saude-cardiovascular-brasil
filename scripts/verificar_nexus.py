"""
Verificações rápidas na base Nexus para o CardioPath + CardioRadar.
Usa o banco criado por carregar_nexus.py.

Uso:
    python scripts/verificar_nexus.py | tee verificacao_nexus.txt
"""
from pathlib import Path

import duckdb

BANCO = Path(__file__).resolve().parent.parent / "data" / "nexus" / "studyathon.duckdb"
CONSULTAS = ("0301010072", "0301010307")


def secao(titulo: str) -> None:
    print("\n" + "=" * 70 + f"\n{titulo}\n" + "=" * 70)


def mostrar(con, sql: str) -> None:
    print(con.sql(sql).to_df().to_string(index=False))


def main() -> None:
    con = duckdb.connect(str(BANCO), read_only=True)

    secao("1. TOP 25 PROCEDIMENTOS NO SIA (proc_id)")
    mostrar(con, """
        SELECT proc_id, ANY_VALUE(nm_proc_id) AS nome, ANY_VALUE(base) AS base,
               COUNT(*) AS registros, COUNT(DISTINCT patient_id) AS pacientes
        FROM eventos WHERE base LIKE 'sia%'
        GROUP BY 1 ORDER BY registros DESC LIMIT 25
    """)

    secao("2. CONSULTAS ESPECIALIZADAS (0301010072 / 0301010307)")
    mostrar(con, f"""
        SELECT proc_id, ANY_VALUE(nm_proc_id) AS nome, base,
               COUNT(*) AS registros, COUNT(DISTINCT patient_id) AS pacientes
        FROM eventos
        WHERE LPAD(proc_id, 10, '0') IN {CONSULTAS}
        GROUP BY proc_id, base ORDER BY registros DESC
    """)

    secao("3. PROFISSIONAIS (CBO) NAS CONSULTAS ESPECIALIZADAS - TOP 15")
    mostrar(con, f"""
        SELECT nm_cboprof, COUNT(*) AS registros, COUNT(DISTINCT patient_id) AS pacientes
        FROM eventos
        WHERE LPAD(proc_id, 10, '0') IN {CONSULTAS}
        GROUP BY 1 ORDER BY registros DESC LIMIT 15
    """)

    secao("4. INTERNAÇÕES POR INSUFICIÊNCIA CARDÍACA (SIH, CID principal I50)")
    mostrar(con, """
        SELECT ano_proc, COUNT(DISTINCT atendimento_id) AS internacoes,
               COUNT(DISTINCT patient_id) AS pacientes
        FROM eventos
        WHERE base = 'sih_sp' AND cidpri LIKE 'I50%'
        GROUP BY 1 ORDER BY 1
    """)

    secao("5. VALORES DA COLUNA morte (SIH)")
    mostrar(con, """
        SELECT morte, COUNT(DISTINCT atendimento_id) AS internacoes
        FROM eventos WHERE base = 'sih_sp' GROUP BY 1 ORDER BY 2 DESC
    """)

    secao("6. FORMATO DAS DATAS NO SIA (dia do mês em dt_atend)")
    mostrar(con, """
        SELECT base, EXTRACT(day FROM dt_atend) AS dia, COUNT(*) AS registros
        FROM eventos WHERE base IN ('sia_bi', 'sih_sp')
        GROUP BY 1, 2 ORDER BY 1, registros DESC LIMIT 10
    """)

    secao("7. SIGNIFICADO DAS BASES (amostra de grupo de procedimento)")
    mostrar(con, """
        SELECT base, ANY_VALUE(nm_grupo_proc_id) AS exemplo_grupo,
               COUNT(DISTINCT patient_id) AS pacientes
        FROM eventos GROUP BY 1 ORDER BY pacientes DESC
    """)
    con.close()


if __name__ == "__main__":
    main()