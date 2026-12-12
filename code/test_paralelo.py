import threading
import time
import unittest

import paralelo


def _mudo(*_):
    pass


class TestExecutar(unittest.TestCase):
    def test_devolve_resultados_na_ordem_das_tarefas(self):
        tarefas = [('a', lambda: 1), ('b', lambda: 2), ('c', lambda: 3)]
        self.assertEqual(paralelo.executar(tarefas, 2, log=_mudo), [1, 2, 3])

    def test_erro_chama_ao_falhar_e_nao_espera_tarefas_lentas(self):
        parar = threading.Event()

        def lenta():
            # termina cedo só se ao_falhar for chamado
            if not parar.wait(5):
                raise AssertionError('ao_falhar não foi chamado')

        def falha():
            time.sleep(0.1)
            raise IOError('quebrou')

        mensagens = []
        inicio = time.time()
        with self.assertRaises(IOError):
            paralelo.executar([('lenta', lenta), ('falha', falha)], 2,
                              log=mensagens.append, ao_falhar=parar.set)
        self.assertLess(time.time() - inicio, 2)
        self.assertTrue(any('falha' in m and 'quebrou' in m for m in mensagens), mensagens)

    def test_pendentes_nao_comecam_depois_do_erro(self):
        executadas = []

        def falha():
            raise ValueError('x')

        tarefas = [('falha', falha)] + [(str(i), lambda i=i: executadas.append(i))
                                        for i in range(20)]
        with self.assertRaises(ValueError):
            paralelo.executar(tarefas, 1, log=_mudo)
        self.assertEqual(executadas, [])

    def test_paralelo_invalido(self):
        with self.assertRaises(ValueError):
            paralelo.executar([('a', lambda: 1)], 0, log=_mudo)


if __name__ == '__main__':
    unittest.main()
