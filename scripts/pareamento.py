"""
CardioRadar — sensibilidade por pareamento por escore de propensão (pedido do mentor)
===================================================================================
Coorte de coorte (expostos × não expostos), não caso-controle:
  - Exposição: consulta especializada (e, separado, cardiologista) nos 3 meses
    após o mês da alta da 1ª internação por IC.
  - Escore de propensão: regressão logística com o que se sabe ATÉ A ALTA
    (idade, sexo, UF, período, UTI, duração, custo, internações e atendimentos
    ambulatoriais nos 6 meses antes, uso prévio de consulta/cardiologista,
    diálise, medicamento especializado, comorbidades, histórico pré-2022).
  - Pareamento 1:1, vizinho mais próximo no logit do escore, sem reposição,
    caliper = 0,2 desvio-padrão do logit.
  - Equilíbrio: diferença padronizada (SMD) antes e depois (meta |SMD| < 0,1).
  - Desfecho: reinternação por IC em 6 meses após o marco.
    RR no pareado (Poisson, erro agrupado por par) e RR "duplamente robusto"
    (pareado + mesmo ajuste da análise principal).

Mesma coorte da análise principal (cardiopath.COORTE, padrão V1 = 17.885).

Saídas agregadas: resultados/pareamento_smd.csv, pareamento_rr.csv,
                  pareamento_smd.png, pareamento_resumo.txt
Uso:
    python scripts/pareamento.py
"""
import sys
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import statsmodels.api as sm  # noqa: E402
import statsmodels.formula.api as smf  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402
import analises_mentor as am  # noqa: E402
import analises_yvna as ay  # noqa: E402

warnings.filterwarnings("ignore")
SAIDA = cp.SAIDA
SEED = 42
CALIPER_DP = 0.2
MIN_EVENTOS = 10
resumo: list[str] = []

NUMERICAS = {
    "idade": "Idade (anos)",
    "log_dias": "Dias de internação (log)",
    "log_custo": "Custo da internação (log)",
    "log_int_prev": "Internações nos 6 meses antes (log)",
    "int_prev_total": "Internações anteriores desde 2022",
    "meses_sia_6m": "Meses com atendimento ambulatorial (6m antes)",
    "grupos_cm_antes_2022": "Grupos cardiometabólicos antes de 2022",
}
BINARIAS = {
    "masculino": "Sexo masculino",
    "uti": "Passou pela UTI",
    "consulta_prev_6m": "Consulta especializada (6m antes)",
    "cardio_prev_6m": "Cardiologista (6m antes)",
    "dialise_6m": "Diálise (6m antes)",
    "medic_especializado_6m": "Medicamento especializado (6m antes)",
    "dx_diabetes": "Diabetes",
    "dx_hipertensao": "Hipertensão",
    "dx_isquemica": "Doença isquêmica",
    "dx_fa": "Fibrilação atrial",
    "dx_avc": "AVC",
    "dx_renal": "Doença renal crônica",
    "dx_obesidade": "Obesidade",
    "dx_dpoc": "DPOC",
}


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


def secao(t: str) -> None:
    log("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


# ============================================================================
# Matriz de covariáveis
# ============================================================================
def matriz(c: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    d = c.copy()
    d["masculino"] = d["sexo"].astype(str).str.upper().str.startswith("M").astype(int)
    nomes = {**NUMERICAS, **BINARIAS}
    cols = [k for k in nomes if k in d]
    X = d[cols].astype(float).fillna(0)
    # UF (as com menos de 30 pessoas viram "outras") e ano da alta como indicadoras
    uf = d["uf_residencia"].astype(str)
    contagem = uf.value_counts()
    uf = uf.where(uf.map(contagem) >= 30, "Outras UFs")
    for valor in sorted(uf.unique())[1:]:
        X[f"uf_{valor}"] = (uf == valor).astype(float)
        nomes[f"uf_{valor}"] = f"UF: {valor}"
    ano = d["ano_alta"].astype(int)
    for valor in sorted(ano.unique())[1:]:
        X[f"ano_{valor}"] = (ano == valor).astype(float)
        nomes[f"ano_{valor}"] = f"Alta em {valor}"
    X = X.loc[:, X.std() > 0]
    return X, nomes


def smd(X: pd.DataFrame, t: np.ndarray) -> pd.Series:
    a, b = X[t == 1], X[t == 0]
    dp = np.sqrt((a.var() + b.var()) / 2).replace(0, np.nan)
    return ((a.mean() - b.mean()) / dp).fillna(0)


# ============================================================================
# Pareamento 1:1 guloso no logit, sem reposição, com caliper
# ============================================================================
def parear(logit: np.ndarray, t: np.ndarray, caliper: float, seed: int = SEED, k: int = 1) -> list[tuple[int, int]]:
    """Vizinho mais próximo no logit, sem reposição, caliper; k controles por exposto (k rodadas)."""
    rng = np.random.default_rng(seed)
    idx_t = np.flatnonzero(t == 1)
    idx_c = np.flatnonzero(t == 0)
    ordem_c = idx_c[np.argsort(logit[idx_c], kind="stable")]
    lc = logit[ordem_c]
    usado = np.zeros(len(ordem_c), dtype=bool)
    pares = []
    for _ in range(k):
        for i in rng.permutation(idx_t):
            pos = np.searchsorted(lc, logit[i])
            esq = pos - 1
            while esq >= 0 and usado[esq]:
                esq -= 1
            dir_ = pos
            while dir_ < len(lc) and usado[dir_]:
                dir_ += 1
            candidatos = [(abs(logit[i] - lc[j]), j) for j in (esq, dir_) if 0 <= j < len(lc)]
            if not candidatos:
                continue
            dist, melhor = min(candidatos)
            if dist <= caliper:
                usado[melhor] = True
                pares.append((i, ordem_c[melhor]))
    return pares


def escore(X: pd.DataFrame, t: np.ndarray) -> np.ndarray:
    Xs = (X - X.mean()) / X.std().replace(0, 1)
    ps = LogisticRegression(max_iter=5000, C=1e4).fit(Xs, t).predict_proba(Xs)[:, 1]
    ps = np.clip(ps, 1e-6, 1 - 1e-6)
    return np.log(ps / (1 - ps))


def amostra_pareada(c: pd.DataFrame, pares: list) -> pd.DataFrame:
    """Expostos (uma vez cada) + controles; 'par' = id do exposto (erro agrupado por conjunto pareado)."""
    expostos = sorted({i for i, _ in pares})
    m_t = c.iloc[expostos].copy()
    m_t["par"] = expostos
    m_c = c.iloc[[j for _, j in pares]].copy()
    m_c["par"] = [i for i, _ in pares]
    return pd.concat([m_t, m_c], ignore_index=True)


def poisson_rr(df: pd.DataFrame, expo: str, formula_extra: str, grupos) -> tuple:
    formula = f"reint_ic_6m ~ {expo}" + (f" + {formula_extra}" if formula_extra else "")
    m = smf.glm(formula, data=df, family=sm.families.Poisson()).fit(
        cov_type="cluster", cov_kwds={"groups": grupos})
    b, (li, ls) = m.params[expo], m.conf_int().loc[expo]
    return round(np.exp(b), 3), round(np.exp(li), 3), round(np.exp(ls), 3), round(m.pvalues[expo], 4)


def analisar(c: pd.DataFrame, expo: str, rotulo: str, X: pd.DataFrame, nomes: dict) -> tuple:
    secao(f"PAREAMENTO — {rotulo}")
    t = c[expo].to_numpy().astype(int)
    Xs = (X - X.mean()) / X.std()
    ps_mod = LogisticRegression(max_iter=5000, C=1e4).fit(Xs, t)
    ps = np.clip(ps_mod.predict_proba(Xs)[:, 1], 1e-6, 1 - 1e-6)
    logit = np.log(ps / (1 - ps))
    caliper = CALIPER_DP * logit.std()
    pares = parear(logit, t, caliper)
    log(f"Expostos: {t.sum():,} | não expostos: {(t == 0).sum():,}")
    log(f"Escore de propensão — expostos: mediana {np.median(ps[t == 1]):.3f} "
        f"(p5–p95 {np.percentile(ps[t == 1], 5):.3f}–{np.percentile(ps[t == 1], 95):.3f}); "
        f"não expostos: mediana {np.median(ps[t == 0]):.3f} "
        f"(p5–p95 {np.percentile(ps[t == 0], 5):.3f}–{np.percentile(ps[t == 0], 95):.3f})")
    log(f"Pares formados: {len(pares):,} ({100 * len(pares) / t.sum():.1f}% dos expostos; "
        f"caliper {caliper:.3f} no logit)")

    sel_t = [p[0] for p in pares]
    sel_c = [p[1] for p in pares]
    idx = np.array(sel_t + sel_c)
    par = np.concatenate([np.arange(len(pares)), np.arange(len(pares))])
    antes = smd(X, t)
    depois = smd(X.iloc[idx].reset_index(drop=True), t[idx])
    tab = pd.DataFrame({"variavel": [nomes.get(k, k) for k in X.columns], "codigo": X.columns,
                        "smd_antes": antes.values.round(3), "smd_depois": depois.values.round(3)})
    tab["exposicao"] = rotulo
    log(f"|SMD| máximo: antes {antes.abs().max():.3f} → depois {depois.abs().max():.3f}")
    log(f"Variáveis com |SMD| ≥ 0,1: antes {(antes.abs() >= 0.1).sum()} → depois {(depois.abs() >= 0.1).sum()}")
    mostrar = tab.reindex(tab["smd_antes"].abs().sort_values(ascending=False).index).head(15)
    log("\nMaiores desequilíbrios antes do pareamento (SMD = diferença padronizada):")
    log(mostrar[["variavel", "smd_antes", "smd_depois"]].to_string(index=False))

    m = c.iloc[idx].reset_index(drop=True).copy()
    m["par"] = par
    linhas = []
    for nome, df_, extra, grupos in [
        ("Análise principal (regressão, coorte toda)", c, am.ajuste_valido(c, am.AJUSTE_EP), c["patient_id"]),
        ("Pareado (só a exposição)", m, "", m["par"]),
        ("Pareado + ajuste (duplamente robusto)", m, am.ajuste_valido(m, am.AJUSTE_EP), m["par"]),
    ]:
        try:
            rr, li, ls, p = poisson_rr(df_, expo, extra, grupos)
        except Exception as erro:  # noqa: BLE001
            log(f"  [aviso] {nome}: {erro}")
            continue
        n_exp = int(df_[expo].sum())
        linhas.append({"exposicao": rotulo, "analise": nome, "n": len(df_), "expostos": n_exp,
                       "reint_expostos_pct": round(100 * df_.loc[df_[expo] == 1, "reint_ic_6m"].mean(), 1),
                       "reint_nao_expostos_pct": round(100 * df_.loc[df_[expo] == 0, "reint_ic_6m"].mean(), 1),
                       "rr": rr, "ic95_inf": li, "ic95_sup": ls, "p": p})
    r = pd.DataFrame(linhas)
    log("\nRisco relativo de reinternação por IC em 6 meses:")
    log(r[["analise", "n", "reint_expostos_pct", "reint_nao_expostos_pct", "rr", "ic95_inf", "ic95_sup", "p"]]
        .to_string(index=False))
    return tab, r


def love_plot(tabs: list[pd.DataFrame]) -> None:
    fig, eixos = plt.subplots(1, len(tabs), figsize=(8 * len(tabs), 12), sharey=False)
    eixos = np.atleast_1d(eixos)
    for ax, tab in zip(eixos, tabs):
        t = tab[~tab["codigo"].str.startswith(("uf_", "ano_"))].copy()
        t = t.reindex(t["smd_antes"].abs().sort_values().index)
        y = np.arange(len(t))
        ax.scatter(t["smd_antes"].abs(), y, color="#8A93A6", s=70, label="Antes", zorder=3)
        ax.scatter(t["smd_depois"].abs(), y, color="#0B1640", s=70, marker="D", label="Depois", zorder=4)
        for yy, (a, b) in enumerate(zip(t["smd_antes"].abs(), t["smd_depois"].abs())):
            ax.plot([a, b], [yy, yy], color="#D9DEE7", lw=2, zorder=1)
        ax.axvline(0.1, color="#E8503A", ls="--", lw=2)
        ax.set_yticks(y)
        ax.set_yticklabels(t["variavel"], fontsize=14)
        ax.set_xlabel("|Diferença padronizada| (SMD)", fontsize=16)
        ax.set_title(f"{tab['exposicao'].iloc[0]}: equilíbrio antes × depois", fontsize=16, loc="left")
        ax.tick_params(axis="x", labelsize=13)
        ax.spines[["top", "right"]].set_visible(False)
        ax.legend(frameon=False, fontsize=14, loc="upper center", bbox_to_anchor=(0.5, -0.07), ncol=2)
        ax.set_xlim(0, max(0.12, float(t[["smd_antes", "smd_depois"]].abs().max().max()) * 1.08))
    fig.text(0.01, -0.02, "Linha tracejada: |SMD| = 0,1 (meta). UF e ano da alta também entram no escore.",
             fontsize=13, color="#8A93A6")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(SAIDA / "pareamento_smd.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


# ============================================================================
# Perguntas do mentor (06/12): iniciar × manter, UF dos pares, semente e 1:2
# ============================================================================
def rr_pareado(c, expo, X, seed=SEED, k=1):
    t = c[expo].to_numpy().astype(int)
    logit = escore(X, t)
    pares = parear(logit, t, CALIPER_DP * logit.std(), seed=seed, k=k)
    m = amostra_pareada(c, pares)
    if m[expo].sum() < 30 or m["reint_ic_6m"].sum() < MIN_EVENTOS:
        return None, m
    rr, li, ls, p = poisson_rr(m, expo, "", m["par"])
    return {"rr": rr, "ic95_inf": li, "ic95_sup": ls, "p": p, "expostos_pareados": int(m[expo].sum()),
            "controles": int((m[expo] == 0).sum())}, m


def iniciar_manter(c, X, nomes):
    secao("PERGUNTA 1 — INICIAR × MANTER o seguimento (estratificado pelo uso nos 6 meses antes)")
    linhas = []
    for expo, rot, previo in [("consulta", "Consulta especializada", "consulta_prev_6m"),
                              ("cardio", "Cardiologista", "cardio_prev_6m")]:
        for val, nome in [(0, "Iniciar (sem uso nos 6m antes)"), (1, "Manter (já usava nos 6m antes)")]:
            sub = c[c[previo] == val].reset_index(drop=True)
            Xs = X.loc[c[previo] == val].reset_index(drop=True)
            Xs = Xs.loc[:, Xs.std() > 0]
            n_exp = int(sub[expo].sum())
            pct = 100 * n_exp / max(c[expo].sum(), 1)
            r, _ = rr_pareado(sub, expo, Xs) if n_exp >= 30 else (None, None)
            linha = {"exposicao": rot, "estrato": nome, "pessoas": len(sub), "expostos": n_exp,
                     "pct_dos_expostos": round(pct, 1)}
            if r:
                linha.update(r)
            linhas.append(linha)
    t = pd.DataFrame(linhas)
    log(t.to_string(index=False))
    log("pct_dos_expostos = quanto dos expostos (com consulta/cardiologista após a alta) está em cada estrato.")
    t.to_csv(SAIDA / "pareamento_iniciar_manter.csv", index=False)


def ufs_dos_pares(c, X):
    secao("PERGUNTA 3 — DE QUE UFs VÊM OS PARES (cardiologista)")
    t = c["cardio"].to_numpy().astype(int)
    _, m = rr_pareado(c, "cardio", X)
    def dist(df):
        return (100 * df["uf_residencia"].value_counts(normalize=True)).round(1)
    tab = pd.concat({"coorte_toda": dist(c), "expostos_todos": dist(c[t == 1]),
                     "nao_expostos_todos": dist(c[t == 0]),
                     "expostos_pareados": dist(m[m["cardio"] == 1]),
                     "controles_pareados": dist(m[m["cardio"] == 0])}, axis=1).fillna(0)
    n = c["uf_residencia"].value_counts()
    tab["pessoas_coorte"] = n
    tab = tab[tab["pessoas_coorte"] >= cp.MIN_CELULA].sort_values("coorte_toda", ascending=False)
    tab.index.name = "uf"
    log(tab.drop(columns="pessoas_coorte").to_string())
    log("% de cada grupo que mora na UF. Expostos pareados ≈ população a que o RR pareado se aplica.")
    tab.reset_index().to_csv(SAIDA / "pareamento_ufs.csv", index=False)


def robustez(c, X):
    secao("PERGUNTA 4 — O 0,82 SE MANTÉM? (outras sementes e pareamento 1:2; erro agrupado por conjunto pareado)")
    linhas = []
    for expo, rot in [("cardio", "Cardiologista"), ("consulta", "Consulta especializada")]:
        for k in (1, 2):
            for seed in (42, 1, 7, 123, 2026):
                if k == 2 and seed != 42:
                    continue
                r, _ = rr_pareado(c, expo, X, seed=seed, k=k)
                if r:
                    linhas.append({"exposicao": rot, "razao": f"1:{k}", "semente": seed, **r})
    t = pd.DataFrame(linhas)
    log(t.to_string(index=False))
    t.to_csv(SAIDA / "pareamento_robustez.csv", index=False)


def main() -> None:
    log(f"CardioRadar — pareamento por escore de propensão (coorte {cp.COORTE})")
    log("Construindo dados (3-6 min)...")
    ep, episodios, _ = ay.construir()
    c = ay.coorte(ep, episodios).reset_index(drop=True)
    log(f"Coorte índice: {len(c):,} pessoas")
    X, nomes = matriz(c)
    tabs, rrs = [], []
    for expo, rotulo in [("consulta", "Consulta especializada"), ("cardio", "Cardiologista")]:
        tab, r = analisar(c, expo, rotulo, X, nomes)
        tabs.append(tab)
        rrs.append(r)
    pd.concat(tabs).to_csv(SAIDA / "pareamento_smd.csv", index=False)
    pd.concat(rrs).to_csv(SAIDA / "pareamento_rr.csv", index=False)
    love_plot(tabs)
    iniciar_manter(c, X, nomes)
    ufs_dos_pares(c, X)
    robustez(c, X)
    log("\nRR < 1 = menos reinternação no grupo exposto. Associação, não causalidade:")
    log("o pareamento equilibra só o que foi medido (não FEVE, NYHA, fragilidade, adesão, acesso).")
    (SAIDA / "pareamento_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Resultados em {SAIDA} (pareamento_smd.csv, pareamento_rr.csv, pareamento_smd.png)")


if __name__ == "__main__":
    main()