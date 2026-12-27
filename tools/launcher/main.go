// Lançador Windows do pacote pronto: abre o SaveBridge com o Python
// embutido (runtime\) sem exigir Python instalado no PC.
// Se algo falhar, grava savebridge-erro.log ao lado do executável e
// avisa na tela — nunca falha em silêncio.
package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func messageBox(title, text string) {
	user32 := syscall.NewLazyDLL("user32.dll")
	proc := user32.NewProc("MessageBoxW")
	t, _ := syscall.UTF16PtrFromString(title)
	m, _ := syscall.UTF16PtrFromString(text)
	proc.Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), 0x10)
}

func main() {
	exe, err := os.Executable()
	if err != nil {
		return
	}
	root := filepath.Dir(exe)
	python := filepath.Join(root, "runtime", "pythonw.exe")
	if _, err := os.Stat(python); err != nil {
		messageBox("SaveBridge",
			"Não achei a pasta runtime ao lado do SaveBridge.exe.\n\n"+
				"Extraia o zip inteiro para uma pasta e abra o executável "+
				"de dentro dela (não rode de dentro do zip).")
		return
	}
	cmd := exec.Command(python, append([]string{"-m", "savebridge"}, os.Args[1:]...)...)
	cmd.Dir = root
	cmd.Env = append(os.Environ(),
		"PYTHONPATH="+filepath.Join(root, "app", "src")+";"+
			filepath.Join(root, "runtime", "Lib", "site-packages"),
		"PYTHONDONTWRITEBYTECODE=1",
		"QT_PLUGIN_PATH="+filepath.Join(root, "runtime", "Lib", "site-packages", "PySide6", "plugins"),
	)
	var output bytes.Buffer
	cmd.Stdout = &output
	cmd.Stderr = &output
	if err := cmd.Run(); err != nil {
		logPath := filepath.Join(root, "savebridge-erro.log")
		_ = os.WriteFile(logPath,
			append([]byte(err.Error()+"\n\n"), output.Bytes()...), 0o644)
		messageBox("SaveBridge não abriu",
			"Aconteceu um erro ao abrir. O detalhe foi gravado em:\n"+
				logPath+"\n\nEnvie esse arquivo para diagnóstico, ou rode "+
				"Diagnostico.bat para ver o erro na tela.")
	}
}
