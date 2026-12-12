# Nova fonte de download — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fazer o ETL baixar os zips do CNPJ da pasta compartilhada Nextcloud da Receita (WebDAV), escolhendo o mês mais recente ou o `RF_MES` do `.env`.

**Architecture:** A lógica de fonte sai do script monolítico para um módulo novo e testável, `code/fonte_rf.py` (listagem WebDAV, escolha do mês, download). O `ETL_coletar_dados_e_gravar_BD.py` troca as seções de descoberta e download por chamadas a esse módulo e passa a usar subpastas por mês. A carga no banco não muda.

**Tech Stack:** Python, `requests`, `xml.etree.ElementTree` e `unittest` (stdlib). Sem dependências novas.

**Spec:** `docs/superpowers/specs/2026-12-11-nova-fonte-download-design.md`

## Global Constraints

- WebDAV: `https://arquivos.receitafederal.gov.br/public.php/webdav/`; auth básica com usuário `YggdBLfdninEJX9` e senha vazia.
- Meses são as pastas com nome `AAAA-MM` (regex `^\d{4}-\d{2}$`); o resto da raiz (ex.: `cnpj.tar.gz`) é ignorado.
- `RF_MES` é opcional; vazio ou só espaços equivale a não definido.
- Subpastas por mês: `<OUTPUT_FILES_PATH>/<mes>/` e `<EXTRACTED_FILES_PATH>/<mes>/`.
- Download grava `<nome>.part` e renomeia para `<nome>` ao terminar.
- Remover de `requirements.txt`: `wget`, `bs4`, `beautifulsoup4`, `lxml`. Não adicionar dependências.
- Código compatível com Python 3.8 (README): usar `from __future__ import annotations` para as anotações.
- Textos (mensagens, comentários, docs) em português.
- Testes: `cd code && ../.venv/bin/python -m unittest test_fonte_rf -v`. Venv local: `python3 -m venv .venv && .venv/bin/pip install requests` (`.venv` já está no `.gitignore`).

## Review Focus

- `RF_MES=` vazio ou com espaços no `.env` → tratado como ausente (usa o mais recente), não como mês inválido. Teste na Task 1.
- Servidor responde com erro (token revogado, 404, 5xx) → exceção HTTP clara (`raise_for_status`), sem tentar interpretar HTML como XML. Teste na Task 1.
- `href` com caracteres codificados (ex.: `%24` em nomes) → o nome devolvido vem decodificado. Teste na Task 1.
- Arquivo local existe com tamanho diferente do remoto (corrompido, ou de outro mês) → baixa de novo. Teste na Task 1.
- `.part` de um download interrompido → é sobrescrito na próxima execução, e o arquivo final só aparece completo. Teste na Task 1.

---

### Task 1: Módulo `fonte_rf` (listagem, escolha do mês, download)

**Files:**
- Create: `code/fonte_rf.py`
- Test: `code/test_fonte_rf.py`

**Interfaces:**
- Produces:
  - `WEBDAV_URL: str`, `SHARE_TOKEN: str` (valores dos Global Constraints)
  - `parse_propfind(xml_text: str) -> list[dict]`: um dict `{'nome': str, 'pasta': bool, 'tamanho': int | None}` por item, **sem** a própria pasta consultada (a primeira `d:response`). `nome` é o último segmento do `href`, com `urllib.parse.unquote` e sem `/` final.
  - `listar(caminho: str = '') -> list[dict]`: `PROPFIND` (`Depth: 1`, auth do token, timeout de 60 s) em `WEBDAV_URL + caminho`; chama `raise_for_status()` e devolve `parse_propfind(resp.text)`.
  - `listar_meses() -> list[str]`: nomes `AAAA-MM` das pastas da raiz, em ordem crescente.
  - `escolher_mes(meses: list[str], rf_mes: str | None) -> str`: `rf_mes` com strip; se ficar vazio ou for `None`, devolve `max(meses)`; se não estiver em `meses`, levanta `ValueError` cuja mensagem contém o valor pedido e a lista dos meses disponíveis.
  - `listar_zips(mes: str) -> list[tuple[str, int]]`: `(nome, tamanho)` dos arquivos `.zip` de `listar(mes + '/')`, ordenados por nome.
  - `precisa_baixar(caminho_local: str, tamanho_remoto: int) -> bool`: `True` se o arquivo não existe ou tem tamanho diferente.
  - `baixar(mes: str, nome: str, destino_dir: str, progresso=None) -> str`: `requests.get(..., stream=True, auth=..., timeout=60)` em `WEBDAV_URL + mes + '/' + nome`; `raise_for_status()`; grava em chunks de 1 MiB em `<destino_dir>/<nome>.part` (modo `'wb'`) e depois `os.replace` para `<destino_dir>/<nome>`; devolve o caminho final. `progresso`, se dado, é chamado como `progresso(bytes_baixados, total)` com `total` vindo do `Content-Length`.

- [ ] **Step 1: Criar o venv e escrever os testes que falham**

`python3 -m venv .venv && .venv/bin/pip install requests`

Em `code/test_fonte_rf.py` (`unittest`, com `unittest.mock.patch` em `fonte_rf.requests`), usar como fixture um XML de multistatus com: a raiz `/public.php/webdav/`, as pastas `2026-10/` e `2026-11/`, o arquivo `cnpj.tar.gz` (`getcontentlength` 64) e o arquivo `F.K03200%24Z.zip` (`getcontentlength` 22078), no mesmo formato da resposta real (`d:multistatus` / `d:response` / `d:href` / `d:propstat/d:prop/d:resourcetype/d:collection` / `d:getcontentlength`).

- `test_parse_propfind_ignora_raiz_e_decodifica`: 4 itens; contém `{'nome': '2026-11', 'pasta': True, 'tamanho': None}` e `{'nome': 'F.K03200$Z.zip', 'pasta': False, 'tamanho': 22078}`.
- `test_listar_meses_so_pastas_aaaa_mm`: com `listar` mockado devolvendo o parse da fixture → `['2026-10', '2026-11']`.
- `test_escolher_mes_padrao_mais_recente`: `escolher_mes(['2026-10', '2026-11'], None) == '2026-11'`; o mesmo para `''` e `'  '`.
- `test_escolher_mes_definido`: `escolher_mes(['2026-10', '2026-11'], ' 2026-10 ') == '2026-10'`.
- `test_escolher_mes_inexistente`: `ValueError`; a mensagem contém `'2020-01'` e `'2026-11'`.
- `test_listar_erro_http`: o mock de `requests.request` devolve uma resposta cujo `raise_for_status` levanta `requests.HTTPError` → `listar()` propaga `HTTPError` (no mock, manter `fonte_rf.requests.HTTPError` como a classe real).
- `test_listar_zips`: `listar` mockado → `[('F.K03200$Z.zip', 22078)]`.
- `test_precisa_baixar`: com `tempfile`: inexistente → `True`; 10 bytes vs 10 → `False`; 10 bytes vs 11 → `True`.
- `test_baixar_grava_part_e_renomeia`: deixar no destino um `X.zip.part` antigo com lixo; `requests.get` mockado com `iter_content` devolvendo `[b'ab', b'cd']` e `headers={'Content-Length': '4'}` → devolve `<dir>/X.zip` com conteúdo `b'abcd'`; `X.zip.part` não existe mais; `get` foi chamado com URL `WEBDAV_URL + '2026-11/X.zip'`, `auth=(SHARE_TOKEN, '')` e `stream=True`; o `progresso` recebeu por último `(4, 4)`.

- [ ] **Step 2: Rodar e confirmar que falha**

Run: `cd code && ../.venv/bin/python -m unittest test_fonte_rf -v`
Expected: erro `ModuleNotFoundError: No module named 'fonte_rf'`

- [ ] **Step 3: Implementar `code/fonte_rf.py` com as interfaces acima**

Namespace do parse: `{'d': 'DAV:'}`; `pasta` = existe `.//d:resourcetype/d:collection`; `tamanho` = `int` de `.//d:getcontentlength`, ou `None`.

- [ ] **Step 4: Rodar e confirmar que passa**

Run: `cd code && ../.venv/bin/python -m unittest test_fonte_rf -v`
Expected: 9 testes, `OK`

- [ ] **Step 5: Smoke test contra o servidor real**

Run: `cd code && ../.venv/bin/python -c "import fonte_rf as f; m=f.listar_meses(); print(m[0], m[-1], len(m)); z=f.listar_zips(f.escolher_mes(m, None)); print(len(z), z[0])"`
Expected: algo como `2023-05 2026-11 43` e `37 ('Cnaes.zip', 22078)`. Os valores exatos mudam conforme a Receita publica meses novos; o que importa é ter 37 zips.

- [ ] **Step 6: Commit**

```bash
git add code/fonte_rf.py code/test_fonte_rf.py
git commit -m "Módulo fonte_rf: listagem WebDAV, escolha do mês e download"
```

---

### Task 2: Integrar ao ETL e atualizar dependências e docs

**Files:**
- Modify: `code/ETL_coletar_dados_e_gravar_BD.py` (imports; `check_diff`; a seção que vai de `dados_rf = ...` até o fim da extração; a linha `Items = ...`)
- Modify: `requirements.txt`, `code/.env_template`, `README.md`, `CLAUDE.md`

**Interfaces:**
- Consumes: `fonte_rf.listar_meses`, `escolher_mes`, `listar_zips`, `precisa_baixar`, `baixar` (Task 1).

- [ ] **Step 1: Trocar descoberta e download no script**

- Remover `check_diff`, a constante `dados_rf`, a raspagem com BeautifulSoup/regex e o bloco comentado do download do layout. Remover os imports que deixam de ser usados (`bs4`, `ftplib`, `gzip`, `re`, `urllib.request`, `wget`) e adicionar `import fonte_rf`.
- Depois de carregar o `.env`: `mes = fonte_rf.escolher_mes(fonte_rf.listar_meses(), getEnv('RF_MES'))`; imprimir o mês escolhido; redefinir `output_files` e `extracted_files` como `os.path.join(<valor do .env>, mes)` e criar as pastas com `makedirs`.
- `Files = fonte_rf.listar_zips(mes)`; imprimir a lista numerada, como antes.
- Download: para cada `(nome, tamanho)`, se `precisa_baixar(os.path.join(output_files, nome), tamanho)`, chamar `baixar(mes, nome, output_files, progresso=bar_progress)`; se não, imprimir que o arquivo já existe e pular. `bar_progress(current, total)` continua igual (o parâmetro `width` não é usado e pode sair).
- Extração: iterar sobre os nomes de `Files`. Trocar o `except: pass` por `except Exception as e:` imprimindo o arquivo e o erro e continuando, para um zip corrompido não passar em silêncio.
- `Items = os.listdir(extracted_files)` (o filtro `endswith('')` não fazia nada). O resto da carga fica igual.

- [ ] **Step 2: Dependências e docs**

- `requirements.txt`: remover `wget`, `bs4`, `beautifulsoup4`, `lxml`.
- `code/.env_template`: adicionar a linha comentada `# RF_MES=2026-11` explicando que, vazio, usa o mês mais recente.
- `README.md`: trocar os links de fonte pelo link compartilhado; documentar `RF_MES` e as subpastas por mês; trocar o tamanho de exemplo de 2021 pelo de 2026-11 (~7 GB compactados, 37 arquivos).
- `CLAUDE.md`: atualizar o passo "Discover files" e o "Download" (WebDAV via `fonte_rf.py`, auth com o token, `RF_MES`, subpastas por mês, `.part`); trocar "no test suite" pelo comando de `unittest`; remover a menção à URL antiga.

- [ ] **Step 3: Verificar que o script compila e que não sobrou nada antigo**

Run: `.venv/bin/python -m py_compile code/ETL_coletar_dados_e_gravar_BD.py && grep -nE 'wget|bs4|BeautifulSoup|200\.152|check_diff|dados_rf' code/ETL_coletar_dados_e_gravar_BD.py requirements.txt README.md CLAUDE.md`
Expected: nenhuma linha no grep (exit 1 do grep) e nenhum erro de compilação.

- [ ] **Step 4: Verificação ponta a ponta da parte de download e extração**

Escrever em `/tmp/claude-1000/s/955773822194/scratchpad/smoke_download.py` um script que, com `sys.path` apontando para `code/`, usa `fonte_rf` para: escolher o mês mais recente; baixar `Cnaes.zip`, `Motivos.zip`, `Municipios.zip`, `Naturezas.zip`, `Paises.zip` e `Qualificacoes.zip` em `<scratchpad>/out/<mes>/`; extrair em `<scratchpad>/ext/<mes>/`; e imprimir os nomes extraídos. Depois, rodar de novo e confirmar que os downloads foram pulados (`precisa_baixar` → `False`).
Expected: 6 arquivos extraídos, com nomes terminando em `CNAECSV`, `MOTICSV`, `MUNICCSV`, `NATJUCSV`, `PAISCSV` e `QUALSCSV`; na segunda execução, nenhum download.

- [ ] **Step 5: Commit**

```bash
git add code/ETL_coletar_dados_e_gravar_BD.py requirements.txt code/.env_template README.md CLAUDE.md
git commit -m "ETL baixa da pasta compartilhada da Receita (WebDAV), com RF_MES e subpastas por mês"
```
