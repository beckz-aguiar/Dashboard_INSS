"""Baixa os arquivos mensais de "Benefícios concedidos" do portal de dados abertos do INSS.

Usa a API CKAN do portal para listar os recursos do conjunto de dados e salva cada mês em
dados/brutos/concedidos_AAAA_MM.xlsx. Arquivos já baixados são ignorados, então o script
pode ser rodado de novo a cada mês para buscar só as novidades.

Uso:
    python pipeline/baixar.py              # baixa todos os meses que faltam
    python pipeline/baixar.py --desde 2025-01
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

API = "https://dadosabertos.inss.gov.br/api/3/action/package_show?id={id}"
DATASET_ID = "3f29b7d8-0839-4e49-a4bb-1f1bcc4d814f"
RAIZ = Path(__file__).resolve().parent.parent
PASTA_BRUTOS = RAIZ / "dados" / "brutos"

MESES = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
    "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def competencia_do_nome(nome: str) -> str | None:
    """'Benefícios concedidos março 2024' -> '2024-03'."""
    nome = _sem_acento(nome).lower()
    m = re.search(r"(" + "|".join(MESES) + r")\s+(?:de\s+)?(\d{4})", nome)
    if not m:
        return None
    return f"{m.group(2)}-{MESES[m.group(1)]:02d}"


def listar_recursos() -> list[dict]:
    with urllib.request.urlopen(API.format(id=DATASET_ID), timeout=60) as resp:
        pacote = json.load(resp)["result"]
    recursos = []
    for r in pacote["resources"]:
        comp = competencia_do_nome(r.get("name", ""))
        if comp is None:
            print(f"  aviso: não identifiquei o mês do recurso '{r.get('name')}', ignorando")
            continue
        recursos.append({"competencia": comp, "url": r["url"]})
    return sorted(recursos, key=lambda r: r["competencia"])


def baixar(url: str, destino: Path, tentativas: int = 3) -> None:
    temporario = destino.with_suffix(".parcial")
    for tentativa in range(1, tentativas + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, open(temporario, "wb") as f:
                while bloco := resp.read(1 << 20):
                    f.write(bloco)
            temporario.replace(destino)
            return
        except Exception as erro:  # noqa: BLE001 - qualquer falha de rede leva a nova tentativa
            print(f"    falha na tentativa {tentativa}: {erro}")
            time.sleep(5 * tentativa)
    temporario.unlink(missing_ok=True)
    raise RuntimeError(f"não consegui baixar {url}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--desde", help="primeira competência a baixar (AAAA-MM)")
    args = parser.parse_args()

    PASTA_BRUTOS.mkdir(parents=True, exist_ok=True)
    recursos = listar_recursos()
    if args.desde:
        recursos = [r for r in recursos if r["competencia"] >= args.desde]
    print(f"{len(recursos)} meses disponíveis: {recursos[0]['competencia']} a {recursos[-1]['competencia']}")

    falhas = []
    for r in recursos:
        destino = PASTA_BRUTOS / f"concedidos_{r['competencia'].replace('-', '_')}.xlsx"
        if destino.exists():
            continue
        print(f"  baixando {r['competencia']} ...", flush=True)
        try:
            baixar(r["url"], destino)
            print(f"    ok ({destino.stat().st_size / 1e6:.0f} MB)")
        except RuntimeError as erro:
            print(f"    {erro}")
            falhas.append(r["competencia"])

    if falhas:
        print(f"Falharam: {', '.join(falhas)}")
        return 1
    print("Download concluído.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
