# Adaptadores de conversão

Um adaptador resolve a incompatibilidade de formato de **um jogo**, em
versões declaradas. Sem evidência e sem teste, não há conversão: o perfil
fica como "conversão experimental" e o SaveBridge não declara sucesso só
porque o arquivo foi escrito.

## Ordem de investigação (opção A)

1. Adaptador existente e validado para aquele jogo/versão/plataformas.
2. Formato documentado ou ferramenta comunitária legítima.
3. Comparação de amostras fornecidas pelo usuário (local, sem upload):
   `python -m savebridge analyze save-android.dat save-windows.dat`
4. Identificação de contêineres, cabeçalhos, checksums, compressão.
5. Adaptador específico só com evidência suficiente e testes.
6. Validação do arquivo convertido antes de permitir a importação.

## O que um adaptador declara

Jogo e Steam App ID, package(s) Android, versões dos dois lados, formato
de origem/destino, padrões de arquivo, transformações, validações,
limitações, nível de confiança e estado de validação
(ver `AdapterInfo` em `src/savebridge/adapters.py`).

## Regras

- Nunca alterar o único exemplar do save (backup antes, sempre).
- Extensão igual não significa formato igual.
- Checksums, IDs de usuário, versão do jogo e criptografia são levados
  em conta — ignorá-los corrompe o save.
- Não contornar DRM, anti-cheat ou criptografia vinculada a conta.
  Se o save é vinculado a conta/ID, documente a limitação no perfil.
- Teste mínimo para validar: jogar e salvar no Android → sincronizar →
  abrir no Windows e conferir o progresso → salvar no Windows →
  sincronizar de volta → conferir no Android. Só então marque
  `validated: true` no perfil.
