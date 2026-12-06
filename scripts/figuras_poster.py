"""
CardioRadar — figuras do pôster A0 (coorte corrigida, V1)
=========================================================
Lê só tabelas AGREGADAS de resultados/ (geradas pelo rodar_final.py) e salva:

  resultados/poster_fig1_fluxo.png      fluxo da coorte (STROBE)
  resultados/poster_fig2_lacuna.png     8 em cada 10 sem consulta + lacuna por região
  resultados/poster_fig3_tempo.png      % com 1ª consulta até 1, 3, 6 e 12 meses após a alta
  resultados/poster_fig4_forest.png     cardiologista na 1ª alta: análise principal,
                                        sensibilidades e outros desenhos

A curva de sobrevida já sai pronta do cardiopath_sobrevida.py
(resultados/poster_km_sobrevida.png).

Tamanho: cada figura é desenhada na largura em que vai impressa num A0
(~38 cm ≈ 15 pol, meia largura do pôster), com o menor texto em 24 pt.
Se for usar numa caixa menor, reduza a figura inteira (o texto continua legível).

Uso:
    python scripts/figuras_poster.py
"""
import re
from pathlib import Path

import matplotlib
import matplotlib.transforms

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mticker  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402

RES = Path(__file__).resolve().parent.parent / "resultados"
LARGURA = 15.0  # polegadas (impresso)
NAVY, CORAL, CINZA, CINZA_CLARO, AZUL = "#0B1640", "#E8503A", "#8A93A6", "#D9DEE7", "#5B7DB1"
DPI = 300

plt.rcParams.update({
    "font.family": "DejaVu Sans",  # mesma fonte em qualquer computador
    "font.size": 32, "axes.titlesize": 32, "axes.labelsize": 32,
    "xtick.labelsize": 24, "ytick.labelsize": 24, "legend.fontsize": 28,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.titlelocation": "left", "axes.titleweight": "regular",
    "axes.edgecolor": NAVY, "axes.labelcolor": NAVY, "text.color": NAVY,
    "xtick.color": NAVY, "ytick.color": NAVY, "xtick.direction": "out", "ytick.direction": "out",
    "legend.frameon": False, "savefig.bbox": "tight", "savefig.dpi": DPI,
    "axes.formatter.use_locale": False,
})


def br(x: float, casas: int = 1) -> str:
    """Número com vírgula decimal."""
    return f"{x:.{casas}f}".replace(".", ",")


def milhar(n: float) -> str:
    return f"{int(round(n)):,}".replace(",", ".")


def num(s) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def salvar(fig, nome: str) -> None:
    caminho = RES / nome
    fig.savefig(caminho)
    plt.close(fig)
    print(f"  ✓ {caminho.name}")


# ============================================================================
# Figura 1 — fluxo da coorte
# ============================================================================
def fig_fluxo() -> None:
    f = pd.read_csv(RES / "fluxo_coorte.csv")
    f = f[(f.index == 0) | (num(f["excluidos"]) > 0)].reset_index(drop=True)  # pula etapas sem exclusão
    nomes = {"idade entre 18 e 110 anos": "Idade fora de 18–110 anos",
             "sem óbito hospitalar antes do marco": "Óbito antes do marco",
             "não internado no marco": "Internado no marco"}
    n, passo = len(f), 3.0
    fig, ax = plt.subplots(figsize=(12, 2.2 * n))
    ax.set_xlim(0, 10)
    ax.set_ylim(-(n - 1) * passo - 1.0, 1.0)
    ax.axis("off")
    for i, linha in f.iterrows():
        y = -i * passo
        ultimo = i == n - 1
        if i == 0:
            texto = f"1ª internação\npor IC: {milhar(linha['restantes'])}"
        elif ultimo:
            texto = f"Coorte analítica\nn = {milhar(linha['restantes'])}"
        else:
            texto = f"n = {milhar(linha['restantes'])}"
        destaque = i == 0 or ultimo
        ax.add_patch(FancyBboxPatch((0.2, y - 0.65), 4.2, 1.3, boxstyle="round,pad=0.06",
                                    fc=NAVY if destaque else "white", ec=NAVY, lw=3))
        ax.text(2.3, y, texto, ha="center", va="center", fontsize=28 if destaque else 26,
                color="white" if destaque else NAVY, weight="bold" if destaque else "regular")
        if i > 0:
            ax.annotate("", xy=(2.3, y + 0.72), xytext=(2.3, y + passo - 0.72),
                        arrowprops=dict(arrowstyle="-|>", color=NAVY, lw=3, mutation_scale=30))
            etapa = str(linha["etapa"])
            sia = "SIA" in etapa
            etapa = ("Entraram na base (SIA)\nsó após a internação"
                     if sia else nomes.get(etapa, etapa))
            ym = y + passo / 2
            ax.plot([2.3, 5.0], [ym, ym], color=CORAL if sia else CINZA, lw=2.5)
            alt = 2.1 if sia else 1.5
            ax.add_patch(FancyBboxPatch((5.0, ym - alt / 2), 4.85, alt, boxstyle="round,pad=0.06",
                                        fc="white", ec=CORAL if sia else CINZA, lw=3.5 if sia else 2.5))
            ax.text(5.2, ym, f"Excluídos: {milhar(linha['excluidos'])}\n{etapa}", va="center", ha="left",
                    fontsize=24, color=NAVY, weight="bold" if sia else "regular", linespacing=1.25)
    ax.set_title("Quem entrou na análise", pad=6)
    salvar(fig, "poster_fig1_fluxo.png")


# ============================================================================
# Figura 2 — lacuna: waffle + região
# ============================================================================
def fig_lacuna() -> None:
    s = pd.read_csv(RES / "lacuna_por_sexo.csv")
    pes = num(s["pessoas"])
    sem_cons = (num(s["sem_consulta"]).sum() / pes.sum()) * 100
    sem_card = (num(s["sem_cardio"]).sum() / pes.sum()) * 100
    n_total = pes.sum()
    cardio = round(100 - sem_card)
    outra = round(100 - sem_cons) - cardio
    nenhuma = 100 - cardio - outra

    r = pd.read_csv(RES / "lacuna_por_regiao.csv")
    r["pessoas_n"] = num(r["pessoas"])
    r["pct"] = num(r["pct_sem_consulta"])
    r["pct_c"] = num(r["pct_sem_cardio"])
    r = r[(r["pessoas_n"] >= 30) & r["pct"].notna() & (r["regiao"] != "Ignorado")].sort_values("pct")

    fig = plt.figure(figsize=(LARGURA, 8.8))
    gs = fig.add_gridspec(1, 2, width_ratios=[1, 1.15], wspace=0.75)
    a = fig.add_subplot(gs[0])
    cores = [CORAL] * nenhuma + [AZUL] * outra + [NAVY] * cardio
    for k, c in enumerate(cores):
        lin, col = divmod(k, 10)
        a.add_patch(Rectangle((col, 9 - lin), 0.86, 0.86, fc=c, ec="none"))
    a.set_xlim(-0.1, 10)
    a.set_ylim(-0.1, 10)
    a.set_aspect("equal")
    a.axis("off")
    a.set_title(f"{br(sem_cons)}% sem\nconsulta em 3 meses", pad=14)
    leg = [(CORAL, f"Nenhuma consulta ({nenhuma})"), (AZUL, f"Outra especialidade ({outra})"),
           (NAVY, f"Cardiologista ({cardio})")]
    for k, (c, t) in enumerate(leg):
        a.add_patch(Rectangle((0, -1.4 - 0.95 * k), 0.6, 0.6, fc=c, clip_on=False))
        a.text(0.9, -1.1 - 0.95 * k, t, va="center", fontsize=24)
    a.text(0, -4.3, f"1 quadrado = 1% de {milhar(n_total)}", fontsize=24, color=CINZA)

    b = fig.add_subplot(gs[1])
    ypos = np.arange(len(r))
    b.barh(ypos, r["pct"], color=CORAL, height=0.62, label="Sem consulta especializada")
    b.scatter(r["pct_c"], ypos, color=NAVY, s=260, zorder=3, label="Sem cardiologista")
    for yy, (p, pc) in enumerate(zip(r["pct"], r["pct_c"])):
        b.text(min(p, pc) - 2, yy, f"{br(p)}%", va="center", ha="right", color="white",
               fontsize=24, weight="bold")
    b.set_yticks(ypos)
    b.set_yticklabels([f"{rg}\n(n={milhar(n)})" for rg, n in zip(r["regiao"], r["pessoas_n"])], fontsize=24)
    b.set_xlim(0, 100)
    b.xaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    b.set_xlabel("Sem registro em 3 meses")
    b.set_title("Desigual entre regiões", pad=14)
    b.legend(loc="upper center", bbox_to_anchor=(0.4, -0.2), ncol=1, fontsize=24, handlelength=1.2)
    salvar(fig, "poster_fig2_lacuna.png")


# ============================================================================
# Figura 3 — tempo até a 1ª consulta
# ============================================================================
def fig_tempo() -> None:
    t = pd.read_csv(RES / "final_tempo_consulta.csv")
    meses = [1, 3, 6, 12]
    cols = [f"ate_{m}m_pct" for m in meses]
    fig, (a, b) = plt.subplots(1, 2, figsize=(LARGURA, 8.2), gridspec_kw={"width_ratios": [1.25, 1], "wspace": 0.55})
    br_ = t[t["grupo"] == "Brasil (coorte)"]
    for tipo, cor in [("Consulta especializada", CORAL), ("Cardiologista", NAVY)]:
        lin = br_[br_["tipo"] == tipo]
        if lin.empty:
            continue
        v = lin[cols].iloc[0].values.astype(float)
        a.plot(meses, v, "-o", color=cor, lw=4, ms=14)
        rot = "Consulta esp." if tipo != "Cardiologista" else "Cardiologista"
        a.text(12.5, v[-1], f"{rot}\n{br(v[-1])}%", va="center", fontsize=24, color=cor)
        if tipo == "Cardiologista":
            a.text(1.6, v[0] - 2.5, f"{br(v[0])}%", fontsize=24, color=cor, va="center", weight="bold")
        else:
            a.text(0.4, v[0] + 12, f"{br(v[0])}%", fontsize=24, color=cor, va="center", weight="bold")
    a.set_xticks(meses)
    a.set_xlim(0.3, 16.5)
    a.spines["bottom"].set_bounds(0.3, 12.3)
    a.set_ylim(0, 50)
    a.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    a.set_xlabel("Meses após o mês da alta")
    a.set_ylabel("Já tiveram a 1ª consulta")
    a.set_title("Poucos vistos logo após a alta", pad=14)
    a.axvspan(0.3, 1.5, color=CINZA_CLARO, zorder=0)
    a.text(0.45, 47, "Diretriz 2026:\n7–14 dias", fontsize=24, va="top", color=CINZA)

    reg = t[(t["grupo"] != "Brasil (coorte)") & (t["tipo"] == "Cardiologista") & (num(t["pessoas"]) >= 30)]
    reg = reg.sort_values("ate_3m_pct")
    yy = np.arange(len(reg))
    b.barh(yy, reg["ate_3m_pct"], color=NAVY, height=0.6)
    for k, v in enumerate(reg["ate_3m_pct"]):
        b.text(v + 0.6, k, f"{br(v)}%", va="center", fontsize=24)
    b.set_yticks(yy)
    b.set_yticklabels(reg["grupo"], fontsize=24)
    b.set_xlim(0, max(reg["ate_3m_pct"].max() * 1.35, 10) if len(reg) else 10)
    b.xaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    b.set_xlabel("Cardiologista em até 3 meses")
    b.set_title("Por região", pad=14)
    b.set_xticks([0, 10, 20])
    salvar(fig, "poster_fig3_tempo.png")


# ============================================================================
# Figura 4 — forest plot do cardiologista
# ============================================================================
PADRAO = re.compile(r"([\d.]+)\s*\(([\d.]+)[–-]([\d.]+)\)")


def lerrr(texto) -> tuple:
    m = PADRAO.search(str(texto))
    return tuple(float(x) for x in m.groups()) if m else (np.nan,) * 3


def fig_forest() -> None:
    linhas = []  # (rótulo, rr, li, ls, destaque, grupo)
    sel = pd.read_csv(RES / "selecao_resultados.csv")
    nomes = {"V0": "Coorte original (sem correção)", "V1 ": "Principal: entrada na base antes da internação",
             "V1b": "Entrada antes – versão ampla", "V2": "Sem histórico cardiometabólico pré-2022",
             "S1": "Sem diálise", "S2": "Sem oncológicos", "S3": "Sem diálise e sem oncológicos"}
    for _, l in sel.iterrows():
        v = str(l["versao"])
        chave = next((k for k in nomes if v.startswith(k)), None)
        if chave:
            linhas.append((nomes[chave], *lerrr(l["RR_cardio_1a"]), chave.strip() == "V1", "Seleção da coorte"))
    if (RES / "yvna_cardio_vs_outras.csv").exists():
        y = pd.read_csv(RES / "yvna_cardio_vs_outras.csv")
        y = y[y["desfecho"] == "reint_ic_6m"]
        if len(y):
            linhas.append(("Cardiologista × outras especialidades", y["razao"].iloc[0], y["ic95_inf"].iloc[0],
                           y["ic95_sup"].iloc[0], False, "Outros desenhos (coorte principal)"))
    if (RES / "pareamento_rr.csv").exists():
        pr = pd.read_csv(RES / "pareamento_rr.csv")
        pr = pr[(pr["exposicao"] == "Cardiologista") & pr["analise"].str.startswith("Pareado (")]
        if len(pr):
            linhas.append(("Pareamento por escore de propensão", pr["rr"].iloc[0], pr["ic95_inf"].iloc[0],
                           pr["ic95_sup"].iloc[0], False, "Outros desenhos (coorte principal)"))
    if (RES / "yvna_diferenca_em_diferencas.csv").exists():
        d = pd.read_csv(RES / "yvna_diferenca_em_diferencas.csv")
        d = d[d["desfecho"] == "Internações por IC"]
        if len(d):
            linhas.append(("Antes × depois, com grupo de comparação", d["razao_did"].iloc[0], d["ic95_inf"].iloc[0],
                           d["ic95_sup"].iloc[0], False, "Outros desenhos (coorte principal)"))
    if (RES / "mentor_episodios_rr.csv").exists():
        m = pd.read_csv(RES / "mentor_episodios_rr.csv")
        m = m[m["analise"].str.startswith("2ª ou mais") & (m["exposicao"] == "cardio")]
        if len(m):
            linhas.append(("2ª internação ou seguintes", m["rr"].iloc[0], m["ic95_inf"].iloc[0],
                           m["ic95_sup"].iloc[0], False, "Outros desenhos (coorte principal)"))

    grupos = list(dict.fromkeys(g for *_, g in linhas))
    fig, ax = plt.subplots(figsize=(5.2, 1.05 * (len(linhas) + 2 * len(grupos)) + 1.6))
    y, ticks, rotulos = 0, [], []
    for g in grupos:
        cab_y = y
        y -= 1
        for rot, rr, li, ls, dest, gg in linhas:
            if gg != g:
                continue
            cor = CORAL if dest else NAVY
            ax.plot([li, ls], [y, y], color=cor, lw=5 if dest else 3.5, solid_capstyle="butt")
            ax.plot(rr, y, "s" if dest else "o", color=cor, ms=22 if dest else 16)
            ax.text(1.62, y, f"{br(rr, 2)} ({br(li, 2)}–{br(ls, 2)})", va="center", fontsize=24,
                    color=cor, weight="bold" if dest else "regular")
            ticks.append(y)
            rotulos.append(rot)
            y -= 1
        ax.text(-0.03, cab_y, g, va="center", ha="right", fontsize=28, weight="bold",
                transform=matplotlib.transforms.blended_transform_factory(ax.transAxes, ax.transData))
        y -= 0.6
    ax.axvline(1, color=CINZA, lw=2.5, ls="--", zorder=0)
    ax.set_xscale("log")
    ax.set_xlim(0.5, 1.6)
    ax.set_xticks([0.5, 0.7, 1.0, 1.4])
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: br(v, 1)))
    ax.xaxis.set_minor_formatter(mticker.NullFormatter())
    ax.set_yticks(ticks)
    ax.set_yticklabels(rotulos, fontsize=24)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    ax.set_ylim(y + 0.4, 0.6)
    ax.set_xlabel("RR de reinternação por IC em 6 meses\n← menor com cardiologista")
    ax.set_title("Cardiologista após a 1ª alta:\nsinal consistente, magnitude incerta", pad=16)
    salvar(fig, "poster_fig4_forest.png")


def main() -> None:
    print("Gerando figuras do pôster em", RES)
    for f in (fig_fluxo, fig_lacuna, fig_tempo, fig_forest):
        try:
            f()
        except Exception as erro:  # noqa: BLE001
            print(f"  ✗ {f.__name__}: {erro}")
    print("Curva de sobrevida: poster_km_sobrevida.png (gerada pelo cardiopath_sobrevida.py)")


if __name__ == "__main__":
    main()