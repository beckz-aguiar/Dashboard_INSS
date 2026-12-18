"""Etapa 1: converte cada Excel mensal em um Parquet com layout único.

Os arquivos do INSS mudaram de formato várias vezes entre 2023 e 2026: cabeçalho na
linha 0 ou 1, colunas renomeadas, pares código/nome com o mesmo título, colunas que
aparecem e somem (CNAE, escolaridade, anos de contribuição) e rodapé com a data de
extração. Esta etapa resolve tudo isso e grava os microdados padronizados em
dados/intermediarios/concedidos_AAAA_MM.parquet.

Os valores de texto são só limpos (maiúsculas, sem acento, espaços normalizados); a
classificação em grupos fica para a etapa de agregação.

Uso:
    python pipeline/padronizar.py            # converte só os meses que ainda não têm Parquet
    python pipeline/padronizar.py --refazer  # reconverte tudo
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
PASTA_BRUTOS = RAIZ / "dados" / "brutos"
PASTA_INTERMEDIARIOS = RAIZ / "dados" / "intermediarios"

# (padrão no cabeçalho normalizado, nome canônico). A primeira regra que casar vence.
REGRAS_COLUNAS: list[tuple[str, str]] = [
    (r"^aps", "aps"),
    (r"^competencia", "competencia"),
    (r"^especie", "especie"),
    (r"^cid", "cid"),
    (r"^despacho", "despacho"),
    (r"nascimento", "dt_nascimento"),
    (r"^sexo", "sexo"),
    (r"^clientela", "clientela"),
    (r"^mun", "municipio_resid"),
    (r"^vinculo", "vinculo_dependente"),
    (r"^forma filiacao", "forma_filiacao"),
    (r"^uf\b", "uf_aps"),
    (r"(sm rmi|salarios minimos)", "qt_sm_rmi"),
    (r"^ramo", "ramo_atividade"),
    (r"\bdcb\b", "dt_cessacao"),
    (r"\bddb\b", "dt_despacho"),
    (r"\bdib\b", "dt_inicio"),
    (r"^pais", "pais_acordo"),
    (r"^classificador", "pensao_alimenticia"),
    (r"^cnae", "cnae"),
    (r"^grau instrucao", "grau_instrucao"),
    (r"anos contribuicao", "anos_contribuicao"),
    (r"\bmei\b", "segurado_mei"),
]
# Colunas que vêm em par (código + nome) com o mesmo título.
COLUNAS_PAR = {"aps", "especie", "cid", "despacho", "cnae"}

COLUNAS_SAIDA = [
    "competencia", "aps_cod", "aps_nome", "especie_cod", "especie_nome", "cid_cod", "cid_nome",
    "despacho_cod", "despacho_nome", "dt_nascimento", "sexo", "clientela", "municipio_resid",
    "vinculo_dependente", "forma_filiacao", "uf_aps", "qt_sm_rmi", "ramo_atividade",
    "dt_cessacao", "dt_despacho", "dt_inicio", "pais_acordo", "pensao_alimenticia",
    "cnae_cod", "cnae_nome", "grau_instrucao", "anos_contribuicao", "segurado_mei",
]
COLUNAS_DATA = ["dt_nascimento", "dt_cessacao", "dt_despacho", "dt_inicio"]
COLUNAS_TEXTO = [
    "aps_nome", "especie_nome", "cid_nome", "despacho_nome", "sexo", "clientela", "municipio_resid",
    "vinculo_dependente", "forma_filiacao", "uf_aps", "ramo_atividade", "pais_acordo",
    "pensao_alimenticia", "cnae_nome", "grau_instrucao", "segurado_mei",
]


def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def chave_cabecalho(titulo: object) -> str:
    return re.sub(r"\s+", " ", sem_acento(str(titulo)).lower()).strip()


def nome_canonico(titulo: object) -> str | None:
    chave = chave_cabecalho(titulo)
    if not chave or chave == "nan":
        return None
    for padrao, nome in REGRAS_COLUNAS:
        if re.search(padrao, chave):
            return nome
    return None


def normalizar_texto(serie: pd.Series) -> pd.Series:
    """Maiúsculas, sem acento e com espaços simples; vazios viram nulo."""
    unicos = serie.dropna().unique()
    mapa = {}
    for valor in unicos:
        texto = re.sub(r"\s+", " ", sem_acento(str(valor)).replace("\xa0", " ")).strip().upper()
        mapa[valor] = texto or None
    return serie.map(mapa).astype("category")


def para_inteiro(serie: pd.Series) -> pd.Series:
    """'91.0', '091', 91 -> 91. Valores não numéricos viram nulo."""
    return pd.to_numeric(serie.astype("string").str.strip(), errors="coerce").round().astype("Int32")


def para_data(serie: pd.Series) -> pd.Series:
    """Aceita datetime, date e texto dd/mm/aaaa; '00/00/0000' e lixo viram nulo."""
    if pd.api.types.is_datetime64_any_dtype(serie):
        return serie.astype("datetime64[ns]")
    texto = serie.astype("string").str.strip()
    data = pd.to_datetime(texto, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    faltando = data.isna() & texto.notna()
    if faltando.any():
        data[faltando] = pd.to_datetime(texto[faltando], format="%Y-%m-%d", errors="coerce")
    faltando = data.isna() & texto.notna()
    if faltando.any():
        data[faltando] = pd.to_datetime(texto[faltando], format="%d/%m/%Y", errors="coerce")
    return data


def separar_pares(bruto: pd.DataFrame, cabecalho: list) -> pd.DataFrame:
    """Dá nome canônico às colunas, separando pares código/nome."""
    grupos: dict[str, list[int]] = {}
    for posicao, titulo in enumerate(cabecalho):
        nome = nome_canonico(titulo)
        if nome:
            grupos.setdefault(nome, []).append(posicao)

    saida = {}
    for nome, posicoes in grupos.items():
        if nome in COLUNAS_PAR:
            if len(posicoes) == 2:
                # O nome é a coluna com textos mais longos; a outra é o código.
                tamanhos = [bruto.iloc[:5000, p].dropna().astype(str).str.len().mean() for p in posicoes]
                p_cod, p_nome = (posicoes if tamanhos[0] <= tamanhos[1] else posicoes[::-1])
                saida[f"{nome}_cod"] = bruto.iloc[:, p_cod]
                saida[f"{nome}_nome"] = bruto.iloc[:, p_nome]
            elif len(posicoes) == 1:
                saida[f"{nome}_nome"] = bruto.iloc[:, posicoes[0]]
            else:
                raise ValueError(f"coluna '{nome}' aparece {len(posicoes)} vezes")
        else:
            if len(posicoes) > 1:
                raise ValueError(f"coluna '{nome}' aparece {len(posicoes)} vezes")
            saida[nome] = bruto.iloc[:, posicoes[0]]

    obrigatorias = {"especie_nome", "dt_inicio", "sexo", "uf_aps", "municipio_resid", "despacho_nome"}
    faltando = obrigatorias - saida.keys()
    if faltando:
        raise ValueError(f"colunas obrigatórias não encontradas: {sorted(faltando)}")
    return pd.DataFrame(saida)


def padronizar_arquivo(origem: Path, destino: Path) -> dict:
    inicio = time.time()
    competencia = re.search(r"(\d{4})_(\d{2})", origem.stem).group(0).replace("_", "-")

    bruto = pd.read_excel(origem, engine="calamine", header=None, dtype=object)
    # Cabeçalho = primeira linha (entre as 5 primeiras) com mais de 10 células preenchidas.
    linha_cab = next(i for i in range(5) if bruto.iloc[i].notna().sum() > 10)
    cabecalho = bruto.iloc[linha_cab].tolist()
    bruto = bruto.iloc[linha_cab + 1:].reset_index(drop=True)

    df = separar_pares(bruto, cabecalho)
    del bruto

    # Descarta rodapé e linhas vazias: toda concessão tem espécie e data de início.
    df = df[df["especie_nome"].notna() & df["dt_inicio"].notna()].reset_index(drop=True)

    for coluna in COLUNAS_SAIDA:
        if coluna not in df.columns:
            df[coluna] = pd.NA

    # Códigos
    df["especie_cod"] = para_inteiro(df["especie_cod"])
    sem_cod = df["especie_cod"].isna()
    if sem_cod.any():  # layouts sem a coluna de código: tenta "31 - NOME"
        df.loc[sem_cod, "especie_cod"] = para_inteiro(
            df.loc[sem_cod, "especie_nome"].astype("string").str.extract(r"^\s*(\d+)", expand=False)
        )
    df["despacho_cod"] = para_inteiro(df["despacho_cod"])
    df["aps_cod"] = df["aps_cod"].astype("string").str.replace(r"\.0$", "", regex=True)
    df["cnae_cod"] = para_inteiro(df["cnae_cod"])

    # CID: código limpo (F41.1 -> F411); quando só existe o nome, extrai do início dele.
    cid = df["cid_cod"].astype("string").str.upper().str.replace(".", "", regex=False).str.strip()
    do_nome = (
        df["cid_nome"].astype("string").str.upper().str.extract(r"^\s*([A-Z]\d{2}(?:\.?\d)?)", expand=False)
        .str.replace(".", "", regex=False)
    )
    cid = cid.where(cid.str.fullmatch(r"[A-Z]\d{2,3}X?", na=False), do_nome)
    df["cid_cod"] = cid.astype("category")

    for coluna in COLUNAS_DATA:
        df[coluna] = para_data(df[coluna])
    df["qt_sm_rmi"] = pd.to_numeric(df["qt_sm_rmi"].astype("string").str.strip(), errors="coerce").astype("float32")
    df["anos_contribuicao"] = para_inteiro(df["anos_contribuicao"])
    for coluna in COLUNAS_TEXTO:
        df[coluna] = normalizar_texto(df[coluna])

    # Competência declarada no arquivo, para conferir com a do nome.
    comp_txt = df["competencia"].astype("string").str.replace(r"\.0$", "", regex=True).str.replace("-", "").str[:6]
    divergentes = int((comp_txt.notna() & (comp_txt != competencia.replace("-", ""))).sum())
    df["competencia"] = pd.Period(competencia, freq="M").to_timestamp()

    df = df[COLUNAS_SAIDA]
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(".parcial")
    df.to_parquet(temporario, index=False)
    temporario.replace(destino)

    return {
        "competencia": competencia,
        "linhas": len(df),
        "competencia_divergente": divergentes,
        "datas_inicio_nulas": int(df["dt_inicio"].isna().sum()),
        "sem_especie_cod": int(df["especie_cod"].isna().sum()),
        "segundos": round(time.time() - inicio),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refazer", action="store_true", help="reconverte meses que já têm Parquet")
    parser.add_argument("--processos", type=int, default=2, help="arquivos convertidos em paralelo (padrão 2)")
    args = parser.parse_args()

    tarefas = []
    for origem in sorted(PASTA_BRUTOS.glob("concedidos_*.xlsx")):
        destino = PASTA_INTERMEDIARIOS / f"{origem.stem}.parquet"
        if args.refazer or not destino.exists() or destino.stat().st_mtime < origem.stat().st_mtime:
            tarefas.append((origem, destino))
    if not tarefas:
        print("Nada a converter: todos os meses já estão padronizados.")
        return 0

    print(f"Convertendo {len(tarefas)} arquivos com {args.processos} processos...", flush=True)
    falhas = []
    with ProcessPoolExecutor(max_workers=args.processos) as executor:
        futuros = {executor.submit(padronizar_arquivo, o, d): o for o, d in tarefas}
        for futuro in as_completed(futuros):
            origem = futuros[futuro]
            try:
                r = futuro.result()
                print(
                    f"  {r['competencia']}: {r['linhas']:>8,} linhas em {r['segundos']}s"
                    + (f" | competência divergente: {r['competencia_divergente']}" if r["competencia_divergente"] else "")
                    + (f" | sem código de espécie: {r['sem_especie_cod']}" if r["sem_especie_cod"] else ""),
                    flush=True,
                )
            except Exception as erro:  # noqa: BLE001 - registra e segue com os demais meses
                print(f"  ERRO em {origem.name}: {erro}", flush=True)
                falhas.append(origem.name)

    if falhas:
        print(f"Falharam: {', '.join(falhas)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
