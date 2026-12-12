from __future__ import annotations

import os
import tempfile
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


if __name__ == '__main__':
    unittest.main()
