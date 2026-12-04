# Revisão de spec (Modo 1) — `dashboard-streamlit`

- **Data:** 2026-12-03. **Revisor:** reviewer. `openspec validate dashboard-streamlit --strict` → válido.
- **Veredito:** ⚠️ aprovada com ressalvas, sem ❌. Os MODIFIED trazem o texto integral e todos os cenários originais.
- **Fatos conferidos:** malha baixada de novo (200, 755.558 bytes, 144 features, `codarea` = `silver.municipio`,
  137 `Polygon` + 7 `MultiPolygon`, coordenadas 2D, anéis anti-horários, lon −58,898 a −46,062, lat −9,841 a 2,591);
  KPIs e taxas citados batem com `gold_qualidade.json` e `lauda/08`.

## Ressalvas e aplicação (orquestrador)

| # | Ressalva | Aplicação |
|---|---|---|
| R1 | Regenerar a referência antes de tester/reviewer | design (decisão 7) e task 5.2 |
| R2 | Teto de bytes da malha e rejeição de `NaN`/`Infinity` | design (decisão 3, riscos), spec `modelo-silver` (cenário "Malha acima do teto"), task 2.1 |
| R3 | Números atribuídos ao relatório certo | spec `dashboard` ("KPIs do Pará" → `resumo_uf`; quartis/grupos → `lauda/08`) |
| R4 | Config trocável no app (`main(config_path)`), AppTest sintético × integração | spec `dashboard`, design (decisão 5 e 6), task 4.3 |
| R5 | Notebooks `01_bronze` e `02_silver` | tasks 1.3 e 2.2 |
| R6 | Telemetria/endereço do Streamlit; mapa sem tiles | `.streamlit/config.toml` no design, spec e task 4.1; `go.Choropleth` em projeção `geo` |
| R7 | Lock do DuckDB | design: lê, fecha, `st.cache_data` |
| R8 | Não reabrir a análise | spec `dashboard` ("Leitura descritiva" e "Sem inferência") |
| R9 | Fonte do texto "Análise seguinte" | extraído de `lauda/08` em tempo de execução |
| R10 | CSV sem geometria; n por grupo em H3; desempate; mapa com filtro; hashes no rodapé | design e spec `dashboard` |
| R11 | Fato da malha no design; caixa mais folgada | design (Context e decisão 3) |
| R12 | Documentação e testes com contagens fixas | task 5.1 e follow-up do tester |
| R13 | "Contagens por camada" com `municipio_geometria` | MODIFIED em `reprodutibilidade`; nota em `lauda/09` (task 5.1) |
| R14 | Coleta só da Bronze na task 1.2 | task 1.2 |
