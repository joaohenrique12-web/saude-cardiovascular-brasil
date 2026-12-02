"""
Dashboard — Saúde Cardiovascular no Brasil (SIM + SIH/DATASUS, 2015–2024)
Study-a-thon RWE Brasil 2026

Rodar (na raiz do projeto):
    streamlit run dashboard/app.py

Lê:  data/final/indicadores.parquet          (calcular_indicadores.py)
     data/final/qualidade_sim_uf_ano.parquet (qualidade_sim.py) — opcional
"""
import json
import urllib.request
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

RAIZ = Path(__file__).resolve().parent.parent
FINAL = RAIZ / "data" / "final"
CACHE_GEO = RAIZ / "data" / "raw" / "ibge" / "uf_brasil.geojson"
URL_GEO = ("https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR"
           "?formato=application/vnd.geo+json&intrarregiao=UF&qualidade=minima")

UF_COD = {
    "RO": "11", "AC": "12", "AM": "13", "RR": "14", "PA": "15", "AP": "16", "TO": "17",
    "MA": "21", "PI": "22", "CE": "23", "RN": "24", "PB": "25", "PE": "26", "AL": "27", "SE": "28", "BA": "29",
    "MG": "31", "ES": "32", "RJ": "33", "SP": "35", "PR": "41", "SC": "42", "RS": "43",
    "MS": "50", "MT": "51", "GO": "52", "DF": "53",
}
TODAS = "Todas (CV estrito)"
REGIAO = {uf: r for r, lista in {
    "Norte": "RO AC AM RR PA AP TO", "Nordeste": "MA PI CE RN PB PE AL SE BA",
    "Sudeste": "MG ES RJ SP", "Sul": "PR SC RS", "Centro-Oeste": "MS MT GO DF"}.items() for uf in lista.split()}

INDICADORES = {
    "taxa_obitos_padronizada": ("Mortalidade padronizada por idade (/100 mil)", ".1f"),
    "taxa_obitos_bruta": ("Mortalidade bruta (/100 mil)", ".1f"),
    "obitos": ("Óbitos (n)", ",.0f"),
    "taxa_internacoes_padronizada": ("Internações padronizadas por idade (/100 mil)", ".1f"),
    "taxa_internacoes_bruta": ("Internações bruta (/100 mil)", ".1f"),
    "internacoes": ("Internações (n)", ",.0f"),
    "letalidade_hosp_pct": ("Letalidade hospitalar (%)", ".1f"),
    "pct_obitos_no_hospital": ("Óbitos que ocorreram em internação SUS (%)", ".1f"),
    "valor_medio_aih": ("Custo médio por internação (R$)", ",.0f"),
    "permanencia_media_dias": ("Permanência média (dias)", ".1f"),
    "pct_uti": ("Internações com UTI (%)", ".1f"),
}

st.set_page_config(page_title="Saúde Cardiovascular no Brasil", page_icon="🫀", layout="wide")


# ----------------------------------------------------------------------------- dados
@st.cache_data
def carregar() -> pd.DataFrame:
    df = pd.read_parquet(FINAL / "indicadores.parquet")
    df["ano"] = df["ano"].astype(int)
    return df


@st.cache_data
def carregar_qualidade() -> pd.DataFrame | None:
    arq = FINAL / "qualidade_sim_uf_ano.parquet"
    return pd.read_parquet(arq) if arq.exists() else None


@st.cache_data
def carregar_geojson() -> dict | None:
    """Malha das UFs do IBGE (baixa uma vez e guarda em cache)."""
    try:
        if not CACHE_GEO.exists():
            CACHE_GEO.parent.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(URL_GEO, headers={"User-Agent": "study-a-thon-cardio/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                CACHE_GEO.write_bytes(r.read())
        return _rebobinar(json.loads(CACHE_GEO.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        return None


def _area(anel) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(anel, anel[1:] + anel[:1])) / 2


def _rebobinar(geo: dict) -> dict:
    """O Plotly (d3-geo) quer o anel externo no sentido horário e os buracos no anti-horário.
    A malha do IBGE vem no padrão oposto (RFC 7946) -> o mapa vira um retângulo pintado."""
    def poligono(aneis):
        out = []
        for i, anel in enumerate(aneis):
            anel = [list(p[:2]) for p in anel]
            horario = _area(anel) < 0
            if (i == 0 and not horario) or (i > 0 and horario):
                anel = anel[::-1]
            out.append(anel)
        return out
    for f in geo.get("features", []):
        g = f.get("geometry") or {}
        if g.get("type") == "Polygon":
            g["coordinates"] = poligono(g["coordinates"])
        elif g.get("type") == "MultiPolygon":
            g["coordinates"] = [poligono(p) for p in g["coordinates"]]
    return geo


def fmt(valor, formato: str) -> str:
    if pd.isna(valor):
        return "—"
    return format(valor, formato).replace(",", "X").replace(".", ",").replace("X", ".")


if not (FINAL / "indicadores.parquet").exists():
    st.error("Não achei data/final/indicadores.parquet. Rode antes: python scripts/calcular_indicadores.py")
    st.stop()

df = carregar()
qual = carregar_qualidade()
anos = sorted(df["ano"].unique())
grupos = [TODAS] + sorted(g for g in df["grupo_cid"].dropna().unique() if g != TODAS)

# ----------------------------------------------------------------------------- filtros
with st.sidebar:
    st.header("Filtros")
    ind = st.selectbox("Indicador", list(INDICADORES), format_func=lambda k: INDICADORES[k][0])
    grupo = st.selectbox("Grupo de CID", grupos)
    sexo = st.radio("Sexo", ["Total", "Feminino", "Masculino"], horizontal=True)
    ano = st.select_slider("Ano", options=anos, value=anos[-1])
    ano_base = st.select_slider("Comparar com", options=anos, value=anos[0])
    st.divider()
    st.caption("Fontes: SIM e SIH/SUS (DATASUS), Projeções da População IBGE Revisão 2024. "
               "CV estrito = CID-10 I00–I99 exceto I80–I89. Taxas padronizadas pelo método direto, "
               "população-padrão Brasil 2022.")

rotulo, formato = INDICADORES[ind]
base = df[(df.grupo_cid == grupo) & (df.sexo == sexo)]
br = base[base.nivel == "Brasil"].set_index("ano")
ufs = base[base.nivel == "UF"]
regioes = base[base.nivel == "Região"]

st.title("🫀 Saúde cardiovascular no Brasil, 2015–2024")
st.caption(f"{grupo} · {sexo} · SIM + SIH/SUS")

aba_geral, aba_mapa, aba_series, aba_cid, aba_qual, aba_dados = st.tabs(
    ["Visão geral", "Mapa e ranking", "Séries por UF/Região", "Grupos de CID", "Qualidade dos dados", "Dados"])

# ----------------------------------------------------------------------------- visão geral
with aba_geral:
    cols = st.columns(4)
    kpis = [("obitos", "Óbitos", ",.0f"), ("taxa_obitos_padronizada", "Mortalidade padr. /100 mil", ".1f"),
            ("internacoes", "Internações SUS", ",.0f"), ("letalidade_hosp_pct", "Letalidade hospitalar %", ".1f")]
    for col, (k, nome, f) in zip(cols, kpis):
        atual = br[k].get(ano)
        ref = br[k].get(ano_base)
        delta = None if pd.isna(atual) or pd.isna(ref) or not ref else f"{100 * (atual / ref - 1):+.1f}% vs {ano_base}"
        col.metric(f"{nome} ({ano})", fmt(atual, f), delta,
                   delta_color="inverse" if k != "internacoes" else "off")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_scatter(x=br.index, y=br["taxa_obitos_bruta"], name="Bruta", mode="lines+markers",
                        line=dict(dash="dot"))
        fig.add_scatter(x=br.index, y=br["taxa_obitos_padronizada"], name="Padronizada por idade",
                        mode="lines+markers")
        fig.update_layout(title="Mortalidade por 100 mil — bruta x padronizada (Brasil)",
                          yaxis_title="por 100 mil hab.", hovermode="x unified", legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch")
        st.caption("A bruta sobe com o envelhecimento da população; a padronizada mostra o risco real.")
    with c2:
        fig = go.Figure()
        fig.add_bar(x=br.index, y=br["taxa_internacoes_padronizada"], name="Internações padr. /100 mil")
        fig.add_scatter(x=br.index, y=br["letalidade_hosp_pct"], name="Letalidade hospitalar %",
                        yaxis="y2", mode="lines+markers")
        fig.add_vrect(x0=2019.5, x1=2021.5, fillcolor="gray", opacity=0.12, line_width=0,
                      annotation_text="Pandemia", annotation_position="top left")
        fig.update_layout(title="Internações x letalidade hospitalar (Brasil)",
                          yaxis=dict(title="por 100 mil hab."),
                          yaxis2=dict(title="%", overlaying="y", side="right", showgrid=False, tickformat=".1f"),
                          hovermode="x unified", legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch")

    reg_ano = regioes[regioes.ano == ano].sort_values("taxa_obitos_padronizada")
    fig = go.Figure()
    fig.add_bar(y=reg_ano["local"], x=reg_ano["taxa_obitos_bruta"], name="Bruta", orientation="h")
    fig.add_bar(y=reg_ano["local"], x=reg_ano["taxa_obitos_padronizada"], name="Padronizada", orientation="h")
    fig.update_layout(title=f"Regiões em {ano}: a padronização por idade muda o ranking",
                      barmode="group", xaxis_title="óbitos por 100 mil hab.", legend=dict(orientation="h"))
    st.plotly_chart(fig, width="stretch")

# ----------------------------------------------------------------------------- mapa
with aba_mapa:
    dados_ano = ufs[ufs.ano == ano].copy()
    dados_ano["cod"] = dados_ano["local"].map(UF_COD)
    dados_ano["regiao"] = dados_ano["local"].map(REGIAO)
    c1, c2 = st.columns([3, 2])
    with c1:
        geo = carregar_geojson()
        if geo:
            fig = px.choropleth(dados_ano, geojson=geo, locations="cod", featureidkey="properties.codarea",
                                color=ind, hover_name="local", color_continuous_scale="Reds",
                                labels={ind: rotulo})
            fig.update_geos(fitbounds="locations", visible=False)
            fig.update_layout(title=f"{rotulo} — {ano}", margin=dict(l=0, r=0, t=40, b=0), height=560)
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("Sem acesso à malha do IBGE agora (internet). Mostrando só o ranking.")
    with c2:
        rank = dados_ano.sort_values(ind, ascending=True)
        media = br[ind].get(ano)
        fig = px.bar(rank, x=ind, y="local", orientation="h", labels={ind: rotulo, "local": ""},
                     color="regiao", height=600)
        fig.update_yaxes(categoryorder="array", categoryarray=rank["local"].tolist())
        if pd.notna(media):
            fig.add_vline(x=media, line_dash="dash", annotation_text="Brasil")
        fig.update_layout(title=f"Ranking das UFs — {ano}")
        st.plotly_chart(fig, width="stretch")

    ini = ufs[ufs.ano == ano_base][["local", ind]].rename(columns={ind: "inicio"})
    fim = ufs[ufs.ano == ano][["local", ind]].rename(columns={ind: "fim"})
    var = ini.merge(fim, on="local")
    var["variacao_pct"] = 100 * (var["fim"] / var["inicio"] - 1)
    var = var.sort_values("variacao_pct")
    fig = px.bar(var, x="local", y="variacao_pct", color="variacao_pct", color_continuous_scale="RdBu_r",
                 color_continuous_midpoint=0, labels={"variacao_pct": "variação %", "local": ""})
    fig.update_layout(title=f"Variação de {ano_base} para {ano} — {rotulo}", coloraxis_showscale=False)
    st.plotly_chart(fig, width="stretch")

# ----------------------------------------------------------------------------- séries
with aba_series:
    modo = st.radio("Comparar", ["Regiões", "UFs"], horizontal=True)
    if modo == "Regiões":
        serie = pd.concat([regioes, base[base.nivel == "Brasil"]])
    else:
        opcoes = sorted(ufs["local"].unique())
        padrao = [u for u in ["CE", "SP", "AL", "DF"] if u in opcoes] or opcoes[:3]
        escolha = st.multiselect("UFs", opcoes, default=padrao)
        serie = pd.concat([ufs[ufs["local"].isin(escolha)], base[base.nivel == "Brasil"]])
    fig = px.line(serie.sort_values("ano"), x="ano", y=ind, color="local", markers=True,
                  labels={ind: rotulo, "ano": "", "local": ""})
    fig.add_vrect(x0=2019.5, x1=2021.5, fillcolor="gray", opacity=0.12, line_width=0)
    fig.update_layout(title=rotulo, hovermode="x unified", height=520)
    st.plotly_chart(fig, width="stretch")

# ----------------------------------------------------------------------------- grupos de CID
with aba_cid:
    nivel_cid = df[(df.nivel == "Brasil") & (df.sexo == sexo) & (df.grupo_cid != TODAS)]
    c1, c2 = st.columns(2)
    with c1:
        fig = px.area(nivel_cid.sort_values("ano"), x="ano", y="obitos", color="grupo_cid",
                      labels={"obitos": "óbitos", "ano": "", "grupo_cid": ""})
        fig.update_layout(title="Óbitos por grupo de CID (Brasil)", legend=dict(font=dict(size=10)))
        st.plotly_chart(fig, width="stretch")
    with c2:
        tab = nivel_cid[nivel_cid.ano == ano].sort_values("taxa_obitos_padronizada", ascending=True)
        fig = px.bar(tab, x="taxa_obitos_padronizada", y="grupo_cid", orientation="h",
                     labels={"taxa_obitos_padronizada": "mortalidade padr. /100 mil", "grupo_cid": ""})
        fig.update_layout(title=f"Mortalidade padronizada por grupo — {ano}")
        st.plotly_chart(fig, width="stretch")
    let = nivel_cid[nivel_cid.ano == ano].sort_values("letalidade_hosp_pct", ascending=True)
    fig = px.bar(let, x="letalidade_hosp_pct", y="grupo_cid", orientation="h",
                 labels={"letalidade_hosp_pct": "letalidade hospitalar %", "grupo_cid": ""})
    fig.update_layout(title=f"Letalidade hospitalar por grupo — {ano}")
    st.plotly_chart(fig, width="stretch")

# ----------------------------------------------------------------------------- qualidade
with aba_qual:
    st.subheader("Qualidade dos dados e limitações")
    if qual is not None:
        q = qual[qual.ano == ano].copy()
        q["cod"] = q["uf"].map(UF_COD)
        c1, c2 = st.columns([3, 2])
        with c1:
            geo = carregar_geojson()
            if geo:
                fig = px.choropleth(q, geojson=geo, locations="cod", featureidkey="properties.codarea",
                                    color="pct_mal_definidos", hover_name="uf", color_continuous_scale="Purples",
                                    labels={"pct_mal_definidos": "% mal definidos"})
                fig.update_geos(fitbounds="locations", visible=False)
                fig.update_layout(title=f"% de óbitos com causa mal definida (R00–R99) — {ano}",
                                  margin=dict(l=0, r=0, t=40, b=0), height=480)
                st.plotly_chart(fig, width="stretch")
        with c2:
            reg = qual.groupby(["regiao", "ano"], as_index=False)[["obitos_total", "obitos_mal_definidos"]].sum()
            reg["pct"] = 100 * reg.obitos_mal_definidos / reg.obitos_total
            fig = px.line(reg, x="ano", y="pct", color="regiao", markers=True,
                          labels={"pct": "% mal definidos", "ano": "", "regiao": ""})
            fig.update_layout(title="Causa mal definida por região", height=480)
            st.plotly_chart(fig, width="stretch")
    else:
        st.info("Rode python scripts/qualidade_sim.py para ver a qualidade da causa de óbito.")

    st.markdown("""
- **Recorte CV estrito:** I00–I99 exceto I80–I89 (doenças venosas). Em 2023–2024 o AP teve um salto de
  cirurgias eletivas de varizes (I80–I89: de ~100 para ~12 mil/ano) que distorcia as comparações.
- **Internações = SUS apenas** (SIH, AIH aprovadas). Volume depende da oferta de serviços, não só da doença.
- **Internações de 2024** incluem AIH cobradas com atraso em jan–jun/2025.
- **Denominadores:** Projeções IBGE Revisão 2024 (UF × sexo × idade), já ajustadas ao Censo 2022 — evita o
  "degrau" das estimativas municipais pré-censo.
- **Causas mal definidas (R00–R99)** subestimam a mortalidade CV onde são mais frequentes.
- **Variações altas em UFs pequenas** (AP, AC) refletem números absolutos baixos e mudanças na oferta.
""")

# ----------------------------------------------------------------------------- dados
with aba_dados:
    nivel = st.radio("Nível", ["UF", "Região", "Brasil"], horizontal=True)
    tabela = base[base.nivel == nivel].sort_values(["local", "ano"])
    st.dataframe(tabela, width="stretch", hide_index=True)
    st.download_button("Baixar CSV filtrado", tabela.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"indicadores_{nivel}_{sexo}.csv", mime="text/csv")