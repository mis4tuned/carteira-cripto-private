import hashlib
import json
import os
import math
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable, Any
import pandas as pd
import numpy as np

CACHE_FILE = Path(os.path.dirname(os.path.abspath(__file__))) / "monthly_cache.json"


def _serialize(obj):
    """Converte objeto pra JSON, preservando DataFrames como tagged."""
    if isinstance(obj, pd.DataFrame):
        return {"__pd_df__": True, "json": obj.to_json(orient="records", date_format="iso", date_unit="s")}
    if isinstance(obj, pd.Series):
        return {"__pd_sr__": True, "json": obj.to_json(orient="records", date_format="iso", date_unit="s")}
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, bytes):
        return obj.decode(errors="replace")
    if isinstance(obj, set):
        return list(obj)
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialize(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    return obj


def _deserialize(obj):
    """Reconstrói DataFrames/Series de volta do formato tagged."""
    if isinstance(obj, dict):
        if obj.get("__pd_df__"):
            return pd.read_json(obj["json"], orient="records")
        if obj.get("__pd_sr__"):
            return pd.read_json(obj["json"], orient="records", typ="series")
        return {k: _deserialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_deserialize(v) for v in obj]
    return obj


def _df_to_str(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in df.select_dtypes(include=["datetime64[ns]", "datetime64[ns, UTC]", "timedelta64[ns]"]):
        df[col] = df[col].astype(str)
    return df


def _hash_content(df: pd.DataFrame) -> str:
    if df.empty:
        return "empty"
    df_str = _df_to_str(df)
    content = df_str.fillna("").to_json(orient="records", date_format="iso")
    return hashlib.md5(content.encode()).hexdigest()


def _data_hash(df: pd.DataFrame, ate_mes: str) -> str:
    if df.empty:
        return "empty"
    c = df.copy()
    c["_dt"] = pd.to_datetime(c["Data"], format="%d/%m/%Y %H:%M", errors="coerce")
    cutoff = datetime.strptime(ate_mes, "%Y-%m")
    from dateutil.relativedelta import relativedelta
    fim_mes = (cutoff + relativedelta(months=1)) - pd.Timedelta(seconds=1)
    mask = c["_dt"].notna() & (c["_dt"] <= fim_mes)
    relevant = c[mask]
    return _hash_content(relevant)


def _hash_dataframe(df: pd.DataFrame) -> str:
    return _hash_content(df)


def _all_meses(df: pd.DataFrame) -> list[str]:
    if df.empty:
        return []
    c = df.copy()
    c["_dt"] = pd.to_datetime(c["Data"], format="%d/%m/%Y %H:%M", errors="coerce")
    meses = c["_dt"].dropna().dt.strftime("%Y-%m").unique()
    return sorted(meses)


def _meses_desde(meses: list[str], desde: str) -> list[str]:
    try:
        idx = meses.index(desde)
    except ValueError:
        return []
    return meses[idx:]


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, encoding="utf-8") as f:
                return _deserialize(json.load(f))
        except Exception:
            return {}
    return {}


def save_cache(cache: dict):
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(_serialize(cache), f, indent=2, ensure_ascii=False)


def get_or_compute(
    mes: str,
    df: pd.DataFrame,
    compute_fn: Callable[[], Any],
    cache_key: str = "default",
) -> Any:
    cache = load_cache()
    current_hash = _data_hash(df, mes)
    storage_key = f"mes:{mes}:{cache_key}"

    if storage_key in cache:
        entry = cache[storage_key]
        if isinstance(entry, dict) and entry.get("hash") == current_hash:
            return entry["data"]

    todos = _all_meses(df)
    affected = _meses_desde(todos, mes)
    for m in affected:
        for k in list(cache.keys()):
            if k.startswith(f"mes:{m}:"):
                del cache[k]

    result = compute_fn()

    cache[storage_key] = {"hash": current_hash, "data": result}
    save_cache(cache)

    return result


def get_or_compute_all(
    df: pd.DataFrame,
    compute_fn: Callable[[], Any],
    meses: list[str],
    depends_on_hash: Optional[str] = None,
    cache_key: str = "full_in1888",
) -> Any:
    cache = load_cache()
    storage_key = f"full:{cache_key}"

    current_hash = depends_on_hash or _hash_dataframe(df)

    if storage_key in cache:
        entry = cache[storage_key]
        if entry.get("hash") == current_hash:
            return entry["data"]

    result = compute_fn()

    cache[storage_key] = {"hash": current_hash, "data": result}
    save_cache(cache)
    return result


def invalidate_all():
    if CACHE_FILE.exists():
        os.remove(CACHE_FILE)
