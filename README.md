# CardioRadar 🫀

**A lacuna de acompanhamento após a 1ª internação por insuficiência cardíaca no SUS**

Study-a-thon RWE Brasil 2026 (Dasa) · Time **DataPulse**
Yvna Rosa · Silvia Brandão · Jecika Lilia Saito · João Henrique

📊 **Painel interativo:** [cardioradar.streamlit.app](https://cardioradar.streamlit.app)

---

## Pergunta (PICOT)

| | |
|---|---|
| **P** | Adultos com alta da 1ª internação por insuficiência cardíaca (CID I50), jul/2022–mar/2025 |
| **I** | Consulta especializada (e, em análise exploratória, com cardiologista) nos 3 meses após o mês da alta |
| **C** | Nenhuma consulta especializada registrada |
| **O** | Proporção sem acompanhamento; nova internação por IC |
| **T** | 6 meses após o fim da janela de 3 meses (*landmark*) |

## Principais resultados (coorte de 17.885 pessoas)

- **80,9%** ficaram sem consulta especializada registrada e **89,9%** sem cardiologista nos 3 meses após a alta.
- Só **10,3%** tiveram consulta no mês seguinte à alta (cardiologista: 4,8%), longe dos 7–14 dias recomendados pela diretriz.
- A lacuna varia de 73,5% (Sul) a 90,6% (Centro-Oeste). Onde há mais cardiologistas no SUS por habitante, menos pessoas ficam sem cardiologista (Spearman ρ = −0,47; 23 UFs).
- Teleconsulta: apenas 1,6% das consultas após a alta.
- Entre os 20% de maior risco previsto de reinternação, 88% ficaram sem cardiologista.
- Reinternação por IC em 6 meses: 13,2%. Consulta especializada em geral: RR 0,98 (0,88–1,08). Cardiologista: sinal consistente em direção (RR 0,83–0,93 entre regressão e pareamento), mas impreciso — **exploratório**.

> Associação, não causalidade. Ausência de registro não comprova ausência de cuidado.

## Dados

- **Nexus Cardiometabólico** (Precision Data) — SIA e SIH do SUS ligados por CEP, data de nascimento e sexo, 2022–2025 (Oliveira JCB et al., *Pharmacoepidemiol Drug Saf*, 2026).
- **SIH/DATASUS** público (cobertura da coorte), **CNES** (cardiologistas por UF) e **IBGE** Censo 2022 (população).

**Ética e privacidade:** dados secundários anonimizados, usados conforme os Termos de Uso da Nexus. Os dados brutos **não** estão neste repositório (não podem ser redistribuídos). Só são publicados resultados agregados, com grupos de menos de 10 pessoas suprimidos.

## Estrutura

```
dashboard/app.py        painel Streamlit (lê só resultados/)
scripts/                código das análises
resultados/             tabelas e figuras agregadas
.streamlit/config.toml  tema do painel
```

Scripts principais:

| Script | O que faz |
|---|---|
| `cardiopath.py` | monta a coorte (critério V1), lacunas e modelos de Poisson |
| `cardiopath_sobrevida.py` | Kaplan-Meier e Cox |
| `selecao_coorte.py` | versões da coorte e cobertura frente ao SIH público |
| `pareamento.py` | pareamento por escore de propensão (1:1 e 1:2), equilíbrio e robustez |
| `analises_mentor.py` | todas as internações, modelo de risco e perfis |
| `analises_yvna.py` | antes × depois com grupo de comparação, subgrupos |
| `analises_finais.py` | tempo até a 1ª consulta, teleconsulta e custo |
| `cardiologistas_uf.py` | oferta de cardiologistas × lacuna por UF |
| `figuras_poster.py` | figuras do pôster |
| `rodar_final.py` | roda tudo em ordem e gera `resultados/RESUMO_FINAL.txt` |

## Como reproduzir

Requer acesso à base Nexus do Study-a-thon, colocada em `data/nexus/`.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python scripts/rodar_final.py          # gera resultados/
streamlit run dashboard/app.py         # abre o painel
```

A ordem dos pacientes é fixada no código, então os resultados são idênticos entre execuções.

## Limitações

- A Nexus reúne ~7% das internações por IC do SUS e é enriquecida para quem usa cuidado especializado: sem inferência para todo o SUS.
- Atenção primária e consultas em BPA consolidado não aparecem nos registros.
- Óbitos fora do hospital não estão na base.
- Sem fração de ejeção, classe funcional (NYHA) e com comorbidades sub-registradas: há confundimento não medido.
- Datas do SIA são mensais; nov–dez/2025 ainda parciais.

## Referências

1. Simões MV et al. Diretriz Brasileira de Insuficiência Cardíaca 2026. *Arq Bras Cardiol*. 2026;123:e20260830.
2. Mebazaa A et al. STRONG-HF. *Lancet*. 2022;400:1938–52.
3. Hernandez AF et al. Relationship between early physician follow-up and 30-day readmission among Medicare beneficiaries hospitalized for heart failure. *JAMA*. 2010;303(17):1716–22.
4. Oliveira JCB et al. Nexus. *Pharmacoepidemiol Drug Saf*. 2026;35(6):e70391.