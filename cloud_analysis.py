"""Painel independente da análise informativa por corretora."""

import html
import json
import math
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from utils.csv_sync import refresh_on_csv_change
from utils.analysis_core import (
    BRL_STABLECOINS,
    FIAT_AND_STABLECOINS,
    calculate_exchange,
    exchange_assets as _exchange_assets,
    live_price_brl,
    live_usd_brl,
    metrics_for_asset as _metrics_for_asset,
    persist_price,
    prepare_analysis_data as _prepare_data,
    read_saved_prices,
)
from utils.mobile_layout import apply_mobile_layout, configure_page, is_embedded


ROOT = Path(__file__).resolve().parent
TRANSACTIONS_PATH = ROOT / "transactions.csv"
STAKINGS_PATH = ROOT / "stakings.csv"
PRICES_PATH = ROOT / "precos_atuais.json"
SUMMARIES_PATH = ROOT / "summaries.json"

configure_page(
    page_title="Análise por Corretora",
    page_icon="📈",
    layout="wide",
)
st.markdown(
    '<style>[data-testid="stHeader"], [data-testid="stToolbar"] { display: none; } '
    '[data-testid="stMainBlockContainer"] { padding-top: 0 !important; } '
    'div[class*="st-key-app-refresh-control"] { position: fixed; top: 8px; '
    'right: 16px; z-index: 1000; width: auto; } '
    'div[class*="st-key-analysis-control-row"] [data-testid="stHorizontalBlock"] '
    '{ flex-wrap: nowrap !important; } '
    'div[class*="st-key-analysis-control-row"] [data-testid="stColumn"] '
    '{ min-width: 0 !important; } '
    'div[class*="st-key-analysis-asset-control"] [data-testid="stSelectbox"] '
    '{ max-width: 420px; } '
    'div[class*="st-key-analysis-price-control"] [data-testid="stNumberInput"] '
    '{ max-width: 360px; } '
    '.saldo-widget{position:fixed;top:14px;left:58%;transform:translateX(-50%);'
    'z-index:999;background:rgba(8,18,34,0.94);border:1px solid rgba(255,255,255,0.14);'
    'border-radius:16px;padding:10px 16px;max-width:96vw;'
    'box-shadow:0 18px 50px rgba(0,0,0,0.55);'
    'font-family:Segoe UI,Roboto,sans-serif;backdrop-filter:blur(6px);}'
    '.saldo-widget .sw-t{font-size:11px;text-transform:uppercase;letter-spacing:1px;'
    'color:#9fb3d1;margin-bottom:8px;padding-bottom:6px;'
    'border-bottom:1px solid rgba(255,255,255,0.12);text-align:center;}'
    '.saldo-widget .sw-barra{display:flex;flex-wrap:nowrap;justify-content:center;'
    'align-items:center;gap:10px;}'
    '.saldo-widget .sw-item{display:flex;flex-direction:row;align-items:center;'
    'gap:7px;padding:6px 14px;border-radius:10px;'
    'background:#000000;border:1px solid rgba(255,255,255,0.10);}'
    '.saldo-widget .sw-moeda{font-size:12px;text-transform:uppercase;letter-spacing:1px;'
    'color:#9fb3d1;font-weight:700;white-space:nowrap;}'
    '.saldo-widget .sw-val{font-size:14px;color:#ffffff;font-weight:600;'
    'font-variant-numeric:tabular-nums;white-space:nowrap;}'
    '@media(max-width:768px){.saldo-widget{position:static;top:auto;left:auto;'
    'transform:none;width:100%;max-width:100%;box-sizing:border-box;margin:0 0 .75rem;'
    'box-shadow:none;backdrop-filter:none;}'
    '.saldo-widget .sw-barra{flex-wrap:nowrap;justify-content:flex-start;overflow-x:auto;}'
    '.saldo-widget .sw-item{flex:0 0 auto;}}'
    '</style>',
    unsafe_allow_html=True,
)
apply_mobile_layout()
st.markdown(
    """
    <style>
    @media (max-width: 768px) {
        div[class*="st-key-analysis-control-row"] [data-testid="stHorizontalBlock"] {
            display: grid !important;
            grid-template-columns: minmax(0, 1fr) !important;
            gap: 0.75rem !important;
        }
        div[class*="st-key-analysis-control-row"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:not(:has(div[class*="st-key-analysis-asset-control"])):not(:has(div[class*="st-key-analysis-price-control"])) {
            display: none !important;
        }
        div[class*="st-key-analysis-control-row"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:has(div[class*="st-key-analysis-asset-icon"]) {
            display: none !important;
        }
        div[class*="st-key-analysis-control-row"] [data-testid="stColumn"] {
            width: 100% !important;
            min-width: 0 !important;
            max-width: 100% !important;
        }
        div[class*="st-key-analysis-asset-control"] [data-testid="stSelectbox"],
        div[class*="st-key-analysis-price-control"] [data-testid="stNumberInput"] {
            max-width: none !important;
            width: 100% !important;
        }
        div[class*="st-key-app-refresh-control"] button {
            min-width: 44px !important;
            min-height: 44px !important;
        }
        [data-testid="stMetricLabel"] p {
            font-size: 0.78rem !important;
            line-height: 1.25 !important;
            overflow-wrap: anywhere !important;
        }
        [data-testid="stMetricValue"],
        [data-testid="stMetricValue"] p {
            font-size: clamp(1rem, 4vw, 1.2rem) !important;
            line-height: 1.25 !important;
            overflow-wrap: anywhere !important;
        }
        [data-testid="stMetricDelta"] {
            font-size: 0.78rem !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _file_signature(path: Path):
    try:
        stat = path.stat()
        return str(path), stat.st_size, stat.st_mtime_ns
    except OSError:
        return str(path), None, None


@st.cache_data(show_spinner=False)
def _load_transactions(path: str, size, modified_ns) -> pd.DataFrame:
    if size is None:
        return pd.DataFrame()
    return pd.read_csv(path)


@st.cache_data(show_spinner=False)
def _load_stakings(path: str, size, modified_ns) -> pd.DataFrame:
    if size is None:
        return pd.DataFrame(columns=["data", "moeda", "quantidade", "corretora"])
    return pd.read_csv(path)


@st.cache_data(show_spinner=False)
def _calculate_exchange(transactions: pd.DataFrame, stakings: pd.DataFrame, exchange: str):
    return calculate_exchange(transactions, stakings, exchange)


@st.cache_data(ttl=600, show_spinner=False)
def _live_price_brl(symbol: str):
    return live_price_brl(symbol)


def _saved_prices():
    return read_saved_prices(PRICES_PATH)


@st.cache_data(show_spinner=False)
def _load_summaries(path: str, size, modified_ns):
    if size is None:
        return []
    with open(path, encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError("summaries.json precisa conter uma lista de resumos.")
    return data


@st.cache_data(ttl=600, show_spinner=False)
def _live_usd_brl():
    return live_usd_brl()


def _search_live_price(
    asset: str,
    price_widget_key: str,
    quote_state_key: str,
    error_state_key: str,
):
    try:
        if asset in FIAT_AND_STABLECOINS:
            price = float(live_usd_brl())
            source = "Binance ao vivo"
        else:
            price, source, error = live_price_brl(asset)
            if price is None:
                raise ValueError(error or f"Não foi possível obter a cotação de {asset}.")
            price = float(price)
        if not math.isfinite(price) or price <= 0:
            raise ValueError(f"A cotação de {asset} retornou um preço inválido.")
    except (requests.RequestException, KeyError, TypeError, ValueError) as error:
        st.session_state[error_state_key] = str(error)
        return

    st.session_state[price_widget_key] = price
    st.session_state[quote_state_key] = (price, source)
    st.session_state[error_state_key] = None


def _render_balance_widget(transactions, stakings):
    balances = {}
    for _, row in transactions.iterrows():
        asset = str(row["Moeda"]).upper()
        balances[asset] = balances.get(asset, 0.0) + float(row["Quantidade"])
    for _, row in stakings.iterrows():
        asset = str(row["moeda"]).upper()
        balances[asset] = balances.get(asset, 0.0) + float(row["quantidade"])
    balances = {
        asset: quantity for asset, quantity in balances.items()
        if quantity > 0.00000001
    }
    if not balances:
        return

    items = []
    for asset, quantity in sorted(balances.items()):
        if asset == "BRL":
            formatted_quantity = (
                f"R$ {quantity:,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")
            )
        else:
            formatted_quantity = f"{quantity:.8f}".rstrip("0").rstrip(".").replace(".", ",")
        items.append(
            '<div class="sw-item">'
            f'<span class="sw-moeda">{html.escape(asset)}</span>'
            f'<span class="sw-val">{formatted_quantity}</span></div>'
        )
    st.markdown(
        '<div class="saldo-widget">'
        '<div class="sw-t">💰 Saldo de Moedas</div>'
        '<div class="sw-barra">' + "".join(items) + '</div></div>',
        unsafe_allow_html=True,
    )


def _persist_price(prices, key: str, value: float):
    persist_price(PRICES_PATH, prices, key, value)


if not is_embedded():
    st.title("📈 Análise por Corretora")
    st.caption(
        "Painel independente e somente leitura. Usa as mesmas transações, regras de "
        "padronização e cálculo CMP do app principal."
    )
with st.container(key="app-refresh-control"):
    if st.button(
        "↻",
        key="analysis_reload",
        help="Recarregar arquivos compartilhados",
    ):
        st.cache_data.clear()
        st.rerun()

refresh_on_csv_change(
    (TRANSACTIONS_PATH, STAKINGS_PATH, SUMMARIES_PATH),
    "analysis",
)

transactions_path, tx_size, tx_modified = _file_signature(TRANSACTIONS_PATH)
stakings_path, sk_size, sk_modified = _file_signature(STAKINGS_PATH)
if tx_size is None:
    st.error(f"Arquivo de transações não encontrado: {TRANSACTIONS_PATH}")
    st.stop()

try:
    raw_transactions = _load_transactions(transactions_path, tx_size, tx_modified)
    raw_stakings = _load_stakings(stakings_path, sk_size, sk_modified)
    transactions, stakings = _prepare_data(raw_transactions, raw_stakings)
    summaries_path, summaries_size, summaries_modified = _file_signature(SUMMARIES_PATH)
    summaries = _load_summaries(summaries_path, summaries_size, summaries_modified)
    prices = _saved_prices()
except (OSError, pd.errors.ParserError, UnicodeError) as error:
    st.error(f"Não foi possível carregar os arquivos da carteira: {error}")
    st.stop()
except (json.JSONDecodeError, ValueError) as error:
    st.error(f"Não foi possível carregar preços ou resumos salvos: {error}")
    st.stop()

invalid_dates = int(transactions["Data_DT"].isna().sum())
if invalid_dates:
    st.error(
        f"Há {invalid_dates} transação(ões) com data inválida. "
        "Corrija a data no CSV antes de calcular a análise."
    )
    st.stop()

exchanges = sorted(
    set(transactions["Corretora"].unique()) |
    set(stakings["corretora"].unique())
)
exchanges = [exchange for exchange in exchanges if exchange and exchange.lower() != "nan"]
if not exchanges:
    st.info("Nenhuma transação ou registro de staking encontrado.")
    st.stop()

use_live_prices = st.sidebar.checkbox(
    "Usar preço ao vivo da Binance",
    value=True,
    key="analysis_use_live_prices",
    help=(
        "Desligado, usa primeiro o preço salvo em precos_atuais.json. "
        "Ligado, usa a cotação atual da Binance quando disponível; "
        "o preço digitado manualmente continua tendo prioridade."
    ),
)
exchange_tabs = st.tabs([f"🏦 {exchange}" for exchange in exchanges])
for exchange_tab, exchange in zip(exchange_tabs, exchanges):
    with exchange_tab:
        exchange_transactions = transactions[transactions["Corretora"] == exchange].copy()
        exchange_stakings = stakings[
            stakings["corretora"].str.upper() == exchange.upper()
        ].copy()
        if not is_embedded():
            _render_balance_widget(exchange_transactions, exchange_stakings)

        with st.spinner(f"Calculando lucros {exchange}..."):
            calculation = _calculate_exchange(
                exchange_transactions, exchange_stakings, exchange
            )
        if calculation.get("alertas"):
            with st.expander(f"⚠️ Alertas do cálculo ({len(calculation['alertas'])})"):
                for alert in calculation["alertas"]:
                    st.warning(alert)

        assets = _exchange_assets(transactions, stakings, exchange)
        if not assets:
            st.info(f"Nenhuma moeda com saldo positivo em {exchange}.")
            continue
        asset_balances = {
            asset: _metrics_for_asset(
                transactions, calculation, exchange, asset
            )["balance"]
            for asset in assets
        }
        assets.sort(
            key=lambda asset: (
                asset_balances[asset] <= 0,
                -asset_balances[asset] if asset_balances[asset] > 0 else 0,
                asset,
            )
        )

        st.subheader(f"Saldo em {exchange}")
        with st.container(key="analysis-control-row"):
            select_column, icon_column, price_column, _ = st.columns(
                [3.4, 0.4, 3.4, 1.8], vertical_alignment="bottom"
            )
            with select_column:
                with st.container(key="analysis-asset-control"):
                    asset = st.selectbox(
                        "Selecionar moeda",
                        assets,
                        key=f"analysis_asset_{exchange}",
                    )
            with icon_column:
                icon_url = (
                    "https://cdn.jsdelivr.net/gh/atomiclabs/cryptocurrency-icons"
                    f"@master/32/color/{asset.lower()}.png"
                )
                with st.container(key="analysis-asset-icon"):
                    st.markdown(
                        f"<br><img src='{icon_url}' width='32' "
                        "onerror=\"this.style.display='none'\">",
                        unsafe_allow_html=True,
                    )
            with price_column:
                price_placeholder = st.empty()

        metrics = _metrics_for_asset(
            transactions, calculation, exchange, asset
        )
        if asset == "BRL":
            col1, col2 = st.columns(2)
            col1.metric(
                "💵 Dinheiro em Espécie (BRL)", f"R$ {metrics['cash']:,.2f}",
                help="BRL parado na exchange: vendas recebidas + depósitos reais, menos compras realizadas.",
            )
            col2.metric(
                "📊 Saldo Contábil (BRL)",
                f"R$ {metrics['accounting_balance']:,.2f}",
                help="Visão completa: inclui aportes externos investidos em crypto + dinheiro em espécie.",
            )
            st.divider()
            with st.expander("Detalhamento do Fluxo de BRL", expanded=False):
                rows = exchange_transactions[
                    exchange_transactions["Moeda"].str.upper() == "BRL"
                ]
                sells_brl = float(rows.loc[rows["Tipo"] == "Venda - Entrada", "Quantidade"].sum())
                deposits = float(rows.loc[rows["Tipo"] == "Depósito", "Quantidade"].sum())
                buys_brl = abs(float(rows.loc[rows["Tipo"] == "Compra - Saída", "Quantidade"].sum()))
                transfers = float(rows.loc[rows["Tipo"] == "Transferência", "Quantidade"].sum())
                contributions = float(rows.loc[rows["Tipo"] == "Aporte", "Quantidade"].sum())
                detail_columns = st.columns(4)
                detail_columns[0].metric(
                    "Aportes Externos", f"R$ {contributions:,.2f}",
                    help="Dinheiro do banco investido direto em crypto (não passou pela carteira BRL).",
                )
                detail_columns[1].metric("Depósitos Reais", f"R$ {deposits:,.2f}")
                detail_columns[2].metric("Vendas → BRL", f"R$ {sells_brl:,.2f}")
                detail_columns[3].metric("Compras ← BRL", f"R$ {buys_brl:,.2f}")
                if transfers != 0:
                    st.metric(
                        "Transferências BRL", f"R$ {transfers:,.2f}",
                        help="Positivo = recebido; negativo = enviado.",
                    )

        elif asset in BRL_STABLECOINS:
            col1, col2 = st.columns(2)
            col1.metric(
                f"💵 Dinheiro em Espécie ({asset})",
                f"{metrics['cash']:,.8f} {asset}",
            )
            col2.metric(
                f"📊 Saldo Contábil ({asset})",
                f"{metrics['accounting_balance']:,.8f} {asset}",
            )

        elif asset in FIAT_AND_STABLECOINS:
            try:
                live_price = _live_usd_brl()
                price_error = None
            except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                live_price = None
                price_error = str(error)
            key = f"{exchange}_{asset}"
            saved_price = prices.get(key)
            if not use_live_prices and saved_price is not None:
                default_price = float(saved_price)
                price_source = "preço salvo"
            elif live_price:
                default_price = live_price
                price_source = "Binance ao vivo"
            elif saved_price is not None:
                default_price = float(saved_price)
                price_source = "preço salvo (fallback)"
            else:
                default_price = float(metrics["cmp"] or 0.0)
                price_source = "sem cotação; usando CMP"
            quote_state_key = f"analysis_quote_result_{key}"
            quote_result = st.session_state.get(quote_state_key)
            if quote_result is not None:
                default_price = float(quote_result[0])
                price_source = quote_result[1]
            price_bucket = int(datetime.now().timestamp()) // 600
            price_widget_key = f"analysis_price_{key}_{price_bucket}"
            with price_placeholder.container(key=f"analysis-price-control-{key}"):
                price_column, quote_column = st.columns([5, 1], vertical_alignment="bottom")
                with price_column:
                    price = st.number_input(
                        "Preço Atual (R$)",
                        min_value=0.0,
                        value=float(default_price),
                        key=price_widget_key,
                    )
                with quote_column:
                    st.button(
                        "↻",
                        key=f"analysis_quote_{key}",
                        help="Buscar a cotação atual agora",
                        on_click=_search_live_price,
                        args=(
                            asset,
                            price_widget_key,
                            quote_state_key,
                            f"analysis_quote_error_{key}",
                        ),
                        use_container_width=True,
                    )
            if price != default_price:
                _persist_price(prices, key, price)
                price_source = "preço informado manualmente"
                st.session_state[quote_state_key] = None
            elif quote_result is not None:
                price_source = quote_result[1]
            quote_error = st.session_state.get(f"analysis_quote_error_{key}")
            if quote_error:
                st.info(f"Não foi possível atualizar a cotação: {quote_error}")
            balance = metrics["balance"]
            if balance < 0.01:
                balance_text = f"{balance:.6f}".rstrip("0").rstrip(".")
            else:
                balance_text = f"{balance:,.2f}"
            columns = st.columns(3)
            columns[0].metric("Saldo na Exchange", f"{balance_text} {asset}")
            columns[1].metric("CMP (R$)", f"R$ {metrics['cmp']:,.4f}")
            columns[2].metric("Valor Atual", f"R$ {balance * price:,.2f}")
            st.caption(f"Fonte do preço: {price_source}.")
            if price_error and not live_price:
                st.info(f"Não foi possível obter a cotação BRL: {price_error}")

        else:
            current_price, live_source, price_error = _live_price_brl(asset)
            key = f"{exchange}_{asset}"
            saved_price = prices.get(key)
            override_key = f"analysis_price_override_{key}"
            override_price = st.session_state.get(override_key)
            if not use_live_prices and saved_price is not None:
                default_price = float(saved_price)
                price_source = "preço salvo"
            elif override_price is not None and float(override_price) > 0:
                default_price = float(override_price)
                price_source = "preço informado manualmente nesta sessão"
            elif current_price and current_price > 0:
                default_price = float(current_price)
                price_source = live_source
            elif saved_price is not None:
                default_price = float(saved_price)
                price_source = "preço salvo (fallback)"
            else:
                default_price = float(metrics["cmp"] or 0.0)
                price_source = "CMP (sem cotação atual disponível)"

            quote_state_key = f"analysis_quote_result_{key}"
            quote_result = st.session_state.get(quote_state_key)
            if quote_result is not None:
                default_price = float(quote_result[0])
                price_source = quote_result[1]
            price_bucket = int(datetime.now().timestamp()) // 600
            price_widget_key = f"analysis_price_{key}_{price_bucket}"
            with price_placeholder.container(key=f"analysis-price-control-{key}"):
                price_column, quote_column = st.columns([5, 1], vertical_alignment="bottom")
                with price_column:
                    price = st.number_input(
                        "Preço Atual (R$)",
                        min_value=0.0,
                        value=default_price,
                        key=price_widget_key,
                    )
                with quote_column:
                    st.button(
                        "↻",
                        key=f"analysis_quote_{key}",
                        help="Buscar a cotação atual agora",
                        on_click=_search_live_price,
                        args=(
                            asset,
                            price_widget_key,
                            quote_state_key,
                            f"analysis_quote_error_{key}",
                        ),
                        use_container_width=True,
                    )
            if price != default_price:
                st.session_state[override_key] = price
                _persist_price(prices, key, price)
                price_source = "preço informado manualmente"
                st.session_state[quote_state_key] = None
            elif quote_result is not None:
                price_source = quote_result[1]
            quote_error = st.session_state.get(f"analysis_quote_error_{key}")
            if quote_error:
                st.info(f"Não foi possível atualizar a cotação: {quote_error}")

            balance = metrics["balance"]
            cost = metrics["cost"]
            value_now = balance * price
            unrealized = value_now - cost
            total_profit = metrics["realized"] + unrealized
            return_basis = cost + metrics["sold_cost_basis"]
            percent = total_profit / return_basis * 100 if return_basis > 0 else 0.0

            columns = st.columns(4)
            quantity = f"{balance:.10f}".rstrip("0").rstrip(".")
            columns[0].metric("Quantidade Total", quantity or "0")
            columns[1].metric("CMP (R$)", f"R$ {metrics['cmp']:,.2f}")
            columns[2].metric("Total Investido", f"R$ {cost:,.2f}")
            columns[3].metric("Preço Atual (R$)", f"R$ {price:,.4f}")

            if balance > 0:
                st.write("**Saldo por corretora:**")
                st.write(f"- {exchange}: {balance:.8f} {asset}")

            columns = st.columns(4)
            columns[0].metric("Valor Atual", f"R$ {value_now:,.2f}")
            color = "🟢" if total_profit >= 0 else "🔴"
            columns[1].metric(
                f"{color} Lucro/Prejuízo",
                f"R$ {total_profit:,.2f}",
                f"{percent:+.2f}%",
            )
            columns[2].metric("Retorno", f"{percent:+.2f}%")
            st.caption(f"Fonte do preço: {price_source}.")
            if price_error and price_source.startswith("CMP"):
                st.info(f"A cotação da Binance não foi obtida: {price_error}")

        matching_summaries = sorted(
            [summary for summary in summaries if summary.get("moeda") == asset],
            key=lambda summary: datetime.strptime(
                summary["timestamp"], "%d/%m/%Y %H:%M"
            ),
        )
        if matching_summaries:
            with st.expander("📋 Resumos das Transações", expanded=False):
                for summary in matching_summaries:
                    with st.expander(
                        f"{summary.get('tipo', 'Operação')} - "
                        f"{summary.get('timestamp', 'Data desconhecida')}",
                        expanded=False,
                    ):
                        col1, col2 = st.columns(2)
                        with col1:
                            if "tipo" in summary:
                                st.write(f"**Tipo:** {summary['tipo']}")
                            if "received" in summary:
                                st.write(f"**Recebido:** {summary['received']}")
                            if "paid" in summary or "sold" in summary:
                                st.write(
                                    f"**Pago:** {summary.get('paid', summary.get('sold', 'N/A'))}"
                                )
                            if "fee" in summary:
                                st.write(f"**Taxa:** {summary['fee']}")
                            if "dolar_ptax" in summary:
                                st.write(f"**Dólar (PTAX):** {summary['dolar_ptax']}")
                        with col2:
                            if "price_usd" in summary:
                                st.write(f"**Preço (USDT):** {summary['price_usd']}")
                            if "price_local" in summary:
                                st.write(f"**Preço ({asset}):** {summary['price_local']}")
                            for value_key, label_key in (
                                ("total_purchase_display", "label_total_purchase"),
                                ("total_sale_display", "label_total_sale"),
                                ("profit_display", "label_profit"),
                            ):
                                if value_key in summary:
                                    label = summary.get(label_key, value_key)
                                    st.write(f"**{label}:** {summary[value_key]}")
                            if "limit_value_display" in summary:
                                st.write(
                                    f"**Valor p/ limite IN1888:** "
                                    f"{summary['limit_value_display']}"
                                )
