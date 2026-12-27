# Erros relatados pelo usuário (2026-12-27)

Registro dos problemas que o Estevão reportou testando no PC e no
celular reais, com causa encontrada e estado. Serve para revisão
externa (Claude Code / GPT) sem precisar reler os logs inteiros.

## Sincronização / pasta do save

1. **"Nao funcionou a sincronização"** — varredura apontava para a
   pasta do jogo inteiro (Hades_PC, 500 arquivos); pull trazia 0 e a
   trava de save incompleto impedia. Correção: estreitar para
   subpasta de save (v1.11.4) e filtrar por subpasta com nome
   save/saved/steamcloud/remote antes de listar (v1.11.5, sugestão
   do usuário).
2. **Pull voltava vazio (0 de N)** — conexão ADB caía entre a
   varredura e o clique. Correção: reconectar antes de trazer e
   tentar de novo (v1.11.6).
3. **"da como sincronizado mas o hades nao mudou"** — "Hades (PC
   nativo)" não casava com o Hades da Steam (título de uma palavra
   com enfeite de port) e caía em pc-saves vazia: sincronizava
   celular→pasta vazia. Correção: título limpo casa com a Steam
   (v1.11.8).
4. **Hades continuava em pc-saves** — o jogo não está instalado no
   PC (só Hades II), mas o save existe em
   `Documents\Saved Games\Hades`. Correção: jogo só do celular
   procura o save nas pastas comuns do Windows pelo nome antes de
   cair em pc-saves (v1.11.10).
5. **"ele apagou o save do celular e substituiu pelo do pc"** —
   estrutura desencontrada: celular `Saved Games/Hades/*`, PC
   `Saved Games/Hades` como pasta final; comparou `Hades/Profile1`
   com `Profile1`, lado do PC venceu e ainda levou sujeira
   `files/layouts/...` de rodada antiga. Backup dos dois lados
   existia. Correções: subpasta única vira a pasta do save
   (v1.11.11), pasta mais funda primeiro (v1.11.12) e filtro pelo
   nome do arquivo de save do PC, ex. `Profile1.sav` (v1.11.13,
   sugestão do usuário).
6. **Saint Seiya: saves apagados do celular** — pasta pc-saves da
   nova extração estava vazia e o manifesto antigo mandou apagar.
   Correção: lado vazio nunca apaga o save do outro (v1.11.11).
7. **FighterZ nunca sincroniza** — `etc2_cache.bin` (cache) falhava
   no pull e travava a rodada por ~2 min. Correção: cache fora da
   listagem (v1.11.11).

## Interface / feedback

8. **Sem feedback tátil no botão sincronizar** — pedido do usuário;
   vibração de toque do sistema não funcionava no aparelho dele,
   pulso único direto também não foi sentido. Estado: padrão
   repetido via VibratorManager + registro no log se tem vibrador /
   se falhou (app 1.10.6). **Ainda não confirmado pelo usuário.**
9. **Sem mensagem de sucesso/fracasso no celular** — pedido do
   usuário. Correção: PC publica resumo, app mostra texto + janela
   de resultado + vibração diferente (app 1.10.3/1.10.5).
   **Janela ainda não confirmada pelo usuário.**
10. **"o programa trava no pc enquanto faz a sincronização"** —
    pull/push rodavam na thread da tela. Correção: transferência
    fora da thread da tela (v1.11.11).
11. **"no celular diz que ta sincronizando, mas no pc nada mudou.
    Nao sei se a sincronizacao esta ativa ou nao"** — celular só
    sabia que pediu. Correção: PC publica estado "rodando" e o
    celular mostra a confirmação (v1.11.14 + app 1.10.7).

## Sugestões do usuário já implementadas

- Filtrar subpasta com nome "save"/"saved" e variações.
- Usar o caminho do save no PC como filtro no celular
  (`Documents\Saved Games\Hades` → `saved games/hades`).
- Filtrar pelo arquivo em si (`Profile1.sav`), não pela pasta.
- Feedback tátil e mensagem de sucesso/fracasso no celular.
- No máximo 3 backups por jogo/lado.
- Sincronizar mesmo sem o jogo instalado no PC.

## Em aberto

- Confirmar no aparelho: vibração, janela de resultado, progresso
  do Hades igual ao do PC depois da v1.11.13/1.11.14.
- Naruto Storm 4: save ainda não localizado no celular.
- Hades port antigo (`com.hades.port`): save selado em
  `pipelines.bin`, sem root não lê nem escreve (decisão do usuário:
  não comprometer a garantia).
- Dead Cells: save em `/data/data/...`, precisa de root.
