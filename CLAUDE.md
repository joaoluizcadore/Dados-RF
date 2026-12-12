# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

An ETL that loads the Receita Federal do Brasil's public CNPJ data (company registry) into PostgreSQL. It downloads the monthly `.zip` dumps, extracts them, parses the `;`-separated latin-1 CSVs with pandas, and writes them to Postgres. Code, comments, logs and docs are in Portuguese; keep new text in Portuguese to match.

There is no build or lint config. The whole pipeline is one script, `code/ETL_coletar_dados_e_gravar_BD.py`, plus `code/fonte_rf.py` (the download source). Tests cover only `fonte_rf`: `cd code && python -m unittest test_fonte_rf -v`.

## Running

```bash
pip install -r requirements.txt
psql -U postgres -f code/banco_de_dados.sql   # creates the "Dados_RFB" database
cp code/.env_template code/.env               # then edit paths and DB credentials
cd code && python ETL_coletar_dados_e_gravar_BD.py
```

- The script looks for `.env` in the **current working directory**, so run it from `code/`. If it isn't found, it blocks on `input()` asking for the folder.
- `.env` variables: `OUTPUT_FILES_PATH` (downloaded zips), `EXTRACTED_FILES_PATH` (extracted CSVs), optional `RF_MES` (`YYYY-MM`; empty or unset means the latest month), `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`.
- A full run takes hours and tens of GB of disk (the 2026-11 dump is 37 zips, about 7 GB zipped). To try a change, point `EXTRACTED_FILES_PATH` at a folder holding a small sample, or use the commented-out `nrows=` arguments in `read_csv`.

## How the script works

It is a flat top-level script split into `#%%` cells (runnable cell by cell in VS Code or Spyder). There are no functions for the main flow, only a few helpers at the top (`makedirs`, `to_sql`). The stages run in order:

1. **Discover files**: `code/fonte_rf.py` lists the months and the `.zip` files of the chosen month over WebDAV on the Receita's public Nextcloud share (`https://arquivos.receitafederal.gov.br/public.php/webdav/`, authenticating with the share token as user and an empty password). `RF_MES` picks the month (it must be complete); empty or unset means the latest month that has all 10 expected file groups (`fonte_rf.PREFIXOS_ESPERADOS`), falling back to the previous month if the newest is still being uploaded (`fonte_rf.escolher_mes_completo`). Zips and extracted CSVs go into per-month subfolders, `<OUTPUT_FILES_PATH>/<month>/` and `<EXTRACTED_FILES_PATH>/<month>/`.
2. **Download**: `fonte_rf.baixar` streams each zip to a `.part` file and renames it when complete. A file is skipped when a local file of the same size already exists (`fonte_rf.precisa_baixar`).
3. **Extract** all zips into the month's extracted folder. First the regular files directly inside that folder are deleted (so a republished month leaves no stale CSVs). A corrupt zip prints the file and the error; after all zips are tried, the script raises if any failed, before the DB connection, so no table is dropped.
4. **Classify** the extracted files by substring of the file name (`EMPRE`, `ESTABELE`, `SOCIO`, `SIMPLES`, `CNAE`, `MOTI`, `MUNIC`, `NATJU`, `PAIS`, `QUALS`). Any other file in that folder is ignored, but a stray file whose name contains one of these strings would be loaded.
5. **Load**, one copy-pasted block per table: `DROP TABLE IF EXISTS`, then for each file `read_csv(header=None, sep=';', encoding='latin-1', dtype={...})`, set the column names, and append through the chunked `to_sql` helper (4096 rows per insert). A change to one table's handling usually has to be repeated in the other blocks.
6. **Index**: creates indexes on `cnpj_basico` for `empresa`, `estabelecimento`, `socios` and `simples`.

Things that are easy to miss:

- **There is no DDL for the tables.** `banco_de_dados.sql` only creates the database. pandas `to_sql` creates every table from the DataFrame dtypes, so the per-table `*_dtypes` dicts (`object` vs nullable `'Int32'`) are the de facto schema. Change those dicts to change column types.
- Each run **drops and fully reloads** every table. There is no incremental load.
- The big files are read in slices to bound memory: `estabelecimento` loops `nrows=2_000_000` with `skiprows` until a short slice comes back; `simples` counts lines first and loads in 1,000,000-row parts. `empresa` and `socios` are read whole.
- `capital_social` comes as text with a decimal comma and is converted to float.
- `cnpj_basico` (8 digits, kept as text) is the key that joins `empresa`, `estabelecimento`, `socios` and `simples`. The small tables (`cnae`, `moti`, `munic`, `natju`, `pais`, `quals`) are code→description lookups with columns `codigo` and `descricao`.
- Column order and meaning follow the official layout PDF (`NOVOLAYOUTDOSDADOSABERTOSDOCNPJ.pdf` in the repo root). The ER diagram is `Dados_RFB_ERD.png` / `ERD_Dados_RFB.pgerd`.

## Other files

`Outros/consulta_cnpj_receita_base_dos_dados.sql` is a standalone BigQuery query against the Base dos Dados public dataset (`basedosdados.br_me_cnpj.*`). It is an alternative way to query the same data without running this ETL and has nothing to do with the Postgres pipeline.
