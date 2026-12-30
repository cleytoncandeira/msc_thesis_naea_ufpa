# Observatório RTRS

Base local para a pesquisa sobre certificação da soja e auditorias de produção responsável no NAEA/UFPA. Uma execução gera uma edição do banco DuckDB, as tabelas de rastreabilidade e um painel HTML que funciona offline. Os dados incorporados ao painel incluem nomes e trechos dos relatórios. Mantenha os resultados em ambiente privado até revisar sua divulgação.

## Fazendas e entorno

`atualizar_mapas.bat` (duplo clique no Windows) calcula o acervo, baixa a malha municipal (IBGE), o PRODES dos locais auditados (todos os biomas) e o NDVI (Sentinel-2), e gera painel e figuras. Os recortes em torno das coordenadas são enviados a esses serviços públicos. Itens com falha ficam como "sem dado"; rodar de novo completa. Sem o download, o painel mostra focos no Brasil todo e PRODES só na região do piloto.

## Acervo inteiro

`python pipeline.py --corpus` classifica todos os blocos, com identidade definida por regra (certificado, nome, datas). Saída em `corpus/` da edição, com a decisão de cada bloco em `identity.csv`. Não substitui o recorte revisado. Rode antes de `--panel` para preencher a aba Acervo inteiro.

## Executar no Windows

Use Python 3.12 e PowerShell na raiz do projeto. Se precisar criar o ambiente, execute `py -3.12 -m venv .venv` uma vez.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe .\pipeline.py
```

Por padrão a entrada é `outputs/extraction_v203`. A reprodução utiliza `pages.jsonl`, `rtrs_tables.zip` e `nc_registers.zip` da mesma extração. Quando faltam os ZIPs, a geração da geometria requer os PDFs nos caminhos registrados e, para as avaliações, `documents.csv`. Para trocar de corpus ou atualizar PDFs use a reconstrução completa. O modo padrão não monitora alterações dos originais.

```powershell
# Reconstruir a partir dos PDFs, incluindo a extração e a geometria
& .\.venv\Scripts\python.exe .\pipeline.py --pdfs .\data\external_data\audit_reports

# Reproduzir uma extração armazenada em outro diretório
& .\.venv\Scripts\python.exe .\pipeline.py --source .\minha_extracao

# Abrir a última edição válida, sem recalcular
& .\.venv\Scripts\python.exe .\pipeline.py --open
```

Para PDFs digitalizados, disponibilize o Tesseract com por, eng e spa. Confira o diagnóstico de OCR no resumo da extração. A análise de blocos requer pelo menos uma sequência completa reconhecida de 28 códigos. Relatórios fora desse padrão aparecem na cobertura quando há blocos no corpus.

## Resultados consolidados e fontes

```powershell
& .\.venv\Scripts\python.exe .\pipeline.py --verify-data
& .\.venv\Scripts\python.exe .\pipeline.py --results
```

`--results` lê a síntese publicada, confere os hashes e grava `results/<hash>/` na edição: `RESULTADOS.md`, `audits.csv`, `by_year.csv`, `criteria.csv`, `groups.csv`, `sensitivity.csv`, `checks.csv`, `se_review.csv` e `summary.json`. Não relê PDFs nem muda classificações. O indicador principal é o saldo observado entre C e NC, com a cobertura ao lado. SE fica fora do saldo. Auditorias com textos idênticos no mesmo ano e versão são contadas uma vez. Os painéis HTML anteriores ainda usam a convenção SE = −1. Camadas de dados em [data/README.md](data/README.md), agentes e regras de manutenção em [AGENTS.md](AGENTS.md).

## Painel e figuras

```powershell
.venv\Scripts\python.exe pipeline.py --panel
.venv\Scripts\python.exe -m pip install -r requirements-figures.txt
.venv\Scripts\python.exe pipeline.py --figures
```

`--panel` cobre os 5.570 municípios (soja mapeada e vegetação nativa do MapBiomas, focos do INPE), localiza as coordenadas citadas nas auditorias e traz as análises Sentinel-2 do piloto. Também recalcula soja, cobertura, focos e PRODES das fontes em `outputs/observatorio/territory_sources`, confere com a edição territorial anterior e grava um HTML autônomo (mapas interativos) em `panel/` na edição atual. `--figures` gera PNG, PDF e legendas em `figures/`. O painel cita grupos e coordenadas: não o publique.

## Estrutura

- `pipeline.py` lê os argumentos e chama `runner.build`. Use `--no-browser` para processamento em lote e `--output` para outro destino.
- `src/rtrs_pipeline/extract.py` e `extraction_v2.py` tratam leitura, hashes, OCR e geometria.
- `audit_blocks`, `audit_identity`, `audit_evidence` e `audit_cells` delimitam blocos e extraem textos.
- `audit_signals`, `audit_context`, `audit_events` e `audit_registers` identificam menções, referências e vínculos candidatos.
- `warehouse.py` verifica esquemas, chaves e cardinalidade antes de gerar o DuckDB e incorporar uma cópia dos dados de consulta em `dashboard.html`.

O programa publica em `outputs/observatorio/<edição UTC>/`. O ponteiro `LATEST` só muda após sucesso. Cada edição contém `rtrs.duckdb`, `Observatorio_RTRS.html`, `run.log`, `manifest.json`, contagens e intermediários. As revisões manuais devem ficar fora dos modelos gerados. A edição anterior permanece disponível. A execução com PDFs conserva os dados brutos extraídos em `outputs/observatorio/extraction`. Uma falha de leitura pode deixar essa extração para diagnóstico.

## Como ler a base

Selecione um critério ou uma gravidade no gráfico para filtrar a tabela. Os gráficos resumem todo o acervo. Nos detalhes de uma menção, os botões de associação permitem consultar as linhas correspondentes e voltar à evidência. O CSV exporta as colunas da lista filtrada, incluindo todas as páginas de resultados. Para análises completas use o banco.

| Tabela | Unidade e chave |
| --- | --- |
| documents, coverage | PDF pelo hash document_id. A visão coverage inclui os documentos sem bloco |
| blocks, identity_labels | Bloco candidato por block_id. Identidade, data e certificado são rótulos preliminares |
| evidence, signals | Uma posição por block_id e criterion_id |
| candidates | Uma menção selecionada por candidate_id |
| registers | Uma linha de origem por register_id, mesmo quando contém vários indicadores |
| matches | Associação candidata entre menção, indicador e linha |
| event_review | Visão expandida para conferência. Uma menção pode aparecer várias vezes |

```sql
SELECT pdf, blocks, positions, extracted FROM coverage ORDER BY blocks DESC;
SELECT criterion_id, count(*) AS mentions, count(DISTINCT wording_id) AS wording_positions
FROM candidates GROUP BY criterion_id ORDER BY mentions DESC;
SELECT level_terms, count(*) AS register_rows FROM registers GROUP BY level_terms;
```

Os nomes de organizações e propriedades são candidatos. Evite usá-los como chaves. A série completa de códigos não confirma uma auditoria efetivamente realizada. Texto repetido não permite decidir sozinho se houve reincidência. Uma ação declarada não comprova encerramento. A ausência da expressão NC não confirma conformidade. Escopo e gravidade podem divergir entre fontes. Preserve vínculos como hipóteses até validação independente. O painel não calcula taxas de infração.

## Testar e recuperar o histórico

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests
```

A linha atual substitui os protótipos de extração e as análises experimentais. O acervo completo anterior permanece em [arquivo-pre-plataforma](https://github.com/cleytoncandeira/msc_thesis_naea_ufpa/tree/arquivo-pre-plataforma), incluindo dados processados, notebooks, documentos e testes antigos. Para consultar sem trocar sua cópia de trabalho, use `git fetch origin` e `git worktree add --detach ..\rtrs_historico origin/arquivo-pre-plataforma`.

## Empresas e escore histórico

A seção Empresas permite explorar duas populações separadas. No acervo atual, a chave de nome remove espaços, pontuação, caixa e acentos. Homônimos podem coincidir. Grupos, fazendas e pessoas jurídicas não são intercambiáveis. O campo indirect conta nomes atribuídos a partir da capa. Blocos sem nome ou com rótulos inválidos permanecem na base com chave nula. Menções candidatas podem repetir um caso. O campo distinct_wording conta combinações de critério, texto e ordem da menção. A ausência de menção não recebe ponto positivo.

O escore da dissertação (pp. 24–25) agrega respostas por exigência demonstrada (+1) ou não demonstrada (−1). A tabela histórica vem de data/processed_data/brazil_rtrs_sentiment_analysis.csv no commit 934b2da80e541ba7e265573e0333c5b1b18bbc2d. A soma dos 28 campos daquele CSV diverge do escore arquivado pela contribuição do critério 1.1. Os resultados não reproduzem a distribuição publicada. A média por organização dá peso igual a cada linha do arquivo, sem ponderação por área. Não há imputação nem união automática com nomes do acervo atual.

O código lê o arquivo histórico diretamente do histórico Git, sem trocar de ramo. Em clone raso use git fetch origin arquivo-pre-plataforma e execute de novo. Se o histórico estiver indisponível, o painel atual funciona e a série antiga fica vazia. Tabelas exportadas ao lado do banco e em DuckDB: company_stats, company_criteria, org_map, historical_rows e historical_companies.

## Triagem de indicadores

A versão brasileira V4.0 foi usada como referência de comparação para 108 códigos de três níveis nos 28 critérios de produção. A unidade é o código, sem contar alíneas como pontos independentes. O teto de 135 pontos descrito na dissertação não foi reconciliado com essa unidade. Ver [interpretação brasileira V4.0, páginas 6 a 48](https://responsiblesoy.org/wp-content/uploads/2024/01/Interpretacao-Nacional-Brasileira-RTRS-Standard-Responsible-Soy-production-V4.0-22-2.pdf).

- indicator_catalog associa cada indicador ao critério e à fonte.
- block_version busca citações explícitas de versão da soja entre o fim do bloco anterior e a página inicial do bloco atual. Uma única versão citada é uma hipótese. Isso não resolve o país, a aplicabilidade nem a abrangência de cada exigência.
- indicator_screen aplica o catálogo apenas aos blocos com referência exclusiva a 4.0 nessa janela. Exige código citado no critério correspondente e exclui referências explicitamente sinalizadas como padrão grupal. Não há inferência de cumprimento por falta de texto nem atribuição de infração à empresa inteira.
- score_readiness mostra quantos códigos têm menção, linguagem de constatação e falta de texto no critério. Nenhuma dessas contagens é um escore de cumprimento.

## Contratos e manutenção

A aplicação é um monólito modular. Uma execução local publica uma edição completa. Separar serviços exigiria coordenar versões e falhas de rede sem benefício para esse processamento em lote. Para substituir o leitor, produza as entradas do modo --source e compare as tabelas com a mesma amostra. O restante independe da implementação do leitor.

O módulo domain concentra normalização e critérios. storage cuida da leitura e escrita de CSVs das etapas de evidência. history isola a série empresarial antiga. A auditoria experimental das respostas do Llama e a coluna legacy_code_present saíram do fluxo. Para consultar a rotina anterior, use um worktree separado no commit efdc6bc2a29a0fd0ea803059b052919e2b85cf8c.

quality exige exatamente uma linha de contexto e de evidência para cada combinação de bloco e critério. Duplicações e diferenças entre os conjuntos interrompem a publicação antes de atualizar LATEST. quality.json contabiliza documentos sem bloco separadamente. gaps.csv identifica PDF, bloco, página, linha e contexto das posições sem candidato. Importe criterion_id como texto. A leitura e a quantidade de tabelas referem-se à página do marcador. A resposta pode continuar em outra página.

- titulo_sem_resposta_isolada indica que a regra de abertura não isolou a resposta ou que o recorte atingiu page_limit.
- sem_tabela_detectada e sem_correspondencia distinguem a falta de geometria detectada de uma tabela sem célula associada.
- sem_letras inclui valores numéricos. multiplas_celulas indica mais de uma opção.
- suggestion_unvalidated sugere um início de resposta para conferência. O texto não alimenta o escore ou a classificação de NC.

## Recuperação e cadastro exploratório

Em gaps.csv, abertura busca o início de uma resposta em português ou espanhol. titulo_repetido exige o mesmo título normalizado para o mesmo critério em pelo menos dois outros PDFs com resposta previamente isolada. Somente blocos com limite de seção ou próximo marcador participam. Não há substituição do texto original. A tabela gap_review preserva os contextos no DuckDB. without_block.csv registra o escopo sugerido pela capa, menção a checklists e linhas do registro de NC, sem inventar posições de avaliação.

registry.csv tem uma linha por bloco. O código padronizado preserva os sufixos e zeros e uniformiza separadores. conflito significa mais de uma chave de nome para um código. Isso pode refletir grupos ou unidades distintas. suggested_key sugere um vínculo para blocos sem nome quando existe uma única chave observada para o código. Não há fusão automática.

company_coverage.csv agrega por grafia normalizada, incluindo uma linha residual sem nome. coverage_pct mede textos candidatos sobre posições. potential_pct inclui sugestões ainda não validadas. pending conta posições sem nenhum desses textos. mentions pode contar múltiplas referências ao mesmo evento. PDFs podem contribuir para vários nomes. Não some contagens distintas entre grupos. Importe códigos e critérios como texto.

## Análise por organização e escores

O mesmo pipeline gera os novos CSVs na pasta indicada por LATEST e tabelas no DuckDB. O painel HTML inclui triagem, escores e navegação até o trecho. Use Python 3.12 e os comandos da primeira seção.

1. spatial verifica posição das palavras, alinhamento, ordem e coincidência com o texto, ou uma célula única contendo código e resposta de auditoria. Em gaps.csv, bbox usa pontos PDF na página indicada. A sugestão pode ser parcial na quebra de página. A coluna origin de assessment.csv separa candidatos originais e sugestões.
2. profiles.csv marca possíveis formulários vazios por nome igual a zero, data ausente e zero textos candidatos. Eles permanecem no inventário. role_hint usa palavras no nome e não confirma a função jurídica. identity_pairs.csv compara grafias no mesmo certificado por inclusão e similaridade de caracteres de pelo menos 94% para chaves com nove ou mais caracteres. Nenhuma fusão automática.
3. norm_scope.csv e version_matrix.csv isolam versões e registram a origem da pista. O catálogo brasileiro 4.0 é apenas referência para os blocos com pista exclusiva 4.0. Versões antigas ficam separadas até comprovar equivalências. Não se presume jurisdição pela língua. Códigos iguais de versões diferentes não são tratados como requisitos equivalentes.
4. assessment.csv contém a classificação por regras e o texto. organization_screen.csv agrega por grafia e pista de versão sem os possíveis formulários vazios. Chave vazia é o resíduo sem identificação. flagged_positions conta posições originais com linguagem de constatação, pendência explícita ou redação negativa. Pode haver repetições. Não é incidência de infrações. Sinais mistos ficam separados.

### Decisões verificadas

Copie decision_template.csv para fora de outputs uma vez. Trabalhe em UTF-8 com vírgula e códigos como texto. Não altere block_id e indicator. Consulte review_indicators.csv e a fonte original. Preencha decision com C para cumprimento, NC para descumprimento, SE para ausência de evidência de cumprimento, NA para inaplicável ou U para indeterminado. Informe reviewer, source com página e justificativa, entity_id estável da unidade identificada e norm_confirmed igual a BR_SOJA_4.0 somente após conferir a norma e o escopo. Linhas totalmente em branco depois das chaves ficam pendentes.

```powershell
& .\.venv\Scripts\python.exe .\pipeline.py --decisions .\data\history\decisoes.csv --no-browser
```

A execução inclui o hash das decisões no manifesto. Duas decisões para a mesma chave, códigos fora do catálogo ou entidades conflitantes no bloco impedem publicação. Em block_scores.csv, U e decisões ausentes bloqueiam a nota. Se houver 108 decisões conclusivas e ao menos um item aplicável, balance = C menos NC menos SE e compliance_pct = 100 × C / (C + NC + SE). entity_scores.csv soma somente blocos completos, com peso igual por indicador aplicável. Verifique duplicações de auditorias antes de interpretar a série. Esta escala experimental não reproduz os 135 pontos da dissertação.

## Reconciliação das posições sem texto

Use a opção abaixo na raiz do projeto para conferir todos os zeros residuais nos originais. O diretório precisa conter os PDFs correspondentes, com os nomes da extração.

```powershell
& .\.venv\Scripts\python.exe .\pipeline.py --verify-pdfs .\data\external_data\audit_reports
```

O processo confere o SHA-256 do documento e relê o texto de cada retângulo marcado como zero. Havendo divergência, a edição não é publicada. Sem a opção, verified_zero_positions fica nulo. A checagem não avalia outros campos, imagens, aplicabilidade ou acurácia das respostas.

Em quality.json, potential_pct inclui sugestões, inclusive fragmentos datados. accounted_pct também inclui posições para as quais todas as células candidatas contêm apenas zero. O denominador contém 28 posições por bloco reconhecido. Não inclui relatórios sem bloco. residual_review.csv contém uma linha por posição ainda sem texto e residual_cells.csv traz seus recortes candidatos, inclusive duplicidades. Um zero recebe SE no escore documental. Nenhum desses procedimentos gera decisão de cumprimento.

As regras adicionais buscam a célula à direita do título, distinguem remissões internas de cabeçalhos e encerram o trecho antes de seções de custódia. O trecho datado pode cobrir só uma parte da auditoria. Consulte a página completa antes de usá-lo. Mudam gaps, company_coverage, assessment, organization_screen e version_matrix. Os textos originais e decisões permanecem preservados.

## Escore documental

criterion_scores.csv atribui SE e −1 uma vez por par bloco e critério quando há zero ou vazio após recuperação. documentary_scores.csv agrega esses pontos por bloco. Texto em análise fica pendente. O saldo parcial não representa a nota final. Os possíveis formulários vazios permanecem sinalizados, sem atribuição a uma empresa pelo simples fato de estarem no mesmo PDF. SE não incrementa a contagem de NCs. No escore por indicador, use SE somente para a exigência individual revisada. Não some as duas escalas.

## Triagem contextual integrada

A execução padrão gera um painel offline e tabelas no DuckDB. Os resultados locais contêm dados dos relatórios. Não envie o painel ou as bases ao Git.

- results.csv registra uma posição por bloco e critério, proposta, regra, trecho, revisão e classificação usada. As regras são locais e determinísticas. Para C exigem tema do critério, expressão de verificação e fonte na mesma frase, sem ressalvas detectadas. NC requer linguagem de constatação com controle de remissões e temporalidade. NA exige expressão explícita. SE vem de zero ou vazio. U indica abstenção, inclusive nos trechos recuperados ainda sem revisão. A cobertura linguística é maior em português. A triagem não verifica cada obrigação do padrão.
- screen_blocks, screen_companies, screen_criteria e screen_principles separam as versões. Valores unknown e mixed não estabelecem comparabilidade. Os blocos incluem possíveis formulários vazios. As demais visões os excluem. A visão de organizações também exclui nomes desconhecidos. Os nomes são agrupamentos por grafia. As linhas podem conter referências repetidas à mesma auditoria.
- O saldo parcial é C − NC − SE, com NA fora da escala. Os limites subtraem ou somam o número de U ao saldo. São cenários condicionais às classificações propostas. Não são intervalos de confiança. Uma classificação automática pode mudar após revisão. O percentual completo exige zero pendências e ao menos uma posição aplicável. Não use somas entre grupos de tamanhos diferentes como ranking.
- nc_summary separa gravidade e escopo dos registros extraídos. Linhas e redações não são eventos únicos. A classificação NC por critério usa outra unidade. Não some as duas fontes.
- review_groups reúne textos idênticos por versão, critério, origem e motivo para priorizar a revisão. Nenhuma decisão é replicada automaticamente.
- review_sample seleciona até três posições por proposta e critério em ordem determinística de hash. O arquivo omite o rótulo automático. É uma amostra para inspeção, sem estimativa representativa da precisão. review_metrics e review_check mostram concordância apenas nos itens revisados. Sem revisão, a concordância fica nula.

### Incorporar revisão por critério

Faça uma cópia de review_sample.csv em data/history/revisoes.csv. Para revisar posições adicionais use o mesmo esquema e os identificadores de results.csv. Edite decision (C, NC, NA, SE ou U), reviewer e justification. Use a fonte original para justificar a decisão. Salve em UTF-8, separado por vírgula. Linhas sem revisão são ignoradas. O identificador vincula bloco, critério, origem e texto. Alterações de texto tornam a revisão obsoleta. Uma revisão não pode transformar um zero em cumprimento. Preserve o arquivo acumulado e passe-o em cada execução.

```powershell
& .\.venv\Scripts\python.exe .\pipeline.py --reviews .\data\history\revisoes.csv --verify-pdfs .\data\external_data\audit_reports
```

A opção --decisions recebe exclusivamente a revisão por indicador e pode ser combinada com --reviews. Nenhuma proposta de critério é convertida automaticamente em decisão de indicador.

## Escopo e pendências

pending em screen_companies contabiliza posições com status U. O critério pode ser conhecido e ter texto sem decisão. pending_summary.csv detalha o motivo, a origem e a pista de versão no acervo completo. version_hint descreve a edição do padrão. scope_hint em register_rows.csv indica a seção do registro (produção, certificação grupal ou cadeia de custódia). severity em nc_summary descreve a gravidade registrada. São dimensões independentes.

audit_registers/scope_trace.csv mostra o escopo anterior, o novo, o método e a referência do cabeçalho por register_id. A busca usa a ordem de leitura do código no texto e cabeçalhos explícitos, com janela máxima de 12 páginas, interrompida por lacunas, seções novas ou encerramento. O mesmo código em contextos divergentes impede a recuperação automática. previous_page indica que a seção começou antes da página da linha. As inferências servem para triagem. Não validam eventos ou escores.

## Piloto local de interpretação de indicadores

Com Python 3.12, use a última edição do pipeline. A opção --pilot 0 prepara crosswalk.csv (108 códigos, dos quais cinco com perguntas de triagem) e model_inputs.csv sem chamar modelo. A fonte é a interpretação nacional brasileira da soja 4.0, páginas 33, 34 e 37. A relação entre 4.5.1 e 5.2 consta da norma. Os demais vínculos são hipóteses de busca temática. As perguntas são resumos para triagem, sujeitos à leitura integral da norma e à confirmação de jurisdição, unidade e período.

Apenas trechos originais de blocos com pista exclusiva 4.0 podem entrar. A chave do bloco impede cruzar documentos e blocos. Um bloco pode abranger várias fazendas e períodos. Verifique o alinhamento na revisão. A proposta não entra no escore. A checagem literal não prova a interpretação.

Com Ollama local em execução, use ollama pull qwen3:8b e depois python pipeline.py --pilot 5. O comando lê a última edição e limita novas chamadas ao servidor local. Repita para avançar em lotes. A opção --pilot 155 cobre até 155 novas chamadas. O cache na edição inclui a identidade do modelo e a requisição na chave. Respostas inválidas ficam em U e podem ser tentadas novamente. model_suggestions.csv contém propostas, justificativas e trechos citados. Compare com decisões independentes por indicador antes de promover qualquer proposta.

### Conferência do piloto

Com model_suggestions.csv existente, --pilot 0 também produz pilot_audit.csv sem chamar Ollama. O arquivo de entrada é preservado. Nos arquivos antigos, model_status mantém a proposta do modelo. status registra a saída após controles conservadores e control explica a regra aplicada. Nos arquivos antigos, justificativa pertence ao modelo original. Releia a evidência quando houver divergência. A comparação exige os textos da mesma edição. Guarde o CSV original antes de iniciar novas chamadas. A mudança de instruções invalida as chaves de cache do piloto anterior.

A guarda central do mapa é opcional. C exige marcadores textuais mínimos na citação principal. NC requer constatação explícita ligada ao código exato. Em 5.2.2, um relato de ausência de remoção ciliar pode gerar NA provisório, sujeito à verificação do histórico e de eventuais passivos. As regras são filtros linguísticos em português e podem errar. Nenhuma saída altera escores automaticamente. Os cinco casos usados no ajuste não são amostra independente de validação.

### Citações numeradas e falhas técnicas

O piloto apresenta frases P1, P2 etc. do critério principal e X1, X2 etc. do apoio. O modelo escolhe listas de IDs, e o programa recompõe as frases originais na ordem da fonte. selected_ids guarda a saída estruturada. Uma citação localizada não comprova a interpretação. As páginas são as dos marcadores, e o texto pode continuar em outra página.

Se control for erro_tecnico, model_status fica vazio e status fica U por segurança. Não conte essa linha como abstenção do modelo. Use --pilot 0 antes de rodar novamente para reclassificar erros antigos em pilot_audit.csv sem chamar o modelo. O pedido atualizado invalida o cache antigo. Antes de substituir um CSV com conteúdo diferente, o piloto guarda o anterior em model_cache/previous_<hash>.csv.

### Triagem por condições

Use `python pipeline.py --pilot 0` para exportar as 20 perguntas em condition_catalog.csv. Rode `python pipeline.py --pilot 10` para até dez chamadas novas, uma por bloco e indicador. Cada chamada responde várias perguntas. O modelo seleciona frases e responde sim, nao ou incerto. A omissão é incerta. model_conditions.csv registra model_answer e a resposta aceita em answer. Sem frase principal, a resposta vira incerto. Erros técnicos aparecem só em model_suggestions.csv. Relacione as duas tabelas por key.

Em model_suggestions.csv, model_status fica vazio. O Python gera justificativa e rule_status antes dos filtros. Consulte status e control depois dos filtros. Todas as condições precisam de sim para propor C. Uma negativa isolada não gera NC. A busca de NC exige vínculo textual direto com o código no trecho principal e pode perder outras formulações. Em 5.2.2, negativa de retirada com suporte explícito pode sugerir NA provisório. Revise o histórico antes de excluir do denominador. U significa indeterminado. Não some condições como se fossem indicadores. A regra de SE para vazios no escore do critério permanece independente.

### Retomada após interrupção do Ollama

Repita `python pipeline.py --pilot 155` na mesma edição e com o mesmo modelo. Cada resposta válida é salva imediatamente em model_cache. O contador recomeça em 1 e conta avaliações novas, excluindo cache e repetições de transporte. Cada avaliação admite uma segunda tentativa em caso de timeout ou falha de conexão. Se ambas falharem, model_suggestions.csv registra erro_tecnico e model_conditions.csv omite as condições desse item. O lote continua. Os dois CSVs são consolidados ao final. Uma nova execução tenta novamente os itens sem cache. A consulta inicial ao catálogo exige o Ollama disponível.

### Reavaliação das condições e histórico de NC

Com a mesma edição e model_suggestions.csv, execute `python pipeline.py --pilot 0`. Essa operação dispensa o Ollama e preserva os votos salvos. Havendo divergência entre o model_inputs.csv existente e as entradas reconstruídas, a reavaliação para antes de sobrescrever as entradas. A página indica o marcador do trecho. Confira a página exata no PDF.

- pilot_audit.csv guarda previous_status e status. confirmed conta respostas positivas com suporte textual após os filtros e components conta os componentes, excluindo o gatilho de retirada. Para 5.2.2, interprete a recuperação somente com trigger igual a sim. NA continua provisório.
- pilot_conditions.csv detalha reason. Uma citação cruzada isolada não confirma uma condição. Para vegetação em 4.5.1, recovered_id e recovered_text registram a recuperação de frase direta já citada em outra resposta da mesma avaliação. Os filtros lexicais em português podem perder paráfrases, traduções e relações entre frases.
- pilot_nc_mentions.csv guarda menções por bloco e critério nos trechos principais elegíveis. linkage distingue código explícito e hipótese temática. correction registra texto de correção e closure exige revisão. repeated_text identifica redação normalizada igual, sem estabelecer identidade do evento. Compare unidade, ano e auditoria antes de consolidar. O arquivo não substitui o registro geral de NC.

Na calibração de 155 avaliações, model_inputs permaneceu idêntico. As respostas aceitas passaram de 285/66/269 para 198/16/406 (sim/nao/incerto). As propostas passaram de 16/0/131/8 para 17/0/126/12 (C/NC/U/NA). Houve cinco menções históricas, três com texto normalizado igual. Estes números descrevem a amostra de ajuste. Não estimam acurácia. Use uma referência cega de outros relatórios, agrupando reaproveitamentos de texto e unidades antes de separar treino e validação. Nenhum peso ou escore foi alterado.

## Histórico documental de NC

A etapa 11 roda após o painel. Para reconstruir somente os CSVs da última edição use `python pipeline.py --nc-history`. A pasta nc_history é derivada e os arquivos derivados são substituídos. Mantenha revisões manuais fora dela. O comando usa os registros, indicadores, candidatos, identidades, cadastro, lista de documentos sem bloco e passagens da edição. Não chama Ollama. IDs de fonte repetidos e vínculos entre PDFs incompatíveis interrompem a execução.

- coverage.csv inclui PDFs sem sinais. Zero indica ausência de detecção no recorte extraído.
- sources.csv preserva linhas de tabela (table), candidatos narrativos (narrative) e menções de NC recuperadas nas passagens (mention). As três camadas se sobrepõem. Não some como ocorrências. Em texto, page é a página do marcador. Em tabela, a identificação do bloco anterior é uma hipótese. Campos hint não confirmam autoria, data ou unidade. Uma ação relatada não comprova encerramento.
- links.csv relaciona fontes pelo bloco e indicador, com checagem de escopo e nível quando disponível. O vínculo é provisório e pode ser múltiplo. Para contar linhas de tabela, use source_id de table antes de qualquer junção.
- repetitions.csv agrupa somente descrições de tabela normalizadas idênticas. same_context_hint exige coincidência dos campos preenchidos de fazenda, data, indicadores e escopo conhecido. Confirme a unidade e o ciclo no PDF. Nem datas distintas nem texto igual provam reincidência.

Na edição de referência com escopos revisados, 217 PDFs, 1.614 linhas de tabela e 869 candidatos originais foram preservados. Há 580 menções adicionais como camada de busca, 1.603 vínculos e 417 grupos de texto repetido. Não houve alteração dos escores. Contagens podem variar conforme a edição.

### Identidades e séries candidatas

A mesma etapa gera quatro tabelas adicionais em nc_history. As chaves são hipóteses de trabalho. Não representam cadastros oficiais. Os resultados são condicionados aos relatórios disponíveis e aos blocos anteriores associados às tabelas.

- events.csv usa somente linhas tabulares. O agrupamento entre PDFs exige igualdade de organização normalizada, fazenda individual, período textual com ano único, certificado (inclusive se ausente em ambos), escopo conhecido, conjunto de indicadores, gravidade, descrição e ação normalizadas. Se houver repetição dentro do mesmo PDF no grupo, todas ficam separadas. Dados insuficientes conservam uma linha por fonte. context_id facilita comparar nomes alternativos sem fundi-los. A chave do evento pode mudar com correções de identidade.
- event_sources.csv liga cada linha original a exatamente um grupo. Use source_id com sources.csv e event_id com events.csv. Menções e narrativas continuam separadas para não inflar contagens.
- company_candidates.csv reúne grupos por nome normalizado, excluindo nomes ausentes, inválidos ou conflitantes. Podem ser grupos de produtores. farm_id depende da organização. audit_id agrupa período e certificado dentro dessa organização. Confira os campos originais antes de atribuir responsabilidade.
- organization_year.csv conserva o conjunto de indicadores sem explodir registros com vários códigos. Exige ano candidato, organização e escopo conhecidos. first_observed_year e last_observed_year delimitam anos observados na série, não datas de abertura e encerramento. observed_years maior que um aponta repetição temática. Uma nova infração após encerramento comprovado exige evidências adicionais.

Comparação com os mesmos dados de referência: as 1.614 linhas ficaram em 1.409 grupos candidatos, 139 com múltiplas fontes, 289 com uma fonte e 981 incompletos. As 1.614 chaves de origem foram preservadas. Há 30 nomes normalizados, 149 chaves de unidade e 67 de auditoria. O painel anual contém 476 combinações com ano e representa 1.284 linhas. As demais ficam fora desse painel. Não usar essas quantidades como taxas de descumprimento ou ranking. A etapa não modifica escores.

### Painel local de não conformidades

A etapa 11 e `python pipeline.py --nc-history` geram nc_history/Observatorio_NC_RTRS.html. Abra o arquivo diretamente no navegador. Ele contém os textos e metadados locais. Filtros, busca e exportação funcionam sem servidor. Clique no número de fontes para ver as páginas, transcrições e ações relatadas. O CSV exportado traz uma linha por grupo selecionado. A busca considera todos os campos do grupo, inclusive os documentos de origem. Os gráficos mostram contagens de grupos e não taxas. O painel não abre os PDFs originais.

### Recuperação de nomes de fazendas

A etapa 11 gera identity_trace.csv por source_id. Preserva o cabeçalho original, a proposta, a regra e os motivos de revisão. O formato Fazenda seguido por dois pontos agora é aceito mesmo sem número. Uma menção literal única com padrões restritos de contexto pode sugerir uma fazenda em produção. Essas propostas (finding_review) nunca unem linhas de documentos diferentes. Nas linhas de produção sem cabeçalho, adjacent_headings relaciona pistas em tabelas das páginas imediatamente vizinhas do mesmo bloco e PDF. Não atribui a propriedade por proximidade. collective_scope indica que a necessidade de uma chave individual deve ser revista. A coluna resolution segue a definição estrita anterior.

Opcionalmente rode `python pipeline.py --identity-pilot 14` com Qwen local. O parâmetro limita novas chamadas. O modelo avalia somente o papel das menções literais. A saída identity_suggestions.csv permanece separada e não altera eventos ou escores. As respostas são reutilizadas por modelo e pedido. Reexecute após atualizar a base antes de usar sugestões antigas.

Na referência, 45 cabeçalhos foram recuperados. Das 14 propostas por menção, 11 permitiram formar chave provisória e três continuaram sem organização. O total incompleto caiu de 981 para 925. Das 56 saídas dessa categoria, 48 foram para fonte única e oito para revisão de repetição interna. Permanecem 1.614 linhas de origem e 1.409 agrupamentos. O número de chaves candidatas de fazendas passou de 149 para 156. Não houve validação independente ou alteração dos escores.

### Continuidade de tabelas

O comando `python pipeline.py --nc-history` também produz continuity.csv e page_breaks.csv. A primeira tabela separa as pistas de páginas vizinhas das menções literais. A segunda reúne pistas candidatas por última linha da página anterior. Confira no PDF o fim da página anterior, o começo da atual e a existência de mudança de unidade. Os arquivos são regenerados. Guarde decisões fora da pasta gerada.

O filtro exige mesmo documento, bloco e escopo de produção, página consecutiva, último registro em borda de tabela com cabeçalho individual, retomada na primeira ou segunda linha, mesma seção e alinhamento de colunas com tolerância de cinco pontos. Verifica o primeiro código de cada linha em ordem não decrescente. A tolerância é exploratória. Um cabeçalho não extraído pode interromper a continuidade real. O método não altera a atribuição da ocorrência. Campos vazios em contractor significam que o padrão textual não foi identificado. O alerta de grafia compara menções individuais próximas no mesmo bloco, de mesmo comprimento e com uma letra divergente.

Na referência, 209 de 370 pistas passaram pelos filtros em 87 pares de páginas e 26 PDFs. As 14 menções foram examinadas à parte, sete com divergência de grafia, uma com prestador citado e seis sem esses alertas. As nove tabelas CSV anteriores foram preservadas byte a byte. O painel inclui o filtro Revisão da unidade. As respostas do Qwen continuam separadas da atribuição automática.

### Conferência visual de tabelas

Use `python pipeline.py --nc-history --verify-pdfs .\data\external_data\audit_reports` para conferir a edição atual. A etapa 12 também roda na produção de uma edição com --verify-pdfs. Busca recursiva por SHA-256, inclusive quando o PDF mudou de nome. Os arquivos em nc_history são regenerados por essa opção. Sem a opção, trate resultados visuais preexistentes como uma execução anterior.

- page_checks.csv relaciona source_id aos testes do par de páginas. Um PDF ausente ou com hash divergente impede a proposta. O código verifica o cabeçalho anterior, inclusive centralizado, procura mudanças de unidade, confronta códigos e o início do texto nas células e mede as duas bordas verticais da descrição na imagem. Exige traços escuros em pelo menos 65% das amostras por borda, com tolerância de dois pixels a 72 dpi. Esses parâmetros são exploratórios. Um alerta em uma linha encaminha o par inteiro para revisão. A verificação de nomes usa apenas menções literais detectadas anteriormente.
- Conferencia_RTRS.html incorpora as páginas dos relatórios locais e destaca as linhas examinadas. Preserve o arquivo em ambiente privado. A galeria ordena primeiro as pendências. A indicação de suporte geométrico não confirma autoria, identidade da fazenda ou encerramento. Nenhuma decisão é gravada nos eventos.

A execução de referência confirmou o hash dos 26 PDFs e examinou 87 pares. Houve suporte geométrico em 84 pares (202 linhas). Um par apresentou conflito de nomes (cinco linhas) e dois ficaram abaixo do limiar de borda (duas linhas). As 209 linhas continuam candidatas e não alteram o total de identificações incompletas.

## Cobertura completa da edição local

Execute `python pipeline.py --all` depois de gerar a edição do Observatório. O comando usa LATEST e busca os originais em data/external_data/audit_reports. Use `--verify-pdfs PASTA` para outro diretório. Não exige Ollama. Recalcula nc_history e full_review na edição atual. Abra full_review/Observatorio_Cobertura_RTRS.html. Resultados e nomes ficam locais.

A conferência exige os hashes do inventário, os blocos de norm_scope e exatamente uma posição por bloco e critério. Erro interrompe a execução. Descarte saídas parciais da execução interrompida. A janela em versions.csv vai do fim do bloco anterior até o início do atual. A menção a versões diferentes exige revisão. A localização nacional é heurística. A coluna page de signals.csv aponta para o início do critério, não necessariamente para a frase.

- documents e positions preservam o inventário e os rótulos originais. SE vale −1 apenas no critério. U é indeterminado. NC permanece separado de SE.
- topics registra padrões, página e endereço da norma por versão. signals e topic_summary mostram referências numéricas ou dois padrões na mesma frase do critério. O código tem precedência. Negações também podem satisfazer a busca. Um sinal não valida cumprimento e a falta dele não gera NC.
- exploratory usa os dois catálogos como vocabulário em blocos com versão ou país pendente. Ignora o código numérico. A chave de pesquisa não atribui norma ao bloco. Há repetições entre catálogos. Não agregar a signals.
- organization_coverage agrupa nomes normalizados por situação cadastral, versão e rota. Chave vazia agrega pendências, sem constituir empresa. Contagens são de posições, sem deduplicar auditorias. identity_coverage mantém cada fonte de evento e registra propostas de fazenda sem alterar eventos.
- Na edição de 217 documentos, continuam 435 blocos e 12.180 posições, incluindo 87 SE. A releitura reduziu versões desconhecidas de 267 a 25. A busca por edição abrange 355 blocos, a exploratória cobre 77 e três possíveis formulários vazios ficam separados. As 1.614 fontes vinculadas aos eventos são preservadas. Não reutilize os rótulos do piloto quando a versão agora for mista.
- Para reproduzir os testes use `python -m unittest discover -s tests`. A validação de acurácia exige uma referência independente. Não use esta triagem para ranquear empresas.

## Leitura documental e registros cruzados

A opção --all acrescenta três tabelas em full_review. Requer a edição local e os PDFs originais. Não altera results.csv nem as decisões do pesquisador.

- semantic.csv mantém as 12.180 posições. Para U, prioriza registros de produção do bloco e ressalvas. Sem essas restrições e dentro da triagem por edição, distingue declaração literal de cumprimento correspondente ao código na versão 4.0 e proposta de comprovação documental da posse em 1.2. Para as duas propostas exige o trecho no PDF após normalização alfanumérica. source_pages lista todas as ocorrências, inclusive em outros blocos do mesmo PDF. A página do marcador permanece separada. Ocorrência textual não valida a interpretação.
- register_sources liga cada posição às linhas de nc_history/sources.csv por bloco sugerido e prefixo do indicador. matched conta achados com ao menos 25 caracteres alfanuméricos localizados na página indicada. A tabela pode tratar de auditoria anterior, outra fazenda ou correção posterior. Uma linha pode citar vários critérios. Não somar como eventos ou deduzir situação atual.
- semantic_queue.csv agrupa apenas U por texto com espaços normalizados, versão, rota, critério, proposta e referências de tabela. O PDF mostrado representa o grupo. Consulte todas as linhas pela review_key antes de decidir. A repetição não autoriza transferir decisão entre fazendas.
- semantic_organizations.csv agrega por nome candidato, situação de identidade, versão e rota. Chave vazia reúne vínculos pendentes. U_register e C_register destacam registros associados. declared e land são propostas dentro de U. Não constituem taxa de cumprimento.

Na edição de referência continuam 10.903 U. Há 524 U com achado de tabela localizado, 107 declarações e 47 propostas documentais distintas dessas 524 posições. Os dois casos C com tabela de NC requerem reconciliação temporal. A fila contém 5.358 grupos. Os testes automatizados verificam o comportamento do código, sem medir acurácia.


### Triagem temática, avaliação e identidades

Execute `python pipeline.py --all` com a edição apontada por LATEST e os PDFs originais. Use `--verify-pdfs` para indicar outro diretório dos originais. O comando confere os documentos pelo hash e produz as tabelas em full_review. Conserve as referências privadas fora do repositório e de full_review.

- component_review.csv contém perguntas por versão e indicador. A busca registra uma pista direta, apoio de critério relacionado no mesmo bloco ou ausência de pista. component_coverage.csv verifica a quantidade esperada por indicador. A etapa falha com chaves repetidas ou cobertura divergente.
- retrieval.csv registra os pares de termos da regra inicial e a busca ampliada no próprio critério. A ocorrência de um tema pode expressar descumprimento. Nenhum resultado substitui a decisão documental.
- blind_sample.csv seleciona até quatro itens por critério e versão fora do piloto, entre os casos de tema parcial. confirmation_blind.csv usa um trecho de 60 a 420 caracteres por PDF disponível, selecionado por ordenação de hashes, excluindo os PDFs do piloto e da calibração e os textos normalizados iguais. Formulações semelhantes ainda podem aparecer. As amostras não são representativas da população.
- Para medir recuperação temática, avalie a presença de informação substantiva sobre o tema, inclusive negativa. A menção genérica ou a numeração são insuficientes. Preserve item e as outras colunas, preencha reference com sim, nao ou incerto, reviewer com o identificador e basis com o motivo. Salve apenas linhas preenchidas em UTF-8, separadas por vírgula. A segunda amostra deve permanecer oculta durante o ajuste. A validação científica de cumprimento requer adjudicação independente e conferência da norma, fonte, unidade, aplicabilidade e período.
- Use `python pipeline.py --all --reference CAMINHO_1 --confirmation CAMINHO_2`. Ambos os arquivos são opcionais. A execução recusa chaves estranhas ou repetidas. sample_diagnostics.csv informa as decisões por item. diagnostics.csv separa amostra, verificacao e registro. Incertos ficam fora do cálculo. evidence.validation no resumo mantém a comparação original da primeira amostra.
- register_test.csv usa textos de achados do recorte, sem códigos de três níveis. Dado o critério e a versão, compara cada indicador com os códigos extraídos. A combinação de texto normalizado, versão e critério reúne as etiquetas observadas. O método híbrido inclui sugestões do vizinho com maior coeficiente de Dice entre conjuntos de sequências de quatro caracteres, a partir de 0,24 e abaixo de 0,80. Exclui o próprio texto e PDFs compartilhados. O registro pode ter omissões. O ensaio não mede recuperação de todos os achados nos documentos.
- extended_profiles.csv conserva todos os blocos. O recorte base fica separado de certificado e data com nome conflitante, cabeçalho do bloco e contexto inicial do PDF. observations.csv reconcilia critérios por chave documental, sinalizando coincidências de nome, data e versão entre chaves. Nos cabeçalhos recuperados, a chave é específica do bloco. Não some as linhas como empresas ou auditorias únicas. event_links.csv exige uma única chave entre as fontes de cada evento. Verifique a coluna reason nas exceções.
- Os resultados adicionais não reescrevem escores, decisões ou o recorte principal. Execute `python -m unittest discover -s tests` para testar o fluxo.

### Séries, escores e perfis

A execução `python pipeline.py --all` também gera Estatisticas_RTRS.html e oito tabelas CSV em full_review/analytics. O painel de cobertura abre a análise por link relativo. O módulo usa apenas a biblioteca padrão do Python e opera localmente. Requer units, unit_criteria e event_links. A execução rejeita divergências de chaves, grades incompletas e contagens de eventos incompatíveis.

O recorte base utiliza uma posição por chave de auditoria candidata e critério. Pontos = C − NC − SE. O escore é o saldo por cem posições classificadas. U fica indeterminado e NA sai da base aplicável. O painel explicita cobertura, limites extremos, intervalos bootstrap por nome, comparação de anos adjacentes e sensibilidade à retirada de cada critério. O ano pertence ao bloco associado. As datas dos fatos e o ano do bloco podem divergir.

Os registros de produção são contados uma vez por evento e critério mencionado e fracionados entre princípios distintos nas correlações e perfis. Perfis de Ward usam a composição entre nomes com eventos. As correlações de Spearman usam contagens fracionadas por auditoria e permutação bilateral, com Holm nos dois recortes principais. Os dois filtros adicionais avaliam sensibilidade descritiva. Ausência de evento, identidade jurídica, reincidência e classificação de cumprimento exigem verificação própria. O painel não modifica os escores existentes.

## Coordenadas dos relatórios

Lidas em graus-minutos-segundos ou decimais, com ou sem hemisfério, inclusive nas tabelas de
unidades de certificados em grupo (`coordinates.py`). Quando latitude e longitude vêm separadas
por outras colunas, o ponto só vale se o relatório escreve o município onde ele cai. Coordenadas
impossíveis (ex.: 73 minutos) são recusadas, não corrigidas.

## Regra x evidência

A página `Confronto.html`, na pasta do painel, apresenta a comparação (uso local).
O veredito do certificado vale para todas as unidades do grupo: `confronto_imoveis.csv` o repete
em cada imóvel, com o satélite daquele imóvel. Isso é atribuição do certificado, não verificação
de campo, porque o certificador visita uma amostra das fazendas. Auditoria sem coordenada própria
usa os imóveis de outra auditoria do mesmo certificado e fica marcada como `emprestada`.

`filiais.csv` lista as fazendas pelo nome, como escritas nas tabelas de unidades, com o que diz o
relatório que ampara cada uma; `filiais_cobertura.csv` compara, por auditoria, os membros que o
relatório declara com os nomes lidos e localizados. A leitura dos nomes é automática e incompleta:
confira no PDF antes de citar. O `Confronto.html` abre na visão por filial, com filtro por grupo e busca
por nome; a visão por auditoria continua disponível.

`Analise_filiais.html` e `filiais_imoveis.csv` analisam um imóvel do CAR por linha: confere a área do CAR com a
escrita no relatório e separa desmatamento e fogo em antes, durante e depois das auditorias.

`atualizar_agua.bat` baixa do Sentinel-2 a água visível num raio de 5 km de cada local e gera
`Analise_agua.html`. São índices ópticos (turbidez e clorofila) em rios e reservatórios largos, sem
calibração de campo: não medem agrotóxico, nutriente, coliforme nem água subterrânea.
Para desmatamento (critério 4.4) e fogo (indicador 4.2.1) compara o que o relatório **declara**
(`declarations.py`) com o PRODES (≥ 6,25 ha desde 2017) e os focos de calor dentro do imóvel do CAR
que contém a coordenada citada. Isso é diferente da classe C/NC/SE da matriz, que mede se o critério
inteiro ficou demonstrado. O CAR é o atual do SICAR, não o do ano auditado. Divergência não é prova
de infração.

## Fechamento do estudo

[FECHAMENTO.md](FECHAMENTO.md) reúne pergunta, funis, critérios, resultados e limites. A pasta do
painel traz as tabelas correspondentes (`estudo_*.csv`, `declaracoes.csv`) e as planilhas de
validação humana (`validacao_*.csv`, `validacao_instrucoes.txt`). As planilhas preenchidas vão em
`outputs/observatorio/validacao/leitor_NOME.csv`; rode `python pipeline.py --panel` e a concordância
sai em `concordancia.csv`.
