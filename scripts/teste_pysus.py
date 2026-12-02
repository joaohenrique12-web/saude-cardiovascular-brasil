"""
Teste do ambiente (PySUS 2.x): baixa o SIM (óbitos) do Ceará em 2022
e conta os óbitos por doenças do aparelho circulatório (CID-10 I00–I99).
"""
from pathlib import Path

import pandas as pd
import pysus

UF = "CE"
ANO = 2022
PROCESSED = Path(__file__).resolve().parent.parent / "data" / "processed"
PROCESSED.mkdir(parents=True, exist_ok=True)


def baixar_sim(uf: str, ano: int) -> pd.DataFrame:
    """Tenta o espelho rápido (catalog); se falhar, vai direto no FTP do DATASUS."""
    try:
        return pysus.ftp.sim(uf, ano, as_dataframe=True)
    except Exception as erro:
        print(f"Catálogo falhou ({erro.__class__.__name__}). Tentando FTP do DATASUS...")
        return pysus.ftp.sim(uf, ano, as_dataframe=True, source="origin")


def main() -> None:
    print(f"PySUS versão: {pysus.__version__ if hasattr(pysus, '__version__') else '?'}")
    print(f"Baixando SIM {UF} {ANO}... (pode levar 1–2 minutos)")

    df = baixar_sim(UF, ANO)
    print(f"Total de óbitos no arquivo: {len(df):,}")
    print(f"Colunas: {list(df.columns)[:15]} ...")

    cv = df[df["CAUSABAS"].astype(str).str.upper().str.startswith("I")]
    print(f"Óbitos cardiovasculares (I00–I99): {len(cv):,} "
          f"({len(cv) / len(df):.1%} do total)")

    print("\nTop 10 causas básicas cardiovasculares (CID 3 dígitos):")
    print(cv["CAUSABAS"].astype(str).str[:3].value_counts().head(10).to_string())

    destino = PROCESSED / f"sim_cv_{UF}_{ANO}.parquet"
    cv.to_parquet(destino, index=False)
    print(f"\nSalvo em: {destino}")
    print("✅ Ambiente funcionando!")


if __name__ == "__main__":
    main()