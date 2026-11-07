"""Mobile-friendly multi-page entry point for the complete cloud application."""

import os
from pathlib import Path

import streamlit as st

from github_data_store import (
    ReloadRequired,
    SharedDataError,
    _LOCK,
    publish_after_render,
    synchronize_before_render,
)


ROOT = Path(__file__).resolve().parent
os.environ["PORTFOLIO_CLOUD"] = "1"

pages = [
    st.Page("cloud_portfolio.py", title="Carteira cripto", icon="📊", default=True),
    st.Page("cloud_official.py", title="Calculadora CMP", icon="🧮"),
    st.Page("cloud_analysis.py", title="Análise por corretora", icon="📈"),
    st.Page("cloud_federal.py", title="Receita Federal", icon="📋"),
    st.Page("cloud_quick.py", title="Adicionar operação", icon="⚡"),
    st.Page("cloud_binance.py", title="Binance API", icon="🟡"),
    st.Page("cloud_okx.py", title="OKX API", icon="🟡"),
    st.Page("cloud_portfolio.py", title="Visão da carteira", icon="💰"),
]

page = st.navigation(pages)
try:
    with _LOCK:
        synchronize_before_render(ROOT)
        page.run()
        publish_after_render(ROOT)
except ReloadRequired as error:
    st.info(str(error))
    st.stop()
except SharedDataError as error:
    st.error(f"Sincronização compartilhada indisponível: {error}")
    st.stop()
