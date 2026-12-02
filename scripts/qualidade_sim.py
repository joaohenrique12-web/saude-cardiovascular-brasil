"""
Qualidade da causa de óbito no SIM: % de óbitos com causa mal definida
(CID-10 R00–R99) por UF e ano, sobre TODOS os óbitos (não só os CV).

Por que importa: onde muitas mortes ficam como "causa mal definida", parte
dos óbitos cardiovasculares não aparece como I00–I99 -> a taxa CV fica
subestimada. Serve para a seção de limitações e para responder a banca.

Lê só a coluna CAUSABAS dos arquivos brutos do SIM (que já estão no cache do
PySUS em ~/pysus; o que não estiver é baixado de novo).

Saída: data/final/qualidade_sim_uf_ano.parquet (e .csv)

Uso:
    python scripts/qualidade_sim.py
"""
import sys
import time
from pathlib import Path

import pandas as pd
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pysus

sys.path.insert(0, str(Path(__file__).resolve().parent))
from baixar_dados import UFS, buscar_caminhos  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
FINAL = RAIZ / "data" / "final"
ANOS = list(range(2015, 2025))
REGIAO = {
    "RO": "Norte", "AC": "Norte", "AM": "Norte", "RR": "Norte", "PA": "Norte", "AP": "Norte", "TO": "Norte",
    "MA": "Nordeste", "PI": "Nordeste", "CE": "Nordeste", "RN": "Nordeste", "PB": "Nordeste",
    "PE": "Nordeste", "AL": "Nordeste", "SE": "Nordeste", "BA": "Nordeste",
    "MG": "Sudeste", "ES": "Sudeste", "RJ": "Sudeste", "SP": "Sudeste",
    "PR": "Sul", "SC": "Sul", "RS": "Sul",
    "MS": "Centro-Oeste", "MT": "Centro-Oeste", "GO": "Centro-Oeste", "DF": "Centro-Oeste",
}


def contar(caminhos: list[str]) -> tuple[int, int, int]:
    """(total de óbitos, mal definidos R00–R99, cardiovasculares I00–I99)."""
    total = mal = cv = 0
    for caminho in caminhos:
        dataset = ds.dataset(caminho, format="parquet")
        for lote in dataset.to_batches(columns=["CAUSABAS"], batch_size=500_000):
            cid = pc.utf8_upper(pc.utf8_trim_whitespace(pc.cast(lote.column("CAUSABAS"), "string")))
            letra = pc.utf8_slice_codeunits(cid, 0, 1)
            total += lote.num_rows
            mal += pc.sum(pc.equal(letra, "R")).as_py() or 0
            cv += pc.sum(pc.equal(letra, "I")).as_py() or 0
    return total, mal, cv


def main() -> None:
    linhas = []
    inicio = time.time()
    n = len(UFS) * len(ANOS)
    k = 0
    for ano in ANOS:
        for uf in UFS:
            k += 1
            caminhos = buscar_caminhos(pysus.ftp.sim, uf, ano)
            if not caminhos:
                print(f"[{k}/{n}] {uf} {ano}: ERRO (ver erros.log)")
                continue
            total, mal, cv = contar(caminhos)
            linhas.append({"uf": uf, "regiao": REGIAO[uf], "ano": ano, "obitos_total": total,
                           "obitos_mal_definidos": mal, "obitos_cv": cv})
            print(f"[{k}/{n}] {uf} {ano}: {total:,} óbitos | mal definidos {100 * mal / max(total, 1):.1f}%")

    df = pd.DataFrame(linhas)
    df["pct_mal_definidos"] = (100 * df.obitos_mal_definidos / df.obitos_total).round(2)
    df["pct_cv"] = (100 * df.obitos_cv / df.obitos_total).round(2)
    FINAL.mkdir(parents=True, exist_ok=True)
    df.to_parquet(FINAL / "qualidade_sim_uf_ano.parquet", index=False)
    df.to_csv(FINAL / "qualidade_sim_uf_ano.csv", index=False, encoding="utf-8-sig")

    reg = df.groupby(["regiao", "ano"], as_index=False)[["obitos_total", "obitos_mal_definidos"]].sum()
    reg["pct"] = 100 * reg.obitos_mal_definidos / reg.obitos_total
    tabela = reg.pivot(index="regiao", columns="ano", values="pct")
    print("\n% de óbitos com causa mal definida (R00–R99) por região:")
    print(tabela[[ANOS[0], 2020, ANOS[-1]]].round(1).sort_values(ANOS[-1], ascending=False).to_string())

    ult = df[df.ano == ANOS[-1]].sort_values("pct_mal_definidos", ascending=False)
    print(f"\nUFs com mais causa mal definida em {ANOS[-1]}: " +
          ", ".join(f"{r.uf} {r.pct_mal_definidos:.1f}%" for _, r in ult.head(5).iterrows()))
    print(f"UFs com menos: " + ", ".join(f"{r.uf} {r.pct_mal_definidos:.1f}%" for _, r in ult.tail(5).iterrows()))
    print(f"\n✅ {FINAL / 'qualidade_sim_uf_ano.parquet'} ({(time.time() - inicio) / 60:.0f} min)")


if __name__ == "__main__":
    main()