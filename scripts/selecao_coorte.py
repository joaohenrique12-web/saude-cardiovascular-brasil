"""
CardioRadar — quem entra na coorte? (orientação do tutor Rodrigo, 06/12)
=======================================================================
A Nexus identifica pacientes por registros ambulatoriais INDIVIDUALIZADOS do SIA
(BPA-I / APAC: CEP + data de nascimento + sexo) e liga as internações do SIH a eles.
Se a "entrada" (1º registro no SIA) acontece DEPOIS da internação índice, a pessoa só
entrou porque sobreviveu e teve atendimento ambulatorial após a alta — possivelmente
a própria consulta que medimos. Este script testa critérios de seleção:

  V0  Coorte original (22.099)
  V1  PRINCIPAL NOVA: excluir quem NÃO tem registro no SIA antes da internação índice
      (estrito: registros do SIA a partir de 2022, mês anterior ao da internação)
  V1b Versão ampla: também mantém quem já tinha registro na Nexus antes de 2022
      (ano_primeiro_registro_nexus < 2022; essa variável não separa SIA de SIH)
  V2  V1 + "1ª internação" mais rígida: sem nenhum registro cardiometabólico antes
      de 2022 (a base não separa a IC antes de 2022; proxy conservador)
  S1  V1 sem pacientes em diálise (APAC de diálise/fístula ou CID de diálise até a alta)
  S2  V1 sem pacientes oncológicos (APAC de quimio/radioterapia ou CID C00–C97 até a alta)
  S3  V1 sem diálise e sem oncológicos

Para cada versão: quantas pessoas saem, perfil, % sem consulta, RR da consulta,
RR do cardiologista e cardiologista na 1ª × 2ª ou mais internação.
E: proporção das internações por I50 do SIH público (2022–2024) que aparecem na
Nexus, por UF de residência, faixa etária e sexo.

Saídas agregadas: resultados/selecao_*.csv e selecao_resumo.txt

Uso:
    python scripts/selecao_coorte.py
"""
import os
import sys
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

os.environ["COORTE"] = "V0"  # este script compara as versões a partir da coorte original
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402
import analises_mentor as am  # noqa: E402
import analises_yvna as ay  # noqa: E402

warnings.filterwarnings("ignore")
SAIDA = cp.SAIDA
MIN = cp.MIN_CELULA
SIH_PUBLICO = cp.RAIZ / "data" / "processed" / "sih"
resumo: list[str] = []

UF_COD = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
          "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
          "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
          "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


def secao(t: str) -> None:
    log("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


SQL_SELECAO = """
CREATE OR REPLACE TEMP TABLE sel_pac AS
SELECT b.patient_id,
       MIN(CASE WHEN ev.base LIKE 'sia%' THEN ev.dt_atend END) AS primeiro_sia,
       MAX(CASE WHEN ev.dt_atend <= b.alta AND (ev.base IN ('sia_at', 'sia_ac')
                 OR ev.cidpri LIKE 'N185%' OR ev.cidpri LIKE 'Z49%' OR ev.cidpri LIKE 'Z992%')
                THEN 1 ELSE 0 END) AS dialise_ate_indice,
       MAX(CASE WHEN ev.dt_atend <= b.alta AND (ev.base IN ('sia_aq', 'sia_ar')
                 OR ev.cidpri BETWEEN 'C00' AND 'C97ZZ')
                THEN 1 ELSE 0 END) AS onco_ate_indice
FROM (SELECT patient_id, adm, alta FROM ep_base WHERE ordem_ic = 1) b
JOIN eventos ev ON ev.patient_id = b.patient_id
GROUP BY 1;

CREATE OR REPLACE TEMP TABLE nexus_ic AS
SELECT DISTINCT atendimento_id, uf_residencia AS uf, YEAR(dt_atend) AS ano,
       nu_idade AS idade, UPPER(nm_sexo) AS sexo
FROM eventos
WHERE base = 'sih_sp' AND cidpri LIKE 'I50%' AND YEAR(dt_atend) BETWEEN 2022 AND 2024;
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
    for comando in (sql + ay.SQL_EXTRA + SQL_SELECAO).split(";"):
        if comando.strip():
            con.execute(comando)
    ep = con.execute("""SELECT f.*, t.et_hipertensiva, t.et_valvar, t.et_cardiomiopatia, t.icfer_provavel
                        FROM ep_final f LEFT JOIN ep_tipo t USING (patient_id, ep_num)""").df()
    episodios = con.execute("SELECT * FROM episodios_c").df()
    sel = con.execute("SELECT * FROM sel_pac").df()
    extra = [c for c in ["ano_primeiro_registro_nexus", "n_cid_cardiometabolicos_distintos_antes_2022"] if c in cols]
    pac = con.execute(f"SELECT patient_id{''.join(', ' + c for c in extra)} FROM pacientes").df()
    nexus_ic = con.execute("SELECT * FROM nexus_ic").df()
    con.close()
    return ep, episodios, sel, pac, nexus_ic


def faixa(idade: pd.Series) -> pd.Series:
    return pd.cut(idade, [-1, 39, 49, 59, 69, 79, 200],
                  labels=["<40", "40-49", "50-59", "60-69", "70-79", "80+"]).astype(str)


# ============================================================================
# Versões da coorte
# ============================================================================
def versoes(c: pd.DataFrame) -> dict:
    adm_mes = pd.to_datetime(c["adm"]).dt.to_period("M").dt.to_timestamp()
    primeiro = pd.to_datetime(c["primeiro_sia"])
    c["entrada_antes_estrito"] = (primeiro < adm_mes).fillna(False).astype(int)
    if "ano_primeiro_registro_nexus" in c:
        c["entrada_antes_amplo"] = ((c["entrada_antes_estrito"] == 1)
                                    | (c["ano_primeiro_registro_nexus"] < 2022)).astype(int)
    else:
        c["entrada_antes_amplo"] = c["entrada_antes_estrito"]
    if "n_cid_cardiometabolicos_distintos_antes_2022" in c:
        c["naive_pre2022"] = (c["n_cid_cardiometabolicos_distintos_antes_2022"].fillna(0) == 0).astype(int)
    else:
        c["naive_pre2022"] = 1
    for col in ["dialise_ate_indice", "onco_ate_indice"]:
        c[col] = c[col].fillna(0).astype(int)
    v1 = c["entrada_antes_estrito"] == 1
    return {
        "V0 Original": pd.Series(True, index=c.index),
        "V1 Entrada no SIA antes do índice (estrito)": v1,
        "V1b Entrada antes do índice (amplo)": c["entrada_antes_amplo"] == 1,
        "V2 V1 + sem registro cardiometabólico antes de 2022": v1 & (c["naive_pre2022"] == 1),
        "S1 V1 sem diálise": v1 & (c["dialise_ate_indice"] == 0),
        "S2 V1 sem oncológicos": v1 & (c["onco_ate_indice"] == 0),
        "S3 V1 sem diálise e sem oncológicos": v1 & (c["dialise_ate_indice"] == 0) & (c["onco_ate_indice"] == 0),
    }


def perfil(c: pd.DataFrame, masks: dict) -> None:
    secao("1. QUANTAS PESSOAS SAEM E COMO O PERFIL MUDA")
    linhas = []
    n0 = len(c)
    for nome, m in masks.items():
        s = c[m]
        if len(s) < MIN:
            linhas.append({"versao": nome, "pessoas": f"<{MIN}"})
            continue
        linhas.append({
            "versao": nome, "pessoas": len(s), "excluidos_vs_V0": n0 - len(s),
            "pct_da_V0": round(100 * len(s) / n0, 1),
            "idade_media": round(s["idade"].mean(), 1),
            "pct_masculino": round(100 * s["sexo"].astype(str).str.upper().str.startswith("M").mean(), 1),
            "pct_uti": round(100 * s["uti"].mean(), 1),
            "dias_mediana": float(s["dias"].median()),
            "pct_internacao_6m_antes": round(100 * (s["int_prev_6m"] > 0).mean(), 1),
            "pct_sia_6m_antes": round(100 * (s["meses_sia_6m"] > 0).mean(), 1),
            "pct_diabetes": round(100 * s["dx_diabetes"].mean(), 1),
            "pct_dialise": round(100 * s["dialise_ate_indice"].mean(), 1),
            "pct_onco": round(100 * s["onco_ate_indice"].mean(), 1),
            "pct_sudeste": round(100 * (s["regiao"] == "Sudeste").mean(), 1),
            "pct_nordeste": round(100 * (s["regiao"] == "Nordeste").mean(), 1),
            "pct_sul": round(100 * (s["regiao"] == "Sul").mean(), 1),
        })
    t = pd.DataFrame(linhas)
    log(t.T.to_string(header=False))
    t.to_csv(SAIDA / "selecao_perfil.csv", index=False)

    # Quem entrou DEPOIS do índice: quando foi o 1º registro no SIA e o que era
    depois = c[c["entrada_antes_estrito"] == 0]
    meses = (ay.idx_mes(depois["primeiro_sia"]) - ay.idx_mes(depois["alta"])) if len(depois) else pd.Series(dtype=float)
    log(f"\nEntraram no SIA depois do índice (estrito): {len(depois):,} ({100 * len(depois) / n0:.1f}%)")
    if len(depois):
        log(f"  Meses entre a alta e o 1º registro no SIA: mediana {meses.median():.0f} | "
            f"≤3 meses (dentro da janela de exposição): {100 * (meses <= 3).mean():.1f}%")
        log(f"  % 'com consulta especializada' entre eles: {100 * depois['consulta'].mean():.1f}% "
            f"(vs {100 * c.loc[c['entrada_antes_estrito'] == 1, 'consulta'].mean():.1f}% entre quem entrou antes)")


def resultados(c: pd.DataFrame, ep_all: pd.DataFrame, masks: dict) -> None:
    secao("2. RESULTADOS PRINCIPAIS EM CADA VERSÃO DA COORTE")
    linhas = []
    for nome, m in masks.items():
        s = c[m]
        if len(s) < 500:
            log(f"{nome}: poucos pacientes ({len(s)}), sem modelo.")
            continue
        r_cons = ay.rr(s, "reint_ic_6m", "consulta", nome, ajuste=am.AJUSTE_EP)
        r_card = ay.rr(s, "reint_ic_6m", "cardio", nome, ajuste=am.AJUSTE_EP)
        pac = set(s["patient_id"])
        e2 = ep_all[(ep_all["patient_id"].isin(pac)) & (ep_all["ordem_cat"] == "2ª ou mais")]
        r_2 = am.rr_cluster(e2, "cardio", nome) if len(e2) >= 300 and e2["cardio"].sum() >= 30 else None
        fmt = lambda r, k="rr": (f"{r[k]:.2f} ({r['ic95_inf']:.2f}–{r['ic95_sup']:.2f})" if r else "—")  # noqa: E731
        linhas.append({
            "versao": nome, "pessoas": len(s),
            "pct_sem_consulta": round(100 * (1 - s["consulta"].mean()), 1),
            "pct_sem_cardio": round(100 * (1 - s["cardio"].mean()), 1),
            "pct_reint_6m": round(100 * s["reint_ic_6m"].mean(), 1),
            "RR_consulta": fmt(r_cons, "razao"), "RR_cardio_1a": fmt(r_card, "razao"),
            "RR_cardio_2a_ou_mais": fmt(r_2), "episodios_2a_ou_mais": len(e2),
        })
    t = pd.DataFrame(linhas)
    log(t.to_string(index=False))
    t.to_csv(SAIDA / "selecao_resultados.csv", index=False)
    log("RR ajustados (Poisson robusta); 2ª ou mais: todas as internações seguintes, erro agrupado por paciente.")


# ============================================================================
# Representatividade: Nexus × SIH público
# ============================================================================
def representatividade(nexus_ic: pd.DataFrame) -> None:
    secao("3. QUANTO DAS INTERNAÇÕES POR I50 DO SIH (2022–2024) APARECE NA NEXUS?")
    arquivos = [a for a in sorted(SIH_PUBLICO.glob("sih_cv_*_*.parquet"))
                if "PARCIAL" not in a.name and any(f"_{ano}" in a.name for ano in (2022, 2023, 2024))]
    if not arquivos:
        log("Arquivos do SIH público não encontrados em data/processed/sih (rode baixar_dados.py).")
        return
    partes = []
    for a in arquivos:
        d = pd.read_parquet(a, columns=None)
        d = d[d["DIAG_PRINC"].astype(str).str.upper().str.startswith("I50")]
        partes.append(d)
    sih = pd.concat(partes, ignore_index=True)
    if "N_AIH" in sih:
        sih = sih.drop_duplicates("N_AIH")
    sih["uf"] = sih["MUNIC_RES"].astype(str).str[:2].map(UF_COD)
    idade = pd.to_numeric(sih["IDADE"], errors="coerce")
    if "COD_IDADE" in sih:
        idade = idade.where(sih["COD_IDADE"].astype(str) == "4", 0)
    sih["faixa"] = faixa(idade)
    sih["sexo"] = sih["SEXO"].astype(str).map({"1": "MASCULINO", "3": "FEMININO", "2": "FEMININO"}).fillna("IGNORADO")
    anos = sorted({int(a.stem.split("_")[-1]) for a in arquivos})
    log(f"SIH público: {len(sih):,} AIHs com CID principal I50 ({', '.join(map(str, anos))}); "
        f"arquivos lidos: {len(arquivos)}")
    nx = nexus_ic[nexus_ic["ano"].isin(anos)].copy()
    nx["faixa"] = faixa(pd.to_numeric(nx["idade"], errors="coerce").where(lambda s: s < 150))
    log(f"Nexus: {len(nx):,} AIHs com CID principal I50 nos mesmos anos "
        f"→ {100 * len(nx) / len(sih):.1f}% do SIH")

    for var, rot in [("uf", "UF de residência"), ("faixa", "Faixa etária"), ("sexo", "Sexo")]:
        a = sih.groupby(var).size().rename("aih_sih")
        b = nx.groupby(var).size().rename("aih_nexus")
        t = pd.concat([a, b], axis=1).fillna(0).astype(int).reset_index().rename(columns={"index": var})
        t["cobertura_pct"] = (100 * t["aih_nexus"] / t["aih_sih"].replace(0, np.nan)).round(1)
        t["dist_sih_pct"] = (100 * t["aih_sih"] / t["aih_sih"].sum()).round(1)
        t["dist_nexus_pct"] = (100 * t["aih_nexus"] / max(t["aih_nexus"].sum(), 1)).round(1)
        t.loc[t["aih_nexus"] < MIN, ["aih_nexus", "cobertura_pct", "dist_nexus_pct"]] = np.nan
        log(f"\nPor {rot}:")
        log(t.sort_values("cobertura_pct", ascending=False).to_string(index=False))
        t.to_csv(SAIDA / f"selecao_cobertura_{var}.csv", index=False)
    log("\nCobertura = AIHs I50 na Nexus ÷ AIHs I50 no SIH público (mesmos anos, por residência). "
        "A Nexus inclui só pacientes com registros cardiometabólicos repetidos e identificáveis no SIA.")


def main() -> None:
    log("CardioRadar — seleção da coorte (orientação do tutor)")
    log("Construindo dados (3-6 min)...")
    ep, episodios, sel, pac, nexus_ic = construir()
    c = ay.coorte(ep, episodios)
    c = c.merge(sel, on="patient_id", how="left").merge(pac, on="patient_id", how="left")
    log(f"Coorte original: {len(c):,} pessoas")
    masks = versoes(c)
    perfil(c, masks)
    ep_all = am.preparar(ep)
    ep_all = ep_all[(ep_all["morreu_antes"] == 0) & (ep_all["internado_marco"] == 0)]
    resultados(c, ep_all, masks)
    representatividade(nexus_ic)
    (SAIDA / "selecao_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Resultados em {SAIDA} (arquivos selecao_*)")


if __name__ == "__main__":
    main()