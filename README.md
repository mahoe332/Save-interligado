# SaveBridge

Sincroniza saves entre jogos Android recompilados e as versões dos mesmos jogos na Steam para Windows,
pela rede local, sem cloud.

**Versão 0.9.0 (beta).** O núcleo tem testes automáticos com ficheiros fictícios. **Ainda não foi testado com
uma instalação Steam real, um telemóvel real ou um jogo real.** Faça uma cópia manual dos saves antes de experimentar.

## Instalar

Descarregue o `SaveBridge.exe` e o `app-debug.apk` nos artefactos do GitHub Actions (separador *Actions* →
execução `build`), ou compile:

```bat
setup_dev.bat      :: cria .venv (Python 3.11+ x64)
run.bat            :: abre a aplicação
build.bat          :: testes + dist\SaveBridge.exe
```

APK (JDK 17, Android SDK 35, Gradle 8.11):

```sh
gradle -p android assembleDebug
```

## Utilizar

1. **Biblioteca Steam → Procurar jogos.**
2. **Android → Emparelhar.** Permita o acesso na firewall do Windows só em redes privadas. No telemóvel, leia o
   QR com a câmara (ou introduza os dados) e compare a impressão digital. Confirme nos dois dispositivos.
3. No telemóvel: **Autorizar pasta de saves**, marque que os jogos estão fechados e toque em **Ligar**.
4. **Jogos associados → Novo:** escolha o jogo, a pasta Android e a pasta Windows.
5. **Sincronização → Analisar**, veja as diferenças e depois **Sincronizar**.
6. Confirme que o jogo abre o save nos dois lados antes de marcar o perfil como validado.

Linha de comandos: `run.bat scan`, `run.bat discover`, `run.bat compare a.sav b.sav`.

## Limitações conhecidas

- Não há nenhum conversor de formato: só cópia byte a byte. Ver [docs/ADAPTADORES.md](docs/ADAPTADORES.md).
- O Android não permite aceder a dados privados de outras aplicações, e o seletor de pastas do sistema recusa
  `Android/data` a partir do Android 11. O jogo tem de guardar ou exportar os saves para uma pasta acessível.
- Não é possível detetar se o jogo está aberto no Android; depende da confirmação do utilizador.
- A escrita no Android (SAF) troca nomes de ficheiros e não é estritamente atómica. Se for interrompida pode
  ficar um ficheiro `.sbold`; o backup está no PC.
- Ficheiros apagados não são propagados.
- Sem regras Steam Cloud do `appinfo.vdf`, sem base de dados comunitária (PCGamingWiki) e sem análise de APK.
  Os perfis importam-se e exportam-se em JSON; não há atualização online do catálogo.
- A sincronização automática só corre com as duas aplicações abertas e um perfil validado.
- O APK é uma compilação de depuração, sem assinatura de lançamento.
- O `.exe` não é assinado: o SmartScreen pode avisar.

Documentação: [arquitetura](docs/ARQUITETURA.md) · [protocolo](docs/PROTOCOLO.md) ·
[adaptadores](docs/ADAPTADORES.md) · [alterações](CHANGELOG.md)
