# 07 — Testes

**Objetivo do documento:** explicar a estratégia de testes do pipeline, como rodá-los e o que cada grupo de testes
garante em relação às especificações (OpenSpec) de cada change.

## Como rodar

| Comando | O que roda |
|---|---|
| `make test` | testes unitários: `pytest -m "not integration"` (offline, rápidos) |
| `make test-all` | todos os testes, inclusive os marcados com `@pytest.mark.integration` |
| `.venv/bin/python -m pytest --cov=src --cov-report=term-missing -m "not integration"` | unitários com relatório de cobertura de `src/` |
| `.venv/bin/python -m pytest -m integration` | só os testes de integração |

O marcador `integration` está registrado em `pyproject.toml` (`[tool.pytest.ini_options]`, com `--strict-markers`,
então um marcador digitado errado é erro, não teste silenciosamente incluído).

## Estratégia

- **Rastreabilidade com a spec.** Cada `#### Scenario` das specs da change vira pelo menos um teste. Os testes que
  verificam diretamente um cenário levam o nome `test_<capability>__<cenario>[__detalhe]` (por exemplo
  `test_execucao_pipeline__erro_na_camada_silver__subprocesso`); a tabela de cada change abaixo liga cenário → testes.
- **Unitários offline.** Nada de rede nem de dados reais. A configuração usada nos testes é um `config.yaml` sintético
  gravado em `tmp_path` pelas fixtures de `tests/conftest.py` (`base_config`, `write_config`, `config_file`); como os
  caminhos relativos são resolvidos contra o diretório do arquivo, dados, banco e logs dos testes ficam no diretório
  temporário e nunca tocam `data/`. Fixtures de dados das próximas changes (amostras pequenas de SIDRA, SINISA, IBGE)
  ficarão em `tests/fixtures/`.
- **Camadas substituídas por registradores.** Para testar a orquestração, o `run` de cada camada é trocado
  (`monkeypatch`) por uma função que registra nome e `RunOptions` ou levanta exceção; assim se verifica ordem, parada
  na falha e repasse de opções sem depender do conteúdo das camadas.
- **Linha de comando real.** Os cenários de código de saída também são verificados em subprocesso
  (`python -m src.pipeline ...`). Para provocar erro numa camada dentro do subprocesso, o teste cria um
  `sitecustomize.py` temporário (no `PYTHONPATH` do filho) que troca `src.<camada>.run` por uma função que levanta
  exceção — o código de produção não é alterado.
- **Casos de borda obrigatórios.** Configuração: YAML malformado (5 variantes), arquivo inexistente, diretório no lugar
  do arquivo, arquivo vazio, topo que não é mapeamento, seção com tipo errado, chave nula, tipos errados (texto onde se
  espera número, booleano onde se espera inteiro, inteiro onde se espera texto), números não finitos (`.nan`, `.inf`),
  UTF-8 com acentos nos valores e nos caminhos, UTF-8 com BOM, arquivo em Latin-1, caminhos relativos × absolutos,
  `..`, independência do diretório corrente. Pipeline: exceção na Bronze/Silver/Gold, `--camadas` repetidas e fora de
  ordem, `--camadas` vazio, camada válida + inválida, maiúsculas, separador errado.
- **Testes que podem falhar de verdade.** Proibido `assert True`, assert só de tipo ou mock que testa o próprio mock.
  A suíte é validada por **mutação**: o tester aplica mutações numa *cópia* do projeto (nunca em `src/`) e confere que
  pelo menos um teste falha em cada uma (resultado por change abaixo).
- **Integração.** Testes que precisam de rede, de `uv`/`make` ou dos dados reais levam `@pytest.mark.integration` e
  fazem `pytest.skip` com motivo claro quando o pré-requisito não existe (ex.: `uv` fora do `PATH`, banco não gerado).
- **Convenções verificadas estaticamente.** `src/` sem `print(`, sem URL e sem caminho `data/` fixo; `requirements.txt`
  só com `nome==versão`; `Makefile` com os alvos exigidos e `clean` que nunca apaga a Bronze; `.gitignore` avaliado
  **pelo próprio git** (`git check-ignore --no-index`, sem o excludesFile global da máquina): banco, logs e benchmarks
  ignorados, `data/bronze/` versionada (arquivos brutos e manifesto não ignorados), `*.part` ignorado (regra nova,
  ver o delta de `execucao-pipeline` em `ingestao-bronze`).

## Cobertura por change

### `setup-projeto` (capability `execucao-pipeline`)

Arquivos: `tests/conftest.py`, `tests/test_config.py`, `tests/test_logging_setup.py`, `tests/test_layers.py`,
`tests/test_pipeline.py`, `tests/test_project_files.py`. Os nomes abaixo omitem os parâmetros (`[...]`) dos testes
parametrizados; o número entre parênteses é a quantidade de casos.

| Requisito / cenário da spec | Testes |
|---|---|
| **Configuração válida** — config do repositório vira objeto tipado; caminhos relativos à raiz | `test_config.py`: `test_config_do_repositorio_carrega`, `test_execucao_pipeline__configuracao_valida__objeto_tipado`, `test_caminhos_relativos_resolvidos_contra_diretorio_do_config`, `test_caminho_absoluto_e_preservado`, `test_caminhos_independem_do_diretorio_corrente`, `test_caminho_do_config_relativo_ao_cwd`, `test_caminho_relativo_com_ponto_ponto_e_normalizado`, `test_utf8_com_acentos_nos_valores`, `test_utf8_com_bom_e_aceito`, `test_tipos_http`, `test_limites_minimos_aceitos`, `test_nivel_de_log_normalizado_para_maiusculas`, `test_config_e_congelada`, `test_sources_ausente_ou_vazia`, `test_sources_preserva_ordem_e_e_somente_leitura`; `test_pipeline.py`: `test_execucao_pipeline__configuracao_valida__sem_config_usa_o_do_repositorio`, `test_config_padrao_e_o_da_raiz` |
| **Chave obrigatória ausente** — erro que nomeia a chave, antes de qualquer camada, saída ≠ 0 | `test_config.py`: `test_chave_obrigatoria_ausente_nomeia_a_chave` (11), `test_secao_obrigatoria_ausente` (4), `test_chave_com_valor_nulo_conta_como_ausente`, `test_chave_obrigatoria_ausente_no_config_do_repositorio_copiado`, `test_valor_invalido_nomeia_a_chave` (9), `test_tipo_errado_nomeia_a_chave` (14), `test_secao_com_tipo_errado` (4), `test_numero_nao_finito_e_recusado` (4), `test_arquivo_inexistente`, `test_diretorio_no_lugar_do_arquivo`, `test_arquivo_vazio`, `test_yaml_invalido`, `test_yaml_malformado_variantes` (5), `test_topo_nao_mapeamento`, `test_arquivo_fora_de_utf8_vira_config_error`, `test_arquivo_sem_permissao_de_leitura_vira_config_error`, `test_sources_invalida`, `test_fonte_com_parametros_que_nao_sao_mapeamento`; `test_pipeline.py`: `test_chave_obrigatoria_ausente_via_pipeline`, `test_config_inexistente_via_pipeline`, `test_configuracao_invalida_nao_cria_arquivo_de_log`, `test_execucao_pipeline__chave_obrigatoria_ausente__subprocesso` |
| **Execução completa** — bronze, silver, gold nessa ordem; código 0 | `test_pipeline.py`: `test_execucao_completa`, `test_execucao_completa_com_camadas_reais`, `test_cli_execucao_completa`, `test_execucao_pipeline__execucao_completa__subprocesso_ordem_no_log`; `test_layers.py`: `test_camada_importa_e_registra_que_nao_tem_etapas` (3) |
| **Execução parcial** — só as pedidas, sempre na ordem canônica | `test_pipeline.py`: `test_execucao_parcial`, `test_execucao_parcial_respeita_ordem_canonica`, `test_execucao_pipeline__execucao_parcial__repetidas_e_fora_de_ordem` (4), `test_execucao_pipeline__execucao_parcial__subprocesso`, `test_canonical_order`, `test_log_so_das_camadas_executadas` |
| **Camada inválida** — recusa com mensagem de uso e saída ≠ 0 | `test_pipeline.py`: `test_camada_invalida`, `test_execucao_pipeline__camada_invalida__variantes` (5), `test_cli_camada_invalida`, `test_execucao_pipeline__camada_invalida__subprocesso_codigo_2` |
| **Erro na camada silver** — gold não roda; log com "silver"; saída ≠ 0 | `test_pipeline.py`: `test_erro_na_camada_silver`, `test_execucao_pipeline__erro_na_camada_silver__registra_camadas_puladas`, `test_execucao_pipeline__erro_na_camada_silver__subprocesso`; mesma regra nas outras camadas: `test_erro_na_camada_bronze_impede_silver_e_gold`, `test_erro_na_camada_bronze__subprocesso`, `test_erro_na_camada_gold_retorna_falha` |
| **Log em arquivo** — início e fim de cada camada, com tempo; formato data/hora, nível, módulo, mensagem; sem `print` | `test_pipeline.py`: `test_log_em_arquivo_inicio_e_fim_de_cada_camada`, `test_execucao_pipeline__log_em_arquivo__inicio_antes_do_fim_em_ordem`, `test_execucao_pipeline__log_em_arquivo__tempo_decorrido_reflete_a_camada`, `test_execucao_pipeline__log_em_arquivo__local_e_nome_do_config`, `test_log_em_arquivo_acumula_entre_execucoes`; `test_logging_setup.py`: `test_arquivo_recebe_linhas_no_formato`, `test_nivel_filtra_mensagens`, `test_reconfigurar_nao_duplica_linhas`, `test_console_em_stderr`; `test_project_files.py`: `test_src_nao_usa_print` |
| **Versões fixas** — toda dependência com `==` | `test_project_files.py`: `test_requirements_todas_as_linhas_com_versao_exata`, `test_execucao_pipeline__versoes_fixas__formato_estrito`, `test_requirements_inclui_dependencias_diretas_e_de_teste`, `test_python_versao_declarada` |
| **Instalação do zero** — `make setup` numa cópia limpa cria venv 3.12; `make test` termina com 0 | `test_project_files.py`: `test_execucao_pipeline__instalacao_do_zero` (**integration**: copia o repositório para `tmp_path` sem `.venv/` e `data/`, roda `make setup`, confere `python --version` 3.12 e roda `make test`), `test_makefile_alvos` |
| **data/ ignorado** (substituído pelo delta MODIFIED da change `ingestao-bronze`; ver a tabela daquela change) | `test_project_files.py`: `test_gitignore_ignora_ambiente_e_caches`, `test_paths_do_config_ficam_dentro_de_data`, `test_makefile_clean_nunca_remove_bronze`, `test_makefile_clean_remove_banco_logs_e_benchmarks`, `test_makefile_caminhos_espelham_config_yaml`. Os antigos `test_gitignore_ignora_data` e `test_execucao_pipeline__data_ignorado__entrada_exata` (exigiam a entrada `data/` e proibiam `!data`) foram reescritos para a regra nova |
| Tarefas sem cenário próprio (`--refresh`, pacotes, convenções, esqueleto da lauda) | `test_refresh_repassado_as_camadas`, `test_run_options_padrao_e_congelado`, `test_pacotes_tem_init`, `test_src_sem_urls_ou_caminhos_de_dados_fixos`, `test_lauda_documentos_e_auditoria_existem`, `test_lauda_readme_mapeia_todos_os_documentos`, `test_registro_decisoes_tem_tabela_do_enunciado`, `test_arquitetura_tem_diagrama_mermaid_do_fluxo` |

#### Resultado (2026-12-01, Python 3.12.16, pytest 9.2.0; após a correção do coder)

| Comando | Resultado |
|---|---|
| `make test` | **142 passed, 0 failed, 1 deselected** (código de saída 0) |
| `.venv/bin/python -m pytest -m integration` | **1 passed, 142 deselected**: `test_execucao_pipeline__instalacao_do_zero` (`make setup` na cópia limpa → Python 3.12; `make test` da cópia → código 0) |
| `.venv/bin/python -m pytest --cov=src --cov-report=term-missing -m "not integration"` | 142 passed; cobertura de `src/` **99 %** (236 instruções, 1 não coberta: `src/pipeline.py:159`, o `sys.exit(main())` do `__main__`, exercitado só nos testes em subprocesso); `src/config.py` 100 % |

Falhas encontradas na primeira rodada (5 failed, 135 passed), já corrigidas pelo coder em `src/config.py`:

1. `test_arquivo_fora_de_utf8_vira_config_error`: um `config.yaml` em Latin-1 levantava `UnicodeDecodeError` em vez de
   `ConfigError` (via `python -m src.pipeline`, o resultado era um traceback cru). Agora `_read_yaml` converte
   `UnicodeDecodeError` e `OSError` em `ConfigError`. O ramo `OSError` é coberto por
   `test_arquivo_sem_permissao_de_leitura_vira_config_error`, que é pulado se o usuário for root.
2. `test_numero_nao_finito_e_recusado` (4 casos): `http.timeout` e `http.backoff_base` aceitavam `.nan` e `.inf`.

Ressalva do reviewer atendida: `test_makefile_caminhos_espelham_config_yaml` lê as variáveis `WAREHOUSE` e `LOGS_DIR`
do `Makefile` e compara com `load_config(config.yaml).paths.warehouse` e `.paths.logs`, relativos à raiz, em vez de
fixar strings literais. Alterar qualquer uma das duas variáveis no `Makefile` faz o teste falhar (verificado por mutação).

Mutação (cópia do projeto em diretório temporário; `src/` intocado): **26 de 26 mutações detectadas**. Entre elas:
ordem canônica trocada ou ignorada; falha de camada que não interrompe (`continue`); código de falha 0; tempo removido
do log de fim; `--refresh` não repassado; nome da camada fora do log de erro; arquivo de log fixo; caminho relativo
resolvido contra o diretório corrente; `None` ou booleano aceitos como valor; erro de YAML não convertido; mensagem que
não nomeia a chave; formato de log sem data e módulo; handlers duplicados; console em `stdout`; `clean` apagando a
Bronze; `>=` no `requirements.txt`; `.gitignore` sem `data/`; `WAREHOUSE`/`LOGS_DIR` do `Makefile` divergentes do
`config.yaml`.

### `ingestao-bronze` (capability `ingestao-bronze`)

Arquivos: `tests/test_bronze_config.py`, `tests/test_http_files_checks.py`, `tests/test_bronze_collect.py`,
`tests/test_bronze_benchmark.py`, `tests/test_bronze_preview.py`, `tests/test_notebooks.py` (escritos pelo coder);
`tests/test_bronze_edge_cases.py` (casos de borda, unitários) e `tests/test_bronze_real.py` (Bronze real, **integration**,
somente leitura) escritos pelo tester; apoio em `tests/bronze_support.py` (conteúdos sintéticos, `FakeServer`/`FakeSession`
thread-safe com fila de respostas por URL) e `tests/fixtures/bronze/sidra_bom_acentos_crlf.json` (JSON do SIDRA com BOM,
acentos, CRLF e os símbolos `-`, `..`, `X`).

Como a rede fica de fora:

- todas as URLs dos testes estão em `fontes.invalid` (RFC 2606) e as sessões HTTP são simuladas (`session_factory`), com
  a função de espera do backoff injetada (os testes não dormem);
- a fixture autouse `_bloqueia_rede` (`tests/conftest.py`) vale para todo teste não `integration` e tem três camadas,
  para não depender da máquina: (1) remove as variáveis de proxy (`HTTP(S)_PROXY`, `ALL_PROXY`, `NO_PROXY`, maiúsculas
  e minúsculas); (2) troca `requests.adapters.HTTPAdapter.send` por uma versão que recusa URL cujo host não é loopback
  **antes** de escolher proxy ou abrir conexão; (3) troca `socket.getaddrinfo`/`connect`/`connect_ex` (clientes sem
  `requests`). Qualquer tentativa levanta `NetworkBlockedError` (subclasse de `requests.ConnectionError`) **e reprova o
  teste na finalização**, mesmo que o código sob teste engula a exceção (a coleta transforma exceções em "falhou").
  A camada 2 foi acrescentada depois que, num ambiente em nuvem com `HTTPS_PROXY=http://127.0.0.1:<porta>`, a guarda
  só de socket deixou passar a conexão (o destino era o proxy em loopback e o proxy é que saía para a rede; erro
  "Tunnel connection failed: 403"). Isso prova o cenário "Benchmark fora da suíte padrão" para a suíte inteira, não só
  por inspeção do `Makefile`;
- os testes que usam a Bronze real (`data/bronze/`) só leem; os que precisam rodar a coleta sobre ela copiam a Bronze para
  `tmp_path`.

| Requisito / cenário da spec | Testes |
|---|---|
| **Expansão por ano** | `test_bronze_config.py`: `test_ingestao_bronze__expansao_por_ano`, `test_ingestao_bronze__expansao_por_ano__config_real`, `test_plano_ordenado_imutavel_e_deterministico` |
| **Conjunto completo de fontes** (10 arquivos) | `test_bronze_config.py`: `test_ingestao_bronze__conjunto_completo_de_fontes`, `test_config_do_repositorio_declara_as_6_fontes`; `test_bronze_real.py`: `test_bronze_real__exatamente_os_10_arquivos_do_plano` (integration) |
| **Integridade do arquivo gravado** | `test_http_files_checks.py`: `test_ingestao_bronze__integridade_do_arquivo_gravado`; `test_bronze_collect.py`: `test_primeira_coleta_grava_bytes_e_manifesto`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__integridade_do_arquivo_gravado__via_coleta_bytes_arbitrarios` (BOM/CRLF/acentos chegam ao disco intactos); `test_bronze_real.py`: `test_bronze_real__manifesto_confere_com_os_arquivos` (integration: sha256 e tamanho em disco = manifesto) |
| **Gravação atômica** | `test_http_files_checks.py`: `test_ingestao_bronze__gravacao_atomica`, `test_gravacao_atomica_preserva_versao_anterior_em_erro`, `test_gravacao_com_hash_divergente_nao_toca_o_destino`, `test_sobrescrita_atomica_troca_conteudo`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__gravacao_atomica__transferencia_interrompida_via_coleta` (`ChunkedEncodingError` em todas as tentativas), `test_ingestao_bronze__gravacao_atomica__erro_de_disco_via_coleta`, `test_ingestao_bronze__residuo_de_execucao_interrompida` (3: baixado/pulado/falhou) |
| **Resíduo de execução interrompida** (cenário novo) | `test_bronze_edge_cases.py`: `test_ingestao_bronze__residuo_de_execucao_interrompida` (3: `.part` antigo some com o arquivo baixado, pulado ou falho; uma linha de WARNING nomeando o resíduo), `test_part_residual_varios_niveis_log_e_so_arquivos` (`.part` em subdiretórios e de fonte retirada do config; diretório `*.part`, `part.json`, `x.partial` e `.part` fora da Bronze intocados; log sem caminho absoluto), `test_part_residual_que_nao_pode_ser_removido_nao_derruba_a_coleta` (`unlink` com `PermissionError`: aviso e a coleta segue), `test_part_residual_sem_diretorio_da_bronze_nao_falha` |
| **JSON do SIDRA válido** | `test_http_files_checks.py`: `test_ingestao_bronze__json_do_sidra_valido` (com e sem BOM); `test_bronze_edge_cases.py`: `test_json_do_sidra_com_bom_e_acentos_e_aceito_e_previa_le_os_rotulos`; `test_bronze_real.py`: `test_bronze_real__todos_passam_na_checagem_estrutural` (integration) |
| **Resposta inválida do SIDRA** | `test_http_files_checks.py`: `test_ingestao_bronze__resposta_invalida_do_sidra` (9: HTML, texto de erro, vazio, `{}`, `[]`, só cabeçalho, sem `V`, item não-objeto, não UTF-8); `test_bronze_edge_cases.py`: `test_resposta_invalida_do_sidra__variantes` (5), `test_json_em_latin1_e_rejeitado_com_fonte_e_arquivo`, `test_resposta_200_sempre_html_nao_grava_nada`, `test_formato_sem_checagem_e_rejeitado_com_fonte_e_arquivo` |
| **Membro configurado confere com o zip real** | `test_bronze_config.py`: `test_ingestao_bronze__membro_configurado_confere_com_o_zip_real__valor_do_config`, `..._zip_coletado` (integration); `test_bronze_real.py`: `test_ingestao_bronze__membro_configurado_confere_com_o_zip_real__membro_legivel` (integration: membro em NFC, não vazio, assinatura `PK` do xlsx); `test_http_files_checks.py`: `test_zip_com_nome_em_nfd_confere_em_nfc`; `test_bronze_edge_cases.py`: `test_zip_sem_marca_utf8_com_nome_utf8_e_aceito` (NFC e NFD, sem a marca UTF-8 do zip), `test_zip_sem_marca_utf8_com_nome_cp437_legitimo_e_mantido`, `test_zip_com_membro_em_nfd_via_coleta_e_gravado_sem_alteracao` |
| **Zip do SINISA sem o membro esperado** | `test_http_files_checks.py`: `test_ingestao_bronze__zip_do_sinisa_sem_o_membro_esperado`, `test_conteudo_que_nao_e_zip_e_rejeitado` (3); `test_bronze_edge_cases.py`: `test_zip_com_membro_parecido_mas_diferente_e_rejeitado` (sem acento, sem diretório, `.xls`), `test_zip_truncado_e_rejeitado` |
| **Paralelo igual ao sequencial** | `test_bronze_collect.py`: `test_ingestao_bronze__paralelo_igual_ao_sequencial`, `test_paralelo_usa_varias_threads`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__paralelo_igual_ao_sequencial__latencias_e_ordem_de_chegada` (latências diferentes por URL, respostas chegando fora de ordem e retries no meio; mesmos sha256, mesmo manifesto, mesma ordem, sem requisições duplicadas), `test_manifesto_ordenado_mesmo_com_tarefas_fora_de_ordem`, `test_manifesto_gravado_so_pela_thread_principal_e_uma_vez` |
| **Falha transitória** (503 → 200, log com espera) | `test_http_files_checks.py`: `test_ingestao_bronze__falha_transitoria`, `test_erros_de_rede_sao_repetidos` (conexão, timeout, `ChunkedEncodingError`), `test_resposta_200_reprovada_na_checagem_e_repetida`, `test_429_respeita_retry_after_limitado`, `test_parse_retry_after`; `test_bronze_edge_cases.py`: `test_resposta_200_com_html_e_reprovada_e_repetida_via_coleta` (SIDRA e zip), `test_429_com_retry_after_acima_do_teto_via_coleta` (Retry-After em segundos e em data HTTP acima de `backoff_max`; cabeçalho ilegível → exponencial) |
| **Falha definitiva de um arquivo** | `test_bronze_collect.py`: `test_ingestao_bronze__falha_definitiva_de_um_arquivo`, `test_run_da_camada_termina_com_erro_nomeando_todos_os_que_falharam`, `test_excecao_inesperada_numa_tarefa_fica_isolada`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__falha_definitiva_de_um_arquivo__varias_falhas_com_varios_workers` (404, 503 e transferência cortada com 6 workers: 7 gravados, erro nomeia os 3) |
| **Limite de tentativas** | `test_http_files_checks.py`: `test_ingestao_bronze__limite_de_tentativas`, `test_backoff_limitado_por_backoff_max`, `test_max_retries_zero_faz_uma_tentativa`, `test_resposta_200_sempre_reprovada_esgota_tentativas`; `test_bronze_edge_cases.py`: `test_esperas_crescentes_registradas_no_log`, `test_429_sem_novas_tentativas_disponiveis_falha` |
| **Erro de cliente não é repetido** | `test_http_files_checks.py`: `test_ingestao_bronze__erro_de_cliente_nao_e_repetido` (400/403/404/410), `test_erro_de_requisicao_nao_transitorio_nao_e_repetido`; `test_bronze_edge_cases.py`: `test_erro_de_cliente_nao_e_repetido__via_coleta`, `test_apenas_get_e_usado` |
| **Log de uma coleta com um arquivo pulado** | `test_bronze_collect.py`: `test_ingestao_bronze__log_de_uma_coleta_com_um_arquivo_pulado`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__log_de_uma_coleta_com_um_arquivo_pulado__bytes_reais` (bytes da linha = tamanho real; um único resumo 9/1/0), `test_log_com_falha_conta_falhos_no_resumo` |
| **Arquivo sem entrada no manifesto** | `test_bronze_collect.py`: `test_ingestao_bronze__arquivo_sem_entrada_no_manifesto`, `test_manifesto_ilegivel_e_tratado_como_vazio`, `test_url_alterada_no_config_forca_nova_coleta`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__arquivo_sem_entrada_no_manifesto__manifesto_apagado`, `test_manifesto_corrompido_ou_ilegivel_rebaixa_tudo_e_regrava` (6: vazio, JSON inválido, objeto, UTF-16, Latin-1, `null`), `test_manifesto_com_entradas_malformadas`, `test_entrada_sem_arquivo_em_disco_e_removida_ou_rebaixada`, `test_skip_exige_mesmo_formato_e_mesma_url_do_manifesto` (2: entrada com sha256 que confere mas outro formato ou outra URL → baixado de novo; mutante (b) da auditoria), `test_entrada_fora_do_plano_so_e_mantida_se_o_arquivo_continua_integro` (3: arquivo de fonte retirada do config intacto/apagado/alterado; mutante (a)), `test_entrada_fora_do_plano_com_sha256_que_nao_confere_desde_o_inicio_e_descartada` |
| **Chave repetida no manifesto** (cenário novo) | `test_bronze_edge_cases.py`: `test_ingestao_bronze__chave_repetida_no_manifesto` (2: entrada certa primeiro e por último; mata "vale a primeira" e "vale a última", mutante (c)) |
| **Recoleta falha com versão anterior válida** | `test_bronze_collect.py`: `test_ingestao_bronze__recoleta_falha_com_versao_anterior_valida`; `test_bronze_edge_cases.py`: `..._recoleta_falha_com_versao_anterior_valida__varios_motivos` (HTML 200, conexão recusada e erro de disco no `--refresh`: bytes, mtime e entrada antigos preservados), `test_recoleta_falha_sem_versao_anterior_valida_nao_mantem_entrada`; `test_bronze_real.py`: `..._recoleta_falha_com_versao_anterior_valida__bronze_real_em_copia` (integration) |
| **Segunda execução** | `test_bronze_collect.py`: `test_ingestao_bronze__segunda_execucao`, `test_run_da_camada_com_refresh`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__segunda_execucao__manifesto_byte_a_byte_e_sem_duplicar`; `test_bronze_real.py`: `test_ingestao_bronze__segunda_execucao__bronze_real_em_copia` (integration: 10 pulados, 0 requisições) |
| **Arquivo corrompido localmente** | `test_bronze_collect.py`: `test_ingestao_bronze__arquivo_corrompido_localmente`; `test_bronze_edge_cases.py`: `..._arquivo_corrompido_localmente__truncado_para_zero_bytes`, `test_arquivo_ilegivel_em_disco_e_rebaixado` (pulado como root), `test_erro_de_leitura_ao_conferir_sha256_rebaixa_o_arquivo` (mesmo caso via `OSError` simulado; roda também como root) |
| **Recoleta forçada** | `test_bronze_collect.py`: `test_ingestao_bronze__recoleta_forcada`, `test_run_da_camada_com_refresh`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__recoleta_forcada__bytes_novos_substituem` |
| **Benchmark de coleta** | `test_bronze_benchmark.py`: `test_benchmark_offline_estrutura_e_bronze_intocada`, `test_benchmark_grava_resultado_em_paths_benchmarks`, `test_benchmark_falha_se_algum_download_falhar`, `test_resumo_calcula_speedup_e_amdahl_com_tempos_controlados`; `test_bronze_edge_cases.py`: `test_benchmark_com_config_real_nao_toca_a_bronze_do_pipeline` (`config.yaml` real + servidor simulado: `data/bronze/` sem nenhuma alteração de mtime/tamanho; diretório temporário novo por execução e apagado), `test_benchmark_main_rejeita_config_invalida_e_workers_invalidos` (4: config inexistente, config inválida, `--workers 0`, `--workers -2` → código 1, motivo no log, `run_benchmark` não chamado, nada gravado), `test_benchmark_main_grava_resultado_e_load_result_le` (código 0; `load_result` devolve exatamente o JSON gravado; `--workers` repassado; Bronze do config intocada), `test_benchmark_main_falha_de_download_retorna_1_sem_gravar`. A medição real (rede) não roda em teste: o número está em `data/benchmarks/bronze_download.json` e `lauda/06_paralelismo.md` |
| **Benchmark fora da suíte padrão** | `test_bronze_benchmark.py`: `test_benchmark_fora_da_suite_padrao`; `test_bronze_edge_cases.py`: `test_benchmark_fora_da_suite_padrao__nenhum_teste_unitario_acessa_a_rede` (confere que a guarda `_bloqueia_rede` está ativa, inclusive para o benchmark com a sessão HTTP real), `test_guarda_de_rede_resiste_a_proxy_em_loopback` (2: proxy falso escutando em `127.0.0.1` via variável de ambiente e via `proxies=`; a requisição é recusada e o proxy não recebe nenhuma conexão), `test_guarda_de_rede_deixa_passar_loopback` (servidor HTTP local responde: a guarda não bloqueia tudo), `test_makefile_test_exclui_integration_e_benchmark` |
| **Notebook da Bronze executa** | `test_notebooks.py`: `test_ingestao_bronze__notebook_da_bronze_executa` (integration: executa uma cópia do notebook com a Bronze real; "0 baixados, 10 pulados, 0 falhos"; saídas com manifesto e prévias), `test_executa_em_ordem_e_salva_com_saidas` |
| **Sem lógica duplicada no notebook** | `test_notebooks.py`: `test_ingestao_bronze__sem_logica_duplicada_no_notebook`, `test_notebook_da_bronze_explica_fontes_e_hipoteses` |
| **Notebook com erro interrompe a execução** | `test_notebooks.py`: `test_notebook_com_erro_interrompe_a_execucao` (subprocesso: código ≠ 0, nomeia o notebook, não executa os seguintes, não regrava o que falhou), `test_notebook_inexistente_e_nomeado`, `test_makefile_tem_alvo_notebooks`; `test_bronze_edge_cases.py`: `test_notebook_ilegivel_e_nomeado`, `test_notebooks_main_com_config_invalida_retorna_1` (2: inexistente e inválida → código 1, erro logado, nenhum notebook executado), `test_notebooks_main_com_celula_com_erro_retorna_1_e_nomeia` (no próprio processo, para a cobertura), `test_notebooks_main_sem_notebooks_configurados_retorna_0_com_aviso` |

Delta de `execucao-pipeline` desta change (Requirement "Dados gerados em data/ com a Bronze versionada", decisão do
usuário de versionar `data/bronze/`):

| Cenário | Testes (`tests/test_project_files.py`) |
|---|---|
| **data/ ignorado** (`data/*`, `!data/bronze/`, `data/bronze/**/*.part`) | `test_execucao_pipeline__data_ignorado__entradas` (as 3 entradas, nessa ordem; a entrada antiga `data/` não pode voltar, porque com ela o git não reinclui nada abaixo de `data/`) |
| **Bronze versionada sem arquivos temporários** | `git check-ignore --no-index` com caminhos tirados do `config.yaml`: `test_execucao_pipeline__bronze_versionada_sem_arquivos_temporarios__banco_logs_benchmarks_ignorados` (banco, `.wal`, log, JSON do benchmark e um arquivo novo qualquer em `data/`), `..._manifesto_e_brutos_nao_ignorados` (manifesto + os 10 arquivos do plano real), `..._part_ignorado` (`.part` em qualquer profundidade; `part.json` não), `..._arquivos_reais_rastreados` (todo arquivo de `data/bronze/` em disco está no índice do git e nenhum `.part` está; pulado se a Bronze estiver vazia ou sem git) |

Pacote `src.bronze`: `test_bronze_collect.py::test_submodulo_collect_nao_e_sombreado_pela_funcao` (`import
src.bronze.collect` devolve o submódulo, ressalva da auditoria). O apoio `_patch_layer` passou a trocar
`src.bronze.collect.collect` (o atributo do submódulo que `run` usa), não mais `src.bronze.collect` do pacote.

Validações da Bronze real (`tests/test_bronze_real.py`, integration, só leitura), além das citadas na tabela:
`test_bronze_real__localidades_144_municipios` (144 códigos únicos `15xxxxx`); `test_bronze_real__censo_144_municipios_por_categoria`
(6803: 2.592 linhas = 144 × 18 categorias; 6805: 1.440 = 144 × 10; ano 2022; mesmos 144 códigos da API de Localidades;
sem par município×categoria repetido); `test_bronze_real__censo_categorias_usadas_na_pergunta` (72129, 72144; 46292, 72113,
92858, 72114, 72115, 92861 presentes); `test_bronze_real__obitos_por_ano_144_x_4_idades` (2654, por ano: 576 = 144 × 4
idades 5922/5923/5931/5935, ano certo no arquivo); `test_bronze_real__nascidos_por_ano_144` (2612, por ano: 144);
`test_bronze_real__simbolos_do_sidra_preservados_como_texto` (`V` continua texto: dígitos ou `-`, `..`, `...`, `X`).

Ajustes em testes existentes: `tests/bronze_support.py::zip_bytes` passou a usar data fixa nos membros do zip — com a data
atual, duas chamadas em segundos diferentes geravam bytes diferentes e `test_ingestao_bronze__paralelo_igual_ao_sequencial`
(e o teste de latências) falhavam de forma intermitente ao comparar sha256 entre execuções (reproduzido 1 vez em 8). O teste
estático de `test_benchmark_fora_da_suite_padrao` passou a aceitar chamadas marcadas com `# guarda-de-rede` (só as que
terminam antes de qualquer requisição ou que rodam com a rede bloqueada).

#### Resultado (2026-12-01, Python 3.12.16, pytest 9.2.0; rodada final, após o commit `e2cd954` do coder)

| Comando | Resultado |
|---|---|
| `make test` | **340 passed, 2 skipped, 20 deselected** (código 0). Pulados: `test_arquivo_ilegivel_em_disco_e_rebaixado` e `test_arquivo_sem_permissao_de_leitura_vira_config_error` (root lê arquivo sem permissão; o ramo é coberto por `test_erro_de_leitura_ao_conferir_sha256_rebaixa_o_arquivo`) |
| `make test-all` | **360 passed, 2 skipped** (código 0), inclusive os 20 de integração: 17 de `test_bronze_real.py`, `..._zip_coletado`, `..._notebook_da_bronze_executa` e `test_execucao_pipeline__instalacao_do_zero`; sha256 dos 11 arquivos de `data/bronze/` iguais antes e depois |
| `.venv/bin/python -m pytest -m "not integration" --cov=src --cov-report=term-missing` | cobertura de `src/` **99 %** (1.077 instruções, 10 não cobertas); `collect.py`, `plan.py`, `preview.py`, `bronze/__init__.py` 100 %; `benchmark.py` 99 % e `notebooks.py` 99 % (só o `sys.exit(main())` do `__main__`); `manifest.py` 99 %; `http.py` 99 %; `checks.py` 97 %; `files.py` 96 % |

Histórico: na primeira rodada, `make test` tinha 2 falhas reais (`.part` residual não removido quando o arquivo é
pulado ou falha), corrigidas pelo coder com `remove_stale_parts` no início de `collect` e o cenário novo "Resíduo de
execução interrompida". Na rodada de ajustes, 3 falhas eram dos próprios testes: a guarda de rede vazava por um proxy em
loopback (corrigida com as camadas 1 e 2 acima) e os dois testes do `.gitignore` exigiam a regra antiga (`data/`
inteiro ignorado). A correção do submódulo sombreado quebrou `_patch_layer` (2 testes de `run` passaram a usar a sessão
real e a sair pelo proxy); ajustado para trocar a função no submódulo.

Mutação (cópia do projeto no scratchpad; `src/` intocado): **38 de 38** na rodada anterior (lista abaixo) e, nesta
rodada, **12 de 12** mutações dirigidas às pendências da auditoria: entrada fora do plano mantida sem conferir o arquivo
(a); pulo sem conferir o formato (b) e sem conferir a URL; chave repetida valendo a última e valendo a primeira (c);
`remove_stale_parts` não chamado; `benchmark.main` sem checar `--workers`, com config inválida retornando 0, com falha
retornando 0 e com falha gravando o resultado; `load_result` sempre `None`; `notebooks.main` com config inválida
retornando 0. No `.gitignore` (repositório git de rascunho com cópia do projeto), **4 de 4**: voltar a `data/`, tirar
`!data/bronze/`, tirar a linha do `.part`, ignorar `data/bronze/**/*.json`. Na guarda de rede, remover as camadas 1 e 2
reprova `test_guarda_de_rede_resiste_a_proxy_em_loopback` (2) e `..._nenhum_teste_unitario_acessa_a_rede`.

Mutações da rodada anterior (38): relatório na ordem de conclusão das threads; manifesto sem ordenação; `--refresh`
ignorado; pular sem conferir sha256 ou sem exigir arquivo em disco/mesma URL; falha que não preserva a entrada antiga,
ou que a preserva sem conferir o arquivo; exceção de uma tarefa não isolada; `max_workers` ignorado; contagens do resumo
trocadas; tamanho errado no manifesto; erro de disco derrubando a coleta; 429 não repetido; `Retry-After` sem teto;
backoff linear; 4xx repetido; uma tentativa a mais ou a menos; checagem reprovada não repetida; `ChunkedEncodingError`
permanente; `User-Agent` ausente; `.part` não removido em erro; escrita direta no destino; SIDRA só com cabeçalho
aceito; cabeçalho sem `V` aceito; BOM rejeitado; sem normalização NFC; sem redecodificar nomes CP437→UTF-8; membro do
zip não conferido; erro sem fonte/arquivo; manifesto ilegível derrubando a coleta; booleano aceito como `size_bytes`;
plano não ordenado; ano fora do nome do arquivo; benchmark fora de diretório temporário novo ou com uma repetição a
menos; volume do SIDRA contando o cabeçalho; notebook com erro que não interrompe. Na Bronze real (cópia), um byte
alterado em `rc_obitos_2022.json` reprova 3 testes de integração e uma linha removida de `censo2022_agua.json` (com o
manifesto ajustado) reprova a contagem 144 × 18.
