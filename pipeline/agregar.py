"""Etapa 2: classifica os microdados padronizados e gera as bases agregadas do dashboard.

Lê dados/intermediarios/concedidos_*.parquet (saída de padronizar.py) e grava em dados/processados/:
- concessoes.parquet: contagem de concessões por mês, UF de residência, sexo, grupo de benefício,
  natureza, clientela, faixa etária, capítulo da CID, tipo de despacho e forma de filiação,
  com somas para calcular médias (valor em salários mínimos, dias até o despacho, duração prevista);
- tempo_despacho.parquet: distribuição dos dias entre o início do benefício (DIB) e o despacho (DDB);
- especies.parquet: tabela de espécies (código, nome mais recente, grupo, natureza);
- qualidade.parquet: indicadores de qualidade por mês (linhas sem UF, sem idade, etc.);
- microdados/concedidos_AAAA_MM.parquet: uma linha por concessão, já com as classificações acima,
  base de partida do modelo estrela do Power BI (modelo_estrela.py); fica fora do Git por causa do tamanho.

Uso:
    python pipeline/agregar.py                   # bases agregadas + microdados
    python pipeline/agregar.py --sem-microdados  # só as bases agregadas (mais rápido)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from referencias import (  # noqa: E402
    ESCOLARIDADE, ESCOLARIDADE_NAO_INFORMADA, FAIXAS_ETARIAS, GRUPOS_POR_INCAPACIDADE, ordem_escolaridade, REGIAO_POR_UF, UF_POR_NOME, capitulo_cid, grupo_especie,
    natureza_especie,
)

RAIZ = Path(__file__).resolve().parent.parent
PASTA_INTERMEDIARIOS = RAIZ / "dados" / "intermediarios"
PASTA_PROCESSADOS = RAIZ / "dados" / "processados"
PASTA_MICRODADOS = PASTA_PROCESSADOS / "microdados"
# snappy é a compressão aceita por todos os leitores de Parquet, inclusive o Power BI.
COMPRESSAO = "snappy"

DIMENSOES = [
    "MES", "UF", "REGIAO", "SEXO", "GRUPO_BENEFICIO", "NATUREZA", "CLIENTELA", "FAIXA_ETARIA",
    "CID_CAPITULO", "DESPACHO", "FILIACAO",
]
FAIXAS_DIAS = [(-10**6, 30, "Até 30 dias"), (31, 45, "31 a 45 dias"), (46, 90, "46 a 90 dias"),
               (91, 180, "91 a 180 dias"), (181, 365, "181 dias a 1 ano"), (366, 10**6, "Mais de 1 ano")]

COLUNAS_LIDAS = [
    "competencia", "especie_cod", "especie_nome", "cid_cod", "despacho_cod", "despacho_nome", "dt_nascimento", "sexo",
    "clientela", "municipio_resid", "uf_aps", "forma_filiacao", "qt_sm_rmi", "dt_cessacao",
    "dt_despacho", "dt_inicio", "cid_nome", "aps_nome", "ramo_atividade", "cnae_cod", "grau_instrucao",
    "anos_contribuicao",
]


# --- Classificações de texto -------------------------------------------------------------------

def mapear(serie: pd.Series, funcao) -> pd.Series:
    """Aplica `funcao` uma vez por valor distinto (as colunas são categóricas, com poucos valores)."""
    valores = serie.astype("object")
    mapa = {v: funcao(v) for v in pd.unique(valores)}
    return valores.map(mapa)


def classificar_sexo(valor) -> str:
    return {"FEMININO": "Feminino", "MASCULINO": "Masculino"}.get(valor, "Não informado")


def classificar_clientela(valor) -> str:
    if isinstance(valor, str) and valor.startswith("URBAN"):
        return "Urbana"
    if valor == "RURAL":
        return "Rural"
    return "Não informada"


def classificar_despacho(valor) -> str:
    texto = valor if isinstance(valor, str) else ""
    if "JUDICIAL" in texto:
        return "Ação judicial"
    if "RECURS" in texto or "JUNTA" in texto or "CRPS" in texto:
        return "Recurso administrativo"
    if "DOCUMENTA" in texto:
        return "Análise documental (sem perícia presencial)"
    if "REVISAO ADMINISTRATIVA" in texto:
        return "Revisão administrativa"
    if "ARTIGO 27 INCISO II" in texto or "ART. 27, II" in texto:
        return "Art. 27, II do RPS"
    if "AUTOMATIC" in texto:
        return "Concessão automática"
    if texto in ("CONCESSAO NORMAL", "NORMAL"):
        return "Concessão normal"
    return "Outros" if texto else "Não informado"


def classificar_filiacao(valor) -> str:
    texto = valor if isinstance(valor, str) else ""
    if texto in ("EMPREGADO", "EMPREGADO DOMESTICO", "DOMESTICO"):
        return "Empregado doméstico" if "DOMESTICO" in texto else "Empregado"
    if texto in ("AUTONOMO", "EMPRESARIO", "EQUIPARADO A AUTONOMO", "TRABALHADOR AVULSO", "CONTRIBUINTE INDIVIDUAL"):
        return "Contribuinte individual"
    if texto == "DESEMPREGADO":
        return "Desempregado"
    if texto == "SEGURADO ESPECIAL":
        return "Segurado especial"
    if texto == "FACULTATIVO":
        return "Facultativo"
    return "Outros" if texto else "Não informado"


# --- UF de residência --------------------------------------------------------------------------

PADRAO_MUN_ANTIGO = re.compile(r"^(\d{2})\d{3}\s*-\s*([A-Z]{2})\s*-")
PADRAO_MUN_NOVO = re.compile(r"^(\d{2})\d{3}\s*-")


def aprender_prefixos_uf(arquivos: list[Path]) -> dict[str, str]:
    """O código de município do INSS começa com um código de UF próprio (02 = AL, 15 = PE...).

    Os layouts antigos trazem 'NNNNN-UF-NOME', então dá para aprender o prefixo -> UF com eles
    e aplicar aos layouts novos, que só trazem 'NNNNN - NOME'.
    """
    contagem: dict[tuple[str, str], int] = {}
    for arquivo in arquivos:
        mun = pd.read_parquet(arquivo, columns=["municipio_resid"])["municipio_resid"].value_counts()
        for valor, qtd in mun.items():
            m = PADRAO_MUN_ANTIGO.match(str(valor))
            if m:
                contagem[(m.group(1), m.group(2))] = contagem.get((m.group(1), m.group(2)), 0) + qtd
    melhor: dict[str, tuple[str, int]] = {}
    for (prefixo, uf), qtd in contagem.items():
        if qtd > melhor.get(prefixo, ("", 0))[1]:
            melhor[prefixo] = (uf, qtd)
    return {prefixo: uf for prefixo, (uf, _) in melhor.items()}


def uf_residencia(valor, prefixos: dict[str, str]) -> str | None:
    texto = str(valor)
    m = PADRAO_MUN_ANTIGO.match(texto)
    if m and m.group(2) in REGIAO_POR_UF:
        return m.group(2)
    m = PADRAO_MUN_NOVO.match(texto)
    if m:
        return prefixos.get(m.group(1))
    return None


# --- Nomes de despacho ------------------------------------------------------------------------

NOMES_INVALIDOS = {"{N CLASS}", "NAO INFORMADO", "", None}


def aprender_nomes_despacho(arquivos: list[Path]) -> dict[int, str]:
    """Nome mais frequente de cada código de despacho, olhando todos os meses.

    Em abr-ago/2026 o código 67 (análise documental qualificada) veio com o nome '{ñ class}';
    o nome só aparece nos meses seguintes. Com este mapa o código recupera o nome.
    """
    contagem: dict[tuple[int, str], int] = {}
    for arquivo in arquivos:
        df = pd.read_parquet(arquivo, columns=["despacho_cod", "despacho_nome"])
        for (cod, nome), qtd in df.value_counts(dropna=True).items():
            if nome not in NOMES_INVALIDOS:
                contagem[(int(cod), nome)] = contagem.get((int(cod), nome), 0) + qtd
    melhor: dict[int, tuple[str, int]] = {}
    for (cod, nome), qtd in contagem.items():
        if qtd > melhor.get(cod, ("", 0))[1]:
            melhor[cod] = (nome, qtd)
    return {cod: nome for cod, (nome, _) in melhor.items()}


def nome_despacho(df: pd.DataFrame, nomes_por_codigo: dict[int, str]) -> pd.Series:
    nome = df["despacho_nome"].astype("object")
    invalido = nome.isin(NOMES_INVALIDOS) | nome.isna()
    pelo_codigo = df["despacho_cod"].map(nomes_por_codigo).astype("object")
    return nome.where(~invalido, pelo_codigo)



def codigo_despacho(df: pd.DataFrame, descricao: pd.Series, nomes_por_codigo: dict[int, str]) -> pd.Series:
    """Alguns layouts trazem só o nome do despacho; nesses, o código vem do mapa nome -> código."""
    codigo_por_nome: dict[str, int] = {}
    for cod, nome in sorted(nomes_por_codigo.items()):
        codigo_por_nome.setdefault(nome, cod)
    codigo = pd.to_numeric(df["despacho_cod"], errors="coerce")
    return codigo.fillna(descricao.map(codigo_por_nome)).astype("Int16")

# --- Processamento de um mês -------------------------------------------------------------------

def faixa(valores: pd.Series, faixas) -> pd.Series:
    bordas = [faixas[0][0] - 1] + [fim for _, fim, _ in faixas]
    return pd.cut(valores, bins=bordas, labels=[nome for _, _, nome in faixas]).astype("object")


def para_data(serie: pd.Series) -> pd.Series:
    """Timestamp -> data (sem hora), gravado no Parquet como date32, que o Power BI lê sem conversão."""
    return serie.dt.date.astype("object").where(serie.notna(), None)


def texto_legivel(serie: pd.Series) -> pd.Series:
    """Remove os marcadores de 'sem informação' dos textos originais do INSS."""
    valores = serie.astype("object")
    return valores.where(~valores.isin(["{N CLASS}", "ZERADO", "ZERADOS", "EM BRANCO", "ZERADA", "NAO INFORMADO"]), None)


def classificar_mes(
    arquivo: Path, prefixos: dict[str, str], nomes_despacho: dict[int, str], gerar_microdados: bool
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict, pd.DataFrame | None]:
    df = pd.read_parquet(arquivo, columns=COLUNAS_LIDAS)
    saida = pd.DataFrame({"MES": df["competencia"]})

    saida["GRUPO_BENEFICIO"] = mapear(df["especie_cod"], grupo_especie)
    saida["NATUREZA"] = mapear(df["especie_cod"], natureza_especie)
    saida["SEXO"] = mapear(df["sexo"], classificar_sexo)
    saida["CLIENTELA"] = mapear(df["clientela"], classificar_clientela)
    despacho_descricao = nome_despacho(df, nomes_despacho)
    saida["DESPACHO"] = mapear(despacho_descricao, classificar_despacho)
    saida["FILIACAO"] = mapear(df["forma_filiacao"], classificar_filiacao)

    uf = mapear(df["municipio_resid"], lambda v: uf_residencia(v, prefixos))
    uf_agencia = mapear(df["uf_aps"], lambda v: UF_POR_NOME.get(v))
    sem_uf_residencia = uf.isna()
    saida["UF"] = uf.fillna(uf_agencia).fillna("Não informada")
    saida["REGIAO"] = saida["UF"].map(REGIAO_POR_UF).fillna("Não informada")

    idade = np.floor((df["dt_inicio"] - df["dt_nascimento"]).dt.days / 365.25)
    idade = idade.where(idade.between(0, 120))
    saida["FAIXA_ETARIA"] = faixa(idade, FAIXAS_ETARIAS)
    saida["FAIXA_ETARIA"] = saida["FAIXA_ETARIA"].fillna("Não informada")

    capitulo = mapear(df["cid_cod"], capitulo_cid).fillna("Não informado")
    saida["CID_CAPITULO"] = capitulo.where(saida["GRUPO_BENEFICIO"].isin(GRUPOS_POR_INCAPACIDADE), "Não se aplica")

    # Medidas
    saida["SOMA_SM"] = df["qt_sm_rmi"].where(df["qt_sm_rmi"].between(0, 100)).astype("float64")
    dias_despacho = (df["dt_despacho"] - df["dt_inicio"]).dt.days
    dias_despacho = dias_despacho.where(dias_despacho.between(0, 365 * 30))
    saida["SOMA_DIAS_DESPACHO"] = dias_despacho
    saida["QTD_COM_DIAS_DESPACHO"] = dias_despacho.notna().astype("int64")
    duracao = (df["dt_cessacao"] - df["dt_inicio"]).dt.days
    duracao = duracao.where(duracao.between(0, 365 * 10) & (saida["GRUPO_BENEFICIO"] == "Auxílio por incapacidade temporária"))
    saida["SOMA_DURACAO_DIAS"] = duracao
    saida["QTD_COM_DURACAO"] = duracao.notna().astype("int64")
    saida["QTD_CONCESSOES"] = 1

    cubo = (
        saida.groupby(DIMENSOES, dropna=False, observed=True)
        .agg(
            QTD_CONCESSOES=("QTD_CONCESSOES", "sum"),
            SOMA_SM=("SOMA_SM", "sum"),
            SOMA_DIAS_DESPACHO=("SOMA_DIAS_DESPACHO", "sum"),
            QTD_COM_DIAS_DESPACHO=("QTD_COM_DIAS_DESPACHO", "sum"),
            SOMA_DURACAO_DIAS=("SOMA_DURACAO_DIAS", "sum"),
            QTD_COM_DURACAO=("QTD_COM_DURACAO", "sum"),
        )
        .reset_index()
    )

    tempo = pd.DataFrame({
        "MES": saida["MES"], "UF": saida["UF"], "REGIAO": saida["REGIAO"], "GRUPO_BENEFICIO": saida["GRUPO_BENEFICIO"],
        "DESPACHO": saida["DESPACHO"], "FAIXA_DIAS": faixa(dias_despacho, FAIXAS_DIAS),
    }).dropna(subset=["FAIXA_DIAS"])
    tempo = tempo.groupby(list(tempo.columns), observed=True).size().reset_index(name="QTD_CONCESSOES")

    especies = (
        df.assign(n=1).groupby(["especie_cod", "especie_nome"], observed=True)["n"].sum().reset_index()
    )
    especies["MES"] = df["competencia"].iloc[0]

    qualidade = {
        "MES": df["competencia"].iloc[0],
        "LINHAS": len(df),
        "SEM_UF_RESIDENCIA": int(sem_uf_residencia.sum()),
        "SEM_IDADE_VALIDA": int(idade.isna().sum()),
        "SEM_SEXO": int((saida["SEXO"] == "Não informado").sum()),
        "GRUPO_OUTROS": int((saida["GRUPO_BENEFICIO"] == "Outros").sum()),
        "DESPACHO_OUTROS": int((saida["DESPACHO"] == "Outros").sum()),
        "FILIACAO_OUTROS": int((saida["FILIACAO"] == "Outros").sum()),
        "INCAPACIDADE_SEM_CID": int((saida["CID_CAPITULO"] == "Não informado").sum()),
        # Escolaridade preenchida que não reconhecemos (deve ser 0; se subir, o INSS mudou a nomenclatura).
        "ESCOLARIDADE_NAO_RECONHECIDA": int(
            (texto_legivel(df["grau_instrucao"]).notna() & mapear(df["grau_instrucao"], ordem_escolaridade).isna()
             & ~df["grau_instrucao"].astype("object").isin(["00 - INVALIDO"])).sum()
        ),
    }
    detalhado = None
    if gerar_microdados:
        ordem_escol = mapear(df["grau_instrucao"], ordem_escolaridade)
        nao_informado_ordem, nao_informado_nome = ESCOLARIDADE_NAO_INFORMADA
        detalhado = pd.DataFrame({
            "MES": para_data(df["competencia"]),
            "ESPECIE_COD": df["especie_cod"],
            "GRUPO_BENEFICIO": saida["GRUPO_BENEFICIO"],
            "NATUREZA": saida["NATUREZA"],
            "DESPACHO_COD": codigo_despacho(df, despacho_descricao, nomes_despacho),
            "DESPACHO": saida["DESPACHO"],
            "DESPACHO_DESCRICAO": texto_legivel(despacho_descricao),
            "SEXO": saida["SEXO"],
            "IDADE": idade.astype("Int16"),
            "FAIXA_ETARIA": saida["FAIXA_ETARIA"],
            "CLIENTELA": saida["CLIENTELA"],
            "FILIACAO": saida["FILIACAO"],
            "UF": saida["UF"],
            "REGIAO": saida["REGIAO"],
            "UF_RESIDENCIA_INFORMADA": ~sem_uf_residencia,
            "UF_AGENCIA": uf_agencia,
            "MUNICIPIO_RESIDENCIA": texto_legivel(df["municipio_resid"]),
            "AGENCIA": df["aps_nome"].astype("object"),
            "CID_COD": df["cid_cod"].astype("object"),
            "CID_DESCRICAO": texto_legivel(df["cid_nome"]).where(df["cid_cod"].notna(), None),
            "CID_CAPITULO": saida["CID_CAPITULO"],
            "VALOR_SALARIOS_MINIMOS": saida["SOMA_SM"],
            "DT_INICIO": para_data(df["dt_inicio"]),
            "DT_DESPACHO": para_data(df["dt_despacho"]),
            "DT_CESSACAO": para_data(df["dt_cessacao"]),
            "DIAS_ATE_DESPACHO": dias_despacho.astype("Int32"),
            "DURACAO_PREVISTA_DIAS": duracao.astype("Int32"),
            "RAMO_ATIVIDADE": texto_legivel(df["ramo_atividade"]),
            "CNAE_COD": df["cnae_cod"].where(~df["cnae_cod"].isin([0, 9999, 99990])),  # 9999/99990 = não informado
            "GRAU_INSTRUCAO": ordem_escol.map(ESCOLARIDADE).fillna(nao_informado_nome),
            "GRAU_INSTRUCAO_ORDEM": ordem_escol.fillna(nao_informado_ordem).astype("int8"),
            "GRAU_INSTRUCAO_ORIGINAL": texto_legivel(df["grau_instrucao"]),
            "ANOS_CONTRIBUICAO": df["anos_contribuicao"],
        })

    return cubo, tempo, especies, qualidade, detalhado


def tabela_especies(partes: list[pd.DataFrame]) -> pd.DataFrame:
    todas = pd.concat(partes)
    todas = todas.dropna(subset=["especie_cod"])
    total = todas.groupby("especie_cod")["n"].sum()
    # Nome mais recente de cada código (os nomes mudaram de grafia em 2026).
    recente = todas.sort_values("MES").groupby("especie_cod").last()["especie_nome"]
    tabela = pd.DataFrame({"ESPECIE_COD": total.index.astype(int), "ESPECIE_NOME": recente.reindex(total.index).values,
                           "QTD_CONCESSOES": total.values})
    tabela["GRUPO_BENEFICIO"] = tabela["ESPECIE_COD"].map(grupo_especie)
    tabela["NATUREZA"] = tabela["ESPECIE_COD"].map(natureza_especie)
    return tabela.sort_values("QTD_CONCESSOES", ascending=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sem-microdados", action="store_true", help="não grava a base detalhada")
    args = parser.parse_args()
    gerar_microdados = not args.sem_microdados

    arquivos = sorted(PASTA_INTERMEDIARIOS.glob("concedidos_*.parquet"))
    if not arquivos:
        print("Nenhum Parquet em dados/intermediarios. Rode antes: python pipeline/padronizar.py")
        return 1

    prefixos = aprender_prefixos_uf(arquivos)
    print(f"Prefixos de município -> UF aprendidos: {len(prefixos)}")
    nomes_despacho = aprender_nomes_despacho(arquivos)
    print(f"Códigos de despacho com nome conhecido: {len(nomes_despacho)}")

    if gerar_microdados:
        PASTA_MICRODADOS.mkdir(parents=True, exist_ok=True)
    cubos, tempos, especies, qualidade = [], [], [], []
    for arquivo in arquivos:
        cubo, tempo, esp, qual, detalhado = classificar_mes(arquivo, prefixos, nomes_despacho, gerar_microdados)
        if detalhado is not None:
            destino = PASTA_MICRODADOS / arquivo.name
            detalhado.to_parquet(destino.with_suffix(".parcial"), index=False, compression=COMPRESSAO)
            destino.with_suffix(".parcial").replace(destino)
        cubos.append(cubo)
        tempos.append(tempo)
        especies.append(esp)
        qualidade.append(qual)
        print(f"  {arquivo.stem[-7:]}: {qual['LINHAS']:>8,} concessões -> {len(cubo):>7,} linhas agregadas", flush=True)

    PASTA_PROCESSADOS.mkdir(parents=True, exist_ok=True)
    cubo = pd.concat(cubos, ignore_index=True)
    for coluna in DIMENSOES[1:]:
        cubo[coluna] = cubo[coluna].astype("category")
    for coluna in ["QTD_CONCESSOES", "QTD_COM_DIAS_DESPACHO", "QTD_COM_DURACAO"]:
        cubo[coluna] = cubo[coluna].astype("int32")
    cubo.to_parquet(PASTA_PROCESSADOS / "concessoes.parquet", index=False, compression=COMPRESSAO)

    tempo = pd.concat(tempos, ignore_index=True)
    tempo.to_parquet(PASTA_PROCESSADOS / "tempo_despacho.parquet", index=False, compression=COMPRESSAO)
    tabela_especies(especies).to_parquet(PASTA_PROCESSADOS / "especies.parquet", index=False)
    qual = pd.DataFrame(qualidade)
    qual.to_parquet(PASTA_PROCESSADOS / "qualidade.parquet", index=False)

    tamanho = (PASTA_PROCESSADOS / "concessoes.parquet").stat().st_size / 1e6
    print(f"\nconcessoes.parquet: {len(cubo):,} linhas, {tamanho:.1f} MB, {cubo['QTD_CONCESSOES'].sum():,} concessões")
    print("\nQualidade (% das linhas):")
    pct = qual.set_index("MES").drop(columns="LINHAS").div(qual.set_index("MES")["LINHAS"], axis=0).mul(100).round(2)
    print(pct.describe().loc[["mean", "max"]].T.to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
