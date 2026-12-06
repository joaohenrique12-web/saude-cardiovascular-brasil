"""
CardioRadar — roda TODAS as análises na coorte final e junta os resumos
======================================================================
Ordem:
  1. selecao_coorte.py        (tabela de sensibilidade: V0, V1, V1b, S1–S3)
  2. cardiopath.py            (lacuna, RR principal, tabelas do dashboard)
  3. cardiopath_sobrevida.py  (Kaplan-Meier, Cox, figura do pôster)
  4. analises_mentor.py       (1ª × 2ª internação, modelo de risco, perfis)
  5. analises_yvna.py         (cardiologista × outras, antes × depois, subgrupos)
  6. cardiologistas_uf.py     (oferta × lacuna por UF)
  7. analises_finais.py       (custo 6/12m, tempo até a consulta, teleconsulta)
  8. pareamento.py            (sensibilidade: escore de propensão, SMD antes/depois)

Tudo (menos o 1) usa a coorte V1 (padrão em cardiopath.py).
No fim gera resultados/RESUMO_FINAL.txt com tudo junto — é esse arquivo que você manda.

Uso:
    python scripts/rodar_final.py
Leva uns 20-40 minutos. Se um passo falhar, os outros continuam.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

PASTA = Path(__file__).resolve().parent
RES = PASTA.parent / "resultados"
PASSOS = [
    ("selecao_coorte.py", "selecao_resumo.txt"),
    ("cardiopath.py", "cardiopath_resumo.txt"),
    ("cardiopath_sobrevida.py", "sobrevida_resumo.txt"),
    ("analises_mentor.py", "mentor_resumo.txt"),
    ("analises_yvna.py", "yvna_resumo.txt"),
    ("cardiologistas_uf.py", "oferta_resumo.txt"),
    ("analises_finais.py", "final_resumo.txt"),
    ("pareamento.py", "pareamento_resumo.txt"),
]


def main() -> None:
    env = dict(os.environ, COORTE=os.environ.get("COORTE", "V1"), PYTHONUNBUFFERED="1")
    status = []
    inicio_total = time.time()
    for i, (script, _) in enumerate(PASSOS, 1):
        print(f"\n{'#' * 72}\n# [{i}/{len(PASSOS)}] {script}\n{'#' * 72}", flush=True)
        t0 = time.time()
        r = subprocess.run([sys.executable, str(PASTA / script)], env=env)
        minutos = (time.time() - t0) / 60
        status.append((script, "OK" if r.returncode == 0 else f"ERRO (código {r.returncode})", minutos))
        print(f"--> {script}: {status[-1][1]} em {minutos:.1f} min", flush=True)

    partes = [f"CardioRadar — RESUMO FINAL (coorte {env['COORTE']})",
              f"Gerado em {time.strftime('%d/%m/%Y %H:%M')}", "",
              "Status dos passos:"]
    partes += [f"  {s:<26} {st:<18} {m:5.1f} min" for s, st, m in status]
    for script, arquivo in PASSOS:
        caminho = RES / arquivo
        partes.append("\n\n" + "█" * 72 + f"\n█ {script} → {arquivo}\n" + "█" * 72)
        partes.append(caminho.read_text(encoding="utf-8") if caminho.exists() else "(arquivo não gerado)")
    (RES / "RESUMO_FINAL.txt").write_text("\n".join(partes), encoding="utf-8")
    print(f"\nTempo total: {(time.time() - inicio_total) / 60:.1f} min")
    for s, st, m in status:
        print(f"  {s:<26} {st}")
    print(f"\n✅ Manda este arquivo: {RES / 'RESUMO_FINAL.txt'}")


if __name__ == "__main__":
    main()