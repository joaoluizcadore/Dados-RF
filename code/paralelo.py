"""Execução de tarefas em paralelo (threads) que para logo no primeiro erro ou no Ctrl+C."""
from __future__ import annotations

import threading
import time
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait


def executar(tarefas: list[tuple[str, callable]], paralelo: int, log=print,
             ao_falhar=None) -> list:
    """Roda cada (descrição, função) em até `paralelo` threads e devolve os resultados
    na ordem das tarefas, registrando cada conclusão em `log`.

    No primeiro erro (ou Ctrl+C), as tarefas que ainda não começaram são canceladas e
    `ao_falhar()` é chamado para interromper as que estão em andamento (por exemplo,
    cancelar consultas ou downloads); depois o erro é relançado.
    """
    if paralelo < 1:
        raise ValueError('O paralelismo deve ser pelo menos 1 (recebido: %r).' % paralelo)
    inicio = time.time()
    parado = threading.Event()
    primeiro_erro = []  # (descrição, exceção) da primeira tarefa que falhou de fato
    trava = threading.Lock()

    def protegida(descricao, funcao):
        # Marca a parada na própria thread que falhou, antes que ela pegue a próxima
        # tarefa; tarefas que ainda não começaram não começam mais.
        if parado.is_set():
            raise _Cancelada()
        try:
            return funcao()
        except BaseException as e:
            with trava:
                if not primeiro_erro:
                    primeiro_erro.append((descricao, e))
            parado.set()
            raise

    ex = ThreadPoolExecutor(max_workers=paralelo)
    futuros = [ex.submit(protegida, descricao, funcao) for descricao, funcao in tarefas]
    descricoes = {futuro: descricao for futuro, (descricao, _) in zip(futuros, tarefas)}
    pendentes = set(futuros)
    concluidas = 0
    try:
        while pendentes:
            # espera com timeout para que o Ctrl+C seja atendido (inclusive no Windows)
            prontos, pendentes = wait(pendentes, timeout=1, return_when=FIRST_EXCEPTION)
            for futuro in prontos:
                erro = futuro.exception()
                if erro is not None:
                    # uma tarefa cancelada pode terminar antes da que falhou: relança o erro real
                    descricao, erro = primeiro_erro[0] if primeiro_erro else (descricoes[futuro], erro)
                    log('  Falha em %s: %s' % (descricao, erro))
                    raise erro
                concluidas += 1
                resultado = futuro.result()
                extra = ' (%d linhas)' % resultado if isinstance(resultado, int) else ''
                log('  [%d/%d] %s%s - %.0fs' % (concluidas, len(tarefas), descricoes[futuro],
                                                extra, time.time() - inicio))
    except BaseException:
        parado.set()
        for futuro in futuros:
            futuro.cancel()
        if ao_falhar is not None:
            ao_falhar()
        raise
    finally:
        ex.shutdown(wait=True)
    return [futuro.result() for futuro in futuros]


class _Cancelada(Exception):
    """Tarefa que não chegou a começar porque outra falhou antes."""
