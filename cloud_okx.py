# -*- coding: utf-8 -*-
"""Importador de operações da OKX para transactions.csv."""

import io
import hashlib
import json
import os
import shutil
from collections import Counter
from datetime import date, datetime, timedelta

import pandas as pd
import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from utils.mobile_layout import apply_mobile_layout, configure_page, is_embedded
from utils.csv_sync import mark_csv_synced, monitor_csv
from utils.binance_api import atualizar_enderecos_corretoras, encontrar_corretora_destino
from utils.system_backup import render_system_backup_ui
from utils.okx_api import FONTES, OKXAPIError, OKXClient, coletar_operacoes
from utils.okx_history import (
    OKX_HISTORY_COLUMNS,
    load_okx_history,
    save_okx_history,
)
from utils.transferencias import calcular_custo_transferencia, criar_linha_transferencia_entrada

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "okx_config.json")
CSV_PATH = os.path.join(BASE_DIR, "transactions.csv")
OKX_HISTORY_PATH = os.path.join(BASE_DIR, "okx_history.csv")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
COLUNAS_CSV = [
    "Data", "Moeda", "Quantidade", "Preço", "Investimento", "Taxa (%)",
    "Taxa Moeda", "Taxa Quantidade", "Tipo", "Corretora", "Preco", "Index",
    "DataHoraCompleta",
]


def _read_config():
    if os.environ.get("PORTFOLIO_CLOUD") == "1":
        override = st.session_state.get("_cloud_okx_config")
        if override:
            return dict(override)
        try:
            secret = st.secrets["okx"]
        except (KeyError, StreamlitSecretNotFoundError):
            secret = {}
        if secret.get("key") and secret.get("secret") and secret.get("passphrase"):
            return {
                "key": secret["key"],
                "secret": secret["secret"],
                "passphrase": secret["passphrase"],
            }
    try:
        with open(CONFIG_PATH, encoding="utf-8") as file:
            config = json.load(file)
        return config if isinstance(config, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        st.error(f"Não foi possível ler okx_config.json: {exc}")
        return {}


def _save_config(config):
    if os.environ.get("PORTFOLIO_CLOUD") == "1":
        st.session_state["_cloud_okx_config"] = dict(config)
        return
    with open(CONFIG_PATH, "w", encoding="utf-8") as file:
        json.dump(config, file, ensure_ascii=False, indent=2)


def _load_transactions():
    if not os.path.exists(CSV_PATH):
        raise FileNotFoundError(f"Arquivo de operações não encontrado: {CSV_PATH}")
    frame = pd.read_csv(CSV_PATH)
    for column in ("Quantidade", "Preço", "Investimento", "Taxa Quantidade"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0)
    return frame


def _signature(row):
    quantity = pd.to_numeric(row.get("Quantidade"), errors="coerce")
    return (
        str(row.get("DataMinuto") or row.get("Data") or "")[:16],
        str(row.get("Moeda") or "").upper(),
        str(row.get("Tipo") or "").strip(),
        round(float(quantity) if pd.notna(quantity) else 0.0, 8),
    )


def _reconciled_deposit_groups(lines, frame, max_delta_hours=72):
    """Find one-to-one OKX deposits matching recorded incoming transfer legs."""
    if frame.empty or not {"Corretora", "Data", "Moeda", "Quantidade", "Tipo"} <= set(frame.columns):
        return set(), set()

    deposits = [
        line for line in lines
        if line.get("_fonte") == "crypto_dep"
        and str(line.get("Tipo") or "").strip() == "Transferência"
        and float(line.get("Quantidade") or 0.0) > 0
    ]
    if not deposits:
        return set(), set()

    official = frame[
        frame["Corretora"].fillna("").astype(str).str.strip().str.casefold().eq("okx")
        & frame["Tipo"].fillna("").astype(str).str.strip().eq("Transferência")
    ].copy()
    if official.empty:
        return set(), set()
    official["_reconcile_date"] = pd.to_datetime(
        official["Data"], dayfirst=True, errors="coerce"
    )
    official["_reconcile_quantity"] = pd.to_numeric(
        official["Quantidade"], errors="coerce"
    )
    official["_reconcile_coin"] = official["Moeda"].fillna("").astype(str).str.upper()
    window = pd.Timedelta(hours=max_delta_hours)

    candidates_by_deposit = []
    candidate_count_by_row = Counter()
    for line in deposits:
        line_date = line.get("_dt")
        if not isinstance(line_date, datetime):
            line_date = pd.to_datetime(
                line.get("DataCompleta") or line.get("Data"),
                dayfirst=True,
                errors="coerce",
            )
        if pd.isna(line_date):
            candidates_by_deposit.append([])
            continue
        coin = str(line.get("Moeda") or "").strip().upper()
        quantity = round(float(line.get("Quantidade") or 0.0), 8)
        mask = (
            official["_reconcile_coin"].eq(coin)
            & official["_reconcile_quantity"].round(8).eq(quantity)
            & official["_reconcile_date"].sub(line_date).abs().le(window)
        )
        candidate_indices = official.index[mask].tolist()
        candidates_by_deposit.append(candidate_indices)
        for index in candidate_indices:
            candidate_count_by_row[index] += 1

    matched_groups = set()
    ambiguous_groups = set()
    for line, candidates in zip(deposits, candidates_by_deposit):
        group_id = line.get("_grupo")
        if group_id is None:
            continue
        if len(candidates) == 1 and candidate_count_by_row[candidates[0]] == 1:
            matched_groups.add(group_id)
        elif candidates:
            ambiguous_groups.add(group_id)
    return matched_groups, ambiguous_groups


def _new_lines(lines, frame, reconciled_groups=None):
    existing = Counter(_signature(row) for _, row in frame.iterrows())
    ordered_groups = {}
    for line in lines:
        ordered_groups.setdefault(line["_grupo"], []).append(line)
    filtered = []
    reconciled_groups = reconciled_groups or set()
    for group_id, rows in ordered_groups.items():
        if group_id in reconciled_groups:
            continue
        required = Counter(_signature(row) for row in rows)
        if all(existing[signature] >= count for signature, count in required.items()):
            existing.subtract(required)
        else:
            filtered.extend(rows)
    return filtered


def _load_okx_history():
    return load_okx_history(OKX_HISTORY_PATH)


def _save_okx_history(lines):
    return save_okx_history(OKX_HISTORY_PATH, lines)


def _render_okx_history():
    try:
        history = _load_okx_history()
    except (OSError, pd.errors.ParserError, ValueError) as exc:
        st.error(f"Não foi possível ler o histórico salvo da OKX: {exc}")
        return
    with st.expander("Histórico consultado da OKX", expanded=False):
        st.caption(
            "Arquivo local separado, somente para consulta. Os dados aqui não são "
            "adicionados ao transactions.csv."
        )
        if history.empty:
            st.info("As consultas futuras serão salvas aqui para visualização.")
            return
        st.download_button(
            "Baixar histórico OKX (CSV)",
            data=history.to_csv(index=False).encode("utf-8-sig"),
            file_name="okx_history.csv",
            mime="text/csv",
            key="download_okx_history",
        )
        dates = pd.to_datetime(history["Data"], dayfirst=True, errors="coerce")
        valid_dates = dates.dropna()
        if valid_dates.empty:
            st.warning("O histórico salvo não contém datas válidas para filtrar.")
            return
        col_start, col_end = st.columns(2)
        start = col_start.date_input(
            "Início do histórico",
            value=valid_dates.min().date(),
            key="okx_history_start",
        )
        end = col_end.date_input(
            "Fim do histórico",
            value=valid_dates.max().date(),
            key="okx_history_end",
        )
        if start > end:
            st.warning("A data inicial deve ser anterior ou igual à data final.")
            return
        selected = history.loc[
            dates.dt.date.ge(start) & dates.dt.date.le(end)
        ].copy()
        st.caption(f"{len(selected)} linhas salvas · {len(history)} no histórico")
        st.dataframe(
            selected[
                [
                    "Data completa", "Tipo", "Moeda", "Quantidade",
                    "Preço (R$)", "Investimento (R$)", "Fonte", "Descrição",
                ]
            ],
            hide_index=True,
            width="stretch",
            column_config={
                "Quantidade": st.column_config.NumberColumn(format="%.8f"),
                "Preço (R$)": st.column_config.NumberColumn(format="R$ %.8f"),
                "Investimento (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            },
        )


def _same_pair_time_candidates(lines):
    pairs_by_group = {}
    for line in lines:
        group_id = line["_grupo"]
        row = pairs_by_group.setdefault(
            group_id,
            {"timestamp": str(line.get("Data") or "")[:16], "negative": [], "positive": []},
        )
        coin = str(line.get("Moeda") or "").strip().upper()
        quantity = float(line.get("Quantidade") or 0.0)
        if quantity < 0:
            row["negative"].append(coin)
        elif quantity > 0:
            row["positive"].append(coin)

    pair_counts = Counter()
    pair_by_group = {}
    for group_id, details in pairs_by_group.items():
        if len(details["negative"]) != 1 or len(details["positive"]) != 1:
            continue
        pair = tuple(sorted((details["negative"][0], details["positive"][0])))
        if pair[0] == pair[1]:
            continue
        key = (details["timestamp"], pair)
        pair_counts[key] += 1
        pair_by_group[group_id] = key
    return {
        group_id for group_id, key in pair_by_group.items()
        if pair_counts[key] > 1
    }


def _group_lines(lines, statuses=None, fusion_blocks=None, warning_groups=None):
    statuses = statuses or {}
    fusion_blocks = fusion_blocks or []
    warning_groups = warning_groups or set()
    fusion_by_group = {}
    for block_index, block in enumerate(fusion_blocks):
        fused_id = "fused:" + "|".join(sorted(block))
        for group_id in block:
            fusion_by_group[group_id] = fused_id

    groups = {}
    for line in lines:
        group_id = line["_grupo"]
        display_group = fusion_by_group.get(group_id, group_id)
        groups.setdefault(display_group, []).append(line)
    summaries = []
    for display_group, rows in groups.items():
        original_groups = list(dict.fromkeys(row["_grupo"] for row in rows))
        negatives = [row for row in rows if float(row["Quantidade"]) < 0]
        positives = [row for row in rows if float(row["Quantidade"]) > 0]
        kinds = {row["Tipo"] for row in rows}
        operation = (
            "Compra" if "Compra" in kinds else
            "Venda" if any(kind.startswith("Venda") for kind in kinds) else
            "Permuta" if any(kind.startswith("Permuta") for kind in kinds) else
            "Depósito" if "Depósito" in kinds else "Retirada"
        )
        if "Transferência" in kinds:
            operation = "Transferência"
        if len(original_groups) > 1:
            value = sum(
                max(
                    (
                        abs(float(row.get("Investimento") or 0))
                        for row in rows if row["_grupo"] == original_group
                    ),
                    default=0.0,
                )
                for original_group in original_groups
            )
        else:
            value = max(
                (abs(float(row.get("Investimento") or 0)) for row in rows),
                default=0.0,
            )
        row_statuses = [statuses.get(group, "nova") for group in original_groups]
        ambiguous = any(status == "revisar" for status in row_statuses)
        if ambiguous:
            status_label = "Revisar transferência"
        elif all(status == "existente" for status in row_statuses):
            status_label = "Já existe"
        elif any(status in ("existente", "parcial") for status in row_statuses):
            status_label = "Parcial no CSV"
        else:
            status_label = "Nova"
        summaries.append({
            "Adicionar": not ambiguous and status_label != "Já existe",
            "Juntar": False,
            "Data": rows[0].get("DataCompleta") or rows[0]["Data"],
            "Operação": operation,
            "De": " + ".join(
                f"{abs(float(row['Quantidade'])):.8f} {row['Moeda']}"
                for row in negatives
            ) or "—",
            "Para": " + ".join(
                f"{float(row['Quantidade']):.8f} {row['Moeda']}"
                for row in positives
            ) or "—",
            "Valor (R$)": round(value, 2),
            "Fonte": FONTES.get(rows[0].get("_fonte", ""), rows[0].get("_fonte", "")),
            "Situação": status_label,
            "Aviso": (
                "Mesmo par/minuto: confira se deve juntar"
                if warning_groups.intersection(original_groups)
                else ""
            ),
            "_grupo": display_group,
            "_grupos_originais": original_groups,
        })
    summaries.sort(
        key=lambda summary: pd.to_datetime(
            summary["Data"], dayfirst=True, errors="coerce"
        )
    )
    return summaries


def _classify_groups(lines, frame, reconciled_groups=None, ambiguous_groups=None):
    okx_history = frame
    if "Corretora" in frame:
        okx_history = frame[
            frame["Corretora"].fillna("").astype(str).str.strip().str.casefold()
            == "okx"
        ]
    existing = Counter(_signature(row) for _, row in okx_history.iterrows())
    grouped = {}
    for line in lines:
        grouped.setdefault(line["_grupo"], []).append(line)
    reconciled_groups = reconciled_groups or set()
    ambiguous_groups = ambiguous_groups or set()
    statuses = {}
    for group_id, rows in grouped.items():
        if group_id in reconciled_groups:
            statuses[group_id] = "existente"
            continue
        if group_id in ambiguous_groups:
            statuses[group_id] = "revisar"
            continue
        required = Counter(_signature(row) for row in rows)
        matched = sum(min(count, existing[signature]) for signature, count in required.items())
        if matched == sum(required.values()):
            statuses[group_id] = "existente"
            existing.subtract(required)
        elif matched:
            statuses[group_id] = "parcial"
            existing.subtract(
                Counter({
                    signature: min(count, existing[signature])
                    for signature, count in required.items()
                })
            )
        else:
            statuses[group_id] = "nova"
    return statuses


def _review_lines(lines, statuses, include_existing, reconciled_groups=None):
    reconciled_groups = reconciled_groups or set()
    return [
        line for line in lines
        if line["_grupo"] not in reconciled_groups
        and (statuses.get(line["_grupo"]) != "existente" or include_existing)
    ]


def _merge_selected_groups(summaries, fusion_blocks):
    selected = [
        group_id for row in summaries if row.get("Juntar")
        for group_id in row.get("_grupos_originais", [row["_grupo"]])
    ]
    selected = list(dict.fromkeys(selected))
    if len(selected) < 2:
        return fusion_blocks, False
    updated = [
        set(block) for block in fusion_blocks
        if not (set(block) & set(selected))
    ]
    updated.append(set(selected))
    return [sorted(block) for block in updated], True


def _destination_data():
    path = os.path.join(BASE_DIR, "corretoras.json")
    with open(path, encoding="utf-8") as file:
        payload = json.load(file)
    if not isinstance(payload, dict) or not isinstance(payload.get("corretoras"), list):
        raise ValueError("O arquivo corretoras.json não contém uma lista válida de corretoras.")
    records = payload["corretoras"]
    names = sorted(
        {
            str(record.get("nome") or "").strip()
            for record in records
            if isinstance(record, dict)
            and str(record.get("nome") or "").strip()
            and str(record.get("nome") or "").strip().casefold() != "okx"
        },
        key=str.casefold,
    )
    mappings = []
    for record in records:
        if not isinstance(record, dict):
            continue
        for address in record.get("enderecos") or []:
            if not isinstance(address, dict):
                continue
            mappings.append({
                "moeda": address.get("moeda", ""),
                "address": address.get("endereco", ""),
                "network": address.get("rede", ""),
                "memo_tag": address.get("memo_tag", ""),
                "exchange": record.get("nome", ""),
            })
    return records, names, mappings


def _prepare_transfers(groups, destinations, frame):
    prepared = []
    errors = []
    staking_path = os.path.join(BASE_DIR, "stakings.csv")
    stakes = pd.read_csv(staking_path) if os.path.isfile(staking_path) else None
    if stakes is not None:
        if "corretora" not in stakes:
            stakes["corretora"] = "OKX"
        stakes["corretora"] = stakes["corretora"].fillna("OKX").astype(str)

    for group in groups:
        lines = []
        for original in group:
            line = dict(original)
            if line.get("_transfer_fee"):
                lines.append(line)
                continue
            if line.get("_fonte") != "crypto_wd":
                lines.append(line)
                continue
            destination = str(destinations.get(str(line.get("_id") or "")) or "").strip()
            if not destination:
                errors.append(
                    f"Selecione o destino do saque de "
                    f"{abs(float(line['Quantidade'])):.8f} {line['Moeda']}."
                )
                lines.append(line)
                continue
            if destination.casefold() == "okx":
                errors.append("O destino precisa ser diferente da OKX.")
                lines.append(line)
                continue
            cost, error = calcular_custo_transferencia(
                frame, line, stakes, corretora_origem="OKX"
            )
            if error:
                errors.append(f"{line['Moeda']} {line.get('DataMinuto')}: {error}")
                lines.append(line)
                continue
            currency = str(line.get("Moeda") or "").strip().upper()
            fee_currency = str(line.get("Taxa Moeda") or currency).strip().upper()
            fee = abs(float(line.get("Taxa Quantidade") or 0.0))
            quantity_out = abs(float(line.get("Quantidade") or 0.0))
            if fee and fee_currency != currency:
                errors.append(
                    f"A taxa do saque de {currency} está em {fee_currency}; "
                    "o fluxo de transferência exige taxa na mesma moeda."
                )
                lines.append(line)
                continue
            quantity_received = quantity_out - fee
            if quantity_received <= 0:
                errors.append(f"A taxa do saque de {currency} é maior que a quantidade transferida.")
                lines.append(line)
                continue
            line["Investimento"] = -abs(float(cost or 0.0))
            line["_transfer_pair"] = str(line.get("_ledger") or line.get("_id") or "")
            lines.extend(
                (
                    line,
                    criar_linha_transferencia_entrada(
                        line, destination, cost, quantity_received
                    ),
                )
            )
        prepared.append(lines)
    return prepared, errors


def _save_destination_mappings(groups, destinations, mappings):
    path = os.path.join(BASE_DIR, "corretoras.json")
    with open(path, encoding="utf-8") as file:
        payload = json.load(file)
    records = payload["corretoras"]
    associations = []
    for line in (line for group in groups for line in group):
        if line.get("_fonte") != "crypto_wd" or line.get("_transfer_fee"):
            continue
        address = str(line.get("_endereco_destino") or "").strip()
        destination = str(destinations.get(str(line.get("_id") or "")) or "").strip()
        currency = str(line.get("Moeda") or "").strip().upper()
        if not address or not destination or not currency:
            continue
        existing = encontrar_corretora_destino(
            address, line.get("_rede"), mappings, line.get("_memo_destino"), currency
        )
        if existing != destination:
            associations.append({
                "moeda": currency,
                "endereco": address,
                "rede": str(line.get("_rede") or ""),
                "memo_tag": str(line.get("_memo_destino") or ""),
                "exchange": destination,
            })
    saved = atualizar_enderecos_corretoras(records, associations)
    if saved:
        with open(path, "w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
    return saved


def _save_lines(groups, frame):
    if not groups:
        return 0
    os.makedirs(BACKUP_DIR, exist_ok=True)
    backup_name = f"transactions_antes_okx_{datetime.now():%Y%m%d_%H%M%S}.csv"
    shutil.copy2(CSV_PATH, os.path.join(BACKUP_DIR, backup_name))
    index_values = frame["Index"] if "Index" in frame else pd.Series(dtype=float)
    next_index = pd.to_numeric(index_values, errors="coerce").max()
    next_index = int(next_index) + 1 if pd.notna(next_index) else 1
    output = []
    for group_offset, group in enumerate(groups):
        for line in group:
            row = {column: line.get(column, "") for column in COLUNAS_CSV}
            row["Index"] = next_index + group_offset
            row["DataHoraCompleta"] = line.get("DataCompleta") or ""
            output.append(row)
    serialized = pd.DataFrame(output, columns=COLUNAS_CSV).to_csv(
        index=False, header=False, lineterminator="\r\n"
    )
    with open(CSV_PATH, "rb") as file:
        current = file.read()
    with open(CSV_PATH, "ab") as file:
        if current and not current.endswith(b"\n"):
            file.write(b"\r\n")
        file.write(serialized.encode("utf-8"))
    mark_csv_synced(CSV_PATH, "okx")
    return len(output)


def main():
    configure_page(page_title="API OKX", page_icon="🟡", layout="wide")
    st.markdown(
        '<style>[data-testid="stHeader"], [data-testid="stToolbar"] { display: none; } '
        '[data-testid="stMainBlockContainer"] { padding-top: 0 !important; }</style>',
        unsafe_allow_html=True,
    )
    apply_mobile_layout()
    monitor_csv(CSV_PATH, "okx")
    if not is_embedded():
        st.title("API OKX")
    st.caption("Importe e revise operações da OKX antes de adicioná-las à planilha.")
    st.markdown("[Gerenciar chaves de API na OKX](https://www.okx.com/account/my-api)")

    config = _read_config()
    with st.expander("Configuração da API", expanded=not all(
        config.get(key) for key in ("key", "secret", "passphrase")
    )):
        st.caption("Use uma chave com permissão de leitura; este app não envia ordens nem faz saques.")
        with st.form("okx_credentials"):
            key = st.text_input("API Key", value=config.get("key", ""))
            secret = st.text_input("Secret Key", value=config.get("secret", ""), type="password")
            passphrase = st.text_input(
                "Passphrase", value=config.get("passphrase", ""), type="password"
            )
            save_credentials = st.form_submit_button("Salvar credenciais")
        if save_credentials:
            if not key.strip() or not secret.strip() or not passphrase:
                st.error("Preencha API Key, Secret Key e Passphrase.")
            else:
                _save_config({"key": key.strip(), "secret": secret.strip(), "passphrase": passphrase})
                st.success("Credenciais salvas localmente.")
                st.rerun()

        test_col, ping_col = st.columns(2)
        if test_col.button("Testar conexão da API", use_container_width=True):
            if not all(config.get(key) for key in ("key", "secret", "passphrase")):
                st.error("Salve as credenciais antes de testar a conexão.")
            else:
                try:
                    OKXClient(config).get("/api/v5/account/config")
                    st.success("Conexão autenticada com a API OKX.")
                except (OKXAPIError, requests.RequestException) as exc:
                    st.error(f"Falha na conexão autenticada: {exc}")
        if ping_col.button("Testar ping público", use_container_width=True):
            try:
                response = requests.get(
                    "https://www.okx.com/api/v5/public/time", timeout=10
                )
                response.raise_for_status()
                payload = response.json()
                if payload.get("code") != "0":
                    raise ValueError(payload.get("msg") or "Resposta inválida da OKX.")
                st.success("API pública OKX respondeu corretamente.")
            except (requests.RequestException, ValueError) as exc:
                st.error(f"Falha no ping público da OKX: {exc}")

    try:
        frame = _load_transactions()
    except (OSError, pd.errors.ParserError) as exc:
        st.error(str(exc))
        st.stop()

    latest = pd.NaT
    if "Corretora" in frame and "Data" in frame:
        dates = pd.to_datetime(
            frame.loc[frame["Corretora"].astype(str).str.casefold() == "okx", "Data"],
            dayfirst=True,
            errors="coerce",
        ).dropna()
        if not dates.empty:
            latest = dates.max().date()
    today = date.today()
    if pd.isna(latest):
        latest = today - timedelta(days=30)
    latest = min(latest, today)
    period_options = {
        "Desde a última operação OKX": latest,
        "Últimos 7 dias": today - timedelta(days=6),
        "Últimos 30 dias": today - timedelta(days=29),
        "Máximo disponível (90 dias)": today - timedelta(days=89),
        "Personalizado": max(today - timedelta(days=29), latest),
    }

    st.caption(
        "Escolha o período da consulta. Trades spot pela API só estão disponíveis "
        "nos últimos 90 dias; períodos mais antigos aparecem aqui se já tiverem "
        "sido consultados e salvos localmente."
    )
    period_label = st.selectbox(
        "Atalho de período",
        list(period_options),
        key="okx_period_preset",
    )
    default_start = min(period_options[period_label], today)
    default_start = max(default_start, today - timedelta(days=89))
    with st.form("okx_import"):
        col_start, col_end = st.columns(2)
        start = col_start.date_input(
            "Data inicial (inclusive)",
            value=default_start,
            key=f"okx_start_date_{period_label}",
            disabled=period_label != "Personalizado",
        )
        end = col_end.date_input(
            "Data final (inclusive)", value=today, key="okx_end_date"
        )
        sources = st.multiselect(
            "Fontes de operações",
            options=list(FONTES),
            default=list(FONTES),
            format_func=lambda source: FONTES[source],
        )
        include_existing = st.checkbox(
            "Mostrar também operações já adicionadas à planilha oficial",
            value=False,
            key="okx_include_existing",
        )
        import_button = st.form_submit_button(
            "Importar e visualizar", type="primary", use_container_width=True,
            disabled=end < start,
        )

    if import_button:
        if not all(config.get(key) for key in ("key", "secret", "passphrase")):
            st.error("Configure as credenciais da API OKX antes de importar.")
            st.stop()
        if not sources:
            st.error("Selecione ao menos uma fonte.")
            st.stop()
        st.session_state.pop("okx_pending_lines", None)
        st.session_state.pop("okx_pending_summaries", None)
        st.session_state.pop("okx_pending_report", None)
        st.session_state["okx_fusion_blocks"] = []
        st.session_state["okx_review_revision"] = (
            int(st.session_state.get("okx_review_revision", 0)) + 1
        )
        try:
            progress = st.progress(0.0, text="Preparando consulta à OKX…")

            def update_progress(fraction, text):
                progress.progress(fraction, text=text)

            lines, report = coletar_operacoes(config, start, end, sources, update_progress)
            _save_okx_history(lines)
            reconciled_groups, ambiguous_groups = _reconciled_deposit_groups(lines, frame)
            statuses = _classify_groups(
                lines, frame, reconciled_groups, ambiguous_groups
            )
            review_lines = _review_lines(
                lines, statuses, include_existing, reconciled_groups
            )
            warning_groups = _same_pair_time_candidates(review_lines)
            report["transferencias_reconciliadas"] = len(reconciled_groups)
            report["transferencias_ambiguas"] = len(ambiguous_groups)
            st.session_state["okx_pending_lines"] = review_lines
            st.session_state["okx_all_lines"] = lines
            st.session_state["okx_group_statuses"] = statuses
            st.session_state["okx_warning_groups"] = warning_groups
            st.session_state["okx_include_existing_result"] = include_existing
            summaries = _group_lines(review_lines, statuses, warning_groups=warning_groups)
            st.session_state["okx_pending_summaries"] = summaries
            st.session_state["okx_pending_report"] = report
        except (OKXAPIError, OSError, ValueError, pd.errors.ParserError) as exc:
            st.error(str(exc))
            st.stop()

    summaries = st.session_state.get("okx_pending_summaries", [])
    report = st.session_state.get("okx_pending_report", {})
    reconciled_count = report.get("transferencias_reconciliadas", 0)
    if reconciled_count:
        st.success(
            f"{reconciled_count} depósito(s) OKX correspondem a transferências "
            "já registradas na planilha oficial; não serão adicionados novamente."
        )
    ambiguous_count = report.get("transferencias_ambiguas", 0)
    if ambiguous_count:
        st.warning(
            f"{ambiguous_count} depósito(s) têm correspondência possível, mas ambígua "
            "na planilha oficial. Foram desmarcados para evitar duplicidades; revise "
            "antes de selecionar para inclusão."
        )
    if summaries:
        st.subheader("Operações encontradas")
        st.caption(
            "Use **Juntar** para selecionar várias operações que pertencem à mesma "
            "movimentação. A junção agrupa as linhas no mesmo lançamento da planilha, "
            "sem somar nem alterar seus dados originais."
        )
        action_cols = st.columns(4)
        if action_cols[0].button("Só as novas", key="okx_select_new"):
            for summary in summaries:
                summary["Adicionar"] = summary["Situação"] != "Já existe"
            st.session_state["okx_pending_summaries"] = summaries
            st.session_state["okx_review_revision"] = int(
                st.session_state.get("okx_review_revision", 0)
            ) + 1
            st.rerun()
        if action_cols[1].button("Marcar todas", key="okx_select_all"):
            for summary in summaries:
                summary["Adicionar"] = True
            st.session_state["okx_pending_summaries"] = summaries
            st.session_state["okx_review_revision"] = int(
                st.session_state.get("okx_review_revision", 0)
            ) + 1
            st.rerun()
        if action_cols[2].button("Desmarcar todas", key="okx_select_none"):
            for summary in summaries:
                summary["Adicionar"] = False
            st.session_state["okx_pending_summaries"] = summaries
            st.session_state["okx_review_revision"] = int(
                st.session_state.get("okx_review_revision", 0)
            ) + 1
            st.rerun()
        if action_cols[3].button("Desfazer junções", key="okx_unmerge"):
            st.session_state["okx_fusion_blocks"] = []
            st.session_state["okx_review_revision"] = int(
                st.session_state.get("okx_review_revision", 0)
            ) + 1
            st.rerun()

        summary_table = pd.DataFrame(summaries)
        selections = st.data_editor(
            summary_table,
            hide_index=True,
            width="stretch",
            disabled=[
                column for column in summary_table.columns
                if column not in ("Adicionar", "Juntar")
            ],
            column_config={
                "Adicionar": st.column_config.CheckboxColumn("Adicionar"),
                "Juntar": st.column_config.CheckboxColumn("Juntar"),
                "Valor (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Situação": st.column_config.TextColumn(),
                "Aviso": st.column_config.TextColumn(),
                "_grupo": None,
                "_grupos_originais": None,
            },
            key=f"okx_selection_{st.session_state.get('okx_review_revision', 0)}",
        )
        fusion_blocks = st.session_state.get("okx_fusion_blocks", [])
        if st.button("Juntar operações selecionadas", key="okx_merge_selected"):
            fusion_blocks, changed = _merge_selected_groups(
                selections.to_dict("records"), fusion_blocks
            )
            if changed:
                st.session_state["okx_fusion_blocks"] = fusion_blocks
                st.session_state["okx_pending_summaries"] = _group_lines(
                    st.session_state["okx_pending_lines"],
                    st.session_state["okx_group_statuses"],
                    fusion_blocks,
                    st.session_state.get("okx_warning_groups", set()),
                )
                st.session_state["okx_review_revision"] = int(
                    st.session_state.get("okx_review_revision", 0)
                ) + 1
                st.rerun()
            st.warning("Marque pelo menos duas operações na coluna Juntar.")
        st.caption(
            f"{len(summaries)} operações exibidas · {report.get('linhas', 0)} linhas coletadas"
        )
        warnings = report.get("avisos") or []
        if warnings:
            with st.expander(f"Avisos da consulta ({len(warnings)})"):
                for warning in warnings:
                    st.warning(warning)
        destinations_by_id = {}
        withdrawals = [
            line for line in st.session_state["okx_pending_lines"]
            if line.get("_fonte") == "crypto_wd"
            and not line.get("_transfer_fee")
            and float(line.get("Quantidade") or 0) < 0
        ]
        mappings = []
        destination_names = []
        if withdrawals:
            try:
                _records, destination_names, mappings = _destination_data()
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                st.error(f"Não foi possível carregar corretoras.json: {exc}")
            with st.expander("Destinos de saques de cripto", expanded=True):
                for line in withdrawals:
                    options = ["— Selecione a carteira/corretora —"] + destination_names
                    suggestion = encontrar_corretora_destino(
                        line.get("_endereco_destino"),
                        line.get("_rede"),
                        mappings,
                        line.get("_memo_destino"),
                        line.get("Moeda"),
                    )
                    selected_index = options.index(suggestion) if suggestion in options else 0
                    line_id = str(line.get("_id") or "")
                    selection_key = hashlib.sha1(line_id.encode("utf-8")).hexdigest()[:12]
                    destination = st.selectbox(
                        f"Destino do saque de {abs(float(line['Quantidade'])):.8f} "
                        f"{line['Moeda']} · {line.get('Data')}",
                        options,
                        index=selected_index,
                        key=f"okx_destination_{selection_key}",
                        disabled=not destination_names,
                    )
                    destinations_by_id[line_id] = (
                        destination if destination in destination_names else ""
                    )
                    if destination in destination_names:
                        st.caption(
                            f"A entrada em **{destination}** será criada junto com a saída "
                            "da OKX, mantendo o custo médio da origem."
                        )
        if st.button("Adicionar operações selecionadas", type="primary"):
            chosen_rows = [
                row for _, row in selections.iterrows()
                if bool(row.get("Adicionar"))
            ]
            if not chosen_rows:
                st.warning("Selecione ao menos uma operação para adicionar.")
                st.stop()
            chosen_groups = [
                [
                    line
                    for line in st.session_state["okx_pending_lines"]
                    if line["_grupo"] in set(
                        row.get("_grupos_originais", [row["_grupo"]])
                    )
                ]
                for row in chosen_rows
            ]
            prepared_groups, transfer_errors = _prepare_transfers(
                chosen_groups, destinations_by_id, _load_transactions()
            )
            if transfer_errors:
                for error in transfer_errors:
                    st.warning(error)
            else:
                try:
                    saved_count = _save_lines(prepared_groups, _load_transactions())
                except OSError as exc:
                    st.error(f"Falha ao gravar as operações: {exc}")
                    st.stop()
                saved_mappings = 0
                mapping_error = None
                try:
                    saved_mappings = _save_destination_mappings(
                        prepared_groups, destinations_by_id, mappings
                    )
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    mapping_error = str(exc)
                message = f"{saved_count} linhas adicionadas à planilha."
                if saved_mappings:
                    message += (
                        f" {saved_mappings} associação(ões) de moeda/endereço "
                        "salva(s) para importações futuras."
                    )
                st.session_state.pop("okx_pending_lines", None)
                st.session_state.pop("okx_pending_summaries", None)
                st.session_state.pop("okx_pending_report", None)
                st.success(message)
                if mapping_error:
                    st.warning(
                        "As operações foram gravadas, mas a associação do destino "
                        f"não foi salva: {mapping_error}"
                    )
                st.rerun()
    elif import_button:
        st.success("Não há operações novas para adicionar.")

    _render_okx_history()

    render_system_backup_ui(
        BASE_DIR,
        files=(
            "app_okx.py",
            "utils/okx_api.py",
            "utils/csv_sync.py",
            "utils/system_backup.py",
            "utils/transferencias.py",
        ),
        key="okx_system_backup",
        scope="app_okx",
    )


if __name__ == "__main__":
    main()
