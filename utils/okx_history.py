import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pandas as pd

from .okx_api import FONTES


OKX_HISTORY_COLUMNS = [
    "ID", "Consultado em", "Data", "Data completa", "Moeda", "Quantidade",
    "Preço (R$)", "Investimento (R$)", "Tipo", "Fonte", "Descrição", "Dados",
]


@contextmanager
def _history_lock(path):
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            while True:
                try:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _archive_id(line):
    fields = (
        str(line.get("_id") or ""),
        line.get("Data"),
        line.get("Moeda"),
        line.get("Tipo"),
        line.get("Quantidade"),
        line.get("Investimento"),
        line.get("_fonte"),
    )
    return hashlib.sha256(
        json.dumps(fields, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def load_okx_history(path):
    path = Path(path)
    if not path.is_file():
        return pd.DataFrame(columns=OKX_HISTORY_COLUMNS)
    history = pd.read_csv(path, encoding="utf-8-sig")
    missing = set(OKX_HISTORY_COLUMNS) - set(history.columns)
    if missing:
        raise ValueError(
            "okx_history.csv não contém as colunas esperadas: "
            + ", ".join(sorted(missing))
        )
    return history[OKX_HISTORY_COLUMNS]


def save_okx_history(path, lines):
    if not lines:
        return 0
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _history_lock(path):
        history = load_okx_history(path)
        existing = set(history["ID"].astype(str))
        consulted_at = datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S")
        records = []
        for line in lines:
            archive_id = _archive_id(line)
            if archive_id in existing:
                continue
            existing.add(archive_id)
            records.append({
                "ID": archive_id,
                "Consultado em": consulted_at,
                "Data": line.get("Data", ""),
                "Data completa": line.get("DataCompleta") or line.get("Data", ""),
                "Moeda": line.get("Moeda", ""),
                "Quantidade": line.get("Quantidade", 0.0),
                "Preço (R$)": line.get("Preço", 0.0),
                "Investimento (R$)": line.get("Investimento", 0.0),
                "Tipo": line.get("Tipo", ""),
                "Fonte": FONTES.get(line.get("_fonte", ""), line.get("_fonte", "")),
                "Descrição": line.get("_descricao", ""),
                "Dados": json.dumps(line, ensure_ascii=False, default=str),
            })
        if not records:
            return 0
        updated = pd.concat(
            [history, pd.DataFrame(records, columns=OKX_HISTORY_COLUMNS)],
            ignore_index=True,
        )
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8-sig",
                newline="",
                dir=path.parent,
                prefix=path.name + ".",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                updated.to_csv(temporary, index=False)
            temporary_path.replace(path)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
        return len(records)
