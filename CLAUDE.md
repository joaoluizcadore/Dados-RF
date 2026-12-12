# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

An ETL that loads the Receita Federal do Brasil's public CNPJ data (company registry) into PostgreSQL. It downloads the monthly `.zip` dumps and streams each zip straight into Postgres with `COPY` (no extraction to disk, no pandas). Code, comments, logs and docs are in Portuguese; keep new text in Portuguese to match.

There is no build or lint config. Code lives in `code/`:
- `ETL_coletar_dados_e_gravar_BD.py`: the entry script, a short flat script in `#%%` cells (reads `.env`, picks the month, downloads, loads).
- `fonte_rf.py`: the download source (WebDAV listing, month choice, downloads).
- `carga_rf.py`: the load into Postgres (table schema, `COPY`, indexes).
- `paralelo.py`: the shared thread runner used by downloads and loads. It stops at the first error or Ctrl+C: pending tasks are cancelled and an `ao_falhar` callback interrupts running ones (downloads check a `threading.Event`; loads call `conn.cancel()` on open connections).

## Tests

```bash
cd code && python -m unittest test_fonte_rf test_carga_rf test_paralelo -v
```

`test_carga_rf` has integration tests that need an empty, disposable Postgres; they are skipped unless `RF_TEST_DB` holds psycopg2 connection parameters. For example:

```bash
docker run -d --name rf-test -e POSTGRES_PASSWORD=test -p 55432:5432 postgres:16
docker exec rf-test psql -U postgres -c "CREATE DATABASE rf_test"
cd code && RF_TEST_DB="host=localhost port=55432 user=postgres password=test dbname=rf_test" python -m unittest test_carga_rf -v
```

The integration tests drop and recreate the ten tables in that database.

## Running

```bash
pip install -r requirements.txt
psql -U postgres -f code/banco_de_dados.sql   # creates the "Dados_RFB" database
cp code/.env_template code/.env               # then edit paths and DB credentials
cd code && python ETL_coletar_dados_e_gravar_BD.py
```

- The script looks for `.env` in the **current working directory**, so run it from `code/`. If it isn't found, it blocks on `input()` asking for the folder.
- `.env` variables: `OUTPUT_FILES_PATH` (downloaded zips), `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`, and optional `RF_MES` (`YYYY-MM`; empty or unset means the latest complete month), `DOWNLOAD_PARALELO` and `CARGA_PARALELA` (both default 4, must be ≥ 1), and `MAINTENANCE_WORK_MEM` (per-connection memory for index builds, default `256MB`).

## How it works

1. **Pick the month** (`fonte_rf.escolher_mes_completo`): lists the months and the `.zip` files over WebDAV on the Receita's public Nextcloud share (`https://arquivos.receitafederal.gov.br/public.php/webdav/`, authenticating with the share token as user and an empty password). `RF_MES` picks the month (it must be complete); otherwise it uses the newest month that has all 10 expected file groups (`fonte_rf.PREFIXOS_ESPERADOS`), falling back to older months while the newest is still being uploaded.
2. **Download** (`fonte_rf.baixar_todos`): only zips whose name starts with one of `fonte_rf.PREFIXOS_ESPERADOS` (others are listed as ignored) go to `<OUTPUT_FILES_PATH>/<month>/`, several at a time (the server caps speed per connection at roughly 3-4 MB/s, so parallel downloads multiply throughput). Each file streams to `.part` and is renamed when complete; files whose local size matches the listing are skipped, so a failed run can simply be re-run.
3. **Load** (`carga_rf.carregar`):
   - Validates every zip first (opens, exactly one member, every table has at least one file, then a full CRC check of every zip in parallel with `testzip`) before touching the database.
   - Drops and recreates the ten tables from `carga_rf.TABELAS`. This is the schema: column names and types match what the old pandas `to_sql` version created (text / integer / double precision), so existing queries keep working.
   - Runs `COPY ... FROM STDIN (FORMAT csv, DELIMITER ';', ENCODING 'LATIN1', FORCE_NULL (all columns))` per zip, streaming the zip member through `carga_rf.SemNul` (drops NUL bytes, which Postgres rejects). Files run in parallel threads, one connection each, largest first. `FORCE_NULL` turns empty fields (`""`) into NULL, as pandas did.
   - Then, per table in parallel: the conversions in `carga_rf.CONVERSOES` (`empresa.capital_social` is loaded as text and converted from decimal comma to double precision), the indexes on `cnpj_basico` (`carga_rf.INDICES`), and `ANALYZE`.

Things that are easy to miss:

- Each run **drops and fully reloads** every table, and the tables are empty while the load runs. There is no incremental load.
- Which table a zip goes to comes from the zip's file name prefix (`carga_rf.PREFIXO_TABELA`), not the name of the CSV inside.
- One difference from the old pandas version: pandas turned text values such as `NA`, `N/A`, `NULL` or `nan` into NULL; `COPY` keeps them as text (about 150-200 values per Estabelecimentos file). Documented in the README.
- `carga_rf.SemNul.read` must never return `b''` before the real end of file: psycopg2 treats an empty read as EOF and commits a truncated COPY without error.
- `cnpj_basico` (8 digits, kept as text) is the key that joins `empresa`, `estabelecimento`, `socios` and `simples`. The small tables (`cnae`, `moti`, `munic`, `natju`, `pais`, `quals`) are code→description lookups with columns `codigo` and `descricao`.
- Column order and meaning follow the official layout PDF (`NOVOLAYOUTDOSDADOSABERTOSDOCNPJ.pdf` in the repo root). The ER diagram is `Dados_RFB_ERD.png` / `ERD_Dados_RFB.pgerd`.

## Other files

`Outros/consulta_cnpj_receita_base_dos_dados.sql` is a standalone BigQuery query against the Base dos Dados public dataset (`basedosdados.br_me_cnpj.*`). It is an alternative way to query the same data without running this ETL and has nothing to do with the Postgres pipeline.
