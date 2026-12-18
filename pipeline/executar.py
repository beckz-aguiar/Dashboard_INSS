"""Roda o pipeline completo: download -> padronização -> população -> agregação -> modelo do Power BI
-> dados do painel web.

Cada etapa é incremental (pula o que já foi feito), então para atualizar o dashboard com
um mês novo basta rodar:

    python pipeline/executar.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PASTA = Path(__file__).resolve().parent
ETAPAS = ["baixar.py", "padronizar.py", "populacao.py", "agregar.py", "modelo_estrela.py", "exportar_web.py"]


def main() -> int:
    for etapa in ETAPAS:
        print(f"\n=== {etapa} ===", flush=True)
        resultado = subprocess.run([sys.executable, str(PASTA / etapa)])
        if resultado.returncode != 0:
            print(f"A etapa {etapa} falhou (código {resultado.returncode}); interrompendo.")
            return resultado.returncode
    print("\nPipeline concluído. Bases em dados/processados/ (Power BI em powerbi/) e painel em docs/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
