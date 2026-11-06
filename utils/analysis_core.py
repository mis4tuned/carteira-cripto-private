"""Reusable analysis calculations shared by the web and native mobile clients."""

import json
import math
from pathlib import Path

import pandas as pd
import requests

from calcular_lucro_padronizado import calcular_lucro_cmp
from utils.receita_federal import padronizar_transacoes_para_calculo_lucro


FIAT_AND_STABLECOINS = {
    "BRL", "USDT", "USDC", "BUSD", "DAI", "TUSD", "USDP", "EUR", "USD"
}
BRL_STABLECOINS = {"USDT", "USDC", "BUSD"}


def prepare_analysis_data(transactions: pd.DataFrame, stakings: pd.DataFrame):
    transactions = transactions.copy()
    required = {
        "Data", "Moeda", "Quantidade", "Preço", "Investimento",
        "Taxa Quantidade", "Tipo", "Corretora",
    }
    for column in required - set(transactions.columns):
        if column == "Corretora":
            transactions[column] = "Binance"
        elif column in {"Preço", "Investimento", "Taxa Quantidade", "Quantidade"}:
            transactions[column] = 0.0
        else:
            transactions[column] = ""

    transactions["Corretora"] = (
        transactions["Corretora"].fillna("Binance").astype(str).str.strip()
    )
    transactions["Moeda"] = transactions["Moeda"].fillna("").astype(str).str.strip().str.upper()
    transactions["Tipo"] = transactions["Tipo"].fillna("").astype(str).str.strip()
    for column in ("Quantidade", "Preço", "Investimento", "Taxa Quantidade"):
        transactions[column] = pd.to_numeric(
            transactions[column], errors="coerce"
        ).fillna(0.0)
    transactions["Data_DT"] = pd.to_datetime(
        transactions["Data"], format="%d/%m/%Y %H:%M", errors="coerce"
    )

    stakings = stakings.copy()
    if stakings.empty:
        stakings = pd.DataFrame(columns=["data", "moeda", "quantidade", "corretora"])
    for column, default in (
        ("data", ""), ("moeda", ""), ("quantidade", 0.0), ("corretora", "Binance")
    ):
        if column not in stakings.columns:
            stakings[column] = default
    stakings["corretora"] = (
        stakings["corretora"].fillna("Binance").astype(str).str.strip()
    )
    stakings["moeda"] = stakings["moeda"].fillna("").astype(str).str.strip().str.upper()
    stakings["quantidade"] = pd.to_numeric(
        stakings["quantidade"], errors="coerce"
    ).fillna(0.0)
    stakings["data"] = pd.to_datetime(stakings["data"], errors="coerce")
    return transactions, stakings


def calculate_exchange(transactions: pd.DataFrame, stakings: pd.DataFrame, exchange: str):
    standardized = padronizar_transacoes_para_calculo_lucro(
        transactions, exchange, stakings_df=stakings
    )
    return calcular_lucro_cmp(standardized)


def live_price_brl(symbol: str):
    """Fetch one selected asset quote, rather than requesting every portfolio coin."""
    last_error = None
    for quote_asset in ("BRL", "USDT"):
        try:
            response = requests.get(
                "https://api.binance.com/api/v3/ticker/price",
                params={"symbol": f"{symbol}{quote_asset}"},
                timeout=8,
            )
            response.raise_for_status()
            price = float(response.json()["price"])
            if quote_asset == "BRL":
                return price, "Binance ao vivo", None

            fx_response = requests.get(
                "https://api.binance.com/api/v3/ticker/price",
                params={"symbol": "USDTBRL"},
                timeout=8,
            )
            fx_response.raise_for_status()
            usd_brl = float(fx_response.json()["price"])
            return price * usd_brl, "Binance ao vivo (USDT convertido)", None
        except requests.RequestException as error:
            last_error = str(error)
        except (KeyError, TypeError, ValueError) as error:
            last_error = str(error)
    return None, None, last_error


def live_usd_brl():
    response = requests.get(
        "https://api.binance.com/api/v3/ticker/price",
        params={"symbol": "USDTBRL"},
        timeout=8,
    )
    response.raise_for_status()
    return float(response.json()["price"])


def read_saved_prices(path: Path):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    return data if isinstance(data, dict) else {}


def persist_price(path: Path, prices, key: str, value: float):
    prices[key] = value
    temporary_path = path.with_suffix(".json.tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(prices, file, ensure_ascii=False)
    temporary_path.replace(path)


def exchange_assets(transactions, stakings, exchange):
    tx_assets = set(
        transactions.loc[transactions["Corretora"] == exchange, "Moeda"].dropna()
    )
    stake_assets = set(
        stakings.loc[
            stakings["corretora"].str.upper() == exchange.upper(), "moeda"
        ].dropna()
    )
    return sorted(asset for asset in tx_assets | stake_assets if asset)


def metrics_for_asset(transactions, calculation, exchange, asset):
    if asset in FIAT_AND_STABLECOINS:
        rows = transactions[
            (transactions["Corretora"] == exchange) &
            (transactions["Moeda"] == asset)
        ]
        positive = float(rows.loc[rows["Quantidade"] > 0, "Quantidade"].sum())
        negative = abs(float(rows.loc[rows["Quantidade"] < 0, "Quantidade"].sum()))
        balance = positive - negative
        if asset == "BRL":
            sells_brl = float(
                rows.loc[rows["Tipo"] == "Venda - Entrada", "Quantidade"].sum()
            )
            deposits = float(rows.loc[rows["Tipo"] == "Depósito", "Quantidade"].sum())
            buys_brl = abs(
                float(rows.loc[rows["Tipo"] == "Compra - Saída", "Quantidade"].sum())
            )
            transfers = float(
                rows.loc[rows["Tipo"] == "Transferência", "Quantidade"].sum()
            )
            cash = max(0.0, deposits + sells_brl - buys_brl + transfers)
            contributions = float(
                rows.loc[rows["Tipo"] == "Aporte", "Quantidade"].sum()
            )
            accounting_balance = contributions + deposits + sells_brl + transfers
            return {
                "balance": balance,
                "cmp": None,
                "cost": None,
                "realized": None,
                "cash": cash,
                "accounting_balance": accounting_balance,
            }
        if asset in BRL_STABLECOINS:
            return {
                "balance": balance,
                "cmp": None,
                "cost": None,
                "realized": None,
                "cash": balance,
                "accounting_balance": balance,
            }
        balance = max(0.0, balance)
        cmp = balance / positive if positive > 0 else 0.0
        return {
            "balance": balance,
            "cmp": cmp,
            "cost": balance,
            "realized": None,
            "cash": None,
            "accounting_balance": None,
        }

    data = calculation.get("por_moeda", {}).get(asset, {})
    balance = float(data.get("quantidade_atual", 0.0) or 0.0)
    cost = float(data.get("custo_total_acumulado", 0.0) or 0.0)
    asset_transactions = transactions[
        (transactions["Corretora"] == exchange) &
        (transactions["Moeda"].str.upper() == asset.upper())
    ]
    gross_quantity = float(asset_transactions["Quantidade"].abs().sum())
    balance_tolerance = max(
        1e-12,
        math.ulp(max(gross_quantity, 1.0)) * max(1, len(asset_transactions)) * 4,
    )
    if abs(balance) <= balance_tolerance:
        balance = 0.0
        cost = 0.0
    sold_cost_basis = sum(
        float(transaction.get("custo_venda", 0.0) or 0.0)
        for transaction in data.get("transacoes", [])
        if transaction.get("tipo") == "VENDA"
    )
    return {
        "balance": balance,
        "cmp": cost / balance if balance > 0 else 0.0,
        "cost": cost,
        "sold_cost_basis": sold_cost_basis,
        "realized": float(data.get("lucro_prejuizo", 0.0) or 0.0),
        "cash": None,
        "accounting_balance": None,
    }
