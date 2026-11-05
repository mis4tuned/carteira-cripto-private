#!/usr/bin/env python3
"""
Exemplo de Script de Cálculo de Lucro usando Dados Padronizados

Este script demonstra como usar os dados padronizados gerados pela função
padronizar_transacoes_para_calculo_lucro() para calcular lucros/prejuízos
de criptomoedas usando o método de Custo Médio Ponderado (CMP).

Uso:
    python calcular_lucro_padronizado.py caminho_para_arquivo.json
"""

import json
import math
import sys
from typing import Dict, List
from datetime import datetime

def calcular_lucro_cmp(transacoes_padronizadas: List[Dict], ano_filtro: int = None) -> Dict:
    """
    Calcula lucro/prejuízo usando Custo Médio Ponderado (CMP) com base nas fórmulas técnicas.

    Fórmulas adotadas:
      - Compra (BRL -> cripto): V_c = (q × p) + t
      - Venda (cripto -> BRL): V_v = (q × p) - t
      - Custo da parcela vendida: C_saida = q × PM_antigo
      - Permuta é convertida em SELL + BUY padronizados pelo padronizador.

    Args:
        transacoes_padronizadas: Lista de transações no formato padronizado

    Returns:
        Dict com resultados do cálculo
    """
    carteira = {}  # moeda -> {'quantidade': float, 'custo_total': float, 'cmp': float}

    resultados = {
        'resumo_geral': {'lucro_total': 0.0, 'prejuizo_total': 0.0},
        'por_moeda': {},
        'transacoes_processadas': 0,
        'alertas': []
    }

    for transacao in transacoes_padronizadas:
        tipo = transacao.get('transaction_type')
        pair = transacao.get('pair', '')
        moeda = pair.split('/')[0] if '/' in pair else pair
        quantidade = float(transacao.get('amount', 0.0) or 0.0)
        valor_total = float(transacao.get('total_brl', 0.0) or 0.0)
        taxa = float(transacao.get('fee_brl', 0.0) or 0.0)

        if moeda == 'BRL' or moeda == '':
            continue  # Ignorar entradas que não representem criptoativos (USDT agora é tratado como cripto)

        if moeda not in carteira:
            carteira[moeda] = {'quantidade': 0.0, 'custo_total': 0.0, 'cmp': 0.0}

        if moeda not in resultados['por_moeda']:
            resultados['por_moeda'][moeda] = {
                'quantidade_atual': 0.0,
                'custo_total_acumulado': 0.0,
                'vendas_totais': 0.0,
                'lucro_prejuizo': 0.0,
                'transacoes': []
            }

        moeda_data = carteira[moeda]
        resultado_moeda = resultados['por_moeda'][moeda]

        if tipo == 'BUY':
            # Aquisição (Compra com BRL)
            # V_c = (q × p) + t  (taxa integra o custo de aquisição)
            custo_compra = valor_total + taxa
            nova_quantidade = moeda_data['quantidade'] + quantidade
            novo_custo_total = moeda_data['custo_total'] + custo_compra
            novo_cmp = novo_custo_total / nova_quantidade if nova_quantidade > 0 else 0.0

            carteira[moeda] = {
                'quantidade': nova_quantidade,
                'custo_total': novo_custo_total,
                'cmp': novo_cmp
            }

            resultado_moeda['transacoes'].append({
                'tipo': 'COMPRA',
                'quantidade': quantidade,
                'valor_brl': valor_total,
                'taxa_brl': taxa,
                'custo_total': custo_compra,
                'novo_cmp': novo_cmp
            })

        elif tipo == 'SELL':
            # Alienação (Venda para BRL)
            # Tolerância de 1% relativo + 0.01 absoluto para absorver artefatos de ordenação
            # (transações não-permuta são processadas antes das permutas, causando tiny overshoots)
            _TOLERANCE = max(0.01, 0.01 * quantidade)
            if quantidade > moeda_data['quantidade'] + _TOLERANCE:
                resultados['alertas'].append(
                    f"ALERTA: Tentativa de venda de {quantidade} {moeda} mas estoque é {moeda_data['quantidade']}"
                )
                continue
            # Cap na quantidade disponível (corrige overshoot dentro da tolerância)
            quantidade = min(quantidade, moeda_data['quantidade'])

            # V_v = (q × p) - t
            receita_venda = valor_total - taxa
            # C_saida = q × PM_antigo (CMP NÃO MUDA na venda!)
            # Limitar ao custo_total disponível para evitar custo_total negativo por ponto flutuante
            custo_saida = min(quantidade * moeda_data['cmp'], moeda_data['custo_total'])
            lucro_prejuizo = receita_venda - custo_saida

            # IMPORTANTE: Na venda, o CMP das moedas que SOBRAM permanece INALTERADO
            nova_quantidade = moeda_data['quantidade'] - quantidade
            # O custo total é reduzido proporcionalmente, mas o CMP unitário permanece o mesmo
            novo_custo_total = max(0.0, moeda_data['custo_total'] - custo_saida)
            # CMP permanece o mesmo para as moedas que sobraram
            novo_cmp = moeda_data['cmp'] if nova_quantidade > 0 else 0.0

            carteira[moeda] = {
                'quantidade': nova_quantidade,
                'custo_total': novo_custo_total,
                'cmp': novo_cmp
            }

            ts = transacao.get('timestamp')
            ano_tx = None
            if ts is not None:
                try:
                    if hasattr(ts, 'year'):
                        ano_tx = ts.year
                    else:
                        # Permuta timestamps têm sufixo ex: '2025-01-19T05:31:00_TRUMP_0'
                        ts_str = str(ts)[:19]
                        ano_tx = datetime.fromisoformat(ts_str).year
                except Exception:
                    ano_tx = None
            contabilizar = (ano_filtro is None) or (ano_tx == ano_filtro)
            if contabilizar:
                resultado_moeda['vendas_totais'] += receita_venda
                resultado_moeda['lucro_prejuizo'] += lucro_prejuizo
            resultado_moeda['transacoes'].append({
                'tipo': 'VENDA',
                'quantidade': quantidade,
                'valor_brl': valor_total,
                'taxa_brl': taxa,
                'custo_venda': custo_saida,
                'receita_liquida': receita_venda,
                'lucro_prejuizo': lucro_prejuizo,
                'cmp_usado': moeda_data['cmp']
            })

        elif tipo == 'TRANSFER_IN':
            # Entrada por transferência - adiciona quantidade e CUSTO (não gera lucro/prejuízo)
            taxa = float(transacao.get('fee_brl', 0.0) or 0.0)
            custo_transferido = valor_total  # Custo que veio da corretora de origem
            
            nova_quantidade = moeda_data['quantidade'] + quantidade
            novo_custo_total = moeda_data['custo_total'] + custo_transferido
            novo_cmp = novo_custo_total / nova_quantidade if nova_quantidade > 0 else 0.0
            
            carteira[moeda] = {
                'quantidade': nova_quantidade,
                'custo_total': novo_custo_total,
                'cmp': novo_cmp
            }
            
            resultado_moeda['transacoes'].append({
                'tipo': 'TRANSFER_IN',
                'quantidade': quantidade,
                'valor_brl': custo_transferido,
                'taxa_brl': taxa,
                'custo_adicionado': custo_transferido,
                'novo_cmp': novo_cmp
            })

        elif tipo == 'TRANSFER_OUT':
            # Saída por transferência - remove quantidade e CUSTO proporcional (não gera lucro/prejuízo)
            quantidade_disponivel = moeda_data['quantidade']
            tolerancia_float = 4 * max(
                math.ulp(quantidade),
                math.ulp(quantidade_disponivel),
            )
            if quantidade - quantidade_disponivel > tolerancia_float:
                resultados['alertas'].append(
                    f"ALERTA: Transferência de {quantidade} {moeda} excede estoque de {quantidade_disponivel}"
                )
                continue

            # Absorve apenas o excesso causado pela representação binária de floats.
            quantidade = min(quantidade, quantidade_disponivel)
            
            taxa = float(transacao.get('fee_brl', 0.0) or 0.0)
            
            # Remover custo proporcional ao CMP atual (não gera lucro/prejuízo na transferência)
            custo_removido = min(
                quantidade * moeda_data['cmp'],
                moeda_data['custo_total'],
            )
            
            nova_quantidade = moeda_data['quantidade'] - quantidade
            novo_custo_total = moeda_data['custo_total'] - custo_removido
            novo_cmp = moeda_data['cmp'] if nova_quantidade > 0 else 0.0  # CMP não muda
            
            carteira[moeda] = {
                'quantidade': nova_quantidade,
                'custo_total': novo_custo_total,
                'cmp': novo_cmp
            }
            
            resultado_moeda['transacoes'].append({
                'tipo': 'TRANSFER_OUT',
                'quantidade': quantidade,
                'valor_brl': custo_removido,  # Custo transferido para destino
                'taxa_brl': taxa,
                'custo_removido': custo_removido,
                'cmp_usado': moeda_data['cmp']
            })

        else:
            resultados['alertas'].append(f"AVISO: Tipo de transação desconhecido '{tipo}' para moeda {moeda}")
            continue

        resultado_moeda['quantidade_atual'] = carteira[moeda]['quantidade']
        resultado_moeda['custo_total_acumulado'] = carteira[moeda]['custo_total']
        resultados['transacoes_processadas'] += 1

    for moeda, dados in resultados['por_moeda'].items():
        if dados['lucro_prejuizo'] >= 0:
            resultados['resumo_geral']['lucro_total'] += dados['lucro_prejuizo']
        else:
            resultados['resumo_geral']['prejuizo_total'] += abs(dados['lucro_prejuizo'])

    return resultados

def main():
    """Função principal para demonstração"""
    if len(sys.argv) != 2:
        print("Uso: python calcular_lucro_padronizado.py <caminho_arquivo_json>")
        sys.exit(1)

    arquivo_json = sys.argv[1]

    # Carregar dados padronizados
    try:
        with open(arquivo_json, 'r', encoding='utf-8') as f:
            dados = json.load(f)

        transacoes = dados['transacoes']
        metadata = dados['metadata']

        print("=== CÁLCULO DE LUCRO/PREJUÍZO ===")
        print(f"Fonte: {metadata.get('fonte', 'N/A')}")
        print(f"Total de transações: {metadata.get('total_transacoes', len(transacoes))}")
        print(f"Período: {metadata.get('periodo', 'N/A')}")
        print()

        # Calcular lucros
        resultados = calcular_lucro_cmp(transacoes)

        # Mostrar resultados
        print("RESUMO GERAL:")
        print(f"  Lucro Total: R$ {resultados['resumo_geral']['lucro_total']:.2f}")
        print(f"  Prejuízo Total: R$ {resultados['resumo_geral']['prejuizo_total']:.2f}")
        print()

        print("RESULTADOS POR MOEDA:")
        for moeda, dados in resultados['por_moeda'].items():
            print(f"\n{moeda}:")
            print(f"  Quantidade atual: {dados['quantidade_atual']:.8f}")
            print(f"  Custo total acumulado: R$ {dados['custo_total_acumulado']:.2f}")
            print(f"  Vendas totais: R$ {dados['vendas_totais']:.2f}")
            if dados['lucro_prejuizo'] >= 0:
                print(f"  💚 LUCRO: R$ {dados['lucro_prejuizo']:.2f}")
            else:
                print(f"  🔴 PREJUÍZO: R$ {abs(dados['lucro_prejuizo']):.2f}")
            # Mostrar últimas 3 transações
            print("  Últimas transações:")
            for transacao in dados['transacoes'][-3:]:
                tipo = transacao['tipo']
                qty = transacao['quantidade']
                if 'lucro_prejuizo' in transacao:
                    lp = transacao['lucro_prejuizo']
                    print(f"    {tipo}: {qty:.8f} | L/P: R$ {lp:.2f}")
                else:
                    print(f"    {tipo}: {qty:.8f}")

        # Mostrar alertas
        if resultados['alertas']:
            print("\nALERTAS:")
            for alerta in resultados['alertas']:
                print(f"⚠️  {alerta}")

        print("\n✅ Cálculo concluído com sucesso!")
        print(f"📊 {resultados['transacoes_processadas']} transações processadas")

    except FileNotFoundError:
        print(f"Erro: Arquivo {arquivo_json} não encontrado")
    except json.JSONDecodeError:
        print(f"Erro: Arquivo {arquivo_json} não é um JSON válido")
    except Exception as e:
        print(f"Erro inesperado: {e}")

if __name__ == "__main__":
    main()