# SaveBridge 0.2 — Scanner de possíveis saves

## Objetivo

A versão 0.2 recebe o inventário Steam exportado pela versão 0.1 e procura ficheiros que possam corresponder a saves dos jogos instalados.

## Entrada

Por omissão, procura `savebridge-steam-library.json` na pasta principal. Também é possível indicar outro caminho:

```bat
run_scan.bat "D:\caminho\savebridge-steam-library.json"
```

## Localizações pesquisadas

- `Documents\My Games`
- `Saved Games`
- `Documents`
- `%APPDATA%` (Roaming)
- `%LOCALAPPDATA%` (Local)
- `%LOCALAPPDATA%\..\LocalLow`
- `Steam\userdata\<conta>\<AppID>\remote` (Steam Cloud)

Nas localizações gerais, procura diretórios cujo nome seja semelhante ao nome do jogo. A pesquisa é limitada em profundidade e quantidade para evitar uma varredura indiscriminada do disco.

## Saídas

- `savebridge-scan-results.json`: relatório completo.
- `savebridge-scan-results.csv`: tabela para abrir no Excel.

Cada candidato inclui App ID, jogo, caminho, extensão, tamanho, data de modificação UTC e SHA-256.

## Segurança e limitações

- O scanner é estritamente read-only em relação aos dados dos jogos.
- Não altera, move, renomeia, copia ou elimina saves.
- Apenas cria os relatórios JSON e CSV.
- Um ficheiro encontrado é classificado como **possível candidato**, não como save confirmado.
- A lista de extensões e nomes é heurística. Jogos podem guardar progresso em formatos ou locais não detetados.
- A pesquisa não entra indiscriminadamente em todas as pastas de instalação dos jogos.
- Os hashes permitem comparar ficheiros posteriormente, mas não demonstram compatibilidade entre formatos.

## Requisitos

Windows 10/11 e Python 3.11 ou superior. O scanner usa apenas a biblioteca padrão do Python; não necessita de instalar dependências adicionais.
