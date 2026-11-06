"""Dashboard visual da carteira de criptomoedas."""

from datetime import date, datetime
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from utils.csv_sync import refresh_on_csv_change
from utils.mobile_layout import apply_mobile_layout, configure_page, is_embedded
from portfolio_dashboard import (
    build_positions_table,
    build_monthly_contributions,
    calculate_positions,
    fetch_live_prices as _fetch_live_prices,
    filter_transactions_by_period,
    load_stakings,
    load_transactions,
)

ROOT = Path(__file__).resolve().parent
TRANSACTIONS_PATH = ROOT / "transactions.csv"
STAKINGS_PATH = ROOT / "stakings.csv"


configure_page(
    page_title="Carteira cripto",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

def fetch_live_prices(symbols):
    return _fetch_live_prices(symbols)


def format_brl(value):
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def style_data_table(frame, money_columns=(), percentage_columns=(), quantity_columns=()):
    styles = [
        {
            "selector": "table",
            "props": [
                ("border-collapse", "separate"),
                ("border-spacing", "0"),
                ("width", "100%"),
                ("font-size", "0.86rem"),
                ("color", "#eaecef"),
                ("background-color", "#000000"),
            ],
        },
        {
            "selector": "thead th",
            "props": [
                ("background-color", "#050505"),
                ("color", "#aeb7c2"),
                ("font-weight", "600"),
                ("padding", "0.8rem 0.9rem"),
                ("border-bottom", "1px solid #343c45"),
                ("text-align", "left"),
                ("white-space", "nowrap"),
            ],
        },
        {
            "selector": "tbody td",
            "props": [
                ("padding", "0.72rem 0.9rem"),
                ("border-bottom", "1px solid #242b33"),
                ("vertical-align", "middle"),
                ("background-color", "#000000"),
            ],
        },
        {
            "selector": "tbody tr:nth-child(even)",
            "props": [("background-color", "#151b22")],
        },
        {
            "selector": "tbody tr:hover",
            "props": [("background-color", "#202832")],
        },
    ]
    formats = {
        column: lambda value: format_brl(value) if pd.notna(value) else "—"
        for column in money_columns
        if column in frame.columns
    }
    formats.update(
        {
            column: (lambda value: f"{value:.2f}%" if pd.notna(value) else "—")
            for column in percentage_columns
            if column in frame.columns
        }
    )
    formats.update(
        {
            column: (lambda value: f"{value:,.8f}" if pd.notna(value) else "—")
            for column in quantity_columns
            if column in frame.columns
        }
    )
    return (
        frame.style.hide(axis="index")
        .format(formats, na_rep="—", escape="html")
        .set_table_styles(styles)
    )


def render_position_overview(calculation, positions):
    symbols = tuple(sorted(positions))
    live_prices, live_sources, quote_messages = fetch_live_prices(symbols)
    table = build_positions_table(positions, live_prices, live_sources)
    quoted = table[table["Valor atual (R$)"].notna()] if not table.empty else table

    st.markdown(
        '<div class="section-heading"><span class="section-kicker">CARTEIRA</span>'
        '<h2>Visão geral</h2><p>Posições atuais e desempenho estimado em reais.</p></div>',
        unsafe_allow_html=True,
    )
    if table.empty:
        with st.container(border=True):
            st.info("Ainda não há criptomoedas com saldo positivo no livro de transações.")
            st.caption(
                "Quando houver operações ou recompensas registradas, o resumo e os gráficos aparecerão aqui."
            )
        return

    current_value = float(quoted["Valor atual (R$)"].sum()) if not quoted.empty else 0.0
    quoted_cost = float(quoted["Investido (R$)"].sum()) if not quoted.empty else 0.0
    total_cost = float(table["Investido (R$)"].sum())
    unrealized = current_value - quoted_cost
    realized = sum(
        item["lucro_prejuizo"]
        for symbol, item in calculation["por_moeda"].items()
        if symbol.upper() not in {"BRL", "USD", "EUR", "JPY", "GBP"}
    )
    return_pct = unrealized / quoted_cost * 100 if quoted_cost > 0 else None
    missing_quotes = int(table["Valor atual (R$)"].isna().sum())

    st.caption(
        f"{len(table)} ativos · preços consultados em "
        f"{datetime.now():%d/%m/%Y às %H:%M} · CMP do histórico completo"
    )
    metrics = st.columns(4, gap="medium")
    metrics[0].metric(
        "Valor de mercado",
        format_brl(current_value) if not quoted.empty else "Sem cotação",
    )
    metrics[1].metric("Custo das posições", format_brl(total_cost))
    metrics[2].metric(
        "Resultado em aberto",
        format_brl(unrealized) if not quoted.empty else "Sem cotação",
        f"{return_pct:+.2f}%" if return_pct is not None else None,
    )
    metrics[3].metric("Resultado realizado", format_brl(realized))

    if missing_quotes:
        st.warning(
            f"{missing_quotes} ativo(s) sem cotação atual. Valor de mercado e resultado "
            "em aberto consideram somente ativos com par direto BRL na Binance."
        )
    if quote_messages and len(live_prices) < len(symbols):
        with st.expander("Detalhes da atualização de preços"):
            for message in quote_messages:
                st.caption(message)
    if calculation["alertas"]:
        with st.expander(
            f"Avisos do cálculo do livro ({len(calculation['alertas'])})",
            expanded=False,
        ):
            st.caption(
                "Avisos produzidos pelo cálculo CMP compartilhado com o app fiscal."
            )
            for message in calculation["alertas"][:20]:
                st.write(f"- {message}")

    chart_left, chart_right = st.columns([1, 1.45], gap="medium")
    with chart_left:
        with st.container(border=True):
            st.markdown("#### Alocação por custo")
            basis = table[table["Investido (R$)"] > 0][["Moeda", "Investido (R$)"]].copy()
            if not basis.empty:
                pie = (
                    alt.Chart(basis)
                    .mark_arc(innerRadius=74, outerRadius=118, cornerRadius=4)
                    .encode(
                        theta=alt.Theta("Investido (R$):Q", stack=True),
                        color=alt.Color(
                            "Moeda:N",
                            scale=alt.Scale(scheme="tableau20"),
                            legend=alt.Legend(title=None, orient="bottom", columns=3),
                        ),
                        tooltip=[
                            alt.Tooltip("Moeda:N", title="Ativo"),
                            alt.Tooltip(
                                "Investido (R$):Q",
                                title="Custo remanescente",
                                format=",.2f",
                            ),
                        ],
                    )
                    .properties(height=380)
                    .configure_view(stroke=None)
                    .configure(background="#000000")
                    .configure_legend(
                        labelColor="#d1d5db",
                        titleColor="#d1d5db",
                        labelFontSize=11,
                    )
                )
                st.altair_chart(pie, width="stretch")
                st.caption("Distribuição do custo remanescente, incluindo ativos sem cotação.")
            else:
                st.info("Não há custo de aquisição positivo para distribuir.")

    with chart_right:
        with st.container(border=True):
            if not quoted.empty:
                st.markdown("#### Custo investido x valor atual")
                chart_data = quoted[["Moeda", "Investido (R$)", "Valor atual (R$)"]].melt(
                    id_vars="Moeda", var_name="Série", value_name="Valor (R$)"
                )
                bars = (
                    alt.Chart(chart_data)
                    .mark_bar(cornerRadiusEnd=4, height=13)
                    .encode(
                        x=alt.X(
                            "Valor (R$):Q",
                            axis=alt.Axis(format="~s", title=None, gridColor="#27313d"),
                        ),
                        y=alt.Y(
                            "Moeda:N",
                            sort="-x",
                            title=None,
                            axis=alt.Axis(labelFontSize=12),
                        ),
                        color=alt.Color(
                            "Série:N",
                            scale=alt.Scale(
                                domain=["Investido (R$)", "Valor atual (R$)"],
                                range=["#596579", "#f0b90b"],
                            ),
                            legend=alt.Legend(title=None, orient="top"),
                        ),
                        yOffset="Série:N",
                        tooltip=[
                            alt.Tooltip("Moeda:N", title="Ativo"),
                            alt.Tooltip("Série:N"),
                            alt.Tooltip("Valor (R$):Q", format=",.2f"),
                        ],
                    )
                    .properties(height=max(260, len(quoted) * 38))
                    .configure_view(stroke=None)
                    .configure(background="#000000")
                    .configure_axis(
                        labelColor="#cbd5e1",
                        titleColor="#94a3b8",
                        gridColor="#27313d",
                    )
                    .configure_legend(labelColor="#cbd5e1")
                )
                st.altair_chart(bars, width="stretch")
            else:
                st.markdown("#### Valor de mercado")
                st.info(
                    "Sem cotações disponíveis. O custo investido continua visível "
                    "na alocação à esquerda."
                )

    with st.container(border=True):
        st.markdown("#### Ativos em carteira")
        st.table(
            style_data_table(
                table,
                money_columns=(
                    "Preço atual (R$)",
                    "Investido (R$)",
                    "Valor atual (R$)",
                    "Lucro/prejuízo (R$)",
                ),
                percentage_columns=(
                    "Retorno (%)",
                    "Peso atual (%)",
                    "Peso no custo (%)",
                ),
                quantity_columns=("Quantidade",),
            ),
            width="stretch",
        )
    with st.expander("Como os valores são calculados"):
        st.caption(
            "O custo das posições usa o CMP do app fiscal após vendas, permutas e "
            "transferências; recompensas de staking entram com custo zero. O resultado "
            "em aberto considera apenas ativos com preço direto MOEDABRL da Binance, "
            "sem conversão via USDT nem preço salvo como fallback. O valor de mercado "
            "é um subtotal das posições cotadas e não inclui moedas fiduciárias."
        )


def render():
    st.markdown(
        """
        <style>
        :root { color-scheme: dark; }
        html, body, [data-testid="stAppViewContainer"], .stApp {
            background: #000 !important; color: #eaecef;
        }
        [data-testid="stHeader"], [data-testid="stToolbar"] { display: none; }
        .block-container { max-width: 1480px; padding-top: 0 !important; padding-bottom: 3rem; }
        div[class*="st-key-app-refresh-control"] {
            position: fixed; top: 8px; right: 16px; z-index: 1000; width: auto;
        }
        [data-testid="stSidebar"] { background: #050505; border-right: 1px solid #202020; }
        .page-heading { display: flex; align-items: flex-end; justify-content: space-between;
            border-bottom: 1px solid #202020; padding: .25rem 0 1.05rem; margin-bottom: 1.15rem; }
        .page-heading h1 { color: #f5f6f7; font-size: 1.65rem; font-weight: 650;
            letter-spacing: -.025em; margin: 0; }
        .page-heading p { color: #929aa3; margin: .25rem 0 0; font-size: .9rem; }
        .section-heading { margin: .2rem 0 .8rem; }
        .section-heading h2 { color: #f5f6f7; font-size: 1.3rem; font-weight: 620;
            letter-spacing: -.015em; margin: .12rem 0 .1rem; }
        .section-heading p { color: #8d969f; margin: 0; font-size: .86rem; }
        .section-kicker { color: #f0b90b; font-size: .66rem; font-weight: 750;
            letter-spacing: .13em; }
        h3, h4 { color: #eaecef; }
        [data-testid="stMetric"] { background: #000; border: 1px solid #202020;
            padding: .95rem 1rem; border-radius: 10px; min-height: 112px; }
        [data-testid="stMetricLabel"] p { color: #929aa3; font-size: .8rem; }
        [data-testid="stMetricValue"] { color: #f5f6f7; font-weight: 650; }
        [data-testid="stMetricDelta"] { font-size: .8rem; }
        [data-testid="stMetricDelta"] svg { display: none; }
        [data-testid="stVerticalBlockBorderWrapper"] > div { border-color: #202020 !important;
            border-radius: 10px !important; background: #000 !important; }
        [data-testid="stTable"] { overflow-x: auto; }
        [data-testid="stTable"] table { background: #000 !important; color: #eaecef !important; }
        [data-testid="stTable"] th { background: #050505 !important; color: #aeb7c2 !important; }
        [data-testid="stTable"] td { background: #000 !important; color: #eaecef !important; }
        [data-testid="stDataFrame"] { border: 1px solid #202020; border-radius: 8px; overflow: hidden; }
        [data-testid="stWidgetLabel"] p { color: #c4c9cf; font-size: .82rem; }
        [data-testid="stDateInput"] input, [data-testid="stSelectbox"] [data-baseweb="select"] > div {
            background: #000; border-color: #303030; }
        button[kind="primary"] { background: #f0b90b !important; color: #111 !important;
            border: 0 !important; font-weight: 650 !important; }
        button[kind="primary"]:hover { background: #ffd43b !important; }
        [data-testid="stAlert"] { border-radius: 8px; }
        hr { border-color: #202020; }
        @media (max-width: 800px) {
            .block-container { padding: .8rem .7rem 2rem; }
            .page-heading { align-items: center; }
            .page-heading h1 { font-size: 1.25rem; }
            .page-heading p { font-size: .78rem; }
            .section-heading h2 { font-size: 1.12rem; }
            [data-testid="stMetric"] { min-height: 82px; padding: .65rem; }
            [data-testid="stMetricValue"] { font-size: 1.15rem; }
            [data-testid="stMetricLabel"] p { font-size: .72rem; }
            [data-testid="stDataFrame"] { overflow-x: auto; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    apply_mobile_layout()

    heading, _ = st.columns([8, 1.5], vertical_alignment="center")
    if not is_embedded():
        with heading:
            st.markdown(
                '<div class="page-heading"><div><h1>Carteira cripto</h1>'
                '<p>Posições, desempenho e movimentações em um só lugar.</p></div></div>',
                unsafe_allow_html=True,
            )
    with st.container(key="app-refresh-control"):
        if st.button("↻", help="Atualizar dados da carteira"):
            st.cache_data.clear()
            st.rerun()

    refresh_on_csv_change(
        (TRANSACTIONS_PATH, STAKINGS_PATH),
        "portfolio",
    )

    with st.spinner("Carregando carteira e consultando cotações..."):
        try:
            transactions = load_transactions()
            stakings = load_stakings()
            calculation, positions = calculate_positions(transactions, stakings)
        except (FileNotFoundError, ValueError) as exc:
            st.error(str(exc))
            st.info(
                "O dashboard lê transactions.csv e stakings.csv sem modificar esses arquivos. "
                "Corrija a origem no app fiscal e atualize esta página."
            )
            st.stop()

        render_position_overview(calculation, positions)

    today = date.today()
    transaction_dates = pd.to_datetime(
        transactions["Data"], dayfirst=True, errors="coerce"
    )
    first_transaction = transaction_dates.min()
    earliest_date = (
        min(first_transaction.date(), today)
        if pd.notna(first_transaction)
        else today
    )

    st.divider()
    st.markdown(
        '<div class="section-heading"><span class="section-kicker">HISTÓRICO</span>'
        '<h2>Movimentações e aportes</h2>'
        '<p>Explore as operações registradas e os aportes por período.</p></div>',
        unsafe_allow_html=True,
    )
    with st.container(border=True):
        period_start_col, period_end_col, chart_year_col = st.columns([1, 1, 1])
        with period_start_col:
            period_start = st.date_input(
                "Data inicial",
                value=earliest_date,
                min_value=earliest_date,
                max_value=today,
                key="portfolio_period_start",
            )
        with period_end_col:
            period_end = st.date_input(
                "Data final",
                value=today,
                min_value=earliest_date,
                max_value=today,
                key="portfolio_period_end",
            )
        available_years = sorted(
            set(transaction_dates.dropna().dt.year.astype(int).tolist()) | {today.year}
        )
        with chart_year_col:
            chart_year = st.selectbox(
                "Ano do gráfico de aportes",
                available_years,
                index=available_years.index(today.year),
                key="portfolio_contributions_year",
            )

    if period_start > period_end:
        st.error("A data inicial deve ser anterior ou igual à data final.")
    else:
        period_transactions = filter_transactions_by_period(
            transactions, period_start, period_end
        )
        period_contributions = build_monthly_contributions(
            transactions, period_start, period_end
        )
        purchases = period_contributions["Aportes (R$)"].sum()
        sale_proceeds = period_transactions.loc[
            period_transactions["Tipo"].str.strip().str.casefold().eq(
                "venda - entrada"
            )
            & period_transactions["Moeda"].str.strip().str.upper().eq("BRL"),
            "Investimento",
        ].abs().sum()
        period_metrics = st.columns(3)
        period_metrics[0].metric(
            "Movimentações registradas", f"{len(period_transactions):,}"
        )
        period_metrics[1].metric("Compras registradas", format_brl(float(purchases)))
        period_metrics[2].metric("Vendas recebidas", format_brl(float(sale_proceeds)))

        year_contributions = build_monthly_contributions(
            transactions, date(chart_year, 1, 1), date(chart_year, 12, 31)
        )
        month_labels = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
                        "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
        chart_data = year_contributions.assign(
            Mês=year_contributions["Mês"].dt.month.map(
                dict(enumerate(month_labels, start=1))
            )
        )
        contributions_chart = (
            alt.Chart(chart_data)
            .mark_bar(cornerRadiusEnd=4)
            .encode(
                x=alt.X(
                    "Mês:N",
                    sort=month_labels,
                    axis=alt.Axis(title=None, labelColor="#cbd5e1"),
                ),
                y=alt.Y(
                    "Aportes (R$):Q",
                    axis=alt.Axis(
                        format="~s",
                        title=None,
                        labelColor="#9aa3ad",
                        gridColor="#27313d",
                    ),
                ),
                color=alt.value("#f0b90b"),
                tooltip=[
                    alt.Tooltip("Mês:N", title="Mês"),
                    alt.Tooltip("Aportes (R$):Q", title="Aportes", format=",.2f"),
                ],
            )
            .properties(height=320)
            .configure_view(stroke=None)
            .configure(background="#000000")
        )
        with st.container(border=True):
            st.markdown(
                f"#### Aportes por mês "
                f"<span style='color:#929aa3;font-size:.8rem'>· {chart_year}</span>",
                unsafe_allow_html=True,
            )
            st.altair_chart(contributions_chart, width="stretch")

        if period_transactions.empty:
            st.info("Nenhuma movimentação registrada nesse intervalo.")
        else:
            activity_columns = [
                column
                for column in (
                    "Data",
                    "Tipo",
                    "Moeda",
                    "Quantidade",
                    "Investimento",
                    "Corretora",
                )
                if column in period_transactions
            ]
            sorted_period_transactions = period_transactions.assign(
                _sort_date=pd.to_datetime(
                    period_transactions["Data"], dayfirst=True, errors="coerce"
                )
            ).sort_values("_sort_date", ascending=False)
            with st.container(border=True):
                st.markdown("#### Operações no período")
                st.table(
                    style_data_table(
                        sorted_period_transactions[activity_columns],
                        money_columns=("Investimento",),
                        quantity_columns=("Quantidade",),
                    ),
                    width="stretch",
                )
    with st.expander("Sobre o histórico e os aportes"):
        st.caption(
            "O intervalo filtra as movimentações registradas. O arquivo de preços históricos "
            "disponível é esparso e usa cotações USD/USDT, por isso não permite reconstruir "
            "valores históricos da carteira em BRL. Os indicadores e a tabela da carteira "
            "principal continuam mostrando a posição atual, calculada pelo CMP de todo o histórico. "
            "O gráfico mostra Jan–Dez do ano selecionado, independentemente do intervalo "
            "de datas acima; meses sem aportes aparecem com R$ 0,00. Ele soma somente saídas "
            "BRL registradas como “Compra - Saída”; compras sem desembolso BRL explícito e "
            "vendas/transferências ficam fora, sem conversão estimada."
        )


if __name__ == "__main__":
    render()
