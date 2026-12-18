"""Tabelas de referência usadas na agregação: UFs, regiões, capítulos da CID-10 e grupos de benefício."""
from __future__ import annotations

import re

UFS = {
    # sigla: (nome sem acento em maiúsculas, código IBGE, região)
    "RO": ("RONDONIA", "11", "Norte"), "AC": ("ACRE", "12", "Norte"), "AM": ("AMAZONAS", "13", "Norte"),
    "RR": ("RORAIMA", "14", "Norte"), "PA": ("PARA", "15", "Norte"), "AP": ("AMAPA", "16", "Norte"),
    "TO": ("TOCANTINS", "17", "Norte"),
    "MA": ("MARANHAO", "21", "Nordeste"), "PI": ("PIAUI", "22", "Nordeste"), "CE": ("CEARA", "23", "Nordeste"),
    "RN": ("RIO GRANDE DO NORTE", "24", "Nordeste"), "PB": ("PARAIBA", "25", "Nordeste"),
    "PE": ("PERNAMBUCO", "26", "Nordeste"), "AL": ("ALAGOAS", "27", "Nordeste"), "SE": ("SERGIPE", "28", "Nordeste"),
    "BA": ("BAHIA", "29", "Nordeste"),
    "MG": ("MINAS GERAIS", "31", "Sudeste"), "ES": ("ESPIRITO SANTO", "32", "Sudeste"),
    "RJ": ("RIO DE JANEIRO", "33", "Sudeste"), "SP": ("SAO PAULO", "35", "Sudeste"),
    "PR": ("PARANA", "41", "Sul"), "SC": ("SANTA CATARINA", "42", "Sul"), "RS": ("RIO GRANDE DO SUL", "43", "Sul"),
    "MS": ("MATO GROSSO DO SUL", "50", "Centro-Oeste"), "MT": ("MATO GROSSO", "51", "Centro-Oeste"),
    "GO": ("GOIAS", "52", "Centro-Oeste"), "DF": ("DISTRITO FEDERAL", "53", "Centro-Oeste"),
}
UF_POR_NOME = {nome: sigla for sigla, (nome, _, _) in UFS.items()}
UF_POR_CODIGO_IBGE = {codigo: sigla for sigla, (_, codigo, _) in UFS.items()}
REGIAO_POR_UF = {sigla: regiao for sigla, (_, _, regiao) in UFS.items()}
NOMES_UF = {
    "RO": "Rondônia", "AC": "Acre", "AM": "Amazonas", "RR": "Roraima", "PA": "Pará", "AP": "Amapá",
    "TO": "Tocantins", "MA": "Maranhão", "PI": "Piauí", "CE": "Ceará", "RN": "Rio Grande do Norte",
    "PB": "Paraíba", "PE": "Pernambuco", "AL": "Alagoas", "SE": "Sergipe", "BA": "Bahia",
    "MG": "Minas Gerais", "ES": "Espírito Santo", "RJ": "Rio de Janeiro", "SP": "São Paulo",
    "PR": "Paraná", "SC": "Santa Catarina", "RS": "Rio Grande do Sul", "MS": "Mato Grosso do Sul",
    "MT": "Mato Grosso", "GO": "Goiás", "DF": "Distrito Federal",
}

# Capítulos da CID-10: (primeiro código, último código, nome curto)
CAPITULOS_CID = [
    ("A00", "B99", "Infecciosas e parasitárias"),
    ("C00", "D48", "Neoplasias"),
    ("D50", "D89", "Sangue e sistema imunitário"),
    ("E00", "E90", "Endócrinas, nutricionais e metabólicas"),
    ("F00", "F99", "Transtornos mentais e comportamentais"),
    ("G00", "G99", "Sistema nervoso"),
    ("H00", "H59", "Olho e anexos"),
    ("H60", "H95", "Ouvido"),
    ("I00", "I99", "Aparelho circulatório"),
    ("J00", "J99", "Aparelho respiratório"),
    ("K00", "K93", "Aparelho digestivo"),
    ("L00", "L99", "Pele e tecido subcutâneo"),
    ("M00", "M99", "Osteomusculares e tecido conjuntivo"),
    ("N00", "N99", "Aparelho geniturinário"),
    ("O00", "O99", "Gravidez, parto e puerpério"),
    ("P00", "P96", "Afecções perinatais"),
    ("Q00", "Q99", "Malformações congênitas"),
    ("R00", "R99", "Sintomas e achados anormais"),
    ("S00", "T98", "Lesões, envenenamentos e causas externas"),
    ("V01", "Y98", "Causas externas de morbidade"),
    ("Z00", "Z99", "Fatores que influenciam o estado de saúde"),
    ("U00", "U99", "Códigos para propósitos especiais"),
]


def capitulo_cid(codigo: str | None) -> str | None:
    """'F411' -> 'Transtornos mentais e comportamentais'. Códigos inválidos -> None."""
    if not isinstance(codigo, str) or len(codigo) < 3:
        return None
    chave = codigo[:3].upper()
    for inicio, fim, nome in CAPITULOS_CID:
        if inicio <= chave <= fim:
            return nome
    return None


# Grupo de benefício pelo código da espécie (o nome mudou ao longo do tempo; o código é estável).
GRUPO_POR_ESPECIE = {
    41: "Aposentadoria por idade", 7: "Aposentadoria por idade", 8: "Aposentadoria por idade",
    52: "Aposentadoria por idade",
    42: "Aposentadoria por tempo de contribuição", 57: "Aposentadoria por tempo de contribuição",
    46: "Aposentadoria especial",
    32: "Aposentadoria por incapacidade permanente", 92: "Aposentadoria por incapacidade permanente",
    4: "Aposentadoria por incapacidade permanente", 5: "Aposentadoria por incapacidade permanente",
    31: "Auxílio por incapacidade temporária", 91: "Auxílio por incapacidade temporária",
    36: "Auxílio-acidente", 94: "Auxílio-acidente", 95: "Auxílio-acidente",
    21: "Pensão por morte", 93: "Pensão por morte", 1: "Pensão por morte", 23: "Pensão por morte",
    84: "Pensão por morte",
    25: "Auxílio-reclusão",
    80: "Salário-maternidade",
    87: "BPC - Pessoa com deficiência",
    88: "BPC - Pessoa idosa",
}
ESPECIES_ACIDENTARIAS = {5, 91, 92, 93, 94, 95}
ESPECIES_ASSISTENCIAIS = {87, 88, 18, 11, 30}
# Pensões especiais e indenizações pagas pela União (talidomida, seringueiros, hanseníase, zika, órfãos do feminicídio...).
ESPECIES_ESPECIAIS = {56, 59, 60, 67, 85, 86, 89, 96}
# Benefícios em que o CID faz sentido analisar (o BPC à pessoa com deficiência também traz o CID).
GRUPOS_POR_INCAPACIDADE = {
    "Auxílio por incapacidade temporária", "Aposentadoria por incapacidade permanente", "Auxílio-acidente",
    "BPC - Pessoa com deficiência",
}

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


def grupo_especie(codigo) -> str:
    try:
        return GRUPO_POR_ESPECIE.get(int(codigo), "Outros")
    except (TypeError, ValueError):
        return "Outros"


def natureza_especie(codigo) -> str:
    try:
        codigo = int(codigo)
    except (TypeError, ValueError):
        return "Não identificada"
    if codigo in ESPECIES_ACIDENTARIAS:
        return "Acidentária"
    if codigo in ESPECIES_ASSISTENCIAIS:
        return "Assistencial"
    if codigo in ESPECIES_ESPECIAIS:
        return "Especial (União)"
    return "Previdenciária"


FAIXAS_ETARIAS = [
    (0, 17, "0 a 17"), (18, 29, "18 a 29"), (30, 39, "30 a 39"), (40, 49, "40 a 49"),
    (50, 59, "50 a 59"), (60, 64, "60 a 64"), (65, 200, "65 ou mais"),
]


# Escolaridade: o INSS trocou a nomenclatura em set/2026 (sistema antigo de séries/graus -> numeração 00-09).
# A correspondência é um para um: a antiga "4ª série" equivale ao atual "5º ano" (fundamental de 9 anos).
ESCOLARIDADE = {
    1: "Analfabeto",
    2: "Fundamental I incompleto",
    3: "Fundamental I completo",
    4: "Fundamental II incompleto",
    5: "Fundamental completo",
    6: "Médio incompleto",
    7: "Médio completo",
    8: "Superior incompleto",
    9: "Superior completo",
}
ESCOLARIDADE_NAO_INFORMADA = (10, "Não informado")  # ordem 10 para ficar por último nas ordenações


def ordem_escolaridade(texto) -> int | None:
    """Recebe o texto já normalizado (maiúsculas, sem acento) e devolve a ordem 1-9, ou None se não informado."""
    if not isinstance(texto, str):
        return None
    numerado = re.match(r"^(\d{2})\s*-", texto)
    if numerado:  # layout novo: "07 - ENS. MEDIO COMPLETO"; "00 - INVALIDO" = não informado
        codigo = int(numerado.group(1))
        return codigo if codigo in ESCOLARIDADE else None
    if "ANALFABETO" in texto:
        return 1
    if texto.startswith("ATE 4A"):
        return 2
    if texto.startswith("4A"):
        return 3
    if texto.startswith("5A"):
        return 4
    if texto.startswith("1O. GRAU") and "COMPLETO" in texto:
        return 5
    if texto.startswith("2O. GRAU"):
        return 6 if "INCOMPLETO" in texto else 7
    if texto.startswith("SUPERIOR"):
        return 8 if "INCOMPLETO" in texto else 9
    return None
