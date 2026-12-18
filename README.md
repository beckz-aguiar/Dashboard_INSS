# 𝐁𝐞𝐧𝐞𝐟í𝐜𝐢𝐨𝐬 𝐜𝐨𝐧𝐜𝐞𝐝𝐢𝐝𝐨𝐬 𝐩𝐞𝐥𝐨 𝐈𝐍𝐒𝐒

Painel interativo com **todas as concessões de benefícios do INSS desde junho de 2023**: aposentadorias, auxílios por incapacidade, pensões, salário-maternidade e BPC. São mais de 26 milhões de concessões, a partir dos dados abertos do governo, com um pipeline em Python que baixa e atualiza tudo automaticamente.

**➛ [Abrir o painel](https://beckz-aguiar.github.io/Dashboard_INSS/)**

<p align="center">
  <img src="imagens/painel.png" alt="Visão geral do painel" style="width:90%;"/>
</p>

---

# ▸ ᴏ ǫᴜᴇ ᴏ ᴘᴀɪɴᴇʟ ᴍᴏsᴛʀᴀ

Filtros por período, local de residência (região ou UF, inclusive clicando no mapa) e grupo de benefício valem para a página inteira. Cada gráfico tem uma visão em tabela, e o painel tem modo claro e escuro.

| Seção | Conteúdo |
|---|---|
| Visão geral | Total, média mensal, taxa por 100 mil habitantes, valor inicial médio, % por ação judicial e série mensal por grupo de benefício |
| Onde | Mapa e ranking das UFs pela taxa de concessões por 100 mil habitantes |
| Quem recebe | Pirâmide etária, taxas por sexo (com a população de cada sexo como base), forma de filiação e clientela urbana/rural |
| Saúde | Motivos de incapacidade por capítulo da CID-10, participação feminina em cada motivo e evolução mensal |
| Como é concedido | Tipo de despacho por mês (normal, análise documental, ação judicial) e tempo entre o início do benefício e o despacho |

## ❯ ᴅᴇsᴛᴀǫᴜᴇs

- **As concessões cresceram 35%**: a média mensal passou de 552 mil (jun–dez/2023) para 744 mil (jan–out/2026).
- **A análise documental, sem perícia presencial, ganhou espaço**: eram 13,5% das concessões em 2023 e passaram a cerca de 31% em 2024 e 2025. As decisões judiciais se mantêm estáveis, em torno de 15%.
- **Os motivos de afastamento têm gênero**: nos auxílios por incapacidade temporária, as mulheres são 63,5% dos afastamentos por transtornos mentais e 72% dos por neoplasias. Os homens são 69% dos afastamentos por lesões e causas externas.

---

# ▸ ʙᴀsᴇ ᴅᴇ ᴅᴀᴅᴏs

| Dado | Fonte |
|---|---|
| Benefícios concedidos (um arquivo por mês) | [Portal de Dados Abertos do INSS](https://dadosabertos.inss.gov.br/dataset/3f29b7d8-0839-4e49-a4bb-1f1bcc4d814f) |
| População por UF | IBGE, estimativas da população (tabela 6579) |
| População por sexo | IBGE, Censo 2022 (tabela 9514) |
| Malha das UFs (mapa) | IBGE, API de malhas |

>➛ Os arquivos do INSS mudaram de formato várias vezes entre 2023 e 2026 (7 layouts diferentes: colunas renomeadas, pares código/nome com o mesmo título, colunas que aparecem e somem, rodapés). O pipeline trata todos eles automaticamente.

---

# ▸ ᴄᴏᴍᴏ ғᴜɴᴄɪᴏɴᴀ

```
 API do INSS ──► baixar.py ──► padronizar.py ──► agregar.py ──► exportar_web.py ──► docs/ (painel)
                (Excel)       (Parquet por mês)  (classifica e agrega)
 API do IBGE ──► populacao.py ─────────────────────────┘    └────► modelo_estrela.py ──► Power BI
```

| Etapa | O que faz |
|---|---|
| [`baixar.py`](pipeline/baixar.py) | Lista os meses disponíveis na API do portal do INSS e baixa só os que faltam |
| [`padronizar.py`](pipeline/padronizar.py) | Unifica os layouts num Parquet por mês com colunas iguais, datas e códigos tratados |
| [`populacao.py`](pipeline/populacao.py) | Baixa a população por UF e sexo do IBGE |
| [`agregar.py`](pipeline/agregar.py) | Classifica as concessões (grupo de benefício, UF de residência, faixa etária, capítulo da CID, tipo de despacho, escolaridade) e gera as bases agregadas e a base detalhada |
| [`modelo_estrela.py`](pipeline/modelo_estrela.py) | Reorganiza a base detalhada em modelo estrela (fato + dimensões) para o Power BI |
| [`exportar_web.py`](pipeline/exportar_web.py) | Gera os dados compactos que o painel lê no navegador |

As regras de classificação ficam em [`referencias.py`](pipeline/referencias.py).

## ❯ ᴀᴛᴜᴀʟɪᴢᴀʀ ᴏs ᴅᴀᴅᴏs

```bash
pip install -r requirements.txt
python pipeline/executar.py
```

O pipeline é incremental: quando o INSS publica um mês novo, ele baixa e processa só esse mês. A primeira execução baixa os ~3,3 GB de arquivos e leva cerca de 30 minutos.

Para ver o painel localmente:

```bash
cd docs
python -m http.server 8000   # e abrir http://localhost:8000
```

## ❯ ᴏɴᴅᴇ ғɪᴄᴀᴍ ᴏs ᴀʀǫᴜɪᴠᴏs

| Pasta | Conteúdo | No Git? |
|---|---|---|
| `dados/brutos/` | Excel originais do INSS | Não (regerado pelo pipeline) |
| `dados/intermediarios/` | Microdados padronizados, um Parquet por mês | Não |
| `dados/processados/microdados/` | Uma linha por concessão, já classificada, com todas as colunas em texto | Não |
| `dados/processados/powerbi/` | Modelo estrela para o Power BI: fato por mês em `fato_concessoes/` e as tabelas `dim_*` | Não |
| `dados/processados/*.parquet` | Bases agregadas, população e tabela de espécies | Sim |
| `docs/` | O painel (HTML, CSS, JavaScript e os dados que ele lê) | Sim |

## ❯ ᴍᴏᴅᴇʟᴏ ᴘᴀʀᴀ ᴏ ᴘᴏᴡᴇʀ ʙɪ

A pasta `dados/processados/powerbi/` traz a base detalhada em modelo estrela: o fato guarda só chaves e números, e os nomes ficam nas dimensões. Assim os textos que se repetem 26 milhões de vezes (município, agência, descrição da CID) aparecem uma vez só, e o arquivo do Power BI fica menor e mais rápido de atualizar.

Para montar no Power BI Desktop:

1. **Fato:** *Obter Dados → Pasta*, apontando para `fato_concessoes/`, e *Combinar arquivos*. Novos meses entram sozinhos ao clicar em *Atualizar*.
2. **Dimensões:** *Obter Dados → Parquet* para cada arquivo `dim_*.parquet`.
3. **Relacionamentos** (todos de um para muitos, da dimensão para o fato, filtro em direção única):

| Dimensão | Chave | O que traz |
|---|---|---|
| `dim_mes` | `MES` | Ano, mês, trimestre e rótulos como "jul/2025" |
| `dim_especie` | `ESPECIE_COD` | Espécie, grupo de benefício, grande grupo do painel e natureza |
| `dim_despacho` | `DESPACHO_COD` | Descrição do despacho e categoria (normal, judicial, análise documental...) |
| `dim_uf` | `UF` | UF de residência, nome e região |
| `dim_municipio` | `MUNICIPIO_COD` | Município de residência, UF e o campo `LOCAL_MAPA` para o visual de mapa |
| `dim_agencia` | `AGENCIA_COD` | Agência que concedeu, UF da agência e se é de demandas judiciais |
| `dim_cid` | `CID_COD` | CID, descrição, categoria de 3 caracteres e capítulo |
| `dim_idade` | `IDADE` | Faixa etária |
| `dim_perfil` | `PERFIL_ID` | Sexo, clientela, forma de filiação, ramo de atividade e escolaridade |

Medidas úteis para começar:

```DAX
Concessões = COUNTROWS ( fato_concessoes )
Valor médio (SM) = AVERAGE ( fato_concessoes[VALOR_SALARIOS_MINIMOS] )
Dias até o despacho (mediana) = MEDIAN ( fato_concessoes[DIAS_ATE_DESPACHO] )
```

Dicas:

- Use as colunas `*_ORDEM` em *Classificar por coluna* (faixa etária, escolaridade, grande grupo, categoria de despacho).
- `dim_uf` é a UF de residência do fato; `dim_municipio[UF]` é só um atributo do município. Para filtrar estado, use `dim_uf`.
- Toda chave sem informação aponta para uma linha "Não informado"; em `dim_cid`, benefícios que não são por incapacidade usam a chave `NA` ("Não se aplica"), como no painel.
- Para taxas por habitante, importe `dados/processados/populacao_uf.parquet` e ligue `dim_uf[UF]` a ela (uma linha por UF, ano e sexo; escolha o ano na medida).

## ❯ ᴄʀɪᴛéʀɪᴏs ᴇ ʟɪᴍɪᴛᴀçõᴇs

- **Grupo de benefício** é definido pelo código da espécie, que é estável; os nomes das espécies mudaram em 2026.
- **UF** é a de residência do beneficiário. Quando o INSS não informa o município (cerca de 7% dos casos), usa-se a UF da agência.
- **Taxas** usam a população estimada pelo IBGE para o ano de cada mês, repartida por sexo conforme o Censo 2022.
- **CID** só é analisado nos benefícios por incapacidade, auxílio-acidente e BPC à pessoa com deficiência. Fora do auxílio temporário o preenchimento é baixo (por exemplo, 79% dos auxílios-acidente vêm sem CID).
- **Escolaridade** foi unificada entre as duas nomenclaturas do INSS, mas não existe de jun/2024 a mai/2025 e vem vazia em 60% a 77% dos casos nos demais meses.
- **Tempo até o despacho** é contado a partir da data de início do benefício (DIB), que pode ser anterior ao pedido, como em decisões judiciais retroativas.

---

### ❯ ᴄᴏɴᴛᴀᴛᴏs ᴅᴏ ᴀᴜᴛᴏʀ :

<div>
<a href="https://www.linkedin.com/in/beckzaguiar/" target="_blank"><img loading="lazy" src="https://img.shields.io/badge/-LinkedIn-%230077B5?style=for-the-badge&logo=linkedin&logoColor=white" target="_blank"></a>
<a href = "mailto:beca.aguiar12@gmail.com"><img loading="lazy" src="https://img.shields.io/badge/Gmail-D14836?style=for-the-badge&logo=gmail&logoColor=white" target="_blank"></a>
<a href="https://www.instagram.com/b.eckz" target="_blank"><img loading="lazy" src="https://img.shields.io/badge/-Instagram-%23E4405F?style=for-the-badge&logo=instagram&logoColor=white" target="_blank"></a>
<a href="https://www.youtube.com/@beckzaguiar134/playlists" target="_blank"><img loading="lazy" src="https://img.shields.io/badge/YouTube-FF0000?style=for-the-badge&logo=youtube&logoColor=white" target="_blank"></a>  
</div>