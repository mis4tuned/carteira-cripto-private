"""Relatórios anuais de vendas em reais realizadas em corretoras nacionais."""

from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from io import BytesIO

import pandas as pd
import requests

from calcular_lucro_padronizado import calcular_lucro_cmp
from utils.receita_federal import padronizar_transacoes_para_calculo_lucro

LIMITE_GCAP_NACIONAL = Decimal("35000.00")
MESES = (
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)

COLUNAS_OPERACOES = [
    "Direito bens móveis",
    "Dados do móvel",
    "Especificação",
    "Sujeito a registro público",
    "Data de aquisição",
    "Custo de aquisição",
    "CNPJ",
    "Nome",
    "Natureza",
    "Foi a prazo ou prestação?",
    "Data da alienação",
    "Valor da alienação",
    "Custo de corretagem",
    "Já houve alienação parcial?",
    "Exportar para IRPF",
]
COLUNAS_MESES = ["Período", "Mês", "Vendas nacionais (R$)", "Destino"]
MOEDAS_PEG_USD = {"USD", "USDT", "USDC", "BUSD", "TUSD", "FDUSD"}


def _normalizar_nome(nome):
    return " ".join(str(nome or "").strip().casefold().split())


def _centavos(valor):
    if pd.isna(valor):
        return 0
    valor_decimal = Decimal(str(valor)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return int(valor_decimal * 100)


def _money(value):
    if pd.isna(value):
        return None
    return float(Decimal(str(value)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    ))


@lru_cache(maxsize=512)
def _ptax_quotes_on_date(date_text):
    response = requests.get(
        "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
        "CotacaoDolarDia(dataCotacao=@dataCotacao)",
        params={
            "@dataCotacao": f"'{pd.Timestamp(date_text).strftime('%m-%d-%Y')}'",
            "$format": "json",
        },
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    return payload.get("value", [])


@lru_cache(maxsize=2048)
def _crypto_usd_price(symbol, timestamp_ms):
    response = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={
            "symbol": f"{symbol.upper()}USDT",
            "interval": "1m",
            "startTime": timestamp_ms,
            "limit": 1,
        },
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list) or not payload:
        raise LookupError(
            f"Preço histórico de {symbol.upper()}/USDT não encontrado "
            "na data e hora da operação."
        )
    try:
        price = float(payload[0][1])
    except (IndexError, TypeError, ValueError) as error:
        raise ValueError(
            f"Resposta inválida ao consultar o preço histórico de "
            f"{symbol.upper()}/USDT."
        ) from error
    if price <= 0:
        raise LookupError(
            f"Preço histórico inválido para {symbol.upper()}/USDT."
        )
    return price


def _crypto_usd_price_at(symbol, operation_date):
    operation_date = pd.Timestamp(operation_date)
    if pd.isna(operation_date):
        raise ValueError("Data/hora da operação inválida para cotar a taxa.")
    timestamp_ms = int(operation_date.timestamp() * 1000)
    return _crypto_usd_price(symbol, timestamp_ms)


def _ptax_usd_brl(operation_date):
    operation_date = pd.Timestamp(operation_date)
    if pd.isna(operation_date):
        raise ValueError("Data/hora da operação inválida para consulta da PTAX.")

    for days_back in range(8):
        quote_date = operation_date.normalize() - pd.Timedelta(days=days_back)
        quotes = _ptax_quotes_on_date(quote_date.strftime("%Y-%m-%d"))
        eligible_quotes = []
        for quote in quotes:
            quote_time = pd.to_datetime(
                quote.get("dataHoraCotacao"), errors="coerce"
            )
            if pd.isna(quote_time) or quote_time > operation_date:
                continue
            rate = pd.to_numeric(quote.get("cotacaoVenda"), errors="coerce")
            if pd.notna(rate) and rate > 0:
                eligible_quotes.append((quote_time, float(rate)))
        if eligible_quotes:
            return max(eligible_quotes, key=lambda item: item[0])[1]

    raise LookupError(
        f"PTAX de venda do dólar não encontrada para {operation_date:%d/%m/%Y %H:%M} "
        "nem nos sete dias anteriores."
    )


def _fee_brl(row, asset, sale_value, asset_quantity, operation_date):
    fee_qty = abs(float(row.get("Taxa Quantidade", 0) or 0))
    fee_currency = str(row.get("Taxa Moeda", "") or "").strip().upper()
    if fee_qty <= 0 or not fee_currency:
        return 0.0
    if fee_currency == "BRL":
        return _money(fee_qty)
    if fee_currency == asset:
        unit_sale_price = sale_value / asset_quantity if asset_quantity else 0
        return _money(fee_qty * unit_sale_price)
    direct_brl = pd.to_numeric(row.get("Taxa (R$)", 0), errors="coerce")
    if pd.notna(direct_brl) and direct_brl > 0:
        return _money(direct_brl)
    if fee_currency in MOEDAS_PEG_USD:
        return _money(fee_qty * _ptax_usd_brl(operation_date))
    crypto_usd = _crypto_usd_price_at(fee_currency, operation_date)
    return _money(crypto_usd * fee_qty * _ptax_usd_brl(operation_date))


def _sale_cmp_by_exchange(transacoes_df, corretoras_nacionais, stakings_df):
    cmp_by_sale = {}
    for exchange in corretoras_nacionais.values():
        normalized = padronizar_transacoes_para_calculo_lucro(
            transacoes_df, corretora=exchange, stakings_df=stakings_df
        )
        result = calcular_lucro_cmp(normalized)
        sells_by_asset = {}
        for transaction in normalized:
            if transaction.get("transaction_type") != "SELL":
                continue
            asset = str(transaction.get("pair", "")).split("/", 1)[0].upper()
            sells_by_asset.setdefault(asset, []).append(transaction)

        for asset, transactions in sells_by_asset.items():
            sale_results = [
                item
                for item in result.get("por_moeda", {}).get(asset, {}).get("transacoes", [])
                if item.get("tipo") == "VENDA"
            ]
            for transaction, sale_result in zip(transactions, sale_results):
                timestamp = str(transaction.get("timestamp", ""))[:19]
                cmp_by_sale.setdefault((exchange, asset, timestamp), []).append(
                    float(sale_result.get("cmp_usado", 0.0) or 0.0)
                )
    return cmp_by_sale


def gerar_relatorio_gcap_nacional(
    transacoes_df, corretoras_info, ano, stakings_df=None
):
    """Separa vendas recebidas em BRL entre GCAP mensal e rendimento isento anual.

    São consideradas apenas as linhas ``Venda - Entrada`` em BRL, que
    representam o lado recebido das vendas no formato de transações do app.
    """
    colunas_necessarias = {"Data", "Tipo", "Moeda", "Quantidade", "Corretora"}
    ausentes = colunas_necessarias.difference(transacoes_df.columns)
    if ausentes:
        raise ValueError(
            "Colunas ausentes nas transações: " + ", ".join(sorted(ausentes))
        )

    corretoras_nacionais = {
        _normalizar_nome(item.get("nome")): str(item.get("nome")).strip()
        for item in (corretoras_info or [])
        if isinstance(item, dict)
        and item.get("nacionalidade") == "Nacional"
        and _normalizar_nome(item.get("nome"))
    }
    exchanges_by_name = {
        _normalizar_nome(item.get("nome")): item
        for item in (corretoras_info or [])
        if isinstance(item, dict) and _normalizar_nome(item.get("nome"))
    }

    vendas = transacoes_df.copy()
    vendas["_Linha"] = range(len(vendas))
    vendas["_Data"] = pd.to_datetime(
        vendas["Data"], format="%d/%m/%Y %H:%M", errors="coerce"
    )
    vendas["_Tipo"] = vendas["Tipo"].fillna("").astype(str).str.strip().str.casefold()
    vendas["_Moeda"] = vendas["Moeda"].fillna("").astype(str).str.strip().str.upper()
    vendas["_Corretora"] = vendas["Corretora"].fillna("").astype(str).str.strip()
    quantidade_recebida = pd.to_numeric(vendas["Quantidade"], errors="coerce")
    if "Investimento" in vendas.columns:
        valor_bruto_brl = pd.to_numeric(vendas["Investimento"], errors="coerce")
        valor_bruto_brl = valor_bruto_brl.where(
            valor_bruto_brl > 0, quantidade_recebida
        )
    else:
        valor_bruto_brl = quantidade_recebida
    vendas["_Valor_centavos"] = valor_bruto_brl.map(_centavos)
    vendas = vendas[
        vendas["_Data"].notna()
        & (vendas["_Data"].dt.year == int(ano))
        & (vendas["_Tipo"].isin(["venda - entrada", "venda - saída"]))
        & vendas["_Corretora"].map(_normalizar_nome).isin(corretoras_nacionais)
    ].sort_values(["_Data", "_Corretora", "_Linha"], kind="stable").copy()

    vendas["_Periodo"] = vendas["_Data"].dt.strftime("%Y-%m")
    vendas["_CorretoraKey"] = vendas["_Corretora"].map(_normalizar_nome)
    entradas = vendas[
        (vendas["_Tipo"] == "venda - entrada")
        & (vendas["_Moeda"] == "BRL")
        & (vendas["_Valor_centavos"] > 0)
    ].copy()
    saidas = vendas[vendas["_Tipo"] == "venda - saída"].copy()

    detalhes_venda = []
    for (sale_date, corretora_key), entradas_corretora in entradas.groupby(
        ["_Data", "_CorretoraKey"], sort=False
    ):
        saidas_corretora = saidas[
            (saidas["_Data"] == sale_date)
            & (saidas["_CorretoraKey"] == corretora_key)
        ]
        entradas_corretora = entradas_corretora.sort_values("_Linha")
        saidas_corretora = saidas_corretora.sort_values("_Linha")
        corretora = corretoras_nacionais[corretora_key]
        exchange_info = exchanges_by_name.get(corretora_key, {})
        for (_, entrada), (_, saida) in zip(
            entradas_corretora.iterrows(), saidas_corretora.iterrows()
        ):
            asset = str(saida["_Moeda"]).upper()
            asset_quantity = abs(float(saida["Quantidade"] or 0.0))
            sale_amount = entrada["_Valor_centavos"] / 100
            date = entrada["_Data"]
            fee = _fee_brl(
                entrada, asset, sale_amount, asset_quantity, date
            )
            details = {
                "_period": entrada["_Periodo"],
                "_date": date,
                "_timestamp": date.strftime("%Y-%m-%dT%H:%M:%S"),
                "_exchange": corretora,
                "_exchange_key": corretora_key,
                "_asset": asset,
                "_amount": sale_amount,
                "_quantity": asset_quantity,
                "_fee": fee,
                "_cnpj": str(exchange_info.get("cnpj", "") or "").strip(),
            }
            detalhes_venda.append(details)

    totais_centavos = {
        periodo: int(total)
        for periodo, total in entradas.groupby("_Periodo")["_Valor_centavos"].sum().items()
    }
    meses = []
    for mes_numero, nome_mes in enumerate(MESES, start=1):
        periodo = f"{int(ano):04d}-{mes_numero:02d}"
        total_centavos = totais_centavos.get(periodo, 0)
        meses.append({
            "Período": periodo,
            "Mês": nome_mes,
            "Vendas nacionais (R$)": total_centavos / 100,
            "Destino": (
                "GCAP"
                if total_centavos > int(LIMITE_GCAP_NACIONAL * 100)
                else "Rendimento isento nacional"
            ),
        })
    resumo_mensal = pd.DataFrame(meses)
    meses_gcap = resumo_mensal[resumo_mensal["Destino"] == "GCAP"].copy()
    meses_isentos = resumo_mensal[
        resumo_mensal["Destino"] == "Rendimento isento nacional"
    ].copy()
    periodos_gcap = set(meses_gcap["Período"])
    periodos_isentos = set(meses_isentos["Período"])
    cmp_by_sale = _sale_cmp_by_exchange(
        transacoes_df, corretoras_nacionais, stakings_df
    )
    gcaps = []
    isentos = []
    for detail in detalhes_venda:
        cmp_key = (
            detail["_exchange"],
            detail["_asset"],
            detail["_timestamp"],
        )
        cmp_queue = cmp_by_sale.get(cmp_key, [])
        cmp_unitario = cmp_queue.pop(0) if cmp_queue else None
        custo_aquisicao = (
            _money(detail["_quantity"] * cmp_unitario)
            if cmp_unitario is not None else None
        )
        month_year = detail["_date"].strftime("%m/%Y")
        row = {
            "Direito bens móveis": "Direito bens móveis",
            "Dados do móvel": "Brasil",
            "Especificação": (
                f"Criptoativos ({detail['_asset']}) alienados em {month_year}"
                + (
                    f"; CMP R$ {cmp_unitario:,.8f}/unidade"
                    if cmp_unitario is not None else "; CMP indisponível"
                )
            ),
            "Sujeito a registro público": "Não",
            "Data de aquisição": detail["_date"].strftime("%d/%m/%Y"),
            "Custo de aquisição": custo_aquisicao,
            "CNPJ": detail["_cnpj"],
            "Nome": detail["_exchange"],
            "Natureza": "Venda",
            "Foi a prazo ou prestação?": "Não",
            "Data da alienação": detail["_date"].strftime("%d/%m/%Y"),
            "Valor da alienação": _money(detail["_amount"]),
            "Custo de corretagem": detail["_fee"],
            "Já houve alienação parcial?": "Não",
            "Exportar para IRPF": "Sim",
        }
        (gcaps if detail["_period"] in periodos_gcap else isentos).append({
            "_period": detail["_period"],
            **row,
        })
    gcap_rows = pd.DataFrame(gcaps, columns=["_period"] + COLUNAS_OPERACOES)
    isento_rows = pd.DataFrame(isentos, columns=["_period"] + COLUNAS_OPERACOES)

    return {
        "ano": int(ano),
        "limite": float(LIMITE_GCAP_NACIONAL),
        "resumo_mensal": resumo_mensal,
        "meses_gcap": meses_gcap,
        "meses_isentos": meses_isentos,
        "operacoes_gcap": gcap_rows.reset_index(drop=True),
        "operacoes_isentas": isento_rows.reset_index(drop=True),
        "total_isento": sum(
            _centavos(value)
            for value in meses_isentos["Vendas nacionais (R$)"]
        ) / 100,
    }


def _excel_bytes(sheets):
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet_name, dataframe in sheets:
            dataframe.to_excel(writer, sheet_name=sheet_name, index=False)
        for worksheet in writer.book.worksheets:
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_cells in worksheet.columns:
                letter = column_cells[0].column_letter
                width = max(
                    (len(str(cell.value or "")) for cell in column_cells),
                    default=0,
                )
                worksheet.column_dimensions[letter].width = min(max(width + 2, 12), 42)
                header = str(column_cells[0].value or "")
                if (
                    "(R$)" in header
                    or header in {
                        "Custo de aquisição",
                        "Valor da alienação",
                        "Custo de corretagem",
                        "Valor informado pelo contribuinte",
                    }
                ):
                    for cell in column_cells[1:]:
                        cell.number_format = '"R$" #,##0.00'
    return buffer.getvalue()


def exportar_planilhas_gcap_nacional(relatorio):
    """Retorna uma planilha XLSX por mês GCAP, com uma linha para cada venda."""
    planilhas = {}
    for _, mes in relatorio["meses_gcap"].iterrows():
        periodo = mes["Período"]
        vendas_mes = relatorio["operacoes_gcap"][
            relatorio["operacoes_gcap"]["_period"] == periodo
        ]
        planilhas[periodo] = _excel_bytes([
            ("GCAP", vendas_mes[COLUNAS_OPERACOES]),
        ])
    return planilhas


def exportar_planilha_rendimento_isento_nacional(relatorio):
    """Retorna planilha anual com os dois campos exigidos pelo usuário."""
    resumo_anual = pd.DataFrame([{
        "Tipo de rendimento": 5,
        "Valor informado pelo contribuinte": relatorio["total_isento"],
    }])
    return _excel_bytes([
        ("Rendimento isento", resumo_anual),
    ])
