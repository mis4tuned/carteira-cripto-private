# -*- coding: utf-8 -*-
"""
Coleta COMPLETA das operacoes da Binance via API (somente leitura).

Por que existe: o importador antigo consultava apenas /api/v3/myTrades nos
pares {moeda}BRL das moedas com saldo atual + uma lista fixa de 11 moedas.
Isso deixava de fora:

  * todos os trades em pares USDT (a maioria das operacoes da conta);
  * Binance Convert (/sapi/v1/convert/tradeFlow);
  * depositos e saques PIX (/sapi/v1/fiat/orders);
  * depositos e saques de cripto (/sapi/v1/capital/...);
  * conversao de poeira (/sapi/v1/asset/dribblet).

Este modulo NAO grava nada. Ele devolve uma lista de linhas prontas para
pre-visualizacao. A gravacao (se o usuario pedir) fica no app.

Regras da API que estao codificadas aqui (comprovadas contra a conta real):
  * /api/v3/myTrades rejeita startTime+endTime com mais de 24h (-1127).
    Solucao: paginar apenas com endTime e parar quando o lote chegar ao inicio.
  * /sapi/v1/convert/tradeFlow aceita no maximo 30 dias por consulta.
  * /sapi/v1/capital/deposit|withdraw aceitam no maximo 90 dias por consulta.
  * /sapi/v1/fiat/orders aceitam o periodo inteiro, mas paginam por page/rows.
  * /sapi/v1/asset/transfer so devolve historico recente (periodos antigos
    respondem -5026), por isso transferencias internas nao sao coletadas.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable, Optional

import requests

DATA_FMT = "%d/%m/%Y %H:%M"
DATA_FMT_S = "%d/%m/%Y %H:%M:%S"
FUSO_BRT = timedelta(hours=-3)

FIAT = {"BRL", "USD", "EUR", "GBP", "ARS"}
STABLES = {"USDT", "USDC", "BUSD", "FDUSD", "DAI", "TUSD", "USDP", "USDD"}
QUOTES = ("USDT", "BRL", "USDC", "FDUSD", "BTC", "ETH", "BNB", "DAI")
# O que a conta usa de verdade: par em BRL e par em USDT. Os outros quotes
# (USDC/FDUSD/DAI/BTC/ETH/BNB) so entram na varredura completa, porque
# multiplicam os pares a consultar sem trazer operacao na maioria das contas.
QUOTES_PADRAO = ("BRL", "USDT")

# myTrades e' por par e pesa 20 por chamada; 8 em paralelo fica abaixo do
# limite de 6000/min mesmo com ~2 s de latencia por chamada.
WORKERS_SPOT = 8

# Cache das consultas por (par, periodo). A API nao tem "todas as operacoes":
# sem isso, o mesmo periodo e' reconsultado par por par a cada clique.
CACHE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "binance_cache_trades.json",
)
CACHE_TTL_HOJE = 300  # segundos, quando o periodo termina hoje/amanha

FONTES = {
    "spot": "Trades spot (compra/venda/permuta)",
    "convert": "Binance Convert",
    "fiat_dep": "Deposito PIX/fiat",
    "fiat_wd": "Saque PIX/fiat",
    "crypto_dep": "Deposito de cripto",
    "crypto_wd": "Saque de cripto",
    "dust": "Poeira (Dust -> BNB)",
}

FONTES_PADRAO = tuple(FONTES.keys())


def _cache_ler() -> dict:
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            dado = json.load(f)
        return dado if isinstance(dado, dict) else {}
    except Exception:
        return {}


def _cache_gravar(cache: dict) -> None:
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    except Exception:
        pass


def _cache_valido(item, fim_ms: int) -> bool:
    """Periodo encerrado e' definitivo; o que inclui hoje expira rapido."""
    if not isinstance(item, dict) or "trades" not in item:
        return False
    if int(fim_ms) < int(time.time() * 1000) - 86_400_000:
        return True
    return (time.time() - float(item.get("em") or 0)) < CACHE_TTL_HOJE


class BinanceAPIError(Exception):
    def __init__(self, path: str, status: int, code=None, msg: str = ""):
        self.path = path
        self.status = status
        self.code = code
        self.msg = msg
        super().__init__(f"{path} -> HTTP {status} (code {code}): {msg}")


# ---------------------------------------------------------------------------
# cliente HTTP
# ---------------------------------------------------------------------------


class BinanceAPI:
    """Cliente minimo, com assinatura HMAC e retry para rate limit."""

    def __init__(self, cfg: dict, timeout: int = 30):
        self.cfg = dict(cfg or {})
        self.base = (self.cfg.get("base_url") or "https://api.binance.com").rstrip("/")
        self.key = self.cfg.get("key") or ""
        self.secret = self.cfg.get("secret") or ""
        self.recv_window = int(self.cfg.get("recvWindow") or 5000)
        self.timeout = timeout
        self._server_ms = 0
        self._server_em = 0.0
        self.cache = _cache_ler()

    # -- tempo do servidor ---------------------------------------------------
    def _agora_ms(self) -> int:
        if self._server_ms and (time.time() - self._server_em) < 30:
            return self._server_ms + int((time.time() - self._server_em) * 1000)
        try:
            r = requests.get(self.base + "/api/v3/time", timeout=10)
            if r.status_code == 200:
                self._server_ms = int(r.json()["serverTime"])
                self._server_em = time.time()
                return self._server_ms
        except Exception:
            pass
        return int(time.time() * 1000)

    def _assinar(self, params: dict) -> str:
        query = urllib.parse.urlencode(params)
        assinatura = hmac.new(
            self.secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        return query + "&signature=" + assinatura

    # -- request -------------------------------------------------------------
    def _request(self, path: str, params: Optional[dict] = None, signed: bool = True):
        params = dict(params or {})
        headers = {"X-MBX-APIKEY": self.key} if signed else {}
        ultimo_erro = None

        for tentativa in range(5):
            p = dict(params)
            if signed:
                p["timestamp"] = self._agora_ms()
                p["recvWindow"] = self.recv_window
                url = self.base + path + "?" + self._assinar(p)
            else:
                url = self.base + path
            try:
                r = requests.get(url, params=None if signed else p, headers=headers, timeout=self.timeout)
            except requests.RequestException as exc:
                ultimo_erro = exc
                time.sleep(min(2 ** tentativa, 8))
                continue

            if r.status_code in (429, 418):
                espera = int(r.headers.get("Retry-After", "5") or 5)
                time.sleep(min(max(espera, 1), 30))
                continue
            if r.status_code >= 500:
                time.sleep(min(2 ** tentativa, 8))
                continue

            try:
                corpo = r.json()
            except Exception:
                corpo = r.text[:300]

            if r.status_code >= 400:
                code = corpo.get("code") if isinstance(corpo, dict) else None
                msg = corpo.get("msg") if isinstance(corpo, dict) else str(corpo)
                # timestamp fora da janela: renova o horario do servidor e tenta de novo
                if code == -1021 and tentativa < 2:
                    self._server_ms = 0
                    continue
                raise BinanceAPIError(path, r.status_code, code, msg)
            return corpo

        raise BinanceAPIError(path, 0, None, f"falhou apos 5 tentativas: {ultimo_erro}")

    def publico(self, path: str, params: Optional[dict] = None):
        return self._request(path, params, signed=False)

    def assinado(self, path: str, params: Optional[dict] = None):
        return self._request(path, params, signed=True)

    # -- endpoints -----------------------------------------------------------
    def exchange_info(self) -> dict:
        return self.publico("/api/v3/exchangeInfo", {})

    def conta(self) -> dict:
        return self.assinado("/api/v3/account", {})

    def my_trades(self, symbol: str, inicio_ms: int, fim_ms: int) -> list:
        """Todos os trades do par no periodo.

        A API recusa startTime+endTime > 24h (-1127). Paginamos so com endTime
        e paramos assim que o lote mais antigo chega ao inicio do periodo (ou
        quando o mais novo ja' e' anterior a ele, sinal de que nao ha nada).
        O resultado fica em cache por (par, periodo).
        """
        chave = f"{symbol}|{int(inicio_ms)}|{int(fim_ms)}"
        item = self.cache.get(chave)
        if _cache_valido(item, int(fim_ms)):
            return item["trades"]

        todos, vistos = [], set()
        fim = int(fim_ms)
        for _ in range(400):
            lote = self.assinado(
                "/api/v3/myTrades",
                {"symbol": symbol, "limit": 1000, "endTime": fim},
            )
            if not lote:
                break
            for t in lote:
                tid = t.get("id")
                if tid in vistos:
                    continue
                vistos.add(tid)
                todos.append(t)
            menor = min(int(t["time"]) for t in lote)
            maior = max(int(t["time"]) for t in lote)
            if len(lote) < 1000 or menor <= inicio_ms:
                break
            if maior < inicio_ms:  # tudo anterior ao periodo: nao ha o que buscar
                break
            if menor >= fim:  # protecao contra loop infinito
                break
            fim = menor - 1
        resultado = [t for t in todos if inicio_ms <= int(t["time"]) <= fim_ms]
        self.cache[chave] = {"em": time.time(), "trades": resultado}
        return resultado


# ---------------------------------------------------------------------------
# preco em BRL (klines diarios publicos)
# ---------------------------------------------------------------------------


class PrecoBRL:
    """Converte um ativo/dia para BRL usando klines diarios da propria Binance.

    Nao grava nada e nao usa chave. Se nao achar o par direto, tenta USDT e
    BTC/ETH. Retorna None quando nao ha cotacao (o chamador decide o fallback).
    """

    def __init__(self, api: BinanceAPI, inicio_ms: int, fim_ms: int):
        self.api = api
        self.inicio_ms = inicio_ms
        self.fim_ms = fim_ms
        self._diarios: dict[str, dict] = {}
        self._usd: Optional[dict] = None

    def _mapa(self, symbol: str) -> dict:
        if symbol in self._diarios:
            return self._diarios[symbol]
        mapa = {}
        try:
            inicio = int(datetime.fromtimestamp(self.inicio_ms / 1000, timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0
            ).timestamp() * 1000)
            dados = self.api.publico(
                "/api/v3/klines",
                {
                    "symbol": symbol,
                    "interval": "1d",
                    "startTime": inicio,
                    "endTime": int(self.fim_ms),
                    "limit": 1000,
                },
            )
            for k in dados or []:
                dia = datetime.fromtimestamp(int(k[0]) / 1000, timezone.utc).date()
                try:
                    mapa[dia] = float(k[4])
                except Exception:
                    continue
        except Exception:
            mapa = {}
        self._diarios[symbol] = mapa
        return mapa

    @staticmethod
    def _no_dia(mapa: dict, dia: date) -> Optional[float]:
        if not mapa:
            return None
        if dia in mapa:
            return mapa[dia]
        for delta in (1, -1, 2, -2, 3, -3, 7, -7):
            valor = mapa.get(dia + timedelta(days=delta))
            if valor:
                return valor
        return None

    def usd_brl(self, dia: date) -> float:
        if self._usd is None:
            self._usd = self._mapa("USDTBRL")
        valor = self._no_dia(self._usd, dia)
        return float(valor) if valor else 5.0

    def brl(self, ativo: str, dia: date) -> Optional[float]:
        ativo = (ativo or "").upper()
        if ativo == "BRL":
            return 1.0
        if ativo in STABLES:
            return self.usd_brl(dia)

        direto = self._no_dia(self._mapa(f"{ativo}BRL"), dia)
        if direto:
            return float(direto)

        usdt = self._no_dia(self._mapa(f"{ativo}USDT"), dia)
        if usdt:
            return float(usdt) * self.usd_brl(dia)

        for ponte in ("BTC", "ETH", "BNB"):
            cruzado = self._no_dia(self._mapa(f"{ativo}{ponte}"), dia)
            if cruzado:
                ponte_brl = self._no_dia(self._mapa(f"{ponte}BRL"), dia)
                if ponte_brl:
                    return float(cruzado) * float(ponte_brl)
        return None


# ---------------------------------------------------------------------------
# utilitarios
# ---------------------------------------------------------------------------


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _dt_brt(ms: int) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).replace(tzinfo=None) + FUSO_BRT


def _dt_texto_utc(texto: str) -> Optional[datetime]:
    """Converte '2025-01-26 10:10:05' (UTC) para datetime com tzinfo UTC."""
    if not texto:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(texto[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _f(valor, padrao=0.0) -> float:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return padrao


def _limpo(valor: float) -> float:
    valor = float(valor)
    return 0.0 if abs(valor) < 1e-12 else valor


def _janelas(inicio: datetime, fim: datetime, dias: int) -> Iterable[tuple[datetime, datetime]]:
    atual = inicio
    passo = timedelta(days=dias)
    while atual < fim:
        prox = min(atual + passo, fim)
        yield atual, prox
        atual = prox + timedelta(seconds=1)


def _linha(
    *,
    ledger: str,
    grupo: str,
    dt: datetime,
    tipo: str,
    moeda: str,
    quantidade: float,
    preco_brl: float,
    investimento_brl: float,
    fonte: str,
    descricao: str = "",
    moeda_original: str = "",
    qtd_original: Optional[float] = None,
    preco_original: Optional[float] = None,
    valor_original: Optional[float] = None,
    taxa_moeda: str = "",
    taxa_quantidade: float = 0.0,
    suffix: str = "",
) -> dict:
    preco_brl = _f(preco_brl)
    investimento_brl = _limpo(_f(investimento_brl))
    quantidade = _limpo(_f(quantidade))
    return {
        "Data": dt.strftime(DATA_FMT),
        "DataCompleta": dt.strftime(DATA_FMT_S),
        "DataMinuto": dt.strftime(DATA_FMT),
        "Moeda": (moeda or "").upper(),
        "Quantidade": quantidade,
        "Preço": preco_brl,
        "Preco": "",
        "Investimento": investimento_brl,
        "Taxa (%)": 0.0,
        "Taxa Moeda": (taxa_moeda or moeda or "").upper(),
        "Taxa Quantidade": abs(_f(taxa_quantidade)),
        "Tipo": tipo,
        "Corretora": "Binance",
        "Index": ledger + suffix,
        "_id": ledger + suffix,
        "_ledger": ledger,
        "_grupo": grupo or ledger,
        "_fonte": fonte,
        "_dt": dt,
        "_descricao": descricao,
        "_moeda_original": (moeda_original or moeda or "").upper(),
        "_qtd_original": _limpo(_f(qtd_original if qtd_original is not None else quantidade)),
        "_preco_original": _f(preco_original) if preco_original is not None else None,
        "_valor_original": _f(valor_original) if valor_original is not None else None,
    }


# ---------------------------------------------------------------------------
# coletores por endpoint
# ---------------------------------------------------------------------------


def _coletar_convert(api: BinanceAPI, inicio_ms: int, fim_ms: int) -> list:
    inicio = datetime.fromtimestamp(inicio_ms / 1000, timezone.utc)
    fim = datetime.fromtimestamp(fim_ms / 1000, timezone.utc)
    vistos, saida = set(), []
    for a, b in _janelas(inicio, fim, 29):
        cursor = _ms(a)
        for _ in range(100):
            resp = api.assinado(
                "/sapi/v1/convert/tradeFlow",
                {"startTime": cursor, "endTime": _ms(b), "limit": 1000},
            )
            itens = resp.get("list") if isinstance(resp, dict) else []
            for item in itens:
                chave = (item.get("orderId"), item.get("quoteId"))
                if chave in vistos:
                    continue
                vistos.add(chave)
                saida.append(item)
            if not resp.get("moreData") or not itens:
                break
            ultimo = max(int(i.get("createTime") or 0) for i in itens)
            if ultimo + 1 <= cursor:
                break
            cursor = ultimo + 1
    return saida


def _coletar_fiat(api: BinanceAPI, tipo: int, inicio_ms: int, fim_ms: int) -> list:
    """tipo 0 = deposito, 1 = saque."""
    saida, vistos = [], set()
    pagina = 1
    while pagina <= 200:
        resp = api.assinado(
            "/sapi/v1/fiat/orders",
            {
                "transactionType": tipo,
                "beginTime": inicio_ms,
                "endTime": fim_ms,
                "page": pagina,
                "rows": 500,
            },
        )
        dados = resp.get("data") if isinstance(resp, dict) else []
        total = int(resp.get("total") or 0) if isinstance(resp, dict) else 0
        for item in dados or []:
            chave = item.get("orderNo")
            if chave in vistos:
                continue
            vistos.add(chave)
            saida.append(item)
        if not dados or len(dados) < 500 or (total and len(saida) >= total):
            break
        pagina += 1
    return saida


def _coletar_capital(api: BinanceAPI, tipo: str, inicio_ms: int, fim_ms: int) -> list:
    """tipo = 'deposit' ou 'withdraw' (janelas de 90 dias, paginadas por offset)."""
    path = (
        "/sapi/v1/capital/deposit/hisrec"
        if tipo == "deposit"
        else "/sapi/v1/capital/withdraw/history"
    )
    inicio = datetime.fromtimestamp(inicio_ms / 1000, timezone.utc)
    fim = datetime.fromtimestamp(fim_ms / 1000, timezone.utc)
    saida, vistos = [], set()
    for a, b in _janelas(inicio, fim, 89):
        offset = 0
        for _ in range(50):
            lote = api.assinado(
                path,
                {
                    "startTime": _ms(a),
                    "endTime": _ms(b),
                    "limit": 1000,
                    "offset": offset,
                },
            )
            if not lote:
                break
            for item in lote:
                chave = item.get("id") or item.get("txId")
                if chave in vistos:
                    continue
                vistos.add(chave)
                saida.append(item)
            if len(lote) < 1000:
                break
            offset += len(lote)
    return saida


def _coletar_dust(api: BinanceAPI, inicio_ms: int, fim_ms: int) -> list:
    resp = api.assinado(
        "/sapi/v1/asset/dribblet", {"startTime": inicio_ms, "endTime": fim_ms}
    )
    return resp.get("userAssetDribblets") or [] if isinstance(resp, dict) else []


# ---------------------------------------------------------------------------
# descoberta de ativos/pares
# ---------------------------------------------------------------------------


def _descobrir_ativos(
    api: BinanceAPI,
    convert: list,
    fiat_dep: list,
    fiat_wd: list,
    crypto_dep: list,
    crypto_wd: list,
    dust: list,
    moedas_extras: Iterable[str],
) -> set:
    ativos = {"BRL", "USDT", "USDC", "BTC", "ETH", "BNB"}
    try:
        for b in api.conta().get("balances", []):
            total = _f(b.get("free")) + _f(b.get("locked"))
            if total > 0:
                ativos.add(str(b.get("asset") or "").upper())
    except Exception:
        pass
    for item in convert or []:
        ativos.add(str(item.get("fromAsset") or "").upper())
        ativos.add(str(item.get("toAsset") or "").upper())
    for item in list(fiat_dep or []) + list(fiat_wd or []):
        ativos.add(str(item.get("fiatCurrency") or "").upper())
    for item in list(crypto_dep or []) + list(crypto_wd or []):
        ativos.add(str(item.get("coin") or "").upper())
    for evento in dust or []:
        for det in evento.get("userAssetDribbletDetails") or []:
            ativos.add(str(det.get("fromAsset") or "").upper())
            ativos.add(str(det.get("targetAsset") or "").upper())
    for moeda in moedas_extras or []:
        ativos.add(str(moeda or "").strip().upper())
    ativos.discard("")
    ativos.difference_update({"", "NAN", "NONE"})
    return ativos


def _simbolos_candidatos(info: dict, ativos: set, quotes: Iterable[str] = QUOTES) -> list:
    quotes = set(quotes)
    simbolos = []
    for s in info.get("symbols", []):
        base = str(s.get("baseAsset") or "").upper()
        quote = str(s.get("quoteAsset") or "").upper()
        if base in ativos and quote in quotes and base != quote:
            simbolos.append((str(s.get("symbol") or "").upper(), base, quote))
    simbolos.sort()
    return simbolos


# ---------------------------------------------------------------------------
# transformacao em linhas
# ---------------------------------------------------------------------------


def filtrar_grupos_existentes(grupos, incluir_existentes=False):
    """Oculta operações já presentes por completo, mantendo as parciais visíveis."""
    if incluir_existentes:
        return list(grupos)
    return [
        grupo for grupo in grupos
        if grupo["Situação"] not in ("já existe no CSV", "já importada")
    ]


def _agrupar_ordens(trades: list, avisos: list) -> list:
    """Junta os fills de uma mesma ordem.

    A Binance divide uma compra em varios `myTrades` (um por fill). No CSV cada
    compra e' UMA operacao, entao somamos quantidade, valor e comissao e usamos
    o preco medio ponderado. A chave e' o `orderId`; sem ele, o proprio trade.
    """
    ordens = {}
    for t in trades:
        try:
            chave = str(t.get("orderId") or t.get("id"))
            ts = int(t.get("time") or 0)
        except Exception:
            continue
        if not chave or chave == "None":
            continue
        o = ordens.get(chave)
        if o is None:
            o = ordens[chave] = {
                "id": chave,
                "time": ts,
                "qty": 0.0,
                "quoteQty": 0.0,
                "isBuyer": bool(t.get("isBuyer")),
                "_com": {},
            }
        o["qty"] += _f(t.get("qty"))
        o["quoteQty"] += _f(t.get("quoteQty")) or 0.0
        o["time"] = min(o["time"], ts) if o["time"] else ts
        ativo_com = str(t.get("commissionAsset") or "").upper()
        com = _f(t.get("commission"))
        if com:
            o["_com"][ativo_com] = o["_com"].get(ativo_com, 0.0) + com

    for o in ordens.values():
        if len(o["_com"]) > 1:
            avisos.append(
                f"Comissao em mais de um ativo na ordem {o['id']}; "
                "usando o ativo de maior valor."
            )
        ativo, valor = max(o["_com"].items(), key=lambda kv: kv[1]) if o["_com"] else ("", 0.0)
        o["commission"], o["commissionAsset"] = valor, ativo
        o["price"] = (o["quoteQty"] / o["qty"]) if o["qty"] else 0.0
        o.pop("_com", None)
    return list(ordens.values())


def _linhas_spot(
    trades_por_par: dict,
    preco: PrecoBRL,
    avisos: list,
) -> list:
    linhas = []
    for (symbol, base, quote), trades in trades_por_par.items():
        for t in _agrupar_ordens(trades, avisos):
            try:
                ts = int(t["time"])
                qtd = _f(t.get("qty"))
                preco_par = _f(t.get("price"))
                total_par = _f(t.get("quoteQty")) or (qtd * preco_par)
            except Exception:
                continue
            if qtd <= 0:
                continue
            dt = _dt_brt(ts)
            dia = dt.date() + timedelta(days=0)
            dia_utc = datetime.fromtimestamp(ts / 1000, timezone.utc).date()
            ledger = f"trade:{symbol}:{t.get('id')}"
            comprando = bool(t.get("isBuyer"))

            # ---------------- comissao (padrao do transactions.csv) --------------
            # O CSV ja registra a comissao em Taxa Moeda/Taxa Quantidade. Quando
            # ela e' num dos lados do par, a quantidade recebida ja vem liquida.
            # Quando e' num terceiro ativo (BNB), o CSV mantem a taxa nas pernas
            # E cria uma Retirada com esse ativo. Aqui e' igual.
            qtd_base, qtd_par = qtd, total_par
            taxa_linha, taxa_moeda_linha = 0.0, ""
            taxa_qtd = abs(_f(t.get("commission")))
            taxa_ativo = str(t.get("commissionAsset") or "").upper()
            if taxa_qtd and taxa_ativo in (base, quote):
                taxa_linha, taxa_moeda_linha = taxa_qtd, taxa_ativo
                if comprando:
                    if taxa_ativo == base:
                        qtd_base = qtd - taxa_qtd
                    else:
                        qtd_par = total_par + taxa_qtd
                else:
                    if taxa_ativo == quote:
                        qtd_par = total_par - taxa_qtd
                    else:
                        qtd_base = qtd + taxa_qtd
            elif taxa_qtd and taxa_ativo:
                # O CSV existente mantem a taxa tambem nas pernas do trade e
                # cria a Retirada do ativo da taxa (ex.: BNB) na mesma operacao.
                taxa_linha, taxa_moeda_linha = taxa_qtd, taxa_ativo
                cot = preco.brl(taxa_ativo, dia_utc) or 0.0
                if not cot:
                    avisos.append(
                        f"Sem cotacao BRL para taxa em {taxa_ativo} em {dt:%d/%m/%Y %H:%M}."
                    )
                linhas.append(
                    _linha(
                        ledger=ledger + ":fee",
                        grupo=ledger,
                        dt=dt,
                        tipo="Retirada",
                        moeda=taxa_ativo,
                        quantidade=-taxa_qtd,
                        preco_brl=cot,
                        # O CSV (e o aplicar_taxa do app) grava o Investimento da
                        # Retirada POSITIVO: a quantidade sai, o custo fica.
                        investimento_brl=taxa_qtd * cot,
                        fonte="spot",
                        descricao=f"Taxa de {symbol} em {taxa_ativo}",
                        moeda_original=taxa_ativo,
                        qtd_original=-taxa_qtd,
                        preco_original=cot,
                        valor_original=taxa_qtd * cot,
                        taxa_moeda=taxa_ativo,
                    )
                )

            # ---------------- par em BRL: entra direto na planilha ----------------
            if quote == "BRL":
                preco_unit = qtd_par / qtd_base if qtd_base else preco_par
                if comprando:
                    linhas.append(
                        _linha(
                            ledger=ledger,
                            grupo=ledger,
                            dt=dt,
                            tipo="Compra",
                            moeda=base,
                            quantidade=qtd_base,
                            preco_brl=preco_unit,
                            investimento_brl=qtd_par,
                            fonte="spot",
                            descricao=f"Spot {symbol} (compra)",
                            moeda_original="BRL",
                            qtd_original=qtd_base,
                            preco_original=preco_unit,
                            valor_original=qtd_par,
                            taxa_moeda=taxa_moeda_linha or "BRL",
                            taxa_quantidade=taxa_linha,
                        )
                    )
                    # O CSV grava as duas pernas da compra, como o app_rapido:
                    # a moeda comprada e o BRL que saiu (Preco 1,0).
                    linhas.append(
                        _linha(
                            ledger=ledger,
                            grupo=ledger,
                            dt=dt,
                            tipo="Compra - Saída",
                            moeda="BRL",
                            quantidade=-qtd_par,
                            preco_brl=1.0,
                            investimento_brl=-qtd_par,
                            fonte="spot",
                            descricao=f"Spot {symbol} (compra -> BRL)",
                            moeda_original="BRL",
                            qtd_original=-qtd_par,
                            preco_original=1.0,
                            valor_original=-qtd_par,
                            taxa_moeda=taxa_moeda_linha or "BRL",
                            taxa_quantidade=taxa_linha,
                            suffix="|saida",
                        )
                    )
                else:
                    linhas.append(
                        _linha(
                            ledger=ledger,
                            grupo=ledger,
                            dt=dt,
                            tipo="Venda - Saída",
                            moeda=base,
                            quantidade=-qtd_base,
                            preco_brl=preco_unit,
                            investimento_brl=-qtd_par,
                            fonte="spot",
                            descricao=f"Spot {symbol} (venda)",
                            moeda_original="BRL",
                            qtd_original=-qtd_base,
                            preco_original=preco_unit,
                            valor_original=-qtd_par,
                            taxa_moeda=taxa_moeda_linha or base,
                            taxa_quantidade=taxa_linha,
                            suffix="|saida",
                        )
                    )
                    linhas.append(
                        _linha(
                            ledger=ledger,
                            grupo=ledger,
                            dt=dt,
                            tipo="Venda - Entrada",
                            moeda="BRL",
                            quantidade=qtd_par,
                            preco_brl=1.0,
                            investimento_brl=qtd_par,
                            fonte="spot",
                            descricao=f"Spot {symbol} (venda -> BRL)",
                            moeda_original="BRL",
                            qtd_original=qtd_par,
                            preco_original=1.0,
                            valor_original=qtd_par,
                            taxa_moeda=taxa_moeda_linha or base,
                            taxa_quantidade=taxa_linha,
                            suffix="|entrada",
                        )
                    )
                continue

            # ---------------- par em USDT/BTC/etc: permuta ----------------
            taxa_brl = preco.brl(quote, dia_utc)
            valor_brl = qtd_par * taxa_brl if taxa_brl else None
            if valor_brl is None:
                taxa_base = preco.brl(base, dia_utc)
                valor_brl = qtd_base * taxa_base if taxa_base else None
            if valor_brl is None:
                avisos.append(
                    f"Sem cotacao BRL para {symbol} em {dt:%d/%m/%Y %H:%M}; valor gravado como 0."
                )
                valor_brl = 0.0

            if comprando:
                moeda_saida, qtd_saida = quote, -qtd_par
                moeda_entrada, qtd_entrada = base, qtd_base
                desc = f"Spot {symbol}: {qtd_par:g} {quote} -> {qtd_base:g} {base}"
            else:
                moeda_saida, qtd_saida = base, -qtd_base
                moeda_entrada, qtd_entrada = quote, qtd_par
                desc = f"Spot {symbol}: {qtd_base:g} {base} -> {qtd_par:g} {quote}"

            preco_saida = abs(valor_brl) / abs(qtd_saida) if qtd_saida else 0.0
            preco_entrada = abs(valor_brl) / abs(qtd_entrada) if qtd_entrada else 0.0
            sinal_saida = -1 if qtd_saida < 0 else 1
            sinal_entrada = 1 if qtd_entrada > 0 else -1
            preco_original_saida = 1.0 if moeda_saida == quote else preco_par
            preco_original_entrada = 1.0 if moeda_entrada == quote else preco_par

            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Permuta - Saída",
                    moeda=moeda_saida,
                    quantidade=qtd_saida,
                    preco_brl=preco_saida,
                    investimento_brl=sinal_saida * abs(valor_brl),
                    fonte="spot",
                    descricao=desc,
                    moeda_original=moeda_saida,
                    qtd_original=qtd_saida,
                    preco_original=preco_original_saida,
                    valor_original=qtd_saida,
                    taxa_moeda=taxa_moeda_linha or moeda_saida,
                    taxa_quantidade=taxa_linha,
                    suffix="|saida",
                )
            )
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Permuta - Entrada",
                    moeda=moeda_entrada,
                    quantidade=qtd_entrada,
                    preco_brl=preco_entrada,
                    investimento_brl=sinal_entrada * abs(valor_brl),
                    fonte="spot",
                    descricao=desc,
                    moeda_original=moeda_entrada,
                    qtd_original=qtd_entrada,
                    preco_original=preco_original_entrada,
                    valor_original=qtd_entrada,
                    taxa_moeda=taxa_moeda_linha or moeda_saida,
                    taxa_quantidade=taxa_linha,
                    suffix="|entrada",
                )
            )
    return linhas


def _linhas_convert(convert: list, preco: PrecoBRL, avisos: list) -> list:
    linhas = []
    for item in convert:
        if str(item.get("orderStatus") or "").upper() != "SUCCESS":
            continue
        try:
            from_asset = str(item.get("fromAsset") or "").upper()
            to_asset = str(item.get("toAsset") or "").upper()
            from_amount = _f(item.get("fromAmount"))
            to_amount = _f(item.get("toAmount"))
            ts = int(item.get("createTime") or 0)
        except Exception:
            continue
        if not from_asset or not to_asset or from_amount <= 0 or to_amount <= 0:
            continue
        dt = _dt_brt(ts)
        dia_utc = datetime.fromtimestamp(ts / 1000, timezone.utc).date()
        ledger = f"convert:{item.get('orderId')}"

        if from_asset == "BRL":
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Compra",
                    moeda=to_asset,
                    quantidade=to_amount,
                    preco_brl=from_amount / to_amount,
                    investimento_brl=from_amount,
                    fonte="convert",
                    descricao=f"Convert BRL -> {to_asset}",
                    moeda_original="BRL",
                    qtd_original=to_amount,
                    preco_original=from_amount / to_amount,
                    valor_original=from_amount,
                    taxa_moeda=from_asset,
                    suffix="|compra",
                )
            )
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Compra - Saída",
                    moeda="BRL",
                    quantidade=-from_amount,
                    preco_brl=1.0,
                    investimento_brl=-from_amount,
                    fonte="convert",
                    descricao=f"Convert BRL -> {to_asset}",
                    moeda_original="BRL",
                    qtd_original=-from_amount,
                    preco_original=1.0,
                    valor_original=-from_amount,
                    taxa_moeda=from_asset,
                    suffix="|saida",
                )
            )
        elif to_asset == "BRL":
            preco_unit = to_amount / from_amount
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Venda - Saída",
                    moeda=from_asset,
                    quantidade=-from_amount,
                    preco_brl=preco_unit,
                    investimento_brl=-to_amount,
                    fonte="convert",
                    descricao=f"Convert {from_amount:g} {from_asset} -> {to_amount:g} BRL",
                    moeda_original=from_asset,
                    qtd_original=-from_amount,
                    preco_original=preco_unit,
                    valor_original=-from_amount,
                    suffix="|saida",
                )
            )
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Venda - Entrada",
                    moeda="BRL",
                    quantidade=to_amount,
                    preco_brl=preco_unit,
                    investimento_brl=to_amount,
                    fonte="convert",
                    descricao=f"Convert {from_amount:g} {from_asset} -> {to_amount:g} BRL",
                    moeda_original="BRL",
                    qtd_original=to_amount,
                    preco_original=1.0,
                    valor_original=to_amount,
                    taxa_moeda=from_asset,
                    suffix="|entrada",
                )
            )
        else:
            valor_brl = from_amount * (preco.brl(from_asset, dia_utc) or 0.0)
            if not valor_brl:
                valor_brl = to_amount * (preco.brl(to_asset, dia_utc) or 0.0)
            if not valor_brl:
                avisos.append(
                    f"Sem cotacao BRL para Convert {from_asset}->{to_asset} em {dt:%d/%m/%Y %H:%M}."
                )
            preco_saida = valor_brl / from_amount if from_amount else 0.0
            preco_entrada = valor_brl / to_amount if to_amount else 0.0
            desc = f"Convert {from_amount:g} {from_asset} -> {to_amount:g} {to_asset}"
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Permuta - Saída",
                    moeda=from_asset,
                    quantidade=-from_amount,
                    preco_brl=preco_saida,
                    investimento_brl=-valor_brl,
                    fonte="convert",
                    descricao=desc,
                    moeda_original=from_asset,
                    qtd_original=-from_amount,
                    preco_original=to_amount / from_amount if from_amount else 0.0,
                    valor_original=-from_amount,
                    taxa_moeda=from_asset,
                    suffix="|saida",
                )
            )
            linhas.append(
                _linha(
                    ledger=ledger,
                    grupo=ledger,
                    dt=dt,
                    tipo="Permuta - Entrada",
                    moeda=to_asset,
                    quantidade=to_amount,
                    preco_brl=preco_entrada,
                    investimento_brl=valor_brl,
                    fonte="convert",
                    descricao=desc,
                    moeda_original=to_asset,
                    qtd_original=to_amount,
                    preco_original=to_amount / from_amount if from_amount else 0.0,
                    valor_original=to_amount,
                    taxa_moeda=from_asset,
                    suffix="|entrada",
                )
            )
    return linhas


def _linhas_fiat(itens: list, tipo: str, preco: PrecoBRL, avisos: list) -> list:
    linhas = []
    for item in itens:
        status = str(item.get("status") or "").lower()
        if status not in ("successful", "completed", "success"):
            continue
        ts = int(item.get("createTime") or item.get("updateTime") or 0)
        if not ts:
            continue
        moeda = str(item.get("fiatCurrency") or "BRL").upper()
        if tipo == "dep":
            valor = _f(item.get("amount")) or _f(item.get("indicatedAmount"))
            sinal, tipo_linha = 1, "Depósito"
        else:
            valor = _f(item.get("indicatedAmount")) or _f(item.get("amount"))
            sinal, tipo_linha = -1, "Retirada"
        if valor <= 0:
            continue
        dt = _dt_brt(ts)
        ledger = f"fiat:{0 if tipo == 'dep' else 1}:{item.get('orderNo')}"
        linhas.append(
            _linha(
                ledger=ledger,
                grupo=ledger,
                dt=dt,
                tipo=tipo_linha,
                moeda=moeda,
                quantidade=sinal * valor,
                preco_brl=1.0,
                investimento_brl=sinal * valor,
                fonte="fiat_dep" if tipo == "dep" else "fiat_wd",
                descricao=f"{'Deposito' if tipo == 'dep' else 'Saque'} {moeda} ({item.get('method') or ''})".strip(),
                moeda_original=moeda,
                qtd_original=sinal * valor,
                preco_original=1.0,
                valor_original=sinal * valor,
            )
        )
    return linhas


def _linhas_crypto(itens: list, tipo: str, preco: PrecoBRL, avisos: list) -> list:
    """Deposito/saque de cripto -> Transferencia (neutra para imposto)."""
    linhas = []
    for item in itens:
        if tipo == "dep":
            if int(item.get("status") or 0) != 1:
                continue
            ts = int(item.get("insertTime") or 0)
            quantidade = _f(item.get("amount"))
        else:
            if int(item.get("status") or 0) != 6:
                continue
            dt_utc = _dt_texto_utc(str(item.get("applyTime") or ""))
            ts = int(dt_utc.timestamp() * 1000) if dt_utc else 0
            quantidade = _f(item.get("amount"))
        if not ts or quantidade <= 0:
            continue
        moeda = str(item.get("coin") or "").upper()
        taxa_quantidade = _f(item.get("transactionFee")) if tipo == "wd" else 0.0
        dt = _dt_brt(ts)
        dia_utc = datetime.fromtimestamp(ts / 1000, timezone.utc).date()
        cotacao = preco.brl(moeda, dia_utc) or 0.0
        if not cotacao:
            avisos.append(f"Sem cotacao BRL para {moeda} em {dt:%d/%m/%Y}; valor gravado como 0.")
        valor_brl = quantidade * cotacao
        sinal = 1 if tipo == "dep" else -1
        ledger = f"{'dep' if tipo == 'dep' else 'wd'}:{item.get('id')}"
        rede = item.get("network") or ""
        linha = _linha(
            ledger=ledger,
            grupo=ledger,
            dt=dt,
            tipo="Transferência",
            moeda=moeda,
            quantidade=sinal * quantidade,
            preco_brl=cotacao,
            investimento_brl=sinal * valor_brl,
            fonte="crypto_dep" if tipo == "dep" else "crypto_wd",
            descricao=f"{'Deposito' if tipo == 'dep' else 'Saque'} de {moeda} ({rede})".strip(),
            moeda_original=moeda,
            qtd_original=sinal * quantidade,
            preco_original=cotacao,
            valor_original=sinal * quantidade,
            taxa_moeda=moeda,
            taxa_quantidade=taxa_quantidade,
        )
        if tipo == "wd":
            linha["_endereco_destino"] = str(item.get("address") or "").strip()
            linha["_rede"] = str(rede).strip()
            linha["_memo_destino"] = str(item.get("addressTag") or "").strip()
        linhas.append(linha)
    return linhas


def encontrar_corretora_destino(
    endereco: str,
    rede: str,
    mapeamentos: list,
    memo_tag: str = "",
    moeda: str = "",
) -> str:
    """Resolve a unique address/asset/memo match; network is descriptive only."""
    endereco = str(endereco or "").strip()
    if not endereco:
        return ""

    memo_normalizado = str(memo_tag or "").strip()
    moeda_normalizada = str(moeda or "").strip().upper()
    registros = [
        item
        for item in (mapeamentos or [])
        if isinstance(item, dict)
        and str(item.get("address") or "").strip() == endereco
        and str(item.get("exchange") or "").strip()
        and str(item.get("memo_tag") or "").strip() == memo_normalizado
    ]
    registros_moeda = [
        item
        for item in registros
        if str(item.get("moeda") or "").strip().upper() == moeda_normalizada
        and moeda_normalizada
    ]
    if registros_moeda:
        registros = registros_moeda
    else:
        registros = [
            item for item in registros if not str(item.get("moeda") or "").strip()
        ]

    corretoras = {
        str(item["exchange"]).strip().casefold(): str(item["exchange"]).strip()
        for item in registros
    }
    return next(iter(corretoras.values())) if len(corretoras) == 1 else ""


def atualizar_enderecos_corretoras(registros: list, associacoes: list) -> int:
    """Upsert confirmed coin/address associations under their selected exchange."""
    destinos_por_chave = {}
    for associacao in associacoes or []:
        if not isinstance(associacao, dict):
            continue
        moeda = str(associacao.get("moeda") or "").strip().upper()
        endereco = str(associacao.get("endereco") or "").strip()
        memo_tag = str(associacao.get("memo_tag") or "").strip()
        exchange = str(associacao.get("exchange") or "").strip()
        if moeda and endereco and exchange:
            chave = (moeda, endereco, memo_tag)
            destinos_por_chave.setdefault(chave, set()).add(exchange.casefold())
    if any(len(destinos) > 1 for destinos in destinos_por_chave.values()):
        raise ValueError(
            "O mesmo endereço/moeda foi associado a corretoras diferentes no lote; "
            "as associações não foram alteradas."
        )

    atualizadas = 0
    for associacao in associacoes or []:
        if not isinstance(associacao, dict):
            continue
        moeda = str(associacao.get("moeda") or "").strip().upper()
        endereco = str(associacao.get("endereco") or "").strip()
        memo_tag = str(associacao.get("memo_tag") or "").strip()
        exchange = str(associacao.get("exchange") or "").strip()
        if not moeda or not endereco or not exchange:
            continue

        corretora_destino = next(
            (
                item
                for item in (registros or [])
                if isinstance(item, dict)
                and str(item.get("nome") or "").strip().casefold()
                == exchange.casefold()
            ),
            None,
        )
        if corretora_destino is None:
            raise ValueError(f"A corretora {exchange} não está cadastrada.")

        enderecos = corretora_destino.setdefault("enderecos", [])
        if not isinstance(enderecos, list):
            enderecos = []
            corretora_destino["enderecos"] = enderecos
        ja_cadastrado = any(
            isinstance(item, dict)
            and str(item.get("moeda") or "").strip().upper() == moeda
            and str(item.get("endereco") or "").strip() == endereco
            and str(item.get("memo_tag") or "").strip() == memo_tag
            for item in enderecos
        )
        if ja_cadastrado:
            continue

        for corretora in registros or []:
            if not isinstance(corretora, dict):
                continue
            enderecos_existentes = corretora.get("enderecos") or []
            if not isinstance(enderecos_existentes, list):
                continue
            corretora["enderecos"] = [
                item
                for item in enderecos_existentes
                if not (
                    isinstance(item, dict)
                    and str(item.get("moeda") or "").strip().upper() == moeda
                    and str(item.get("endereco") or "").strip() == endereco
                    and str(item.get("memo_tag") or "").strip() == memo_tag
                )
            ]

        corretora_destino["enderecos"].append(
            {
                "moeda": moeda,
                "endereco": endereco,
                "rede": str(associacao.get("rede") or "").strip(),
                "memo_tag": memo_tag,
            }
        )
        atualizadas += 1
    return atualizadas


def _linhas_dust(dust: list, preco: PrecoBRL, avisos: list) -> list:
    linhas = []
    for evento in dust:
        ts = int(evento.get("operateTime") or 0)
        if not ts:
            continue
        dt = _dt_brt(ts)
        dia_utc = datetime.fromtimestamp(ts / 1000, timezone.utc).date()
        cotacao_bnb = preco.brl("BNB", dia_utc) or 0.0
        for i, det in enumerate(evento.get("userAssetDribbletDetails") or []):
            from_asset = str(det.get("fromAsset") or "").upper()
            to_asset = str(det.get("targetAsset") or "BNB").upper()
            qtd_from = _f(det.get("amount"))
            qtd_to = _f(det.get("transferedAmount"))
            if qtd_from <= 0 or qtd_to <= 0:
                continue
            valor_brl = qtd_to * cotacao_bnb
            if not valor_brl:
                valor_brl = qtd_from * (preco.brl(from_asset, dia_utc) or 0.0)
            ledger = f"dust:{evento.get('transId')}:{from_asset}:{i}"
            desc = f"Dust {qtd_from:g} {from_asset} -> {qtd_to:g} {to_asset}"

            if from_asset == "BRL":
                linhas.append(
                    _linha(
                        ledger=ledger, grupo=ledger, dt=dt, tipo="Compra",
                        moeda=to_asset, quantidade=qtd_to,
                        preco_brl=qtd_from / qtd_to if qtd_to else 0.0,
                        investimento_brl=qtd_from, fonte="dust", descricao=desc,
                        moeda_original="BRL", qtd_original=qtd_to,
                        preco_original=qtd_from / qtd_to if qtd_to else 0.0,
                        valor_original=qtd_from, suffix="|compra",
                        taxa_moeda="BRL",
                    )
                )
                linhas.append(
                    _linha(
                        ledger=ledger, grupo=ledger, dt=dt, tipo="Compra - Saída",
                        moeda="BRL", quantidade=-qtd_from, preco_brl=1.0,
                        investimento_brl=-qtd_from, fonte="dust", descricao=desc,
                        moeda_original="BRL", qtd_original=-qtd_from,
                        preco_original=1.0, valor_original=-qtd_from, suffix="|saida",
                    )
                )
                continue

            linhas.append(
                _linha(
                    ledger=ledger, grupo=ledger, dt=dt, tipo="Permuta - Saída",
                    moeda=from_asset, quantidade=-qtd_from,
                    preco_brl=valor_brl / qtd_from if qtd_from else 0.0,
                    investimento_brl=-valor_brl, fonte="dust", descricao=desc,
                    moeda_original=to_asset, qtd_original=-qtd_from,
                    preco_original=qtd_to / qtd_from if qtd_from else 0.0,
                    valor_original=-qtd_to, suffix="|saida",
                    taxa_moeda=from_asset,
                )
            )
            linhas.append(
                _linha(
                    ledger=ledger, grupo=ledger, dt=dt, tipo="Permuta - Entrada",
                    moeda=to_asset, quantidade=qtd_to,
                    preco_brl=valor_brl / qtd_to if qtd_to else 0.0,
                    investimento_brl=valor_brl, fonte="dust", descricao=desc,
                    moeda_original=to_asset, qtd_original=qtd_to,
                    preco_original=qtd_to / qtd_from if qtd_from else 0.0,
                    valor_original=qtd_to, suffix="|entrada",
                    taxa_moeda=from_asset,
                )
            )
    return linhas


# ---------------------------------------------------------------------------
# entrada principal
# ---------------------------------------------------------------------------


def coletar_operacoes(
    cfg: dict,
    inicio: date,
    fim: date,
    moedas_extras: Optional[Iterable[str]] = None,
    fontes: Optional[Iterable[str]] = None,
    quotes: Optional[Iterable[str]] = None,
    progresso: Optional[Callable[[float, str], None]] = None,
) -> tuple[list, dict]:
    """Le a API e devolve (linhas, diagnostico). Nao grava nada."""
    fontes = set(fontes or FONTES_PADRAO)
    quotes = tuple(quotes or QUOTES_PADRAO)
    api = BinanceAPI(cfg)
    inicio_dt = datetime.combine(inicio, datetime.min.time())
    fim_dt = datetime.combine(fim, datetime.max.time())
    inicio_ms, fim_ms = _ms(inicio_dt), _ms(fim_dt)
    avisos: list[str] = []
    info: dict = {"fontes": {}, "simbolos": 0, "avisos": avisos}

    def passo(frac: float, texto: str):
        if progresso:
            progresso(max(0.0, min(1.0, frac)), texto)

    # ---- 1. coleta das fontes nao-spot (tambem serve para descobrir ativos) ----
    passo(0.02, "Convert...")
    convert = _coletar_convert(api, inicio_ms, fim_ms) if "convert" in fontes else []
    passo(0.10, "Depositos PIX...")
    fiat_dep = _coletar_fiat(api, 0, inicio_ms, fim_ms) if "fiat_dep" in fontes else []
    passo(0.14, "Saques PIX...")
    fiat_wd = _coletar_fiat(api, 1, inicio_ms, fim_ms) if "fiat_wd" in fontes else []
    passo(0.18, "Depositos de cripto...")
    crypto_dep = _coletar_capital(api, "deposit", inicio_ms, fim_ms) if "crypto_dep" in fontes else []
    passo(0.24, "Saques de cripto...")
    crypto_wd = _coletar_capital(api, "withdraw", inicio_ms, fim_ms) if "crypto_wd" in fontes else []
    passo(0.30, "Poeira (Dust)...")
    dust = _coletar_dust(api, inicio_ms, fim_ms) if "dust" in fontes else []

    info["fontes"] = {
        "convert": len(convert),
        "fiat_dep": len(fiat_dep),
        "fiat_wd": len(fiat_wd),
        "crypto_dep": len(crypto_dep),
        "crypto_wd": len(crypto_wd),
        "dust": sum(len(e.get("userAssetDribbletDetails") or []) for e in dust),
    }

    # ---- 2. descoberta de ativos/pares ----
    passo(0.34, "Descobrindo moedas...")
    try:
        info_ex = api.exchange_info()
    except Exception as exc:
        raise BinanceAPIError("/api/v3/exchangeInfo", 0, None, str(exc))
    ativos = _descobrir_ativos(
        api, convert, fiat_dep, fiat_wd, crypto_dep, crypto_wd, dust, moedas_extras or []
    )
    simbolos = _simbolos_candidatos(info_ex, ativos, quotes)
    info["simbolos"] = len(simbolos)
    info["quotes"] = list(quotes)
    info["ativos"] = sorted(ativos)

    # ---- 3. trades spot em todos os pares descobertos ----
    # Nao existe "todas as operacoes" na API: myTrades e' por par. O filtro de
    # data vale dentro de cada par (my_trades pagina para tras e para na data
    # de corte), mas o numero de pares e' o que domina o tempo. Em serie sao
    # ~2 s por par; aqui vao 6 por vez, atualizando o progresso na thread
    # principal.
    trades_por_par = {}
    if "spot" in fontes:
        api._agora_ms()  # aquece o horario do servidor antes das threads

        def _buscar(par):
            symbol, _base, _quote = par
            try:
                return par, api.my_trades(symbol, inicio_ms, fim_ms), None
            except BinanceAPIError as exc:
                return par, None, exc

        with ThreadPoolExecutor(max_workers=WORKERS_SPOT) as pool:
            futuros = [pool.submit(_buscar, p) for p in simbolos]
            for feitos, fut in enumerate(as_completed(futuros), start=1):
                par, trades, exc = fut.result()
                passo(
                    0.36 + 0.56 * (feitos / max(len(simbolos), 1)),
                    f"Trades {par[0]} ({feitos}/{len(simbolos)})",
                )
                if exc is not None:
                    # par inexistente/indisponivel nao interrompe a coleta
                    if exc.code not in (-1121, -1100):
                        avisos.append(f"{par[0]}: {exc.msg}")
                    continue
                if trades:
                    trades_por_par[par] = trades

    # ---- 4. valorizacao + linhas ----
    passo(0.94, "Valorizando em BRL...")
    preco = PrecoBRL(api, inicio_ms, fim_ms)
    linhas = []
    if "spot" in fontes:
        linhas += _linhas_spot(trades_por_par, preco, avisos)
    if "convert" in fontes:
        linhas += _linhas_convert(convert, preco, avisos)
    if "fiat_dep" in fontes:
        linhas += _linhas_fiat(fiat_dep, "dep", preco, avisos)
    if "fiat_wd" in fontes:
        linhas += _linhas_fiat(fiat_wd, "wd", preco, avisos)
    if "crypto_dep" in fontes:
        linhas += _linhas_crypto(crypto_dep, "dep", preco, avisos)
    if "crypto_wd" in fontes:
        linhas += _linhas_crypto(crypto_wd, "wd", preco, avisos)
    if "dust" in fontes:
        linhas += _linhas_dust(dust, preco, avisos)

    # ---- 5. ordenacao e marcacao de mesmo minuto ----
    _ORDEM_FONTE = {k: i for i, k in enumerate(FONTES.keys())}
    _ORDEM_TIPO = {
        "Compra": 0, "Compra - Saída": 1,
        "Venda - Entrada": 0, "Venda - Saída": 1,
        "Permuta - Entrada": 0, "Permuta - Saída": 1,
        "Depósito": 0, "Retirada": 1, "Transferência": 0,
    }
    linhas.sort(key=lambda l: (l["_dt"], _ORDEM_FONTE.get(l["_fonte"], 9), _ORDEM_TIPO.get(l["Tipo"], 9), l["_id"]))
    from collections import Counter
    contagem = Counter(l["DataMinuto"] for l in linhas)
    for l in linhas:
        l["_mesmo_minuto"] = contagem[l["DataMinuto"]] >= 2

    info["linhas"] = len(linhas)
    info["por_tipo"] = dict(Counter(l["Tipo"] for l in linhas))
    info["por_fonte"] = dict(Counter(l["_fonte"] for l in linhas))
    info["pares_com_trades"] = len(trades_por_par)
    info["trades_encontrados"] = sum(len(v) for v in trades_por_par.values())
    info["sem_preco"] = sum(1 for l in linhas if abs(_f(l.get("Investimento"))) < 1e-12 and abs(_f(l.get("Quantidade"))) > 0)
    _cache_gravar(api.cache)
    passo(1.0, "Concluido")
    return linhas, info
