"""Dashboard Streamlit sobre a camada Gold (change `dashboard-streamlit`).

- `src.dashboard.data`: leitura somente leitura do esquema `gold` e cálculos descritivos puros (KPIs, taxas agregadas
  por quartil e por grupo, filtros, ranking, ficha do município, FeatureCollection do mapa, textos de `lauda/08`);
- `src.dashboard.app`: a tela (Streamlit + Plotly), sem cálculo próprio. `make dashboard` a inicia.

O caminho do `config.yaml` usado pelo app pode ser trocado pela variável de ambiente `CONFIG_ENV_VAR`.
"""

from __future__ import annotations

CONFIG_ENV_VAR: str = "SANEAMENTO_DASHBOARD_CONFIG"
"""Variável de ambiente com o caminho do `config.yaml` do dashboard (padrão: o `config.yaml` da raiz do projeto)."""
