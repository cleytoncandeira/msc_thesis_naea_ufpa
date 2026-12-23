# Manutenção do Observatório RTRS

- Mantenha pipeline.py como única entrada pública. Toda etapa produtiva entra em runner.py e tem contrato de entrada, saída e falha.
- Na mesma mudança que substitui um fluxo, confira os consumidores e retire código, opções, dependências e instruções obsoletas. Migre testes úteis. Evite cópias numeradas e caminhos produtivos paralelos.
- Preserve fontes, revisões manuais, segredos locais e edições já geradas. Nunca faça limpeza automática dos dados. Use o histórico Git para recuperar código.
- Rode python -m unittest discover -s tests e compare a mesma entrada antes e depois. Documente diferenças por tabela. Uma nova regra de extração requer exemplos positivos, negativos e ambíguos.
- No escore documental, zero ou vazio após recuperação recebe SE (sem evidência de cumprimento) e −1 por posição. Mantenha SE separado de NC, preserve a marca de possível formulário vazio e não propague a penalidade aos indicadores sem revisão. Texto candidato não vale +1 automático.
