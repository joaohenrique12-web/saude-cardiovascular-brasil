"""
CardioRadar — análises propostas pela equipe (Yvna): "comparar iguais com iguais"
================================================================================
A IC não é uma doença só: há tipos (fração reduzida/preservada), causas e
complexidades diferentes. Comparar pessoas diferentes mistura tudo isso.
Este script responde a essa preocupação de três formas:

1. A PESSOA COMPARADA COM ELA MESMA (autocontrolado)
   Pacientes que COMEÇARAM a ir ao cardiologista depois da alta da 1ª internação
   por IC. Para cada um, comparamos os meses ANTES da 1ª consulta com cardiologista
   com os meses DEPOIS: internações por IC, dias internado e custo para o SUS.
   (Os dois períodos são depois do diagnóstico; ajustado pelo tempo desde a alta.)
   + Gráfico antes × depois com GRUPO DE COMPARAÇÃO (quem não foi ao cardiologista,
     alinhado no mesmo tempo após a alta) e diferença-em-diferenças.

2. CARDIOLOGISTA × OUTRAS ESPECIALIDADES, só entre quem foi ao ambulatório
   (todos tiveram acesso ao ambulatório especializado).

3. COMPARAÇÃO DENTRO DE GRUPOS PARECIDOS + "COMO O PACIENTE VOLTA"
   - Subgrupos: causa (isquêmica, hipertensiva, valvar, cardiomiopatia/Chagas,
     fibrilação atrial), IC com fração reduzida PROVÁVEL (APAC de sacubitril-
     valsartana ou dapagliflozina com CID I50 até a alta) e nível de complexidade.
   - Desfechos de gravidade em 6 meses: nº de reinternações por IC, dias internado,
     custo, UTI e óbito na reinternação.

Saídas AGREGADAS em resultados/yvna_*.csv/png (grupos < 10 suprimidos).

Uso:
    python scripts/analises_yvna.py
"""
import sys
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from statsmodels.discrete.conditional_models import ConditionalPoisson

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402
import analises_mentor as am  # noqa: E402

warnings.filterwarnings("ignore")
SAIDA = cp.SAIDA
MIN = cp.MIN_CELULA
FIM_DADOS = pd.Timestamp("2025-12-31")
SEED = 42
resumo: list[str] = []


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


def secao(t: str) -> None:
    log("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


# ============================================================================
# Dados
# ============================================================================
SQL_EXTRA = f"""
CREATE OR REPLACE TEMP TABLE aih_custo AS
SELECT atendimento_id, MAX(COALESCE(val_tot_internacao, 0)) AS custo
FROM eventos WHERE base = 'sih_sp' GROUP BY 1;

CREATE OR REPLACE TEMP TABLE ep_custo_all AS
SELECT a.patient_id, a.ep_num, SUM(c.custo) AS custo
FROM aih_ep a JOIN aih_custo c USING (atendimento_id) GROUP BY 1, 2;

CREATE OR REPLACE TEMP TABLE episodios_c AS
SELECT e.patient_id, e.ep_num, e.adm, e.alta, e.ic, e.obito, e.diarias_uti,
       DATE_DIFF('day', e.adm, e.alta) AS dias, COALESCE(c.custo, 0) AS custo
FROM episodios e LEFT JOIN ep_custo_all c USING (patient_id, ep_num)
WHERE e.patient_id IN (SELECT patient_id FROM ep_base);

-- Causa e tipo provável da IC: registros dos 6 meses antes até a alta do índice
CREATE OR REPLACE TEMP TABLE ep_tipo AS
SELECT b.patient_id, b.ep_num,
       MAX(CASE WHEN ev.cidpri LIKE 'I11%' OR ev.cidpri LIKE 'I13%' THEN 1 ELSE 0 END) AS et_hipertensiva,
       MAX(CASE WHEN ev.cidpri BETWEEN 'I05' AND 'I09ZZ' OR ev.cidpri BETWEEN 'I34' AND 'I37ZZ'
                THEN 1 ELSE 0 END) AS et_valvar,
       MAX(CASE WHEN ev.cidpri LIKE 'I42%' OR ev.cidpri LIKE 'I43%' OR ev.cidpri LIKE 'B57%'
                THEN 1 ELSE 0 END) AS et_cardiomiopatia,
       MAX(CASE WHEN ev.base = 'sia_am' AND ev.cidpri LIKE 'I50%'
                 AND (UPPER(ev.nm_proc_id) LIKE '%SACUBITRIL%' OR UPPER(ev.nm_proc_id) LIKE '%DAPAGLIFLOZINA%')
                THEN 1 ELSE 0 END) AS icfer_provavel
FROM ep_base b JOIN eventos ev
  ON ev.patient_id = b.patient_id
 AND ev.dt_atend >= DATE_TRUNC('month', b.adm) - INTERVAL 6 MONTH
 AND ev.dt_atend <= b.alta
GROUP BY 1, 2;

-- Meses com consulta especializada (e se foi com cardiologista), pacientes da coorte
CREATE OR REPLACE TEMP TABLE consultas_mes AS
SELECT patient_id, DATE_TRUNC('month', dt_atend) AS mes,
       MAX(CASE WHEN nm_cboprof = 'Médico cardiologista' THEN 1 ELSE 0 END) AS cardio
FROM eventos
WHERE base LIKE 'sia%' AND LPAD(proc_id, 10, '0') IN {cp.CONSULTAS}
  AND patient_id IN (SELECT patient_id FROM ep_base)
GROUP BY 1, 2;
"""


def construir():
    con = duckdb.connect(str(cp.BANCO), read_only=True)
    con.execute("SET preserve_insertion_order = false")
    for comando in cp.SQL_COORTE.split(";"):
        if comando.strip():
            con.execute(comando)
    sql = am.SQL_EPISODIOS_IC
    cols = am.colunas_pacientes(con)
    for c in ["n_grupos_cardiometabolicos_distintos_antes_2022", "n_datas_evento_cardiometabolico_antes_2022"]:
        if c not in cols:
            sql = sql.replace(f"p.{c}", "NULL")
    for comando in (sql + SQL_EXTRA).split(";"):
        if comando.strip():
            con.execute(comando)
    ep = con.execute("""SELECT f.*, t.et_hipertensiva, t.et_valvar, t.et_cardiomiopatia, t.icfer_provavel
                        FROM ep_final f LEFT JOIN ep_tipo t USING (patient_id, ep_num)""").df()
    episodios = con.execute("SELECT * FROM episodios_c").df()
    consultas = con.execute("SELECT * FROM consultas_mes").df()
    con.close()
    return ep, episodios, consultas


def idx_mes(s: pd.Series) -> pd.Series:
    s = pd.to_datetime(s)
    return s.dt.year * 12 + s.dt.month - 1


# ============================================================================
# Modelos
# ============================================================================
AJUSTE_GRAV = (am.AJUSTE_EP + " + log_custo + dx_diabetes + dx_isquemica + dx_renal + dialise_6m"
               " + dx_fa + grupos_cm_antes_2022")


def rr(df, desfecho, expo, rotulo, ajuste=AJUSTE_GRAV, extra=None) -> dict | None:
    if df[expo].nunique() < 2 or df[desfecho].sum() < MIN:
        return None
    formula = f"{desfecho} ~ {expo} + {am.ajuste_valido(df, ajuste)}"
    try:
        m = smf.glm(formula, data=df, family=sm.families.Poisson()).fit(cov_type="HC0")
        b, (li, ls) = m.params[expo], m.conf_int().loc[expo]
        linha = {"analise": rotulo, "desfecho": desfecho, "exposicao": expo, "n": int(m.nobs),
                 "expostos": int(df[expo].sum()), "razao": round(np.exp(b), 3),
                 "ic95_inf": round(np.exp(li), 3), "ic95_sup": round(np.exp(ls), 3),
                 "p": round(m.pvalues[expo], 4)}
        if extra:
            linha.update(extra)
        return linha
    except Exception as erro:  # noqa: BLE001
        log(f"  [aviso] {rotulo} / {desfecho}: {erro}")
        return None


# ============================================================================
# Preparação da coorte índice + desfechos de gravidade
# ============================================================================
def coorte(ep: pd.DataFrame, episodios: pd.DataFrame) -> pd.DataFrame:
    c = am.preparar(ep)
    c = c[(c["ordem_ic"] == 1) & (c["morreu_antes"] == 0) & (c["internado_marco"] == 0)].copy()
    # ordem fixa: o banco devolve linhas em ordem variável, e pareamento/sorteios/desempates dependem dela
    c = c.sort_values("patient_id", kind="stable").reset_index(drop=True)
    for col in ["et_hipertensiva", "et_valvar", "et_cardiomiopatia", "icfer_provavel"]:
        c[col] = c[col].fillna(0).astype(int)
    c["outra_esp"] = ((c["consulta"] == 1) & (c["cardio"] == 0)).astype(int)

    # Reinternações por IC nos 6 meses após o marco: quantas, dias, custo, UTI, óbito
    e = episodios[episodios["ic"] == 1].merge(c[["patient_id", "ep_num", "marco"]].rename(
        columns={"ep_num": "ep_idx"}), on="patient_id")
    e = e[(e["ep_num"] != e["ep_idx"]) & (pd.to_datetime(e["adm"]) >= pd.to_datetime(e["marco"]))
          & (pd.to_datetime(e["adm"]) < pd.to_datetime(e["marco"]) + pd.DateOffset(months=6))]
    g = e.groupby("patient_id").agg(n_reint_ic=("ep_num", "count"), dias_ic=("dias", "sum"),
                                    custo_ic=("custo", "sum"), uti_reint=("diarias_uti", lambda s: int((s > 0).any())),
                                    obito_reint=("obito", "max")).reset_index()
    c = c.merge(g, on="patient_id", how="left")
    for col in ["n_reint_ic", "dias_ic", "custo_ic", "uti_reint", "obito_reint"]:
        c[col] = c[col].fillna(0)
    c["custo_ic_mil"] = c["custo_ic"] / 1000

    # Complexidade (terços) a partir de UTI, dias, custo e internações prévias
    z = lambda s: (s - s.mean()) / (s.std() or 1)  # noqa: E731
    c["escore_complex"] = z(c["log_custo"]) + z(c["log_dias"]) + c["uti"] + z(c["log_int_prev"])
    c["complexidade"] = pd.qcut(c["escore_complex"].rank(method="first"), 3,
                                labels=["Baixa", "Média", "Alta"]).astype(str)
    return c


# ============================================================================
# 2. Cardiologista × outras especialidades
# ============================================================================
def cardio_vs_outras(c: pd.DataFrame) -> None:
    secao("2. CARDIOLOGISTA × OUTRAS ESPECIALIDADES (só quem foi ao ambulatório)")
    s = c[c["consulta"] == 1]
    log(f"Pessoas com consulta especializada: {len(s):,} | cardiologista: {int(s['cardio'].sum()):,} | "
        f"outras especialidades: {int((s['cardio'] == 0).sum()):,}")
    b = s.groupby("cardio").agg(pessoas=("reint_ic_6m", "size"), reint=("reint_ic_6m", "sum"),
                                dias_medio=("dias_ic", "mean"), custo_medio=("custo_ic", "mean")).reset_index()
    b["cardio"] = b["cardio"].map({0: "Outras especialidades", 1: "Cardiologista"})
    b["pct_reint"] = (100 * b["reint"] / b["pessoas"]).round(1)
    b[["dias_medio", "custo_medio"]] = b[["dias_medio", "custo_medio"]].round(1)
    log(b.to_string(index=False))
    linhas = [rr(s, d, "cardio", "Cardiologista × outras especialidades")
              for d in ["reint_ic_6m", "n_reint_ic", "dias_ic", "custo_ic_mil"]]
    t = pd.DataFrame([l for l in linhas if l])
    log(t.to_string(index=False))
    b.to_csv(SAIDA / "yvna_cardio_vs_outras_bruta.csv", index=False)
    t.to_csv(SAIDA / "yvna_cardio_vs_outras.csv", index=False)


# ============================================================================
# 3. Desfechos de gravidade + subgrupos
# ============================================================================
DESFECHOS = {"reint_ic_6m": "Reinternou por IC (sim/não)", "n_reint_ic": "Nº de reinternações por IC",
             "dias_ic": "Dias internado por IC", "custo_ic_mil": "Custo das reinternações (R$ mil)",
             "uti_reint": "UTI na reinternação", "obito_reint": "Óbito na reinternação"}


def gravidade(c: pd.DataFrame) -> None:
    secao("3a. COMO O PACIENTE VOLTA (6 meses após o marco), ajustado por complexidade")
    linhas = []
    for expo, nome in [("consulta", "Consulta especializada"), ("cardio", "Cardiologista")]:
        for d in DESFECHOS:
            linhas.append(rr(c, d, expo, nome, extra={"desfecho_nome": DESFECHOS[d]}))
    t = pd.DataFrame([l for l in linhas if l])
    log(t[["analise", "desfecho_nome", "razao", "ic95_inf", "ic95_sup", "p"]].to_string(index=False))
    t.to_csv(SAIDA / "yvna_gravidade.csv", index=False)

    r = c[c["n_reint_ic"] > 0]
    by = r.groupby("cardio").agg(reinternados=("n_reint_ic", "size"),
                                 dias_por_reinternacao=("dias_ic", lambda s: s.sum()),
                                 n=("n_reint_ic", "sum"), custo=("custo_ic", "sum"),
                                 uti=("uti_reint", "mean")).reset_index()
    by["dias_por_reinternacao"] = (by["dias_por_reinternacao"] / by["n"]).round(1)
    by["custo_por_reinternacao"] = (by["custo"] / by["n"]).round(0)
    by["pct_uti"] = (100 * by["uti"]).round(1)
    by["cardio"] = by["cardio"].map({0: "Sem cardiologista", 1: "Com cardiologista"})
    by = by[["cardio", "reinternados", "dias_por_reinternacao", "custo_por_reinternacao", "pct_uti"]]
    by.loc[by["reinternados"] < MIN, by.columns[2:]] = np.nan
    log("\nEntre quem reinternou (descritivo; comparação condicionada ao desfecho):")
    log(by.to_string(index=False))
    by.to_csv(SAIDA / "yvna_reinternados_descritivo.csv", index=False)


def subgrupos(c: pd.DataFrame) -> None:
    secao("3b. CARDIOLOGISTA DENTRO DE GRUPOS PARECIDOS (causa, tipo provável, complexidade)")
    grupos = {
        "Causa isquêmica": c["dx_isquemica"] == 1,
        "Causa hipertensiva (I11/I13)": c["et_hipertensiva"] == 1,
        "Causa valvar": c["et_valvar"] == 1,
        "Cardiomiopatia / Chagas": c["et_cardiomiopatia"] == 1,
        "Fibrilação atrial": c["dx_fa"] == 1,
        "Sem causa registrada": (c[["dx_isquemica", "et_hipertensiva", "et_valvar",
                                    "et_cardiomiopatia", "dx_fa"]].sum(axis=1) == 0),
        "IC com fração reduzida provável": c["icfer_provavel"] == 1,
        "Complexidade baixa": c["complexidade"] == "Baixa",
        "Complexidade média": c["complexidade"] == "Média",
        "Complexidade alta": c["complexidade"] == "Alta",
    }
    tam, linhas = [], []
    for nome, mask in grupos.items():
        s = c[mask]
        n_card = int(s["cardio"].sum())
        tam.append({"grupo": nome, "pessoas": len(s), "com_cardiologista": n_card,
                    "pct_sem_cardio": round(100 * (1 - s["cardio"].mean()), 1) if len(s) else np.nan,
                    "pct_reint_6m": round(100 * s["reint_ic_6m"].mean(), 1) if len(s) else np.nan})
        if len(s) >= 300 and n_card >= 30 and s["reint_ic_6m"].sum() >= 30:
            linhas.append(rr(s, "reint_ic_6m", "cardio", nome))
            linhas.append(rr(s, "dias_ic", "cardio", nome))
    tam = pd.DataFrame(tam)
    for col in ["pessoas", "com_cardiologista"]:
        tam[col] = tam[col].apply(lambda v: v if v >= MIN else f"<{MIN}")
    log(tam.to_string(index=False))
    tam.to_csv(SAIDA / "yvna_subgrupos_n.csv", index=False)
    t = pd.DataFrame([l for l in linhas if l])
    if not t.empty:
        log("\nRR do cardiologista dentro de cada grupo (ajustado):")
        log(t[["analise", "desfecho", "n", "expostos", "razao", "ic95_inf", "ic95_sup", "p"]].to_string(index=False))
        t.to_csv(SAIDA / "yvna_subgrupos.csv", index=False)
    log("Grupos com menos de 300 pessoas ou 30 com cardiologista: sem modelo (pouca informação).")


# ============================================================================
# 1. A pessoa comparada com ela mesma
# ============================================================================
def painel(c: pd.DataFrame, episodios: pd.DataFrame, consultas: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por paciente-mês, do mês seguinte à alta índice até dez/2025 (ou óbito)."""
    b = c[["patient_id", "alta", "adm", "cardio_prev_6m"]].copy()
    b["ini"] = idx_mes(b["alta"]) + 1
    fim_dados = FIM_DADOS.year * 12 + FIM_DADOS.month - 1
    ob = episodios[episodios["obito"] == 1].copy()
    ob["m_obito"] = idx_mes(ob["alta"])
    ob = ob.groupby("patient_id")["m_obito"].max()
    b["fim"] = b["patient_id"].map(ob).fillna(fim_dados).clip(upper=fim_dados).astype(int)
    b = b[b["fim"] >= b["ini"]]

    # 1ª consulta com cardiologista depois da alta
    cc = consultas[consultas["cardio"] == 1].copy()
    cc["m"] = idx_mes(cc["mes"])
    cc = cc.merge(b[["patient_id", "ini"]], on="patient_id")
    primeira = cc[cc["m"] >= cc["ini"]].groupby("patient_id")["m"].min()
    b["m_cardio"] = b["patient_id"].map(primeira)

    rep = (b["fim"] - b["ini"] + 1).values
    p = b.loc[b.index.repeat(rep)].copy()
    p["m"] = p["ini"] + p.groupby(level=0).cumcount()
    p = p.reset_index(drop=True)
    p["t_alta"] = p["m"] - p["ini"] + 1

    e = episodios.copy()
    e["m"] = idx_mes(e["adm"])
    e_ic = e[e["ic"] == 1].groupby(["patient_id", "m"]).agg(int_ic=("ep_num", "count"),
                                                         dias_ic=("dias", "sum"),
                                                         custo_ic=("custo", "sum")).reset_index()
    e_all = e.groupby(["patient_id", "m"]).agg(int_qq=("ep_num", "count"),
                                               custo_qq=("custo", "sum")).reset_index()
    p = p.merge(e_ic, on=["patient_id", "m"], how="left").merge(e_all, on=["patient_id", "m"], how="left")
    for col in ["int_ic", "dias_ic", "custo_ic", "int_qq", "custo_qq"]:
        p[col] = p[col].fillna(0)
    p["faixa_t"] = pd.cut(p["t_alta"], [0, 3, 6, 12, 24, 100], labels=["1-3", "4-6", "7-12", "13-24", "25+"]).astype(str)
    return p


def autocontrolado(p: pd.DataFrame) -> None:
    secao("1. A PESSOA COMPARADA COM ELA MESMA: antes × depois da 1ª consulta com cardiologista")
    novos = p[(p["cardio_prev_6m"] == 0) & p["m_cardio"].notna()].copy()
    novos = novos[novos["m"] != novos["m_cardio"]]  # o mês da 1ª consulta fica de fora
    novos["depois"] = (novos["m"] > novos["m_cardio"]).astype(int)
    n_pac = novos["patient_id"].nunique()
    log(f"Pacientes que começaram com cardiologista após a alta (sem cardiologista nos 6m antes): {n_pac:,}")
    log(f"Pessoas-mês: antes = {int((novos['depois'] == 0).sum()):,} | depois = {int((novos['depois'] == 1).sum()):,}")

    linhas = []
    X_t = pd.get_dummies(novos["faixa_t"], prefix="t", drop_first=True).astype(float)
    for desf, nome, escala in [("int_ic", "Internações por IC", 1), ("dias_ic", "Dias internado por IC", 1),
                               ("custo_ic", "Custo das internações por IC", 100),
                               ("int_qq", "Internações por qualquer causa", 1)]:
        y = np.round(novos[desf] / escala).astype(int)
        for nome_s, filtro in [("principal", np.ones(len(novos), bool)),
                               ("sem os 2 meses antes da consulta", ~((novos["m"] >= novos["m_cardio"] - 2)
                                                                     & (novos["m"] < novos["m_cardio"])))]:
            X = pd.concat([novos[["depois"]], X_t], axis=1)[filtro]
            try:
                m = ConditionalPoisson(y[filtro], X, groups=novos.loc[filtro, "patient_id"]).fit(disp=False)
                b, se = m.params["depois"], m.bse["depois"]
                linhas.append({"desfecho": nome, "analise": nome_s, "pacientes": n_pac,
                               "razao_depois_vs_antes": round(np.exp(b), 3),
                               "ic95_inf": round(np.exp(b - 1.96 * se), 3),
                               "ic95_sup": round(np.exp(b + 1.96 * se), 3),
                               "p": round(m.pvalues["depois"], 4)})
            except Exception as erro:  # noqa: BLE001
                log(f"  [aviso] {nome} ({nome_s}): {erro}")
    t = pd.DataFrame(linhas)
    log(t.to_string(index=False))
    log("Razão < 1 = depois da 1ª consulta com cardiologista a pessoa interna/custa menos que antes "
        "(mesma pessoa, mesmo tempo desde a alta).")
    t.to_csv(SAIDA / "yvna_autocontrolado.csv", index=False)


def antes_depois_com_controle(p: pd.DataFrame) -> None:
    secao("1b. ANTES × DEPOIS COM GRUPO DE COMPARAÇÃO (diferença-em-diferenças)")
    rng = np.random.default_rng(SEED)
    novos = p[(p["cardio_prev_6m"] == 0) & p["m_cardio"].notna()].copy()
    atraso = (novos.drop_duplicates("patient_id")["m_cardio"] - novos.drop_duplicates("patient_id")["ini"]).values
    ctrl = p[(p["cardio_prev_6m"] == 0) & p["m_cardio"].isna()].copy()
    if len(atraso) == 0 or ctrl.empty:
        log("Sem dados suficientes.")
        return
    pac = ctrl.drop_duplicates("patient_id")[["patient_id", "ini"]]
    pac["m_ref"] = pac["ini"] + rng.choice(atraso, len(pac))
    ctrl = ctrl.merge(pac[["patient_id", "m_ref"]], on="patient_id")
    novos["m_ref"] = novos["m_cardio"]
    novos["grupo"], ctrl["grupo"] = "Começou com cardiologista", "Sem cardiologista (comparação)"
    d = pd.concat([novos, ctrl], ignore_index=True)
    d["k"] = d["m"] - d["m_ref"]
    d = d[(d["k"] >= -6) & (d["k"] <= 24) & (d["k"] != 0)]
    d["depois"] = (d["k"] > 0).astype(int)
    d["tratado"] = (d["grupo"] == "Começou com cardiologista").astype(int)

    # Curvas (agregadas) para o gráfico
    curva = d.groupby(["grupo", "k"]).agg(pessoas=("patient_id", "nunique"), int_ic=("int_ic", "mean"),
                                          custo_ic=("custo_ic", "mean"), dias_ic=("dias_ic", "mean")).reset_index()
    curva["int_ic_100pm"] = (100 * curva["int_ic"]).round(2)
    curva["custo_ic_medio"] = curva["custo_ic"].round(1)
    curva.loc[curva["pessoas"] < MIN, ["int_ic_100pm", "custo_ic_medio", "dias_ic"]] = np.nan
    curva.to_csv(SAIDA / "yvna_antes_depois_curvas.csv", index=False)

    linhas = []
    for desf, nome in [("int_ic", "Internações por IC"), ("custo_ic", "Custo das internações por IC"),
                       ("dias_ic", "Dias internado por IC")]:
        try:
            m = smf.glm(f"{desf} ~ tratado * depois + C(faixa_t)", data=d,
                        family=sm.families.Poisson()).fit(cov_type="cluster",
                                                          cov_kwds={"groups": d["patient_id"]})
            b = m.params["tratado:depois"]
            li, ls = m.conf_int().loc["tratado:depois"]
            linhas.append({"desfecho": nome, "razao_did": round(np.exp(b), 3), "ic95_inf": round(np.exp(li), 3),
                           "ic95_sup": round(np.exp(ls), 3), "p": round(m.pvalues["tratado:depois"], 4)})
        except Exception as erro:  # noqa: BLE001
            log(f"  [aviso] DiD {nome}: {erro}")
    t = pd.DataFrame(linhas)
    log(f"Começaram com cardiologista: {novos['patient_id'].nunique():,} | comparação: {ctrl['patient_id'].nunique():,}")
    log(t.to_string(index=False))
    log("Razão < 1 = a queda depois do marco foi MAIOR em quem começou com cardiologista.")
    t.to_csv(SAIDA / "yvna_diferenca_em_diferencas.csv", index=False)

    fig, ax = plt.subplots(1, 2, figsize=(15, 5.5), dpi=200)
    cores = {"Começou com cardiologista": "#E8503A", "Sem cardiologista (comparação)": "#1B2A4A"}
    for g, sub in curva.groupby("grupo"):
        ax[0].plot(sub["k"], sub["custo_ic_medio"], "o-", ms=3, color=cores[g], label=g)
        ax[1].plot(sub["k"], sub["int_ic_100pm"], "o-", ms=3, color=cores[g], label=g)
    for a, tit, yl in [(ax[0], "Custo médio com internações por IC por pessoa-mês", "R$"),
                       (ax[1], "Internações por IC por 100 pessoas-mês", "por 100 pessoas-mês")]:
        a.axvline(0, ls="--", color="gray")
        a.set_title(tit, loc="left", fontweight="bold")
        a.set_xlabel("Meses em relação à 1ª consulta com cardiologista (0)")
        a.set_ylabel(yl)
        a.grid(alpha=0.3)
        a.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(SAIDA / "yvna_antes_depois.png")
    plt.close(fig)


def main() -> None:
    log("CardioRadar — análises propostas pela equipe (comparar iguais com iguais)")
    log("Construindo dados (3-6 min)...")
    ep, episodios, consultas = construir()
    c = coorte(ep, episodios)
    log(f"Coorte índice: {len(c):,} pessoas (coorte {cp.COORTE}; nos dados reais: V0 = 22.099, V1 = 17.885)")
    p = painel(c, episodios, consultas)
    autocontrolado(p)
    antes_depois_com_controle(p)
    cardio_vs_outras(c)
    gravidade(c)
    subgrupos(c)
    (SAIDA / "yvna_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Resultados em {SAIDA} (arquivos yvna_*)")


if __name__ == "__main__":
    main()