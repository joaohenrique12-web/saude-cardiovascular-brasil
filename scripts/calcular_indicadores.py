"""
Taxas padronizadas por idade + tabela de indicadores pronta para o sprint.

1) Baixa as Projeções da População do IBGE (Revisão 2024) por UF, sexo e
   grupo quinquenal de idade — série 2000–2070 já ajustada ao Censo 2022,
   sem o "degrau" de 2022 das estimativas municipais.
2) Cruza com SIM (óbitos) e SIH (internações) consolidados — só CV estrito.
3) Calcula, para UF / Região / Brasil × ano × sexo × grupo de CID:
     - óbitos, taxa bruta e taxa padronizada por idade (por 100 mil hab.)
     - internações, taxa bruta e padronizada, letalidade hospitalar,
       custo médio, permanência média e % com UTI
   Padronização direta, faixas de 5 anos (80+ agrupado), população-padrão =
   Brasil (ambos os sexos) no ano --ano-padrao (padrão 2022).

Entrada:  data/final/sim_cv.parquet, data/final/sih_cv.parquet (consolidar.py)
Saída:    data/final/pop_projecao_uf.parquet
          data/final/indicadores.parquet   <- use esta no notebook/dashboard
          data/final/indicadores.csv

Uso:
    pip install openpyxl          # só na primeira vez (leitura do Excel do IBGE)
    python scripts/calcular_indicadores.py
    python scripts/calcular_indicadores.py --ano-padrao 2010
    python scripts/calcular_indicadores.py --arquivo caminho/para/projecoes_2024_tab2_grupo_quinquenal.xlsx
"""
import argparse
import re
import urllib.request
from pathlib import Path

import duckdb
import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
FINAL = RAIZ / "data" / "final"
RAW = RAIZ / "data" / "raw" / "ibge"
URL_PROJ = ("https://ftp.ibge.gov.br/Projecao_da_Populacao/Projecao_da_Populacao_2024/"
            "projecoes_2024_tab2_grupo_quinquenal.xlsx")

UF_REGIAO = {
    "RO": "Norte", "AC": "Norte", "AM": "Norte", "RR": "Norte", "PA": "Norte", "AP": "Norte", "TO": "Norte",
    "MA": "Nordeste", "PI": "Nordeste", "CE": "Nordeste", "RN": "Nordeste", "PB": "Nordeste",
    "PE": "Nordeste", "AL": "Nordeste", "SE": "Nordeste", "BA": "Nordeste",
    "MG": "Sudeste", "ES": "Sudeste", "RJ": "Sudeste", "SP": "Sudeste",
    "PR": "Sul", "SC": "Sul", "RS": "Sul",
    "MS": "Centro-Oeste", "MT": "Centro-Oeste", "GO": "Centro-Oeste", "DF": "Centro-Oeste",
}
FAIXA_MAX = 80          # 80+ agrupado
TODAS = "Todas (CV estrito)"
TOTAL = "Total"


# ----------------------------------------------------------------------------- projeções IBGE
def baixar_projecoes(arquivo: Path | None) -> Path:
    if arquivo:
        return arquivo
    RAW.mkdir(parents=True, exist_ok=True)
    destino = RAW / Path(URL_PROJ).name
    if not destino.exists():
        print(f"Baixando projeções IBGE (Revisão 2024)...\n  {URL_PROJ}")
        req = urllib.request.Request(URL_PROJ, headers={"User-Agent": "study-a-thon-cardio/1.0"})
        with urllib.request.urlopen(req, timeout=300) as r:
            destino.write_bytes(r.read())
    return destino


def _sexo(valor) -> str | None:
    v = str(valor).strip().lower()
    if v.startswith(("mulher", "femin")):
        return "Feminino"
    if v.startswith(("homem", "homens", "mascul")):
        return "Masculino"
    return None  # "Ambos os sexos" e afins: recalculamos somando H + M


def _faixa(valor) -> int | None:
    m = re.search(r"\d+", str(valor))
    if not m or "total" in str(valor).lower():
        return None
    return min(int(m.group()) // 5 * 5, FAIXA_MAX)


def ler_projecoes(caminho: Path, anos: list[int]) -> pd.DataFrame:
    """Lê a tabela 2 (grupos quinquenais) em formato longo:
    colunas de identificação (idade, sexo, sigla...) + uma coluna por ano."""
    planilhas = pd.read_excel(caminho, header=None, sheet_name=None)
    partes = []
    for nome, bruto in planilhas.items():
        # acha a linha de cabeçalho: a que tem os anos como colunas
        linha_cab = None
        for i in range(min(len(bruto), 30)):
            valores = [str(x).strip().split(".")[0] for x in bruto.iloc[i].tolist()]
            if str(anos[0]) in valores and str(anos[-1]) in valores:
                linha_cab = i
                break
        if linha_cab is None:
            continue
        cab = [str(x).strip().split(".")[0] if pd.notna(x) else f"col{j}"
               for j, x in enumerate(bruto.iloc[linha_cab].tolist())]
        df = bruto.iloc[linha_cab + 1:].copy()
        df.columns = cab

        def achar(*chaves):
            return next((c for c in cab if any(k in c.upper() for k in chaves)), None)

        c_idade, c_sexo, c_sigla = achar("IDADE", "GRUPO", "ETÁRI"), achar("SEXO"), achar("SIGLA")
        if not (c_idade and c_sexo and c_sigla):
            continue
        anos_presentes = [str(a) for a in anos if str(a) in cab]
        df = df[[c_idade, c_sexo, c_sigla] + anos_presentes]
        df.columns = ["idade", "sexo", "uf"] + anos_presentes
        df["uf"] = df["uf"].astype(str).str.strip().str.upper()
        df = df[df["uf"].isin(UF_REGIAO)]
        df["sexo"] = df["sexo"].map(_sexo)
        df["faixa"] = df["idade"].map(_faixa)
        df = df.dropna(subset=["sexo", "faixa"])
        longo = df.melt(id_vars=["uf", "sexo", "faixa"], value_vars=anos_presentes,
                        var_name="ano", value_name="populacao")
        longo["ano"] = longo["ano"].astype(int)
        longo["populacao"] = pd.to_numeric(longo["populacao"], errors="coerce")
        partes.append(longo.dropna(subset=["populacao"]))
        print(f"  planilha '{nome}': {len(longo):,} linhas lidas")

    if not partes:
        print("\n❌ Não reconheci o formato do Excel do IBGE. Primeiras linhas da 1ª planilha:")
        primeira = next(iter(planilhas.values()))
        print(primeira.head(12).to_string())
        raise SystemExit("Cole essa saída no chat para ajustar o leitor.")

    pop = (pd.concat(partes).groupby(["uf", "sexo", "faixa", "ano"], as_index=False)["populacao"].sum())
    pop["faixa"] = pop["faixa"].astype(int)
    return pop


# ----------------------------------------------------------------------------- eventos SIM / SIH
def eventos(anos: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    sim, sih = FINAL / "sim_cv.parquet", FINAL / "sih_cv.parquet"
    a0, a1 = anos[0], anos[-1]
    faixa = f"LEAST(CAST(FLOOR(idade_anos / 5) * 5 AS INTEGER), {FAIXA_MAX})"
    ob = duckdb.sql(f"""
        SELECT uf_res AS uf, ano_obito AS ano, sexo, COALESCE({faixa}, -1) AS faixa, grupo_cid,
               COUNT(*) AS obitos
        FROM read_parquet('{sim}')
        WHERE cv_estrito AND uf_res IS NOT NULL AND ano_obito BETWEEN {a0} AND {a1}
        GROUP BY ALL
    """).df()
    it = duckdb.sql(f"""
        SELECT uf_res AS uf, ano_internacao AS ano, sexo, COALESCE({faixa}, -1) AS faixa, grupo_cid,
               COUNT(*)                                AS internacoes,
               SUM(CAST(obito_hospitalar AS INTEGER))  AS obitos_hosp,
               SUM(valor_total)                        AS valor_total,
               SUM(dias_permanencia)                   AS dias_perm,
               SUM(CAST(usou_uti AS INTEGER))          AS com_uti
        FROM read_parquet('{sih}')
        WHERE cv_estrito AND uf_res IS NOT NULL AND ano_internacao BETWEEN {a0} AND {a1}
        GROUP BY ALL
    """).df()
    return ob, it


# ----------------------------------------------------------------------------- agregações
def expandir(df: pd.DataFrame, valores: list[str], com_grupo: bool) -> pd.DataFrame:
    """Gera os níveis UF / Região / Brasil, o sexo 'Total' e o grupo 'Todas'."""
    df = df.copy()
    if com_grupo:
        todas = df.groupby(["uf", "ano", "sexo", "faixa"], as_index=False)[valores].sum()
        todas["grupo_cid"] = TODAS
        df = pd.concat([df, todas], ignore_index=True)
    chaves = ["uf", "ano", "faixa"] + (["grupo_cid"] if com_grupo else [])
    total = df.groupby(chaves, as_index=False)[valores].sum()
    total["sexo"] = TOTAL
    df = pd.concat([df, total], ignore_index=True)

    df["regiao"] = df["uf"].map(UF_REGIAO)
    chaves = ["ano", "sexo", "faixa"] + (["grupo_cid"] if com_grupo else [])
    niveis = [
        df.assign(nivel="UF", local=df["uf"]),
        df.groupby(["regiao"] + chaves, as_index=False)[valores].sum()
          .rename(columns={"regiao": "local"}).assign(nivel="Região"),
        df.groupby(chaves, as_index=False)[valores].sum().assign(nivel="Brasil", local="Brasil"),
    ]
    out = pd.concat(niveis, ignore_index=True)
    return out[["nivel", "local"] + chaves + valores]


def taxas(ev: pd.DataFrame, pop: pd.DataFrame, evento: str, pesos: pd.Series) -> pd.DataFrame:
    """Taxa bruta e padronizada (método direto) por 100 mil habitantes."""
    chaves = ["nivel", "local", "ano", "sexo", "grupo_cid"]
    pop_tot = pop.groupby(["nivel", "local", "ano", "sexo"], as_index=False)["populacao"].sum()

    bruta = ev.groupby(chaves, as_index=False)[evento].sum().merge(
        pop_tot, on=["nivel", "local", "ano", "sexo"], how="left")
    bruta[f"taxa_{evento}_bruta"] = 1e5 * bruta[evento] / bruta["populacao"]

    por_faixa = ev[ev["faixa"] >= 0].merge(pop, on=["nivel", "local", "ano", "sexo", "faixa"], how="inner")
    por_faixa = por_faixa[por_faixa["populacao"] > 0]
    por_faixa["parcela"] = (por_faixa[evento] / por_faixa["populacao"]) * por_faixa["faixa"].map(pesos)
    padr = por_faixa.groupby(chaves, as_index=False)["parcela"].sum().rename(
        columns={"parcela": f"taxa_{evento}_padronizada"})
    padr[f"taxa_{evento}_padronizada"] *= 1e5

    return bruta.merge(padr, on=chaves, how="left")


def main() -> None:
    p = argparse.ArgumentParser(description="Indicadores cardiovasculares com taxas padronizadas")
    p.add_argument("--anos", type=int, nargs=2, default=[2015, 2024], metavar=("INICIO", "FIM"))
    p.add_argument("--ano-padrao", type=int, default=2022, help="ano da população-padrão (Brasil)")
    p.add_argument("--arquivo", type=Path, help="xlsx das projeções já baixado (opcional)")
    a = p.parse_args()
    anos = list(range(a.anos[0], a.anos[1] + 1))
    anos_proj = sorted(set(anos) | {a.ano_padrao})

    # 1) população projetada
    caminho = baixar_projecoes(a.arquivo)
    print("Lendo projeções...")
    pop_uf = ler_projecoes(caminho, anos_proj)
    pop_uf.to_parquet(FINAL / "pop_projecao_uf.parquet", index=False)
    print("  Brasil (projeção revisada): " + " | ".join(
        f"{ano}: {pop_uf[pop_uf.ano == ano].populacao.sum() / 1e6:.1f} mi" for ano in (anos[0], 2022, anos[-1])
        if ano in pop_uf.ano.values))

    pop = expandir(pop_uf, ["populacao"], com_grupo=False)
    padrao = pop[(pop.nivel == "Brasil") & (pop.sexo == TOTAL) & (pop.ano == a.ano_padrao)]
    pesos = padrao.set_index("faixa")["populacao"]
    pesos = pesos / pesos.sum()
    pop = pop[pop.ano.isin(anos)]

    # 2) eventos
    print("Agregando óbitos (SIM) e internações (SIH)...")
    ob, it = eventos(anos)
    ob = expandir(ob, ["obitos"], com_grupo=True)
    it = expandir(it, ["internacoes", "obitos_hosp", "valor_total", "dias_perm", "com_uti"], com_grupo=True)

    # 3) taxas e indicadores
    t_ob = taxas(ob, pop, "obitos", pesos)
    t_it = taxas(it, pop, "internacoes", pesos)
    chaves = ["nivel", "local", "ano", "sexo", "grupo_cid"]
    extras = it.groupby(chaves, as_index=False)[["obitos_hosp", "valor_total", "dias_perm", "com_uti"]].sum()

    ind = (t_ob.merge(t_it.drop(columns="populacao"), on=chaves, how="outer")
                .merge(extras, on=chaves, how="left"))
    ind["populacao"] = ind["populacao"].fillna(ind.groupby(["nivel", "local", "ano", "sexo"])["populacao"]
                                               .transform("max"))
    ind["letalidade_hosp_pct"] = 100 * ind["obitos_hosp"] / ind["internacoes"]
    ind["valor_medio_aih"] = ind["valor_total"] / ind["internacoes"]
    ind["permanencia_media_dias"] = ind["dias_perm"] / ind["internacoes"]
    ind["pct_uti"] = 100 * ind["com_uti"] / ind["internacoes"]
    ind["pct_obitos_no_hospital"] = 100 * ind["obitos_hosp"] / ind["obitos"]
    ind = ind.drop(columns=["dias_perm", "com_uti"])
    for c in ind.columns:
        if c.startswith(("taxa_", "letalidade", "valor_medio", "permanencia", "pct_")):
            ind[c] = ind[c].round(2)
    ind = ind.sort_values(["nivel", "local", "ano", "sexo", "grupo_cid"]).reset_index(drop=True)

    ind.to_parquet(FINAL / "indicadores.parquet", index=False)
    ind.to_csv(FINAL / "indicadores.csv", index=False, encoding="utf-8-sig")

    # 4) resumo de conferência
    def ver(nivel, ano):
        return ind[(ind.nivel == nivel) & (ind.sexo == TOTAL) & (ind.grupo_cid == TODAS) & (ind.ano == ano)]

    br = ind[(ind.nivel == "Brasil") & (ind.sexo == TOTAL) & (ind.grupo_cid == TODAS)].set_index("ano")
    print(f"\nBrasil — mortalidade CV por 100 mil (padronizada pela pop. {a.ano_padrao}):")
    for ano, r in br.iterrows():
        print(f"  {ano}: bruta {r.taxa_obitos_bruta:6.1f} | padronizada {r.taxa_obitos_padronizada:6.1f} | "
              f"internações padr. {r.taxa_internacoes_padronizada:7.1f} | letalidade hosp. {r.letalidade_hosp_pct:4.1f}%")

    ult = anos[-1]
    reg = ver("Região", ult).sort_values("taxa_obitos_padronizada", ascending=False)
    print(f"\nRegiões em {ult} — bruta x padronizada (mortalidade CV por 100 mil):")
    for _, r in reg.iterrows():
        print(f"  {r.local:<13} bruta {r.taxa_obitos_bruta:6.1f}  ->  padronizada {r.taxa_obitos_padronizada:6.1f}")

    uf = ver("UF", ult).sort_values("taxa_obitos_padronizada", ascending=False)
    print(f"\nUFs em {ult} (padronizada) — 5 maiores: " +
          ", ".join(f"{r.local} {r.taxa_obitos_padronizada:.0f}" for _, r in uf.head(5).iterrows()))
    print(f"UFs em {ult} (padronizada) — 5 menores: " +
          ", ".join(f"{r.local} {r.taxa_obitos_padronizada:.0f}" for _, r in uf.tail(5).iterrows()))

    print(f"\n✅ {len(ind):,} linhas em {FINAL / 'indicadores.parquet'} (e .csv)")


if __name__ == "__main__":
    main()