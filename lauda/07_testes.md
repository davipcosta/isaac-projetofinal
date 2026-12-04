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
| `make run` e depois `.venv/bin/python -m pytest tests/integration -rs` | testes de ponta a ponta da change `testes-e-auditoria-final` (conservação, integridade, idempotência, referência, clone novo); com o banco gerado, nenhum é pulado |
| `.venv/bin/python -m pytest --cov=src --cov-report=term-missing` | todos os testes com relatório de cobertura de `src/` |
| `make reproduce` | não é teste: reconstrói Silver e Gold do zero e compara a impressão digital com `lauda/reproducao.json` (código 0 só se idêntica) |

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
| **Execução completa** — bronze, silver, gold nessa ordem; código 0 | `test_pipeline.py`: `test_execucao_completa`, `test_execucao_completa_com_camadas_reais`, `test_cli_execucao_completa`, `test_execucao_pipeline__execucao_completa__subprocesso_ordem_no_log` |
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
| **Conjunto completo de fontes** (11 arquivos desde a change `dashboard-streamlit`; eram 10) | `test_bronze_config.py`: `test_ingestao_bronze__conjunto_completo_de_fontes`, `test_config_do_repositorio_declara_as_7_fontes`; `test_bronze_malha.py`: `test_ingestao_bronze__conjunto_completo_de_fontes__11_arquivos_com_a_malha`; `test_bronze_real.py`: `test_bronze_real__exatamente_os_11_arquivos_do_plano` (integration) |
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
| **Segunda execução** | `test_bronze_collect.py`: `test_ingestao_bronze__segunda_execucao`, `test_run_da_camada_com_refresh`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__segunda_execucao__manifesto_byte_a_byte_e_sem_duplicar`; `test_bronze_real.py`: `test_ingestao_bronze__segunda_execucao__bronze_real_em_copia` (integration: 11 pulados, 0 requisições; eram 10 antes da change `dashboard-streamlit`) |
| **Arquivo corrompido localmente** | `test_bronze_collect.py`: `test_ingestao_bronze__arquivo_corrompido_localmente`; `test_bronze_edge_cases.py`: `..._arquivo_corrompido_localmente__truncado_para_zero_bytes`, `test_arquivo_ilegivel_em_disco_e_rebaixado` (pulado como root), `test_erro_de_leitura_ao_conferir_sha256_rebaixa_o_arquivo` (mesmo caso via `OSError` simulado; roda também como root) |
| **Recoleta forçada** | `test_bronze_collect.py`: `test_ingestao_bronze__recoleta_forcada`, `test_run_da_camada_com_refresh`; `test_bronze_edge_cases.py`: `test_ingestao_bronze__recoleta_forcada__bytes_novos_substituem` |
| **Benchmark de coleta** | `test_bronze_benchmark.py`: `test_benchmark_offline_estrutura_e_bronze_intocada`, `test_benchmark_grava_resultado_em_paths_benchmarks`, `test_benchmark_falha_se_algum_download_falhar`, `test_resumo_calcula_speedup_e_amdahl_com_tempos_controlados`; `test_bronze_edge_cases.py`: `test_benchmark_com_config_real_nao_toca_a_bronze_do_pipeline` (`config.yaml` real + servidor simulado: `data/bronze/` sem nenhuma alteração de mtime/tamanho; diretório temporário novo por execução e apagado), `test_benchmark_main_rejeita_config_invalida_e_workers_invalidos` (4: config inexistente, config inválida, `--workers 0`, `--workers -2` → código 1, motivo no log, `run_benchmark` não chamado, nada gravado), `test_benchmark_main_grava_resultado_e_load_result_le` (código 0; `load_result` devolve exatamente o JSON gravado; `--workers` repassado; Bronze do config intocada), `test_benchmark_main_falha_de_download_retorna_1_sem_gravar`. A medição real (rede) não roda em teste: o número está em `data/benchmarks/bronze_download.json` e `lauda/06_paralelismo.md` |
| **Benchmark fora da suíte padrão** | `test_bronze_benchmark.py`: `test_benchmark_fora_da_suite_padrao`; `test_bronze_edge_cases.py`: `test_benchmark_fora_da_suite_padrao__nenhum_teste_unitario_acessa_a_rede` (confere que a guarda `_bloqueia_rede` está ativa, inclusive para o benchmark com a sessão HTTP real), `test_guarda_de_rede_resiste_a_proxy_em_loopback` (2: proxy falso escutando em `127.0.0.1` via variável de ambiente e via `proxies=`; a requisição é recusada e o proxy não recebe nenhuma conexão), `test_guarda_de_rede_deixa_passar_loopback` (servidor HTTP local responde: a guarda não bloqueia tudo), `test_makefile_test_exclui_integration_e_benchmark` |
| **Notebook da Bronze executa** | `test_notebooks.py`: `test_ingestao_bronze__notebook_da_bronze_executa` (integration: executa uma cópia do notebook com a Bronze real; "0 baixados, 11 pulados, 0 falhos" desde a change `dashboard-streamlit`; saídas com manifesto e prévias), `test_executa_em_ordem_e_salva_com_saidas` |
| **Sem lógica duplicada no notebook** | `test_notebooks.py`: `test_ingestao_bronze__sem_logica_duplicada_no_notebook`, `test_notebook_da_bronze_explica_fontes_e_hipoteses` |
| **Notebook com erro interrompe a execução** | `test_notebooks.py`: `test_notebook_com_erro_interrompe_a_execucao` (subprocesso: código ≠ 0, nomeia o notebook, não executa os seguintes, não regrava o que falhou), `test_notebook_inexistente_e_nomeado`, `test_makefile_tem_alvo_notebooks`; `test_bronze_edge_cases.py`: `test_notebook_ilegivel_e_nomeado`, `test_notebooks_main_com_config_invalida_retorna_1` (2: inexistente e inválida → código 1, erro logado, nenhum notebook executado), `test_notebooks_main_com_celula_com_erro_retorna_1_e_nomeia` (no próprio processo, para a cobertura), `test_notebooks_main_sem_notebooks_configurados_retorna_0_com_aviso` |

Delta de `execucao-pipeline` desta change (Requirement "Dados gerados em data/ com a Bronze versionada", decisão do
usuário de versionar `data/bronze/`):

| Cenário | Testes (`tests/test_project_files.py`) |
|---|---|
| **data/ ignorado** (`data/*`, `!data/bronze/`, `data/bronze/**/*.part`) | `test_execucao_pipeline__data_ignorado__entradas` (as 3 entradas, nessa ordem; a entrada antiga `data/` não pode voltar, porque com ela o git não reinclui nada abaixo de `data/`) |
| **Bronze versionada sem arquivos temporários** | `git check-ignore --no-index` com caminhos tirados do `config.yaml`: `test_execucao_pipeline__bronze_versionada_sem_arquivos_temporarios__banco_logs_benchmarks_ignorados` (banco, `.wal`, log, JSON do benchmark e um arquivo novo qualquer em `data/`), `..._manifesto_e_brutos_nao_ignorados` (manifesto + os 11 arquivos do plano real), `..._part_ignorado` (`.part` em qualquer profundidade; `part.json` não), `..._arquivos_reais_rastreados` (todo arquivo de `data/bronze/` em disco está no índice do git e nenhum `.part` está; pulado se a Bronze estiver vazia ou sem git) |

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

### `limpeza-silver` (capability `modelo-silver`)

Arquivos (escritos pelo tester): `tests/test_silver_leitores.py` (código do município, leitor do SIDRA, API de
Localidades, planilha e zip do SINISA), `tests/test_silver_transform.py` (transformações puras),
`tests/test_silver_schema.py` (DDL aplicado num DuckDB em memória: catálogo, tipos, restrições em ação, dicionário da
`lauda/04` × banco), `tests/test_silver_run.py` (camada de ponta a ponta sobre a Bronze sintética de
`tests/silver_support.py`, do coder: 3 municípios, Ariquemes/RO fora do recorte, Breu Branco com 2 prestadores, Marabá
sem prestador) e `tests/test_silver_real.py` (Bronze real, **integration**). Os arquivos sintéticos (SIDRA com BOM/CRLF,
planilhas `.xlsx` com openpyxl, zips) são gerados em `tmp_path` pelos próprios testes, a partir de dados pequenos e
offline. Em todos os testes, banco, relatório e logs ficam em `tmp_path`. Nos de integração, o `config.yaml` temporário
aponta a Bronze para `data/bronze/` (caminho absoluto, só leitura) e o resto para `tmp_path`.

**Oráculo independente.** Os códigos do SIDRA (72129/72144/folhas de água; 46292/46290/folhas e precários de esgoto;
5922/5923/5931/5935) são constantes dos testes, não lidos do `config.yaml`. Na Bronze real, os JSON são relidos com
`json` puro (só dígitos ou `-`; qualquer outro valor reprova o oráculo) e a planilha do SINISA com `pandas.read_excel`
(header=7) direto do zip, sem passar pelos leitores de `src/silver`.

| Requisito / cenário da spec | Testes |
|---|---|
| **Duas execuções seguidas** | `test_silver_run.py`: `test_limpeza_silver__duas_execucoes_seguidas` (conteúdo ordenado das 13 tabelas igual — 12 antes da change `dashboard-streamlit` —, sem linha duplicada, relatório igual exceto data e duração), `test_duas_execucoes_ids_substitutos_estaveis`, `test_pks_sem_duplicatas_no_banco`; `test_silver_real.py`: `test_limpeza_silver__duas_execucoes_seguidas__bronze_real` (sha256 dos arquivos de `data/bronze/` iguais antes e depois), `test_bronze_do_repositorio_sem_alteracoes_no_git` (`git status --porcelain -- data/bronze` vazio) |
| **Bronze ausente** | `test_silver_run.py`: `test_limpeza_silver__bronze_ausente` (3: arquivo ausente, sha256 divergente, sem entrada no manifesto; erro nomeia o arquivo; esquema e relatório anteriores intactos), `test_bronze_ausente_na_primeira_execucao_nao_cria_o_banco`, `test_bronze_ausente_lista_todos_os_arquivos_com_problema`, `test_erro_de_leitura_ao_conferir_sha256_nomeia_o_arquivo` |
| **Catálogo de restrições** | `test_silver_schema.py`: `test_limpeza_silver__catalogo_de_restricoes__13_tabelas_com_pk`, `..._13_fks`, `..._indice_explicito_em_toda_fk` (13 índices, um por coluna de FK; eram 12 tabelas/FKs/índices antes da change `dashboard-streamlit`), `test_chave_natural_do_prestador_e_indice_unico_com_coalesce`, `test_unique_nas_descricoes_e_no_componente`, `test_ordem_de_carga_respeita_dependencias` |
| **FK órfã rejeitada** | `test_silver_schema.py`: `test_limpeza_silver__fk_orfa_rejeitada` (`1599999` rejeitado; aceito depois de existir em `municipio`, prova de que foi a FK), `test_fk_orfa_rejeitada_em_todas_as_tabelas_de_fato` (8); `test_silver_run.py`: `test_nenhuma_fk_orfa_nos_dados` |
| **PK duplicada rejeitada** | `test_silver_schema.py`: `test_limpeza_silver__pk_duplicada_rejeitada` |
| Tipos (VARCHAR(7) + CHECK, DECIMAL, INTEGER, SMALLINT, BOOLEAN; nulos só onde o design permite) | `test_silver_schema.py`: `test_tipos_e_nulidade_das_colunas` (40 colunas), `test_schema_sql_usa_varchar_7_para_todo_codigo_de_municipio`, `test_check_not_null_e_unique_rejeitam` (23: outra UF, 6/8 dígitos, letras, espaço, anos fora, contagens negativas, componente inválido, idade mín > máx, percentual > 100 ou < 0, ano de referência ≠ 2023, NOT NULL, UNIQUE), `test_percentual_decimal_exato_e_nulo_permitido`, `test_dicionario_de_dados_da_lauda_bate_com_o_banco` (task 4.1) |
| **Código numérico sem zero à esquerda ou como inteiro** | `test_silver_leitores.py`: `test_limpeza_silver__codigo_numerico_sem_zero_a_esquerda_ou_como_inteiro` (6: int, float, texto, espaços, `"1500107.0"`, `"1500107.00"`), `..._sinisa` (5, pela planilha), `test_codigo_invalido_e_rejeitado_sem_correcao` (15: 6 e 8 dígitos sem `zfill`, float não integral, NaN, inf, negativo, bool, `None`, vazio, letra O, vírgula, notação científica, `cod_IBGE`), `test_localidades_codigo_como_inteiro_texto_ou_float`, `test_leitor_sidra_codigo_7_digitos_como_numero_json` |
| **Linhas técnicas abaixo do cabeçalho do SINISA** | `test_silver_leitores.py`: `test_limpeza_silver__linhas_tecnicas_abaixo_do_cabecalho_do_sinisa` (linha vazia + unidades + `cod_IBGE`), `test_linhas_tecnicas_variante_real_unidades_e_rotulos` (layout real, decisão 19; número da linha conferido), `test_linha_tecnica_com_uf_pa_quebraria_a_conversao` (prova de que é o filtro de UF que protege a conversão) |
| **Município fora do PA no SINISA** | `test_silver_leitores.py`: `test_limpeza_silver__municipio_fora_do_pa_no_sinisa` (RO, AM, AP, DF fora; `" PA "` dentro), `test_municipio_fora_do_pa_com_codigo_invalido_nao_quebra_a_leitura`; `test_silver_run.py`: `test_sinisa_no_banco_prestadores_vinculos_e_indicador` (Ariquemes não entra) |
| **Município desconhecido** | `test_silver_transform.py`: `test_limpeza_silver__municipio_desconhecido__censo` (2), `..._nascidos`, `..._sinisa`, `test_obitos_rotulo_divergente_e_municipio_desconhecido`; `test_silver_run.py`: `test_limpeza_silver__municipio_desconhecido__ponta_a_ponta` (erro lista `['1500000', '1599999']`; esquema intacto); `test_silver_leitores.py`: `test_localidades_invalidas` (código de outra UF ou repetido na própria API) |
| **Traço vira zero** | `test_silver_leitores.py`: `test_limpeza_silver__traco_vira_zero__leitor` (`-` e `" - "`), `test_leitor_sidra_sem_categoria_nascidos`; `test_silver_run.py`: `test_limpeza_silver__traco_vira_zero__ponta_a_ponta` (zeros no banco = traços da Bronze, célula a célula); `test_silver_real.py`: `test_tracos_da_bronze_viram_zeros` (414, 15, 533, 0) |
| **Símbolo inesperado** | `test_silver_leitores.py`: `test_limpeza_silver__simbolo_inesperado` (10: `X`, `...`, `..`, `1.234`, `1,5`, `-5`, vazio, `x`, `null`, número JSON; mensagem com tabela, município, categoria, ano e símbolo), `test_simbolos_inesperados_sao_todos_listados_e_truncados_em_20`, `test_fixture_real_com_bom_acentos_crlf_e_simbolos_falha_nomeando_os_simbolos`; `test_silver_run.py`: `test_limpeza_silver__simbolo_inesperado__ponta_a_ponta` (3; nenhum banco criado) |
| **Subtotal não é gravado** | `test_silver_transform.py`: `test_limpeza_silver__subtotal_nao_e_gravado`, `test_subtotais_de_agua_nao_sao_gravados`, `test_config_do_censo_bate_com_o_oraculo`; `test_silver_run.py`: `test_limpeza_silver__subtotal_nao_e_gravado__no_banco` |
| **Soma das folhas confere com o total** | `test_silver_run.py`: `test_limpeza_silver__soma_das_folhas_confere_com_o_total` (2, total lido do JSON), `test_limpeza_silver__validacao_bloqueante_falha[agua/esgoto]`; `test_silver_real.py`: `..._bronze_real` (2: folha a folha = Bronze; soma por município = Total; PA = 2.444.319 em água e esgoto) |
| **Rede geral como forma principal** / **Esgotamento precário** | `test_silver_transform.py`: `test_limpeza_silver__rede_geral_principal__categorias_do_config`, `test_limpeza_silver__esgotamento_precario__categorias_do_config`; `test_silver_run.py`: `test_limpeza_silver__rede_geral_principal`, `test_limpeza_silver__esgotamento_precario`; `test_silver_real.py`: `test_marcacoes_de_h1_e_h2_somam_o_registrado` (1.195.348 e 1.292.566) |
| **Componentes somam o total infantil** | `test_silver_transform.py`: `test_obitos_tables_separa_faixas_do_total_menos_de_1_ano`, `test_obitos_ano_da_linha_diferente_do_arquivo`; `test_silver_run.py`: `test_limpeza_silver__componentes_somam_o_total_infantil`, `test_limpeza_silver__validacao_bloqueante_falha[obitos]`; `test_silver_real.py`: `..._bronze_real` (432 pares), `test_obitos_municipio_a_municipio_iguais_a_bronze`, `test_totais_do_trienio_conservados` |
| **Cobertura completa** | `test_silver_real.py`: `test_limpeza_silver__cobertura_completa` (1.296 / 432 e as 12 contagens), `test_municipios_iguais_aos_da_api_de_localidades`, `test_nascidos_iguais_a_bronze`; `test_silver_run.py`: `test_limpeza_silver__cobertura_completa__sintetica`, `test_cobertura_incompleta_interrompe` (4) |
| **Município com dois prestadores** | `test_silver_transform.py`: `test_limpeza_silver__municipio_com_dois_prestadores`; `test_silver_run.py`: `test_sinisa_no_banco_prestadores_vinculos_e_indicador`; `test_silver_real.py`: `..._bronze_real` (Breu Branco: PMBB + COSANPA) |
| **Partes desalinhadas** | `test_silver_transform.py`: `test_limpeza_silver__partes_desalinhadas` (4, inclusive sigla com mais partes), `test_parte_vazia_ou_celula_vazia_interrompe` (4), `test_sigla_ausente_vira_nula_e_sigla_parcial_alinha`, `test_prestador_repetido_no_mesmo_municipio_interrompe`; `test_silver_leitores.py`: `test_sinisa_sigla_vazia_num_municipio_e_preenchida_noutro_vira_nula_na_transformacao`, `test_sinisa_natureza_vazia_num_municipio_falha_com_erro_que_nomeia_o_municipio` |
| **Prestador regional atende vários municípios** | `test_silver_transform.py`: `test_limpeza_silver__prestador_regional_atende_varios_municipios`, `test_regional_com_natureza_ou_sigla_conflitante_interrompe` (2); `test_silver_real.py`: `..._bronze_real` (COSANPA uma vez, sede nula, 52 municípios = oráculo; 47 locais + 9 regionais); `test_silver_run.py`: `test_duas_execucoes_ids_substitutos_estaveis` |
| **Autarquias homônimas são prestadores distintos** | `test_silver_transform.py`: `test_limpeza_silver__autarquias_homonimas_sao_prestadores_distintos`; `test_silver_schema.py`: `test_autarquias_homonimas_aceitas_no_banco_mas_nao_na_mesma_sede`; `test_silver_real.py`: `..._bronze_real` (as 6 do design) |
| **Prestador regional repetido rejeitado** | `test_silver_schema.py`: `test_limpeza_silver__prestador_regional_repetido_rejeitado` |
| **Sede coerente com a natureza** | `test_silver_transform.py`: `test_limpeza_silver__sede_coerente_com_a_natureza__transformacao`; `test_silver_run.py`: `test_limpeza_silver__sede_coerente_com_a_natureza__violacao_interrompe` (local sem sede → bloqueante, esquema intacto), `test_sede_preenchida_em_regional_tambem_viola`; `test_silver_real.py`: `test_sede_coerente_com_natureza__bronze_real` |
| **Normalização do nome** | `test_silver_transform.py`: `test_limpeza_silver__normalizacao_do_nome` (espaços extras e NFD no nome e na natureza → 1 prestador), `test_caixa_diferente_nao_e_unificada`; `test_silver_leitores.py`: `test_normalize_text_nfc_espacos_e_caixa_preservada`, `test_sinisa_textos_normalizados_e_sigla_vazia_vira_none`, `test_sinisa_cabecalho_com_nome_em_nfd_e_espacos_e_reconhecido` |
| **Indicador não calculado** | `test_silver_transform.py`: `test_limpeza_silver__indicador_nao_calculado` (3 textos); `test_silver_run.py`: `test_sinisa_no_banco_prestadores_vinculos_e_indicador`; `test_silver_real.py`: `..._bronze_real` (Ipixuna do Pará, Juruti, Sapucaia, Ulianópolis) |
| **Indicador numérico** | `test_silver_transform.py`: `test_limpeza_silver__indicador_numerico` (5), `test_indicador_invalido_interrompe` (9: > 100, < 0, 3 casas, vazio, bool, NaN, vírgula, "não calc." minúsculo, texto vazio); `test_silver_real.py`: `test_sinisa_indicador_municipio_a_municipio` (116 municípios = oráculo `read_excel`) |
| **Relatório gravado** | `test_silver_run.py`: `test_limpeza_silver__relatorio_gravado` (15 validações com nome, severidade, descrição, status e detalhe; 11 bloqueantes e 4 alertas do design; contagens por tabela), `test_alerta_nao_interrompe`, `test_validacao_*_isolada` (4); `test_silver_real.py`: `test_municipios_sem_sinisa` (28) |
| **Validação bloqueante falha** | `test_silver_run.py`: `test_limpeza_silver__validacao_bloqueante_falha` (3: água, esgoto, óbitos; relatório com `falhou`, erro nomeia a validação, esquema anterior intacto), `test_validacao_bloqueante_falha_na_primeira_execucao_nao_deixa_esquema`, `test_cobertura_incompleta_interrompe` (4), `test_excecao_no_meio_da_carga_desfaz_a_transacao`, `test_violacao_de_restricao_na_carga_desfaz_a_transacao`, `test_violacao_de_restricao_na_carga_e_o_erro_levantado`, `test_juncao_que_perde_vinculos_levanta_silver_load_error`, `test_pipeline_cli_termina_com_erro_e_nomeia_a_validacao` |
| **Notebook da Silver executa** | `test_silver_real.py`: `test_limpeza_silver__notebook_da_silver_executa` (integration: cópia do notebook num diretório de trabalho temporário, sem erro, com contagens e relatório; notebook do repositório e `data/` intocados) |
| **Sem lógica de limpeza duplicada** | `test_silver_run.py`: `test_limpeza_silver__sem_logica_de_limpeza_duplicada` (sem `CREATE TABLE`/`INSERT`/`UPDATE`/`DELETE`/`DROP`/`ALTER`; chama `src.silver.run`; toda conexão `read_only=True`), `test_notebook_da_silver_vem_depois_do_da_bronze`, `test_notebook_da_silver_mostra_der_e_hipoteses` (DER e decisões 15–33 citadas, exceto as de engenharia 30–32) |

Outros testes: configuração da seção `silver` (task 1.1): `test_config_do_repositorio_carrega_a_secao_silver`,
`test_config_silver_invalida_gera_config_error` (12: categoria sem marcação, marcação não booleana, componente inválido,
idade mín > máx, subtotal igual a folha, símbolo com valor negativo ou numérico, `uf_codigo` não texto, `naturezas_locais`
vazia, limiar > 1, fonte de formato errado). Teto do membro do zip (S1, decisão 32): `test_read_member_teto_de_tamanho_descompactado`,
`test_read_member_tamanho_declarado_mentiroso_nao_passa` (cabeçalho do zip declarando menos bytes que o real: erro, nunca
conteúdo truncado), `test_config_do_repositorio_limita_o_membro_do_sinisa`.

Ressalvas da auditoria da `ingestao-bronze` (`tests/test_ressalvas_auditoria_bronze.py`): **R2**, `git check-attr text`
devolve `unset` para o manifesto, os arquivos brutos e um caminho futuro em `data/bronze/**`, e `unspecified` fora da
Bronze; o blob do índice de um JSON com CRLF é byte a byte o arquivo em disco. **R3**, `_first_line` sem sequências ANSI
(com `CellExecutionError` real e 4 variantes); `quiet_jupyter_logs` (nível `WARNING`, filtro instalado uma vez, descarta
só "Could not destroy zmq context" e deixa passar outro `WARNING` e `ERROR`); `execute_all` chama o silenciamento;
`KERNEL_ARGUMENTS` repassado ao `NotebookClient` (cliente falso); `display_path` dentro e fora da raiz (inclusive prefixo
de texto igual, `/projeto2` × `/proj`). Ressalva **R5** da auditoria da `limpeza-silver`: `test_project_files.py`
confere `REPORTS_DIR` × `paths.reports` e que `make clean` apaga `$(REPORTS_DIR)`.

#### Resultado (2026-12-01, Python 3.12.16, pytest 9.2.0, pandas 3.1.2, DuckDB 2.0.1; após o commit `1346500` do coder)

| Comando | Resultado |
|---|---|
| `make test` | **620 passed, 2 skipped, 40 deselected** (código 0). Os 2 pulados são os mesmos da Bronze (root lê arquivo sem permissão) |
| `make test-all` | **660 passed, 2 skipped** (código 0), inclusive os 20 de `test_silver_real.py` e `test_execucao_pipeline__instalacao_do_zero` |
| `.venv/bin/python -m pytest -m "not integration" --cov=src --cov-report=term-missing` | cobertura de `src/` **99 %** (1.997 instruções, 24 não cobertas); `src/silver/` **100 %** em todos os módulos, exceto `readers/sinisa.py` 99 % (linha 71, ver abaixo) |

Contagens Bronze → Silver conferidas contra o oráculo: 144 municípios (= API de Localidades, presentes nas 4 tabelas
de fatos do IBGE); 2.160 + 1.152 linhas do Censo (soma das folhas = Total em todo município; 2.444.319 domicílios nas duas
tabelas); 1.296 óbitos e 432 nascidos, célula a célula iguais à Bronze; triênio 2021–2023: pós-neonatal **1.087** (354 +
362 + 371), neonatal precoce **1.472**, neonatal tardio 457, menos de 1 ano 3.016; nascidos **371.017** (126.664 +
122.205 + 122.148); SINISA: 116 municípios, 117 vínculos, 56 prestadores (47 locais + 9 regionais), 4 naturezas, 28
municípios sem prestador.

Defeitos encontrados pela suíte e corrigidos pelo coder no commit `1346500`: (1) **B1**: com pandas 3, uma célula vazia
do SINISA (sigla ou natureza) ao lado de células preenchidas virava `nan` e derrubava a camada com `AttributeError`
(3 testes acima); (2) a violação de restrição no `INSERT` saía como `TransactionException: Current transaction is aborted`
(o `unregister` no `finally` escondia a `ConstraintException`), detectado por
`test_violacao_de_restricao_na_carga_e_o_erro_levantado`.

Mutação dirigida (cópia do projeto no scratchpad, `src/` intocado; script e log fora do repositório): **60 mutantes,
57 mortos**. Mortos: código completado com zero, float não integral, sem NFC, sem colapsar espaços; símbolo inesperado
virando zero, `X` aceito, cabeçalho lido como dado, linha repetida, valor sem `strip`; outra UF e código repetido na API
de Localidades; outras UFs no SINISA, município repetido, cabeçalho sem normalização, teto do membro ignorado; subtotal
gravado, categoria não prevista, rótulo divergente, município desconhecido, partes desalinhadas, sede em regional, sede
nunca preenchida, chave do prestador só pelo nome, "Não Calc." → 0, status errado, faixa 0–100, mais de 2 casas, ano do
arquivo, `_split` sem tratar `nan` (B1), parte vazia, vínculo repetido; id do prestador em outra ordem, junção com `=`
perdendo regionais, contagem de inserção não conferida, `DECIMAL(5,1)`, óbitos alterados na carga; índice de FK removido,
FK removida, `UNIQUE` comum no lugar do índice com `COALESCE`, CHECK aceitando outra UF, `DOUBLE` no percentual, PK virando
UNIQUE, sem `DROP SCHEMA`; cada validação bloqueante neutralizada (folhas, componentes, sede, cobertura, municípios
esperados, SINISA desconhecido, percentuais) e a soma da água rebaixada a alerta; commit com bloqueante falhando, falha
que não interrompe, relatório não gravado na falha, commit em exceção no meio da carga; sha256 não conferido, arquivo sem
entrada no manifesto, problema único da Bronze ignorado. Três precisaram de teste novo na 2.ª rodada (contagem de
inserção, percentual fora de faixa isolado, commit em exceção com dados diferentes). **Sobreviventes (equivalentes):**
aceitar `bool` no código (o `str(True)` tem 4 caracteres e cai na regra dos 7 dígitos); tirar `dtype=object` do leitor do
SINISA (a correção de B1 em `_split` trata o `nan` do mesmo jeito; defesa em dobro); tirar o `rollback` explícito no erro
(fechar a conexão sem `commit` já desfaz a transação no DuckDB).

Observação de cobertura: `readers/sinisa.py:71` (o membro "passou do teto ao ser descompactado") é inalcançável com o
`zipfile` da biblioteca padrão, que não lê além do tamanho declarado e acusa CRC inválido quando o cabeçalho mente
(`test_read_member_tamanho_declarado_mentiroso_nao_passa` prova o erro, pelo ramo "zip ilegível").

### `agregacao-gold` (capability `camada-gold`)

Arquivos (escritos pelo tester): `tests/gold_support.py` (Silver sintética gravada **direto** no DuckDB com o DDL real
da Silver: cada município descrito por `Mun`, com domicílios por categoria-folha, nascidos e óbitos por ano e
prestadores do SINISA; permite NV = 0, município sem linhas de NV/óbitos, natureza não mapeada, sociedade de economia
mista de outra sigla, empates exatos e quase-empates nas fronteiras dos quartis), `tests/test_gold_schema.py` (DDL da
Gold num DuckDB em memória: catálogo, tipos, PK/FK/UNIQUE/CHECK/NOT NULL em ação, `COMMENT ON COLUMN` × dicionário da
`lauda/04`; utilitários movidos para `src/utils/db.py`), `tests/test_gold_run.py` (camada de ponta a ponta sobre a
Silver sintética; validações isoladas; rollback; config `gold`), `tests/test_gold_notebook.py` (inspeção estática do
`03_gold.ipynb` e do mapa coluna → hipótese da `lauda/08`) e `tests/test_gold_real.py` (Bronze real, **integration**).
Banco, relatórios e logs sempre em `tmp_path`; na integração, a Bronze é `data/bronze/` (caminho absoluto, só leitura).

**Oráculo independente.** Os valores esperados dos testes sintéticos saem de frações exatas (`fractions.Fraction`) e
de arredondamento "meio para longe do zero" (`decimal.ROUND_HALF_UP`), e os quartis de um `NTILE` reescrito em Python
(ordem por valor exato e código). Na Bronze real, os JSON do SIDRA são relidos com `json` puro e a planilha do SINISA
com `openpyxl` direto do zip (`zipfile`), com os códigos do SIDRA como constantes do teste (72129/72144; 46292 e os 5
precários 72113, 92858, 72114, 72115, 92861; 5923/5935); nada passa por `src/silver` ou `src/gold`.

| Requisito / cenário da spec | Testes |
|---|---|
| **Tabelas da Gold** | `test_gold_schema.py`: `test_agregacao_gold__tabelas_da_gold__exatamente_tres_tabelas_e_colunas_do_design` (3 tabelas, nenhuma view, 16 colunas com tipo — 15 antes da coluna `dim_municipio.geometria_geojson` da change `dashboard-streamlit` — `VARCHAR`, `SMALLINT`, `DECIMAL(5,2)`, `INTEGER`, `DECIMAL(7,2)` — e nulidade; ordem das colunas do fato), `..._pk_em_cada_tabela_e_duas_fks` (`duckdb_constraints()`: 3 PKs, 2 FKs com a coluna referenciada, UNIQUE da descrição), `..._indice_explicito_em_cada_fk_do_fato` (`duckdb_indexes()`: exatamente os 2 índices nomeados, não únicos), `test_schema_sql_declara_varchar_7_e_decimais_do_design`, `test_reaplicar_o_ddl_recria_o_esquema_vazio`; integridade: `test_fk_orfa_de_municipio_rejeitada_e_aceita_depois_de_existir`, `test_fk_orfa_de_tipo_prestador_rejeitada`, `test_pk_duplicada_rejeitada` (3 tabelas), `test_descricao_do_grupo_unica`, `test_check_do_codigo_do_municipio` (7: outra UF, 6/8 dígitos, letra O, espaços), `test_check_do_id_do_grupo` (3), `test_check_das_colunas_do_fato` (13: percentuais fora de 0–100, quartis 0/5, contagens e taxas negativas), `test_not_null_do_fato` (9), `test_decimal_guarda_duas_casas_exatas` (inclusive estouro do `DECIMAL(7,2)`) |
| **Reconstrução idempotente** | `test_gold_run.py`: `test_agregacao_gold__reconstrucao_idempotente` (3 tabelas iguais; relatório igual exceto data e duração; Silver intocada); `test_gold_real.py`: `..._bronze_real` (sha256 de `data/bronze/` iguais antes e depois), `test_bronze_do_repositorio_sem_alteracoes_no_git` (`git status --porcelain -- data/bronze` vazio) |
| **Uma linha por município** | `test_gold_run.py`: `test_agregacao_gold__uma_linha_por_municipio` (nomes com acento preservados); `test_gold_real.py`: `..._bronze_real` (144 = API de Localidades, sem repetição) |
| **Percentual de água** / **Percentual de esgoto** | `test_gold_run.py`: `test_agregacao_gold__percentual_de_agua` (700/1.000 → 30.00), `test_agregacao_gold__percentual_de_esgoto` (250 + 50 + 10 → 31.00), `test_esgoto_precario_soma_os_cinco_tipos_e_nenhum_outro`, `test_percentual_de_agua_bordas_e_arredondamento` (6: 0, 100, 0,125 → 0,13, 33,33, 66,67, 0,0001 → 0,00), `test_percentual_de_esgoto_zero_e_cem`, `test_municipio_sem_domicilios_interrompe_nomeando_o_municipio` (2), `test_municipio_ausente_do_censo_interrompe`, `test_percentual_zero_sem_linhas_das_categorias_contadas` (2, `xfail` estrito: defeito latente G1 abaixo); `test_gold_real.py`: `test_percentuais_por_municipio_iguais_ao_oraculo` (144 × 2: \|Gold − oráculo\| ≤ 0,01 e igual ao arredondamento exato) |
| **Quartis balanceados e determinísticos** | `test_gold_run.py`: `test_agregacao_gold__quartis_balanceados_e_deterministicos` (144 municípios sintéticos: 36 por quartil, sem sobreposição, = oráculo, iguais em duas execuções), `test_quartil_usa_o_valor_exato_e_nao_o_arredondado__caso_vigia_cumaru` (2: o par que trocaria de quartil se ordenasse pelo arredondado, na água e no esgoto), `test_empate_exato_desempata_pelo_codigo`, `test_quartis_com_numero_de_municipios_nao_multiplo_de_4`, `test_n_quantis_acima_do_ddl_falha_sem_gravar`; `test_gold_real.py`: `..._bronze_real` (quartis = `NTILE` do oráculo nas 2 exposições), `test_quartis_vigia_e_cumaru_do_norte_pelo_valor_exato` (54,6324% × 54,6332% → Q2 × Q3) |
| **Taxa pós-neonatal** / **Arredondamento de taxa não exata** | `test_gold_run.py`: `test_agregacao_gold__taxa_pos_neonatal` (6/2.400 → 2.50), `test_agregacao_gold__arredondamento_de_taxa_nao_exata` (1/3 → 333.33; 2/3 → 666.67), `test_taxa_com_meio_exato_arredonda_para_longe_do_zero` (0,125 → 0,13; 0,375 → 0,38), `test_taxa_que_estoura_decimal_7_2_interrompe_sem_gravar`; `test_gold_real.py`: `test_contagens_e_taxas_por_municipio_iguais_ao_oraculo` |
| **Sem nascidos vivos** | `test_gold_run.py`: `test_agregacao_gold__sem_nascidos_vivos` (NV = 0 nos 3 anos e município sem nenhuma linha de NV: taxas NULL, contagens mantidas, relatório `ok`), `test_municipio_sem_linhas_de_obito_tem_contagens_zero` |
| **Conservação de totais** | `test_gold_run.py`: `test_agregacao_gold__conservacao_de_totais` (por município e no total; neonatal tardio fora; anos somados no relatório), `test_pipeline_de_ponta_a_ponta_com_a_bronze_sintetica`; `test_gold_real.py`: `test_agregacao_gold__conservacao_de_totais__bronze_real` (Gold = Silver = oráculo: 1.087 / 1.472 / 371.017) |
| **Município sem SINISA** / **Município com dois prestadores** | `test_gold_run.py`: `test_agregacao_gold__municipio_sem_sinisa`, `test_agregacao_gold__municipio_com_dois_prestadores` (2 e 3 prestadores), `test_dois_prestadores_da_mesma_natureza_sao_mais_de_um` (conta prestadores, não naturezas), `test_dois_prestadores_com_natureza_nao_mapeada_nao_interrompe`, `test_grupos_de_cada_regra` (Município e Autarquia → serviço municipal), `test_dimensao_de_grupos_com_ids_fixos` |
| **Sociedade de economia mista que não é a COSANPA** | `test_gold_run.py`: `test_agregacao_gold__sociedade_de_economia_mista_que_nao_e_a_cosanpa` (erro nomeia prestador e sigla; relatório `falhou`; esquema anterior intacto), `test_sociedade_de_economia_mista_com_sigla_ausente_ou_diferente_falha` (4: sigla nula, minúscula, com espaço, capitalizada), `test_sociedade_de_economia_mista_sem_municipio_tambem_e_conferida` |
| **Contagem por grupo** | `test_gold_real.py`: `test_agregacao_gold__contagem_por_grupo` (COSANPA 51, municipal 46, privada 18, mais de um 1, sem informação 28; soma 144; = oráculo `openpyxl`), `test_grupos_de_prestador_iguais_ao_oraculo` (grupo de cada município; única sociedade de economia mista = COSANPA); `test_gold_run.py`: `test_agregacao_gold__contagem_por_grupo__sintetica`, `test_grupo_vazio_aparece_com_zero_no_relatorio` |
| **Natureza jurídica não mapeada** | `test_gold_run.py`: `test_agregacao_gold__natureza_juridica_nao_mapeada` (1.ª execução: `GoldDataError` com código, nome e natureza; nenhum esquema nem relatório), `..._erro_nomeia_municipio_e_natureza` (esquema e relatório anteriores intactos), `test_natureza_com_caixa_diferente_nao_e_mapeada` |
| **Colunas rastreáveis** | `test_gold_notebook.py`: `test_agregacao_gold__colunas_rastreaveis__toda_coluna_no_mapa` (mapa da `lauda/08` = catálogo, sem repetição), `..._figura_citada_existe_e_usa_a_coluna` (15: cada Figura/Tabela citada existe no notebook e o código que a produz — fecho das células que definem os nomes usados, sem a carga do fato — usa a coluna; chaves de junção conferidas no `USING`), `test_tabelas_da_lauda_08_sao_as_do_catalogo` |
| **Dicionário com fonte única** | `test_gold_schema.py`: `test_agregacao_gold__dicionario_com_fonte_unica` (15 comentários não vazios = descrição da `lauda/04`), `test_dicionario_da_lauda_tem_os_tipos_do_ddl`, `test_tabelas_tem_comentario` |
| **Relatório da Gold** | `test_gold_run.py`: `test_agregacao_gold__relatorio_da_gold` (8 validações na ordem, todas bloqueantes com status e detalhe numérico; contagens; parâmetros; resumo do PA = oráculo), `test_relatorio_e_log_ficam_nos_caminhos_da_config`; `test_gold_real.py`: `..._bronze_real` |
| Validações bloqueantes e rollback (requisito "Validações e relatório") | `test_gold_run.py`: `test_validacao_que_falha_desfaz_tudo_e_mantem_o_esquema_anterior`, `test_municipios_esperados_diferente_falha_e_nomeia_as_validacoes`, `test_excecao_no_meio_da_carga_desfaz_a_transacao`, `test_gold_sem_banco_falha_com_mensagem_clara`, `test_silver_incompleta_falha_nomeando_a_tabela` (4), `test_componente_ausente_na_silver_interrompe` (2), `test_contagem_de_insercao_divergente_levanta_gold_load_error`, `test_validacoes_passam_sem_alteracao`, `test_validacao_isolada_reprova_o_defeito` (7: óbito a mais com taxa recalculada, troca de óbitos entre municípios com total igual, nascidos alterados, taxa ± 0,01, taxa NULL com nascidos, quartis trocados mas balanceados, quartil desbalanceado), `test_validacao_isolada_sem_restricoes_do_banco` (9, numa cópia do fato sem PK/FK/CHECK: percentual > 100, < 0 e NULL, quartil 5 e 0 com tamanhos ainda aceitos, FK órfã de grupo e de município, linha repetida, município ausente), `test_quantis_aceitam_tamanhos_que_diferem_em_um_e_reprovam_diferenca_de_dois` |
| **Execução sem erro** | `test_gold_real.py`: `test_agregacao_gold__execucao_sem_erro__copia_do_notebook` (cópia executada no diretório temporário da Gold real; sem erro, ≥ 5 figuras, relatório `ok`; notebook do repositório e banco inalterados); `test_gold_notebook.py`: `..._notebook_versionado_salvo_com_saidas` (contagem de execução 1..n, sem erro nem stderr, ≥ 5 PNG e ≥ 5 tabelas), `test_notebook_da_gold_esta_nos_notebooks_de_camada_depois_da_silver` |
| **Somente Gold** | `test_gold_notebook.py`: `test_agregacao_gold__somente_gold__so_consulta_tabelas_gold` (todo `FROM`/`JOIN` é `gold.*`, CTE ou catálogo `duckdb_*`; nenhuma menção a `silver`), `..._sem_rede_e_somente_leitura` (sem `requests`/`urllib`/`socket`/URL; sem DDL/DML; sem chamar o pipeline; `read_only=True`), `test_notebook_nao_executa_teste_estatistico_nem_modelo` (sem `scipy`/`statsmodels`/`spearmanr`/`kruskal`/`.corr(`…), `test_notebook_apresenta_o_que_a_spec_exige` (catálogo, dicionário, mapa, Figuras 1–5 por hipótese, contraste neonatal precoce, n por grupo, "Análise seguinte" de H1/H2 e H3, limitações) |

Números da documentação × banco (`test_gold_real.py`, recalculados da Gold construída da Bronze real):
`test_numeros_do_panorama_da_lauda_08_batem_com_o_banco`, `test_tabelas_por_quartil_da_lauda_08_batem_com_o_banco` (2:
faixas, NV, taxas e Q4 − Q1 de H1 e H2), `test_belem_e_cruzamento_de_quartis_da_lauda_08`, `test_tabela_h3_da_lauda_08_bate_com_o_banco`,
`test_tabela_1_e_breu_branco_da_lauda_08` e `test_numeros_das_decisoes_34_a_45_batem_com_o_banco` (menor e maior total de
domicílios, 0 divergência água × esgoto, faixas dos quartis, médias simples × agregadas, Breu Branco, 28 sem SINISA,
33 + 13 municípios, 8 empresas privadas, gradiente com e sem Belém). Configuração da seção `gold` (task 1.1):
`test_config_do_repositorio_carrega_a_secao_gold`, `test_grupos_sao_ordenados_por_id`,
`test_config_gold_invalida_gera_config_error` (32: grupo sem id, id duplicado/zero/booleano/texto, descrição
duplicada/vazia, natureza em dois grupos ou repetida, regra desconhecida, `naturezas` ausente/vazia/com texto vazio ou em
regra sem natureza, `sigla_exigida` fora da regra `natureza`, falta ou duplicata das regras `mais_de_um`/`sem_informacao`,
nenhum grupo de natureza, lista vazia ou que não é lista, grupo que não é mapeamento, multiplicador 0/booleano/decimal/
texto, `n_quantis` 1 ou ausente, relatório com diretório, `..` ou oculto, seção ausente ou que não é mapeamento).
Ajustes do coder conferidos: `src/silver/db.py` reexporta os mesmos objetos de `src/utils/db.py`
(`test_src_silver_db_reexporta_os_utilitarios_de_src_utils_db`, `test_silver_e_gold_importam_de_src_utils_db`,
`test_utils_db_consome_o_resultado`); `tests/conftest.py` (seção `gold` do repositório na config de teste),
`test_layers.py` (Gold sem Silver → `GoldInputError`) e `test_pipeline.py` ("Gold: 3 tabelas" no log) passam.

#### Resultado (2026-12-02, Python 3.12, pytest 9.2.0, pandas 3.1.2, DuckDB 2.0.1; sobre o commit `ccd537c` do coder)

| Comando | Resultado |
|---|---|
| `make test` | **803 passed, 2 skipped, 59 deselected, 2 xfailed** (código 0). Os 2 pulados são os da Bronze (root lê arquivo sem permissão); os 2 `xfail` estritos são o defeito latente G1 |
| `make test-all` | **862 passed, 2 skipped, 2 xfailed** (código 0), inclusive os 19 de `test_gold_real.py` (Silver + Gold da Bronze real e a cópia do notebook executada) |
| `.venv/bin/python -m pytest -m "not integration" --cov=src --cov-report=term-missing` | cobertura de `src/` **99 %** (2.302 instruções, 24 não cobertas); `src/gold/__init__.py`, `load.py` e `quality.py` **100 %**; `src/utils/db.py` e `src/silver/db.py` 100 %; da seção `gold` de `src/config.py` só fica de fora `GoldConfig.grupo_da_regra` → `KeyError` (linha 412), inalcançável porque `load_config` exige exatamente um grupo de cada regra sem natureza |

Suíte da Gold: **204 testes** (`tests/test_gold_*.py`). Bronze real × Gold conferidas pelo oráculo: 144 municípios;
triênio pós-neonatal **1.087**, neonatal precoce **1.472**, nascidos **371.017**; contagens e taxas de cada município
iguais ao recálculo (taxa = arredondamento exato da fração); `pct_dom_sem_rede_agua` = 100 − 100 × 72144/72129 e
`pct_dom_esgoto_precario` = 100 × Σ(72113, 92858, 72114, 72115, 92861)/46292 iguais ao arredondamento exato em todos os
144 municípios; quartis = `NTILE` do oráculo (36 × 4 nas duas exposições; Vigia 54,6324% → Q2, Cumaru do Norte
54,6332% → Q3); grupos COSANPA 51, municipal 46, privada 18, mais de um 1 (Breu Branco), sem informação 28. Todos os
números de `lauda/08` (panorama, tabelas por quartil, Belém, cruzamento de quartis, tabela de H3, Tabela 1) e das
decisões 34–44 de `lauda/09` batem com o banco.

Defeitos e observações (nenhum bloqueia; nenhum muda resultado na Bronze atual):

- **G1 (latente, robustez).** Se a Silver não tiver **nenhuma linha** das categorias contadas (água sem nenhuma forma
  fora da rede; esgoto sem nenhum tipo precário), `SUM(...) FILTER (...)` devolve NULL e o percentual 0 vira
  `ConstraintException` de NOT NULL em vez de `0.00`. Não ocorre no pipeline porque a validação de cobertura da Silver
  exige todas as categorias (com 0). Reprodução: `test_percentual_zero_sem_linhas_das_categorias_contadas` (`xfail`
  estrito; ao corrigir com `COALESCE(SUM(...) FILTER (...), 0)`, o marcador precisa sair).
- **O1.** A validação `conservacao_de_totais` soma a Gold a partir de um dicionário por município: uma linha repetida
  no fato não altera o total "gold" do relatório. A PK impede a duplicata e `uma_linha_por_municipio` a acusa (teste
  "linha repetida" de `test_validacao_isolada_sem_restricoes_do_banco`), então é só defesa em profundidade.
- **O2 (= D3 do reviewer).** As medianas do panorama da `lauda/08` e do relatório são o `MEDIAN` do DuckDB sobre
  `DECIMAL(…,2)`, que descarta a 3.ª casa: taxa pós-neonatal 2,595 → 2,59 e esgoto 76,735 → 76,73 (pela regra do
  projeto seriam 2,60 e 76,74). O teste do panorama confere o valor do DuckDB e que ele difere do exato em < 0,01.
- **O3 (= C3 do reviewer).** `n_quantis` ≠ 4 e ids fora de 1–5 passam pelo `load_config` e só falham na carga com
  `ConstraintException`; a falha é segura (`test_n_quantis_acima_do_ddl_falha_sem_gravar`: nenhum esquema gravado).
- **O4 (= D2 do reviewer, confirmado).** "Q4 − Q1" da `lauda/08` e da Tabela 2 do notebook é a diferença das taxas já
  arredondadas: água −0,47 e +0,67, mas as diferenças exatas são −0,4753 e +0,6775 (−0,48 e +0,68). O teste confere a
  convenção atual (lauda = notebook); se a correção mudar as duas, o teste precisa acompanhar.

Mutação dirigida (cópia do projeto no scratchpad, `src/` e notebook do repositório intocados; Bronze real por link
simbólico): **75 mutantes, 73 mortos** (2.ª rodada depois de dois testes novos). Mortos: água/esgoto com a marcação
invertida; quartis pelo valor arredondado (água e esgoto, mortos pelos pares "Vigia × Cumaru" sintéticos), desempate
invertido ou ausente, quartil invertido ou da exposição errada; taxa 0 sem NV, taxa e percentual truncados,
multiplicador fixo; componentes trocados ou com o tardio; mais de um prestador só acima de 2, sem SINISA ↔ mais de um,
contagem de naturezas em vez de prestadores; checagens de natureza, domicílios, componentes e Silver incompleta
desligadas; `COALESCE` de NV e óbitos removido; contagem de inserção ignorada; NV de 2 anos (na carga e na validação);
nome em maiúsculas; ids dos grupos deslocados; DDL sem `DROP`, sem índice, sem FK, `DOUBLE` no percentual, CHECK
0–1000, taxa `NOT NULL`, sem `UNIQUE`, comentário alterado, CHECK de outra UF; commit com validação falhando, falha sem
erro, relatório "ok" ou "esquema_gravado" na falha, sem `check_silver`; cada validação neutralizada (linhas, conservação
só por total, percentual até 1000 ou NULL aceito, quantis sem ordem/balanço/domínio/tolerância, taxas sem divergência ou
sem nulas, órfãos, sigla nunca ou só não nula, soma dos grupos), `INNER JOIN` nos grupos vazios, resumo do PA com
multiplicador errado, erro sem o resumo da falha; config com natureza repetida, regra única relaxada, `n_quantis` 1,
`naturezas` fora da regra; notebook lendo a Silver, sem o contraste neonatal precoce, conexão de escrita, `scipy`, sem o
n por grupo na Figura 5. Dois precisaram de teste novo: quartil do esgoto pelo arredondado (par quase empatado também no
esgoto) e domínio dos quantis (quartil fora de 1–4 com tamanhos ainda aceitos). **Sobreviventes (equivalentes):** tirar
`AND p.n = 1` da junção natureza → grupo (o `CASE` testa `p.n > 1` antes de usar a natureza) e tirar o `rollback`
explícito no erro (fechar a conexão sem `commit` já desfaz a transação no DuckDB, como na Silver).

### `testes-e-auditoria-final` (capability `reprodutibilidade`)

Arquivos (escritos pelo tester): `tests/test_reprodutibilidade.py` (impressão digital sobre Golds sintéticas, CLI
`python -m src.gold.fingerprint` e reprodução com `--config` em `tmp_path` sobre a Bronze sintética de
`tests/silver_support.py`, unitários e offline), `tests/test_utils_quality.py` (ressalva C5) e o pacote
`tests/integration/` (task 2.1, marcador `integration`): `oraculo_bronze.py` (oráculo da Bronze só com a biblioteca
padrão), `test_conservacao.py`, `test_integridade.py`, `test_reprodutibilidade_real.py` e
`test_oraculo_independente.py` (teste estático, sem marcador: roda também em `make test`).

**Oráculos independentes.** (1) Serialização canônica: `_hash_tabela_oraculo`/`_hash_global_oraculo`
(`test_reprodutibilidade.py`) e `_impressao_oraculo` (`test_reprodutibilidade_real.py`) reescrevem a decisão 1 do
design só com `json`, `hashlib` e `duckdb` (cabeçalho `json.dumps([[nome, tipo], …])`, linhas
`json.dumps([...], ensure_ascii=False)` ordenadas pela PK, DECIMAL na escala do tipo, `null`, hash global sobre
`json.dumps([[tabela, hash], …])`); o hash de `lauda/reproducao.json` é recalculado por esse oráculo a partir do banco.
(2) Conservação: `tests/integration/oraculo_bronze.py` relê os JSON da Bronze com `json`, com os códigos SIDRA como
constantes (5922/5923/5931/5935; 72129/72144 e subtotais 72145/72153; 46292, 46290 e os precários 72113, 92858, 72114,
72115, 92861); `test_oraculo_independente.py` confere pela AST que esse módulo e `test_conservacao.py` não importam
`src` (nem por `importlib`), que o oráculo só usa a biblioteca padrão e que nenhuma constante vem do `config.yaml`.
(3) "0 requisições às fontes" no clone: `make all` e `make reproduce` rodam com `HTTP(S)_PROXY`/`ALL_PROXY` apontando
para uma porta fechada em `127.0.0.1` — se a Bronze não fosse pulada, a coleta falharia (controle negativo feito à mão:
num clone sem `rc_nascidos_2021.json`, `python -m src.pipeline --camadas bronze` termina com código 1, `ProxyError`).

| Requisito / cenário da spec | Testes |
|---|---|
| **Mesmo conteúdo, mesma impressão digital** | `test_reprodutibilidade.py`: `test_reprodutibilidade__mesmo_conteudo_mesma_impressao_digital__golds_sinteticas`, `..._duas_execucoes_da_gold` (Gold real sobre Silver sintética, `src.gold.run` duas vezes: hashes iguais e = recálculo do banco), `test_serializacao_canonica_igual_ao_oraculo_do_design`, `test_decimal_serializado_na_escala_do_tipo`, `test_linhas_ordenadas_pela_pk_composta_na_ordem_declarada`, `test_tipos_suportados_incluem_decimais_de_qualquer_precisao`, `test_nomes_com_aspas_e_palavras_reservadas`, `test_tabela_vazia_e_esquema_sem_tabelas`; `integration/test_integridade.py`: `test_reprodutibilidade__segunda_execucao_de_silver_e_gold` (Bronze real) |
| **Ordem de inserção não importa** | `test_reprodutibilidade__ordem_de_insercao_nao_importa` |
| **Conteúdo diferente, impressão digital diferente** | `test_reprodutibilidade__conteudo_diferente_impressao_digital_diferente` (9: DECIMAL ± 0,01, inteiro, NULL ↔ valor, texto vazio → NULL, acento, espaço final, linha a menos, linha a mais; muda a tabela e o global, as outras não) |
| **NULL distinto de texto** | `test_reprodutibilidade__null_distinto_de_texto` (5: `\N`, `null`, `None`, `''`, `NULL`), `test_null_e_textos_parecidos_dao_hashes_distintos_entre_si` (6 hashes distintos), `test_serializacao_inequivoca_com_separadores_no_texto` (`'a", "b'` × `'b", "c'` e quebras de linha não colidem) |
| **Tabela ou coluna a mais** | `test_reprodutibilidade__tabela_a_mais` (2: vazia e com linha), `test_reprodutibilidade__coluna_a_mais` (3: nula, com valor, renomeada), `test_tipo_da_coluna_entra_no_hash_mesmo_com_valores_iguais`, `test_objetos_fora_do_esquema_gold_nao_entram` (tabelas de `silver`/`main` e uma view em `gold` não mudam o hash) |
| **Tabela sem PK** | `test_reprodutibilidade__tabela_sem_pk` (2: sem restrição e só `UNIQUE NOT NULL`; erro nomeia `gold.sem_pk`) |
| **Tipo não suportado** | `test_reprodutibilidade__tipo_nao_suportado` (11: DOUBLE, FLOAT, BIGINT, TINYINT, HUGEINT, BOOLEAN, DATE, TIMESTAMP, BLOB, `VARCHAR[]`, UINTEGER; erro nomeia `gold.fato.coluna_ruim`), `test_valor_de_tipo_python_inesperado_falha_nomeando_a_coluna` |
| **Referência coerente com a execução** | `integration/test_reprodutibilidade_real.py`: `test_reprodutibilidade__referencia_coerente_com_a_execucao` (`data/reports/gold_fingerprint.json` = `lauda/reproducao.json`; 10 sha256 da Bronze = manifesto = disco; sha256 do manifesto fora do hash), `test_hash_da_referencia_recalculado_pelo_oraculo_do_design`, `test_referencia_cita_a_versao_do_duckdb_fixada`; `test_reprodutibilidade.py`: `test_gravar_referencia_registra_hashes_e_bronze`, `test_gravar_referencia_sem_banco_falha`, `test_gravar_referencia_com_bronze_que_nao_confere_com_o_manifesto_falha` |
| **Reprodução idêntica** | `test_reprodutibilidade.py`: `test_reprodutibilidade__reproducao_identica` (banco com uma tabela-marcador é apagado e refeito; banco, relatórios e impressão anterior ausentes no instante da reconstrução; log "Reprodução idêntica"), `..._subprocesso` (código 0, sem `RuntimeWarning` do `runpy`); `integration/test_reprodutibilidade_real.py`: `..._reproducao_identica__bronze_real` (`--config` em `tmp_path`, Bronze versionada, referência intocada) |
| **Reprodução divergente** | `test_reprodutibilidade__reproducao_divergente` (lista só `dim_municipio`), `test_reproducao_divergente_lista_tabelas_ausentes_e_a_mais`, `test_reproducao_divergente_so_no_hash_global` |
| **Bronze diferente da referência** | `test_reprodutibilidade__bronze_diferente_da_referencia` (3: byte alterado, arquivo ausente, sha256 da referência alterado — código 1, arquivo nomeado, "possível revisão do IBGE"; banco e relatórios com o mesmo sha256 e mtime; reconstrução nunca chamada), `test_reproducao_com_caminho_fora_da_bronze_na_referencia` (`../config.yaml` na referência), `test_referencia_ausente_ou_malformada_falha_sem_apagar_nada` (10) |
| **Falha da Gold durante a reprodução** | `test_reprodutibilidade__falha_da_gold_durante_a_reproducao` (subprocesso real com `sitecustomize` que derruba `src.gold.run` no neto: código ≠ 0, sem "idêntica", silver refeita, impressão anterior não reaparece), `test_reconstrucao_com_codigo_diferente_de_zero_nao_compara`, `test_falha_ao_calcular_a_impressao_digital_apos_reconstruir`, `test_falha_da_gold_nao_grava_impressao_digital` |
| **Bronze, benchmarks e logs preservados** | `test_reprodutibilidade__bronze_benchmarks_e_logs_preservados` (sha256 da Bronze e dos benchmarks iguais; mesmos arquivos de log; o log antigo é prefixo do novo; arquivo alheio em `reports/` fica), `test_reset_outputs_remove_so_os_arquivos_da_reproducao`; e no clone (abaixo) com o alvo real `make reproduce` e `git status --porcelain data/bronze` vazio |
| **make all a partir do estado limpo** / **Clone novo reproduz a referência** | `integration/test_reprodutibilidade_real.py`: `test_reprodutibilidade__clone_novo_reproduz_a_referencia` (`git clone --no-local` em `tmp_path`, `make setup`, `make clean`, `make all`, `make reproduce`: código 0 em todos; todo resumo de coleta é "0 baixados, 11 pulados, 0 falhos" (10 antes da change `dashboard-streamlit`; pipeline e célula do `01_bronze`) com as fontes inalcançáveis; os três notebooks terminam em ordem, depois da gold; hash global = referência, também pelo oráculo); `test_reprodutibilidade.py`: `test_makefile_all_e_reproduce` |
| **Óbitos e nascidos conservados** | `integration/test_conservacao.py`: `test_reprodutibilidade__obitos_e_nascidos_conservados` (Bronze = Silver = Gold = 1.087 / 1.472 / 371.017), `test_obitos_menos_de_1_ano_conservados_por_municipio_e_ano` (Σ três faixas da Silver = "menos de 1 ano" da Bronze em 432 pares município × ano), `test_silver_por_componente_igual_ao_codigo_sidra` |
| **Contagens e taxas por município** | `test_reprodutibilidade__contagens_e_taxas_por_municipio` (144 municípios: NV, pós-neonatal e neonatal precoce da Gold e da Silver = Bronze; \|taxa − recálculo\| ≤ 0,01 e = arredondamento exato da fração) |
| **Domicílios conservados** | `test_reprodutibilidade__domicilios_conservados` (2: água 72129 e esgoto 46292 = soma das folhas da Silver, no estado e por município), `test_total_de_domicilios_igual_nas_duas_tabelas_do_censo` |
| **Exposições recalculadas da fonte** | `test_reprodutibilidade__exposicoes_recalculadas_da_fonte` (144 × 2, ≤ 0,01 e igual ao arredondamento exato), `test_quartis_recalculados_da_fonte`; teste estático: `integration/test_oraculo_independente.py` (7) |
| **Contagens por camada** | `test_reprodutibilidade__contagens_por_camada` (Silver: municipio 144, municipio_geometria 144 (desde a change `dashboard-streamlit`), obito_infantil 1.296, nascido_vivo 432, prestador_agua 56, municipio_prestador_agua 117, sinisa_atendimento_agua 116, censo água 2.160, esgoto 1.152, dimensões 15/8/3/4; Gold 144/5/144; linhas da Bronze: óbitos 576/ano, nascidos 144/ano, água 2.592, esgoto 1.440 e a relação de cada uma com a Silver), `test_uma_linha_por_municipio_no_fato_e_na_dimensao` |
| **Integridade genérica** | `integration/test_integridade.py`: `..._integridade_generica__catalogo` (Silver 13 PK / 13 FK, Gold 3 PK / 2 FK, toda tabela com PK; Silver 12/12 antes da change `dashboard-streamlit`), `..._sem_orfaos` (15 FKs do catálogo, cada uma exercida por linhas reais), `..._sem_duplicatas` (PKs e UNIQUEs, PK sem NULL), `test_pk_duplicada_e_recusada_em_todas_as_tabelas` (16) e `test_fk_orfa_e_recusada_em_todas_as_fks` (15; a mensagem do DuckDB cita a coluna referenciada e o valor órfão, e a mesma linha com a FK válida é aceita — controle), numa cópia do banco |
| **Segunda execução de silver e gold** | `test_reprodutibilidade__segunda_execucao_de_silver_e_gold` (subprocesso `python -m src.pipeline --camadas silver gold` duas vezes, warehouse/reports/logs em `tmp_path`: 16 contagens (15 antes da change `dashboard-streamlit`) e hash global iguais entre si e à referência; `git status --porcelain data/bronze` vazio antes e depois; `data/warehouse.duckdb` intocado) |

Ressalvas das auditorias anteriores (rodada do coder, decisões 46–49), conferidas e com os testes atualizados:

| Ressalva | Testes |
|---|---|
| **G1** (`COALESCE` no numerador dos percentuais) | `test_gold_run.py::test_percentual_zero_sem_linhas_das_categorias_contadas` (2, agora `passed`, sem `xfail`) |
| **C3** (`n_quantis` ≠ 4 e id de grupo fora de 1–5 → `ConfigError`) | `test_gold_run.py`: `test_n_quantis_diferente_do_ddl_e_recusado_no_load_config` (3: 3, 5, 10; substitui `test_n_quantis_acima_do_ddl_falha_sem_gravar`, que esperava `ConstraintException` na carga), `test_n_quantis_diferente_do_ddl_via_pipeline_nao_cria_banco`, `test_id_de_grupo_acima_do_ddl_e_recusado_no_load_config` (2: 6 e 99), `test_id_de_grupo_no_limite_do_ddl_e_aceito` (1 e 5 trocados), `test_limites_do_config_espelham_os_checks_do_ddl_da_gold` (as constantes de `src/config.py` = os `CHECK` do `schema.sql`) |
| **C5** (primitivas em `src/utils/quality.py`) | `test_utils_quality.py` (16: valores das constantes, `blocking_failures` só bloqueante + falhou, na ordem, comparação exata; `CheckResult` congelado e com `detalhe` por instância; `write_report` UTF-8 sem escape, atômico, sobrescreve, objeto não serializável não cria arquivo; Silver e Gold usam os mesmos objetos e não os redefinem) |
| **C6** (`src/silver/db.py` removido) | `test_gold_schema.py`: `test_shim_src_silver_db_foi_removido` (substitui `test_src_silver_db_reexporta_os_utilitarios_de_src_utils_db`), `test_ninguem_importa_src_silver_db` (AST de `src/` e `tests/`, texto dos notebooks), `test_silver_e_gold_importam_de_src_utils_db` (agora também `fingerprint.py`) |
| **D2** (Q4 − Q1 sobre as taxas exatas) | `test_gold_real.py`: `test_tabelas_por_quartil_da_lauda_08_batem_com_o_banco` (2; Q4 − Q1 de pós-neonatal e neonatal precoce pela `Fraction` exata: água −0,48 e +0,68, esgoto −1,10 e −0,80), `test_tabela_2_do_notebook_usa_q4_menos_q1_exato` (saída salva do `03_gold`) |
| **D3** (mediana única) | `test_gold_real.py::test_numeros_do_panorama_da_lauda_08_batem_com_o_banco` (mediana exata dos valores gravados = a do relatório, 3 casas; apresentada com 2 casas meio para cima: 2,60 e 76,74) |

#### Resultado (2026-12-02, Python 3.12, pytest 9.2.0, DuckDB 2.0.1; árvore de trabalho sobre `468660e`)

| Comando | Resultado |
|---|---|
| `make run` | código 0; Bronze 0 baixados / 10 pulados / 0 falhos; impressão digital gravada com hash global `1d8dd5be102496bda19ec7d659de6bc18ff7b5cd3f11d30adb31179764622237` (= `lauda/reproducao.json`) |
| `.venv/bin/python -m pytest tests/integration -rs` | **29 passed, 0 skipped** (código 0; 20,5 s, inclusive o clone novo com `make setup`/`make clean`/`make all`/`make reproduce`) |
| `make test` | **935 passed, 2 skipped, 82 deselected** (código 0) |
| `make test-all` | **1017 passed, 2 skipped** (código 0; 0 falhas) |

Suíte desta change: **159 testes** novos ou reescritos (`test_reprodutibilidade.py` 99, `test_utils_quality.py` 16,
`tests/integration/` 29, e 15 casos em `test_gold_run.py`/`test_gold_schema.py`/`test_gold_real.py` para C3, C6, D2 e
D3, contados com os parâmetros). Os 5 testes que a rodada do coder deixou falhando foram atualizados (C3, C6, D3, D2 e,
por consequência, `test_execucao_pipeline__instalacao_do_zero`, que roda `make test` numa cópia).

Pulos (todos com motivo no `-rs`; nenhum em `tests/integration`):

| Teste | Motivo |
|---|---|
| `test_bronze_edge_cases.py::test_arquivo_ilegivel_em_disco_e_rebaixado` | o ambiente roda como root, que lê arquivo com permissão 000; o mesmo ramo é coberto como root por `test_erro_de_leitura_ao_conferir_sha256_rebaixa_o_arquivo` (`OSError` simulado) |
| `test_config.py::test_arquivo_sem_permissao_de_leitura_vira_config_error` | idem (root); o ramo `OSError` de `_read_yaml` (`src/config.py:548`) fica sem cobertura neste ambiente; o ramo vizinho (`UnicodeDecodeError`, arquivo fora de UTF-8) é coberto |

Os testes de `tests/integration/` pulam com motivo claro só se a Gold não existir no banco do projeto (rode `make run`; até a change `migracao-postgresql`, `data/warehouse.duckdb`),
se a Bronze faltar ou se `git`/`make`/`uv` não estiverem no `PATH`; após `make run`, nenhum pula.

Cobertura (`.venv/bin/python -m pytest --cov=src --cov-report=term-missing`, suíte completa): **99 %** de `src/`
(2.562 instruções, 24 não cobertas). `src/gold/fingerprint.py` **99 %** (224 instruções; só a linha 551, o
`sys.exit(main())` do `__main__`, exercitado apenas nos testes em subprocesso), `src/utils/quality.py` **100 %**,
`src/gold/__init__.py`, `load.py` e `quality.py` 100 %. As 24 não cobertas: `src/config.py` (14: `KeyError` de
`GoldConfig.grupo_da_regra` e `Config.source`, inalcançáveis por construção; o ramo `OSError` de `_read_yaml` (548), que
só o teste pulado como root alcança; e ramos de tipo inválido de chaves aninhadas), `src/bronze/checks.py` 75–76,
`src/utils/files.py` 125–126 (erro ao remover temporário), `src/bronze/benchmark.py` 263, `src/bronze/manifest.py` 125,
`src/utils/http.py` 254, `src/utils/notebooks.py` 200 e `src/pipeline.py` 159 (os dois últimos são `sys.exit(main())`).

**Mutação dirigida** (cópia do projeto no scratchpad; `src/` do repositório intocado; testes de
`test_reprodutibilidade.py` e `integration/test_reprodutibilidade_real.py` para a impressão digital, `test_utils_quality.py`,
`test_silver_run.py` e `test_gold_run.py` para as primitivas): **63 mutantes, 63 mortos** (2.ª rodada). Impressão
digital (50): tabelas fora de ordem; sem filtro do esquema `gold`; colunas por nome; qualquer tipo aceito, BIGINT ou
DOUBLE aceitos; tabela sem PK ordenada por todas as colunas; PK em ordem invertida; `ensure_ascii` nas linhas; cabeçalho
sem tipos ou ausente; linhas sem separador; sem `ORDER BY` ou `DESC`; hash global sem os nomes ou em outra ordem;
DECIMAL como `float` ou normalizado; NULL como `""` ou `\N`; inteiro como texto; booleano aceito como inteiro; valor
inesperado aceito; banco ausente criado; sha256 do manifesto fora do arquivo; caminho fora da Bronze aceito; comparação
da Bronze invertida; fonte alterada que não interrompe; apagar antes de conferir a Bronze; não apagar o banco, o `.wal` ou
a impressão anterior; apagar o log; código ≠ 0 da reconstrução ignorado; comparar só por tabela; divergência com código
0; divergentes sem "ausente", sem "a mais" ou listando todas; referência sem validar `bronze_sha256` ou `hash_global`;
exceção, config inválida → código 0; reconstrução só da silver; `--gravar-referencia` sem conferir o disco, sem a Bronze
ou com hash errado; manifesto vazio aceito; camada gold sem gravar a impressão digital. Primitivas (13): `and` → `or`,
sem severidade, sem status, ordem alfabética, lista sempre vazia, cada uma das quatro constantes alterada, `detalhe`
compartilhado, `CheckResult` não congelado, `write_report` que não grava ou não atômico com escape ASCII.
**Sobrevivente da 1.ª rodada, morto com teste novo:** abrir o banco para escrita em vez de `read_only=True`
(`test_calculo_com_o_banco_aberto_em_leitura_por_outro_leitor`: com outro leitor aberto, o DuckDB recusa a abertura com
configuração diferente).

Defeitos: nenhum defeito de produção encontrado nesta rodada. Observações (sem efeito na Gold atual):

- **F1.** Views no esquema `gold` não entram na impressão digital (`duckdb_tables()` não as lista): uma view criada a
  mais não muda o hash (`test_objetos_fora_do_esquema_gold_nao_entram` documenta o comportamento). A spec fala de
  "tabela ou coluna a mais", então está conforme; a Gold não tem views.
- **F2.** Esquema `gold` ausente ou vazio tem impressão digital válida (`sha256("[]")`), sem erro; a reprodução acusaria
  divergência com a referência (todas as tabelas "ausentes"), então não há falso positivo de "idêntica".
- **F3.** Se o cálculo da impressão digital falhar depois do `commit` da Gold (tabela sem PK ou tipo não suportado
  num DDL futuro), a camada termina com erro, mas o esquema `gold` novo já foi gravado e o relatório diz `ok`. Hoje é
  inalcançável (o DDL tem PK em todas as tabelas e só tipos suportados, conferido pelos testes de esquema).

### `dashboard-streamlit` (capabilities `dashboard`, `ingestao-bronze`, `modelo-silver`, `camada-gold`, `reprodutibilidade`)

A suíte de aceitação desta change (cenários da spec `dashboard` e dos deltas) foi escrita e executada pelo tester
(abaixo). Antes disso, o coder ajustou só os testes existentes que fixavam contagens que a
change muda legitimamente (11 arquivos e 7 fontes na Bronze, 13 tabelas/FKs/índices e 12 validações bloqueantes na
Silver, 3 colunas em `dim_municipio` e 16 colunas comentadas na Gold, 16 PKs no banco) e a infraestrutura de apoio
(Bronze sintética com uma malha GeoJSON coerente; geometria sintética na Silver da Gold; seção `dashboard` na config de
teste):

- `conftest.py`, `bronze_support.py`, `silver_support.py`, `gold_support.py` (fonte `ibge_malha_municipal`, conteúdo
  GeoJSON sintético, `silver.municipio_geometria`, seção `dashboard`);
- `test_bronze_edge_cases.py`, `test_bronze_collect.py`, `test_bronze_benchmark.py`, `test_bronze_preview.py`,
  `test_bronze_real.py`, `test_layers.py`, `test_reprodutibilidade.py`, `test_notebooks.py`,
  `integration/test_reprodutibilidade_real.py` (10 → 11 arquivos; "11 pulados");
- `test_bronze_config.py` (`test_config_do_repositorio_declara_as_6_fontes` → `..._7_fontes`; formato `geojson`);
- `test_silver_schema.py` (`..._12_tabelas_com_pk` → `..._13_tabelas_com_pk`, `..._12_fks` → `..._13_fks`),
  `test_silver_run.py` (`..._grava_as_12_tabelas` → `..._grava_as_13_tabelas`; validação
  `geometria_uma_por_municipio`);
- `test_gold_schema.py`, `test_gold_run.py` (coluna `geometria_geojson`), `integration/test_integridade.py` (15 → 16
  PKs e tabelas), `test_project_files.py` (12 arquivos versionados conferidos);
- `test_config.py::test_arquivo_fora_de_utf8_vira_config_error`: os textos da seção `dashboard` têm caracteres sem
  equivalente em Latin-1 (Σ, travessões); o teste passou a codificar com `errors="replace"`, mantendo o "á" em Latin-1
  que torna o arquivo UTF-8 inválido.

(O teste `..._arquivos_reais_rastreados` de `test_project_files.py`, que falhava até a malha entrar no índice do git,
passa desde o commit `f71b990`.)

Arquivos escritos pelo tester: `tests/test_bronze_malha.py` (26), `tests/test_silver_geometria.py` (101),
`tests/test_gold_geometria.py` (10), `tests/test_dashboard_data.py` (96), `tests/test_dashboard_app.py` (58),
`tests/test_dashboard_config.py` (25), `tests/integration/test_dashboard_real.py` (13, `integration`) e o apoio
`tests/dashboard_support.py`; ajustes: `tests/test_bronze_real.py` (`..._exatamente_os_10_arquivos_do_plano` →
`..._exatamente_os_11_arquivos_do_plano`, agora conferindo 11 + manifesto) e `tests/conftest.py` (fixture
`_restaura_mplbackend`, ver F1 abaixo). Total: **329 testes novos** (contados com os parâmetros).

**Gold sintética do dashboard.** `tests/dashboard_support.py` monta uma Silver sintética (`tests/gold_support.py`) e roda
a **camada Gold real** (`src.gold.run`) num diretório temporário: 12 municípios com nomes acentuados, os 5 grupos de
prestador (um município com dois prestadores, um sem SINISA) e um município com 0 nascidos vivos (taxas `NULL` na
Gold); outra com 144 municípios para o mapa. Os números esperados saem das definições dos municípios com
`fractions.Fraction` e arredondamento meio para cima escrito no teste (não de `src.dashboard`); quartis e grupos
esperados são os **gravados pela Gold**, já que o dashboard não os recalcula por definição. A tela é testada com
`streamlit.testing.v1.AppTest.from_function(main, args=(config_path,))`; as figuras são lidas do proto do
`st.plotly_chart` (spec e config do Plotly, com os vetores binários `bdata` decodificados) e o CSV baixado é capturado
no armazenamento de mídia do AppTest. A guarda de rede do `conftest.py` (`_bloqueia_rede`) vale também para o AppTest:
qualquer acesso fora do loopback reprova o teste.

| Requisito / cenário da spec | Testes |
|---|---|
| **Conjunto completo de fontes** (11 arquivos) | `test_bronze_malha.py`: `test_ingestao_bronze__conjunto_completo_de_fontes__11_arquivos_com_a_malha` (os 11 caminhos, formato `geojson`, URL v3 com `qualidade=intermediaria`), `test_malha_versionada_tem_144_features_e_confere_com_o_manifesto`; `test_bronze_real.py::test_bronze_real__exatamente_os_11_arquivos_do_plano` (integration) |
| **GeoJSON da malha válido** | `test_ingestao_bronze__geojson_da_malha_valido` (5: sintético, membro extra, BOM, 144 features indentado, acentos; bytes intocados), `test_geojson_valido_e_gravado_byte_a_byte_na_coleta` |
| **GeoJSON da malha inválido** | `test_ingestao_bronze__geojson_da_malha_invalido` (12: HTML, JSON truncado, UTF-16, lista, `null`, Feature solta, `type` minúsculo, sem `type`, `features` vazia/ausente/objeto/`null`; mensagem com fonte e arquivo), `test_geojson_invalido_na_coleta_e_repetido_rejeitado_e_nao_gravado` (1 + `max_retries` tentativas, nada gravado nem no manifesto, os outros 10 gravados, `BronzeCollectionError` nomeia o arquivo), `..._seguido_de_valido_e_aceito_no_retry`, `..._nao_substitui_a_versao_anterior_no_refresh`, `test_json_com_aninhamento_profundo_vira_structure_error` (3 formatos; ressalva R2) |
| **Uma geometria por município** | `test_silver_geometria.py`: `test_modelo_silver__uma_geometria_por_municipio__sintetica` (códigos = `silver.municipio`, texto canônico, validação `ok`), `test_ordem_das_features_na_fonte_nao_muda_a_silver`; `integration/test_dashboard_real.py`: `test_modelo_silver__uma_geometria_por_municipio__bronze_real` (144, mesmos códigos, Gold = Silver byte a byte, 137 Polygon e 7 MultiPolygon) |
| **Município sem geometria ou código a mais** | `test_modelo_silver__municipio_sem_geometria_ou_codigo_a_mais` (6: sem geometria, código a mais do PA, de outra UF, repetido, repetido como inteiro, dois trocados: erro nomeia os códigos e `silver_qualidade.json`, relatório `falhou` com a lista certa em `sem_geometria`/`codigos_a_mais`/`codigos_repetidos`, esquema anterior intacto), `test_municipio_sem_geometria_na_primeira_execucao_nao_deixa_esquema` |
| **Geometria inválida** | `test_modelo_silver__geometria_invalida__tipo` (8: Point, LineString, MultiPoint, GeometryCollection, `polygon`, sem `type`, `null`, WKT), `..._coordenadas_de_polygon` (17: fora da caixa nos 4 lados, lat/lon trocados, sinal trocado, `1e400`, 3D, posição curta, texto, booleano, `null`, anel com 3 posições, sem anéis), `..._nan_infinity_nomeia_o_municipio` (6: `NaN`, `Infinity`, `-Infinity` no primeiro e no último município; ressalva B2), `..._nan_em_multipolygon_nomeia_o_municipio`, `..._ponta_a_ponta` (3, esquema anterior intacto), `test_nan_na_malha_interrompe_a_camada_nomeando_o_municipio`, `test_nao_finito_fora_das_coordenadas_da_geometria_nomeia_o_municipio` (`NaN` num `bbox`), `test_nao_finito_nas_propriedades_nao_vai_para_a_silver`, `test_codigo_nao_finito_e_rejeitado`, `test_geometria_invalida_no_segundo_poligono_de_multipolygon`, `test_multipolygon_malformado_e_rejeitado` (3), `test_codigo_invalido_na_feature_e_rejeitado_nomeando_a_feature` (8), `test_feature_malformada_e_rejeitada` (5), `test_estrutura_de_topo_invalida_e_rejeitada` (8), `test_malha_com_aninhamento_profundo_vira_erro_de_formato` (R2); controles: `test_coordenada_na_borda_da_caixa_e_aceita` (4), `test_multipolygon_e_poligono_com_buraco_sao_aceitos`, `test_codigo_da_feature_normalizado_para_7_digitos` (4) |
| **Malha acima do teto** | `test_modelo_silver__malha_acima_do_teto__sem_decodificar` (nem `open` nem `json.loads` chamados: só o `stat`), `..._ponta_a_ponta` (`max_bytes` da config de teste; nenhum `json.loads` da malha; banco não criado), `test_malha_exatamente_no_teto_e_lida`, `test_arquivo_que_cresce_depois_do_stat_tambem_e_barrado`, `test_teto_do_config_do_repositorio_cobre_a_malha_real_com_folga` |
| **Serialização canônica** | `test_modelo_silver__serializacao_canonica__independe_da_formatacao_da_fonte` (chaves fora de ordem, indentação, BOM, CRLF → o mesmo texto), `..._duas_execucoes` (byte a byte, JSON válido, tipo Polygon/MultiPolygon), `test_serializacao_canonica_com_bronze_reformatada`, `test_canonical_json_ordena_chaves_sem_espacos_e_recusa_nan`; `integration/test_dashboard_real.py`: `test_modelo_silver__serializacao_canonica__malha_real_igual_a_bronze` |
| **Catálogo de restrições** (13 tabelas) | `test_silver_schema.py` (coder: `..._13_tabelas_com_pk`, `..._13_fks`, índices); `test_silver_geometria.py`: `test_catalogo_municipio_geometria_pk_fk_indice_e_tipos`, `test_geometria_fk_orfa_rejeitada` (com controle), `test_geometria_pk_duplicada_rejeitada`, `test_geometria_not_null` (2) |
| **Tabelas da Gold** (16 colunas) / **Reconstrução idempotente** | `test_gold_geometria.py`: `test_camada_gold__tabelas_da_gold__16_colunas_com_geometria` (tipo, NOT NULL e COMMENT da coluna nova), `test_geometria_null_e_rejeitada_na_gold`, `test_geometria_copiada_da_silver_byte_a_byte` (MultiPolygon na linha do próprio município), `test_camada_gold__reconstrucao_idempotente__com_geometria`, `test_municipio_sem_geometria_na_silver_interrompe_a_gold` (`GoldLoadError`, esquema gold não gravado) |
| **Mapa no notebook** / **Somente Gold** (notebook) | `test_gold_geometria.py`: `test_camada_gold__mapa_no_notebook__le_a_geometria_so_da_gold`, `..._salvo_com_a_figura_e_sem_erro`, `..._coluna_no_mapa_coluna_hipotese_da_lauda_08`, `test_notebook_03_gold_continua_so_com_tabelas_gold`; `integration/test_dashboard_real.py::test_camada_gold__mapa_no_notebook__144_contornos` (cópia do `03_gold` executada sobre o banco real com uma célula a mais: 3 painéis × 144 contornos, `contornos` = códigos do fato, imagem salva, banco intocado) |
| **Renderização sem erro** | `test_dashboard_app.py`: `test_dashboard__renderizacao_sem_erro__gold_sintetica` (sem exceção nem erro, título do `config.yaml` passado a `main`, abas H1/H2/H3, ficha e tabela, mapa, dataframe, download, KPIs), `test_variavel_de_ambiente_troca_o_config` (`AppTest.from_file` do `app.py` com `CONFIG_ENV_VAR`), `test_metrica_do_mapa_selecionavel` (3); `integration/test_dashboard_real.py::test_dashboard__renderizacao_sem_erro__gold_real` |
| **Somente Gold** | `test_dashboard__somente_gold__sql_so_referencia_gold` (AST: toda string SQL só cita `gold.*` e `duckdb_tables()` filtrado por `gold`), `..._conexao_read_only_e_fechada` (único `connect`, com `read_only=True`, `close()` no `finally`), `..._sem_rede_e_sem_escrita` (imports de rede, `open`, `write_*`, `to_csv` com caminho, DML/DDL, URLs), `..._mapa_sem_tiles`, `..._streamlit_sem_telemetria_e_so_localhost`; `test_dashboard_data.py`: `test_load_gold_fecha_a_conexao_explicitamente` (2: conexão embrulhada registra o `close()` com e sem Gold), `test_load_gold_abre_em_somente_leitura` (com outro leitor `read_only` aberto), `test_load_gold_nao_altera_o_banco_e_fecha_a_conexao` |
| **Banco ausente** | `test_dashboard__banco_ausente` (mensagem única com `make run`, sem `Traceback`, sem KPIs/abas/gráficos, arquivo e pasta não criados), `..._sem_esquema_gold` (3: só `silver`, `gold` vazio, arquivo que não é DuckDB; banco intocado), `test_banco_bloqueado_por_escrita_em_outro_processo_vira_mensagem` (outro processo com o banco aberto para escrita), `test_config_invalida_vira_mensagem`; `test_dashboard_data.py`: `test_load_gold_*` (ausente sem criar arquivo, sem esquema, Gold antiga sem a coluna, não DuckDB, geometria ilegível → `GoldIndisponivel`) |
| **KPIs do Pará** | `test_dashboard_data.py::test_dashboard__kpis_do_para__sintetico` (oráculo; taxa agregada ≠ média das municipais), `test_kpis_conjunto_vazio_tem_taxa_none`, `test_taxa_agregada_arredonda_so_no_fim_meio_para_cima` (11), `test_arredondar_meio_para_cima` (8), `test_formatacao_pt_br` (9); `test_dashboard_app.py::test_dashboard__kpis_do_para__na_tela`; `integration/test_dashboard_real.py::test_dashboard__kpis_do_para__gold_real` (371.017 / 1.087 / 2,93 / 3,97 = `resumo_uf`) |
| **Taxas por quartil e por grupo** | `test_dashboard__taxas_por_quartil_e_por_grupo__quartis` (2) e `..._grupos` (oráculo sobre a Gold sintética; mediana pela fração exata), `test_mediana_par_e_media_dos_centrais_meio_para_cima`, `test_diferenca_extremos_sobre_taxas_exatas` (Q4 − Q1 exato: 333,33, não 333,34); `integration/test_dashboard_real.py`: `..._quartis_iguais_a_lauda_08` (2: todas as linhas das tabelas de H1 e H2 — faixa, NV, as duas taxas; Q1/Q4 3,03/2,56 e 3,34/2,24; Q4 − Q1 −0,48/+0,68 e −1,10/−0,80) e `..._grupos_iguais_a_lauda_08` (5 linhas de H3; COSANPA n = 51 e 2,91) |
| **Filtro não altera a Gold** | `test_dashboard_data.py`: `test_dashboard__filtro_nao_altera_a_gold__quartis_e_grupos_da_gold` (linhas idênticas às da Gold, quartis vazios aparecem, seleção é cópia, sha256 do banco e impressão digital iguais), `test_taxas_por_quartil_usa_o_quartil_gravado_mesmo_que_incoerente`, `test_filtrar` (7, limite inclusivo), `test_busca_sem_acento_e_sem_caixa` (6); `test_dashboard_app.py`: `test_dashboard__filtro_nao_altera_a_gold__na_tela` (grupos + mínimo de NV: "4 de 12", KPIs do topo inalterados, mapa com 4 na escala e 8 em cinza, n por quartil = quartis gravados, CSV de 4, banco e impressão digital iguais), `test_filtro_que_esvazia_a_selecao_nao_quebra`; `integration/test_dashboard_real.py::test_dashboard__renderizacao_sem_erro__gold_real` (filtro na Gold real; impressão digital = `lauda/reproducao.json` antes e depois) |
| **Mapa com os 144 municípios** | `test_dashboard_data.py::test_dashboard__mapa_com_os_144_municipios` (4 métricas: 144 features, `id` = código, métrica da Gold, geometria da Gold, JSON sem NaN), `test_feature_collection_com_taxa_nula_vira_null`, `..._de_um_filtro_e_municipio_sem_geometria`, `test_orientacao_d3_externo_horario_buracos_anti_horarios` (Polygon com buraco e MultiPolygon; entrada intocada, mesmos vértices, idempotente), `test_orientacao_d3_nao_altera_as_geometrias_lidas_da_gold`; `test_dashboard_app.py`: `test_dashboard__mapa_na_tela_com_todos_os_municipios`, `test_dashboard__mapa_com_os_144_municipios__na_tela`; `integration/test_dashboard_real.py`: `..._gold_real` (4) e `test_orientacao_d3_na_malha_real_nao_altera_a_gold` |
| Topologia local (decisão 62) | `test_mapa_usa_a_topologia_local_e_nao_a_cdn` (`topojsonURL` = `dashboard.topojson_url` = `app/static/`, sem CDN; o arquivo `<scope>_<resolution>m.json` que o plotly.js pediria existe em `src/dashboard/static/` e é uma topologia vazia), `test_streamlit_serve_a_pasta_static_do_app` (`enableStaticServing`, alvo `make dashboard`), `test_versao_do_plotly_js_do_streamlit_aceita_topojsonurl` (o bundle do Streamlit usa `_context.topojsonURL` e monta o nome assim; o padrão seria `cdn.plot.ly`) |
| **Contraste neonatal precoce em H1 e H2** | `test_dashboard__contraste_neonatal_precoce_em_h1_e_h2` (2 figuras com as duas séries lado a lado, `barmode = group`, valores = oráculo por quartil), `test_h3_mostra_o_n_de_cada_grupo` |
| **Ficha do município** | `test_dashboard_data.py::test_dashboard__ficha_do_municipio` (12 municípios × todas as colunas = Gold), `test_ficha_de_codigo_inexistente`, `test_municipio_padrao_e_o_de_mais_nascidos`; `test_dashboard_app.py::test_dashboard__ficha_do_municipio__na_tela` (nome, exposições, quartis, grupo, NV, óbitos e as duas taxas; aviso de taxa instável), `test_ficha_de_municipio_sem_nascidos_vivos`, `test_delta_da_ficha_compara_com_o_para` |
| **Download da tabela** | `test_dashboard_data.py::test_dashboard__download_da_tabela` (cabeçalho = `COLUNAS_TABELA`, sem geometria, uma linha por município selecionado, UTF-8, NULL → vazio), `test_csv_de_selecao_vazia_tem_so_o_cabecalho`; `test_dashboard_app.py::test_dashboard__download_da_tabela__na_tela` (bytes entregues ao botão), `test_busca_na_tabela_filtra_o_csv` |
| **Sem inferência** | `test_dashboard__sem_inferencia` (19 padrões: `scipy`, `statsmodels`, `sklearn`, `.corr(`, `corrcoef`, `polyfit`, `qcut`, `cut(`, `NTILE`, `trendline`, `linregress`, `lowess`, `ols(`, `.rank(`, `quantile(`, `percent_rank`, `spearman`, `pearson`, `kruskal`), `test_sem_inferencia_nas_figuras_renderizadas` (só choropleth, barras e pontos), `test_app_nao_calcula_taxas_por_conta_propria` |
| **Aviso e análise seguinte** | `test_dashboard__aviso_e_analise_seguinte__na_tela` (aviso do config, H1–H3 com o texto extraído), `test_analise_seguinte_ausente_vira_aviso_e_nao_erro`; `test_dashboard_data.py`: `..._extraida_da_lauda_08` (não vazia, começo de cada parágrafo, parágrafo inteiro), `test_analise_seguinte_paragrafo_multilinha_e_fim_de_arquivo`, `..._arquivo_ausente_ou_invalido`; `test_rodape_mostra_o_hash_atual` |
| Ressalvas R3/R4 (funções em `data.py`, escala) | `test_municipios_por_grupo`, `test_faixa_metrica` (5), `test_diferenca_para` (9), `test_filtro_de_grupos_mostra_o_n_de_cada_grupo`, `test_escala_do_mapa_e_do_ranking_comeca_em_escala_inicio`, `test_escalas_das_metricas_sem_cinza`; `test_dashboard_config.py` (25: seção do repositório, caminho relativo à raiz, `escala_inicio` aceita [0, 1) e recusa 1, negativos, booleanos, texto, `null`, NaN, infinito e lista; chaves obrigatórias; métrica fora do fato; hipótese a mais) |
| **Referência coerente** / **Clone novo** / integridade e contagens (`reprodutibilidade`) | testes da change `testes-e-auditoria-final` com as contagens novas (11 arquivos, 13 PKs/FKs na Silver, 16 tabelas e PKs, `municipio_geometria` 144), todos `passed` abaixo |

**Mutação dirigida** (cópia de `src/` e `tests/` no scratchpad, `src/` do repositório intocado): **13 mutantes, 13
mortos** depois de dois testes novos. Mortos: `connect` sem `read_only`; sem `con.close()` (sobreviveu na 1.ª rodada —
o coletor de lixo fecha a conexão ao sair da função —, morto por `test_load_gold_fecha_a_conexao_explicitamente`);
`orientacao_d3` invertendo todos os anéis; desempate do ranking pela ordem da métrica; filtro de NV exclusivo; `round`
do Python no lugar do meio para cima (sobreviveu: os casos não tinham empate binário; morto com 1/8.000 → 0,13 e
2.675/10⁶ → 2,68); `topojsonURL` da CDN; aviso como `st.info`; teto de bytes desligado; caixa do Pará desligada;
serialização não canônica; validação de cobertura sem repetidos; checagem `geojson` aceitando `features` vazia.

#### Resultado (2026-12-03, Python 3.12, pytest 9.2.0, Streamlit 1.68.0, Plotly 7.2.0, DuckDB 2.0.1; árvore de trabalho sobre `188cc35`)

| Comando | Resultado |
|---|---|
| `make test` | **1253 passed, 2 skipped, 95 deselected** (código 0) |
| `.venv/bin/python -m pytest -m integration -rs` | **95 passed, 0 skipped** (código 0; 2 min 53 s, inclusive o clone novo com `make setup`/`make clean`/`make all`/`make reproduce`: 11 pulados, 0 requisições, hash = referência) |
| `make test-all` (soma dos dois) | **1348 passed, 2 skipped (0 falhas)** |
| `.venv/bin/python -m pytest --cov=src --cov-report=term-missing` | suíte completa (rodada antes dos 4 últimos testes de `test_dashboard_data.py`): 1344 passed, 2 skipped; **99 %** de `src/` (3.331 instruções, 37 não cobertas). `src/dashboard/data.py` **100 %** (184), `src/silver/readers/malha.py` **100 %** (95), `src/dashboard/__init__.py` 100 %, `src/dashboard/app.py` **99 %** (321; não cobertas: 20, o `sys.path` só usado por `streamlit run`, e 100/154, o `return`/`raise` depois de `st.stop()`, inalcançáveis), `src/bronze/checks.py` 97 % (92–93, zip ilegível depois de passar na assinatura, anterior a esta change) |

Os 2 pulados são os mesmos de antes (root lê arquivo sem permissão). Nenhum teste de `tests/integration/` pula com o
banco gerado.

Defeitos e observações desta rodada:

- **B2 (corrigido pelo coder em `edb7887`).** Na primeira versão, `NaN`/`Infinity` na malha eram recusados no
  `json.loads` (`parse_constant`), antes de saber a feature: a mensagem citava só o arquivo, e a spec ("Geometria
  inválida") exige nomear o município. Reprodução: malha sintética com `-2.5` trocado por `NaN` nas coordenadas de
  Marabá → `ibge_malha_municipal/...geojson: não é um JSON válido (valor não finito no JSON: NaN)`. Depois da correção:
  "feature 2, município 1504208 (Marabá): coordenada não finita" (testes acima, `passed`).
- **R2 (corrigido em `edb7887`).** JSON aninhado demais (`[` × 200.000) levantava `RecursionError` cru no leitor da malha
  e na checagem da Bronze; agora vira `MalhaFormatError`/`StructureError` (testes acima).
- **F1 (só nos testes).** `import streamlit` faz `os.environ["MPLBACKEND"] = "Agg"` no processo inteiro
  (`streamlit/__init__.py`). Como os testes do dashboard importam o Streamlit na coleta, os notebooks executados depois
  na mesma sessão do pytest (kernels filhos herdam o ambiente) perdiam as figuras (`plt.show()` sem `image/png`),
  o que reprovaria `test_gold_real.py::test_agregacao_gold__execucao_sem_erro__copia_do_notebook` (≥ 5 imagens) em
  `make test-all`. Corrigido no `tests/conftest.py` (fixture autouse `_restaura_mplbackend`, que devolve o valor do
  ambiente anterior à coleta). Sem efeito em produção: `make notebooks` e `make run` não importam o Streamlit.

### `dashboard-apresentacao` (capability `dashboard`)

Suíte de aceitação da change (tarefa 4.1), escrita e executada pelo tester sobre o commit `21e815b` do coder. As 6
falhas esperadas de `test_dashboard_app.py` vinham das mudanças de interface:

- o título passou do `st.title` para a barra de navegação (`<nav class="bs-navbar">`);
- a primeira métrica da página passou a ser "Municípios selecionados" (cartão de filtros), e os KPIs do Pará foram
  para a aba Introdução;
- a ordem das métricas mudou (6 seções em abas);
- as escalas em lista deixaram de ser recortadas por `escala_inicio` (D8);
- `MetricaDashboard.escala` pode ser uma tupla de cores.

Essas falhas foram corrigidas nos testes, sem afrouxar nenhuma conferência numérica (KPIs, quartis, grupos, CSV,
impressão digital). Nenhum arquivo de `src/`, `config.yaml`, `Makefile` ou `notebooks/` foi alterado.

**Arquivos (contagens com os parâmetros).**

| Arquivo | Testes (antes → agora) | Observação |
|---|---|---|
| `tests/test_dashboard_app.py` | 58 → 127 | |
| `tests/test_dashboard_data.py` | 96 → 269 | |
| `tests/test_dashboard_config.py` | 25 → 131 | |
| `tests/integration/test_dashboard_real.py` | 13 → 21 | `integration` |

O apoio `tests/dashboard_support.py` ganhou um manifesto da Bronze sintético (`manifesto_sintetico`: 11 entradas,
66.077 bytes) e os caminhos absolutos de `paths.bronze` e `dashboard.conteudo` (o `conteudo.yaml` do projeto) na
config gravada em `tmp_path`. Ganhou também a Gold `muns_gradiente()`: 12 municípios com gradiente monotônico, em que
os três critérios são atendidos. Valores esperados nessa Gold:

- H1/H2: Q4 − Q1 = +9,00 na taxa pós-neonatal e 0,00 na neonatal precoce;
- H3: COSANPA com taxa 10,50 e mediana 63,00; Empresa privada com 6,50 e 39,00.

Total: **356 testes novos** (1.348 → 1.704).

**Método.** É o mesmo da change `dashboard-streamlit`:

- AppTest sobre a Gold sintética. As figuras são localizadas pela chave do `st.plotly_chart` (o id do elemento termina
  em `-<chave>`).
- Oráculo com `fractions.Fraction` e arredondamento meio para cima escrito no teste, com a formatação pt-BR (sinal
  `−`/`+`) também escrita no teste.
- Cores conferidas em HSL com `colorsys`.

Três técnicas novas:

- um espião de `open` (`io.open`/`builtins.open`) que registra arquivo, modo e chamador quando o chamador é código de
  `src/`;
- retratos de sha256 + mtime de pastas inteiras, para conferir que nada foi escrito;
- o DOT do `st.graphviz_chart` lido do proto.

| Requisito / cenário da spec | Testes |
|---|---|
| **Renderização sem erro** | `test_dashboard_app.py`: `test_dashboard__renderizacao_sem_erro__gold_sintetica` (título na barra de navegação; as 6 abas; mapa panorama; 2+2+1 mapas nas hipóteses; tabela e download; 5 KPIs), `test_variavel_de_ambiente_troca_o_config`, `test_metrica_do_mapa_selecionavel` (3; ranking com ausentes por último); `integration/test_dashboard_real.py::test_dashboard__renderizacao_sem_erro__gold_real` (KPIs da aba Introdução, rótulos novos das abas) |
| **Somente Gold** | `test_dashboard__somente_gold__sql_so_referencia_gold`, `..._conexao_read_only_e_fechada`, `..._sem_rede_e_sem_escrita`, `..._sem_src_bronze_no_processo_do_dashboard` (subprocesso: importar o app não carrega `src.bronze`/`src.silver`; ressalva R10), `..._mapa_sem_tiles`, `..._streamlit_sem_telemetria_e_so_localhost`; `test_dashboard_data.py::test_arquivos_bronze_nao_importa_o_coletor` |
| **Banco ausente** | `test_dashboard__banco_ausente`, `..._sem_esquema_gold` (3), `test_banco_bloqueado_por_escrita_em_outro_processo_vira_mensagem`, `test_config_invalida_vira_mensagem` |
| **Mapa com os 144 municípios** | `test_dashboard__mapa_na_tela_com_todos_os_municipios`, `test_dashboard__mapa_com_os_144_municipios__na_tela`, `test_mapa_usa_a_topologia_local_e_nao_a_cdn` (7 mapas, todos com `topojsonURL` local); `integration`: `test_dashboard__conteudo_da_introducao__gold_real` (144 features) |
| **Contraste neonatal precoce em H1 e H2** | `test_dashboard__contraste_neonatal_precoce_em_h1_e_h2` (figuras `quartis_H1`/`quartis_H2`: duas séries lado a lado = oráculo), `test_h3_mostra_o_n_de_cada_grupo` |
| **Ficha do município** | `test_dashboard__ficha_do_municipio__na_tela` (7 métricas da aba Municípios), `test_ficha_ignora_os_filtros`, `test_ficha_de_municipio_sem_nascidos_vivos` |
| **Download da tabela** | `test_dashboard__download_da_tabela__na_tela`, `test_busca_na_tabela_filtra_o_csv` |
| **Filtros fora da barra lateral** | `test_dashboard__filtros_fora_da_barra_lateral` (barra lateral vazia; um multiselect e um slider, no mesmo bloco, antes das abas; nenhum filtro dentro das abas; nenhum `st.sidebar` no código), `..._valem_para_todas_as_secoes` (mapa, dispersões de H1–H3 com 6 pontos, "seleção atual: 6 de 12", "Municípios na seleção", mapa de H3 com "Fora do filtro (6)", CSV; KPIs da Introdução continuam os do Pará), `test_dashboard__filtro_nao_altera_a_gold__na_tela` ("4 de 12", 8 em cinza, sha256 e impressão digital iguais), `test_filtro_que_esvazia_a_selecao_nao_quebra` ("0 de 12"; os três critérios indisponíveis, sem erro) |
| **Sem inferência** | `test_dashboard__sem_inferencia` (19 padrões), `test_app_nao_calcula_taxas_por_conta_propria` |
| **Aviso e análise seguinte** | `test_dashboard__aviso_e_analise_seguinte__na_tela` (aviso na Introdução; H1–H3 com o texto de `lauda/08`), `test_analise_seguinte_ausente_vira_aviso_e_nao_erro`, `test_rodape_mostra_o_hash_atual` |
| **Lista fechada de arquivos** | `test_dashboard__lista_fechada_de_arquivos` (espião de `open` com filtro, ficha e métrica trocados: só `config.yaml`, `conteudo.yaml`, `manifest.json`, `lauda/08`, `lauda/reproducao.json` e `gold_fingerprint.json`; todos em modo `"r"`; chamadores só `data.py`/`config.py`; árvore do ambiente e arquivos do projeto com sha256 + mtime iguais), `..._leituras_no_codigo` (AST: as únicas leituras de arquivo de `src/dashboard/` são as 5 conhecidas) |
| **Ordem e rótulos das seções** | `test_dashboard__ordem_e_rotulos_das_secoes` (rótulos do `config.yaml` = abas = cabeçalhos "Seção i de 6"), `..._vem_do_config` (rótulos trocados no config, com `<e>` escapado; sem apresentador → "Sem apresentador") |
| **Apresentador no cabeçalho** | `test_dashboard__apresentador_no_cabecalho` (Rafael em Introdução e Dados, Ramon em H1, Thiago em H2, Davi em H3, só um nome por cabeçalho; Municípios "Consulta livre"; rodapé dos cartões das hipóteses), `test_apresentador_vindo_do_config_e_escapado` (`<script>` e `&` escapados) |
| **Configuração inválida das seções** | `test_dashboard_config.py`: `test_dashboard__configuracao_invalida_das_secoes__secao_ausente` (6), `..._secao_repetida` (2), `..._fora_de_ordem` (4), `..._apresentador_vazio` (21: 7 valores × 3 seções), `test_secoes_com_id_ou_rotulo_invalidos` (6), `test_secoes_que_nao_sao_lista_de_mapeamentos`, `test_apresentador_opcional_e_aparado`; `test_dashboard_app.py::test_dashboard__configuracao_invalida_das_secoes__na_tela` (mensagem "Configuração inválida" nomeando `dashboard.secoes[2].apresentador`, sem abas nem stack trace) |
| **Pipeline independente dos textos do dashboard** | `test_dashboard__pipeline_independente_dos_textos_do_dashboard__load_config` (conteúdo inexistente, YAML inválido, diretório: `load_config` só abre o `config.yaml`), `..._run_e_reproduce` (`pipeline --camadas silver gold`, `--gravar-referencia` e `--reproduzir` com código 0 e "Reprodução idêntica", sem abrir nada com "conteudo"; o arquivo inválido intacto e o diretório ausente não criado), `test_pipeline_nao_referencia_o_conteudo_do_dashboard`, `test_conteudo_relativo_resolvido_contra_a_raiz_do_config`, `test_conteudo_precisa_ser_texto` |
| **Conteúdo ausente ou inválido** | `test_dashboard_data.py`: `test_dashboard__conteudo_ausente_ou_invalido__arquivo` (7), `..._chave_obrigatoria` (13), `..._texto_vazio_ou_tipo_errado` (18), `..._marcador_desconhecido` (27: 9 marcadores, entre eles `{municipios.real}`, `{municipios[0]}`, `!r`, `:>9`, `{}`, `{0}`, × 3 lugares), `test_conteudo_com_chaves_malformadas`, `test_conteudo_com_chaves_literais_escapadas_e_aceito`, `test_carregar_conteudo_nunca_levanta_excecao`; `test_dashboard_app.py::test_dashboard__conteudo_ausente_ou_invalido` (6 casos na tela: um aviso nomeando o arquivo e a chave; nenhum texto longo; mesmas métricas, 15 figuras, tabelas e diagrama da renderização com o conteúdo do projeto; critério ainda avaliado), `test_conteudo_do_projeto_aparece_na_tela` (controle) |
| **Conteúdo da introdução** | `test_dashboard__conteudo_da_introducao` (pergunta, enunciados de H1–H3, 5 KPIs, mapa + ranking horizontal, aviso de sub-registro, limitações, contexto); `integration`: `..._gold_real` (144 / 371.017 / 1.087 / 2,93 / 3,97; apresentadores; 144 features) |
| **Arquivos da Bronze listados** | `test_dashboard_data.py::test_dashboard__arquivos_da_bronze_listados__manifesto_versionado` (11 arquivos, 7 fontes, 23.219.849 bytes, valores = manifesto; pula com motivo se `data/bronze/manifest.json` não existe, como na cópia limpa de `test_execucao_pipeline__instalacao_do_zero`), `test_arquivos_bronze_do_manifesto_sintetico`; `test_dashboard_app.py::test_dashboard__arquivos_da_bronze_listados` (7 / 11 / 66.077 na tela; uma tabela por fonte, sha256 abreviado); `integration::test_dashboard__arquivos_da_bronze_listados__na_tela_real` (7 / 11 / 23.219.849; sem avisos) |
| **Ligação pelas chaves** | `test_dashboard_data.py`: `test_dashboard__ligacao_pelas_chaves__campo_do_codigo_lido_do_config`, `..._arestas_rotuladas_pela_chave`, `test_campos_codigo_seguem_o_config`; `test_dashboard_app.py::test_dashboard__ligacao_pelas_chaves` (tabela id / `properties.codarea` / `D1C` / `Codigo do IBGE`; "11 de 12" do SINISA calculado da Gold; arestas `"<campo> → cod_municipio"` no DOT; regras com marcadores) |
| **Manifesto ausente ou inválido** | `test_dashboard_data.py::test_dashboard__manifesto_ausente_ou_invalido` (8); `test_dashboard_app.py::test_dashboard__manifesto_ausente_ou_invalido` (4: ausente, JSON inválido, binário, objeto: aviso, 0 arquivos, 7 cartões "Não há arquivo…", demais seções com as mesmas métricas e figuras, nada gravado) |
| **Entrada malformada no manifesto** | `test_dashboard_data.py`: `..._campo_ausente` (7), `..._size_bytes_nao_inteiro` (8), `..._fonte_sem_arquivo`, `test_entrada_que_nao_e_objeto_cita_so_a_posicao` (4), `test_entrada_com_campo_de_texto_vazio_ou_de_outro_tipo` (18), `test_entrada_de_fonte_fora_do_config_e_omitida`, `test_varias_entradas_malformadas_e_lista_vazia`; `test_dashboard_app.py::test_dashboard__entrada_malformada_no_manifesto` (avisos "entrada nº 4 (índice 3)", nº 6 e nº 11 só pela posição; fontes sem arquivo; 8 arquivos), `test_textos_do_manifesto_nunca_vao_como_html` |
| **Diagrama fiel ao esquema** | `test_dashboard__diagrama_fiel_ao_esquema` (toda tabela citada existe nos `CREATE TABLE` de `src/silver/schema.sql`/`src/gold/schema.sql`), `..._cobertura_calculada_da_gold`, `test_diagrama_escapa_aspas_e_barras_dos_nomes`, `test_diagrama_sem_ligacoes_ainda_mostra_todas_as_fontes` |
| **Somente leitura do manifesto** | `test_dashboard__somente_leitura_do_manifesto` (sintético: pasta da Bronze igual); `test_dashboard__arquivos_da_bronze_listados__manifesto_versionado` (manifesto e arquivos reais com sha256 + mtime iguais); `integration`: `..._real` e a fixture `tela_real` (Bronze real igual antes e depois) |
| **Blocos de cada hipótese** | `test_dashboard__blocos_de_cada_hipotese` (3: cartões 1–5 nessa ordem, com textos do `conteudo.yaml`; dois mapas em H1/H2; mapa categórico com os 5 grupos em H3) |
| **Como medimos com as categorias da fonte** | `test_dashboard_data.py`: `test_dashboard__como_medimos_com_as_categorias_da_fonte`, `test_como_medimos_segue_o_config`, `test_desfecho_e_contraste_lidos_do_config`; `test_dashboard_app.py`: `test_dashboard__como_medimos_com_as_categorias_da_fonte` (6803/72144; 6805 e as 5 categorias precárias, sem 46290; 2654/2612/5935/5923; papéis de H3 com n), `test_como_medimos_segue_o_config_na_tela` (tirar 92858 do config tira a categoria da tela) |
| **Critério descritivo avaliado sobre os números exibidos** | `test_dashboard_data.py`: `test_dashboard__criterio_descritivo__quartis` (6, inclusive empate e decisão sem arredondar), `..._gold_sintetica` (2), `test_criterio_quartis_diferencas_das_contagens_sem_arredondar_no_meio`, `test_criterio_atendido_na_gold_com_gradiente`; `test_dashboard_app.py`: `test_dashboard__criterio_descritivo_avaliado_sobre_os_numeros_exibidos` (2: estado e diferenças = oráculo e = KPIs; "Avaliado sobre os 12 municípios"; nota; sem "confirmad/refutad/significativ"), `test_dashboard__criterio_atendido_na_tela` (`alert-success`, "+9,00"/"0,00"); `integration::test_dashboard__criterio_descritivo__gold_real` (H1 −0,48/+0,68 e H2 −1,10/−0,80, "não atendida") |
| **Critério de H3** | `test_dashboard_data.py`: `test_dashboard__criterio_de_h3` (8: maior dos outros dois, empates, valores exatos), `test_criterio_de_h3_valores_exibidos_e_maior_dos_outros`, `test_criterio_de_h3_na_gold_sintetica`, `test_ids_do_criterio_de_h3_vem_do_config`; `test_dashboard_app.py::test_dashboard__criterio_de_h3` (oráculo de taxa e mediana por grupo, métricas "Maior … entre os outros"); `integration::test_dashboard__criterio_de_h3__gold_real` (59,01/2,91 · 38,02/2,99 · 59,62/3,13; maior dos outros 3,13 e 59,62) |
| **Critério com filtros** | `test_dashboard_data.py`: `..._quartil_vazio_indisponivel`, `..._grupo_vazio_indisponivel` (3), `test_criterio_quartis_tabela_vazia_e_os_dois_extremos_vazios`; `test_dashboard_app.py`: `test_dashboard__criterio_com_filtros__reavaliado_na_selecao` (mínimo de 500 NV: 10 de 12; oráculo recalculado na seleção; "Vale para a seleção atual (10 de 12 municípios)"), `..._quartil_ou_grupo_vazio` (só COSANPA: H1 "indisponível na seleção" citando Q4, H3 citando os grupos ausentes, KPIs "—") |
| **Textos sem números da Gold digitados** | `test_dashboard__textos_sem_numeros_da_gold_digitados` (só anos, "14.026", "99", "90" fora de marcadores), `..._marcadores_do_conjunto_fechado`, `test_marcadores_da_gold_sintetica`, `test_preencher_usa_so_os_marcadores`; `integration::..._marcadores_reais` (3,02 e 3,04 = `lauda/08`; Belém 4,28; SINISA 116; sem informação 28) |
| **Figuras renderizadas sem linhas** | `test_dashboard__figuras_renderizadas_sem_linhas` (4 estados de tela, 15 figuras: só choropleth, barras e scatter com `mode == "markers"`, sem `fill`, `shapes`, `yaxis2`), `..._detecta_violacao` (controle: a checagem reprova scatter sem `mode`, `lines+markers`, `fill`, shape, eixo duplo e pizza); `integration::..._gold_real` |
| **Código sem linhas** | `test_dashboard__codigo_sem_linhas` (21 padrões: `px.line`, `px.area`, `px.pie`, `go.Pie`, `go.Indicator`, `add_hline`/`vline`/`shape`, `st.line_chart`/`area_chart`/`bar_chart`/`altair_chart`/`vega_lite_chart`, `secondary_y`, `yaxis2`, `mode` com `lines`, `fill=` etc.), `test_codigo_sem_linhas__todo_scatter_declara_mode_markers` (AST) |
| **Estilo local** | `test_dashboard__estilo_local` (CSS sem `<link>`, `@import`, `<script>`, `url(`, http; literais do código sem isso — docstrings não contam; um único `<style>` injetado; paleta `#0d6efd`/`#f8f9fa`/`#212529`; pilha de fontes do sistema), `test_literais_sem_docstring_pega_o_codigo_e_ignora_a_documentacao` (controle), `..._tema_do_streamlit` |
| **Barra de navegação** | `test_dashboard__barra_de_navegacao` (logo depois do `<style>`, antes dos filtros e das abas; título e subtítulo do config; sem `st.title`), `test_barra_de_navegacao_escapa_o_titulo` |
| **Escala rosa do mapa** | `test_dashboard__escala_rosa_do_mapa__cores_do_config` (matiz 300°–350° em todas; primeira com L ≥ 80 % e S ≥ 50 %; clara → escura; cinza `fora` com S ≤ 10 % e L ≥ 5 pontos abaixo), `..._na_tela` (lista inteira, sem recorte; ranking com a mesma escala e faixa e contorno `desfecho`; mapas da taxa em H1/H2; traço "fora" cinza depois do filtro), `test_escala_nomeada_continua_recortada_em_escala_inicio` (Blues a partir de 0,3), `test_escalas_das_metricas_sem_cinza`; `test_dashboard_data.py::test_escala_nomeada_recortada_e_lista_usada_inteira`; `test_dashboard_config.py`: `test_escala_em_lista_invalida` (8), `..._com_duas_cores_e_aceita`, `test_cor_invalida_e_recusada_nomeando_a_chave` (32) |
| **Mesma cor nas barras** | `test_dashboard__mesma_cor_nas_barras` (quartis de H1/H2: desfecho e contraste; `grupos_taxa` desfecho; `grupos_agua` água; destaque da ficha desfecho sobre `fora`; desfecho, contraste e fora distintos), `..._grupos_sem_rosa` (nenhum grupo com matiz em [300°, 360°]; mapa e dispersão de H3 com `cores.grupos` na ordem), `test_cores_dos_grupos_uma_por_grupo_de_prestador`, `test_cor_de_grupo_invalida_nomeia_o_indice` |

**Mutação dirigida** (cópia do repositório no scratchpad; `src/` do repositório intocado): **5 mutantes, 5 mortos**.

- scatter de H1/H2 com `mode="lines+markers"`;
- contorno do ranking em preto em vez da cor do desfecho;
- critério de H3 com `>=` (o empate passaria a atender);
- critério de H1/H2 sem a comparação com o contraste neonatal precoce;
- rodapé dos cartões das hipóteses sem o apresentador.

#### Resultado (2026-12-03, Python 3.12, pytest 9.2.0, Streamlit 1.68.0, Plotly 7.2.0, DuckDB 2.0.1; sobre `21e815b`)

| Comando | Resultado |
|---|---|
| `make test` | **1601 passed, 2 skipped, 103 deselected** (código 0; 3 min) |
| `make test-all` | **1704 passed, 2 skipped (0 falhas)** (código 0; 6 min 47 s) |
| `.venv/bin/python -m pytest -m "not integration" --cov=src --cov-report=term-missing` | 1601 passed, 2 skipped; **99 %** de `src/` (3.962 instruções, 38 não cobertas) |

Detalhe da cobertura:

- `src/dashboard/data.py` **100 %** (456 instruções); `estilo.py` e `__init__.py` 100 %.
- `src/dashboard/app.py` **99 %** (608 instruções). Linhas não cobertas:
  - 28: `sys.path`, só usado por `streamlit run`;
  - 156 e 208: depois de `st.stop()`, inalcançáveis;
  - 1226: rodapé "idêntica à referência", coberto só pela integração.
- `src/config.py` 97 % (as linhas não cobertas são da Silver, anteriores a esta change).

Os 2 pulados são os mesmos de antes (root lê arquivo sem permissão).

Na primeira rodada de `make test-all`, `test_project_files.py::test_execucao_pipeline__instalacao_do_zero` falhou.
A causa estava no teste novo, não no app: a cópia limpa do repositório não leva `data/`, e o teste novo
`test_dashboard__arquivos_da_bronze_listados__manifesto_versionado` lia `data/bronze/manifest.json` sem checar se o
arquivo existia. O teste passou a pular com motivo quando o manifesto não existe, e a segunda rodada passou. Conferido
também numa cópia sem `data/`: 526 passed, 1 skipped.

Observações sobre o código de produção (nenhuma corrigida pelo tester):

- **O1 — divergência com o texto do requisito, sem cenário que a cubra.** O requisito "Cor do desfecho em rosa-claro"
  e o D8 pedem a taxa pós-neonatal "com a mesma cor rosa nos gráficos de barras e de dispersão". Na implementação:
  - em H1/H2 (`_figura_dispersao_quartis`), os pontos são coloridos pelo quartil de exposição (amostras de
    Blues/Purples, `_cores_quartis`), mesmo com o eixo y na taxa pós-neonatal;
  - em H3 (`_dispersao_grupos`), os pontos usam as cores dos grupos.

  Nenhuma dispersão usa `cores.desfecho`. Reprodução: renderizar o app e ler `marker.color` dos traços de
  `dispersao_H1`. São 4 tons de azul, nenhum `#D63384`.
- **O2 — baixa severidade.** Entradas duplicadas no manifesto (mesmo `source_id` e `filename`) não são detectadas e
  entram duas vezes em "Arquivos brutos" e no tamanho total. Reprodução: duplicar uma entrada do manifesto sintético
  → `data.arquivos_bronze` devolve 12 linhas.
- **O3 — informativa.** Com `conteudo.yaml` inválido, o diagrama de ligação continua com todas as fontes, mas sem as
  arestas das regras, porque as ligações vêm do conteúdo. As tabelas e números continuam, como pede o cenário.

### `migracao-postgresql` (capability nova `banco-de-dados`; ajustes em todas as outras)

Todos os testes passaram a rodar contra um servidor PostgreSQL (decisão 80): a fixture autouse `_banco_temporario`
(`tests/conftest.py`) põe em `PGDATABASE` um banco exclusivo por teste (`saneamento_teste_<pid>_<n>`), criado sob demanda
e apagado no fim; fixtures de módulo (ambiente sintético do dashboard, Silver/Gold reais) usam bancos `…_env<n>`
(`tests/db_support.banco_compartilhado`), apagados no fim da sessão. Sem servidor acessível, a sessão termina com
"PostgreSQL indisponível" e a orientação do `.env`. Os testes de `tests/integration/` leem o banco do projeto
(`tests/integration/banco_real.py`, só psycopg e stdlib) e pulam com motivo se a Gold não existir.

O que mudou nos testes (o que eles verificam não mudou; nenhum foi removido):

- catálogo: `duckdb_tables()`/`duckdb_columns()`/`duckdb_constraints()`/`duckdb_indexes()` → `information_schema`,
  `pg_constraint`, `pg_index`, `pg_attribute` (`tests/db_support.catalogo`, que expõe o tipo canônico e o declarado,
  `VARCHAR(7)`);
- mensagens de erro do PostgreSQL ("violates check constraint", "not-null constraint", "duplicate key", "is not
  present in table");
- "o banco não mudou": sha256 do arquivo → `estado_do_banco` (OID e md5 do conteúdo de cada tabela); cópias do banco
  por `CREATE DATABASE … TEMPLATE`;
- dashboard: banco bloqueado = outro processo com `LOCK TABLE … ACCESS EXCLUSIVE` nas tabelas da Gold (a leitura desiste
  após `lock_timeout`); sessão somente leitura recusa escrita; conexão fechada conferida em `pg_stat_activity`.

Testes novos: `tests/test_db.py` (cenários "Banco criado uma vez" — UTF8 e ordenação `C`, sem recriar —, "Servidor
inacessível" — código 1, rótulo `postgresql://…@localhost:9/…`, sem a senha no log —, `--limpar` só apaga `silver` e
`gold`, config inválida, sessão somente leitura); em `tests/test_config.py`, precedência das variáveis `PG*` (vazias
não valem), chave `password` recusada, porta inválida, nenhuma senha no `config.yaml`; em `tests/test_project_files.py`,
`.env` ignorado, `.env.example` com as cinco variáveis e `PGPASSWORD` vazio, `Makefile` com `-include .env` e export só
das `PG*` definidas, nenhuma senha em `src/`, alvo `db`.

#### Resultado (2026-12-03, Python 3.12, pytest 9.2.0, PostgreSQL 16.15, psycopg 3.3.9; sobre `7fbdd0b`)

- `make test-all`: **1.727 passed, 2 skipped** em 7 min 37 s (os 2 pulados são os de sempre: root lê arquivo sem
  permissão). Inclui `test_execucao_pipeline__instalacao_do_zero` (cópia limpa do repositório, `make setup` + `make test`).
- `make reproduce`: "Reprodução idêntica: hash global f9bc7e65…b014f igual ao de referência".
- Primeira rodada de `make test-all`: 3 falhas, todas dos testes e corrigidas. (1) O subprocesso que bloqueia a Gold lia
  `PGHOST`/`PGUSER` vazios exportados pelo `Makefile` e caía no socket local como `root`; o `Makefile` passou a exportar
  só as `PG*` definidas e não vazias, e o subprocesso recebe host, porta e usuário explícitos. (2) A mesma causa
  derrubava o `make test` da instalação do zero. (3) `test_integridade` não mapeava o tipo `UNIQUE` para o `contype`
  `u`; agora confere as 6 restrições UNIQUE (5 na Silver, 1 na Gold) e que nenhuma tem duplicata.
