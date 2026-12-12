"""Carga dos zips da Receita no PostgreSQL.

Cada zip é enviado direto ao banco com COPY (sem descompactar em disco e sem
pandas); o próprio PostgreSQL converte de LATIN1 e interpreta o CSV. Vários
arquivos são carregados ao mesmo tempo, em conexões separadas.

O esquema (nomes e tipos das colunas) é o mesmo que o pandas criava na versão
anterior do script, para não quebrar consultas existentes.
"""
from __future__ import annotations

import os
import re
import threading
import time
import zipfile
import zlib
from contextlib import contextmanager

import psycopg2

import paralelo as _paralelo

T, I, F = 'text', 'integer', 'double precision'

# tabela -> colunas (nome, tipo), na ordem dos arquivos (layout da Receita)
TABELAS = {
    'empresa': [
        ('cnpj_basico', T), ('razao_social', T), ('natureza_juridica', I),
        ('qualificacao_responsavel', I), ('capital_social', F), ('porte_empresa', I),
        ('ente_federativo_responsavel', T)],
    'estabelecimento': [
        ('cnpj_basico', T), ('cnpj_ordem', T), ('cnpj_dv', T),
        ('identificador_matriz_filial', I), ('nome_fantasia', T), ('situacao_cadastral', I),
        ('data_situacao_cadastral', I), ('motivo_situacao_cadastral', I),
        ('nome_cidade_exterior', T), ('pais', T), ('data_inicio_atividade', I),
        ('cnae_fiscal_principal', I), ('cnae_fiscal_secundaria', T), ('tipo_logradouro', T),
        ('logradouro', T), ('numero', T), ('complemento', T), ('bairro', T), ('cep', T),
        ('uf', T), ('municipio', I), ('ddd_1', T), ('telefone_1', T), ('ddd_2', T),
        ('telefone_2', T), ('ddd_fax', T), ('fax', T), ('correio_eletronico', T),
        ('situacao_especial', T), ('data_situacao_especial', I)],
    'socios': [
        ('cnpj_basico', T), ('identificador_socio', I), ('nome_socio_razao_social', T),
        ('cpf_cnpj_socio', T), ('qualificacao_socio', I), ('data_entrada_sociedade', I),
        ('pais', I), ('representante_legal', T), ('nome_do_representante', T),
        ('qualificacao_representante_legal', I), ('faixa_etaria', I)],
    'simples': [
        ('cnpj_basico', T), ('opcao_pelo_simples', T), ('data_opcao_simples', I),
        ('data_exclusao_simples', I), ('opcao_mei', T), ('data_opcao_mei', I),
        ('data_exclusao_mei', I)],
    'cnae': [('codigo', T), ('descricao', T)],
    'moti': [('codigo', I), ('descricao', T)],
    'munic': [('codigo', I), ('descricao', T)],
    'natju': [('codigo', I), ('descricao', T)],
    'pais': [('codigo', I), ('descricao', T)],
    'quals': [('codigo', I), ('descricao', T)],
}

# prefixo do zip (como publicado pela Receita) -> tabela
PREFIXO_TABELA = {
    'Empresas': 'empresa', 'Estabelecimentos': 'estabelecimento', 'Socios': 'socios',
    'Simples': 'simples', 'Cnaes': 'cnae', 'Motivos': 'moti', 'Municipios': 'munic',
    'Naturezas': 'natju', 'Paises': 'pais', 'Qualificacoes': 'quals',
}

# Colunas que chegam como texto e são convertidas depois da carga:
# (tabela, coluna) -> expressão SQL de conversão. O capital social vem com vírgula decimal.
CONVERSOES = {
    ('empresa', 'capital_social'): "replace(capital_social, ',', '.')::double precision",
}

# Índices criados depois da carga (mais rápido que manter índices durante o COPY).
INDICES = {
    'empresa_cnpj': ('empresa', 'cnpj_basico'),
    'estabelecimento_cnpj': ('estabelecimento', 'cnpj_basico'),
    'socios_cnpj': ('socios', 'cnpj_basico'),
    'simples_cnpj': ('simples', 'cnpj_basico'),
}

_BLOCO = 1024 * 1024


def tabela_do_zip(caminho: str) -> str:
    """Tabela de destino a partir do nome do zip (ex.: 'Socios3.zip' -> 'socios')."""
    nome = os.path.basename(caminho)
    for prefixo, tabela in PREFIXO_TABELA.items():
        if nome.startswith(prefixo):
            return tabela
    raise ValueError('Arquivo sem tabela correspondente: %s' % nome)


class SemNul:
    """Leitor que remove bytes NUL, que o PostgreSQL não aceita em texto."""

    def __init__(self, arquivo):
        self._arquivo = arquivo

    def read(self, tamanho: int = -1) -> bytes:
        # Leitura vazia significa fim do arquivo para o COPY: um bloco formado só por NUL
        # não pode virar b'', senão o resto do arquivo seria descartado sem erro.
        while True:
            bloco = self._arquivo.read(tamanho)
            limpo = bloco.replace(b'\x00', b'')
            if limpo or not bloco:
                return limpo


def _tipo_na_carga(tabela: str, coluna: str, tipo: str) -> str:
    return T if (tabela, coluna) in CONVERSOES else tipo


def sql_create(tabela: str) -> str:
    colunas = ', '.join('%s %s' % (c, _tipo_na_carga(tabela, c, t)) for c, t in TABELAS[tabela])
    return 'CREATE TABLE %s (%s)' % (tabela, colunas)


def sql_copy(tabela: str) -> str:
    # FORCE_NULL: campo vazio ("") vira NULL em todas as colunas, como o pandas fazia.
    nomes = ', '.join(c for c, _ in TABELAS[tabela])
    return ("COPY %s (%s) FROM STDIN WITH (FORMAT csv, DELIMITER ';', QUOTE '\"', "
            "ENCODING 'LATIN1', FORCE_NULL (%s))" % (tabela, nomes, nomes))


_MEMORIA_RE = re.compile(r'\d+(MB|GB)')  # o PostgreSQL exige pelo menos 1MB


def _testar_zip(caminho: str) -> None:
    """Descompacta o zip inteiro conferindo o CRC, sem gravar nada em disco."""
    try:
        with zipfile.ZipFile(caminho) as z:
            ruim = z.testzip()
    except (OSError, EOFError, RuntimeError, NotImplementedError,
            zipfile.BadZipFile, zlib.error) as e:
        raise ValueError('Zip corrompido %s: %s' % (caminho, e)) from e
    if ruim is not None:
        raise ValueError('Zip corrompido %s: erro de CRC em %s' % (caminho, ruim))


def _validar(zips: list[str], paralelo: int, log) -> list[tuple[str, str, str, int]]:
    """Confere os zips antes de tocar no banco. Devolve (zip, membro, tabela, tamanho)."""
    itens = []
    for caminho in zips:
        tabela = tabela_do_zip(caminho)
        try:
            with zipfile.ZipFile(caminho) as z:
                membros = z.infolist()
        except (OSError, zipfile.BadZipFile) as e:
            raise ValueError('Zip inválido %s: %s' % (caminho, e)) from e
        if len(membros) != 1:
            raise ValueError('Esperado 1 arquivo dentro de %s, encontrados %d'
                             % (caminho, len(membros)))
        itens.append((caminho, membros[0].filename, tabela, membros[0].file_size))
    faltando = sorted(set(TABELAS) - {tabela for _, _, tabela, _ in itens})
    if faltando:
        raise ValueError('Nenhum arquivo para as tabelas: %s' % ', '.join(faltando))
    log('Conferindo a integridade dos %d zips...' % len(itens))
    _paralelo.executar([(os.path.basename(c), lambda c=c: _testar_zip(c)) for c in zips],
                       paralelo, log=lambda *_: None)
    return itens


class _Conexoes:
    """Conexões abertas pelas threads, para cancelar o que está em andamento se algo falhar."""

    def __init__(self, conexao: dict):
        self._conexao = conexao
        self._ativas = set()
        self._trava = threading.Lock()
        self._cancelado = False  # fica marcado: conexões abertas depois também param

    def verificar(self) -> None:
        if self._cancelado:
            raise InterruptedError('Carga cancelada.')

    @contextmanager
    def abrir(self):
        self.verificar()
        conn = psycopg2.connect(**self._conexao)
        with self._trava:
            self._ativas.add(conn)
            cancelado = self._cancelado
        try:
            if cancelado:  # cancelamento chegou enquanto a conexão abria
                raise InterruptedError('Carga cancelada.')
            yield conn
        finally:
            with self._trava:
                self._ativas.discard(conn)
            conn.close()

    def cancelar_todas(self) -> None:
        with self._trava:
            self._cancelado = True
            ativas = list(self._ativas)
        for conn in ativas:
            try:
                conn.cancel()
            except psycopg2.Error:
                pass


def _executar(conexoes: _Conexoes, *comandos: str) -> None:
    with conexoes.abrir() as conn, conn, conn.cursor() as cur:
        for comando in comandos:
            conexoes.verificar()  # entre comandos não há consulta ativa para cancelar
            cur.execute(comando)


def _copiar(conexoes: _Conexoes, caminho: str, membro: str, tabela: str) -> int:
    with conexoes.abrir() as conn, conn, conn.cursor() as cur, \
            zipfile.ZipFile(caminho) as z, z.open(membro) as fh:
        cur.copy_expert(sql_copy(tabela), SemNul(fh), size=_BLOCO)
        return cur.rowcount


def carregar(zips: list[str], conexao: dict, paralelo: int = 4,
             maintenance_work_mem: str = '256MB', log=print) -> None:
    """Recria as tabelas e carrega todos os zips do mês, criando os índices no final.

    conexao: parâmetros do psycopg2.connect (host, port, user, password, dbname).
    paralelo: quantos arquivos (e depois índices) são processados ao mesmo tempo.
    maintenance_work_mem: memória por conexão na criação dos índices (ex.: '256MB');
        com `paralelo` índices ao mesmo tempo, o pico é paralelo × esse valor.
    log: função usada para as mensagens de progresso.
    """
    if paralelo < 1:
        raise ValueError('O paralelismo deve ser pelo menos 1 (recebido: %r).' % paralelo)
    if not _MEMORIA_RE.fullmatch(maintenance_work_mem):
        raise ValueError('maintenance_work_mem inválido: %r (use, por exemplo, 256MB).'
                         % maintenance_work_mem)
    inicio = time.time()
    itens = _validar(zips, paralelo, log)
    conexoes = _Conexoes(conexao)

    log('Recriando tabelas...')
    _executar(conexoes, *(['DROP TABLE IF EXISTS %s' % t for t in TABELAS]
                          + [sql_create(t) for t in TABELAS]))

    log('Carregando %d arquivos (%d em paralelo)...' % (len(itens), paralelo))
    itens.sort(key=lambda item: item[3], reverse=True)  # maiores primeiro: melhor distribuição
    _paralelo.executar([
        ('%s -> %s' % (os.path.basename(caminho), tabela),
         lambda caminho=caminho, membro=membro, tabela=tabela:
             _copiar(conexoes, caminho, membro, tabela))
        for caminho, membro, tabela, _ in itens], paralelo, log, conexoes.cancelar_todas)

    log('Convertendo colunas, criando índices e atualizando estatísticas...')
    ajustes_por_tabela = {}
    for (tabela, coluna), expressao in CONVERSOES.items():
        tipo = dict(TABELAS[tabela])[coluna]
        ajustes_por_tabela.setdefault(tabela, []).append(
            'ALTER TABLE %s ALTER COLUMN %s TYPE %s USING %s' % (tabela, coluna, tipo, expressao))
    for indice, (tabela, coluna) in INDICES.items():
        ajustes_por_tabela.setdefault(tabela, []).append(
            'CREATE INDEX %s ON %s (%s)' % (indice, tabela, coluna))
    # Por tabela, em sequência (conversão antes do índice); tabelas diferentes em paralelo.
    _paralelo.executar([
        (tabela, lambda tabela=tabela, cmds=ajustes_por_tabela.get(tabela, []):
            _executar(conexoes, "SET maintenance_work_mem = '%s'" % maintenance_work_mem,
                      *cmds, 'ANALYZE %s' % tabela))
        for tabela in TABELAS], paralelo, log, conexoes.cancelar_todas)

    log('Carga concluída em %.0fs.' % (time.time() - inicio))
