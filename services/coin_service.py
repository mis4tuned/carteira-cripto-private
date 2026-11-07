CRIPTOATIVOS = {
    "BTC": {"nome": "Bitcoin", "tipo": "8.1 - Bitcoin"},
    "ETH": {"nome": "Ethereum", "tipo": "8.2 - Altcoins"},
    "BNB": {"nome": "Binance Coin", "tipo": "8.2 - Altcoins"},
    "SOL": {"nome": "Solana", "tipo": "8.2 - Altcoins"},
    "ADA": {"nome": "Cardano", "tipo": "8.2 - Altcoins"},
    "XRP": {"nome": "Ripple", "tipo": "8.2 - Altcoins"},
    "DOT": {"nome": "Polkadot", "tipo": "8.2 - Altcoins"},
    "DOGE": {"nome": "Dogecoin", "tipo": "8.2 - Altcoins"},
    "AVAX": {"nome": "Avalanche", "tipo": "8.2 - Altcoins"},
    "SHIB": {"nome": "Shiba Inu", "tipo": "8.2 - Altcoins"},
    "MATIC": {"nome": "Polygon", "tipo": "8.2 - Altcoins"},
    "LTC": {"nome": "Litecoin", "tipo": "8.2 - Altcoins"},
    "UNI": {"nome": "Uniswap", "tipo": "8.2 - Altcoins"},
    "LINK": {"nome": "Chainlink", "tipo": "8.2 - Altcoins"},
    "TRX": {"nome": "TRON", "tipo": "8.2 - Altcoins"},
    "ETC": {"nome": "Ethereum Classic", "tipo": "8.2 - Altcoins"},
    "ICP": {"nome": "Internet Computer", "tipo": "8.2 - Altcoins"},
    "FIL": {"nome": "Filecoin", "tipo": "8.2 - Altcoins"},
    "HBAR": {"nome": "Hedera", "tipo": "8.2 - Altcoins"},
    "VET": {"nome": "VeChain", "tipo": "8.2 - Altcoins"},
    "FTM": {"nome": "Fantom", "tipo": "8.2 - Altcoins"},
    "APE": {"nome": "ApeCoin", "tipo": "8.2 - Altcoins"},
    "APT": {"nome": "Aptos", "tipo": "8.2 - Altcoins"},
    "SUI": {"nome": "Sui", "tipo": "8.2 - Altcoins"},
    "PEPE": {"nome": "Pepe", "tipo": "8.2 - Altcoins"},
    "FLOKI": {"nome": "Floki", "tipo": "8.2 - Altcoins"},
    "WIF": {"nome": "Dogwifhat", "tipo": "8.2 - Altcoins"},
    "BONK": {"nome": "Bonk", "tipo": "8.2 - Altcoins"},
    "USDT": {"nome": "Tether", "tipo": "8.3 - Stablecoins"},
    "USDC": {"nome": "USD Coin", "tipo": "8.3 - Stablecoins"},
    "BUSD": {"nome": "Binance USD", "tipo": "8.3 - Stablecoins"},
    "DAI": {"nome": "DAI", "tipo": "8.3 - Stablecoins"},
}

MOEDAS_FIDUCIARIAS = {
    "BRL": "Real Brasileiro",
    "USD": "Dólar Americano",
    "EUR": "Euro",
    "JPY": "Iene Japonês",
    "GBP": "Libra Esterlina",
}

USD_STABLECOINS = {"USDT", "USDC", "BUSD"}

COINGECKO_IDS = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "ADA": "cardano",
    "XRP": "ripple", "DOT": "polkadot", "DOGE": "dogecoin", "AVAX": "avalanche-2",
    "SHIB": "shiba-inu", "MATIC": "matic-network", "LTC": "litecoin",
    "UNI": "uniswap", "LINK": "chainlink", "TRX": "tron", "BNB": "binancecoin",
    "ETC": "ethereum-classic", "ICP": "internet-computer", "FIL": "filecoin",
    "HBAR": "hedera-hashgraph", "VET": "vechain", "FTM": "fantom",
    "APE": "apecoin", "APT": "aptos", "SUI": "sui", "PEPE": "pepe",
    "FLOKI": "floki", "WIF": "dogwifhat", "BONK": "bonk",
    "USDT": "tether", "USDC": "usd-coin",
    "PENGU": "pudgy-penguins", "PUMP": "pump-fun",
}

BINANCE_TICKER_ALIAS = {"HOLO": "HOT"}


def is_criptoativo(simbolo: str) -> bool:
    return simbolo.upper() in CRIPTOATIVOS


def is_moeda_fiduciaria(simbolo: str) -> bool:
    return simbolo.upper() in MOEDAS_FIDUCIARIAS


def is_stablecoin(simbolo: str) -> bool:
    return simbolo.upper() in USD_STABLECOINS


def get_nome_moeda(simbolo: str) -> str:
    s = simbolo.upper()
    if s in CRIPTOATIVOS:
        return CRIPTOATIVOS[s]["nome"]
    if s in MOEDAS_FIDUCIARIAS:
        return MOEDAS_FIDUCIARIAS[s]
    return s


def get_tipo_moeda(simbolo: str) -> str:
    s = simbolo.upper()
    if s in CRIPTOATIVOS:
        return CRIPTOATIVOS[s]["tipo"]
    if s in MOEDAS_FIDUCIARIAS:
        return "Moeda Fiduciária"
    return "8.2 - Altcoins"


def get_coingecko_id(simbolo: str) -> str:
    return COINGECKO_IDS.get(simbolo.upper(), "")


def get_binance_ticker(simbolo: str) -> str:
    return BINANCE_TICKER_ALIAS.get(simbolo.upper(), simbolo.upper())
