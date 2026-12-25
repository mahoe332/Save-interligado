# Protocolo (v1)

HTTPS (TLS 1.2+) na porta 47821, com certificado autoassinado gerado no primeiro arranque. O telemóvel fixa a
impressão digital SHA-256 do certificado (QR, ou pelo menos 16 caracteres introduzidos à mão).

## Emparelhamento

`savebridge://pair?h=<ip>&p=<porta>&f=<sha256>&c=<código>`

`POST /v1/pair {code, name}` → `{device_id, token}`. O código tem 8 dígitos, um só uso, 5 minutos e 5
tentativas. O PC pede confirmação antes de emitir o token e guarda apenas o hash dele.

## Pedidos autenticados (`Authorization: Bearer <token>`)

| Pedido | Uso |
|---|---|
| `POST /v1/hello` | pastas autorizadas, aplicações, `games_closed` |
| `GET /v1/job` | espera até 20 s por uma tarefa |
| `POST /v1/blob/<id>` | enviar o conteúdo pedido por uma tarefa `read` |
| `GET /v1/blob/<id>` | obter o conteúdo de uma tarefa `write` |
| `POST /v1/result/<id>` | `{ok, error?, files?}` |

Tarefas: `list`, `read`, `write`, `delete` (só para anular a criação de um ficheiro numa reposição), sempre com
o identificador de uma pasta autorizada e um caminho relativo validado nos dois lados. Limite: 256 MiB por
ficheiro, 2000 ficheiros por pasta.
