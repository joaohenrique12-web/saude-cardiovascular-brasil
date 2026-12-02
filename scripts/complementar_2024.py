"""
Completa as internações de 2024 com as AIH cobradas com atraso em 2025.

Internações que acontecem no fim de um ano costumam ser processadas nos
meses seguintes. As de 2015–2023 já estão completas (vieram nos arquivos do
ano seguinte), mas as de 2024 que só foram cobradas em 2025 estão faltando.

Este script baixa o SIH/RD de jan–jun/2025 (ajustável), filtra CV (I00–I99)
e guarda SÓ as internações com data de internação em 2024.

Saída: data/processed/sih_complemento/sih_cv_<UF>_2025_atraso2024.parquet
       (o consolidar.py lê essa pasta automaticamente)

Uso:
    python scripts/complementar_2024.py
    python scripts/complementar_2024.py --meses 1 12      # varre 2025 inteiro
    python scripts/complementar_2024.py --ufs SP MG       # só algumas UFs
Depois:
    python scripts/consolidar.py
    python scripts/calcular_indicadores.py
"""
import argparse
import gc
import sys
import time
from pathlib import Path

import pandas as pd
import pysus

sys.path.insert(0, str(Path(__file__).resolve().parent))
from baixar_dados import COLS_SIH, SAIDA, UFS, buscar_caminhos, filtrar_cv_arquivos, log_erro  # noqa: E402

ANO_ALVO = 2024
ANO_ARQUIVOS = 2025
PASTA = SAIDA / "sih_complemento"


def main() -> None:
    p = argparse.ArgumentParser(description="Complementa internações de 2024 cobradas em 2025")
    p.add_argument("--meses", type=int, nargs=2, default=[1, 6], metavar=("INICIO", "FIM"))
    p.add_argument("--ufs", nargs="+", default=UFS)
    a = p.parse_args()
    meses = list(range(a.meses[0], a.meses[1] + 1))
    ufs = [u.upper() for u in a.ufs]
    PASTA.mkdir(parents=True, exist_ok=True)

    inicio = time.time()
    print(f"Complemento {ANO_ALVO}: arquivos SIH {ANO_ARQUIVOS}, meses {meses[0]}–{meses[-1]}, {len(ufs)} UFs")
    total_geral = 0
    for i, uf in enumerate(ufs, 1):
        destino = PASTA / f"sih_cv_{uf}_{ANO_ARQUIVOS}_atraso{ANO_ALVO}.parquet"
        if destino.exists():
            print(f"[{i}/{len(ufs)}] {uf}: já feito, pulando")
            continue
        t = time.time()
        partes, meses_ok = [], 0
        for mes in meses:
            caminhos = buscar_caminhos(pysus.ftp.sih, uf, ANO_ARQUIVOS, mes, group="RD")
            if caminhos is None:
                continue
            try:
                cv, _ = filtrar_cv_arquivos(caminhos, "DIAG_PRINC", COLS_SIH)
            except Exception as erro:  # noqa: BLE001
                log_erro(f"COMPL {uf} {ANO_ARQUIVOS}-{mes:02d}: {erro.__class__.__name__}: {erro}")
                continue
            meses_ok += 1
            atraso = cv[cv["DT_INTER"].astype(str).str.strip().str[:4] == str(ANO_ALVO)]
            if len(atraso):
                partes.append(atraso)
            del cv
            gc.collect()

        if meses_ok < len(meses):
            print(f"[{i}/{len(ufs)}] {uf}: só {meses_ok}/{len(meses)} meses — não salvo, rode de novo depois")
            continue
        df = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame(columns=COLS_SIH)
        df["UF_ARQUIVO"] = uf
        df["ANO_ARQUIVO"] = ANO_ARQUIVOS
        df.to_parquet(destino, index=False)
        total_geral += len(df)
        print(f"[{i}/{len(ufs)}] {uf}: +{len(df):,} internações CV de {ANO_ALVO} cobradas em "
              f"{ANO_ARQUIVOS} ({time.time() - t:.0f}s)")

    print(f"\n✅ +{total_geral:,} internações recuperadas em {(time.time() - inicio) / 60:.0f} min. "
          f"Agora rode: python scripts/consolidar.py && python scripts/calcular_indicadores.py")


if __name__ == "__main__":
    main()