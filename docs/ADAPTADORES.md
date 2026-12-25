# Adaptadores de conversão

Não existe nenhum conversor: criar um sem amostras reais corromperia saves.

Para pedir um, junte para o mesmo jogo: saves do Android e do PC no mesmo ponto de progresso (idealmente dois
pontos diferentes) e as versões dos dois jogos. Comece por `run.bat compare android.sav pc.sav`.

Um adaptador herda de `Adapter` (`savebridge/adapters/base.py`), implementa `convert` e `validate` e é
registado com `register`. Só leva `validated=True` com testes de ida e volta e confirmação dentro do jogo.
Não se contorna DRM, anti-cheat, encriptação ou vínculo a conta.

Nota: o plano compara hashes; o primeiro conversor real terá de ser acompanhado de testes do motor com conversão
(a primeira sincronização de ficheiros com formatos diferentes surge como conflito e exige escolha).
