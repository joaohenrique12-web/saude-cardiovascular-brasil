"""
Checagem antes de publicar no GitHub / Streamlit Cloud.

Rodar da raiz do projeto:
    python scripts/checar_publicacao.py

Verifica:
  1. se data/, dados/, .venv e arquivos .duckdb estão IGNORADOS pelo git;
  2. o que o git vai subir (arquivos novos/modificados), com tamanho e alertas;
  3. células pequenas (1 a 9 pessoas) nas tabelas de resultados/, inclusive por
     subtração (ex.: pessoas=206 e sem_cardio=205 revela 1 pessoa);
  4. se o requirements.txt tem o que o Streamlit Cloud precisa.
Não altera nada: só imprime o relatório.
"""
import re
import subprocess
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
RES = RAIZ / "resultados"
MIN = 10

# colunas que NÃO são contagem de pessoas (anos, decis, sementes, códigos...)
NAO_CONTAGEM = re.compile(r"^(ano|mes|decil|perfil|semente|competencia|codigo|ordem|razao|faixa|uf|"
                          r"janela.*|dias.*|mediana.*|idade.*|custo.*|rr|hr|p|auc.*|brier|smd.*|"
                          r"ic95.*|estimativa|valor|importancia.*|coef.*|silhueta|.*_media|.*_100mil|"
                          r"cardiologistas_sus|fte_.*|populacao|aih_sih|dist_.*|selecionada.*|reinternacoes_ic|internacoes_6m|ufs)$")


def git(*args) -> str:
    r = subprocess.run(["git", *args], cwd=RAIZ, capture_output=True, text=True)
    return r.stdout.rstrip()


def titulo(t):
    print("\n" + "=" * 70 + f"\n{t}\n" + "=" * 70)


# ---------------------------------------------------------------------------
titulo("1. Pastas e arquivos que NÃO podem subir")
alvos = ["data", "dados", ".venv"] + [str(p.relative_to(RAIZ)) for p in RAIZ.rglob("*.duckdb")
                                       if ".venv" not in p.parts]
for a in alvos:
    if not (RAIZ / a).exists():
        print(f"  (não existe)  {a}")
        continue
    ignorado = git("check-ignore", a) != ""
    rastreado = git("ls-files", a) != ""
    if rastreado:
        print(f"  ❌ {a}: JÁ ESTÁ NO GIT (foi commitado antes) — precisa remover do histórico")
    elif ignorado:
        print(f"  ✅ {a}: ignorado")
    else:
        print(f"  ❌ {a}: NÃO está no .gitignore — vai subir!")

# ---------------------------------------------------------------------------
titulo("2. O que o git vai subir (novos e modificados)")
linhas = [l for l in git("status", "--porcelain", "-uall").splitlines() if l.strip()]
suspeitos = {".duckdb", ".parquet", ".dbc", ".dbf", ".zip", ".db", ".pkl", ".env"}
total = 0
for l in linhas:
    caminho = l[3:].strip().strip('"')
    p = RAIZ / caminho
    tam = p.stat().st_size / 1e6 if p.exists() and p.is_file() else 0
    total += tam
    alerta = ""
    if p.suffix.lower() in suspeitos:
        alerta = "  ❌ tipo de arquivo de dados"
    elif tam > 50:
        alerta = "  ❌ maior que 50 MB"
    elif caminho.startswith(("data/", "dados/")):
        alerta = "  ❌ dentro de pasta de dados"
    elif p.suffix == ".txt" and not caminho.startswith("resultados/") and caminho != "requirements.txt":
        alerta = "  ⚠️  conferir se não tem linhas de pacientes"
    print(f"  {l[:2]} {caminho}  ({tam:.2f} MB){alerta}")
print(f"\n  {len(linhas)} arquivos, {total:.1f} MB no total")

# ---------------------------------------------------------------------------
titulo("3. Células pequenas (1 a 9) nas tabelas de resultados/")


def contagens(df):
    cols = []
    for c in df.columns:
        if NAO_CONTAGEM.match(c.lower()) or c.lower().startswith(("pct", "prot_")):
            continue
        s = pd.to_numeric(df[c], errors="coerce")
        if s.notna().sum() and (s.dropna() % 1 == 0).all() and (s.dropna() >= 0).all():
            cols.append(c)
    return cols


problemas = 0
for arq in sorted(RES.glob("*.csv")):
    df = pd.read_csv(arq)
    achados = []
    cols = contagens(df)
    for c in cols:
        s = pd.to_numeric(df[c], errors="coerce")
        n = int(s.between(1, MIN - 1).sum())
        if n:
            achados.append(f"{c}: {n} célula(s) entre 1 e 9")
    if "pessoas" in df.columns:
        tot = pd.to_numeric(df["pessoas"], errors="coerce")
        for c in cols:
            if c == "pessoas":
                continue
            s = pd.to_numeric(df[c], errors="coerce")
            if (s <= tot).all():
                n = int((tot - s).between(1, MIN - 1).sum())
                if n:
                    achados.append(f"pessoas − {c}: {n} grupo(s) com 1 a 9 por subtração")
        for c in [c for c in df.columns if c.lower().startswith("pct")]:
            s = pd.to_numeric(df[c], errors="coerce")
            if f"prot_{c}" in df:  # já trocado pelo limite pelo preparar_publicacao.py
                s = s.where(~df[f"prot_{c}"].astype(bool))
            k = (s * tot / 100).round()
            n1, n2 = int(k.between(1, MIN - 1).sum()), int((tot - k).between(1, MIN - 1).sum())
            if n1 or n2:
                achados.append(f"{c}: revela {n1 + n2} grupo(s) com 1 a 9 pessoas")
    if achados:
        problemas += 1
        print(f"\n  ⚠️  {arq.name}")
        for a in achados:
            print(f"      - {a}")
print(f"\n  {problemas} arquivo(s) com possíveis células pequenas"
      if problemas else "\n  ✅ nenhuma célula pequena encontrada")

# ---------------------------------------------------------------------------
titulo("4. requirements.txt (Streamlit Cloud)")
req = (RAIZ / "requirements.txt").read_text(encoding="utf-8").lower() if (RAIZ / "requirements.txt").exists() else ""
for pacote in ["streamlit", "plotly", "pandas", "numpy", "scipy"]:
    ok = re.search(r"^" + pacote + r"\b", req, re.M)
    print(("  ✅ " if ok else "  ❌ falta ") + pacote)
print("\nFim. Me mande este relatório inteiro.")