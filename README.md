# SaveBridge novo

Ele encontra a pasta do jogo no Android, encontra onde fica o save
no PC e sincroniza os dois. Recomeço do zero, dividido nas seis
partes combinadas, um módulo por parte:

| Parte | Módulo | O que faz |
|---|---|---|
| 1 | `savebridge/jogos.py` | Pesquisa pelas pastas de jogos dos dois lados: no PC, subpastas de `D:\SteamLibrary\steamapps\common`, `D:\Games` e `C:\Program Files (x86)\Steam\steamapps\common` (+ bibliotecas Steam e manifestos locais, sem login); no Android, pastas em `/sdcard`/`Download`/`Documents`/`Games` + pacotes de jogo/recompilado. App comum não entra na lista nem no log. Jogo nos dois lados casa pelo nome de pasta limpo/sigla e segue para o save; só num lado aparece como só-PC/só-Android e pula. |
| 2 | `savebridge/save_pc.py` | Save no PC: Steam `userdata/<conta>/<appid>/remote`, `Documents/Saved Games`, `Documents/My Games`, AppData e subpasta de save dentro da pasta do jogo. Raiz do jogo e pasta repetida (`Hades/Hades`) nunca são o save. |
| 3 | `savebridge/save_android.py` | Pasta base com nome/sigla do jogo no Android, depois o arquivo com o mesmo nome do save do PC dentro dela. Pasta com mais de 60 arquivos nunca é save. |
| 4 | `savebridge/substituir.py` | Fluxo em 4 passos, um de cada vez: 1) pergunta qual save vale (Android ou PC, com recomendação); 2) backup dentro da pasta de save de destino; 3) apaga o conteúdo do destino (menos os backups); 4) cola os arquivos do save escolhido. Nunca pasta dentro de pasta; hash conferido no fim. |
| 5 | `savebridge/atualizado.py` | Qual save parece mais atualizado: peso dos arquivos + quantidade + última modificação. Vira a recomendação da pergunta do passo 1; quem decide é sempre o usuário. |
| 6 | `savebridge/backup.py` | Backup dentro da pasta de save de destino (`backup-AAAAMMDD-HHMMSS`), no máximo 3 ali dentro, apagando o mais velho; pasta de backup nunca é save nem é apagada na limpeza. |

`savebridge/gui.py` é a interface simples: lista de jogos com
estado, botão **SINCRONIZAR**, linha de estado e log copiável.
Varredura e sincronização rodam fora da thread da janela.
`savebridge/adb.py` é só o transporte ADB usado pelas partes 1, 3 e 4.

## Rodar

```powershell
pip install -r requirements.txt
python run.py
```

O ADB precisa estar em `tools/adb.exe` (com `AdbWinApi.dll` e
`AdbWinUsbApi.dll` ao lado) no empacotamento para Windows. Conexão
por cabo USB ou pelo campo IP:porta da Depuração sem fio; o código
de pareamento é pedido uma vez e o endereço fica guardado para
reconectar sozinho.

Se existir um `android_apps.json` na pasta do programa
(`{"pacote": "Nome do jogo"}`), os nomes dos apps vêm dele; sem ele,
o programa tenta o `dumpsys` e o próprio pacote.

## Testes

```powershell
python -m unittest discover -s tests
```

Cobrem as partes 2, 3, 5 e 6 com pastas temporárias e ADB
simulado, mais casamento de nomes e substituição local.

## Limites honestos

- Sem root: save fechado dentro do app (`/data/data/...` ou arquivo
  selado) não é acessível e aparece como não encontrado.
- Ainda não testado no PC/celular reais nem empacotado para Windows.
- Sem app companion nem QR visual nesta versão: pareamento pelo
  campo de endereço + código, ou cabo.
