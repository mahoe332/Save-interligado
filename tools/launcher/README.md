# Lançador do pacote pronto

`main.go` compila o `SaveBridge.exe` do pacote
`savebridge-v1.0.0-windows-pronto.zip`, que abre a interface usando o
Python embutido em `runtime\` (sem exigir Python instalado).

Build (Windows ou cross-compile):
`GOOS=windows GOARCH=amd64 go build -ldflags "-H windowsgui" -o SaveBridge.exe .`
