"""Etapa 3: monta o modelo estrela para o Power BI a partir dos microdados classificados.

Lê dados/processados/microdados/concedidos_AAAA_MM.parquet (saída de agregar.py) e grava em
dados/processados/powerbi/:

- fato_concessoes/concessoes_AAAA_MM.parquet: uma linha por concessão, só com chaves e números;
- dim_mes, dim_especie, dim_despacho, dim_uf, dim_municipio, dim_agencia, dim_cid, dim_idade,
  dim_perfil: tabelas pequenas com os nomes e as classificações, ligadas ao fato pelas chaves.

Os textos repetidos 26 milhões de vezes (município, agência, descrição da CID, grupo de benefício...)
passam a existir uma vez só, nas dimensões; o fato fica com números, que o Power BI comprime bem.
Toda chave tem uma linha "Não informado" na dimensão, para que nenhum filtro mostre "(Em branco)".

As chaves são estáveis entre execuções (códigos do próprio INSS ou combinações de listas fixas),
então meses novos não mudam as chaves dos meses antigos.

Uso:
    python pipeline/modelo_estrela.py            # refaz só os meses cujos microdados mudaram
    python pipeline/modelo_estrela.py --refazer  # refaz todos os meses
"""
from __future__ import annotations

import argparse
import itertools
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from referencias import (  # noqa: E402
    ESCOLARIDADE, ESCOLARIDADE_NAO_INFORMADA, FAIXAS_ETARIAS, MACRO_GRUPO, NOMES_UF, ORDEM_MACRO, REGIAO_POR_UF, UFS,
    capitulo_cid,
)

RAIZ = Path(__file__).resolve().parent.parent
PASTA_PROCESSADOS = RAIZ / "dados" / "processados"
PASTA_MICRODADOS = PASTA_PROCESSADOS / "microdados"
PASTA_PBI = PASTA_PROCESSADOS / "powerbi"
PASTA_FATO = PASTA_PBI / "fato_concessoes"
COMPRESSAO = "snappy"

NAO_INFORMADO = "Não informado"
UF_NAO_INFORMADA = "NI"
CID_NAO_SE_APLICA = "NA"  # benefício que não é por incapacidade (mesma regra do cubo e do painel)
CID_NAO_INFORMADO = "NI"

# --- Dimensão de perfil (junk dimension) ----------------------------------------------------------
# Atributos com poucos valores viram uma única chave. A chave é calculada pela posição de cada valor
# nas listas abaixo, então é a mesma em toda execução: só acrescente valores NO FIM de cada lista.
SEXOS = ["Feminino", "Masculino", "Não informado"]
CLIENTELAS = ["Urbana", "Rural", "Não informada"]
FILIACOES = ["Empregado", "Empregado doméstico", "Contribuinte individual", "Desempregado", "Segurado especial",
             "Facultativo", "Outros", "Não informado"]
RAMOS = {  # texto do INSS -> nome legível
    "COMERCIARIO": "Comerciário", "RURAL": "Rural", "IRRELEVANTE": "Irrelevante", "SERVIDOR PUBLICO": "Servidor público",
    "INDUSTRIARIO": "Industriário", "TRANSPORTES E CARGA": "Transportes e carga", "FERROVIARIO": "Ferroviário",
    "BANCARIO": "Bancário", "MARITIMO": "Marítimo",
}
RAMOS_LISTA = list(RAMOS.values()) + ["Outros", "Não informado"]
ESCOLARIDADES = list(range(1, 11))  # ordem 1-9 + 10 = não informado
ATRIBUTOS_PERFIL = [
    ("SEXO", SEXOS, "Não informado"),
    ("CLIENTELA", CLIENTELAS, "Não informada"),
    ("FILIACAO", FILIACOES, "Outros"),
    ("RAMO_ATIVIDADE", RAMOS_LISTA, "Outros"),
    ("GRAU_INSTRUCAO_ORDEM", ESCOLARIDADES, ESCOLARIDADE_NAO_INFORMADA[0]),
]

CATEGORIAS_DESPACHO = ["Concessão normal", "Análise documental (sem perícia presencial)", "Ação judicial",
                       "Recurso administrativo", "Revisão administrativa", "Art. 27, II do RPS",
                       "Concessão automática", "Outros", NAO_INFORMADO]
MESES_ABREV = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

PADRAO_MUNICIPIO = re.compile(r"^(\d{5})\s*-\s*(?:([A-Z]{2})-)?\s*(.*)$")
PADRAO_AGENCIA = re.compile(r"^(\d{5,8})\s*-\s*(.*)$")
PADRAO_CID_NA_DESCRICAO = re.compile(r"^[A-Z]\d{2}(\.\d+)?\s+")

COLUNAS_LIDAS = [
    "MES", "ESPECIE_COD", "DESPACHO_COD", "DESPACHO", "DESPACHO_DESCRICAO", "SEXO", "IDADE", "CLIENTELA", "FILIACAO",
    "UF", "UF_AGENCIA", "MUNICIPIO_RESIDENCIA", "AGENCIA", "CID_COD", "CID_DESCRICAO", "CID_CAPITULO",
    "VALOR_SALARIOS_MINIMOS", "DT_INICIO", "DT_DESPACHO", "DIAS_ATE_DESPACHO", "DURACAO_PREVISTA_DIAS",
    "RAMO_ATIVIDADE", "CNAE_COD", "GRAU_INSTRUCAO_ORDEM", "ANOS_CONTRIBUICAO",
]


# --- Funções auxiliares -------------------------------------------------------------------------

def posicoes(serie: pd.Series, valores: list, padrao) -> np.ndarray:
    """Posição de cada valor na lista fixa; valores fora da lista caem na posição de `padrao`."""
    codigos = pd.Categorical(serie, categories=valores).codes.astype("int32")
    return np.where(codigos < 0, valores.index(padrao), codigos)


def chave_perfil(colunas: dict[str, pd.Series]) -> np.ndarray:
    chave = np.zeros(len(next(iter(colunas.values()))), dtype="int32")
    for nome, valores, padrao in ATRIBUTOS_PERFIL:
        chave = chave * len(valores) + posicoes(colunas[nome], valores, padrao)
    return chave


def codigo_municipio(texto) -> int:
    m = PADRAO_MUNICIPIO.match(str(texto))
    return int(m.group(1)) if m else 0


def codigo_agencia(texto) -> int:
    m = PADRAO_AGENCIA.match(str(texto))
    return int(m.group(1)) if m else 0


def mapear(serie: pd.Series, funcao) -> pd.Series:
    valores = serie.astype("object")
    mapa = {v: funcao(v) for v in pd.unique(valores)}
    return valores.map(mapa)


def contar(df: pd.DataFrame, colunas: list[str]) -> pd.DataFrame:
    return df[colunas].astype("object").value_counts(dropna=False).reset_index(name="QTD")


def mais_recente(contagens: pd.DataFrame, chave: str, coluna: str) -> pd.Series:
    """Valor de `coluna` no mês mais recente de cada chave (entre empates no mês, o mais frequente)."""
    validos = contagens.dropna(subset=[coluna]).sort_values(["MES", "QTD"])
    return validos.groupby(chave)[coluna].last()


def mais_frequente(contagens: pd.DataFrame, chave: str, coluna: str) -> pd.Series:
    soma = contagens.dropna(subset=[coluna]).groupby([chave, coluna])["QTD"].sum().reset_index()
    return soma.sort_values("QTD").groupby(chave)[coluna].last()


def gravar(df: pd.DataFrame, destino: Path) -> None:
    parcial = destino.with_suffix(".parcial")
    df.to_parquet(parcial, index=False, compression=COMPRESSAO)
    parcial.replace(destino)


# --- Fato ---------------------------------------------------------------------------------------

def montar_fato(df: pd.DataFrame) -> pd.DataFrame:
    cid = df["CID_COD"].astype("object")
    cid = cid.where(cid.notna(), CID_NAO_INFORMADO)
    cid = cid.where(df["CID_CAPITULO"].astype("object") != "Não se aplica", CID_NAO_SE_APLICA)
    ramo = df["RAMO_ATIVIDADE"].astype("object").map(RAMOS)
    ramo = ramo.where(ramo.notna() | df["RAMO_ATIVIDADE"].notna(), NAO_INFORMADO).fillna("Outros")
    uf = df["UF"].astype("object")
    return pd.DataFrame({
        "MES": df["MES"],
        "ESPECIE_COD": df["ESPECIE_COD"].fillna(-1).astype("int16"),
        "DESPACHO_COD": df["DESPACHO_COD"].fillna(-1).astype("int16"),
        "PERFIL_ID": chave_perfil({
            "SEXO": df["SEXO"], "CLIENTELA": df["CLIENTELA"], "FILIACAO": df["FILIACAO"],
            "RAMO_ATIVIDADE": ramo, "GRAU_INSTRUCAO_ORDEM": df["GRAU_INSTRUCAO_ORDEM"],
        }).astype("int16"),
        "IDADE": df["IDADE"].fillna(-1).astype("int16"),
        "UF": uf.where(uf.isin(list(UFS)), UF_NAO_INFORMADA),
        "MUNICIPIO_COD": mapear(df["MUNICIPIO_RESIDENCIA"], codigo_municipio).astype("int32"),
        "AGENCIA_COD": mapear(df["AGENCIA"], codigo_agencia).astype("int32"),
        "CID_COD": cid,
        "VALOR_SALARIOS_MINIMOS": df["VALOR_SALARIOS_MINIMOS"].round(4),
        "DIAS_ATE_DESPACHO": df["DIAS_ATE_DESPACHO"],
        "DURACAO_PREVISTA_DIAS": df["DURACAO_PREVISTA_DIAS"],
        "ANOS_CONTRIBUICAO": df["ANOS_CONTRIBUICAO"].astype("Int16"),
        "CNAE_COD": df["CNAE_COD"],
        "DT_INICIO": df["DT_INICIO"],
        "DT_DESPACHO": df["DT_DESPACHO"],
    })


# --- Dimensões ----------------------------------------------------------------------------------

def dim_mes(meses: list) -> pd.DataFrame:
    datas = pd.to_datetime(pd.Series(sorted(set(meses))))
    return pd.DataFrame({
        "MES": datas.dt.date,
        "ANO": datas.dt.year.astype("int16"),
        "MES_NUM": datas.dt.month.astype("int8"),
        "MES_NOME": [f"{MESES_ABREV[d.month - 1]}/{d.year}" for d in datas],
        "MES_ABREV": [MESES_ABREV[d.month - 1] for d in datas],
        "ANO_MES": datas.dt.strftime("%Y-%m"),
        "TRIMESTRE": [f"{d.year} T{(d.month - 1) // 3 + 1}" for d in datas],
    })


def dim_especie(codigos_vistos: set[int]) -> pd.DataFrame:
    especies = pd.read_parquet(PASTA_PROCESSADOS / "especies.parquet")
    tabela = especies[["ESPECIE_COD", "ESPECIE_NOME", "GRUPO_BENEFICIO", "NATUREZA"]].copy()
    faltantes = sorted(codigos_vistos - set(tabela["ESPECIE_COD"]))
    if faltantes:
        tabela = pd.concat([tabela, pd.DataFrame({
            "ESPECIE_COD": faltantes, "ESPECIE_NOME": NAO_INFORMADO, "GRUPO_BENEFICIO": "Outros",
            "NATUREZA": "Não identificada"})], ignore_index=True)
    tabela["ESPECIE_NOME"] = tabela["ESPECIE_NOME"].astype("object").fillna(NAO_INFORMADO)
    tabela["ESPECIE"] = [f"{c:02d} - {n}" if c >= 0 else n for c, n in zip(tabela["ESPECIE_COD"], tabela["ESPECIE_NOME"])]
    tabela["MACRO_GRUPO"] = tabela["GRUPO_BENEFICIO"].map(MACRO_GRUPO).fillna("Outros benefícios")
    tabela["MACRO_GRUPO_ORDEM"] = tabela["MACRO_GRUPO"].map({g: i + 1 for i, g in enumerate(ORDEM_MACRO)}).astype("int8")
    tabela["ESPECIE_COD"] = tabela["ESPECIE_COD"].astype("int16")
    return tabela.sort_values("ESPECIE_COD").reset_index(drop=True)


def dim_despacho(contagens: pd.DataFrame) -> pd.DataFrame:
    contagens = contagens.assign(DESPACHO_COD=contagens["DESPACHO_COD"].fillna(-1).astype(int))
    descricao = mais_frequente(contagens, "DESPACHO_COD", "DESPACHO_DESCRICAO")
    categoria = mais_frequente(contagens, "DESPACHO_COD", "DESPACHO")
    codigos = sorted(set(contagens["DESPACHO_COD"]) | {-1})
    tabela = pd.DataFrame({"DESPACHO_COD": codigos})
    tabela["DESPACHO_DESCRICAO"] = tabela["DESPACHO_COD"].map(descricao).fillna(NAO_INFORMADO)
    tabela["DESPACHO_CATEGORIA"] = tabela["DESPACHO_COD"].map(categoria).fillna(NAO_INFORMADO)
    tabela.loc[tabela["DESPACHO_COD"] == -1, ["DESPACHO_DESCRICAO", "DESPACHO_CATEGORIA"]] = NAO_INFORMADO
    tabela["DESPACHO_CATEGORIA_ORDEM"] = tabela["DESPACHO_CATEGORIA"].map(
        {c: i + 1 for i, c in enumerate(CATEGORIAS_DESPACHO)}).fillna(len(CATEGORIAS_DESPACHO)).astype("int8")
    tabela["DESPACHO_COD"] = tabela["DESPACHO_COD"].astype("int16")
    return tabela


def dim_uf() -> pd.DataFrame:
    linhas = [(uf, NOMES_UF[uf], REGIAO_POR_UF[uf], int(codigo)) for uf, (_, codigo, _) in UFS.items()]
    linhas.append((UF_NAO_INFORMADA, "Não informada", "Não informada", 0))
    return pd.DataFrame(linhas, columns=["UF", "UF_NOME", "REGIAO", "UF_COD_IBGE"]).astype({"UF_COD_IBGE": "int8"})


def dim_municipio(contagens: pd.DataFrame) -> pd.DataFrame:
    partes = contagens["MUNICIPIO_RESIDENCIA"].astype("object").str.extract(PADRAO_MUNICIPIO)
    contagens = contagens.assign(
        MUNICIPIO_COD=pd.to_numeric(partes[0], errors="coerce").fillna(0).astype(int),
        UF_TEXTO=partes[1], NOME=partes[2].str.strip(),
    )
    # O layout antigo traz a UF no texto ('05161-CE-GRACA'); o novo só o código. O código do INSS começa com
    # um prefixo de UF próprio, aprendido com o layout antigo e aplicado aos municípios que só aparecem no novo.
    com_uf = contagens.dropna(subset=["UF_TEXTO"])
    prefixo_uf = (com_uf.assign(PREFIXO=com_uf["MUNICIPIO_COD"] // 1000)
                  .groupby(["PREFIXO", "UF_TEXTO"])["QTD"].sum().reset_index()
                  .sort_values("QTD").groupby("PREFIXO")["UF_TEXTO"].last())
    contagens = contagens[contagens["MUNICIPIO_COD"] > 0]
    nome = mais_recente(contagens, "MUNICIPIO_COD", "NOME")
    tabela = pd.DataFrame({"MUNICIPIO_COD": nome.index, "MUNICIPIO": nome.values})
    tabela["UF"] = (tabela["MUNICIPIO_COD"] // 1000).map(prefixo_uf).fillna(UF_NAO_INFORMADA)
    tabela["REGIAO"] = tabela["UF"].map(REGIAO_POR_UF).fillna("Não informada")
    # Texto que o visual de mapa do Power BI geocodifica sem confundir municípios homônimos.
    tabela["LOCAL_MAPA"] = tabela["MUNICIPIO"] + ", " + tabela["UF"] + ", Brasil"
    nao_informado = pd.DataFrame([{"MUNICIPIO_COD": 0, "MUNICIPIO": NAO_INFORMADO, "UF": UF_NAO_INFORMADA,
                                   "REGIAO": "Não informada", "LOCAL_MAPA": None}])
    tabela = pd.concat([nao_informado, tabela], ignore_index=True)
    tabela["MUNICIPIO_COD"] = tabela["MUNICIPIO_COD"].astype("int32")
    return tabela


def dim_agencia(contagens: pd.DataFrame) -> pd.DataFrame:
    partes = contagens["AGENCIA"].astype("object").str.extract(PADRAO_AGENCIA)
    contagens = contagens.assign(
        AGENCIA_COD=pd.to_numeric(partes[0], errors="coerce").fillna(0).astype(int), NOME=partes[1].str.strip(),
    )
    contagens = contagens[contagens["AGENCIA_COD"] > 0]
    nome = mais_recente(contagens, "AGENCIA_COD", "NOME")
    uf = mais_frequente(contagens, "AGENCIA_COD", "UF_AGENCIA")
    tabela = pd.DataFrame({"AGENCIA_COD": nome.index, "AGENCIA": nome.values})
    tabela["UF_AGENCIA"] = tabela["AGENCIA_COD"].map(uf).fillna(UF_NAO_INFORMADA)
    # Agências de demandas judiciais concentram as concessões por ação na Justiça.
    tabela["TIPO_AGENCIA"] = np.where(tabela["AGENCIA"].str.contains("JUDICIA", na=False), "Demandas judiciais",
                                      "Atendimento")
    nao_informado = pd.DataFrame([{"AGENCIA_COD": 0, "AGENCIA": NAO_INFORMADO, "UF_AGENCIA": UF_NAO_INFORMADA,
                                   "TIPO_AGENCIA": NAO_INFORMADO}])
    tabela = pd.concat([nao_informado, tabela], ignore_index=True)
    tabela["AGENCIA_COD"] = tabela["AGENCIA_COD"].astype("int32")
    return tabela


def dim_cid(contagens: pd.DataFrame) -> pd.DataFrame:
    contagens = contagens.dropna(subset=["CID_COD"])
    descricao = mais_recente(
        contagens.assign(CID_DESCRICAO=contagens["CID_DESCRICAO"].str.replace(PADRAO_CID_NA_DESCRICAO, "", regex=True)),
        "CID_COD", "CID_DESCRICAO")
    codigos = sorted(set(contagens["CID_COD"]))
    tabela = pd.DataFrame({"CID_COD": codigos})
    tabela["CID"] = [f"{c[:3]}.{c[3:]}" if len(c) > 3 else c for c in codigos]
    tabela["CID_DESCRICAO"] = tabela["CID_COD"].map(descricao).fillna(NAO_INFORMADO)
    tabela["CID_CATEGORIA"] = tabela["CID_COD"].str[:3]
    tabela["CID_CAPITULO"] = tabela["CID_COD"].map(capitulo_cid).fillna(NAO_INFORMADO)
    especiais = pd.DataFrame([
        {"CID_COD": CID_NAO_INFORMADO, "CID": NAO_INFORMADO, "CID_DESCRICAO": NAO_INFORMADO,
         "CID_CATEGORIA": NAO_INFORMADO, "CID_CAPITULO": NAO_INFORMADO},
        {"CID_COD": CID_NAO_SE_APLICA, "CID": "Não se aplica", "CID_DESCRICAO": "Não se aplica",
         "CID_CATEGORIA": "Não se aplica", "CID_CAPITULO": "Não se aplica"},
    ])
    return pd.concat([especiais, tabela], ignore_index=True)


def dim_idade() -> pd.DataFrame:
    idades = list(range(-1, 121))
    faixas, ordens = [], []
    for idade in idades:
        for ordem, (inicio, fim, nome) in enumerate(FAIXAS_ETARIAS, start=1):
            if inicio <= idade <= fim:
                faixas.append(nome), ordens.append(ordem)
                break
        else:
            faixas.append("Não informada"), ordens.append(len(FAIXAS_ETARIAS) + 1)
    return pd.DataFrame({"IDADE": idades, "FAIXA_ETARIA": faixas, "FAIXA_ETARIA_ORDEM": ordens}).astype(
        {"IDADE": "int16", "FAIXA_ETARIA_ORDEM": "int8"})


def dim_perfil() -> pd.DataFrame:
    combinacoes = pd.DataFrame(list(itertools.product(*[valores for _, valores, _ in ATRIBUTOS_PERFIL])),
                               columns=[nome for nome, _, _ in ATRIBUTOS_PERFIL])
    tabela = pd.DataFrame({"PERFIL_ID": chave_perfil(dict(combinacoes.items())).astype("int16")})
    tabela = pd.concat([tabela, combinacoes], axis=1)
    tabela["GRAU_INSTRUCAO"] = tabela["GRAU_INSTRUCAO_ORDEM"].map(
        {**ESCOLARIDADE, ESCOLARIDADE_NAO_INFORMADA[0]: ESCOLARIDADE_NAO_INFORMADA[1]})
    tabela["GRAU_INSTRUCAO_ORDEM"] = tabela["GRAU_INSTRUCAO_ORDEM"].astype("int8")
    assert tabela["PERFIL_ID"].is_unique and (tabela["PERFIL_ID"] == range(len(tabela))).all()
    return tabela[["PERFIL_ID", "SEXO", "CLIENTELA", "FILIACAO", "RAMO_ATIVIDADE", "GRAU_INSTRUCAO",
                   "GRAU_INSTRUCAO_ORDEM"]]


# --- Execução -----------------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refazer", action="store_true", help="refaz o fato de todos os meses")
    args = parser.parse_args()

    arquivos = sorted(PASTA_MICRODADOS.glob("concedidos_*.parquet"))
    if not arquivos:
        print("Nenhum microdado em dados/processados/microdados. Rode antes: python pipeline/agregar.py")
        return 1
    PASTA_FATO.mkdir(parents=True, exist_ok=True)

    meses, especies = [], set()
    cont_despacho, cont_municipio, cont_agencia, cont_cid = [], [], [], []
    linhas_total = 0
    for arquivo in arquivos:
        destino = PASTA_FATO / arquivo.name.replace("concedidos_", "concessoes_")
        refazer = args.refazer or not destino.exists() or destino.stat().st_mtime < arquivo.stat().st_mtime
        df = pd.read_parquet(arquivo, columns=COLUNAS_LIDAS if refazer else [
            "MES", "ESPECIE_COD", "DESPACHO_COD", "DESPACHO", "DESPACHO_DESCRICAO", "UF_AGENCIA",
            "MUNICIPIO_RESIDENCIA", "AGENCIA", "CID_COD", "CID_DESCRICAO"])
        mes = df["MES"].iloc[0]
        meses.append(mes)
        especies |= set(df["ESPECIE_COD"].fillna(-1).astype(int).unique())
        cont_despacho.append(contar(df, ["DESPACHO_COD", "DESPACHO", "DESPACHO_DESCRICAO"]))
        cont_municipio.append(contar(df, ["MUNICIPIO_RESIDENCIA"]).assign(MES=mes))
        cont_agencia.append(contar(df, ["AGENCIA", "UF_AGENCIA"]).assign(MES=mes))
        cont_cid.append(contar(df, ["CID_COD", "CID_DESCRICAO"]).assign(MES=mes))
        linhas_total += len(df)
        if refazer:
            gravar(montar_fato(df), destino)
            print(f"  {arquivo.stem[-7:]}: {len(df):>8,} linhas no fato", flush=True)

    # Remove fatos de meses que não existem mais nos microdados.
    nomes_validos = {a.name.replace("concedidos_", "concessoes_") for a in arquivos}
    for antigo in PASTA_FATO.glob("concessoes_*.parquet"):
        if antigo.name not in nomes_validos:
            antigo.unlink()

    dimensoes = {
        "dim_mes": dim_mes(meses),
        "dim_especie": dim_especie(especies),
        "dim_despacho": dim_despacho(pd.concat(cont_despacho, ignore_index=True)),
        "dim_uf": dim_uf(),
        "dim_municipio": dim_municipio(pd.concat(cont_municipio, ignore_index=True)),
        "dim_agencia": dim_agencia(pd.concat(cont_agencia, ignore_index=True)),
        "dim_cid": dim_cid(pd.concat(cont_cid, ignore_index=True)),
        "dim_idade": dim_idade(),
        "dim_perfil": dim_perfil(),
    }
    for nome, tabela in dimensoes.items():
        gravar(tabela, PASTA_PBI / f"{nome}.parquet")

    tamanho_fato = sum(f.stat().st_size for f in PASTA_FATO.glob("*.parquet")) / 1e6
    print(f"\nFato: {len(arquivos)} meses, {linhas_total:,} linhas, {tamanho_fato:.0f} MB em {PASTA_FATO.relative_to(RAIZ)}")
    for nome, tabela in dimensoes.items():
        print(f"  {nome}: {len(tabela):,} linhas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
