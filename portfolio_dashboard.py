"""Leitura somente de dados e calculos do dashboard da carteira."""

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests

from calcular_lucro_padronizado import calcular_lucro_cmp
from services.coin_service import get_binance_ticker, get_coingecko_id
from utils.receita_federal import padronizar_transacoes_para_calculo_lucro


BASE_DIR = Path(__file__).resolve().parent
FIAT_SYMBOLS = {"BRL", "USD", "EUR", "JPY", "GBP"}
MIN_BALANCE = 1e-8
EMPTY_STAKINGS = pd.DataFrame(
    columns=["data", "moeda", "quantidade", "corretora"]
)


def _numeric_column(frame, column, required=False):
    if column not in frame:
        if required:
            raise ValueError(f"A coluna obrigatoria '{column}' nao existe.")
        frame[column] = 0.0
        return

    original = frame[column]
    converted = pd.to_numeric(original, errors="coerce")
    invalid = original.notna() & original.astype(str).str.strip().ne("") & converted.isna()
    if invalid.any():
        raise ValueError(
            f"A coluna '{column}' tem {int(invalid.sum())} valor(es) que nao sao numericos."
        )
    if required and converted.isna().all() and len(frame):
        raise ValueError(f"A coluna obrigatoria '{column}' nao tem valores validos.")
    frame[column] = converted.fillna(0.0)


def load_transactions(path=None):
    """Carrega o ledger do app fiscal sem gravar ou alterar o arquivo."""
    csv_path = Path(path) if path else BASE_DIR / "transactions.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"Arquivo de transacoes nao encontrado: {csv_path}")

    try:
        frame = pd.read_csv(csv_path, encoding="utf-8-sig")
    except (OSError, UnicodeError, pd.errors.ParserError) as exc:
        raise ValueError(f"Nao foi possivel ler {csv_path.name}: {exc}") from exc

    required = {"Data", "Moeda", "Quantidade", "Investimento", "Tipo"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(
            f"{csv_path.name} nao tem as colunas obrigatorias: {', '.join(missing)}."
        )

    for column in ("Preco", "Taxa Quantidade", "Taxa (R$)"):
        if column not in frame and column == "Preco":
            column = "Preço"
        if column not in frame:
            frame[column] = 0.0
    if "Taxa Moeda" not in frame:
        frame["Taxa Moeda"] = ""
    if "Corretora" not in frame:
        frame["Corretora"] = "Binance"

    date_values = pd.to_datetime(frame["Data"], dayfirst=True, errors="coerce")
    invalid_dates = date_values.isna() & frame["Data"].notna()
    if invalid_dates.any():
        raise ValueError(
            f"{csv_path.name} tem {int(invalid_dates.sum())} data(s) em formato invalido."
        )
    frame["Data"] = date_values.dt.strftime("%d/%m/%Y %H:%M")

    _numeric_column(frame, "Quantidade", required=True)
    _numeric_column(frame, "Investimento", required=True)
    for column in ("Preço", "Taxa Quantidade", "Taxa (R$)"):
        _numeric_column(frame, column)

    frame["Moeda"] = frame["Moeda"].fillna("").astype(str).str.strip().str.upper()
    frame["Tipo"] = frame["Tipo"].fillna("").astype(str).str.strip()
    frame["Corretora"] = (
        frame["Corretora"].fillna("Binance").astype(str).str.strip()
        .replace("", "Binance")
    )
    return frame


def load_stakings(path=None):
    """Carrega recompensas sem custo, usando a mesma regra do app fiscal."""
    csv_path = Path(path) if path else BASE_DIR / "stakings.csv"
    if not csv_path.is_file() or csv_path.stat().st_size == 0:
        return EMPTY_STAKINGS.copy()

    try:
        frame = pd.read_csv(csv_path, encoding="utf-8-sig")
    except (OSError, UnicodeError, pd.errors.ParserError) as exc:
        raise ValueError(f"Nao foi possivel ler {csv_path.name}: {exc}") from exc

    required = {"data", "moeda", "quantidade"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(
            f"{csv_path.name} nao tem as colunas obrigatorias: {', '.join(missing)}."
        )
    if "corretora" not in frame:
        frame["corretora"] = "Binance"

    dates = pd.to_datetime(frame["data"], errors="coerce")
    invalid_dates = dates.isna() & frame["data"].notna()
    if invalid_dates.any():
        raise ValueError(
            f"{csv_path.name} tem {int(invalid_dates.sum())} data(s) em formato invalido."
        )
    frame["data"] = dates
    _numeric_column(frame, "quantidade", required=True)
    frame["moeda"] = frame["moeda"].fillna("").astype(str).str.strip().str.upper()
    frame["corretora"] = (
        frame["corretora"].fillna("Binance").astype(str).str.strip()
        .replace("", "Binance")
    )
    return frame.drop_duplicates(
        subset=["data", "moeda", "quantidade"], keep="first"
    ).reset_index(drop=True)


def calculate_positions(transactions, stakings=None):
    """Aplica o CMP oficial e retorna o resultado e posicoes ainda em carteira."""
    stakings = stakings if stakings is not None else EMPTY_STAKINGS.copy()
    brokers = set(
        transactions["Corretora"].dropna().astype(str).str.strip().str.upper()
    )
    if not stakings.empty:
        brokers.update(
            stakings["corretora"].dropna().astype(str).str.strip().str.upper()
        )

    standardized = []
    for broker in sorted(brokers):
        broker_transactions = transactions[
            transactions["Corretora"].astype(str).str.strip().str.upper() == broker
        ]
        standardized.extend(
            padronizar_transacoes_para_calculo_lucro(
                broker_transactions, broker, stakings_df=stakings
            )
        )

    order = {"BUY": 0, "TRANSFER_IN": 0, "SELL": 1, "TRANSFER_OUT": 1}
    standardized.sort(
        key=lambda item: (
            str(item.get("timestamp", ""))[:19],
            order.get(item.get("transaction_type", ""), 1),
        )
    )
    result = calcular_lucro_cmp(standardized)
    positions = {}
    for symbol, details in result["por_moeda"].items():
        quantity = float(details.get("quantidade_atual", 0.0) or 0.0)
        if symbol.upper() in FIAT_SYMBOLS or quantity <= MIN_BALANCE:
            continue
        positions[symbol.upper()] = {
            "quantity": quantity,
            "cost": float(details.get("custo_total_acumulado", 0.0) or 0.0),
            "realized_pnl": float(details.get("lucro_prejuizo", 0.0) or 0.0),
        }
    return result, positions


def _fetch_binance_ticker_price(pair):
    try:
        response = requests.get(
            "https://api.binance.com/api/v3/ticker/price",
            params={"symbol": pair},
            timeout=8,
        )
        response.raise_for_status()
        ticker = response.json()
        if ticker.get("symbol") != pair:
            return pair, None, f"Binance retornou um símbolo inesperado para {pair}"
        price = float(ticker["price"])
        if price and math.isfinite(price) and price > 0:
            return pair, price, None
        return pair, None, None
    except (
        requests.RequestException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ) as exc:
        return pair, None, str(exc)


def _fetch_coingecko_prices(symbols):
    coin_ids = {
        symbol: get_coingecko_id(symbol)
        for symbol in symbols
        if get_coingecko_id(symbol)
    }
    if not coin_ids:
        return {}, None

    try:
        response = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={
                "ids": ",".join(sorted(set(coin_ids.values()))),
                "vs_currencies": "brl",
            },
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return {}, "CoinGecko retornou uma resposta inválida."

        prices = {}
        for symbol, coin_id in coin_ids.items():
            quote = payload.get(coin_id, {}).get("brl")
            try:
                price = float(quote)
            except (TypeError, ValueError):
                continue
            if math.isfinite(price) and price > 0:
                prices[symbol] = price
        return prices, None
    except (
        requests.RequestException,
        ValueError,
        TypeError,
        AttributeError,
    ) as exc:
        return {}, f"Falha ao consultar preços alternativos no CoinGecko: {exc}"


def fetch_live_prices(symbols):
    """Busca precos BRL diretos e usa USDT como cotacao alternativa."""
    symbols = tuple(sorted({str(symbol).strip().upper() for symbol in symbols if symbol}))
    if not symbols:
        return {}, {}, []

    messages = []
    prices = {}
    sources = {}

    def fetch_pairs(pairs):
        with ThreadPoolExecutor(max_workers=min(12, len(pairs))) as pool:
            return list(
                pool.map(
                    _fetch_binance_ticker_price,
                    pairs,
                )
            )

    ticker_by_symbol = {
        symbol: get_binance_ticker(symbol)
        for symbol in symbols
    }
    symbols_by_direct_pair = {}
    for symbol, ticker in ticker_by_symbol.items():
        symbols_by_direct_pair.setdefault(f"{ticker}BRL", []).append(symbol)
    direct_pairs = list(symbols_by_direct_pair)
    direct_failures = {}
    for pair, price, error in fetch_pairs(direct_pairs):
        if error:
            direct_failures[pair] = error
        elif price:
            for symbol in symbols_by_direct_pair[pair]:
                prices[symbol] = price
                sources[symbol] = "Binance"

    symbols_needing_usdt = [
        symbol for symbol in symbols if symbol not in prices
    ]
    symbols_by_usdt_pair = {
        f"{get_binance_ticker(symbol)}USDT": symbol
        for symbol in symbols_needing_usdt
    }
    usdt_prices = {}
    usdt_failures = {}
    for pair, price, error in fetch_pairs(list(symbols_by_usdt_pair)):
        if error:
            usdt_failures[pair] = error
        elif price:
            usdt_prices[symbols_by_usdt_pair[pair]] = price

    if usdt_prices:
        pair, usdt_brl, error = _fetch_binance_ticker_price("USDTBRL")
        if error:
            messages.append(f"Falha ao consultar a cotação USDT/BRL: {error}")
        elif usdt_brl:
            for symbol, price in usdt_prices.items():
                prices[symbol] = price * usdt_brl
                sources[symbol] = "Binance (par USDT × USDT/BRL)"

    missing_symbols = [symbol for symbol in symbols if symbol not in prices]
    fallback_prices, fallback_error = _fetch_coingecko_prices(missing_symbols)
    for symbol, price in fallback_prices.items():
        prices[symbol] = price
        sources[symbol] = "CoinGecko"
    if fallback_error:
        messages.append(fallback_error)

    for symbol in symbols:
        if symbol not in prices:
            sources[symbol] = "Sem cotação direta BRL"
            direct_pair = f"{get_binance_ticker(symbol)}BRL"
            if direct_pair in direct_failures:
                messages.append(
                    f"Falha ao consultar o par direto {direct_pair}: "
                    f"{direct_failures[direct_pair]}"
                )
            usdt_pair = f"{get_binance_ticker(symbol)}USDT"
            if usdt_pair in usdt_failures:
                messages.append(
                    f"Falha ao consultar o par alternativo {usdt_pair}: "
                    f"{usdt_failures[usdt_pair]}"
                )
            elif symbol not in usdt_prices and direct_pair not in direct_failures:
                messages.append(
                    f"Sem cotação disponível nos pares BRL ou USDT para {symbol}."
                )
    return prices, sources, messages


def build_positions_table(positions, live_prices, live_sources):
    rows = []
    for symbol, position in positions.items():
        price = live_prices.get(symbol)
        source = live_sources.get(symbol, "")
        cost = position["cost"]
        value = position["quantity"] * price if price else None
        pnl = value - cost if value is not None else None
        rows.append(
            {
                "Moeda": symbol,
                "Quantidade": position["quantity"],
                "Preço atual (R$)": price,
                "Investido (R$)": cost,
                "Valor atual (R$)": value,
                "Lucro/prejuízo (R$)": pnl,
                "Retorno (%)": pnl / cost * 100 if pnl is not None and cost > 0 else None,
                "Peso atual (%)": None,
                "Peso no custo (%)": None,
                "Fonte": source or "Sem cotação direta BRL",
            }
        )

    total_value = sum(row["Valor atual (R$)"] or 0.0 for row in rows)
    total_cost = sum(max(row["Investido (R$)"], 0.0) for row in rows)
    if total_value > 0:
        for row in rows:
            if row["Valor atual (R$)"] is not None:
                row["Peso atual (%)"] = row["Valor atual (R$)"] / total_value * 100
    if total_cost > 0:
        for row in rows:
            if row["Investido (R$)"] > 0:
                row["Peso no custo (%)"] = row["Investido (R$)"] / total_cost * 100
    return pd.DataFrame(rows).sort_values(
        "Valor atual (R$)", ascending=False, na_position="last"
    ).reset_index(drop=True)


def filter_transactions_by_period(transactions, start_date, end_date):
    """Retorna eventos do ledger dentro do intervalo inclusivo, sem alterar a origem."""
    start = start_date.date() if isinstance(start_date, datetime) else start_date
    end = end_date.date() if isinstance(end_date, datetime) else end_date
    if start > end:
        raise ValueError("A data inicial deve ser anterior ou igual à data final.")

    dates = pd.to_datetime(transactions["Data"], dayfirst=True, errors="coerce").dt.date
    return transactions.loc[dates.between(start, end)].copy()


def build_monthly_contributions(transactions, start_date, end_date):
    """Agrupa por mês somente saídas de compra explicitamente registradas em BRL."""
    period = filter_transactions_by_period(transactions, start_date, end_date)
    month_start = pd.Timestamp(start_date).to_period("M").to_timestamp()
    month_end = pd.Timestamp(end_date).to_period("M").to_timestamp()
    months = pd.date_range(month_start, month_end, freq="MS")

    types = period["Tipo"].fillna("").astype(str).str.strip().str.casefold()
    currencies = period["Moeda"].fillna("").astype(str).str.strip().str.upper()
    brl_purchases = period.loc[
        types.eq("compra - saída") & currencies.eq("BRL")
    ].copy()
    if brl_purchases.empty:
        return pd.DataFrame(
            {"Mês": months, "Aportes (R$)": [0.0] * len(months)}
        )

    brl_purchases["_mês"] = (
        pd.to_datetime(brl_purchases["Data"], dayfirst=True, errors="coerce")
        .dt.to_period("M")
        .dt.to_timestamp()
    )
    brl_purchases["_aporte_brl"] = pd.to_numeric(
        brl_purchases["Investimento"], errors="coerce"
    ).abs()
    contributions = brl_purchases.groupby("_mês")["_aporte_brl"].sum()
    return (
        contributions.reindex(months, fill_value=0.0)
        .rename_axis("Mês")
        .reset_index(name="Aportes (R$)")
    )
