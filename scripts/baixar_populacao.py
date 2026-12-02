"""
Baixa a população residente por município (2015–2024) da API SIDRA do IBGE
e gera as bases de denominador para calcular taxas por 100 mil habitantes.

Fontes (SIDRA/IBGE):
  - 2015–2021 e 2024: Estimativas da População (tabela 6579, variável 9324)
  - 2022: Censo Demográfico 2022 (tabela 4709, variável 93)
  - 2023: não há estimativa municipal oficial -> interpolação linear 2022–2024
  Se algum ano não vier da API, ele é preenchido por interpolação/repetição e
  marcado na coluna `fonte`.

Saída:
  data/final/populacao_municipio.parquet  (cod_mun6, cod_mun7, municipio, uf, regiao, ano, populacao, fonte)
  data/final/populacao_uf.parquet         (uf, regiao, ano, populacao)

Uso:
  python scripts/baixar_populacao.py
  python scripts/baixar_populacao.py --anos 2015 2024   # intervalo
"""
import argparse
import json
import time
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "data" / "final"
CACHE = RAIZ / "data" / "raw" / "ibge"

API = "https://apisidra.ibge.gov.br/values/t/{tabela}/n6/all/v/{variavel}/p/{ano}"
FONTES = {  # ano -> (tabela, variável, descrição)
    2022: (4709, 93, "Censo 2022"),
}
ESTIMATIVA = (6579, 9324, "Estimativa IBGE")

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


def baixar_json(url: str, tentativas: int = 4) -> list[dict]:
    ultimo = None
    for i in range(1, tentativas + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "study-a-thon-cardio/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as erro:  # noqa: BLE001
            ultimo = erro
            time.sleep(5 * i)
    raise RuntimeError(f"falha ao acessar {url}: {ultimo}")


def parse_sidra(dados: list[dict], ano: int, fonte: str) -> pd.DataFrame:
    """A 1ª linha da resposta é o cabeçalho; acha a coluna do código do município por ele."""
    if not dados or len(dados) < 2:
        return pd.DataFrame()
    cab = dados[0]
    col_cod = next(k for k, v in cab.items() if k.endswith("C") and "Município" in v)
    col_nome = col_cod[:-1] + "N"
    linhas = []
    for d in dados[1:]:
        valor = str(d.get("V", "")).strip()
        if not valor.isdigit():  # "-", "...", "X" = sem dado
            continue
        cod7 = str(d[col_cod]).strip()
        linhas.append({
            "cod_mun7": cod7,
            "cod_mun6": cod7[:6],
            "municipio": str(d[col_nome]).rsplit(" - ", 1)[0],
            "ano": ano,
            "populacao": int(valor),
            "fonte": fonte,
        })
    return pd.DataFrame(linhas)


def baixar_ano(ano: int) -> pd.DataFrame:
    CACHE.mkdir(parents=True, exist_ok=True)
    arq = CACHE / f"pop_{ano}.parquet"
    if arq.exists():
        return pd.read_parquet(arq)
    tabela, variavel, fonte = FONTES.get(ano, ESTIMATIVA)
    url = API.format(tabela=tabela, variavel=variavel, ano=ano)
    try:
        df = parse_sidra(baixar_json(url), ano, fonte)
    except Exception as erro:  # noqa: BLE001
        print(f"  {ano}: não veio da API ({str(erro)[:120]})")
        return pd.DataFrame()
    if df.empty:
        print(f"  {ano}: API respondeu sem dados")
        return df
    df.to_parquet(arq, index=False)
    return df


def completar_anos(df: pd.DataFrame, anos: list[int]) -> pd.DataFrame:
    """Preenche anos sem dado oficial por interpolação linear por município
    (ou repete o ano mais próximo nas pontas)."""
    largo = df.pivot_table(index="cod_mun7", columns="ano", values="populacao", aggfunc="first")
    faltando = [a for a in anos if a not in largo.columns]
    for a in faltando:
        largo[a] = pd.NA
    largo = largo[sorted(largo.columns)].astype("Float64")
    preenchido = largo.T.interpolate(method="index", limit_direction="both").T.round().astype("Int64")

    longo = preenchido.reset_index().melt(id_vars="cod_mun7", var_name="ano", value_name="populacao")
    longo["ano"] = longo["ano"].astype(int)
    oficiais = df[["cod_mun7", "ano", "fonte"]]
    longo = longo.merge(oficiais, on=["cod_mun7", "ano"], how="left")
    longo["fonte"] = longo["fonte"].fillna("Interpolado")
    nomes = df.sort_values("ano").drop_duplicates("cod_mun7", keep="last")[["cod_mun7", "cod_mun6", "municipio"]]
    return longo.merge(nomes, on="cod_mun7", how="left")


def main() -> None:
    p = argparse.ArgumentParser(description="População municipal IBGE para taxas")
    p.add_argument("--anos", type=int, nargs=2, default=[2015, 2024], metavar=("INICIO", "FIM"))
    a = p.parse_args()
    anos = list(range(a.anos[0], a.anos[1] + 1))

    print(f"Baixando população {anos[0]}–{anos[-1]} da API SIDRA/IBGE...")
    partes = []
    for ano in anos:
        if ano == 2023:
            print("  2023: sem estimativa municipal oficial -> será interpolado (2022–2024)")
            continue
        df = baixar_ano(ano)
        if not df.empty:
            print(f"  {ano}: {len(df):,} municípios | Brasil = {df['populacao'].sum():,} ({df['fonte'].iat[0]})")
            partes.append(df)
    if not partes:
        raise SystemExit("Nenhum ano baixado. Confira sua conexão com apisidra.ibge.gov.br")

    pop = completar_anos(pd.concat(partes, ignore_index=True), anos)
    pop["uf"] = pop["cod_mun7"].str[:2].map(lambda c: UF_IBGE.get(c, (None, None))[0])
    pop["regiao"] = pop["cod_mun7"].str[:2].map(lambda c: UF_IBGE.get(c, (None, None))[1])
    pop = pop[["cod_mun6", "cod_mun7", "municipio", "uf", "regiao", "ano", "populacao", "fonte"]]
    pop = pop.sort_values(["ano", "cod_mun7"]).reset_index(drop=True)

    SAIDA.mkdir(parents=True, exist_ok=True)
    pop.to_parquet(SAIDA / "populacao_municipio.parquet", index=False)
    pop_uf = pop.groupby(["uf", "regiao", "ano"], as_index=False)["populacao"].sum()
    pop_uf.to_parquet(SAIDA / "populacao_uf.parquet", index=False)

    print("\nBrasil por ano:")
    resumo = pop.groupby("ano").agg(populacao=("populacao", "sum"),
                                    fonte=("fonte", lambda s: s.mode().iat[0]))
    for ano, linha in resumo.iterrows():
        print(f"  {ano}: {int(linha.populacao):>12,}  ({linha.fonte})")

    # Teste rápido: taxa de mortalidade CV (estrito) por 100 mil, por região, no último ano
    sim = SAIDA / "sim_cv.parquet"
    if sim.exists():
        ultimo = anos[-1]
        print(f"\nTeste do cruzamento — mortalidade CV por 100 mil hab., {ultimo} (taxa bruta):")
        duckdb.sql(f"""
            WITH ob AS (
                SELECT regiao_res AS regiao, COUNT(*) AS obitos
                FROM read_parquet('{sim}')
                WHERE cv_estrito AND ano_obito = {ultimo} GROUP BY 1
            ),
            po AS (SELECT regiao, SUM(populacao) AS populacao FROM pop_uf WHERE ano = {ultimo} GROUP BY 1)
            SELECT ob.regiao, ob.obitos, po.populacao,
                   ROUND(100000.0 * ob.obitos / po.populacao, 1) AS taxa_100mil
            FROM ob JOIN po USING (regiao) ORDER BY taxa_100mil DESC
        """).show()

    print(f"✅ Salvo em {SAIDA / 'populacao_municipio.parquet'} e {SAIDA / 'populacao_uf.parquet'}")


if __name__ == "__main__":
    main()