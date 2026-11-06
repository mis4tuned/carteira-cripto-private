import pandas as pd
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Tuple, Optional
import requests
import numpy as np

# Limite de isenção em vendas (Lei nº 11.033/2004)
LIMITE_ISENCAO = 35000.00  # R$

LIMITE_IN1888 = 35000.00  # R$ (a partir de jul/2026) — valor atual, usar get_limite_in1888() para precisão por mês

def get_limite_in1888(mes: str) -> float:
    """Retorna limite IN1888 conforme o mês. 30k até jun/2026, 35k de jul/2026 em diante.
    Aceita formatos: '%Y-%m', '%m/%Y', '%Y/%m'."""
    for fmt in ('%Y-%m', '%m/%Y', '%Y/%m'):
        try:
            dt = datetime.strptime(mes, fmt)
            if dt.year < 2026 or (dt.year == 2026 and dt.month < 7):
                return 30000.00
            return 35000.00
        except ValueError:
            continue
    return 35000.00

# Cache para PTAX rates
_ptax_cache = {}

def get_ptax_rate(date: datetime) -> float:
    """
    Obtém a taxa PTAX de venda do dólar para uma data específica.
    Usa cache para evitar chamadas repetidas.
    """
    date_str = date.strftime('%Y-%m-%d')
    
    if date_str in _ptax_cache:
        return _ptax_cache[date_str]
    
    try:
        # API do Banco Central: PTAX venda
        # Formato: https://dadosabertos.bcb.gov.br/api/3/action/datastore_search?resource_id=1&filters={"dataHoraCotacao":"2023-01-01"}&fields=cotacaoVenda
        url = f"https://dadosabertos.bcb.gov.br/api/3/action/datastore_search"
        params = {
            'resource_id': '1',  # Código da série PTAX
            'filters': json.dumps({"dataHoraCotacao": date_str}),
            'fields': 'cotacaoVenda'
        }
        
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        
        data = response.json()
        if data.get('success') and data.get('result', {}).get('records'):
            rate = float(data['result']['records'][0]['cotacaoVenda'])
            _ptax_cache[date_str] = rate
            return rate
        
        # Fallback: tentar dias anteriores até encontrar
        for days_back in range(1, 8):  # Até 7 dias atrás
            fallback_date = date - timedelta(days=days_back)
            fallback_str = fallback_date.strftime('%Y-%m-%d')
            
            if fallback_str in _ptax_cache:
                rate = _ptax_cache[fallback_str]
                _ptax_cache[date_str] = rate
                return rate
            
            params['filters'] = json.dumps({"dataHoraCotacao": fallback_str})
            response = requests.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data.get('success') and data.get('result', {}).get('records'):
                    rate = float(data['result']['records'][0]['cotacaoVenda'])
                    _ptax_cache[fallback_str] = rate
                    _ptax_cache[date_str] = rate
                    return rate
        
        # Se não encontrou, usar taxa padrão
        _ptax_cache[date_str] = 5.0
        return 5.0
        
    except Exception as e:
        print(f"Erro ao obter PTAX para {date_str}: {e}")
        _ptax_cache[date_str] = 5.0
        return 5.0

def get_ptax_reference_date(operation_date: datetime) -> datetime:
    """
    Calcula a data de referência para PTAX: último dia útil da primeira quinzena do mês anterior.
    """
    # Mês anterior
    if operation_date.month == 1:
        prev_month = 12
        prev_year = operation_date.year - 1
    else:
        prev_month = operation_date.month - 1
        prev_year = operation_date.year
    
    # Primeiro dia do mês anterior
    first_day_prev = datetime(prev_year, prev_month, 1)
    
    # Último dia da primeira quinzena (15 ou último dia útil até 15)
    mid_month = min(15, (first_day_prev + timedelta(days=14)).day)
    
    # Encontrar último dia útil
    candidate = datetime(prev_year, prev_month, mid_month)
    
    # Se for fim de semana, voltar para sexta-feira
    while candidate.weekday() >= 5:  # 5=Saturday, 6=Sunday
        candidate -= timedelta(days=1)
    
    return candidate

def analisar_movimentacao_in1888(transacoes_df: pd.DataFrame) -> Dict[str, any]:
    """Analisa movimentações por mês para reporte IN 1888 / ECAC. Foca em operações entre exchanges estrangeiras e carteiras próprias."""
    if transacoes_df.empty:
        return {
            'meses': [],
            'limite': LIMITE_IN1888,
            'reportar': [],
            'total_movimentado': 0.0,
            'detalhes': []
        }

    df = transacoes_df.copy()
    df['Data_DT'] = pd.to_datetime(df['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
    df = df.dropna(subset=['Data_DT'])
    df['Mes_Ano'] = df['Data_DT'].dt.to_period('M')

    def tipo_normalizado(tipo: str) -> str:
        if pd.isna(tipo):
            return 'Outro'
        tipo = str(tipo)
        if 'Compra' in tipo:
            return 'Compra'
        if 'Venda' in tipo:
            return 'Venda'
        if 'Permuta' in tipo:
            return 'Permuta'
        if 'Transferência' in tipo:
            return 'Transferência'
        return 'Outro'

    def is_relevant_operation(row) -> bool:
        """
        Verifica se a operação é relevante para IN1888:
        - Permutas em exchanges estrangeiras
        - Compras em exchanges estrangeiras (depósito de reais)
        - Vendas em exchanges estrangeiras (saque de reais)
        - Transferências entre exchange estrangeira e carteira própria (não entre exchanges)
        """
        tipo = str(row.get('Tipo', '')).lower()
        corretora = str(row.get('Corretora', '')).lower()
        
        # Focar em exchanges estrangeiras
        if 'binance' in corretora or 'okx' in corretora or 'coinbase' in corretora or 'bybit' in corretora:
            # Permutas (sempre contam)
            if 'permuta' in tipo:
                return True
            # Compras (depósito de reais do Brasil para exterior)
            if 'compra' in tipo:
                # Investimento > 0 = pagou com BRL (saída de reais do Brasil)
                invest = row.get('Investimento', 0.0)
                if invest is not None and float(invest) > 0:
                    return True
            # Vendas (saque de reais do exterior para Brasil)
            if 'venda' in tipo:
                moeda_entrada = str(row.get('Moeda', '')).upper()  # Moeda recebida
                if moeda_entrada == 'BRL':
                    return True
            # Transferências: NÃO contam para IN1888 (apenas movimentação entre contas próprias)
        return False

    def valor_movimentado_ptax(row) -> float:
        """
        Calcula o valor da movimentação em R$ usando PTAX histórico.
        """
        data_op = row.get('Data_DT')
        if pd.isna(data_op):
            return 0.0
        
        # Obter data de referência PTAX
        ptax_date = get_ptax_reference_date(data_op)
        ptax_rate = get_ptax_rate(ptax_date)
        
        invest = row.get('Investimento', 0.0)
        quantidade = row.get('Quantidade', 0.0)
        preco = row.get('Preço', 0.0)
        moeda = str(row.get('Moeda', '')).upper()
        
        # Se já tem valor em BRL no Investimento, usar diretamente
        if not pd.isna(invest) and invest != 0.0 and moeda == 'BRL':
            return abs(float(invest))
        
        # Para valores em USD, converter com PTAX
        if moeda in ['USD', 'USDT', 'USDC', 'BUSD']:
            if not pd.isna(invest) and invest != 0.0:
                return abs(float(invest)) * ptax_rate
            elif not pd.isna(quantidade) and quantidade != 0.0:
                return abs(float(quantidade)) * ptax_rate
        
        # Para outras criptos, se tem preço em USD, converter
        if not pd.isna(preco) and preco != 0.0 and moeda not in ['BRL']:
            if not pd.isna(quantidade) and quantidade != 0.0:
                valor_usd = abs(float(quantidade)) * float(preco)
                return valor_usd * ptax_rate
        
        # Fallback: usar Investimento se disponível
        if not pd.isna(invest) and invest != 0.0:
            return abs(float(invest))
        
        return 0.0

    # Filtrar apenas operações relevantes e apenas o lado positivo das operações para evitar duplicação
    df['Relevante_IN1888'] = df.apply(is_relevant_operation, axis=1)
    df_relevante = df[(df['Relevante_IN1888']) & (df['Quantidade'] > 0)].copy()
    
    if df_relevante.empty:
        return {
            'meses': [],
            'limite': LIMITE_IN1888,
            'reportar': [],
            'total_movimentado': 0.0,
            'detalhes': []
        }

    df_relevante['Movimentacao_BRL'] = df_relevante.apply(valor_movimentado_ptax, axis=1)
    df_relevante['Tipo_Normalizado'] = df_relevante['Tipo'].apply(tipo_normalizado)

    detalhes = []
    reportar = []
    total_movimentado = 0.0

    for mes, grupo in df_relevante.groupby('Mes_Ano'):
        valor_mes = float(grupo['Movimentacao_BRL'].sum())
        total_movimentado += valor_mes
        tipos = grupo.groupby('Tipo_Normalizado')['Movimentacao_BRL'].sum().to_dict()
        limite_mes = get_limite_in1888(str(mes))

        details = {
            'Mês': str(mes),
            'Movimentação (R$)': valor_mes,
            'Compra (R$)': float(tipos.get('Compra', 0.0)),
            'Venda (R$)': float(tipos.get('Venda', 0.0)),
            'Permuta (R$)': float(tipos.get('Permuta', 0.0)),
            'Transferência (R$)': float(tipos.get('Transferência', 0.0)),
            'Reportar': valor_mes > limite_mes
        }
        if details['Reportar']:
            reportar.append(str(mes))
        detalhes.append(details)

    detalhes = sorted(detalhes, key=lambda item: item['Mês'])

    return {
        'meses': len(detalhes),
        'limite': LIMITE_IN1888,
        'reportar': reportar,
        'total_movimentado': total_movimentado,
        'detalhes': detalhes
    }


def analisar_vendas_por_mes(transacoes_df: pd.DataFrame) -> Dict[str, any]:
    """
    Analisa vendas por mês para verificar isenção de R$ 35.000
    
    A isenção se aplica quando o total de vendas em um mês é menor que R$ 35.000
    """
    
    # Filtrar apenas vendas
    vendas = transacoes_df[
        (transacoes_df['Tipo'].str.contains('Venda', case=False, na=False)) &
        (transacoes_df['Moeda'] != 'BRL')  # Saída de cripto, não entrada de BRL
    ].copy()
    
    if vendas.empty:
        return {
            'meses': [],
            'total_isencoes': 0.0,
            'total_tributos': 0.0,
            'economia': 0.0,
            'detalhes': []
        }
    
    # Converter data para datetime
    vendas['Data_DT'] = pd.to_datetime(vendas['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
    vendas['Mes_Ano'] = vendas['Data_DT'].dt.to_period('M')
    
    # Agrupar por mês
    vendas_por_mes = vendas.groupby('Mes_Ano').agg({
        'Investimento': 'sum',
        'Quantidade': 'sum'
    }).reset_index()
    
    # Análise de isenção
    detalhes = []
    total_isencoes = 0.0
    total_tributos = 0.0
    
    for idx, row in vendas_por_mes.iterrows():
        mes_ano = row['Mes_Ano']
        valor_vendido = abs(row['Investimento'])  # Vendas geram investimento negativo
        
        # Verificar isenção
        if valor_vendido <= LIMITE_ISENCAO:
            status = "🟢 ISENTO"
            imposto = 0.0
            isencao = valor_vendido
        else:
            status = "🔴 TRIBUTÁVEL"
            base_tributavel = valor_vendido - LIMITE_ISENCAO
            # Alíquota de 15% conforme legislação
            imposto = base_tributavel * 0.15
            isencao = LIMITE_ISENCAO
        
        detalhes.append({
            'Mês': str(mes_ano),
            'Total Vendido': valor_vendido,
            'Isenção (R$)': isencao,
            'Base Tributável': max(0, valor_vendido - LIMITE_ISENCAO),
            'IR Devido (15%)': imposto,
            'Status': status
        })
        
        total_isencoes += isencao
        total_tributos += imposto
    
    return {
        'meses': len(detalhes),
        'total_isencoes': total_isencoes,
        'total_tributos': total_tributos,
        'economia': total_isencoes * 0.15,  # 15% de economia
        'detalhes': detalhes,
        'limite_isencao': LIMITE_ISENCAO
    }


def analisar_transferencias_vs_vendas(transacoes_df: pd.DataFrame) -> Dict[str, any]:
    
    if vendas.empty:
        return {
            'meses': [],
            'total_isencoes': 0.0,
            'total_tributos': 0.0,
            'economia': 0.0,
            'detalhes': []
        }
    
    # Converter data para datetime
    vendas['Data_DT'] = pd.to_datetime(vendas['Data'], format='%d/%m/%Y %H:%M', errors='coerce')
    vendas['Mes_Ano'] = vendas['Data_DT'].dt.to_period('M')
    
    # Agrupar por mês
    vendas_por_mes = vendas.groupby('Mes_Ano').agg({
        'Investimento': 'sum',
        'Quantidade': 'sum'
    }).reset_index()
    
    # Análise de isenção
    detalhes = []
    total_isencoes = 0.0
    total_tributos = 0.0
    
    for idx, row in vendas_por_mes.iterrows():
        mes_ano = row['Mes_Ano']
        valor_vendido = abs(row['Investimento'])  # Vendas geram investimento negativo
        
        # Verificar isenção
        if valor_vendido <= LIMITE_ISENCAO:
            status = "🟢 ISENTO"
            imposto = 0.0
            isencao = valor_vendido
        else:
            status = "🔴 TRIBUTÁVEL"
            base_tributavel = valor_vendido - LIMITE_ISENCAO
            # Alíquota de 15% conforme legislação
            imposto = base_tributavel * 0.15
            isencao = LIMITE_ISENCAO
        
        detalhes.append({
            'Mês': str(mes_ano),
            'Total Vendido': valor_vendido,
            'Isenção (R$)': isencao,
            'Base Tributável': max(0, valor_vendido - LIMITE_ISENCAO),
            'IR Devido (15%)': imposto,
            'Status': status
        })
        
        total_isencoes += isencao
        total_tributos += imposto
    
    return {
        'meses': len(detalhes),
        'total_isencoes': total_isencoes,
        'total_tributos': total_tributos,
        'economia': total_isencoes * 0.15,  # 15% de economia
        'detalhes': detalhes,
        'limite_isencao': LIMITE_ISENCAO
    }

def analisar_transferencias_vs_vendas(transacoes_df: pd.DataFrame) -> Dict[str, any]:
    """
    Compara quantidade de cripto transferida vs vendida
    para orientar estratégia fiscal
    """
    
    # Filtrar transferências e vendas
    transferencias = transacoes_df[
        transacoes_df['Tipo'].str.contains('Transferência', case=False, na=False)
    ].copy()
    
    vendas = transacoes_df[
        (transacoes_df['Tipo'].str.contains('Venda', case=False, na=False)) &
        (transacoes_df['Moeda'] != 'BRL')
    ].copy()
    
    # Agrupar por moeda
    moedas = set(transacoes_df['Moeda'].unique())
    moedas.discard('BRL')
    
    analise = []
    
    for moeda in sorted(moedas):
        trans_moeda = transferencias[
            (transferencias['Moeda'] == moeda) &
            (transferencias['Quantidade'] > 0)
        ]
        
        vend_moeda = vendas[
            (vendas['Moeda'] == moeda)
        ]
        
        qty_transferida = trans_moeda['Quantidade'].sum()
        qty_vendida = abs(vend_moeda['Quantidade'].sum())
        valor_vendido = abs(vend_moeda['Investimento'].sum())
        
        if qty_transferida > 0 or qty_vendida > 0:
            analise.append({
                'Moeda': moeda,
                'Qtd Transferida': qty_transferida,
                'Qtd Vendida': qty_vendida,
                'Valor Vendido': valor_vendido,
                'Recomendação': '📤 Transferir para OKX' if valor_vendido < LIMITE_ISENCAO else '⚠️ Análise necessária'
            })
    
    return {
        'analise': analise,
        'limite': LIMITE_ISENCAO,
        'observacao': f'Transfira cripto para OKX para vender fora da Binance (evita rastreamento). Fique abaixo de R$ {LIMITE_ISENCAO:,.2f} em vendas/mês para ficar isento.'
    }

def gerar_relatorio_fiscal_completo(transacoes_df: pd.DataFrame) -> Dict:
    """
    Gera relatório fiscal completo com análise de isenção e transferências
    """
    
    vendas_por_mes = analisar_vendas_por_mes(transacoes_df)
    transferencias_vs_vendas = analisar_transferencias_vs_vendas(transacoes_df)
    
    return {
        'vendas_por_mes': vendas_por_mes,
        'transferencias_vs_vendas': transferencias_vs_vendas,
        'data_geracao': datetime.now().isoformat(),
        'resumo': {
            'total_isencoes': vendas_por_mes['total_isencoes'],
            'total_tributos': vendas_por_mes['total_tributos'],
            'economia_potencial': vendas_por_mes['economia'],
            'limite_por_mes': LIMITE_ISENCAO
        }
    }


