"""
Gerador de Relatório para Receita Federal - Declaração de Criptomoedas
Período: 2026 (Declaração 2027)
"""

import pandas as pd
from datetime import datetime
from typing import Dict, List, Tuple
import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from calcular_lucro_padronizado import calcular_lucro_cmp

# Mapeamento de código da moeda para Receita Federal
CODIGO_MOEDA = {
    'BTC': 1,      # Bitcoin
    'ETH': 2,      # Ethereum (altcoin conhecida)
    'SOL': 2,      # Solana (altcoin conhecida)
    'XRP': 2,      # Ripple (altcoin conhecida)
    'ADA': 2,      # Cardano (altcoin conhecida)
    'BNB': 2,      # Binance Coin (altcoin conhecida)
    'DOGE': 2,     # Dogecoin (altcoin conhecida)
    'USDT': 3,     # Tether (stablecoin)
    'USDC': 3,     # USD Coin (stablecoin)
    'BUSD': 3,     # Binance USD (stablecoin)
    'DAI': 3,      # DAI (stablecoin)
    'TUSD': 3,     # True USD (stablecoin)
    'BRL': 0,      # Real Brasileiro (fiat)
}

# Mapeamento de nomes de moedas para descrição amigável
NOMES_MOEDAS = {
    'BTC': 'Bitcoin',
    'ETH': 'Ethereum',
    'SOL': 'Solana',
    'XRP': 'Ripple',
    'ADA': 'Cardano',
    'USDT': 'Tether',
    'USDC': 'USD Coin',
    'BUSD': 'Binance USD',
    'DAI': 'DAI',
    'TUSD': 'True USD',
    'BNB': 'Binance Coin',
    'DOGE': 'Dogecoin',
    'LITECOIN': 'Litecoin',
    'BCH': 'Bitcoin Cash',
    'PUMP': 'Pump',
    'BRL': 'Real Brasileiro',
}

def get_codigo_moeda(ticker: str) -> int:
    """Retorna o código da moeda para Receita Federal"""
    ticker_upper = ticker.upper()
    if ticker_upper in CODIGO_MOEDA:
        return CODIGO_MOEDA[ticker_upper]
    # Default: 99 para moedas desconhecidas
    return 99

def get_nome_moeda(ticker: str) -> str:
    """Retorna o nome da moeda para discriminação"""
    ticker_upper = ticker.upper()
    if ticker_upper in NOMES_MOEDAS:
        return NOMES_MOEDAS[ticker_upper]
    # Default: usar o ticker em maiúsculas
    return ticker_upper

def get_tipo_moeda(ticker: str) -> str:
    """Retorna o tipo de moeda (Bitcoin, Altcoin, Stablecoin, Outra)"""
    codigo = get_codigo_moeda(ticker)
    if codigo == 1:
        return "Bitcoin"
    elif codigo == 2:
        return "Altcoin"
    elif codigo == 3:
        return "Stablecoin"
    elif codigo == 0:
        return "Moeda Fiat"
    else:
        return "Outra Criptomoeda"

def extrair_moedas_unicas(transacoes_df: pd.DataFrame, corretora: str = None) -> List[str]:
    """Extrai lista única de moedas dos lançamentos, opcionalmente filtrando por corretora"""
    if corretora:
        transacoes_df = transacoes_df[transacoes_df['Corretora'].str.upper() == corretora.upper()].copy()

    moedas = pd.concat([transacoes_df['Moeda']]).unique()
    return sorted([m for m in moedas if isinstance(m, str) and m.strip() != ''])

def calcular_cmp_por_moeda_corretora(transacoes_df: pd.DataFrame) -> Dict[Tuple[str, str], float]:
    """
    Calcula o Custo Médio Ponderado por moeda e corretora
    Retorna: {(corretora, moeda): cmp}
    """
    cmp_por_corretora = {}

    # Obter todas as corretoras únicas
    corretoras = transacoes_df['Corretora'].fillna('Binance').str.upper().unique()

    for corretora in corretoras:
        # Filtrar transações da corretora atual
        transacoes_corretora = transacoes_df[transacoes_df['Corretora'].str.upper() == corretora].copy()

        # Extrair moedas únicas desta corretora
        moedas = extrair_moedas_unicas(transacoes_corretora)

        for moeda in moedas:
            moeda_upper = moeda.upper()
            transacoes_moeda = transacoes_corretora[transacoes_corretora['Moeda'] == moeda_upper].copy()

            # Separar compras (investimento positivo) e vendas
            compras = transacoes_moeda[transacoes_moeda['Quantidade'] > 0].copy()

            if len(compras) == 0:
                cmp_por_corretora[(corretora, moeda_upper)] = 0.0
                continue

            # CMP = Total de investimento / Total de quantidade
            total_investimento = compras['Investimento'].sum()
            total_quantidade = compras['Quantidade'].sum()

            if total_quantidade > 0:
                cmp_por_corretora[(corretora, moeda_upper)] = abs(total_investimento) / total_quantidade
            else:
                cmp_por_corretora[(corretora, moeda_upper)] = 0.0

    return cmp_por_corretora

def calcular_saldo_por_moeda(transacoes_df: pd.DataFrame, data_limite: datetime = None, corretora: str = None) -> Dict[str, float]:
    """Calcula o saldo por moeda até uma data específica, opcionalmente filtrando por corretora"""
    if data_limite:
        transacoes_df = transacoes_df[
            pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M') <= data_limite
        ].copy()

    # Filtrar por corretora se especificada
    if corretora:
        transacoes_df = transacoes_df[transacoes_df['Corretora'].str.upper() == corretora.upper()].copy()

    saldos = {}
    for moeda in extrair_moedas_unicas(transacoes_df):
        moeda_upper = moeda.upper()
        saldos[moeda_upper] = transacoes_df[transacoes_df['Moeda'] == moeda_upper]['Quantidade'].sum()

    return saldos

def calcular_saldo_atual_por_moeda(transacoes_df: pd.DataFrame, corretora: str = "Binance") -> Dict[str, float]:
    """
    Calcula o saldo atual de cada moeda baseado em TODAS as transações disponíveis
    (não limitado a uma data específica - representa o último saldo conhecido)
    """
    saldos = {}

    # Filtrar apenas transações da corretora especificada
    transacoes_filtradas = transacoes_df[transacoes_df['Corretora'].str.upper() == corretora.upper()].copy()

    # Extrair moedas únicas
    moedas = extrair_moedas_unicas(transacoes_filtradas)

    for moeda in moedas:
        moeda_upper = moeda.upper()
        transacoes_moeda = transacoes_filtradas[transacoes_filtradas['Moeda'] == moeda_upper]

        # Calcular saldo atual (soma de todas as quantidades)
        saldo_atual = transacoes_moeda['Quantidade'].sum()
        saldos[moeda_upper] = saldo_atual

    return saldos

def _get_localizacao_code(corretora: str, corretoras_info: list = None) -> int:
    """Retorna o código de localização da Receita Federal: 105=Brasil, 137=exterior."""
    nome = str(corretora or '').strip().lower()
    # Exchanges hardcoded como nacionais
    nacionais_conhecidas = {'mercado bitcoin', 'foxbit', 'novadax', 'bitpreco', 'bit.one', 'walltime'}
    if any(n in nome for n in nacionais_conhecidas):
        return 105
    # Consultar configuração salva pelo usuário
    if corretoras_info:
        for obj in corretoras_info:
            if isinstance(obj, dict) and obj.get('nome', '').strip().lower() == nome:
                if obj.get('nacionalidade', 'Internacional') == 'Nacional':
                    return 105
                break
    return 137


def _localizacao_label(code: int) -> str:
    """Converte código de localização para label usado no Excel."""
    _MAP = {105: '105 BRASIL', 137: '137 ILHAS CAYMAN', 249: '249 ESTADOS UNIDOS'}
    return _MAP.get(code, f'{code} EXTERIOR')


def _get_autocustodia(corretora: str, corretoras_info: list = None) -> bool:
    """Retorna True se a corretora for de autocustódia conforme configuração salva."""
    nome = str(corretora or '').strip().lower()
    if corretoras_info:
        for obj in corretoras_info:
            if isinstance(obj, dict) and obj.get('nome', '').strip().lower() == nome:
                return bool(obj.get('autocustodia', False))
    return False


def gerar_relatorio_receita_federal(transacoes_df: pd.DataFrame, usd_brl_rate_final: float = 5.0, precos_atuais: Dict = None, corretora_filtro: str = None, stakings_df: pd.DataFrame = None, ano_referencia: int = None, corretoras_info: list = None) -> Dict:
    """
    Gera relatório completo para Receita Federal.
    Arquitetura de silos por custódia: CMP e saldos calculados separadamente por corretora

    Args:
        transacoes_df: DataFrame com as transações
        usd_brl_rate_final: Taxa USD/BRL no final do período para conversão de stablecoins
        precos_atuais: Dicionário com preços atuais personalizados {chave: preço} ex: {"Binance_SOL": 100.0}
        corretora_filtro: Nome da corretora para filtrar (opcional). Se None, processa todas.
        ano_referencia: Ano-calendário do relatório (ex: 2024 = período 01/01/2024 a 31/12/2024)

    Returns:
        Dict com dados completos formatados para Receita Federal
    """
    if precos_atuais is None:
        precos_atuais = {}

    # Determinar ano de referência automaticamente se não informado
    if ano_referencia is None:
        anos_disponiveis = pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M', errors='coerce').dt.year.dropna().unique()
        ano_referencia = int(max(anos_disponiveis)) if len(anos_disponiveis) > 0 else datetime.now().year

    ano_anterior = ano_referencia - 1
    ano_declaracao = ano_referencia + 1

    # Datas importantes
    data_inicio = datetime(ano_referencia, 1, 1, 0, 0, 0)
    data_fim = datetime(ano_referencia, 12, 31, 23, 59, 59)
    data_fim_ano_anterior = datetime(ano_anterior, 12, 31, 23, 59, 59)

    # Obter todas as corretoras únicas
    corretoras = transacoes_df['Corretora'].fillna('Binance').str.upper().unique()

    # Se especificada uma corretora, filtrar apenas ela
    if corretora_filtro:
        corretoras = [c for c in corretoras if c.upper() == corretora_filtro.upper()]
        if not corretoras:
            return {"erro": f"Corretora '{corretora_filtro}' não encontrada"}

    # Filtrar apenas transações do período 2026
    transacoes_periodo = transacoes_df[
        (pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M') >= data_inicio) &
        (pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M') <= data_fim)
    ].copy()

    # Extrair moedas únicas das corretoras selecionadas
    moedas = extrair_moedas_unicas(transacoes_df, corretora_filtro)

    # Calcular CMP por moeda e corretora (silos por custódia)
    cmp_por_moeda_corretora = calcular_cmp_por_moeda_corretora(transacoes_df)

    # Calcular saldos por corretora:
    # - 31/12/{ano_anterior}: saldo até 31/12 do ano anterior (transações ≤ data_fim_ano_anterior)
    # - 31/12/{ano_referencia}: saldo até 31/12 do ano de referência (transações ≤ data_fim)
    saldo_inicio_por_corretora = {}
    saldo_fim_por_corretora = {}

    for corretora in corretoras:
        saldo_inicio_por_corretora[corretora] = calcular_saldo_por_moeda(transacoes_df, data_fim_ano_anterior, corretora)
        saldo_fim_por_corretora[corretora] = calcular_saldo_por_moeda(transacoes_df, data_fim, corretora)

    # Calcular lucro/prejuízo usando calcular_lucro_cmp por corretora (fonte de verdade)
    # ano_referencia filtra: apenas SELLs do ano declarado contam para lucro/prejuízo (IR é anual)
    resultados_lucro_por_corretora = {}
    for corretora in corretoras:
        transacoes_padronizadas = padronizar_transacoes_para_calculo_lucro(transacoes_df, corretora, stakings_df=stakings_df)
        resultados_lucro_por_corretora[corretora] = calcular_lucro_cmp(transacoes_padronizadas, ano_filtro=ano_referencia)

    # Calcular estatísticas do período por corretora
    total_compras = 0.0
    total_vendas = 0.0
    total_permutas = 0.0
    for corretora in corretoras:
        tc = transacoes_periodo[transacoes_periodo['Corretora'].str.upper() == corretora]
        if not tc.empty:
            total_compras += tc[tc['Tipo'].str.contains('Compra', case=False, na=False)]['Investimento'].abs().sum()
            total_vendas += tc[tc['Tipo'].str.contains('Venda', case=False, na=False)]['Investimento'].abs().sum()
            total_permutas += tc[tc['Tipo'].str.contains('Permuta', case=False, na=False)]['Investimento'].abs().sum()

    MOEDAS_FIAT_RF = {'BRL', 'USDT', 'USDC', 'BUSD', 'DAI', 'TUSD', 'USDP', 'EUR', 'USD'}

    # Montar relatório detalhado por moeda e corretora
    relatorio_moedas = []

    for corretora in corretoras:
        transacoes_corretora = transacoes_df[transacoes_df['Corretora'].str.upper() == corretora].copy()
        resultados_corr = resultados_lucro_por_corretora[corretora]

        # Moedas com dados nesta corretora (de transações)
        moedas_corretora_set = set(transacoes_corretora['Moeda'].str.upper().unique())

        # Incluir moedas de staking desta corretora
        if stakings_df is not None and not stakings_df.empty:
            _sk = stakings_df
            _sk_mask = _sk['corretora'].fillna('Binance').str.strip() == corretora.title()
            for ms in _sk[_sk_mask]['moeda'].str.upper().unique():
                moedas_corretora_set.add(ms)

        # Pré-calcular CMP até 31/12/ano_anterior (uma vez por corretora, não por moeda)
        _txns_ate_ano_ant = transacoes_df[
            (transacoes_df['Corretora'].str.upper() == corretora) &
            (pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M', errors='coerce') <= data_fim_ano_anterior)
        ]
        _sk_ate_ano_ant = None
        if stakings_df is not None and not stakings_df.empty:
            _sk_dt = pd.to_datetime(stakings_df['data'], errors='coerce')
            _sk_ate_ano_ant = stakings_df[_sk_dt <= data_fim_ano_anterior]
        _pad_ano_ant = padronizar_transacoes_para_calculo_lucro(_txns_ate_ano_ant, corretora, stakings_df=_sk_ate_ano_ant)
        _res_ano_ant = calcular_lucro_cmp(_pad_ano_ant)

        # Pré-calcular CMP até 31/12/ano_referencia (uma vez por corretora, não por moeda)
        _txns_ate_ano_ref = transacoes_df[
            (transacoes_df['Corretora'].str.upper() == corretora) &
            (pd.to_datetime(transacoes_df['Data'], format='%d/%m/%Y %H:%M', errors='coerce') <= data_fim)
        ]
        _sk_ate_ano_ref = None
        if stakings_df is not None and not stakings_df.empty:
            _sk_ate_ano_ref = stakings_df[_sk_dt <= data_fim]
        _pad_ano_ref = padronizar_transacoes_para_calculo_lucro(_txns_ate_ano_ref, corretora, stakings_df=_sk_ate_ano_ref)
        _res_ano_ref = calcular_lucro_cmp(_pad_ano_ref)

        for moeda_upper in sorted(moedas_corretora_set):
            if moeda_upper == 'BRL':
                continue

            # Dados do calcular_lucro_cmp (fonte de verdade para custo e lucro do ano)
            dados_cmp = resultados_corr.get('por_moeda', {}).get(moeda_upper, {})
            lucro_realizado = float(dados_cmp.get('lucro_prejuizo', 0.0) or 0.0)

            # CMP e custo remanescente calculados até 31/12/ano_referencia
            _dados_ano_ref = _res_ano_ref.get('por_moeda', {}).get(moeda_upper, {})
            qty_txn = float(_dados_ano_ref.get('quantidade_atual', 0.0) or 0.0)
            custo_remanescente = float(_dados_ano_ref.get('custo_total_acumulado', 0.0) or 0.0)

            # qty_fim: usar saldo real do CSV (soma direta) para evitar artefatos de arredondamento
            # do CMP tracker; CMP apenas para custo unitário
            qty_fim_raw = saldo_fim_por_corretora[corretora].get(moeda_upper, 0.0)
            qty_fim = max(0.0, round(qty_fim_raw, 10))  # zera ruído de ponto flutuante

            # CMP unitário calculado até 31/12/ano_referencia
            qty_base = qty_txn if qty_txn > 1e-10 else qty_fim
            cmp = (custo_remanescente / qty_base) if qty_base > 1e-10 else 0.0

            # Saldo em 31/12 do ano anterior
            qty_inicio = saldo_inicio_por_corretora[corretora].get(moeda_upper, 0.0)

            # Ignorar moeda zerada sem evento tributável no ano
            # Mostra se: tem saldo em 31/12 OU teve lucro/prejuízo realizado no ano
            if qty_fim <= 0 and lucro_realizado == 0.0:
                continue

            # Para a RF, o valor declarado é o custo de aquisição (CMP × quantidade), não preço de mercado
            is_fiat = moeda_upper in MOEDAS_FIAT_RF
            if is_fiat:
                # Stablecoins: valor = quantidade × taxa USD/BRL (custo de aquisição real)
                cmp_fiat = usd_brl_rate_final if moeda_upper != 'BRL' else 1.0
                valor_fim_brl = qty_fim * cmp_fiat
                valor_inicio_brl = qty_inicio * cmp_fiat
            else:
                # Cripto: valor 31/12/ano_referencia = custo acumulado até essa data (CMP × qty em carteira)
                valor_fim_brl = custo_remanescente
                # Valor 31/12/ano_anterior: CMP acumulado até essa data
                _dados_ano_ant = _res_ano_ant.get('por_moeda', {}).get(moeda_upper, {})
                valor_inicio_brl = float(_dados_ano_ant.get('custo_total_acumulado', 0.0) or 0.0)

            rendimento = valor_fim_brl - valor_inicio_brl

            # Movimentações do período
            mov = transacoes_periodo[
                (transacoes_periodo['Moeda'].str.upper() == moeda_upper) &
                (transacoes_periodo['Corretora'].str.upper() == corretora)
            ]
            compras_moeda = mov[mov['Tipo'].str.contains('Compra', case=False, na=False)]['Investimento'].abs().sum()
            vendas_moeda = mov[mov['Tipo'].str.contains('Venda', case=False, na=False)]['Investimento'].abs().sum()

            discriminacao = f"{qty_fim:.8f} {moeda_upper} ao custo médio ponderado de R$ {cmp:,.2f} negociados pela {corretora.title()}"

            relatorio_moedas.append({
                'Corretora': corretora.title(),
                'Grupo': 8,
                'Código': get_codigo_moeda(moeda_upper),
                'Tipo': get_tipo_moeda(moeda_upper),
                'Localização': _get_localizacao_code(corretora, corretoras_info),
                'Ticker': moeda_upper,
                'Nome': get_nome_moeda(moeda_upper),
                'Autocustódia': 'Sim' if _get_autocustodia(corretora, corretoras_info) else 'Não',
                'CMP (R$)': cmp,
                f'Qtd 31/12/{ano_anterior}': qty_inicio,
                f'Valor 31/12/{ano_anterior} (R$)': valor_inicio_brl,
                f'Qtd 31/12/{ano_referencia}': qty_fim,
                f'Valor 31/12/{ano_referencia} (R$)': valor_fim_brl,
                'Rendimento (R$)': lucro_realizado,
                'Rendimento (%)': ((lucro_realizado / custo_remanescente * 100) if custo_remanescente != 0 else 0),
                'Compras no Período (R$)': compras_moeda,
                'Vendas no Período (R$)': vendas_moeda,
                'Discriminação': discriminacao,
                '_ano_referencia': ano_referencia,
                '_ano_anterior': ano_anterior
            })

    # Calcular totais
    valor_total_inicio = sum(m[f'Valor 31/12/{ano_anterior} (R$)'] for m in relatorio_moedas)
    valor_total_fim = sum(m[f'Valor 31/12/{ano_referencia} (R$)'] for m in relatorio_moedas)
    rendimento_total = sum(m['Rendimento (R$)'] for m in relatorio_moedas)

    return {
        'data_geracao': datetime.now().isoformat(),
        'periodo': str(ano_referencia),
        'declaracao': str(ano_declaracao),
        'data_inicio': f'31/12/{ano_anterior}',
        'data_fim': f'31/12/{ano_referencia}',
        'ano_referencia': ano_referencia,
        'ano_anterior': ano_anterior,
        'corretoras': [c.title() for c in corretoras],
        'localizacao': 'Brasil (Código 105)' if all(m.get('Localização', 137) == 105 for m in relatorio_moedas) else 'Ilhas Cayman (Código 137)',

        # Estatísticas gerais
        'total_moedas': len(relatorio_moedas),
        'total_compras_periodo': total_compras,
        'total_vendas_periodo': total_vendas,
        'total_permutas_periodo': total_permutas,
        'valor_total_inicio': valor_total_inicio,
        'valor_total_fim': valor_total_fim,
        'rendimento_total': rendimento_total,

        # Detalhes por moeda
        'moedas': relatorio_moedas,

        # Resumo executivo
        'resumo': f"""
RELATÓRIO PARA RECEITA FEDERAL - CRIPTOMOEDAS
DECLARAÇÃO {ano_declaracao} (ANO-CALENDÁRIO {ano_referencia})

CORRETORAS: {', '.join([c.title() for c in corretoras])}
LOCALIZAÇÃO: Ilhas Cayman (Código 137)
GRUPO: 8 (Criptomoedas)

PERÍODO: 01/01/{ano_referencia} a 31/12/{ano_referencia}
*Nota: Valores de 31/12/{ano_anterior} calculados com base nas transações até essa data
*Nota: Valores de 31/12/{ano_referencia} baseados no último saldo disponível até {datetime.now().strftime('%d/%m/%Y')}

TOTAL DE CRIPTOMOEDAS DECLARADAS: {len(relatorio_moedas)}
VALOR TOTAL EM 31/12/{ano_anterior}: R$ {valor_total_inicio:,.2f}
VALOR TOTAL EM 31/12/{ano_referencia}: R$ {valor_total_fim:,.2f}
RENDIMENTO TOTAL: R$ {rendimento_total:,.2f}

MOVIMENTAÇÕES NO PERÍODO:
- Compras: R$ {total_compras:,.2f}
- Vendas: R$ {total_vendas:,.2f}
- Permutas: R$ {total_permutas:,.2f}
"""
    }

def exportar_excel(relatorio_dict: Dict, caminho_saida: str = None):
    """Exporta relatório para Excel"""
    import os
    import tempfile

    ano_ref = relatorio_dict.get('ano_referencia', 2026)
    ano_ant = relatorio_dict.get('ano_anterior', ano_ref - 1)

    # Se não especificar caminho, criar arquivo temporário único
    if caminho_saida is None:
        temp_dir = tempfile.gettempdir()
        caminho_saida = os.path.join(temp_dir, f'Receita_Federal_{ano_ref}.xlsx')

    # Se arquivo já existe, adicionar timestamp para tornar único
    if os.path.exists(caminho_saida):
        from datetime import datetime
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        nome_base, extensao = os.path.splitext(caminho_saida)
        caminho_saida = f"{nome_base}_{timestamp}{extensao}"

    moedas_data = relatorio_dict['moedas']
    df = pd.DataFrame(moedas_data)
    
    # Criar Excel no formato exato do Book1.xlsx
    with pd.ExcelWriter(caminho_saida, engine='openpyxl') as writer:
        # Formato exato do Book1.xlsx - uma única aba
        dados_formatados = []

        for moeda in relatorio_dict['moedas']:
            rendimento = moeda['Rendimento (R$)']
            if rendimento > 0:
                texto_rendimento = f"LUCRO R$ {rendimento:,.2f}"
            elif rendimento < 0:
                texto_rendimento = f"PREJUÍZO R$ {abs(rendimento):,.2f}"
            else:
                texto_rendimento = "R$ 0,00"

            linha = {
                'GRUPO': moeda['Grupo'],
                'CODIGO': moeda['Código'],
                'LOCALIZACAO': _localizacao_label(moeda.get('Localização', 137)),
                'CODIGO DA MOEDA': moeda['Ticker'],
                'É AUTOCUSTODIA?': 'SIM' if moeda.get('Autocustódia') == 'Sim' else 'NAO',
                'DISCRIMINACAO ': moeda['Discriminação'],
                f'SITUACAO EM 31/12/{ano_ant}': f"R$ {moeda[f'Valor 31/12/{ano_ant} (R$)']:,.2f}",
                f'SITUACAO EM 31/12/{ano_ref}': f"R$ {moeda[f'Valor 31/12/{ano_ref} (R$)']:,.2f}",
                'Unnamed: 8': None,
                'Lucro OU PREJUIJO': texto_rendimento,
                'Unnamed: 10': None,
                'MOEDA': moeda['Nome']
            }
            dados_formatados.append(linha)

        df_book1 = pd.DataFrame(dados_formatados)
        df_book1.to_excel(writer, sheet_name='Sheet1', index=False)
    
    return caminho_saida

def gerar_relatorios_por_corretora(transacoes_df: pd.DataFrame, usd_brl_rate_final: float = 5.0, precos_atuais: Dict = None, stakings_df: pd.DataFrame = None, ano_referencia: int = None, corretoras_info: list = None) -> Dict[str, Dict]:
    """
    Gera relatórios separados para cada corretora encontrada nas transações.

    Args:
        transacoes_df: DataFrame com as transações
        usd_brl_rate_final: Taxa USD/BRL no final do período
        precos_atuais: Dicionário com preços atuais personalizados

    Returns:
        Dict com chave sendo o nome da corretora e valor sendo o relatório completo
    """
    if precos_atuais is None:
        precos_atuais = {}

    # Obter todas as corretoras únicas
    corretoras = transacoes_df['Corretora'].fillna('Binance').str.upper().unique()

    relatorios = {}
    for corretora in corretoras:
        try:
            relatorio = gerar_relatorio_receita_federal(
                transacoes_df,
                usd_brl_rate_final,
                precos_atuais,
                corretora_filtro=corretora,
                stakings_df=stakings_df,
                ano_referencia=ano_referencia,
                corretoras_info=corretoras_info
            )
            if 'erro' not in relatorio:
                relatorios[corretora.title()] = relatorio
        except Exception as e:
            print(f"Erro ao gerar relatório para {corretora}: {e}")
            continue

    return relatorios

CORRECAO_TAXAS_A_PARTIR_DE = pd.Timestamp("2026-11-06")
_BNB_LEGACY_FEE_FIX = {
    "timestamp": "2025-10-26 20:44",
    "asset": "BNB",
    "fee_currency": "USDT",
    "fee_quantity": 0.183448,
}


def _aplicar_correcao_taxa(row):
    operation_date = pd.Timestamp(row["Data"])
    if operation_date >= CORRECAO_TAXAS_A_PARTIR_DE:
        return True

    legacy = _BNB_LEGACY_FEE_FIX
    return (
        operation_date.strftime("%Y-%m-%d %H:%M") == legacy["timestamp"]
        and str(row.get("Moeda", "")).strip().upper() == legacy["asset"]
        and str(row.get("Tipo", "")).strip() == "Permuta - Entrada"
        and str(row.get("Taxa Moeda", "")).strip().upper() == legacy["fee_currency"]
        and abs(float(row.get("Taxa Quantidade", 0) or 0) - legacy["fee_quantity"]) < 1e-12
    )


def _taxa_brl_corrigida(row, moeda, preco):
    taxa_quantidade = abs(float(row.get("Taxa Quantidade", 0) or 0))
    taxa_moeda = str(row.get("Taxa Moeda", "") or "").strip().upper()
    moeda = str(moeda).strip().upper()
    if taxa_quantidade <= 0 or not taxa_moeda:
        return 0.0
    taxa_brl_direto = pd.to_numeric(row.get("Taxa (R$)", 0), errors="coerce")
    if pd.notna(taxa_brl_direto) and taxa_brl_direto > 0:
        return float(taxa_brl_direto)
    if taxa_moeda == moeda:
        return taxa_quantidade * abs(float(preco or 0))
    if taxa_moeda == "BRL":
        return taxa_quantidade

    from utils.gcap_nacional import _crypto_usd_price_at, _ptax_usd_brl

    operation_date = pd.Timestamp(row["Data"])
    ptax = _ptax_usd_brl(operation_date)
    if taxa_moeda in {"USD", "USDT", "USDC", "BUSD", "TUSD", "FDUSD"}:
        return taxa_quantidade * ptax
    return taxa_quantidade * _crypto_usd_price_at(taxa_moeda, operation_date) * ptax


def _taxa_brl_para_operacao(row, moeda, preco):
    taxa_quantidade = abs(float(row.get("Taxa Quantidade", 0) or 0))
    if not taxa_quantidade:
        return 0.0
    if _aplicar_correcao_taxa(row):
        return _taxa_brl_corrigida(row, moeda, preco)
    return abs(taxa_quantidade * float(preco or 0))


def padronizar_transacoes_para_calculo_lucro(transacoes_df: pd.DataFrame, corretora: str = "Binance", stakings_df: pd.DataFrame = None) -> List[Dict]:
    """
    Padroniza transações para cálculo de lucro seguindo checklist técnico.
    Converte dados brutos em formato padronizado para integração com outros programas.

    Args:
        transacoes_df: DataFrame com transações brutas
        corretora: Nome da corretora para filtrar (default: "Binance")

    Returns:
        Lista de dicionários com transações padronizadas
    """
    # Filtrar apenas transações da corretora especificada
    df = transacoes_df[transacoes_df['Corretora'].str.upper() == corretora.upper()].copy()

    # Converter data para datetime e ordenar cronologicamente
    df['Data'] = pd.to_datetime(df['Data'], format='%d/%m/%Y %H:%M')
    df = df.sort_values('Data').reset_index(drop=True)

    transacoes_padronizadas = []
    permuta_grupos = {}  # Para agrupar permutas pelo timestamp
    venda_grupos = {}   # Para agrupar vendas (schema 2 linhas) pelo timestamp

    # Primeiro passo: identificar e agrupar permutas e vendas (schema 2 linhas)
    for idx, row in df.iterrows():
        timestamp = row['Data'].isoformat()
        tipo = str(row['Tipo'])

        if 'Permuta' in tipo:
            taxa_moeda = str(row.get('Taxa Moeda', '') or '')
            base_key = f"{timestamp}_{taxa_moeda}"
            if 'Saída' in tipo:
                # Encontrar slot livre para esta saída
                counter = 0
                while True:
                    chave_permuta = f"{base_key}_{counter}"
                    if chave_permuta not in permuta_grupos:
                        permuta_grupos[chave_permuta] = {'saida': row, 'entrada': None}
                        break
                    elif permuta_grupos[chave_permuta]['saida'] is None:
                        permuta_grupos[chave_permuta]['saida'] = row
                        break
                    counter += 1
            elif 'Entrada' in tipo:
                # Parear com a primeira saída que ainda não tem entrada
                counter = 0
                while True:
                    chave_permuta = f"{base_key}_{counter}"
                    if chave_permuta not in permuta_grupos:
                        permuta_grupos[chave_permuta] = {'saida': None, 'entrada': row}
                        break
                    elif permuta_grupos[chave_permuta]['entrada'] is None:
                        permuta_grupos[chave_permuta]['entrada'] = row
                        break
                    counter += 1

        elif tipo.startswith('Venda -'):
            if timestamp not in venda_grupos:
                venda_grupos[timestamp] = {'saida': None, 'entrada': None}
            if 'Saída' in tipo:
                venda_grupos[timestamp]['saida'] = row
            elif 'Entrada' in tipo:
                venda_grupos[timestamp]['entrada'] = row

    # Segundo passo: processar transações normais e permutas
    for idx, row in df.iterrows():
        timestamp = row['Data'].isoformat()
        tipo = row['Tipo']
        moeda = row['Moeda']
        quantidade = row['Quantidade']
        preco = row['Preço']
        investimento = row['Investimento']
        taxa_quantidade = row['Taxa Quantidade']

        # Pular permutas e vendas (schema 2 linhas) - serão processadas separadamente
        if 'Permuta' in tipo or str(tipo).startswith('Venda -'):
            continue

        # Processar compras normais
        if tipo == 'Compra':
            transacao = {
                'timestamp': timestamp,
                'transaction_type': 'BUY',
                'pair': f"{moeda}/BRL",
                'amount': abs(quantidade),
                'price_unit_brl': abs(preco),
                'fee_brl': _taxa_brl_para_operacao(row, moeda, preco),
                'total_brl': abs(investimento),
                'description': f"Compra de {abs(quantidade)} {moeda} por R$ {abs(investimento):.2f}"
            }
            transacoes_padronizadas.append(transacao)

        # Processar saldo pré-existente (custo zero — declaração de saldo inicial)
        elif tipo == 'Entrada Inicial':
            transacao = {
                'timestamp': timestamp,
                'transaction_type': 'BUY',
                'pair': f"{moeda}/BRL",
                'amount': abs(quantidade),
                'price_unit_brl': abs(preco) if preco > 0 else 0.0,
                'fee_brl': 0.0,
                'total_brl': abs(investimento) if investimento > 0 else 0.0,
                'description': f"Saldo pré-existente: {abs(quantidade)} {moeda}"
            }
            transacoes_padronizadas.append(transacao)

        elif tipo == 'Ajuste de Saldo':
            transacao = {
                'timestamp': timestamp,
                'transaction_type': 'BUY',
                'pair': f"{moeda}/BRL",
                'amount': abs(quantidade),
                'price_unit_brl': 0.0,
                'fee_brl': 0.0,
                'total_brl': abs(investimento) if investimento > 0 else 0.0,
                'description': f"Ajuste de saldo: {abs(quantidade)} {moeda}"
            }
            transacoes_padronizadas.append(transacao)

        # Processar vendas normais
        elif tipo == 'Venda':
            transacao = {
                'timestamp': timestamp,
                'transaction_type': 'SELL',
                'pair': f"{moeda}/BRL",
                'amount': abs(quantidade),
                'price_unit_brl': abs(preco),
                'fee_brl': _taxa_brl_para_operacao(row, moeda, preco),
                'total_brl': abs(investimento),
                'description': f"Venda de {abs(quantidade)} {moeda} por R$ {abs(investimento):.2f}"
            }
            transacoes_padronizadas.append(transacao)

        # Processar saída de moeda usada como pagamento em compra (ex: comprou ETH pagando com SOL)
        elif tipo == 'Compra - Saída':
            moeda_upper = str(moeda).upper()
            FIAT = {'BRL', 'USD', 'EUR'}
            if moeda_upper not in FIAT and quantidade < 0:
                transacao = {
                    'timestamp': timestamp,
                    'transaction_type': 'SELL',
                    'pair': f"{moeda}/BRL",
                    'amount': abs(quantidade),
                    'price_unit_brl': abs(preco),
                    'fee_brl': 0.0,
                    'total_brl': abs(investimento),
                    'description': f"Saída de {abs(quantidade)} {moeda} como pagamento em compra"
                }
                transacoes_padronizadas.append(transacao)

        # Processar retiradas (saída de moeda — baixa custo, gera evento de venda para IR)
        elif tipo == 'Retirada':
            moeda_upper = str(moeda).upper()
            FIAT = {'BRL', 'USD', 'EUR'}
            if moeda_upper not in FIAT and quantidade < 0:
                transacao = {
                    'timestamp': timestamp,
                    'transaction_type': 'SELL',
                    'pair': f"{moeda}/BRL",
                    'amount': abs(quantidade),
                    'price_unit_brl': abs(preco) if preco > 0 else 0.0,
                    'fee_brl': 0.0,
                    'total_brl': abs(investimento) if investimento else 0.0,
                    'description': f"Retirada de {abs(quantidade)} {moeda}"
                }
                transacoes_padronizadas.append(transacao)

        # Processar transferências (considerar como movimentação neutra - não gera lucro/prejuízo)
        elif tipo == 'Transferência':
            # Calcular fee_brl da transferência
            fee_brl = _taxa_brl_para_operacao(row, moeda, preco)
            
            if quantidade > 0:  # Entrada - carrega o custo da origem
                transacao = {
                    'timestamp': timestamp,
                    'transaction_type': 'TRANSFER_IN',  # Tipo especial - não gera lucro/prejuízo
                    'pair': f"{moeda}/BRL",
                    'amount': abs(quantidade),
                    'price_unit_brl': abs(investimento / quantidade) if quantidade != 0 else 0.0,  # Preço unitário = custo/qtd
                    'fee_brl': fee_brl,
                    'total_brl': abs(investimento),  # ← CUSTO TRANSFERIDO (para cálculo de CMP)
                    'description': f"Transferência entrada de {abs(quantidade)} {moeda} (custo: R$ {abs(investimento):.2f})"
                }
                transacoes_padronizadas.append(transacao)
            else:  # Saída - remove do saldo sem gerar receita
                transacao = {
                    'timestamp': timestamp,
                    'transaction_type': 'TRANSFER_OUT',  # Tipo especial - não gera lucro/prejuízo
                    'pair': f"{moeda}/BRL",
                    'amount': abs(quantidade),
                    'price_unit_brl': 0.0,
                    'fee_brl': fee_brl,
                    'total_brl': abs(investimento),  # Custo que sai (para reduzir custo total proporcionalmente)
                    'description': f"Transferência saída de {abs(quantidade)} {moeda} (custo removido: R$ {abs(investimento):.2f})"
                }
                transacoes_padronizadas.append(transacao)

    # Terceiro passo: processar permutas agrupadas
    for timestamp, grupo in permuta_grupos.items():
        saida = grupo['saida']
        entrada = grupo['entrada']

        if saida is None or entrada is None:
            continue  # Permuta incompleta, pular

        # Moeda de saída
        moeda_saida = saida['Moeda']
        quantidade_saida = abs(saida['Quantidade'])
        preco_saida = abs(saida['Preço'])

        # Moeda de entrada
        moeda_entrada = entrada['Moeda']
        quantidade_entrada = abs(entrada['Quantidade'])
        preco_entrada = abs(entrada['Preço'])

        # Valor de cada leg usa seu próprio Investimento (não o max)
        valor_saida = abs(float(saida['Investimento'] or 0.0)) or abs(quantidade_saida * preco_saida)
        valor_entrada = abs(float(entrada['Investimento'] or 0.0)) or abs(quantidade_entrada * preco_entrada)

        # Taxa da permuta - suporta taxa em moeda diferente (ex: taxa em BNB para permuta SOL->ETH)
        def calcular_taxa_brl(row, preco_moeda):
            taxa_qtd = abs(row['Taxa Quantidade'] or 0.0)
            taxa_moeda = str(row.get('Taxa Moeda', '') or '').upper()
            
            if taxa_qtd == 0:
                return 0.0
            if _aplicar_correcao_taxa(row):
                return _taxa_brl_corrigida(row, row['Moeda'], preco_moeda)
            
            # Se taxa é na mesma moeda da transação, usar preço direto
            if taxa_moeda == row['Moeda']:
                return taxa_qtd * preco_moeda
            
            # Se taxa é em BRL, já está em BRL
            if taxa_moeda == 'BRL':
                return taxa_qtd
            
            # Se taxa é em stablecoin USD, converter pela PTAX da data
            if taxa_moeda in ['USDT', 'USDC', 'BUSD']:
                ptax = abs(row.get('Preço', 0.0) or 0.0)
                if ptax <= 0:
                    ptax = 5.0  # fallback
                return taxa_qtd * ptax
            
            # Para outras moedas (BNB, etc): buscar preço no CSV (campo Taxa R$) ou fallback
            taxa_brl_direto = abs(row.get('Taxa (R$)', 0.0) or 0.0)
            if taxa_brl_direto > 0:
                return taxa_brl_direto
            
            # Fallback: sem preço disponível, retorna 0 (melhor do que valor incorreto)
            return 0.0
        
        taxa_saida = calcular_taxa_brl(saida, preco_saida)
        taxa_entrada = calcular_taxa_brl(entrada, preco_entrada)
        taxa_total = taxa_saida + taxa_entrada

        # Preços unitários em BRL para cada leg
        preco_unitario_saida_brl = valor_saida / quantidade_saida if quantidade_saida else 0.0
        preco_unitario_entrada_brl = valor_entrada / quantidade_entrada if quantidade_entrada else 0.0

        # 1. Venda da moeda de saída — usa Investimento da leg de saída
        # NOTA: Para permutas, a taxa já está embutida no valor de entrada/saída informado pelo usuário
        # Não adicionamos taxa separadamente para evitar dupla cobrança
        venda = {
            'timestamp': timestamp,
            'transaction_type': 'SELL',
            'pair': f"{moeda_saida}/BRL",
            'amount': quantidade_saida,
            'price_unit_brl': preco_unitario_saida_brl,
            'fee_brl': 0.0,  # Taxa já está no valor informado
            'total_brl': valor_saida,
            'description': f"Permuta: venda de {quantidade_saida} {moeda_saida} por R$ {valor_saida:.2f}"
        }
        transacoes_padronizadas.append(venda)

        # 2. Compra da moeda de entrada — usa Investimento da leg de entrada
        # Se a taxa é em moeda DIFERENTE da moeda recebida (externa), adicionar ao custo
        # Se a taxa é na mesma moeda recebida, o usuário já entrou a quantidade líquida → não adicionar
        taxa_moeda_entrada = str(entrada.get('Taxa Moeda', '') or '').upper()
        moeda_entrada_upper_local = str(moeda_entrada).upper()
        if taxa_moeda_entrada and taxa_moeda_entrada != moeda_entrada_upper_local:
            fee_brl_compra = calcular_taxa_brl(entrada, preco_unitario_entrada_brl)
        else:
            fee_brl_compra = 0.0

        compra = {
            'timestamp': timestamp,
            'transaction_type': 'BUY',
            'pair': f"{moeda_entrada}/BRL",
            'amount': quantidade_entrada,
            'price_unit_brl': preco_unitario_entrada_brl,
            'fee_brl': fee_brl_compra,
            'total_brl': (
                valor_entrada
                if _aplicar_correcao_taxa(entrada)
                else valor_entrada + fee_brl_compra
            ),
            'description': f"Permuta: compra de {quantidade_entrada} {moeda_entrada} por R$ {valor_entrada:.2f}" + (f" + taxa R$ {fee_brl_compra:.2f}" if fee_brl_compra > 0 else "")
        }
        transacoes_padronizadas.append(compra)

    # Quarto passo: processar vendas agrupadas (schema 2 linhas: Venda - Saída / Venda - Entrada)
    for timestamp, grupo in venda_grupos.items():
        saida = grupo['saida']
        entrada = grupo['entrada']

        if saida is None or entrada is None:
            continue

        moeda_vendida = saida['Moeda']
        quantidade_vendida = abs(saida['Quantidade'])
        preco_saida = abs(saida['Preço'])
        preco_entrada = abs(entrada['Preço'])

        valor_recebido = abs(float(entrada['Investimento'] or 0.0)) or abs(float(saida['Investimento'] or 0.0)) or abs(quantidade_vendida * preco_saida)

        if _aplicar_correcao_taxa(saida) or _aplicar_correcao_taxa(entrada):
            taxa_total = 0.0
            fees_seen = set()
            for fee_row, fee_price in ((saida, preco_saida), (entrada, preco_entrada)):
                fee_currency = str(fee_row.get('Taxa Moeda', '') or '').strip().upper()
                fee_quantity = abs(float(fee_row.get('Taxa Quantidade', 0) or 0))
                fee_key = (fee_currency, round(fee_quantity, 12))
                if fee_quantity and fee_key not in fees_seen:
                    taxa_total += _taxa_brl_corrigida(
                        fee_row, fee_row['Moeda'], fee_price
                    )
                    fees_seen.add(fee_key)
        else:
            taxa_total = abs(saida['Taxa Quantidade'] * preco_saida) + abs(entrada['Taxa Quantidade'] * preco_entrada)
        preco_unitario_brl = valor_recebido / quantidade_vendida if quantidade_vendida else 0.0

        venda = {
            'timestamp': timestamp,
            'transaction_type': 'SELL',
            'pair': f"{moeda_vendida}/BRL",
            'amount': quantidade_vendida,
            'price_unit_brl': preco_unitario_brl,
            'fee_brl': taxa_total,
            'total_brl': valor_recebido,
            'description': f"Venda: {quantidade_vendida} {moeda_vendida} por R$ {valor_recebido:.2f}"
        }
        transacoes_padronizadas.append(venda)

    # Quinto passo: injetar staking como BUY a custo zero
    # Apenas o staking recebido NESTA corretora é injetado.
    # Transferências entre corretoras já carregam o custo (zero) implicitamente via CSV.
    if stakings_df is not None and not stakings_df.empty:
        _sk = stakings_df.copy()
        _sk = _sk[_sk['corretora'].fillna('Binance').str.strip().str.upper() == corretora.upper()]
        for _, sk_row in _sk.iterrows():
            sk_data = pd.to_datetime(sk_row['data'], errors='coerce')
            if pd.isna(sk_data):
                continue
            sk_moeda = str(sk_row['moeda']).upper()
            sk_qtd = float(sk_row.get('quantidade', 0) or 0)
            if sk_qtd <= 0:
                continue
            transacoes_padronizadas.append({
                'timestamp': sk_data.isoformat(),
                'transaction_type': 'BUY',
                'pair': f"{sk_moeda}/BRL",
                'amount': sk_qtd,
                'price_unit_brl': 0.0,
                'fee_brl': 0.0,
                'total_brl': 0.0,
                'description': f"Staking: {sk_qtd:.8f} {sk_moeda} (custo R$ 0,00)"
            })

    # Sexto passo: ordenar todas as transações por timestamp
    # Truncar a 19 chars para ignorar sufixos de permuta (ex: _PUMP_0) e
    # garantir que BUY/TRANSFER_IN venham antes de SELL/TRANSFER_OUT no mesmo instante
    _TIPO_ORDEM = {'BUY': 0, 'TRANSFER_IN': 0, 'SELL': 1, 'TRANSFER_OUT': 1}
    transacoes_padronizadas.sort(key=lambda x: (
        str(x.get('timestamp', ''))[:19],
        _TIPO_ORDEM.get(x.get('transaction_type', ''), 1)
    ))

    return transacoes_padronizadas

def validar_dados_padronizados(transacoes_padronizadas: List[Dict]) -> Dict:
    """
    Valida dados padronizados seguindo o checklist técnico.
    Retorna relatório de validação com alertas e erros.

    Args:
        transacoes_padronizadas: Lista de transações padronizadas

    Returns:
        Dict com relatório de validação
    """
    validacao = {
        'total_transacoes': len(transacoes_padronizadas),
        'erros': [],
        'alertas': [],
        'estatisticas': {}
    }

    # 1. Verificar ordenação cronológica
    timestamps = [t['timestamp'] for t in transacoes_padronizadas]
    if timestamps != sorted(timestamps):
        validacao['erros'].append("Transações não estão ordenadas cronologicamente")

    # 2. Verificar campos obrigatórios
    campos_obrigatorios = ['timestamp', 'transaction_type', 'pair', 'amount', 'price_unit_brl', 'fee_brl', 'total_brl']
    for i, transacao in enumerate(transacoes_padronizadas):
        for campo in campos_obrigatorios:
            if campo not in transacao:
                validacao['erros'].append(f"Transação {i+1}: campo obrigatório '{campo}' ausente")

    # 3. Verificar tipos de transação válidos
    tipos_validos = ['BUY', 'SELL', 'SWAP_IN', 'SWAP_OUT', 'FEE', 'TRANSFER_IN', 'TRANSFER_OUT']
    for i, transacao in enumerate(transacoes_padronizadas):
        if transacao.get('transaction_type') not in tipos_validos:
            validacao['erros'].append(f"Transação {i+1}: tipo '{transacao.get('transaction_type')}' inválido")

    # 4. Verificar saldos negativos (simulação básica)
    saldos = {}
    for transacao in transacoes_padronizadas:
        tipo = transacao['transaction_type']
        pair = transacao['pair']
        amount = transacao['amount']

        if pair not in saldos:
            saldos[pair] = 0.0

        if tipo == 'BUY':
            saldos[pair] += amount
        elif tipo == 'SELL':
            if saldos[pair] < amount:
                validacao['alertas'].append(f"Saldo insuficiente para venda: {pair} tem {saldos[pair]:.8f}, tentando vender {amount:.8f}")
            saldos[pair] -= amount
        elif tipo == 'TRANSFER_OUT':
            saldos[pair] -= amount

    # 5. Estatísticas
    tipos_count = {}
    for transacao in transacoes_padronizadas:
        tipo = transacao['transaction_type']
        tipos_count[tipo] = tipos_count.get(tipo, 0) + 1

    validacao['estatisticas'] = {
        'tipos_transacao': tipos_count,
        'periodo': {
            'inicio': min(timestamps) if timestamps else None,
            'fim': max(timestamps) if timestamps else None
        },
        'saldos_finais': saldos
    }

    return validacao

def exportar_dados_padronizados_json(transacoes_padronizadas: List[Dict], caminho_saida: str = None) -> str:
    """
    Exporta dados padronizados em formato JSON para integração com outros programas.

    Args:
        transacoes_padronizadas: Lista de transações padronizadas
        caminho_saida: Caminho do arquivo (se None, cria arquivo temporário)

    Returns:
        Caminho do arquivo JSON criado
    """
    import json
    import os
    import tempfile

    if caminho_saida is None:
        temp_dir = tempfile.gettempdir()
        caminho_saida = os.path.join(temp_dir, 'transacoes_padronizadas.json')

    # Estrutura do JSON
    dados_json = {
        'metadata': {
            'data_geracao': datetime.now().isoformat(),
            'total_transacoes': len(transacoes_padronizadas),
            'fonte': 'Binance',
            'moeda_base': 'BRL',
            'formato': 'padronizado_para_calculo_lucro',
            'versao': '1.0'
        },
        'transacoes': transacoes_padronizadas
    }

    # Salvar como JSON
    with open(caminho_saida, 'w', encoding='utf-8') as f:
        json.dump(dados_json, f, indent=2, ensure_ascii=False)

    return caminho_saida

def exportar_pdf(relatorio_dict: Dict, caminho_saida: str = 'Receita_Federal_2026.pdf'):
    """Exporta relatório para PDF (requer reportlab)"""
    try:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        
        # Criar documento
        doc = SimpleDocTemplate(caminho_saida, pagesize=landscape(A4), topMargin=0.5*inch, bottomMargin=0.5*inch)
        elements = []
        styles = getSampleStyleSheet()
        
        # Título
        title_style = ParagraphStyle(
            'CustomTitle',
            parent=styles['Heading1'],
            fontSize=16,
            textColor=colors.HexColor('#1f4788'),
            spaceAfter=0.3*inch,
            alignment=1  # Center
        )
        elements.append(Paragraph('Declaração de Criptomoedas - Receita Federal 2027', title_style))
        elements.append(Spacer(1, 0.1*inch))
        
        # Resumo
        summary_style = ParagraphStyle(
            'Summary',
            parent=styles['Normal'],
            fontSize=10,
            spaceAfter=0.2*inch,
        )
        summary_text = f"""
        <b>Período:</b> {relatorio_dict['periodo']} | 
        <b>Total de Moedas:</b> {relatorio_dict['total_moedas']} | 
        <b>Valor Total 31/12/2025:</b> R$ {relatorio_dict['valor_total_inicio']:,.2f} | 
        <b>Valor Total 31/12/2026:</b> R$ {relatorio_dict['valor_total_fim']:,.2f} | 
        <b>Rendimento:</b> R$ {relatorio_dict['rendimento_total']:,.2f}
        """
        elements.append(Paragraph(summary_text, summary_style))
        elements.append(Spacer(1, 0.2*inch))
        
        # Tabela de moedas
        moedas_data = relatorio_dict['moedas']
        data = [['Ticker', 'Tipo', 'Código', 'CMP (R$)', 'Qtd 31/12/2025', 'Valor 31/12/2025', 'Qtd 31/12/2026', 'Valor 31/12/2026', 'Rendimento (R$)', 'Rendimento (%)']]
        
        for moeda in moedas_data:
            data.append([
                moeda['Ticker'],
                moeda['Tipo'],
                str(moeda['Código']),
                f"R$ {moeda['CMP (R$)']:,.2f}",
                f"{moeda['Qtd 31/12/2025']:.8f}",
                f"R$ {moeda['Valor 31/12/2025 (R$)']:,.2f}",
                f"{moeda['Qtd 31/12/2026']:.8f}",
                f"R$ {moeda['Valor 31/12/2026 (R$)']:,.2f}",
                f"R$ {moeda['Rendimento (R$)']:,.2f}",
                f"{moeda['Rendimento (%)']:.2f}%",
            ])
        
        table = Table(data, colWidths=[0.7*inch]*10)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f4788')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
            ('BACKGROUND', (0, 1), (-1, -1), colors.beige),
            ('GRID', (0, 0), (-1, -1), 1, colors.black),
            ('FONTSIZE', (0, 1), (-1, -1), 8),
        ]))
        
        elements.append(table)
        
        # Gerar PDF
        doc.build(elements)
        return caminho_saida
        
    except ImportError:
        return None  # reportlab não instalado
