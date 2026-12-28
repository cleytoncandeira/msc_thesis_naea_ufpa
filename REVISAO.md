# Segunda leitura local

Instale requirements.txt no ambiente do projeto. Use pipeline.py --review-only para montar o painel parcial da edição atual. Acrescente --review-model qwen3:8b --review-limit 5 para consultar as primeiras cinco posições SE. O limite inclui acertos de cache. Sem limite, percorre a fila inteira. Execute uma revisão por edição de cada vez. Em pausa repita o mesmo comando. Os resultados completos ficam em Revisao_RTRS.html e os parciais em Revisao_RTRS.partial.html, dentro de full_review.

## Dados e retomada

- review.rtrs é privado. Contém JSON por linha comprimido com gzip, com cabeçalho [formato, assinatura, quantidade, perguntas por versão e critério] e uma linha por posição antes do modelo. O pipeline grava em temporário e substitui ao terminar. A retomada verifica CRC, quantidade e chaves, hashes dos CSVs e do código e inventário de caminhos, tamanhos e datas dos PDFs. Se trocar um PDF preservando esses atributos, retire o arquivo review.rtrs da pasta antes da retomada. --all sempre refaz a preparação.
- second_read_cache mantém respostas locais por pedido e modelo. Cada resposta nova válida é salva antes do avanço. Uma resposta tecnicamente inválida pode ser consultada de novo. O CSV parcial e o HTML são retratos periódicos, atualizados também em pausa controlada. O piloto limitado pode substituir o retrato parcial de uma execução maior. Preserve uma cópia se desejar comparar execuções.
- review.jsonl registra duração em ms, memória em MiB, origem da resposta e controle, sem trechos ou nomes. Há até três arquivos anteriores de 2 MiB. RTRS_MIN_FREE_MB exige memória disponível do sistema (padrão 512). RTRS_MAX_RSS_MB define um teto preventivo do processo Python (0 desativa). As verificações acontecem antes e depois da preparação e antes de chamadas novas. Não limitam a VRAM ou o processo Ollama. Ao atingir o limite durante a fila, libere memória e repita o comando.

## Interpretação e regressão

model_raw guarda a classe proposta. model_control explica o filtro e model_result traz a triagem. NC sem marcador explícito reconhecido ou com ressalvas vai para revisão. O filtro conservador pode reter achados genuínos. Mesmo com marcador, conferir critério, unidade, período e correção. Nenhum rótulo altera revised ou o escore.

Na comparação local sem Ollama, second_read.csv manteve as colunas anteriores nas 3.360 posições e acrescentou model_raw e model_control. second_scores.csv manteve as 261 linhas sem diferenças. Os testes simulam falha de memória, cache, interrupção e ingestão corrompida.
