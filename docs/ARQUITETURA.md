# Arquitetura

| Pasta | Conteúdo |
|---|---|
| `savebridge/steam` | registo do Windows, `libraryfolders.vdf`, `appmanifest_*.acf` |
| `savebridge/discovery.py` | candidatos a saves, só leitura |
| `savebridge/profiles.py`, `db.py` | perfis JSON (esquema 1) e estado SQLite |
| `savebridge/sync` | plano a três vias, backups, escrita verificada, reposição |
| `savebridge/adapters` | contrato de conversão |
| `savebridge/net` | servidor HTTPS, emparelhamento, fila de tarefas |
| `savebridge/gui` | interface PySide6 |
| `android` | aplicação auxiliar em Kotlin |

## Regras de sincronização

O manifesto guarda o SHA-256 de cada lado na última sincronização. As datas nunca decidem.

- Só um lado mudou: copia para o outro.
- Mudaram os dois, ou são diferentes sem histórico: conflito; o utilizador escolhe.
- Apagado num lado: assinalado, nunca propagado.
- Um ficheiro de origem vazio nunca é copiado.
- Antes de escrever: origem e destino vão para `backups/perfil-N/<data>/`.
- Depois de escrever: o hash é verificado; se falhar, tudo o que foi escrito é reposto.
- Mudar a pasta, o dispositivo ou o adaptador invalida o manifesto.

Estado local: `%LOCALAPPDATA%\SaveBridge` (base de dados, certificado, backups). Os backups não são apagados
automaticamente.
