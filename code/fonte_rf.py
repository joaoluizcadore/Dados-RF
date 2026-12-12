"""Acesso à fonte de dados da Receita Federal (Nextcloud público via WebDAV)."""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, unquote

import requests

WEBDAV_URL = 'https://arquivos.receitafederal.gov.br/public.php/webdav/'
SHARE_TOKEN = 'YggdBLfdninEJX9'

_NS = {'d': 'DAV:'}
_MES_RE = re.compile(r'^\d{4}-\d{2}$')
_CHUNK = 1024 * 1024


def _nome_seguro(nome: str) -> bool:
    """False para nomes vazios, '.', '..' ou com '/', '\\' ou NUL (risco de path traversal)."""
    return (nome not in ('', '.', '..')
            and not any(c in nome for c in ('/', '\\', '\0')))


def parse_propfind(xml_text: str) -> list[dict]:
    """Converte a resposta multistatus em itens, ignorando a própria pasta consultada."""
    raiz = ET.fromstring(xml_text)
    itens = []
    for resp in raiz.findall('d:response', _NS)[1:]:
        href = resp.findtext('d:href', default='', namespaces=_NS)
        nome = unquote(href.rstrip('/').rsplit('/', 1)[-1])
        if not _nome_seguro(nome):
            continue
        pasta = resp.find('.//d:resourcetype/d:collection', _NS) is not None
        tam = resp.findtext('.//d:getcontentlength', namespaces=_NS)
        itens.append({'nome': nome, 'pasta': pasta,
                      'tamanho': int(tam) if tam else None})
    return itens


def listar(caminho: str = '') -> list[dict]:
    """Lista o conteúdo de uma pasta do compartilhamento (PROPFIND, Depth 1)."""
    resp = requests.request('PROPFIND', WEBDAV_URL + caminho,
                            headers={'Depth': '1'},
                            auth=(SHARE_TOKEN, ''), timeout=60)
    resp.raise_for_status()
    return parse_propfind(resp.text)


def listar_meses() -> list[str]:
    """Pastas AAAA-MM da raiz, em ordem crescente."""
    return sorted(i['nome'] for i in listar()
                  if i['pasta'] and _MES_RE.match(i['nome']))


def escolher_mes(meses: list[str], rf_mes: str | None) -> str:
    """Devolve o mês pedido (RF_MES) ou, se vazio, o mais recente."""
    pedido = (rf_mes or '').strip()
    if not pedido:
        return max(meses)
    if pedido not in meses:
        raise ValueError('Mês %r não disponível. Meses disponíveis: %s'
                         % (pedido, ', '.join(meses)))
    return pedido


def listar_zips(mes: str) -> list[tuple[str, int]]:
    """(nome, tamanho) dos arquivos .zip do mês, ordenados por nome."""
    return sorted((i['nome'], i['tamanho']) for i in listar(quote(mes, safe='') + '/')
                  if not i['pasta'] and i['nome'].lower().endswith('.zip'))


def precisa_baixar(caminho_local: str, tamanho_remoto: int) -> bool:
    """True se o arquivo local não existe ou tem tamanho diferente do remoto."""
    return (not os.path.exists(caminho_local)
            or os.path.getsize(caminho_local) != tamanho_remoto)


def baixar(mes: str, nome: str, destino_dir: str, progresso=None) -> str:
    """Baixa um arquivo do mês para destino_dir via <nome>.part; devolve o caminho final."""
    final = os.path.join(destino_dir, nome)
    if (not _nome_seguro(nome) or os.path.dirname(os.path.realpath(final))
            != os.path.realpath(destino_dir)):
        raise ValueError('Nome de arquivo inválido ou fora do destino: %r' % nome)
    parcial = final + '.part'
    url = WEBDAV_URL + quote(mes, safe='') + '/' + quote(nome, safe='')
    with requests.get(url, stream=True,
                      auth=(SHARE_TOKEN, ''), timeout=60) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get('Content-Length') or 0)
        baixados = 0
        with open(parcial, 'wb') as f:
            for chunk in resp.iter_content(chunk_size=_CHUNK):
                f.write(chunk)
                baixados += len(chunk)
                if progresso:
                    progresso(baixados, total)
    os.replace(parcial, final)
    return final
