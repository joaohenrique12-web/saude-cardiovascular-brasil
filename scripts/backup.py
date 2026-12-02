"""
Backup do projeto para fora do WSL (pasta Documentos do Windows).

Cria: C:\\Users\\<você>\\Documents\\backup_study-a-thon\\study-a-thon-cardio_<data-hora>.zip
com: scripts/, dashboard/, data/final/ (+ data/processed/ com --completo)

Uso:
    python scripts/backup.py              # código + bases finais (~300 MB)
    python scripts/backup.py --completo   # inclui os 540 parquets intermediários
    python scripts/backup.py --destino /mnt/d/backups   # outro lugar (ex.: disco D:)
"""
import argparse
import subprocess
import time
import zipfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PASTAS = ["scripts", "dashboard", "data/final"]
IGNORAR = {".duckdb_tmp", "__pycache__", ".ipynb_checkpoints"}
COMPACTAR = {".py", ".csv", ".md", ".txt", ".json", ".geojson", ".ipynb", ".log"}


def pasta_documentos_windows() -> Path:
    """Acha C:\\Users\\<usuário>\\Documents a partir do WSL."""
    try:
        usuario = subprocess.run(["cmd.exe", "/c", "echo %USERNAME%"], capture_output=True,
                                 text=True, timeout=15, cwd="/mnt/c").stdout.strip()
        docs = Path("/mnt/c/Users") / usuario / "Documents"
        if usuario and docs.exists():
            return docs
    except Exception:  # noqa: BLE001
        pass
    candidatos = [p / "Documents" for p in Path("/mnt/c/Users").glob("*")
                  if p.name not in {"Public", "Default", "Default User", "All Users"} and (p / "Documents").exists()]
    if len(candidatos) == 1:
        return candidatos[0]
    raise SystemExit("Não consegui achar sua pasta Documentos do Windows. "
                     "Rode de novo com --destino /mnt/c/Users/SEU_USUARIO/Documents")


def main() -> None:
    p = argparse.ArgumentParser(description="Backup do projeto para o Windows")
    p.add_argument("--destino", type=Path, help="pasta de destino (padrão: Documentos do Windows)")
    p.add_argument("--completo", action="store_true", help="inclui data/processed (parquets por UF/ano)")
    a = p.parse_args()

    pastas = PASTAS + (["data/processed"] if a.completo else [])
    destino = (a.destino or pasta_documentos_windows()) / "backup_study-a-thon"
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / f"study-a-thon-cardio_{datetime.now():%Y-%m-%d_%Hh%M}.zip"

    t = time.time()
    n, total = 0, 0
    with zipfile.ZipFile(arquivo, "w") as zf:
        for pasta in pastas:
            base = RAIZ / pasta
            if not base.exists():
                print(f"  (pulando {pasta}: não existe)")
                continue
            for f in sorted(base.rglob("*")):
                if f.is_dir() or any(parte in IGNORAR for parte in f.parts):
                    continue
                # parquet já é comprimido: guardar direto é bem mais rápido
                modo = zipfile.ZIP_DEFLATED if f.suffix.lower() in COMPACTAR else zipfile.ZIP_STORED
                zf.write(f, f.relative_to(RAIZ), compress_type=modo)
                n += 1
                total += f.stat().st_size
            print(f"  ✓ {pasta}")

    # confere se o zip abre e está íntegro
    with zipfile.ZipFile(arquivo) as zf:
        ruim = zf.testzip()
    if ruim:
        raise SystemExit(f"❌ Arquivo corrompido no zip: {ruim}")

    caminho_win = str(arquivo).replace("/mnt/c/", "C:\\").replace("/", "\\")
    print(f"\n✅ Backup ok: {n} arquivos, {total / 1e6:.0f} MB em {time.time() - t:.0f}s")
    print(f"   {caminho_win}")


if __name__ == "__main__":
    main()