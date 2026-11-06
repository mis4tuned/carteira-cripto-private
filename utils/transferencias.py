"""Helpers for carrying cost basis across exchanges in the transaction ledger."""

from __future__ import annotations

import pandas as pd

from calcular_lucro_padronizado import calcular_lucro_cmp
from utils.receita_federal import padronizar_transacoes_para_calculo_lucro


def calcular_custo_transferencia(
    transacoes: pd.DataFrame,
    linha_saida: dict,
    stakings: pd.DataFrame | None = None,
    corretora_origem: str = "Binance",
) -> tuple[float | None, str | None]:
    """Return the official CMP cost removed by a transfer, or an explanatory error."""
    moeda = str(linha_saida.get("Moeda") or "").strip().upper()
    quantidade = abs(float(linha_saida.get("Quantidade") or 0.0))
    data = pd.to_datetime(
        linha_saida.get("DataMinuto") or linha_saida.get("Data"),
        dayfirst=True,
        errors="coerce",
    )
    if not moeda or quantidade <= 0 or pd.isna(data):
        return None, "A transferência não tem moeda, quantidade ou data válidas."

    historico = transacoes.copy()
    if "Corretora" not in historico:
        historico["Corretora"] = corretora_origem
    else:
        historico["Corretora"] = historico["Corretora"].fillna(corretora_origem)

    if "Data" not in historico:
        return None, "O histórico não possui a coluna Data."
    datas = pd.to_datetime(historico["Data"], dayfirst=True, errors="coerce")
    corretoras = historico["Corretora"].astype(str).str.strip().str.upper()
    historico = historico[
        (corretoras == corretora_origem.strip().upper())
        & (datas <= data)
    ].copy()
    historico["Data"] = pd.to_datetime(
        historico["Data"], dayfirst=True, errors="coerce"
    ).dt.strftime("%d/%m/%Y %H:%M")

    defaults = {
        "Moeda": moeda,
        "Quantidade": 0.0,
        "Preço": 0.0,
        "Investimento": 0.0,
        "Taxa Quantidade": 0.0,
        "Taxa Moeda": moeda,
        "Tipo": "",
        "Corretora": corretora_origem,
    }
    for column, value in defaults.items():
        if column not in historico:
            historico[column] = value

    saida = {
        "Data": data.strftime("%d/%m/%Y %H:%M"),
        "Moeda": moeda,
        "Quantidade": -quantidade,
        "Preço": float(linha_saida.get("Preço") or 0.0),
        "Investimento": float(linha_saida.get("Investimento") or 0.0),
        "Taxa Quantidade": float(linha_saida.get("Taxa Quantidade") or 0.0),
        "Taxa Moeda": str(linha_saida.get("Taxa Moeda") or moeda),
        "Tipo": "Transferência",
        "Corretora": corretora_origem,
    }
    historico = pd.concat(
        [historico, pd.DataFrame([saida])], ignore_index=True, sort=False
    )

    padronizadas = padronizar_transacoes_para_calculo_lucro(
        historico, corretora_origem, stakings_df=stakings
    )
    calculo = calcular_lucro_cmp(padronizadas)
    moeda_resultado = calculo.get("por_moeda", {}).get(moeda, {})
    transferencias_saida = [
        item
        for item in moeda_resultado.get("transacoes", [])
        if item.get("tipo") == "TRANSFER_OUT"
        and abs(float(item.get("quantidade", 0.0)) - quantidade) < 1e-10
    ]
    if not transferencias_saida:
        alertas = calculo.get("alertas") or []
        detalhe = next(
            (
                alerta for alerta in reversed(alertas)
                if "Transferência" in alerta and moeda in alerta
            ),
            None,
        )
        return None, detalhe or f"Não foi possível calcular o custo transferido de {moeda}."

    custo = float(transferencias_saida[-1].get("custo_removido", 0.0))
    return custo, None


def criar_linha_transferencia_entrada(
    linha_saida: dict,
    corretora_destino: str,
    custo_brl: float,
    quantidade_recebida: float | None = None,
) -> dict:
    """Create the destination side of a transfer, retaining its source CMP cost."""
    destino = str(corretora_destino or "").strip()
    if not destino:
        raise ValueError("Selecione a carteira/corretora de destino.")
    if destino.casefold() == str(linha_saida.get("Corretora") or "Binance").strip().casefold():
        raise ValueError("O destino deve ser diferente da corretora de origem.")

    entrada = dict(linha_saida)
    quantidade_saida = abs(float(linha_saida.get("Quantidade") or 0.0))
    quantidade = (
        quantidade_saida
        if quantidade_recebida is None
        else float(quantidade_recebida)
    )
    if quantidade <= 0 or quantidade > quantidade_saida:
        raise ValueError("A quantidade recebida precisa ser maior que zero e não exceder a saída.")
    ledger = str(linha_saida.get("_ledger") or linha_saida.get("_id") or "transfer")
    entrada.update(
        {
            "Quantidade": quantidade,
            "Investimento": abs(float(custo_brl)) * quantidade / quantidade_saida,
            "Corretora": destino,
            "Index": ledger + ":destino",
            "_id": ledger + ":destino",
            "_descricao": f"Transferência recebida de {linha_saida.get('Corretora') or 'Binance'}",
            "_transfer_pair": ledger,
        }
    )
    return entrada
