# Changelog

## 1.11.14 + app 1.10.7 — PC confirma que está sincronizando

- Ao começar, o PC publica "rodando"; o celular mostra que o PC
  confirmou e está trabalhando, em vez de só "sincronizando".

## 1.11.13 — filtro pelo arquivo de save

- Procura no celular o mesmo nome de arquivo do save do PC
  (Profile1.sav): a pasta onde ele está é o destino da
  sincronização, antes de qualquer filtro por pasta.

## 1.11.12 + app 1.10.6 — subpasta do jogo e vibração registrada

- Pasta de save mais funda primeiro (Saved Games/Hades, onde o
  jogo lê), sujeira files/layouts fora da sincronização.
- App vibra em padrão repetido via VibratorManager e registra no
  log se o aparelho tem vibrador ou se falhou.

## 1.11.11 + app 1.10.5 — correções da rodada do Hades

- Pasta do save no celular estreita para a subpasta única
  (Saved Games/Hades), alinhando com a pasta do PC.
- Lado vazio nunca apaga o save do outro (Saint Seiya).
- Cache etc2 não trava mais a transferência (FighterZ, 2 min).
- Trazer/devolver save roda fora da thread da tela: o programa
  não trava mais durante a sincronização.
- App: vibração mais forte e janela de resultado sucesso/fracasso.

## 1.11.10 — save do PC mesmo sem jogo instalado

- Hades não está instalado no PC (só o Hades II), então caía em
  pc-saves. Agora jogo só do celular procura primeiro o save nas
  pastas comuns do Windows pelo nome limpo
  (Documents/Saved Games/Hades) e sincroniza direto com ele.

## 1.11.9 + app 1.10.3 — resultado no celular

- PC publica o resumo da sincronização; o app aguarda e mostra
  sucesso/fracasso na tela, com vibração diferente para cada um.
  App 1.10.2 já tinha feedback tátil no botão.

## 1.11.8 — "Hades (PC nativo)" casa com o Hades da Steam

- Título de uma palavra com enfeite de port não casava e o jogo
  caía em pc-saves, sincronizando celular->pasta vazia. Agora casa
  com a Steam e o save do PC é o lado que vale.

## 1.11.7 — caminho do save no PC como filtro

- Para jogo PC nativo, o fim do caminho do save no PC
  (Documents/Saved Games/Hades) procura a mesma estrutura dentro
  da pasta do jogo no celular, antes do filtro por nome de save.

## 1.11.6 — reconecta ADB antes de trazer o save

- O estreitamento funcionou (Hades em user/Documents/Saved Games,
  Saint Seiya em files/saves), mas o pull voltava vazio: a conexão
  ADB caía entre a varredura e o clique. Agora reconecta antes de
  trazer e tenta de novo se a listagem vier vazia.

## 1.11.5 — filtro por pasta com nome de save

- Dentro da pasta do jogo, a varredura procura primeiro subpastas
  com save/saved/steamcloud/remote no nome e só lista dentro
  delas, em vez de enumerar o jogo inteiro.

## 1.11.4 — save dentro da pasta do jogo recompilado

- O log do teste mostrou a varredura apontando para a pasta do
  jogo inteiro (Hades_PC com 500 arquivos) e a transferência
  falhando. Agora ela estreita para a subpasta de save conhecida
  (Saved Games, saves, SteamCloud, steam/remote) e cache não
  conta nem viaja.

## 1.11.3 — proteção dos saves e da rede (app 1.10.1)

- Sincronização sem mudanças não cria backup (não empurra mais para fora
  o backup do save substituído).
- Envio incompleto do celular não sincroniza.
- Escolher um lado remove do outro os saves que sobraram (com backup).
- App fixa a identificação do PC no pareamento ("Esquecer este PC" para
  trocar) e só aceita pastas que ele mesmo achou.
- `cryptography` nas dependências (HTTPS ligado na instalação pelo código).
- Comandos ADB aceitam nomes com apóstrofo.

## 1.11.2 — no máximo 3 backups por jogo

- Backup dos dois lados continua antes de qualquer substituição,
  em backups/mobile e backups/pc. Retenção cai de 15 para 3
  cópias por jogo e lado; as mais antigas saem sozinhas.

## 1.11.1 — recompilado de PC × baseado em ROM

- Se os arquivos de save dos dois lados não têm nome nem extensão
  em comum, o programa avisa que pode ser jogo baseado em ROM
  (formato diferente) e pergunta antes de substituir.

## 1.11.0 — jogo do celular sincroniza mesmo sem PC instalado

- Varredura acha a pasta instalada do recompilado e onde está o
  save; sendo a versão de PC compilada, os arquivos são os mesmos
  e a substituição segue o critério do mais atualizado (conflito
  dos dois lados continua perguntado, com recomendação).
- Jogo que só existe no celular, ou sem pasta de save no PC ainda,
  sincroniza com SaveBridge/pc-saves/<jogo>: o save fica guardado
  no PC e entra quando o jogo for instalado/jogado.

## 1.10.8 — flags do app no registro

- run-as recusado (app não depurável). A varredura registra as
  flags do pacote para saber se backup pelo ADB é permitido —
  última porta sem root para obter amostra do pipelines.bin.

## 1.10.7 — teste run-as no jogo

- O pipelines.bin do Hades muda ao salvar: é ele que guarda o
  progresso. A varredura agora testa run-as (agir como o próprio
  app pelo ADB, possível em APK depurável) e registra o resultado.

## 1.10.6 — tamanho/data de tudo na pasta do jogo

- A varredura registra ls -la (tamanho, data, dono) de cada pasta
  casada, inclusive arquivos ilegíveis como o pipelines.bin do
  Hades, para testar se ele muda ao salvar no jogo.

## 1.10.5 — varredura registrada arquivo a arquivo

- O registro detalhado lista cada pasta casada e os arquivos
  encontrados nela, para comparar com o caso que funciona
  (Absolum) e ver onde Hades/Naruto divergem.
- Arquivo dentro de pasta savedata/savegames/saves conta como
  save mesmo sem extensão conhecida.

## 1.10.4 — pasta do recompilado pelo nome/sigla

- Confirmado pelo usuário: recompilado guarda o jogo e o save em
  pasta própria no armazenamento, ex. Download/DBFZ e
  /NARUTO STORM 4. A varredura superficial agora reconhece também
  a sigla do título (DBFZ = Dragon Ball FighterZ) e aprofunda
  nessas pastas.

## 1.10.3 — diagnóstico de onde o save realmente está

- Quando o save de um jogo casado não é achado, o registro detalhado
  agora traz: conteúdo das pastas do jogo, o .ini/.log dele (que
  costuma apontar onde ficam os arquivos data) e os arquivos com
  cara de save alterados nos últimos 14 dias em todo o aparelho,
  com data e tamanho. Jogar e salvar no aparelho e varrer de novo
  mostra o arquivo que acabou de mudar.

## 1.10.2 — varredura geral e superficial

- A procura do save não presume mais Android/data: varre de forma
  superficial os nomes das pastas de primeiro nível em /sdcard,
  Android/data, Android/obb, Documents, Download e Games, e só
  aprofunda na pasta cujo nome bate com o jogo (título da Steam ou
  pacote). Vale para nativo e recompilado.

## 1.10.1 — recompilados e nativos

- Busca de save também fora da pasta padrão, para jogos
  recompilados a partir de arquivo data (save junto dos arquivos
  do jogo): /sdcard/<pacote> e Android/obb/<pacote>, além de
  Android/data/<pacote> dos nativos. O registro detalhado lista
  esses lugares quando o save não é achado.

## 1.10.0 — varredura do aparelho refletida no PC

- App: botão "Varrer jogos e saves neste aparelho" — varre, mostra
  a lista e manda a varredura ao PC.
- PC: nova lista "Jogos varridos no celular/Odin" na tela inicial,
  com o jogo correspondente na Steam, o estado do save e o
  resultado da última sincronização de cada um (guardado entre
  aberturas).

## 1.9.3 — só sincroniza save de verdade

- Pasta do celular só conta como save se tiver arquivo com cara de
  save (.sav, .save, Save.bin, persistent...). O Hades port só tinha
  cache em files/ e foi dado como pronto; agora ele fica como "save
  não achado" e o registro mostra o conteúdo da pasta para achar
  onde o save realmente está. Bases novas de busca: Saved Games,
  Documents.
- Nome de port casa com o título completo da Steam: "Naruto Storm 4
  (PC nativo)" agora reconhece "NARUTO SHIPPUDEN: Ultimate Ninja
  STORM 4".

## 1.9.2 — reconhecer pelo nome e resumo da sincronização

- "Ver jogos neste aparelho" reconhece pelo nome: o PC manda os
  títulos da Steam e quem bate entra como jogo marcado "na sua
  Steam ✓", mesmo sem o Android marcar o app como jogo (o Hades
  port não marcava). O texto "sem pasta de save visível" virou
  explicação honesta: a pasta não é visível do app, o PC alcança
  pelo QR/cabo.
- Resumo no fim da sincronização, na tela e no registro: quais
  jogos sincronizaram com sucesso e quais não.
- Correção grave: save que não veio completo do celular não
  sincroniza mais (antes o espelho vazio fazia o PC sobrescrever o
  celular). pipelines.bin (cache, sem permissão de leitura) não
  conta mais como save.

## 1.9.1 — jogos no aparelho e falso "jogo aberto"

- App: botão "Ver jogos neste aparelho" escaneia e lista os jogos
  instalados com o estado do save de cada um (acessível, pasta
  bloqueada ou sem pasta visível). O relatório ao PC marca quais
  apps são jogos.
- PC: "jogo aberto" só bloqueia com processo de verdade rodando da
  pasta do jogo — a marca da Steam no registo fica presa depois de
  fechar e gerava falso positivo; e mesmo assim dá para seguir.
- Um app do celular não casa mais com dois jogos da Steam (Hades II
  pegava o app do Hades), e pedaço solto do package ("shadow") não
  casa com título longo.
- Busca ADB ignora .dll/.cache de emulação ao procurar o save.

## 1.9.0 — conversa criptografada (ideia do 0.9.0)

- PC e celular/Odin conversam por HTTPS com certificado próprio do
  PC; o app fixa a impressão digital (SHA-256) anunciada na
  descoberta e só aceita falar com esse PC. A forma curta da
  impressão aparece no registro dos dois lados para conferir.
- Atualize os dois lados juntos (PC e app). Se a criptografia não
  puder ligar, o programa avisa no registro e segue na rede local.

## 1.8.1 — comparação com o SaveBridge 0.9.0

- Deteção de jogo aberto reforçada com a marca "Running" que a
  própria Steam grava no registo do Windows (ideia aproveitada do
  projeto 0.9.0 enviado pelo usuário), além da lista de processos.

## 1.8.0 — varredura de melhorias

- Jogo aberto no PC bloqueia a sincronização com aviso claro (trocar
  o save com o jogo aberto pode fazer ele sobrescrever ao fechar).
- Se nem todos os arquivos vierem do celular/Odin, aquele jogo não
  sincroniza com save incompleto; se nem todos voltarem, o programa
  avisa em vez de declarar sucesso.
- Backups com retenção: ficam as 15 cópias mais recentes por jogo e
  lado (mobile/pc), as antigas saem sozinhas.
- Aba Cópias de segurança com rótulos legíveis (📱/💻 jogo — data) e
  botão para abrir a pasta de backups.
- Cache de busca ADB limpo após sincronizar, para a próxima leitura
  ver os arquivos novos.
- Binários do ADB fora do repositório (continuam no zip pronto).

## 1.7.1 — scan antes do teste no Odin Portal 2

- Correção: os backups agora caem de verdade dentro da pasta do
  programa (`SaveBridge/backups/mobile|pc/<jogo>/<data>`); na 1.7.0
  iam para `%APPDATA%\SaveBridge\backups`, onde ninguém procuraria.
  Se a pasta do programa não for gravável, volta para a pasta de dados.
- Correção: a aba "Cópias de segurança" lista cada cópia
  (mobile/pc → jogo → data); antes mostrava só as pastas mobile e pc.
- Celular/Odin: tela inteira rolável e girar a tela não recria o app
  (paisagem no Odin Portal 2 sem cortar os botões nem reconectar).

## 1.7.0 — visual novo, save mais avançado e backups organizados

- Slay the Princess e Absolum validados pelo usuário (2026-12-25):
  sincronizou e funcionou perfeitamente nos dois lados.
- Interface nova nos dois lados: tema escuro azul-marinho, cartões
  arredondados com degradê, botão verde em degradê, fonte maior e
  contraste alto (PC e celular combinando).
- Qual save está mais avançado: análise por sinais do próprio save
  (Ren'Py: slots manuais + tamanho do persistent; genérico: arquivos
  de save e tamanho; data só como desempate fraco). Na pergunta
  "qual save vale?", o programa mostra os dois lados e recomenda um —
  a decisão continua da pessoa, nunca só pela data.
- Backups do save substituído organizados dentro da pasta do
  programa no PC: `backups/mobile/<jogo>/<data>` e
  `backups/pc/<jogo>/<data>`.

## 1.6.1 — Absolum pronto e save sem mistura

- Absolum ficou "ambíguo" porque a pasta `userdata/<conta>/1904480`
  da Steam (sem `remote`) empatava com a pasta real do save; ela
  agora vale bem menos e o Absolum fica pronto.
- Se a sincronização fosse misturar arquivos dos dois lados (foi o
  caso do Slay: saves do celular + `persistent` do PC, o que pode
  parecer save corrompido no jogo), o programa pergunta qual lado
  vale e copia o conjunto inteiro daquele lado. Backup dos dois
  lados continua antes de qualquer troca.
- Falhas ao trazer arquivo pelo ADB entram no log detalhado.

## 1.6.0 — os dois jogos prontos

- Log real de 2026-12-25: o ADB achou o save dos dois jogos —
  Slay the Princess em `files/saves/*.save` e Absolum em
  `files/GuardCrushGames/Absolum/Save.bin`. A busca agora aponta para
  essa subpasta exata, sem sincronizar o resto do jogo (ex.: o
  `data.rpa` do Ren'Py).
- A descoberta no PC não confunde mais a própria pasta do SaveBridge
  (espelho) com save do jogo, e pasta de demo/festival
  (`..._Next_Fest`) vale menos que a do jogo completo — era isso que
  deixava os dois jogos "ambíguos" com 0 prontos.
- Perfis dos dois jogos atualizados com os caminhos reais.

## 1.5.2 — correção do erro e da varredura ADB

- Erro do log do usuário corrigido: nome de arquivo com caractere fora
  do UTF-8 derrubava a leitura do ADB (`stdout` nulo). Saída agora é
  lida em bytes com substituição.
- A busca via ADB varria os 129 apps a cada relatório e travava a
  tela; agora só procura nos jogos casados com a Steam sem save
  acessível, com cache por pacote. Se não achar, o log detalhado traz
  a listagem da pasta do jogo para vermos onde o save está.
- Lista de jogos da Steam só entra no log uma vez por abertura.

## 1.5.1 — botão de sincronizar sempre responde

- Apertar SINCRONIZAR nunca mais fica em silêncio: erro vira aviso na
  tela e registro detalhado, sincronização travada há mais de 4 min é
  destravada, e se o jogo estiver bloqueado o botão abre direto a
  janela de ligar o celular (QR uma vez ou cabo) e continua sozinho
  depois de conectar.
- Celular: removido o botão "Autorizar pasta de um jogo", que o
  Android não deixa usar para `Android/data` — no lugar, um aviso
  apontando para o botão certo no PC.

## 1.5.0 — reconecta sozinho, QR é uma vez só

- O pareamento por QR (ou a autorização do cabo) é uma vez só: a chave
  fica guardada no PC. A partir daí o programa reconecta sozinho em
  segundo plano sempre que a Depuração sem fio estiver ligada ou o
  cabo estiver ligado — ao abrir, a cada ~15s enquanto houver jogo
  bloqueado, e ao apertar SINCRONIZAR. Sem QR de novo, sem digitar
  endereço.
- Limite honesto registrado: não existe "acesso mais profundo natural"
  para um app comum ler a pasta de outro app — o Android isola cada
  app de propósito. As únicas vias são o canal de depuração (este),
  root (não recomendado) ou o próprio jogo exportar/nuvem.

## 1.4.1 — conexão ADB depois do pareamento

- No aparelho do usuário o QR pareou, mas a janela ficou em "Pareado.
  Conectando…": o celular não anunciou o serviço de conexão (ou ele
  falhou em silêncio). Agora a janela diz o que está acontecendo,
  continua tentando por 5 minutos, pede para manter a tela da
  Depuração sem fio aberta e oferece campo manual: digitar o endereço
  IP:porta dessa tela e apertar Conectar.

## 1.4.0 — ligação por QR code ou cabo (ADB) para pasta bloqueada

- O seletor de pastas do Android também não deixa autorizar
  `Android/data` (confirmado no aparelho do usuário). Novo caminho, o
  mesmo do Arquivos do Android: botão "Ligar celular por QR code ou
  cabo" no PC. Ele mostra um QR code; o usuário lê em Depuração sem fio
  → Parear dispositivo com QR code e o programa pareia/conecta sozinho
  (mDNS + ADB embutido). Cabo USB também é detectado sozinho.
- Com o celular ligado por ADB, jogos casados com pasta bloqueada
  ganham o save direto de `/sdcard/Android/data/<pacote>/files`:
  baixar para o espelho, sincronizar com backup dos dois lados e
  devolver com cópia de segurança da pasta inteira no celular antes de
  trocar qualquer arquivo. Sem root, sem tocar em pasta privada.
- QR gerado com a biblioteca segno (MIT, em `src/vendor/`).

## 1.3.0 — pasta do jogo autorizada no celular + leitura da tela

- Diagnóstico do primeiro teste real (Xiaomi, Android 16): Absolum e
  Slay the Princess foram identificados no celular, mas nenhum tinha
  pasta de save legível — o Android bloqueia `Android/data/<jogo>` mesmo
  com "acesso a todos os arquivos". Novo botão no celular, "Autorizar
  pasta de um jogo": o usuário escolhe a pasta daquele jogo uma vez no
  seletor do sistema e o SaveBridge passa a ler/escrever só ali (com
  cópia de segurança antes de trocar), sem root.
- O relatório do celular agora diz o estado da pasta de cada app
  (não existe / bloqueada / vazia / com arquivos) e o motivo na tela do
  PC indica o botão certo quando está bloqueada.
- Perfis dos dois jogos do teste: Slay the Princess (Ren'Py, pasta
  `%APPDATA%\RenPy\SlaythePrincess-1651597024` no PC, cópia direta por
  validar) e Absolum (progresso na nuvem do Google Play Games, sem
  transferência para a Steam segundo a editora — marcado como não
  validado, sem promessa).
- Falsos positivos removidos: WhatsApp/UC Browser não são mais "pasta
  de save" (mídia e logs filtrados, `Android/media` fora da busca),
  utilitários da Steam fora da lista e correspondência fraca abaixo de
  65% não polui mais a tela.
- Tema claro forçado com cores explícitas: no Windows em modo escuro o
  texto ficava branco em fundo branco. Fonte maior, contraste alto e
  tela inicial rolável (os botões não cobrem mais a lista).

## 1.2.0 — interface amigável (PC e celular)

- Tela inicial nova no PC: título em linguagem simples, passos 1-2-3 e
  três cartões de estado (jogos no PC, celular, pronto para sincronizar)
  que dizem em palavras o que falta. Botão verde grande
  "SINCRONIZAR AGORA", lista "Jogos que eu encontrei" com o estado de
  cada um em frase simples, e detalhes técnicos escondidos atrás de um
  botão (o registro continua gravando no arquivo).
- Abas renomeadas para linguagem do dia a dia (Meus jogos da Steam,
  Ligar um jogo na mão, Sincronizar na mão, Cópias de segurança) e
  botões sem jargão (nada de dry-run/backup/pareamento na tela inicial).
- Celular: passos numerados, cartão de estado grande ("Procurando o
  PC…", "Confirme no PC", "Ligado ao PC"), botão verde grande, botão de
  permissão que some depois de concedida e detalhes em letra menor no
  fim da tela.

## 1.1.2 — log detalhado para diagnóstico

- Arquivo `savebridge-detalhado.log` na pasta de dados, com hora em cada
  linha: abertura, jogos Steam, rede/pareamento, relatório completo do
  celular (aparelho, Android, permissão de arquivos, apps com pasta de
  save e arquivos, erros de leitura, registro do celular), estado de cada
  jogo, candidatos do PC, quase-correspondências de nome que foram
  recusadas e a leitura automática de por que deu 0 prontos.
- Botões "Copiar log detalhado" e "Abrir log detalhado" na tela inicial
  do PC; botão "Copiar registro (log)" no celular. O log nunca grava
  token nem conteúdo de save.
- Celular reporta também versão do Android/app, erros de leitura de
  pasta (permissão bloqueando) e procura em `Android/media/<pacote>`.
- Relatório do celular aceito até 16 MB (129+ apps com candidatos
  passavam perto do limite antigo de 1 MB).

## 1.1.1 — comparação com a v0.3 e aproveitamento do scanner dela

- A v0.3 foi aberta e comparada (com autorização): é o scanner read-only
  com Tkinter, progresso/cancelamento, relatórios JSON/CSV e confirmação
  manual de candidatos — sem Android, sem pareamento e sem sincronização.
  Nada dela substitui a v1.1.0, mas três ideias do scanner foram trazidas:
- Descoberta no PC mais funda: desce pela pasta da editora
  (`AppData/Local/<Editora>/<Jogo>`), reconhece o nome do jogo colado
  (`ExampleGame`), pasta com o AppID e `Documents/My Games`, ignorando
  caches/logs e com limite de pastas visitadas para não travar.
- Decisões manuais salvas vencem a heurística: associação confirmada e
  pasta do PC confirmada são respeitadas em toda nova análise.
- Botão "Importar perfis da v0.3" na aba Jogos associados: lê o
  `savebridge-profiles.json` dela e traz jogo, package e pasta confirmada
  (a confirmação vale para o caminho; o formato continua por validar).
- 22 testes do núcleo passando.

## 1.1.0 — automático: só apertar SINCRONIZAR

- Windows abre já escaneando a Steam e aguardando o celular na rede local
  (descoberta UDP; o celular acha o PC sozinho, sem digitar IP nem código).
- Pareamento com confirmação no PC na primeira vez; depois é automático.
- Android escaneia sozinho os apps instalados e as pastas de save
  acessíveis (`Android/data/<pacote>/files` e subpastas comuns), com a
  permissão "acesso a todos os arquivos" concedida uma vez. Pasta privada
  de outro app continua inacessível sem root/exportação — o app avisa.
- Correspondência automática Steam × Android por título e pelo nome do
  package, com confiança; ambiguidade nunca é adivinhada, aparece na lista
  com o motivo. Pasta de save do PC achada sozinha (Steam userdata,
  Documents, Saved Games, AppData, LocalLow); duas pastas fortes sem
  relação entre si viram pergunta, não chute.
- Botão SINCRONIZAR (no PC ou no celular) faz o ciclo inteiro: pede os
  saves ao celular, sincroniza com backup dos dois lados e devolve o
  resultado. Conflito (os dois lados diferentes) pergunta qual save vale —
  nunca decide pela data; o lado perdedor fica em backup. Arquivo que sai
  de um lado vai para a lixeira do SaveBridge no celular, nunca é apagado.
- 20 testes do núcleo passando (automatch, pareamento sem código, fila de
  trabalhos, backups próprios ignorados na varredura).

## 1.0.0 — primeira versão completa

- Scanner Steam: registro + caminhos comuns, `libraryfolders.vdf`
  (formatos novo e antigo), `appmanifest_*.acf`, exportação JSON/CSV.
- SQLite local: catálogo, associações, manifestos, histórico, backups,
  pareamentos e configurações.
- Perfis JSON versionados (schema 1) com estados de compatibilidade e
  correspondência Android ↔ Steam com confiança (sem associação silenciosa).
- Descoberta de saves no Windows (Steam userdata, Documents, Saved Games,
  AppData, LocalAppData, LocalLow, pasta do jogo) como candidatos.
- Motor de sincronização: SHA-256, manifesto, conflito real, backup
  versionado, escrita atômica, dry-run, restauração, bloqueio com jogo aberto.
- Adaptadores: estrutura + cópia direta + análise/comparação de amostras.
- Servidor LAN autenticado (pareamento por código de uso único, token por
  aparelho, anti-traversal, limite de tamanho) e cliente de referência.
- Interface PySide6 em pt-BR: Início, Biblioteca Steam, Jogos associados,
  Sincronização, Backups e Configurações. CLI completa.
- Companion Android em Kotlin: pareamento, lista de apps, pasta via SAF,
  envio/download com SHA-256.
- Testes do núcleo com saves fictícios; scripts .bat de dev/build.
