"""Etapa 3: exporta os dados do painel web (docs/) a partir das bases agregadas.

Gera docs/dados/painel.json com recortes pré-agregados, todos com mês, UF e grupo de
benefício, para que os filtros da página (período, UF, grupo) valham para todos os
gráficos. Os dados vão em formato colunar com as categorias codificadas como índices,
o que deixa o arquivo pequeno e o filtro no navegador rápido.

Também grava docs/dados/br_uf.json, a malha das UFs do IBGE usada no mapa.

Uso:
    python pipeline/exportar_web.py
"""
from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from referencias import FAIXAS_ETARIAS, UFS  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PASTA_PROCESSADOS = RAIZ / "dados" / "processados"
PASTA_WEB = RAIZ / "docs" / "dados"
URL_MALHA = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR"
    "?formato=application/vnd.geo+json&qualidade=minima&intrarregiao=UF"
)

# Os 12 grupos viram 6 grandes grupos nos gráficos de série (mais de 6 cores não se distinguem bem).
MACRO_GRUPO = {
    "Auxílio por incapacidade temporária": "Incapacidade temporária",
    "Aposentadoria por idade": "Aposentadorias",
    "Aposentadoria por tempo de contribuição": "Aposentadorias",
    "Aposentadoria especial": "Aposentadorias",
    "Aposentadoria por incapacidade permanente": "Aposentadorias",
    "Salário-maternidade": "Salário-maternidade",
    "BPC - Pessoa com deficiência": "BPC/LOAS",
    "BPC - Pessoa idosa": "BPC/LOAS",
    "Pensão por morte": "Pensão por morte",
}
ORDEM_MACRO = ["Incapacidade temporária", "Aposentadorias", "Salário-maternidade", "BPC/LOAS",
               "Pensão por morte", "Outros benefícios"]
ORDEM_DESPACHO = ["Concessão normal", "Análise documental (sem perícia presencial)", "Ação judicial",
                  "Art. 27, II do RPS", "Outros"]
ORDEM_FAIXA_DIAS = ["Até 30 dias", "31 a 45 dias", "46 a 90 dias", "91 a 180 dias", "181 dias a 1 ano",
                    "Mais de 1 ano"]
NOMES_UF = {
    "RO": "Rondônia", "AC": "Acre", "AM": "Amazonas", "RR": "Roraima", "PA": "Pará", "AP": "Amapá",
    "TO": "Tocantins", "MA": "Maranhão", "PI": "Piauí", "CE": "Ceará", "RN": "Rio Grande do Norte",
    "PB": "Paraíba", "PE": "Pernambuco", "AL": "Alagoas", "SE": "Sergipe", "BA": "Bahia",
    "MG": "Minas Gerais", "ES": "Espírito Santo", "RJ": "Rio de Janeiro", "SP": "São Paulo",
    "PR": "Paraná", "SC": "Santa Catarina", "RS": "Rio Grande do Sul", "MS": "Mato Grosso do Sul",
    "MT": "Mato Grosso", "GO": "Goiás", "DF": "Distrito Federal",
}


def ordem_por_total(df: pd.DataFrame, coluna: str, primeiros: list[str] | None = None,
                    ultimos: tuple[str, ...] = ("Outros", "Não informado", "Não informada")) -> list[str]:
    totais = df.groupby(coluna, observed=True)["QTD_CONCESSOES"].sum().sort_values(ascending=False)
    valores = [v for v in totais.index if v not in ultimos]
    if primeiros:
        valores = [v for v in primeiros if v in valores] + [v for v in valores if v not in primeiros]
    return valores + [v for v in ultimos if v in totais.index]


def cubo(df: pd.DataFrame, dims: list[str], medidas: dict[str, int], dominios: dict[str, list[str]]) -> dict:
    """Agrega e devolve colunas: dimensões como índices no domínio, medidas arredondadas."""
    ag = df.groupby(dims, observed=True)[list(medidas)].sum().reset_index()
    ag = ag[ag["QTD_CONCESSOES"] > 0]
    colunas = {}
    for d in dims:
        indice = {v: i for i, v in enumerate(dominios[d])}
        codigos = ag[d].astype("object").map(indice)
        if codigos.isna().any():
            faltando = sorted(set(ag.loc[codigos.isna(), d].astype(str)))
            raise ValueError(f"valores de {d} fora do domínio: {faltando}")
        colunas[d] = codigos.astype(int).tolist()
    for medida, casas in medidas.items():
        valores = ag[medida].round(casas)
        colunas[medida] = (valores.astype("int64") if casas == 0 else valores).tolist()
    return {"dims": dims, "medidas": list(medidas), "linhas": len(ag), "colunas": colunas}


def main() -> int:
    c = pd.read_parquet(PASTA_PROCESSADOS / "concessoes.parquet")
    tempo = pd.read_parquet(PASTA_PROCESSADOS / "tempo_despacho.parquet")
    pop = pd.read_parquet(PASTA_PROCESSADOS / "populacao_uf.parquet")

    c["MES"] = c["MES"].dt.strftime("%Y-%m")
    tempo["MES"] = tempo["MES"].dt.strftime("%Y-%m")
    for df in (c, tempo):
        df["DESPACHO"] = df["DESPACHO"].astype("object").where(df["DESPACHO"].isin(ORDEM_DESPACHO[:-1]), "Outros")

    ufs = sorted(UFS) + (["Não informada"] if (c["UF"] == "Não informada").any() else [])
    grupos = ordem_por_total(c, "GRUPO_BENEFICIO")
    dominios = {
        "MES": sorted(c["MES"].unique()),
        "UF": ufs,
        "GRUPO_BENEFICIO": grupos,
        "SEXO": ["Feminino", "Masculino"] + (["Não informado"] if (c["SEXO"] == "Não informado").any() else []),
        "FAIXA_ETARIA": [nome for _, _, nome in FAIXAS_ETARIAS] + ["Não informada"],
        "CLIENTELA": ordem_por_total(c, "CLIENTELA"),
        "FILIACAO": ordem_por_total(c, "FILIACAO"),
        "CID_CAPITULO": ordem_por_total(c[c["CID_CAPITULO"] != "Não se aplica"], "CID_CAPITULO"),
        "DESPACHO": ORDEM_DESPACHO,
        "FAIXA_DIAS": ORDEM_FAIXA_DIAS,
    }

    qtd = {"QTD_CONCESSOES": 0}
    base = ["MES", "UF", "GRUPO_BENEFICIO"]
    cubos = {
        "perfil": cubo(c, base + ["SEXO", "FAIXA_ETARIA"], qtd, dominios),
        "medidas": cubo(c, base, {"QTD_CONCESSOES": 0, "SOMA_SM": 1, "SOMA_DIAS_DESPACHO": 0,
                                  "QTD_COM_DIAS_DESPACHO": 0}, dominios),
        "clientela": cubo(c, base + ["CLIENTELA"], qtd, dominios),
        "filiacao": cubo(c, base + ["FILIACAO"], qtd, dominios),
        "cid": cubo(c[c["CID_CAPITULO"] != "Não se aplica"], base + ["SEXO", "CID_CAPITULO"], qtd, dominios),
        "despacho": cubo(c, base + ["DESPACHO"], {"QTD_CONCESSOES": 0, "SOMA_DIAS_DESPACHO": 0,
                                                  "QTD_COM_DIAS_DESPACHO": 0}, dominios),
        "tempo": cubo(tempo, base + ["FAIXA_DIAS"], qtd, dominios),
    }

    anos = sorted(pop["ANO"].unique().tolist())
    populacao = {
        str(ano): {uf: {sexo: int(v) for sexo, v in grupo.set_index("SEXO")["POPULACAO"].items()}
                   for uf, grupo in pop[pop["ANO"] == ano].groupby("UF")}
        for ano in anos
    }

    painel = {
        "gerado_em": datetime.now().strftime("%Y-%m-%d"),
        "fonte": {
            "concessoes": "INSS - Portal de Dados Abertos, conjunto 'Benefícios concedidos'",
            "populacao": "IBGE - estimativas da população por UF (tabela 6579) e Censo 2022 por sexo (tabela 9514)",
        },
        "dominios": dominios,
        "ufs": {uf: {"nome": NOMES_UF[uf], "regiao": UFS[uf][2]} for uf in sorted(UFS)},
        "macro_grupo": {g: MACRO_GRUPO.get(g, "Outros benefícios") for g in grupos},
        "ordem_macro": ORDEM_MACRO,
        "populacao": populacao,
        "cubos": cubos,
    }

    PASTA_WEB.mkdir(parents=True, exist_ok=True)
    destino = PASTA_WEB / "painel.json"
    destino.write_text(json.dumps(painel, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    malha = PASTA_WEB / "br_uf.json"
    if not malha.exists():
        with urllib.request.urlopen(URL_MALHA, timeout=60) as resp:
            geo = json.load(resp)
        por_codigo = {codigo: sigla for sigla, (_, codigo, _) in UFS.items()}
        for feature in geo["features"]:
            feature["properties"] = {"name": por_codigo[feature["properties"]["codarea"]]}
        malha.write_text(json.dumps(geo, separators=(",", ":")), encoding="utf-8")

    print(f"painel.json: {destino.stat().st_size / 1e6:.1f} MB")
    for nome, dados in cubos.items():
        print(f"  {nome:10} {dados['linhas']:>8,} linhas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
