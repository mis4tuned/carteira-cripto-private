# -*- coding: utf-8 -*-
"""
Binance API - puxa as operacoes da Binance e grava no transactions.csv.
"""

import hashlib
import hmac
import io
import json
import os
import shutil
import time
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta

import pandas as pd
import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from utils.mobile_layout import apply_mobile_layout, configure_page, is_embedded
from utils.binance_api import (
    QUOTES,
    QUOTES_PADRAO,
    atualizar_enderecos_corretoras,
    coletar_operacoes,
    encontrar_corretora_destino,
    filtrar_grupos_existentes,
    FONTES,
)
from utils.csv_sync import mark_csv_synced, monitor_csv
from utils.system_backup import render_system_backup_ui
from utils.transferencias import (
    calcular_custo_transferencia,
    criar_linha_transferencia_entrada,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "binance_config.json")
CSV_PATH = os.path.join(BASE_DIR, "transactions.csv")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
HIST_PATH = os.path.join(BASE_DIR, "binance_importados.json")

BASE_URLS = {
    "Producao - api.binance.com": "https://api.binance.com",
    "Testnet - testnet.binance.vision": "https://testnet.binance.vision",
}
URL_API_MANAGEMENT = "https://www.binance.com/en/my/settings/api-management"

DATA_FMT_LEITURA = "%d/%m/%Y %H:%M:%S"
DATA_FMT_SAIDA = "%d/%m/%Y %H:%M"


def ler_cfg():
    if os.environ.get("PORTFOLIO_CLOUD") == "1":
        override = st.session_state.get("_cloud_binance_config")
        if override:
            return dict(override)
        try:
            secret = st.secrets["binance"]
        except (KeyError, StreamlitSecretNotFoundError):
            secret = {}
        if secret.get("key") and secret.get("secret"):
            return {
                "key": secret["key"],
                "secret": secret["secret"],
                "base_url": secret.get("base_url", "https://api.binance.com"),
                "recvWindow": secret.get("recvWindow", 60000),
            }
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def salvar_cfg(cfg):
    if os.environ.get("PORTFOLIO_CLOUD") == "1":
        st.session_state["_cloud_binance_config"] = dict(cfg)
        return
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def ler_hist():
    try:
        with open(HIST_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return d.get("ids") or {}
    except Exception:
        return {}


def gravar_hist(ids):
    os.makedirs(BASE_DIR, exist_ok=True)
    with open(HIST_PATH, "w", encoding="utf-8") as f:
        json.dump({"ids": ids}, f, ensure_ascii=False, indent=2)


def base_de(cfg):
    return cfg.get("base_url") or "https://api.binance.com"


def obter_timestamp_servidor(base):
    try:
        r = requests.get(base + "/api/v3/time", timeout=5)
        if r.status_code == 200:
            return int(r.json().get("serverTime"))
    except Exception:
        pass
    return None


def assinar(cfg, params):
    query = urllib.parse.urlencode(params)
    assinatura = hmac.new(cfg["secret"].encode("utf-8"), query.encode("utf-8"), hashlib.sha256).hexdigest()
    return query + "&signature=" + assinatura


def binance_get(cfg, path, params=None):
    base = base_de(cfg)
    for tentativa in range(4):
        p = dict(params or {})
        ts = obter_timestamp_servidor(base)
        p["timestamp"] = ts if ts is not None else int(time.time() * 1000)
        if cfg.get("recvWindow"):
            p["recvWindow"] = int(cfg["recvWindow"])
        query = assinar(cfg, p)
        r = requests.get(base + path + "?" + query, headers={"X-MBX-APIKEY": cfg["key"]}, timeout=30)
        if r.status_code == 429 or r.status_code == 418:
            espera = int(r.headers.get("Retry-After", "5"))
            time.sleep(min(espera, 30))
            continue
        if r.status_code >= 400:
            try:
                detalhe = r.json()
            except Exception:
                detalhe = r.text
            raise Exception(f"{path} -> {r.status_code}: {detalhe}")
        return r.json()
    raise Exception(f"{path} -> muitas tentativas (rate limit)")


def carregar_csv():
    df = pd.read_csv(CSV_PATH)
    mark_csv_synced(CSV_PATH, "binance")
    for col in ("Quantidade", "Preço", "Investimento", "Taxa (%)", "Taxa Quantidade", "Preco"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    for col in ("Moeda", "Taxa Moeda"):
        if col in df.columns:
            df[col] = df[col].astype(str).str.upper()
    for col in ("Tipo", "Corretora"):
        if col in df.columns:
            df[col] = df[col].astype(str)
    return df


# ---------------------------------------------------------------------------
# Importacao no formato do "Adicionar Operacao" (app_rapido.py)
# ---------------------------------------------------------------------------
# A coleta devolve as linhas prontas (utils/binance_api.py). Aqui elas sao
# agrupadas por operacao, conferidas contra o CSV e exibidas em ordem
# cronologica. Nada e gravado sem o clique em "Gravar".

COLUNAS_CSV = [
    "Data", "Moeda", "Quantidade", "Preço", "Investimento", "Taxa (%)",
    "Taxa Moeda", "Taxa Quantidade", "Tipo", "Corretora", "Preco", "Index",
    "DataHoraCompleta",
]

FONTE_ROTULO = {
    "spot": "Spot",
    "convert": "Convert",
    "fiat_dep": "PIX depósito",
    "fiat_wd": "PIX saque",
    "crypto_dep": "Depósito cripto",
    "crypto_wd": "Saque cripto",
    "dust": "Poeira (Dust)",
}

def _sig_csv(linha):
    """Assinatura semantica: o Index do CSV e' numerico, nao identifica a origem."""
    return (
        str(linha.get("DataMinuto") or linha.get("Data") or "")[:16],
        str(linha.get("Moeda") or "").upper(),
        str(linha.get("Tipo") or "").strip(),
        round(float(linha.get("Quantidade") or 0), 8),
    )


def assinaturas_csv(df):
    from collections import Counter

    cont = Counter()
    if df is None or df.empty:
        return cont
    for _, r in df.iterrows():
        cont[
            (
                str(r.get("Data") or "")[:16],
                str(r.get("Moeda") or "").upper(),
                str(r.get("Tipo") or "").strip(),
                round(float(r.get("Quantidade") or 0), 8),
            )
        ] += 1
    return cont


def _ledger_esta_no_csv(registro, sigs):
    """True quando as linhas guardadas no ledger ainda batem com o CSV.

    O ledger evita duplicar operacoes cuja assinatura muda um pouco (taxa
    embutida, arredondamento). Mas ele nao manda mais que o CSV: se o arquivo
    foi restaurado para antes da importacao, o registro fica orfao e a
    operacao precisa voltar como nova, senao nunca mais poderia ser gravada.
    """
    try:
        chaves = [
            (str(d)[:16], str(m).upper(), str(t).strip(), round(float(q), 8))
            for d, m, q, t in (registro or [])
        ]
    except Exception:
        return True  # registro ilegivel: prefere nao duplicar
    return bool(chaves) and all(sigs.get(c, 0) > 0 for c in chaves)


def _bonito(texto):
    """Encurta '1,234.00000000 BRL' para '1,234 BRL' so' na exibicao.

    O CSV continua com as 8 casas; isto vale apenas para os cards da tela.
    """
    partes = []
    for pedaco in str(texto or "").split(" + "):
        pedaco = pedaco.strip()
        if not pedaco:
            continue
        num, _, moeda = pedaco.partition(" ")
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            partes.append(pedaco)
            continue
        txt = f"{v:,.8f}".rstrip("0").rstrip(".")
        partes.append(f"{txt} {moeda}".strip())
    return " + ".join(partes)


def agrupar_operacoes(linhas, hist, sigs):
    """Agrupa as linhas por operacao e classifica contra o CSV/historico."""
    ordem = {}
    for l in linhas:
        ordem.setdefault(l["_grupo"], []).append(l)

    grupos = []
    for ledger, rows in ordem.items():
        principais = [r for r in rows if not (r["Tipo"] == "Retirada" and len(rows) > 1)]
        tipos = {r["Tipo"] for r in rows}
        if "Compra" in tipos:
            operacao = "Compra"
        elif any(t.startswith("Venda") for t in tipos):
            operacao = "Venda"
        elif any(t.startswith("Permuta") for t in tipos):
            operacao = "Permuta"
        elif "Depósito" in tipos:
            operacao = "Depósito"
        elif "Transferência" in tipos:
            operacao = "Transferência"
        else:
            operacao = "Retirada"

        negativas = [r for r in principais if float(r["Quantidade"]) < 0]
        positivas = [r for r in principais if float(r["Quantidade"]) > 0]
        valor = max((abs(float(r["Investimento"])) for r in principais), default=0.0)

        # A taxa aparece nas duas pernas da mesma operacao (Compra/Venda/Permuta
        # gravam o mesmo valor nas linhas), entao o maior valor e' o da operacao.
        # A perna "Retirada" da taxa fica de fora: ela ja' e' o efeito da taxa.
        taxas = []
        for r in principais:
            qtd = float(r.get("Taxa Quantidade") or 0)
            moeda = str(r.get("Taxa Moeda") or "").strip().upper()
            if qtd > 0 and moeda and moeda != "NAN":
                taxas.append((qtd, moeda))
        if taxas:
            qtd, moeda = max(taxas, key=lambda t: t[0])
            taxa_txt = f"{qtd:,.8f} {moeda}"
        else:
            taxa_txt = "—"

        de = " + ".join(
            f"{abs(float(r['Quantidade'])):,.8f} {r['Moeda']}" for r in negativas
        )
        para = " + ".join(
            f"{float(r['Quantidade']):,.8f} {r['Moeda']}" for r in positivas
        )
        if not negativas and operacao == "Compra":
            de = f"{valor:,.2f} BRL"
        if not positivas and operacao == "Venda":
            para = f"{valor:,.2f} BRL"

        bateram = sum(1 for r in rows if sigs.get(_sig_csv(r), 0) > 0)
        if bateram == len(rows):
            situacao = "já existe no CSV"
        elif bateram:
            situacao = "parcial no CSV"
        elif ledger in hist and _ledger_esta_no_csv(hist[ledger], sigs):
            # O CSV e' a fonte da verdade: se o ledger diz "importada" mas as
            # linhas nao estao mais no arquivo (CSV restaurado/limpo), a
            # operacao volta como nova e pode ser gravada de novo.
            situacao = "já importada"
        else:
            situacao = "nova"

        grupos.append(
            {
                "_grupo": ledger,
                "_linhas": rows,
                # A lista mostra o horario real da API (com segundos); o CSV
                # continua no formato dele (minuto), que e' o que o app le.
                "Data": rows[0].get("DataCompleta") or rows[0]["DataMinuto"],
                "Operação": operacao,
                "De": de,
                "Para": para,
                "Taxa": taxa_txt,
                "Valor (R$)": valor,
                "Fonte": FONTE_ROTULO.get(rows[0].get("_fonte", ""), rows[0].get("_fonte", "")),
                "Situação": situacao,
                "_nova": situacao == "nova",
            }
        )
    return grupos


def _indices_das_linhas(grupos, proximo_index):
    """Assign one shared Index to each operation or transfer pair."""
    indices = []
    indices_transferencias = {}
    proximo_index_transferencia = proximo_index + len(grupos)
    for i, grupo in enumerate(grupos):
        for linha in grupo["_linhas"]:
            par = linha.get("_transfer_pair")
            if par:
                if par not in indices_transferencias:
                    indices_transferencias[par] = float(proximo_index_transferencia)
                    proximo_index_transferencia += 1
                indices.append(indices_transferencias[par])
            else:
                indices.append(float(proximo_index + i))
    return indices


def _qtd_e_ativo(texto):
    """'1,234.50000000 BRL' -> (1234.5, 'BRL'). Ignora vazio e '—'."""
    txt = str(texto or "").strip()
    if not txt or txt == "—":
        return None
    num, _, ativo = txt.partition(" ")
    ativo = ativo.strip().upper()
    if not ativo:
        return None
    try:
        return float(num.replace(",", "")), ativo
    except ValueError:
        return None


def _fmt_saldo(qtd):
    return f"{abs(qtd):,.8f}".rstrip("0").rstrip(".")


def _somar_lados(grupos):
    """Soma De/Para compensando o mesmo ativo dos dois lados.

    Ex.: 1 SOL + 3 SOL no 'De' e 2 SOL no 'Para' viram 2 SOL no 'De' e
    nada no 'Para' — exatamente o efeito de fundir as operacoes.
    """
    saldo = {}
    ordem = []
    for g in grupos:
        for bruto, sinal in ((g["De"], 1.0), (g["Para"], -1.0)):
            item = _qtd_e_ativo(bruto)
            if not item:
                continue
            qtd, ativo = item
            if ativo not in saldo:
                saldo[ativo] = 0.0
                ordem.append(ativo)
            saldo[ativo] += sinal * qtd

    de = [f"{_fmt_saldo(saldo[a])} {a}" for a in ordem if saldo[a] > 1e-12]
    para = [f"{_fmt_saldo(-saldo[a])} {a}" for a in ordem if saldo[a] < -1e-12]
    return (" + ".join(de) or "—"), (" + ".join(para) or "—")


def _somar_taxas(grupos):
    saldo = {}
    ordem = []
    for g in grupos:
        for pedaco in str(g["Taxa"] or "").split(" + "):
            item = _qtd_e_ativo(pedaco)
            if not item:
                continue
            qtd, ativo = item
            if ativo not in saldo:
                saldo[ativo] = 0.0
                ordem.append(ativo)
            saldo[ativo] += qtd
    partes = [f"{_fmt_saldo(saldo[a])} {a}" for a in ordem if saldo[a] > 1e-12]
    return " + ".join(partes) or "—"


def _agrupar_pares(grupos):
    """Soma as pernas apenas dentro do mesmo par de moedas."""
    pares = {}
    ordem = []
    for grupo in grupos:
        pares_existentes = grupo.get("_pares") or {}
        if pares_existentes:
            for chave, valores in pares_existentes.items():
                if chave not in pares:
                    pares[chave] = [0.0, 0.0]
                    ordem.append(chave)
                pares[chave][0] += valores[0]
                pares[chave][1] += valores[1]
            continue
        de_itens = [
            _qtd_e_ativo(item) for item in str(grupo.get("De") or "").split(" + ")
        ]
        para_itens = [
            _qtd_e_ativo(item) for item in str(grupo.get("Para") or "").split(" + ")
        ]
        if (
            len(de_itens) != 1
            or len(para_itens) != 1
            or not de_itens[0]
            or not para_itens[0]
        ):
            continue
        de, para = de_itens[0], para_itens[0]
        chave = (de[1], para[1])
        if chave not in pares:
            pares[chave] = [0.0, 0.0]
            ordem.append(chave)
        pares[chave][0] += de[0]
        pares[chave][1] += para[0]

    return {chave: pares[chave] for chave in ordem}


def _somar_pares(grupos):
    """Formata os totais por par, sem misturar ativos de pares diferentes."""
    pares = _agrupar_pares(grupos)
    return " + ".join(
        f"{_fmt_saldo(valores[0])} {chave[0]} → "
        f"{_fmt_saldo(valores[1])} {chave[1]} ({chave[0]}/{chave[1]})"
        for chave, valores in pares.items()
    )


def _chave_fusao(g):
    """Chave estavel de um card, para marcar/fundir entre reruns."""
    return str(g["_grupo"])


def _pares_do_grupo(grupo):
    """Retorna os pares de mercado do grupo sem considerar a direcao da ordem."""
    pares_direcionais = _agrupar_pares([grupo])
    return {
        tuple(sorted(par))
        for par in pares_direcionais
        if len(par) == 2 and par[0] != par[1]
    }


def _pares_horario_duplicados(grupos):
    """Pares de mercado negociados por mais de uma operacao no mesmo minuto."""
    contagem = Counter(
        (str(g.get("Data") or "")[:16], par)
        for g in grupos
        for par in _pares_do_grupo(g)
    )
    return {chave for chave, total in contagem.items() if total > 1}


def _combinar_grupos(gs):
    """Junta 2+ operacoes em um card so, na ordem cronologica."""
    linhas = sorted(
        [r for g in gs for r in g["_linhas"]], key=lambda r: (r["_dt"], r["_id"])
    )
    de, para = _somar_lados(gs)
    tipos = []
    for g in gs:
        if g["Operação"] not in tipos:
            tipos.append(g["Operação"])
    fontes = []
    for g in gs:
        if g["Fonte"] not in fontes:
            fontes.append(g["Fonte"])
    originais = []
    for g in gs:
        for o in g.get("_originais") or [_chave_fusao(g)]:
            if o not in originais:
                originais.append(o)

    if all(g["_nova"] for g in gs):
        situacao = "nova"
    elif any(g["_nova"] for g in gs):
        situacao = "parcial no CSV"
    else:
        situacao = "já existe no CSV"

    return {
        "_grupo": "+".join(originais),
        "_originais": originais,
        "_fundido": [f'{g["Data"]} · {g["Operação"]} · {_bonito(g["De"])} → {_bonito(g["Para"])}' for g in gs],
        "_linhas": linhas,
        "_pares": _agrupar_pares(gs),
        # O card mostra o horario do primeiro movimento; cada linha mantem o
        # proprio horario no CSV.
        "Data": linhas[0].get("DataCompleta") or linhas[0]["DataMinuto"],
        "Operação": " + ".join(tipos),
        "De": de,
        "Para": para,
        "Pares": _somar_pares(gs),
        "Taxa": _somar_taxas(gs),
        "Valor (R$)": sum(g["Valor (R$)"] for g in gs),
        "Fonte": " + ".join(fontes),
        "Situação": situacao,
        "_nova": situacao != "já existe no CSV",
    }


def fundir_grupos(grupos, blocos):
    """Aplica os blocos de fusao (listas de chaves) e devolve a lista nova.

    Cada bloco vira um card unico, na posicao do primeiro membro; a ordem
    cronologica dos demais cards nao muda.
    """
    if not blocos:
        return grupos

    bloco_de = {}
    for i, bloco in enumerate(blocos):
        for chave in bloco:
            bloco_de.setdefault(chave, i)

    membros = {i: [] for i in range(len(blocos))}
    for g in grupos:
        i = bloco_de.get(_chave_fusao(g))
        if i is not None:
            membros[i].append(g)

    saida = []
    emitido = set()
    for g in grupos:
        i = bloco_de.get(_chave_fusao(g))
        if i is None:
            saida.append(g)
            continue
        if i in emitido:
            continue
        emitido.add(i)
        if len(membros[i]) > 1:
            saida.append(_combinar_grupos(membros[i]))
        else:
            saida.append(g)
    return saida


def _chaves_do_card(g):
    """Chaves das operacoes originais que formam o card (1 ou N)."""
    return tuple(g.get("_originais") or [_chave_fusao(g)])


def _html_card(g, badge=""):
    """HTML dos detalhes do card, com pago, recebido e taxa lado a lado."""
    de = _bonito(g["De"]) or "—"
    para = _bonito(g["Para"]) or "—"
    taxa = _bonito(g["Taxa"]) or "—"
    pares = _bonito(g.get("Pares") or "")
    linha_pares = (
        f'<div class="bi-linha"><span class="bi-rot">Pares somados</span>'
        f'<span class="bi-meta">{pares}</span></div>'
        if pares else ""
    )
    # Um unico bloco: em blocos separados o Streamlit encosta o texto.
    return (
        f'<div class="bi-topo"><b>{g["Data"]}</b>'
        f'<span class="bi-sep">·</span>'
        f'<b>{g["Operação"]}</b> {badge}'
        f'<span class="bi-fonte">{g["Fonte"]}</span></div>'
        f'<div class="bi-resumo">'
        f'<div class="bi-campo"><span class="bi-rot">De (Pago/Enviado)</span>'
        f'<span class="bi-mov">{de}</span></div>'
        f'<div class="bi-campo"><span class="bi-rot">Para (Recebido)</span>'
        f'<span class="bi-mov">{para}</span></div>'
        f'<div class="bi-campo"><span class="bi-rot">Taxa</span>'
        f'<span class="bi-meta">{taxa}</span></div></div>'
        f'{linha_pares}'
    )


def _selecionados():
    """Cards marcados na caixa Juntar, sempre como tuplas de chaves."""
    sel = st.session_state.get("bi_pino") or []
    if sel and all(isinstance(x, str) for x in sel):
        sel = [tuple(sel)]
    return [tuple(sorted(c)) for c in sel]


def _clique_card(chaves_card):
    """Clique no card: marca/desmarca a operacao na soma.

    Os cards marcados NAO somem: continuam na lista para poder desmarcar.
    O card com a soma e' desenhado logo abaixo do ultimo marcado.
    """
    atual = tuple(sorted(chaves_card))
    sel = _selecionados()
    if atual in sel:
        sel = [c for c in sel if c != atual]
    else:
        sel.append(atual)
    st.session_state["bi_pino"] = sel or None


def _juntar_selecionados():
    """Confirma a juncao dos cards marcados (botao do card de soma)."""
    sel = _selecionados()
    if len(sel) < 2:
        return
    novo = tuple(sorted({c for card in sel for c in card}))
    fusoes = [
        tuple(b) for b in (st.session_state.get("bi_fusoes") or [])
    ]
    # A fusao nova absorve as antigas que tocam os mesmos cards.
    fusoes = [b for b in fusoes if not (set(b) & set(novo))]
    st.session_state["bi_fusoes"] = fusoes + [novo]
    st.session_state["bi_pino"] = None


def _limpar_selecao():
    st.session_state["bi_pino"] = None


def _desfazer_fusoes():
    st.session_state["bi_fusoes"] = []
    st.session_state["bi_pino"] = None


def gravar_grupos(grupos, proximo_index):
    """Grava as operacoes escolhidas. So e' chamada no clique em Gravar.

    As linhas novas sao anexadas ao arquivo. Na primeira gravacao, uma coluna
    opcional DataHoraCompleta e adicionada aos registros antigos em branco,
    apos criar backup; os valores historicos nao mudam. O Index identifica a
    OPERACAO (as pernas da mesma operacao compartilham o numero, como ja
    acontece nas linhas mais novas do arquivo e no app_rapido.py).
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(CSV_PATH, os.path.join(BACKUP_DIR, f"transactions_antes_{stamp}.csv"))

    linhas = []
    for g in grupos:
        for r in g["_linhas"]:
            linhas.append(dict(r))
    novo = pd.DataFrame(linhas)
    novo["Index"] = _indices_das_linhas(grupos, proximo_index)
    if "DataCompleta" in novo.columns:
        novo["DataHoraCompleta"] = novo["DataCompleta"].fillna("")
    else:
        novo["DataHoraCompleta"] = ""
    novo = novo.reindex(columns=COLUNAS_CSV)

    # Serializa so as linhas novas no mesmo estilo do pandas que gerou o CSV.
    buf = io.StringIO()
    novo.to_csv(buf, index=False, header=False, lineterminator="\r\n")
    bloco = buf.getvalue().encode("utf-8")

    atual_df = pd.read_csv(CSV_PATH)
    if "DataHoraCompleta" not in atual_df.columns:
        # A copia de seguranca ja foi criada; a migracao adiciona apenas a coluna
        # opcional, deixando todos os valores historicos existentes intactos.
        atual_df["DataHoraCompleta"] = ""
        atual_df.to_csv(CSV_PATH, index=False, encoding="utf-8")

    with open(CSV_PATH, "rb") as f:
        atual = f.read()
    if atual and not atual.endswith(b"\n"):
        bloco = b"\r\n" + bloco
    with open(CSV_PATH, "ab") as f:
        f.write(bloco)

    mark_csv_synced(CSV_PATH, "binance")

    hist = ler_hist()
    for g in grupos:
        hist[g["_grupo"]] = True
    gravar_hist(hist)
    return len(novo)


def _nomes_corretoras_destino():
    caminho = os.path.join(BASE_DIR, "corretoras.json")
    with open(caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    registros = dados.get("corretoras", []) if isinstance(dados, dict) else []
    nomes = sorted(
        {
            str(registro.get("nome") or "").strip()
            for registro in registros
            if isinstance(registro, dict)
            and str(registro.get("nome") or "").strip()
            and str(registro.get("nome") or "").strip().casefold() != "binance"
        },
        key=str.casefold,
    )
    return nomes


def _mapeamentos_endereco_destino():
    caminho = os.path.join(BASE_DIR, "corretoras.json")
    with open(caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    if not isinstance(dados, dict) or not isinstance(dados.get("corretoras"), list):
        raise ValueError("O arquivo corretoras.json não contém uma lista válida de corretoras.")

    registros = dados["corretoras"]
    mapeamentos_legados = cfg.get("destinos_endereco") or []
    pendentes = []
    migrado = False
    for legado in mapeamentos_legados if isinstance(mapeamentos_legados, list) else []:
        if not isinstance(legado, dict):
            continue
        nome_destino = str(legado.get("exchange") or "").strip()
        moeda = str(legado.get("moeda") or "").strip().upper()
        endereco = str(legado.get("address") or "").strip()
        rede = str(legado.get("network") or "").strip()
        memo_tag = str(legado.get("memo_tag") or "").strip()
        corretora = next(
            (
                item
                for item in registros
                if isinstance(item, dict)
                and str(item.get("nome") or "").strip().casefold()
                == nome_destino.casefold()
            ),
            None,
        )
        if not corretora or not endereco:
            pendentes.append(legado)
            continue
        enderecos = corretora.setdefault("enderecos", [])
        if not isinstance(enderecos, list):
            enderecos = []
            corretora["enderecos"] = enderecos
        duplicado = any(
            isinstance(item, dict)
            and str(item.get("endereco") or "").strip() == endereco
            and str(item.get("moeda") or "").strip().upper() == moeda
            and str(item.get("rede") or "").strip().casefold() == rede.casefold()
            and str(item.get("memo_tag") or "").strip() == memo_tag
            for item in enderecos
        )
        if not duplicado:
            enderecos.append(
                {
                    "moeda": moeda,
                    "endereco": endereco,
                    "rede": rede,
                    "memo_tag": memo_tag,
                }
            )
        migrado = True

    if migrado:
        with open(caminho, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        cfg_atualizado = ler_cfg()
        if pendentes:
            cfg_atualizado["destinos_endereco"] = pendentes
        else:
            cfg_atualizado.pop("destinos_endereco", None)
        salvar_cfg(cfg_atualizado)

    mapeamentos = []
    for corretora in registros:
        if not isinstance(corretora, dict):
            continue
        nome = str(corretora.get("nome") or "").strip()
        for endereco in corretora.get("enderecos") or []:
            if not isinstance(endereco, dict):
                continue
            valor = str(endereco.get("endereco") or "").strip()
            if not nome or not valor:
                continue
            mapeamentos.append(
                {
                    "moeda": str(endereco.get("moeda") or "").strip().upper(),
                    "address": valor,
                    "network": str(endereco.get("rede") or "").strip(),
                    "memo_tag": str(endereco.get("memo_tag") or "").strip(),
                    "exchange": nome,
                }
            )
    return mapeamentos


def _salvar_associacoes_destino(grupos, destinos, mapeamentos_existentes):
    """Persist manually chosen withdrawal destinations after CSV save."""
    caminho = os.path.join(BASE_DIR, "corretoras.json")
    with open(caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    if not isinstance(dados, dict) or not isinstance(dados.get("corretoras"), list):
        raise ValueError("O arquivo corretoras.json não contém uma lista válida de corretoras.")

    registros = dados["corretoras"]
    associacoes = []
    for grupo in grupos:
        for linha in grupo.get("_linhas", []):
            if (
                linha.get("_fonte") != "crypto_wd"
                or float(linha.get("Quantidade") or 0) >= 0
            ):
                continue
            endereco = str(linha.get("_endereco_destino") or "").strip()
            moeda = str(linha.get("Moeda") or "").strip().upper()
            memo_tag = str(linha.get("_memo_destino") or "").strip()
            corretora_destino = str(
                destinos.get(str(linha.get("_id") or "")) or ""
            ).strip()
            if not endereco or not moeda or not corretora_destino:
                continue

            associacao_atual = encontrar_corretora_destino(
                endereco,
                linha.get("_rede"),
                mapeamentos_existentes,
                memo_tag,
                moeda,
            )
            if associacao_atual == corretora_destino:
                continue
            associacoes.append(
                {
                    "moeda": moeda,
                    "endereco": endereco,
                    "rede": str(linha.get("_rede") or "").strip(),
                    "memo_tag": memo_tag,
                    "exchange": corretora_destino,
                }
            )

    if not associacoes:
        return 0

    salvas = atualizar_enderecos_corretoras(registros, associacoes)

    if salvas:
        with open(caminho, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
    return salvas


def _preparar_grupos_com_destinos(grupos, destinos, df_bin):
    """Add one CMP-costed destination leg for each selected crypto withdrawal."""
    precisa_custo = any(
        grupo.get("_nova")
        and linha.get("_fonte") == "crypto_wd"
        and float(linha.get("Quantidade") or 0) < 0
        and destinos.get(str(linha.get("_id") or ""))
        for grupo in grupos
        for linha in grupo["_linhas"]
    )
    stakings = None
    if precisa_custo:
        caminho_stakings = os.path.join(BASE_DIR, "stakings.csv")
        stakings = pd.read_csv(caminho_stakings) if os.path.isfile(caminho_stakings) else None
        if stakings is not None:
            if "corretora" not in stakings:
                stakings["corretora"] = "Binance"
            stakings["corretora"] = stakings["corretora"].fillna("Binance").astype(str)

    preparados = []
    erros = []
    for grupo in grupos:
        novo_grupo = dict(grupo)
        novas_linhas = []
        for linha in grupo["_linhas"]:
            saida = dict(linha)
            if saida.get("_fonte") != "crypto_wd" or float(saida.get("Quantidade") or 0) >= 0:
                novas_linhas.append(saida)
                continue

            if not grupo.get("_nova"):
                novas_linhas.append(saida)
                continue

            destino = destinos.get(str(saida.get("_id") or ""))
            if not destino:
                erros.append(
                    f"Selecione o destino para a transferência de "
                    f"{abs(float(saida['Quantidade'])):.8f} {saida['Moeda']}."
                )
                novas_linhas.append(saida)
                continue
            if destino.strip().casefold() == str(saida.get("Corretora") or "Binance").strip().casefold():
                erros.append("A carteira de destino precisa ser diferente da Binance.")
                novas_linhas.append(saida)
                continue

            custo, erro = calcular_custo_transferencia(df_bin, saida, stakings)
            if erro:
                erros.append(
                    f"{saida['Moeda']} {saida.get('DataMinuto')}: {erro}"
                )
                novas_linhas.append(saida)
                continue

            par = str(saida.get("_ledger") or saida.get("_id") or "")
            moeda = str(saida.get("Moeda") or "").strip().upper()
            moeda_taxa = str(saida.get("Taxa Moeda") or moeda).strip().upper()
            taxa = abs(float(saida.get("Taxa Quantidade") or 0.0))
            quantidade_saida = abs(float(saida.get("Quantidade") or 0.0))
            if taxa and moeda_taxa != moeda:
                erros.append(
                    f"A taxa do saque de {moeda} está em {moeda_taxa}; "
                    "o fluxo de transferência da calculadora só desconta taxa na moeda transferida."
                )
                novas_linhas.append(saida)
                continue
            quantidade_recebida = quantidade_saida - taxa
            if quantidade_recebida <= 0:
                erros.append(
                    f"A taxa do saque de {moeda} é maior ou igual à quantidade transferida."
                )
                novas_linhas.append(saida)
                continue

            saida["Investimento"] = -abs(float(custo or 0.0))
            saida["_transfer_pair"] = par
            entrada = criar_linha_transferencia_entrada(
                saida, destino, custo, quantidade_recebida
            )
            novas_linhas.extend((saida, entrada))

        novo_grupo["_linhas"] = novas_linhas
        preparados.append(novo_grupo)
    return preparados, erros


configure_page(page_title="API Binance", layout="wide", initial_sidebar_state="collapsed")
apply_mobile_layout()
monitor_csv(CSV_PATH, "binance")

def render_binance_system_backup_ui():
    render_system_backup_ui(
        BASE_DIR,
        files=(
            "app_binance.py",
            "utils/binance_api.py",
            "utils/csv_sync.py",
            "utils/system_backup.py",
            "utils/transferencias.py",
        ),
        key="binance_system_backup",
        scope="app_binance",
    )


st.markdown("<style>.block-container{padding-top:0 !important;padding-bottom:2rem;max-width:1400px;} [data-testid=\"stMainBlockContainer\"]{padding-top:0 !important;} [data-testid=\"stHeader\"],[data-testid=\"stToolbar\"]{display:none;} [data-testid=\"stSidebar\"],[data-testid=\"collapsedControl\"]{display:none;}</style>", unsafe_allow_html=True)

cfg = ler_cfg()
hist = ler_hist()

ABAS_BINANCE = ["🔑 API e chave", "📥 Importar operações"]


def _lembrar_aba_binance():
    st.session_state["binance_aba_preferida"] = st.session_state["binance_active_tab"]


if "binance_aba_preferida" not in st.session_state:
    st.session_state["binance_aba_preferida"] = ABAS_BINANCE[0]

aba_preferida = st.session_state["binance_aba_preferida"]
if aba_preferida not in ABAS_BINANCE:
    aba_preferida = ABAS_BINANCE[0]

tab1, tab2 = st.tabs(
    ABAS_BINANCE,
    default=aba_preferida,
    key="binance_active_tab",
    on_change=_lembrar_aba_binance,
)

with tab1:
    if not is_embedded():
        st.subheader("API Binance")
    st.caption("Importador de operações da Binance · acesso somente leitura")
    st.caption(f"[Abrir Binance API Management]({URL_API_MANAGEMENT})")
    with st.form("cfg_form"):
        nomes_base = list(BASE_URLS.keys())
        atual = cfg.get("base_url") or BASE_URLS[nomes_base[0]]
        idx_base = 0
        for i, n in enumerate(nomes_base):
            if BASE_URLS[n] == atual:
                idx_base = i
        c_ambiente, c_recv = st.columns(2)
        with c_ambiente:
            base = st.selectbox("Ambiente", nomes_base, index=idx_base)
        with c_recv:
            recv = st.number_input(
                "recvWindow (ms)",
                min_value=5000,
                max_value=60000,
                value=int(cfg.get("recvWindow", 5000)),
                step=1000,
            )
        c_key, c_secret = st.columns(2)
        with c_key:
            key = st.text_input("API Key", value=cfg.get("key", ""), type="password")
        with c_secret:
            secret = st.text_input(
                "Secret Key", value=cfg.get("secret", ""), type="password"
            )
        if st.form_submit_button("Salvar chave", type="primary"):
            cfg_atualizado = ler_cfg()
            cfg_atualizado.update(
                {
                    "base_url": BASE_URLS[base],
                    "key": key.strip(),
                    "secret": secret.strip(),
                    "recvWindow": int(recv),
                }
            )
            salvar_cfg(cfg_atualizado)
            st.success("Chave salva localmente")
            st.rerun()
    if cfg.get("key") and cfg.get("secret"):
        c1, c2, _ = st.columns([1, 1, 2])
        with c1:
            if st.button("Testar conexão", use_container_width=True):
                try:
                    d = binance_get(cfg, "/api/v3/account", {})
                    st.success("Conectado")
                    st.caption(f"canTrade: {d.get('canTrade')} | canDeposit: {d.get('canDeposit')} | canWithdraw: {d.get('canWithdraw')}")
                except Exception as e:
                    st.error(str(e))
        with c2:
            if st.button("Testar ping", use_container_width=True):
                try:
                    rr = requests.get(base_de(cfg) + "/api/v3/ping", timeout=10)
                    if rr.status_code == 200:
                        st.success("Ping OK")
                    else:
                        st.error(f"Ping falhou: {rr.status_code}")
                except Exception as e:
                    st.error(str(e))

    st.caption(
        "Os endereços de destino são cadastrados em Gestão de Corretoras no app "
        "da Calculadora e compartilhados com este importador."
    )

with tab2:
    with st.container(key="binance_importar"):
        CSS_IMPORT = """
        <style>
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"],
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlockBorderWrapper"] { gap: 0.35rem; }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 0.8rem;
            padding: 0.8rem 1rem;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stWidgetLabel"] p { font-size: 0.78rem; margin-bottom: 0.08rem; opacity: 0.65; }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stMetric"] {
            border: 1px solid rgba(128,128,128,0.28);
            border-radius: 6px;
            padding: 0.28rem 0.55rem;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stMetricLabel"] p { font-size: 0.7rem; margin: 0; }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stMetricValue"] p { font-size: 1.05rem; margin: 0; }
        div[role="tabpanel"]:has(.bi-escopo) hr { margin: 0.2rem 0; }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stTextInput"] input,
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stNumberInput"] input,
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stDateInput"] input { padding-top: 0.28rem; padding-bottom: 0.28rem; }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stCheckbox"] label { font-size: 0.82rem; }
        div[role="tabpanel"]:has(.bi-escopo) [class*="st-key-bi_periodo_btn_"] button {
            min-height: 2.55rem;
            padding: 0.35rem 0.55rem;
            border-radius: 0.65rem;
            font-size: 0.8rem;
            font-weight: 550;
            transition: border-color 120ms ease, background-color 120ms ease, transform 120ms ease;
        }
        div[role="tabpanel"]:has(.bi-escopo) [class*="st-key-bi_periodo_btn_"] button:hover {
            transform: translateY(-1px);
        }
        div[role="tabpanel"]:has(.bi-escopo) [class*="st-key-bi_importar_btn"] button {
            min-height: 2.8rem;
            border-radius: 0.65rem;
            font-weight: 650;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stSubheader"] {
            margin: 0.2rem 0 0.15rem;
        }
        /* --- cards de operacao (um por operacao) --- */
        .bi-card { display: none; }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-card) {
            padding: 1rem 1.1rem;
            border-radius: 10px;
            margin-bottom: 0.5rem;
            gap: 0.5rem;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-card) [data-testid="stMarkdownContainer"] {
            margin-bottom: 0;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-card) [data-testid="stMarkdownContainer"] p { margin: 0; }
        .bi-topo {
            font-size: 0.85rem;
            line-height: 1.5;
            margin: 0 0 0.45rem 0;
        }
        .bi-linha {
            display: grid;
            grid-template-columns: 10.5rem 1fr;
            gap: 0.6rem;
            align-items: baseline;
            margin: 0 0 0.35rem 0;
        }
        .bi-linha:last-child { margin-bottom: 0; }
        .bi-resumo {
            display: grid;
            grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(7rem, 0.65fr);
            gap: 0.9rem;
            align-items: start;
            margin: 0 0 0.35rem 0;
        }
        .bi-campo {
            display: flex;
            min-width: 0;
            flex-direction: column;
            gap: 0.12rem;
        }
        .bi-rot {
            font-size: 0.72rem;
            line-height: 1.5;
            opacity: 0.62;
            white-space: nowrap;
        }
        .bi-fonte {
            font-size: 0.7rem;
            opacity: 0.5;
            margin-left: 0.55rem;
            white-space: nowrap;
        }
        .bi-mov {
            font-size: 0.98rem;
            line-height: 1.6;
            margin: 0;
            font-variant-numeric: tabular-nums;
        }
        .bi-meta {
            font-size: 0.78rem;
            line-height: 1.6;
            margin: 0;
            opacity: 0.62;
            overflow-wrap: anywhere;
        }
        @media (max-width: 700px) {
            .bi-resumo { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
            .bi-campo:last-child { grid-column: 1 / -1; }
        }
        .bi-sep { opacity: 0.45; padding: 0 0.35rem; }
        .bi-valor {
            text-align: right;
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }
        .bi-badge {
            font-size: 0.66rem;
            padding: 0.02rem 0.4rem;
            border-radius: 999px;
            border: 1px solid currentColor;
            margin-left: 0.3rem;
            white-space: nowrap;
        }
        .bi-nova { color: #0a7d32; background: rgba(10, 125, 50, 0.10); }
        .bi-existe { color: #b23b3b; background: rgba(178, 59, 59, 0.10); }
        .bi-horario { color: #b3261e; background: rgba(217, 48, 37, 0.14); border-color: #b3261e; }
        .bi-fusao { color: #1a4fb4; background: rgba(26, 79, 180, 0.10); border-color: #1a4fb4; }
        /* cards do mesmo par no mesmo minuto */
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-simult) {
            border: 2px solid #d93025 !important;
            box-shadow: 0 0 0 2px rgba(217, 48, 37, 0.16);
        }
        /* card clicavel: botao invisivel cobrindo o card (menos o checkbox) */
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-card) {
            position: relative;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stElementContainer"][class*="st-key-bi_clique_"] {
            position: absolute;
            top: 0;
            right: 0;
            bottom: 0;
            left: 5rem;
            width: auto !important;
            height: auto !important;
            max-width: none !important;
            z-index: 4;
            margin: 0;
            opacity: 0;
        }
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stElementContainer"][class*="st-key-bi_clique_"] [data-testid="stButton"],
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stElementContainer"][class*="st-key-bi_clique_"] [data-testid="stButton"] button {
            height: 100%;
            width: 100%;
            margin: 0;
            cursor: pointer;
        }
        /* card marcado esperando/composto: clique de novo para desmarcar */
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-pino) {
            border: 2px dashed #1a4fb4 !important;
            box-shadow: 0 0 0 3px rgba(26, 79, 180, 0.14);
        }
        .bi-pino-selo { color: #1a4fb4; background: rgba(26, 79, 180, 0.12); border-color: #1a4fb4; font-weight: 600; }
        /* card da soma (previa do que sera juntado) */
        div[role="tabpanel"]:has(.bi-escopo) [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .bi-soma) {
            border: 2px solid #e0a800 !important;
            background: rgba(255, 193, 7, 0.07);
            box-shadow: 0 0 0 3px rgba(224, 168, 0, 0.16);
        }
        .bi-soma-selo { color: #302400; background: #ffd54f; border-color: #e0a800; font-weight: 600; }
        .bi-soma-ico { font-size: 1.15rem; line-height: 1.6; text-align: center; }
        </style>
        """
        st.markdown(CSS_IMPORT, unsafe_allow_html=True)
        st.markdown('<div class="bi-escopo"></div>', unsafe_allow_html=True)

        if not (cfg.get("key") and cfg.get("secret")):
            st.warning("Configure a chave na aba 'API e chave' primeiro.")
            render_binance_system_backup_ui()
            st.stop()
        if not os.path.exists(CSV_PATH):
            st.error("transactions.csv não encontrado")
            render_binance_system_backup_ui()
            st.stop()

        df_bin = carregar_csv()

        def saldo_brl_csv(df):
            if "Moeda" not in df.columns:
                return 0.0
            sub = df[df["Moeda"] == "BRL"]
            return float(pd.to_numeric(sub["Quantidade"], errors="coerce").sum())

        def moedas_do_csv(df):
            """Ativos que a planilha ja usa.

            A descoberta de pares nao pode depender so do saldo atual: uma moeda
            vendida ate' zerar (ou recebida e transferida) some das contas e a
            operacao dela nunca seria encontrada. O CSV guarda tudo que ja passou
            por aqui, entao ele entra como semente.
            """
            vals = set()
            for col in ("Moeda", "Taxa Moeda"):
                if col in df.columns:
                    vals |= {str(v).strip().upper() for v in df[col].dropna()}
            return sorted(v for v in vals if v and v not in ("NAN", "NONE"))

        def mostrar_preview(linhas, caption):
            st.subheader("O que será gravado")
            d = pd.DataFrame(linhas)
            if "DataHoraCompleta" not in d.columns and "DataCompleta" in d.columns:
                d["DataHoraCompleta"] = d["DataCompleta"]
            for col in COLUNAS_CSV:
                if col not in d.columns:
                    d[col] = "" if col in ("Preco", "Index") else pd.NA
            d = d[COLUNAS_CSV].copy()
            for col in ("Quantidade", "Preço", "Investimento", "Taxa Quantidade"):
                d[col] = d[col].map(lambda v: f"{float(v):,.8f}" if pd.notna(v) else "")
            st.dataframe(d, width="stretch", hide_index=True)
            st.caption(caption)

        if "_flash_bin" in st.session_state:
            st.success(st.session_state.pop("_flash_bin"))
        if "_flash_bin_warning" in st.session_state:
            st.warning(st.session_state.pop("_flash_bin_warning"))

        ultima = pd.to_datetime(df_bin["Data"], format=DATA_FMT_SAIDA, errors="coerce").max()
        with st.container(border=True):
            cab, m1, m2, m3, slot_gravar = st.columns(
                [2.5, 1, 1, 1.35, 1.8], vertical_alignment="center"
            )
            with cab:
                st.markdown("### 📥 Importar operações")
                st.caption("Consulte, revise e grave novas operações.")
            m1.metric("Saldo BRL", f"R$ {saldo_brl_csv(df_bin):,.2f}")
            m2.metric("Transações", f"{len(df_bin):,}")
            m3.metric(
                "Última operação",
                ultima.strftime("%d/%m/%y %H:%M") if pd.notna(ultima) else "—",
            )

        periodo_rotulos = {
            "csv_latest": "Última no CSV",
            "today": "Hoje",
            "yesterday": "Ontem",
            "last_7_days": "7 dias",
            "last_30_days": "30 dias",
            "last_90_days": "90 dias",
            "year_start": "Ano atual",
            "custom": "Personalizado",
        }
        periodo_opcoes = list(periodo_rotulos)
        if st.session_state.get("bi_periodo") not in periodo_opcoes:
            st.session_state["bi_periodo"] = "csv_latest"
        periodo = st.session_state["bi_periodo"]

        def _bi_selecionar_periodo(chave):
            st.session_state["bi_periodo"] = chave

        hoje = date.today()
        if periodo == "csv_latest":
            data_ini = ultima.date() if pd.notna(ultima) else hoje
        elif periodo == "today":
            data_ini = hoje
        elif periodo == "yesterday":
            data_ini = hoje - timedelta(days=1)
        elif periodo == "last_7_days":
            data_ini = hoje - timedelta(days=6)
        elif periodo == "last_30_days":
            data_ini = hoje - timedelta(days=29)
        elif periodo == "last_90_days":
            data_ini = hoje - timedelta(days=89)
        elif periodo == "year_start":
            data_ini = date(hoje.year, 1, 1)
        else:
            data_ini = st.session_state.get("bi_data_ini", ultima.date() if pd.notna(ultima) else hoje)

        with st.container(border=True):
            st.markdown("#### Período da busca")
            st.caption("Selecione um período para definir o início da busca.")
            colunas_periodos = st.columns(4)
            for i, chave in enumerate(periodo_opcoes):
                with colunas_periodos[i % 4]:
                    st.button(
                        periodo_rotulos[chave],
                        key=f"bi_periodo_btn_{chave}",
                        type="primary" if periodo == chave else "secondary",
                        width="stretch",
                        on_click=_bi_selecionar_periodo,
                        args=(chave,),
                    )
            if periodo == "csv_latest":
                resumo_periodo = (
                    f"Desde **{ultima:%d/%m/%Y}**, conforme a última operação do CSV."
                    if pd.notna(ultima) else "CSV sem operações; a busca começa hoje."
                )
            elif periodo == "today":
                resumo_periodo = f"Desde hoje, **{data_ini:%d/%m/%Y}**."
            elif periodo == "yesterday":
                resumo_periodo = f"Desde ontem, **{data_ini:%d/%m/%Y}**."
            elif periodo == "custom":
                resumo_periodo = "Escolha a data inicial abaixo."
            else:
                resumo_periodo = f"Desde **{data_ini:%d/%m/%Y}**."
            st.caption(resumo_periodo)

            c_de, c_ate = st.columns([1, 1])
            with c_de:
                if periodo == "custom":
                    data_ini = st.date_input(
                        "Data inicial (inclusive)",
                        value=data_ini,
                        key="bi_data_ini",
                        format="DD/MM/YYYY",
                    )
                else:
                    st.markdown("**Data inicial**")
                    st.caption(f"{data_ini:%d/%m/%Y}")
            with c_ate:
                data_fim = st.date_input(
                    "Até (inclusive)", value=date.today(), key="bi_data_fim", format="DD/MM/YYYY"
                )

        with st.container(border=True):
            st.markdown("#### Fontes e opções")
            st.caption("Escolha os tipos de operação e o escopo da consulta.")
            col_fontes = st.columns(3)
            fontes = []
            for i, (chave, rotulo) in enumerate(FONTES.items()):
                with col_fontes[i % len(col_fontes)]:
                    if st.checkbox(rotulo, value=True, key=f"bi_fonte_{chave}"):
                        fontes.append(chave)
            c_opcoes_1, c_opcoes_2 = st.columns(2)
            with c_opcoes_1:
                incluir_existentes = st.checkbox(
                    "Mostrar também transações já adicionadas ao CSV",
                    value=False,
                    key="bi_incluir_existentes",
                    help=(
                        "Desmarcada, mostra apenas operações novas e operações "
                        "parcialmente encontradas no CSV."
                    ),
                )
            with c_opcoes_2:
                pares_todos = st.checkbox(
                    "Incluir pares cruzados (BTC/ETH/BNB/USDC/FDUSD/DAI)",
                    value=False,
                    key="bi_pares_todos",
                    help=(
                        "A API só responde por par (símbolo), então cada moeda é "
                        "consultada em BRL e USDT. Marque para consultar também os "
                        "pares cruzados — bem mais lento."
                    ),
                )

        if periodo == "csv_latest" and pd.notna(ultima):
            st.caption(
                f"O início acompanha a operação mais recente registrada no "
                f"`transactions.csv` do app oficial: **{ultima:%d/%m/%Y às %H:%M}**."
            )
        if data_fim < data_ini:
            st.error("A data final não pode ser anterior à inicial.")

        if st.button(
            "🔎 Importar e visualizar",
            type="primary",
            width="stretch",
            key="bi_importar_btn",
            disabled=data_fim < data_ini or not fontes,
        ):
            prog = st.progress(0.0, text="Consultando a Binance...")

            def _passo(frac, texto):
                prog.progress(min(max(frac, 0.0), 1.0), text=texto)

            try:
                # Rele o CSV compartilhado no momento da consulta; assim o inicio
                # padrao e a descoberta de moedas refletem as gravacoes mais recentes.
                df_csv_atual = carregar_csv()
                if periodo == "csv_latest":
                    ultima_atual = pd.to_datetime(
                        df_csv_atual["Data"], format=DATA_FMT_SAIDA, errors="coerce"
                    ).max()
                    data_ini = ultima_atual.date() if pd.notna(ultima_atual) else date.today()
                linhas, info = coletar_operacoes(
                    cfg,
                    inicio=data_ini,
                    fim=data_fim,
                    fontes=fontes,
                    quotes=QUOTES if pares_todos else QUOTES_PADRAO,
                    progresso=_passo,
                    moedas_extras=moedas_do_csv(df_csv_atual),
                )
                st.session_state["binance_linhas"] = linhas
                st.session_state["binance_info"] = info
                st.session_state["bi_lote"] = int(st.session_state.get("bi_lote", 0)) + 1
                # Coleta nova: as escolhas de fusao da coleta anterior nao valem.
                st.session_state["bi_fusoes"] = []
                st.session_state["bi_pino"] = None
            except Exception as exc:
                prog.empty()
                st.error(f"❌ Falha ao consultar a Binance: {exc}")
                render_binance_system_backup_ui()
                st.stop()
            prog.empty()

        linhas = st.session_state.get("binance_linhas") or []
        info = st.session_state.get("binance_info") or {}

        if not linhas:
            st.info(
                "Clique em **Importar e visualizar**. Se não houver operações no período, "
                "a lista fica vazia — é normal em dias sem movimento."
            )
        else:
            sigs = assinaturas_csv(df_bin)
            hist_atual = ler_hist()
            grupos_base = filtrar_grupos_existentes(
                agrupar_operacoes(linhas, hist_atual, sigs),
                incluir_existentes=incluir_existentes,
            )
            grupos = grupos_base

            # Candidatos com mesmo par/horario nunca sao fundidos automaticamente.
            # So entram na mesma operacao depois da selecao e confirmacao do usuario.
            fusoes_manuais = [
                tuple(b) for b in (st.session_state.get("bi_fusoes") or [])
            ]
            if fusoes_manuais:
                grupos = fundir_grupos(grupos, fusoes_manuais)

            st.caption(
                f"Fonte: {info.get('trades_encontrados', 0)} trades spot em "
                f"{info.get('pares_com_trades', 0)} pares · "
                + " · ".join(
                    f"{FONTE_ROTULO.get(k, k)}: {v}"
                    for k, v in (info.get("fontes") or {}).items()
                )
            )

            st.subheader("Operações em ordem cronológica")
            st.caption(
                "A lista já vem ordenada e **todas as operações entram no Gravar** — "
                "desmarque a caixa só se não quiser alguma. Clique nos cards que são "
                "a mesma operação: eles ficam marcados e a soma aparece logo abaixo "
                "do último marcado. Confirme em **Juntar N operações**. Cards com **contorno "
                "vermelho** são apenas candidatos do mesmo par e minuto — confira "
                "também os segundos. Nada é unido sem sua seleção e confirmação; "
                "se forem operações distintas, não selecione e elas permanecem separadas."
            )

            lote = st.session_state.get("bi_lote", 0)

            st.caption(
                "**Revisão manual:** contorno vermelho identifica operações candidatas "
                "do mesmo par e minuto. Confira os segundos e os detalhes; selecione "
                "somente as que forem a mesma transação e confirme em **Juntar N "
                "operações**. Sem essa confirmação, permanecem separadas."
            )

            try:
                corretoras_destino = _nomes_corretoras_destino()
                mapeamentos_destino = _mapeamentos_endereco_destino()
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                corretoras_destino = []
                mapeamentos_destino = []
                st.error(f"Não foi possível carregar as corretoras de destino: {exc}")
            assinatura_destinos = tuple(
                sorted(
                    (
                        item["exchange"],
                        item["moeda"],
                        item["address"],
                        item["network"],
                        item["memo_tag"],
                    )
                    for item in mapeamentos_destino
                )
            )
            if st.session_state.get("bi_assinatura_destinos") != assinatura_destinos:
                for chave in list(st.session_state):
                    if str(chave).startswith("bi_destino_"):
                        st.session_state.pop(chave, None)
                st.session_state["bi_assinatura_destinos"] = assinatura_destinos

            @st.fragment
            def _render_cards_fragment(
                grupos_base, lote, df_bin, info, corretoras_destino, mapeamentos_destino
            ):
                fusoes_manuais = [
                    tuple(b) for b in (st.session_state.get("bi_fusoes") or [])
                ]
                grupos = fundir_grupos(
                    grupos_base, fusoes_manuais
                )
                novas = sum(1 for g in grupos if g["_nova"])
                existentes = len(grupos) - novas
                total_novas = sum(g["Valor (R$)"] for g in grupos if g["_nova"])
                pares_horario_duplicados = _pares_horario_duplicados(grupos)

                r1, r2, r3, r4 = st.columns(4)
                r1.metric("Operações encontradas", f"{len(grupos):,}")
                r2.metric("Novas", f"{novas:,}")
                r3.metric("Já existentes", f"{existentes:,}")
                r4.metric("Total das novas", f"R$ {total_novas:,.2f}")

                if fusoes_manuais:
                    c_f, c_u = st.columns([4.6, 1.3], vertical_alignment="center")
                    with c_f:
                        st.caption(
                            f"🔗 {len(fusoes_manuais)} operação(ões) juntada(s) à mão. "
                            "As linhas mantêm o próprio horário no CSV e dividem o Index."
                        )
                    with c_u:
                        st.button(
                            "↩ Desfazer fusões",
                            width="stretch",
                            key=f"bi_desfazer_{lote}",
                            on_click=_desfazer_fusoes,
                        )

                # --- um card por operacao, na ordem cronologica -----------------
                # Se a lista mudou (importacao, fusao, troca de modo), as marcacoes
                # antigas nao valem: volta ao padrao (nova = marcada).
                assinatura_grupos = tuple(_chave_fusao(g) for g in grupos)
                if st.session_state.get("bi_grupos_assinatura") != assinatura_grupos:
                    for k in [
                        k for k in list(st.session_state)
                        if str(k).startswith("bi_sel_")
                    ]:
                        st.session_state.pop(k, None)
                    st.session_state["bi_grupos_assinatura"] = assinatura_grupos
                    st.session_state["bi_pino"] = None

                destinos_por_id = {}
                chaves = [f"bi_sel_{lote}_{i}" for i in range(len(grupos))]
                c_acoes, _ = st.columns([3.3, 5], vertical_alignment="center")
                with c_acoes:
                    b1, b2, b3 = st.columns(3)
                    if b1.button(
                        "✅ Só as novas", width="stretch", key=f"bi_marcar_{lote}"
                    ):
                        for i, g in enumerate(grupos):
                            st.session_state[chaves[i]] = bool(g["_nova"])
                    if b2.button(
                        "☑ Marcar todas", width="stretch", key=f"bi_marcar_tudo_{lote}"
                    ):
                        for k in chaves:
                            st.session_state[k] = True
                    if b3.button(
                        "⬜ Desmarcar", width="stretch", key=f"bi_desmarcar_{lote}"
                    ):
                        for k in chaves:
                            st.session_state[k] = False

                # Todas as operacoes entram no Gravar por padrao; a chave so' e'
                # criada uma vez, entao o que o usuario desmarcar continua valendo.
                for i, g in enumerate(grupos):
                    if chaves[i] not in st.session_state:
                        st.session_state[chaves[i]] = True

                pino = _selecionados()
                pino_sets = [set(c) for c in pino]
                selecionados_idx = [
                    i for i, g in enumerate(grupos)
                    if set(_chaves_do_card(g)) in pino_sets
                ]
                ultimo_sel = selecionados_idx[-1] if selecionados_idx else None
                n_ops_sel = sum(
                    len(_chaves_do_card(grupos[j])) for j in selecionados_idx
                )

                for i, g in enumerate(grupos):
                    chaves_card = _chaves_do_card(g)
                    repetido = any(
                        (str(g.get("Data") or "")[:16], par)
                        in pares_horario_duplicados
                        for par in _pares_do_grupo(g)
                    )
                    marcado_pino = set(chaves_card) in pino_sets
                    with st.container(border=True):
                        marca = "bi-card"
                        if repetido:
                            marca += " bi-simult"
                        if marcado_pino:
                            marca += " bi-pino"
                        st.markdown(f'<div class="{marca}"></div>', unsafe_allow_html=True)
                        c_chk, c_txt, c_val = st.columns(
                            [0.4, 6.2, 1.7], vertical_alignment="center"
                        )
                        with c_chk:
                            st.checkbox(
                                f"Gravar operação {i + 1}",
                                key=chaves[i],
                                label_visibility="collapsed",
                                help="Marque para gravar esta operação",
                            )
                        with c_txt:
                            rotulo_sit = {
                                "já existe no CSV": "já existe",
                                "parcial no CSV": "parcial",
                            }.get(g["Situação"], g["Situação"])
                            classe = "bi-nova" if g["_nova"] else "bi-existe"
                            badge = (
                                f'<span class="bi-badge {classe}">{rotulo_sit}</span>'
                            )
                            if repetido:
                                badge += (
                                    '<span class="bi-badge bi-horario" '
                                    'title="Outra operação do mesmo par ocorreu no '
                                    'mesmo horário">'
                                    "⚠ par/horário repetido</span>"
                                )
                            n_fundidas = len(g.get("_originais") or [])
                            if n_fundidas > 1:
                                detalhe = " | ".join(g.get("_fundido") or [])
                                detalhe = detalhe.replace('"', "'")
                                badge += (
                                    f'<span class="bi-badge bi-fusao" '
                                    f'title="Operações juntadas: {detalhe}">'
                                    f"🔗 {n_fundidas} operações</span>"
                                )
                            if marcado_pino:
                                badge += (
                                    '<span class="bi-badge bi-pino-selo">'
                                    "✔ selecionada para juntar</span>"
                                )
                            st.markdown(
                                _html_card(g, badge), unsafe_allow_html=True
                            )
                        with c_val:
                            st.markdown(
                                f'<div class="bi-valor">R$ {g["Valor (R$)"]:,.2f}</div>',
                                unsafe_allow_html=True,
                            )
                        # Botao invisivel cobrindo o card: o clique e' no card.
                        st.button(
                            f"Juntar operação {i + 1} com outra",
                            key=f"bi_clique_{lote}_{i}",
                            on_click=_clique_card,
                            args=(chaves_card,),
                        )

                    if g["_nova"]:
                        for linha in g["_linhas"]:
                            if (
                                linha.get("_fonte") != "crypto_wd"
                                or float(linha.get("Quantidade") or 0) >= 0
                            ):
                                continue
                            opcoes_destino = ["— Selecione a carteira/corretora —"] + corretoras_destino
                            destino_sugerido = encontrar_corretora_destino(
                                linha.get("_endereco_destino"),
                                linha.get("_rede"),
                                mapeamentos_destino,
                                linha.get("_memo_destino"),
                                linha.get("Moeda"),
                            )
                            destino = st.selectbox(
                                f"Destino do saque de {abs(float(linha['Quantidade'])):.8f} {linha['Moeda']}",
                                opcoes_destino,
                                index=(
                                    opcoes_destino.index(destino_sugerido)
                                    if destino_sugerido in opcoes_destino
                                    else 0
                                ),
                                key=f"bi_destino_{lote}_{hashlib.sha1(str(linha['_id']).encode()).hexdigest()[:12]}",
                                disabled=not corretoras_destino,
                            )
                            destinos_por_id[str(linha.get("_id") or "")] = (
                                destino if destino in corretoras_destino else ""
                            )
                            if destino in corretoras_destino:
                                if destino_sugerido == destino:
                                    st.caption(
                                        f"Destino identificado pelo endereço cadastrado. "
                                        f"A entrada em **{destino}** será criada junto com "
                                        "a saída da Binance."
                                    )
                                else:
                                    st.caption(
                                        f"A entrada em **{destino}** será criada junto com a saída "
                                        "da Binance, carregando o custo médio da origem."
                                    )

                    # --- card da soma, logo abaixo do ultimo card marcado -----
                    if (
                        len(selecionados_idx) >= 2
                        and marcado_pino
                        and i == ultimo_sel
                    ):
                        soma = _combinar_grupos([grupos[j] for j in selecionados_idx])
                        with st.container(border=True):
                            st.markdown(
                                '<div class="bi-card bi-soma"></div>',
                                unsafe_allow_html=True,
                            )
                            c_i, c_txt, c_val = st.columns(
                                [0.4, 6.2, 1.7], vertical_alignment="center"
                            )
                            with c_i:
                                st.markdown(
                                    '<div class="bi-soma-ico">🧮</div>',
                                    unsafe_allow_html=True,
                                )
                            with c_txt:
                                selo = (
                                    f'<span class="bi-badge bi-soma-selo">'
                                    f"🧮 soma de {n_ops_sel} operações"
                                    f"</span>"
                                )
                                st.markdown(
                                    _html_card(soma, selo), unsafe_allow_html=True
                                )
                            with c_val:
                                st.markdown(
                                    f'<div class="bi-valor">'
                                    f'R$ {soma["Valor (R$)"]:,.2f}</div>',
                                    unsafe_allow_html=True,
                                )
                            b_j, b_l = st.columns([2.4, 1.6])
                            b_j.button(
                                f"🔗 Juntar {n_ops_sel} operações",
                                width="stretch",
                                key=f"bi_juntar_{lote}",
                                on_click=_juntar_selecionados,
                            )
                            b_l.button(
                                "✕ Limpar seleção",
                                width="stretch",
                                key=f"bi_limpar_sel_{lote}",
                                on_click=_limpar_selecao,
                            )
                            st.caption(
                                "Os cards marcados continuam na lista — clique em um "
                                "deles para tirar da soma. Confirmando, eles viram uma "
                                "operação só, com um Index só no CSV."
                            )

                marcados = [bool(st.session_state.get(k)) for k in chaves]
                grupos_sel = [g for g, m in zip(grupos, marcados) if m]
                duplicadas = sum(1 for g in grupos_sel if not g["_nova"])
                if duplicadas:
                    st.warning(
                        f"⚠ {duplicadas} operação(ões) marcada(s) **já existe(m) no CSV** "
                        "e seriam gravadas de novo. Clique em “✅ Só as novas” (no topo da "
                        "lista) para deixar só o que é novo."
                    )

                proximo_index = int(pd.to_numeric(df_bin["Index"], errors="coerce").max() or 0) + 1
                grupos_preparados, erros_transferencia = _preparar_grupos_com_destinos(
                    grupos_sel, destinos_por_id, df_bin
                )
                for erro in erros_transferencia:
                    st.error(erro)

                preview = []
                for g in grupos_preparados:
                    for r in g["_linhas"]:
                        rr = dict(r)
                        preview.append(rr)
                indices_preview = _indices_das_linhas(
                    grupos_preparados, proximo_index
                )
                for rr, indice in zip(preview, indices_preview):
                    rr["Index"] = indice

                resumo = (
                    f"{len(grupos_sel)} operação(ões) selecionada(s) · "
                    f"{len(preview)} linha(s) no CSV · "
                    f"total R$ {sum(g['Valor (R$)'] for g in grupos_sel):,.2f}. "
                    "Cada operação recebe um Index; as pernas dela compartilham o número."
                )
                mostrar_preview(preview, resumo)

                avisos = info.get("avisos") or []
                if avisos:
                    with st.expander(f"⚠️ {len(avisos)} aviso(s) da coleta", expanded=False):
                        for a in avisos:
                            st.warning(a)

                return (
                    grupos_preparados,
                    proximo_index,
                    destinos_por_id,
                    erros_transferencia,
                )

            (
                grupos_sel,
                proximo_index,
                destinos_por_id,
                erros_transferencia,
            ) = _render_cards_fragment(
                grupos_base,
                lote,
                df_bin,
                info,
                corretoras_destino,
                mapeamentos_destino,
            )
            if slot_gravar.button(
                "💾 Gravar operações selecionadas",
                type="primary",
                width="stretch",
            ):
                if not grupos_sel:
                    st.warning("Selecione ao menos uma operação para gravar.")
                elif erros_transferencia:
                    st.warning(
                        "Escolha a carteira/corretora de destino e corrija os avisos "
                        "das transferências antes de gravar."
                    )
                else:
                    try:
                        n_linhas = gravar_grupos(grupos_sel, proximo_index)
                        mensagem_gravacao = (
                            f"{len(grupos_sel)} operação(ões) gravada(s): "
                            f"{n_linhas} linha(s) no transactions.csv. Backup em backups/."
                        )
                        try:
                            associacoes_salvas = _salvar_associacoes_destino(
                                grupos_sel, destinos_por_id, mapeamentos_destino
                            )
                            if associacoes_salvas:
                                mensagem_gravacao += (
                                    f" {associacoes_salvas} associação(ões) de "
                                    "moeda/endereço à corretora salva(s) para futuras importações."
                                )
                        except (OSError, ValueError, json.JSONDecodeError) as exc:
                            st.session_state["_flash_bin_warning"] = (
                                "As operações foram gravadas, mas não foi possível "
                                f"salvar a associação do destino: {exc}"
                            )
                        st.session_state["_flash_bin"] = mensagem_gravacao
                        st.session_state.pop("binance_linhas", None)
                        st.session_state.pop("binance_info", None)
                        st.session_state["binance_aba_preferida"] = ABAS_BINANCE[1]
                        st.rerun()
                    except Exception as exc:
                        st.error(f"❌ Falha ao gravar: {exc}")


render_binance_system_backup_ui()
