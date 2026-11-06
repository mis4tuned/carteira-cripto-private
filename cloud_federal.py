"""Painel independente dos relatórios para a Receita Federal."""

import json
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from utils.csv_sync import refresh_on_csv_change
from utils.mobile_layout import apply_mobile_layout, configure_page, is_embedded
from utils.analise_fiscal import (
    LIMITE_ISENCAO,
    gerar_relatorio_fiscal_completo,
    get_limite_in1888,
    get_ptax_reference_date,
)
from utils.receita_federal import (
    exportar_excel,
    exportar_pdf,
    gerar_relatorio_receita_federal,
    gerar_relatorios_por_corretora,
)
from utils.gcap_nacional import (
    exportar_planilhas_gcap_nacional,
    exportar_planilha_rendimento_isento_nacional,
    gerar_relatorio_gcap_nacional,
)


ROOT = Path(__file__).resolve().parent
TRANSACTIONS_PATH = ROOT / "transactions.csv"
STAKINGS_PATH = ROOT / "stakings.csv"
PRICES_PATH = ROOT / "precos_atuais.json"
SUMMARIES_PATH = ROOT / "summaries.json"
EXCHANGES_PATH = ROOT / "corretoras.json"
TRANSACTION_COLUMNS = [
    "Data", "Tipo", "Moeda", "Quantidade", "Preço", "Investimento",
    "Taxa Quantidade", "Taxa Moeda", "Corretora",
]
ECAC_COLUMNS = [
    "TipoOperacao", "OperacaoData", "OperacaoTaxasValor",
    "CriptoativoRecebidoSimbolo", "CriptoativoRecebidoQuantidade",
    "CriptoativoEntregueSimbolo", "CriptoativoEntregueQuantidade",
    "ExchangeExteriorNome", "ExchangeExteriorURL", "ExchangeExteriorPais",
]
_PTAX_CACHE = {}

configure_page(
    page_title="Receita Federal",
    page_icon="📋",
    layout="wide",
)
st.markdown(
    """
    <style>
    [data-testid="stHeader"], [data-testid="stToolbar"] { display: none; }
    [data-testid="stMainBlockContainer"] { padding-top: 0 !important; }
    [data-testid="stMainBlockContainer"] h1 { margin-top: 0 !important; }
    div[class*="st-key-app-refresh-control"] {
        position: fixed;
        top: 8px;
        right: 16px;
        z-index: 1000;
        width: auto;
    }
    </style>
    """,
    unsafe_allow_html=True,
)
apply_mobile_layout()


def _signature(path: Path):
    try:
        stat = path.stat()
        return str(path), stat.st_size, stat.st_mtime_ns
    except OSError:
        return str(path), None, None


@st.cache_data(show_spinner=False)
def _read_csv(path: str, size, modified_ns):
    if size is None:
        return pd.DataFrame()
    return pd.read_csv(path)


@st.cache_data(show_spinner=False)
def _read_json(path: str, size, modified_ns, default):
    if size is None:
        return default
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def _load_inputs():
    tx_path, tx_size, tx_modified = _signature(TRANSACTIONS_PATH)
    if tx_size is None:
        raise FileNotFoundError(f"Arquivo de transações não encontrado: {TRANSACTIONS_PATH}")
    transactions = _read_csv(tx_path, tx_size, tx_modified)
    for column in TRANSACTION_COLUMNS:
        if column not in transactions.columns:
            transactions[column] = "Binance" if column == "Corretora" else (
                0.0 if column in {"Quantidade", "Preço", "Investimento", "Taxa Quantidade"}
                else ""
            )
    transactions["Corretora"] = (
        transactions["Corretora"].fillna("Binance").astype(str).str.strip()
    )
    transactions["Moeda"] = (
        transactions["Moeda"].fillna("").astype(str).str.strip().str.upper()
    )
    transactions["Tipo"] = transactions["Tipo"].fillna("").astype(str).str.strip()
    for column in ("Quantidade", "Preço", "Investimento", "Taxa Quantidade"):
        transactions[column] = pd.to_numeric(
            transactions[column], errors="coerce"
        ).fillna(0.0)

    sk_path, sk_size, sk_modified = _signature(STAKINGS_PATH)
    stakings = _read_csv(sk_path, sk_size, sk_modified)
    if stakings.empty:
        stakings = pd.DataFrame(
            columns=["data", "moeda", "quantidade", "preco_usd", "valor_brl", "corretora"]
        )
    for column, default in (
        ("data", ""), ("moeda", ""), ("quantidade", 0.0),
        ("preco_usd", 0.0), ("valor_brl", 0.0), ("corretora", "Binance"),
    ):
        if column not in stakings.columns:
            stakings[column] = default
    stakings["corretora"] = (
        stakings["corretora"].fillna("Binance").astype(str).str.strip()
    )

    prices_path, prices_size, prices_modified = _signature(PRICES_PATH)
    prices = _read_json(prices_path, prices_size, prices_modified, {})
    if not isinstance(prices, dict):
        raise ValueError("precos_atuais.json precisa conter um objeto JSON.")
    summaries_path, summaries_size, summaries_modified = _signature(SUMMARIES_PATH)
    summaries = _read_json(summaries_path, summaries_size, summaries_modified, [])
    if not isinstance(summaries, list):
        raise ValueError("summaries.json precisa conter uma lista.")
    exchanges_path, exchanges_size, exchanges_modified = _signature(EXCHANGES_PATH)
    exchange_config = _read_json(
        exchanges_path, exchanges_size, exchanges_modified, {"corretoras": []}
    )
    if not isinstance(exchange_config, dict):
        raise ValueError("corretoras.json precisa conter um objeto JSON.")
    return transactions, stakings, prices, summaries, exchange_config.get("corretoras", [])


def _years(transactions):
    dates = pd.to_datetime(
        transactions["Data"], format="%d/%m/%Y %H:%M", errors="coerce"
    )
    return sorted(dates.dt.year.dropna().astype(int).unique().tolist(), reverse=True)


@st.cache_data(show_spinner=False)
def _report_inputs(transactions, stakings, prices, exchanges, year, rate):
    return gerar_relatorio_receita_federal(
        transactions,
        rate,
        prices,
        stakings_df=stakings,
        ano_referencia=year,
        corretoras_info=exchanges,
    )


def _download_report(relatorio, year, label, key_prefix, include_pdf=False):
    col_excel, col_pdf = st.columns(2) if include_pdf else (st.container(), None)
    with col_excel:
        if st.button("📊 Gerar Excel (XLSX)", key=f"{key_prefix}_excel", width="stretch"):
            try:
                with tempfile.TemporaryDirectory() as temp_dir:
                    output_path = Path(temp_dir) / f"Receita_Federal_{label}_{year}.xlsx"
                    exportar_excel(relatorio, str(output_path))
                    st.session_state[f"{key_prefix}_xlsx"] = output_path.read_bytes()
                st.success("Arquivo Excel gerado.")
            except Exception as error:
                st.error(f"Não foi possível gerar o Excel: {error}")
        if f"{key_prefix}_xlsx" in st.session_state:
            st.download_button(
                "✅ Download Excel",
                st.session_state[f"{key_prefix}_xlsx"],
                file_name=f"Receita_Federal_{label}_{year}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"{key_prefix}_download_xlsx",
                width="stretch",
            )

    if include_pdf:
        with col_pdf:
            if st.button("📄 Gerar PDF", key=f"{key_prefix}_pdf", width="stretch"):
                try:
                    with tempfile.TemporaryDirectory() as temp_dir:
                        output_path = Path(temp_dir) / f"Receita_Federal_{label}_{year}.pdf"
                        generated_path = exportar_pdf(relatorio, str(output_path))
                        if generated_path and Path(generated_path).exists():
                            st.session_state[f"{key_prefix}_pdf_data"] = Path(
                                generated_path
                            ).read_bytes()
                        else:
                            st.session_state.pop(f"{key_prefix}_pdf_data", None)
                            st.warning("PDF indisponível. Verifique a instalação do reportlab.")
                except Exception as error:
                    st.error(f"Não foi possível gerar o PDF: {error}")
            if f"{key_prefix}_pdf_data" in st.session_state:
                st.download_button(
                    "✅ Download PDF",
                    st.session_state[f"{key_prefix}_pdf_data"],
                    file_name=f"Receita_Federal_{label}_{year}.pdf",
                    mime="application/pdf",
                    key=f"{key_prefix}_download_pdf",
                    width="stretch",
                )


def _show_report_summary(report, year, include_location):
    previous_year = year - 1
    columns = st.columns(5 if include_location else 4)
    if include_location:
        columns[0].metric(
            "📅 Período", f"{report['periodo']} (Decl. {report['declaracao']})"
        )
        columns[1].metric("💎 Total de Moedas", report["total_moedas"])
        columns[2].metric(
            f"📊 Valor 31/12/{previous_year}",
            f"R$ {report['valor_total_inicio']:,.2f}",
        )
        columns[3].metric(
            f"📊 Valor 31/12/{year}",
            f"R$ {report['valor_total_fim']:,.2f}",
        )
        color = "🟢" if report["rendimento_total"] >= 0 else "🔴"
        columns[4].metric(
            f"{color} Rendimento Total", f"R$ {report['rendimento_total']:,.2f}"
        )
    else:
        columns[0].metric("💎 Moedas", report["total_moedas"])
        columns[1].metric(
            f"📊 Valor 31/12/{previous_year}",
            f"R$ {report['valor_total_inicio']:,.2f}",
        )
        columns[2].metric(
            f"📊 Valor 31/12/{year}",
            f"R$ {report['valor_total_fim']:,.2f}",
        )
        color = "🟢" if report["rendimento_total"] >= 0 else "🔴"
        columns[3].metric(
            f"{color} Rendimento Total", f"R$ {report['rendimento_total']:,.2f}"
        )


def _show_report_table(report, year, include_location):
    previous_year = year - 1
    quantity_start = f"Qtd 31/12/{previous_year}"
    value_start = f"Valor 31/12/{previous_year} (R$)"
    quantity_end = f"Qtd 31/12/{year}"
    value_end = f"Valor 31/12/{year} (R$)"
    columns = [
        "Ticker", "Tipo", "Código",
    ]
    if include_location:
        columns.extend(["Localização", "Autocustódia"])
    columns.extend([
        "CMP (R$)", quantity_start, value_start, quantity_end, value_end,
        "Rendimento (R$)", "Rendimento (%)",
    ])
    report_rows = report.get("moedas", [])
    if not report_rows:
        st.info("Nenhum ativo encontrado para este período.")
        return
    table = pd.DataFrame(report_rows)[columns].copy()
    st.dataframe(
        table.style.format({
            "CMP (R$)": "{:.2f}",
            quantity_start: "{:.8f}",
            value_start: "R$ {:.2f}",
            quantity_end: "{:.8f}",
            value_end: "R$ {:.2f}",
            "Rendimento (R$)": "R$ {:.2f}",
            "Rendimento (%)": "{:.2f}%",
        }),
        width="stretch",
    )
    if include_location:
        st.subheader("📝 Discriminação Detalhada por Moeda")
        for row in report_rows:
            with st.expander(f"{row['Ticker']} - {row['Tipo']}"):
                cols = st.columns(4)
                cols[0].write(f"**Código RF:** {row['Código']}")
                cols[0].write(f"**Localização:** {row['Localização']}")
                cols[0].write(f"**Autocustódia:** {row['Autocustódia']}")
                cols[1].write(f"**CMP (R$):** R$ {row['CMP (R$)']:,.2f}")
                cols[1].write(f"**31/12/{previous_year}:**")
                cols[1].write(f"Quantidade: {row[quantity_start]:.8f}")
                cols[1].write(f"Valor: R$ {row[value_start]:,.2f}")
                cols[2].write(f"**31/12/{year}:**")
                cols[2].write(f"Quantidade: {row[quantity_end]:.8f}")
                cols[2].write(f"Valor: R$ {row[value_end]:,.2f}")
                cols[3].write(
                    f"**Rendimento:** R$ {row['Rendimento (R$)']:,.2f} "
                    f"({row['Rendimento (%)']:.2f}%)"
                )
                st.write("**Discriminação para RF:**")
                st.code(row["Discriminação"], language="text")


def _exchange_details(name, exchange_config):
    lowered = str(name or "").strip().lower()
    if "binance" in lowered:
        return "Binance", "https://www.binance.com", "Ilhas Cayman"
    if "okx" in lowered:
        return "OKX", "https://www.okx.com", "Ilhas Cayman"
    if "coinbase" in lowered:
        return "Coinbase", "https://www.coinbase.com", "Estados Unidos"
    for item in exchange_config:
        if str(item.get("nome", "")).strip().lower() == lowered:
            country = item.get("pais", "") or ""
            if item.get("nacionalidade") == "Nacional" and not country:
                country = "Brasil"
            return str(name).strip(), item.get("site", "") or "", country
    return str(name).strip(), "", ""


def _summary_rate(date_text, summaries):
    for summary in summaries:
        if summary.get("timestamp") == date_text and summary.get("usd_brl_rate"):
            try:
                return float(summary["usd_brl_rate"])
            except (TypeError, ValueError):
                continue
    return None


def _ptax_rate(date):
    date_text = date.strftime("%Y-%m-%d")
    if date_text in _PTAX_CACHE:
        return _PTAX_CACHE[date_text]
    endpoint = "https://dadosabertos.bcb.gov.br/api/3/action/datastore_search"
    for offset in range(8):
        candidate = date - pd.Timedelta(days=offset)
        candidate_text = candidate.strftime("%Y-%m-%d")
        if candidate_text in _PTAX_CACHE:
            _PTAX_CACHE[date_text] = _PTAX_CACHE[candidate_text]
            return _PTAX_CACHE[date_text]
        try:
            response = requests.get(
                endpoint,
                params={
                    "resource_id": "1",
                    "filters": json.dumps({"dataHoraCotacao": candidate_text}),
                    "fields": "cotacaoVenda",
                },
                timeout=10,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError):
            continue
        records = payload.get("result", {}).get("records", [])
        if payload.get("success") and records:
            rate = float(records[0]["cotacaoVenda"])
            _PTAX_CACHE[candidate_text] = rate
            _PTAX_CACHE[date_text] = rate
            return rate
    _PTAX_CACHE[date_text] = 5.0
    return 5.0


def _operation_fee_brl(group, summaries):
    quantity = float(group["Taxa Quantidade"].iloc[0] or 0.0)
    currency = str(group["Taxa Moeda"].iloc[0] or "").upper()
    if quantity <= 0 or not currency:
        return 0.0
    if currency == "BRL":
        return abs(quantity)
    transaction_date = group["Data_DT"].iloc[0]
    rate = _summary_rate(group["Data"].iloc[0], summaries)
    if rate is None:
        rate = _ptax_rate(get_ptax_reference_date(transaction_date))
    return abs(quantity) * rate


@st.cache_data(show_spinner=False)
def _ecac_rows(transactions, exchange_config, summaries, month=None):
    all_rows = transactions[
        transactions["Tipo"].str.contains("Permuta|Compra|Venda", case=False, na=False)
    ].copy()
    all_rows["Data_DT"] = pd.to_datetime(
        all_rows["Data"], format="%d/%m/%Y %H:%M", errors="coerce"
    )
    all_rows = all_rows.dropna(subset=["Data_DT"])
    all_rows["Month"] = all_rows["Data_DT"].dt.strftime("%Y-%m")
    if month:
        all_rows = all_rows[all_rows["Month"] == month]
    output = []

    swaps = all_rows[
        all_rows["Tipo"].str.contains("Permuta", case=False, na=False)
    ]
    for (_, exchange), group in swaps.groupby(["Data", "Corretora"]):
        incoming = group[group["Tipo"].str.contains("Entrada", case=False, na=False)]
        outgoing = group[group["Tipo"].str.contains("Saída", case=False, na=False)]
        if incoming.empty or outgoing.empty:
            continue
        received, delivered = incoming.iloc[0], outgoing.iloc[0]
        name, url, country = _exchange_details(exchange, exchange_config)
        output.append({
            "TipoOperacao": "Permuta",
            "OperacaoData": received["Data"],
            "OperacaoTaxasValor": round(_operation_fee_brl(group, summaries), 2),
            "CriptoativoRecebidoSimbolo": received["Moeda"],
            "CriptoativoRecebidoQuantidade": abs(float(received["Quantidade"])),
            "CriptoativoEntregueSimbolo": delivered["Moeda"],
            "CriptoativoEntregueQuantidade": abs(float(delivered["Quantidade"])),
            "ExchangeExteriorNome": name,
            "ExchangeExteriorURL": url,
            "ExchangeExteriorPais": country,
        })

    for operation in ("Compra", "Venda"):
        rows = all_rows[
            all_rows["Tipo"].str.contains(operation, case=False, na=False)
        ]
        for _, row in rows.iterrows():
            symbol = str(row.get("Moeda", "") or "").upper()
            if symbol == "BRL":
                continue
            name, url, country = _exchange_details(
                row.get("Corretora", "Binance"), exchange_config
            )
            fee_value = (
                abs(float(row["Taxa Quantidade"] or 0.0))
                * abs(float(row["Investimento"] or 0.0))
                if str(row.get("Taxa Moeda", "")).upper() == symbol
                else 0.0
            )
            quantity = abs(float(row["Quantidade"] or 0.0))
            investment = abs(float(row["Investimento"] or 0.0))
            is_buy = operation == "Compra"
            output.append({
                "TipoOperacao": operation,
                "OperacaoData": row["Data"],
                "OperacaoTaxasValor": round(fee_value, 2),
                "CriptoativoRecebidoSimbolo": symbol if is_buy else "BRL",
                "CriptoativoRecebidoQuantidade": quantity if is_buy else investment,
                "CriptoativoEntregueSimbolo": "BRL" if is_buy else symbol,
                "CriptoativoEntregueQuantidade": investment if is_buy else quantity,
                "ExchangeExteriorNome": name,
                "ExchangeExteriorURL": url,
                "ExchangeExteriorPais": country,
            })
    return output


def _render_consolidated(transactions, stakings, prices, exchange_config, years):
    st.subheader("Declaração Consolidada - Todas as Corretoras")
    st.info(
        "Relatório consolidado de todas as corretoras. Cada moeda é listada "
        "separadamente por corretora, mantendo os saldos independentes por custódia."
    )
    if transactions.empty:
        st.warning("Nenhuma transação registrada. Adicione lançamentos para gerar o relatório.")
        return
    year_col, _, rate_col = st.columns([2, 1, 1])
    with year_col:
        year = st.selectbox(
            "📅 Ano-calendário", years, key="rf_year_consolidated",
            format_func=lambda value: f"{value} (Declaração {value + 1})",
        )
    with rate_col:
        rate = st.number_input(
            "R$/USD", value=5.0, min_value=0.1, format="%.4f",
            key="rf_usd_brl_consolidated",
        )
    st.divider()
    try:
        with st.spinner(f"Gerando relatório consolidado de {year}..."):
            report = _report_inputs(
                transactions, stakings, prices, exchange_config, year, rate
            )
        st.subheader("📊 Resumo da Declaração")
        _show_report_summary(report, year, include_location=True)
        st.divider()
        st.subheader("💼 Informações por Moeda (Formato Receita Federal)")
        _show_report_table(report, year, include_location=True)
        st.divider()
        st.subheader("📥 Gerar Arquivos para Download")
        _download_report(report, year, "Consolidado", "rf_consolidated", include_pdf=True)
    except Exception as error:
        st.error(f"Não foi possível gerar o relatório consolidado: {error}")


def _render_by_exchange(transactions, stakings, prices, exchange_config, years):
    st.subheader("Relatórios Individuais por Corretora")
    st.info(
        "Gere relatórios separados por corretora. Os CMPs são calculados "
        "independentemente para cada custódia."
    )
    if transactions.empty:
        st.warning("Nenhuma transação registrada.")
        return
    year_col, _, rate_col = st.columns([2, 1, 1])
    with year_col:
        year = st.selectbox(
            "📅 Ano-calendário", years, key="rf_year_exchange",
            format_func=lambda value: f"{value} (Declaração {value + 1})",
        )
    with rate_col:
        rate = st.number_input(
            "R$/USD", value=5.0, min_value=0.1, format="%.4f",
            key="rf_usd_brl_exchange",
        )
    st.divider()
    try:
        with st.spinner(f"Gerando relatórios por corretora de {year}..."):
            reports = gerar_relatorios_por_corretora(
                transactions,
                rate,
                prices,
                stakings_df=stakings,
                ano_referencia=year,
                corretoras_info=exchange_config,
            )
        if not reports:
            st.warning("Nenhum relatório pôde ser gerado.")
            return
        tabs = st.tabs([f"🏦 {name}" for name in reports])
        for tab, (name, report) in zip(tabs, reports.items()):
            with tab:
                st.subheader(f"Relatório - {name}")
                _show_report_summary(report, year, include_location=False)
                st.divider()
                if report.get("moedas"):
                    _show_report_table(report, year, include_location=False)
                    _download_report(
                        report, year, name, f"rf_exchange_{name}", include_pdf=False
                    )
                else:
                    st.info(f"Nenhuma moeda com saldo em {name}.")
    except Exception as error:
        st.error(f"Não foi possível gerar os relatórios por corretora: {error}")


@st.cache_data(show_spinner=False)
def _tax_exemption_report(transactions):
    return gerar_relatorio_fiscal_completo(transactions)


def _render_exemption(transactions):
    st.subheader("💰 Análise de Isenção (Lei nº 11.033/2004)")
    st.info(
        f"Referência usada pelo relatório: limite mensal de R$ {LIMITE_ISENCAO:,.2f}. "
        "A análise é informativa; confira o enquadramento e as regras aplicáveis "
        "à sua situação antes de declarar."
    )
    if transactions.empty:
        st.warning("Nenhuma transação registrada.")
        return
    try:
        with st.spinner("Analisando vendas e transferências..."):
            report = _tax_exemption_report(transactions)
        monthly_sales = report["vendas_por_mes"]
        transfers_sales = report["transferencias_vs_vendas"]
        st.subheader("📊 Resumo Executivo")
        columns = st.columns(4)
        columns[0].metric("💰 Total Isento", f"R$ {monthly_sales['total_isencoes']:,.2f}")
        columns[1].metric("📌 IR Devido", f"R$ {monthly_sales['total_tributos']:,.2f}")
        columns[2].metric("💸 Economia Potencial", f"R$ {monthly_sales['economia']:,.2f}")
        columns[3].metric("📅 Limite/Mês", f"R$ {LIMITE_ISENCAO:,.2f}")
        st.divider()
        st.subheader("📅 Vendas por Mês")
        if monthly_sales["detalhes"]:
            sales = pd.DataFrame(monthly_sales["detalhes"])
            st.dataframe(
                sales.style.format({
                    "Total Vendido": "R$ {:.2f}",
                    "Isenção (R$)": "R$ {:.2f}",
                    "Base Tributável": "R$ {:.2f}",
                    "IR Devido (15%)": "R$ {:.2f}",
                }),
                width="stretch",
            )
        else:
            st.info("Nenhuma venda registrada no período.")
        st.divider()
        st.subheader("📤 Transferências e Vendas por Moeda")
        details = transfers_sales.get("analise", [])
        if details:
            comparison = pd.DataFrame(details).drop(
                columns=["Recomendação"], errors="ignore"
            )
            st.dataframe(
                comparison.style.format({
                    "Qtd Transferida": "{:.8f}",
                    "Qtd Vendida": "{:.8f}",
                    "Valor Vendido": "R$ {:.2f}",
                }),
                width="stretch",
            )
            st.caption(
                "Transferências entre carteiras próprias não substituem a apuração "
                "ou declaração correta das operações."
            )
        else:
            st.info("Nenhuma transferência ou venda registrada.")
    except Exception as error:
        st.error(f"Não foi possível gerar a análise fiscal: {error}")


def _render_gcap_nacional(transactions, exchange_config, years):
    st.subheader("GCAP/Rendimento isento nacional")
    st.markdown(
        """
        <style>
        div[class*="st-key-gcap-monthly-section"] {
            background: rgba(240, 185, 11, 0.06);
            border: 1px solid rgba(240, 185, 11, 0.38);
            border-radius: 14px;
            padding: 1rem 1.25rem;
            margin: 0.75rem 0 1.25rem;
        }
        div[class*="st-key-gcap-exempt-section"] {
            background: rgba(0, 192, 135, 0.06);
            border: 1px solid rgba(0, 192, 135, 0.38);
            border-radius: 14px;
            padding: 1rem 1.25rem;
            margin: 0.75rem 0 1.25rem;
        }
        div[class*="st-key-gcap-monthly-section"] h3 { color: #f0b90b; }
        div[class*="st-key-gcap-exempt-section"] h3 { color: #00c087; }
        div[class*="st-key-gcap-exempt-section"] [data-testid="stMetricValue"] {
            color: #00c087;
        }
        div[class*="st-key-gcap-monthly-section"] [data-testid="stDownloadButton"] button {
            border-color: rgba(240, 185, 11, 0.6);
        }
        div[class*="st-key-gcap-exempt-section"] [data-testid="stDownloadButton"] button {
            border-color: rgba(0, 192, 135, 0.6);
        }
        @media (max-width: 768px) {
            div[class*="st-key-gcap-monthly-section"],
            div[class*="st-key-gcap-exempt-section"] {
                padding: 0.75rem;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    year = st.selectbox(
        "📅 Ano-calendário",
        years,
        key="rf_year_gcap_nacional",
        format_func=lambda value: f"{value} (Declaração {value + 1})",
    )
    nacionais = sorted(
        str(item.get("nome", "")).strip()
        for item in exchange_config
        if isinstance(item, dict)
        and item.get("nacionalidade") == "Nacional"
        and str(item.get("nome", "")).strip()
    )
    if nacionais:
        st.caption("Corretoras nacionais consideradas: " + ", ".join(nacionais))
    else:
        st.warning(
            "Nenhuma corretora está marcada como Nacional no cadastro oficial."
        )

    try:
        report = gerar_relatorio_gcap_nacional(
            transactions, exchange_config, year, stakings_df=stakings
        )
        with st.container(key="gcap-monthly-section"):
            st.subheader("📊 GCAP — apuração mensal")
            if report["meses_gcap"].empty:
                st.info("Nenhum mês ultrapassou R$ 35.000 em vendas nacionais.")
            else:
                gcap_months = report["meses_gcap"].style.format(
                    {"Vendas nacionais (R$)": "R$ {:.2f}"}
                ).set_properties(
                    **{"background-color": "#2b2415", "color": "#ffe08a"}
                )
                st.dataframe(gcap_months, width="stretch", hide_index=True)
                workbooks_gcap = exportar_planilhas_gcap_nacional(report)
                for _, month in report["meses_gcap"].iterrows():
                    period = month["Período"]
                    st.markdown(
                        f"**{month['Mês']} — total mensal: "
                        f"R$ {month['Vendas nacionais (R$)']:,.2f}**"
                    )
                    month_sales = report["operacoes_gcap"][
                        report["operacoes_gcap"]["_period"] == period
                    ].drop(columns="_period")
                    st.dataframe(month_sales, width="stretch", hide_index=True)
                    st.download_button(
                        f"📥 Baixar GCAP {month['Mês']} ({period}) — "
                        f"R$ {month['Vendas nacionais (R$)']:,.2f}",
                        workbooks_gcap[period],
                        file_name=f"GCAP_Nacional_{period}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"rf_gcap_nacional_download_{period}",
                        width="stretch",
                    )

            missing_cnpj = (
                report["operacoes_gcap"].loc[
                    report["operacoes_gcap"]["CNPJ"]
                    .fillna("")
                    .astype(str)
                    .str.strip() == "",
                    "Nome",
                ]
                .dropna()
                .unique()
                .tolist()
            )
            if missing_cnpj:
                st.warning(
                    "Informe o CNPJ no cadastro oficial destas corretoras para "
                    "preencher a planilha GCAP: " + ", ".join(sorted(missing_cnpj))
                )
            if not report["operacoes_gcap"].empty and report["operacoes_gcap"][
                "Custo de corretagem"
            ].isna().any():
                st.warning(
                    "A PTAX converte taxas em USD e stablecoins pareadas ao dólar. "
                    "Taxas em outras criptomoedas, sem valor em reais registrado, "
                    "não têm cotação histórica disponível e ficaram em branco."
                )

        with st.container(key="gcap-exempt-section"):
            st.subheader("💰 Rendimento isento nacional — total anual")
            if report["meses_isentos"].empty:
                st.info("Nenhum mês ficou em até R$ 35.000 em vendas nacionais.")
            st.metric(
                "Total anual de vendas nos meses até o limite de R$ 35.000",
                f"R$ {report['total_isento']:,.2f}",
            )
            exempt_months = report["meses_isentos"].style.format(
                {"Vendas nacionais (R$)": "R$ {:.2f}"}
            ).set_properties(
                **{"background-color": "#102821", "color": "#8ce9c5"}
            )
            st.dataframe(exempt_months, width="stretch", hide_index=True)
            st.download_button(
                "📥 Baixar planilha anual Rendimento Isento (XLSX)",
                exportar_planilha_rendimento_isento_nacional(report),
                file_name=f"Rendimento_Isento_Nacional_{year}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"rf_isento_nacional_download_{year}",
                width="stretch",
            )
    except Exception as error:
        st.error(f"Não foi possível gerar o relatório nacional: {error}")


def _render_in1888(transactions, exchange_config, summaries):
    st.subheader("📊 Exportações mensais de deCrypto / e-CAC")
    if transactions.empty:
        st.warning("Nenhuma transação registrada.")
        return
    try:
        ecac_frame = transactions[
            transactions["Tipo"].str.contains("Permuta|Compra|Venda", case=False, na=False)
        ].copy()
        ecac_frame["Data_DT"] = pd.to_datetime(
            ecac_frame["Data"], format="%d/%m/%Y %H:%M", errors="coerce"
        )
        ecac_frame = ecac_frame.dropna(subset=["Data_DT"])
        dated = transactions.copy()
        dated["Data_DT"] = pd.to_datetime(
            dated["Data"], format="%d/%m/%Y %H:%M", errors="coerce"
        )
        dated = dated.dropna(subset=["Data_DT"])
        dated["Mes_Ano"] = dated["Data_DT"].dt.strftime("%m/%Y")
        dated["Mes_Display"] = dated["Data_DT"].dt.strftime("%B de %Y").str.capitalize()
        relevant = dated[
            dated["Tipo"].str.contains("Compra|Venda|Permuta", case=False, na=False)
            & (dated["Quantidade"] > 0)
            & (dated["Corretora"].str.upper() == "BINANCE")
        ].copy()
        current_month = datetime.now().strftime("%m/%Y")
        months = set(relevant["Mes_Ano"].unique())
        months.update(
            datetime.strptime(value, "%Y-%m").strftime("%m/%Y")
            for value in ecac_frame["Data_DT"].dt.strftime("%Y-%m").unique()
        )
        months.add(current_month)
        months = sorted(
            months,
            key=lambda value: datetime.strptime(value, "%m/%Y"),
            reverse=True,
        )
        all_rows = []
        st.markdown(
            """
            <style>
            div[class*="st-key-in1888-download-row"] [data-testid="stHorizontalBlock"] {
                flex-wrap: nowrap !important;
            }
            div[class*="st-key-in1888-download-row"] [data-testid="stColumn"] {
                flex: 1 1 0% !important;
                min-width: 0 !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        for month_index, month in enumerate(months):
            month_key = datetime.strptime(month, "%m/%Y").strftime("%Y-%m")
            monthly = relevant[relevant["Mes_Ano"] == month].copy()
            month_label = (
                monthly["Mes_Display"].iloc[0]
                if not monthly.empty
                else datetime.strptime(month, "%m/%Y").strftime("%B de %Y").capitalize()
            )
            operations = ecac_frame[
                ecac_frame["Data_DT"].dt.strftime("%Y-%m") == month_key
            ]
            display_rows = []
            for _, row in monthly.iterrows():
                quantity = float(row["Quantidade"])
                kind = str(row["Tipo"])
                display_rows.append({
                    "Tipo": kind,
                    "Data": row["Data"],
                    "Carteira Entrada": row["Corretora"] if "Entrada" in kind or quantity > 0 else "-",
                    "Carteira Saída": row["Corretora"] if "Saída" in kind or quantity < 0 else "-",
                    "Entrada": f"{abs(quantity):.8f} {row['Moeda']}" if quantity > 0 else "-",
                    "Saída": f"{abs(quantity):.8f} {row['Moeda']}" if quantity < 0 else "-",
                    "Taxa": (
                        f"{float(row['Taxa Quantidade']):.8f} {row['Taxa Moeda']}"
                        if float(row["Taxa Quantidade"] or 0.0) > 0 else "-"
                    ),
                    "Valor (R$)": (
                        f"{abs(float(row['Investimento'])):,.2f}"
                        if float(row["Investimento"] or 0.0) else "-"
                    ),
                })
            all_rows.extend(display_rows)

            count_swaps = operations[
                operations["Tipo"].str.contains("Permuta", case=False, na=False)
            ].groupby(["Data", "Corretora"]).ngroups
            count_buys = int(
                operations["Tipo"].str.contains("Compra", case=False, na=False).sum()
            )
            count_sales = int(
                operations["Tipo"].str.contains("Venda", case=False, na=False).sum()
            )
            st.subheader(f"📅 {month_label}")
            monthly_total = float(monthly["Investimento"].abs().sum())
            limit = get_limite_in1888(month_key)
            available = limit - monthly_total
            metric_col, limit_col, ecac_info_col = st.columns(3)
            metric_col.metric("Movimentação Binance (R$)", f"R$ {monthly_total:,.2f}")
            limit_col.metric(
                "Disponível no limite",
                f"R$ {max(available, 0):,.2f}",
                delta=(
                    f"Excedido em R$ {abs(available):,.2f}"
                    if available < 0
                    else f"Limite mensal: R$ {limit:,.0f}"
                ),
                delta_color="inverse" if available < 0 else "normal",
            )
            ecac_rows = _ecac_rows(
                transactions, exchange_config, summaries, month_key
            )
            with ecac_info_col:
                st.metric(
                    "Operações e-CAC",
                    f"{count_swaps + count_buys + count_sales}",
                )
            with st.container(key=f"in1888-download-row-{month_index}"):
                download_columns = st.columns(3)
                if display_rows:
                    month_df = pd.DataFrame(display_rows)
                    download_columns[0].download_button(
                        f"📥 Baixar movimentações {month}",
                        "\ufeff" + month_df.to_csv(index=False),
                        f"in1888_{month.replace('/', '_')}.csv",
                        "text/csv;charset=utf-8",
                        key=f"in1888_month_{month_index}_{month}",
                    )
                else:
                    download_columns[0].caption("Sem movimentações Binance para exportar.")

                if ecac_rows:
                    ecac_df = pd.DataFrame(ecac_rows, columns=ECAC_COLUMNS)
                    download_columns[2].download_button(
                        f"📥 Baixar e-CAC {month}",
                        "\ufeff" + ecac_df.to_csv(index=False),
                        f"in1888_ecac_{month_key}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                        "text/csv;charset=utf-8",
                        key=f"ecac_month_{month_index}_{month}",
                    )
                else:
                    download_columns[2].caption("Sem operações válidas para exportação e-CAC.")

            if display_rows:
                st.dataframe(pd.DataFrame(display_rows), width="stretch", hide_index=True)
            st.divider()

        if all_rows:
            all_df = pd.DataFrame(all_rows)
            st.download_button(
                "📥 Baixar Todas as Movimentações Binance",
                "\ufeff" + all_df.to_csv(index=False),
                f"in1888_completo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                "text/csv;charset=utf-8",
                key="in1888_download_all",
            )
        else:
            st.info("Nenhuma movimentação Binance relevante encontrada.")

    except Exception as error:
        st.error(f"Não foi possível gerar os relatórios deCrypto: {error}")


if not is_embedded():
    st.title("📋 Receita Federal")
    st.caption(
        "Painel independente de relatórios fiscais. Lê os CSVs compartilhados; "
        "não altera o aplicativo oficial."
    )
refresh_on_csv_change(
    (
        TRANSACTIONS_PATH,
        STAKINGS_PATH,
        PRICES_PATH,
        SUMMARIES_PATH,
        EXCHANGES_PATH,
    ),
    "federal",
)
try:
    transactions, stakings, prices, summaries, exchange_config = _load_inputs()
except (OSError, ValueError, json.JSONDecodeError, pd.errors.ParserError) as error:
    st.error(f"Não foi possível carregar os dados: {error}")
    st.stop()

years = _years(transactions)
if not years:
    years = [datetime.now().year]

with st.container(key="app-refresh-control"):
    if st.button(
        "↻",
        help="Atualiza os dados da carteira compartilhada.",
    ):
        st.cache_data.clear()

if not is_embedded():
    st.header(f"📋 Declaração para Receita Federal {datetime.now().year + 1} "
              f"(Exercício {datetime.now().year})")

consolidated_tab, exchanges_tab, exemption_tab, in1888_tab, gcap_tab = st.tabs([
    "📋 Relatório Consolidado",
    "🏦 Relatórios por Corretora",
    "💰 Análise de Isenção",
    "📊 RELATÓRIO deCrypto",
    "🇧🇷 GCAP/Rendimento isento nacional",
])

with consolidated_tab:
    _render_consolidated(transactions, stakings, prices, exchange_config, years)
with exchanges_tab:
    _render_by_exchange(transactions, stakings, prices, exchange_config, years)
with exemption_tab:
    _render_exemption(transactions)
with in1888_tab:
    _render_in1888(transactions, exchange_config, summaries)
with gcap_tab:
    _render_gcap_nacional(transactions, exchange_config, years)
