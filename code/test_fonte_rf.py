from __future__ import annotations

import os
import tempfile
import threading
import unittest
from unittest import mock

import requests

import fonte_rf

XML = '''<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:" xmlns:s="http://sabredav.org/ns" xmlns:oc="http://owncloud.org/ns" xmlns:nc="http://nextcloud.org/ns">
<d:response><d:href>/public.php/webdav/</d:href><d:propstat><d:prop><d:getlastmodified>Mon, 16 Nov 2026 10:10:13 GMT</d:getlastmodified><d:resourcetype><d:collection/></d:resourcetype><d:quota-used-bytes>358090155262</d:quota-used-bytes></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>/public.php/webdav/2026-10/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>/public.php/webdav/2026-11/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>/public.php/webdav/cnpj.tar.gz</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>64</d:getcontentlength></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
<d:response><d:href>/public.php/webdav/2026-11/F.K03200%24Z.zip</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>22078</d:getcontentlength></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
</d:multistatus>'''


class TestFonteRF(unittest.TestCase):
    def test_parse_propfind_ignora_raiz_e_decodifica(self):
        itens = fonte_rf.parse_propfind(XML)
        self.assertEqual(len(itens), 4)
        self.assertIn({'nome': '2026-11', 'pasta': True, 'tamanho': None}, itens)
        self.assertIn({'nome': 'F.K03200$Z.zip', 'pasta': False, 'tamanho': 22078}, itens)

    def test_parse_propfind_descarta_nomes_perigosos(self):
        def resp(href):
            return ('<d:response><d:href>%s</d:href><d:propstat><d:prop><d:resourcetype/>'
                    '<d:getcontentlength>1</d:getcontentlength></d:prop></d:propstat></d:response>' % href)
        xml = XML.replace('</d:multistatus>',
                          resp('/public.php/webdav/2026-11/..%2F..%2Fevil.zip')
                          + resp('/public.php/webdav/2026-11/%2E%2E/')
                          + resp('/public.php/webdav/2026-11/a%5Cb.zip')
                          + '</d:multistatus>')
        nomes = [i['nome'] for i in fonte_rf.parse_propfind(xml)]
        self.assertEqual(len(nomes), 4)
        self.assertIn('F.K03200$Z.zip', nomes)

    def test_baixar_rejeita_nome_perigoso(self):
        with tempfile.TemporaryDirectory() as base:
            d = os.path.join(base, 'destino')
            os.mkdir(d)
            with mock.patch.object(fonte_rf, 'requests') as req:
                for nome in ('../evil.zip', '..', 'a/b.zip', ''):
                    with self.assertRaises(ValueError):
                        fonte_rf.baixar('2026-11', nome, d)
                req.get.assert_not_called()
            self.assertEqual(os.listdir(base), ['destino'])
            self.assertEqual(os.listdir(d), [])

    def test_listar_meses_so_pastas_aaaa_mm(self):
        with mock.patch.object(fonte_rf, 'listar', return_value=fonte_rf.parse_propfind(XML)):
            self.assertEqual(fonte_rf.listar_meses(), ['2026-10', '2026-11'])

    def test_escolher_mes_padrao_mais_recente(self):
        meses = ['2026-10', '2026-11']
        for valor in (None, '', '  '):
            self.assertEqual(fonte_rf.escolher_mes(meses, valor), '2026-11')

    def test_escolher_mes_definido(self):
        self.assertEqual(fonte_rf.escolher_mes(['2026-10', '2026-11'], ' 2026-10 '), '2026-10')

    def test_escolher_mes_inexistente(self):
        with self.assertRaises(ValueError) as ctx:
            fonte_rf.escolher_mes(['2026-10', '2026-11'], '2020-01')
        self.assertIn('2020-01', str(ctx.exception))
        self.assertIn('2026-11', str(ctx.exception))

    def test_listar_erro_http(self):
        resp = mock.Mock()
        resp.raise_for_status.side_effect = requests.HTTPError('500')
        with mock.patch.object(fonte_rf, 'requests') as req:
            req.HTTPError = requests.HTTPError
            req.request.return_value = resp
            with self.assertRaises(requests.HTTPError):
                fonte_rf.listar()

    def test_listar_zips(self):
        with mock.patch.object(fonte_rf, 'listar', return_value=fonte_rf.parse_propfind(XML)):
            self.assertEqual(fonte_rf.listar_zips('2026-11'), [('F.K03200$Z.zip', 22078)])

    def test_precisa_baixar(self):
        with tempfile.TemporaryDirectory() as d:
            caminho = os.path.join(d, 'a.zip')
            self.assertTrue(fonte_rf.precisa_baixar(caminho, 10))
            with open(caminho, 'wb') as f:
                f.write(b'x' * 10)
            self.assertFalse(fonte_rf.precisa_baixar(caminho, 10))
            self.assertTrue(fonte_rf.precisa_baixar(caminho, 11))

    def test_baixar_grava_part_e_renomeia(self):
        with tempfile.TemporaryDirectory() as d:
            part = os.path.join(d, 'X.zip.part')
            with open(part, 'wb') as f:
                f.write(b'lixo antigo bem maior')
            resp = mock.MagicMock()
            resp.headers = {'Content-Length': '4'}
            resp.iter_content.return_value = [b'ab', b'cd']
            resp.__enter__.return_value = resp
            chamadas = []
            with mock.patch.object(fonte_rf, 'requests') as req:
                req.get.return_value = resp
                final = fonte_rf.baixar('2026-11', 'X.zip', d,
                                        progresso=lambda b, t: chamadas.append((b, t)))
            self.assertEqual(final, os.path.join(d, 'X.zip'))
            with open(final, 'rb') as f:
                self.assertEqual(f.read(), b'abcd')
            self.assertFalse(os.path.exists(part))
            args, kwargs = req.get.call_args
            self.assertEqual(args[0], fonte_rf.WEBDAV_URL + '2026-11/X.zip')
            self.assertEqual(kwargs['auth'], (fonte_rf.SHARE_TOKEN, ''))
            self.assertTrue(kwargs['stream'])
            self.assertEqual(chamadas[-1], (4, 4))

    def test_escolher_mes_lista_vazia(self):
        with self.assertRaises(ValueError) as ctx:
            fonte_rf.escolher_mes([], None)
        self.assertIn('Nenhum mês', str(ctx.exception))

    def test_prefixos_faltando(self):
        todos = [(p + '0.zip', 1) for p in fonte_rf.PREFIXOS_ESPERADOS]
        self.assertEqual(fonte_rf.prefixos_faltando(todos), [])
        self.assertEqual(fonte_rf.prefixos_faltando([]), list(fonte_rf.PREFIXOS_ESPERADOS))
        parcial = [z for z in todos if not z[0].startswith(('Socios', 'Cnaes'))]
        self.assertEqual(fonte_rf.prefixos_faltando(parcial), ['Socios', 'Cnaes'])

    def _zips_completos(self):
        return [(p + '0.zip', 1) for p in fonte_rf.PREFIXOS_ESPERADOS]

    def test_escolher_mes_completo_mais_recente(self):
        with mock.patch.object(fonte_rf, 'listar_zips', return_value=self._zips_completos()):
            mes, zips = fonte_rf.escolher_mes_completo(['2026-10', '2026-11'], None)
        self.assertEqual(mes, '2026-11')
        self.assertEqual(zips, self._zips_completos())

    def test_escolher_mes_completo_recua_se_incompleto(self):
        def fake(mes):
            return self._zips_completos() if mes == '2026-10' else [('Empresas0.zip', 1)]
        with mock.patch.object(fonte_rf, 'listar_zips', side_effect=fake):
            with mock.patch('builtins.print') as pr:
                mes, zips = fonte_rf.escolher_mes_completo(['2026-10', '2026-11'], '')
        self.assertEqual(mes, '2026-10')
        self.assertIn('2026-11', pr.call_args_list[0][0][0])

    def test_escolher_mes_completo_rf_mes_incompleto(self):
        with mock.patch.object(fonte_rf, 'listar_zips', return_value=[('Empresas0.zip', 1)]):
            with self.assertRaises(ValueError) as ctx:
                fonte_rf.escolher_mes_completo(['2026-10', '2026-11'], '2026-11')
        self.assertIn('Socios', str(ctx.exception))

    def test_escolher_mes_completo_nenhum_completo(self):
        with mock.patch.object(fonte_rf, 'listar_zips', return_value=[]):
            with mock.patch('builtins.print'):
                with self.assertRaises(ValueError):
                    fonte_rf.escolher_mes_completo(['2026-10', '2026-11'], None)

    def test_baixar_tamanho_incorreto(self):
        with tempfile.TemporaryDirectory() as d:
            resp = mock.MagicMock()
            resp.headers = {'Content-Length': '5'}
            resp.iter_content.return_value = [b'ab', b'cd']
            resp.__enter__.return_value = resp
            with mock.patch.object(fonte_rf, 'requests') as req:
                req.get.return_value = resp
                with self.assertRaises(OSError):
                    fonte_rf.baixar('2026-11', 'X.zip', d)
            self.assertFalse(os.path.exists(os.path.join(d, 'X.zip')))


class TestBaixarTodos(unittest.TestCase):
    def test_baixa_so_o_que_falta_e_devolve_caminhos(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'A.zip'), 'wb') as f:
                f.write(b'1234')
            zips = [('A.zip', 4), ('B.zip', 10), ('C.zip', 20)]
            with mock.patch('fonte_rf.baixar',
                            side_effect=lambda mes, nome, destino, **kw: os.path.join(destino, nome)) as b:
                caminhos = fonte_rf.baixar_todos('2026-11', zips, d, paralelo=2,
                                                 log=lambda *_: None)
            self.assertEqual(sorted(c.args[1] for c in b.call_args_list), ['B.zip', 'C.zip'])
            self.assertEqual(caminhos, [os.path.join(d, n) for n, _ in zips])

    def test_baixar_para_quando_sinalizado(self):
        parar = threading.Event()
        parar.set()
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.headers = {'Content-Length': '4'}
        resp.iter_content.return_value = [b'ab', b'cd']
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('fonte_rf.requests.get', return_value=resp):
            with self.assertRaises(InterruptedError):
                fonte_rf.baixar('2026-11', 'X.zip', d, parar=parar)
            self.assertFalse(os.path.exists(os.path.join(d, 'X.zip')))

    def test_erro_interrompe_os_outros_downloads(self):
        def baixar(mes, nome, destino, parar=None, **kw):
            if nome == 'ERRO.zip':
                raise IOError('falhou')
            if not parar.wait(5):
                raise AssertionError('o sinal de parada não chegou')
            raise InterruptedError('parado')

        with tempfile.TemporaryDirectory() as d, \
                mock.patch('fonte_rf.baixar', side_effect=baixar):
            with self.assertRaises(IOError):
                fonte_rf.baixar_todos('2026-11', [('LENTO.zip', 10), ('ERRO.zip', 5)], d,
                                      paralelo=2, log=lambda *_: None)

    def test_erro_propaga(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch('fonte_rf.baixar', side_effect=IOError('falhou')):
                with self.assertRaises(IOError):
                    fonte_rf.baixar_todos('2026-11', [('B.zip', 10)], d, paralelo=2,
                                          log=lambda *_: None)


if __name__ == '__main__':
    unittest.main()
