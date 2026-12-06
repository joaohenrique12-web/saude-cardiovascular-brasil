"""
CardioRadar — análises sugeridas pela mentoria (05/12)
=====================================================
1. Sem evento índice: TODAS as internações por IC como unidade de análise
   (cada uma com sua janela de 3 meses e seu desfecho), erro-padrão agrupado
   por paciente (o mesmo paciente aparece várias vezes).
2. Estratificação: 1ª internação por IC do paciente × 2ª ou mais.
3. Variáveis candidatas: discriminação univariada (AUC) e seleção por LASSO.
4. ML supervisionado: risco de reinternação por IC em 180 dias, com variáveis
   disponíveis NO DIA DA ALTA. Logística (LASSO) × gradient boosting.
   Validação temporal: treino = altas até 2023, teste = altas de 2024–2025.
5. ML não supervisionado: clusters (k-means) de perfis de pacientes.

Todas as saídas são AGREGADAS (resultados/mentor_*.csv/png), grupos < 10 suprimidos.

Uso:
    pip install scikit-learn
    python scripts/analises_mentor.py
"""
import sys
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from sklearn.cluster import KMeans  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.inspection import permutation_importance  # noqa: E402
from sklearn.linear_model import LogisticRegressionCV  # noqa: E402
from sklearn.metrics import brier_score_loss, roc_auc_score, silhouette_score  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402

warnings.filterwarnings("ignore")
SAIDA = cp.SAIDA
MIN = cp.MIN_CELULA
SEED = 42
resumo: list[str] = []


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


def secao(t: str) -> None:
    log("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


# ============================================================================
# SQL: episódios de IC (todos) + variáveis do dia da alta
# ============================================================================
SQL_EPISODIOS_IC = f"""
-- Todas as internações (episódios) por IC elegíveis, numeradas por paciente
CREATE OR REPLACE TEMP TABLE ep_ic AS
SELECT e.*,
       ROW_NUMBER() OVER (PARTITION BY patient_id ORDER BY adm) AS ordem_ic
FROM episodios e WHERE ic = 1;

CREATE OR REPLACE TEMP TABLE ep_base AS
SELECT patient_id, ep_num, ordem_ic, adm, alta, diarias_uti,
       DATE_DIFF('day', adm, alta) AS dias,
       DATE_TRUNC('month', alta) + INTERVAL 1 MONTH AS ini_expo,
       DATE_TRUNC('month', alta) + INTERVAL 4 MONTH AS marco
FROM ep_ic
WHERE adm >= DATE '{cp.INICIO_INDICE}' AND alta <= DATE '{cp.FIM_ALTA}' AND obito = 0
  AND patient_id NOT IN (SELECT patient_id FROM fora_coorte);

-- Exclusões no marco, desfecho em 6 meses e reinternação em 180 dias da alta
CREATE OR REPLACE TEMP TABLE ep_desf AS
SELECT b.patient_id, b.ep_num,
       MAX(CASE WHEN o.obito = 1 AND o.adm > b.adm AND o.alta < b.marco THEN 1 ELSE 0 END) AS morreu_antes,
       MAX(CASE WHEN o.adm > b.adm AND o.adm < b.marco AND o.alta >= b.marco THEN 1 ELSE 0 END) AS internado_marco,
       MAX(CASE WHEN o.ic = 1 AND o.adm >= b.marco AND o.adm < b.marco + INTERVAL 6 MONTH THEN 1 ELSE 0 END) AS reint_ic_6m,
       MAX(CASE WHEN o.ic = 1 AND o.adm > b.alta AND o.adm <= b.alta + INTERVAL 180 DAY THEN 1 ELSE 0 END) AS reint_ic_180d
FROM ep_base b LEFT JOIN episodios o ON o.patient_id = b.patient_id AND o.ep_num <> b.ep_num
GROUP BY 1, 2;

-- Exposição na janela de 3 meses após o mês da alta
CREATE OR REPLACE TEMP TABLE ep_expo AS
SELECT b.patient_id, b.ep_num,
       MAX(CASE WHEN LPAD(ev.proc_id, 10, '0') IN {cp.CONSULTAS} THEN 1 ELSE 0 END) AS consulta,
       MAX(CASE WHEN LPAD(ev.proc_id, 10, '0') IN {cp.CONSULTAS}
                 AND ev.nm_cboprof = 'Médico cardiologista' THEN 1 ELSE 0 END) AS cardio
FROM ep_base b JOIN eventos ev
  ON ev.patient_id = b.patient_id AND ev.base LIKE 'sia%'
 AND ev.dt_atend >= b.ini_expo AND ev.dt_atend < b.marco
GROUP BY 1, 2;

-- Histórico nos 6 meses antes da internação (só o que se sabe no dia da alta)
CREATE OR REPLACE TEMP TABLE ep_hist_sih AS
SELECT b.patient_id, b.ep_num,
       COUNT(DISTINCT CASE WHEN o.adm >= b.adm - INTERVAL 6 MONTH AND o.adm < b.adm THEN o.ep_num END) AS int_prev_6m,
       COUNT(DISTINCT CASE WHEN o.adm < b.adm THEN o.ep_num END) AS int_prev_total,
       COUNT(DISTINCT CASE WHEN o.adm < b.adm AND o.ic = 1 THEN o.ep_num END) AS int_ic_prev
FROM ep_base b LEFT JOIN episodios o ON o.patient_id = b.patient_id
GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE ep_hist_sia AS
SELECT b.patient_id, b.ep_num,
       COUNT(DISTINCT DATE_TRUNC('month', ev.dt_atend)) AS meses_sia_6m,
       MAX(CASE WHEN LPAD(ev.proc_id, 10, '0') IN {cp.CONSULTAS}
                 AND ev.nm_cboprof = 'Médico cardiologista' THEN 1 ELSE 0 END) AS cardio_prev_6m,
       MAX(CASE WHEN LPAD(ev.proc_id, 10, '0') IN {cp.CONSULTAS} THEN 1 ELSE 0 END) AS consulta_prev_6m,
       MAX(CASE WHEN ev.base = 'sia_at' THEN 1 ELSE 0 END) AS dialise_6m,
       MAX(CASE WHEN ev.base = 'sia_am' THEN 1 ELSE 0 END) AS medic_especializado_6m
FROM ep_base b JOIN eventos ev
  ON ev.patient_id = b.patient_id AND ev.base LIKE 'sia%'
 AND ev.dt_atend >= DATE_TRUNC('month', b.adm) - INTERVAL 6 MONTH
 AND ev.dt_atend < DATE_TRUNC('month', b.adm)
GROUP BY 1, 2;

-- Diagnósticos registrados nos 6 meses antes OU na própria internação
CREATE OR REPLACE TEMP TABLE ep_diag AS
SELECT b.patient_id, b.ep_num,
       MAX(CASE WHEN ev.cidpri BETWEEN 'E10' AND 'E14ZZ' THEN 1 ELSE 0 END) AS dx_diabetes,
       MAX(CASE WHEN ev.cidpri BETWEEN 'I10' AND 'I15ZZ' THEN 1 ELSE 0 END) AS dx_hipertensao,
       MAX(CASE WHEN ev.cidpri BETWEEN 'I20' AND 'I25ZZ' THEN 1 ELSE 0 END) AS dx_isquemica,
       MAX(CASE WHEN ev.cidpri LIKE 'I48%' THEN 1 ELSE 0 END) AS dx_fa,
       MAX(CASE WHEN ev.cidpri BETWEEN 'I60' AND 'I69ZZ' THEN 1 ELSE 0 END) AS dx_avc,
       MAX(CASE WHEN ev.cidpri LIKE 'N18%' OR ev.cidpri LIKE 'N19%' THEN 1 ELSE 0 END) AS dx_renal,
       MAX(CASE WHEN ev.cidpri BETWEEN 'E65' AND 'E68ZZ' THEN 1 ELSE 0 END) AS dx_obesidade,
       MAX(CASE WHEN ev.cidpri BETWEEN 'J40' AND 'J47ZZ' THEN 1 ELSE 0 END) AS dx_dpoc
FROM ep_base b JOIN eventos ev
  ON ev.patient_id = b.patient_id
 AND ev.dt_atend >= DATE_TRUNC('month', b.adm) - INTERVAL 6 MONTH
 AND ev.dt_atend <= b.alta
GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE ep_custo AS
SELECT b.patient_id, b.ep_num, MAX(COALESCE(ev.val_tot_internacao, 0)) AS custo
FROM ep_base b JOIN eventos ev
  ON ev.patient_id = b.patient_id AND ev.base = 'sih_sp'
 AND ev.dt_atend >= b.adm AND ev.dt_atend <= b.alta
GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE ep_final AS
SELECT b.*,
       p.sexo, p.raca_cor, p.uf_residencia, p.ano_nascimento,
       YEAR(b.alta) - p.ano_nascimento AS idade,
       COALESCE(p.n_grupos_cardiometabolicos_distintos_antes_2022, 0) AS grupos_cm_antes_2022,
       COALESCE(p.n_datas_evento_cardiometabolico_antes_2022, 0) AS datas_cm_antes_2022,
       d.morreu_antes, d.internado_marco, d.reint_ic_6m, d.reint_ic_180d,
       COALESCE(x.consulta, 0) AS consulta, COALESCE(x.cardio, 0) AS cardio,
       COALESCE(h.int_prev_6m, 0) AS int_prev_6m, COALESCE(h.int_prev_total, 0) AS int_prev_total,
       COALESCE(h.int_ic_prev, 0) AS int_ic_prev,
       COALESCE(s.meses_sia_6m, 0) AS meses_sia_6m, COALESCE(s.cardio_prev_6m, 0) AS cardio_prev_6m,
       COALESCE(s.consulta_prev_6m, 0) AS consulta_prev_6m, COALESCE(s.dialise_6m, 0) AS dialise_6m,
       COALESCE(s.medic_especializado_6m, 0) AS medic_especializado_6m,
       COALESCE(g.dx_diabetes, 0) AS dx_diabetes, COALESCE(g.dx_hipertensao, 0) AS dx_hipertensao,
       COALESCE(g.dx_isquemica, 0) AS dx_isquemica, COALESCE(g.dx_fa, 0) AS dx_fa,
       COALESCE(g.dx_avc, 0) AS dx_avc, COALESCE(g.dx_renal, 0) AS dx_renal,
       COALESCE(g.dx_obesidade, 0) AS dx_obesidade, COALESCE(g.dx_dpoc, 0) AS dx_dpoc,
       COALESCE(c.custo, 0) AS custo
FROM ep_base b
JOIN pacientes p USING (patient_id)
LEFT JOIN ep_desf d USING (patient_id, ep_num)
LEFT JOIN ep_expo x USING (patient_id, ep_num)
LEFT JOIN ep_hist_sih h USING (patient_id, ep_num)
LEFT JOIN ep_hist_sia s USING (patient_id, ep_num)
LEFT JOIN ep_diag g USING (patient_id, ep_num)
LEFT JOIN ep_custo c USING (patient_id, ep_num);
"""


def colunas_pacientes(con) -> set:
    return {c for (c,) in con.execute("SELECT column_name FROM (DESCRIBE pacientes)").fetchall()}


def construir() -> pd.DataFrame:
    con = duckdb.connect(str(cp.BANCO), read_only=True)
    con.execute("SET preserve_insertion_order = false")
    for comando in cp.SQL_COORTE.split(";"):
        if comando.strip():
            con.execute(comando)
    sql = SQL_EPISODIOS_IC
    cols = colunas_pacientes(con)
    for c in ["n_grupos_cardiometabolicos_distintos_antes_2022", "n_datas_evento_cardiometabolico_antes_2022"]:
        if c not in cols:
            sql = sql.replace(f"p.{c}", "NULL")
    for comando in sql.split(";"):
        if comando.strip():
            con.execute(comando)
    df = con.execute("SELECT * FROM ep_final").df()
    con.close()
    return df


def preparar(df: pd.DataFrame) -> pd.DataFrame:
    df = df[(df["idade"] >= 18) & (df["idade"] <= 110)].copy()
    df["sexo"] = df["sexo"].fillna("Ignorado")
    df["uf_residencia"] = df["uf_residencia"].fillna("Ignorado")
    df["regiao"] = df["uf_residencia"].apply(cp.regiao)
    df["uti"] = (df["diarias_uti"] > 0).astype(int)
    df["log_dias"] = np.log1p(df["dias"].clip(lower=0))
    df["log_int_prev"] = np.log1p(df["int_prev_6m"])
    df["log_custo"] = np.log1p(df["custo"].clip(lower=0))
    alta = pd.to_datetime(df["alta"])
    df["ano_tri"] = alta.dt.year.astype(str) + "T" + alta.dt.quarter.astype(str)
    df["ano_alta"] = alta.dt.year
    df["ordem_cat"] = np.where(df["ordem_ic"] == 1, "1ª internação", "2ª ou mais")
    df["meses_sia_previos"] = df["meses_sia_6m"]
    return df


# ============================================================================
# 1 e 2. Análise por episódio (sem evento índice) e estratificação
# ============================================================================
AJUSTE_EP = ("bs(idade, df=4) + C(sexo) + C(uf_residencia) + C(ano_tri) + uti + log_dias"
             " + log_int_prev + meses_sia_6m")


def ajuste_valido(df: pd.DataFrame, ajuste: str) -> str:
    termos = []
    for termo in ajuste.split(" + "):
        col = termo.split("(")[-1].split(",")[0].rstrip(")") if "(" in termo else termo
        if col in df and df[col].nunique() > 1:
            termos.append(termo)
    return " + ".join(termos) or "1"


def rr_cluster(df: pd.DataFrame, exposicao: str, rotulo: str) -> dict | None:
    formula = f"reint_ic_6m ~ {exposicao} + {ajuste_valido(df, AJUSTE_EP)}"
    try:
        m = smf.glm(formula, data=df, family=sm.families.Poisson()).fit(
            cov_type="cluster", cov_kwds={"groups": df["patient_id"]})
        b, (li, ls) = m.params[exposicao], m.conf_int().loc[exposicao]
        return {"analise": rotulo, "exposicao": exposicao, "episodios": int(m.nobs),
                "pacientes": df["patient_id"].nunique(), "eventos": int(df["reint_ic_6m"].sum()),
                "rr": round(np.exp(b), 3), "ic95_inf": round(np.exp(li), 3),
                "ic95_sup": round(np.exp(ls), 3), "p": round(m.pvalues[exposicao], 4)}
    except Exception as erro:  # noqa: BLE001
        log(f"  [aviso] {rotulo}: {erro}")
        return None


def analise_episodios(df: pd.DataFrame) -> None:
    secao("1-2. TODAS AS INTERNAÇÕES POR IC (sem evento índice) + ESTRATIFICAÇÃO")
    e = df[(df["morreu_antes"] == 0) & (df["internado_marco"] == 0)].copy()
    log(f"Episódios elegíveis: {len(e):,} de {e['patient_id'].nunique():,} pacientes")
    log(e["ordem_cat"].value_counts().to_string())
    linhas = []
    for expo, nome in [("consulta", "consulta especializada"), ("cardio", "cardiologista")]:
        linhas.append(rr_cluster(e, expo, f"Todos os episódios: {nome}"))
        for ordem in ["1ª internação", "2ª ou mais"]:
            sub = e[e["ordem_cat"] == ordem]
            if len(sub) >= 200:
                linhas.append(rr_cluster(sub, expo, f"{ordem}: {nome}"))
    t = pd.DataFrame([l for l in linhas if l])
    if not t.empty:
        log(t.to_string(index=False))
        t.to_csv(SAIDA / "mentor_episodios_rr.csv", index=False)
    bruta = e.groupby(["ordem_cat", "cardio"]).agg(episodios=("reint_ic_6m", "size"),
                                                  reint=("reint_ic_6m", "sum")).reset_index()
    bruta["pct_reint"] = (100 * bruta["reint"] / bruta["episodios"]).round(1)
    bruta["cardio"] = bruta["cardio"].map({0: "Sem cardiologista", 1: "Com cardiologista"})
    bruta.loc[(bruta["episodios"] < MIN) | (bruta["reint"] < MIN), ["reint", "pct_reint"]] = np.nan
    log("\nReinternação bruta por ordem da internação:")
    log(bruta.to_string(index=False))
    bruta.to_csv(SAIDA / "mentor_episodios_bruta.csv", index=False)
    log("RR com erro-padrão agrupado por paciente (Poisson robusta, cluster).")


# ============================================================================
# 3 e 4. Variáveis candidatas + ML supervisionado (risco no dia da alta)
# ============================================================================
NUMERICAS = ["idade", "dias", "diarias_uti", "int_prev_6m", "int_prev_total", "int_ic_prev",
             "meses_sia_6m", "log_custo", "grupos_cm_antes_2022", "datas_cm_antes_2022"]
BINARIAS = ["uti", "cardio_prev_6m", "consulta_prev_6m", "dialise_6m", "medic_especializado_6m",
            "dx_diabetes", "dx_hipertensao", "dx_isquemica", "dx_fa", "dx_avc", "dx_renal",
            "dx_obesidade", "dx_dpoc"]
NOMES = {
    "idade": "Idade", "dias": "Dias de internação", "diarias_uti": "Diárias de UTI",
    "int_prev_6m": "Internações nos 6 meses anteriores", "int_prev_total": "Internações anteriores (desde 2022)",
    "int_ic_prev": "Internações anteriores por IC", "meses_sia_6m": "Meses com atendimento ambulatorial (6m)",
    "log_custo": "Custo da internação (log)", "grupos_cm_antes_2022": "Grupos cardiometabólicos antes de 2022",
    "datas_cm_antes_2022": "Registros cardiometabólicos antes de 2022", "uti": "Passou pela UTI",
    "cardio_prev_6m": "Cardiologista nos 6 meses anteriores", "consulta_prev_6m": "Consulta especializada (6m antes)",
    "dialise_6m": "Diálise (6m antes)", "medic_especializado_6m": "Medicamento especializado (6m antes)",
    "dx_diabetes": "Diabetes", "dx_hipertensao": "Hipertensão", "dx_isquemica": "Doença isquêmica",
    "dx_fa": "Fibrilação atrial", "dx_avc": "AVC", "dx_renal": "Doença renal crônica",
    "dx_obesidade": "Obesidade", "dx_dpoc": "DPOC", "sexo_masc": "Sexo masculino",
}


def matriz(df: pd.DataFrame) -> pd.DataFrame:
    X = df[NUMERICAS + BINARIAS].astype(float).copy()
    X["sexo_masc"] = df["sexo"].astype(str).str.upper().str.startswith("M").astype(float)
    for reg in ["Nordeste", "Sudeste", "Sul", "Centro-Oeste"]:
        X[f"regiao_{reg}"] = (df["regiao"] == reg).astype(float)
        NOMES.setdefault(f"regiao_{reg}", f"Região {reg}")
    return X.loc[:, X.std() > 0]


def bootstrap_auc(y, p, n=300) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    vals = []
    y, p = np.asarray(y), np.asarray(p)
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() != y[i].max():
            vals.append(roc_auc_score(y[i], p[i]))
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def modelo_preditivo(df: pd.DataFrame) -> pd.DataFrame:
    secao("3-4. VARIÁVEIS CANDIDATAS + MODELO DE RISCO NO DIA DA ALTA")
    # Uma linha por paciente: 1ª internação por IC elegível (o que se sabe na alta)
    p = df[df["ordem_ic"] == df.groupby("patient_id")["ordem_ic"].transform("min")].copy()
    y = p["reint_ic_180d"].astype(int)
    X = matriz(p)
    treino = p["ano_alta"] <= 2023
    teste = ~treino
    log(f"Pacientes: {len(p):,} | treino (altas até 2023): {treino.sum():,} | teste (2024–25): {teste.sum():,}")
    log(f"Reinternação por IC em 180 dias após a alta: {100 * y.mean():.1f}%")

    # 3. Univariado (no treino)
    uni = []
    for c in X.columns:
        try:
            auc = roc_auc_score(y[treino], X.loc[treino, c])
        except ValueError:
            continue
        uni.append({"variavel": NOMES.get(c, c), "codigo": c, "auc_univariada": round(auc, 3),
                    "discriminacao": round(abs(auc - 0.5), 3),
                    "direcao": "↑ risco" if auc > 0.5 else "↓ risco"})
    uni = pd.DataFrame(uni).sort_values("discriminacao", ascending=False)

    # 4a. Logística com LASSO (seleção de variáveis)
    lasso = make_pipeline(StandardScaler(), LogisticRegressionCV(
        Cs=10, penalty="l1", solver="saga", scoring="roc_auc", cv=5, max_iter=3000,
        random_state=SEED, class_weight=None))
    lasso.fit(X[treino], y[treino])
    coefs = pd.Series(lasso[-1].coef_[0], index=X.columns)
    uni["coef_lasso"] = uni["codigo"].map(coefs).round(3)
    uni["selecionada_lasso"] = uni["coef_lasso"].abs() > 1e-6
    log(f"\nLASSO manteve {int(uni['selecionada_lasso'].sum())} de {len(uni)} variáveis candidatas.")
    log(uni[["variavel", "auc_univariada", "direcao", "coef_lasso", "selecionada_lasso"]].to_string(index=False))
    uni.to_csv(SAIDA / "mentor_variaveis.csv", index=False)

    # 4b. Gradient boosting
    gbm = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                         l2_regularization=1.0, early_stopping=True,
                                         random_state=SEED)
    gbm.fit(X[treino], y[treino])

    desempenho, preds = [], {}
    for nome, mod in [("Logística LASSO", lasso), ("Gradient boosting", gbm)]:
        pr = mod.predict_proba(X[teste])[:, 1]
        preds[nome] = pr
        auc = roc_auc_score(y[teste], pr)
        li, ls = bootstrap_auc(y[teste], pr)
        desempenho.append({"modelo": nome, "auc_teste": round(auc, 3), "auc_ic95_inf": round(li, 3),
                           "auc_ic95_sup": round(ls, 3),
                           "brier": round(brier_score_loss(y[teste], pr), 4),
                           "prevalencia_teste": round(y[teste].mean(), 3)})
    # Modelo enxuto: só variáveis com discriminação univariada >= 0,02 (sugestão da mentoria)
    sel = uni.loc[uni["discriminacao"] >= 0.02, "codigo"].tolist()
    if 2 <= len(sel) < X.shape[1]:
        gbm_enx = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                                 l2_regularization=1.0, early_stopping=True,
                                                 random_state=SEED).fit(X.loc[treino, sel], y[treino])
        pr = gbm_enx.predict_proba(X.loc[teste, sel])[:, 1]
        li, ls = bootstrap_auc(y[teste], pr)
        desempenho.append({"modelo": f"Gradient boosting enxuto ({len(sel)} variáveis)",
                           "auc_teste": round(roc_auc_score(y[teste], pr), 3),
                           "auc_ic95_inf": round(li, 3), "auc_ic95_sup": round(ls, 3),
                           "brier": round(brier_score_loss(y[teste], pr), 4),
                           "prevalencia_teste": round(y[teste].mean(), 3)})
        log(f"Modelo enxuto usa: {', '.join(NOMES.get(c, c) for c in sel)}")
    desempenho = pd.DataFrame(desempenho)
    log("\nDesempenho na validação temporal (altas 2024–2025):")
    log(desempenho.to_string(index=False))
    desempenho.to_csv(SAIDA / "mentor_desempenho.csv", index=False)

    melhor = desempenho[~desempenho["modelo"].str.contains("enxuto")].sort_values(
        "auc_teste", ascending=False).iloc[0]["modelo"]
    mod_melhor = lasso if melhor == "Logística LASSO" else gbm
    log(f"Modelo escolhido: {melhor}")

    # Importância por permutação (no teste) do modelo escolhido
    imp = permutation_importance(mod_melhor, X[teste], y[teste], scoring="roc_auc",
                                 n_repeats=10, random_state=SEED)
    importancia = pd.DataFrame({"variavel": [NOMES.get(c, c) for c in X.columns],
                                "importancia_auc": imp.importances_mean.round(4),
                                "dp": imp.importances_std.round(4)}).sort_values(
        "importancia_auc", ascending=False)
    importancia.to_csv(SAIDA / "mentor_importancia.csv", index=False)
    log("\nImportância das variáveis (queda de AUC ao embaralhar), top 10:")
    log(importancia.head(10).to_string(index=False))

    # Calibração e decis de risco (aplicação prática)
    pr = preds[melhor]
    t = p[teste].copy()
    t["risco"] = pr
    t["decil"] = pd.qcut(t["risco"].rank(method="first"), 10, labels=range(1, 11)).astype(int)
    dec = t.groupby("decil").agg(pessoas=("risco", "size"), risco_previsto=("risco", "mean"),
                                 reint_observada=("reint_ic_180d", "mean"),
                                 sem_cardio=("cardio", lambda s: (s == 0).mean()),
                                 sem_consulta=("consulta", lambda s: (s == 0).mean())).reset_index()
    for c in ["risco_previsto", "reint_observada", "sem_cardio", "sem_consulta"]:
        dec[c] = (100 * dec[c]).round(1)
    dec.loc[dec["pessoas"] < MIN, dec.columns[2:]] = np.nan
    log("\nDecis de risco no teste (10 = maior risco):")
    log(dec.to_string(index=False))
    dec.to_csv(SAIDA / "mentor_decis_risco.csv", index=False)

    top = t[t["decil"] >= 9]
    log(f"\n→ Entre os 20% de MAIOR risco: reinternação observada {100 * top['reint_ic_180d'].mean():.1f}% "
        f"(vs {100 * t['reint_ic_180d'].mean():.1f}% no total); "
        f"{100 * (top['cardio'] == 0).mean():.1f}% ficaram SEM cardiologista nos 3 meses pós-alta.")

    # Figuras
    fig, ax = plt.subplots(1, 2, figsize=(15, 6), dpi=200)
    top10 = importancia.head(10).iloc[::-1]
    ax[0].barh(top10["variavel"], top10["importancia_auc"], color="#1B2A4A")
    ax[0].set_title(f"Variáveis mais importantes ({melhor})", loc="left", fontweight="bold")
    ax[0].set_xlabel("Queda da AUC ao embaralhar a variável")
    ax[1].bar(dec["decil"], dec["reint_observada"], color="#E8503A", label="Reinternação observada (%)")
    ax[1].plot(dec["decil"], dec["risco_previsto"], "o-", color="#1B2A4A", label="Risco previsto (%)")
    ax[1].set_xticks(range(1, 11))
    ax[1].set_xlabel("Decil de risco previsto (1 = menor, 10 = maior)")
    ax[1].set_ylabel("%")
    auc_txt = desempenho.set_index("modelo").loc[melhor]
    ax[1].set_title(f"Calibração na validação 2024–25 · AUC {auc_txt['auc_teste']:.2f} "
                    f"({auc_txt['auc_ic95_inf']:.2f}–{auc_txt['auc_ic95_sup']:.2f})".replace(".", ","),
                    loc="left", fontweight="bold")
    ax[1].legend(frameon=False)
    for a in ax:
        a.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(SAIDA / "mentor_modelo_risco.png")
    plt.close(fig)
    return p


# ============================================================================
# 5. ML não supervisionado: perfis (clusters)
# ============================================================================
VARS_CLUSTER = ["idade", "dias", "uti", "int_prev_6m", "meses_sia_6m", "grupos_cm_antes_2022",
                "dx_diabetes", "dx_hipertensao", "dx_isquemica", "dx_fa", "dx_renal", "dialise_6m"]


def clusters(p: pd.DataFrame) -> None:
    secao("5. PERFIS DE PACIENTES (k-means, não supervisionado)")
    vars_ok = [v for v in VARS_CLUSTER if v in p and p[v].std() > 0]
    Z = StandardScaler().fit_transform(p[vars_ok].astype(float).clip(
        upper=p[vars_ok].quantile(0.99), axis=1))
    amostra = np.random.default_rng(SEED).choice(len(Z), min(5000, len(Z)), replace=False)
    melhores = []
    for k in range(3, 7):
        km = KMeans(n_clusters=k, n_init=10, random_state=SEED).fit(Z)
        sil = silhouette_score(Z[amostra], km.labels_[amostra])
        melhores.append((sil, k, km))
        log(f"k = {k}: silhueta = {sil:.3f}")
    sil, k, km = max(melhores, key=lambda x: x[0])
    log(f"Escolhido k = {k} (maior silhueta = {sil:.3f})")
    p = p.copy()
    p["perfil"] = km.labels_ + 1
    perf = p.groupby("perfil").agg(
        pessoas=("perfil", "size"), idade_media=("idade", "mean"), dias_internacao=("dias", "median"),
        pct_uti=("uti", "mean"), internacoes_6m=("int_prev_6m", "mean"),
        meses_ambulatorio_6m=("meses_sia_6m", "mean"), pct_diabetes=("dx_diabetes", "mean"),
        pct_hipertensao=("dx_hipertensao", "mean"), pct_isquemica=("dx_isquemica", "mean"),
        pct_fa=("dx_fa", "mean"), pct_renal=("dx_renal", "mean"), pct_dialise=("dialise_6m", "mean"),
        pct_reint_180d=("reint_ic_180d", "mean"), pct_sem_cardio=("cardio", lambda s: (s == 0).mean()),
        pct_sem_consulta=("consulta", lambda s: (s == 0).mean())).reset_index()
    for c in [c for c in perf.columns if c.startswith("pct_")]:
        perf[c] = (100 * perf[c]).round(1)
    for c in ["idade_media", "internacoes_6m", "meses_ambulatorio_6m"]:
        perf[c] = perf[c].round(1)
    perf.loc[perf["pessoas"] < MIN, perf.columns[2:]] = np.nan
    perf["silhueta"] = round(sil, 3)
    log(perf.T.to_string())
    perf.to_csv(SAIDA / "mentor_perfis.csv", index=False)
    log("Silhueta < 0,25 = perfis pouco separados (descrever com cautela).")


def main() -> None:
    log("CardioRadar — análises sugeridas pela mentoria")
    log("Construindo episódios e variáveis (2-5 min)...")
    df = preparar(construir())
    analise_episodios(df)
    p = modelo_preditivo(df)
    clusters(p)
    (SAIDA / "mentor_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Resultados em {SAIDA} (arquivos mentor_*)")


if __name__ == "__main__":
    main()