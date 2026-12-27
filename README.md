# SaveBridge

Sincroniza os arquivos de progresso (saves) de jogos executados em APKs
Android recompilados (ports/recompilações, inclusive com origem em ROM) com
a versão correspondente do mesmo jogo na **Steam para Windows**.

> Um APK baseado em ROM pode ser suportado se o mesmo jogo tiver versão
> Steam e houver compatibilidade de dados ou conversão segura. Jogos sem
> versão Steam, consolas, emuladores como finalidade própria e outras
> lojas estão fora do âmbito.

## O que já funciona (v1.11.14 — automático)

- **Scanner Steam (Windows):** detecta a instalação (registro do Windows +
  caminhos comuns), lê `steamapps/libraryfolders.vdf`, enumera
  `appmanifest_*.acf` com App ID, nome, biblioteca e pasta; exporta JSON/CSV.
- **Catálogo local em SQLite:** jogos, associações Android ↔ Steam,
  histórico, backups, pareamentos e configurações.
- **Associação com confiança:** sugere correspondência por título/aliases,
  mostra a confiança e nunca associa silenciosamente em caso de ambiguidade.
- **Descoberta de saves no Windows:** Steam `userdata/<conta>/<appid>/remote`,
  Documents, Saved Games, AppData, LocalAppData, LocalLow e pasta do jogo —
  sempre como candidatos com motivo e confiança, para você confirmar.
- **Motor de sincronização seguro:** SHA-256, manifesto da última
  sincronização, conflito quando os dois lados mudaram (nunca decide só
  pela data), backup versionado antes de sobrescrever, substituição
  atômica, dry-run, restauração de backup e bloqueio se o jogo estiver aberto.
- **Adaptadores por jogo:** estrutura isolada/versionada + adaptador de
  cópia direta + análise local de amostras (ZIP, gzip, zlib, JSON, SQLite,
  entropia, prefixo/sufixo comuns). Conversão só é declarada validada
  depois de teste real — sem evidência, fica "experimental".
- **Companion Android (Kotlin):** acha o PC sozinho na rede, pareia com
  confirmação no PC, escaneia apps e pastas de save acessíveis e executa
  o envio/download com SHA-256 conferido, backup antes de sobrescrever e
  lixeira própria em vez de apagar. Sem root.
- **Rede local autenticada:** código de pareamento de uso único (5 min),
  token por aparelho (só o hash fica no banco), revogação de pareamentos,
  proteção contra path traversal e limite de tamanho. Sem cloud e sem
  Syncthing. Ver [docs/PROTOCOLO.md](docs/PROTOCOLO.md).

## Limitações honestas

- **Nenhum jogo específico está validado ainda.** Compatibilidade não é
  presumida pelo título: cada jogo precisa de perfil com caminhos reais e
  teste de ida e volta. O perfil em `profiles/` é fictício, só de exemplo.
- Saves em armazenamento privado de outro app Android são inacessíveis sem
  root ou exportação pelo próprio jogo. O companion usa a pasta que você
  autorizar via SAF; não recomendamos root como requisito.
- Não contornamos DRM, anti-cheat nem criptografia vinculada a conta.
  Save vinculado a ID/conta pode ser impossível de converter legitimamente.
- O transporte LAN é HTTP com token de pareamento na sua rede local
  (HTTPS é suportado passando certificado ao servidor). Não exponha a
  porta para a internet.

## Como usar (Windows)

### Pacote pronto (sem instalar Python)
Baixe `savebridge-v1.11.14-windows-pronto.zip`, extraia e abra
`SaveBridge.exe` (ou `SaveBridge.bat`). Ele já traz Python e PySide6
embutidos. O executável não tem assinatura digital, então o SmartScreen
pode avisar na primeira vez.

### A partir do código-fonte
```bat
scripts\instalar-dev.bat     :: cria .venv e instala dependências fixadas
scripts\executar.bat         :: abre a interface
scripts\testar.bat           :: roda os testes
scripts\compilar-exe.bat     :: gera dist\SaveBridge.exe via PyInstaller
```

### Linha de comando
```bat
python -m savebridge scan --export json --out jogos.json
python -m savebridge discover 123456
python -m savebridge analyze save-android.dat save-windows.dat
python -m savebridge sync "pasta-android" "pasta-windows" --dry-run
python -m savebridge serve
```

### Android
Instale o `savebridge-v1.7.0.apk` no celular (ou compile a pasta
`android/` no Android Studio, SDK 34+, JDK 17). Abra o SaveBridge nos dois,
na mesma rede Wi-Fi: o celular acha o PC sozinho, você confirma o
pareamento no PC uma vez e concede "acesso a todos os arquivos" no celular
uma vez. Depois é só apertar SINCRONIZAR — o programa acha a pasta de save
no PC e no celular sozinho. Se os dois saves estiverem diferentes, ele
pergunta qual vale (com backup do outro) em vez de decidir pela data.

## Estrutura

```
src/savebridge/   núcleo Python (steam, profiles, db, discovery, sync,
                  adapters, lan, cli, gui)
android/          companion Kotlin (SAF, pareamento, transferência)
profiles/         perfis JSON de exemplo (fictícios)
tests/            testes do núcleo (unittest, saves fictícios)
docs/             protocolo LAN e guia de adaptadores
scripts/          .bat de desenvolvimento, testes e build
```

## Segurança dos seus saves

- Backup versionado dos dois lados antes de qualquer escrita.
- Conflito nunca é resolvido automaticamente sem você escolher o lado.
- Escrita atômica com conferência de hash; se falhar, restaura o backup.
- Os saves permanecem nos seus aparelhos; nada é enviado para servidores.
- APKs e saves são tratados como arquivos não confiáveis: nada é executado.
