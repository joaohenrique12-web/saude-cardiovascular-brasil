"""
Calibração: baixa 1 mês do SIH (internações) do Ceará para medir
tamanho, tempo e proporção de internações cardiovasculares.
"""
import subprocess
import time
from pathlib import Path

import pysus
from parso.python.tokenize import group

UF = "CE"
ANO = 2023
MES = 1

inicio = time.time()
print(f"Baixando SIH {UF} {MES:02d}/{ANO}...")

try:
    df = pysus.ftp.sih(UF, ANO, MES, group="RD", as_dataframe=True)
except Exception as erro:
    print(f"Catálogo falhou ({erro.__class__.__name__}). Tentando FTP do DATASUS...")
    df = pysus.ftp.sih(UF, ANO, MES, group="RD", as_dataframe=True, source="origin")

tempo = time.time() - inicio
cv = df[df["DIAG_PRINC"].astype(str).str.upper().str.startswith("I")]

print(f"\nInternações {UF} {MES:02d}/{ANO}: {len(df):,}")
print(f"Cardiovasculares (I00–I99): {len(cv):,} ({len(cv) / len(df):.1%})")
print(f"Colunas no arquivo: {len(df.columns)}")
print(f"Tempo de download: {tempo:.0f}s")

print("\nTop 5 diagnósticos cardiovasculares:")
print(cv["DIAG_PRINC"].astype(str).str[:3].value_counts().head(5).to_string())

cache = Path.home() / "pysus"
tamanho = subprocess.run(["du", "-sh", str(cache)], capture_output=True, text=True).stdout
print(f"\nTamanho do cache PySUS: {tamanho.strip()}")