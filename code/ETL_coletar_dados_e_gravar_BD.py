import os
import pathlib
import time

from dotenv import load_dotenv

import carga_rf
import fonte_rf


#%%
# Ler arquivo de configuração de ambiente # https://dev.to/jakewitcher/using-env-files-for-environment-variables-in-python-applications-55a1
def getEnv(env, padrao=None):
    valor = os.getenv(env)
    return valor if valor not in (None, '') else padrao


current_path = pathlib.Path().resolve()
dotenv_path = os.path.join(current_path, '.env')
if not os.path.isfile(dotenv_path):
    print(r'Especifique o local do seu arquivo de configuração ".env". Por exemplo: C:\...\Receita_Federal_do_Brasil_-_Dados_Publicos_CNPJ\code')
    local_env = input()
    dotenv_path = os.path.join(local_env, '.env')
print(dotenv_path)
load_dotenv(dotenv_path=dotenv_path)

#%%
# Ler detalhes do arquivo ".env":
try:
    output_files = getEnv('OUTPUT_FILES_PATH')
    if not output_files:
        raise ValueError('OUTPUT_FILES_PATH deve estar definido.')
    conexao = {'host': getEnv('DB_HOST'), 'port': getEnv('DB_PORT'), 'user': getEnv('DB_USER'),
               'password': getEnv('DB_PASSWORD'), 'dbname': getEnv('DB_NAME')}
    download_paralelo = int(getEnv('DOWNLOAD_PARALELO', 4))
    carga_paralela = int(getEnv('CARGA_PARALELA', 4))
    if download_paralelo < 1 or carga_paralela < 1:
        raise ValueError('DOWNLOAD_PARALELO e CARGA_PARALELA devem ser pelo menos 1.')
    maintenance_work_mem = getEnv('MAINTENANCE_WORK_MEM', '256MB')
except Exception:
    print('Erro na leitura das configurações, verifique o arquivo ".env" ou o local informado do seu arquivo de configuração.')
    raise

#%%
# Mês de referência (AAAA-MM). Vazio ou não definido: usa o mais recente que esteja completo.
# (Chamada de rede: erros de conexão/HTTP não têm relação com o ".env".)
inicio = time.time()
mes, Files = fonte_rf.escolher_mes_completo(fonte_rf.listar_meses(), getEnv('RF_MES'))
print('Mês escolhido: ' + mes)

# Só os arquivos que o script sabe carregar; outros que a Receita venha a publicar são ignorados.
ignorados = [nome for nome, _ in Files if not nome.startswith(fonte_rf.PREFIXOS_ESPERADOS)]
if ignorados:
    print('Arquivos ignorados (sem tabela correspondente): ' + ', '.join(ignorados))
Files = [(nome, tamanho) for nome, tamanho in Files if nome.startswith(fonte_rf.PREFIXOS_ESPERADOS)]

# Cada mês fica em sua própria subpasta
output_files = os.path.join(output_files, mes)
os.makedirs(output_files, exist_ok=True)
print('Pasta dos arquivos: ' + output_files)

#%%
########################################################################################################################
## DOWNLOAD ############################################################################################################
########################################################################################################################
download_inicio = time.time()
zips = fonte_rf.baixar_todos(mes, Files, output_files, paralelo=download_paralelo)
print('Tempo de download (em segundos): %.0f' % (time.time() - download_inicio))

#%%
########################################################################################################################
## CARGA NO BANCO ######################################################################################################
########################################################################################################################
# Os zips são lidos direto (sem descompactar em disco) e enviados ao PostgreSQL com COPY.
# As tabelas são apagadas e recriadas; os índices em `cnpj_basico` são criados no final.
carga_rf.carregar(zips, conexao, paralelo=carga_paralela, maintenance_work_mem=maintenance_work_mem)

#%%
print('Tempo total (em segundos): %.0f' % (time.time() - inicio))
print("""Processo 100% finalizado! Você já pode usar seus dados no BD!
 - Desenvolvido por: Aphonso Henrique do Amaral Rafael
 - Contribua com esse projeto aqui: https://github.com/aphonsoar/Receita_Federal_do_Brasil_-_Dados_Publicos_CNPJ
""")
