# Dados Públicos CNPJ
- Fonte oficial da Receita Federal do Brasil (pasta compartilhada com os arquivos), [aqui](https://arquivos.receitafederal.gov.br/index.php/s/YggdBLfdninEJX9).
- Layout dos arquivos, [aqui](https://www.gov.br/receitafederal/dados/cnpj-metadados.pdf).

A Receita Federal do Brasil disponibiliza bases com os dados públicos do cadastro nacional de pessoas jurídicas (CNPJ).

De forma geral, nelas constam as mesmas informações que conseguimos ver no cartão do CNPJ, quando fazemos uma consulta individual, acrescidas de outros dados de Simples Nacional, sócios e etc. Análises muito ricas podem sair desses dados, desde econômicas, mercadológicas até investigações.

Nesse repositório consta um processo de ETL para **i)** baixar os arquivos e **ii)** carregá-los num banco de dados relacional PostgreSQL. Os zips são lidos diretamente (sem descompactar em disco) e enviados ao banco com `COPY`, vários arquivos ao mesmo tempo.

---------------------

### Infraestrutura necessária:
- [Python 3.8](https://www.python.org/downloads/release/python-3810/) ou mais recente
- [PostgreSQL 14.2](https://www.postgresql.org/download/) ou mais recente (o `COPY ... FORCE_NULL` exige 9.4+)

---------------------

### How to use:
1. Com o Postgres instalado, inicie a instância do servidor (pode ser local) e crie o banco de dados conforme o arquivo `banco_de_dados.sql`.

2. Crie um arquivo `.env` no diretório `code`, conforme as variáveis de ambiente do seu ambiente de trabalho (localhost). Utilize como referência o arquivo `.env_template`. Você pode também, por exemplo, renomear o arquivo de `.env_template` para apenas `.env` e então utilizá-lo:
   - `OUTPUT_FILES_PATH`: diretório de destino para o download dos arquivos (cada mês é baixado na subpasta `<OUTPUT_FILES_PATH>/AAAA-MM/`)
   - `RF_MES` (opcional): mês de referência no formato `AAAA-MM`, por exemplo `2026-11`. Se vazio ou não definido, usa o mês mais recente completo
   - `DOWNLOAD_PARALELO` (opcional, padrão 4): quantos arquivos baixar ao mesmo tempo. O servidor da Receita limita a velocidade por conexão (cerca de 3–4 MB/s), então baixar em paralelo multiplica a taxa total
   - `CARGA_PARALELA` (opcional, padrão 4): quantos arquivos carregar no banco ao mesmo tempo
   - `MAINTENANCE_WORK_MEM` (opcional, padrão `256MB`; use `MB` ou `GB`, mínimo `1MB`): memória por conexão na criação dos índices. Como até `CARGA_PARALELA` índices são criados ao mesmo tempo, o pico é `CARGA_PARALELA` × esse valor; reduza em servidores com pouca memória
   - `DB_USER`: usuário do banco de dados criado pelo arquivo `banco_de_dados.sql`
   - `DB_PASSWORD`: senha do usuário do BD
   - `DB_HOST`: host da conexão com o BD
   - `DB_PORT`: porta da conexão com o BD
   - `DB_NAME`: nome da base de dados na instância (`Dados_RFB` - conforme arquivo `banco_de_dados.sql`)

3. Instale as bibliotecas necessárias, disponíveis em `requirements.txt`:
```
pip install -r requirements.txt
```

4. Execute o arquivo `ETL_coletar_dados_e_gravar_BD.py` e aguarde a finalização do processo.
   - Arquivos de 2026-11: 37 arquivos, cerca de `7 GB` compactados.
   - Os downloads são feitos por WebDAV da pasta compartilhada da Receita (`https://arquivos.receitafederal.gov.br/public.php/webdav/`). Arquivos já baixados com o mesmo tamanho são pulados.
   - Se o download for interrompido ou falhar, execute novamente: os arquivos completos são pulados.
   - Se o mês mais recente ainda estiver incompleto na fonte, o script usa o mais recente que esteja completo. `RF_MES` força um mês específico (que deve estar completo).
   - Pastas `AAAA-MM` antigas, e zips/CSVs soltos nas pastas raiz deixados pela versão anterior (inclusive a pasta de arquivos extraídos, que não é mais usada), podem ser apagados para liberar espaço.
   - As tabelas são apagadas e recriadas a cada execução, e ficam vazias enquanto a carga roda.
   - Antes de apagar as tabelas, o script confere a integridade de todos os zips; um arquivo corrompido interrompe a execução sem mexer no banco. Para interromper a qualquer momento, use Ctrl+C.
   - Diferença em relação às versões anteriores (que usavam pandas): textos como `NA`, `N/A`, `NULL` ou `null` nos arquivos da Receita agora são gravados como texto, e não como `NULL`. Campos vazios continuam virando `NULL`.

---------------------

### Tabelas geradas:
- Para maiores informações, consulte o [layout](https://www.gov.br/receitafederal/pt-br/assuntos/orientacao-tributaria/cadastros/consultas/arquivos/NOVOLAYOUTDOSDADOSABERTOSDOCNPJ.pdf).
  - `empresa`: dados cadastrais da empresa em nível de matriz
  - `estabelecimento`: dados analíticos da empresa por unidade / estabelecimento (telefones, endereço, filial, etc)
  - `socios`: dados cadastrais dos sócios das empresas
  - `simples`: dados de MEI e Simples Nacional
  - `cnae`: código e descrição dos CNAEs
  - `quals`: tabela de qualificação das pessoas físicas - sócios, responsável e representante legal.
  - `natju`: tabela de naturezas jurídicas - código e descrição.
  - `moti`: tabela de motivos da situação cadastral - código e descrição.
  - `pais`: tabela de países - código e descrição.
  - `munic`: tabela de municípios - código e descrição.


- Pelo volume de dados, as tabelas  `empresa`, `estabelecimento`, `socios` e `simples` possuem índices para a coluna `cnpj_basico`, que é a principal chave de ligação entre elas.

### Modelo de Entidade Relacionamento:
![alt text](https://github.com/aphonsoar/Receita_Federal_do_Brasil_-_Dados_Publicos_CNPJ/blob/master/Dados_RFB_ERD.png)