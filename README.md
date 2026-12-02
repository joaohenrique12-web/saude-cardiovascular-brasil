# Saúde cardiovascular no Brasil, 2015–2024 (SIM + SIH/SUS)

Projeto para o **Study-a-thon RWE Brasil 2026**. Pipeline que baixa os dados públicos do DATASUS,
filtra as doenças cardiovasculares (CID-10 I00–I99), calcula taxas padronizadas por idade e
apresenta tudo num dashboard.

## Como reproduzir

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python scripts/baixar_dados.py            # SIM + SIH 2015–2024, 27 UFs (horas; retomável)
python scripts/complementar_2024.py       # AIH de 2024 cobradas em 2025
python scripts/consolidar.py              # bases únicas + relatório de qualidade
python scripts/baixar_populacao.py        # população municipal (IBGE/SIDRA)
python scripts/calcular_indicadores.py    # projeções IBGE + taxas padronizadas
python scripts/qualidade_sim.py           # % de óbitos com causa mal definida

streamlit run dashboard/app.py
```

Os dados (`data/`) não vão para o repositório: são grandes e reproduzíveis pelos scripts.

## Bases geradas (`data/final/`)

| Arquivo | Conteúdo |
|---|---|
| `sih_cv.parquet` | Internações SUS por doença cardiovascular, padronizadas |
| `sim_cv.parquet` | Óbitos por doença cardiovascular, padronizados |
| `indicadores.parquet` | UF / Região / Brasil × ano × sexo × grupo de CID: taxas brutas e padronizadas, letalidade, custo, permanência |
| `populacao_municipio.parquet` | População por município e ano (IBGE) |
| `pop_projecao_uf.parquet` | População por UF, sexo e faixa etária (Projeções IBGE Revisão 2024) |
| `qualidade_sim_uf_ano.parquet` | % de óbitos com causa mal definida (R00–R99) |

## Decisões de método

- **CV estrito:** I00–I99 exceto I80–I89 (doenças venosas, sujeitas a mutirões de cirurgia eletiva).
- **Taxas padronizadas por idade:** método direto, faixas de 5 anos (80+), população-padrão Brasil 2022.
- **Denominadores:** Projeções da População IBGE Revisão 2024 (já ajustadas ao Censo 2022).
- **Internações de 2024** completadas com AIH cobradas em jan–jun/2025.

## Fontes

- SIM e SIH/SUS — DATASUS/Ministério da Saúde, via [PySUS](https://github.com/AlertaDengue/PySUS)
- IBGE — Estimativas da População (SIDRA) e Projeções da População, Revisão 2024