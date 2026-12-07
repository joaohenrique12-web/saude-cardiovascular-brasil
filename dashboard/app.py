"""
CardioRadar — Study-a-thon RWE Brasil 2026
Time DataPulse — a lacuna de acompanhamento após a 1ª internação por IC (coorte Nexus).

Lê apenas tabelas AGREGADAS em resultados/ (geradas pelos scripts da pasta scripts/),
com grupos < 10 pessoas suprimidos. Nenhum dado individual.

Rodar localmente (a partir da raiz do projeto, para carregar .streamlit/config.toml):
    pip install streamlit plotly pandas
    streamlit run dashboard/app.py
"""
import json
import re
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

RES = Path(__file__).resolve().parent.parent / "resultados"
NAVY, CORAL, AZUL, CINZA, CLARO = "#0B1640", "#E8503A", "#2E6FB7", "#9AA5B1", "#EEF5FB"
VERDE = "#1E9E6A"
MESES_COORTE = 33  # altas de jul/2022 a mar/2025
GEOJSON_UF = ("https://raw.githubusercontent.com/codeforamerica/click_that_hood/"
              "master/public/data/brazil-states.geojson")
EQUIPE = "Yvna Rosa · Silvia Brandão · Jecika Lilia Saito · João Henrique"

st.set_page_config(page_title="CardioRadar · IC no SUS", page_icon="🫀", layout="wide")

# ----------------------------------------------------------------------------
# Estilo
# ----------------------------------------------------------------------------
st.markdown(f"""
<style>
.block-container {{padding-top: 1.2rem; padding-bottom: 2rem; max-width: 100%;
                   padding-left: 2.5rem; padding-right: 2.5rem;}}
.pratica {{display: grid; grid-template-columns: 1fr 1fr; gap: 28px; background: #FFF6F3;
           border-left: 5px solid {CORAL}; border-radius: 16px; padding: 18px 24px; margin: 22px 0 8px;
           font-size: 1rem; line-height: 1.55; color: {NAVY};}}
.pratica .tit {{font-size: .78rem; font-weight: 800; letter-spacing: .06em; text-transform: uppercase;
                color: {CORAL}; margin-bottom: 6px;}}
.hl {{background: white; border-radius: 16px; padding: 20px 22px; height: 100%;
      border-top: 5px solid {NAVY}; box-shadow: 0 2px 10px rgba(11,27,61,.06);}}
.hl.c {{border-top-color: {CORAL};}}
.hl .n {{font-size: clamp(1.8rem, 2.6vw, 2.6rem); font-weight: 800; color: {NAVY}; line-height: 1.05;
         white-space: nowrap;}}
.hl.c .n {{color: {CORAL};}}
.hl .t {{font-size: 1rem; color: {NAVY}; margin-top: 10px; line-height: 1.45;}}
.banner {{background: radial-gradient(circle at 85% 30%, #1E3A7A 0%, rgba(30,58,122,0) 45%),
                       linear-gradient(120deg, {NAVY} 0%, #0F2150 100%);
          color: white; border-radius: 20px; padding: 28px 34px; margin-bottom: 18px;
          display: grid; grid-template-columns: minmax(0, 1fr) 220px; gap: 28px; align-items: center;
          box-shadow: 0 8px 28px rgba(11,22,64,.18); position: relative; overflow: hidden;}}
.banner::after {{content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 6px; background: {CORAL};}}
.banner .tag {{display: inline-block; color: white; background: rgba(232,83,58,.9); font-weight: 700;
               letter-spacing: .08em; font-size: .72rem; padding: 4px 10px; border-radius: 999px;}}
.banner h1 {{color: white; margin: 10px 0 6px 0; font-size: 2.7rem; line-height: 1.05; padding: 0;}}
.banner .sub {{color: #DCE6F2; font-size: 1.1rem; line-height: 1.45; max-width: 820px;}}
.banner .chips {{display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px;}}
.banner .chips span {{background: rgba(255,255,255,.09); border: 1px solid rgba(255,255,255,.16);
                      color: #E8EEF7; font-size: .8rem; padding: 4px 10px; border-radius: 999px;}}
.banner .autores {{color: #C9D6E8; font-size: .86rem; margin-top: 14px;}}
.banner .inst {{color: #8FA6C4; font-size: .74rem; margin-top: 2px;}}
.banner .radar {{display: flex; flex-direction: column; align-items: center; gap: 8px; text-align: center;}}
.banner .radar svg {{width: 150px; height: 150px;}}
.banner .radar .num {{font-size: 1.9rem; font-weight: 800; color: {CORAL}; line-height: 1;}}
.banner .radar .rot {{font-size: .78rem; color: #C9D6E8; line-height: 1.3;}}
@media (max-width: 900px) {{
  .pratica {{grid-template-columns: 1fr; gap: 14px;}}
  .block-container {{padding-left: 1rem; padding-right: 1rem;}}
  .banner {{grid-template-columns: 1fr;}}
  .banner .radar {{flex-direction: row; justify-content: flex-start; gap: 14px; text-align: left;}}
  .banner .radar svg {{width: 64px; height: 64px;}}
}}
.kpi {{background: white; border-radius: 16px; padding: 18px 20px; height: 100%;
       box-shadow: 0 2px 10px rgba(11,22,64,.07); border-top: 5px solid {NAVY};}}
.kpi.destaque {{border-top-color: {CORAL};}}
.kpi .valor {{font-size: clamp(1.6rem, 2.4vw, 2.3rem); font-weight: 800; color: {NAVY}; line-height: 1.05;
             white-space: nowrap;}}
.kpi {{overflow-wrap: normal; word-break: normal; hyphens: auto;}}
.kpi.destaque .valor {{color: {CORAL};}}
.kpi .rotulo {{font-size: .95rem; font-weight: 600; color: {NAVY}; margin-top: 4px;}}
.kpi .nota {{font-size: .8rem; color: #5B6B7F; margin-top: 6px;}}
.mensagem {{background: white; border-radius: 16px; padding: 18px 24px; margin: 16px 0 6px 0;
            box-shadow: 0 2px 10px rgba(11,22,64,.07); display: flex; gap: 18px; align-items: center;}}
.mensagem .icone {{background: {CORAL}; color: white; border-radius: 50%; min-width: 46px; height: 46px;
                   display: flex; align-items: center; justify-content: center; font-size: 1.5rem; font-weight: 800;}}
.mensagem .titulo {{font-size: .78rem; font-weight: 700; color: {CORAL}; letter-spacing: .06em;}}
.mensagem .texto {{font-size: 1.25rem; font-weight: 700; color: {NAVY};}}
.cartao {{background: white; border-radius: 16px; padding: 18px 22px; margin-bottom: 14px;
          box-shadow: 0 2px 10px rgba(11,22,64,.07);}}
.cartao h4 {{margin: 0 0 8px 0; color: {NAVY};}}
.achado {{display: flex; gap: 12px; align-items: flex-start; margin: 10px 0;}}
.achado .num {{background: {NAVY}; color: white; border-radius: 50%; min-width: 28px; height: 28px;
               display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: .85rem;}}
.achado .num.c {{background: {CORAL};}}
.leia {{background: #FFF5F2; border-left: 4px solid {CORAL}; border-radius: 8px; padding: 10px 14px;
        font-size: .9rem; color: #3A4658; margin: 6px 0 14px 0;}}
.pill {{display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem; font-weight: 700;}}
.pill.inc {{background: #E8EDF5; color: {NAVY};}}
.pill.exp {{background: #FDE7E2; color: {CORAL};}}
.stTabs [data-baseweb="tab-list"] {{gap: 6px; background: white; padding: 6px; border-radius: 14px;
                                    box-shadow: 0 2px 10px rgba(11,22,64,.06);}}
.stTabs [data-baseweb="tab"] {{border-radius: 10px; padding: 8px 14px; font-weight: 600;}}
.stTabs [aria-selected="true"] {{background: {NAVY}; color: white !important;}}
.stTabs [aria-selected="true"] p {{color: white !important;}}
div[data-testid="stPlotlyChart"] {{background: white; border-radius: 16px; padding: 8px;
                                   box-shadow: 0 2px 10px rgba(11,22,64,.07);}}
.rodape {{color: #5B6B7F; font-size: .8rem; text-align: center; margin-top: 30px;}}
@media (max-width: 640px) {{
  .banner {{padding: 22px 20px 20px 24px; gap: 16px;}}
  .banner h1 {{font-size: 2rem;}}
  .banner .sub {{font-size: .98rem;}}
  .banner .chips span {{font-size: .74rem;}}
  .kpi .valor {{font-size: 1.9rem;}}
  .mensagem .texto {{font-size: 1.05rem;}}
}}
</style>
""", unsafe_allow_html=True)


def layout(fig, altura=420, **kw):
    fig.update_layout(
        height=altura, template="plotly_white", separators=",.",
        font=dict(family="Inter, Segoe UI, sans-serif", size=14, color=NAVY),
        margin=dict(l=20, r=20, t=40, b=20), paper_bgcolor="white", plot_bgcolor="white",
        hoverlabel=dict(bgcolor="white", font_size=13), legend=dict(orientation="h", y=-0.15),
        **kw)
    fig.update_xaxes(gridcolor="#EDF1F6", zeroline=False, fixedrange=True)  # sem zoom: o gráfico
    fig.update_yaxes(gridcolor="#EDF1F6", zeroline=False, fixedrange=True)  # volta sempre igual
    fig.update_layout(dragmode=False)
    return fig


CONFIG = {"displaylogo": False, "scrollZoom": False, "doubleClick": False,
          "modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d", "zoomIn2d", "zoomOut2d",
                                     "autoScale2d", "resetScale2d", "zoomInGeo", "zoomOutGeo", "resetGeo"]}


def br(v, casas=1) -> str:
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def kpi(col, valor, rotulo, nota="", destaque=False):
    col.markdown(f'<div class="kpi {"destaque" if destaque else ""}"><div class="valor">{valor}</div>'
                 f'<div class="rotulo">{rotulo}</div><div class="nota">{nota}</div></div>',
                 unsafe_allow_html=True)


def pratica(encontramos, significa):
    st.markdown(f'<div class="pratica"><div><div class="tit">O que encontramos</div>{encontramos}</div>'
                f'<div><div class="tit">O que isso significa na prática</div>{significa}</div></div>',
                unsafe_allow_html=True)


def leia(texto):
    st.markdown(f'<div class="leia">💡 <b>Como ler:</b> {texto}</div>', unsafe_allow_html=True)


# ----------------------------------------------------------------------------
# Dados (somente tabelas agregadas em resultados/)
# ----------------------------------------------------------------------------
TEXTO = {"uf", "uf_residencia", "regiao", "sexo", "raca_cor", "faixa_etaria", "faixa", "analise", "termo",
         "exposicao", "grupo", "modelo", "variavel", "codigo", "direcao", "etapa", "competencia",
         "ordem_cat", "cardio", "reinternacoes_ic", "selecionada_lasso", "consulta", "nome", "versao",
         "RR_consulta", "RR_cardio_1a", "RR_cardio_2a_ou_mais", "estrato", "tipo", "indicador", "desfecho"}


@st.cache_data
def ler(nome: str, texto_extra: tuple = ()) -> pd.DataFrame:
    caminho = RES / nome
    if not caminho.exists():
        return pd.DataFrame()
    df = pd.read_csv(caminho)
    for c in df.columns:
        if c in TEXTO or c in texto_extra or c.startswith("prot_"):
            continue
        # pandas 3 lê texto como "str" (não "object"): converte tudo que não é número
        if not pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c]):
            df[c] = pd.to_numeric(df[c], errors="coerce")  # "<10" vira vazio
    return df


@st.cache_data(ttl=24 * 3600)
def geojson_uf():
    try:
        with urllib.request.urlopen(GEOJSON_UF, timeout=10) as r:
            gj = json.load(r)
        return gj if "sigla" in gj["features"][0]["properties"] else None
    except Exception:  # noqa: BLE001
        return None


modelos = ler("modelos_rr.csv")
fluxo = ler("fluxo_coorte.csv")
ilar = ler("ilar_reinternacao.csv")
km = ler("sobrevida_km.csv")
sobre_mod = ler("sobrevida_modelos.csv")
n_reint = ler("sobrevida_n_reinternacoes.csv")
oferta = ler("oferta_cardiologistas_uf.csv")
lac_uf = ler("lacuna_por_uf_residencia.csv")
por_sexo = ler("lacuna_por_sexo.csv")
m_ep = ler("mentor_episodios_rr.csv")
m_epb = ler("mentor_episodios_bruta.csv")
m_des = ler("mentor_desempenho.csv")
m_dec = ler("mentor_decis_risco.csv")
m_imp = ler("mentor_importancia.csv")
m_var = ler("mentor_variaveis.csv")
m_perf = ler("mentor_perfis.csv")
tempo = ler("final_tempo_consulta.csv")
tele = ler("final_teleconsulta.csv")
tele_ano = ler("final_teleconsulta_ano.csv")
sel_res = ler("selecao_resultados.csv")
sel_perf = ler("selecao_perfil.csv")
sel_cob = ler("selecao_cobertura_uf.csv")
sel_cob_faixa = ler("selecao_cobertura_faixa.csv")
par_rr = ler("pareamento_rr.csv")
par_rob = ler("pareamento_robustez.csv", ("razao",))
par_im = ler("pareamento_iniciar_manter.csv")
par_uf = ler("pareamento_ufs.csv")
y_outras = ler("yvna_cardio_vs_outras.csv")
y_did = ler("yvna_diferenca_em_diferencas.csv")

if modelos.empty or por_sexo.empty:
    st.error("Tabelas não encontradas em resultados/. Rode antes: python scripts/rodar_final.py")
    st.stop()

tot = por_sexo[["pessoas", "sem_consulta", "sem_cardio", "reint_ic"]].sum()
N = int(tot["pessoas"])
pct_sem_consulta = 100 * tot["sem_consulta"] / N
pct_sem_cardio = 100 * tot["sem_cardio"] / N
pct_outra_esp = pct_sem_cardio - pct_sem_consulta
pct_cardio = 100 - pct_sem_cardio
pct_reint6 = 100 * tot["reint_ic"] / N


def linha(df: pd.DataFrame, col: str, valor: str):
    if df.empty or col not in df:
        return None
    sel = df[df[col] == valor]
    return None if sel.empty else sel.iloc[0]


def fmt(r, col="rr") -> str:
    if r is None:
        return "—"
    sup = r["ic95_sup"]
    casas_sup = 3 if round(sup, 2) == 1.0 and sup < 1 else 2  # evita "1,00" quando é 0,999
    return f"{br(r[col], 2)} ({br(r['ic95_inf'], 2)}–{br(sup, casas_sup)})"


MIN_CELULA = 10
CONTAGEM = {"pct_sem_consulta": "sem_consulta", "pct_sem_cardio": "sem_cardio", "pct_reint_ic": "reint_ic"}


def proteger(t: pd.DataFrame, indicador: str) -> pd.DataFrame:
    """Evita revelar grupos de 1–9 pessoas por subtração (ex.: 99,5% de 400 = 2 pessoas).
    Nesses casos mostra só o limite (≥ ou ≤) e posiciona a barra nele."""
    t = t.copy()
    t["texto"] = [f"{br(v)}%" for v in t[indicador]]
    t["protegido"] = False
    flag = f"prot_{indicador}"
    if flag in t:  # tabela já protegida por scripts/preparar_publicacao.py
        f = t[flag].astype(str).str.lower().eq("true")
        t["protegido"] = f
        t.loc[f, "texto"] = [("≥ " if v >= 50 else "≤ ") + f"{br(v)}%" for v in t.loc[f, indicador]]
        return t
    cont = CONTAGEM.get(indicador)
    if cont not in t:
        return t
    n, k = t["pessoas"], t[cont]
    resto = n - k
    m = MIN_CELULA - 1
    alto = resto.between(1, m)  # poucos do "outro lado"
    baixo = k.between(1, m)  # poucos no próprio grupo
    lim_alto = np.floor(1000 * (n - m) / n) / 10
    lim_baixo = np.ceil(1000 * m / n) / 10
    t.loc[alto, indicador] = lim_alto[alto]
    t.loc[alto, "texto"] = [f"≥ {br(v)}%" for v in lim_alto[alto]]
    t.loc[baixo, indicador] = lim_baixo[baixo]
    t.loc[baixo, "texto"] = [f"≤ {br(v)}%" for v in lim_baixo[baixo]]
    t["protegido"] = alto | baixo
    return t


def tabela_br(df: pd.DataFrame, casas: dict) -> pd.DataFrame:
    """Formata números com vírgula decimal para exibição em tabela."""
    df = df.copy()
    for c, k in casas.items():
        if c in df:
            df[c] = [br(v, k) if pd.notna(v) else "—" for v in df[c]]
    return df


def posicoes_rotulos(x, y, rotulos=None, tamanhos=None, largura=330, altura=520) -> list:
    """Escolhe o lado do rótulo de cada bolha minimizando sobreposição, simulando a tela
    mais apertada (celular, ~300 x 470 px de área do gráfico); no computador sobra espaço."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    n = len(x)
    rotulos = list(rotulos) if rotulos is not None else ["XX"] * n
    tamanhos = np.asarray(tamanhos, float) if tamanhos is not None else np.full(n, 14.0)
    px = (x - x.min()) / ((x.max() - x.min()) or 1) * largura
    py = (1 - (y - y.min()) / ((y.max() - y.min()) or 1)) * altura
    caixas_bolhas = [(px[i] - tamanhos[i] / 2, py[i] - tamanhos[i] / 2, px[i] + tamanhos[i] / 2,
                      py[i] + tamanhos[i] / 2) for i in range(n)]
    opcoes = ["middle right", "top center", "middle left", "bottom center",
              "top right", "top left", "bottom right", "bottom left"]

    def caixa(i, pos):
        w, h, r = 8.5 * len(str(rotulos[i])), 16, tamanhos[i] / 2 + 3
        cx, cy = px[i], py[i]
        dx = (r + w / 2) if "right" in pos else (-(r + w / 2) if "left" in pos else 0)
        dy = -(r + h / 2) if pos.startswith("top") else ((r + h / 2) if pos.startswith("bottom") else 0)
        return (cx + dx - w / 2, cy + dy - h / 2, cx + dx + w / 2, cy + dy + h / 2)

    def sobre(a, b):
        return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))

    # mais vizinhos primeiro: quem está no aperto escolhe antes
    vizinhos = [sum(1 for j in range(n) if j != i and abs(px[i] - px[j]) < 45 and abs(py[i] - py[j]) < 30)
                for i in range(n)]
    ordem = sorted(range(n), key=lambda i: -vizinhos[i])
    colocadas, escolha = [], [None] * n
    for i in ordem:
        melhor, custo = None, None
        for k, pos in enumerate(opcoes):
            c = caixa(i, pos)
            fora = max(0, -c[0]) + max(0, c[2] - largura - 20) + max(0, -c[1] - 10) + max(0, c[3] - altura - 10)
            sc = (sum(sobre(c, o) for o in colocadas)
                  + sum(sobre(c, b) for j, b in enumerate(caixas_bolhas) if j != i) * 0.7
                  + fora * 40 + k * 0.5)
            if custo is None or sc < custo:
                melhor, custo = pos, sc
        escolha[i] = melhor
        colocadas.append(caixa(i, melhor))
    return escolha


PADRAO = re.compile(r"([\d.]+)\s*\(([\d.]+)[–-]([\d.]+)\)")


def rr_texto(texto):
    m = PADRAO.search(str(texto))
    return tuple(float(x) for x in m.groups()) if m else None


rr_cons = linha(modelos, "analise", "Primário: consulta x nenhuma")
rr_cardio = linha(modelos, "analise", "Sens.: só cardiologista (exploratório)")
hr_cons = linha(sobre_mod, "analise", "Tempo até 1ª reinternação IC: consulta")
hr_cardio = linha(sobre_mod, "analise", "Tempo até 1ª reinternação IC: cardiologista (exploratório)")
par_cardio = None
if not par_rr.empty:
    s_ = par_rr[(par_rr["exposicao"] == "Cardiologista") & par_rr["analise"].str.startswith("Pareado (")]
    par_cardio = None if s_.empty else s_.iloc[0]

# Faixa do cardiologista na coorte corrigida: regressão + pareamento (1:1 em 5 sementes e 1:2)
faixa = [float(rr_cardio["rr"])] if rr_cardio is not None else []
if not par_rob.empty:
    faixa += par_rob.loc[par_rob["exposicao"] == "Cardiologista", "rr"].dropna().tolist()
faixa_txt = f"{br(min(faixa), 2)}–{br(max(faixa), 2)}" if faixa else "—"

brasil = tempo[tempo["grupo"] == "Brasil (coorte)"] if not tempo.empty else pd.DataFrame()
t_cons = linha(brasil, "tipo", "Consulta especializada")
t_card = linha(brasil, "tipo", "Cardiologista")

tele_pct = None
if not tele.empty:
    v = dict(zip(tele["indicador"], tele["valor"]))
    if v.get("registros_consulta_12m") and pd.notna(v.get("registros_teleconsulta_12m")):
        tele_pct = 100 * v["registros_teleconsulta_12m"] / v["registros_consulta_12m"]

risco_sem_cardio = None
if not m_dec.empty:
    top = m_dec[m_dec["decil"] >= 9]
    risco_sem_cardio = (top["sem_cardio"] * top["pessoas"]).sum() / top["pessoas"].sum()

reg = ler("lacuna_por_regiao.csv")
reg = reg[reg["pessoas"] >= 30].dropna(subset=["pct_sem_consulta"]) if not reg.empty else reg
reg_min = reg.loc[reg["pct_sem_consulta"].idxmin()] if not reg.empty else None
reg_max = reg.loc[reg["pct_sem_consulta"].idxmax()] if not reg.empty else None

rho_oferta, n_uf_oferta, p_oferta = None, 0, None
correl = ler("oferta_correlacao.csv")  # calculada com valores exatos antes da proteção
if not correl.empty:
    rho_oferta, p_oferta, n_uf_oferta = (float(correl["rho"].iloc[0]), float(correl["p"].iloc[0]),
                                         int(correl["ufs"].iloc[0]))
elif not oferta.empty and not lac_uf.empty:
    _d = oferta.merge(lac_uf.rename(columns={"uf_residencia": "uf"})[["uf", "pessoas", "pct_sem_cardio"]],
                      on="uf")
    _d = _d[_d["pessoas"] >= 30].dropna(subset=["pct_sem_cardio"])
    if len(_d) >= 5:
        rho_oferta = _d[["cardiologistas_sus_100mil", "pct_sem_cardio"]].corr(method="spearman").iloc[0, 1]
        n_uf_oferta = len(_d)


def forest(linhas, titulo, altura=None):
    """linhas: lista de (grupo, rótulo, rr, li, ls, destaque)."""
    f = pd.DataFrame(linhas, columns=["grupo", "rotulo", "rr", "li", "ls", "dest"]).dropna(subset=["rr"])
    f = f.iloc[::-1].reset_index(drop=True)
    f["lab"] = [f"{'<b>' if d else ''}{r}<br><span style='color:{CORAL if d else NAVY}'>"
                f"{br(a, 2)} ({br(b, 2)}–{br(c, 2)})</span>{'</b>' if d else ''}"
                for r, a, b, c, d in zip(f["rotulo"], f["rr"], f["li"], f["ls"], f["dest"])]
    fig = go.Figure()
    fig.add_vrect(x0=0.5, x1=1, fillcolor="#E9F7F1", opacity=0.6, line_width=0, layer="below")
    fig.add_trace(go.Scatter(
        x=f["rr"], y=f["lab"], mode="markers",
        marker=dict(size=[18 if d else 13 for d in f["dest"]], color=[CORAL if d else NAVY for d in f["dest"]],
                    symbol=["square" if d else "circle" for d in f["dest"]]),
        error_x=dict(type="data", symmetric=False, array=f["ls"] - f["rr"], arrayminus=f["rr"] - f["li"],
                     thickness=3, width=7, color=NAVY),
        customdata=np.stack([f["li"], f["ls"], f["grupo"]], axis=1),
        hovertemplate="%{customdata[2]}<br>RR %{x:.2f} "
                      "(%{customdata[0]:.2f}–%{customdata[1]:.2f})<extra></extra>"))
    fig.add_vline(x=1, line_dash="dash", line_color=CINZA)
    layout(fig, altura or 80 + 58 * len(f), title=titulo, showlegend=False)
    fig.update_xaxes(type="log", range=[np.log10(0.5), np.log10(1.8)], tickvals=[0.6, 0.8, 1, 1.2, 1.5],
                     ticktext=["0,6", "0,8", "1", "1,2", "1,5"], title="← menos | mais reinternação →")
    fig.update_layout(margin=dict(l=10, r=20, t=50, b=20))
    fig.update_yaxes(tickfont=dict(size=12))
    return fig


# ----------------------------------------------------------------------------
# Barra lateral
# ----------------------------------------------------------------------------
with st.sidebar:
    st.markdown("### 🫀 CardioRadar")
    st.markdown("Painel do time **DataPulse** — Study-a-thon RWE Brasil 2026 (Dasa).")
    st.markdown("**Pergunta de pesquisa:** após a 1ª alta por IC no SUS, quantos têm consulta especializada em "
                "3 meses, e ela se associa a menos reinternação?\n\n"
                "- **P:** adultos na 1ª internação por IC (CID I50) desde 2022, já na base antes dela\n"
                "- **I:** consulta especializada registrada em 3 meses após a alta (exploratório: cardiologista)\n"
                "- **C:** ausência desse registro\n"
                "- **O:** reinternação por IC\n"
                "- **T:** 6 meses após a janela de 3 meses")
    st.markdown("**Equipe:** " + EQUIPE.replace(" · ", ", "))
    st.markdown("---")
    st.markdown("**Como navegar**\n\n"
                "1. *Visão geral*: a mensagem em 1 minuto\n"
                "2. *Lacuna* e *Oferta*: quem fica sem acompanhamento e onde\n"
                "3. *Associação*: a consulta se associa a menos reinternação?\n"
                "4. *Seleção da coorte*: quem está na base\n"
                "5. *Planejamento*: dimensionar a resposta")
    st.markdown("---")
    st.caption("Dados: Nexus Cardiometabólico (Precision Data), SIH público, CNES e IBGE. Somente resultados "
               "agregados; grupos com menos de 10 pessoas suprimidos.")

# ----------------------------------------------------------------------------
# Cabeçalho
# ----------------------------------------------------------------------------
radar_svg = (
    '<svg viewBox="0 0 160 160" role="img" aria-label="Radar">'
    '<circle cx="80" cy="80" r="74" fill="none" stroke="rgba(143,184,232,.25)" stroke-width="1.5"/>'
    '<circle cx="80" cy="80" r="52" fill="none" stroke="rgba(143,184,232,.25)" stroke-width="1.5"/>'
    '<circle cx="80" cy="80" r="30" fill="none" stroke="rgba(143,184,232,.25)" stroke-width="1.5"/>'
    '<path d="M80 80 L80 6 A74 74 0 0 1 144 43 Z" fill="rgba(232,83,58,.18)"/>'
    '<polyline points="8,86 46,86 56,86 63,66 71,106 79,40 88,112 96,86 112,86 152,86" fill="none" '
    'stroke="#E8533A" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>'
    '<circle cx="80" cy="80" r="3.5" fill="white"/></svg>')
oito = round(pct_sem_consulta / 10)
st.markdown(
    '<div class="banner"><div>'
    '<span class="tag">STUDY-A-THON 2026 · TIME DATAPULSE</span>'
    '<h1>CardioRadar</h1>'
    '<div class="sub">A lacuna de acompanhamento após a 1ª internação por insuficiência cardíaca no SUS.</div>'
    f'<div class="chips"><span>{br(N, 0)} pessoas</span><span>Coorte Nexus · SIA + SIH</span>'
    '<span>Altas jul/2022 – mar/2025</span><span>Dados agregados</span></div>'
    '<div class="autores">Yvna Rosa<sup>1</sup> · Silvia Brandão<sup>2</sup> · Jecika Lilia Saito<sup>1</sup>'
    ' · João Henrique<sup>1</sup></div>'
    '<div class="inst"><sup>1</sup>FIAP – Faculdade de Informática e Administração Paulista, São Paulo, SP'
    ' &nbsp;·&nbsp; <sup>2</sup>Dihol Produtos Hospitalares Ltda.</div>'
    '</div>'
    f'<div class="radar">{radar_svg}<div><div class="num">{oito} em 10</div>'
    '<div class="rot">sem consulta especializada<br>nos 3 meses após a alta</div></div></div>'
    '</div>', unsafe_allow_html=True)

abas = st.tabs(["📌 Visão geral", "📡 Lacuna", "🏥 Oferta × lacuna", "🔬 Associação",
                "🧭 Seleção da coorte", "🗓️ Planejamento", "🤖 Análises avançadas", "⚠️ Método",
                "✅ Conclusões"])

# ----------------------------------------------------------------------------
# 1. Visão geral
# ----------------------------------------------------------------------------
with abas[0]:
    c = st.columns(4)
    kpi(c[0], br(N, 0), "pessoas na coorte", "1ª internação por IC, alta com vida, jul/22–mar/25")
    kpi(c[1], f"{br(pct_sem_consulta)}%", "sem consulta especializada",
        "nos 3 meses completos após o mês da alta", destaque=True)
    if t_cons is not None:
        kpi(c[2], f"{br(t_cons['ate_1m_pct'])}%", "vistos no mês seguinte à alta",
            f"cardiologista: {br(t_card['ate_1m_pct'])}% · diretriz: 7–14 dias" if t_card is not None else "")
    kpi(c[3], f"{br(pct_sem_cardio)}%", "sem consulta com cardiologista", "mesma janela de 3 meses")

    um_em = round(t_cons["ate_1m_pct"] / 10) if t_cons is not None else 1
    st.markdown(f"""<div class="mensagem"><div class="icone">!</div><div>
        <div class="titulo">MENSAGEM PRINCIPAL</div>
        <div class="texto">{round(pct_sem_consulta / 10):.0f} em cada 10 pessoas ficam sem consulta especializada
        registrada nos 3 meses após a 1ª alta por IC, e só {um_em} em 10 é vista no mês seguinte.</div>
        </div></div>""", unsafe_allow_html=True)

    col_a, col_b = st.columns([1.05, 1])
    with col_a:
        st.markdown("#### De cada 100 pessoas que tiveram alta")
        n_card = round(pct_cardio)
        n_outra = round(pct_outra_esp)
        n_sem = 100 - n_card - n_outra
        cats = (["Sem consulta registrada"] * n_sem + ["Outra especialidade"] * n_outra
                + ["Com cardiologista"] * n_card)
        cor_cat = {"Sem consulta registrada": CORAL, "Outra especialidade": AZUL, "Com cardiologista": NAVY}
        w = pd.DataFrame({"x": [i % 10 for i in range(100)], "y": [9 - i // 10 for i in range(100)],
                          "cat": cats})
        fig = go.Figure()
        for cat, cor in cor_cat.items():
            s = w[w["cat"] == cat]
            # quadrados como formas em coordenadas do gráfico: escalam com a tela (não se fundem)
            for x_, y_ in zip(s["x"], s["y"]):
                fig.add_shape(type="rect", x0=x_ - 0.42, x1=x_ + 0.42, y0=y_ - 0.42, y1=y_ + 0.42,
                              fillcolor=cor, line_width=0, layer="below")
            fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=f"{cat} ({len(s)})",
                                     marker=dict(symbol="square", size=14, color=cor)))
            fig.add_trace(go.Scatter(x=s["x"], y=s["y"], mode="markers", showlegend=False,
                                     marker=dict(symbol="square", size=18, color=cor, opacity=0),
                                     hovertemplate=f"{cat}: {len(s)} de 100<extra></extra>"))
        layout(fig, 430)
        fig.update_xaxes(visible=False, range=[-0.6, 9.6])
        fig.update_yaxes(visible=False, range=[-0.6, 9.6], scaleanchor="x")
        fig.update_layout(legend=dict(orientation="h", y=-0.05, x=0))
        st.plotly_chart(fig, config=CONFIG)
        st.caption("Consulta médica especializada registrada (SIA) nos 3 meses-calendário após o mês da "
                   "alta. Ausência de registro não comprova ausência de cuidado.")
    with col_b:
        st.markdown("#### Principais achados")
        g1 = st.columns(2)
        kpi(g1[0], f"{br(risco_sem_cardio, 0)}%" if risco_sem_cardio is not None else "—",
            "sem cardiologista no grupo de maior risco", "20% com maior risco previsto de reinternar",
            destaque=True)
        kpi(g1[1], f"{br(tele_pct)}%" if tele_pct is not None else "—", "das consultas por teleconsulta",
            "nos 12 meses após a alta")
        st.markdown('<div style="height:12px"></div>', unsafe_allow_html=True)
        g2 = st.columns(2)
        if t_cons is not None:
            kpi(g2[0], f"{br(t_cons['ate_12m_pct'])}%", "com consulta em 12 meses",
                f"cardiologista: {br(t_card['ate_12m_pct'])}%" if t_card is not None else "")
        kpi(g2[1], faixa_txt, "RR de reinternação com cardiologista",
            "direção favorável, mas impreciso · exploratório")
        if reg is not None and not reg.empty:
            r = reg.sort_values("pct_sem_consulta")
            fig = go.Figure(go.Bar(
                x=r["pct_sem_consulta"], y=r["regiao"], orientation="h", marker_color=CORAL,
                text=[f"{br(v)}%" for v in r["pct_sem_consulta"]], textposition="inside",
                insidetextanchor="end", textfont=dict(color="white"),
                hovertemplate="%{y}: %{x:.1f}% sem consulta<extra></extra>"))
            layout(fig, 250)
            fig.update_layout(margin=dict(l=10, r=10, t=36, b=10),
                              title=dict(text="Sem consulta em 3 meses, por região", font=dict(size=14), x=0))
            fig.update_xaxes(range=[0, 100], ticksuffix="%", showgrid=False)
            st.plotly_chart(fig, config=CONFIG)
        st.caption("RR < 1 = menos reinternação. Associação, não causalidade. Detalhes nas próximas abas.")
        st.markdown(f"""<div class="cartao" style="border-left:5px solid {CORAL}"><h4>Implicação para o SUS</h4>
A 1ª alta por IC é uma janela perdida: <b>reavaliação em até 14 dias, priorizada por risco</b>,
com teleconsulta onde faltam cardiologistas.</div>""", unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# 2. Lacuna
# ----------------------------------------------------------------------------
GRUPOS = {
    "UF de residência": ("lacuna_por_uf_residencia.csv", "uf_residencia"),
    "Região": ("lacuna_por_regiao.csv", "regiao"),
    "Sexo": ("lacuna_por_sexo.csv", "sexo"),
    "Faixa etária": ("lacuna_por_faixa_etaria.csv", "faixa_etaria"),
}
INDICADORES = {
    "pct_sem_consulta": "% sem consulta especializada",
    "pct_sem_cardio": "% sem consulta com cardiologista",
    "pct_reint_ic": "% reinternação por IC em 6 meses",
}
REF = {"pct_sem_consulta": pct_sem_consulta, "pct_sem_cardio": pct_sem_cardio, "pct_reint_ic": pct_reint6}
with abas[1]:
    st.markdown("#### Quanto tempo até a 1ª consulta após a alta?")
    if not tempo.empty:
        c1, c2 = st.columns([1.3, 1])
        with c1:
            meses = [1, 3, 6, 12]
            fig = go.Figure()
            fig.add_vrect(x0=0.4, x1=1.4, fillcolor="#E3EAF2", opacity=0.7, line_width=0, layer="below",
                          annotation_text="Diretriz 2026: 7–14 dias", annotation_position="top left",
                          annotation_font=dict(size=12, color="#5B6B7F"))
            for tipo, cor, pos in [("Consulta especializada", CORAL, "top center"), ("Cardiologista", NAVY, "bottom center")]:
                r = linha(brasil, "tipo", tipo)
                if r is None:
                    continue
                y = [r[f"ate_{m}m_pct"] for m in meses]
                fig.add_trace(go.Scatter(x=meses, y=y, mode="lines+markers+text", name=tipo,
                                         line=dict(color=cor, width=4), marker=dict(size=10),
                                         text=[f"{br(v)}%" for v in y], textposition=pos, cliponaxis=False,
                                         hovertemplate="Até %{x} meses: %{y:.1f}%<extra></extra>"))
            layout(fig, 430, title="1ª consulta após a alta (acumulado)")
            fig.update_xaxes(title="Meses após o mês da alta", tickvals=meses, range=[0.4, 12.6])
            fig.update_yaxes(title="%", range=[0, 50])
            st.plotly_chart(fig, config=CONFIG)
        with c2:
            tipo_r = st.radio("Por região", ["Cardiologista", "Consulta especializada"], horizontal=True)
            jan = {"1 mês": 1, "3 meses": 3, "6 meses": 6, "12 meses": 12}[st.select_slider("Em até", options=["1 mês", "3 meses", "6 meses", "12 meses"], value="3 meses")]
            rr_ = tempo[(tempo["grupo"] != "Brasil (coorte)") & (tempo["tipo"] == tipo_r)
                        & (tempo["pessoas"] >= 30)].sort_values(f"ate_{jan}m_pct")
            fig = go.Figure(go.Bar(x=rr_[f"ate_{jan}m_pct"], y=rr_["grupo"], orientation="h",
                                   marker_color=NAVY if tipo_r == "Cardiologista" else CORAL,
                                   text=[f"{br(v)}%" for v in rr_[f"ate_{jan}m_pct"]], textposition="outside",
                                   customdata=rr_[["pessoas"]],
                                   hovertemplate="%{y}: %{x:.1f}%<br>%{customdata[0]:,} pessoas<extra></extra>"))
            fig.update_traces(cliponaxis=False)
            layout(fig, 360, title=f"{tipo_r} em até {jan} {'mês' if jan == 1 else 'meses'}", showlegend=False)
            fig.update_xaxes(range=[0, rr_[f"ate_{jan}m_pct"].max() * 1.3 if len(rr_) else 10], title="%")
            st.plotly_chart(fig, config=CONFIG)
        leia("as datas ambulatoriais do SUS são mensais: \"1 mês\" é o mês seguinte ao da alta, o mais perto "
             "possível dos 7–14 dias recomendados. Altas até dez/2024 (12 meses de dados). Quem morreu fora do "
             "hospital conta como sem consulta.")

    st.markdown("#### Como a lacuna varia entre grupos?")
    c1, c2 = st.columns(2)
    escolha = c1.selectbox("Recortar por", list(GRUPOS))
    indicador = c2.selectbox("Indicador", list(INDICADORES), format_func=INDICADORES.get)
    arquivo, col = GRUPOS[escolha]
    t = ler(arquivo).dropna(subset=[indicador])
    t = t[t["pessoas"] >= 30]
    t = proteger(t, indicador).sort_values(indicador, ascending=True)
    t["rotulo"] = [f"{g} (n={br(n, 0)})" for g, n in zip(t[col], t["pessoas"])]
    gj = geojson_uf() if escolha == "UF de residência" else None
    if gj:
        cm, cb = st.columns([1.2, 1])
        with cm:
            escala = [[0, "#FDE7E2"], [0.5, CORAL], [1, "#8E1F0F"]]
            todos = [f["properties"]["sigla"] for f in gj["features"]]
            fig = go.Figure()
            fig.add_trace(go.Choropleth(
                geojson=gj, locations=todos, z=[0] * len(todos), featureidkey="properties.sigla",
                colorscale=[[0, "#E3EAF2"], [1, "#E3EAF2"]], showscale=False, hoverinfo="skip",
                marker_line_color="white", marker_line_width=1))
            fig.add_trace(go.Choropleth(
                geojson=gj, locations=t[col], z=t[indicador], featureidkey="properties.sigla",
                colorscale=escala, marker_line_color="white", marker_line_width=1,
                colorbar=dict(title="%", thickness=12, len=0.7, x=0.9), customdata=t[["pessoas", "texto"]],
                hovertemplate="%{location}: %{customdata[1]}<br>%{customdata[0]:,} pessoas<extra></extra>"))
            fig.update_geos(fitbounds="geojson", visible=False, bgcolor="white")
            fig.update_layout(dragmode=False)
            layout(fig, 520, title=INDICADORES[indicador])
            fig.update_layout(margin=dict(l=0, r=0, t=40, b=0))
            st.plotly_chart(fig, config=CONFIG)
            st.caption("Cinza: menos de 30 pessoas na coorte. A cobertura da Nexus varia de ~1% a 12% das "
                       "internações por IC entre os estados (aba Seleção da coorte).")
        alvo = cb
    else:
        alvo = st.container()
    with alvo:
        fig = go.Figure(go.Bar(x=t[indicador], y=t["rotulo"], orientation="h",
                               marker=dict(color=t[indicador] if len(t) > 3 else CORAL,  # poucos grupos: cor única
                                           colorscale=["#FDE7E2", CORAL, "#8E1F0F"],
                                           pattern=dict(shape=["/" if p else "" for p in t["protegido"]],
                                                        fgcolor="white", size=6)),
                               text=t["texto"], textposition="outside", customdata=t[["texto"]],
                               hovertemplate="%{y}: %{customdata[0]}<extra></extra>"))
        fig.add_vline(x=REF[indicador], line_dash="dash", line_color=NAVY,
                      annotation_text=f"Total {br(REF[indicador])}%", annotation_position="bottom right",
                      annotation_font=dict(size=12, color=NAVY))
        fig.update_traces(cliponaxis=False)
        layout(fig, max(520 if gj else 420, 24 * len(t) + 90), title=INDICADORES[indicador], showlegend=False)
        fig.update_layout(margin=dict(l=20, r=70, t=40, b=20))
        fig.update_xaxes(range=[0, t[indicador].max() * 1.15], title="%")
        st.plotly_chart(fig, config=CONFIG)
    leia("a linha tracejada é o total da coorte; n = pessoas no grupo. Grupos com menos de 30 pessoas não são "
         "exibidos. Barras listradas (\"≥\" ou \"≤\") mostram só o limite: o valor exato revelaria um grupo de "
         "menos de 10 pessoas.")

    if tele_pct is not None:
        st.markdown("#### A teleconsulta está sendo usada?")
        c1, c2 = st.columns([1, 1.4])
        v = dict(zip(tele["indicador"], tele["valor"]))
        kpi(c1, f"{br(tele_pct)}%", "das consultas após a alta foram teleconsulta",
            f"{br(v.get('registros_teleconsulta_12m', 0), 0)} de {br(v.get('registros_consulta_12m', 0), 0)} "
            "registros em 12 meses (SIGTAP 0301010307)", destaque=True)
        with c2:
            if not tele_ano.empty:
                ta = tele_ano.dropna(subset=["pct_tele"])
                fig = go.Figure(go.Bar(x=ta["ano"].astype(int).astype(str), y=ta["pct_tele"], marker_color=AZUL,
                                       text=[f"{br(x, 2)}%" for x in ta["pct_tele"]], textposition="outside"))
                fig.update_traces(cliponaxis=False)
                layout(fig, 300, title="% de teleconsulta (toda a base)",
                       showlegend=False)
                fig.update_yaxes(range=[0, max(ta["pct_tele"].max() * 1.4, 1)], title="%")
                st.plotly_chart(fig, config=CONFIG)
    st.caption("Diferenças podem refletir acesso, necessidade clínica, forma de registro (consultas em BPA "
               "consolidado não aparecem) e cobertura da base — não são ranking de qualidade do cuidado.")
    if t_cons is not None and t_card is not None:
        pratica(f"Só <b>{br(t_cons['ate_1m_pct'])}%</b> têm consulta especializada registrada no mês seguinte à "
                f"alta (cardiologista: {br(t_card['ate_1m_pct'])}%); em 12 meses, {br(t_cons['ate_12m_pct'])}%. "
                "A lacuna varia entre regiões e grupos, e a teleconsulta quase não é usada"
                + (f" ({br(tele_pct)}% das consultas)." if tele_pct is not None else "."),
                "A maioria sai da 1ª internação sem retorno especializado registrado justamente no período de "
                "maior risco de reinternar. Acompanhar este indicador por estado mostra onde agir primeiro. "
                "<i>Ausência de registro não prova ausência de cuidado</i>: a atenção primária não aparece na base.")

# ----------------------------------------------------------------------------
# 3. Oferta × lacuna
# ----------------------------------------------------------------------------
with abas[2]:
    st.markdown("#### Onde há mais cardiologistas no SUS, a lacuna é menor?")
    if oferta.empty:
        st.info("Rode scripts/cardiologistas_uf.py para gerar esta análise.")
    else:
        lu = lac_uf.rename(columns={"uf_residencia": "uf"})
        d = oferta.merge(lu[[c for c in ["uf", "pessoas", "sem_cardio", "pct_sem_cardio", "pct_sem_consulta",
                                          "prot_pct_sem_cardio"] if c in lu]], on="uf")
        d = d[d["pessoas"] >= 30].dropna(subset=["pct_sem_cardio"])
        d["pct_real"] = d["pct_sem_cardio"]  # correlação usa o valor exato; o gráfico, o protegido
        d = proteger(d, "pct_sem_cardio")
        mx, my = d["cardiologistas_sus_100mil"].median(), d["pct_sem_cardio"].median()
        cores_reg = {"Norte": AZUL, "Nordeste": CORAL, "Sudeste": NAVY, "Sul": VERDE,
                     "Centro-Oeste": "#B9770E"}
        pmax = d["pessoas"].max()
        d["tam"] = 12 + 26 * (d["pessoas"] / pmax) ** 0.5
        d["pos"] = posicoes_rotulos(d["cardiologistas_sus_100mil"], d["pct_sem_cardio"], d["uf"], d["tam"])
        fig = go.Figure()
        for rg, sub in d.groupby("regiao"):
            fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=rg, legendgroup=rg,
                                     marker=dict(size=12, color=cores_reg.get(rg, CINZA))))  # legenda sempre cheia
            fig.add_trace(go.Scatter(
                x=sub["cardiologistas_sus_100mil"], y=sub["pct_sem_cardio"], mode="markers+text",
                name=rg, legendgroup=rg, showlegend=False, text=sub["uf"], textposition=list(sub["pos"]),
                textfont=dict(color=NAVY, size=12, family="Inter, Segoe UI, sans-serif"),
                marker=dict(size=sub["tam"], color=cores_reg.get(rg, CINZA), opacity=0.8,
                            symbol=["circle-open" if p else "circle" for p in sub["protegido"]],
                            line=dict(color=[cores_reg.get(rg, CINZA) if p else "white" for p in sub["protegido"]],
                                      width=[3 if p else 1.5 for p in sub["protegido"]])),
                customdata=sub[["pessoas", "texto"]], cliponaxis=False,
                hovertemplate="<b>%{text}</b><br>%{x:.1f} cardiologistas SUS/100 mil<br>"
                              "%{customdata[1]} sem cardiologista<br>%{customdata[0]:,} pessoas<extra></extra>"))
        fig.update_xaxes(title="Cardiologistas SUS por 100 mil hab. →")
        fig.update_yaxes(title="% sem cardiologista (↑ lacuna maior)")
        fig.add_vline(x=mx, line_dash="dot", line_color=CINZA)
        fig.add_hline(y=my, line_dash="dot", line_color=CINZA)
        xmin, xmax = d["cardiologistas_sus_100mil"].min(), d["cardiologistas_sus_100mil"].max()
        ymin, ymax = d["pct_sem_cardio"].min(), d["pct_sem_cardio"].max()
        px_, py_ = (xmax - xmin) * 0.15 or 1, (ymax - ymin) * 0.2 or 2
        xr = [xmin - px_, xmax + px_]
        yr = [ymin - py_, min(103, ymax + py_)]
        layout(fig, 680)
        fig.update_layout(margin=dict(l=10, r=10, t=30, b=10))
        fig.update_xaxes(range=xr)
        fig.update_yaxes(range=yr)
        st.plotly_chart(fig, config=CONFIG)
        if rho_oferta is not None:
            from scipy.stats import spearmanr  # noqa: E402
            p = p_oferta if p_oferta is not None else \
                spearmanr(d["cardiologistas_sus_100mil"], d["pct_real"]).pvalue
            st.markdown(f'<div class="cartao"><b>Correlação de Spearman: ρ = {br(rho_oferta, 2)} '
                        f'(p = {br(p, 3)}, {n_uf_oferta} UFs com ≥30 pessoas)</b> — onde há mais cardiologistas '
                        f'no SUS por habitante, menos pessoas ficam sem cardiologista. Mas há estados com boa '
                        f'oferta e lacuna alta (ex.: DF): a oferta sozinha não explica a lacuna. Outros fatores, '
                        f'como a organização do acesso pós-alta e a forma de registro, podem pesar — '
                        f'<b>hipótese</b>, não testada aqui.</div>', unsafe_allow_html=True)
        leia("cada bolha é um estado (tamanho = pessoas na coorte; passe o mouse para ver os valores). Bolha "
             "vazada = posição no limite mínimo, porque o valor exato revelaria menos de 10 pessoas com cardiologista. As linhas pontilhadas são as medianas: "
             "no canto superior direito ficam estados com boa oferta e lacuna alta — a oferta de médicos, "
             "sozinha, não explica a lacuna.")
        st.caption(f"Análise ecológica por UF: gera hipótese, não vale para o paciente individual. CNES "
                   f"Profissionais (CBO 225120, vínculo SUS), competência {oferta['competencia'].iloc[0]}; "
                   "população IBGE Censo 2022.")
        pratica("Estados com mais cardiologistas no SUS por habitante têm menos pessoas sem cardiologista"
                + (f" (ρ = {br(rho_oferta, 2)})" if rho_oferta is not None else "")
                + ", mas a relação não é perfeita: há estados com boa oferta e lacuna alta.",
                "Ampliar a oferta pode ajudar onde faltam médicos, mas provavelmente não basta sozinha. Por ser "
                "uma comparação entre estados, isto é <b>hipótese para investigar</b>, não conclusão sobre "
                "pacientes.")

# ----------------------------------------------------------------------------
# 4. Associação
# ----------------------------------------------------------------------------
with abas[3]:
    st.markdown("#### A consulta após a alta está associada a menos reinternação por IC em 6 meses?")
    st.markdown('<div class="cartao"><b>P</b> adultos na 1ª internação por IC (CID I50) observada desde 2022, '
                'alta entre jul/2022 e mar/2025, já presentes na base antes da internação · '
                '<b>I</b> consulta especializada registrada nos 3 meses após o mês da alta '
                '(exploratório: com cardiologista) · '
                '<b>C</b> sem essa consulta registrada (para o cardiologista: sem cardiologista) · '
                '<b>O</b> nova internação com CID principal I50 · '
                '<b>T</b> nos 6 meses após o fim da janela de 3 meses (landmark)</div>', unsafe_allow_html=True)
    expo = st.radio("Exposição", ["Cardiologista", "Consulta especializada"], horizontal=True)
    col_rr = "RR_cardio_1a" if expo == "Cardiologista" else "RR_consulta"
    nomes_v = {"V0": "Coorte original (sem correção)", "V1 ": "Principal: entrada na base antes da internação",
               "V1b": "Entrada antes – versão ampla", "V2": "Sem histórico cardiometabólico pré-2022",
               "S1": "Sem diálise", "S2": "Sem oncológicos", "S3": "Sem diálise e sem oncológicos"}
    linhas = []
    for _, r in sel_res.iterrows():
        k = next((k for k in nomes_v if str(r["versao"]).startswith(k)), None)
        v = rr_texto(r[col_rr]) if k else None
        if v:
            linhas.append(("Seleção da coorte", nomes_v[k], *v, k.strip() == "V1"))
    if expo == "Cardiologista" and not y_outras.empty:
        r = y_outras[y_outras["desfecho"] == "reint_ic_6m"]
        if len(r):
            r = r.iloc[0]
            linhas.append(("Outros desenhos", "Cardiologista × outras especialidades",
                           r["razao"], r["ic95_inf"], r["ic95_sup"], False))
    pr = linha(par_rr[par_rr["exposicao"] == expo] if not par_rr.empty else par_rr, "analise",
               "Pareado (só a exposição)")
    if pr is not None:
        linhas.append(("Outros desenhos", "Pareamento por escore de propensão (1:1)",
                       pr["rr"], pr["ic95_inf"], pr["ic95_sup"], False))
    if not par_rob.empty:
        r2 = par_rob[(par_rob["exposicao"] == expo) & (par_rob["razao"] == "1:2")]
        if len(r2):
            r2 = r2.iloc[0]
            linhas.append(("Outros desenhos", "Pareamento 1:2", r2["rr"], r2["ic95_inf"], r2["ic95_sup"], False))
    if expo == "Cardiologista" and not y_did.empty:
        r = y_did[y_did["desfecho"] == "Internações por IC"]
        if len(r):
            r = r.iloc[0]
            linhas.append(("Outros desenhos", "Antes × depois, com grupo de comparação",
                           r["razao_did"], r["ic95_inf"], r["ic95_sup"], False))
    if not m_ep.empty:
        alvo = "2ª ou mais: cardiologista" if expo == "Cardiologista" else "2ª ou mais: consulta especializada"
        r = linha(m_ep, "analise", alvo)
        if r is not None:
            linhas.append(("Outros desenhos", "2ª internação ou seguintes", r["rr"], r["ic95_inf"],
                           r["ic95_sup"], False))
    st.plotly_chart(forest(linhas, "Risco relativo de reinternação (IC 95%)"),
                    config=CONFIG)
    if expo == "Cardiologista":
        st.markdown(f'<div class="cartao"><b>Leitura:</b> na coorte restrita a quem já estava na Nexus antes '
                    f'da internação, o sinal do cardiologista é '
                    f'consistente em direção (<b>{faixa_txt}</b>, regressão e pareamento 1:1 em 5 sementes e '
                    f'1:2), mas impreciso e sensível ao método. Pode ser maior em quem <i>inicia</i> o '
                    f'acompanhamento após a alta — <b>hipótese</b> (intervalos sobrepostos, sem teste de '
                    f'interação). Nas internações seguintes, não há sinal.</div>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="cartao"><b>Leitura:</b> ter qualquer consulta especializada não se associou a '
                    'menos reinternação em nenhum desenho.</div>', unsafe_allow_html=True)
    leia("cada ponto é um risco relativo; a barra é o IC 95%. Se a barra cruza a linha tracejada (1), o "
         "resultado é inconclusivo. O quadrado coral é a análise principal.")
    pratica(f"Ter cardiologista nos 3 meses após a 1ª alta aponta para menos reinternação em todas as análises "
            f"(RR {faixa_txt}), mas <b>sem confirmação estatística na análise principal</b> "
            f"({fmt(rr_cardio)}). Ter qualquer consulta especializada não se associou a menos reinternação.",
            "Os dados <b>não permitem afirmar</b> que a consulta reduz reinternação. O sinal sugere uma possível "
            "associação, que merece ser testada com desenho mais forte (por exemplo, dados com fração de "
            "ejeção ou um estudo prospectivo).")

    with st.expander("Pareamento: equilíbrio (SMD), robustez e iniciar × manter"):
        if (RES / "pareamento_smd.png").exists():
            st.image(str(RES / "pareamento_smd.png"))
        if not par_rob.empty:
            st.markdown("**Robustez:** sementes e razão de pareamento (erro agrupado por conjunto pareado)")
            st.dataframe(tabela_br(par_rob, {"rr": 2, "ic95_inf": 2, "ic95_sup": 2, "p": 3,
                                             "expostos_pareados": 0, "controles": 0}).rename(columns={"exposicao": "Exposição", "razao": "Razão", "semente": "Semente",
                                                 "rr": "RR", "ic95_inf": "IC95% inf", "ic95_sup": "IC95% sup",
                                                 "p": "p", "expostos_pareados": "Expostos",
                                                 "controles": "Controles"}), hide_index=True)
        if not par_im.empty:
            st.markdown("**Iniciar × manter o acompanhamento** (estratificado pelo uso nos 6 meses antes) — "
                        "*hipótese, não confirmada*")
            st.dataframe(tabela_br(par_im[["exposicao", "estrato", "expostos", "pct_dos_expostos", "rr",
                                           "ic95_inf", "ic95_sup"]],
                                   {"expostos": 0, "pct_dos_expostos": 1, "rr": 2, "ic95_inf": 2,
                                    "ic95_sup": 2}).rename(columns={
                "exposicao": "Exposição", "estrato": "Estrato", "expostos": "Expostos",
                "pct_dos_expostos": "% dos expostos", "rr": "RR", "ic95_inf": "IC95% inf",
                "ic95_sup": "IC95% sup"}), hide_index=True)
        if not par_uf.empty:
            st.markdown("**De que UFs vêm os pares (cardiologista)** — a que população o RR pareado se aplica")
            st.dataframe(tabela_br(par_uf.head(10), {c: 1 for c in ["coorte_toda", "expostos_todos",
                                                                    "nao_expostos_todos", "expostos_pareados",
                                                                    "controles_pareados"]}
                                   | {"pessoas_coorte": 0}).rename(columns={
                "uf": "UF", "coorte_toda": "% coorte", "expostos_todos": "% expostos",
                "nao_expostos_todos": "% não expostos", "expostos_pareados": "% expostos pareados",
                "controles_pareados": "% controles pareados", "pessoas_coorte": "Pessoas"}), hide_index=True)
        st.caption("Por que pareado ≠ regressão: a regressão estima um efeito médio na coorte toda, comparando "
                   "com todos os não expostos; o pareamento estima o efeito em quem foi ao cardiologista (ATT), "
                   "comparando com pessoas do mesmo perfil. Nenhum dos dois corrige confundimento não medido.")

    with st.expander("Sobrevivência: tempo até a reinternação (Kaplan-Meier e Cox)"):
        if not km.empty:
            exp_opc = {"Consulta especializada": "consulta", "Cardiologista": "cardio"}
            escolha_km = exp_opc[st.radio("Comparar", list(exp_opc), horizontal=True)]
            sub = km[(km["exposicao"] == escolha_km) & (km["mes"] <= 30)]
            fig = go.Figure()
            for i, (grupo, g) in enumerate(sub.groupby("grupo", sort=False)):
                fig.add_trace(go.Scatter(x=g["mes"], y=g["pct_sem_reinternacao"], mode="lines+markers",
                                         line_shape="spline", name=grupo,
                                         line=dict(color=NAVY if i == 0 else CORAL, width=4),
                                         customdata=g[["em_risco"]],
                                         hovertemplate="Mês %{x}: %{y:.1f}% sem reinternação"
                                                       "<br>Em risco: %{customdata[0]:,}<extra></extra>"))
            layout(fig, 420, title="Proporção sem reinternação por IC")
            fig.update_yaxes(title="% sem reinternação", range=[55, 101])
            fig.update_xaxes(title="Meses após o fim da janela de 3 meses pós-alta", dtick=6)
            st.plotly_chart(fig, config=CONFIG)
            hr = hr_cons if escolha_km == "consulta" else hr_cardio
            if hr is not None:
                st.markdown(f"HR ajustado (Cox): **{fmt(hr, 'estimativa')}**. Linhas coladas = sem diferença.")
    st.caption("Poisson com variância robusta, ajustado por idade (spline), sexo, UF, ano/trimestre da alta, UTI, "
               "duração da internação e uso prévio de serviços. Custo hospitalar após a alta não foi menor "
               "entre quem teve consulta. Associação, não causalidade.")

# ----------------------------------------------------------------------------
# 5. Seleção da coorte
# ----------------------------------------------------------------------------
with abas[4]:
    st.markdown("#### Quem entra na base — e por que isso importa")
    st.markdown('<div class="cartao">A Nexus inclui quem tem registro ambulatorial identificado (CEP) no SIA e '
                'liga as internações do SIH a essas pessoas. Quem só aparece no SIA <b>depois</b> da internação '
                'entrou na base por causa do próprio atendimento pós-alta — o que distorce a comparação. Por '
                'orientação do tutor, essas pessoas foram excluídas da análise principal.</div>',
                unsafe_allow_html=True)
    if not fluxo.empty:
        f = fluxo.copy()
        curtos = {"Índices elegíveis": "Elegíveis: 1ª internação por IC, alta com vida",
                  "idade": "Idade 18 a 110 anos", "óbito": "Sem óbito hospitalar até o marco",
                  "internado": "Não internado no marco", "SIA": "Já na base antes da internação"}
        f["rot"] = [next((v for k, v in curtos.items() if k.lower() in str(e).lower()), str(e)) for e in f["etapa"]]
        fig = go.Figure(go.Bar(x=f["restantes"], y=f["rot"],
                               orientation="h", marker_color=[CINZA] * (len(f) - 1) + [CORAL],
                               text=[f"{br(v, 0)}  (−{br(e, 0)})" if e else br(v, 0)
                                     for v, e in zip(f["restantes"], f["excluidos"])],
                               textposition="inside", insidetextanchor="end", cliponaxis=False,
                               insidetextfont=dict(color="white", size=13)))
        layout(fig, 70 + 52 * len(f), title="Fluxo da coorte (STROBE)", showlegend=False,
               uniformtext=dict(minsize=11, mode="show"))
        fig.update_yaxes(autorange="reversed")
        fig.update_xaxes(title="Pessoas", tickvals=[0, 10000, 20000], ticktext=["0", "10 mil", "20 mil"],
                         tickangle=0)
        fig.update_layout(margin=dict(l=20, r=20, t=40, b=20))
        st.plotly_chart(fig, config=CONFIG)
    c1, c2 = st.columns([1, 1.2])
    with c1:
        st.markdown('<div class="cartao"><h4>Quem ficou de fora e por quê</h4>'
                    '• <b>Óbito no hospital</b> antes do marco: não há seguimento.<br>'
                    '• <b>Internado no marco:</b> ainda não teve a chance de consulta ambulatorial.<br>'
                    '• <b>Entrou na base depois da internação:</b> a própria consulta pós-alta trouxe a pessoa '
                    'para a Nexus, o que inflaria o grupo com consulta.<br><br>'
                    'Ao lado: a fração das internações por IC do SUS que a Nexus captura em cada estado — de '
                    '~1% (RO, RR) a ~12% (SP).</div>', unsafe_allow_html=True)
    with c2:
        if not sel_cob.empty:
            sc = sel_cob.dropna(subset=["cobertura_pct"]).sort_values("cobertura_pct")
            fig = go.Figure(go.Bar(x=sc["cobertura_pct"], y=sc["uf"], orientation="h", marker_color=AZUL,
                                   text=[f"{br(v)}%" for v in sc["cobertura_pct"]], textposition="outside"))
            fig.update_traces(cliponaxis=False)
            tot_sih, tot_nx = sel_cob["aih_sih"].sum(), sel_cob["aih_nexus"].sum()
            layout(fig, 640, title=f"% das internações por IC do SIH (2022–24) presentes na Nexus · total "
                                   f"{br(100 * tot_nx / tot_sih)}%", showlegend=False)
            fig.update_xaxes(range=[0, sc["cobertura_pct"].max() * 1.25], title="%")
            st.plotly_chart(fig, config=CONFIG)
    if not sel_res.empty:
        st.markdown("##### Resultados em cada versão da coorte")
        _sr = sel_res.copy()
        for _c in ["RR_consulta", "RR_cardio_1a", "RR_cardio_2a_ou_mais"]:
            if _c in _sr:
                _sr[_c] = _sr[_c].astype(str).str.replace(".", ",", regex=False)
        st.dataframe(tabela_br(_sr, {"pessoas": 0, "pct_sem_consulta": 1, "pct_sem_cardio": 1,
                                          "pct_reint_6m": 1, "episodios_2a_ou_mais": 0}).rename(columns={
            "versao": "Versão", "pessoas": "Pessoas", "pct_sem_consulta": "% sem consulta",
            "pct_sem_cardio": "% sem cardiologista", "pct_reint_6m": "% reinternação 6m",
            "RR_consulta": "RR consulta", "RR_cardio_1a": "RR cardiologista (1ª)",
            "RR_cardio_2a_ou_mais": "RR cardiologista (2ª+)", "episodios_2a_ou_mais": "Episódios 2ª+"}),
            hide_index=True)
        leia("a lacuna (~81%) se mantém em todas as versões; o sinal do cardiologista enfraquece quando a coorte "
             "é restrita a quem já estava na base (0,86 → 0,91) e fica sem significância.")
    st.caption("A Nexus é enriquecida para quem usa cuidado especializado e tem menos idosos 80+ e menos "
               "Norte/Nordeste: os resultados valem para essa população, não para todo o SUS (Oliveira et al., 2026).")
    pratica("A Nexus reúne ~7% das internações por IC do SUS (de ~1% a ~12% entre estados), e o modo como a "
            "pessoa entra na base muda a comparação: restringir a quem já estava na base enfraquece o sinal do "
            "cardiologista (0,86 → 0,91).",
            "A <b>lacuna é robusta</b> a essas escolhas; a associação com reinternação, não. Por isso o achado "
            "principal é a lacuna, e os resultados valem para a população da Nexus, não para todo o SUS.")

# ----------------------------------------------------------------------------
# 6. Planejamento (cenário, sem estimar efeito)
# ----------------------------------------------------------------------------
with abas[5]:
    st.markdown("#### Quantas consultas a mais seriam necessárias para fechar a lacuna?")
    st.info("Ferramenta de **planejamento de capacidade**. Não estima redução de internações nem economia "
            "— o estudo não demonstra efeito causal da consulta.")
    c1, c2 = st.columns(2)
    FORMULA = "Consultas a mais por ano = altas/ano × (meta − cobertura atual) × consultas por pessoa. Altas/ano = pessoas da coorte na UF ÷ 33 meses × 12. Premissas: só altas captadas pela Nexus (~7% do SUS); cobertura atual = % com consulta com cardiologista em 3 meses; UFs com menos de 30 pessoas ficam de fora; não estima efeito sobre internações nem custos."
    meta = c1.slider("Meta: % de pessoas com consulta com cardiologista nos 3 meses pós-alta",
                     0, 100, 50, step=5, help=FORMULA)
    consultas_pp = c2.number_input("Consultas por pessoa na janela", 1, 6, 1, help=FORMULA)
    base = lac_uf.rename(columns={"uf_residencia": "uf"}).dropna(subset=["pct_sem_cardio"])
    base = proteger(base[base["pessoas"] >= 30], "pct_sem_cardio")  # limite quando <10 com cardiologista
    base["altas_ano"] = base["pessoas"] / MESES_COORTE * 12
    base["cobertura_atual"] = 100 - base["pct_sem_cardio"]
    base["pessoas_a_mais_ano"] = base["altas_ano"] * (meta - base["cobertura_atual"]).clip(lower=0) / 100
    base["consultas_a_mais_ano"] = base["pessoas_a_mais_ano"] * consultas_pp
    if not oferta.empty:
        base = base.merge(oferta[["uf", "cardiologistas_sus"]], on="uf", how="left")
        base["por_cardiologista"] = base["consultas_a_mais_ano"] / base["cardiologistas_sus"]
    k = st.columns(3)
    kpi(k[0], f"{br(100 - pct_sem_cardio)}%", "cobertura atual", "consulta com cardiologista em 3 meses")
    kpi(k[1], f"{meta}%", "meta escolhida", "ajuste no controle acima", destaque=True)
    kpi(k[2], br(base["consultas_a_mais_ano"].sum(), 0), "consultas a mais por ano",
        "soma das UFs exibidas (altas captadas pela Nexus)")
    with st.expander("ⓘ Como o cálculo é feito (fórmula e premissas)"):
        st.markdown("**Consultas a mais por ano** = altas/ano × (meta − cobertura atual) × consultas por pessoa\n\n"
                    "- **Altas/ano** = pessoas da coorte na UF ÷ 33 meses × 12\n"
                    "- **Cobertura atual** = % com consulta com cardiologista nos 3 meses após a alta\n"
                    "- UFs que já passam da meta contam zero; UFs com menos de 30 pessoas ficam de fora\n"
                    "- Só as altas captadas pela Nexus (~7% das internações por IC do SUS): a demanda real é maior\n"
                    "- Não estima redução de internações nem economia")
    st.write("")
    b = base.sort_values("consultas_a_mais_ano")
    fig = go.Figure(go.Bar(x=b["consultas_a_mais_ano"], y=b["uf"], orientation="h", marker_color=NAVY,
                           text=[br(v, 0) for v in b["consultas_a_mais_ano"]], textposition="outside"))
    fig.update_traces(cliponaxis=False)
    layout(fig, max(320, 30 * len(b)), title="Consultas adicionais por ano, por UF", showlegend=False)
    st.plotly_chart(fig, config=CONFIG)
    with st.expander("Tabela detalhada"):
        mostrar = ["uf", "altas_ano", "cobertura_atual", "pessoas_a_mais_ano", "consultas_a_mais_ano"]
        if "por_cardiologista" in base:
            mostrar.append("por_cardiologista")
        tb = base.sort_values("consultas_a_mais_ano", ascending=False)
        prot = tb["protegido"].values
        tb = tabela_br(tb[mostrar], {"altas_ano": 0, "cobertura_atual": 1, "pessoas_a_mais_ano": 0,
                                     "consultas_a_mais_ano": 0, "por_cardiologista": 1})
        tb["cobertura_atual"] = [("≤ " if p else "") + v for p, v in zip(prot, tb["cobertura_atual"])]
        st.dataframe(tb.rename(
            columns={"uf": "UF", "altas_ano": "Altas/ano (coorte)", "cobertura_atual": "Cobertura atual (%)",
                     "pessoas_a_mais_ano": "Pessoas a mais/ano", "consultas_a_mais_ano": "Consultas a mais/ano",
                     "por_cardiologista": "Por cardiologista SUS/ano"}), hide_index=True)
    st.caption("Altas/ano = pessoas da coorte ÷ 33 meses × 12. \"≤\": limite usado quando o valor exato revelaria menos de 10 pessoas. Refere-se só às altas captadas pela Nexus "
               "(~7% das internações por IC do SUS); a demanda real é bem maior.")
    pratica(f"Hoje {br(100 - pct_sem_cardio)}% têm consulta com cardiologista em 3 meses. Para chegar à meta de "
            f"{meta}%, seriam cerca de <b>{br(base['consultas_a_mais_ano'].sum(), 0)} consultas a mais por ano</b> "
            "só nas altas captadas pela Nexus.",
            "É uma conta de capacidade para o gestor dimensionar agenda e teleconsulta por estado. Não promete "
            "redução de internações, que o estudo não demonstrou.")

# ----------------------------------------------------------------------------
# 7. Análises avançadas
# ----------------------------------------------------------------------------
def nome_perfil(r) -> str:
    if r.get("pct_dialise", 0) > 50:
        return "Diálise / doença renal"
    if r.get("pct_fa", 0) > 50:
        return "Fibrilação atrial"
    if r.get("pct_hipertensao", 0) > 50:
        return "Hipertensão"
    if r.get("pct_diabetes", 0) > 50:
        return "Diabetes"
    if r.get("pct_isquemica", 0) > 50:
        return "Doença isquêmica"
    if r.get("pct_uti", 0) > 50:
        return "Internação com UTI"
    return "Sem comorbidade registrada"


with abas[6]:
    st.markdown("#### Análises complementares (sugeridas pela mentoria)")
    st.caption("Exploratórias: ampliam a análise principal sem substituí-la.")
    sec = st.radio("Seção", ["Modelo de risco (ML supervisionado)", "Perfis de pacientes (ML não supervisionado)"],
                   horizontal=True, label_visibility="collapsed")
    if sec.startswith("Modelo"):
        if m_des.empty:
            st.info("Rode scripts/analises_mentor.py para gerar esta seção.")
        else:
            st.markdown("##### É possível prever, no dia da alta, quem vai reinternar por IC em 180 dias?")
            principais = m_des[~m_des["modelo"].str.contains("enxuto")]
            best = principais.sort_values("auc_teste", ascending=False).iloc[0]
            k = st.columns(3)
            kpi(k[0], br(best["auc_teste"], 2), f"AUC · {best['modelo']}",
                f"IC95% {br(best['auc_ic95_inf'], 2)}–{br(best['auc_ic95_sup'], 2)} · validação 2024–25 "
                "(0,5 = acaso; ≥0,7 = útil)")
            if not m_dec.empty:
                d1, d10 = m_dec.iloc[0], m_dec.iloc[-1]
                kpi(k[1], f"{br(d10['reint_observada'])}% × {br(d1['reint_observada'])}%",
                    "reinternação: maior × menor decil de risco", "o risco varia, mas é difícil de prever")
                kpi(k[2], f"{br(risco_sem_cardio, 0)}%", "sem cardiologista entre os 20% de maior risco",
                    "o acompanhamento atual não segue o risco", destaque=True)
            st.write("")
            c1, c2 = st.columns([1.3, 1])
            with c1:
                if not m_dec.empty:
                    fig = go.Figure()
                    fig.add_trace(go.Bar(x=m_dec["decil"], y=m_dec["reint_observada"],
                                         name="Reinternação observada (%)", marker_color=NAVY))
                    fig.add_trace(go.Scatter(x=m_dec["decil"], y=m_dec["risco_previsto"], name="Risco previsto (%)",
                                             mode="lines+markers", line=dict(color=AZUL, width=3)))
                    fig.add_trace(go.Scatter(x=m_dec["decil"], y=m_dec["sem_cardio"], name="Sem cardiologista (%)",
                                             mode="lines+markers", line=dict(color=CORAL, width=3, dash="dot"),
                                             yaxis="y2"))
                    layout(fig, 460, title="Por decil de risco previsto (validação 2024–25)")
                    fig.update_layout(yaxis=dict(title="% reinternação / risco"),
                                      yaxis2=dict(title="% sem cardiologista", overlaying="y", side="right",
                                                  range=[0, 100], tickvals=[0, 20, 40, 60, 80, 100], showgrid=False))
                    fig.update_xaxes(title="Decil (1 = menor risco, 10 = maior)", dtick=1)
                    st.plotly_chart(fig, config=CONFIG)
            with c2:
                if not m_imp.empty:
                    t = m_imp.head(10).iloc[::-1]
                    fig = go.Figure(go.Bar(x=t["importancia_auc"], y=t["variavel"], orientation="h",
                                           marker_color=NAVY))
                    layout(fig, 460, title="Variáveis que mais contribuem", showlegend=False)
                    fig.update_xaxes(title="Queda da AUC ao embaralhar a variável")
                    st.plotly_chart(fig, config=CONFIG)
            leia("a AUC mede quanto o modelo separa quem reinterna de quem não reinterna; com dados "
                 "administrativos foi baixa. A linha coral mostra que a falta de cardiologista é quase igual "
                 "em todos os níveis de risco: o acompanhamento não é direcionado a quem tem mais risco.")
            if not m_dec.empty and risco_sem_cardio is not None:
                pratica(f"Prever quem vai reinternar com dados administrativos é difícil (AUC "
                        f"{br(best['auc_teste'], 2)}), mas o risco varia: {br(d10['reint_observada'])}% no decil "
                        f"de maior risco × {br(d1['reint_observada'])}% no de menor. Mesmo assim, "
                        f"<b>{br(risco_sem_cardio, 0)}%</b> dos 20% de maior risco ficam sem cardiologista.",
                        "Hoje o acompanhamento <b>não segue o risco</b>. Priorizar o retorno de quem tem mais risco "
                        "(mais idade, UTI, internações prévias) é uma forma simples de usar melhor as vagas — "
                        "a ser testada.")
    else:
        if m_perf.empty:
            st.info("Rode scripts/analises_mentor.py para gerar esta seção.")
        else:
            st.markdown("##### Perfis encontrados pelo algoritmo (k-means)")
            pf = m_perf.copy()
            pf["nome"] = [f"{int(r['perfil'])}. {nome_perfil(r)}" for _, r in pf.iterrows()]
            c1, c2 = st.columns([1.2, 1])
            with c1:
                fig = go.Figure()
                fig.add_trace(go.Bar(x=pf["nome"], y=pf["pct_sem_cardio"], name="% sem cardiologista",
                                     marker_color=CORAL, text=[f"{br(v)}%" for v in pf["pct_sem_cardio"]],
                                     textposition="outside"))
                fig.add_trace(go.Bar(x=pf["nome"], y=pf["pct_reint_180d"], name="% reinternação 180 dias",
                                     marker_color=NAVY, text=[f"{br(v)}%" for v in pf["pct_reint_180d"]],
                                     textposition="outside"))
                fig.update_traces(cliponaxis=False)
                layout(fig, 470, title="Lacuna e reinternação por perfil", barmode="group")
                fig.update_yaxes(range=[0, 110], title="%")
                st.plotly_chart(fig, config=CONFIG)
            with c2:
                cols = {"nome": "Perfil", "pessoas": "Pessoas", "idade_media": "Idade média",
                        "pct_uti": "% UTI", "internacoes_6m": "Internações (6m antes)",
                        "pct_isquemica": "% isquêmica", "pct_renal": "% renal", "pct_fa": "% FA"}
                st.dataframe(pf[list(cols)].rename(columns=cols), hide_index=True)
                sil = pf["silhueta"].iloc[0] if "silhueta" in pf else None
                if sil is not None:
                    st.markdown(f'<div class="cartao">Silhueta = <b>{br(sil, 2)}</b> — perfis pouco separados; '
                                'uso descritivo. Comorbidades são as <i>registradas</i> (sub-registro).</div>',
                                unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# 8. Método e limitações
# ----------------------------------------------------------------------------
with abas[7]:
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("""<div class="cartao"><h4>Método</h4>
<b>Fonte:</b> Nexus Cardiometabólico (Precision Data) — SIA e SIH do SUS ligados por CEP, data de
nascimento e sexo, 2022–2025.<br><br>
<b>Coorte:</b> adultos com 1ª internação por IC (CID principal I50) observada desde 2022, internação desde
jul/2022 e alta com vida até mar/2025; AIHs sobrepostas ou separadas por até 1 dia formam um episódio.
Excluídos os que só entraram na base (1º registro no SIA) após a internação (n = 4.214), por orientação do tutor.<br><br>
<b>Exposição:</b> consulta médica especializada (SIGTAP 0301010072 presencial / 0301010307 teleconsulta) nos
3 meses-calendário após o mês da alta; cardiologista pela ocupação (CBO).<br><br>
<b>Marco temporal (landmark):</b> o seguimento começa após a janela, evitando viés de tempo imortal.<br><br>
<b>Desfecho e modelos:</b> reinternação por IC em 6 meses (Poisson robusta → RR); Kaplan-Meier e Cox;
pareamento por escore de propensão (1:1 e 1:2, SMD &lt; 0,1); antes × depois com grupo de comparação;
sensibilidades sem diálise, sem oncológicos e sem histórico cardiometabólico pré-2022.<br><br>
<b>Reprodutibilidade:</b> ordem dos pacientes fixada (resultados idênticos entre execuções); código aberto.<br><br>
<b>Ética:</b> dados secundários anonimizados, sob os Termos de Uso da Nexus; só resultados agregados;
células &lt; 10 pessoas suprimidas.</div>""", unsafe_allow_html=True)
    with c2:
        st.markdown("""<div class="cartao"><h4>Limitações</h4>
• <b>Seleção:</b> a Nexus reúne ~7% das internações por IC do SUS, enriquecida para cuidado especializado;
sem inferência para todo o SUS.<br><br>
• <b>"Sem consulta registrada" ≠ "sem cuidado":</b> atenção primária e consultas em BPA consolidado não aparecem.<br><br>
• <b>Óbito fora do hospital</b> não está na base: quem morre em casa conta como "sem consulta"
(mesmo no pior caso, com 10% de óbitos em 3 meses, a lacuna seria ~79%).<br><br>
• <b>Comorbidades sub-registradas</b> (CID secundário vazio): o ajuste é parcial.<br><br>
• <b>Faltam</b> fração de ejeção e classe funcional (NYHA); confundimento não medido.<br><br>
• <b>Datas do SIA são mensais;</b> não medem retorno em 7–14 dias. Nov–dez/2025 com dados ainda parciais.<br><br>
• <b>Dapagliflozina não avaliada:</b> sem fração de ejeção e sem Farmácia Popular, não se separa efeito de indicação.<br><br>
• <b>Associação, não causalidade;</b> o sinal do cardiologista é exploratório.</div>""", unsafe_allow_html=True)
    st.markdown("""<div class="cartao"><h4>Referências</h4>
[1] Simões MV et al. Diretriz Brasileira de Insuficiência Cardíaca 2026. Arq Bras Cardiol. 2026;123:e20260830.<br>
[2] Mebazaa A et al. STRONG-HF. Lancet. 2022;400:1938–52.<br>
[3] Hernandez AF et al. Relationship between early physician follow-up and 30-day readmission among Medicare
beneficiaries hospitalized for heart failure. JAMA. 2010;303(17):1716-22.<br>
[4] Oliveira JCB et al. Nexus. Pharmacoepidemiol Drug Saf. 2026;35(6):e70391.</div>""", unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# 9. Conclusões e principais achados
# ----------------------------------------------------------------------------
with abas[8]:
    st.markdown("#### Conclusões e principais achados")
    hls = [
        ("c", f"{round(pct_sem_consulta / 10):.0f} em 10",
         f"ficam <b>sem consulta especializada registrada</b> nos 3 meses após a 1ª alta por IC "
         f"({br(pct_sem_consulta)}%; sem cardiologista: {br(pct_sem_cardio)}%)."),
        ("", f"{br(reg_min['pct_sem_consulta'])}–{br(reg_max['pct_sem_consulta'])}%" if reg_min is not None else "—",
         "<b>A lacuna é desigual:</b> varia entre regiões e é menor onde há mais cardiologistas no SUS"
         + (f" (ρ = {br(rho_oferta, 2)})." if rho_oferta is not None else ".")),
        ("c", f"{br(risco_sem_cardio, 0)}%" if risco_sem_cardio is not None else "—",
         "dos pacientes de <b>maior risco</b> ficam sem cardiologista: o acompanhamento não segue o risco."),
        ("", f"RR {br(rr_cardio['rr'], 2)}" if rr_cardio is not None else "—",
         f"<b>Possível associação</b> entre cardiologista e menos reinternação, <b>sem confirmação "
         f"estatística</b> na análise principal ({fmt(rr_cardio)})."),
    ]
    cols = st.columns(4)
    for col, (cl, n, t) in zip(cols, hls):
        col.markdown(f'<div class="hl {cl}"><div class="n">{n}</div><div class="t">{t}</div></div>',
                     unsafe_allow_html=True)
    st.write("")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"""<div class="cartao" style="border-left:5px solid {CORAL}"><h4>Implicações para o SUS</h4>
• <b>Reavaliação em até 14 dias</b> após a 1ª alta por IC, como pede a diretriz.<br>
• <b>Priorizar por risco</b>: quem tem mais risco de reinternar retorna primeiro.<br>
• <b>Teleconsulta</b> onde faltam cardiologistas ou a fila passa do limite.<br>
• <b>Monitorar</b> a lacuna por estado com este painel como indicador.</div>""", unsafe_allow_html=True)
    with c2:
        st.markdown("""<div class="cartao"><h4>Cuidados na leitura</h4>
• Medimos consulta <b>registrada</b>: ausência de registro não é ausência de acompanhamento
(atenção primária e consultas consolidadas não aparecem).<br>
• A Nexus reúne ~7% das internações por IC do SUS: sem inferência para todo o SUS.<br>
• Associação, não causalidade: o estudo não demonstra que a consulta reduz reinternação.</div>""",
                    unsafe_allow_html=True)
    pratica("A 1ª alta por IC é uma <b>janela perdida</b>: a maioria fica meses sem retorno especializado "
            "registrado, de forma desigual entre estados e sem priorizar quem tem mais risco.",
            "Garantir e priorizar o retorno precoce é uma meta clara e mensurável para a gestão. Se ele reduz "
            "reinternação ainda precisa ser confirmado com estudos de desenho mais forte.")

st.markdown('<div class="rodape">CardioRadar · Time DataPulse · Study-a-thon RWE Brasil 2026 · Dados agregados, '
            'grupos &lt; 10 pessoas suprimidos · Associação, não causalidade</div>', unsafe_allow_html=True)