"""Baixa a população por UF e sexo do IBGE, usada como denominador das taxas.

Fontes (API de agregados do IBGE, servicodados.ibge.gov.br):
- tabela 6579: população residente estimada por UF (estimativas anuais já ajustadas ao Censo 2022);
- tabela 9514: Censo 2022, população por sexo e UF (usada só para repartir as estimativas por sexo).

Para anos sem estimativa publicada usa-se a do ano mais próximo (ex.: 2023 usa 2024),
porque a estimativa de 2024 já incorpora a correção do Censo e não é comparável com a contagem de 2022.

Saída: dados/processados/populacao_uf.parquet com ANO, UF, SEXO, POPULACAO.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from referencias import UF_POR_CODIGO_IBGE  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "dados" / "processados" / "populacao_uf.parquet"
API = "https://servicodados.ibge.gov.br/api/v3/agregados"


def consultar(caminho: str) -> list:
    with urllib.request.urlopen(f"{API}/{caminho}", timeout=60) as resp:
        return json.load(resp)


def estimativas_por_uf() -> pd.DataFrame:
    periodos = consultar("6579/periodos")
    anos = [p["id"] for p in periodos if int(p["id"]) >= 2022]
    dados = consultar(f"6579/periodos/{'|'.join(anos)}/variaveis/9324?localidades=N3[all]")
    linhas = []
    for serie in dados[0]["resultados"][0]["series"]:
        uf = UF_POR_CODIGO_IBGE[serie["localidade"]["id"]]
        for ano, valor in serie["serie"].items():
            if valor not in (None, "-", "..."):
                linhas.append({"ANO": int(ano), "UF": uf, "POPULACAO_UF": int(valor)})
    return pd.DataFrame(linhas)


def proporcao_sexo_censo() -> pd.DataFrame:
    dados = consultar("9514/periodos/2022/variaveis/93?localidades=N3[all]&classificacao=2[4,5]|287[100362]|286[113635]")
    linhas = []
    for resultado in dados[0]["resultados"]:
        sexo = {"Homens": "Masculino", "Mulheres": "Feminino"}[next(iter(resultado["classificacoes"][0]["categoria"].values()))]
        for serie in resultado["series"]:
            linhas.append({"UF": UF_POR_CODIGO_IBGE[serie["localidade"]["id"]], "SEXO": sexo, "POP": int(serie["serie"]["2022"])})
    censo = pd.DataFrame(linhas)
    censo["PROPORCAO"] = censo["POP"] / censo.groupby("UF")["POP"].transform("sum")
    return censo[["UF", "SEXO", "PROPORCAO"]]


def montar(anos_desejados: range) -> pd.DataFrame:
    estimativas = estimativas_por_uf()
    disponiveis = sorted(estimativas["ANO"].unique())
    partes = []
    for ano in anos_desejados:
        mais_proximo = min(disponiveis, key=lambda a: (abs(a - ano), -a))
        parte = estimativas[estimativas["ANO"] == mais_proximo].copy()
        parte["ANO"] = ano
        parte["ANO_REFERENCIA_IBGE"] = mais_proximo
        partes.append(parte)
    pop = pd.concat(partes).merge(proporcao_sexo_censo(), on="UF")
    pop["POPULACAO"] = (pop["POPULACAO_UF"] * pop["PROPORCAO"]).round().astype("int64")
    return pop[["ANO", "UF", "SEXO", "POPULACAO", "ANO_REFERENCIA_IBGE"]].sort_values(["ANO", "UF", "SEXO"])


def main() -> int:
    pop = montar(range(2023, 2028))
    DESTINO.parent.mkdir(parents=True, exist_ok=True)
    pop.to_parquet(DESTINO, index=False)
    resumo = pop.groupby(["ANO", "ANO_REFERENCIA_IBGE"])["POPULACAO"].sum()
    print("População total por ano (ano usado do IBGE):")
    print(resumo.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
