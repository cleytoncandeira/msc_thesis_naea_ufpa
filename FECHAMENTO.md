# Fechamento do estudo

Edição `20261223T113229163401Z`, painel de 30/12/2026. Só números agregados: nomes de fazendas e
trechos dos relatórios ficam nas tabelas locais.

## Pergunta

Os relatórios públicos de auditoria RTRS permitem verificar o que afirmam sobre desmatamento e fogo
nas fazendas certificadas?

## O que pode e o que não pode ser afirmado

Pode: o que os textos declaram, que provas citam, quantas fazendas se consegue localizar a partir
deles e onde o satélite registra algo que pede conferência.

Não pode: que houve infração, que a certificação causou ou evitou desmatamento, nem uma taxa de erro
das certificadoras. A leitura automática ainda não tem validação humana.

## Funil

| Nível | Etapa | n | Ficou pelo caminho |
|---|---|---:|---|
| Documento | distintos no acervo | 217 | |
| Documento | analisados | 211 | 6: sem bloco, fora do Brasil ou em branco |
| Auditoria | reconstituídas | 262 | |
| Auditoria | sem repetição | 257 | 5 publicadas em mais de um documento |
| Auditoria | versão do padrão com catálogo | 235 | 22 |
| Auditoria | com ano identificado | 225 | 10 |
| Auditoria | com coordenada (própria ou do mesmo certificado) | 197 | 28 |
| Auditoria | com imóvel do CAR e satélite | 197 | 0 |
| Filial × auditoria | identificadas | 1.499 | em 212 auditorias; 13 sem lista legível |
| Filial × auditoria | com nome lido | 1.393 | 106 só pela posição |
| Filial × auditoria | com coordenada | 1.204 | 295 sem posição no relatório |
| Filial × auditoria | com imóvel do CAR | 1.095 | 109 |
| Filial × auditoria | com PRODES medido | 1.094 | 1 |
| Imóvel | CAR distintos | 374 | |
| Imóvel | área compatível com o relatório (±25%) | 124 | 169 CAR menor, 11 maior, 28 sem correspondência, 42 sem área lida |

Perda por auditoria: `filiais_cobertura.csv`, coluna `motivo_da_perda`. Em 47 auditorias o relatório
informa o número de membros: 436 declarados, 310 nomes lidos; em 25 delas todos foram lidos.

## Critérios

**Leitura do texto** (`declarations.py`): regras sobre o trecho do critério 4.4 e do 4.2, completado
até o critério seguinte quando a página corta a frase. Cada classificação guarda a frase que a decidiu
(`declaracoes.csv`). É uma pergunta diferente da matriz C/NC/SE: a matriz mede se o critério inteiro
ficou demonstrado; aqui se lê só o que o texto afirma sobre conversão e sobre queima. A versão
anterior deste trabalho deixava como "não lido" a maior parte dos relatórios que declaravam
claramente não ter havido conversão ou queima: era limitação do leitor, não silêncio do relatório.

**Satélite**, dentro do imóvel do CAR que contém a coordenada citada:

- desmatamento: ao menos 6,25 ha no PRODES/INPE entre 2017 e o ano da auditoria;
- fogo: ao menos um foco de calor no ano da auditoria ou no anterior;
- CAR: cadastro atual; havendo sobreposição, o ativo de menor área.

A norma RTRS (indicador 4.4.2) não admite conversão de área natural depois de 3 de junho de 2016,
mesmo autorizada. O PRODES não diz se a área virou soja nem se pertence ao escopo auditado.

## Resultado 1: o que os relatórios dizem (225 auditorias)

| Desmatamento | Auditorias | % |
|---|---:|---:|
| Declara que não houve conversão | 158 | 70,2 |
| Reconhece conversão anterior a jun/2016 ou sem data | 30 | 13,3 |
| Só afirma conformidade, sem fatos | 24 | 10,7 |
| Registra não conformidade | 7 | 3,1 |
| Reconhece conversão após jun/2016 | 3 | 1,3 |
| Descreve o método sem concluir | 2 | 0,9 |
| Diz que não foi possível evidenciar | 1 | 0,4 |

| Fogo | Auditorias | % |
|---|---:|---:|
| Declara que não houve queima | 141 | 62,7 |
| Não menciona fogo | 75 | 33,3 |
| Só informa que queimar é proibido | 6 | 2,7 |
| Cita fogo sem concluir | 3 | 1,3 |

Nenhum trecho reconhece queima. O silêncio ou a falta de conclusão sobre fogo é maior nos relatórios
da versão 3.1 (69 de 147) que nos da 4.0 (9 de 78).

**O que o texto oferece para refazer a verificação do desmatamento:**

| Item citado | % das auditorias |
|---|---:|
| Imagens ou mapas | 85 |
| Ano das imagens | 73 |
| CAR | 21 |
| Nome do satélite | 15 |
| Mapa de áreas prioritárias da RTRS | 15 |
| Estudo de carbono | 8 |
| Visita de campo | 8 |
| Fonte pública (PRODES, MapBiomas, IBAMA, INPE) | 7 |
| Entrevista | 4 |
| Autorização de supressão | 4 |

- O trecho de desmatamento é idêntico ao de outra auditoria em 92 das 225 (41%).
- Das 141 negativas de queima, 70 não dizem em que se baseiam; 50 citam observação em campo, 26 norma
  ou placa, 19 entrevista ou relato e 18 satélite ou focos.
- 162 dos 217 documentos mencionam o CAR, mas só 3 imprimem códigos federais.

## Resultado 2: declaração x satélite

Só os casos em que o relatório declara que não houve. No desmatamento isso inclui os que reconhecem
abertura apenas anterior a junho de 2016, por isso são 183 auditorias e não 158 (27 delas sem
coordenada, restando 156). "Com sinal" é motivo para conferir.

| Unidade de análise | Desmatamento | Fogo |
|---|---:|---:|
| Auditoria (soma os imóveis citados) | 65 de 156 (41,7%) | 76 de 122 (62,3%) |
| Imóvel × ano de auditoria | 104 de 790 (13,2%) | 158 de 588 (26,9%) |
| Imóvel × ano, área compatível | 46 de 232 (19,8%) | 61 de 157 (38,9%) |
| Idem, só cadastro ativo | 43 de 223 (19,3%) | 57 de 153 (37,3%) |
| Imóvel distinto (algum ano) | 42 de 325 (12,9%) | 106 de 311 (34,1%) |

- A taxa por auditoria é maior porque cada auditoria reúne vários imóveis. Ao citar, dizer a unidade.
- Os 42 imóveis com desmatamento somam cerca de 10,6 mil ha (maior valor de cada um) e os 10 maiores
  concentram 87%. Por UF: MA 19, PI 6, BA 5, MT 5, GO 4, MG 2, SP 1.
- Há imóveis grandes cadastrados depois da auditoria ou não ativos: conferir um a um antes de citar.
- Foco de calor não distingue queima do produtor, incêndio acidental ou fogo vindo de fora.
- As demais classes têm poucos casos; a comparação entre elas não é conclusiva (`estudo_resultados.csv`).

## Resultado 3: antes, durante e depois (descritivo)

Todos os imóveis (entre parênteses, só área compatível).

| | Antes | Durante | Depois |
|---|---:|---:|---:|
| ha desmatados por mil ha/ano | 1,26 (0,98) | 1,48 (1,65) | 1,57 (1,93) |
| % de imóveis-ano com desmatamento | 6,0 (8,0) | 10,5 (14,8) | 8,0 (11,7) |
| focos por mil ha/ano | 0,15 (0,15) | 0,18 (0,20) | 0,15 (0,15) |

"Durante" vai da primeira à última auditoria lida. As fases comparam anos diferentes, sem descontar a
tendência regional e sem grupo de comparação: não sustenta efeito da certificação.

## Água (fora do núcleo)

Índices do Sentinel-2 em 5 km, 2019–2025, em 166 dos 410 locais de filiais com água visível. No mesmo
local, antes x durante, a turbidez subiu em 41 de 74 (cheia) e 42 de 74 (seca), e a clorofila em 52 de
74 (cheia) e 40 de 74 (seca). Sem calibração de campo nem grupo de comparação: usar só como limitação
ou agenda.

## Validação

Feito: testes automáticos; conferência por amostra de coordenadas contra o texto dos PDFs; revisão,
pelo assistente de IA que escreveu as regras, das frases que decidiram as classes de desmatamento.
**Isso não é validação independente**: as regras foram escritas olhando esses mesmos trechos.

Falta, e só pessoas podem fazer:

1. Dois leitores, sem ver um ao outro nem o gabarito, classificam os 120 trechos de
   `validacao_trechos.csv` (60 por tema, todas as classes). Instruções em `validacao_instrucoes.txt`.
2. Conferir no PDF os 50 vínculos fazenda × CAR de `validacao_imoveis.csv`.
3. Rodar `python pipeline.py --panel`: `concordancia.csv` traz percentual e Kappa entre os leitores e
   contra o programa.

Sugestão de regra, a fixar antes de olhar o resultado: Kappa leitor × programa abaixo de 0,6 em um
tema obriga a revisar as regras e sortear nova amostra.

## Limitações

1. Leitura automática de texto extraído de PDF, sem acurácia medida.
2. Nomes, posições e áreas das filiais lidos por programa; 250 dos 374 imóveis sem área compatível.
3. CAR é autodeclarado e de hoje; um ponto pode indicar sede ou escritório.
4. PRODES anual, sem legalidade, uso posterior ou recorte do escopo certificado.
5. Só auditorias publicadas e legíveis; não é amostra das fazendas certificadas.
6. Identidade, ano e versão reconstituídos por regra; o mesmo gestor aparece sob códigos diferentes.

## Próximos passos fora deste fechamento

- Legalidade das supressões: cruzar os imóveis com o MapBiomas Alerta (exige conta gratuita).
- Efeito da certificação: grupo de imóveis não certificados pareados.
- Usar os códigos de CAR impressos nos 3 relatórios que os trazem.

## Reproduzir

`atualizar_mapas.bat` (baixa o que falta e gera o painel) ou `python pipeline.py --panel`. Tabelas:
`estudo_funil.csv`, `estudo_resultados.csv`, `estudo_verificabilidade.csv`, `declaracoes.csv`,
`filiais*.csv`, na pasta indicada em `panel/LATEST` da edição. Amostras sorteadas por hash: não mudam
ao gerar o painel de novo.
