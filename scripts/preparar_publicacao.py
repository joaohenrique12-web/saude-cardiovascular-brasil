"""
Prepara as tabelas de resultados/ para publicação (GitHub / Streamlit Cloud).

Rodar da raiz do projeto, SEMPRE depois do rodar_final.py:
    python scripts/preparar_publicacao.py

O que faz:
  Em tabelas com coluna "pessoas" e colunas de porcentagem (pct_*), quando o valor
  exato revelaria um grupo de 1 a 9 pessoas — direto (ex.: 2% de 300 = 6) ou por
  subtração (ex.: 99,5% de 206 = 205, sobra 1) — troca a porcentagem pelo LIMITE
  que não revela o grupo:
      poucos no grupo        -> pct = 9/pessoas   (lido como "≤")
      poucos do outro lado   -> pct = (pessoas-9)/pessoas   (lido como "≥")
  A contagem correspondente (ex.: sem_cardio) vira vazia, e uma coluna
  prot_<pct> = True marca a linha protegida (o painel mostra ≥ / ≤ e barra listrada).

  Antes de alterar, guarda a correlação oferta × lacuna calculada com os valores
  exatos em resultados/oferta_correlacao.csv (o painel lê dali).

Pode rodar mais de uma vez: linhas já protegidas não mudam.
"""
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

RAIZ = Path(__file__).resolve().parent.parent
RES = RAIZ / "resultados"
MIN = 10
M = MIN - 1

ARQUIVOS = ["lacuna_por_uf_residencia.csv", "lacuna_por_regiao.csv", "lacuna_por_sexo.csv",
            "lacuna_por_faixa_etaria.csv", "lacuna_por_raca_cor.csv", "mentor_perfis.csv"]


def correlacao_oferta():
    """Spearman oferta × % sem cardiologista com os valores exatos (antes de proteger)."""
    lac, ofe = RES / "lacuna_por_uf_residencia.csv", RES / "oferta_cardiologistas_uf.csv"
    if not (lac.exists() and ofe.exists()):
        return
    lu = pd.read_csv(lac)
    if any(c.startswith("prot_") for c in lu.columns):
        print("  correlação: tabela já protegida; mantido oferta_correlacao.csv existente")
        return
    d = pd.read_csv(ofe).merge(lu.rename(columns={"uf_residencia": "uf"})[["uf", "pessoas", "pct_sem_cardio"]],
                               on="uf")
    for c in ["pessoas", "pct_sem_cardio", "cardiologistas_sus_100mil"]:
        d[c] = pd.to_numeric(d[c], errors="coerce")  # "<10" vira vazio
    d = d[d["pessoas"] >= 30].dropna(subset=["pct_sem_cardio"])
    r = spearmanr(d["cardiologistas_sus_100mil"], d["pct_sem_cardio"])
    pd.DataFrame([{"indicador": "pct_sem_cardio", "rho": round(float(r.statistic), 4),
                   "p": round(float(r.pvalue), 4), "ufs": len(d)}]).to_csv(RES / "oferta_correlacao.csv",
                                                                         index=False)
    print(f"  correlação salva: ρ = {r.statistic:.2f}, p = {r.pvalue:.3f}, {len(d)} UFs")


def proteger(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    n = pd.to_numeric(df["pessoas"], errors="coerce")
    alteradas = 0
    for c in [c for c in df.columns if c.startswith("pct_")]:
        flag = f"prot_{c}"
        ja = df[flag].astype(bool) if flag in df else pd.Series(False, index=df.index)
        pct = pd.to_numeric(df[c], errors="coerce")
        k = (pct * n / 100).round()
        baixo = k.between(1, M) & ~ja
        alto = (n - k).between(1, M) & ~ja
        novos = baixo | alto
        if not novos.any():
            if flag not in df:
                df[flag] = ja
            continue
        df.loc[baixo, c] = np.ceil(1000 * M / n[baixo]) / 10
        df.loc[alto, c] = np.floor(1000 * (n[alto] - M) / n[alto]) / 10
        cont = c[len("pct_"):]
        if cont in df:
            df[cont] = df[cont].astype(object)
            df.loc[novos, cont] = np.nan
        df[flag] = ja | novos
        alteradas += int(novos.sum())
    return df, alteradas


print("Preparando resultados/ para publicação")
correlacao_oferta()
for nome in ARQUIVOS:
    arq = RES / nome
    if not arq.exists():
        continue
    df = pd.read_csv(arq)
    if "pessoas" not in df:
        continue
    df, n = proteger(df)
    df.to_csv(arq, index=False)
    print(f"  {nome}: {n} valor(es) trocado(s) pelo limite" if n else f"  {nome}: ok")
print("Pronto. Rode de novo: python scripts/checar_publicacao.py")