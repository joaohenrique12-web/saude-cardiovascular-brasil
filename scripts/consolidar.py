"""
Junta os 270 parquets do SIH e os 270 do SIM em uma base só por sistema,
padroniza tipos/códigos e gera um relatório de qualidade.

Entrada:  data/processed/sih/sih_cv_*.parquet   (saída do baixar_dados.py)
          data/processed/sim/sim_cv_*.parquet
Saída:    data/final/sih_cv.parquet
          data/final/sim_cv.parquet
          data/final/qualidade/*.csv   (contagens por UF/ano, nulos, faixas)

Uso:
    python scripts/consolidar.py              # SIH + SIM
    python scripts/consolidar.py --base sih   # só um deles

Coluna cv_estrito: False para I80–I89 (varizes, flebites, hemorroidas etc.).
Use WHERE cv_estrito nas análises principais — em 2023/2024 o AP teve um salto
de cirurgias eletivas de varizes que distorce comparações entre UFs.

Roda com DuckDB direto do disco, sem carregar tudo no pandas (cabe em 8 GB de RAM).
"""
import argparse
import time
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parent.parent
ENTRADA = RAIZ / "data" / "processed"
SAIDA = RAIZ / "data" / "final"
QUALIDADE = SAIDA / "qualidade"

# Código IBGE da UF (2 primeiros dígitos do município) -> sigla e região
UF_IBGE = {
    "11": ("RO", "Norte"), "12": ("AC", "Norte"), "13": ("AM", "Norte"), "14": ("RR", "Norte"),
    "15": ("PA", "Norte"), "16": ("AP", "Norte"), "17": ("TO", "Norte"),
    "21": ("MA", "Nordeste"), "22": ("PI", "Nordeste"), "23": ("CE", "Nordeste"),
    "24": ("RN", "Nordeste"), "25": ("PB", "Nordeste"), "26": ("PE", "Nordeste"),
    "27": ("AL", "Nordeste"), "28": ("SE", "Nordeste"), "29": ("BA", "Nordeste"),
    "31": ("MG", "Sudeste"), "32": ("ES", "Sudeste"), "33": ("RJ", "Sudeste"), "35": ("SP", "Sudeste"),
    "41": ("PR", "Sul"), "42": ("SC", "Sul"), "43": ("RS", "Sul"),
    "50": ("MS", "Centro-Oeste"), "51": ("MT", "Centro-Oeste"), "52": ("GO", "Centro-Oeste"),
    "53": ("DF", "Centro-Oeste"),
}


def sql_texto(col: str) -> str:
    """Coluna como texto limpo (sem espaços, vazio vira NULL)."""
    return f"NULLIF(TRIM(CAST({col} AS VARCHAR)), '')"


def sql_grupo_cid(cid: str) -> str:
    """Agrupa CID-10 I00–I99 em grupos clínicos usados em estudos cardiovasculares."""
    c3 = f"LEFT({cid}, 3)"
    return f"""
        CASE
            WHEN {c3} IN ('I21', 'I22')                THEN 'Infarto agudo do miocárdio'
            WHEN {c3} IN ('I20', 'I23', 'I24', 'I25')  THEN 'Outras doenças isquêmicas'
            WHEN {c3} BETWEEN 'I60' AND 'I69'          THEN 'Doenças cerebrovasculares (AVC)'
            WHEN {c3} = 'I50'                          THEN 'Insuficiência cardíaca'
            WHEN {c3} BETWEEN 'I10' AND 'I15'          THEN 'Doenças hipertensivas'
            WHEN {c3} BETWEEN 'I44' AND 'I49'          THEN 'Arritmias e distúrbios de condução'
            WHEN {c3} BETWEEN 'I00' AND 'I09'          THEN 'Febre reumática e cardiopatia reumática'
            WHEN {c3} BETWEEN 'I26' AND 'I28'          THEN 'Doença cardíaca pulmonar'
            WHEN {c3} BETWEEN 'I70' AND 'I79'          THEN 'Doenças das artérias'
            WHEN {c3} BETWEEN 'I80' AND 'I89'          THEN 'Doenças das veias e linfáticos'
            WHEN {c3} LIKE 'I%'                        THEN 'Outras doenças cardiovasculares'
        END"""


def criar_tabela_ufs(con: duckdb.DuckDBPyConnection) -> None:
    linhas = ", ".join(f"('{cod}', '{sig}', '{reg}')" for cod, (sig, reg) in UF_IBGE.items())
    con.execute(f"CREATE OR REPLACE TEMP TABLE ufs(cod_uf, uf, regiao) AS VALUES {linhas}")


def consolidar_sih(con: duckdb.DuckDBPyConnection) -> Path:
    arquivos = sorted((ENTRADA / "sih").glob("sih_cv_*.parquet"))
    arquivos = [a for a in arquivos if "PARCIAL" not in a.name]
    if not arquivos:
        raise SystemExit("Nenhum parquet do SIH encontrado em data/processed/sih/")
    compl = sorted((ENTRADA / "sih_complemento").glob("sih_cv_*.parquet"))
    print(f"SIH: {len(arquivos)} arquivos" + (f" + {len(compl)} de complemento (AIH cobradas com atraso)"
                                              if compl else ""))
    arquivos += compl
    lista = ", ".join(f"'{a}'" for a in arquivos)
    destino = SAIDA / "sih_cv.parquet"

    mun = f"LEFT(LPAD({sql_texto('MUNIC_RES')}, 6, '0'), 6)"
    mun_mov = f"LEFT(LPAD({sql_texto('MUNIC_MOV')}, 6, '0'), 6)"
    cid = f"UPPER({sql_texto('DIAG_PRINC')})"
    idade = f"TRY_CAST({sql_texto('IDADE')} AS INTEGER)"
    cod_idade = sql_texto("COD_IDADE")

    con.execute(f"""
        COPY (
            WITH base AS (
                SELECT * FROM read_parquet([{lista}], union_by_name = true)
            )
            SELECT
                -- identificação / tempo
                CAST(UF_ARQUIVO AS VARCHAR)                         AS uf_arquivo,
                CAST(ANO_ARQUIVO AS INTEGER)                        AS ano_arquivo,
                TRY_CAST({sql_texto('ANO_CMPT')} AS INTEGER)        AS ano_competencia,
                TRY_CAST({sql_texto('MES_CMPT')} AS INTEGER)        AS mes_competencia,
                {sql_texto('N_AIH')}                                AS n_aih,
                TRY_STRPTIME({sql_texto('DT_INTER')}, '%Y%m%d')::DATE AS dt_internacao,
                TRY_STRPTIME({sql_texto('DT_SAIDA')}, '%Y%m%d')::DATE AS dt_saida,
                YEAR(TRY_STRPTIME({sql_texto('DT_INTER')}, '%Y%m%d')) AS ano_internacao,

                -- paciente
                TRY_STRPTIME({sql_texto('NASC')}, '%Y%m%d')::DATE   AS dt_nascimento,
                CASE {cod_idade}
                    WHEN '4' THEN {idade}
                    WHEN '5' THEN 100 + {idade}
                    WHEN '2' THEN 0 WHEN '3' THEN 0
                    ELSE {idade}
                END                                                 AS idade_anos,
                CASE {sql_texto('SEXO')}
                    WHEN '1' THEN 'Masculino'
                    WHEN '2' THEN 'Feminino' WHEN '3' THEN 'Feminino'
                    ELSE 'Ignorado'
                END                                                 AS sexo,
                CASE LPAD({sql_texto('RACA_COR')}, 2, '0')
                    WHEN '01' THEN 'Branca' WHEN '02' THEN 'Preta' WHEN '03' THEN 'Parda'
                    WHEN '04' THEN 'Amarela' WHEN '05' THEN 'Indígena'
                    ELSE 'Sem informação'
                END                                                 AS raca_cor,
                {mun}                                               AS cod_mun_res,
                ur.uf                                               AS uf_res,
                ur.regiao                                           AS regiao_res,
                {mun_mov}                                           AS cod_mun_atend,
                um.uf                                               AS uf_atend,

                -- diagnóstico
                {cid}                                               AS cid_principal,
                LEFT({cid}, 3)                                      AS cid3,
                {sql_grupo_cid(cid)}                                AS grupo_cid,
                LEFT({cid}, 3) NOT BETWEEN 'I80' AND 'I89'          AS cv_estrito,
                UPPER({sql_texto('DIAG_SECUN')})                    AS cid_secundario,

                -- internação
                CASE {sql_texto('CAR_INT')}
                    WHEN '01' THEN 'Eletivo' WHEN '1' THEN 'Eletivo'
                    WHEN '02' THEN 'Urgência' WHEN '2' THEN 'Urgência'
                    ELSE 'Outros'
                END                                                 AS carater_internacao,
                {sql_texto('PROC_REA')}                             AS proc_realizado,
                {sql_texto('CNES')}                                 AS cnes,
                TRY_CAST({sql_texto('DIAS_PERM')} AS INTEGER)       AS dias_permanencia,
                TRY_CAST({sql_texto('UTI_MES_TO')} AS INTEGER)      AS dias_uti,
                COALESCE(TRY_CAST({sql_texto('UTI_MES_TO')} AS INTEGER), 0) > 0 AS usou_uti,
                {sql_texto('MORTE')} = '1'                          AS obito_hospitalar,
                TRY_CAST({sql_texto('VAL_TOT')} AS DOUBLE)          AS valor_total,
                TRY_CAST({sql_texto('VAL_UTI')} AS DOUBLE)          AS valor_uti
            FROM base
            LEFT JOIN ufs ur ON ur.cod_uf = LEFT({mun}, 2)
            LEFT JOIN ufs um ON um.cod_uf = LEFT({mun_mov}, 2)
        ) TO '{destino}' (FORMAT PARQUET, COMPRESSION ZSTD)
    """)
    return destino


def consolidar_sim(con: duckdb.DuckDBPyConnection) -> Path:
    arquivos = sorted((ENTRADA / "sim").glob("sim_cv_*.parquet"))
    if not arquivos:
        raise SystemExit("Nenhum parquet do SIM encontrado em data/processed/sim/")
    print(f"SIM: {len(arquivos)} arquivos")
    lista = ", ".join(f"'{a}'" for a in arquivos)
    destino = SAIDA / "sim_cv.parquet"

    mun = f"LEFT(LPAD({sql_texto('CODMUNRES')}, 6, '0'), 6)"
    mun_oc = f"LEFT(LPAD({sql_texto('CODMUNOCOR')}, 6, '0'), 6)"
    cid = f"UPPER(REPLACE(REPLACE({sql_texto('CAUSABAS')}, '*', ''), 'X', ''))"
    idade = f"LPAD({sql_texto('IDADE')}, 3, '0')"
    resto = f"TRY_CAST(RIGHT({idade}, 2) AS INTEGER)"
    dt_obito = f"TRY_STRPTIME(LPAD({sql_texto('DTOBITO')}, 8, '0'), '%d%m%Y')"

    con.execute(f"""
        COPY (
            WITH base AS (
                SELECT * FROM read_parquet([{lista}], union_by_name = true)
            )
            SELECT
                CAST(UF_ARQUIVO AS VARCHAR)                         AS uf_arquivo,
                CAST(ANO_ARQUIVO AS INTEGER)                        AS ano_arquivo,
                {dt_obito}::DATE                                    AS dt_obito,
                YEAR({dt_obito})                                    AS ano_obito,
                MONTH({dt_obito})                                   AS mes_obito,
                TRY_STRPTIME(LPAD({sql_texto('DTNASC')}, 8, '0'), '%d%m%Y')::DATE AS dt_nascimento,

                CASE LEFT({idade}, 1)
                    WHEN '4' THEN {resto}
                    WHEN '5' THEN 100 + {resto}
                    WHEN '0' THEN 0 WHEN '1' THEN 0 WHEN '2' THEN 0 WHEN '3' THEN 0
                END                                                 AS idade_anos,
                CASE {sql_texto('SEXO')}
                    WHEN '1' THEN 'Masculino' WHEN 'M' THEN 'Masculino'
                    WHEN '2' THEN 'Feminino'  WHEN 'F' THEN 'Feminino'
                    ELSE 'Ignorado'
                END                                                 AS sexo,
                CASE LTRIM({sql_texto('RACACOR')}, '0')
                    WHEN '1' THEN 'Branca' WHEN '2' THEN 'Preta' WHEN '3' THEN 'Amarela'
                    WHEN '4' THEN 'Parda'  WHEN '5' THEN 'Indígena'
                    ELSE 'Sem informação'
                END                                                 AS raca_cor,
                {sql_texto('ESC')}                                  AS escolaridade_cod,
                {sql_texto('ESTCIV')}                               AS estado_civil_cod,

                {mun}                                               AS cod_mun_res,
                ur.uf                                               AS uf_res,
                ur.regiao                                           AS regiao_res,
                {mun_oc}                                            AS cod_mun_ocor,
                CASE {sql_texto('LOCOCOR')}
                    WHEN '1' THEN 'Hospital' WHEN '2' THEN 'Outro estab. de saúde'
                    WHEN '3' THEN 'Domicílio' WHEN '4' THEN 'Via pública'
                    WHEN '5' THEN 'Outros' WHEN '6' THEN 'Aldeia indígena'
                    ELSE 'Ignorado'
                END                                                 AS local_ocorrencia,
                {sql_texto('CODESTAB')}                             AS cnes,
                CASE {sql_texto('ASSISTMED')} WHEN '1' THEN 'Sim' WHEN '2' THEN 'Não' ELSE 'Ignorado' END
                                                                    AS assistencia_medica,

                {cid}                                               AS cid_causa_basica,
                LEFT({cid}, 3)                                      AS cid3,
                {sql_grupo_cid(cid)}                                AS grupo_cid,
                LEFT({cid}, 3) NOT BETWEEN 'I80' AND 'I89'          AS cv_estrito,
                {sql_texto('LINHAA')}                               AS linha_a,
                {sql_texto('LINHAB')}                               AS linha_b,
                {sql_texto('LINHAC')}                               AS linha_c,
                {sql_texto('LINHAD')}                               AS linha_d,
                {sql_texto('LINHAII')}                              AS linha_ii
            FROM base
            LEFT JOIN ufs ur ON ur.cod_uf = LEFT({mun}, 2)
        ) TO '{destino}' (FORMAT PARQUET, COMPRESSION ZSTD)
    """)
    return destino


def relatorio_qualidade(con: duckdb.DuckDBPyConnection, base: str, arquivo: Path) -> None:
    """Gera CSVs de qualidade e imprime um resumo no terminal."""
    QUALIDADE.mkdir(parents=True, exist_ok=True)
    t = f"read_parquet('{arquivo}')"
    # anos dos arquivos principais (o complemento de cobrança atrasada fica fora do alerta)
    principais = sorted((ENTRADA / base).glob(f"{base}_cv_*.parquet"))
    ano_max = max(int(a.stem.split("_")[3]) for a in principais if "PARCIAL" not in a.name)

    # 1) contagem por UF x ano (detecta buracos e picos)
    con.execute(f"""
        COPY (
            PIVOT (SELECT uf_arquivo, ano_arquivo FROM {t})
            ON ano_arquivo USING COUNT(*) GROUP BY uf_arquivo ORDER BY uf_arquivo
        ) TO '{QUALIDADE / f"{base}_contagem_uf_ano.csv"}' (HEADER)
    """)

    # 2) % de nulos/ignorados por coluna
    colunas = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {t}").fetchall()]
    partes = []
    for c in colunas:
        partes.append(
            f"SELECT '{c}' AS coluna, "
            f"ROUND(100.0 * COUNT(*) FILTER (WHERE \"{c}\" IS NULL "
            f"OR CAST(\"{c}\" AS VARCHAR) IN ('Ignorado', 'Sem informação')) / COUNT(*), 2) AS pct_nulo_ou_ignorado "
            f"FROM {t}"
        )
    con.execute(f"COPY ({' UNION ALL '.join(partes)} ORDER BY 2 DESC) "
                f"TO '{QUALIDADE / f'{base}_nulos.csv'}' (HEADER)")

    # 3) distribuição por grupo de CID
    con.execute(f"""
        COPY (
            SELECT grupo_cid, COUNT(*) AS n, ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct
            FROM {t} GROUP BY 1 ORDER BY 2 DESC
        ) TO '{QUALIDADE / f"{base}_grupos_cid.csv"}' (HEADER)
    """)

    # resumo no terminal
    total, ufs, anos_min, anos_max, idade_med = con.execute(f"""
        SELECT COUNT(*), COUNT(DISTINCT uf_arquivo), MIN(ano_arquivo), MAX(ano_arquivo),
               ROUND(MEDIAN(idade_anos), 1)
        FROM {t}
    """).fetchone()
    print(f"  {base.upper()}: {total:,} registros | {ufs} UFs | {anos_min}–{anos_max} | "
          f"idade mediana {idade_med}")

    print("  Registros por ano:")
    for ano, n in con.execute(f"SELECT ano_arquivo, COUNT(*) FROM {t} GROUP BY 1 ORDER BY 1").fetchall():
        print(f"    {ano}: {n:,}")

    n_estrito = con.execute(f"SELECT COUNT(*) FILTER (WHERE cv_estrito) FROM {t}").fetchone()[0]
    print(f"  CV estrito (sem I80–I89): {n_estrito:,} ({100 * n_estrito / total:.1f}%)")

    # alerta de buracos/picos: UF/ano fora de 50%–150% da mediana da UF (só CV estrito)
    suspeitos = con.execute(f"""
        WITH c AS (SELECT uf_arquivo, ano_arquivo, COUNT(*) n FROM {t}
                   WHERE cv_estrito AND ano_arquivo <= {ano_max} GROUP BY 1, 2),
             m AS (SELECT uf_arquivo, MEDIAN(n) med FROM c GROUP BY 1)
        SELECT c.uf_arquivo, c.ano_arquivo, c.n, m.med FROM c JOIN m USING (uf_arquivo)
        WHERE c.n < 0.5 * m.med OR c.n > 1.5 * m.med ORDER BY 1, 2
    """).fetchall()
    if suspeitos:
        print("  ⚠️  UF/ano com volume muito fora do normal no CV estrito (conferir):")
        for uf, ano, n, med in suspeitos:
            print(f"    {uf} {ano}: {n:,} (mediana da UF: {med:,.0f})")
    else:
        print("  ✅ CV estrito: nenhuma UF/ano com volume muito fora do normal")

    sem_uf = con.execute(f"SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE uf_res IS NULL) / COUNT(*), 2) "
                         f"FROM {t}").fetchone()[0]
    sem_idade = con.execute(f"SELECT ROUND(100.0 * COUNT(*) FILTER (WHERE idade_anos IS NULL) / COUNT(*), 2) "
                            f"FROM {t}").fetchone()[0]
    print(f"  Sem município de residência válido: {sem_uf}% | sem idade: {sem_idade}%")


def main() -> None:
    p = argparse.ArgumentParser(description="Consolida SIH e SIM cardiovasculares")
    p.add_argument("--base", choices=["sih", "sim", "ambos"], default="ambos")
    p.add_argument("--memoria", default="4GB", help="limite de RAM do DuckDB (padrão 4GB)")
    a = p.parse_args()

    SAIDA.mkdir(parents=True, exist_ok=True)
    tmp = SAIDA / ".duckdb_tmp"
    tmp.mkdir(exist_ok=True)

    con = duckdb.connect()
    con.execute(f"SET memory_limit = '{a.memoria}'")
    con.execute(f"SET temp_directory = '{tmp}'")
    con.execute("SET preserve_insertion_order = false")
    criar_tabela_ufs(con)

    inicio = time.time()
    if a.base in ("sih", "ambos"):
        t = time.time()
        arq = consolidar_sih(con)
        print(f"  -> {arq} ({arq.stat().st_size / 1e6:.0f} MB, {time.time() - t:.0f}s)")
        relatorio_qualidade(con, "sih", arq)
    if a.base in ("sim", "ambos"):
        t = time.time()
        arq = consolidar_sim(con)
        print(f"  -> {arq} ({arq.stat().st_size / 1e6:.0f} MB, {time.time() - t:.0f}s)")
        relatorio_qualidade(con, "sim", arq)

    print(f"\n✅ Pronto em {time.time() - inicio:.0f}s. Relatórios em: {QUALIDADE}")


if __name__ == "__main__":
    main()