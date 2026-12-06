"""
CardioRadar — análises finais na coorte corrigida (ideias da Yvna e da Silvia)
=============================================================================
Roda na coorte definida em cardiopath.COORTE (padrão V1: registro no SIA antes
da 1ª internação por IC, como pediu o tutor).

  1. Custo hospitalar após a 1ª alta (ideia da Yvna): soma do valor das AIHs
     nos 6 e 12 meses após o marco, qualquer causa e só IC, com × sem consulta
     e com × sem cardiologista (razão de médias ajustada; NÃO é "economia").
  2. Tempo até a 1ª consulta especializada / com cardiologista após a alta,
     em meses (as datas do SIA são mensais): % acumulado em 1, 3, 6 e 12 meses,
     geral e por região.
  3. Teleconsulta (ideia da Silvia): quanto das consultas após a alta foi
     teleconsulta (SIGTAP 0301010307).

Saídas agregadas: resultados/final_*.csv e final_resumo.txt

Uso:
    python scripts/analises_finais.py
"""
import sys
import warnings
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardiopath as cp  # noqa: E402
import analises_mentor as am  # noqa: E402
import analises_yvna as ay  # noqa: E402

warnings.filterwarnings("ignore")
SAIDA = cp.SAIDA
MIN = cp.MIN_CELULA
FIM_DADOS = pd.Timestamp("2025-12-31")
TELE = "0301010307"
resumo: list[str] = []


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


def secao(t: str) -> None:
    log("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


SQL_TELE = f"""
CREATE OR REPLACE TEMP TABLE consultas_pos AS
SELECT b.patient_id, DATE_TRUNC('month', ev.dt_atend) AS mes,
       LPAD(ev.proc_id, 10, '0') AS codigo,
       CASE WHEN ev.nm_cboprof = 'Médico cardiologista' THEN 1 ELSE 0 END AS cardio
FROM ep_base b
JOIN eventos ev ON ev.patient_id = b.patient_id AND ev.base LIKE 'sia%'
 AND LPAD(ev.proc_id, 10, '0') IN {cp.CONSULTAS}
 AND ev.dt_atend >= b.ini_expo AND ev.dt_atend < b.ini_expo + INTERVAL 12 MONTH
WHERE b.ordem_ic = 1;

CREATE OR REPLACE TEMP TABLE consultas_ano AS
SELECT YEAR(dt_atend) AS ano, LPAD(proc_id, 10, '0') AS codigo, COUNT(*) AS registros
FROM eventos
WHERE base LIKE 'sia%' AND LPAD(proc_id, 10, '0') IN {cp.CONSULTAS}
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
    for comando in (sql + ay.SQL_EXTRA + SQL_TELE).split(";"):
        if comando.strip():
            con.execute(comando)
    ep = con.execute("""SELECT f.*, t.et_hipertensiva, t.et_valvar, t.et_cardiomiopatia, t.icfer_provavel
                        FROM ep_final f LEFT JOIN ep_tipo t USING (patient_id, ep_num)""").df()
    episodios = con.execute("SELECT * FROM episodios_c").df()
    consultas = con.execute("SELECT * FROM consultas_pos").df()
    por_ano = con.execute("SELECT * FROM consultas_ano ORDER BY 1, 2").df()
    con.close()
    return ep, episodios, consultas, por_ano


# ============================================================================
# 1. Custo após a 1ª alta
# ============================================================================
def custo(c: pd.DataFrame, episodios: pd.DataFrame) -> None:
    secao("1. CUSTO HOSPITALAR APÓS A 1ª ALTA (valor das AIHs, R$)")
    e = episodios.merge(c[["patient_id", "ep_num", "marco"]].rename(columns={"ep_num": "ep_idx"}),
                        on="patient_id")
    adm, marco = pd.to_datetime(e["adm"]), pd.to_datetime(e["marco"])
    e = e[(e["ep_num"] != e["ep_idx"]) & (adm >= marco)]
    linhas, modelos = [], []
    for meses in (6, 12):
        dentro = e[pd.to_datetime(e["adm"]) < pd.to_datetime(e["marco"]) + pd.DateOffset(months=meses)]
        tot = dentro.groupby("patient_id")["custo"].sum().rename(f"custo_total_{meses}m")
        ic = dentro[dentro["ic"] == 1].groupby("patient_id")["custo"].sum().rename(f"custo_ic_{meses}m")
        d = c.merge(tot, on="patient_id", how="left").merge(ic, on="patient_id", how="left")
        for col in (f"custo_total_{meses}m", f"custo_ic_{meses}m"):
            d[col] = d[col].fillna(0)
        # só quem tem o período inteiro de dados
        d = d[pd.to_datetime(d["marco"]) + pd.DateOffset(months=meses) <= FIM_DADOS + pd.Timedelta(days=1)]
        log(f"\nJanela de {meses} meses após o marco (pessoas com seguimento completo: {len(d):,})")
        for expo, nomes in [("consulta", {0: "Sem consulta", 1: "Com consulta especializada"}),
                            ("cardio", {0: "Sem cardiologista", 1: "Com cardiologista"})]:
            for tipo in ("total", "ic"):
                col = f"custo_{tipo}_{meses}m"
                g = d.groupby(expo)[col].agg(pessoas="size", media="mean", mediana="median",
                                              pct_com_custo=lambda s: 100 * (s > 0).mean()).reset_index()
                g["grupo"] = g[expo].map(nomes)
                g["janela_meses"], g["tipo"] = meses, "Qualquer causa" if tipo == "total" else "Só IC"
                linhas.append(g.drop(columns=expo))
                d[col + "_mil"] = d[col] / 1000
                r = ay.rr(d, col + "_mil", expo, f"{nomes[1]} – {meses}m – "
                          f"{'qualquer causa' if tipo == 'total' else 'só IC'}", ajuste=am.AJUSTE_EP)
                if r:
                    modelos.append(r)
    t = pd.concat(linhas, ignore_index=True)[["janela_meses", "tipo", "grupo", "pessoas", "media",
                                              "mediana", "pct_com_custo"]].round(1)
    t.loc[t["pessoas"] < MIN, ["media", "mediana", "pct_com_custo"]] = np.nan
    log(t.to_string(index=False))
    t.to_csv(SAIDA / "final_custo_descritivo.csv", index=False)
    if modelos:
        m = pd.DataFrame(modelos)
        log("\nRazão de médias do custo (ajustada; < 1 = custo menor no grupo exposto):")
        log(m[["analise", "n", "expostos", "razao", "ic95_inf", "ic95_sup", "p"]].to_string(index=False))
        m.to_csv(SAIDA / "final_custo_modelos.csv", index=False)
    log("Custo = soma do valor das AIHs (SIH) no período; não inclui ambulatório nem medicamentos.")
    log("Estudo observacional: 'custo menor' não é o mesmo que 'economia causada pela consulta'.")


# ============================================================================
# 2. Tempo até a 1ª consulta
# ============================================================================
def tempo_ate_consulta(c: pd.DataFrame, consultas: pd.DataFrame) -> None:
    secao("2. TEMPO ATÉ A 1ª CONSULTA APÓS A ALTA (em meses; datas do SIA são mensais)")
    d = c[pd.to_datetime(c["alta"]) <= pd.Timestamp("2024-12-31")].copy()  # 12 meses de dados
    alta_m = ay.idx_mes(d["alta"])
    k = consultas.copy()
    k["m"] = ay.idx_mes(k["mes"])
    prim = k.groupby("patient_id")["m"].min().rename("m_consulta")
    prim_c = k[k["cardio"] == 1].groupby("patient_id")["m"].min().rename("m_cardio")
    d = d.join(prim, on="patient_id").join(prim_c, on="patient_id")
    d["meses_consulta"] = d["m_consulta"] - alta_m
    d["meses_cardio"] = d["m_cardio"] - alta_m
    linhas = []
    for grupo, dd in [("Brasil (coorte)", d)] + [(r, x) for r, x in d.groupby("regiao")]:
        if len(dd) < MIN:
            continue
        for tipo, col in [("Consulta especializada", "meses_consulta"), ("Cardiologista", "meses_cardio")]:
            linha = {"grupo": grupo, "tipo": tipo, "pessoas": len(dd)}
            for mm in (1, 3, 6, 12):
                linha[f"ate_{mm}m_pct"] = round(100 * (dd[col] <= mm).mean(), 1)
            linha["mediana_meses_entre_quem_teve"] = dd[col].median()
            linhas.append(linha)
    t = pd.DataFrame(linhas)
    log(f"Pessoas com alta até dez/2024 (12 meses de dados): {len(d):,}")
    log(t.to_string(index=False))
    t.to_csv(SAIDA / "final_tempo_consulta.csv", index=False)
    log("ate_1m = consulta no mês seguinte ao da alta (o mais perto possível dos 7–14 dias da diretriz).")
    log("Não considera óbito no período; quem morreu conta como sem consulta.")


# ============================================================================
# 3. Teleconsulta
# ============================================================================
def teleconsulta(c: pd.DataFrame, consultas: pd.DataFrame, por_ano: pd.DataFrame) -> None:
    secao("3. TELECONSULTA (SIGTAP 0301010307)")
    k = consultas[consultas["patient_id"].isin(c["patient_id"])]
    n_reg, n_tele = len(k), int((k["codigo"] == TELE).sum())
    pac_cons = k["patient_id"].nunique()
    pac_tele = k.loc[k["codigo"] == TELE, "patient_id"].nunique()
    fmt = lambda n: f"{n:,}" if n >= MIN else f"<{MIN}"  # noqa: E731
    log(f"Registros de consulta especializada nos 12 meses após a 1ª alta: {n_reg:,}")
    log(f"  teleconsulta: {fmt(n_tele)} ({100 * n_tele / max(n_reg, 1):.1f}%)")
    log(f"Pessoas com alguma consulta: {pac_cons:,} | com alguma teleconsulta: {fmt(pac_tele)}"
        f" ({100 * pac_tele / max(pac_cons, 1):.1f}% de quem teve consulta;"
        f" {100 * pac_tele / max(len(c), 1):.2f}% da coorte)")
    tab = pd.DataFrame([{"indicador": "registros_consulta_12m", "valor": n_reg},
                        {"indicador": "registros_teleconsulta_12m", "valor": n_tele if n_tele >= MIN else np.nan},
                        {"indicador": "pessoas_com_consulta_12m", "valor": pac_cons},
                        {"indicador": "pessoas_com_teleconsulta_12m", "valor": pac_tele if pac_tele >= MIN else np.nan},
                        {"indicador": "pessoas_coorte", "valor": len(c)}])
    tab.to_csv(SAIDA / "final_teleconsulta.csv", index=False)
    a = por_ano.pivot_table(index="ano", columns="codigo", values="registros", aggfunc="sum").fillna(0)
    a = a.rename(columns={"0301010072": "presencial", TELE: "teleconsulta"})
    for col in ("presencial", "teleconsulta"):
        if col not in a:
            a[col] = 0
    a["pct_tele"] = (100 * a["teleconsulta"] / (a["presencial"] + a["teleconsulta"]).replace(0, np.nan)).round(2)
    a = a.reset_index()
    a.loc[a["teleconsulta"] < MIN, ["teleconsulta", "pct_tele"]] = np.nan
    log("\nToda a base Nexus, por ano (registros individualizados de consulta especializada):")
    log(a.to_string(index=False))
    a.to_csv(SAIDA / "final_teleconsulta_ano.csv", index=False)


def main() -> None:
    log(f"CardioRadar — análises finais (coorte {cp.COORTE})")
    log("Construindo dados (3-6 min)...")
    ep, episodios, consultas, por_ano = construir()
    c = ay.coorte(ep, episodios)
    log(f"Coorte índice: {len(c):,} pessoas")
    custo(c, episodios)
    tempo_ate_consulta(c, consultas)
    teleconsulta(c, consultas, por_ano)
    (SAIDA / "final_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Resultados em {SAIDA} (arquivos final_*)")


if __name__ == "__main__":
    main()