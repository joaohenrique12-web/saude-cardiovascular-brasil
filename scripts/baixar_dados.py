"""
Download completo dos dados cardiovasculares do DATASUS (PySUS 2.x).

- SIM (óbitos): filtra CAUSABAS I00–I99
- SIH (internações, grupo RD = AIH aprovadas): filtra DIAG_PRINC I00–I99

Salva um parquet por UF/ano em data/processed/<base>/.
O SIH é lido em lotes (pyarrow), para não estourar a RAM em UFs grandes como SP.
É retomável: se cair ou você interromper (Ctrl+C), rode de novo que ele
pula o que já foi feito. Erros vão para data/processed/erros.log.

Uso:
    python scripts/baixar_dados.py                    # SIM + SIH, 2015–2024, todas as UFs
    python scripts/baixar_dados.py --base sim         # só SIM
    python scripts/baixar_dados.py --base sih --anos 2023 2024 --ufs CE PI
    python scripts/baixar_dados.py --limpar-cache     # apaga os brutos após processar
"""
import argparse
import gc
import shutil
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pysus

UFS = ["AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA",
       "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"]

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "data" / "processed"
LOG_ERROS = SAIDA / "erros.log"
CACHE = Path.home() / "pysus"

COLS_SIM = [
    "DTOBITO", "HORAOBITO", "DTNASC", "IDADE", "SEXO", "RACACOR", "ESTCIV", "ESC", "OCUP",
    "CODMUNRES", "CODMUNOCOR", "LOCOCOR", "CODESTAB", "ASSISTMED", "NECROPSIA",
    "CAUSABAS", "LINHAA", "LINHAB", "LINHAC", "LINHAD", "LINHAII", "ATESTADO", "CIRCOBITO",
]

COLS_SIH = [
    "UF_ZI", "ANO_CMPT", "MES_CMPT", "N_AIH", "IDENT", "ESPEC", "CAR_INT", "COMPLEX",
    "NASC", "IDADE", "COD_IDADE", "SEXO", "RACA_COR", "MUNIC_RES", "MUNIC_MOV", "CNES",
    "DT_INTER", "DT_SAIDA", "DIAS_PERM", "DIAG_PRINC", "DIAG_SECUN", "PROC_REA",
    "PROC_SOLIC", "VAL_TOT", "VAL_UTI", "UTI_MES_TO", "MARCA_UTI", "MORTE", "COBRANCA",
    "NAT_JUR", "GESTAO",
]


def log_erro(msg: str) -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    with open(LOG_ERROS, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} | {msg}\n")


def buscar(funcao, *args, tentativas: int = 3, **kwargs) -> pd.DataFrame | None:
    """Chama o PySUS tentando o catálogo e, se falhar, o FTP do DATASUS."""
    ultimo = "retorno vazio"
    for tentativa in range(1, tentativas + 1):
        for fonte in ("catalog", "origin"):
            try:
                extra = {} if fonte == "catalog" else {"source": "origin"}
                df = funcao(*args, as_dataframe=True, **kwargs, **extra)
                if isinstance(df, pd.DataFrame):
                    return df
            except Exception as erro:  # noqa: BLE001
                ultimo = f"{erro.__class__.__name__}: {str(erro)[:150]}"
        time.sleep(5 * tentativa)
    log_erro(f"{funcao.__name__}{args} {kwargs} -> {ultimo}")
    return None


def resolver_caminho(caminho) -> str:
    """O PySUS às vezes devolve só o nome (ex.: 'RDTO2407.parquet') quando o
    arquivo já está no cache. Aqui achamos o caminho completo dentro de ~/pysus."""
    p = Path(caminho).expanduser()
    if p.exists():
        return str(p.resolve())
    candidatos = sorted(CACHE.rglob(p.name), key=lambda x: x.stat().st_mtime, reverse=True)
    if candidatos:
        return str(candidatos[0])
    raise FileNotFoundError(f"{p.name} não encontrado nem em {CACHE}")


def buscar_caminhos(funcao, *args, tentativas: int = 3, **kwargs) -> list[str] | None:
    """Igual ao buscar(), mas só baixa e devolve os caminhos dos .parquet.

    Não carrega nada na memória: quem lê é o filtrar_cv_arquivos(), em lotes.
    """
    ultimo = "retorno vazio"
    for tentativa in range(1, tentativas + 1):
        for fonte in ("catalog", "origin"):
            try:
                extra = {} if fonte == "catalog" else {"source": "origin"}
                caminhos = funcao(*args, **kwargs, **extra)
                if isinstance(caminhos, (str, Path)):
                    caminhos = [caminhos]
                if caminhos:
                    return [resolver_caminho(c) for c in caminhos]
            except Exception as erro:  # noqa: BLE001
                ultimo = f"{erro.__class__.__name__}: {str(erro)[:150]}"
        time.sleep(5 * tentativa)
    log_erro(f"{funcao.__name__}{args} {kwargs} -> {ultimo}")
    return None


def filtrar_cv_arquivos(caminhos: list[str], col_cid: str, colunas: list[str],
                        tamanho_lote: int = 200_000) -> tuple[pd.DataFrame, int]:
    """Lê os .parquet em lotes, só com as colunas úteis, e mantém só I00–I99.

    Devolve (dataframe_cv, total_de_linhas). O pico de memória fica em um lote,
    não no mês inteiro — é isso que evita o 'Out of memory' em SP, MG, RJ.
    """
    partes, total = [], 0
    for caminho in caminhos:
        # cada caminho pode ser um arquivo .parquet ou uma pasta com vários pedaços
        dataset = ds.dataset(caminho, format="parquet")
        manter = [c for c in colunas if c in dataset.schema.names]
        if col_cid not in dataset.schema.names:
            raise ValueError(f"coluna {col_cid} não encontrada em {caminho}")
        if col_cid not in manter:
            manter.append(col_cid)
        for lote in dataset.to_batches(columns=manter, batch_size=tamanho_lote):
            total += lote.num_rows
            # mesmo filtro do filtrar_cv(), só que num lote pequeno de cada vez
            cv = filtrar_cv(lote.to_pandas(), col_cid, colunas)
            if len(cv):
                partes.append(cv)
            del lote, cv
    if not partes:
        return pd.DataFrame(columns=[c for c in colunas]), total
    return pd.concat(partes, ignore_index=True), total


def filtrar_cv(df: pd.DataFrame, col_cid: str, colunas: list[str]) -> pd.DataFrame:
    """Mantém só CID-10 I00–I99 e as colunas úteis (as que existirem)."""
    cid = df[col_cid].astype(str).str.strip().str.upper()
    cv = df[cid.str.startswith("I")]
    manter = [c for c in colunas if c in cv.columns]
    return cv[manter].copy()


def limpar_cache(padrao: str) -> None:
    for item in CACHE.rglob(padrao):
        try:
            shutil.rmtree(item) if item.is_dir() else item.unlink()
        except OSError:
            pass


def baixar_sim(ufs: list[str], anos: list[int], limpar: bool) -> None:
    pasta = SAIDA / "sim"
    pasta.mkdir(parents=True, exist_ok=True)
    total = len(ufs) * len(anos)
    feito = 0
    for ano in anos:
        for uf in ufs:
            feito += 1
            destino = pasta / f"sim_cv_{uf}_{ano}.parquet"
            if destino.exists():
                continue
            t = time.time()
            df = buscar(pysus.ftp.sim, uf, ano)
            if df is None:
                print(f"[SIM {feito}/{total}] {uf} {ano}: ERRO (ver erros.log)")
                continue
            cv = filtrar_cv(df, "CAUSABAS", COLS_SIM)
            cv["UF_ARQUIVO"] = uf
            cv["ANO_ARQUIVO"] = ano
            cv.to_parquet(destino, index=False)
            print(f"[SIM {feito}/{total}] {uf} {ano}: {len(df):,} óbitos, "
                  f"{len(cv):,} CV ({time.time() - t:.0f}s)")
            if limpar:
                limpar_cache(f"DO{uf}{ano}*")


def baixar_sih(ufs: list[str], anos: list[int], limpar: bool) -> None:
    pasta = SAIDA / "sih"
    pasta.mkdir(parents=True, exist_ok=True)
    total = len(ufs) * len(anos)
    feito = 0
    for ano in anos:
        for uf in ufs:
            feito += 1
            destino = pasta / f"sih_cv_{uf}_{ano}.parquet"
            if destino.exists():
                continue
            t = time.time()
            partes, n_total, meses_ok = [], 0, 0
            for mes in range(1, 13):
                caminhos = buscar_caminhos(pysus.ftp.sih, uf, ano, mes, group="RD")
                if caminhos is None:
                    continue
                try:
                    cv_mes, n_mes = filtrar_cv_arquivos(caminhos, "DIAG_PRINC", COLS_SIH)
                except Exception as erro:  # noqa: BLE001
                    log_erro(f"SIH {uf} {ano}-{mes:02d}: falha ao ler {caminhos} -> {erro.__class__.__name__}: {erro}")
                    continue
                meses_ok += 1
                n_total += n_mes
                partes.append(cv_mes)
                gc.collect()
                if limpar:
                    limpar_cache(f"RD{uf}{str(ano)[2:]}{mes:02d}*")
            if not partes:
                print(f"[SIH {feito}/{total}] {uf} {ano}: ERRO (ver erros.log)")
                continue
            cv = pd.concat(partes, ignore_index=True)
            cv["UF_ARQUIVO"] = uf
            cv["ANO_ARQUIVO"] = ano
            # Só marca como concluído se os 12 meses vieram; senão salva como parcial
            if meses_ok < 12:
                destino = pasta / f"sih_cv_{uf}_{ano}_PARCIAL_{meses_ok}meses.parquet"
                log_erro(f"SIH {uf} {ano}: apenas {meses_ok}/12 meses baixados")
            cv.to_parquet(destino, index=False)
            print(f"[SIH {feito}/{total}] {uf} {ano}: {n_total:,} internações, "
                  f"{len(cv):,} CV, {meses_ok}/12 meses ({time.time() - t:.0f}s)")


def main() -> None:
    p = argparse.ArgumentParser(description="Baixa dados cardiovasculares do DATASUS")
    p.add_argument("--base", choices=["sim", "sih", "ambos"], default="ambos")
    p.add_argument("--anos", type=int, nargs="+", default=list(range(2015, 2025)))
    p.add_argument("--ufs", nargs="+", default=UFS)
    p.add_argument("--limpar-cache", action="store_true",
                   help="apaga os arquivos brutos do cache depois de processar")
    a = p.parse_args()
    ufs = [u.upper() for u in a.ufs]

    inicio = time.time()
    print(f"Início: {datetime.now():%d/%m %H:%M} | base={a.base} | "
          f"anos={a.anos[0]}–{a.anos[-1]} | {len(ufs)} UFs")

    if a.base in ("sim", "ambos"):
        baixar_sim(ufs, a.anos, a.limpar_cache)
    if a.base in ("sih", "ambos"):
        baixar_sih(ufs, a.anos, a.limpar_cache)

    horas = (time.time() - inicio) / 3600
    print(f"\n✅ Concluído em {horas:.1f}h. Arquivos em: {SAIDA}")
    if LOG_ERROS.exists():
        print(f"⚠️  Houve erros. Veja: {LOG_ERROS}")


if __name__ == "__main__":
    main()