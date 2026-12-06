"""
CardioRadar — Oferta de cardiologistas no SUS × lacuna de consulta pós-alta, por UF
==================================================================================
Ideia da equipe (Silvia): a lacuna de consulta com cardiologista após a alta por IC
é maior onde há menos cardiologistas atendendo pelo SUS?

Fontes:
  - CNES Profissionais (grupo PF) via PySUS, um mês de referência (padrão: 06/2024).
    Conta médicos cardiologistas (CBO 225120) com vínculo que atende o SUS.
    NENHUM dado individual é salvo: só contagens por UF.
  - População: IBGE, Censo Demográfico 2022.
  - Lacuna: resultados/lacuna_por_uf_residencia.csv (gerado por cardiopath.py).

Análise ECOLÓGICA (por estado): gera hipótese, não prova causa.

Saídas: resultados/oferta_cardiologistas_uf.csv, oferta_vs_lacuna.png, oferta_resumo.txt

Uso:
    python scripts/cardiologistas_uf.py               # baixa os 27 estados (10-30 min)
    python scripts/cardiologistas_uf.py --ano 2024 --mes 6
"""
import argparse
import shutil
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pysus  # noqa: E402
from scipy.stats import spearmanr  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
RES = RAIZ / "resultados"
CACHE = Path.home() / "pysus"
CBO_CARDIO = "225120"
MIN_CELULA = 10

# IBGE, Censo Demográfico 2022 (população residente)
POP_2022 = {
    "RO": 1581196, "AC": 830018, "AM": 3941613, "RR": 636707, "PA": 8120131,
    "AP": 733759, "TO": 1511460, "MA": 6776699, "PI": 3271199, "CE": 8794957,
    "RN": 3302729, "PB": 3974687, "PE": 9058931, "AL": 3127683, "SE": 2210004,
    "BA": 14141626, "MG": 20539989, "ES": 3833712, "RJ": 16055174, "SP": 44411238,
    "PR": 11444380, "SC": 7610361, "RS": 10882965, "MS": 2757013, "MT": 3658649,
    "GO": 7056495, "DF": 2817381,
}
REGIAO = {**{u: "Norte" for u in ["RO", "AC", "AM", "RR", "PA", "AP", "TO"]},
          **{u: "Nordeste" for u in ["MA", "PI", "CE", "RN", "PB", "PE", "AL", "SE", "BA"]},
          **{u: "Sudeste" for u in ["MG", "ES", "RJ", "SP"]},
          **{u: "Sul" for u in ["PR", "SC", "RS"]},
          **{u: "Centro-Oeste" for u in ["MS", "MT", "GO", "DF"]}}

resumo: list[str] = []


def log(t: str = "") -> None:
    print(t)
    resumo.append(t)


def baixar_pf(uf: str, ano: int, mes: int) -> pd.DataFrame | None:
    for extra in ({}, {"source": "origin"}):
        for tentativa in range(3):
            try:
                df = pysus.ftp.cnes(uf, ano, mes, group="PF", as_dataframe=True, **extra)
                if isinstance(df, pd.DataFrame) and len(df):
                    return df
            except Exception as erro:  # noqa: BLE001
                print(f"   {uf}: tentativa {tentativa + 1} falhou ({erro.__class__.__name__})")
                time.sleep(5 * (tentativa + 1))
    return None


def contar_uf(df: pd.DataFrame) -> dict:
    """Só contagens agregadas; nada individual sai desta função."""
    df = df.rename(columns=str.upper)
    cbo = df["CBO"].astype(str).str.strip()
    card = df[cbo == CBO_CARDIO]
    if "PROF_SUS" in card:
        card = card[card["PROF_SUS"].astype(str).str.strip().isin(["1", "S"])]
    id_col = next((c for c in ["CPF_PROF", "CNS_PROF", "CPFUNICO"] if c in card), None)
    horas = {c: pd.to_numeric(card[c], errors="coerce").fillna(0)
             for c in ["HORA_AMB", "HORAHOSP", "HORAOUTR"] if c in card}
    return {
        "vinculos_sus": len(card),
        "cardiologistas_sus": card[id_col].nunique() if id_col else np.nan,
        "horas_amb_sus": float(horas["HORA_AMB"].sum()) if "HORA_AMB" in horas else np.nan,
    }


def limpar_cache(uf: str, ano: int, mes: int) -> None:
    for item in CACHE.rglob(f"PF{uf}{str(ano)[2:]}{mes:02d}*"):
        try:
            shutil.rmtree(item) if item.is_dir() else item.unlink()
        except OSError:
            pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ano", type=int, default=2024)
    ap.add_argument("--mes", type=int, default=6)
    a = ap.parse_args()

    destino = RES / "oferta_cardiologistas_uf.csv"
    if destino.exists():
        oferta = pd.read_csv(destino)
        log(f"Usando contagens já baixadas: {destino} (apague o arquivo para baixar de novo)")
    else:
        linhas = []
        for i, uf in enumerate(POP_2022, 1):
            t = time.time()
            df = baixar_pf(uf, a.ano, a.mes)
            if df is None:
                print(f"[{i}/27] {uf}: ERRO ao baixar CNES-PF")
                continue
            c = contar_uf(df)
            del df
            limpar_cache(uf, a.ano, a.mes)
            linhas.append({"uf": uf, **c})
            print(f"[{i}/27] {uf}: {c['vinculos_sus']} vínculos SUS de cardiologista "
                  f"({time.time() - t:.0f}s)")
        oferta = pd.DataFrame(linhas)
        oferta["competencia"] = f"{a.mes:02d}/{a.ano}"
        oferta["populacao_2022"] = oferta["uf"].map(POP_2022)
        oferta["regiao"] = oferta["uf"].map(REGIAO)
        base = oferta["cardiologistas_sus"].where(oferta["cardiologistas_sus"].notna(),
                                                  oferta["vinculos_sus"])
        oferta["cardiologistas_sus_100mil"] = (1e5 * base / oferta["populacao_2022"]).round(2)
        oferta["vinculos_sus_100mil"] = (1e5 * oferta["vinculos_sus"] / oferta["populacao_2022"]).round(2)
        oferta["fte_amb_sus_100mil"] = (1e5 * oferta["horas_amb_sus"] / 40
                                        / oferta["populacao_2022"]).round(2)
        oferta.to_csv(destino, index=False)

    lac = pd.read_csv(RES / "lacuna_por_uf_residencia.csv")
    for c in ["pessoas", "pct_sem_cardio", "pct_sem_consulta", "pct_reint_ic"]:
        lac[c] = pd.to_numeric(lac[c], errors="coerce")
    lac = lac[lac["pessoas"] >= 30].rename(columns={"uf_residencia": "uf"})
    d = oferta.merge(lac[["uf", "pessoas", "pct_sem_cardio", "pct_sem_consulta", "pct_reint_ic"]],
                     on="uf", how="inner")

    x = "cardiologistas_sus_100mil"
    log("\n" + "=" * 70)
    log("OFERTA DE CARDIOLOGISTAS SUS × LACUNA PÓS-ALTA (por UF)")
    log("=" * 70)
    log(f"Competência CNES: {oferta['competencia'].iloc[0]} | UFs com ≥30 pessoas na coorte: {len(d)}")
    log(d[["uf", "regiao", x, "fte_amb_sus_100mil", "pessoas", "pct_sem_cardio",
           "pct_sem_consulta"]].sort_values(x).to_string(index=False))

    for y, rot in [("pct_sem_cardio", "% sem cardiologista"),
                   ("pct_sem_consulta", "% sem consulta especializada"),
                   ("pct_reint_ic", "% reinternação IC 6m")]:
        dd = d.dropna(subset=[x, y])
        if len(dd) >= 5:
            r, p = spearmanr(dd[x], dd[y])
            log(f"Spearman ({x} × {rot}): rho = {r:.2f}, p = {p:.3f}, n = {len(dd)} UFs")

    # Gráfico
    plt.rcParams.update({"font.size": 13})
    fig, ax = plt.subplots(figsize=(10, 7), dpi=200)
    cores = {"Norte": "#2E86C1", "Nordeste": "#E8503A", "Sudeste": "#1B2A4A",
             "Sul": "#27AE60", "Centro-Oeste": "#B9770E"}
    for reg, sub in d.groupby("regiao"):
        ax.scatter(sub[x], sub["pct_sem_cardio"], s=40 + sub["pessoas"] / 20,
                   color=cores.get(reg, "gray"), alpha=0.8, label=reg, edgecolor="white")
    for _, r in d.iterrows():
        ax.annotate(r["uf"], (r[x], r["pct_sem_cardio"]), xytext=(5, 4),
                    textcoords="offset points", fontsize=11)
    if len(d) >= 5:
        rho, p = spearmanr(d[x], d["pct_sem_cardio"])
        ax.text(0.98, 0.04, f"Spearman rho = {rho:.2f} (p = {p:.2f}), {len(d)} UFs".replace(".", ","),
                transform=ax.transAxes, ha="right", fontsize=11, color="gray")
    ax.set_xlabel("Cardiologistas atendendo SUS por 100 mil habitantes (CNES)")
    ax.set_ylabel("% sem consulta com cardiologista em 3 meses pós-alta")
    ax.set_title("Oferta de cardiologistas no SUS × lacuna após a alta por IC",
                 loc="left", fontweight="bold")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False, fontsize=11)
    fig.text(0.01, 0.005, "Análise ecológica por UF (gera hipótese, não prova causa). "
             "Tamanho do ponto = pessoas na coorte. Fontes: CNES, IBGE Censo 2022, Nexus.",
             fontsize=9, color="gray")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(RES / "oferta_vs_lacuna.png")
    plt.close(fig)

    log("\nComo ler: rho negativo = onde há mais cardiologistas, a lacuna é menor.")
    log("rho perto de 0 = a oferta não explica a lacuna (problema pode ser o encaminhamento).")
    (RES / "oferta_resumo.txt").write_text("\n".join(resumo), encoding="utf-8")
    log(f"\n✅ Salvo em {RES}")


if __name__ == "__main__":
    main()