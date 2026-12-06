"""
CardioRadar — análise de sobrevivência e reinternações recorrentes
==================================================================
Sugestão da mentoria: aproveitar todo o seguimento disponível (até 31/12/2025),
olhar o TEMPO até a reinternação por IC e as reinternações REPETIDAS.

Usa a mesma coorte, a mesma exposição (consulta nos 3 meses pós-alta) e o mesmo
marco temporal de scripts/cardiopath.py. Muda só o desfecho:
  - Tempo até a 1ª reinternação por IC após o marco (Kaplan-Meier + Cox).
    Censura: óbito hospitalar ou fim dos dados (31/12/2025).
  - Número de reinternações por IC no seguimento (taxa por pessoa-ano,
    Poisson robusta com offset do tempo de seguimento).

Saídas em resultados/ (só agregados; grupos < 10 pessoas suprimidos):
  sobrevida_resumo.txt, sobrevida_km.csv, sobrevida_km_consulta.png,
  sobrevida_km_cardio.png, sobrevida_modelos.csv

Uso:
    pip install lifelines matplotlib
    python scripts/cardiopath_sobrevida.py
"""
import sys
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import patsy
import statsmodels.api as sm
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.statistics import logrank_test

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402

warnings.filterwarnings("ignore")

FIM_DADOS = "2025-12-31"
DIAS_MES = 30.4375
SAIDA = cp.SAIDA
MIN_CELULA = cp.MIN_CELULA
resumo: list[str] = []


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


SQL_SEGUIMENTO = f"""
CREATE OR REPLACE TEMP TABLE seguimento AS
SELECT i.patient_id,
       MIN(CASE WHEN e.ic = 1 THEN e.adm END) AS dt_1a_reint_ic,
       MIN(CASE WHEN e.obito = 1 THEN e.alta END) AS dt_obito_hosp,
       COUNT(DISTINCT CASE WHEN e.ic = 1 THEN e.ep_num END) AS n_reint_ic,
       COUNT(DISTINCT e.ep_num) AS n_reint_qualquer
FROM indice i
LEFT JOIN episodios e
  ON e.patient_id = i.patient_id
 AND e.adm >= i.marco
 AND e.adm <= DATE '{FIM_DADOS}'
GROUP BY 1
"""


def construir() -> pd.DataFrame:
    con = duckdb.connect(str(cp.BANCO), read_only=True)
    con.execute("SET preserve_insertion_order = false")
    for comando in cp.SQL_COORTE.split(";"):
        if comando.strip():
            con.execute(comando)
    con.execute(SQL_SEGUIMENTO)
    df = con.execute("""
        SELECT a.*, s.dt_1a_reint_ic, s.dt_obito_hosp, s.n_reint_ic, s.n_reint_qualquer
        FROM analitica a LEFT JOIN seguimento s USING (patient_id)
    """).df()
    con.close()
    return df


def preparar_tempo(df: pd.DataFrame) -> pd.DataFrame:
    fim = pd.Timestamp(FIM_DADOS)
    marco = pd.to_datetime(df["marco"])
    reint = pd.to_datetime(df["dt_1a_reint_ic"])
    obito = pd.to_datetime(df["dt_obito_hosp"])
    # Óbito só conta como censura se vier antes da reinternação por IC
    obito_antes = obito.where(reint.isna() | (obito < reint))
    fim_seg = pd.concat([reint, obito_antes, pd.Series(fim, index=df.index)], axis=1).min(axis=1)
    df = df.copy()
    df["evento_ic"] = (reint.notna() & (reint <= fim_seg)).astype(int)
    df["meses"] = ((fim_seg - marco).dt.days / DIAS_MES).clip(lower=0.01)
    # Seguimento total para as taxas (até óbito hospitalar ou fim dos dados)
    fim_total = pd.concat([obito, pd.Series(fim, index=df.index)], axis=1).min(axis=1)
    df["anos_total"] = ((fim_total - marco).dt.days / 365.25).clip(lower=1 / 365.25)
    df["n_reint_ic"] = df["n_reint_ic"].fillna(0).astype(int)
    return df


def km(df: pd.DataFrame, exposicao: str, rotulos: dict, arquivo_png: str, titulo: str) -> pd.DataFrame:
    fig, ax = plt.subplots(figsize=(8, 5.5), dpi=150)
    tabelas = []
    pontos = np.arange(0, 39, 3)
    cores = {0: "#1B2A4A", 1: "#E8503A"}
    for valor, rotulo in rotulos.items():
        sub = df[df[exposicao] == valor]
        if len(sub) < MIN_CELULA:
            continue
        k = KaplanMeierFitter().fit(sub["meses"], sub["evento_ic"], label=f"{rotulo} (n={len(sub):,})".replace(",", "."))
        k.plot_survival_function(ax=ax, ci_show=True, color=cores.get(valor))
        surv = k.survival_function_at_times(pontos).values
        risco = [(sub["meses"] >= t).sum() for t in pontos]
        tabelas.append(pd.DataFrame({
            "exposicao": exposicao, "grupo": rotulo, "mes": pontos,
            "pct_sem_reinternacao": np.round(100 * surv, 1),
            "em_risco": [r if r >= MIN_CELULA else np.nan for r in risco],
        }))
    a, b = df[df[exposicao] == 1], df[df[exposicao] == 0]
    p = logrank_test(a["meses"], b["meses"], a["evento_ic"], b["evento_ic"]).p_value
    ax.set_title(titulo, fontsize=12, loc="left")
    ax.set_xlabel("Meses após o marco (fim da janela de 3 meses pós-alta)")
    ax.set_ylabel("Proporção sem reinternação por IC")
    ax.set_xlim(0, 36)
    piso = min([0.5] + [l.get_ydata().min() for l in ax.get_lines() if len(l.get_ydata())])
    ax.set_ylim(max(0.0, piso - 0.05), 1.0)
    ax.grid(alpha=0.3)
    ax.text(0.99, 0.02, f"Log-rank p = {p:.3f}", transform=ax.transAxes,
            ha="right", va="bottom", fontsize=9, color="gray")
    fig.tight_layout()
    fig.savefig(SAIDA / arquivo_png)
    plt.close(fig)
    t = pd.concat(tabelas, ignore_index=True)
    t["logrank_p"] = round(p, 4)
    return t


def cox(df: pd.DataFrame, exposicao: str, rotulo: str) -> dict | None:
    formula = f"{exposicao} + {cp.ajuste_valido(df)}"
    try:
        X = patsy.dmatrix(formula, df, return_type="dataframe").drop(columns="Intercept")
        X = X.loc[:, X.std() > 0]
        dados = pd.concat([X, df[["meses", "evento_ic"]]], axis=1)
        m = CoxPHFitter(penalizer=0.001).fit(dados, "meses", "evento_ic", robust=True)
        s = m.summary.loc[exposicao]
        return {"analise": rotulo, "modelo": "Cox (HR)", "estimativa": s["exp(coef)"],
                "ic95_inf": s["exp(coef) lower 95%"], "ic95_sup": s["exp(coef) upper 95%"],
                "p": s["p"], "n": len(dados), "eventos": int(dados["evento_ic"].sum())}
    except Exception as erro:  # noqa: BLE001
        log(f"  [aviso] Cox '{rotulo}' não convergiu: {erro}")
        return None


def taxa_recorrente(df: pd.DataFrame, exposicao: str, rotulo: str) -> dict | None:
    formula = f"n_reint_ic ~ {exposicao} + {cp.ajuste_valido(df)}"
    try:
        m = sm.GLM.from_formula(formula, data=df, family=sm.families.Poisson(),
                                offset=np.log(df["anos_total"])).fit(cov_type="HC0")
        b, (li, ls) = m.params[exposicao], m.conf_int().loc[exposicao]
        return {"analise": rotulo, "modelo": "Poisson c/ offset (razão de taxas)",
                "estimativa": np.exp(b), "ic95_inf": np.exp(li), "ic95_sup": np.exp(ls),
                "p": m.pvalues[exposicao], "n": int(m.nobs), "eventos": int(df["n_reint_ic"].sum())}
    except Exception as erro:  # noqa: BLE001
        log(f"  [aviso] taxa '{rotulo}' não convergiu: {erro}")
        return None


def figura_poster(df: pd.DataFrame, mod: pd.DataFrame) -> None:
    """Figura para o pôster: 2 painéis, corte em 30 meses, número em risco, HR ajustado."""
    def hr_txt(analise):
        sel = mod[mod["analise"] == analise] if not mod.empty else mod
        if sel.empty:
            return ""
        r = sel.iloc[0]
        return (f"HR ajustado {r.estimativa:.2f} (IC95% {r.ic95_inf:.2f}–{r.ic95_sup:.2f})"
                .replace(".", ","))

    paineis = [
        ("consulta", {0: "Sem consulta", 1: "Com consulta especializada"},
         "A. Consulta especializada (análise principal)",
         hr_txt("Tempo até 1ª reinternação IC: consulta")),
        ("cardio", {0: "Sem cardiologista", 1: "Com cardiologista"},
         "B. Cardiologista (exploratório)",
         hr_txt("Tempo até 1ª reinternação IC: cardiologista (exploratório)")),
    ]
    cores = {0: "#1B2A4A", 1: "#E8503A"}
    ticks = [0, 6, 12, 18, 24, 30]
    plt.rcParams.update({"font.size": 15})
    fig, eixos = plt.subplots(1, 2, figsize=(18, 8.5), dpi=300, sharey=True)
    for ax, (expo, rotulos, titulo, hr) in zip(eixos, paineis):
        linhas_risco = []
        for valor, rotulo in rotulos.items():
            sub = df[df[expo] == valor]
            k = KaplanMeierFitter().fit(sub["meses"], sub["evento_ic"],
                                        label=f"{rotulo} (n={len(sub):,})".replace(",", "."))
            k.plot_survival_function(ax=ax, ci_show=True, color=cores[valor], linewidth=2.5)
            risco = [(sub["meses"] >= t).sum() for t in ticks]
            risco = [f"{r:,}".replace(",", ".") if r >= MIN_CELULA else f"<{MIN_CELULA}" for r in risco]
            linhas_risco.append((rotulo, risco, cores[valor]))
        ax.set_xlim(0, 30)
        ax.set_xticks(ticks)
        ax.set_ylim(0.6, 1.0)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda v, _: f"{v:.2f}".replace(".", ",")))
        ax.tick_params(labelleft=True)
        ax.set_title(titulo, loc="left", fontsize=17, fontweight="bold")
        ax.set_xlabel("Meses após o fim da janela de 3 meses pós-alta")
        ax.grid(alpha=0.3)
        ax.legend(loc="upper right", fontsize=13, frameon=False)
        if hr:
            ax.text(0.02, 0.04, hr, transform=ax.transAxes, fontsize=14,
                    bbox=dict(boxstyle="round", facecolor="white", edgecolor="#cccccc"))
        # Tabela de número em risco
        ax.text(-0.02, -0.20, "Em risco", transform=ax.transAxes, ha="right",
                fontsize=12, fontweight="bold")
        for i, (rotulo, risco, cor) in enumerate(linhas_risco):
            y = -0.27 - 0.07 * i
            for t, r in zip(ticks, risco):
                ax.text(t / 30, y, r, transform=ax.transAxes, ha="center", fontsize=12, color=cor)
    eixos[0].set_ylabel("Proporção sem reinternação por IC")
    fig.suptitle("Tempo até a reinternação por insuficiência cardíaca após a alta",
                 x=0.01, ha="left", fontsize=19, fontweight="bold")
    fig.text(0.01, 0.005, "Kaplan-Meier com IC 95%. HR: modelo de Cox ajustado (idade, sexo, UF, "
             "período, UTI, duração da internação, uso prévio). Associação, não causalidade. "
             "Fonte: Nexus Cardiometabólico 2022–2025.", fontsize=11, color="gray")
    fig.subplots_adjust(left=0.07, right=0.98, top=0.88, bottom=0.30, wspace=0.22)
    fig.savefig(SAIDA / "poster_km_sobrevida.png")
    fig.savefig(SAIDA / "poster_km_sobrevida.pdf")
    plt.close(fig)
    plt.rcParams.update(plt.rcParamsDefault)


def main() -> None:
    log("CardioRadar — análise de sobrevivência (seguimento até 31/12/2025)")
    log("Construindo a coorte (1-3 min)...")
    df = cp.preparar(construir())
    df = preparar_tempo(df)

    log("\n" + "=" * 70)
    log("SEGUIMENTO")
    log("=" * 70)
    log(f"Pessoas: {len(df):,}")
    log(f"Seguimento mediano após o marco: {df['meses'].median():.1f} meses "
        f"(mín {df['meses'].min():.1f}, máx {df['meses'].max():.1f})")
    log(f"Com ≥1 reinternação por IC no seguimento: {df['evento_ic'].sum():,} "
        f"({100 * df['evento_ic'].mean():.1f}%)")

    # Distribuição do número de reinternações (1ª, 2ª, 3ª...)
    dist = df["n_reint_ic"].clip(upper=4).value_counts().sort_index()
    dist.index = [f"{i}" if i < 4 else "4+" for i in dist.index]
    tab = pd.DataFrame({"reinternacoes_ic": dist.index, "pessoas": dist.values})
    tab["pessoas"] = tab["pessoas"].apply(lambda v: v if v >= MIN_CELULA else f"<{MIN_CELULA}")
    log("\nNúmero de reinternações por IC no seguimento:")
    log(tab.to_string(index=False))
    tab.to_csv(SAIDA / "sobrevida_n_reinternacoes.csv", index=False)

    taxas = df.groupby("consulta").agg(eventos=("n_reint_ic", "sum"), pessoa_anos=("anos_total", "sum"))
    taxas["por_100_pessoa_ano"] = (100 * taxas["eventos"] / taxas["pessoa_anos"]).round(1)
    taxas.index = taxas.index.map({0: "Nenhuma", 1: "Ao menos um mês"})
    log("\nTaxa de reinternação por IC (por 100 pessoas-ano):")
    log(taxas.round(1).to_string())

    log("\n" + "=" * 70)
    log("KAPLAN-MEIER")
    log("=" * 70)
    km_cons = km(df, "consulta", {0: "Sem consulta", 1: "Com consulta especializada"},
                 "sobrevida_km_consulta.png", "Tempo até reinternação por IC — consulta pós-alta")
    km_card = km(df, "cardio", {0: "Sem cardiologista", 1: "Com cardiologista"},
                 "sobrevida_km_cardio.png", "Tempo até reinternação por IC — cardiologista pós-alta")
    km_tab = pd.concat([km_cons, km_card], ignore_index=True)
    km_tab.to_csv(SAIDA / "sobrevida_km.csv", index=False)
    log(km_tab[km_tab["mes"].isin([6, 12, 24, 36])].to_string(index=False))

    log("\n" + "=" * 70)
    log("MODELOS AJUSTADOS (mesmo ajuste do cardiopath.py)")
    log("=" * 70)
    linhas = [
        cox(df, "consulta", "Tempo até 1ª reinternação IC: consulta"),
        cox(df, "cardio", "Tempo até 1ª reinternação IC: cardiologista (exploratório)"),
        taxa_recorrente(df, "consulta", "Reinternações IC recorrentes: consulta"),
        taxa_recorrente(df, "cardio", "Reinternações IC recorrentes: cardiologista (exploratório)"),
    ]
    mod = pd.DataFrame([l for l in linhas if l])
    if not mod.empty:
        mod[["estimativa", "ic95_inf", "ic95_sup"]] = mod[["estimativa", "ic95_inf", "ic95_sup"]].round(3)
        mod["p"] = mod["p"].round(4)
        log(mod.to_string(index=False))
        mod.to_csv(SAIDA / "sobrevida_modelos.csv", index=False)
    log("\nHR/razão < 1 = menos reinternação. Associação, não causalidade.")
    figura_poster(df, mod)
    log("Figura do pôster: resultados/poster_km_sobrevida.png (e .pdf, vetorial)")

    (SAIDA / "sobrevida_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Resultados e gráficos salvos em {SAIDA}")


if __name__ == "__main__":
    main()