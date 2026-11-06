"""
Calculadora de Preço Médio de Criptomoedas
Replica a planilha "Preço médio criptomoedas.xlsx" no Streamlit
Com detecção automática de permuta
"""

import streamlit as st
import pandas as pd
import requests
import json
import math
import os
import shutil
import tempfile
import csv as csv_module
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from utils.staking import (
    processar_stakings_df, calcular_relatorio_mensal, calcular_relatorio_anual,
    obter_ptax_com_cache, exportar_csv_stakings, exportar_relatorio_in1888, exportar_relatorio_dirpf,
    processar_arquivo_binance_airdrop, processar_arquivo_binance_soft_staking, processar_airdrops_com_calculos
)
from calcular_lucro_padronizado import calcular_lucro_cmp
from utils.receita_federal import padronizar_transacoes_para_calculo_lucro
from utils.csv_sync import mark_csv_synced, monitor_csv
from monthly_cache import get_or_compute, get_or_compute_all, invalidate_all as clear_cache

# ===== BANCO DE DADOS DE CRIPTOMOEDAS =====
# Classificação conforme Grupo 08 do IRPF

CRIPTOATIVOS = {
    # 8.1: Bitcoin
    "BTC": {"nome": "Bitcoin", "tipo": "8.1 - Bitcoin"},

    # 8.2: Altcoins - Principais
    "ETH": {"nome": "Ethereum", "tipo": "8.2 - Altcoins"},
    "BNB": {"nome": "Binance Coin", "tipo": "8.2 - Altcoins"},
    "SOL": {"nome": "Solana", "tipo": "8.2 - Altcoins"},
    "ADA": {"nome": "Cardano", "tipo": "8.2 - Altcoins"},
    "ALGO": {"nome": "Algorand", "tipo": "8.2 - Altcoins"},
    "HOLO": {"nome": "Holo", "tipo": "8.2 - Altcoins"},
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
    "BTTC": {"nome": "BitTorrent Chain", "tipo": "8.2 - Altcoins"},
    "ACT": {"nome": "Act I: The AI Prophecy", "tipo": "8.2 - Altcoins"},
    "ETC": {"nome": "Ethereum Classic", "tipo": "8.2 - Altcoins"},
    "ICP": {"nome": "Internet Computer", "tipo": "8.2 - Altcoins"},
    "FIL": {"nome": "Filecoin", "tipo": "8.2 - Altcoins"},
    "HBAR": {"nome": "Hedera", "tipo": "8.2 - Altcoins"},
    "VET": {"nome": "VeChain", "tipo": "8.2 - Altcoins"},
    "ETC": {"nome": "Ethereum Classic", "tipo": "8.2 - Altcoins"},
    "THETA": {"nome": "Theta Network", "tipo": "8.2 - Altcoins"},
    "FTM": {"nome": "Fantom", "tipo": "8.2 - Altcoins"},
    "FLOW": {"nome": "Flow", "tipo": "8.2 - Altcoins"},
    "MANA": {"nome": "Decentraland", "tipo": "8.2 - Altcoins"},
    "SAND": {"nome": "The Sandbox", "tipo": "8.2 - Altcoins"},
    "AXS": {"nome": "Axie Infinity", "tipo": "8.2 - Altcoins"},
    "CHZ": {"nome": "Chiliz", "tipo": "8.2 - Altcoins"},
    "ENJ": {"nome": "Enjin Coin", "tipo": "8.2 - Altcoins"},
    "BAT": {"nome": "Basic Attention Token", "tipo": "8.2 - Altcoins"},
    "ZRX": {"nome": "0x", "tipo": "8.2 - Altcoins"},
    "OMG": {"nome": "OMG Network", "tipo": "8.2 - Altcoins"},
    "MKR": {"nome": "Maker", "tipo": "8.2 - Altcoins"},
    "COMP": {"nome": "Compound", "tipo": "8.2 - Altcoins"},
    "SUSHI": {"nome": "SushiSwap", "tipo": "8.2 - Altcoins"},
    "YFI": {"nome": "Yearn Finance", "tipo": "8.2 - Altcoins"},
    "BAL": {"nome": "Balancer", "tipo": "8.2 - Altcoins"},
    "REN": {"nome": "Ren", "tipo": "8.2 - Altcoins"},
    "LRC": {"nome": "Loopring", "tipo": "8.2 - Altcoins"},
    "KNC": {"nome": "Kyber Network", "tipo": "8.2 - Altcoins"},
    "IMX": {"nome": "Immutable X", "tipo": "8.2 - Altcoins"},
    "LDO": {"nome": "Lido DAO", "tipo": "8.2 - Altcoins"},
    "APE": {"nome": "ApeCoin", "tipo": "8.2 - Altcoins"},
    "GAL": {"nome": "Galxe", "tipo": "8.2 - Altcoins"},
    "TIA": {"nome": "Celestia", "tipo": "8.2 - Altcoins"},
    "SEI": {"nome": "Sei Network", "tipo": "8.2 - Altcoins"},
    "INJ": {"nome": "Injective", "tipo": "8.2 - Altcoins"},
    "PYTH": {"nome": "Pyth Network", "tipo": "8.2 - Altcoins"},
    "JTO": {"nome": "Jito", "tipo": "8.2 - Altcoins"},
    "USUAL": {"nome": "Usual", "tipo": "8.2 - Altcoins"},
    "PENGU": {"nome": "Pudgy Penguins", "tipo": "8.2 - Altcoins"},
    "TRUMP": {"nome": "MAGA Trump", "tipo": "8.2 - Altcoins"},
    "TAO": {"nome": "Bittensor", "tipo": "8.2 - Altcoins"},
    "SOMI": {"nome": "Somnia", "tipo": "8.2 - Altcoins"},
    "AVNT": {"nome": "Avantis", "tipo": "8.2 - Altcoins"},
    "PROVE": {"nome": "Succinct", "tipo": "8.2 - Altcoins"},
    "SAHARA": {"nome": "Sahara AI", "tipo": "8.2 - Altcoins"},
    "BAKE": {"nome": "BakerySwap", "tipo": "8.2 - Altcoins"},
    "WLFI": {"nome": "World Liberty Financial", "tipo": "8.2 - Altcoins"},
    "SLF": {"nome": "Self Chain", "tipo": "8.2 - Altcoins"},
    "LINEA": {"nome": "Linea", "tipo": "8.2 - Altcoins"},
    "MDT": {"nome": "Measurable Data Token", "tipo": "8.2 - Altcoins"},
    "HOT": {"nome": "Holo", "tipo": "8.2 - Altcoins"},
    "RAY": {"nome": "Raydium", "tipo": "8.2 - Altcoins"},
    "APT": {"nome": "Aptos", "tipo": "8.2 - Altcoins"},
    "KDA": {"nome": "Kadena", "tipo": "8.2 - Altcoins"},
    "FLM": {"nome": "Flamingo Finance", "tipo": "8.2 - Altcoins"},
    "C": {"nome": "Chainbase", "tipo": "8.2 - Altcoins"},
    "OPEN": {"nome": "OpenLedger", "tipo": "8.2 - Altcoins"},
    "SUI": {"nome": "Sui", "tipo": "8.2 - Altcoins"},
    "ETHFI": {"nome": "ether.fi", "tipo": "8.2 - Altcoins"},

    # Meme Coins Populares
    "PEPE": {"nome": "Pepe", "tipo": "8.2 - Altcoins"},
    "FLOKI": {"nome": "Floki", "tipo": "8.2 - Altcoins"},
    "BABYDOGE": {"nome": "Baby Doge Coin", "tipo": "8.2 - Altcoins"},
    "SAMO": {"nome": "Samoyedcoin", "tipo": "8.2 - Altcoins"},
    "BONK": {"nome": "Bonk", "tipo": "8.2 - Altcoins"},
    "WIF": {"nome": "Dogwifhat", "tipo": "8.2 - Altcoins"},
    "MEW": {"nome": "Cat in a dogs world", "tipo": "8.2 - Altcoins"},
    "POPCAT": {"nome": "Popcat", "tipo": "8.2 - Altcoins"},
    "BRETT": {"nome": "Brett", "tipo": "8.2 - Altcoins"},
    "GOAT": {"nome": "Goatseus Maximus", "tipo": "8.2 - Altcoins"},
    "PNUT": {"nome": "Peanut the Squirrel", "tipo": "8.2 - Altcoins"},
    "SLERF": {"nome": "Slerf", "tipo": "8.2 - Altcoins"},
    "BOME": {"nome": "Book of Meme", "tipo": "8.2 - Altcoins"},
    "NEIRO": {"nome": "Neiro", "tipo": "8.2 - Altcoins"},
    "CUMMIES": {"nome": "CumRocket", "tipo": "8.2 - Altcoins"},
    "MIGGLES": {"nome": "Miggles", "tipo": "8.2 - Altcoins"},
    "SPONGE": {"nome": "Sponge", "tipo": "8.2 - Altcoins"},
    "PUMP": {"nome": "Pump.fun", "tipo": "8.2 - Altcoins"},
    "FARTCOIN": {"nome": "Fartcoin", "tipo": "8.2 - Altcoins"},
    "DUKO": {"nome": "Duko", "tipo": "8.2 - Altcoins"},
    "SMOG": {"nome": "Smog", "tipo": "8.2 - Altcoins"},
    "GIGA": {"nome": "Gigachad", "tipo": "8.2 - Altcoins"},
    "TURBO": {"nome": "Turbo", "tipo": "8.2 - Altcoins"},
    "BALD": {"nome": "Bald", "tipo": "8.2 - Altcoins"},
    "BOB": {"nome": "BOB", "tipo": "8.2 - Altcoins"},

    # 8.3: Stablecoins
    "USDT": {"nome": "Tether", "tipo": "8.3 - Stablecoins"},
    "USDC": {"nome": "USD Coin", "tipo": "8.3 - Stablecoins"},
    "BUSD": {"nome": "Binance USD", "tipo": "8.3 - Stablecoins"},
    "DAI": {"nome": "DAI", "tipo": "8.3 - Stablecoins"},
    "FRAX": {"nome": "Frax", "tipo": "8.3 - Stablecoins"},
    "LUSD": {"nome": "Liquity USD", "tipo": "8.3 - Stablecoins"},
    "SUSD": {"nome": "sUSD", "tipo": "8.3 - Stablecoins"},
    "GUSD": {"nome": "Gemini Dollar", "tipo": "8.3 - Stablecoins"},
    "USDP": {"nome": "Pax Dollar", "tipo": "8.3 - Stablecoins"},
    "USTC": {"nome": "TerraClassicUSD", "tipo": "8.3 - Stablecoins"},
}

# Moedas Fiduciárias (NÃO são criptoativos)
MOEDAS_FIDUCIARIAS = {
    "BRL": "Real Brasileiro",
    "USD": "Dólar Americano",
    "EUR": "Euro",
    "JPY": "Iene Japonês",
    "GBP": "Libra Esterlina",
    "REAL": "Real Brasileiro"
}

@st.cache_data(ttl=3600)
def search_coin_symbol_online(query):
    """Busca o símbolo de uma moeda via API do CoinGecko se não encontrada localmente."""
    query = query.strip().upper()
    
    # Primeiro tenta busca direta
    try:
        url = f"https://api.coingecko.com/api/v3/search?query={query}"
        response = requests.get(url, timeout=5)
        data = response.json()
        
        if data.get('coins') and len(data['coins']) > 0:
            # Retorna o primeiro resultado
            coin = data['coins'][0]
            symbol = coin.get('symbol', '').upper()
            if symbol:
                return symbol
    except Exception as e:
        st.sidebar.warning(f"⚠️ Erro na busca online: {str(e)}")
    
    # Se não encontrou, tenta busca por lista de moedas populares
    try:
        url = "https://api.coingecko.com/api/v3/coins/list"
        response = requests.get(url, timeout=10)
        coins_list = response.json()
        
        # Procura por correspondências exatas ou parciais
        for coin in coins_list:
            symbol = coin.get('symbol', '').upper()
            name = coin.get('name', '').upper()
            id_coin = coin.get('id', '').upper()
            
            # Verifica se o query corresponde ao símbolo, nome ou ID
            if (query == symbol or 
                query in name or 
                query == id_coin or
                symbol in query):
                return symbol
                
    except Exception as e:
        st.sidebar.warning(f"⚠️ Erro na busca de lista: {str(e)}")
    
    return None

def is_criptoativo_auto(symbol):
    """Tenta detectar automaticamente se um símbolo é criptoativo baseado em padrões."""
    symbol = symbol.upper().strip()
    
    # Padrões comuns de criptomoedas
    crypto_patterns = [
        r'^[A-Z]{2,10}$',  # 2-10 letras maiúsculas
        r'^[A-Z]{1,5}[0-9]*$',  # Pode ter números no final
    ]
    
    import re
    for pattern in crypto_patterns:
        if re.match(pattern, symbol):
            # Exceções: moedas fiduciárias conhecidas
            if symbol in ['USD', 'EUR', 'GBP', 'JPY', 'BRL', 'CAD', 'AUD', 'CHF', 'CNY', 'KRW', 'INR']:
                return False
            return True
    
    return False

def is_criptoativo(simbolo):
    """Verifica se o símbolo é um criptoativo registrado"""
    return simbolo.upper() in CRIPTOATIVOS

USD_STABLECOINS = {"USDT", "USDC", "BUSD"}

def is_moeda_fiduciaria(simbolo):
    """Verifica se é uma moeda fiduciária"""
    return simbolo.upper() in MOEDAS_FIDUCIARIAS


def format_quantity(valor, simbolo):
    try:
        return f"{valor:,.8f} {simbolo}"
    except Exception:
        return f"{valor} {simbolo}"

def _fmt_brl(valor):
    """Remove notação científica, mantém ponto decimal."""
    s = f"{float(valor):.10f}".rstrip("0").rstrip(".")
    return "0" + s if s.startswith(".") else s

def _fmt_brl_csv(df, cols):
    """Remove notação científica nas colunas numéricas."""
    df = df.copy()
    for col in cols:
        if col in df.columns:
            df[col] = df[col].apply(lambda x: _fmt_brl(x) if pd.notna(x) else '')
    return df

def _aplicar_taxa(df_novo):
    """
    Processa taxas em novas transações antes de salvar:
    - Taxa na mesma moeda recebida: subtrai da Quantidade
    - Taxa em moeda diferente (não BRL): cria linha Retirada automática
    Retorna df_novo corrigido (pode ter linhas extras).
    """
    if df_novo.empty:
        return df_novo
    df_novo = df_novo.copy()
    df_novo['Taxa Quantidade'] = pd.to_numeric(df_novo['Taxa Quantidade'], errors='coerce').fillna(0)
    df_novo['Quantidade'] = pd.to_numeric(df_novo['Quantidade'], errors='coerce')

    retiradas = []
    vistos = set()  # evita duplicatas para permutas (2 linhas com mesma taxa)
    taxa_ja_descontada = set()  # rastreia taxas já descontadas da quantidade

    # Passo 1: descontar taxa da quantidade quando taxa_moeda == moeda da linha
    for i, row in df_novo.iterrows():
        taxa_qtd = float(row.get('Taxa Quantidade', 0) or 0)
        taxa_moeda = str(row.get('Taxa Moeda', '') or '').strip().upper()
        moeda = str(row.get('Moeda', '') or '').strip().upper()
        if taxa_qtd <= 0 or not taxa_moeda:
            continue
        chave = (str(row.get('Data', '')), taxa_moeda, taxa_qtd)
        if taxa_moeda == moeda:
            df_novo.at[i, 'Quantidade'] = float(row['Quantidade']) - taxa_qtd
            taxa_ja_descontada.add(chave)

    # Passo 2: criar Retirada apenas se taxa NÃO foi descontada no passo 1
    for i, row in df_novo.iterrows():
        taxa_qtd = float(row.get('Taxa Quantidade', 0) or 0)
        taxa_moeda = str(row.get('Taxa Moeda', '') or '').strip().upper()
        moeda = str(row.get('Moeda', '') or '').strip().upper()
        if taxa_qtd <= 0 or not taxa_moeda:
            continue
        if taxa_moeda == moeda:
            continue  # já tratado no passo 1
        if taxa_moeda == 'BRL':
            continue
        chave = (str(row.get('Data', '')), taxa_moeda, taxa_qtd)
        if chave in taxa_ja_descontada:
            continue  # taxa já descontada de outra linha da mesma transação
        if chave not in vistos:
            vistos.add(chave)
            retirada = {c: row.get(c, '') for c in df_novo.columns}
            retirada['Moeda'] = taxa_moeda
            retirada['Quantidade'] = -taxa_qtd
            retirada['Taxa (%)'] = 0.0
            retirada['Taxa Moeda'] = taxa_moeda
            retirada['Taxa Quantidade'] = 0.0
            retirada['Tipo'] = 'Retirada'
            # Buscar preço histórico via Binance para custo de aquisição correto
            data_str = str(row.get('Data', ''))
            preco_taxa = buscar_preco_cripto(f"{taxa_moeda}BRL", data_str) or buscar_preco_cripto(f"{taxa_moeda}USDT", data_str)
            retirada['Preço'] = float(preco_taxa) if preco_taxa else 0.0
            retirada['Investimento'] = round(taxa_qtd * float(preco_taxa), 8) if preco_taxa else 0.0
            retiradas.append(retirada)

    if retiradas:
        df_novo = pd.concat([df_novo, pd.DataFrame(retiradas)], ignore_index=True)
    return df_novo


def _assinatura_csv():
    """Identifica a versão do transactions.csv em disco (tamanho + mtime).

    Usado para detectar gravação feita por fora do app — o app_rapido.py
    escreve no mesmo arquivo, e sem isso a aba Resumos ficaria desatualizada
    mesmo com as transações já carregadas.
    """
    try:
        caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'transactions.csv')
        st_arquivo = os.stat(caminho)
        return (st_arquivo.st_size, st_arquivo.st_mtime_ns)
    except OSError:
        return None


def save_data():
    """Salva as transações e resumos em arquivos."""
    try:
        # Usar caminho absoluto relativo ao script
        script_dir = os.path.dirname(os.path.abspath(__file__))
        transactions_file = os.path.join(script_dir, 'transactions.csv')
        summaries_file = os.path.join(script_dir, 'summaries.json')
        precos_file = os.path.join(script_dir, 'precos_atuais.json')
        
        # Salva transações
        st.session_state.transacoes.to_csv(transactions_file, index=False)
        # Marca a assinatura: esta gravação é do próprio app, então não deve
        # disparar reconstrução de resumos na próxima interação.
        st.session_state['_csv_assinatura'] = _assinatura_csv()
        mark_csv_synced(transactions_file, "calculadora")
        
        # Salva resumos
        with open(summaries_file, 'w') as f:
            json.dump(st.session_state.summaries, f, default=str)
        
        # Salva preços atuais
        with open(precos_file, 'w') as f:
            json.dump(st.session_state.precos_atuais, f)

        # Salva stakings
        if 'stakings_df' in st.session_state and not st.session_state.stakings_df.empty:
            stakings_file = os.path.join(script_dir, 'stakings.csv')
            st.session_state.stakings_df.to_csv(stakings_file, index=False)
        
        st.success("✅ Dados salvos com sucesso!")
    except Exception as e:
        st.error(f"❌ Erro ao salvar: {e}")
        raise

def load_data():
    """Carrega as transações e resumos dos arquivos."""
    try:
        # Usar caminho absoluto relativo ao script
        script_dir = os.path.dirname(os.path.abspath(__file__))
        transactions_file = os.path.join(script_dir, 'transactions.csv')
        summaries_file = os.path.join(script_dir, 'summaries.json')
        precos_file = os.path.join(script_dir, 'precos_atuais.json')
        
        # Carrega transações
        if os.path.exists(transactions_file):
            st.session_state.transacoes = pd.read_csv(transactions_file)
            # Converte tipos se necessário
            for col in ['Quantidade', 'Preço', 'Investimento', 'Taxa Quantidade']:
                if col in st.session_state.transacoes.columns:
                    st.session_state.transacoes[col] = pd.to_numeric(st.session_state.transacoes[col], errors='coerce')
            
            # Garante que Moeda está em UPPERCASE
            if 'Moeda' in st.session_state.transacoes.columns:
                st.session_state.transacoes['Moeda'] = st.session_state.transacoes['Moeda'].str.upper()
            
            # Garante que Taxa Moeda está em UPPERCASE
            if 'Taxa Moeda' in st.session_state.transacoes.columns:
                st.session_state.transacoes['Taxa Moeda'] = st.session_state.transacoes['Taxa Moeda'].str.upper()
            
            # Garante que existe coluna 'Corretora' e preenche com 'Binance' como padrão
            if 'Corretora' not in st.session_state.transacoes.columns:
                st.session_state.transacoes['Corretora'] = 'Binance'
            else:
                # Preenche valores vazios/NaN com 'Binance'
                st.session_state.transacoes['Corretora'] = st.session_state.transacoes['Corretora'].fillna('Binance')
                st.session_state.transacoes['Corretora'] = st.session_state.transacoes['Corretora'].replace('', 'Binance')

        
        # Carrega resumos
        if os.path.exists(summaries_file):
            with open(summaries_file, 'r') as f:
                st.session_state.summaries = json.load(f)

        # Carrega preços atuais personalizados
        if os.path.exists(precos_file):
            with open(precos_file, 'r') as f:
                st.session_state.precos_atuais = json.load(f)
        else:
            if 'precos_atuais' not in st.session_state:
                st.session_state.precos_atuais = {}

        # Carrega stakings
        stakings_file = os.path.join(script_dir, 'stakings.csv')
        if os.path.exists(stakings_file):
            st.session_state.stakings_df = pd.read_csv(stakings_file)
            st.session_state.stakings_df['data'] = pd.to_datetime(st.session_state.stakings_df['data'], errors='coerce')
            for col in ['quantidade', 'preco_usd', 'valor_brl']:
                if col in st.session_state.stakings_df.columns:
                    st.session_state.stakings_df[col] = pd.to_numeric(st.session_state.stakings_df[col], errors='coerce')
            if 'corretora' not in st.session_state.stakings_df.columns:
                st.session_state.stakings_df['corretora'] = 'Binance'
            else:
                st.session_state.stakings_df['corretora'] = st.session_state.stakings_df['corretora'].fillna('Binance').str.strip()
            if 'moeda' in st.session_state.stakings_df.columns:
                st.session_state.stakings_df['moeda'] = st.session_state.stakings_df['moeda'].str.strip().str.upper()
            
            # Dedup na carga (data+moeda+quantidade)
            antes = len(st.session_state.stakings_df)
            st.session_state.stakings_df = st.session_state.stakings_df.drop_duplicates(
                subset=['data', 'moeda', 'quantidade'], keep='first'
            ).reset_index(drop=True)
            if len(st.session_state.stakings_df) < antes:
                print(f"Dedup stakings: {antes} -> {len(st.session_state.stakings_df)}")

        # Recalcula resumos retroativamente quando o PTAX não foi preenchido
        if st.session_state.summaries and 'transacoes' in st.session_state:
            needs_rebuild = any(
                (resumo.get('usd_brl_rate') in [None, 0] or resumo.get('dolar_ptax') == 'N/A') and
                resumo.get('tipo') in ['Compra', 'Venda'] and
                (
                    (resumo.get('paid_symbol') == 'BRL' and resumo.get('received_symbol') in USD_STABLECOINS) or
                    (resumo.get('received_symbol') == 'BRL' and resumo.get('paid_symbol') in USD_STABLECOINS)
                )
                for resumo in st.session_state.summaries
            )
            if needs_rebuild:
                rebuild_summaries_from_transactions()

        # Detectar dessincronização entre summaries.json e transactions.csv e reconstruir
        if 'transacoes' in st.session_state and not st.session_state.transacoes.empty:
            _df_txn = st.session_state.transacoes
            _tipos_contaveis = ['Compra', 'Venda - Saída', 'Permuta - Saída', 'Transferência']
            _txn_count = int(_df_txn[_df_txn['Tipo'].isin(_tipos_contaveis)].shape[0])
            _sum_count = len(st.session_state.summaries)
            if _txn_count > _sum_count:
                rebuild_summaries_from_transactions()

        # Ordena resumos carregados por data/timestamp
        if st.session_state.summaries:
            st.session_state.summaries = sorted(
                st.session_state.summaries,
                key=lambda resumo: datetime.strptime(resumo['timestamp'], '%d/%m/%Y %H:%M')
            )
    except Exception as e:
        st.error(f"❌ Erro ao carregar: {e}")
        # Recalcula resumos retroativamente quando o PTAX não foi preenchido
        if st.session_state.summaries and 'transacoes' in st.session_state:
            needs_rebuild = any(
                (resumo.get('usd_brl_rate') in [None, 0] or resumo.get('dolar_ptax') == 'N/A') and
                resumo.get('tipo') in ['Compra', 'Venda'] and
                (
                    (resumo.get('paid_symbol') == 'BRL' and resumo.get('received_symbol') in USD_STABLECOINS) or
                    (resumo.get('received_symbol') == 'BRL' and resumo.get('paid_symbol') in USD_STABLECOINS)
                )
                for resumo in st.session_state.summaries
            )
            if needs_rebuild:
                rebuild_summaries_from_transactions()

        # Ordena resumos carregados por data/timestamp
        if st.session_state.summaries:
            st.session_state.summaries = sorted(
                st.session_state.summaries,
                key=lambda resumo: datetime.strptime(resumo['timestamp'], '%d/%m/%Y %H:%M')
            )
    except Exception as e:
        st.error(f"❌ Erro ao carregar: {e}")


def load_corretoras():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    corretoras_file = os.path.join(script_dir, 'corretoras.json')
    defaults = [
        {'nome': 'Binance', 'tipo': 'Exchange Internacional', 'pais': 'Malta', 'site': 'https://www.binance.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        {'nome': 'OKX', 'tipo': 'Exchange Internacional', 'pais': 'Brasil', 'site': 'https://www.okx.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Nacional'},
        {'nome': 'Bybit', 'tipo': 'Exchange Internacional', 'pais': 'BVI', 'site': 'https://www.bybit.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
    ]
    if os.path.exists(corretoras_file):
        try:
            with open(corretoras_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            objetos = []
            seen = set()
            for item in data.get('corretoras', []):
                nome = str(item.get('nome', '')).strip()
                if not nome or nome in seen:
                    continue
                objetos.append({
                    'nome': nome,
                    'tipo': item.get('tipo', 'Exchange'),
                    'pais': item.get('pais', ''),
                    'site': item.get('site', ''),
                    'cnpj': str(item.get('cnpj', '') or '').strip(),
                    'regulada': bool(item.get('regulada', False)),
                    'autocustodia': bool(item.get('autocustodia', False)),
                    'nacionalidade': item.get('nacionalidade', 'Internacional'),
                    'enderecos': [
                        {
                            'moeda': str(endereco.get('moeda') or '').strip().upper(),
                            'endereco': str(endereco.get('endereco') or '').strip(),
                            'rede': str(endereco.get('rede') or '').strip(),
                            'memo_tag': str(endereco.get('memo_tag') or '').strip(),
                        }
                        for endereco in (item.get('enderecos') or [])
                        if isinstance(endereco, dict)
                        and str(endereco.get('endereco') or '').strip()
                    ],
                })
                seen.add(nome)
            return objetos if objetos else defaults
        except Exception:
            return defaults
    return defaults


def _corretoras_file_signature():
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'corretoras.json')
    try:
        stat = os.stat(caminho)
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def infer_corretora_info(nome):
    """Retorna informações conhecidas de site, país, tipo e nacionalidade para corretoras populares."""
    if not nome:
        return {
            'tipo': 'Exchange',
            'pais': '',
            'site': '',
            'regulada': False,
            'autocustodia': False,
            'nacionalidade': 'Internacional'
        }

    normalized = nome.strip().lower()
    known = {
        'binance': {'tipo': 'Exchange Internacional', 'pais': 'Malta', 'site': 'https://www.binance.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'okx': {'tipo': 'Exchange Internacional', 'pais': 'Brasil', 'site': 'https://www.okx.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Nacional'},
        'bybit': {'tipo': 'Exchange Internacional', 'pais': 'BVI', 'site': 'https://www.bybit.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'coinbase': {'tipo': 'Exchange Internacional', 'pais': 'EUA', 'site': 'https://www.coinbase.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'kraken': {'tipo': 'Exchange Internacional', 'pais': 'EUA', 'site': 'https://www.kraken.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'bitstamp': {'tipo': 'Exchange Internacional', 'pais': 'Luxemburgo', 'site': 'https://www.bitstamp.net', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'mercado bitcoin': {'tipo': 'Exchange Brasileira', 'pais': 'Brasil', 'site': 'https://www.mercadobitcoin.com.br', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Nacional'},
        'foxbit': {'tipo': 'Exchange Brasileira', 'pais': 'Brasil', 'site': 'https://www.foxbit.com.br', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Nacional'},
        'novadax': {'tipo': 'Exchange Brasileira', 'pais': 'Brasil', 'site': 'https://www.novadax.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Nacional'},
        'binance us': {'tipo': 'Exchange Internacional', 'pais': 'EUA', 'site': 'https://www.binance.us', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'huobi': {'tipo': 'Exchange Internacional', 'pais': 'Seychelles', 'site': 'https://www.huobi.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'okcoin': {'tipo': 'Exchange Internacional', 'pais': 'EUA', 'site': 'https://www.okcoin.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'gate.io': {'tipo': 'Exchange Internacional', 'pais': 'Hong Kong', 'site': 'https://www.gate.io', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'bitfinex': {'tipo': 'Exchange Internacional', 'pais': 'Ilhas Virgens Britânicas', 'site': 'https://www.bitfinex.com', 'regulada': True, 'autocustodia': False, 'nacionalidade': 'Internacional'},
        'ftx': {'tipo': 'Exchange Internacional', 'pais': 'EUA', 'site': 'https://www.ftx.com', 'regulada': False, 'autocustodia': False, 'nacionalidade': 'Internacional'},
    }

    for key, info in known.items():
        if key in normalized:
            return info

    return {
        'tipo': 'Exchange',
        'pais': '',
        'site': '',
        'regulada': False,
        'autocustodia': False,
        'nacionalidade': 'Internacional'
    }


def save_corretoras(corretoras):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    corretoras_file = os.path.join(script_dir, 'corretoras.json')
    try:
        objetos = []
        seen = set()
        for entry in corretoras:
            if isinstance(entry, dict):
                nome = str(entry.get('nome', '')).strip()
                if not nome or nome in seen:
                    continue
                info = infer_corretora_info(nome)
                objetos.append({
                    'nome': nome,
                    'tipo': entry.get('tipo') or info['tipo'],
                    'pais': entry.get('pais') or info['pais'],
                    'site': entry.get('site') or info['site'],
                    'cnpj': str(entry.get('cnpj', '') or '').strip(),
                    'regulada': bool(entry.get('regulada', info['regulada'])),
                    'autocustodia': bool(entry.get('autocustodia', info['autocustodia'])),
                    'nacionalidade': entry.get('nacionalidade') or info.get('nacionalidade', 'Internacional'),
                    'enderecos': [
                        {
                            'moeda': str(endereco.get('moeda') or '').strip().upper(),
                            'endereco': str(endereco.get('endereco') or '').strip(),
                            'rede': str(endereco.get('rede') or '').strip(),
                            'memo_tag': str(endereco.get('memo_tag') or '').strip(),
                        }
                        for endereco in (entry.get('enderecos') or [])
                        if isinstance(endereco, dict)
                        and str(endereco.get('endereco') or '').strip()
                    ],
                })
            else:
                nome = str(entry).strip()
                if not nome or nome in seen:
                    continue
                info = infer_corretora_info(nome)
                objetos.append({
                    'nome': nome,
                    'tipo': info['tipo'],
                    'pais': info['pais'],
                    'site': info['site'],
                    'cnpj': '',
                    'regulada': info['regulada'],
                    'autocustodia': info['autocustodia'],
                    'nacionalidade': info['nacionalidade'],
                    'enderecos': [],
                })
            seen.add(nome)
        with open(corretoras_file, 'w', encoding='utf-8') as f:
            json.dump({'corretoras': objetos}, f, ensure_ascii=False, indent=2)
        st.session_state['_corretoras_file_signature'] = _corretoras_file_signature()
        return True
    except Exception as e:
        st.error(f"❌ Não foi possível salvar corretoras: {e}")
        return False


def get_corretoras():
    assinatura_arquivo = _corretoras_file_signature()
    if (
        assinatura_arquivo is not None
        and assinatura_arquivo
        != st.session_state.get('_corretoras_file_signature')
    ):
        st.session_state.corretoras = load_corretoras()
        st.session_state['_corretoras_file_signature'] = assinatura_arquivo
    base = st.session_state.get('corretoras', load_corretoras())
    nomes_base = []
    for item in base:
        if isinstance(item, dict):
            nome = str(item.get('nome', '')).strip()
            if nome:
                nomes_base.append(nome)
        else:
            nome = str(item).strip()
            if nome:
                nomes_base.append(nome)

    if 'transacoes' in st.session_state and not st.session_state.transacoes.empty:
        transacoes_corretoras = [str(c).strip() for c in st.session_state.transacoes['Corretora'].fillna('Binance').unique() if str(c).strip()]
        return sorted(set(nomes_base + transacoes_corretoras))
    return sorted(set(nomes_base))


def get_corretora_obj(nome):
    nome = str(nome).strip()
    if not nome:
        return None
    corretoras = st.session_state.get('corretoras', load_corretoras())
    for item in corretoras:
        if isinstance(item, dict) and item.get('nome', '').strip().lower() == nome.lower():
            return item
    return None


def update_corretora(nome, dados):
    corretoras = st.session_state.get('corretoras', load_corretoras())
    updated = []
    nome_lower = str(nome).strip().lower()
    found = False
    for item in corretoras:
        if isinstance(item, dict) and item.get('nome', '').strip().lower() == nome_lower:
            merged = {
                'nome': item.get('nome', nome).strip(),
                'tipo': dados.get('tipo', item.get('tipo', 'Exchange')),
                'pais': dados.get('pais', item.get('pais', '')),
                'site': dados.get('site', item.get('site', '')),
                'cnpj': str(dados.get('cnpj', item.get('cnpj', '')) or '').strip(),
                'regulada': bool(dados.get('regulada', item.get('regulada', False))),
                'autocustodia': bool(dados.get('autocustodia', item.get('autocustodia', False))),
                'nacionalidade': dados.get('nacionalidade', item.get('nacionalidade', 'Internacional')),
                'enderecos': dados.get('enderecos', item.get('enderecos', [])),
            }
            updated.append(merged)
            found = True
        else:
            updated.append(item)
    if found:
        if not save_corretoras(updated):
            return False
        st.session_state.corretoras = updated
        return True
    return False


# ===== Preço ao vivo =====

# get_binance_usd_brl_rate e buscar_preco_cripto já são cacheadas com
# ttl=3600, mas a chave delas é o instante pedido. Passando datetime.now() a
# chave nunca se repete, o cache nunca acerta, e o app refaz as mesmas buscas a
# cada rerun. Reduzir o instante ao balde de INTERVALO_VIVO faz a chave se
# repetir e o cache passar a valer de verdade.
INTERVALO_VIVO = 600  # 10 minutos, em segundos


def instante_ao_vivo():
    """Agora, arredondado para baixo até o balde de INTERVALO_VIVO.

    Duas chamadas dentro da mesma janela devolvem o mesmo instante, então a chave
    de cache do Streamlit se repete e a busca acontece uma vez por janela em vez
    de uma vez por clique.
    """
    agora = datetime.now()
    return datetime.fromtimestamp(
        int(agora.timestamp()) // INTERVALO_VIVO * INTERVALO_VIVO
    )


@st.cache_data(ttl=INTERVALO_VIVO, show_spinner=False)
def _buscar_lote(moedas):
    """Preço ao vivo de uma lista de moedas, em paralelo.

    Duas fases, na mesma precedência do código antigo: primeiro o par direto em
    BRL e, só para as moedas em que ele não existe, o par USDT. Pedir os dois
    pares de cada moeda dobraria as requisições sem mudar nenhum resultado.

    Antes o app buscava um par por vez dentro do laço de renderização: 45
    requisições sequenciais, cerca de 40 s, repetidas a cada rerun porque a chave
    de cache era o instante exato. Aqui o trabalho é distribuído e o resultado
    fica em cache por uma janela de INTERVALO_VIVO.
    """
    moedas = tuple(moedas)
    if not moedas:
        return {}
    momento = instante_ao_vivo().strftime("%d/%m/%Y %H:%M")
    lote = {}

    def _faz(pares):
        with ThreadPoolExecutor(max_workers=12) as pool:
            return list(pool.map(lambda p: buscar_preco_cripto(p, momento), pares))

    for par, preco in zip([f"{m}BRL" for m in moedas], _faz([f"{m}BRL" for m in moedas])):
        if preco:
            lote[par] = preco

    faltando = [m for m in moedas if f"{m}BRL" not in lote]
    if faltando:
        for par, preco in zip([f"{m}USDT" for m in faltando], _faz([f"{m}USDT" for m in faltando])):
            if preco:
                lote[par] = preco
    return lote


def lote_precos_vivo():
    """Preço ao vivo de todas as moedas que o app exibe.

    O preço de uma moeda não depende da etiqueta de corretora, então basta uma
    moeda por vez, para o app inteiro. Compartilhado pelas abas para que o lote
    seja buscado uma vez e reaproveitado.
    """
    moedas = set()
    df = st.session_state.get('transacoes', None)
    if df is not None and not df.empty:
        for moeda in df['Moeda'].dropna().str.upper().unique():
            moeda = str(moeda).strip().upper()
            if moeda and moeda != 'BRL':
                moedas.add(moeda)
    return _buscar_lote(sorted(moedas))


def preco_ao_vivo_brl(moeda, lote):
    """Preço ao vivo da moeda em BRL, a partir do lote já buscado.

    Mantém a ordem do código antigo: tenta o par direto em BRL e, se esse par não
    existir na Binance, cai no par USDT convertido pela taxa do dia.
    """
    direto = lote.get(f"{moeda}BRL")
    if direto:
        return direto
    em_usdt = lote.get(f"{moeda}USDT")
    if em_usdt:
        taxa = get_binance_usd_brl_rate(instante_ao_vivo())
        if taxa:
            return em_usdt * taxa
    return None


def _overrides_preco():
    if 'precos_override' not in st.session_state:
        st.session_state.precos_override = {}
    return st.session_state.precos_override


def get_preco_padrao(corretora, moeda, preco_atual_auto, cmp):
    """Preço a mostrar na caixa 'Preço Atual (R$)'.

    Prioridade:
      1. o que foi digitado à mão para esta moeda (override)
      2. o preço ao vivo da Binance, quando existe
      3. o valor antigo de precos_atuais.json
      4. o CMP (preço médio)

    Antes o valor do JSON ganhava sempre, e o app mostrava preços de meses atrás
    mesmo tendo acabado de buscar o preço atual. Desligando 'usar_preco_vivo' na
    barra lateral volta exatamente o comportamento antigo.
    """
    chave_preco = f"{corretora}_{moeda}"
    salvo = st.session_state.precos_atuais.get(chave_preco)
    if not st.session_state.get('usar_preco_vivo', True):
        if salvo is not None:
            return salvo
        return preco_atual_auto if preco_atual_auto and preco_atual_auto > 0 else (cmp or 0.0)
    override = _overrides_preco().get(chave_preco)
    if override is not None and override > 0:
        return override
    if preco_atual_auto and preco_atual_auto > 0:
        return preco_atual_auto
    if salvo is not None:
        return salvo
    return cmp if cmp and cmp > 0 else 0.0


def infer_usd_brl_rate_from_rows(rows):
    for _, row in rows.iterrows():
        moeda = str(row.get('Moeda', '')).upper()
        qtd = row.get('Quantidade', 0.0)
        invest = row.get('Investimento', 0.0)
        if moeda in USD_STABLECOINS and qtd and invest:
            try:
                return abs(float(invest) / float(qtd))
            except Exception:
                continue
    return None


def _selecionar_linha_companheira(candidatas, linha):
    """Prefere o Index compartilhado ou o timestamp preciso; preserva o fallback legado."""
    if candidatas.empty:
        return candidatas

    def valor_presente(valor):
        return valor is not None and not pd.isna(valor) and str(valor).strip() not in ("", "nan", "None")

    def normalizar_index(valor):
        numero = pd.to_numeric(valor, errors='coerce')
        if pd.notna(numero):
            return str(int(numero)) if float(numero).is_integer() else str(float(numero))
        return str(valor).strip()

    index_linha = linha.get('Index')
    index_valido = valor_presente(index_linha)
    if index_valido and 'Index' in candidatas.columns:
        indices_candidatas_validos = candidatas['Index'].map(valor_presente)
        mesmo_index = candidatas[
            indices_candidatas_validos & candidatas['Index'].map(
                lambda valor: valor_presente(valor) and normalizar_index(valor) == normalizar_index(index_linha)
            )
        ]
        if not mesmo_index.empty:
            return mesmo_index.iloc[[0]]
        if indices_candidatas_validos.any():
            return candidatas.iloc[0:0]

    data_precisa = linha.get('_DataHoraPrecisa')
    if pd.notna(data_precisa) and '_DataHoraPrecisa' in candidatas.columns:
        mesmo_horario = candidatas[candidatas['_DataHoraPrecisa'] == data_precisa]
        if not mesmo_horario.empty:
            return mesmo_horario.iloc[[0]]

    tem_metadados = index_valido or pd.notna(data_precisa)
    if 'Index' in candidatas.columns:
        tem_metadados = tem_metadados or candidatas['Index'].map(valor_presente).any()
    if '_DataHoraPrecisa' in candidatas.columns:
        tem_metadados = tem_metadados or candidatas['_DataHoraPrecisa'].notna().any()

    tem_horario_preciso = (
        pd.notna(data_precisa)
        or ('_DataHoraPrecisa' in candidatas.columns and candidatas['_DataHoraPrecisa'].notna().any())
    )
    if tem_horario_preciso:
        return candidatas.iloc[0:0]
    if len(candidatas) == 1:
        return candidatas.iloc[[0]]
    if tem_metadados:
        return candidatas.iloc[0:0]
    return candidatas.iloc[[0]]


def rebuild_summaries_from_transactions():
    """Reconstrói os resumos com base nas transações registradas."""
    if 'transacoes' not in st.session_state or st.session_state.transacoes.empty:
        st.session_state.summaries = []
        return

    df = st.session_state.transacoes.copy()
    if 'Data' in df.columns:
        df['Data'] = pd.to_datetime(df['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
    if 'DataHoraCompleta' in df.columns:
        df['_DataHoraPrecisa'] = pd.to_datetime(
            df['DataHoraCompleta'], format='%d/%m/%Y %H:%M:%S', errors='coerce'
        )
    else:
        df['_DataHoraPrecisa'] = pd.NaT
    for col in ['Quantidade', 'Preço', 'Investimento', 'Taxa Quantidade']:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
    df = df.sort_values('Data')

    new_summaries = []

    compra_rows = df[df['Tipo'] == 'Compra']
    for _, row in compra_rows.iterrows():
        moeda_entrada = row['Moeda']
        qty_entrada = float(row['Quantidade'])
        moeda_saida = 'BRL'
        qty_saida = float(row['Investimento'])
        usd_brl_rate = None
        preco_cripto_brl = float(row['Preço']) if row.get('Preço') else None
        summary = build_transaction_summary(
            'Compra', moeda_saida, qty_saida, moeda_entrada, qty_entrada,
            row.get('Taxa Moeda', ''), row.get('Taxa Quantidade', 0.0),
            usd_brl_rate, row['Data'], preco_cripto_brl
        )
        new_summaries.append(summary)

    venda_rows = df[df['Tipo'].str.startswith('Venda')].copy()
    venda_pendentes = venda_rows.copy()
    while not venda_pendentes.empty:
        row = venda_pendentes.iloc[0]
        base_data = row['Data']
        expected_tipo = 'Venda - Entrada' if row['Tipo'].endswith('Saída') else 'Venda - Saída'
        candidatas = venda_pendentes[
            (venda_pendentes['Data'] == base_data) & (venda_pendentes['Tipo'] == expected_tipo)
        ]
        companion = _selecionar_linha_companheira(candidatas, row)
        if not companion.empty:
            companion_row = companion.iloc[0]
            saida = row if row['Tipo'].endswith('Saída') else companion_row
            entrada = companion_row if row['Tipo'].endswith('Saída') else row
            usd_brl_rate = infer_usd_brl_rate_from_rows(pd.DataFrame([saida, entrada]))
            summary = build_transaction_summary(
                'Venda', saida['Moeda'], abs(float(saida['Quantidade'])), entrada['Moeda'], float(entrada['Quantidade']),
                saida.get('Taxa Moeda', '') or entrada.get('Taxa Moeda', ''),
                abs(float(saida.get('Taxa Quantidade', 0.0))) or abs(float(entrada.get('Taxa Quantidade', 0.0))),
                usd_brl_rate, base_data
            )
            new_summaries.append(summary)
            venda_pendentes = venda_pendentes.drop([row.name, companion_row.name], errors='ignore')
        else:
            venda_pendentes = venda_pendentes.drop(row.name, errors='ignore')

    permuta_rows = df[df['Tipo'].str.startswith('Permuta')].copy()
    permuta_pendentes = permuta_rows.copy()
    while not permuta_pendentes.empty:
        row = permuta_pendentes.iloc[0]
        base_data = row['Data']
        expected_tipo = 'Permuta - Entrada' if row['Tipo'].endswith('Saída') else 'Permuta - Saída'
        candidatas = permuta_pendentes[
            (permuta_pendentes['Data'] == base_data) & (permuta_pendentes['Tipo'] == expected_tipo)
        ]
        companion = _selecionar_linha_companheira(candidatas, row)
        if not companion.empty:
            saida = row if row['Tipo'].endswith('Saída') else companion.iloc[0]
            entrada = companion.iloc[0] if row['Tipo'].endswith('Saída') else row
            usd_brl_rate = infer_usd_brl_rate_from_rows(pd.DataFrame([saida, entrada]))
            inv_entrada = abs(float(entrada.get('Investimento', 0.0) or 0.0))
            inv_saida = abs(float(saida.get('Investimento', 0.0) or 0.0))
            inv_permuta = max(inv_entrada, inv_saida) or None
            summary_recebido = build_transaction_summary(
                'Permuta', saida['Moeda'], abs(float(saida['Quantidade'])), entrada['Moeda'], float(entrada['Quantidade']),
                saida.get('Taxa Moeda', '') or entrada.get('Taxa Moeda', ''),
                abs(float(saida.get('Taxa Quantidade', 0.0))) or abs(float(entrada.get('Taxa Quantidade', 0.0))),
                usd_brl_rate, base_data, inv_permuta,
                inv_saida_brl=inv_saida, inv_entrada_brl=inv_entrada
            )
            summary_pago = build_transaction_summary(
                'Permuta', entrada['Moeda'], float(entrada['Quantidade']), saida['Moeda'], abs(float(saida['Quantidade'])),
                saida.get('Taxa Moeda', '') or entrada.get('Taxa Moeda', ''),
                abs(float(saida.get('Taxa Quantidade', 0.0))) or abs(float(entrada.get('Taxa Quantidade', 0.0))),
                usd_brl_rate, base_data, inv_permuta,
                inv_saida_brl=inv_entrada, inv_entrada_brl=inv_saida
            )
            new_summaries.append(summary_recebido)
            new_summaries.append(summary_pago)
            permuta_pendentes = permuta_pendentes.drop([row.name, companion.iloc[0].name], errors='ignore')
        else:
            permuta_pendentes = permuta_pendentes.drop(row.name, errors='ignore')

    # Processar transferências
    transferencia_rows = df[df['Tipo'] == 'Transferência'].copy()
    transferencia_pendentes = transferencia_rows.copy()
    while not transferencia_pendentes.empty:
        row = transferencia_pendentes.iloc[0]
        base_data = row['Data']
        moeda = row['Moeda']
        corretora = row['Corretora']
        qty = float(row['Quantidade'])
        
        # Encontrar o par: saída (negativa) e entrada (positiva) na mesma data e moeda
        if qty < 0:  # Saída — buscar entrada correspondente
            candidatas = transferencia_pendentes[
                (transferencia_pendentes['Data'] == base_data) & 
                (transferencia_pendentes['Moeda'] == moeda) & 
                (transferencia_pendentes['Quantidade'] > 0) &
                (transferencia_pendentes['Corretora'] != corretora)
            ]
            entrada = _selecionar_linha_companheira(candidatas, row)
            if not entrada.empty:
                entrada_row = entrada.iloc[0]
                usd_brl_rate = None
                summary = build_transaction_summary(
                    'Transferência', moeda, abs(qty), moeda, float(entrada_row['Quantidade']),
                    row.get('Taxa Moeda', ''), row.get('Taxa Quantidade', 0.0),
                    usd_brl_rate, base_data
                )
                new_summaries.append(summary)
                transferencia_pendentes = transferencia_pendentes.drop([row.name, entrada_row.name], errors='ignore')
            else:
                transferencia_pendentes = transferencia_pendentes.drop(row.name, errors='ignore')
        else:  # Entrada — buscar saída correspondente
            candidatas = transferencia_pendentes[
                (transferencia_pendentes['Data'] == base_data) & 
                (transferencia_pendentes['Moeda'] == moeda) & 
                (transferencia_pendentes['Quantidade'] < 0) &
                (transferencia_pendentes['Corretora'] != corretora)
            ]
            saida = _selecionar_linha_companheira(candidatas, row)
            if not saida.empty:
                saida_row = saida.iloc[0]
                usd_brl_rate = None
                summary = build_transaction_summary(
                    'Transferência', moeda, abs(float(saida_row['Quantidade'])), moeda, float(qty),
                    saida_row.get('Taxa Moeda', ''), saida_row.get('Taxa Quantidade', 0.0),
                    usd_brl_rate, base_data
                )
                new_summaries.append(summary)
                transferencia_pendentes = transferencia_pendentes.drop([row.name, saida_row.name], errors='ignore')
            else:
                transferencia_pendentes = transferencia_pendentes.drop(row.name, errors='ignore')

    st.session_state.summaries = sorted(
        new_summaries,
        key=lambda summary: datetime.strptime(summary['timestamp'], '%d/%m/%Y %H:%M')
    )


def parse_brl_amount(valor):
    if valor is None:
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    if isinstance(valor, str):
        texto = valor.replace('R$', '').strip()
        texto = texto.replace(' ', '')

        if ',' in texto and '.' in texto:
            # Detect format by last separator: Brazilian uses '.' as thousand and ',' as decimal;
            # English-style values use ',' as thousand and '.' as decimal.
            if texto.rfind(',') > texto.rfind('.'):
                texto = texto.replace('.', '').replace(',', '.')
            else:
                texto = texto.replace(',', '')
        elif ',' in texto:
            texto = texto.replace('.', '').replace(',', '.')
        else:
            texto = texto.replace(',', '')

        try:
            return float(texto)
        except Exception:
            return 0.0
    return 0.0




def recalculate_summaries():
    """Recalcula os resumos com base nas transações registradas."""
    try:
        # Rebuild summaries based on the transaction log
        rebuild_summaries_from_transactions()
        save_data()
        st.success("✅ Resumos recalculados e salvos com sucesso.")
    except Exception as e:
        st.error(f"❌ Erro ao recalcular resumos: {e}")


BINANCE_TICKER_ALIAS = {
    "HOLO": "HOT",
}


def _buscar_preco_brl(moeda, data_str, data_dt):
    """Busca preço histórico de uma moeda em BRL via Binance."""
    moeda = str(moeda).upper()
    moeda = BINANCE_TICKER_ALIAS.get(moeda, moeda)
    if moeda == 'BRL':
        return 1.0
    if moeda in USD_STABLECOINS:
        usd_brl = get_binance_usd_brl_rate(data_dt)
        return usd_brl or 5.0
    preco = buscar_preco_cripto(f"{moeda}BRL", data_str)
    if not preco:
        usd_brl = get_binance_usd_brl_rate(data_dt)
        preco_usd = buscar_preco_cripto(f"{moeda}USDT", data_str)
        if preco_usd and usd_brl:
            preco = preco_usd * usd_brl
    return preco


def recalcular_tudo():
    """Recalcula absolutamente tudo de forma cronológica:
    - Compras: preenche Preço/Investimento faltantes
    - Vendas: preenche Preço/Investimento faltantes
    - Permutas: preenche Preço/Investimento faltantes em ambas as pernas
    - Transferências: preenche custo (Investimento) faltante
    - Reconstrói todos os summaries em ordem cronológica
    """
    if 'transacoes' not in st.session_state or st.session_state.transacoes.empty:
        st.warning("Nenhuma transação encontrada.")
        return

    df = st.session_state.transacoes.copy()
    df['Quantidade'] = pd.to_numeric(df['Quantidade'], errors='coerce').fillna(0.0)
    df['Investimento'] = pd.to_numeric(df['Investimento'], errors='coerce').fillna(0.0)
    df['Preço'] = pd.to_numeric(df['Preço'], errors='coerce').fillna(0.0)
    df['Data_DT'] = pd.to_datetime(df['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
    df = df.sort_values('Data_DT').reset_index(drop=True)

    corrigidos = 0
    erros = []

    for idx, row in df.iterrows():
        tipo = str(row.get('Tipo', ''))
        moeda = str(row.get('Moeda', '')).upper()
        qty = float(row.get('Quantidade', 0.0) or 0.0)
        inv = float(row.get('Investimento', 0.0) or 0.0)
        preco_atual = float(row.get('Preço', 0.0) or 0.0)
        data_str = str(row['Data'])
        data_dt = row['Data_DT']

        # Só corrigir linhas com Investimento ou Preço zerados/faltantes
        if abs(inv) > 0 and preco_atual > 0:
            continue

        # --- COMPRA (cripto recebida, BRL pago) ---
        if tipo == 'Compra' and qty > 0 and moeda not in ('BRL', ''):
            if abs(inv) == 0 and preco_atual == 0:
                preco = _buscar_preco_brl(moeda, data_str, data_dt)
                if preco:
                    df.at[idx, 'Preço'] = preco
                    df.at[idx, 'Investimento'] = round(qty * preco, 8)
                    corrigidos += 1
                else:
                    erros.append(f"Compra: sem preço para {moeda} em {data_str}")
            elif preco_atual == 0 and abs(inv) > 0:
                df.at[idx, 'Preço'] = round(abs(inv) / qty, 8) if qty != 0 else 0
                corrigidos += 1

        # --- VENDA (Saída e Entrada) ---
        elif tipo in ('Venda - Saída', 'Venda - Entrada'):
            if abs(inv) == 0 and preco_atual == 0 and abs(qty) > 0:
                preco = _buscar_preco_brl(moeda, data_str, data_dt)
                if preco:
                    valor = round(preco * abs(qty), 8)
                    df.at[idx, 'Preço'] = preco
                    df.at[idx, 'Investimento'] = -valor if qty < 0 else valor
                    corrigidos += 1
                else:
                    erros.append(f"Venda: sem preço para {moeda} em {data_str}")
            elif preco_atual == 0 and abs(inv) > 0 and abs(qty) > 0:
                df.at[idx, 'Preço'] = round(abs(inv) / abs(qty), 8)
                corrigidos += 1

        # --- PERMUTA (pares com mesmo timestamp) ---
        elif tipo == 'Permuta - Saída' and abs(inv) == 0:
            qty_saida = abs(qty)
            preco = _buscar_preco_brl(moeda, data_str, data_dt)
            if preco and qty_saida > 0:
                valor = round(preco * qty_saida, 8)
                df.at[idx, 'Investimento'] = -valor
                df.at[idx, 'Preço'] = preco
                # Preencher perna de entrada correspondente
                entradas = df[(df['Data'] == data_str) & (df['Tipo'] == 'Permuta - Entrada') & (abs(df['Investimento']) == 0)]
                for e_idx, e_row in entradas.iterrows():
                    e_qty = abs(float(e_row['Quantidade']))
                    df.at[e_idx, 'Investimento'] = valor
                    df.at[e_idx, 'Preço'] = round(valor / e_qty, 8) if e_qty > 0 else 0
                corrigidos += 1
            else:
                erros.append(f"Permuta: sem preço para {moeda} em {data_str}")

        # --- TRANSFERÊNCIA (preenche custo se zerado) ---
        elif tipo == 'Transferência' and abs(inv) == 0 and moeda not in ('BRL', '') and abs(qty) > 0:
            preco = _buscar_preco_brl(moeda, data_str, data_dt)
            if preco:
                valor = round(preco * abs(qty), 8)
                df.at[idx, 'Investimento'] = -valor if qty < 0 else valor
                df.at[idx, 'Preço'] = preco
                corrigidos += 1
            else:
                erros.append(f"Transferência: sem preço para {moeda} em {data_str}")

        # --- ENTRADA INICIAL / DEPÓSITO / STAKING ---
        elif tipo in ('Entrada Inicial', 'Depósito', 'Staking', 'Airdrop') and abs(inv) == 0 and abs(qty) > 0 and moeda not in ('BRL', ''):
            preco = _buscar_preco_brl(moeda, data_str, data_dt)
            if preco:
                df.at[idx, 'Preço'] = preco
                df.at[idx, 'Investimento'] = round(preco * abs(qty), 8)
                corrigidos += 1
            else:
                erros.append(f"{tipo}: sem preço para {moeda} em {data_str}")

    # Salvar CSV atualizado (ordenado cronologicamente)
    df_save = df.drop(columns=['Data_DT'], errors='ignore')
    df_save.to_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'transactions.csv'), index=False)
    st.session_state.transacoes = df_save

    # Reconstruir summaries cronologicamente
    rebuild_summaries_from_transactions()
    save_data()

    st.success(f"✅ Recálculo completo! {corrigidos} transação(ões) com valores preenchidos.")
    if erros:
        with st.expander(f"⚠️ {len(erros)} erro(s) ao buscar preços"):
            for e in erros:
                st.write(f"- {e}")


def recalculate_summary_fields(summary):
    """Recalcula os campos calculados de um resumo."""
    tipo = summary['tipo']
    usd_brl_rate = summary.get('usd_brl_rate', 0.0)
    
    # Recalcular campos de display
    summary['received'] = format_quantity(summary['received_qty'], summary['received_symbol'])
    
    if 'paid_qty' in summary and summary['paid_qty'] > 0:
        summary['paid'] = format_quantity(summary['paid_qty'], summary['paid_symbol'])
    elif 'sold' in summary:
        summary['sold'] = format_quantity(summary['paid_qty'], summary['paid_symbol'])
    
    summary['fee'] = format_quantity(summary['taxa_qty'], summary['taxa_moeda'])
    summary['dolar_ptax'] = format_brl(usd_brl_rate) if usd_brl_rate else 'N/A'
    
    # Recalcular valores monetários
    if tipo == 'Compra':
        total_local = to_local(summary['paid_qty'], summary['paid_symbol'], usd_brl_rate, None)
        price_local = total_local / summary['received_qty'] if summary['received_qty'] else 0.0
        price_usd = price_local / usd_brl_rate if usd_brl_rate else 0.0
        
        summary['price_local'] = format_brl(price_local)
        summary['price_usd'] = format_usd(price_usd)
        summary['total_purchase'] = total_local
        summary['total_local'] = total_local
        summary['total_purchase_display'] = format_brl(total_local)
        summary['profit_local'] = 0.0
        summary['profit_display'] = format_brl(0.0)
        summary['limit_value_display'] = format_brl(total_local)
        
    elif tipo == 'Venda':
        total_local = to_local(summary['received_qty'], summary['received_symbol'], usd_brl_rate, None)
        price_local = total_local / summary['paid_qty'] if summary['paid_qty'] else 0.0
        price_usd = (summary['received_qty'] / summary['paid_qty']) if summary['paid_qty'] and summary['received_symbol'] in USD_STABLECOINS else (price_local / usd_brl_rate if usd_brl_rate else 0.0)
        
        cost_basis = get_average_cost_basis(summary['paid_symbol'], summary['paid_qty'])
        profit_local = total_local - cost_basis if cost_basis is not None else 0.0
        
        summary['price_local'] = format_brl(price_local)
        summary['price_usd'] = format_usd(price_usd)
        summary['total_sale'] = total_local
        summary['total_sale_display'] = format_brl(total_local)
        summary['total_purchase_display'] = format_brl(total_local)
        summary['profit_local'] = profit_local
        summary['profit_display'] = format_brl(profit_local)
        summary['limit_value_display'] = format_brl(total_local)
        
    elif tipo == 'Permuta':
        total_local_in = to_local(summary['received_qty'], summary['received_symbol'], usd_brl_rate, None)
        total_local_out = to_local(summary['paid_qty'], summary['paid_symbol'], usd_brl_rate, None)
        
        if summary['received_symbol'] in USD_STABLECOINS:
            price_local_value = usd_brl_rate or 1.0
            price_usd_value = 1.0
        else:
            price_local_value = total_local_in / summary['received_qty'] if summary['received_qty'] else 0.0
            price_usd_value = price_local_value / (usd_brl_rate or 1.0)
        
        summary['price_local'] = format_brl(price_local_value)
        summary['price_usd'] = format_usd(price_usd_value)
        summary['total_sale_display'] = format_brl(total_local_out)
        summary['total_purchase_display'] = format_brl(total_local_in)
        summary['profit_local'] = total_local_in - total_local_out
        summary['profit_display'] = format_brl(total_local_in - total_local_out)
        summary['limit_value_display'] = format_brl(total_local_in)


DATA_FILES = [
    'transactions.csv',
    'summaries.json',
    'precos_atuais.json',
    'stakings.csv',
    'corretoras.json',
]

SYSTEM_FILES = [
    'app.py',
    'app_rapido.py',
    'app_binance.py',
    'requirements.txt',
    'README.md',
    'consulta_precos.py',
    'calcular_lucro_padronizado.py',
    'abrir_tres_apps.ps1',
    'run_ir.ps1',
    'run_rapido.ps1',
    'run_binance.ps1',
    '.gitignore',
]

SYSTEM_FOLDERS = ['utils']


def create_backup(backup_type='dados', notes=''):
    """Cria backup de dados ou do sistema com observação opcional."""
    try:
        if not os.path.exists('backups'):
            os.makedirs('backups')

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = f"backups/{backup_type}_{timestamp}"
        os.makedirs(backup_dir, exist_ok=True)

        files = DATA_FILES if backup_type == 'dados' else SYSTEM_FILES
        for file in files:
            if os.path.exists(file):
                shutil.copy(file, f"{backup_dir}/{file}")

        if backup_type == 'sistema':
            for folder in SYSTEM_FOLDERS:
                if os.path.exists(folder):
                    shutil.copytree(folder, f"{backup_dir}/{folder}", dirs_exist_ok=True)

        info = {'tipo': backup_type, 'timestamp': timestamp, 'observacao': notes}
        with open(f"{backup_dir}/backup_info.json", 'w', encoding='utf-8') as f:
            json.dump(info, f, ensure_ascii=False)

        return timestamp, backup_dir
    except Exception as e:
        st.error(f"❌ Erro ao criar backup: {e}")
        return None, None


def list_backups(backup_type=None):
    """Lista backups disponíveis, opcionalmente filtrando por tipo."""
    try:
        if not os.path.exists('backups'):
            return []

        backups = []
        for item in sorted(os.listdir('backups'), reverse=True):
            backup_path = f"backups/{item}"
            if not os.path.isdir(backup_path):
                continue
            info_file = f"{backup_path}/backup_info.json"
            if os.path.exists(info_file):
                with open(info_file, 'r', encoding='utf-8') as f:
                    info = json.load(f)
                tipo = info.get('tipo', 'completo')
                if backup_type and tipo != backup_type:
                    continue
                obs = info.get('observacao', '')
                timestamp_str = info.get('timestamp', '')
            else:
                tipo = 'completo'
                if backup_type and backup_type != 'completo':
                    continue
                timestamp_str = item.replace('backup_', '')
                obs = ''

            try:
                dt = datetime.strptime(timestamp_str, "%Y%m%d_%H%M%S")
                display_name = dt.strftime("%d/%m/%Y %H:%M:%S")
                if obs:
                    display_name += f" — {obs}"
                backups.append((backup_path, display_name, timestamp_str, tipo, obs))
            except:
                try:
                    dt = datetime.strptime(timestamp_str, "%Y%m%d_%H%M%S_%f")
                    display_name = dt.strftime("%d/%m/%Y %H:%M:%S.%f")[:-3]
                    if obs:
                        display_name += f" — {obs}"
                    backups.append((backup_path, display_name, timestamp_str, tipo, obs))
                except:
                    pass
        return backups
    except Exception as e:
        st.error(f"❌ Erro ao listar backups: {e}")
        return []


def restore_backup(backup_path, backup_type=None):
    """Restaura backup de dados ou do sistema."""
    try:
        info_file = f"{backup_path}/backup_info.json"
        if backup_type is None and os.path.exists(info_file):
            with open(info_file, 'r', encoding='utf-8') as f:
                backup_type = json.load(f).get('tipo', 'completo')

        if backup_type in ('dados', 'completo'):
            for file in DATA_FILES:
                backup_file = f"{backup_path}/{file}"
                if os.path.exists(backup_file):
                    shutil.copy(backup_file, file)
            load_data()

        if backup_type in ('sistema', 'completo'):
            for file in SYSTEM_FILES:
                backup_file = f"{backup_path}/{file}"
                if os.path.exists(backup_file):
                    shutil.copy(backup_file, file)
            for folder in SYSTEM_FOLDERS:
                backup_folder = f"{backup_path}/{folder}"
                if os.path.exists(backup_folder):
                    if os.path.exists(folder):
                        shutil.rmtree(folder)
                    shutil.copytree(backup_folder, folder)

        if backup_type in ('dados',):
            st.success("✅ Dados restaurados! Clique em 'Recalcular Tudo' para atualizar os resumos.")
            st.rerun()
        else:
            st.warning("⚠️ Sistema restaurado! Recarregue a página (F5) para aplicar as mudanças.")
            st.rerun()
    except Exception as e:
        st.error(f"❌ Erro ao restaurar backup: {e}")


def format_brl(valor):
    return f"R$ {valor:,.2f}" if valor is not None else "R$ 0,00"


def format_usd(valor):
    return f"$ {valor:,.12f}" if valor is not None else "$ 0,00"


# ===== Cache de preços históricos em disco (precos_historicos.csv) =====
# Por que existe: a coluna Preco do transactions.csv está vazia na maioria das
# linhas, e a reconstrução de resumos roda a cada início do servidor porque a
# assinatura do CSV mora no session_state, que nasce vazio. O resultado eram
# ~900 buscas de kline na Binance, em série, de 12 a 25 minutos, toda abertura.
#
# O transactions.csv NÃO é tocado por nada daqui. O cache é um arquivo à parte,
# com a chave (simbolo, startTime_ms) — exatamente o que é pedido à Binance. O
# valor lido do disco é o mesmo que a API devolveria, só não é buscado de novo.
# Quem chama continua recebendo float ou None, igual antes.

_PRECO_CACHE_ARQ = 'precos_historicos.csv'
_preco_cache_lock = threading.Lock()
_preco_cache = {}
_preco_cache_mtime = None

# Sentinel: distingue "não está no cache" de "está no cache e não tinha kline".
_NAO_CACHED = object()


def _caminho_preco_cache():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), _PRECO_CACHE_ARQ)


def _tabela_precos():
    """Mapa (simbolo, start_ms) -> preço. Relê o CSV só quando o arquivo muda."""
    # As DUAS precisam de global: a função também faz `_preco_cache = {}` no
    # ramo de arquivo ausente, e sem declarar isso o Python trata o nome como
    # local e o `return _preco_cache` do cache já carregado estoura
    # UnboundLocalError.
    global _preco_cache, _preco_cache_mtime
    caminho = _caminho_preco_cache()
    try:
        mtime = os.path.getmtime(caminho)
    except OSError:
        with _preco_cache_lock:
            _preco_cache = {}
            _preco_cache_mtime = None
        return _preco_cache

    if mtime == _preco_cache_mtime:
        return _preco_cache

    tabela = {}
    try:
        with open(caminho, 'r', encoding='utf-8', newline='') as f:
            for linha in csv_module.DictReader(f):
                simbolo = (linha.get('simbolo') or '').strip().upper()
                ms = (linha.get('start_time_ms') or '').strip()
                if not simbolo or not ms:
                    continue
                try:
                    chave = (simbolo, int(float(ms)))
                except ValueError:
                    continue
                bruto = (linha.get('preco_usd') or '').strip()
                if bruto:
                    try:
                        tabela[chave] = float(bruto)
                    except ValueError:
                        continue
                else:
                    # preco_usd vazio = a Binance respondeu e disse que não havia
                    # kline naquele minuto. Ausência real, não falha de rede, então
                    # vale guardar para não repetir a consulta.
                    tabela[chave] = None
    except (OSError, ValueError, csv_module.Error, UnicodeDecodeError):
        return _preco_cache

    with _preco_cache_lock:
        _preco_cache = tabela
        _preco_cache_mtime = mtime
    return _preco_cache


def _preco_no_cache(simbolo, start_ms):
    """Preço guardado, ou _NAO_CACHED se a chave ainda não foi buscada."""
    return _tabela_precos().get((simbolo.upper(), start_ms), _NAO_CACHED)


def _guarda_preco(simbolo, start_ms, preco_usd):
    """Acrescenta uma linha ao CSV de cache.

    Nunca levanta erro: se o disco falhar, o pior caso é buscar na Binance de
    novo, e é muito melhor do que derrubar o app por causa de cache.
    """
    global _preco_cache_mtime
    with _preco_cache_lock:
        _preco_cache[(simbolo.upper(), start_ms)] = preco_usd
        try:
            caminho = _caminho_preco_cache()
            precisa_cabecalho = (not os.path.exists(caminho)) or os.path.getsize(caminho) == 0
            with open(caminho, 'a', encoding='utf-8', newline='') as f:
                if precisa_cabecalho:
                    f.write('simbolo,data_hora,start_time_ms,preco_usd\n')
                # repr() do float: string mais curta que volta exatamente ao mesmo
                # float, então o cache não perde precisão em relação à API.
                f.write('%s,%s,%d,%s\n' % (
                    simbolo.upper(),
                    datetime.fromtimestamp(start_ms / 1000).strftime('%d/%m/%Y %H:%M'),
                    start_ms,
                    '' if preco_usd is None else repr(preco_usd),
                ))
            _preco_cache_mtime = os.path.getmtime(caminho)
        except (OSError, ValueError):
            pass


@st.cache_data(ttl=3600)
def get_crypto_usd_price(simbolo, data_hora):
    """
    Busca preço de criptomoeda em USD na Binance para uma data/hora específica.
    simbolo: Ex: 'BTC', 'ETH', 'SOL'
    data_hora: datetime object

    Procura primeiro no cache em disco (precos_historicos.csv). A resposta da
    Binance para um (simbolo, startTime) é sempre a mesma, então guardar o
    resultado evita repetir a mesma busca a cada abertura do app.
    """
    try:
        # Para criptos, usar par com USDT (ex: SOLUSDT)
        ticker = f"{simbolo}USDT"

        # Converter a data/hora para timestamp (milissegundos) exigido pela API
        timestamp = int(data_hora.timestamp() * 1000)

        guardado = _preco_no_cache(ticker, timestamp)
        if guardado is not _NAO_CACHED:
            return guardado

        # Chamar a API da Binance (intervalo de 1 minuto)
        url = "https://api.binance.com/api/v3/klines"
        params = {
            "symbol": ticker.upper(),
            "interval": "1m",
            "startTime": timestamp,
            "limit": 1
        }

        response = requests.get(url, params=params, timeout=10)
        dados = response.json()

        if dados and len(dados) > 0:
            # O índice [0][1] é o 'Open Price' (preço de abertura do minuto)
            preco = float(dados[0][1])
            _guarda_preco(ticker, timestamp, preco)
            return preco
        # A Binance respondeu e não achou kline nesse minuto: é uma ausência
        # definitiva para aquele par/data, então guarda para não repetir.
        _guarda_preco(ticker, timestamp, None)
        return None
    except Exception as e:
        st.warning(f"Erro ao buscar preço USD para {simbolo}: {e}")
        return None


def to_local(valor, simbolo, usd_brl_rate, data_hora=None):
    if valor is None:
        return 0.0
    if simbolo == "BRL":
        return float(valor)
    if simbolo in USD_STABLECOINS and usd_brl_rate:
        return float(valor) * usd_brl_rate
    # For crypto, get USD price and convert to BRL
    if data_hora:
        usd_price = get_crypto_usd_price(simbolo, data_hora)
        if usd_price and usd_brl_rate:
            return float(valor) * usd_price * usd_brl_rate
    return 0.0


def get_average_cost_basis(moeda, quantidade, corretora=None):
    """Calcula custo médio histórico em R$ para uma moeda e quantidade especificada.
    Usa todas as entradas: Compras, Entrada Inicial, Transferências (positivas) e Staking.
    Se corretora for especificada, calcula apenas para essa corretora."""
    if not hasattr(st.session_state, 'transacoes') or st.session_state.transacoes.empty:
        return None
    
    moeda_upper = moeda.upper()
    df = st.session_state.transacoes
    
    # Montar filtro base
    filtro = (
        (df['Moeda'].str.upper() == moeda_upper) &
        (df['Quantidade'] > 0) &
        (df['Tipo'].isin(['Compra', 'Entrada Inicial', 'Transferência']))
    )
    
    # Se corretora especificada, filtrar por ela (case-insensitive, strip whitespace)
    if corretora:
        filtro = filtro & (df['Corretora'].fillna('').str.strip().str.upper() == corretora.strip().upper())
    
    entradas = df[filtro]
    
    total_qty = float(entradas['Quantidade'].sum())
    total_investimento = float(entradas['Investimento'].sum())
    
    # Incluir staking como entrada a custo zero (apenas se não filtrando por corretora específica
    # ou se for a corretora onde o staking foi recebido)
    if 'stakings_df' in st.session_state and not st.session_state.stakings_df.empty:
        _sk = st.session_state.stakings_df
        if corretora:
            # Só incluir staking da corretora especificada
            _sk_mask = (_sk['moeda'].str.upper() == moeda_upper) & \
                       (_sk['corretora'].fillna('Binance').str.strip().str.upper() == corretora.upper())
        else:
            _sk_mask = (_sk['moeda'].str.upper() == moeda_upper)
        _sk_qty = float(_sk[_sk_mask]['quantidade'].sum())
        total_qty += _sk_qty
        # Staking não adiciona investimento (custo zero)
    
    if total_qty <= 0:
        return None
    
    cmp = total_investimento / total_qty
    return cmp * quantidade


def get_average_cost_basis_with_permutas(moeda, quantidade, data_transacao=None):
    """Calcula custo médio histórico incluindo permutas usando PTAX."""
    custo_normal = get_average_cost_basis(moeda, quantidade)
    if custo_normal is not None and custo_normal > 0:
        return custo_normal

    if not hasattr(st.session_state, 'summaries'):
        return 0.0

    # Procura por permutas onde esta moeda foi recebida
    total_qty_permuta = 0.0
    total_local_permuta = 0.0

    for resumo in st.session_state.summaries:
        if (resumo.get('moeda') == moeda and
            resumo.get('tipo') == 'Permuta' and
            resumo.get('received_qty', 0) > 0):

            qty_recebida = resumo.get('received_qty', 0.0)
            moeda_saida = resumo.get('paid_symbol', '')
            qty_saida = resumo.get('paid_qty', 0.0)

            if moeda_saida and qty_saida > 0:
                custo_moeda_saida = get_average_cost_basis(moeda_saida, qty_saida)
                if custo_moeda_saida and custo_moeda_saida > 0:
                    valor_local = custo_moeda_saida
                    custo_unitario = valor_local / qty_recebida
                    total_qty_permuta += qty_recebida
                    total_local_permuta += valor_local

    if total_qty_permuta > 0:
        mean_price_permuta = total_local_permuta / total_qty_permuta
        return mean_price_permuta * quantidade

    return 0.0


def build_transaction_summary(tipo_operacao, moeda_saida, qty_saida, moeda_entrada, qty_entrada, taxa_moeda, taxa_qtd, usd_brl_rate, data_hora, preco_cripto_brl=None, inv_saida_brl=None, inv_entrada_brl=None):
    resumo = {
        'timestamp': data_hora.strftime('%d/%m/%Y %H:%M'),
        'tipo': tipo_operacao,
        'moeda': moeda_entrada,  # Sempre a moeda que foi recebida - deve ser igual ao ticker em "Recebido"
        'received_qty': float(qty_entrada or 0.0),
        'received_symbol': moeda_entrada,
        'paid_qty': float(qty_saida or 0.0),
        'paid_symbol': moeda_saida,
        'taxa_qty': float(taxa_qtd or 0.0),
        'taxa_moeda': taxa_moeda,
        'usd_brl_rate': usd_brl_rate,
        'preco_cripto_brl': preco_cripto_brl,  # Armazenar preço encontrado
    }

    # Inferir USD/BRL a partir da própria transação quando a cotação não foi obtida externamente
    if not usd_brl_rate:
        if tipo_operacao == 'Compra' and moeda_saida == 'BRL' and moeda_entrada in USD_STABLECOINS and qty_entrada and qty_saida:
            usd_brl_rate = abs(float(qty_saida) / float(qty_entrada))
            resumo['usd_brl_rate'] = usd_brl_rate
        elif tipo_operacao == 'Venda' and moeda_entrada == 'BRL' and moeda_saida in USD_STABLECOINS and qty_entrada and qty_saida:
            usd_brl_rate = abs(float(qty_entrada) / float(qty_saida))
            resumo['usd_brl_rate'] = usd_brl_rate

    if tipo_operacao == 'Compra':
        # total_local = quanto você GASTOU em BRL
        # Se tem o preço real da cripto em BRL, valida se está consistente
        if preco_cripto_brl and moeda_saida == "BRL":
            # Usar o valor que o usuário realmente pagou (qty_saida em BRL)
            total_local = float(qty_saida) 
            price_local = preco_cripto_brl  # preço por unidade da cripto
        else:
            # Se moeda_saida não é BRL ou não tem preço, calcular com to_local
            total_local = to_local(qty_saida, moeda_saida, usd_brl_rate, data_hora)
            price_local = total_local / qty_entrada if qty_entrada else 0.0
        price_usd = price_local / usd_brl_rate if usd_brl_rate else 0.0
        resumo.update({
            'received': format_quantity(qty_entrada, moeda_entrada),
            'paid': format_quantity(qty_saida, moeda_saida),
            'fee': format_quantity(taxa_qtd, taxa_moeda),
            'dolar_ptax': format_brl(usd_brl_rate) if usd_brl_rate else 'N/A',
            'price_local': format_brl(price_local),
            'price_usd': format_usd(price_usd),
            'total_purchase': total_local,
            'total_local': total_local,  # Add for cost basis
            'total_purchase_display': format_brl(total_local),
            'profit_local': 0.0,
            'profit_display': format_brl(0.0),
            'limit_value_display': format_brl(total_local),
            'label_profit': 'Lucro sobre (BRL)',
            'label_total_purchase': 'Total Compra',
            'label_total_sale': 'Total Venda',
        })

    elif tipo_operacao == 'Venda':
        # Para venda: qty_entrada = o que você RECEBEU, moeda_entrada = moeda recebida
        # qty_saida = o que você VENDEU, moeda_saida = moeda vendida
        total_local = to_local(qty_entrada, moeda_entrada, usd_brl_rate, data_hora)
        # Preço por unidade do que foi vendido (moeda_saida)
        price_local = total_local / qty_saida if qty_saida else 0.0
        price_usd = (qty_entrada / qty_saida) if qty_saida and moeda_entrada in USD_STABLECOINS else (price_local / usd_brl_rate if usd_brl_rate else 0.0)
        cost_basis = get_average_cost_basis(moeda_saida, qty_saida)
        profit_local = total_local - cost_basis if cost_basis is not None else 0.0
        resumo.update({
            'received': format_quantity(qty_entrada, moeda_entrada),
            'sold': format_quantity(qty_saida, moeda_saida),
            'fee': format_quantity(taxa_qtd, taxa_moeda),
            'dolar_ptax': format_brl(usd_brl_rate) if usd_brl_rate else 'N/A',
            'price_local': format_brl(price_local),
            'price_usd': format_usd(price_usd),
            'total_sale': total_local,
            'total_sale_display': format_brl(total_local),
            'total_purchase_display': format_brl(total_local),
            'profit_local': profit_local,
            'profit_display': format_brl(profit_local),
            'limit_value_display': format_brl(total_local),
            'label_profit': 'Lucro sobre (BRL)',
            'label_total_purchase': 'Total Compra',
            'label_total_sale': 'Total Venda',
        })

    elif tipo_operacao == 'Transferência':
        # Mostrar preço manual ou calculado para transferência
        if preco_cripto_brl and preco_cripto_brl > 0:
            price_local_value = preco_cripto_brl
        elif moeda_entrada in USD_STABLECOINS:
            price_local_value = usd_brl_rate or 0.0
        else:
            price_local_value = (to_local(qty_entrada, moeda_entrada, usd_brl_rate, data_hora) / qty_entrada) if qty_entrada else 0.0
        price_usd_value = 1.0 if moeda_entrada in USD_STABLECOINS else (price_local_value / (usd_brl_rate or 1.0))
        total_local_value = price_local_value * qty_entrada

        resumo.update({
            'received': format_quantity(qty_entrada, moeda_entrada),
            'paid': format_quantity(qty_saida, moeda_saida),
            'fee': format_quantity(taxa_qtd, taxa_moeda),
            'dolar_ptax': format_brl(usd_brl_rate) if usd_brl_rate else 'N/A',
            'price_local': format_brl(price_local_value),
            'price_usd': format_usd(price_usd_value),
            'total_sale_display': format_brl(total_local_value),
            'total_purchase_display': format_brl(total_local_value),
            'profit_local': 0.0,
            'profit_display': format_brl(0.0),
            'limit_value_display': format_brl(total_local_value),
            'label_profit': 'Lucro sobre (BRL)',
            'label_total_purchase': f'Total Recebido ({moeda_entrada})',
            'label_total_sale': f'Total Enviado ({moeda_saida})',
        })

    else:
        # PERMUTA: moeda_entrada = o que você RECEBEU, moeda_saida = o que você PAGOU
        total_local_in = to_local(qty_entrada, moeda_entrada, usd_brl_rate, data_hora)
        total_local_out = to_local(qty_saida, moeda_saida, usd_brl_rate, data_hora)

        # Fallback: usar Investimento individual de cada leg quando to_local retorna 0
        if total_local_in == 0.0 and inv_entrada_brl:
            total_local_in = float(inv_entrada_brl)
        elif total_local_in == 0.0 and preco_cripto_brl:
            total_local_in = float(preco_cripto_brl)
        if total_local_out == 0.0 and inv_saida_brl:
            total_local_out = float(inv_saida_brl)
        elif total_local_out == 0.0 and preco_cripto_brl:
            total_local_out = float(preco_cripto_brl)

        # Para permuta, calcular preço da moeda recebida em BRL
        if moeda_entrada in USD_STABLECOINS:
            # Se recebeu stablecoin USD, o preço é o PTAX
            price_local_value = usd_brl_rate or 1.0
            price_usd_value = 1.0  # stablecoin = 1 USD
        else:
            # Se recebeu outra cripto, calcular preço implícito: total_recebido / quantidade
            price_local_value = total_local_in / qty_entrada if qty_entrada else 0.0
            price_usd_value = price_local_value / (usd_brl_rate or 1.0)
        
        resumo.update({
            'received': format_quantity(qty_entrada, moeda_entrada),
            'paid': format_quantity(qty_saida, moeda_saida),
            'fee': format_quantity(taxa_qtd, taxa_moeda),
            'dolar_ptax': format_brl(usd_brl_rate) if usd_brl_rate else 'N/A',
            'price_local': format_brl(price_local_value),
            'price_usd': format_usd(price_usd_value),
            'total_sale_display': format_brl(total_local_out),
            'total_purchase_display': format_brl(total_local_in),
            'profit_local': total_local_in - total_local_out,
            'profit_display': format_brl(total_local_in - total_local_out),
            'limit_value_display': format_brl(total_local_in),
            'label_profit': f'Diferença (BRL)',
            'label_total_purchase': f'Total Recebido ({moeda_entrada})',
            'label_total_sale': f'Total Enviado ({moeda_saida})',
        })

    return resumo


def get_tipo_cripto(simbolo):
    """Retorna o tipo de criptoativo"""
    if simbolo.upper() in CRIPTOATIVOS:
        return CRIPTOATIVOS[simbolo.upper()]["tipo"]
    return None

USD_STABLECOINS = {"USDT", "USDC", "BUSD"}

@st.cache_data(ttl=3600)
def get_awesome_api_usd_brl_rate(data_hora):
    """Retorna a cotação USD/BRL da AwesomeAPI (mais precisa para câmbio brasileiro)."""
    try:
        # Valida se a data não é futura (AwesomeAPI não tem dados futuros)
        data_atual = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        data_consulta = data_hora.replace(hour=0, minute=0, second=0, microsecond=0)
        
        if data_consulta > data_atual:
            # Data futura - não tenta AwesomeAPI
            return None
        
        # Formata a data para o padrão AwesomeAPI (YYYYMMDD)
        data_str = data_hora.strftime("%Y%m%d")
        url = f"https://economia.awesomeapi.com.br/json/daily/USD-BRL/100?start_date={data_str}&end_date={data_str}"
        
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        data = response.json()
        
        if data and isinstance(data, list) and len(data) > 0:
            # Retorna o bid (melhor preço de compra)
            bid_value = float(data[0]['bid'])
            return bid_value
    except Exception as e:
        # Silenciosamente falhado - o fallback vai tentar
        pass
    
    return None

@st.cache_data(ttl=3600)
def get_binance_klines(symbol, start_time_ms, end_time_ms, interval="1m"):
    url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={interval}&startTime={start_time_ms}&endTime={end_time_ms}&limit=10"
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()

@st.cache_data(ttl=3600)
def get_binance_usd_brl_rate_exact(data_hora):
    """Retorna a cotação USD/BRL exata no minuto da transação usando Binance USDTBRL."""
    try:
        # Converte para timestamp em milissegundos
        timestamp_ms = int(data_hora.timestamp() * 1000)
        
        # Busca candlestick de 1 minuto exatamente naquele horário
        url = "https://api.binance.com/api/v3/klines"
        params = {
            "symbol": "USDTBRL",
            "interval": "1m",
            "startTime": timestamp_ms,
            "limit": 1,
            "endTime": timestamp_ms + 60_000
        }
        
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        dados = response.json()
        
        if dados and len(dados) > 0:
            # Retorna o preço de abertura (open price)
            preco_abertura = float(dados[0][1])
            return preco_abertura
    except Exception as e:
        pass
    
    return None

@st.cache_data(ttl=3600)
def get_binance_usd_brl_rate(data_hora):
    """Retorna a cotação USD/BRL tentando AwesomeAPI primeiro, depois Binance com precisão de minuto."""
    # Tenta AwesomeAPI primeiro (mais precisa para câmbio brasileiro)
    awesome_rate = get_awesome_api_usd_brl_rate(data_hora)
    if awesome_rate:
        return awesome_rate
    
    # Fallback para Binance com precisão de minuto
    binance_rate = get_binance_usd_brl_rate_exact(data_hora)
    if binance_rate:
        return binance_rate
    
    # Fallback antigo (se nada funcionar)
    timestamp_ms = int(data_hora.timestamp() * 1000)
    search_window_ms = 90_000

    # Tenta par direto USDTBRL
    for symbol, invert in [("USDTBRL", False), ("BRLUSDT", True)]:
        try:
            klines = get_binance_klines(symbol, timestamp_ms - search_window_ms, timestamp_ms + search_window_ms)
            if not klines:
                continue
            for kline in klines:
                open_time = int(kline[0])
                close_time = open_time + 60_000
                if open_time <= timestamp_ms < close_time:
                    close_price = float(kline[4])
                    return 1 / close_price if invert else close_price
            last_close = float(klines[-1][4])
            return 1 / last_close if invert else last_close
        except Exception:
            continue
    return None

# Mapping de símbolos para IDs do CoinGecko
COINGECKO_IDS = {
    "BTC": "bitcoin",
    "ETH": "ethereum",
    "SOL": "solana",
    "USDT": "tether",
    "USDC": "usd-coin",
    "BUSD": "binance-usd",
    "BNB": "binancecoin",
    "ADA": "cardano",
    "XRP": "ripple",
    "DOT": "polkadot",
    "DOGE": "dogecoin",
    "AVAX": "avalanche-2",
    "SHIB": "shiba-inu",
    "MATIC": "matic-network",
    "LTC": "litecoin",
    "UNI": "uniswap",
    "LINK": "chainlink",
    "TRX": "tron",
    "ETC": "ethereum-classic",
    "ICP": "internet-computer",
    "FIL": "filecoin",
    "HBAR": "hedera-hashgraph",
    "VET": "vechain",
    "THETA": "theta-token",
    "FTM": "fantom",
    "FLOW": "flow",
    "MANA": "decentraland",
    "SAND": "the-sandbox",
    "AXS": "axie-infinity",
    "CHZ": "chiliz",
    "ENJ": "enjincoin",
    "BAT": "basic-attention-token",
    "ZRX": "0x",
    "OMG": "omisego",
    "MKR": "maker",
    "COMP": "compound-governance-token",
    "SUSHI": "sushi",
    "YFI": "yearn-finance",
    "BAL": "balancer",
    "REN": "ren",
    "LRC": "loopring",
    "KNC": "kyber-network-crystal",
    "IMX": "immutable-x",
    "LDO": "lido-dao",
    "APE": "apecoin",
    "GAL": "galxe",
    "TIA": "celestia",
    "SEI": "sei-network",
    "INJ": "injective-protocol",
    "PYTH": "pyth-network",
    "JTO": "jito-governance-token",
    "PEPE": "pepe",
    "FLOKI": "floki",
    "BABYDOGE": "baby-doge-coin",
    "SAMO": "samoyedcoin",
    "BONK": "bonk",
    "WIF": "dogwifcoin",
    "MEW": "cat-in-a-dogs-world",
    "POPCAT": "popcat",
    "BRETT": "brett",
    "GOAT": "goatseus-maximus",
    "PNUT": "peanut-the-squirrel",
    "SLERF": "slerf",
    "BOME": "book-of-meme",
    "NEIRO": "neiro",
    "CUMMIES": "cumrocket",
    "MIGGLES": "miggles",
    "SPONGE": "sponge",
    "PUMP": "pump-fun",
    "FARTCOIN": "fartcoin",
    "DUKO": "duko",
    "SMOG": "smog",
    "GIGA": "gigachad",
    "TURBO": "turbo",
    "BALD": "bald",
    "BOB": "bob",
}

@st.cache_data(ttl=3600)
def buscar_preco_cripto(ticker, data_hora):
    """
    Busca preço de criptomoeda na Binance para uma data/hora específica.
    ticker: Ex: 'BTCBRL', 'ETHBRL', 'SOLUSDT'
    data_hora: 'DD/MM/AAAA HH:MM'
    """
    try:
        # 1. Converter a data/hora para timestamp (milissegundos) exigido pela API
        dt_obj = datetime.strptime(data_hora, "%d/%m/%Y %H:%M")
        timestamp = int(dt_obj.timestamp() * 1000)

        # 2. Chamar a API da Binance (intervalo de 1 minuto)
        url = "https://api.binance.com/api/v3/klines"
        params = {
            "symbol": ticker.upper(),
            "interval": "1m",
            "startTime": timestamp,
            "limit": 1
        }

        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        dados = response.json()

        if dados and len(dados) > 0:
            # O índice [0][1] é o 'Open Price' (preço de abertura do minuto)
            preco = float(dados[0][1])
            return preco

    except Exception as e:
        pass
    
    return None


def calcular_saldos(transacoes_df):
    """Calcula o saldo atual de cada moeda baseado nas transações"""
    saldos = {}
    for _, row in transacoes_df.iterrows():
        moeda = row['Moeda']
        quantidade = row['Quantidade']
        if moeda not in saldos:
            saldos[moeda] = 0.0
        saldos[moeda] += quantidade
    return saldos

def calcular_saldos_por_corretora(transacoes_df):
    """Calcula o saldo atual de cada moeda POR CORRETORA"""
    if transacoes_df.empty:
        return {}
    
    saldos_por_corretora = {}
    for _, row in transacoes_df.iterrows():
        moeda = str(row['Moeda']).upper()
        quantidade = float(row['Quantidade'])
        
        # Obtém corretora com fallback para 'Binance'
        try:
            corretora = str(row['Corretora']).strip()
            if not corretora or corretora.lower() == 'nan':
                corretora = 'Binance'
        except:
            corretora = 'Binance'
        
        chave = f"{moeda} ({corretora})"
        if chave not in saldos_por_corretora:
            saldos_por_corretora[chave] = 0.0
        saldos_por_corretora[chave] += quantidade
    
    # Filtrar apenas saldos > 0
    return {k: v for k, v in saldos_por_corretora.items() if v > 0}

def calcular_saldos_widget(transacoes_df):
    """Saldo líquido por moeda para o widget fixo (apenas corretora Binance, inclui stakings)."""
    saldos = {}
    if transacoes_df is None or transacoes_df.empty:
        return saldos
    for _, row in transacoes_df.iterrows():
        try:
            corretora = str(row.get('Corretora', 'Binance') or 'Binance').strip()
        except Exception:
            corretora = 'Binance'
        if corretora.lower() != 'binance':
            continue
        moeda = str(row['Moeda']).upper()
        saldos[moeda] = saldos.get(moeda, 0.0) + float(row['Quantidade'])
    stakings_df = st.session_state.get('stakings_df', None)
    if stakings_df is not None and not stakings_df.empty:
        for _, row in stakings_df.iterrows():
            try:
                corretora = str(row.get('corretora', 'Binance') or 'Binance').strip()
            except Exception:
                corretora = 'Binance'
            if corretora.lower() != 'binance':
                continue
            moeda = str(row['moeda']).upper()
            saldos[moeda] = saldos.get(moeda, 0.0) + float(row['quantidade'])
    return {k: v for k, v in saldos.items() if v > 0.00000001}

@st.fragment(run_every=2.0)
def render_widget_saldos():
    """Widget fixo no canto superior direito com o saldo por moeda (permanente em todas as abas)."""
    saldos = calcular_saldos_widget(st.session_state.transacoes)
    if not saldos:
        return
    itens = []
    for moeda in sorted(saldos):
        v = saldos[moeda]
        if moeda == 'BRL':
            brl_str = f"R$ {v:,.2f}".replace(',', '@').replace('.', ',').replace('@', '.')
            itens.append(
                f'<div class="sw-item"><span class="sw-moeda">BRL</span>'
                f'<span class="sw-val">{brl_str}</span></div>'
            )
        else:
            q = f"{v:.8f}".rstrip('0').rstrip('.').replace('.', ',')
            itens.append(
                f'<div class="sw-item"><span class="sw-moeda">{moeda}</span>'
                f'<span class="sw-val">{q}</span></div>'
            )
    html = (
        '<style>'
        '.saldo-widget{position:fixed;top:14px;left:58%;transform:translateX(-50%);'
        'z-index:9999;background:rgba(8,18,34,0.94);border:1px solid rgba(255,255,255,0.14);'
        'border-radius:16px;padding:10px 16px;max-width:96vw;'
        'box-shadow:0 18px 50px rgba(0,0,0,0.55);'
        'font-family:Segoe UI,Roboto,sans-serif;backdrop-filter:blur(6px);}'
        '.saldo-widget .sw-t{font-size:11px;text-transform:uppercase;letter-spacing:1px;'
        'color:#9fb3d1;margin-bottom:8px;padding-bottom:6px;border-bottom:1px solid rgba(255,255,255,0.12);'
        'text-align:center;}'
        '.saldo-widget .sw-barra{display:flex;flex-wrap:nowrap;justify-content:center;'
        'align-items:center;gap:10px;}'
        '.saldo-widget .sw-item{display:flex;flex-direction:row;align-items:center;'
        'gap:7px;padding:6px 14px;border-radius:10px;'
        'background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.10);}'
        '.saldo-widget .sw-moeda{font-size:12px;text-transform:uppercase;letter-spacing:1px;'
        'color:#9fb3d1;font-weight:700;white-space:nowrap;}'
        '.saldo-widget .sw-val{font-size:14px;color:#ffffff;font-weight:600;'
        'font-variant-numeric:tabular-nums;white-space:nowrap;}'
        '</style>'
        '<div class="saldo-widget">'
        '<div class="sw-t">💰 Saldo de Moedas</div>'
        '<div class="sw-barra">'
        + ''.join(itens)
        + '</div></div>'
    )
    st.markdown(html, unsafe_allow_html=True)

def validar_transacao(tipo_operacao, moeda_entrada, qty_entrada, moeda_saida=None, qty_saida=None, saldos=None, skip_balance_check=False):
    """Valida se uma transação é possível e retorna informações sobre limites.

    Os parâmetros seguem o fluxo do UI:
    - moeda_entrada / qty_entrada: o que você paga / envia
    - moeda_saida / qty_saida: o que você recebe
    """
    if saldos is None:
        saldos = {}
    
    erros = []
    avisos = []
    
    if tipo_operacao in ["Venda", "Permuta"] and not skip_balance_check:
        # Verificar se há saldo suficiente para vender/permutar na moeda enviada
        saldo_atual = saldos.get(moeda_entrada, 0.0)
        if saldo_atual <= 0:
            erros.append(f"❌ Você não possui {moeda_entrada} para vender/permutar. Saldo atual: {saldo_atual:.8f} {moeda_entrada}")
        elif qty_entrada > saldo_atual:
            erros.append(f"❌ Saldo insuficiente. Você tem {saldo_atual:.8f} {moeda_entrada} mas está tentando vender/permutar {qty_entrada:.8f} {moeda_entrada}")
        else:
            restante = saldo_atual - qty_entrada
            avisos.append(f"✅ Saldo suficiente. Após esta transação: {restante:.8f} {moeda_entrada}")
    
    elif tipo_operacao == "Compra":
        # Para compras, geralmente não há limite de saldo (exceto se fosse limitado por dinheiro, mas não temos essa info)
        avisos.append("✅ Compra permitida (sem limite de saldo verificado)")
    
    if skip_balance_check and tipo_operacao in ["Venda", "Permuta"]:
        avisos.append("🔧 Modo manual: validações de saldo ignoradas")
    
    return erros, avisos

# Page config
st.set_page_config(
    page_title="Preço Médio Criptomoedas",
    page_icon="💰",
    layout="wide"
)

st.markdown(
    """
    <style>
    :root {
        color-scheme: dark;
    }
    html, body, [data-testid="stAppViewContainer"] {
        background: linear-gradient(135deg, #07111f 0%, #0f1c33 100%);
        color: #e7eef7;
    }
    [data-testid="stSidebar"] {
        background: rgba(6, 14, 26, 0.96);
        border-right: 1px solid rgba(255, 255, 255, 0.08);
        padding-top: 1rem;
    }
    [data-testid="stSidebar"] .css-1d391kg,
    [data-testid="stAppViewContainer"] .css-1d391kg {
        background: rgba(8, 18, 34, 0.95);
        border: 1px solid rgba(255, 255, 255, 0.08);
        border-radius: 24px;
        box-shadow: 0 24px 80px rgba(0, 0, 0, 0.25);
    }
    .stApp .css-18e3th9 { padding-top: 1rem; }
    h1 {
        color: #ffffff;
        text-shadow: 0 2px 15px rgba(0,0,0,0.35);
    }
    .st-badge {
        background: rgba(41, 98, 255, 0.12);
        color: #dbe6ff;
    }
    div.stButton > button, button[data-testid="stButton"] {
        background: linear-gradient(135deg, #3b82f6 0%, #60a5fa 100%) !important;
        color: white !important;
        border-radius: 999px !important;
        border: none !important;
        box-shadow: 0 18px 45px rgba(20, 80, 160, 0.28) !important;
        min-height: 44px !important;
        font-weight: 700 !important;
    }
    div.stNumberInput input {
        background: rgba(255,255,255,0.06) !important;
        color: #eef5ff !important;
        border: 1px solid rgba(255,255,255,0.12) !important;
    }
    div.stSelectbox > div:nth-child(1) {
        background: rgba(255,255,255,0.06) !important;
        border: 1px solid rgba(255,255,255,0.12) !important;
        border-radius: 16px !important;
    }
    .css-1d391kg .stMarkdown, .css-1d391kg .stText {
        color: #e5eef9;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("💰 Calculadora de Preço Médio de Criptomoedas")
st.markdown("Calcule automaticamente o custo médio ponderado (CMP) de suas criptomoedas")

# ===== INICIALIZAÇÃO GLOBAL DOS DADOS =====
# Initialize session state
if 'transacoes' not in st.session_state:
    st.session_state.transacoes = pd.DataFrame(columns=[
        'Data', 'Moeda', 'Quantidade', 'Preço', 'Investimento', 'Taxa (%)', 'Taxa Moeda', 'Taxa Quantidade', 'Tipo', 'Corretora'
    ])

if 'novas_moedas' not in st.session_state:
    st.session_state.novas_moedas = {}

if 'summaries' not in st.session_state:
    st.session_state.summaries = []

# Inicializar flags de confirmação
if 'confirm_clear_all' not in st.session_state:
    st.session_state.confirm_clear_all = False

if 'confirm_delete_transaction' not in st.session_state:
    st.session_state.confirm_delete_transaction = False

# Inicializar preço unitário manual
if 'preco_unitario_manual' not in st.session_state:
    st.session_state.preco_unitario_manual = 0.0

# Garante que coluna 'Corretora' existe e está preenchida
if 'Corretora' not in st.session_state.transacoes.columns:
    st.session_state.transacoes['Corretora'] = 'Binance'
else:
    st.session_state.transacoes['Corretora'] = st.session_state.transacoes['Corretora'].fillna('Binance')
    st.session_state.transacoes['Corretora'] = st.session_state.transacoes['Corretora'].replace('', 'Binance')

# Placeholder + barra de progresso global (TOPO, antes das abas)
_progress_holder = st.empty()
_progress_bar = _progress_holder.progress(0.0, text="⏳ Carregando dados...")

monitor_csv(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "transactions.csv"),
    "calculadora",
)

# Carrega dados salvos sempre, independente da aba ativa
load_data()
mark_csv_synced(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "transactions.csv"),
    "calculadora",
)
_progress_bar.progress(0.05, text="✅ Dados carregados")

# Reconstrói os resumos se o transactions.csv foi alterado por fora do app
# (app_rapido.py). O load_data() acima já traz as transações novas; sem isto a
# aba Resumos mostraria os dados antigos.
_assinatura_atual = _assinatura_csv()
if _assinatura_atual != st.session_state.get('_csv_assinatura'):
    st.session_state['_csv_assinatura'] = _assinatura_atual
    rebuild_summaries_from_transactions()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'summaries.json'), 'w') as _f:
        json.dump(st.session_state.summaries, _f, default=str)

# Data da última transação
if not st.session_state.transacoes.empty:
    try:
        _ultima_data = pd.to_datetime(st.session_state.transacoes['Data'], format='%d/%m/%Y %H:%M', errors='coerce').max()
        if pd.notna(_ultima_data):
            st.caption(f"📅 Última transação adicionada: {_ultima_data.strftime('%d/%m/%Y às %H:%M')}")
    except Exception:
        pass

# Abas principais
tab_labels = ["📈 Análise por Corretora", "📋 Receita Federal", "🪙 Staking", "💹 Consulta de Preços", "📚 Referência", "💰 Lucro/Prejuízo", "🔍 Auditoria", "💱 Transações", "📊 Resumos", "🔧 Correções"]
_tabs = st.tabs(tab_labels)
main_tab0 = _tabs[0]   # Análise por Corretora
main_tab7 = _tabs[1]   # Receita Federal
main_tab8 = _tabs[2]   # Staking
main_tab3 = _tabs[3]   # Consulta de Preços
main_tab4 = _tabs[4]   # Referência
main_tab5 = _tabs[5]   # Lucro/Prejuízo
main_tab6 = _tabs[6]   # Auditoria
main_tab1 = _tabs[7]   # Transações
main_tab2 = _tabs[8]   # Resumos
main_tab9 = _tabs[9]   # Correções

# ===== ABA 1: TRANSAÇÕES =====
with main_tab1:

    # Sidebar - Inputs
    st.sidebar.header("📝 Nova Transação")

    # Preparar lista de opções para o selectbox (Símbolo - Nome)
    crypto_list = [f"{k} - {v['nome']}" for k, v in CRIPTOATIVOS.items()]
    fiat_list = [f"{k} - {v}" for k, v in MOEDAS_FIDUCIARIAS.items() if k != "REAL"]
    all_options = sorted(crypto_list + fiat_list)


def select_moeda(label, key, options):
    choice = st.selectbox(label, [""] + options + ["🔍 Outra (Pesquisar...)"], key=key + "_choice")
    moeda = ""

    if choice == "🔍 Outra (Pesquisar...)":
        custom = st.text_input("Digite o nome ou símbolo", "", key=key + "_custom").strip()
        if custom:
            # Normaliza entradas do tipo 'SOL - Solana' para apenas 'SOL'
            if " - " in custom:
                custom = custom.split(" - ")[0].strip()
            with st.spinner('🔍 Buscando moeda...'):
                found_symbol = search_coin_symbol_online(custom)
                if found_symbol:
                    st.sidebar.success(f"✅ **{found_symbol}** detectado para '{custom}'")
                    moeda = found_symbol
                    if found_symbol.upper() not in CRIPTOATIVOS:
                        CRIPTOATIVOS[found_symbol.upper()] = {
                            "nome": custom.title(),
                            "tipo": "8.2 - Altcoins"
                        }
                        st.session_state.novas_moedas[found_symbol.upper()] = custom.title()
                else:
                    if is_criptoativo_auto(custom.upper()):
                        st.sidebar.info(f"🤖 Detectado automaticamente como criptomoeda: **{custom.upper()}**")
                        moeda = custom.upper()
                        if moeda not in CRIPTOATIVOS:
                            CRIPTOATIVOS[moeda] = {
                                "nome": custom.title(),
                                "tipo": "8.2 - Altcoins"
                            }
                            st.session_state.novas_moedas[moeda] = custom.title()
                    else:
                        st.sidebar.warning(f"⚠️ '{custom}' não encontrado. Verifique o nome/símbolo.")
                        moeda = custom.upper()
    elif choice:
        moeda = choice.split(" - ")[0]

    return moeda


def detectar_tipo_transacao(moeda_entrada, moeda_saida):
    """
    Detecta automaticamente o tipo de transação baseado nas moedas.
    IMPORTANTE: Na interface, Entrada = O QUE VOCÊ PAGA, Saída = O QUE VOCÊ RECEBE
    - Compra: FIAT (entrada/pago) → CRIPTO (saída/recebido)
    - Venda: CRIPTO (entrada/pago) → FIAT (saída/recebido)
    - Permuta: CRIPTO (entrada/pago) ↔ CRIPTO (saída/recebido)
    """
    if not moeda_entrada or not moeda_saida:
        return None
    
    entrada_upper = moeda_entrada.upper()
    saida_upper = moeda_saida.upper()
    
    # Verifica se é fiat ou cripto
    entrada_eh_fiat = entrada_upper in MOEDAS_FIDUCIARIAS or entrada_upper in ["BRL", "USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "REAL"]
    saida_eh_fiat = saida_upper in MOEDAS_FIDUCIARIAS or saida_upper in ["BRL", "USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "REAL"]
    
    entrada_eh_cripto = entrada_upper in CRIPTOATIVOS or is_criptoativo_auto(entrada_upper) or entrada_upper in USD_STABLECOINS
    saida_eh_cripto = saida_upper in CRIPTOATIVOS or is_criptoativo_auto(saida_upper) or saida_upper in USD_STABLECOINS
    
    # Lógica de detecção (entrada=pago, saída=recebido)
    if entrada_eh_fiat and saida_eh_cripto:
        return "Compra"  # FIAT (pago) → CRIPTO (recebido)
    elif entrada_eh_cripto and saida_eh_fiat:
        return "Venda"   # CRIPTO (pago) → FIAT (recebido)
    elif entrada_eh_cripto and saida_eh_cripto:
        return "Permuta" # CRIPTO (pago) ↔ CRIPTO (recebido)
    
    return None


def sidebar_datetime(label, key):
    try:
        return st.sidebar.datetime_input(label, datetime.now(), key=key)
    except Exception:
        date_value = st.sidebar.date_input(label, datetime.now().date(), key=key + "_date")
        time_value = st.sidebar.time_input("Hora", datetime.now().time().replace(second=0, microsecond=0), key=key + "_time")
        return datetime.combine(date_value, time_value)


# Auto-select corretora favorita se ainda não escolheu
favorita = st.session_state.precos_atuais.get('corretora_favorita', '')
corretoras_disponiveis = get_corretoras()
if favorita and 'carteira' not in st.session_state and favorita in corretoras_disponiveis:
    st.session_state.carteira = favorita

carteira = st.sidebar.selectbox("Corretora", corretoras_disponiveis, key="carteira")

if carteira and carteira == favorita:
    if st.sidebar.button("★ Favorita", key="btn_corretora_fav", help="Clique para remover favorita"):
        st.session_state.precos_atuais['corretora_favorita'] = ''
        save_data()
        st.rerun()
elif carteira:
    if st.sidebar.button("☆ Favoritar", key="btn_corretora_fav", help="Definir como corretora padrão"):
        st.session_state.precos_atuais['corretora_favorita'] = carteira
        save_data()
        st.rerun()

st.sidebar.markdown("### Gestão de Corretoras")

with st.sidebar.expander("Editar corretora cadastrada", expanded=False):
    if st.session_state.get("clear_edit_form", False):
        st.session_state['editar_corretora_nome'] = ''
        st.session_state['editar_corretora_site'] = ''
        st.session_state['editar_corretora_pais'] = ''
        st.session_state['editar_corretora_cnpj'] = ''
        st.session_state['editar_corretora_nacionalidade'] = 'Internacional'
        st.session_state['editar_corretora_tipo'] = 'Exchange'
        st.session_state['editar_corretora_autocustodia'] = False
        st.session_state['editar_corretora_regulada'] = False
        st.session_state['clear_edit_form'] = False

    selected_edit = st.selectbox("Escolha a corretora", [""] + get_corretoras(), key="editar_corretora_nome")
    edit_fields = {}
    if selected_edit:
        obj = get_corretora_obj(selected_edit) or {}
        edit_fields['site'] = st.text_input("Site", value=obj.get('site', ''), key="editar_corretora_site")
        edit_fields['pais'] = st.text_input("País / sede", value=obj.get('pais', ''), key="editar_corretora_pais")
        edit_fields['cnpj'] = st.text_input(
            "CNPJ (para relatórios fiscais)",
            value=obj.get('cnpj', ''),
            placeholder="00.000.000/0000-00",
            key="editar_corretora_cnpj",
        )
        col_nac_edit, col_tipo_edit = st.columns(2)
        edit_fields['nacionalidade'] = col_nac_edit.selectbox("Nacionalidade", ["Internacional", "Nacional"], index=0 if obj.get('nacionalidade', 'Internacional') == 'Internacional' else 1, key="editar_corretora_nacionalidade")
        tipo_options = ["Exchange", "Corretora", "OTC", "Carteira", "Outra"]
        current_tipo = obj.get('tipo', 'Exchange')
        if current_tipo not in tipo_options:
            tipo_options = [current_tipo] + tipo_options
        edit_fields['tipo'] = col_tipo_edit.selectbox("Tipo", tipo_options, index=tipo_options.index(current_tipo) if current_tipo in tipo_options else 0, key="editar_corretora_tipo")
        edit_fields['autocustodia'] = st.checkbox("Auto custódia", value=obj.get('autocustodia', False), key="editar_corretora_autocustodia")
        edit_fields['regulada'] = st.checkbox("Regulada", value=obj.get('regulada', False), key="editar_corretora_regulada")
        st.markdown("**Endereços de depósito da corretora**")
        st.caption("Cadastre cada destino da corretora por moeda e rede.")
        endereco_rows = [
            {
                'Moeda': str(item.get('moeda') or ''),
                'Rede': str(item.get('rede') or ''),
                'Endereço': str(item.get('endereco') or ''),
                'Memo/Tag': str(item.get('memo_tag') or ''),
            }
            for item in (obj.get('enderecos') or [])
            if isinstance(item, dict)
        ]
        df_enderecos = pd.DataFrame(
            endereco_rows, columns=['Moeda', 'Rede', 'Endereço', 'Memo/Tag']
        )
        edited_enderecos = st.data_editor(
            df_enderecos,
            num_rows="dynamic",
            hide_index=True,
            use_container_width=True,
            key=f"editar_corretora_enderecos_{selected_edit}",
            column_config={
                'Moeda': st.column_config.TextColumn(
                    'Moeda', help='Ex.: BTC, ETH, SOL'
                ),
                'Rede': st.column_config.TextColumn(
                    'Rede', help='Ex.: Bitcoin, SOL, BSC, BASE'
                ),
                'Endereço': st.column_config.TextColumn('Endereço'),
                'Memo/Tag': st.column_config.TextColumn('Memo/Tag'),
            },
        )
        enderecos_normalizados = []
        enderecos_vistos = set()
        for _, linha_endereco in edited_enderecos.iterrows():
            moeda = '' if pd.isna(linha_endereco.get('Moeda')) else str(linha_endereco.get('Moeda')).strip().upper()
            endereco = '' if pd.isna(linha_endereco.get('Endereço')) else str(linha_endereco.get('Endereço')).strip()
            rede = '' if pd.isna(linha_endereco.get('Rede')) else str(linha_endereco.get('Rede')).strip()
            memo_tag = '' if pd.isna(linha_endereco.get('Memo/Tag')) else str(linha_endereco.get('Memo/Tag')).strip()
            if not endereco:
                continue
            chave_endereco = (moeda, endereco, rede.casefold(), memo_tag)
            if chave_endereco in enderecos_vistos:
                continue
            enderecos_vistos.add(chave_endereco)
            enderecos_normalizados.append(
                {
                    'moeda': moeda,
                    'endereco': endereco,
                    'rede': rede,
                    'memo_tag': memo_tag,
                }
            )
        edit_fields['enderecos'] = enderecos_normalizados
        if st.button("Salvar alterações", key="salvar_corretora"):
            if update_corretora(selected_edit, edit_fields):
                st.success(f"Corretora '{selected_edit}' atualizada com sucesso.")
                st.session_state['clear_edit_form'] = True
                st.rerun()
            else:
                st.error(f"Não foi possível atualizar '{selected_edit}'.")

with st.sidebar.expander("Adicionar nova corretora", expanded=False):
    if st.session_state.get("clear_add_form", False):
        st.session_state['nova_corretora'] = ''
        st.session_state['corretora_site'] = ''
        st.session_state['corretora_pais'] = ''
        st.session_state['corretora_cnpj'] = ''
        st.session_state['corretora_nacionalidade'] = 'Internacional'
        st.session_state['corretora_tipo'] = 'Exchange'
        st.session_state['corretora_autocustodia'] = False
        st.session_state['corretora_regulada'] = False
        st.session_state['clear_add_form'] = False

    nova_corretora = st.text_input("Nome da corretora", key="nova_corretora")
    site_corretora = st.text_input("Site (opcional)", key="corretora_site")
    pais_corretora = st.text_input("País / sede (opcional)", key="corretora_pais")
    cnpj_corretora = st.text_input(
        "CNPJ (para relatórios fiscais)",
        placeholder="00.000.000/0000-00",
        key="corretora_cnpj",
    )
    col_nac, col_tipo = st.columns(2)
    nacionalidade = col_nac.selectbox("Nacionalidade", ["Internacional", "Nacional"], key="corretora_nacionalidade")
    tipo_corretora = col_tipo.selectbox("Tipo", ["Exchange", "Corretora", "OTC", "Carteira", "Outra"], key="corretora_tipo")
    autocustodia = st.checkbox("Auto custódia", value=False, key="corretora_autocustodia")
    regulada = st.checkbox("Regulada", value=False, key="corretora_regulada")
    if st.button("Adicionar corretora", key="adicionar_corretora"):
        nome_corretora = str(nova_corretora).strip()
        if not nome_corretora:
            st.warning("Digite o nome da nova corretora antes de adicionar.")
        else:
            atual = get_corretoras()
            if nome_corretora in atual:
                st.info(f"A corretora '{nome_corretora}' já está na lista.")
            else:
                info = infer_corretora_info(nome_corretora)
                tipo_final = tipo_corretora
                if tipo_final == 'Exchange':
                    tipo_final = 'Exchange Brasileira' if nacionalidade == 'Nacional' else 'Exchange Internacional'
                new_corretora = {
                    'nome': nome_corretora,
                    'site': site_corretora.strip() or info['site'],
                    'pais': pais_corretora.strip() or info['pais'],
                    'cnpj': cnpj_corretora.strip(),
                    'tipo': tipo_final,
                    'regulada': regulada or info['regulada'],
                    'autocustodia': autocustodia or info['autocustodia'],
                    'nacionalidade': nacionalidade,
                    'enderecos': [],
                }
                current_objects = st.session_state.get('corretoras', load_corretoras())
                updated_objects = (
                    current_objects + [new_corretora]
                    if isinstance(current_objects, list)
                    else [new_corretora]
                )
                if not save_corretoras(updated_objects):
                    st.error("A corretora não foi adicionada porque não foi possível salvar o cadastro.")
                    st.stop()
                st.session_state.corretoras = updated_objects
                msg = f"Corretora '{nome_corretora}' adicionada."
                if new_corretora['site']:
                    msg += f" Site: {new_corretora['site']}"
                st.success(msg)
                st.session_state['clear_add_form'] = True
                st.rerun()

usar_cotacao_binance = st.sidebar.checkbox("Usar cotação Binance USD/BRL", value=True, key="usar_cotacao_binance")
data_hora = sidebar_datetime("Data e Hora", "data_hora")

# Adicionar coluna de Corretora se não existir
if 'Corretora' not in st.session_state.transacoes.columns:
    st.session_state.transacoes['Corretora'] = 'Binance'

st.sidebar.markdown("---")
col_entrada, col_saida, col_taxa = st.sidebar.columns(3)
with col_entrada:
    st.markdown("**De (Pago/Enviado)**")
    moeda_entrada = select_moeda(" ", "entrada", all_options)
    qty_entrada = st.number_input("Quantidade", value=0.0, min_value=0.0, format="%.8f", key="qty_entrada")

with col_saida:
    st.markdown("**Para (Recebido)**")
    moeda_saida = select_moeda(" ", "saida", all_options)
    qty_saida = st.number_input("Quantidade", value=0.0, min_value=0.0, format="%.8f", key="qty_saida")

with col_taxa:
    st.markdown("**Taxa**")
    taxa_moeda = select_moeda(" ", "taxa", all_options)
    taxa_qtd = st.number_input("Quantidade", value=0.0, min_value=0.0, format="%.8f", key="taxa_qtd")

# Usar session_state para garantir que os valores persistem entre reruns
_entrada_ss = st.session_state.get("entrada_choice", "")
_saida_ss = st.session_state.get("saida_choice", "")
moeda_entrada = _entrada_ss.split(" - ")[0].strip() if _entrada_ss and _entrada_ss != "🔍 Outra (Pesquisar...)" else (moeda_entrada or "")
moeda_saida = _saida_ss.split(" - ")[0].strip() if _saida_ss and _saida_ss != "🔍 Outra (Pesquisar...)" else (moeda_saida or "")
moeda_saida_upper = moeda_saida.upper() if moeda_saida else ""
moeda_entrada_upper = moeda_entrada.upper() if moeda_entrada else ""

taxa_moeda = (taxa_moeda or moeda_entrada or moeda_saida).upper()

# Calcular saldos para validação de operações
# Filtra pela corretora selecionada para não somar saldos de outras corretoras
if not st.session_state.transacoes.empty and 'Corretora' in st.session_state.transacoes.columns:
    _df_carteira = st.session_state.transacoes[
        st.session_state.transacoes['Corretora'].str.strip().str.lower() == carteira.strip().lower()
    ]
else:
    _df_carteira = st.session_state.transacoes
saldos_atuais = calcular_saldos(_df_carteira)

saldos_por_corretora = calcular_saldos_por_corretora(st.session_state.transacoes)

# Incluir saldo de staking na validação (moedas de staking são saldo real disponível)
if 'stakings_df' in st.session_state and not st.session_state.stakings_df.empty:
    _sk = st.session_state.stakings_df
    _sk_saldos = _sk.groupby(_sk['moeda'].str.upper())['quantidade'].sum()
    for _moeda_sk, _qtd_sk in _sk_saldos.items():
        saldos_atuais[_moeda_sk] = saldos_atuais.get(_moeda_sk, 0.0) + float(_qtd_sk)
    # Incluir staking em saldos_por_corretora para validação de transferências
    _sk_corr = _sk.copy()
    _sk_corr['_moeda_upper'] = _sk_corr['moeda'].str.upper()
    _sk_corr['_corretora'] = _sk_corr['corretora'].fillna('Binance').str.strip()
    _sk_corr['_chave'] = _sk_corr['_moeda_upper'] + ' (' + _sk_corr['_corretora'] + ')'
    _sk_por_corr = _sk_corr.groupby('_chave')['quantidade'].sum()
    for _chave_sk, _qtd_sk in _sk_por_corr.items():
        saldos_por_corretora[_chave_sk] = saldos_por_corretora.get(_chave_sk, 0.0) + float(_qtd_sk)

# Seleção de tipo de operação
st.sidebar.markdown("---")
st.sidebar.write("**Tipo de Operação**")
tipo_operacao_escolha = st.sidebar.radio(
    "Escolha o tipo",
    ["Operação Padrão", "Transferência entre Corretoras", "Depósito de BRL"],
    key="tipo_operacao_radio",
    horizontal=False
)

deposito_valor = 0.0
deposito_corretora = get_corretoras()[0] if get_corretoras() else "Binance"

if tipo_operacao_escolha == "Depósito de BRL":
    st.sidebar.write("**Depósito de BRL na Exchange**")
    deposito_valor = st.sidebar.number_input("Valor depositado (R$):", value=0.0, min_value=0.0, format="%.2f", key="deposito_brl_valor")
    deposito_corretora = st.sidebar.selectbox("Corretora:", get_corretoras(), key="deposito_corretora")

    tipo_transacao = "Depósito"
    icon_btn = "💵"
    label_btn = "Registrar Depósito"
    msg_tipo = f"💵 Depósito de R$ {deposito_valor:,.2f} em {deposito_corretora}"
    corretora_origem = None
    corretora_destino = None
    qty_entrada = deposito_valor
    moeda_entrada_upper = "BRL"

elif tipo_operacao_escolha == "Transferência entre Corretoras":
    st.sidebar.write("**Transferência entre Corretoras**")
    col_trans1, col_trans2 = st.sidebar.columns(2)
    with col_trans1:
        corretora_origem = st.selectbox("De:", get_corretoras(), key="corretora_origem")
    with col_trans2:
        corretora_destino = st.selectbox("Para:", get_corretoras(), key="corretora_destino")
    
    # Campos para digitar moeda e quantidade da transferência
    st.sidebar.markdown("**O que transferir**")
    col_moeda_trans, col_qtd_trans = st.sidebar.columns(2)
    with col_moeda_trans:
        moeda_transferencia = select_moeda(" ", "transferencia_moeda", all_options)
    with col_qtd_trans:
        qty_transferencia = st.number_input("Quantidade:", value=0.0, min_value=0.0, format="%.8f", key="qty_trans")
    
    # Campos para taxa da transferência
    st.sidebar.markdown("**Taxa da Transferência**")
    col_taxa_moeda_trans, col_taxa_qtd_trans = st.sidebar.columns(2)
    with col_taxa_moeda_trans:
        taxa_moeda_transferencia = select_moeda(" ", "taxa_transferencia_moeda", all_options)
    with col_taxa_qtd_trans:
        taxa_qtd_transferencia = st.number_input("Quantidade Taxa:", value=0.0, min_value=0.0, format="%.8f", key="taxa_qty_trans")
    
    # Campo opcional para preço da moeda (para referência histórica)
    preco_transferencia = st.sidebar.number_input("Preço da Moeda (opcional, R$):", value=0.0, min_value=0.0, format="%.2f", key="preco_trans", help="Se deixar em branco, buscaremos na Binance conforme a data")
    
    moeda_transferencia_upper = moeda_transferencia.upper() if moeda_transferencia else ""
    chave_saldo = f"{moeda_transferencia_upper} ({corretora_origem})"
    saldo_moeda = saldos_por_corretora.get(chave_saldo, 0.0)
    if moeda_transferencia_upper:
        if saldo_moeda > 0:
            st.sidebar.success(f"✅ Disponível em {corretora_origem}: **{saldo_moeda:.8f} {moeda_transferencia_upper}**")
        else:
            st.sidebar.warning(f"⚠️ Sem {moeda_transferencia_upper} em {corretora_origem}")
    
    # Para compatibilidade com o código de validação abaixo
    tipo_transacao = "Transferência"
    qty_entrada = qty_transferencia
    moeda_entrada_upper = moeda_transferencia_upper
    taxa_valor = taxa_qtd_transferencia
    taxa_moeda = taxa_moeda_transferencia or moeda_transferencia_upper
    
    if not moeda_transferencia_upper or qty_transferencia == 0:
        tipo_transacao = None
    
    icon_btn = "🔁"
    label_btn = "Registrar Transferência"
    msg_tipo = f"🔁 Tipo: Transferência ({corretora_origem} → {corretora_destino})"
    
else:
    # Detectar tipo de transação automaticamente
    tipo_transacao = detectar_tipo_transacao(moeda_entrada, moeda_saida)
    corretora_origem = None
    corretora_destino = None

    icon_btn = ""
    label_btn = ""
    msg_tipo = ""

    if tipo_transacao == "Compra":
        icon_btn = "💰"
        label_btn = "Registrar Compra"
        msg_tipo = "💰 Tipo: Compra (FIAT → CRIPTO)"
    elif tipo_transacao == "Venda":
        icon_btn = "💵"
        label_btn = "Registrar Venda"
        msg_tipo = "💵 Tipo: Venda (CRIPTO → FIAT)"
    elif tipo_transacao == "Permuta":
        icon_btn = "🔄"
        label_btn = "Registrar Permuta"
        msg_tipo = "🔄 Tipo: Permuta (CRIPTO ↔ CRIPTO)"
    else:
        icon_btn = "❓"
        label_btn = "Registrar"
        msg_tipo = "❓ Selecione as moedas de entrada e saída"
    
    # Campo opcional de preço unitário para operações padrão
    st.sidebar.markdown("---")
    preco_unitario_manual = st.sidebar.number_input(
        "Preço Unitário (opcional, R$):",
        value=0.0,
        min_value=0.0,
        format="%.10f",
        key="preco_unitario_manual",
        help="Se deixar em branco (0), o sistema buscará automaticamente na Binance"
    )

# Ajusta tipo de operação para histórico (define para ambos os cases)
tipo_operacao = tipo_transacao

# Mostrar moedas recém-adicionadas (se houver)
if hasattr(st.session_state, 'novas_moedas') and st.session_state.novas_moedas:
    st.sidebar.markdown("---")
    st.sidebar.subheader("🆕 Moedas Adicionadas")
    for simbolo, nome in st.session_state.novas_moedas.items():
        st.sidebar.caption(f"✅ {simbolo} - {nome}")
    if st.sidebar.button("🗑️ Limpar lista", key="limpar_novas"):
        st.session_state.novas_moedas = {}
        st.rerun()

# Botões de salvar e atualizar
st.sidebar.markdown("---")
if st.sidebar.button("💾 Salvar Dados", width='stretch'):
    save_data()

if st.sidebar.button("🔄 Atualizar Resumos", width='stretch'):
    recalculate_summaries()
    st.rerun()

if st.sidebar.button("🧮 Recalcular Tudo", width='stretch', help="Preenche valores faltantes em permutas (busca preço histórico na Binance) e reconstrói todos os resumos em ordem cronológica."):
    recalcular_tudo()
    st.rerun()

if st.sidebar.button("🗑️ Limpar Cache Mensal", width='stretch', help="Limpa o cache mensal (dados serão recalculados na próxima consulta)."):
    clear_cache()
    st.success("Cache limpo!")
    st.rerun()

# Display tipo detectado
if msg_tipo:
    st.sidebar.info(msg_tipo)

# Opção de registro manual para permutas e transferências
modo_manual = False
if tipo_transacao in ("Permuta", "Transferência"):
    modo_manual = st.sidebar.checkbox("🔧 Modo Manual (ignorar validações de saldo)", value=False, key="modo_manual_permuta")
    if modo_manual:
        st.sidebar.warning("⚠️ Modo manual ativado: validações de saldo serão ignoradas. Use apenas se souber que possui a moeda.")

if st.sidebar.button(f"{icon_btn} {label_btn}", width='stretch'):
    preco_unitario = 0.0
    preco_cripto_brl = None  # Inicializar para todos os casos
    usd_brl_rate = get_binance_usd_brl_rate(data_hora)
    
    # Verificar se há preço unitário manual
    preco_manual_definido = False
    if tipo_operacao_escolha == "Operação Padrão" and preco_unitario_manual > 0:
        preco_unitario = preco_unitario_manual
        preco_cripto_brl = preco_unitario_manual
        preco_manual_definido = True
        st.sidebar.success(f"✅ Preço manual definido: R$ {preco_unitario_manual:,.10f} (será usado para moeda recebida)")
    
    # Para compras de cripto pagando em BRL, obter preço real da Binance (se não houver preço manual)
    if not preco_manual_definido:
        if tipo_operacao == "Compra" and moeda_entrada_upper == "BRL" and moeda_saida_upper not in ["BRL"] + list(USD_STABLECOINS):
            # Estratégia: tentar SOLBRL primeiro, se não achar, tenta SOLUSDT e multiplica por USD/BRL
            preco_cripto_brl = buscar_preco_cripto(f"{moeda_saida_upper}BRL", data_hora.strftime("%d/%m/%Y %H:%M"))
            
            # Se não encontrou SOLBRL, tenta SOLUSDT
            if not preco_cripto_brl:
                preco_cripto_usd = buscar_preco_cripto(f"{moeda_saida_upper}USDT", data_hora.strftime("%d/%m/%Y %H:%M"))
                if preco_cripto_usd and usd_brl_rate:
                    preco_cripto_brl = preco_cripto_usd * usd_brl_rate
            
            if preco_cripto_brl:
                preco_unitario = preco_cripto_brl
                st.sidebar.info(f"ℹ️ Preço {moeda_saida_upper}/BRL utilizado: R$ {preco_cripto_brl:,.2f}")
            else:
                st.sidebar.warning(f"⚠️ Preço não disponível na Binance. Usando valores inseridos.")
                if qty_entrada > 0 and qty_saida > 0:
                    preco_unitario = qty_saida / qty_entrada
        elif qty_entrada > 0 and qty_saida > 0:
            if tipo_operacao == "Venda":
                preco_unitario = qty_entrada / qty_saida
            else:
                preco_unitario = qty_saida / qty_entrada

    if usar_cotacao_binance and (
        (moeda_saida_upper == "BRL" and moeda_entrada_upper in USD_STABLECOINS) or
        (moeda_entrada_upper == "BRL" and moeda_saida_upper in USD_STABLECOINS)
    ):
        # Só busca Binance se NÃO houver preço manual
        if not preco_manual_definido and usd_brl_rate:
            preco_unitario = usd_brl_rate
            st.sidebar.success(
                f"✅ Cotação Binance USD/BRL em {data_hora.strftime('%d/%m/%Y %H:%M')}: R$ {usd_brl_rate:,.4f}"
            )
            if qty_entrada > 0 and qty_saida > 0:
                actual_rate = qty_saida / qty_entrada if tipo_operacao != "Venda" else qty_entrada / qty_saida
                if abs(actual_rate - usd_brl_rate) / usd_brl_rate > 0.005:
                    st.sidebar.warning(
                        "⚠️ A taxa calculada pelo seu lançamento difere da cotação Binance em mais de 0.5%."
                    )

    # Reatribuir taxa_valor apenas para operações que não são transferência
    if tipo_operacao_escolha != "Transferência entre Corretoras":
        taxa_valor = taxa_qtd
    
    erros_validacao, avisos_validacao = validar_transacao(
        tipo_operacao, moeda_entrada_upper, qty_entrada, moeda_saida_upper, qty_saida, saldos_atuais, skip_balance_check=modo_manual
    )

    for aviso in avisos_validacao:
        st.sidebar.info(aviso)

    if erros_validacao:
        for erro in erros_validacao:
            st.sidebar.error(erro)
    else:
        # REMOVIDO: Não criar entradas iniciais automaticamente para vendas/permutas
        # Isso causava problemas quando o usuário tinha saldo suficiente mas o sistema
        # criava entradas desnecessárias

        if tipo_operacao == "Depósito":
            if deposito_valor > 0:
                deposito_df = pd.DataFrame({
                    'Data': [data_hora.strftime("%d/%m/%Y %H:%M")],
                    'Moeda': ['BRL'],
                    'Quantidade': [deposito_valor],
                    'Preço': [1.0],
                    'Investimento': [deposito_valor],
                    'Taxa (%)': [0.0],
                    'Taxa Moeda': ['BRL'],
                    'Taxa Quantidade': [0.0],
                    'Tipo': ['Depósito'],
                    'Corretora': [deposito_corretora]
                })
                st.session_state.transacoes = pd.concat([st.session_state.transacoes, deposito_df], ignore_index=True)
                save_data()
                st.success(f"✅ Depósito de R$ {deposito_valor:,.2f} registrado em {deposito_corretora}")
            else:
                st.error("❌ Informe o valor do depósito")

        elif tipo_operacao == "Permuta":
            if qty_saida > 0 and qty_entrada > 0 and moeda_saida_upper and moeda_entrada_upper and moeda_saida_upper != moeda_entrada_upper:
                # Preço da moeda que SAI: usar preço de mercado ou calcular
                preco_saida = to_local(qty_entrada, moeda_entrada_upper, usd_brl_rate, data_hora) / qty_entrada if qty_entrada > 0 else 0.0
                # Preço da moeda que ENTRA: usar preço manual se definido, senão calcular
                if preco_manual_definido:
                    preco_entrada = preco_unitario_manual  # Preço manual apenas para moeda que ENTRA
                else:
                    preco_entrada = to_local(qty_saida, moeda_saida_upper, usd_brl_rate, data_hora) / qty_saida if qty_saida > 0 else 0.0
                
                investimento_saida = -to_local(qty_entrada, moeda_entrada_upper, usd_brl_rate, data_hora)
                investimento_entrada = to_local(qty_saida, moeda_saida_upper, usd_brl_rate, data_hora)
                
                permuta_df = pd.DataFrame({
                    'Data': [data_hora.strftime("%d/%m/%Y %H:%M"), data_hora.strftime("%d/%m/%Y %H:%M")],
                    'Moeda': [moeda_entrada_upper, moeda_saida_upper],
                    'Quantidade': [-qty_entrada, qty_saida],
                    'Preço': [preco_saida, preco_entrada],  # Preço manual só na entrada
                    'Investimento': [investimento_saida, investimento_entrada],
                    'Taxa (%)': [0.0, 0.0],
                    'Taxa Moeda': [taxa_moeda, taxa_moeda],
                    'Taxa Quantidade': [taxa_valor, taxa_valor],
                    'Tipo': ['Permuta - Saída', 'Permuta - Entrada'],
                    'Corretora': [carteira, carteira]
                })
                permuta_df = _aplicar_taxa(permuta_df)
                st.session_state.transacoes = pd.concat([st.session_state.transacoes, permuta_df], ignore_index=True)
                st.success(f"✅ Permuta: {qty_entrada:.8f} {moeda_entrada_upper} → {qty_saida:.8f} {moeda_saida_upper} (taxa: {taxa_valor:.8f} {taxa_moeda})" if taxa_valor > 0 else f"✅ Permuta: {qty_entrada:.8f} {moeda_entrada_upper} → {qty_saida:.8f} {moeda_saida_upper}")
                
                # Build summaries for permuta - one for each perspective
                # summary_saida: perspective of what you PAID (moeda_saida = SOL)
                summary_saida = build_transaction_summary('Permuta', moeda_saida_upper, qty_saida, moeda_entrada_upper, qty_entrada, taxa_moeda, taxa_valor, usd_brl_rate, data_hora)
                # summary_entrada: perspective of what you RECEIVED (moeda_entrada = USDT)
                summary_entrada = build_transaction_summary('Permuta', moeda_entrada_upper, qty_entrada, moeda_saida_upper, qty_saida, taxa_moeda, taxa_valor, usd_brl_rate, data_hora)
                st.session_state.summaries.append(summary_saida)
                st.session_state.summaries.append(summary_entrada)
                save_data()
            else:
                st.error(f"❌ Permuta inválida: De={moeda_entrada_upper}({qty_entrada}), Para={moeda_saida_upper}({qty_saida}), iguais={moeda_saida_upper == moeda_entrada_upper}")

        elif tipo_operacao == "Venda":
            if qty_saida > 0 and preco_unitario > 0 and moeda_saida_upper and moeda_entrada_upper:
                # Para venda: moeda_entrada = o que você vende (De), moeda_saida = o que você recebe (Para)
                investimento_saida = -(get_average_cost_basis(moeda_entrada_upper, qty_entrada) or 0.0)  # Custo histórico do que vendeu (negativo) - SOL; 0 se veio de staking
                investimento_entrada = to_local(qty_saida, moeda_saida_upper, usd_brl_rate, data_hora)   # Valor recebido (positivo) - USDT
                if usd_brl_rate and moeda_saida_upper == "BRL" and moeda_entrada_upper in USD_STABLECOINS:
                    preco_unitario = usd_brl_rate
                venda_df = pd.DataFrame({
                    'Data': [data_hora.strftime("%d/%m/%Y %H:%M"), data_hora.strftime("%d/%m/%Y %H:%M")],
                    'Moeda': [moeda_entrada_upper, moeda_saida_upper],
                    'Quantidade': [-qty_entrada, qty_saida],
                    'Preço': [preco_unitario, preco_unitario],
                    'Investimento': [investimento_saida, investimento_entrada],
                    'Taxa (%)': [0.0, 0.0],
                    'Taxa Moeda': [taxa_moeda, taxa_moeda],
                    'Taxa Quantidade': [taxa_valor, taxa_valor],
                    'Tipo': ['Venda - Saída', 'Venda - Entrada'],
                    'Corretora': [carteira, carteira]
                })
                venda_df = _aplicar_taxa(venda_df)
                st.session_state.transacoes = pd.concat([st.session_state.transacoes, venda_df], ignore_index=True)
                preco_fonte = " (cotação Binance)" if usd_brl_rate and moeda_saida_upper == "BRL" and moeda_entrada_upper in USD_STABLECOINS else ""
                st.success(f"✅ Venda: {qty_entrada:.8f} {moeda_entrada_upper} por {qty_saida:.8f} {moeda_saida_upper}{preco_fonte} (taxa: {taxa_valor:.8f} {taxa_moeda})" if taxa_valor > 0 else f"✅ Venda: {qty_entrada:.8f} {moeda_entrada_upper} por {qty_saida:.8f} {moeda_saida_upper}{preco_fonte}")
                
                # Build summary for venda
                summary = build_transaction_summary('Venda', moeda_entrada_upper, qty_entrada, moeda_saida_upper, qty_saida, taxa_moeda, taxa_valor, usd_brl_rate, data_hora)
                st.session_state.summaries.append(summary)
                save_data()
            else:
                st.error("❌ Venda inválida: confirme a quantidade, preço e moedas selecionadas")

        elif tipo_operacao == "Compra":
            if qty_saida > 0 and preco_unitario > 0 and moeda_entrada_upper and moeda_saida_upper:
                if usd_brl_rate and moeda_entrada_upper == "BRL" and moeda_saida_upper in USD_STABLECOINS:
                    preco_unitario = usd_brl_rate
                
                # Ajustar quantidade e investimento se taxa for na mesma moeda da compra (lógica fiscal)
                quantidade_ajustada = qty_saida
                investimento_ajustado = to_local(qty_entrada, moeda_entrada, usd_brl_rate, data_hora)
                
                if taxa_valor > 0 and taxa_moeda == moeda_saida_upper:
                    # Taxa em cripto: deduz da quantidade recebida
                    # O investimento permanece igual (já é o valor total pago em BRL)
                    quantidade_ajustada = qty_saida - taxa_valor
                
                novo_rows = {
                    'Data': [data_hora.strftime("%d/%m/%Y %H:%M")],
                    'Moeda': [moeda_saida_upper],
                    'Quantidade': [quantidade_ajustada],
                    'Preço': [preco_unitario],
                    'Investimento': [investimento_ajustado],
                    'Taxa (%)': [0.0],
                    'Taxa Moeda': [taxa_moeda],
                    'Taxa Quantidade': [taxa_valor],
                    'Tipo': ['Compra'],
                    'Corretora': [carteira]
                }
                # Registrar saída da moeda de pagamento (sempre que for diferente da moeda comprada)
                if moeda_entrada_upper and moeda_entrada_upper != moeda_saida_upper:
                    preco_entrada_unitario = 1.0 if moeda_entrada_upper == 'BRL' else (usd_brl_rate or 1.0)
                    novo_rows['Data'].append(data_hora.strftime("%d/%m/%Y %H:%M"))
                    novo_rows['Moeda'].append(moeda_entrada_upper)
                    novo_rows['Quantidade'].append(-qty_entrada)
                    novo_rows['Preço'].append(preco_entrada_unitario)
                    novo_rows['Investimento'].append(-investimento_ajustado)
                    novo_rows['Taxa (%)'].append(0.0)
                    novo_rows['Taxa Moeda'].append(taxa_moeda)
                    novo_rows['Taxa Quantidade'].append(taxa_valor)
                    novo_rows['Tipo'].append('Compra - Saída')
                    novo_rows['Corretora'].append(carteira)
                novo = pd.DataFrame(novo_rows)
                # Para Compra: mesmo-moeda já ajustado acima; só criar Retirada para taxa em moeda diferente de ambos
                if taxa_valor > 0 and taxa_moeda and taxa_moeda not in ['', 'BRL'] and taxa_moeda.upper() != moeda_saida_upper.upper() and taxa_moeda.upper() != moeda_entrada_upper.upper():
                    retirada_taxa = pd.DataFrame([{'Data': data_hora.strftime('%d/%m/%Y %H:%M'), 'Moeda': taxa_moeda.upper(), 'Quantidade': -taxa_valor, 'Preço': 0.0, 'Investimento': 0.0, 'Taxa (%)': 0.0, 'Taxa Moeda': taxa_moeda.upper(), 'Taxa Quantidade': 0.0, 'Tipo': 'Retirada', 'Corretora': carteira}])
                    novo = pd.concat([novo, retirada_taxa], ignore_index=True)
                st.session_state.transacoes = pd.concat([st.session_state.transacoes, novo], ignore_index=True)
                preco_fonte = " (cotação Binance)" if usd_brl_rate and moeda_entrada_upper == "BRL" and moeda_saida_upper in USD_STABLECOINS else ""
                st.success(f"✅ Compra: {quantidade_ajustada:.8f} {moeda_saida_upper} por {qty_entrada:.8f} {moeda_entrada_upper}{preco_fonte} (taxa: {taxa_valor:.8f} {taxa_moeda})" if taxa_valor > 0 else f"✅ Compra: {quantidade_ajustada:.8f} {moeda_saida_upper} por {qty_entrada:.8f} {moeda_entrada_upper}{preco_fonte}")
                
                # Build summary for compra - passar preco_unitario que foi definido (manual ou Binance)
                summary = build_transaction_summary('Compra', moeda_entrada_upper, qty_entrada, moeda_saida_upper, qty_saida, taxa_moeda, taxa_valor, usd_brl_rate, data_hora, preco_unitario)
                st.session_state.summaries.append(summary)
                save_data()
            else:
                st.error("❌ Compra inválida: confirme a quantidade, preço e moedas selecionadas")

        elif tipo_operacao == "Transferência":
            if qty_entrada > 0 and moeda_transferencia and corretora_origem and corretora_destino and corretora_origem != corretora_destino:
                # Validar saldo na corretora de origem NA DATA DA TRANSFERÊNCIA (não saldo atual)
                _txns_ate_data = st.session_state.transacoes[
                    pd.to_datetime(st.session_state.transacoes['Data'], format='%d/%m/%Y %H:%M', errors='coerce') <= data_hora
                ]
                saldo_disponivel = calcular_saldos_por_corretora(_txns_ate_data).get(
                    f"{moeda_transferencia_upper} ({corretora_origem})", 0.0
                )
                
                if saldo_disponivel < qty_entrada and not modo_manual:
                    st.error(f"❌ Saldo insuficiente em {corretora_origem}!\n\n**Tentando transferir:** {qty_entrada:.8f} {moeda_transferencia}\n**Saldo disponível:** {saldo_disponivel:.8f} {moeda_transferencia}")
                else:
                    # Transferência entre corretoras - registra como saída na origem e entrada no destino
                    cost_basis = get_average_cost_basis(moeda_transferencia, qty_entrada, corretora_origem) or 0.0
                    
                    # Fallback: calcular manualmente se retornou 0
                    if cost_basis == 0.0 and not st.session_state.transacoes.empty:
                        _origem_df = st.session_state.transacoes[
                            (st.session_state.transacoes['Moeda'].str.upper() == moeda_transferencia.upper()) &
                            (st.session_state.transacoes['Corretora'].fillna('').str.strip().str.upper() == corretora_origem.upper()) &
                            (st.session_state.transacoes['Quantidade'] > 0) &
                            (st.session_state.transacoes['Tipo'].isin(['Compra', 'Entrada Inicial', 'Transferência']))
                        ]
                        _total_qty = float(_origem_df['Quantidade'].sum())
                        _total_inv = float(_origem_df['Investimento'].sum())
                        if _total_qty > 0:
                            _cmp = _total_inv / _total_qty
                            cost_basis = _cmp * qty_entrada
                            st.sidebar.info(f"📊 CMP calculado manualmente: R$ {_cmp:,.2f} por {moeda_transferencia}")
                    
                    usd_brl_rate = get_binance_usd_brl_rate(data_hora)
                    
                    # Buscar preço conforme a data da transferência
                    if preco_transferencia > 0:
                        preco_usado = preco_transferencia
                        st.sidebar.success(f"✅ Preço informado: R$ {preco_usado:,.2f}")
                    else:
                        # Buscar preço na Binance conforme a data da transferência
                        preco_cripto_brl = buscar_preco_cripto(f"{moeda_transferencia}BRL", data_hora.strftime("%d/%m/%Y %H:%M"))
                        
                        if not preco_cripto_brl and moeda_transferencia in USD_STABLECOINS:
                            # Para stablecoins, usar taxa USD/BRL
                            preco_cripto_brl = usd_brl_rate
                        
                        if not preco_cripto_brl:
                            # Tenta USDT se BRL não encontrado
                            preco_cripto_usd = buscar_preco_cripto(f"{moeda_transferencia}USDT", data_hora.strftime("%d/%m/%Y %H:%M"))
                            if preco_cripto_usd and usd_brl_rate:
                                preco_cripto_brl = preco_cripto_usd * usd_brl_rate
                        
                        if preco_cripto_brl:
                            preco_usado = preco_cripto_brl
                            st.sidebar.info(f"📊 Preço Binance em {data_hora.strftime('%d/%m/%Y %H:%M')}: R$ {preco_usado:,.2f}")
                        else:
                            preco_usado = 0.0
                            st.sidebar.warning(f"⚠️ Preço não disponível na Binance para {data_hora.strftime('%d/%m/%Y %H:%M')}")
                    
                    # Ajustar quantidade recebida considerando a taxa (mesma moeda ou convertida)
                    qty_recebida = qty_entrada
                    if taxa_valor > 0:
                        if taxa_moeda.upper() == moeda_transferencia.upper():
                            # Taxa na mesma moeda - deduz diretamente
                            qty_recebida = qty_entrada - taxa_valor
                        else:
                            # Taxa em moeda diferente - converter para a moeda da transferência
                            # Buscar preço da moeda da transferência para conversão
                            preco_moeda_trans_brl = buscar_preco_cripto(f"{moeda_transferencia.upper()}BRL", data_hora.strftime("%d/%m/%Y %H:%M"))
                            if not preco_moeda_trans_brl and moeda_transferencia.upper() in USD_STABLECOINS:
                                preco_moeda_trans_brl = usd_brl_rate
                            
                            if preco_moeda_trans_brl and preco_moeda_trans_brl > 0:
                                # Buscar preço da moeda da taxa em BRL
                                if taxa_moeda.upper() in USD_STABLECOINS:
                                    preco_taxa_brl = usd_brl_rate or 5.0  # fallback
                                else:
                                    preco_taxa_brl = buscar_preco_cripto(f"{taxa_moeda.upper()}BRL", data_hora.strftime("%d/%m/%Y %H:%M"))
                                    if not preco_taxa_brl:
                                        preco_taxa_brl = buscar_preco_cripto(f"{taxa_moeda.upper()}USDT", data_hora.strftime("%d/%m/%Y %H:%M"))
                                        if preco_taxa_brl and usd_brl_rate:
                                            preco_taxa_brl *= usd_brl_rate
                                
                                if preco_taxa_brl and preco_taxa_brl > 0:
                                    # Converter taxa para equivalente na moeda da transferência
                                    taxa_convertida = (taxa_valor * preco_taxa_brl) / preco_moeda_trans_brl
                                    qty_recebida = qty_entrada - taxa_convertida
                                    st.sidebar.info(f"💱 Taxa convertida: {taxa_valor:.8f} {taxa_moeda} ≈ {taxa_convertida:.8f} {moeda_transferencia}")
                                else:
                                    st.sidebar.warning(f"⚠️ Não foi possível converter taxa de {taxa_moeda} para {moeda_transferencia}. Mantendo quantidade completa.")
                            else:
                                st.sidebar.warning(f"⚠️ Preço de {moeda_transferencia} não disponível para conversão da taxa. Mantendo quantidade completa.")
                        
                        if qty_recebida <= 0:
                            st.error(f"❌ Taxa convertida maior ou igual à quantidade transferida. Operação cancelada.")
                            qty_recebida = qty_entrada  # fallback, mas não registra
                    
                    # Validar e ajustar cost_basis
                    if cost_basis <= 0:
                        st.sidebar.warning(f"⚠️ CMP não calculado ou zero. Usando fallback de preço de mercado.")
                        # Usar preço de mercado como último recurso para não perder o valor
                        if preco_usado > 0:
                            cost_basis = preco_usado * qty_entrada
                            st.sidebar.info(f"📊 Usando preço de mercado: R$ {preco_usado:,.2f} × {qty_entrada} = R$ {cost_basis:,.2f}")
                    
                    # Garantir que o investimento de entrada seja positivo
                    investimento_entrada = cost_basis * (qty_recebida / qty_entrada) if qty_entrada > 0 else cost_basis
                    if investimento_entrada < 0:
                        investimento_entrada = 0.0
                    
                    st.sidebar.success(f"✅ Transferindo custo: R$ {cost_basis:,.2f} da {corretora_origem} → {corretora_destino}")
                    
                    # DEBUG: Mostrar valores exatos
                    st.write(f"🔍 DEBUG TRANSFERÊNCIA:")
                    st.write(f"- Corretora origem: {corretora_origem}")
                    st.write(f"- Corretora destino: {corretora_destino}")
                    st.write(f"- Moeda: {moeda_transferencia}")
                    st.write(f"- Quantidade: {qty_entrada}")
                    st.write(f"- Cost basis calculado: R$ {cost_basis:,.2f}")
                    st.write(f"- Investimento entrada: R$ {investimento_entrada:,.2f}")
                    
                    transferencia_df = pd.DataFrame({
                        'Data': [data_hora.strftime("%d/%m/%Y %H:%M"), data_hora.strftime("%d/%m/%Y %H:%M")],
                        'Moeda': [moeda_transferencia, moeda_transferencia],
                        'Quantidade': [-qty_entrada, qty_recebida],
                        'Preço': [preco_usado if preco_usado > 0 else (cost_basis/qty_entrada if qty_entrada > 0 else 0), preco_usado if preco_usado > 0 else (cost_basis/qty_entrada if qty_entrada > 0 else 0)],
                        'Investimento': [-cost_basis, investimento_entrada],
                        'Taxa (%)': [0.0, 0.0],
                        'Taxa Moeda': [taxa_moeda, taxa_moeda],
                        'Taxa Quantidade': [taxa_valor, taxa_valor],
                        'Tipo': ['Transferência', 'Transferência'],
                        'Corretora': [corretora_origem, corretora_destino]
                    })
                    
                    # DEBUG: Mostrar o DataFrame antes de salvar
                    st.write("🔍 DEBUG - Transferência DataFrame:")
                    st.dataframe(transferencia_df[['Data', 'Moeda', 'Quantidade', 'Preço', 'Investimento', 'Tipo', 'Corretora']])
                    
                    st.session_state.transacoes = pd.concat([st.session_state.transacoes, transferencia_df], ignore_index=True)
                    summary = build_transaction_summary('Transferência', moeda_transferencia_upper, qty_entrada, moeda_transferencia_upper, qty_recebida, taxa_moeda, taxa_valor, usd_brl_rate, data_hora, preco_usado)
                    st.session_state.summaries.append(summary)
                    msg_preco = f" (preço: R$ {preco_usado:,.2f})" if preco_usado > 0 else ""
                    qty_msg = f"{qty_recebida:.8f}" if qty_recebida != qty_entrada else f"{qty_entrada:.8f}"
                    st.success(f"✅ Transferência: {qty_msg} {moeda_transferencia} ({corretora_origem} → {corretora_destino}){msg_preco}" + (f" (taxa: {taxa_valor:.8f} {taxa_moeda})" if taxa_valor > 0 else ""))
                    save_data()
            else:
                st.error("❌ Transferência inválida: verifique a moeda, quantidade e corretoras selecionadas (devem ser diferentes)")

        else:
            st.error(f"❌ Tipo de operação inválido: '{tipo_operacao}'. Selecione 'Transferência entre Corretoras' para transferir entre exchanges.")

st.sidebar.markdown("---")
st.sidebar.subheader("📊 Declarar Saldo Inicial")
with st.sidebar.expander("💰 Adicionar saldo pré-existente", expanded=False):
    corretora_inicial_preexist = st.selectbox("Corretora", get_corretoras(), key="corretora_inicial_preexist")
    col_moeda_init, col_qtd_init = st.columns(2)
    with col_moeda_init:
        moeda_inicial = st.selectbox("Moeda", all_options, key="moeda_inicial")
    with col_qtd_init:
        qtd_inicial = st.number_input("Quantidade", value=0.0, min_value=0.0, format="%.10f", key="qtd_inicial")
    
    if st.button("✅ Declarar Saldo Inicial", key="declarar_inicial"):
        if qtd_inicial > 0 and moeda_inicial:
            moeda_inicial_ticker = moeda_inicial.split(' - ')[0].strip().upper()
            # Criar data inicial (1 dia antes da primeira transação ou hoje se não houver)
            if not st.session_state.transacoes.empty:
                primeira_data = pd.to_datetime(st.session_state.transacoes['Data'].min(), format="%d/%m/%Y %H:%M")
                data_inicial = (primeira_data - timedelta(days=1)).strftime("%d/%m/%Y %H:%M")
            else:
                data_inicial = datetime.now().strftime("%d/%m/%Y %H:%M")
            
            entrada_inicial_df = pd.DataFrame({
                'Data': [data_inicial],
                'Moeda': [moeda_inicial_ticker],
                'Quantidade': [qtd_inicial],
                'Preço': [0.0],
                'Investimento': [0.0],
                'Taxa (%)': [0.0],
                'Taxa Moeda': [moeda_inicial_ticker],
                'Taxa Quantidade': [0.0],
                'Tipo': ['Entrada Inicial'],
                'Corretora': [corretora_inicial_preexist]
            })
            st.session_state.transacoes = pd.concat([st.session_state.transacoes, entrada_inicial_df], ignore_index=True)
            save_data()
            st.success(f"✅ Saldo inicial declarado: {qtd_inicial:.8f} {moeda_inicial_ticker} em {data_inicial}")
            st.rerun()
        else:
            st.error("❌ Quantidade deve ser maior que zero")

with st.sidebar.expander("🗑️ Remover saldo pré-existente", expanded=False):
    entradas_iniciais = st.session_state.transacoes[
        st.session_state.transacoes['Tipo'] == 'Entrada Inicial'
    ] if not st.session_state.transacoes.empty else pd.DataFrame()

    if entradas_iniciais.empty:
        st.info("Nenhum saldo pré-existente declarado.")
    else:
        for idx, row in entradas_iniciais.iterrows():
            col_info, col_btn = st.columns([3, 1])
            with col_info:
                st.caption(f"{row['Quantidade']:.8f} {row['Moeda']}  \n{row['Data']}")
            with col_btn:
                if st.button("🗑️", key=f"del_inicial_{idx}", help=f"Apagar {row['Moeda']}"):
                    st.session_state.transacoes = st.session_state.transacoes.drop(index=idx).reset_index(drop=True)
                    save_data()
                    st.rerun()

with st.sidebar.expander("📥 Importar Saldo Inicial", expanded=False):
    col_corretora_init, col_moeda_init_hist = st.columns(2)
    with col_corretora_init:
        corretora_inicial = st.selectbox("Corretora", get_corretoras(), key="corretora_inicial_hist")
    with col_moeda_init_hist:
        moeda_inicial_hist = st.selectbox("Moeda", all_options, key="moeda_inicial_hist")
    
    qtd_inicial_hist = st.number_input("Quantidade", value=0.0, min_value=0.0, format="%.8f", key="qtd_inicial_hist")
    investimento_inicial_hist = st.number_input("Investimento (R$) - custo de aquisição", value=0.0, min_value=0.0, format="%.2f", key="investimento_inicial_hist")
    data_inicial_hist = st.sidebar.date_input("Data do Saldo Inicial", value=datetime(2025, 1, 1).date(), key="data_inicial_hist")
    
    if st.button("📥 Importar Saldo Inicial", key="importar_saldo_inicial"):
        if qtd_inicial_hist > 0 and moeda_inicial_hist and corretora_inicial:
            moeda_inicial_hist_ticker = moeda_inicial_hist.split(' - ')[0].strip().upper()
            data_formatada = data_inicial_hist.strftime("%d/%m/%Y") + " 00:00"
            # Calcular preço unitário se investimento > 0
            preco_unit = investimento_inicial_hist / qtd_inicial_hist if qtd_inicial_hist > 0 and investimento_inicial_hist > 0 else 0.0
            
            saldo_inicial_df = pd.DataFrame({
                'Data': [data_formatada],
                'Moeda': [moeda_inicial_hist_ticker],
                'Quantidade': [qtd_inicial_hist],
                'Preço': [preco_unit],
                'Investimento': [investimento_inicial_hist],
                'Taxa (%)': [0.0],
                'Taxa Moeda': [moeda_inicial_hist_ticker],
                'Taxa Quantidade': [0.0],
                'Tipo': ['Compra'],
                'Corretora': [corretora_inicial]
            })
            st.session_state.transacoes = pd.concat([st.session_state.transacoes, saldo_inicial_df], ignore_index=True)
            save_data()
            st.success(f"📥 Saldo inicial importado: {qtd_inicial_hist:.8f} {moeda_inicial_hist_ticker} na {corretora_inicial} em {data_formatada}")
            st.rerun()
        else:
            st.error("❌ Quantidade deve ser maior que zero e corretora/moeda selecionadas")

if st.sidebar.button("🗑️ Limpar", width='stretch'):
    st.session_state.confirm_clear_all = True

if st.session_state.get('confirm_clear_all', False):
    st.sidebar.warning("⚠️ **Você tem certeza?** Todos os dados serão deletados permanentemente!")
    col1, col2 = st.sidebar.columns(2)
    with col1:
        if st.button("✅ Sim, deletar tudo", key="confirm_clear_yes"):
            # Limpar dados em memória
            st.session_state.transacoes = pd.DataFrame(columns=[
                'Data', 'Moeda', 'Quantidade', 'Preço', 'Investimento', 'Taxa (%)', 'Taxa Moeda', 'Taxa Quantidade', 'Tipo'
            ])
            st.session_state.summaries = []
            
            # Deletar arquivos salvos
            import os
            try:
                if os.path.exists('transactions.csv'):
                    os.remove('transactions.csv')
                if os.path.exists('summaries.json'):
                    os.remove('summaries.json')
                st.success("✅ Todos os dados foram limpos e arquivos deletados!")
            except Exception as e:
                st.error(f"❌ Erro ao deletar arquivos: {e}")
            
            st.session_state.confirm_clear_all = False
            st.rerun()
    with col2:
        if st.button("❌ Cancelar", key="confirm_clear_no"):
            st.session_state.confirm_clear_all = False
            st.rerun()

if st.sidebar.button("🔄 Limpar Cache de API", width='stretch'):
    st.cache_data.clear()
    st.success("✅ Cache de API limpo! Atualizar a página...")
    st.rerun()

st.sidebar.markdown("---")
st.sidebar.subheader("💾 Backup & Restauração")

backup_notes = st.sidebar.text_input("📝 Observação (opcional):", value="", key="backup_notes", placeholder="Ex: antes de lançar vendas de março")

col_b1, col_b2 = st.sidebar.columns(2)
with col_b1:
    if st.button("💾 Dados", key="btn_backup_dados", use_container_width=True):
        timestamp, _ = create_backup(backup_type='dados', notes=backup_notes)
        if timestamp:
            st.sidebar.success(f"✅ Backup de dados criado!")
with col_b2:
    if st.button("🖥️ Sistema", key="btn_backup_sistema", use_container_width=True):
        timestamp, _ = create_backup(backup_type='sistema', notes=backup_notes)
        if timestamp:
            st.sidebar.success(f"✅ Backup do sistema criado!")

# Restaurar Dados
backups_dados = list_backups(backup_type='dados')
if backups_dados:
    st.sidebar.markdown("**↩️ Restaurar Dados:**")
    opcoes_dados = [f"📅 {d[1]}" for d in backups_dados]
    sel_dados = st.sidebar.selectbox("", opcoes_dados, key="restore_dados_select", label_visibility="collapsed")
    if st.sidebar.button("↩️ Restaurar Dados", key="btn_restore_dados", use_container_width=True):
        idx = opcoes_dados.index(sel_dados)
        restore_backup(backups_dados[idx][0], backup_type='dados')
else:
    st.sidebar.caption("Nenhum backup de dados disponível.")

# Restaurar Sistema
backups_sistema = list_backups(backup_type='sistema')
if backups_sistema:
    st.sidebar.markdown("**↩️ Restaurar Sistema:**")
    opcoes_sistema = [f"📅 {d[1]}" for d in backups_sistema]
    sel_sistema = st.sidebar.selectbox("", opcoes_sistema, key="restore_sistema_select", label_visibility="collapsed")
    if st.sidebar.button("↩️ Restaurar Sistema", key="btn_restore_sistema", use_container_width=True):
        idx = opcoes_sistema.index(sel_sistema)
        restore_backup(backups_sistema[idx][0], backup_type='sistema')
else:
    st.sidebar.caption("Nenhum backup do sistema disponível.")

st.divider()

with st.expander("📊 Transações", expanded=False):
    if not st.session_state.transacoes.empty:
        df_display = st.session_state.transacoes.copy()
        for coluna in ['Quantidade', 'Preço', 'Investimento', 'Taxa Quantidade']:
            if coluna in df_display.columns:
                df_display[coluna] = df_display[coluna].apply(lambda x: f"{x:,.8f}" if pd.notnull(x) else "")
        st.dataframe(df_display, width='stretch', hide_index=True)
    else:
        st.info("Nenhuma transação adicionada")

with st.expander("🗑️ Deletar Transação", expanded=False):
    if not st.session_state.transacoes.empty:
        options = []
        indices = []
        for i, row in st.session_state.transacoes.iterrows():
            tipo = row['Tipo']
            moeda = row['Moeda']
            quantidade = row['Quantidade']
            data = row['Data']
            options.append(f"{len(indices)+1}: {data} - {tipo} - {moeda} {quantidade:.8f}")
            indices.append(i)

        selected = st.selectbox("Selecione a transação para deletar:", options, key="delete_select")

        if st.button("Deletar Transação", key="delete_button"):
            st.session_state.confirm_delete_transaction = True
            st.session_state.transaction_to_delete = (options.index(selected), indices[options.index(selected)])

        if st.session_state.get('confirm_delete_transaction', False):
            st.warning(f"⚠️ **Tem certeza que quer deletar?**\n\n{selected}")
            col1, col2 = st.columns(2)
            with col1:
                if st.button("✅ Sim, deletar", key="confirm_delete_yes"):
                    idx_selected, real_index = st.session_state.transaction_to_delete
                    st.session_state.transacoes = st.session_state.transacoes.drop(real_index).reset_index(drop=True)
                    recalculate_summaries()
                    save_data()
                    st.success(f"✅ Transação deletada!")
                    st.session_state.confirm_delete_transaction = False
                    st.rerun()
            with col2:
                if st.button("❌ Cancelar", key="confirm_delete_no"):
                    st.session_state.confirm_delete_transaction = False
                    st.rerun()
    else:
        st.info("Nenhuma transação para deletar")

st.divider()

# ===== EDITAR TRANSAÇÃO =====
with st.expander("✏️ Editar Transação", expanded=False):
    if not st.session_state.transacoes.empty:
        edit_options = []
        edit_indices = []
        _df_edit = st.session_state.transacoes
        _pares_entrada_usados = set()

        for i, row in _df_edit.iterrows():
            tipo = str(row.get('Tipo', ''))
            moeda = str(row.get('Moeda', ''))
            data = str(row.get('Data', ''))
            qty = float(row.get('Quantidade', 0.0) or 0.0)

            # Permutas: mostrar só a Saída, encontrar a Entrada para exibir "A → B"
            if tipo == 'Permuta - Saída':
                par = _df_edit[
                    (_df_edit['Data'] == data) &
                    (_df_edit['Tipo'] == 'Permuta - Entrada') &
                    (_df_edit.index != i)
                ]
                if not par.empty:
                    entrada_idx = par.index[0]
                    _pares_entrada_usados.add(entrada_idx)
                    moeda_entrada = str(par.iloc[0]['Moeda'])
                    label = f"🔄 Permuta: {moeda} → {moeda_entrada}  |  {data}"
                else:
                    label = f"🔄 Permuta - Saída: {moeda} {qty:,.8f}  |  {data}"
                edit_options.append(label)
                edit_indices.append(i)

            # Permuta - Entrada sem par já registrado: mostrar normalmente
            elif tipo == 'Permuta - Entrada' and i not in _pares_entrada_usados:
                label = f"🔄 Permuta - Entrada: {moeda} {qty:,.8f}  |  {data}"
                edit_options.append(label)
                edit_indices.append(i)

            # Compra - Saída: ocultar (exibida junto com a Compra)
            elif tipo == 'Compra - Saída':
                continue

            # Permuta - Entrada já pareada: ocultar
            elif tipo == 'Permuta - Entrada' and i in _pares_entrada_usados:
                continue

            # Venda - Entrada: ocultar (exibida junto com a Saída)
            elif tipo == 'Venda - Entrada':
                continue

            else:
                icons = {'Compra': '🛒', 'Venda - Saída': '💸', 'Transferência': '↔️',
                         'Entrada Inicial': '📥', 'Retirada': '📤', 'Depósito': '💵', 'Staking': '🏦'}
                icon = icons.get(tipo, '📋')
                sinal = '+' if qty >= 0 else ''
                label = f"{icon} {tipo}: {moeda} {sinal}{qty:,.8f}  |  {data}"
                edit_options.append(label)
                edit_indices.append(i)

        selected_edit_label = st.selectbox("Selecione a transação para editar:", edit_options, key="edit_select")
        idx_edit_pos = edit_options.index(selected_edit_label)
        real_idx_edit = edit_indices[idx_edit_pos]
        row_edit = st.session_state.transacoes.loc[real_idx_edit]

        is_permuta = 'Permuta' in str(row_edit['Tipo'])
        is_compra = str(row_edit['Tipo']) in ('Compra', 'Compra - Saída')

        if is_compra:
            st.info("🛒 Transação de Compra — edite os dois lados abaixo.")
            data_ref = str(row_edit['Data'])
            corr_ref = str(row_edit['Corretora'])

            if str(row_edit['Tipo']) == 'Compra':
                idx_compra = real_idx_edit
                par = st.session_state.transacoes[
                    (st.session_state.transacoes['Data'] == data_ref) &
                    (st.session_state.transacoes['Tipo'] == 'Compra - Saída') &
                    (st.session_state.transacoes['Corretora'] == corr_ref) &
                    (st.session_state.transacoes.index != real_idx_edit)
                ]
            else:
                idx_compra = None
                par = st.session_state.transacoes[
                    (st.session_state.transacoes['Data'] == data_ref) &
                    (st.session_state.transacoes['Tipo'] == 'Compra') &
                    (st.session_state.transacoes['Corretora'] == corr_ref) &
                    (st.session_state.transacoes.index != real_idx_edit)
                ]

            idx_saida_compra = None
            if not par.empty:
                if str(row_edit['Tipo']) == 'Compra':
                    par_options = [
                        f"{j+1}: #{i} — {r['Moeda']} {float(r['Quantidade']):,.8f} (R$ {float(r['Investimento']):,.2f})"
                        for j, (i, r) in enumerate(par.iterrows())
                    ]
                    st.markdown("**Selecione o par (Compra - Saída):**")
                    par_label = st.selectbox("Par:", par_options, key="par_select_compra_saida")
                    idx_saida_compra = list(par.index)[par_options.index(par_label)]
                else:
                    par_options = [
                        f"{j+1}: #{i} — {r['Moeda']} {float(r['Quantidade']):,.8f} (R$ {float(r['Investimento']):,.2f})"
                        for j, (i, r) in enumerate(par.iterrows())
                    ]
                    st.markdown("**Selecione o par (Compra):**")
                    par_label = st.selectbox("Par:", par_options, key="par_select_compra")
                    idx_compra = list(par.index)[par_options.index(par_label)]

            if idx_compra is not None:
                row_compra = st.session_state.transacoes.loc[idx_compra]
                row_saida_c = st.session_state.transacoes.loc[idx_saida_compra] if idx_saida_compra is not None else None

                ck = f"{idx_compra}_{idx_saida_compra}"
                data_c = st.text_input("Data (DD/MM/AAAA HH:MM)", value=str(row_compra['Data']), key=f"ec_data_{ck}")
                corretora_c = st.text_input("Corretora", value=str(row_compra['Corretora']), key=f"ec_corr_{ck}")
                col_tm, col_tq = st.columns(2)
                taxa_moeda_c = col_tm.text_input("Taxa Moeda", value=str(row_compra.get('Taxa Moeda', '') or ''), key=f"ec_tm_{ck}")
                taxa_qtd_c   = col_tq.number_input("Taxa Quantidade", value=float(row_compra.get('Taxa Quantidade', 0.0) or 0.0), format="%.8f", key=f"ec_tq_{ck}")

                st.markdown("**Compra (moeda recebida):**")
                col1, col2, col3, col4 = st.columns(4)
                moeda_c    = col1.text_input("Moeda",         value=str(row_compra['Moeda']),          key=f"ec_mc_{ck}")
                qtd_c      = col2.number_input("Quantidade",  value=float(row_compra['Quantidade']),   format="%.8f", key=f"ec_qc_{ck}")
                preco_c    = col3.number_input("Preço",       value=float(row_compra['Preço']),        format="%.8f", key=f"ec_pc_{ck}")
                inv_c      = col4.number_input("Investimento",value=float(row_compra['Investimento']), format="%.2f", key=f"ec_ic_{ck}")

                if row_saida_c is not None:
                    st.markdown("**Saída (moeda paga):**")
                    col1, col2, col3, col4 = st.columns(4)
                    moeda_sc  = col1.text_input("Moeda",         value=str(row_saida_c['Moeda']),          key=f"ec_ms_{ck}")
                    qtd_sc    = col2.number_input("Quantidade",  value=float(row_saida_c['Quantidade']),   format="%.8f", key=f"ec_qs_{ck}")
                    preco_sc  = col3.number_input("Preço",       value=float(row_saida_c['Preço']),        format="%.8f", key=f"ec_ps_{ck}")
                    inv_sc    = col4.number_input("Investimento",value=float(row_saida_c['Investimento']), format="%.2f", key=f"ec_is_{ck}")

                if st.button("💾 Salvar Compra", key="btn_salvar_compra"):
                    with st.spinner("Salvando e recalculando..."):
                        try:
                            moeda_c_antiga = str(st.session_state.transacoes.at[idx_compra, 'Moeda']).upper()
                            qty_c_antiga   = float(st.session_state.transacoes.at[idx_compra, 'Quantidade'])
                            for field, val in [('Data', data_c), ('Moeda', moeda_c.upper().strip()),
                                               ('Quantidade', qtd_c), ('Corretora', corretora_c.strip()),
                                               ('Taxa Moeda', taxa_moeda_c.upper().strip()), ('Taxa Quantidade', taxa_qtd_c)]:
                                st.session_state.transacoes.at[idx_compra, field] = val
                            if moeda_c.upper().strip() != moeda_c_antiga or abs(qtd_c - qty_c_antiga) > 1e-10:
                                st.session_state.transacoes.at[idx_compra, 'Preço'] = 0.0
                                st.session_state.transacoes.at[idx_compra, 'Investimento'] = 0.0
                            else:
                                st.session_state.transacoes.at[idx_compra, 'Preço'] = preco_c
                                st.session_state.transacoes.at[idx_compra, 'Investimento'] = inv_c
                            if idx_saida_compra is not None:
                                for field, val in [('Data', data_c), ('Moeda', moeda_sc.upper().strip()),
                                                   ('Quantidade', qtd_sc), ('Corretora', corretora_c.strip()),
                                                   ('Taxa Moeda', taxa_moeda_c.upper().strip()), ('Taxa Quantidade', taxa_qtd_c)]:
                                    st.session_state.transacoes.at[idx_saida_compra, field] = val
                                st.session_state.transacoes.at[idx_saida_compra, 'Preço'] = 0.0
                                st.session_state.transacoes.at[idx_saida_compra, 'Investimento'] = 0.0
                            recalcular_tudo()
                            st.toast("✅ Compra atualizada e recalculada!", icon="✅")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Erro ao salvar: {e}")

        elif is_permuta:
            st.info("🔄 Transação de Permuta — edite os dois lados abaixo.")

            data_ref = str(row_edit['Data'])
            idx_saida = None
            idx_entrada = None

            if 'Saída' in str(row_edit['Tipo']):
                idx_saida = real_idx_edit
                candidatas = st.session_state.transacoes[
                    (st.session_state.transacoes['Data'] == data_ref) &
                    (st.session_state.transacoes['Tipo'] == 'Permuta - Entrada') &
                    (st.session_state.transacoes.index != real_idx_edit)
                ]
                st.markdown("**Selecione o par (Permuta - Entrada):**")
                if candidatas.empty:
                    st.warning("⚠️ Nenhuma Permuta - Entrada encontrada no mesmo horário.")
                else:
                    par_options = [
                        f"{j+1}: #{i} — {r['Moeda']} {float(r['Quantidade']):,.8f} (R$ {float(r['Investimento']):,.2f})"
                        for j, (i, r) in enumerate(candidatas.iterrows())
                    ]
                    par_label = st.selectbox("Par:", par_options, key="par_select_edit")
                    idx_entrada = list(candidatas.index)[par_options.index(par_label)]
            else:
                idx_entrada = real_idx_edit
                candidatas = st.session_state.transacoes[
                    (st.session_state.transacoes['Data'] == data_ref) &
                    (st.session_state.transacoes['Tipo'] == 'Permuta - Saída') &
                    (st.session_state.transacoes.index != real_idx_edit)
                ]
                st.markdown("**Selecione o par (Permuta - Saída):**")
                if candidatas.empty:
                    st.warning("⚠️ Nenhuma Permuta - Saída encontrada no mesmo horário.")
                else:
                    par_options = [
                        f"{j+1}: #{i} — {r['Moeda']} {float(r['Quantidade']):,.8f} (R$ {float(r['Investimento']):,.2f})"
                        for j, (i, r) in enumerate(candidatas.iterrows())
                    ]
                    par_label = st.selectbox("Par:", par_options, key="par_select_edit")
                    idx_saida = list(candidatas.index)[par_options.index(par_label)]

            if idx_saida is not None and idx_entrada is not None:
                row_saida = st.session_state.transacoes.loc[idx_saida]
                row_entrada = st.session_state.transacoes.loc[idx_entrada]
                par_key = f"{idx_saida}_{idx_entrada}"

                data_p = st.text_input("Data (DD/MM/AAAA HH:MM)", value=str(row_saida['Data']), key=f"ep_data_{par_key}")
                corretora_p = st.text_input("Corretora", value=str(row_saida['Corretora']), key=f"ep_corr_{par_key}")
                col_tm_p, col_tq_p = st.columns(2)
                taxa_moeda_p = col_tm_p.text_input("Taxa Moeda", value=str(row_saida.get('Taxa Moeda', '') or ''), key=f"ep_tm_{par_key}")
                taxa_qtd_p   = col_tq_p.number_input("Taxa Quantidade", value=float(row_saida.get('Taxa Quantidade', 0.0) or 0.0), format="%.8f", key=f"ep_tq_{par_key}")

                st.markdown("**Saída (moeda entregue):**")
                col1, col2, col3, col4 = st.columns(4)
                moeda_saida_e   = col1.text_input("Moeda",         value=str(row_saida['Moeda']),          key=f"ep_ms_{par_key}")
                qtd_saida_e     = col2.number_input("Quantidade",   value=float(row_saida['Quantidade']),   format="%.8f", key=f"ep_qs_{par_key}")
                preco_saida_e   = col3.number_input("Preço",        value=float(row_saida['Preço']),        format="%.8f", key=f"ep_ps_{par_key}")
                inv_saida_e     = col4.number_input("Investimento", value=float(row_saida['Investimento']), format="%.2f", key=f"ep_is_{par_key}")

                st.markdown("**Entrada (moeda recebida):**")
                col1, col2, col3, col4 = st.columns(4)
                moeda_entrada_e = col1.text_input("Moeda",         value=str(row_entrada['Moeda']),          key=f"ep_me_{par_key}")
                qtd_entrada_e   = col2.number_input("Quantidade",   value=float(row_entrada['Quantidade']),   format="%.8f", key=f"ep_qe_{par_key}")
                preco_entrada_e = col3.number_input("Preço",        value=float(row_entrada['Preço']),        format="%.8f", key=f"ep_pe_{par_key}")
                inv_entrada_e   = col4.number_input("Investimento", value=float(row_entrada['Investimento']), format="%.2f", key=f"ep_ie_{par_key}")

                if st.button("💾 Salvar Permuta", key="btn_salvar_permuta"):
                    with st.spinner("Salvando e recalculando..."):
                        try:
                            for field, val in [('Data', data_p), ('Moeda', moeda_saida_e.upper().strip()),
                                               ('Quantidade', qtd_saida_e), ('Corretora', corretora_p.strip()),
                                               ('Taxa Moeda', taxa_moeda_p.upper().strip()), ('Taxa Quantidade', taxa_qtd_p)]:
                                st.session_state.transacoes.at[idx_saida, field] = val
                            st.session_state.transacoes.at[idx_saida, 'Preço'] = 0.0
                            st.session_state.transacoes.at[idx_saida, 'Investimento'] = 0.0
                            for field, val in [('Data', data_p), ('Moeda', moeda_entrada_e.upper().strip()),
                                               ('Quantidade', qtd_entrada_e), ('Corretora', corretora_p.strip()),
                                               ('Taxa Moeda', taxa_moeda_p.upper().strip()), ('Taxa Quantidade', taxa_qtd_p)]:
                                st.session_state.transacoes.at[idx_entrada, field] = val
                            st.session_state.transacoes.at[idx_entrada, 'Preço'] = 0.0
                            st.session_state.transacoes.at[idx_entrada, 'Investimento'] = 0.0
                            recalcular_tudo()
                            st.toast("✅ Permuta atualizada e recalculada!", icon="✅")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Erro ao salvar: {e}")
        else:
            with st.form("form_editar_transacao"):
                col1, col2 = st.columns(2)
                with col1:
                    data_edit       = st.text_input("Data (DD/MM/AAAA HH:MM)", value=str(row_edit['Data']), key="edit_data")
                    moeda_edit      = st.text_input("Moeda", value=str(row_edit['Moeda']), key="edit_moeda")
                    quantidade_edit = st.number_input("Quantidade", value=float(row_edit['Quantidade']), format="%.8f", key="edit_quantidade")
                    preco_edit      = st.number_input("Preço (R$)", value=float(row_edit['Preço']), format="%.8f", key="edit_preco")
                with col2:
                    investimento_edit = st.number_input("Investimento (R$)", value=float(row_edit['Investimento']), format="%.2f", key="edit_investimento")
                    tipos_disponiveis = ["Compra", "Venda", "Permuta - Entrada", "Permuta - Saída", "Depósito", "Retirada", "Transferência"]
                    tipo_idx      = tipos_disponiveis.index(row_edit['Tipo']) if row_edit['Tipo'] in tipos_disponiveis else 0
                    tipo_edit     = st.selectbox("Tipo", tipos_disponiveis, index=tipo_idx, key="edit_tipo")
                    corretora_edit = st.text_input("Corretora", value=str(row_edit['Corretora']), key="edit_corretora")
                    taxa_edit         = st.number_input("Taxa (%)", value=float(row_edit.get('Taxa (%)', 0.0)), format="%.4f", key="edit_taxa")
                    taxa_moeda_edit   = st.text_input("Taxa Moeda", value=str(row_edit.get('Taxa Moeda', '') or ''), key="edit_taxa_moeda")
                    taxa_qtd_edit     = st.number_input("Taxa Quantidade", value=float(row_edit.get('Taxa Quantidade', 0.0) or 0.0), format="%.8f", key="edit_taxa_qtd")
                salvar_edicao = st.form_submit_button("💾 Salvar Alterações")

            if salvar_edicao:
                with st.spinner("Salvando e recalculando..."):
                    try:
                        moeda_antiga = str(row_edit['Moeda']).upper().strip()
                        moeda_nova   = moeda_edit.upper().strip()
                        qty_antiga   = float(row_edit['Quantidade'])

                        st.session_state.transacoes.at[real_idx_edit, 'Data']         = data_edit
                        st.session_state.transacoes.at[real_idx_edit, 'Moeda']        = moeda_nova
                        st.session_state.transacoes.at[real_idx_edit, 'Quantidade']   = quantidade_edit
                        st.session_state.transacoes.at[real_idx_edit, 'Tipo']         = tipo_edit
                        st.session_state.transacoes.at[real_idx_edit, 'Corretora']    = corretora_edit.strip()
                        st.session_state.transacoes.at[real_idx_edit, 'Taxa (%)']        = taxa_edit
                        st.session_state.transacoes.at[real_idx_edit, 'Taxa Moeda']      = taxa_moeda_edit.upper().strip()
                        st.session_state.transacoes.at[real_idx_edit, 'Taxa Quantidade'] = taxa_qtd_edit

                        # Se moeda ou quantidade mudaram, zera preço/investimento para recalcular
                        moeda_mudou = moeda_nova != moeda_antiga
                        qty_mudou   = abs(quantidade_edit - qty_antiga) > 1e-10
                        if moeda_mudou or qty_mudou:
                            st.session_state.transacoes.at[real_idx_edit, 'Preço']        = 0.0
                            st.session_state.transacoes.at[real_idx_edit, 'Investimento'] = 0.0
                        else:
                            st.session_state.transacoes.at[real_idx_edit, 'Preço']        = preco_edit
                            st.session_state.transacoes.at[real_idx_edit, 'Investimento'] = investimento_edit

                        recalcular_tudo()
                        st.toast("✅ Transação atualizada e recalculada!", icon="✅")
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Erro ao salvar: {e}")
    else:
        st.info("Nenhuma transação para editar")

st.divider()

with st.expander("📥 Importar Saldo Inicial", expanded=False):
    st.markdown("""
**Use esta opção para inserir saldos históricos do ano passado.**  
Isso cria uma transação fictícia de "Compra" que será tratada normalmente pelo sistema.
""")

    col_import1, col_import2 = st.columns(2)
    with col_import1:
        moeda_import = select_moeda("Moeda", "import_moeda", all_options)
        quantidade_import = st.number_input("Quantidade", value=0.0, min_value=0.0, format="%.8f", key="quantidade_import")
        valor_medio_import = st.number_input("Valor Médio (R$)", value=0.0, min_value=0.0, format="%.2f", key="valor_medio_import")

    with col_import2:
        total_investido_import = st.number_input("Total Investido (R$)", value=0.0, min_value=0.0, format="%.2f", key="total_investido_import")
        data_import = st.date_input("Data do Saldo", value=datetime(2025, 12, 31), key="data_import")
        corretora_import = st.selectbox("Corretora", get_corretoras(), key="corretora_import")

    # Validação: Total Investido deve ser Quantidade × Valor Médio
    if quantidade_import > 0 and valor_medio_import > 0:
        calculado = quantidade_import * valor_medio_import
        if abs(total_investido_import - calculado) > 0.01:
            st.warning(f"⚠️ Total Investido calculado: R$ {calculado:,.2f} (diferente do inserido)")
            total_investido_import = calculado

    if st.button("📥 Importar Saldo", width='stretch'):
        if not moeda_import or quantidade_import <= 0 or valor_medio_import <= 0 or total_investido_import <= 0:
            st.error("❌ Preencha todos os campos corretamente")
        else:
            data_import_datetime = datetime.combine(data_import, datetime.min.time())
            nova_transacao = pd.DataFrame({
                'Data': [data_import_datetime.strftime("%d/%m/%Y %H:%M")],
                'Moeda': [moeda_import.upper()],
                'Quantidade': [quantidade_import],
                'Preço': [valor_medio_import],
                'Investimento': [total_investido_import],
                'Taxa (%)': [0.0],
                'Taxa Moeda': [moeda_import.upper()],
                'Taxa Quantidade': [0.0],
                'Tipo': ['Compra'],
                'Corretora': [corretora_import]
            })
            st.session_state.transacoes = pd.concat([st.session_state.transacoes, nova_transacao], ignore_index=True)
            data_import_datetime = datetime.combine(data_import, datetime.min.time())
            usd_brl_rate = get_binance_usd_brl_rate(data_import_datetime)
            summary = build_transaction_summary(
                'Compra',
                'BRL',
                total_investido_import,
                moeda_import.upper(),
                quantidade_import,
                moeda_import.upper(),
                0.0,
                usd_brl_rate,
                data_import_datetime,
                valor_medio_import
            )
            st.session_state.summaries.append(summary)
            save_data()
            st.success(f"✅ Saldo inicial importado: {quantidade_import:.8f} {moeda_import.upper()} por R$ {total_investido_import:,.2f} (CMP: R$ {valor_medio_import:,.2f})")
            st.rerun()

# ===== ABA 0: ANÁLISE POR CORRETORA =====
with main_tab0:
    # stakings_df já carregado pelo load_data() acima
    if 'stakings_df' not in st.session_state:
        st.session_state.stakings_df = pd.DataFrame(columns=['data', 'moeda', 'quantidade', 'preco_usd', 'valor_brl', 'corretora'])

    # Analysis by coin
    _tem_transacoes = not st.session_state.transacoes.empty
    _tem_staking = 'stakings_df' in st.session_state and not st.session_state.stakings_df.empty

    if _tem_transacoes or _tem_staking:
        st.header("📈 Análise por Corretora")

        corretoras_transacoes = set(st.session_state.transacoes['Corretora'].fillna('Binance').unique()) if _tem_transacoes else set()
        corretoras_staking = set(st.session_state.stakings_df['corretora'].fillna('Binance').unique()) if _tem_staking and 'corretora' in st.session_state.stakings_df.columns else set()
        corretoras = sorted(corretoras_transacoes | corretoras_staking)
        tabs_corretora = st.tabs([f"🏦 {c}" for c in corretoras])

        st.sidebar.checkbox(
            "Usar preço ao vivo da Binance",
            value=True,
            key='usar_preco_vivo',
            help=("Desligado, volta o comportamento antigo: vale o que está salvo em "
                  "precos_atuais.json, que pode estar defasado. Ligado, o preço atual da "
                  "Binance manda, e o que você digitar à mão continua valendo."),
        )

        # Traz o preço ao vivo de todas as moedas de uma vez, em paralelo, em vez de
        # uma por uma dentro do laço de renderização. Fica em cache por uma janela
        # de INTERVALO_VIVO, então só refaz a cada 10 minutos.
        LOTE_VIVO = lote_precos_vivo()

        for tab_corretora, corretora in zip(tabs_corretora, corretoras):
            with tab_corretora:
                df_corr = st.session_state.transacoes[st.session_state.transacoes['Corretora'] == corretora]
                _sk_opt = st.session_state.get('stakings_df', None)
                transacoes_padronizadas_corr = padronizar_transacoes_para_calculo_lucro(df_corr, corretora, stakings_df=_sk_opt)
                _progress_bar.progress(0.15, text=f"📈 Calculando lucros {corretora}...")
                with st.spinner(f"📈 Calculando lucros {corretora}..."):
                    resultados_lucro_corr = get_or_compute_all(
                        df_corr,
                        lambda: calcular_lucro_cmp(transacoes_padronizadas_corr),
                        [],
                        cache_key=f"lucro_corr_{corretora}",
                    )
                
                # Armazenar dados do CMP para sincronização entre componentes
                st.session_state[f'cmp_data_{corretora}'] = resultados_lucro_corr

                MOEDAS_FIAT = {'BRL', 'USDT', 'USDC', 'BUSD', 'DAI', 'TUSD', 'USDP', 'EUR', 'USD'}
                moedas_com_saldo = []
                for moeda in df_corr['Moeda'].dropna().str.upper().unique():
                    moeda_upper_check = str(moeda).upper()
                    df_moeda = df_corr[df_corr['Moeda'].str.upper() == moeda_upper_check]

                    if moeda_upper_check in MOEDAS_FIAT:
                        entradas = df_moeda[df_moeda['Quantidade'] > 0]['Quantidade'].sum()
                        saidas = df_moeda[df_moeda['Quantidade'] < 0]['Quantidade'].sum()
                        if abs(float(entradas)) > 0 or abs(float(saidas)) > 0:
                            moedas_com_saldo.append(str(moeda))
                        continue

                    saldo_staking = 0
                    if 'stakings_df' in st.session_state and not st.session_state.stakings_df.empty:
                        df_staking_corr = st.session_state.stakings_df[
                            (st.session_state.stakings_df['moeda'] == moeda)
                        ]
                        saldo_staking = df_staking_corr['quantidade'].sum()

                    moedas_com_saldo.append(str(moeda))

                if 'stakings_df' in st.session_state and not st.session_state.stakings_df.empty:
                    df_sk = st.session_state.stakings_df
                    if 'corretora' in df_sk.columns:
                        df_sk_corr = df_sk[df_sk['corretora'].fillna('Binance') == corretora]
                    else:
                        df_sk_corr = df_sk
                    moedas_com_saldo_upper = [str(m).upper() for m in moedas_com_saldo]
                    for moeda_staking in df_sk_corr['moeda'].unique():
                        moeda_staking_upper = str(moeda_staking).upper()
                        if moeda_staking_upper not in MOEDAS_FIAT and moeda_staking_upper not in moedas_com_saldo_upper:
                            moedas_com_saldo.append(moeda_staking_upper)
                            moedas_com_saldo_upper.append(moeda_staking_upper)

                if moedas_com_saldo:
                    st.subheader(f"Saldo em {corretora}")
                    moedas_sorted = sorted(moedas_com_saldo)
                    _col_sel, _col_icon = st.columns([4, 1])
                    with _col_sel:
                        moeda_selecionada = st.selectbox(
                            "Selecionar moeda",
                            moedas_sorted,
                            format_func=lambda m: m,
                            key=f"selectbox_moeda_{corretora}"
                        )
                    with _col_icon:
                        _icon_url = f"https://cdn.jsdelivr.net/gh/atomiclabs/cryptocurrency-icons@master/32/color/{str(moeda_selecionada).lower()}.png"
                        st.markdown(f"<br><img src='{_icon_url}' width='32' onerror=\"this.style.display='none'\">", unsafe_allow_html=True)
                    MOEDAS_FIAT = {'BRL', 'USDT', 'USDC', 'BUSD', 'DAI', 'TUSD', 'USDP', 'EUR', 'USD'}
                    for moeda in moedas_sorted:
                        if moeda != moeda_selecionada:
                            continue
                        if True:
                            df_m = df_corr[df_corr['Moeda'] == moeda]
                            moeda_upper = str(moeda).upper()
                            is_fiat = moeda_upper in MOEDAS_FIAT

                            if is_fiat:
                                if moeda_upper == 'BRL':
                                    # Dinheiro em espécie = só vendas para BRL + depósitos reais - compras com BRL + transferências
                                    vendas_brl = float(df_m[df_m['Tipo'] == 'Venda - Entrada']['Quantidade'].sum())
                                    depositos_reais_brl = float(df_m[df_m['Tipo'] == 'Depósito']['Quantidade'].sum())
                                    compras_brl_saida = abs(float(df_m[df_m['Tipo'] == 'Compra - Saída']['Quantidade'].sum()))
                                    transferencias_brl = float(df_m[df_m['Tipo'] == 'Transferência']['Quantidade'].sum())
                                    especie_brl = max(0.0, depositos_reais_brl + vendas_brl - compras_brl_saida + transferencias_brl)

                                    # Saldo contábil = capital total (depósitos + aportes + vendas)
                                    # NÃO subtrai compras: o BRL gasto em cripto não sumiu, virou ativo
                                    aportes_brl = float(df_m[df_m['Tipo'] == 'Aporte']['Quantidade'].sum())
                                    saldo_contabil_brl = aportes_brl + depositos_reais_brl + vendas_brl + transferencias_brl

                                    col1, col2 = st.columns(2)
                                    with col1:
                                        st.metric("💵 Dinheiro em Espécie (BRL)", f"R$ {especie_brl:,.2f}",
                                                  help="BRL parado na exchange: vendas recebidas + depósitos reais, menos compras realizadas.")
                                    with col2:
                                        st.metric("📊 Saldo Contábil (BRL)", f"R$ {saldo_contabil_brl:,.2f}",
                                                  help="Visão completa: inclui todos os aportes externos investidos em crypto + dinheiro em espécie.")

                                    st.divider()
                                    with st.expander("Detalhamento do Fluxo de BRL", expanded=False):
                                        c1, c2, c3, c4 = st.columns(4)
                                        with c1:
                                            st.metric("Aportes Externos", f"R$ {aportes_brl:,.2f}",
                                                      help="Dinheiro do banco investido direto em crypto (não passou pela carteira BRL).")
                                        with c2:
                                            st.metric("Depósitos Reais", f"R$ {depositos_reais_brl:,.2f}",
                                                      help="Depósitos manuais de BRL na exchange.")
                                        with c3:
                                            st.metric("Vendas → BRL", f"R$ {vendas_brl:,.2f}",
                                                      help="Total recebido em BRL por venda de cryptos.")
                                        with c4:
                                            st.metric("Compras ← BRL", f"R$ {compras_brl_saida:,.2f}",
                                                      help="Total gasto em BRL para comprar cryptos.")
                                        if transferencias_brl != 0:
                                            st.metric("Transferências BRL", f"R$ {transferencias_brl:,.2f}",
                                                      help="Transferências de BRL entre carteiras/corretoras (positivo = recebido, negativo = enviado).")
                                elif moeda_upper in USD_STABLECOINS:
                                    # Stablecoins (USDT, USDC, BUSD, etc): usar soma bruta do CSV para mostrar saldo real disponível
                                    # (CMP é para cálculo fiscal, mas para dinheiro em espécie queremos o saldo real na corretora)
                                    df_stable = df_corr[df_corr['Moeda'] == moeda]
                                    entradas_stable = float(df_stable[df_stable['Quantidade'] > 0]['Quantidade'].sum())
                                    saidas_stable = abs(float(df_stable[df_stable['Quantidade'] < 0]['Quantidade'].sum()))
                                    especie_stable = entradas_stable - saidas_stable
                                    # Para stablecoins, saldo contábil = saldo em espécie (não usa CMP)
                                    saldo_contabil_stable = especie_stable
                                    
                                    col1, col2 = st.columns(2)
                                    with col1:
                                        st.metric(f"💵 Dinheiro em Espécie ({moeda_upper})", f"{especie_stable:,.8f} {moeda_upper}")
                                    with col2:
                                        st.metric(f"📊 Saldo Contábil ({moeda_upper})", f"{saldo_contabil_stable:,.8f} {moeda_upper}")
                                else:
                                    entradas_fiat = float(df_m[df_m['Quantidade'] > 0]['Quantidade'].sum())
                                    saidas_fiat = abs(float(df_m[df_m['Quantidade'] < 0]['Quantidade'].sum()))
                                    saldo_fiat = max(0.0, entradas_fiat - saidas_fiat)
                                    custo_fiat = saldo_fiat
                                    cmp_fiat = (custo_fiat / entradas_fiat) if entradas_fiat > 0 else 0.0
                                    usd_brl_rate_fiat = get_binance_usd_brl_rate(instante_ao_vivo())
                                    preco_fiat = usd_brl_rate_fiat if usd_brl_rate_fiat else cmp_fiat
                                    preco_atual_fiat = st.number_input(f"Preço Atual (R$)", value=float(preco_fiat), key=f"preco_{corretora}_{moeda}")
                                    valor_atual_fiat = saldo_fiat * preco_atual_fiat
                                    col1, col2, col3 = st.columns(3)
                                    with col1:
                                        if saldo_fiat < 0.01:
                                            st.metric("Saldo na Exchange", f"{saldo_fiat:.6f}".rstrip('0').rstrip('.') + f" {moeda_upper}")
                                        else:
                                            st.metric("Saldo na Exchange", f"{saldo_fiat:,.2f} {moeda_upper}")
                                    with col2:
                                        st.metric("CMP (R$)", f"R$ {cmp_fiat:,.4f}")
                                    with col3:
                                        st.metric("Valor Atual", f"R$ {valor_atual_fiat:,.2f}")
                            else:
                                dados_moeda_lucro = resultados_lucro_corr.get('por_moeda', {}).get(moeda_upper, {})
                                qtd_atual_transacoes = float(dados_moeda_lucro.get('quantidade_atual', 0.0) or 0.0)
                                custo_total_remanescente = float(dados_moeda_lucro.get('custo_total_acumulado', 0.0) or 0.0)
                                lucro_realizado_acumulado = float(dados_moeda_lucro.get('lucro_prejuizo', 0.0) or 0.0)
                                _linhas_moeda = df_corr[df_corr['Moeda'].str.upper() == moeda_upper]
                                _quantidade_bruta = float(_linhas_moeda['Quantidade'].abs().sum())
                                _tolerancia_saldo = max(
                                    1e-12,
                                    math.ulp(max(_quantidade_bruta, 1.0))
                                    * max(1, len(_linhas_moeda)) * 4,
                                )
                                if abs(qtd_atual_transacoes) <= _tolerancia_saldo:
                                    qtd_atual_transacoes = 0.0
                                    custo_total_remanescente = 0.0

                                custo_unidades_vendidas = sum(
                                    float(transacao.get('custo_venda', 0.0) or 0.0)
                                    for transacao in dados_moeda_lucro.get('transacoes', [])
                                    if transacao.get('tipo') == 'VENDA'
                                )
                                base_retorno = custo_total_remanescente + custo_unidades_vendidas
                                cmp = (custo_total_remanescente / qtd_atual_transacoes) if qtd_atual_transacoes > 0 else 0.0
                                total_qty = qtd_atual_transacoes
                                # Usar dados do CMP para consistência (não dados brutos do CSV)
                                saldos_por_corretora_moeda = {corretora: qtd_atual_transacoes} if qtd_atual_transacoes > 0 else {}

                                col1, col2, col3, col4 = st.columns(4)
                                with col1:
                                    # Mais casas decimais para valores muito pequenos
                                    if total_qty < 0.00001:
                                        st.metric("Quantidade Total", f"{total_qty:.10f}".rstrip('0').rstrip('.'))
                                    elif total_qty < 0.0001:
                                        st.metric("Quantidade Total", f"{total_qty:.8f}".rstrip('0').rstrip('.'))
                                    elif total_qty < 0.01:
                                        st.metric("Quantidade Total", f"{total_qty:.8f}".rstrip('0').rstrip('.'))
                                    else:
                                        st.metric("Quantidade Total", f"{total_qty:.8f}".rstrip('0').rstrip('.'))
                                with col2:
                                    st.metric("CMP (R$)", f"R$ {cmp:,.2f}")
                                with col3:
                                    st.metric("Total Investido", f"R$ {custo_total_remanescente:,.2f}")
                                with col4:
                                    preco_atual_auto = preco_ao_vivo_brl(moeda, LOTE_VIVO)
                                    if not preco_atual_auto:
                                        preco_atual_auto = cmp if cmp > 0 else 0.0
                                    chave_preco = f"{corretora}_{moeda}"
                                    preco_padrao = get_preco_padrao(corretora, moeda, preco_atual_auto, cmp)
                                    # A chave da caixa leva o balde de 10 min. Quando a janela
                                    # vira, o Streamlit recria o campo já com o preço novo, em
                                    # vez de ficar mostrando o valor que ficou preso na sessão.
                                    balde = instante_ao_vivo().strftime("%d%m%H%M")
                                    preco_atual = st.number_input(f"Preço Atual (R$)", value=preco_padrao, key=f"preco_{chave_preco}_{balde}")
                                    if preco_atual != preco_padrao:
                                        st.session_state.precos_atuais[chave_preco] = preco_atual
                                        st.session_state.precos_override[chave_preco] = preco_atual

                                if saldos_por_corretora_moeda:
                                    st.write("**Saldo por corretora:**")
                                    for corretora_nome, qtd in sorted(saldos_por_corretora_moeda.items()):
                                        st.write(f"- {corretora_nome}: {qtd:.8f} {moeda}")

                                valor_atual = total_qty * preco_atual
                                lucro_nao_realizado = valor_atual - custo_total_remanescente
                                lucro = lucro_realizado_acumulado + lucro_nao_realizado
                                pct = (lucro / base_retorno * 100) if base_retorno > 0 else 0

                                col1, col2, col3 = st.columns(3)
                                with col1:
                                    st.metric("Valor Atual", f"R$ {valor_atual:,.2f}")
                                with col2:
                                    cor = "🟢" if lucro >= 0 else "🔴"
                                    st.metric(f"{cor} Lucro/Prejuízo", f"R$ {lucro:,.2f}", f"{pct:+.2f}%")
                                with col3:
                                    st.metric("Retorno", f"{pct:+.2f}%")

                            moeda_summaries = sorted(
                                [s for s in st.session_state.summaries if s.get('moeda') == moeda],
                                key=lambda resumo: datetime.strptime(resumo['timestamp'], '%d/%m/%Y %H:%M')
                            )
                            if moeda_summaries:
                                with st.expander("📋 Resumos das Transações", expanded=False):
                                    for summary in moeda_summaries:
                                        with st.expander(f"{summary['tipo']} - {summary['timestamp']}", expanded=False):
                                            col1, col2 = st.columns(2)
                                            with col1:
                                                st.write(f"**Tipo:** {summary['tipo']}")
                                                st.write(f"**Recebido:** {summary['received']}")
                                                st.write(f"**Pago:** {summary.get('paid', summary.get('sold', 'N/A'))}")
                                                st.write(f"**Taxa:** {summary['fee']}")
                                                st.write(f"**Dólar (ptax):** {summary['dolar_ptax']}")
                                            with col2:
                                                st.write(f"**Preço ({summary['moeda']}):** {summary['price_local']}")
                                                st.write(f"**{summary['label_total_purchase']}:** {summary['total_purchase_display']}")
                                                st.write(f"**{summary['label_total_sale']}:** {summary.get('total_sale_display', 'N/A')}")
                                                st.write(f"**{summary['label_profit']}:** {summary['profit_display']}")
                                                st.write(f"**Valor p/ limite IN1888:** {summary['limit_value_display']}")
                else:
                    st.info(f"💡 Nenhuma moeda com saldo positivo em {corretora}.")
                    st.write("Verifique a aba '💱 Transações' para ver movimentos de saída e entrada nessa corretora.")
    else:
        st.info("💡 Nenhuma transação registrada ainda. Use a aba '💱 Transações' para inserir seus lançamentos.")

    if 'precos_atuais' in st.session_state and st.session_state.precos_atuais:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        precos_file = os.path.join(script_dir, 'precos_atuais.json')
        with open(precos_file, 'w') as f:
            json.dump(st.session_state.precos_atuais, f)

# ===== ABA 2: RESUMOS =====
# ===== ABA 2: RESUMOS =====
with main_tab2:
    with st.expander("📊 Resumos das Transações", expanded=False):
        if st.session_state.summaries:
            sorted_summaries = sorted(
                st.session_state.summaries,
                key=lambda resumo: datetime.strptime(resumo['timestamp'], '%d/%m/%Y %H:%M')
            )
            for resumo in sorted_summaries[-10:]:  # Últimas 10 transações
                with st.expander(f"{resumo['timestamp']} - {resumo['tipo']}"):
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        if 'received' in resumo:
                            st.write(f"**Recebido:** {resumo['received']}")
                        if 'paid' in resumo:
                            st.write(f"**Pago:** {resumo['paid']}")
                        if 'fee' in resumo:
                            st.write(f"**Taxa:** {resumo['fee']}")
                    
                    with col2:
                        if 'dolar_ptax' in resumo:
                            st.write(f"**Dólar (ptax):** {resumo['dolar_ptax']}")
                        if 'price_usd' in resumo:
                            st.write(f"**Preço (USDT):** {resumo['price_usd']}")
                        if 'price_local' in resumo:
                            st.write(f"**Preço (BRL):** {resumo['price_local']}")
                        
                        if 'total_purchase' in resumo:
                            st.write(f"**{resumo['label_total_purchase']}:** {resumo['total_purchase_display']}")
                        if 'total_sale' in resumo:
                            st.write(f"**{resumo['label_total_sale']}:** {resumo['total_sale_display']}")
                        if 'profit_local' in resumo:
                            st.write(f"**{resumo['label_profit']}:** {resumo['profit_display']}")
                        
                        if 'limit_value_display' in resumo:
                            st.write(f"**Valor p/ limite IN1888:** {resumo['limit_value_display']}")
        else:
            st.info("Nenhuma transação registrada ainda.")

# ===== ABA 3: CONSULTA DE PREÇOS =====
with main_tab3:
    st.header("💹 Consulta de Preços de Criptomoedas")
    st.markdown("Consulte preços históricos ou atuais de qualquer criptomoeda na Binance")

    col1, col2 = st.columns(2)

    with col1:
        moeda_consulta = st.text_input(
            "Moeda (símbolo):",
            value="BTC",
            help="Digite o símbolo da moeda, ex: BTC, ETH, SOL, BNB, ADA..."
        ).strip().upper()

    with col2:
        data_hora = st.text_input(
            "Data e hora (DD/MM/AAAA HH:MM):",
            datetime.now().strftime("%d/%m/%Y %H:%M"),
            help="Formato: DD/MM/AAAA HH:MM (ex: 17/04/2026 20:30)"
        )

    if st.button("🔍 Consultar Preço", type="primary"):
        if not moeda_consulta:
            st.error("❌ Digite o símbolo da moeda")
        elif not data_hora or len(data_hora.split()) != 2:
            st.error("❌ Formato de data/hora inválido. Use: DD/MM/AAAA HH:MM")
        else:
            try:
                dt_consulta = datetime.strptime(data_hora, "%d/%m/%Y %H:%M")
                usd_brl_rate_consulta = get_binance_usd_brl_rate(dt_consulta)
                preco_brl = None
                preco_usd = None
                par_usado = None

                # 1. Tenta direto em BRL
                par_brl = f"{moeda_consulta}BRL"
                preco_brl = buscar_preco_cripto(par_brl, data_hora)
                if preco_brl:
                    par_usado = par_brl

                # 2. Se não achou em BRL, tenta USDT e converte
                if not preco_brl:
                    par_usdt = f"{moeda_consulta}USDT"
                    preco_usd = buscar_preco_cripto(par_usdt, data_hora)
                    if preco_usd and usd_brl_rate_consulta:
                        preco_brl = preco_usd * usd_brl_rate_consulta
                        par_usado = f"{par_usdt} × USDTBRL"

                # 3. Se é estável em USD (ex: USDT, USDC), usa taxa direta
                if not preco_brl and moeda_consulta in {'USDT', 'USDC', 'BUSD', 'DAI', 'TUSD'}:
                    if usd_brl_rate_consulta:
                        preco_brl = usd_brl_rate_consulta
                        par_usado = "USDTBRL (taxa de câmbio)"

                if preco_brl:
                    st.success(f"✅ **Preço encontrado via {par_usado}**")
                    col_a, col_b, col_c = st.columns(3)
                    with col_a:
                        st.metric(f"{moeda_consulta} em BRL", f"R$ {preco_brl:,.4f}")
                    with col_b:
                        if preco_usd:
                            st.metric(f"{moeda_consulta} em USD", f"$ {preco_usd:,.4f}")
                        elif preco_brl and usd_brl_rate_consulta:
                            st.metric(f"{moeda_consulta} em USD", f"$ {preco_brl / usd_brl_rate_consulta:,.4f}")
                    with col_c:
                        if usd_brl_rate_consulta:
                            st.metric("Taxa USD/BRL", f"R$ {usd_brl_rate_consulta:,.4f}")
                else:
                    st.error(f"❌ Nenhum dado encontrado para {moeda_consulta} em {data_hora}")
                    st.info(f"💡 Pares tentados: `{moeda_consulta}BRL` e `{moeda_consulta}USDT`. Verifique se o símbolo existe na Binance.")
            except ValueError:
                st.error("❌ Formato de data/hora inválido. Use: DD/MM/AAAA HH:MM")
            except Exception as e:
                st.error(f"❌ Erro ao consultar preço: {str(e)}")

# ===== ABA 4: REFERÊNCIA =====
with main_tab4:
    st.header("📚 Banco de Dados de Moedas")

    tab1, tab2, tab3 = st.tabs(["🪙 Criptoativos", "💱 Moedas Fiduciárias", "🔍 Buscar"])

    with tab1:
        st.subheader("Criptoativos Registrados")
        
        # Agrupar por tipo
        bitcoin = {k: v for k, v in CRIPTOATIVOS.items() if "8.1" in v["tipo"]}
        altcoins = {k: v for k, v in CRIPTOATIVOS.items() if "8.2" in v["tipo"]}
        stablecoins = {k: v for k, v in CRIPTOATIVOS.items() if "8.3" in v["tipo"]}
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        st.markdown("**8.1 - Bitcoin**")
        for simbolo, info in bitcoin.items():
            st.markdown(f"- `{simbolo}`: {info['nome']}")
    
    with col2:
        st.markdown("**8.2 - Altcoins**")
        for simbolo, info in altcoins.items():
            st.markdown(f"- `{simbolo}`: {info['nome']}")
    
    with col3:
        st.markdown("**8.3 - Stablecoins**")
        for simbolo, info in stablecoins.items():
            st.markdown(f"- `{simbolo}`: {info['nome']}")

with tab2:
    st.subheader("Moedas Fiduciárias")
    moedas_fiat = {
        "REAL": "Real Brasileiro",
        "BRL": "Real Brasileiro (código)",
        "USD": "Dólar Americano",
        "EUR": "Euro",
        "JPY": "Iene Japonês",
        "GBP": "Libra Esterlina",
        "CHF": "Franco Suíço",
        "CAD": "Dólar Canadense",
        "AUD": "Dólar Australiano"
    }
    
    for simbolo, nome in moedas_fiat.items():
        st.markdown(f"- `{simbolo}`: {nome}")

with tab3:
    st.subheader("🔍 Buscar Moeda")
    busca = st.text_input("Digite o símbolo ou nome da moeda", "BTC").upper()
    
    encontrado = False
    
    # Buscar em criptoativos
    if busca in CRIPTOATIVOS:
        info = CRIPTOATIVOS[busca]
        st.success(f"✅ Encontrado: {busca}")
        st.info(f"**Nome**: {info['nome']}\n**Tipo**: {info['tipo']}")
        encontrado = True
    
    # Buscar em moedas fiduciárias
    moedas_fiat = {"REAL": "Real", "BRL": "Real", "USD": "Dólar", "EUR": "Euro", 
                   "JPY": "Iene", "GBP": "Libra", "CHF": "Franco", "CAD": "Dólar CA", "AUD": "Dólar AU"}
    if busca in moedas_fiat:
        st.success(f"✅ Encontrado: {busca}")
        st.info(f"**Moeda Fiduciária**: {moedas_fiat[busca]}")
        encontrado = True
    
    if not encontrado and busca:
        st.warning(f"❓ {busca} não foi encontrado. Adicione à lista se necessário.")

st.divider()
st.header("ℹ️ Como Funciona")

st.markdown("""
### 🎯 Detecção Automática com Validação

O app valida automaticamente se é permuta, compra ou venda:

**🔄 Permuta (Moeda ↔ Moeda)**
- Ambas devem ser **criptoativos registrados**
- Ex: BTC ↔ ETH, SOL ↔ ADA

**💵 Compra/Venda (Fiat)**
- Deixe "Para moeda" vazio
- Selecione Compra ou Venda
- Ex: Compra de BTC com Reais

**💰 Venda para Fiduciária**
- Criptoativo → Moeda Fiduciária
- Ex: BTC → REAL (venda automática)

**🛍️ Compra com Fiduciária**
- Moeda Fiduciária → Criptoativo
- Ex: REAL → SOL (compra automática)

---

### 📋 Classificação de Criptoativos (IRPF - Grupo 08)

**8.1 - Bitcoin**
- BTC

**8.2 - Altcoins** (outras criptomoedas)
- ETH, SOL, ADA, XRP, LTC, DOT, LINK, AVAX, MATIC, DOGE, BCH, ETC

**8.3 - Stablecoins** (pareadas com moedas fiduciárias)
- USDT, USDC, BRZ, DAI, BUSD, USDP

**8.99 - Outros Criptoativos**
- Tokens de governança, fan tokens, etc.

---

### ⚠️ Moedas Fiduciárias Reconhecidas
REAL, BRL, USD, EUR, JPY, GBP, CHF, CAD, AUD

Qualquer outra combinação será validada automaticamente!
""")

# ===== CONSULTA DE PREÇOS =====
st.header("💹 Consulta de Preços")
st.markdown("Consulte preços de criptomoedas na Binance")

ticker = st.selectbox("Moeda:", ["SOLBRL", "BTCBRL", "ETHBRL", "SOLUSDT", "BTCUSDT", "ETHUSDT"])
data_hora = st.text_input("Data/Hora (DD/MM/AAAA HH:MM):", datetime.now().strftime("%d/%m/%Y %H:%M"))

if st.button("Consultar"):
    try:
        preco = buscar_preco_cripto(ticker, data_hora)
        if preco:
            st.success(f"Preço: R$ {preco:,.2f}")
        else:
            st.error("Preço não encontrado")
    except Exception as e:
        st.error(f"Erro: {e}")

# ===== ABA 5: LUCRO/PREJUÍZO =====
with main_tab5:
    st.header("💰 Análise de Lucro/Prejuízo")
    
    _tem_dados_tab5 = not st.session_state.transacoes.empty or (_tem_staking)
    if not _tem_dados_tab5:
        st.info("📋 Nenhuma transação registrada ainda.")
    else:
        MOEDAS_FIAT_TAB5 = {'BRL', 'USDT', 'USDC', 'BUSD', 'DAI', 'TUSD', 'USDP', 'EUR', 'USD'}
        transacoes_df = st.session_state.transacoes.copy()
        transacoes_df['eh_permuta'] = transacoes_df['Tipo'].str.contains('Permuta', na=False) if not transacoes_df.empty else pd.Series([], dtype=bool)

        # ===== SELETOR DE ANO FISCAL =====
        _anos_disponiveis = sorted(
            transacoes_df['Data'].apply(
                lambda d: pd.to_datetime(d, format='%d/%m/%Y %H:%M', errors='coerce')
            ).dropna().dt.year.unique().tolist(),
            reverse=True
        )
        _ano_atual = datetime.now().year
        _ano_default = _ano_atual if _ano_atual in _anos_disponiveis else (_anos_disponiveis[0] if _anos_disponiveis else _ano_atual)
        col_ano, col_info = st.columns([2, 5])
        with col_ano:
            ano_selecionado = st.selectbox(
                "📅 Ano fiscal (IR):",
                _anos_disponiveis,
                index=_anos_disponiveis.index(_ano_default) if _ano_default in _anos_disponiveis else 0,
                key="tab5_ano_filtro"
            )
        with col_info:
            st.info(f"Mostrando **lucros e prejuízos realizados em {ano_selecionado}**. O CMP é calculado desde o início do histórico.", icon="ℹ️")

        # ===== ANÁLISE DE COMPRA-VENDA usando calcular_lucro_cmp (mesma lógica da Análise por Corretora) =====
        compras_vendas = transacoes_df[~transacoes_df['eh_permuta']].copy() if not transacoes_df.empty else pd.DataFrame()

        if not compras_vendas.empty:
            st.subheader("📊 Análise de Operações (Compra-Venda)")

            # Usar mesma função da Análise por Corretora
            _sk_opt_tab5 = st.session_state.get('stakings_df', None)
            transacoes_padronizadas_tab5 = padronizar_transacoes_para_calculo_lucro(st.session_state.transacoes, stakings_df=_sk_opt_tab5)
            _progress_bar.progress(0.20, text=f"💰 Calculando lucro/prejuízo {ano_selecionado}...")
            with st.spinner(f"💰 Calculando lucro/prejuízo {ano_selecionado}..."):
                resultados_tab5 = get_or_compute_all(
                    st.session_state.transacoes,
                    lambda: calcular_lucro_cmp(transacoes_padronizadas_tab5, ano_filtro=ano_selecionado),
                    [],
                    cache_key=f"lucro_tab5_{ano_selecionado}",
                )

            analise_dados = []

            moedas_ativas = list(compras_vendas['Moeda'].unique())

            for moeda in moedas_ativas:
                moeda_upper = str(moeda).upper()
                is_fiat_tab5 = moeda_upper in MOEDAS_FIAT_TAB5
                df_moeda_txns = compras_vendas[compras_vendas['Moeda'] == moeda].copy()
                df_moeda_txns['Data'] = pd.to_datetime(df_moeda_txns['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
                df_moeda_txns = df_moeda_txns.sort_values('Data')

                if is_fiat_tab5:
                    entradas = float(df_moeda_txns[df_moeda_txns['Tipo'].isin(['Venda - Entrada', 'Compra'])]['Quantidade'].sum())
                    saidas = float(df_moeda_txns[df_moeda_txns['Tipo'].isin(['Compra - Saída', 'Venda - Saída'])]['Quantidade'].sum())
                    saldo_fiat = entradas + saidas
                    custo_fiat = float(df_moeda_txns[df_moeda_txns['Tipo'].isin(['Venda - Entrada', 'Compra'])]['Investimento'].sum())
                    cmp = (custo_fiat / entradas) if entradas > 0 else (1.0 if moeda_upper == 'BRL' else 0.0)
                    if moeda_upper == 'BRL':
                        preco_atual = 1.0
                    else:
                        usd_brl_tab5 = get_binance_usd_brl_rate(instante_ao_vivo())
                        preco_atual = usd_brl_tab5 if usd_brl_tab5 else cmp
                    valor_atual_posicoes = saldo_fiat * preco_atual
                    lucro_nao_realizado = valor_atual_posicoes - custo_fiat
                    lucro_total = lucro_nao_realizado
                    percentual = (lucro_total / custo_fiat * 100) if custo_fiat != 0 else 0
                    total_recebido_vendas = float(df_moeda_txns[df_moeda_txns['Tipo'].isin(['Venda - Entrada'])]['Investimento'].sum())
                    analise_dados.append({
                        'Moeda': moeda_upper, 'Valor Investido': custo_fiat,
                        'Valor Recebido': total_recebido_vendas, 'Valor Atual Posições': valor_atual_posicoes,
                        'Razão': total_recebido_vendas / custo_fiat if custo_fiat else 0,
                        'Lucro/Prejuízo': lucro_total, 'Percentual': percentual,
                        'Saldo': saldo_fiat, 'CMP': cmp, 'Preço Atual': preco_atual,
                        'Classificação': "🟢 LUCRO" if lucro_total > 0 else ("🔴 PREJUÍZO" if lucro_total < 0 else "⚪ NORMAL"),
                        'Detalhes': []
                    })
                else:
                    dados = resultados_tab5.get('por_moeda', {}).get(moeda_upper, {})
                    saldo = float(dados.get('quantidade_atual', 0.0) or 0.0)
                    custo_remanescente = float(dados.get('custo_total_acumulado', 0.0) or 0.0)
                    lucro_realizado = float(dados.get('lucro_prejuizo', 0.0) or 0.0)
                    cmp = (custo_remanescente / saldo) if saldo > 0 else 0.0

                    corretoras_moeda = compras_vendas[compras_vendas['Moeda'] == moeda]['Corretora'].unique()
                    # Mesmo critério da aba de análise: preço ao vivo manda, o valor
                    # salvo em precos_atuais.json é só fallback. Antes esta aba lia o
                    # JSON primeiro e, como as chaves sempre existiam, o preço de meses
                    # atrás entrava em valor_atual_posicoes e lucro sem nunca buscar.
                    _lote_tab5 = lote_precos_vivo()
                    preco_atual = 0.0
                    for corr in corretoras_moeda:
                        preco_atual = get_preco_padrao(corr, moeda, preco_ao_vivo_brl(moeda, _lote_tab5), cmp)
                        if preco_atual and preco_atual > 0:
                            break
                    if not preco_atual or preco_atual <= 0:
                        preco_atual = cmp if cmp and cmp > 0 else 0.0

                    # saldo já inclui staking (injetado como BUY a custo zero no calcular_lucro_cmp)
                    total_qty = saldo

                    valor_atual_posicoes = total_qty * preco_atual
                    lucro_nao_realizado = valor_atual_posicoes - custo_remanescente
                    lucro_total = lucro_realizado + lucro_nao_realizado
                    percentual = (lucro_total / custo_remanescente * 100) if custo_remanescente != 0 else 0

                    detalhes_vendas = []
                    _saldo = 0; _cmp = 0
                    for _, tx in df_moeda_txns.iterrows():
                        qtd = float(tx['Quantidade']); valor = float(tx['Investimento'])
                        if qtd > 0:
                            _cmp = (_saldo * _cmp + valor) / (_saldo + qtd) if (_saldo + qtd) > 0 else 0
                            _saldo += qtd
                        elif qtd < 0:
                            qtd_abs = abs(qtd); valor_abs = abs(valor)
                            custo_vendido = qtd_abs * _cmp
                            lp = valor_abs - custo_vendido
                            detalhes_vendas.append({'Data': tx['Data'].strftime('%d/%m/%Y %H:%M') if pd.notna(tx['Data']) else '', 'Qtd': qtd_abs, 'CMP': _cmp, 'Preço Venda': valor_abs / qtd_abs if qtd_abs else 0, 'Custo Total': custo_vendido, 'Valor Venda': valor_abs, 'Lucro/Prejuízo': lp})
                            _saldo -= qtd_abs

                    total_recebido_vendas = sum(d['Valor Venda'] for d in detalhes_vendas)
                    classificacao = "🟢 LUCRO" if lucro_total > 0 else ("🔴 PREJUÍZO" if lucro_total < 0 else "⚪ NORMAL")
                    analise_dados.append({
                        'Moeda': moeda, 'Valor Investido': custo_remanescente,
                        'Valor Recebido': total_recebido_vendas, 'Valor Atual Posições': valor_atual_posicoes,
                        'Razão': total_recebido_vendas / custo_remanescente if custo_remanescente else 0,
                        'Lucro/Prejuízo': lucro_total, 'Percentual': percentual,
                        'Saldo': total_qty, 'CMP': cmp, 'Preço Atual': preco_atual,
                        'Classificação': classificacao, 'Detalhes': detalhes_vendas
                    })
            
            if analise_dados:
                df_analise = pd.DataFrame(analise_dados)
                
                # Exibir tabela de resumo
                st.dataframe(
                    df_analise[['Moeda', 'Valor Investido', 'Valor Recebido', 'Valor Atual Posições', 'Razão', 'Lucro/Prejuízo', 'Percentual', 'Saldo', 'CMP', 'Preço Atual', 'Classificação']].style.format({
                        'Valor Investido': 'R$ {:.2f}',
                        'Valor Recebido': 'R$ {:.2f}',
                        'Valor Atual Posições': 'R$ {:.2f}',
                        'Razão': '{:.4f}',
                        'Lucro/Prejuízo': 'R$ {:.2f}',
                        'Percentual': '{:.2f}%',
                        'Saldo': '{:.8f}',
                        'CMP': 'R$ {:.2f}',
                        'Preço Atual': 'R$ {:.2f}'
                    }),
                    width='stretch'
                )
                
                # Expandir detalhes de vendas
                st.divider()
                with st.expander("📝 Detalhes de Vendas por Moeda", expanded=False):
                    for idx, row in df_analise.iterrows():
                        moeda = row['Moeda']
                        with st.expander(f"💎 {moeda} - Vendas"):
                            if row['Detalhes']:
                                df_detalhes = pd.DataFrame(row['Detalhes'])
                                st.dataframe(
                                    df_detalhes.style.format({
                                        'Qtd': '{:.8f}',
                                        'CMP': 'R$ {:.2f}',
                                        'Preço Venda': 'R$ {:.2f}',
                                        'Custo Total': 'R$ {:.2f}',
                                        'Valor Venda': 'R$ {:.2f}',
                                        'Lucro/Prejuízo': 'R$ {:.2f}'
                                    }),
                                    width='stretch'
                                )
                            else:
                                st.info("Sem vendas registradas")
                    
                    # Cards de resumo
                    st.divider()
                    st.subheader("📈 Resumo Geral")
                    
                    col1, col2, col3, col4 = st.columns(4)
                    
                    total_investido = df_analise['Valor Investido'].sum()
                    total_vendido_valor = df_analise['Valor Recebido'].sum()
                    total_valor_atual_posicoes = df_analise['Valor Atual Posições'].sum()
                    total_lucro = df_analise['Lucro/Prejuízo'].sum()  # Já inclui posições abertas
                    percentual_geral = (total_lucro / total_investido * 100) if total_investido != 0 else 0
                    
                    with col1:
                        st.metric("💰 Total Investido", f"R$ {total_investido:,.2f}")
                    
                    with col2:
                        st.metric("💵 Total em Vendas", f"R$ {total_vendido_valor:,.2f}")
                    
                    with col3:
                        cor_lucro = "🟢" if total_lucro >= 0 else "🔴"
                        st.metric(f"{cor_lucro} Lucro/Prejuízo Total", f"R$ {total_lucro:,.2f}", f"{percentual_geral:+.2f}%")
                    
                    with col4:
                        st.metric("💎 Valor Atual Posições", f"R$ {total_valor_atual_posicoes:,.2f}")
            else:
                st.info("ℹ️ Nenhuma operação de compra-venda encontrada.")
        
        # ===== ANÁLISE DE PERMUTAS =====
        permutas = transacoes_df[transacoes_df['eh_permuta']].copy()
        
        if not permutas.empty:
            st.divider()
            st.subheader("🔄 Análise de Permutas")
            
            permuta_dados = []
            permutas_analisadas = set()
            
            for idx, row in permutas.iterrows():
                if idx not in permutas_analisadas:
                    data = row['Data']
                    tipo = row['Tipo']
                    
                    # Encontrar a permuta correspondente (entrada e saída)
                    permuta_par = permutas[(permutas['Data'] == data) & (permutas['Tipo'] == tipo)]
                    
                    if len(permuta_par) >= 2:
                        saida = permuta_par.iloc[0]
                        entrada = permuta_par.iloc[1]
                        
                        moeda_saida = saida['Moeda']
                        moeda_entrada = entrada['Moeda']
                        qty_saida = abs(float(saida['Quantidade']))
                        qty_entrada = float(entrada['Quantidade'])
                        valor_saida = abs(float(saida['Investimento']))
                        valor_entrada = float(entrada['Investimento'])
                        
                        # Razão
                        razao = valor_entrada / valor_saida if valor_saida != 0 else 0
                        valor_final = razao * valor_saida
                        lucro_prejuizo = valor_final - valor_saida
                        percentual = (lucro_prejuizo / valor_saida * 100) if valor_saida != 0 else 0
                        
                        if razao > 1:
                            classificacao = "🟢 LUCRO"
                        elif razao < 1:
                            classificacao = "🔴 PREJUÍZO"
                        else:
                            classificacao = "⚪ NORMAL"
                        
                        # Converter data para string formatada (pode ser string ou datetime)
                        if pd.isna(data):
                            data_str = ''
                        elif isinstance(data, str):
                            data_str = data  # Já é string, usar direto
                        else:
                            data_str = data.strftime('%d/%m/%Y %H:%M')  # É datetime
                        
                        permuta_dados.append({
                            'Data': data_str,
                            'De (Moeda)': moeda_saida,
                            'De (Qtd)': qty_saida,
                            'Para (Moeda)': moeda_entrada,
                            'Para (Qtd)': qty_entrada,
                            'Valor Saída': valor_saida,
                            'Valor Entrada': valor_entrada,
                            'Razão': razao,
                            'Lucro/Prejuízo': lucro_prejuizo,
                            'Percentual': percentual,
                            'Classificação': classificacao
                        })
                        
                        permutas_analisadas.add(idx)
                        for idx2, row2 in permuta_par.iterrows():
                            permutas_analisadas.add(idx2)
            
            if permuta_dados:
                df_permutas = pd.DataFrame(permuta_dados)
                
                st.dataframe(
                    df_permutas.style.format({
                        'De (Qtd)': '{:.8f}',
                        'Para (Qtd)': '{:.8f}',
                        'Valor Saída': 'R$ {:.2f}',
                        'Valor Entrada': 'R$ {:.2f}',
                        'Razão': '{:.4f}',
                        'Lucro/Prejuízo': 'R$ {:.2f}',
                        'Percentual': '{:.2f}%'
                    }),
                    width='stretch'
                )

# ===== ABA 6: AUDITORIA DE TRANSFERÊNCIAS =====
with main_tab6:
    st.header("🔍 Auditoria de Transferências")
    
    if st.session_state.transacoes.empty:
        st.info("📋 Nenhuma transação registrada ainda.")
    else:
        transacoes_df = st.session_state.transacoes.copy()
        
        # Converter tipos de dados
        transacoes_df['Data'] = pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
        transacoes_df['Quantidade'] = pd.to_numeric(transacoes_df['Quantidade'], errors='coerce')
        transacoes_df['Investimento'] = pd.to_numeric(transacoes_df['Investimento'], errors='coerce')
        
        # Ordenar por data
        transacoes_df = transacoes_df.sort_values('Data')
        
        st.subheader("📊 Verificação de Saldos por Moeda")
        
        # Calcular saldos esperados
        moedas = transacoes_df['Moeda'].unique()
        auditoria_dados = []
        
        for moeda in moedas:
            txns = transacoes_df[transacoes_df['Moeda'] == moeda].copy()
            
            # Rastrear saldo histórico
            saldo_historico = []
            saldo_atual = 0
            
            for idx, tx in txns.iterrows():
                qtd = tx['Quantidade']
                data = tx['Data'].strftime('%d/%m/%Y %H:%M') if pd.notna(tx['Data']) else ''
                tipo = tx['Tipo']
                
                saldo_atual += qtd
                
                saldo_historico.append({
                    'Data': data,
                    'Tipo': tipo,
                    'Movimentação': qtd,
                    'Saldo': saldo_atual
                })
            
            # Saldo final = último saldo calculado
            saldo_final = saldo_atual
            
            # Saldo total recebido (compras e permutas entrada)
            recebidas = txns[txns['Quantidade'] > 0]['Quantidade'].sum()
            
            # Saldo total enviado (vendas e permutas saída)
            enviadas = abs(txns[txns['Quantidade'] < 0]['Quantidade'].sum())
            
            # Verificação
            saldo_esperado = recebidas - enviadas
            status = "✅ OK" if abs(saldo_final - saldo_esperado) < 0.00000001 else "❌ ERRO"
            
            # Valor total movimentado
            valor_recebido = txns[txns['Quantidade'] > 0]['Investimento'].sum()
            valor_enviado = abs(txns[txns['Quantidade'] < 0]['Investimento'].sum())
            valor_líquido = valor_recebido - valor_enviado
            
            auditoria_dados.append({
                'Moeda': moeda,
                'Recebidas': recebidas,
                'Enviadas': enviadas,
                'Saldo Esperado': saldo_esperado,
                'Saldo Atual': saldo_final,
                'Diferença': abs(saldo_final - saldo_esperado),
                'Status': status,
                'Valor Recebido': valor_recebido,
                'Valor Enviado': valor_enviado,
                'Valor Líquido': valor_líquido,
                'Histórico': saldo_historico
            })
        
        # ===== VERIFICAÇÃO DE VALORES FALTANTES =====
        tipos_com_valor = ['Compra', 'Venda - Saída', 'Venda - Entrada',
                           'Permuta - Saída', 'Permuta - Entrada',
                           'Transferência', 'Entrada Inicial']
        sem_valor = transacoes_df[
            transacoes_df['Tipo'].isin(tipos_com_valor) &
            (transacoes_df['Investimento'].abs() < 0.000001) &
            (transacoes_df['Moeda'].str.upper() != 'BRL') &
            (transacoes_df['Quantidade'].abs() > 0)
        ][['Data', 'Tipo', 'Moeda', 'Quantidade', 'Investimento']].copy()
        sem_valor['Data'] = sem_valor['Data'].dt.strftime('%d/%m/%Y %H:%M')

        if not sem_valor.empty:
            st.error(f"⚠️ {len(sem_valor)} transação(ões) com **Investimento = 0** (valor financeiro faltando):")
            st.dataframe(sem_valor, use_container_width=True)
            st.info("💡 Use o botão **🧮 Recalcular Tudo** na sidebar para preencher automaticamente os valores faltantes.")
        else:
            st.success("✅ Todas as transações possuem valores financeiros preenchidos.")

        st.divider()

        if auditoria_dados:
            df_auditoria = pd.DataFrame(auditoria_dados)
            
            # Tabela de resumo
            st.dataframe(
                df_auditoria[['Moeda', 'Recebidas', 'Enviadas', 'Saldo Esperado', 'Saldo Atual', 'Diferença', 'Status', 'Valor Recebido', 'Valor Enviado', 'Valor Líquido']].style.format({
                    'Recebidas': '{:.8f}',
                    'Enviadas': '{:.8f}',
                    'Saldo Esperado': '{:.8f}',
                    'Saldo Atual': '{:.8f}',
                    'Diferença': '{:.10f}',
                    'Valor Recebido': 'R$ {:.2f}',
                    'Valor Enviado': 'R$ {:.2f}',
                    'Valor Líquido': 'R$ {:.2f}'
                }),
                width='stretch'
            )
            
            # Detalhes do histórico
            st.divider()
            st.subheader("📝 Histórico de Movimentações por Moeda")
            
            st.write("**Saldo atual declarado por moeda:**")
            df_saldos = df_auditoria[['Moeda', 'Saldo Atual', 'Status']].copy()
            st.dataframe(
                df_saldos.style.format({
                    'Saldo Atual': '{:.8f}'
                }),
                width='stretch'
            )
            
            st.write("**Expanda cada moeda para ver o fluxo cronológico e os totais.**")
            
            for idx, row in df_auditoria.iterrows():
                moeda = row['Moeda']
                status_color = "🟢" if row['Status'] == "✅ OK" else "🔴"
                
                with st.expander(f"{status_color} {moeda} - Saldo Atual: {row['Saldo Atual']:.8f}"):
                    col1, col2, col3 = st.columns(3)
                    
                    with col1:
                        st.metric("📥 Total Recebido", f"{row['Recebidas']:.8f}")
                    with col2:
                        st.metric("📤 Total Enviado", f"{row['Enviadas']:.8f}")
                    with col3:
                        st.metric("📊 Saldo Final", f"{row['Saldo Atual']:.8f}")
                    
                    st.write("**Movimentações Cronológicas:**")
                    df_historico = pd.DataFrame(row['Histórico'])
                    st.dataframe(
                        df_historico.style.format({
                            'Movimentação': '{:.8f}',
                            'Saldo': '{:.8f}'
                        }),
                        width='stretch',
                        hide_index=True
                    )
            
            # Resumo geral
            st.divider()
            st.subheader("📈 Resumo de Auditoria")
            
            col1, col2, col3, col4 = st.columns(4)
            
            total_moedas = len(df_auditoria)
            moedas_ok = len(df_auditoria[df_auditoria['Status'] == '✅ OK'])
            moedas_erro = total_moedas - moedas_ok
            total_valor_liquido = df_auditoria['Valor Líquido'].sum()
            
            with col1:
                st.metric("💎 Total de Moedas", total_moedas)
            
            with col2:
                cor_ok = "🟢" if moedas_erro == 0 else "🟡"
                st.metric(f"{cor_ok} Verificadas OK", moedas_ok)
            
            with col3:
                cor_erro = "🔴" if moedas_erro > 0 else "🟢"
                st.metric(f"{cor_erro} Com Erro", moedas_erro)
            
            with col4:
                st.metric("💵 Valor Líquido Total", f"R$ {total_valor_liquido:,.2f}")

# ===== ABA 7: RECEITA FEDERAL =====
with main_tab7:
    st.header("📋 Declaração para Receita Federal 2027 (Exercício 2026)")
    
    # Abas internas
    tab_rf_1, tab_rf_2, tab_rf_3, tab_rf_4, tab_rf_5 = st.tabs([
        "📋 Relatório Consolidado",
        "🏦 Relatórios por Corretora",
        "💰 Análise de Isenção",
        "📊 RELATÓRIO IN1888",
        "🇧🇷 GCAP/Rendimento isento nacional",
    ])
    
    with tab_rf_1:
        st.subheader("Declaração Consolidada - Todas as Corretoras")
        
        st.info("""
        Este relatório consolida todas as corretoras em um único documento para a Receita Federal.
        Cada moeda é listada separadamente por corretora, mantendo a arquitetura de silos por custódia.
        """)
        
        if st.session_state.transacoes.empty:
            st.warning("⚠️ Nenhuma transação registrada. Adicione lançamentos para gerar o relatório.")
        else:
            from utils.receita_federal import gerar_relatorio_receita_federal, exportar_excel, exportar_pdf
            
            # Seletor de ano e taxa
            col1, col2, col3 = st.columns([2, 1, 1])
            with col1:
                anos_tx = sorted(pd.to_datetime(st.session_state.transacoes['Data'], format='%d/%m/%Y %H:%M', errors='coerce').dt.year.dropna().unique().astype(int), reverse=True)
                ano_rf = st.selectbox("📅 Ano-calendário", anos_tx, index=0, key="ano_rf_1",
                    format_func=lambda a: f"{a} (Declaração {a+1})")
            with col2:
                st.write("**Taxa USD/BRL:**")
            with col3:
                usd_brl_final = st.number_input("R$/USD", value=5.0, min_value=0.1, format="%.4f", key="usd_brl_rf")
            
            ano_ant_rf = ano_rf - 1
            st.divider()
            
            # Gerar relatório com os preços atuais personalizados
            try:
                precos_para_relatorio = st.session_state.precos_atuais if 'precos_atuais' in st.session_state else {}
                _stakings_para_rf = st.session_state.get('stakings_df', None)
                _corretoras_cfg = st.session_state.get('corretoras', load_corretoras())
                _progress_bar.progress(0.30, text=f"📋 Gerando RF consolidado {ano_rf}...")
                with st.spinner(f"📋 Gerando RF consolidado {ano_rf}..."):
                    relatorio = get_or_compute_all(
                        st.session_state.transacoes,
                        lambda: gerar_relatorio_receita_federal(st.session_state.transacoes, usd_brl_final, precos_para_relatorio, stakings_df=_stakings_para_rf, ano_referencia=ano_rf, corretoras_info=_corretoras_cfg),
                        [],
                        cache_key=f"rf_consolidado_{ano_rf}_{usd_brl_final}",
                    )
                
                st.subheader("📊 Resumo da Declaração")
                
                col1, col2, col3, col4, col5 = st.columns(5)
                
                with col1:
                    st.metric("📅 Período", f"{relatorio['periodo']} (Decl. {relatorio['declaracao']})") 
                with col2:
                    st.metric("💎 Total de Moedas", relatorio['total_moedas'])
                with col3:
                    st.metric(f"📊 Valor 31/12/{ano_ant_rf}", f"R$ {relatorio['valor_total_inicio']:,.2f}")
                with col4:
                    st.metric(f"📊 Valor 31/12/{ano_rf}", f"R$ {relatorio['valor_total_fim']:,.2f}")
                with col5:
                    cor_rendimento = "🟢" if relatorio['rendimento_total'] >= 0 else "🔴"
                    st.metric(f"{cor_rendimento} Rendimento Total", f"R$ {relatorio['rendimento_total']:,.2f}")
                
                st.divider()
                
                # Tabela detalhada
                st.subheader("💼 Informações por Moeda (Formato Receita Federal)")
                
                df_rf = pd.DataFrame(relatorio['moedas'])
                col_qtd_ini = f'Qtd 31/12/{ano_ant_rf}'
                col_val_ini = f'Valor 31/12/{ano_ant_rf} (R$)'
                col_qtd_fim = f'Qtd 31/12/{ano_rf}'
                col_val_fim = f'Valor 31/12/{ano_rf} (R$)'
                
                # Selecionar colunas importantes para exibição
                df_exibicao = df_rf[[
                    'Ticker', 'Tipo', 'Código', 'Localização', 'Autocustódia',
                    'CMP (R$)', col_qtd_ini, col_val_ini, col_qtd_fim, col_val_fim,
                    'Rendimento (R$)', 'Rendimento (%)'
                ]].copy()
                
                st.dataframe(
                    df_exibicao.style.format({
                        'CMP (R$)': '{:.2f}',
                        col_qtd_ini: '{:.8f}',
                        col_val_ini: 'R$ {:.2f}',
                        col_qtd_fim: '{:.8f}',
                        col_val_fim: 'R$ {:.2f}',
                        'Rendimento (R$)': 'R$ {:.2f}',
                        'Rendimento (%)': '{:.2f}%'
                    }),
                    width='stretch'
                )
                
                st.divider()
                
                # Discriminação detalhada
                st.subheader("📝 Discriminação Detalhada por Moeda")
                
                for idx, moeda_info in enumerate(relatorio['moedas']):
                    with st.expander(f"{moeda_info['Ticker']} - {moeda_info['Tipo']}"):
                        col1, col2, col3, col4 = st.columns(4)
                        
                        with col1:
                            st.write("**Código RF:**", moeda_info['Código'])
                            st.write("**Localização:**", moeda_info['Localização'])
                            st.write("**Autocustódia:**", moeda_info['Autocustódia'])
                        
                        with col2:
                            st.write("**CMP (R$):**", f"R$ {moeda_info['CMP (R$)']:,.2f}")
                            st.write(f"**31/12/{ano_ant_rf}:**")
                            st.write(f"  Quantidade: {moeda_info[col_qtd_ini]:.8f}")
                            st.write(f"  Valor: R$ {moeda_info[col_val_ini]:,.2f}")
                        
                        with col3:
                            st.write(f"**31/12/{ano_rf}:**")
                            st.write(f"  Quantidade: {moeda_info[col_qtd_fim]:.8f}")
                            st.write(f"  Valor: R$ {moeda_info[col_val_fim]:,.2f}")
                        
                        with col4:
                            st.write("**Rendimento:**")
                            st.write(f"  Valor: R$ {moeda_info['Rendimento (R$)']:,.2f}")
                            st.write(f"  %: {moeda_info['Rendimento (%)']:.2f}%")
                        
                        st.write("**Discriminação para RF:**")
                        st.code(moeda_info['Discriminação'], language='text')
                
                st.divider()
                
                # Downloads
                st.subheader("📥 Gerar Arquivos para Download")
                
                col1, col2 = st.columns(2)
                
                with col1:
                    if st.button("📊 Gerar Excel (XLSX)", width='stretch'):
                        try:
                            caminho = exportar_excel(relatorio)
                            with open(caminho, 'rb') as f:
                                st.download_button(
                                    label="✅ Download Excel",
                                    data=f.read(),
                                    file_name=f'Receita_Federal_{ano_rf}.xlsx',
                                    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                                )
                            st.success(f"✅ Arquivo Excel gerado com sucesso!")
                        except Exception as e:
                            st.error(f"❌ Erro ao gerar Excel: {e}")
                
                with col2:
                    if st.button("📄 Gerar PDF", width='stretch'):
                        try:
                            caminho = exportar_pdf(relatorio, f'Receita_Federal_{ano_rf}.pdf')
                            if caminho:
                                with open(caminho, 'rb') as f:
                                    st.download_button(
                                        label="✅ Download PDF",
                                        data=f.read(),
                                        file_name=f'Receita_Federal_{ano_rf}.pdf',
                                        mime='application/pdf'
                                    )
                                st.success(f"✅ Arquivo PDF gerado: {caminho}")
                            else:
                                st.warning("⚠️ PDF não disponível. Instale reportlab: pip install reportlab")
                        except Exception as e:
                            st.error(f"❌ Erro ao gerar PDF: {e}")
            
            except Exception as e:
                st.error(f"❌ Erro ao gerar relatório: {e}")
                st.write(str(e))
    
    with tab_rf_2:
        st.subheader("Relatórios Individuais por Corretora")
        
        st.info("""
        Gere relatórios separados para cada corretora. Cada relatório mantém apenas os dados
        daquela corretora específica, com CMPs calculados independentemente.
        """)
        
        if st.session_state.transacoes.empty:
            st.warning("⚠️ Nenhuma transação registrada.")
        else:
            from utils.receita_federal import gerar_relatorios_por_corretora
            
            # Obter taxa USD/BRL final
            col1, col2, col3 = st.columns([2, 1, 1])
            with col1:
                anos_tx2 = sorted(pd.to_datetime(st.session_state.transacoes['Data'], format='%d/%m/%Y %H:%M', errors='coerce').dt.year.dropna().unique().astype(int), reverse=True)
                ano_rf2 = st.selectbox("📅 Ano-calendário", anos_tx2, index=0, key="ano_rf_2",
                    format_func=lambda a: f"{a} (Declaração {a+1})")
            with col2:
                st.write("**Taxa USD/BRL:**")
            with col3:
                usd_brl_final = st.number_input("R$/USD", value=5.0, min_value=0.1, format="%.4f", key="usd_brl_rf_broker")
            
            ano_ant_rf2 = ano_rf2 - 1
            st.divider()
            
            try:
                precos_para_relatorio = st.session_state.precos_atuais if 'precos_atuais' in st.session_state else {}
                _stakings_para_rf2 = st.session_state.get('stakings_df', None)
                _corretoras_cfg2 = st.session_state.get('corretoras', load_corretoras())
                _progress_bar.progress(0.40, text=f"🏦 Gerando RF por corretora {ano_rf2}...")
                with st.spinner(f"🏦 Gerando RF por corretora {ano_rf2}..."):
                    relatorios_por_corretora = get_or_compute_all(
                        st.session_state.transacoes,
                        lambda: gerar_relatorios_por_corretora(st.session_state.transacoes, usd_brl_final, precos_para_relatorio, stakings_df=_stakings_para_rf2, ano_referencia=ano_rf2, corretoras_info=_corretoras_cfg2),
                        [],
                        cache_key=f"rf_porcorretora_{ano_rf2}_{usd_brl_final}",
                    )
                
                if not relatorios_por_corretora:
                    st.warning("⚠️ Nenhum relatório pôde ser gerado.")
                else:
                    # Abas para cada corretora
                    corretoras_tabs = st.tabs([f"🏦 {corretora}" for corretora in relatorios_por_corretora.keys()])
                    
                    for tab, (corretora, relatorio) in zip(corretoras_tabs, relatorios_por_corretora.items()):
                        with tab:
                            st.subheader(f"Relatório - {corretora}")
                            
                            # Resumo da corretora
                            col1, col2, col3, col4 = st.columns(4)
                            with col1:
                                st.metric("💎 Moedas", relatorio['total_moedas'])
                            with col2:
                                st.metric(f"📊 Valor 31/12/{ano_ant_rf2}", f"R$ {relatorio['valor_total_inicio']:,.2f}")
                            with col3:
                                st.metric(f"📊 Valor 31/12/{ano_rf2}", f"R$ {relatorio['valor_total_fim']:,.2f}")
                            with col4:
                                cor_rendimento = "🟢" if relatorio['rendimento_total'] >= 0 else "🔴"
                                st.metric(f"{cor_rendimento} Rendimento", f"R$ {relatorio['rendimento_total']:,.2f}")
                            
                            st.divider()
                            
                            # Tabela detalhada
                            if relatorio['moedas']:
                                df_broker = pd.DataFrame(relatorio['moedas'])
                                
                                # Selecionar colunas importantes
                                col_qi2 = f'Qtd 31/12/{ano_ant_rf2}'
                                col_vi2 = f'Valor 31/12/{ano_ant_rf2} (R$)'
                                col_qf2 = f'Qtd 31/12/{ano_rf2}'
                                col_vf2 = f'Valor 31/12/{ano_rf2} (R$)'
                                df_exibicao = df_broker[[
                                    'Ticker', 'Tipo', 'Código', 'CMP (R$)', col_qi2,
                                    col_vi2, col_qf2, col_vf2,
                                    'Rendimento (R$)', 'Rendimento (%)'
                                ]].copy()
                                
                                st.dataframe(
                                    df_exibicao.style.format({
                                        'CMP (R$)': '{:.2f}',
                                        col_qi2: '{:.8f}',
                                        col_vi2: 'R$ {:.2f}',
                                        col_qf2: '{:.8f}',
                                        col_vf2: 'R$ {:.2f}',
                                        'Rendimento (R$)': 'R$ {:.2f}',
                                        'Rendimento (%)': '{:.2f}%'
                                    }),
                                    width='stretch'
                                )
                                
                                # Botão para exportar Excel desta corretora
                                if st.button(f"📊 Exportar Excel - {corretora}", key=f"export_excel_{corretora}"):
                                    try:
                                        from utils.receita_federal import exportar_excel
                                        caminho = exportar_excel(relatorio)
                                        with open(caminho, 'rb') as f:
                                            st.download_button(
                                                label=f"✅ Download Excel - {corretora}",
                                                data=f.read(),
                                                file_name=f'Receita_Federal_{corretora}_{ano_rf2}.xlsx',
                                                mime='application/vnd.openxmlformats-officedocument.spreadsheetml',
                                                key=f"download_excel_{corretora}"
                                            )
                                        st.success(f"✅ Excel gerado para {corretora}!")
                                    except Exception as e:
                                        st.error(f"❌ Erro ao exportar Excel para {corretora}: {e}")
                            else:
                                st.info(f"💡 Nenhuma moeda com saldo em {corretora}.")
            
            except Exception as e:
                st.error(f"❌ Erro ao gerar relatórios por corretora: {e}")
                st.write(str(e))
    
    with tab_rf_3:
        st.subheader("💰 Análise de Isenção (Lei nº 11.033/2004)")
        
        st.info("""
        **Limite de Isenção: R$ 35.000/mês**
        
        - Vendas de criptomoedas acima de R$ 35.000 por mês são tributadas em 15%
        - Transferências entre corretoras NÃO são tributadas
        - **Estratégia**: Transferir cripto para OKX, vender lá mantendo abaixo do limite
        
        Exemplo: Se você tem R$ 50.000 em SOL na Binance:
        1. Transferir R$ 30.000 para OKX
        2. Vender R$ 30.000 na OKX (isento de IR)
        3. Vender R$ 20.000 na Binance (isento de IR)
        4. Economia: 0% de IR vs 15% se tudo fosse na Binance
        """)
        
        if st.session_state.transacoes.empty:
            st.warning("⚠️ Nenhuma transação registrada.")
        else:
            from utils.analise_fiscal import gerar_relatorio_fiscal_completo, LIMITE_ISENCAO
            
            try:
                _progress_bar.progress(0.50, text="💰 Analisando isenção fiscal...")
                with st.spinner("💰 Analisando isenção fiscal..."):
                    relatorio_fiscal = get_or_compute_all(
                        st.session_state.transacoes,
                        lambda: gerar_relatorio_fiscal_completo(st.session_state.transacoes),
                        [],
                        cache_key="rf_analise_isencao",
                    )
                vendas_mes = relatorio_fiscal['vendas_por_mes']
                trans_vendas = relatorio_fiscal['transferencias_vs_vendas']
                
                st.divider()
                
                # Resumo executivo
                st.subheader("📊 Resumo Executivo")
                col1, col2, col3, col4 = st.columns(4)
                
                with col1:
                    st.metric("💰 Total Isento", f"R$ {vendas_mes['total_isencoes']:,.2f}")
                
                with col2:
                    st.metric("📌 IR Devido", f"R$ {vendas_mes['total_tributos']:,.2f}")
                
                with col3:
                    st.metric("💸 Economia Potencial", f"R$ {vendas_mes['economia']:,.2f}")
                
                with col4:
                    st.metric("📅 Limite/Mês", f"R$ {LIMITE_ISENCAO:,.2f}")
                
                st.divider()
                
                # Vendas por mês
                if vendas_mes['detalhes']:
                    st.subheader("📅 Vendas por Mês")
                    
                    df_vendas = pd.DataFrame(vendas_mes['detalhes'])
                    st.dataframe(
                        df_vendas.style.format({
                            'Total Vendido': 'R$ {:.2f}',
                            'Isenção (R$)': 'R$ {:.2f}',
                            'Base Tributável': 'R$ {:.2f}',
                            'IR Devido (15%)': 'R$ {:.2f}'
                        }),
                        width='stretch'
                    )
                else:
                    st.info("ℹ️ Nenhuma venda registrada no período.")
                
                st.divider()
                
                # Análise de transferências
                st.subheader("📤 Estratégia de Transferências vs Vendas")
                
                if trans_vendas['analise']:
                    df_trans = pd.DataFrame(trans_vendas['analise'])
                    st.dataframe(
                        df_trans.style.format({
                            'Qtd Transferida': '{:.8f}',
                            'Qtd Vendida': '{:.8f}',
                            'Valor Vendido': 'R$ {:.2f}'
                        }),
                        width='stretch'
                    )
                    
                    st.info(trans_vendas['observacao'])
                else:
                    st.info("ℹ️ Nenhuma transferência ou venda registrada.")
            
            except Exception as e:
                st.error(f"❌ Erro ao gerar análise fiscal: {e}")

    with tab_rf_5:
        st.subheader("GCAP/Rendimento isento nacional")
        st.info(
            "Considera somente vendas recebidas em reais em corretoras marcadas "
            "como Nacional no cadastro oficial. Os valores são somados entre "
            "essas corretoras por mês: meses com vendas iguais ou superiores a "
            "R$ 35.000 ficam no GCAP; meses abaixo desse limite compõem o "
            "rendimento isento anual."
        )
        _gcap_dates = pd.to_datetime(
            st.session_state.transacoes["Data"],
            format="%d/%m/%Y %H:%M",
            errors="coerce",
        )
        _gcap_years = sorted(
            _gcap_dates.dt.year.dropna().astype(int).unique().tolist(),
            reverse=True,
        ) or [datetime.now().year]
        _gcap_year = st.selectbox(
            "📅 Ano-calendário",
            _gcap_years,
            key="ano_rf_gcap_nacional",
            format_func=lambda value: f"{value} (Declaração {value + 1})",
        )
        try:
            from utils.gcap_nacional import (
                exportar_planilhas_gcap_nacional,
                exportar_planilha_rendimento_isento_nacional,
                gerar_relatorio_gcap_nacional,
            )

            _gcap_exchanges = st.session_state.get("corretoras", load_corretoras())
            _gcap_report = gerar_relatorio_gcap_nacional(
                st.session_state.transacoes,
                _gcap_exchanges,
                _gcap_year,
                stakings_df=st.session_state.get("stakings_df"),
            )
            _gcap_national = sorted(
                str(item.get("nome", "")).strip()
                for item in (_gcap_exchanges or [])
                if isinstance(item, dict)
                and item.get("nacionalidade") == "Nacional"
                and str(item.get("nome", "")).strip()
            )
            if _gcap_national:
                st.caption(
                    "Corretoras nacionais consideradas: "
                    + ", ".join(_gcap_national)
                )
            else:
                st.warning(
                    "Nenhuma corretora está marcada como Nacional no cadastro oficial."
                )
            st.subheader("📊 GCAP — apuração mensal")
            if _gcap_report["meses_gcap"].empty:
                st.info("Nenhum mês atingiu R$ 35.000 em vendas nacionais.")
            else:
                st.dataframe(
                    _gcap_report["meses_gcap"].style.format(
                        {"Vendas nacionais (R$)": "R$ {:.2f}"}
                    ),
                    width="stretch",
                    hide_index=True,
                )
                _gcap_workbooks = exportar_planilhas_gcap_nacional(
                    _gcap_report
                )
                for _, _gcap_month in _gcap_report["meses_gcap"].iterrows():
                    _gcap_period = _gcap_month["Período"]
                    st.markdown(
                        f"**{_gcap_month['Mês']} — total mensal: "
                        f"R$ {_gcap_month['Vendas nacionais (R$)']:,.2f}**"
                    )
                    _gcap_month_sales = _gcap_report["operacoes_gcap"][
                        _gcap_report["operacoes_gcap"]["_period"]
                        == _gcap_period
                    ].drop(columns="_period")
                    st.dataframe(
                        _gcap_month_sales, width="stretch", hide_index=True
                    )
                    st.download_button(
                        f"📥 Baixar GCAP {_gcap_month['Mês']} "
                        f"({_gcap_period}) — "
                        f"R$ {_gcap_month['Vendas nacionais (R$)']:,.2f}",
                        _gcap_workbooks[_gcap_period],
                        file_name=f"GCAP_Nacional_{_gcap_period}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"rf_gcap_nacional_download_{_gcap_period}",
                        width="stretch",
                    )

            _gcap_missing_cnpj = (
                _gcap_report["operacoes_gcap"].loc[
                    _gcap_report["operacoes_gcap"]["CNPJ"]
                    .fillna("")
                    .astype(str)
                    .str.strip() == "",
                    "Nome",
                ]
                .dropna()
                .unique()
                .tolist()
            )
            if _gcap_missing_cnpj:
                st.warning(
                    "Informe o CNPJ no cadastro oficial destas corretoras "
                    "para preencher a planilha GCAP: "
                    + ", ".join(sorted(_gcap_missing_cnpj))
                )
            if not _gcap_report["operacoes_gcap"].empty and _gcap_report[
                "operacoes_gcap"
            ]["Custo de corretagem"].isna().any():
                st.warning(
                    "A PTAX converte taxas em USD e stablecoins pareadas ao dólar. "
                    "Taxas em outras criptomoedas, sem valor em reais registrado, "
                    "não têm cotação histórica disponível e ficaram em branco."
                )

            st.subheader("💰 Rendimento isento nacional — total anual")
            st.metric(
                "Total anual de vendas nos meses abaixo do limite",
                f"R$ {_gcap_report['total_isento']:,.2f}",
            )
            st.dataframe(
                _gcap_report["meses_isentos"].style.format(
                    {"Vendas nacionais (R$)": "R$ {:.2f}"}
                ),
                width="stretch",
                hide_index=True,
            )
            st.download_button(
                "📥 Baixar planilha anual Rendimento Isento (XLSX)",
                exportar_planilha_rendimento_isento_nacional(_gcap_report),
                file_name=f"Rendimento_Isento_Nacional_{_gcap_year}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"rf_isento_nacional_download_{_gcap_year}",
                width="stretch",
            )
        except Exception as e:
            st.error(f"❌ Erro ao gerar GCAP/Rendimento isento nacional: {e}")

    with tab_rf_4:
        st.subheader("📊 Transações Relevantes para IN1888 por Mês")
        st.info("Movimentações mensais de compra, venda e permuta em exchanges estrangeiras. Limite: R$ 35.000/mês (IN1888).")

        if st.session_state.transacoes is None or st.session_state.transacoes.empty:
            st.warning("⚠️ Nenhuma transação registrada.")
        else:
            try:
                df_trans = st.session_state.transacoes.copy()
                
                # Converter Data para datetime
                df_trans['Data_DT'] = pd.to_datetime(df_trans['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
                df_trans = df_trans.dropna(subset=['Data_DT'])
                
                # Extrair mês/ano
                df_trans['Mes_Ano'] = df_trans['Data_DT'].dt.strftime('%m/%Y')
                df_trans['Mes_Ano_Display'] = df_trans['Data_DT'].dt.strftime('%B de %Y').str.replace('March', 'Março').str.replace('April', 'Abril').str.replace('May', 'Maio')
                
                # Filtrar apenas transações relevantes para IN1888 (Binance somente)
                tipos_relevantes = ['Compra', 'Venda', 'Permuta']
                df_in1888 = df_trans[
                    df_trans['Tipo'].str.contains('|'.join(tipos_relevantes), case=False, na=False) &
                    (df_trans['Quantidade'] > 0) &  # Apenas lado positivo
                    (df_trans['Corretora'].str.upper() == 'BINANCE')
                ].copy()
                
                if df_in1888.empty:
                    st.info("ℹ️ Nenhuma transação relevante para IN1888.")
                else:
                    from datetime import datetime
                    # Agrupar por mês (mais recente primeiro)
                    meses = sorted(df_in1888['Mes_Ano'].unique(), key=lambda m: datetime.strptime(m, '%m/%Y'), reverse=True)
                    
                    # Adicionar mês atual se não estiver presente
                    mes_atual = datetime.now().strftime('%m/%Y')
                    if mes_atual not in meses:
                        meses.insert(0, mes_atual)
                    
                    # Calcular total por mês (com cache)
                    from utils.analise_fiscal import analisar_movimentacao_in1888, get_ptax_rate, get_limite_in1888
                    _progress_bar.progress(0.60, text="📊 Analisando IN1888...")
                    with st.spinner("📊 Analisando IN1888..."):
                        relatorio_in1888 = get_or_compute_all(
                            st.session_state.transacoes,
                            lambda: analisar_movimentacao_in1888(st.session_state.transacoes),
                            [],
                            depends_on_hash=None,
                        )

                    def get_exchange_ecac_info(corretora):
                        nome = str(corretora or '').strip()
                        chave = nome.lower()
                        if 'binance' in chave:
                            return 'Binance', 'https://www.binance.com', 'Ilhas Cayman'
                        if 'okx' in chave:
                            return 'OKX', 'https://www.okx.com', 'Ilhas Cayman'
                        if 'coinbase' in chave:
                            return 'Coinbase', 'https://www.coinbase.com', 'Estados Unidos'
                        # Consultar dados salvos pelo usuário
                        obj = get_corretora_obj(nome)
                        if obj:
                            pais = obj.get('pais', '') or ''
                            site = obj.get('site', '') or ''
                            nacionalidade = obj.get('nacionalidade', 'Internacional')
                            if nacionalidade == 'Nacional' and not pais:
                                pais = 'Brasil'
                            return nome, site, pais
                        return nome, '', ''

                    def get_usd_brl_rate_from_summary(data_str):
                        for resumo in getattr(st.session_state, 'summaries', []):
                            if resumo.get('timestamp') == data_str and resumo.get('usd_brl_rate'):
                                try:
                                    return float(resumo.get('usd_brl_rate'))
                                except Exception:
                                    continue
                        return None

                    def compute_taxas_valor_brl(group):
                        taxa_quantidade = float(group['Taxa Quantidade'].iloc[0] or 0.0)
                        taxa_moeda = str(group['Taxa Moeda'].iloc[0] or '').upper()
                        if taxa_quantidade <= 0 or taxa_moeda == '':
                            return 0.0
                        if taxa_moeda == 'BRL':
                            return abs(taxa_quantidade)
                        transaction_date = group['Data_DT'].iloc[0]
                        data_str = group['Data'].iloc[0]
                        ptax_rate = get_usd_brl_rate_from_summary(data_str) or get_ptax_rate(transaction_date)
                        return abs(taxa_quantidade) * ptax_rate

                    def build_ecac_permuta_export(df_all, mes_ano=None):
                        """
                        Build ECAC export with Permuta, Compra, and Venda operations.
                        """
                        export_rows = []
                        
                        # Process Permutas
                        df_perm = df_all[df_all['Tipo'].str.contains('Permuta', case=False, na=False)].copy()
                        if not df_perm.empty:
                            df_perm['Data_DT'] = pd.to_datetime(df_perm['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
                            df_perm['Mes_Ano'] = df_perm['Data_DT'].dt.strftime('%Y-%m')
                            
                            # Filter by month if specified
                            if mes_ano:
                                df_perm = df_perm[df_perm['Mes_Ano'] == mes_ano]
                            
                            if not df_perm.empty:
                                grouped = df_perm.groupby(['Data', 'Corretora'])
                                for (_, corretora), group in grouped:
                                    entrada = group[group['Tipo'].str.contains('Entrada', case=False, na=False)]
                                    saida = group[group['Tipo'].str.contains('Saída', case=False, na=False)]
                                    if entrada.empty or saida.empty:
                                        continue
                                    entrada_row = entrada.iloc[0]
                                    saida_row = saida.iloc[0]
                                    operacao_taxas = compute_taxas_valor_brl(group)
                                    exchange_name, exchange_url, exchange_country = get_exchange_ecac_info(corretora)
                                    
                                    # Calcular custo médio ponderado da moeda entregue (incluindo permutas)
                                    moeda_entregue = saida_row['Moeda']
                                    quantidade_entregue = abs(float(saida_row['Quantidade'] or 0.0))
                                    data_transacao = entrada_row['Data']
                                    custo_medio = get_average_cost_basis_with_permutas(moeda_entregue, quantidade_entregue, data_transacao) or 0.0
                                    custo_unitario = custo_medio / quantidade_entregue if quantidade_entregue > 0 else 0.0

                                    export_rows.append({
                                        'TipoOperacao': 'Permuta',
                                        'OperacaoData': entrada_row['Data'],
                                        'OperacaoTaxasValor': round(operacao_taxas, 2),
                                        'CriptoativoRecebidoSimbolo': entrada_row['Moeda'],
                                        'CriptoativoRecebidoQuantidade': abs(float(entrada_row['Quantidade'] or 0.0)),
                                        'CriptoativoEntregueSimbolo': saida_row['Moeda'],
                                        'CriptoativoEntregueQuantidade': abs(float(saida_row['Quantidade'] or 0.0)),
                                        'ExchangeExteriorNome': exchange_name,
                                        'ExchangeExteriorURL': exchange_url,
                                        'ExchangeExteriorPais': exchange_country
                                    })
                        
                        # Process Compra (buying crypto with BRL)
                        df_compra = df_all[df_all['Tipo'].str.contains('Compra', case=False, na=False)].copy()
                        if not df_compra.empty:
                            df_compra['Data_DT'] = pd.to_datetime(df_compra['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
                            df_compra['Mes_Ano'] = df_compra['Data_DT'].dt.strftime('%Y-%m')
                            
                            # Filter by month if specified
                            if mes_ano:
                                df_compra = df_compra[df_compra['Mes_Ano'] == mes_ano]
                            
                            if not df_compra.empty:
                                for idx, row in df_compra.iterrows():
                                    if str(row.get('Moeda', '') or '').upper() == 'BRL':
                                        continue  # skip depósito
                                    exchange_name, exchange_url, exchange_country = get_exchange_ecac_info(row.get('Corretora', 'Binance'))
                                    # For Compra: receiving crypto, spending BRL
                                    taxa_valor = row.get('Taxa Quantidade', 0.0) * row.get('Investimento', 0.0) if row.get('Taxa Moeda') == row.get('Moeda') else 0.0
                                    
                                    # Calcular custo médio ponderado da cripto recebida
                                    moeda_recebida = row['Moeda']
                                    quantidade_recebida = abs(float(row['Quantidade'] or 0.0))
                                    custo_total = abs(float(row['Investimento'] or 0.0))
                                    custo_unitario = custo_total / quantidade_recebida if quantidade_recebida > 0 else 0.0
                                    
                                    export_rows.append({
                                        'TipoOperacao': 'Compra',
                                        'OperacaoData': row['Data'],
                                        'OperacaoTaxasValor': round(abs(taxa_valor), 2),
                                        'CriptoativoRecebidoSimbolo': row['Moeda'],
                                        'CriptoativoRecebidoQuantidade': abs(float(row['Quantidade'] or 0.0)),
                                        'CriptoativoEntregueSimbolo': 'BRL',
                                        'CriptoativoEntregueQuantidade': abs(float(row['Investimento'] or 0.0)),
                                        'ExchangeExteriorNome': exchange_name,
                                        'ExchangeExteriorURL': exchange_url,
                                        'ExchangeExteriorPais': exchange_country
                                    })
                        
                        # Process Venda (selling crypto for BRL)
                        df_venda = df_all[df_all['Tipo'].str.contains('Venda', case=False, na=False)].copy()
                        if not df_venda.empty:
                            df_venda['Data_DT'] = pd.to_datetime(df_venda['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
                            df_venda['Mes_Ano'] = df_venda['Data_DT'].dt.strftime('%Y-%m')
                            
                            # Filter by month if specified
                            if mes_ano:
                                df_venda = df_venda[df_venda['Mes_Ano'] == mes_ano]
                            
                            if not df_venda.empty:
                                for idx, row in df_venda.iterrows():
                                    if str(row.get('Moeda', '') or '').upper() == 'BRL':
                                        continue  # skip depósito
                                    exchange_name, exchange_url, exchange_country = get_exchange_ecac_info(row.get('Corretora', 'Binance'))
                                    # For Venda: selling crypto, receiving BRL
                                    taxa_valor = abs(row.get('Taxa Quantidade', 0.0)) * abs(row.get('Investimento', 0.0)) if row.get('Taxa Moeda') == row.get('Moeda') else 0.0
                                    
                                    # Calcular custo médio ponderado da moeda vendida
                                    moeda_vendida = row['Moeda']
                                    quantidade_vendida = abs(float(row['Quantidade'] or 0.0))
                                    custo_medio = get_average_cost_basis(moeda_vendida, quantidade_vendida) or 0.0
                                    custo_unitario = custo_medio / quantidade_vendida if quantidade_vendida > 0 else 0.0
                                    
                                    export_rows.append({
                                        'TipoOperacao': 'Venda',
                                        'OperacaoData': row['Data'],
                                        'OperacaoTaxasValor': round(taxa_valor, 2),
                                        'CriptoativoRecebidoSimbolo': 'BRL',
                                        'CriptoativoRecebidoQuantidade': abs(float(row['Investimento'] or 0.0)),
                                        'CriptoativoEntregueSimbolo': row['Moeda'],
                                        'CriptoativoEntregueQuantidade': abs(float(row['Quantidade'] or 0.0)),
                                        'ExchangeExteriorNome': exchange_name,
                                        'ExchangeExteriorURL': exchange_url,
                                        'ExchangeExteriorPais': exchange_country
                                    })
                        
                        return export_rows

                    # Obter meses únicos com operações IN1888 (Permuta, Compra, Venda)
                    tipos_ecac = ['Permuta', 'Compra', 'Venda']
                    df_ecac_all = st.session_state.transacoes[
                        st.session_state.transacoes['Tipo'].str.contains('|'.join(tipos_ecac), case=False, na=False)
                    ].copy()
                    
                    if not df_ecac_all.empty:
                        df_ecac_all['Data_DT'] = pd.to_datetime(df_ecac_all['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
                        df_ecac_all['Mes_Ano'] = df_ecac_all['Data_DT'].dt.strftime('%Y-%m')
                        meses_ecac = sorted(df_ecac_all['Mes_Ano'].unique(), reverse=True)
                        
                        mes_atual_ecac = datetime.now().strftime('%Y-%m')
                        if mes_atual_ecac not in meses_ecac:
                            meses_ecac.insert(0, mes_atual_ecac)
                        
                        if meses_ecac:
                            ecac_columns = [
                                'TipoOperacao',
                                'OperacaoData',
                                'OperacaoTaxasValor',
                                'CriptoativoRecebidoSimbolo',
                                'CriptoativoRecebidoQuantidade',
                                'CriptoativoEntregueSimbolo',
                                'CriptoativoEntregueQuantidade',
                                'ExchangeExteriorNome',
                                'ExchangeExteriorURL',
                                'ExchangeExteriorPais'
                            ]
                            
                            st.subheader('📄 Exportação IN1888 / ECAC (por mês)')
                            
                            st.write('**Meses com operações IN1888/ECAC:**')
                            cols = st.columns(min(len(meses_ecac), 4))
                            for i, mes in enumerate(meses_ecac):
                                with cols[i % 4]:
                                    from datetime import datetime
                                    mes_dt = datetime.strptime(mes, '%Y-%m')
                                    mes_display = mes_dt.strftime('%B %Y').capitalize()
                                    
                                    df_mes_ecac = df_ecac_all[df_ecac_all['Mes_Ano'] == mes]
                                    num_ops_permuta = len(df_mes_ecac[df_mes_ecac['Tipo'].str.contains('Permuta', case=False, na=False)].groupby(['Data', 'Corretora']))
                                    num_ops_compra = len(df_mes_ecac[df_mes_ecac['Tipo'].str.contains('Compra', case=False, na=False)])
                                    num_ops_venda = len(df_mes_ecac[df_mes_ecac['Tipo'].str.contains('Venda', case=False, na=False)])
                                    num_ops = num_ops_permuta + num_ops_compra + num_ops_venda
                                    
                                    df_mes_in1888 = df_in1888[df_in1888['Mes_Ano'] == mes.replace('-', '/')].copy()
                                    valor_mes_total = 0.0
                                    if not df_mes_in1888.empty:
                                        investimentos_validos = df_mes_in1888['Investimento'].fillna(0).abs()
                                        valor_mes_total = investimentos_validos.sum()
                                    
                                    st.markdown(f'**{mes_display}**')
                                    st.write(f'{num_ops} operação(ões)')
                                    
                                    if mes == mes_atual_ecac:
                                        limite_in1888 = get_limite_in1888(mes)
                                        disponivel = limite_in1888 - valor_mes_total
                                        if disponivel > 0:
                                            st.write(f'💰 Disponível: R$ {disponivel:,.2f}')
                                        else:
                                            st.write(f'⚠️ Limite excedido')
                                    
                                    ecac_mes_rows = get_or_compute(
                                        mes, st.session_state.transacoes,
                                        lambda: build_ecac_permuta_export(st.session_state.transacoes, mes),
                                        cache_key="ecac_rows",
                                    )
                                    if ecac_mes_rows:
                                        ecac_mes_df = pd.DataFrame(ecac_mes_rows, columns=ecac_columns)
                                        ecac_mes_df = _fmt_brl_csv(ecac_mes_df, ['OperacaoTaxasValor', 'CriptoativoRecebidoQuantidade', 'CriptoativoEntregueQuantidade'])
                                        st.download_button(
                                            f'📥 Baixar {mes}',
                                            '\ufeff' + ecac_mes_df.to_csv(index=False),
                                            f'in1888_ecac_{mes}_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv',
                                            'text/csv;charset=utf-8'
                                        )
                                    else:
                                        st.write('Nenhuma operação válida')
                            st.divider()
                        else:
                            st.info('ℹ️ Não há operações IN1888/ECAC para exportar.')
                    else:
                        st.info('ℹ️ Não há operações IN1888/ECAC para exportar.')
                    
                    # Preparar dados para tabela - acumular dados de todos os meses
                    tabela_dados_completa = []
                    
                    for mes in meses:
                        df_mes = df_in1888[df_in1888['Mes_Ano'] == mes].copy()
                        mes_display = df_mes['Mes_Ano_Display'].iloc[0] if not df_mes.empty else mes
                        
                        # Preparar dados para tabela
                        tabela_dados = []
                        for idx, row in df_mes.iterrows():
                            tipo = row.get('Tipo', '')
                            data = row.get('Data', '')
                            moeda = row.get('Moeda', '')
                            quantidade = row.get('Quantidade', 0.0)
                            investimento = row.get('Investimento', 0.0)
                            taxa_moeda = row.get('Taxa Moeda', '')
                            taxa_qtd = row.get('Taxa Quantidade', 0.0)
                            corretora = row.get('Corretora', 'Binance')
                            
                            # Carteira entrada/saída
                            carteira_entrada = "-"
                            carteira_saida = "-"
                            entrada_str = "-"
                            saida_str = "-"
                            
                            if 'Entrada' in str(tipo) or quantidade > 0:
                                carteira_entrada = corretora
                                entrada_str = f"{abs(quantidade):.8f} {moeda}"
                            
                            if 'Saída' in str(tipo) or quantidade < 0:
                                carteira_saida = corretora
                                saida_str = f"{abs(quantidade):.8f} {moeda}"
                            
                            # Taxa
                            taxa_str = "-"
                            if taxa_qtd > 0:
                                taxa_str = f"{taxa_qtd:.8f} {taxa_moeda}"
                            
                            # Valor em R$
                            valor_brl = "-"
                            if not pd.isna(investimento) and investimento != 0:
                                valor_brl = f"{abs(investimento):,.2f}".replace('.', 'X').replace(',', '.').replace('X', ',')
                            
                            tabela_dados.append({
                                'Tipo': tipo,
                                'Data': data,
                                'Carteira Entrada': carteira_entrada,
                                'Carteira Saída': carteira_saida,
                                'Entrada': entrada_str,
                                'Saída': saida_str,
                                'Taxa': taxa_str,
                                'Valor (R$)': valor_brl
                            })
                            # Also add to complete table
                            tabela_dados_completa.append({
                                'Tipo': tipo,
                                'Data': data,
                                'Carteira Entrada': carteira_entrada,
                                'Carteira Saída': carteira_saida,
                                'Entrada': entrada_str,
                                'Saída': saida_str,
                                'Taxa': taxa_str,
                                'Valor (R$)': valor_brl
                            })
                        
                        # Calcular total mensal somando os valores da tabela
                        def parse_brl(value):
                            if pd.isna(value) or value == '-' or value == '':
                                return 0.0
                            value_str = str(value).replace('R$', '').strip()
                            if value_str == '-' or value_str == '':
                                return 0.0
                            try:
                                return float(value_str.replace('.', '').replace(',', '.'))
                            except ValueError:
                                return 0.0
                        
                        valor_mes_in1888 = 0.0
                        if tabela_dados:
                            df_tabela_mes = pd.DataFrame(tabela_dados)
                            df_tabela_mes['Valor_Num'] = df_tabela_mes['Valor (R$)'].apply(parse_brl)
                            valor_mes_in1888 = df_tabela_mes['Valor_Num'].sum()
                        
                        st.subheader(f"📅 {mes_display}")
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            st.metric("Movimentação Total (R$)", f"R$ {valor_mes_in1888:,.2f}")
                        
                        with col2:
                            limite_in1888 = get_limite_in1888(mes)
                            if valor_mes_in1888 > limite_in1888:
                                st.error(f"⚠️ **Acima de R$ {limite_in1888:,.0f}** - Necessário enviar IN1888!")
                            else:
                                disponivel = limite_in1888 - valor_mes_in1888
                                if mes == mes_atual:
                                    st.success(f"✅ Disponível: R$ {disponivel:,.2f} para movimentação")
                                else:
                                    st.success(f"✅ Abaixo de R$ {limite_in1888:,.0f} - Tudo certo!")
                        
                        if tabela_dados:
                            df_tabela = pd.DataFrame(tabela_dados)
                            st.dataframe(df_tabela, width='stretch', hide_index=True)
                            
                            csv = '\ufeff' + df_tabela.to_csv(index=False)
                            st.download_button(
                                f"📥 Baixar {mes}",
                                csv,
                                f"in1888_{mes.replace('/', '_')}.csv",
                                "text/csv;charset=utf-8",
                                key=f"download_in1888_{mes}"
                            )
                        
                        st.divider()
                    
                    if tabela_dados_completa:
                        df_export = pd.DataFrame(tabela_dados_completa)
                        csv_full = '\ufeff' + df_export.to_csv(index=False)
                        st.download_button(
                            "📥 Baixar Tudo",
                            csv_full,
                            f"in1888_completo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                            "text/csv;charset=utf-8"
                        )
                    
            except Exception as e:
                st.error(f"❌ Erro ao gerar relatório: {e}")


# ===== ABA 8: STAKING =====
def _staking_key(data, moeda, quantidade):
    timestamp = pd.to_datetime(data, errors="coerce")
    try:
        amount = float(quantidade)
    except (TypeError, ValueError):
        return None
    if pd.isna(timestamp) or not str(moeda).strip():
        return None
    return timestamp.isoformat(), str(moeda).strip().upper(), round(amount, 12)


def _staking_keys(df):
    return {
        key
        for data, moeda, quantidade in zip(
            df.get("data", []),
            df.get("moeda", []),
            df.get("quantidade", []),
        )
        if (key := _staking_key(data, moeda, quantidade)) is not None
    }


@st.fragment
def render_staking_tab():
    staking_title, download_action = st.columns([3, 2], vertical_alignment="center")
    with staking_title:
        st.header("🪙 Staking e Rendimentos")
    with download_action:
        st.link_button(
            "📥 Baixar extrato na Binance",
            "https://www.binance.com/pt-BR/my/download-center?type=asset-account-statement",
            help="Abre o Centro de Download da Binance para extratos da conta.",
            type="primary",
            use_container_width=True,
        )
    st.markdown("Controle de stakings diários e cálculo de impostos (IN1888 e DIRPF)")
    
    # Inicializar session state para stakings
    if 'stakings_df' not in st.session_state:
        st.session_state.stakings_df = pd.DataFrame(columns=[
            'data', 'moeda', 'quantidade', 'preco_usd', 'valor_brl', 'corretora'
        ])
    if 'corretora' not in st.session_state.stakings_df.columns:
        st.session_state.stakings_df['corretora'] = 'Binance'
    
    # Sub-abas: Lançamento, IN1888, DIRPF
    staking_tab1, staking_tab2, staking_tab3 = st.tabs(["📥 Registrar Staking", "📊 IN1888 (Mensal)", "📋 DIRPF (Anual)"])
    
    with staking_tab1:
        st.subheader("Registrar Staking e Rendimentos")
        st.markdown("Escolha entre registrar manualmente ou importar arquivo do Binance")
        
        # Sub-abas: Manual vs Upload
        registro_tab_manual, registro_tab_upload = st.tabs(["📝 Registrar Manualmente", "📥 Importar do Binance"])
        
        # ===== ABA: REGISTRO MANUAL =====
        with registro_tab_manual:
            st.markdown("Digite manualmente os dados do staking/airdrop recebido. O sistema calcula automaticamente o valor em reais.")
            
            col1, col2, col3, col4 = st.columns(4)
        
        with col1:
            data_staking = st.date_input("Data do Recebimento", value=datetime.now().date(), key="staking_data")
        
        with col2:
            moeda_staking = st.selectbox("Moeda", list(CRIPTOATIVOS.keys()), key="staking_moeda")
        
        with col3:
            qtd_staking = st.number_input("Quantidade Recebida", value=0.0, min_value=0.0, format="%.8f", key="staking_qtd")

        with col4:
            corretora_staking = st.selectbox("Corretora", get_corretoras(), key="staking_corretora")
        
        # Calcular valor automaticamente quando quantidade > 0
        valor_total_brl = 0.0
        preco_usd_encontrado = 0.0
        ptax_encontrada = 0.0
        
        if qtd_staking > 0 and moeda_staking:
            try:
                # Buscar preço USD da cripto na data
                data_hora = datetime.combine(data_staking, datetime.min.time())
                preco_usd_encontrado = get_crypto_usd_price(moeda_staking, data_hora)
                
                # Buscar PTAX da data
                ptax_encontrada = obter_ptax_com_cache(pd.Timestamp(data_staking))
                
                if preco_usd_encontrado and ptax_encontrada:
                    # Calcular valor total em BRL
                    valor_total_brl = qtd_staking * preco_usd_encontrado * ptax_encontrada
                    
                    st.success(f"✅ Cálculo automático realizado:")
                    col_a, col_b, col_c = st.columns(3)
                    with col_a:
                        st.metric("Preço USD encontrado", f"${preco_usd_encontrado:.4f}")
                    with col_b:
                        st.metric("PTAX do dia", f"R$ {ptax_encontrada:.4f}")
                    with col_c:
                        st.metric("Valor Total em BRL", f"R$ {valor_total_brl:,.2f}")
                else:
                    if not preco_usd_encontrado:
                        st.warning(f"⚠️ Preço USD não encontrado para {moeda_staking} em {data_staking.strftime('%d/%m/%Y')}")
                    if not ptax_encontrada:
                        st.error(f"❌ PTAX não disponível para {data_staking.strftime('%d/%m/%Y')} - Verifique a data ou conexão com internet")
                        
            except Exception as e:
                st.error(f"❌ Erro no cálculo automático: {e}")

        if st.button("✅ Registrar Staking Manual", key="registrar_staking_button"):
            if qtd_staking > 0 and moeda_staking and valor_total_brl > 0:
                staking_data = pd.Timestamp(data_staking)
                staking_key = _staking_key(staking_data, moeda_staking, qtd_staking)
                if staking_key in _staking_keys(st.session_state.stakings_df):
                    st.warning(
                        "Esse staking já está registrado com a mesma data, moeda e quantidade."
                    )
                else:
                    novo_staking = pd.DataFrame({
                        'data': [staking_data],
                        'moeda': [moeda_staking.upper()],
                        'quantidade': [qtd_staking],
                        'preco_usd': [preco_usd_encontrado],
                        'valor_brl': [valor_total_brl],
                        'corretora': [corretora_staking]
                    })
                    st.session_state.stakings_df = pd.concat([st.session_state.stakings_df, novo_staking], ignore_index=True)
                    _sk_dir = os.path.dirname(os.path.abspath(__file__))
                    st.session_state.stakings_df.to_csv(os.path.join(_sk_dir, 'stakings.csv'), index=False)
                    st.success(f"✅ Staking registrado: {qtd_staking:.8f} {moeda_staking} = R$ {valor_total_brl:,.2f}")
                    st.balloons()
            else:
                st.error("❌ Preencha quantidade e aguarde cálculo automático")

        with registro_tab_upload:
            st.markdown("📤 Faça upload de um arquivo Excel do histórico do Binance")
            st.markdown("Suporta: **Earn - Airdrop Distribution** e **Simple Earn – Soft Staking History**")
            
            # Upload de arquivo
            uploaded_file = st.file_uploader(
                "Selecione arquivo Excel (.xlsx) do Binance",
                type=["xlsx"],
                key="staking_binance_file"
            )
            
            if uploaded_file is not None and st.button("🚀 Processar e Adicionar", key="processar_adicionar_button", type="primary"):
                try:
                    # Salvar arquivo temporariamente
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx") as tmp_file:
                        tmp_file.write(uploaded_file.getbuffer())
                        temp_path = tmp_file.name
                    
                    # Detectar tipo de arquivo: Soft Staking ou Airdrop
                    _df_det = pd.read_excel(temp_path, header=None)
                    _is_soft_staking = any(
                        'Simple Earn' in str(v) or 'Soft Staking' in str(v)
                        for row in _df_det.values for v in row
                    )
                    
                    if _is_soft_staking:
                        df_airdrops, msg_processamento = processar_arquivo_binance_soft_staking(temp_path)
                    else:
                        df_airdrops, msg_processamento = processar_arquivo_binance_airdrop(temp_path)
                    
                    # Remover arquivo temporário
                    os.remove(temp_path)
                    
                    if df_airdrops is not None:
                        st.success(msg_processamento)
                        st.info(f"📋 {len(df_airdrops)} transações de airdrop encontradas")
                        
                        # Processar cada airdrop com cálculos individuais
                        progress_container = st.empty()
                        status_container = st.empty()
                        
                        with progress_container:
                            st.subheader("⚙️ Processando Cálculos...")
                            progress_bar = st.progress(0)
                            status_text = st.empty()
                        
                        def update_progress(value):
                            progress_bar.progress(value)
                        
                        def update_status(text):
                            status_text.text(text)
                        
                        df_processado, mensagens = processar_airdrops_com_calculos(
                            df_airdrops, 
                            get_crypto_usd_price,
                            progress_callback=update_progress,
                            status_callback=update_status
                        )
                        
                        # Limpar barra de progresso e status quando terminar
                        progress_container.empty()
                        status_container.empty()
                        
                        # Mostrar mensagens de processamento
                        with st.expander("📊 Detalhes do Processamento (expandir para ver)"):
                            for msg in mensagens:
                                st.write(msg)
                        
                        # Preview dos dados processados
                        st.subheader("📋 Preview dos Dados Processados")
                        
                        if not df_processado.empty:
                            # Formatar para exibição
                            df_display = df_processado.copy()
                            df_display['data'] = pd.to_datetime(df_display['data']).dt.strftime('%d/%m/%Y')
                            df_display['quantidade'] = df_display['quantidade'].apply(lambda x: f"{x:.8f}".rstrip('0').rstrip('.'))
                            df_display['preco_usd'] = df_display['preco_usd'].apply(lambda x: f"${x:.4f}")
                            df_display['valor_brl'] = df_display['valor_brl'].apply(lambda x: f"R$ {x:,.2f}")
                            
                            st.dataframe(df_display, width='stretch', hide_index=True)
                            
                            # Estatísticas
                            st.divider()
                            col1, col2, col3 = st.columns(3)
                            
                            with col1:
                                st.metric("Total de Transações", len(df_processado))
                            
                            with col2:
                                total_valor = df_processado['valor_brl'].sum()
                                st.metric("Valor Total (R$)", f"R$ {total_valor:,.2f}")
                            
                            with col3:
                                moedas_count = df_processado['moeda'].nunique()
                                st.metric("Moedas Diferentes", moedas_count)
                            
                            # Estatísticas por moeda
                            st.write("**Resumo por Moeda:**")
                            stats_moeda = df_processado.groupby('moeda').agg({
                                'quantidade': ['sum', 'count'],
                                'valor_brl': 'sum'
                            }).round(8)
                            stats_moeda.columns = ['Quantidade Total', 'Transações', 'Valor Total (R$)']
                            st.dataframe(stats_moeda, width='stretch')
                            
                            # Adicionar automaticamente à tabela de stakings
                            st.divider()
                            st.markdown("### ✅ Adicionando à Tabela de Stakings...")
                            
                            # Construir novo dataframe com os dados processados
                            novos_stakings = pd.DataFrame({
                                'data': [pd.Timestamp(row['data']) for _, row in df_processado.iterrows()],
                                'moeda': [row['moeda'].upper() for _, row in df_processado.iterrows()],
                                'quantidade': [row['quantidade'] for _, row in df_processado.iterrows()],
                                'preco_usd': [row['preco_usd'] for _, row in df_processado.iterrows()],
                                'valor_brl': [row['valor_brl'] for _, row in df_processado.iterrows()],
                                'corretora': ['Binance'] * len(df_processado),
                            })
                            
                            chaves_existentes = _staking_keys(st.session_state.stakings_df)
                            indices_novos = []
                            for indice, row in novos_stakings.iterrows():
                                chave = _staking_key(
                                    row['data'], row['moeda'], row['quantidade']
                                )
                                if chave is None or chave in chaves_existentes:
                                    continue
                                indices_novos.append(indice)
                                chaves_existentes.add(chave)
                            novos_stakings = novos_stakings.loc[indices_novos].copy()
                            
                            if novos_stakings.empty:
                                st.info("ℹ️ Nenhum registro novo — todos já existem na tabela.")
                            else:
                                qtd_novos = len(novos_stakings)
                                st.session_state.stakings_df = pd.concat(
                                    [st.session_state.stakings_df, novos_stakings], ignore_index=True
                                )
                                # Ordenar por data e salvar no CSV
                                st.session_state.stakings_df = st.session_state.stakings_df.sort_values('data').reset_index(drop=True)
                                _sk_dir = os.path.dirname(os.path.abspath(__file__))
                                st.session_state.stakings_df.to_csv(os.path.join(_sk_dir, 'stakings.csv'), index=False)
                                st.success(f"✅ {qtd_novos} novos registros adicionados à tabela de stakings!")
                                st.balloons()
                            
                        else:
                            st.error("❌ Nenhum dado válido encontrado para processar")
                    else:
                        st.error(msg_processamento)
                
                except Exception as e:
                    st.error(f"❌ Erro ao processar arquivo: {str(e)}")
                    import traceback
                    st.write(traceback.format_exc())
        
        st.divider()
        st.subheader("📋 Stakings Registrados")

        if not st.session_state.stakings_df.empty:
            st.session_state.stakings_df['data'] = pd.to_datetime(st.session_state.stakings_df['data'], errors='coerce')
            # Estatísticas rápidas
            total_stakings = len(st.session_state.stakings_df)
            total_valor_brl = st.session_state.stakings_df['valor_brl'].sum()
            moedas_unicas = st.session_state.stakings_df['moeda'].nunique()

            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric("Total de Stakings", f"{total_stakings}")
            with col2:
                st.metric("Valor Total (R$)", f"R$ {total_valor_brl:,.2f}")
            with col3:
                st.metric("Moedas Diferentes", f"{moedas_unicas}")

            # Filtros
            col_filtros1, col_filtros2 = st.columns([1, 1])

            with col_filtros1:
                # Filtro de moeda
                todas_moedas = ["Todas"] + sorted(st.session_state.stakings_df['moeda'].unique().tolist())
                filtro_moeda = st.selectbox(
                    "Filtrar por Moeda:",
                    options=todas_moedas,
                    key="filtro_moeda_staking"
                )

            with col_filtros2:
                # Filtro de data
                todas_datas = sorted(st.session_state.stakings_df['data'].dt.date.unique().tolist())
                filtro_data = st.selectbox(
                    "Filtrar por Data:",
                    options=["Todas"] + [d.strftime('%d/%m/%Y') for d in todas_datas],
                    key="filtro_data_staking"
                )

            # Aplicar filtros
            df_filtrado = st.session_state.stakings_df.copy()

            if filtro_moeda != "Todas":
                df_filtrado = df_filtrado[df_filtrado['moeda'] == filtro_moeda]

            if filtro_data != "Todas":
                data_selecionada = pd.to_datetime(filtro_data, format='%d/%m/%Y').date()
                df_filtrado = df_filtrado[df_filtrado['data'].dt.date == data_selecionada]

            # Dropdown expansível com os stakings filtrados
            with st.expander(f"📋 Ver Stakings ({len(df_filtrado)} registros)", expanded=False):
                if not df_filtrado.empty:
                    # Criar tabela com botões de delete
                    for idx in df_filtrado.index:
                        row = df_filtrado.loc[idx]
                        col1, col2, col3, col4, col5, col6 = st.columns([2, 1, 2, 2, 2, 1])

                        with col1:
                            st.write(f"📅 {pd.to_datetime(row['data']).strftime('%d/%m/%Y')}")
                        with col2:
                            st.write(f"🪙 {row['moeda']}")
                        with col3:
                            st.write(f"📊 {row['quantidade']:.8f}")
                        with col4:
                            st.write(f"💵 $ {row['preco_usd']:.4f}")
                        with col5:
                            st.write(f"💰 R$ {row['valor_brl']:,.2f}")
                        with col6:
                            if st.button("🗑️", key=f"delete_staking_{idx}", help="Apagar este staking"):
                                st.session_state.stakings_df = st.session_state.stakings_df.drop(idx).reset_index(drop=True)
                                _sk_dir = os.path.dirname(os.path.abspath(__file__))
                                st.session_state.stakings_df.to_csv(os.path.join(_sk_dir, 'stakings.csv'), index=False)
                                st.success("✅ Staking removido!")
                else:
                    st.info("Nenhum staking encontrado com os filtros aplicados")

            st.divider()
            if st.button("🗑️ Limpar Todos os Stakings", key="limpar_stakings"):
                st.session_state.stakings_df = pd.DataFrame(columns=[
                    'data', 'moeda', 'quantidade', 'preco_usd', 'valor_brl', 'corretora'
                ])
                _sk_dir = os.path.dirname(os.path.abspath(__file__))
                st.session_state.stakings_df.to_csv(os.path.join(_sk_dir, 'stakings.csv'), index=False)
                st.success("✅ Todos os stakings removidos!")
        else:
            st.info("Nenhum staking registrado ainda")
    
    with staking_tab2:
        st.subheader("📊 Relatório IN1888 (Mensal)")
        st.markdown("Dados mensais para preenchimento da declaração IN1888 no e-CAC")

        if not st.session_state.stakings_df.empty:
            try:
                from utils.staking import processar_stakings_df
                from utils.analise_fiscal import get_limite_in1888
                import io as _io

                st.caption("🪙 Processando os dados do staking para IN1888.")
                with st.spinner("🪙 Processando stakings..."):
                    _sk = get_or_compute_all(
                        st.session_state.stakings_df,
                        lambda: processar_stakings_df(st.session_state.stakings_df),
                        [],
                        cache_key="staking_processado",
                )

                # Montar DataFrame no mesmo formato do arquivo exportado
                _rows = []
                for _, row in _sk.iterrows():
                    data_op = pd.to_datetime(row['data'])
                    # Último dia do mês
                    ultimo_dia = (data_op.replace(day=28) + pd.Timedelta(days=4))
                    ultimo_dia = ultimo_dia - pd.Timedelta(days=ultimo_dia.day)
                    corretora = str(row.get('corretora', 'Binance') or 'Binance')
                    _rows.append({
                        'Data da Operação': ultimo_dia.strftime('%d/%m/%Y'),
                        'Ano/Mês': data_op.strftime('%Y/%m'),
                        'Criptoativo Símbolo': str(row['moeda']).upper(),
                        'Criptoativo Quantidade': float(row['quantidade']),
                        'Valor (R$)': float(row.get('valor_brl', 0) or 0),
                        'Origem Wallet': 'STAKING REWARDS',
                        'OrigemExchangeNome': corretora.upper(),
                    })



                if _rows:
                    df_in1888_sk = pd.DataFrame(_rows)

                    # Agrupar por Ano/Mês
                    for ano_mes, grp in df_in1888_sk.groupby('Ano/Mês'):
                        valor_mes = grp['Valor (R$)'].sum()
                        limite_mes = get_limite_in1888(ano_mes)
                        obrigatoria = valor_mes >= limite_mes
                        label_status = "⚠️ DECLARAÇÃO OBRIGATÓRIA" if obrigatoria else "✅ Abaixo do limite"
                        data_ref = grp['Data da Operação'].iloc[0]

                        with st.expander(f"📅 {ano_mes.replace('/', '-')} — R$ {valor_mes:,.2f} — {label_status}"):
                            if obrigatoria:
                                st.error(f"⚠️ Movimentação acima de R$ {limite_mes:,.0f},00 — IN1888 obrigatória este mês!")
                            else:
                                st.success(f"✅ Abaixo de R$ {limite_mes:,.0f},00 — IN1888 não obrigatória.")

                            # Tabela no formato do arquivo exportado
                            df_exib = grp[['Data da Operação', 'Criptoativo Símbolo', 'Criptoativo Quantidade', 'Valor (R$)', 'Origem Wallet', 'OrigemExchangeNome']].copy()
                            df_exib['Criptoativo Quantidade'] = df_exib['Criptoativo Quantidade'].apply(lambda x: f"{x:.8f}".rstrip('0').rstrip('.'))
                            df_exib['Valor (R$)'] = df_exib['Valor (R$)'].apply(lambda x: f"R$ {x:,.2f}")
                            st.dataframe(df_exib, hide_index=True, use_container_width=True)

                            # Download CSV deste mês
                            _csv_grp = grp[['Data da Operação', 'Criptoativo Símbolo', 'Criptoativo Quantidade', 'Origem Wallet', 'OrigemExchangeNome']].copy()
                            _csv_grp['Criptoativo Quantidade'] = _csv_grp['Criptoativo Quantidade'].apply(lambda x: f"{x:.8f}".rstrip('0').rstrip('.').replace('.', ','))
                            _csv_mes = '\ufeff' + _csv_grp.to_csv(index=False)
                            st.download_button(
                                f"📥 Baixar IN1888 — {ano_mes.replace('/', '-')}",
                                _csv_mes,
                                f"in1888_staking_{ano_mes.replace('/', '_')}.csv",
                                "text/csv;charset=utf-8",
                                key=f"dl_in1888_sk_{ano_mes}"
                            )

                    st.divider()

                    # Exportar XLSX completo
                    try:
                        _buf_xlsx = _io.BytesIO()
                        _df_export = df_in1888_sk[['Data da Operação', 'Criptoativo Símbolo', 'Criptoativo Quantidade', 'Origem Wallet', 'OrigemExchangeNome']].copy()
                        _df_export['Criptoativo Quantidade'] = _df_export['Criptoativo Quantidade'].apply(lambda x: f"{x:.8f}".rstrip('0').rstrip('.'))
                        _df_export.to_excel(_buf_xlsx, index=False, engine='openpyxl')
                        _buf_xlsx.seek(0)
                        st.download_button(
                            "📊 Baixar Relatório IN1888 Completo (XLSX)",
                            _buf_xlsx,
                            "in1888_staking_completo.xlsx",
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            key="dl_in1888_sk_xlsx"
                        )
                    except Exception as e:
                        st.error(f"❌ Erro ao gerar XLSX: {e}")
                else:
                    st.info("Nenhum dado para exibir")

            except Exception as e:
                st.error(f"❌ Erro ao processar stakings: {e}")
        else:
            st.info("Registre stakings para gerar relatório mensal")
    
    with staking_tab3:
        st.subheader("📋 Relatório DIRPF (Anual)")
        st.markdown("Dados anuais para preenchimento da DIRPF e Bens e Direitos")
        
        if not st.session_state.stakings_df.empty:
            try:
                # Selecionar ano
                anos_disponiveis = pd.to_datetime(st.session_state.stakings_df['data']).dt.year.unique()
                ano_selecionado = st.selectbox("Ano para Relatório", sorted(anos_disponiveis), key="ano_relatorio_dirpf")
                
                st.caption(f"📋 Gerando o relatório DIRPF de {ano_selecionado}.")
                with st.spinner(f"📋 Gerando DIRPF {ano_selecionado}..."):
                    relatorio_anual = get_or_compute_all(
                        st.session_state.stakings_df,
                        lambda: calcular_relatorio_anual(st.session_state.stakings_df, ano_selecionado),
                        [],
                        cache_key=f"staking_dirpf_{ano_selecionado}",
                )
                
                st.subheader(f"Ano: {relatorio_anual['ano']}")
                
                col1, col2, col3 = st.columns(3)
                
                with col1:
                    st.metric("Total Recebido (Qtd)", f"{relatorio_anual['quantidade_total']:.8f}")
                
                with col2:
                    st.metric("Valor Total (R$)", f"R$ {relatorio_anual['valor_total_brl']:,.2f}")
                
                with col3:
                    st.metric("CMP Anual (R$/unidade)", f"R$ {relatorio_anual['cmp_anual']:,.2f}")
                
                st.divider()
                st.subheader("📝 Discriminação para DIRPF / Bens e Direitos")
                
                for disc in relatorio_anual['discriminacoes']:
                    st.info(disc)
                
                st.write(f"**Custo de Aquisição:** R$ {relatorio_anual['custo_aquisicao']:.2f} (Zero conforme IN legislação)")
                st.write(f"**Total de Dias com Staking:** {relatorio_anual['dias_totais']}")
                
                # Botão para exportar
                if st.button("📥 Exportar Relatório DIRPF (XLSX)", key="export_dirpf"):
                    try:
                        filename = exportar_relatorio_dirpf(st.session_state.stakings_df, ano_selecionado)
                        with open(filename, 'rb') as f:
                            st.download_button(
                                label="Baixar Relatório DIRPF",
                                data=f.read(),
                                file_name=filename,
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                            )
                    except Exception as e:
                        st.error(f"❌ Erro ao exportar: {e}")
                
                # Copiar discriminação para clipboard
                disc_text = "\n".join(relatorio_anual['discriminacoes'])
                st.text_area("Copiar Discriminação (para colar na DIRPF):", value=disc_text, height=150, disabled=True)
            
            except Exception as e:
                st.error(f"❌ Erro ao processar relatório anual: {e}")
        else:
            st.info("Registre stakings para gerar relatório anual")

# Fim do script — remover barra de progresso

with main_tab8:
    render_staking_tab()

# ===== ABA 10: CORREÇÕES =====
with main_tab9:
    st.subheader("🔧 Registro de Correções de Saldo")
    st.markdown(
        "Histórico de ajustes de quantidade aplicados para alinhar o saldo do projeto "
        "ao saldo real da corretora. Cada correção gera um lançamento do tipo "
        "**Ajuste de Saldo** no `transactions.csv`, com `Preço` e `Investimento` zerados."
    )

    _corr_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'correcoes.csv')

    if not os.path.exists(_corr_file):
        st.info("Nenhuma correção registrada até o momento.")
    else:
        _corr = pd.read_csv(_corr_file, encoding='utf-8')

        if _corr.empty:
            st.info("Nenhuma correção registrada até o momento.")
        else:
            _qtd_corr = pd.to_numeric(
                _corr.get('quantidade_ajustada', pd.Series(dtype=float)), errors='coerce'
            ).fillna(0.0)

            _c1, _c2, _c3, _c4 = st.columns(4)
            with _c1:
                st.metric("Correções Registradas", f"{len(_corr)}")
            with _c2:
                st.metric("Moedas Afetadas", f"{_corr['moeda'].nunique()}")
            with _c3:
                st.metric("Ajustes Positivos", f"{int((_qtd_corr > 0).sum())}")
            with _c4:
                st.metric("Ajustes Negativos", f"{int((_qtd_corr < 0).sum())}")

            st.divider()
            st.markdown("### 📋 Detalhamento")
            st.dataframe(_corr, width='stretch', hide_index=True)

            st.divider()
            st.markdown("### 🔎 Entendendo cada campo")
            st.markdown(
                """
| Campo | O que significa |
|---|---|
| `id` | Numeração sequencial da correção |
| `data_hora` | Momento em que a correção foi aplicada |
| `data_linha_transacao` | Data lançada no `transactions.csv` |
| `moeda` / `corretora` | Ativo e instituição afetados |
| `quantidade_ajustada` | Quantidade somada (positiva) ou retirada (negativa) do saldo |
| `saldo_antes` | Saldo do projeto **antes** do ajuste |
| `saldo_referencia` | Saldo real da corretora usado como referência |
| `saldo_depois` | Saldo do projeto **depois** do ajuste (bate com a referência) |
| `divergencia_antes` | Diferença encontrada (`saldo_antes` − `saldo_referencia`) |
| `tipo_lancamento` | Sempre `Ajuste de Saldo` |
| `fonte_referencia` | De onde veio o número de referência |
| `motivo` | Por que a correção foi necessária |
| `observacao` | Ressalvas fiscais do ajuste |
"""
            )

            st.warning(
                "⚠️ **Estes ajustes alteram apenas quantidade.** Como `Preço` e "
                "`Investimento` são zerados, o custo de aquisição destes tokens "
                "permanece o do restante da posição — o ajuste serve para Bens e "
                "Direitos (quantidade em 31/12), não para recalcular preço médio."
            )

            st.divider()
            _csv_corr = '\ufeff' + _corr.to_csv(index=False)
            st.download_button(
                "⬇️ Baixar registro de correções (CSV)",
                _csv_corr,
                "correcoes_saldo.csv",
                "text/csv;charset=utf-8",
                key="dl_correcoes_saldo"
            )

            with st.expander("🔗 Ver os lançamentos gerados no transactions.csv", expanded=False):
                try:
                    _tx_corr = st.session_state.transacoes
                    if 'Tipo' in _tx_corr.columns:
                        _filtrado = _tx_corr[_tx_corr['Tipo'] == 'Ajuste de Saldo'].copy()
                        if not _filtrado.empty:
                            _cols = [c for c in ['Data', 'Moeda', 'Quantidade', 'Tipo', 'Corretora']
                                     if c in _filtrado.columns]
                            st.dataframe(_filtrado[_cols], width='stretch', hide_index=True)
                            st.caption(
                                f"Total de {len(_filtrado)} lançamentos do tipo "
                                "**Ajuste de Saldo** em todo o histórico."
                            )
                        else:
                            st.info("Nenhum lançamento 'Ajuste de Saldo' encontrado.")
                except Exception as _e:
                    st.error(f"Erro ao buscar lançamentos: {_e}")

            with st.expander("↩️ Como desfazer uma correção", expanded=False):
                st.markdown(
                    "Cada correção é um lançamento comum no `transactions.csv`. "
                    "Para desfazer, apague a linha correspondente na aba "
                    "**💱 Transações** e remova o registro correspondente de "
                    "`correcoes.csv`. Backups do `transactions.csv` são gravados em "
                    "`backups/` a cada correção aplicada."
                )

_progress_holder.empty()

# Widget fixo de saldo (renderizado por último para refletir transações recém-adicionadas)
render_widget_saldos()
