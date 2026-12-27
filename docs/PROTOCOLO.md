# Protocolo LAN do SaveBridge

Transporte na rede local (porta padrão **8765**), sem cloud. A interface
usa HTTPS com certificado próprio do PC, e o app fixa a impressão digital
no pareamento. Sem certificado (e no comando `serve`), cai para HTTP +
token — **não exponha a porta para a internet**.

## Pareamento

1. No Windows, o usuário clica em "Parear Android": o servidor gera um
   código de 6 dígitos, válido por 5 minutos e de uso único.
2. O Android envia `POST /pair` com `{"code", "device_id", "device_name"}`.
3. O servidor responde `{"token", "version"}`. Só o **hash SHA-256** do
   token fica gravado no SQLite do Windows.
4. Todas as chamadas seguintes levam os cabeçalhos `X-Device-Id` e
   `X-Token`. Sem token válido: `401`, nenhum arquivo é exposto.
5. Revogar: Configurações → "Revogar pareamentos Android" (Windows) ou
   "Desparear" (Android).

## Rotas

| Rota | Método | Auth | Descrição |
|---|---|---|---|
| `/status` | GET | não | nome/versão e se o pareamento está aberto |
| `/pair` | POST | código | troca o código pelo token do aparelho |
| `/apps` | POST | sim | companion reporta apps instalados (package, nome, versão) |
| `/files?path=` | GET | sim | lista arquivos da pasta espelho com tamanho e SHA-256 |
| `/download?path=` | GET | sim | baixa um arquivo (`X-Sha256` na resposta) |
| `/upload?path=` | POST | sim | envia um arquivo (`X-Sha256` obrigatório na prática; divergência = 422 e nada é gravado) |

## Regras de segurança

- Caminhos são relativos à pasta espelho e passam por saneamento:
  `..`, caminho absoluto e unidade (`C:`) são rejeitados.
- Tamanho máximo por arquivo: 512 MiB.
- Upload grava em arquivo temporário e substitui atomicamente.
- A decisão de sincronização (conflito, backup, direção) é do motor no
  Windows; o Android só transporta a pasta que o usuário autorizou via SAF.
