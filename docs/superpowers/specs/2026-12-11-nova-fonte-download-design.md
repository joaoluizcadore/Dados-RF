# Nova fonte de download dos dados CNPJ — design

## Intenção
A fonte antiga (`http://200.152.38.155/CNPJ/`) não responde mais, e o ETL quebra logo no início. A Receita agora publica os arquivos numa pasta compartilhada Nextcloud: https://arquivos.receitafederal.gov.br/index.php/s/YggdBLfdninEJX9. O objetivo é trocar a fonte de download para esse endereço, sem que o usuário precise saber quais arquivos baixar.

## O que existe na fonte nova (verificado em 2026-12-11)
- WebDAV público: `https://arquivos.receitafederal.gov.br/public.php/webdav/`, com o token do link (`YggdBLfdninEJX9`) como usuário e senha vazia. Lista via `PROPFIND` com `Depth: 1`.
- Uma pasta por mês, `AAAA-MM`, de `2023-05` a `2026-11`, mais um `cnpj.tar.gz` de 64 GB na raiz (ignorado).
- Cada mês tem 37 zips: Empresas0–9, Estabelecimentos0–9, Socios0–9, Simples, Cnaes, Motivos, Municipios, Naturezas, Paises, Qualificacoes (~7 GB).
- Os arquivos dentro dos zips mantêm o padrão de nome (ex.: `F.K03200$Z.D61114.CNAECSV`), então a classificação por substring e a carga no banco não mudam.

## Objetivos
- Listar meses e arquivos via WebDAV.
- Mês: `RF_MES` opcional no `.env`. Se definido e inexistente, o script para com erro listando os meses disponíveis. Sem `RF_MES`, usa o mês mais recente.
- Baixar todos os `.zip` do mês escolhido.

## Fora do escopo
- Mudanças na carga no banco, o bug de arredondamento das partes do Simples, refatorar os blocos repetidos por tabela.

## Abordagens consideradas
- **WebDAV (escolhida):** listagem estruturada (XML) com o tamanho dos arquivos; não depende do layout da página.
- Raspar o HTML da página do link: descartada, porque a lista é montada por JavaScript e não vem no HTML.
- Baixar `cnpj.tar.gz`: descartado, porque são 64 GB, de jan/2026, e mistura todos os meses.

## Design
1. Função de listagem: `PROPFIND` via `requests` + parse com `xml.etree.ElementTree`. Retorna os meses (pastas `AAAA-MM`) e, para um mês, os `.zip` com o tamanho de cada um.
2. Seleção do mês conforme os objetivos.
3. Download com `requests` em streaming (auth básica com o token), com a barra de progresso. Pula o arquivo se o local já tem o tamanho informado na listagem (substitui o `HEAD` do `check_diff`). Grava em `.part` e renomeia ao final.
4. Uma subpasta por mês em `OUTPUT_FILES_PATH` e em `EXTRACTED_FILES_PATH` (decisão do Claude), para que os extraídos de meses diferentes não sejam carregados juntos.
5. Remover as dependências que deixam de ser usadas (`wget`, `bs4`, `beautifulsoup4`, `lxml`). Atualizar README, `.env_template` e CLAUDE.md.

## Verificação
Sem suíte de testes. Rodar a listagem contra o servidor real e baixar e extrair os zips pequenos (Cnaes, Motivos, Municipios, Naturezas, Paises, Qualificacoes). A carga completa no Postgres não faz parte da verificação.
