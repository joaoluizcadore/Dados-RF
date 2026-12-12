"""Testes do carga_rf.

Os testes de integração precisam de um PostgreSQL vazio e descartável; defina
RF_TEST_DB com os parâmetros de conexão do psycopg2, por exemplo:
    RF_TEST_DB="host=localhost port=55432 user=postgres password=bench dbname=rf_test"
Sem essa variável eles são pulados.
"""
import io
import os
import tempfile
import time
import unittest
import zipfile

import carga_rf
import fonte_rf

RF_TEST_DB = os.environ.get('RF_TEST_DB')


class TestTabelaDoZip(unittest.TestCase):
    def test_prefixos(self):
        casos = {'Empresas0.zip': 'empresa', 'Estabelecimentos9.zip': 'estabelecimento',
                 'Socios3.zip': 'socios', 'Simples.zip': 'simples', 'Cnaes.zip': 'cnae',
                 'Motivos.zip': 'moti', 'Municipios.zip': 'munic', 'Naturezas.zip': 'natju',
                 'Paises.zip': 'pais', 'Qualificacoes.zip': 'quals'}
        for nome, tabela in casos.items():
            self.assertEqual(carga_rf.tabela_do_zip(nome), tabela, nome)

    def test_caminho_completo(self):
        self.assertEqual(carga_rf.tabela_do_zip('/x/2026-11/Socios1.zip'), 'socios')

    def test_desconhecido(self):
        with self.assertRaises(ValueError):
            carga_rf.tabela_do_zip('cnpj.tar.gz')

    def test_todas_as_tabelas_tem_prefixo(self):
        self.assertEqual(sorted(carga_rf.TABELAS), sorted(carga_rf.PREFIXO_TABELA.values()))

    def test_prefixos_iguais_aos_da_fonte(self):
        self.assertEqual(set(carga_rf.PREFIXO_TABELA), set(fonte_rf.PREFIXOS_ESPERADOS))


class TestSemNul(unittest.TestCase):
    def test_remove_nul_e_preserva_resto(self):
        dados = b'"1";"A\x00B"\n' * 1000 + b'"\x00\x00"\n'
        leitor = carga_rf.SemNul(io.BytesIO(dados))
        saida = b''
        while True:
            parte = leitor.read(37)
            if not parte:
                break
            saida += parte
        self.assertEqual(saida, dados.replace(b'\x00', b''))

    def test_bloco_inteiro_de_nul_nao_encerra_a_leitura(self):
        # leitura vazia significa fim de arquivo para o COPY; um bloco só de NUL não pode parecer fim
        dados = b'"1"\n' + b'\x00' * 100 + b'"2"\n' * 4
        leitor = carga_rf.SemNul(io.BytesIO(dados))
        saida = b''
        while True:
            parte = leitor.read(8)
            if not parte:
                break
            saida += parte
        self.assertEqual(saida, b'"1"\n' + b'"2"\n' * 4)


class TestSqlCopy(unittest.TestCase):
    def test_copy_csv_latin1_force_null(self):
        sql = carga_rf.sql_copy('moti')
        self.assertIn('COPY moti (codigo, descricao) FROM STDIN', sql)
        self.assertIn("ENCODING 'LATIN1'", sql)
        self.assertIn("DELIMITER ';'", sql)
        self.assertIn('FORCE_NULL (codigo, descricao)', sql)


def _mudo(*_):
    pass


def _zip(pasta, nome_zip, membro, linhas):
    caminho = os.path.join(pasta, nome_zip)
    with zipfile.ZipFile(caminho, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(membro, ''.join(linhas).encode('latin-1'))
    return caminho


def _mes_ficticio(pasta):
    """Um mês mínimo: um zip por prefixo, com casos difíceis nos dados."""
    est = ['"12345678";"0001";"90";"1";"PADARIA SÃO JOÃO";"2";"20200101";"0";"";"";'
           '"20190101";"4721102";"4722901,4723700";"RUA";"DAS FLORES";"10";"";"CENTRO";'
           '"01001000";"SP";"7107";"11";"12345678";"";"";"";"";"X@Y.COM";"";""\n']
    return [
        _zip(pasta, 'Empresas0.zip', 'A.EMPRECSV',
             ['"12345678";"PADARIA SÃO JOÃO LTDA";"2062";"49";"1500,50";"01";""\n',
              '"87654321";"NA";"2062";"49";"0,00";"";""\n',
              # aspas escapadas e quebra de linha dentro do campo aparecem nos dados reais
              '"22222222";"EMPRESA ""ASPAS""\nNA LINHA";"2062";"49";"0,00";"01";""\n']),
        _zip(pasta, 'Empresas1.zip', 'B.EMPRECSV',
             ['"11111111";"EMPRESA\x00 COM NUL";"2062";"49";"120000000000,00";"05";""\n']),
        _zip(pasta, 'Estabelecimentos0.zip', 'A.ESTABELE', est),
        _zip(pasta, 'Socios0.zip', 'A.SOCIOCSV',
             ['"12345678";"2";"FULANO";"***123456**";"49";"20050518";"";"***000000**";"";"00";"6"\n']),
        _zip(pasta, 'Simples.zip', 'A.SIMPLES.CSV.D61114',
             ['"12345678";"S";"20070701";"00000000";"N";"00000000";"00000000"\n']),
        _zip(pasta, 'Cnaes.zip', 'A.CNAECSV', ['"0111301";"Cultivo de arroz"\n']),
        _zip(pasta, 'Motivos.zip', 'A.MOTICSV', ['"00";"SEM MOTIVO"\n', '"01";"EXTINÇÃO"\n']),
        _zip(pasta, 'Municipios.zip', 'A.MUNICCSV', ['"7107";"SAO PAULO"\n']),
        _zip(pasta, 'Naturezas.zip', 'A.NATJUCSV', ['"2062";"Sociedade Empresária Limitada"\n']),
        _zip(pasta, 'Paises.zip', 'A.PAISCSV', ['"105";"BRASIL"\n']),
        _zip(pasta, 'Qualificacoes.zip', 'A.QUALSCSV', ['"49";"Sócio-Administrador"\n']),
    ]


@unittest.skipUnless(RF_TEST_DB, 'defina RF_TEST_DB para rodar os testes de integração')
class TestCargaIntegracao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg2
        cls.psycopg2 = psycopg2
        cls.tmp = tempfile.TemporaryDirectory()
        cls.zips = _mes_ficticio(cls.tmp.name)
        cls.conexao = dict(p.split('=', 1) for p in RF_TEST_DB.split())
        carga_rf.carregar(cls.zips, cls.conexao, paralelo=3, log=_mudo)
        cls.conn = psycopg2.connect(**cls.conexao)
        cls.conn.autocommit = True  # sem transação aberta segurando locks durante a recarga

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()
        cls.tmp.cleanup()

    def consulta(self, sql):
        with self.conn.cursor() as cur:
            cur.execute(sql)
            return cur.fetchall()

    def test_contagens(self):
        esperado = {'empresa': 4, 'estabelecimento': 1, 'socios': 1, 'simples': 1, 'cnae': 1,
                    'moti': 2, 'munic': 1, 'natju': 1, 'pais': 1, 'quals': 1}
        for tabela, n in esperado.items():
            self.assertEqual(self.consulta('SELECT count(*) FROM %s' % tabela)[0][0], n, tabela)

    def test_tipos_iguais_ao_esquema_antigo(self):
        tipos = dict(self.consulta(
            "SELECT table_name || '.' || column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'public'"))
        self.assertEqual(tipos['empresa.capital_social'], 'double precision')
        self.assertEqual(tipos['empresa.natureza_juridica'], 'integer')
        self.assertEqual(tipos['empresa.cnpj_basico'], 'text')
        self.assertEqual(tipos['estabelecimento.pais'], 'text')
        self.assertEqual(tipos['estabelecimento.municipio'], 'integer')
        self.assertEqual(tipos['socios.pais'], 'integer')
        self.assertEqual(tipos['simples.opcao_mei'], 'text')
        self.assertEqual(tipos['cnae.codigo'], 'text')
        self.assertEqual(tipos['moti.codigo'], 'integer')

    def test_valores(self):
        self.assertEqual(
            self.consulta("SELECT razao_social, capital_social, porte_empresa FROM empresa "
                          "WHERE cnpj_basico = '12345678'"),
            [('PADARIA SÃO JOÃO LTDA', 1500.5, 1)])
        # campo vazio vira NULL (como o pandas fazia), inclusive em colunas de texto
        self.assertEqual(
            self.consulta("SELECT porte_empresa, ente_federativo_responsavel FROM empresa "
                          "WHERE cnpj_basico = '87654321'"), [(None, None)])
        self.assertEqual(self.consulta("SELECT razao_social FROM empresa "
                                       "WHERE cnpj_basico = '11111111'"), [('EMPRESA COM NUL',)])
        # o pandas transformava textos como "NA" em NULL; o COPY preserva o valor original
        self.assertEqual(self.consulta("SELECT razao_social FROM empresa "
                                       "WHERE cnpj_basico = '87654321'"), [('NA',)])
        self.assertEqual(self.consulta("SELECT descricao FROM moti WHERE codigo = 1"),
                         [('EXTINÇÃO',)])
        self.assertEqual(
            self.consulta("SELECT pais, qualificacao_representante_legal FROM socios"), [(None, 0)])
        self.assertEqual(self.consulta("SELECT razao_social FROM empresa "
                                       "WHERE cnpj_basico = '22222222'"),
                         [('EMPRESA "ASPAS"\nNA LINHA',)])

    def test_indices(self):
        indices = {r[0] for r in self.consulta("SELECT indexname FROM pg_indexes "
                                               "WHERE schemaname = 'public'")}
        self.assertTrue({'empresa_cnpj', 'estabelecimento_cnpj', 'socios_cnpj',
                         'simples_cnpj'} <= indices)

    def test_recarga_substitui_dados(self):
        carga_rf.carregar(self.zips, self.conexao, paralelo=2, log=_mudo)
        self.assertEqual(self.consulta('SELECT count(*) FROM empresa')[0][0], 4)

    def test_zip_invalido_aborta_antes_de_apagar(self):
        ruim = os.path.join(self.tmp.name, 'Socios9.zip')
        with open(ruim, 'wb') as f:
            f.write(b'isto nao e um zip')
        with self.assertRaises(ValueError):
            carga_rf.carregar(self.zips + [ruim], self.conexao, paralelo=2, log=_mudo)
        self.assertEqual(self.consulta('SELECT count(*) FROM empresa')[0][0], 4)

    def test_zip_com_conteudo_corrompido_aborta_antes_de_apagar(self):
        # índice do zip intacto, dados corrompidos: só a verificação completa (CRC) detecta
        caminho = os.path.join(self.tmp.name, 'Socios8.zip')
        with zipfile.ZipFile(caminho, 'w', zipfile.ZIP_STORED) as z:
            z.writestr('A.SOCIOCSV', b'"1";"2";"X";"Y";"49";"20050518";"";"Z";"";"00";"6"\n')
        with open(caminho, 'r+b') as f:
            conteudo = f.read()
            pos = conteudo.index(b'"X"')
            f.seek(pos + 1)
            f.write(b'W')
        with self.assertRaises(ValueError):
            carga_rf.carregar(self.zips + [caminho], self.conexao, paralelo=2, log=_mudo)
        self.assertEqual(self.consulta('SELECT count(*) FROM empresa')[0][0], 4)

    def test_parametros_invalidos_abortam_antes_de_apagar(self):
        with self.assertRaises(ValueError):
            carga_rf.carregar(self.zips, self.conexao, paralelo=0, log=_mudo)
        with self.assertRaises(ValueError):
            carga_rf.carregar(self.zips, self.conexao, maintenance_work_mem="1GB'; DROP", log=_mudo)
        self.assertEqual(self.consulta('SELECT count(*) FROM empresa')[0][0], 4)



@unittest.skipUnless(RF_TEST_DB, 'defina RF_TEST_DB para rodar os testes de integração')
class TestCargaComErro(unittest.TestCase):
    def test_linha_invalida_aborta_informa_o_zip_e_fecha_conexoes(self):
        import psycopg2
        conexao = dict(p.split('=', 1) for p in RF_TEST_DB.split())
        with tempfile.TemporaryDirectory() as tmp:
            zips = _mes_ficticio(tmp)
            # linha com colunas a menos no arquivo de sócios
            zips.append(_zip(tmp, 'Socios7.zip', 'Z.SOCIOCSV', ['"1";"2";"FALTAM COLUNAS"\n']))
            mensagens = []
            with self.assertRaises(psycopg2.Error):
                carga_rf.carregar(zips, conexao, paralelo=3, log=mensagens.append)
        self.assertTrue(any('Socios7.zip' in m for m in mensagens), mensagens)
        # o encerramento do processo no servidor é assíncrono: espera um pouco
        conn = psycopg2.connect(**conexao)
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                for _ in range(30):
                    cur.execute('SELECT count(*) FROM pg_stat_activity '
                                'WHERE datname = current_database() AND pid <> pg_backend_pid()')
                    abertas = cur.fetchone()[0]
                    if abertas == 0:
                        break
                    time.sleep(0.1)
                self.assertEqual(abertas, 0)
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
