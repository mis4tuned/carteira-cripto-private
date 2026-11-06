"""Read-only OKX history importer and transaction normalizer."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from typing import Callable
from urllib.parse import urlencode

import requests

from utils.binance_api import BinanceAPI, PrecoBRL, _linha

BASE_URL = "https://www.okx.com"
FONTES = {
    "spot": "Trades spot",
    "convert": "Easy Convert",
    "crypto_dep": "Depósitos de cripto",
    "crypto_wd": "Saques de cripto",
}


class OKXAPIError(RuntimeError):
    """Raised when OKX rejects a private API request."""


class OKXClient:
    def __init__(self, cfg: dict, timeout: int = 30):
        self.cfg = dict(cfg)
        self.base_url = (self.cfg.get("base_url") or BASE_URL).rstrip("/")
        self.timeout = timeout
        self._clock_offset_ms = 0
        self._clock_synced_at = 0.0
        self.session = requests.Session()

    def _timestamp(self) -> str:
        if time.monotonic() - self._clock_synced_at > 300:
            response = self.session.get(
                self.base_url + "/api/v5/public/time", timeout=self.timeout
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("code") != "0" or not payload.get("data"):
                raise OKXAPIError(f"Falha ao sincronizar horário OKX: {payload}")
            self._clock_offset_ms = int(payload["data"][0]["ts"]) - int(time.time() * 1000)
            self._clock_synced_at = time.monotonic()
        now = datetime.fromtimestamp(
            (int(time.time() * 1000) + self._clock_offset_ms) / 1000,
            timezone.utc,
        )
        return now.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def get(self, path: str, params: dict | None = None) -> list[dict]:
        query = urlencode([(key, value) for key, value in (params or {}).items() if value is not None])
        request_path = path + (f"?{query}" if query else "")
        timestamp = self._timestamp()
        prehash = f"{timestamp}GET{request_path}".encode("utf-8")
        signature = base64.b64encode(
            hmac.new(
                self.cfg["secret"].encode("utf-8"),
                prehash,
                hashlib.sha256,
            ).digest()
        ).decode("ascii")
        headers = {
            "OK-ACCESS-KEY": self.cfg["key"],
            "OK-ACCESS-SIGN": signature,
            "OK-ACCESS-TIMESTAMP": timestamp,
            "OK-ACCESS-PASSPHRASE": self.cfg["passphrase"],
        }
        response = self.session.get(
            self.base_url + request_path, headers=headers, timeout=self.timeout
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise OKXAPIError(f"{path}: resposta inválida da OKX ({response.status_code}).") from exc
        if response.status_code >= 400 or payload.get("code") != "0":
            raise OKXAPIError(
                f"{path}: erro {payload.get('code', response.status_code)} - "
                f"{payload.get('msg') or response.text[:300]}"
            )
        data = payload.get("data")
        if not isinstance(data, list):
            raise OKXAPIError(f"{path}: resposta sem lista de dados.")
        return data

    def _paged(
        self,
        path: str,
        start_ms: int,
        end_ms: int,
        params: dict | None = None,
        cursor_key: str = "after",
        cursor_field: str = "ts",
        time_bounds_in_query: bool = False,
    ) -> list[dict]:
        output: list[dict] = []
        seen: set[str] = set()
        cursor = None
        for _ in range(1000):
            query = dict(params or {})
            query["limit"] = "100"
            if time_bounds_in_query:
                query.update({"begin": str(start_ms), "end": str(end_ms)})
            elif cursor is None:
                query[cursor_key] = str(end_ms)
            if cursor is not None:
                query[cursor_key] = cursor
            batch = self.get(path, query)
            if not batch:
                break
            for item in batch:
                identity = str(
                    item.get("tradeId") or item.get("depId") or item.get("wdId")
                    or item.get("billId") or f"{item.get(cursor_field)}:{len(output)}"
                )
                if identity not in seen:
                    seen.add(identity)
                    ts = int(item.get(cursor_field) or item.get("ts") or 0)
                    if start_ms <= ts <= end_ms:
                        output.append(item)
            oldest_ts = min(int(item.get("ts") or 0) for item in batch)
            if len(batch) < 100 or oldest_ts <= start_ms or not oldest_ts:
                break
            oldest_cursor = min(int(item.get(cursor_field) or 0) for item in batch)
            next_cursor = str(oldest_cursor - 1) if oldest_cursor else ""
            if not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        return output

    def spot_fills(self, start_ms: int, end_ms: int) -> list[dict]:
        start_ms = max(start_ms, _spot_history_cutoff_ms())
        if start_ms > end_ms:
            return []
        return self._paged(
            "/api/v5/trade/fills-history",
            start_ms,
            end_ms,
            {"instType": "SPOT"},
            cursor_key="after",
            cursor_field="tradeId",
            time_bounds_in_query=True,
        )


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _date_range_ms(start: date, end: date) -> tuple[int, int]:
    start_dt = datetime.combine(start, datetime_time.min, tzinfo=timezone.utc) + timedelta(hours=3)
    end_dt = datetime.combine(end, datetime_time.max, tzinfo=timezone.utc) + timedelta(hours=3)
    return int(start_dt.timestamp() * 1000), int(end_dt.timestamp() * 1000)


def _spot_history_cutoff_ms() -> int:
    return int(
        (datetime.now(timezone.utc) - timedelta(days=90)).timestamp() * 1000
    )


def _make_line(
    *,
    ledger: str,
    dt: datetime,
    kind: str,
    coin: str,
    quantity: float,
    price: float,
    investment: float,
    source: str,
    description: str,
    fee_coin: str = "",
    fee_quantity: float = 0.0,
    address: str = "",
    network: str = "",
    memo_tag: str = "",
) -> dict:
    line = _linha(
        ledger=ledger,
        grupo=ledger,
        dt=dt,
        tipo=kind,
        moeda=coin,
        quantidade=quantity,
        preco_brl=price,
        investimento_brl=investment,
        fonte=source,
        descricao=description,
        taxa_moeda=fee_coin,
        taxa_quantidade=fee_quantity,
    )
    line["Corretora"] = "OKX"
    if address:
        line["_endereco_destino"] = address
    if network:
        line["_rede"] = network
    if memo_tag:
        line["_memo_destino"] = memo_tag
    return line


def _timestamp_dt(item: dict) -> datetime:
    return datetime.fromtimestamp(int(item.get("ts") or 0) / 1000, timezone.utc).replace(
        tzinfo=None
    ) - timedelta(hours=3)


def _trade_lines(fills: list[dict], prices: PrecoBRL, warnings: list[str]) -> list[dict]:
    orders: dict[str, dict] = {}
    for fill in fills:
        base, separator, quote = str(fill.get("instId") or "").partition("-")
        if not separator or not base or not quote:
            continue
        order_id = str(fill.get("ordId") or fill.get("tradeId"))
        row = orders.setdefault(
            order_id,
            {
                "base": base,
                "quote": quote,
                "side": fill.get("side"),
                "base_qty": 0.0,
                "quote_value": 0.0,
                "fee_by_coin": {},
                "ts": int(fill.get("ts") or 0),
                "trade_id": str(fill.get("tradeId") or order_id),
            },
        )
        size = abs(_number(fill.get("fillSz")))
        quote_value = size * _number(fill.get("fillPx"))
        row["base_qty"] += size
        row["quote_value"] += quote_value
        row["ts"] = min(row["ts"], int(fill.get("ts") or row["ts"]))
        fee_coin = str(fill.get("feeCcy") or "").upper()
        fee = abs(_number(fill.get("fee")))
        if fee and fee_coin:
            row["fee_by_coin"][fee_coin] = row["fee_by_coin"].get(fee_coin, 0.0) + fee

    lines = []
    for order in orders.values():
        base, quote = order["base"], order["quote"]
        day = _timestamp_dt({"ts": order["ts"]})
        day_utc = day.date()
        side = str(order["side"] or "").lower()
        quantity, quote_value = order["base_qty"], order["quote_value"]
        if quantity <= 0 or quote_value <= 0 or side not in ("buy", "sell"):
            continue
        fee_coin, fee_amount = max(
            order["fee_by_coin"].items(), key=lambda item: item[1], default=("", 0.0)
        )
        if len(order["fee_by_coin"]) > 1:
            warnings.append(f"Ordem OKX {order['trade_id']} cobrou taxas em mais de uma moeda.")
        net_base, net_quote = quantity, quote_value
        if fee_coin == base:
            net_base += -fee_amount if side == "buy" else fee_amount
        elif fee_coin == quote:
            net_quote += fee_amount if side == "buy" else -fee_amount
        quote_price = prices.brl(quote, day_utc)
        base_price = prices.brl(base, day_utc)
        if quote_price is None:
            warnings.append(f"Sem cotação BRL para o trade {base}-{quote} em {day:%d/%m/%Y}.")
            continue
        if base_price is None:
            base_price = quote_value * quote_price / quantity
        ledger = f"okx:spot:{order['trade_id']}"
        if side == "buy":
            lines.extend(
                [
                    _make_line(
                        ledger=ledger, dt=day, kind="Compra", coin=base,
                        quantity=net_base, price=net_quote * quote_price / net_base,
                        investment=net_quote * quote_price, source="spot",
                        description=f"Spot OKX {base}-{quote} (compra)",
                        fee_coin=fee_coin or quote, fee_quantity=fee_amount,
                    ),
                    _make_line(
                        ledger=ledger, dt=day, kind="Compra - Saída", coin=quote,
                        quantity=-net_quote, price=quote_price,
                        investment=-net_quote * quote_price, source="spot",
                        description=f"Spot OKX {base}-{quote} (saída)",
                        fee_coin=fee_coin or quote, fee_quantity=fee_amount,
                    ),
                ]
            )
        else:
            lines.extend(
                [
                    _make_line(
                        ledger=ledger, dt=day, kind="Venda", coin=base,
                        quantity=-net_base, price=base_price,
                        investment=-net_base * base_price, source="spot",
                        description=f"Spot OKX {base}-{quote} (venda)",
                        fee_coin=fee_coin or quote, fee_quantity=fee_amount,
                    ),
                    _make_line(
                        ledger=ledger, dt=day, kind="Venda - Entrada", coin=quote,
                        quantity=net_quote, price=quote_price,
                        investment=net_quote * quote_price, source="spot",
                        description=f"Spot OKX {base}-{quote} (entrada)",
                        fee_coin=fee_coin or quote, fee_quantity=fee_amount,
                    ),
                ]
            )
        if fee_amount and fee_coin not in (base, quote):
            fee_price = prices.brl(fee_coin, day_utc) or 0.0
            lines.append(
                _make_line(
                    ledger=ledger, dt=day, kind="Retirada", coin=fee_coin,
                    quantity=-fee_amount, price=fee_price,
                    investment=fee_amount * fee_price, source="spot",
                    description=f"Taxa da ordem OKX {order['trade_id']}",
                    fee_coin=fee_coin, fee_quantity=fee_amount,
                )
            )
    return lines


def _funding_lines(
    items: list[dict], source: str, prices: PrecoBRL, warnings: list[str]
) -> list[dict]:
    output = []
    is_deposit = source == "crypto_dep"
    for item in items:
        state = str(item.get("state") or "")
        if (is_deposit and state not in ("2", "11")) or (
            not is_deposit and state != "2"
        ):
            continue
        coin = str(item.get("ccy") or "").upper()
        amount = abs(_number(item.get("amt")))
        if not coin or amount <= 0:
            continue
        ts = int(item.get("ts") or 0)
        dt = _timestamp_dt(item)
        price = prices.brl(coin, dt.date())
        if price is None:
            warnings.append(f"Sem cotação BRL para {coin} em {dt:%d/%m/%Y}.")
            continue
        ledger_id = item.get("depId") if is_deposit else item.get("wdId")
        ledger = f"okx:{source}:{ledger_id or ts}"
        address = str(item.get("from") or "") if is_deposit else str(item.get("to") or "")
        fee_coin = str(item.get("feeCcy") or coin).upper()
        fee_amount = abs(_number(item.get("fee"))) if not is_deposit else 0.0
        network = str(item.get("chain") or "")
        memo_tag = str(item.get("memo") or "")
        output.append(
            _make_line(
                ledger=ledger,
                dt=dt,
                kind="Transferência",
                coin=coin,
                quantity=amount if is_deposit else -amount,
                price=price,
                investment=amount * price if is_deposit else -amount * price,
                source=source,
                description=f"{'Depósito' if is_deposit else 'Saque'} cripto OKX ({network})".strip(),
                address=address,
                network=network,
                memo_tag=memo_tag,
                fee_coin=fee_coin if fee_amount else "",
                fee_quantity=fee_amount,
            )
        )
        if fee_amount and fee_coin != coin:
            fee_price = prices.brl(fee_coin, dt.date()) or 0.0
            fee_line = _make_line(
                ledger=ledger, dt=dt, kind="Retirada", coin=fee_coin,
                quantity=-fee_amount, price=fee_price,
                investment=fee_amount * fee_price, source=source,
                description="Taxa de saque cripto OKX",
                fee_coin=fee_coin, fee_quantity=fee_amount,
            )
            fee_line["_transfer_fee"] = True
            output.append(fee_line)
    return output


def _convert_lines(
    items: list[dict], prices: PrecoBRL, warnings: list[str]
) -> list[dict]:
    output = []
    for item in items:
        from_coin = str(item.get("fromCcy") or "").upper()
        to_coin = str(item.get("toCcy") or "").upper()
        from_amount = abs(_number(item.get("fromAmt")))
        to_amount = abs(_number(item.get("toAmt")))
        if not from_coin or not to_coin or not from_amount or not to_amount:
            continue
        dt = _timestamp_dt(item)
        day = dt.date()
        from_price, to_price = prices.brl(from_coin, day), prices.brl(to_coin, day)
        if from_price is None or to_price is None:
            warnings.append(f"Sem cotação BRL para conversão {from_coin}/{to_coin} em {dt:%d/%m/%Y}.")
            continue
        ledger = f"okx:convert:{item.get('tradeId') or item.get('ts')}"
        value = from_amount * from_price
        output.extend(
            [
                _make_line(
                    ledger=ledger, dt=dt, kind="Permuta - Saída",
                    coin=from_coin, quantity=-from_amount, price=from_price,
                    investment=-value, source="convert", description="Easy Convert OKX (saída)",
                ),
                _make_line(
                    ledger=ledger, dt=dt, kind="Permuta", coin=to_coin,
                    quantity=to_amount, price=value / to_amount,
                    investment=value, source="convert", description="Easy Convert OKX (entrada)",
                ),
            ]
        )
    return output


def coletar_operacoes(
    cfg: dict,
    inicio: date,
    fim: date,
    fontes: list[str] | tuple[str, ...],
    progresso: Callable[[float, str], None] | None = None,
) -> tuple[list[dict], dict]:
    if inicio > fim:
        raise ValueError("A data inicial precisa ser anterior ou igual à data final.")
    client = OKXClient(cfg)
    start_ms, end_ms = _date_range_ms(inicio, fim)
    warnings: list[str] = []
    report: dict = {"fontes": {}, "avisos": warnings}

    def step(fraction: float, label: str):
        if progresso:
            progresso(fraction, label)

    collected: dict[str, list[dict]] = {}
    fetches = (
        ("spot", "/api/v5/trade/fills-history", lambda: client.spot_fills(start_ms, end_ms)),
        (
            "convert",
            "/api/v5/asset/convert/history",
            lambda: client._paged(
                "/api/v5/asset/convert/history", start_ms, end_ms,
                cursor_key="after",
            ),
        ),
        (
            "crypto_dep",
            "/api/v5/asset/deposit-history",
            lambda: client._paged(
                "/api/v5/asset/deposit-history", start_ms, end_ms,
                cursor_key="after",
            ),
        ),
        (
            "crypto_wd",
            "/api/v5/asset/withdrawal-history",
            lambda: client._paged(
                "/api/v5/asset/withdrawal-history", start_ms, end_ms,
                cursor_key="after",
            ),
        ),
    )
    enabled = [(key, path, fetch) for key, path, fetch in fetches if key in fontes]
    for index, (key, path, fetch) in enumerate(enabled):
        step(0.05 + 0.7 * index / max(len(enabled), 1), f"Consultando {FONTES[key]}…")
        if key == "spot":
            spot_start_ms = max(start_ms, _spot_history_cutoff_ms())
            if start_ms < spot_start_ms:
                warnings.append(
                    "A API da OKX só fornece trades spot dos últimos 90 dias. "
                    "O período anterior será exibido apenas se já estiver salvo "
                    "no histórico local da OKX."
                )
            if spot_start_ms > end_ms:
                collected[key] = []
                report["fontes"][key] = 0
                continue
        try:
            collected[key] = fetch()
        except requests.RequestException as exc:
            raise OKXAPIError(f"{path}: falha de conexão: {exc}") from exc
        report["fontes"][key] = len(collected[key])

    step(0.8, "Convertendo valores para reais…")
    price_api = BinanceAPI({})
    prices = PrecoBRL(price_api, start_ms, end_ms)
    rows = []
    if "spot" in collected:
        rows.extend(_trade_lines(collected["spot"], prices, warnings))
    if "convert" in collected:
        rows.extend(_convert_lines(collected["convert"], prices, warnings))
    for key in ("crypto_dep", "crypto_wd"):
        if key in collected:
            rows.extend(_funding_lines(collected[key], key, prices, warnings))
    step(1.0, "Importação OKX pronta para revisão.")
    report["linhas"] = len(rows)
    return rows, report
