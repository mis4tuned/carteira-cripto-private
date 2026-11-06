"""
Módulo de Staking e Rendimentos para IR
Calcula declarações de staking para IN1888 (mensal) e DIRPF (anual)
"""

import pandas as pd
from datetime import datetime, timedelta
from typing import Dict, List, Tuple
import requests
import json
from utils.analise_fiscal import get_limite_in1888
import os

# ===== BUSCAR PTAX DO BANCO CENTRAL =====
def obter_ptax_bcb(data: datetime) -> float:
    """
    Obtém a cotação PTAX de venda do Banco Central do Brasil para uma data específica.

    Args:
        data: datetime object da data desejada

    Returns:
        float: Cotação PTAX de venda (USD/BRL) ou None se não encontrado
    """
    try:
        # Formatar data: DDMMYYYY
        data_str = data.strftime("%d%m%Y")

        # API do Banco Central: https://www.bcb.gov.br/
        url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.10813/dados?formato=json&data_inicio={data_str}&data_fim={data_str}"

        response = requests.get(url, timeout=5)

        if response.status_code == 200:
            dados = response.json()
            if dados and len(dados) > 0:
                # A resposta vem no formato: [{"data": "01/01/2026", "valor": "5.1234"}]
                return float(dados[0]['valor'])
    except Exception as e:
        print(f"Erro ao buscar PTAX BCB: {e}")

    return None

def obter_ptax_alternativo(data: datetime) -> float:
    """
    Busca PTAX usando APIs alternativas quando a do BCB não tem dados.

    Args:
        data: datetime object da data desejada

    Returns:
        float: Cotação PTAX aproximada ou None
    """
    try:
        # 1. Tentar AwesomeAPI (dados em tempo real)
        url = "https://economia.awesomeapi.com.br/json/last/USD-BRL"
        response = requests.get(url, timeout=5)

        if response.status_code == 200:
            dados = response.json()
            if 'USDBRL' in dados:
                return float(dados['USDBRL']['bid'])  # Usar o valor de compra

    except Exception as e:
        print(f"Erro ao buscar PTAX AwesomeAPI: {e}")

    try:
        # 2. Tentar API do Banco Central com série diferente (PTAX compra)
        data_str = data.strftime("%d%m%Y")
        url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.1/dados?formato=json&data_inicio={data_str}&data_fim={data_str}"

        response = requests.get(url, timeout=5)

        if response.status_code == 200:
            dados = response.json()
            if dados and len(dados) > 0:
                return float(dados[0]['valor'])

    except Exception as e:
        print(f"Erro ao buscar PTAX BCB alternativo: {e}")

    try:
        # 3. Tentar dados históricos mais recentes disponíveis
        # Buscar os últimos 7 dias para encontrar uma cotação próxima
        for dias_atras in range(1, 8):
            data_anterior = data - timedelta(days=dias_atras)
            data_str = data_anterior.strftime("%d%m%Y")
            url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.10813/dados?formato=json&data_inicio={data_str}&data_fim={data_str}"

            response = requests.get(url, timeout=5)
            if response.status_code == 200:
                dados = response.json()
                if dados and len(dados) > 0:
                    valor = float(dados[0]['valor'])
                    print(f"Usando PTAX de {dias_atras} dia(s) atrás: {valor}")
                    return valor

    except Exception as e:
        print(f"Erro ao buscar PTAX histórico: {e}")

    return None

# ===== CACHE DE PTAX PARA PERFORMANCE =====
def carregar_cache_ptax() -> Dict:
    """Carrega cache de PTAX do arquivo JSON"""
    cache_file = os.path.join(os.path.dirname(__file__), 'ptax_cache.json')
    if os.path.exists(cache_file):
        try:
            with open(cache_file, 'r') as f:
                return json.load(f)
        except:
            return {}
    return {}

def salvar_cache_ptax(cache: Dict):
    """Salva cache de PTAX no arquivo JSON"""
    cache_file = os.path.join(os.path.dirname(__file__), 'ptax_cache.json')
    try:
        with open(cache_file, 'w') as f:
            json.dump(cache, f, indent=2)
    except:
        pass

def obter_ptax_com_cache(data: datetime) -> float:
    """Obtém PTAX usando cache para evitar múltiplas requisições"""
    cache = carregar_cache_ptax()
    data_str = data.strftime("%d/%m/%Y")
    
    if data_str in cache:
        return float(cache[data_str])
    
    # Tentar API principal do BCB
    ptax = obter_ptax_bcb(data)
    
    # Se não encontrou, tentar alternativas
    if ptax is None:
        ptax = obter_ptax_alternativo(data)
        if ptax:
            print(f"PTAX obtida via API alternativa: {ptax}")
    
    if ptax:
        cache[data_str] = ptax
        salvar_cache_ptax(cache)
        return ptax
    
    return None

# ===== PROCESSAMENTO DE ARQUIVO BINANCE AIRDROP =====
def processar_arquivo_binance_airdrop(file_path: str) -> Tuple[pd.DataFrame, str]:
    """
    Processa arquivo Excel do Binance e filtra apenas Earn - Airdrop Distribution
    Retorna DataFrame com colunas: data, moeda, quantidade, preco_usd, valor_brl
    
    Args:
        file_path: caminho do arquivo Excel
        
    Returns:
        Tuple[pd.DataFrame, str]: (DataFrame processado, mensagem de status)
    """
    try:
        # Nomes das colunas conforme estrutura do arquivo Binance
        column_names = ["col0", "col1", "User ID", "Time", "col4", "Account", "Operation", "col7", "Coin", "Change", "col10", "Remark"]
        
        # Ler arquivo pulando cabeçalhos (9 linhas iniciais)
        df = pd.read_excel(file_path, skiprows=9, names=column_names, header=None)
        
        # Filtrar apenas Earn - Airdrop Distribution
        df_filtered = df[df["Operation"] == "Earn - Airdrop Distribution"].copy()
        
        if len(df_filtered) == 0:
            return None, "❌ Nenhuma transação 'Earn - Airdrop Distribution' encontrada no arquivo."
        
        # Selecionar colunas de interesse
        result = df_filtered[["Time", "Coin", "Change"]].copy()
        result.columns = ["data", "moeda", "quantidade"]
        
        # Converter tipos
        result["data"] = pd.to_datetime(result["data"], format="%y-%m-%d %H:%M:%S", errors="coerce")
        result["quantidade"] = pd.to_numeric(result["quantidade"], errors="coerce")
        
        # Remover linhas com dados inválidos
        result = result.dropna()
        
        if len(result) == 0:
            return None, "❌ Nenhum dado válido encontrado após limpeza."
        
        # Normalizar moeda para UPPERCASE
        result["moeda"] = result["moeda"].str.upper()
        
        return result, f"✅ {len(result)} transações de airdrop encontradas e limpas com sucesso!"
        
    except Exception as e:
        return None, f"❌ Erro ao processar arquivo: {str(e)}"

def processar_arquivo_binance_soft_staking(file_path: str) -> Tuple[pd.DataFrame, str]:
    """
    Processa arquivo Excel do Binance Simple Earn – Soft Staking History.
    Formato: colunas Time, Coin, Amount, Average Spot Holding (header na linha 9).
    
    Returns:
        Tuple[pd.DataFrame, str]: (DataFrame com data/moeda/quantidade, mensagem de status)
    """
    try:
        df_raw = pd.read_excel(file_path, header=None)
        
        # Mapa de nomes de colunas (inglês / português)
        COL_MAP = {
            'Time': ['Time', 'Tempo'],
            'Coin': ['Coin', 'Moeda'],
            'Amount': ['Amount', 'Quantidade'],
        }

        # Localizar linha do header
        header_row = None
        header_names = {}  # nome canônico → nome real no Excel
        for i, row in df_raw.iterrows():
            vals = [str(v).strip() for v in row.values]
            found = {}
            for canonical, aliases in COL_MAP.items():
                for alias in aliases:
                    if alias in vals:
                        found[canonical] = alias
                        break
            if 'Time' in found and 'Coin' in found and 'Amount' in found:
                header_row = i
                header_names = found
                break

        if header_row is None:
            return None, "❌ Formato não reconhecido: colunas Time/Coin/Amount não encontradas."

        real_cols = [header_names['Time'], header_names['Coin'], header_names['Amount']]
        df = pd.read_excel(file_path, skiprows=header_row)
        df = df[real_cols].dropna(subset=real_cols)
        df.columns = ['data', 'moeda', 'quantidade']
        
        df['data'] = pd.to_datetime(df['data'], errors='coerce')
        df['quantidade'] = pd.to_numeric(df['quantidade'], errors='coerce')
        df = df.dropna()
        df['moeda'] = df['moeda'].str.upper().str.strip()
        df = df[df['quantidade'] > 0].reset_index(drop=True)
        
        if len(df) == 0:
            return None, "❌ Nenhum dado válido encontrado após limpeza."
        
        moedas = df['moeda'].unique().tolist()
        return df, f"✅ {len(df)} recompensas de Soft Staking encontradas ({', '.join(moedas)}) — período {df['data'].min().strftime('%d/%m/%Y')} a {df['data'].max().strftime('%d/%m/%Y')}"
    
    except Exception as e:
        return None, f"❌ Erro ao processar arquivo: {str(e)}"


def processar_airdrops_com_calculos(df_airdrops: pd.DataFrame, get_crypto_price_func, progress_callback=None, status_callback=None) -> Tuple[pd.DataFrame, List[str]]:
    """
    Processa cada airdrop individualmente, buscando preço USD e calculando valor em BRL.
    
    Args:
        df_airdrops: DataFrame com colunas: data, moeda, quantidade
        get_crypto_price_func: Função que retorna preço USD da cripto em uma data (mesma do app.py)
        progress_callback: Função opcional para atualizar barra de progresso (recebe valor 0-1)
        status_callback: Função opcional para atualizar texto de status
        
    Returns:
        Tuple[pd.DataFrame, List[str]]: (DataFrame completo com cálculos, lista de mensagens de processamento)
    """
    mensagens = []
    dados_processados = []
    total_linhas = len(df_airdrops)
    
    for idx, row in df_airdrops.iterrows():
        try:
            # Atualizar progresso
            if progress_callback:
                progresso = (idx + 1) / total_linhas
                progress_callback(progresso)
            
            if status_callback:
                status_callback(f"Processando linha {idx+1} de {total_linhas}...")
            
            data = row['data']
            moeda = row['moeda']
            quantidade = row['quantidade']
            
            # Buscar preço USD da cripto naquela data
            preco_usd = get_crypto_price_func(moeda, data)
            
            if preco_usd is None or preco_usd == 0:
                mensagens.append(f"⚠️ Linha {idx+1}: Preço USD não encontrado para {moeda} em {data.strftime('%d/%m/%Y')}")
                preco_usd = 0.0
            
            # Buscar PTAX daquela data
            ptax = obter_ptax_com_cache(data)
            
            if ptax is None or ptax == 0:
                mensagens.append(f"⚠️ Linha {idx+1}: PTAX não disponível para {data.strftime('%d/%m/%Y')}")
                ptax = 0.0
            
            # Calcular valor em BRL
            valor_brl = quantidade * preco_usd * ptax if (preco_usd and ptax) else 0.0
            
            # Adicionar aos dados processados
            dados_processados.append({
                'data': data,
                'moeda': moeda,
                'quantidade': quantidade,
                'preco_usd': preco_usd,
                'valor_brl': valor_brl
            })
            
            if valor_brl > 0:
                mensagens.append(f"✅ Linha {idx+1}: {quantidade:.8f} {moeda} = R$ {valor_brl:,.2f} (${preco_usd:.4f} × PTAX R$ {ptax:.4f})")
            else:
                mensagens.append(f"❌ Linha {idx+1}: Falha no cálculo - sem preço ou PTAX")
        
        except Exception as e:
            mensagens.append(f"❌ Linha {idx+1}: Erro ao processar - {str(e)}")
    
    # Finalizar progresso
    if progress_callback:
        progress_callback(1.0)
    if status_callback:
        status_callback("Processamento concluído!")
    
    df_resultado = pd.DataFrame(dados_processados) if dados_processados else pd.DataFrame()
    return df_resultado, mensagens

# ===== PROCESSAMENTO DE STAKINGS =====
def processar_stakings_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    Processa DataFrame de stakings e adiciona colunas calculadas.
    
    Esperado no df: data, moeda, quantidade, preco_usd
    """
    df = df.copy()
    df['data'] = pd.to_datetime(df['data'])
    
    # Buscar PTAX para cada dia
    ptax_valores = []
    for _, row in df.iterrows():
        ptax = obter_ptax_com_cache(row['data'])
        ptax_valores.append(ptax or 0.0)
    
    df['ptax_venda'] = ptax_valores
    
    # Calcular valor em BRL
    df['valor_brl'] = df['quantidade'] * df['preco_usd'] * df['ptax_venda']
    
    # Adicionar ano e mês para agrupamento
    df['ano'] = df['data'].dt.year
    df['mes'] = df['data'].dt.month
    df['ano_mes'] = df['data'].dt.strftime("%Y-%m")
    
    return df

# ===== RELATÓRIO MENSAL (IN1888) =====
def calcular_relatorio_mensal(df: pd.DataFrame) -> Dict[str, Dict]:
    """
    Calcula relatório mensal para IN1888.
    
    Retorna dicionário com mês como chave e dados agregados como valor.
    """
    stakings = processar_stakings_df(df)
    
    relatorio = {}
    
    for ano_mes, grupo in stakings.groupby('ano_mes'):
        total_quantidade = grupo['quantidade'].sum()
        total_valor_brl = grupo['valor_brl'].sum()
        
        # Média ponderada de PTAX
        if total_quantidade > 0:
            ptax_media = total_valor_brl / (total_quantidade * grupo['preco_usd'].mean())
        else:
            ptax_media = 0.0
        
        relatorio[ano_mes] = {
            'quantidade_total': total_quantidade,
            'valor_total_brl': total_valor_brl,
            'ptax_media_ponderada': ptax_media,
            'custo_aquisicao': 0.0,  # Sempre zero para staking
            'obrigatoria_in1888': total_valor_brl >= get_limite_in1888(ano_mes),
            'dias': len(grupo),
            'data_inicio': grupo['data'].min().strftime("%d/%m/%Y"),
            'data_fim': grupo['data'].max().strftime("%d/%m/%Y"),
        }
    
    return relatorio

# ===== RELATÓRIO ANUAL (DIRPF) =====
def calcular_relatorio_anual(df: pd.DataFrame, ano: int = None) -> Dict:
    """
    Calcula relatório anual para DIRPF.
    
    Se não especificar ano, usa o ano atual.
    """
    if ano is None:
        ano = datetime.now().year
    
    stakings = processar_stakings_df(df)
    stakings_ano = stakings[stakings['ano'] == ano]
    
    if stakings_ano.empty:
        return {
            'ano': ano,
            'quantidade_total': 0.0,
            'valor_total_brl': 0.0,
            'cmp_anual': 0.0,
            'custo_aquisicao': 0.0,
            'discriminacao': f"Nenhum staking recebido em {ano}."
        }
    
    total_quantidade = stakings_ano['quantidade'].sum()
    total_valor_brl = stakings_ano['valor_brl'].sum()
    
    # CMP Anual = Valor Total / Quantidade Total
    cmp_anual = total_valor_brl / total_quantidade if total_quantidade > 0 else 0.0
    
    # Gerar discriminação automática
    moedas_unicas = stakings_ano['moeda'].unique()
    discriminacoes = []
    
    for moeda in moedas_unicas:
        moeda_data = stakings_ano[stakings_ano['moeda'] == moeda]
        qtd_moeda = moeda_data['quantidade'].sum()
        valor_moeda = moeda_data['valor_brl'].sum()
        cmp_moeda = valor_moeda / qtd_moeda if qtd_moeda > 0 else 0.0
        
        disc = f"Quantidade: {qtd_moeda:.8f} {moeda} ao custo médio ponderado de mercado de R$ {cmp_moeda:,.2f} (PTAX diária), distribuído pela Binance com custo de aquisição de R$ 0,00."
        discriminacoes.append(disc)
    
    return {
        'ano': ano,
        'quantidade_total': total_quantidade,
        'valor_total_brl': total_valor_brl,
        'cmp_anual': cmp_anual,
        'custo_aquisicao': 0.0,
        'discriminacoes': discriminacoes,
        'dias_totais': len(stakings_ano),
        'moedas': list(moedas_unicas),
    }

# ===== EXPORTAR DADOS =====
def exportar_csv_stakings(df: pd.DataFrame, filename: str = 'stakings.xlsx'):
    """Exporta stakings processados para XLSX"""
    stakings = processar_stakings_df(df)
    # Formatar colunas para exibição
    stakings_display = stakings.copy()
    stakings_display['data'] = pd.to_datetime(stakings_display['data']).dt.strftime('%d/%m/%Y')
    stakings_display['valor_brl'] = stakings_display['valor_brl'].apply(lambda x: f"R$ {x:,.2f}")
    stakings_display['preco_usd'] = stakings_display['preco_usd'].apply(lambda x: f"$ {x:.4f}")
    stakings_display['ptax_venda'] = stakings_display['ptax_venda'].apply(lambda x: f"R$ {x:.4f}")
    stakings_display.to_excel(filename, index=False, engine='openpyxl')
    return filename

def obter_codigo_dirpf(simbolo: str) -> str:
    """Retorna o código DIRPF baseado no símbolo da criptomoeda"""
    simbolo_upper = simbolo.upper()
    if simbolo_upper == 'BTC':
        return '01'  # Bitcoin
    elif simbolo_upper in ['USDT', 'USDC', 'BUSD', 'DAI']:
        return '03'  # Stablecoins
    elif simbolo_upper in ['ETH', 'SOL', 'ADA', 'DOT', 'LINK', 'UNI', 'AAVE', 'COMP']:
        return '02'  # Outras Criptomoedas (Altcoins)
    else:
        return '02'  # Default para outras criptos

def exportar_relatorio_in1888(df: pd.DataFrame, filename: str = 'in1888_staking.xlsx'):
    """Exporta relatório IN1888 para XLSX - formato oficial da Receita Federal"""
    # Processar stakings
    stakings = processar_stakings_df(df)

    # Criar DataFrame no formato IN1888
    dados_export = []
    for _, row in stakings.iterrows():
        # Último dia do mês da data da operação
        data_operacao = pd.to_datetime(row['data'])
        ultimo_dia_mes = data_operacao.replace(day=28) + pd.Timedelta(days=4)  # Vai para o próximo mês
        ultimo_dia_mes = ultimo_dia_mes - pd.Timedelta(days=ultimo_dia_mes.day)  # Volta para o último dia do mês anterior

        dados_export.append({
            'Data da Operação': ultimo_dia_mes.strftime('%d/%m/%Y'),
            'Criptoativo Símbolo': row['moeda'],
            'Criptoativo Moeda': f"{row['quantidade']:.8f}",
            'Origem Wallet': 'STAKING REWARDS',
            'OrigemExchangeNome': 'BINANCE'
        })

    df_export = pd.DataFrame(dados_export)
    df_export.to_excel(filename, index=False, engine='openpyxl')
    return filename

def exportar_relatorio_dirpf(df: pd.DataFrame, ano: int, filename: str = 'dirpf_staking.xlsx'):
    """Exporta relatório DIRPF para XLSX - formato Bens e Direitos"""
    # Calcular relatório anual
    relatorio_anual = calcular_relatorio_anual(df, ano)

    # Agrupar por moeda para criar uma linha por ativo
    stakings_por_moeda = {}
    for _, row in df.iterrows():
        moeda = row['moeda']
        if moeda not in stakings_por_moeda:
            stakings_por_moeda[moeda] = {
                'quantidade_total': 0,
                'valor_total_brl': 0,
                'transacoes': []
            }
        stakings_por_moeda[moeda]['quantidade_total'] += row['quantidade']
        # Recalcular valor total baseado em PTAX
        ptax = obter_ptax_com_cache(pd.Timestamp(row['data']))
        valor_brl = row['quantidade'] * row['preco_usd'] * (ptax or 0)
        stakings_por_moeda[moeda]['valor_total_brl'] += valor_brl
        stakings_por_moeda[moeda]['transacoes'].append(row)

    # Criar DataFrame DIRPF
    dados_export = []
    ano_anterior = ano - 1

    for moeda, dados in stakings_por_moeda.items():
        codigo = obter_codigo_dirpf(moeda)
        discriminacao = f"Quantidade: {dados['quantidade_total']:.8f} moedas de {moeda}, recebidas como rendimentos de staking da corretora Binance."

        dados_export.append({
            'Grupo': '08',  # Criptoativos
            'Código': codigo,
            'País': '137',  # Binance
            'Símbolo': moeda,
            'Auto Custódia': 'NÃO',
            'Discriminação': discriminacao,
            'Situação em 31/12/' + str(ano_anterior): '0,00',  # Não havia saldo anterior
            'Situação em 31/12/' + str(ano): f"{dados['valor_total_brl']:,.2f}",
            'Valor Recebido (ACPMULADO)': f"{dados['valor_total_brl']:,.2f}"  # Mesmo valor pois é custo zero
        })

    df_export = pd.DataFrame(dados_export)
    df_export.to_excel(filename, index=False, engine='openpyxl')
    return filename
