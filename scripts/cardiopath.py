"""
CardioPath + CardioRadar — Study-a-thon RWE Brasil 2026
=======================================================
Coorte de insuficiência cardíaca (IC) na base Nexus Cardiometabólico.

Pergunta (CardioPath): consulta médica especializada registrada nos 3 meses
após a alta por IC está associada a menor reinternação por IC nos 6 meses
seguintes?
Retrato (CardioRadar): quem fica sem acompanhamento (consulta e
dapagliflozina) após a alta, por UF, sexo, raça/cor e faixa etária.

Desenho
-------
- Episódio: AIHs do mesmo paciente sobrepostas ou separadas por até 1 dia
  viram um episódio só (transferências).
- Índice: PRIMEIRO episódio com CID principal I50 do paciente na base,
  com internação a partir de 01/07/2022 (6 meses de histórico basal),
  alta até 31/03/2025 e saída sem óbito.
- Exposição: os 3 meses-calendário completos APÓS o mês da alta
  (o mês da alta fica fora, porque no SIA a data é mensal).
- Marco (landmark): 1º dia do mês seguinte à janela. Exclui quem morreu
  internado antes do marco ou estava internado no marco.
- Desfecho primário: novo episódio com CID principal I50, internação em
  [marco, marco + 6 meses). Secundário: qualquer internação.
- Modelo: Poisson com variância robusta (HC0) -> risco relativo (RR),
  ajustado por idade (spline), sexo, UF, ano/trimestre da alta, UTI no
  índice, duração do índice e uso de serviços nos 6 meses anteriores.

Saídas (só agregados, células < 10 pessoas suprimidas):
    resultados/cardiopath_resumo.txt
    resultados/*.csv  (tabelas para pôster e dashboard)

Uso:
    pip install statsmodels
    python scripts/cardiopath.py
"""
import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
import statsmodels.api as sm
import warnings

warnings.filterwarnings("ignore")

RAIZ = Path(__file__).resolve().parent.parent
BANCO = RAIZ / "data" / "nexus" / "studyathon.duckdb"
SAIDA = RAIZ / "resultados"
SAIDA.mkdir(exist_ok=True)

INICIO_INDICE = "2022-07-01"
FIM_ALTA = "2025-03-31"
CONSULTAS = ("0301010072", "0301010307")
DAPA = "0604820011"  # DAPAGLIFLOZINA 10 MG
MIN_CELULA = 10

# Coorte (orientação do tutor, 06/12):
#   V1 (padrão) = só quem já tinha registro no SIA ANTES do mês da 1ª internação por IC
#                 (a "entrada" na Nexus não depende do atendimento pós-alta)
#   V0          = coorte original (sem esse critério)
# Para rodar a original:  COORTE=V0 python scripts/cardiopath.py
COORTE = os.environ.get("COORTE", "V1").strip().upper()
COND_FORA = {
    "V0": "FALSE",
    "V1": ("p.adm < DATE '{ini}' OR s.primeiro_sia IS NULL "
           "OR s.primeiro_sia >= DATE_TRUNC('month', p.adm)"),
}[COORTE].replace("{ini}", INICIO_INDICE)

linhas_resumo: list[str] = []


def log(texto: str = "") -> None:
    print(texto)
    linhas_resumo.append(texto)


# ----------------------------------------------------------------------------
# 1. Construção da coorte (DuckDB)
# ----------------------------------------------------------------------------
SQL_COORTE = f"""
-- 1a. Uma linha por AIH
CREATE OR REPLACE TEMP TABLE aih AS
SELECT patient_id, atendimento_id,
       MIN(dt_atend) AS adm,
       COALESCE(MAX(dt_saida_inter), MIN(dt_atend)) AS alta,
       MAX(CASE WHEN cidpri LIKE 'I50%' THEN 1 ELSE 0 END) AS ic,
       MAX(CASE WHEN morte = 'Com óbito' THEN 1 ELSE 0 END) AS obito,
       MAX(COALESCE(qt_diarias_uti, 0)) AS diarias_uti
FROM eventos
WHERE base = 'sih_sp'
GROUP BY 1, 2;

-- 1b. Junta AIHs sobrepostas ou separadas por até 1 dia em episódios
CREATE OR REPLACE TEMP TABLE aih_ord AS
SELECT *,
       MAX(alta) OVER (PARTITION BY patient_id ORDER BY adm, alta, atendimento_id
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS alta_ant_max
FROM aih;

CREATE OR REPLACE TEMP TABLE aih_ep AS
SELECT *,
       SUM(CASE WHEN alta_ant_max IS NULL OR adm > alta_ant_max + INTERVAL 1 DAY
                THEN 1 ELSE 0 END)
           OVER (PARTITION BY patient_id ORDER BY adm, alta, atendimento_id
                 ROWS UNBOUNDED PRECEDING) AS ep_num
FROM aih_ord;

CREATE OR REPLACE TEMP TABLE episodios AS
SELECT patient_id, ep_num,
       MIN(adm) AS adm, MAX(alta) AS alta,
       MAX(ic) AS ic, MAX(obito) AS obito, MAX(diarias_uti) AS diarias_uti,
       COUNT(*) AS n_aih
FROM aih_ep
GROUP BY 1, 2;

-- 1c. Primeiro episódio de IC de cada paciente
CREATE OR REPLACE TEMP TABLE primeiro_ic AS
SELECT * FROM (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY patient_id ORDER BY adm) AS rn
    FROM episodios WHERE ic = 1
) WHERE rn = 1;

-- 1c2. Fora da coorte (critério de entrada no SIA, vazio na V0)
CREATE OR REPLACE TEMP TABLE fora_coorte AS
SELECT p.patient_id
FROM primeiro_ic p
LEFT JOIN (SELECT patient_id, MIN(dt_atend) AS primeiro_sia
           FROM eventos WHERE base LIKE 'sia%' GROUP BY 1) s USING (patient_id)
WHERE {COND_FORA};

-- 1d. Elegíveis: índice no período, alta com vida
CREATE OR REPLACE TEMP TABLE indice AS
SELECT patient_id, adm AS adm_indice, alta AS alta_indice,
       diarias_uti AS uti_indice,
       DATE_DIFF('day', adm, alta) AS dias_indice,
       DATE_TRUNC('month', alta) + INTERVAL 1 MONTH AS ini_expo,
       DATE_TRUNC('month', alta) + INTERVAL 4 MONTH AS marco
FROM primeiro_ic
WHERE adm >= DATE '{INICIO_INDICE}'
  AND alta <= DATE '{FIM_ALTA}'
  AND obito = 0;

-- 1e. Óbito hospitalar ou internação em andamento antes/no marco
CREATE OR REPLACE TEMP TABLE excluir_marco AS
SELECT DISTINCT i.patient_id,
       MAX(CASE WHEN e.obito = 1 AND e.alta < i.marco THEN 1 ELSE 0 END)
           OVER (PARTITION BY i.patient_id) AS morreu_antes,
       MAX(CASE WHEN e.adm < i.marco AND e.alta >= i.marco THEN 1 ELSE 0 END)
           OVER (PARTITION BY i.patient_id) AS internado_no_marco,
       MAX(CASE WHEN e.adm > i.alta_indice AND e.adm < i.marco THEN 1 ELSE 0 END)
           OVER (PARTITION BY i.patient_id) AS reint_janela
FROM indice i
JOIN episodios e ON e.patient_id = i.patient_id AND e.adm > i.adm_indice;

-- 1f. Exposição: meses com consulta / cardiologista / dapagliflozina na janela
CREATE OR REPLACE TEMP TABLE expo AS
SELECT i.patient_id,
       COUNT(DISTINCT CASE WHEN LPAD(ev.proc_id, 10, '0') IN {CONSULTAS}
                           THEN DATE_TRUNC('month', ev.dt_atend) END) AS meses_consulta,
       COUNT(DISTINCT CASE WHEN LPAD(ev.proc_id, 10, '0') IN {CONSULTAS}
                            AND ev.nm_cboprof = 'Médico cardiologista'
                           THEN DATE_TRUNC('month', ev.dt_atend) END) AS meses_cardio,
       MAX(CASE WHEN LPAD(ev.proc_id, 10, '0') = '{DAPA}' THEN 1 ELSE 0 END) AS dapa_pos
FROM indice i
JOIN eventos ev
  ON ev.patient_id = i.patient_id
 AND ev.base LIKE 'sia%'
 AND ev.dt_atend >= i.ini_expo AND ev.dt_atend < i.marco
GROUP BY 1;

-- 1g. Dapagliflozina ANTES do índice (já usava?)
CREATE OR REPLACE TEMP TABLE dapa_pre AS
SELECT DISTINCT i.patient_id, 1 AS dapa_pre
FROM indice i JOIN eventos ev ON ev.patient_id = i.patient_id
WHERE LPAD(ev.proc_id, 10, '0') = '{DAPA}'
  AND ev.dt_atend < DATE_TRUNC('month', i.adm_indice);

-- 1h. Uso de serviços nos 6 meses antes da internação índice
CREATE OR REPLACE TEMP TABLE basal AS
SELECT i.patient_id,
       COUNT(DISTINCT CASE WHEN e.adm >= i.adm_indice - INTERVAL 6 MONTH
                            AND e.adm < i.adm_indice THEN e.ep_num END) AS internacoes_previas
FROM indice i LEFT JOIN episodios e ON e.patient_id = i.patient_id
GROUP BY 1;

CREATE OR REPLACE TEMP TABLE basal_sia AS
SELECT i.patient_id, COUNT(DISTINCT DATE_TRUNC('month', ev.dt_atend)) AS meses_sia_previos
FROM indice i JOIN eventos ev ON ev.patient_id = i.patient_id
WHERE ev.base LIKE 'sia%'
  AND ev.dt_atend >= DATE_TRUNC('month', i.adm_indice) - INTERVAL 6 MONTH
  AND ev.dt_atend < DATE_TRUNC('month', i.adm_indice)
GROUP BY 1;

-- 1i. Desfechos nos 6 meses após o marco
CREATE OR REPLACE TEMP TABLE desfecho AS
SELECT i.patient_id,
       MAX(CASE WHEN e.ic = 1 THEN 1 ELSE 0 END) AS reint_ic,
       1 AS reint_qualquer,
       MAX(e.obito) AS obito_hosp_seguimento
FROM indice i JOIN episodios e ON e.patient_id = i.patient_id
WHERE e.adm >= i.marco AND e.adm < i.marco + INTERVAL 6 MONTH
GROUP BY 1;

-- 1j. Tabela analítica
CREATE OR REPLACE TEMP TABLE analitica AS
SELECT i.*,
       p.sexo, p.raca_cor, p.uf_residencia, p.ano_nascimento,
       YEAR(i.alta_indice) - p.ano_nascimento AS idade,
       COALESCE(x.morreu_antes, 0) AS morreu_antes,
       COALESCE(x.internado_no_marco, 0) AS internado_no_marco,
       COALESCE(x.reint_janela, 0) AS reint_janela,
       COALESCE(ex.meses_consulta, 0) AS meses_consulta,
       COALESCE(ex.meses_cardio, 0) AS meses_cardio,
       COALESCE(ex.dapa_pos, 0) AS dapa_pos,
       COALESCE(dp.dapa_pre, 0) AS dapa_pre,
       COALESCE(b.internacoes_previas, 0) AS internacoes_previas,
       COALESCE(bs.meses_sia_previos, 0) AS meses_sia_previos,
       COALESCE(d.reint_ic, 0) AS reint_ic,
       COALESCE(d.reint_qualquer, 0) AS reint_qualquer,
       CASE WHEN i.patient_id IN (SELECT patient_id FROM fora_coorte) THEN 1 ELSE 0 END AS fora_entrada
FROM indice i
JOIN pacientes p USING (patient_id)
LEFT JOIN excluir_marco x USING (patient_id)
LEFT JOIN expo ex USING (patient_id)
LEFT JOIN dapa_pre dp USING (patient_id)
LEFT JOIN basal b USING (patient_id)
LEFT JOIN basal_sia bs USING (patient_id)
LEFT JOIN desfecho d USING (patient_id);
"""


def construir_coorte() -> pd.DataFrame:
    con = duckdb.connect(str(BANCO), read_only=True)
    con.execute("SET preserve_insertion_order = false")
    for comando in SQL_COORTE.split(";"):
        if comando.strip():
            con.execute(comando)
    df = con.execute("SELECT * FROM analitica").df()
    con.close()
    return df


# ----------------------------------------------------------------------------
# 2. Preparação
# ----------------------------------------------------------------------------
def faixa_etaria(idade: float) -> str:
    for limite, rotulo in [(40, "18-39"), (50, "40-49"), (60, "50-59"),
                           (70, "60-69"), (80, "70-79")]:
        if idade < limite:
            return rotulo
    return "80+"


def regiao(uf: str) -> str:
    grupos = {
        "Norte": {"AC", "AM", "AP", "PA", "RO", "RR", "TO"},
        "Nordeste": {"AL", "BA", "CE", "MA", "PB", "PE", "PI", "RN", "SE"},
        "Sudeste": {"ES", "MG", "RJ", "SP"},
        "Sul": {"PR", "RS", "SC"},
        "Centro-Oeste": {"DF", "GO", "MS", "MT"},
    }
    for nome, ufs in grupos.items():
        if uf in ufs:
            return nome
    return "Ignorado"


def preparar(df: pd.DataFrame) -> pd.DataFrame:
    log("=" * 70)
    log(f"FLUXO DA COORTE (STROBE) — versão {COORTE}")
    log("=" * 70)
    log(f"Índices elegíveis (1º episódio de IC, alta com vida, período): {len(df):,}")
    passos = [
        ("idade entre 18 e 110 anos", (df["idade"] >= 18) & (df["idade"] <= 110)),
        ("sem óbito hospitalar antes do marco", df["morreu_antes"] == 0),
        ("não internado no marco", df["internado_no_marco"] == 0),
    ]
    if COORTE != "V0":
        passos.append(("1º registro no SIA antes da internação índice (entrada na Nexus)",
                       df["fora_entrada"] == 0))
    fluxo = [{"etapa": "Índices elegíveis (1º episódio de IC, alta com vida)",
              "excluidos": 0, "restantes": len(df)}]
    for rotulo, filtro in passos:
        antes = len(df)
        df = df[filtro]
        log(f"  - {rotulo}: excluídos {antes - len(df):,} -> {len(df):,}")
        fluxo.append({"etapa": rotulo, "excluidos": antes - len(df), "restantes": len(df)})
    log(f"COORTE ANALÍTICA: {len(df):,} pessoas")
    pd.DataFrame(fluxo).to_csv(SAIDA / "fluxo_coorte.csv", index=False)

    df = df.copy()
    df["consulta"] = (df["meses_consulta"] > 0).astype(int)
    df["cardio"] = (df["meses_cardio"] > 0).astype(int)
    df["ilar"] = ((3 - df["meses_consulta"].clip(upper=3)) / 3 * 100).round(1)
    df["faixa_etaria"] = df["idade"].apply(faixa_etaria)
    df["regiao"] = df["uf_residencia"].fillna("").apply(regiao)
    df["sexo"] = df["sexo"].fillna("Ignorado")
    df["raca_cor"] = df["raca_cor"].fillna("Ignorado")
    df["uf_residencia"] = df["uf_residencia"].fillna("Ignorado")
    df["uti"] = (df["uti_indice"] > 0).astype(int)
    alta = pd.to_datetime(df["alta_indice"])
    df["ano_tri"] = alta.dt.year.astype(str) + "T" + alta.dt.quarter.astype(str)
    df["log_dias"] = np.log1p(df["dias_indice"].clip(lower=0))
    df["log_int_prev"] = np.log1p(df["internacoes_previas"])
    return df


# ----------------------------------------------------------------------------
# 3. Modelos
# ----------------------------------------------------------------------------
AJUSTE = ("bs(idade, df=4) + C(sexo) + C(uf_residencia) + C(ano_tri) + uti"
          " + log_dias + log_int_prev + meses_sia_previos")


def ajuste_valido(df: pd.DataFrame) -> str:
    """Remove do ajuste as variáveis sem variação (evita matriz singular)."""
    termos = []
    for termo in AJUSTE.split(" + "):
        termo = termo.strip()
        col = termo.split("(")[-1].split(",")[0].rstrip(")") if "(" in termo else termo
        if col in df and df[col].nunique(dropna=True) > 1:
            termos.append(termo)
    return " + ".join(termos) if termos else "1"


def rr(df: pd.DataFrame, desfecho: str, exposicao: str, rotulo: str) -> dict:
    formula = f"{desfecho} ~ {exposicao} + {ajuste_valido(df)}"
    try:
        m = smf.glm(formula, data=df, family=sm.families.Poisson()).fit(cov_type="HC0")
        prefixos = [e.strip() for e in exposicao.split("+")]
        termos = [t for t in m.params.index if any(t.startswith(pf) for pf in prefixos)]
        out = []
        for t in termos:
            b, (li, ls) = m.params[t], m.conf_int().loc[t]
            out.append({"analise": rotulo, "termo": t, "n": int(m.nobs),
                        "rr": np.exp(b), "ic95_inf": np.exp(li), "ic95_sup": np.exp(ls),
                        "p": m.pvalues[t]})
        return out
    except Exception as erro:  # noqa: BLE001
        log(f"  [aviso] modelo '{rotulo}' não convergiu: {erro}")
        return []


def tabela_bruta(df: pd.DataFrame, grupo: str, desfecho: str) -> pd.DataFrame:
    t = df.groupby(grupo).agg(pessoas=(desfecho, "size"), eventos=(desfecho, "sum")).reset_index()
    t["percentual"] = (100 * t["eventos"] / t["pessoas"]).round(1)
    return t


def suprimir(t: pd.DataFrame, cols=("pessoas", "eventos")) -> pd.DataFrame:
    """Suprime só a célula com < MIN_CELULA pessoas (e o % calculado a partir dela).
    A linha inteira só é suprimida quando o total de pessoas do grupo é < MIN_CELULA."""
    t = t.copy()
    total = "pessoas" if "pessoas" in t else None
    linha = (t[total] < MIN_CELULA) if total else np.zeros(len(t), dtype=bool)
    for c in t.columns:
        if c in cols or c.startswith("percentual") or c.startswith("pct_"):
            t[c] = t[c].astype("object")
    for c in cols:
        if c not in t:
            continue
        m = linha | (pd.to_numeric(t[c], errors="coerce") < MIN_CELULA)
        t.loc[m, c] = f"<{MIN_CELULA}"
        for p in (f"pct_{c}", "percentual" if c == "eventos" else None):
            if p and p in t:
                t.loc[m, p] = None
    for c in t.columns:
        if c.startswith("percentual") or c.startswith("pct_"):
            t.loc[linha, c] = None
    return t


def main() -> None:
    log("CardioPath + CardioRadar — construindo a coorte (1-3 min)...")
    df = preparar(construir_coorte())

    log("\n" + "=" * 70)
    log("CARDIOPATH: CONSULTA NOS 3 MESES APÓS A ALTA x REINTERNAÇÃO POR IC EM 6 MESES")
    log("=" * 70)
    bruta = tabela_bruta(df, "consulta", "reint_ic")
    bruta["consulta"] = bruta["consulta"].map({0: "Nenhuma", 1: "Ao menos um mês"})
    log(bruta.to_string(index=False))
    log(f"\nSem consulta registrada nos 3 meses: {100 * (1 - df['consulta'].mean()):.1f}%")
    log(f"Reinternação por IC em 6 meses (geral): {100 * df['reint_ic'].mean():.1f}%")

    resultados = []
    resultados += rr(df, "reint_ic", "consulta", "Primário: consulta x nenhuma")
    resultados += rr(df[df["reint_janela"] == 0], "reint_ic", "consulta",
                     "Sens.: sem reinternação na janela")
    resultados += rr(df, "reint_ic", "cardio", "Sens.: só cardiologista (exploratório)")
    resultados += rr(df, "reint_qualquer", "consulta", "Secundário: qualquer internação")
    resultados += rr(df, "reint_ic", "dapa_pos", "Exploratório: dapagliflozina pós-alta")
    # Usuário novo (padrão em farmacoepidemiologia): exclui quem já usava antes
    resultados += rr(df[df["dapa_pre"] == 0], "reint_ic", "dapa_pos",
                     "Dapa: só usuários novos (sem uso prévio)")
    # Dapagliflozina independente da consulta com cardiologista
    resultados += rr(df, "reint_ic", "dapa_pos + cardio",
                     "Dapa: ajustado também por cardiologista")
    resultados += rr(df[df["reint_janela"] == 0], "reint_ic", "dapa_pos",
                     "Dapa: sem reinternação na janela")
    resultados += rr(df, "reint_qualquer", "dapa_pos", "Dapa: qualquer internação")

    df["ilar_cat"] = df["ilar"].astype(str)
    niveis = sorted(df["ilar_cat"].unique(), key=float)
    if len(niveis) > 1:
        ref = niveis[0]
        resultados += rr(df, "reint_ic", f"C(ilar_cat, Treatment('{ref}'))",
                         f"CardioRadar: ILAR (ref. {ref}%)")

    res = pd.DataFrame(resultados)
    if not res.empty:
        res[["rr", "ic95_inf", "ic95_sup"]] = res[["rr", "ic95_inf", "ic95_sup"]].round(3)
        res["p"] = res["p"].round(4)
        log("\nRISCOS RELATIVOS AJUSTADOS (Poisson robusta HC0)")
        log(res.to_string(index=False))
        res.to_csv(SAIDA / "modelos_rr.csv", index=False)

    log("\n" + "=" * 70)
    log("CARDIORADAR: LACUNAS APÓS A ALTA (para o dashboard)")
    log("=" * 70)
    ilar = tabela_bruta(df, "ilar", "reint_ic")
    log(ilar.to_string(index=False))
    suprimir(ilar).to_csv(SAIDA / "ilar_reinternacao.csv", index=False)

    log(f"\nDapagliflozina nos 3 meses pós-alta: {100 * df['dapa_pos'].mean():.1f}%"
        f" | já usava antes do índice: {100 * df['dapa_pre'].mean():.1f}%")

    # Equidade: quem fica sem consulta / sem dapagliflozina
    for grupo in ["uf_residencia", "regiao", "sexo", "raca_cor", "faixa_etaria"]:
        t = df.groupby(grupo).agg(
            pessoas=("consulta", "size"),
            sem_consulta=("consulta", lambda s: int((s == 0).sum())),
            sem_cardio=("cardio", lambda s: int((s == 0).sum())),
            com_dapa=("dapa_pos", "sum"),
            reint_ic=("reint_ic", "sum"),
        ).reset_index()
        t["pct_sem_consulta"] = (100 * t["sem_consulta"] / t["pessoas"]).round(1)
        t["pct_sem_cardio"] = (100 * t["sem_cardio"] / t["pessoas"]).round(1)
        t["pct_com_dapa"] = (100 * t["com_dapa"] / t["pessoas"]).round(1)
        t["pct_reint_ic"] = (100 * t["reint_ic"] / t["pessoas"]).round(1)
        t = suprimir(t, cols=("pessoas", "sem_consulta", "sem_cardio", "com_dapa", "reint_ic"))
        t.to_csv(SAIDA / f"lacuna_por_{grupo}.csv", index=False)
        if grupo != "uf_residencia":
            log(f"\nPor {grupo}:")
            log(t[[grupo, "pessoas", "pct_sem_consulta", "pct_sem_cardio",
                   "pct_com_dapa", "pct_reint_ic"]].to_string(index=False))

    # Perfil da coorte (Tabela 1)
    tab1 = []
    for grupo in ["sexo", "raca_cor", "faixa_etaria", "regiao"]:
        for (valor, sub) in df.groupby(grupo):
            for col, rot in [("consulta", "Com consulta"), (None, "Total")]:
                s = sub if col is None else sub[sub[col] == 1]
                tab1.append({"variavel": grupo, "categoria": valor, "grupo": rot, "pessoas": len(s)})
    tab1 = pd.DataFrame(tab1).pivot_table(index=["variavel", "categoria"], columns="grupo",
                                          values="pessoas", aggfunc="sum").reset_index()
    for c in ("Com consulta", "Total"):
        if c in tab1:
            tab1[c] = tab1[c].apply(lambda v: f"<{MIN_CELULA}" if v < MIN_CELULA else int(v))
    tab1.to_csv(SAIDA / "tabela1_perfil.csv", index=False)

    (SAIDA / "cardiopath_resumo.txt").write_text("\n".join(linhas_resumo), encoding="utf-8")
    log(f"\n✅ Resultados salvos em {SAIDA}")


if __name__ == "__main__":
    main()