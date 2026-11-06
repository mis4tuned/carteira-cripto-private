"""
Adiciona-spectrum Depósito e Compra ao transactions.csv sem abrir o app pesado.

Por que existe: o app.py tem ~5.700 linhas e refaz cálculos pesados a cada
interação. Para as duas operações mais frequentes (depositar BRL e comprar
cripto) isso é lentidão desnecessária. Este app faz a mesma gravação, no mesmo
formato, mas carrega só o CSV.

Regra de ouro: as linhas espelham EXATAMENTE o que o app.py gera em
app.py:2486-2502 (Depósito) e app.py:2591-2620 (Compra). Se o app.py mudar o
formato, este arquivo precisa mudar junto.
"""

import hashlib
import os
import shutil
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests
import streamlit as st

from utils.mobile_layout import apply_mobile_layout, configure_page, is_embedded
from utils.csv_sync import mark_csv_synced, monitor_csv
from utils.system_backup import render_system_backup_ui

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "transactions.csv")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")

# Mesma ordem do CSV. 'Data_DT' não entra: o app.py descarta antes do to_csv.
COLUNAS = [
    "Data", "Moeda", "Quantidade", "Preço", "Investimento", "Taxa (%)",
    "Taxa Moeda", "Taxa Quantidade", "Tipo", "Corretora", "Preco", "Index",
    "DataHoraCompleta",
]

# O app.py converte com pd.to_numeric(errors="coerce") no load_data. Espelhar
# aqui evita que o pandas infira "object" numa coluna numérica.
NUMERICAS = ["Quantidade", "Preço", "Investimento", "Taxa (%)", "Taxa Quantidade"]

FIAT = {"BRL", "USDT", "USDC", "BUSD", "DAI", "TUSD", "USDP", "EUR", "USD"}
STABLES = {"USDT", "USDC", "BUSD", "DAI", "TUSD", "USDP"}

DATA_FMT = "%d/%m/%Y %H:%M"


# --------------------------------------------------------------------------
# leitura / escrita
# --------------------------------------------------------------------------

def carregar():
    """Lê o CSV com os mesmos coerções que o load_data() do app.py faz."""
    df = pd.read_csv(CSV_PATH)
    if "DataHoraCompleta" not in df.columns:
        df["DataHoraCompleta"] = ""
    for col in NUMERICAS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "Moeda" in df.columns:
        df["Moeda"] = df["Moeda"].str.upper()
    if "Taxa Moeda" in df.columns:
        df["Taxa Moeda"] = df["Taxa Moeda"].str.upper()
    return df


def salvar(df, novas):
    """Faz backup, concatena e grava. Faz o backup porque é o mesmo arquivo
    que o app principal lê e sobrescreve — se a escrita ficar pela metade, o
    backup é a volta."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(CSV_PATH, os.path.join(BACKUP_DIR, f"transactions_antes_{stamp}.csv"))

    novo = pd.DataFrame(novas)

    # "_Index" permite que varias linhas compartilhem um mesmo Index. Uma Permuta
    # precisa disso: as duas pernas (Saída e Entrada) são uma operação só, e no
    # arquivo real elas trazem o mesmo numero.
    forced = novo["_Index"] if "_Index" in novo.columns else None
    # reindex, e não [COLUNAS]: as linhas da permuta trazem "_Index" e não
    # "Index", e seleção estrita levanta KeyError. O Index real é montado abaixo.
    novo = novo.reindex(columns=COLUNAS)

    # Preenche o Index sequencial. A coluna é vestigial (o app.py nunca lê),
    # mas já tem 105 NaN no arquivo; não deixar isso crescer.
    proximo = int(pd.to_numeric(df["Index"], errors="coerce").max() or 0) + 1
    if forced is not None and forced.notna().all():
        novo["Index"] = forced.astype(float).values
    else:
        novo["Index"] = range(proximo, proximo + len(novo))

    out = pd.concat([df[COLUNAS], novo], ignore_index=True)
    out = out.sort_values(
        by="Data", key=lambda s: pd.to_datetime(s, format=DATA_FMT, errors="coerce")
    ).reset_index(drop=True)
    out.to_csv(CSV_PATH, index=False, encoding="utf-8")
    mark_csv_synced(CSV_PATH, "rapido")
    return out


@st.cache_data(show_spinner=False, ttl=600)
def preco_binance(simbolo, data_hora):
    """Mesma fonte do app.py: klines de 1min, preço de abertura do minuto."""
    try:
        ts = int(pd.Timestamp(data_hora).timestamp() * 1000)
        r = requests.get(
            "https://api.binance.com/api/v3/klines",
            params={"symbol": simbolo, "interval": "1m", "startTime": ts, "limit": 1},
            timeout=15,
        )
        dados = r.json()
        return float(dados[0][1]) if dados else None
    except Exception:
        return None


# A Binance não tem par em BRL para toda moeda listada. Numa permuta entre
# altcoins é comum um dos lados (ou os dois) só existir contra USDT — e aí
# "Cotar Binance" falhava, embora a moeda estivesse listada. É a mesma lacuna
# que o app oficial fecha em _buscar_preco_brl (app.py:879): tenta o par em BRL
# e, se não existir, tenta o par em USDT e converte pelo dólar do mesmo minuto.
#
# Não existe atalho pelo par direto (ETHUSDT para ETH→SOL) porque a coluna
# "Preço" do CSV é em reais: as duas pernas da permuta são gravadas com o
# valor em BRL de cada moeda naquele minuto. O app oficial faz igual.
BINANCE_TICKER_ALIAS = {"HOLO": "HOT"}


@st.cache_data(show_spinner=False, ttl=3600)
def usd_brl(data_hora):
    """Dólar em reais no minuto, pelo par USDTBRL. Mesma fonte do app oficial
    (get_binance_usd_brl_rate_exact, app.py:1555)."""
    return preco_binance("USDTBRL", data_hora)


@st.cache_data(show_spinner=False, ttl=3600)
def preco_brl(moeda, data_hora):
    """Preço de 1 moeda em R$ no minuto. Porta de _buscar_preco_brl (app.py:879).

    Devolve (preco, origem) — a origem entra na mensagem para o usuário saber
    por que o número saiu diferente do par direto.
    """
    m = BINANCE_TICKER_ALIAS.get(str(moeda).upper(), str(moeda).upper())
    if m == "BRL":
        return 1.0, "BRL"
    if m in STABLES:
        return usd_brl(data_hora), f"USD/BRL (stablecoin {m})"
    p = preco_binance(f"{m}BRL", data_hora)
    if p:
        return p, f"{m}BRL"
    p_usd = preco_binance(f"{m}USDT", data_hora)
    cambio = usd_brl(data_hora)
    if p_usd and cambio:
        return p_usd * cambio, f"{m}USDT × USD/BRL"
    return None, f"nem {m}BRL nem {m}USDT"


@st.cache_data(show_spinner=False, ttl=600)
def cotacao_brl():
    """USD/BRL pelo próprio par USDTBRL, sem API extra."""
    return usd_brl(datetime.now().strftime(DATA_FMT)) or 1.0


def aplicar_taxa(novo):
    """Porta de app.py:_aplicar_taxa, para o app rápido gravar a mesma coisa.

    - Taxa na mesma moeda da linha: desconta da Quantidade.
    - Taxa em outra moeda (e não BRL): cria uma linha Retirada com a taxa.
    Sem isso, uma Permuta de 1 BTC por 30 ETH com 0,0005 BNB de taxa
    perderia a taxa em dois lugares ou em nenhum.
    """
    if novo.empty:
        return novo
    novo = novo.copy()
    novo["Taxa Quantidade"] = pd.to_numeric(novo["Taxa Quantidade"], errors="coerce").fillna(0)
    novo["Quantidade"] = pd.to_numeric(novo["Quantidade"], errors="coerce")

    retiradas = []
    vistos = set()            # evita duplicatas: Permuta repete a taxa nas 2 pernas
    taxa_ja_descontada = set()

    for i, row in novo.iterrows():
        taxa_qtd = float(row.get("Taxa Quantidade", 0) or 0)
        taxa_moeda = str(row.get("Taxa Moeda", "") or "").strip().upper()
        moeda = str(row.get("Moeda", "") or "").strip().upper()
        if taxa_qtd <= 0 or not taxa_moeda:
            continue
        if taxa_moeda == moeda:
            novo.at[i, "Quantidade"] = float(row["Quantidade"]) - taxa_qtd
            taxa_ja_descontada.add((str(row.get("Data", "")), taxa_moeda, taxa_qtd))

    for i, row in novo.iterrows():
        taxa_qtd = float(row.get("Taxa Quantidade", 0) or 0)
        taxa_moeda = str(row.get("Taxa Moeda", "") or "").strip().upper()
        moeda = str(row.get("Moeda", "") or "").strip().upper()
        if taxa_qtd <= 0 or not taxa_moeda or taxa_moeda == moeda or taxa_moeda == "BRL":
            continue
        chave = (str(row.get("Data", "")), taxa_moeda, taxa_qtd)
        if chave in taxa_ja_descontada or chave in vistos:
            continue
        vistos.add(chave)
        data_str = str(row.get("Data", ""))
        preco = preco_binance(f"{taxa_moeda}BRL", data_str) or preco_binance(
            f"{taxa_moeda}USDT", data_str
        )
        retirada = {c: row.get(c, "") for c in novo.columns}
        retirada["Moeda"] = taxa_moeda
        retirada["Quantidade"] = -taxa_qtd
        retirada["Taxa (%)"] = 0.0
        retirada["Taxa Moeda"] = taxa_moeda
        retirada["Taxa Quantidade"] = 0.0
        retirada["Tipo"] = "Retirada"
        retirada["Preço"] = float(preco) if preco else 0.0
        retirada["Investimento"] = round(taxa_qtd * float(preco), 8) if preco else 0.0
        retiradas.append(retirada)

    if retiradas:
        novo = pd.concat([novo, pd.DataFrame(retiradas)], ignore_index=True)
    return novo


# --------------------------------------------------------------------------
# saldos
# --------------------------------------------------------------------------

def _ate(df, ate):
    if ate is None:
        return df
    mask = pd.to_datetime(df["Data"], format=DATA_FMT, errors="coerce") <= ate
    return df[mask]


def saldo_brl(df, ate=None):
    """Quantidade das linhas de BRL. Já vem com sinal: Depósito +,
    Compra - Saída -, Venda - Entrada +, Transferência -."""
    return float(_ate(df[df["Moeda"] == "BRL"], ate)["Quantidade"].sum())


def saldo_moeda(df, moeda, ate=None):
    sub = _ate(df[df["Moeda"] == moeda], ate)
    return float(pd.to_numeric(sub["Quantidade"], errors="coerce").sum())


def select_moeda(label, key, options, on_change=None):
    """Versão local do select_moeda do app.py:2032, sem a busca online.

    Mantém as três coisas que fazem diferença no uso diário: a opção vazia no
    topo, o "Outra" para ticker que ainda não está no CSV, e o corte do
    "SOL - Solana" para "SOL" que o app.py faz.
    """
    escolha = st.selectbox(
        label, [""] + list(options) + ["🔍 Outra (Pesquisar...)"],
        key=f"{key}_choice", on_change=on_change,
    )
    if escolha == "🔍 Outra (Pesquisar...)":
        digitado = st.text_input(
            "Símbolo", "", key=f"{key}_custom", placeholder="Ex.: ONDO",
            on_change=on_change,
        ).strip()
        if not digitado:
            return ""
        # "SOL - Solana" -> "SOL", como no app.py
        return (digitado.split(" - ")[0] if " - " in digitado else digitado).upper()
    return escolha.upper() if escolha else ""


def moeda_do_estado(key):
    """Lê a moeda escolhida direto do session_state, sem desenhar o widget.

    Só existe para o callback do "Cotar na Binance": callback roda antes de
    qualquer widget da nova passagem, então a única forma de saber o que está
    na tela é ler o que ficou guardado da passagem anterior. Mesma regra de
    normalização do select_moeda, para os dois lerem igual.
    """
    escolha = st.session_state.get(f"{key}_choice", "")
    if escolha == "🔍 Outra (Pesquisar...)":
        digitado = (st.session_state.get(f"{key}_custom", "") or "").strip()
        if not digitado:
            return ""
        return (digitado.split(" - ")[0] if " - " in digitado else digitado).upper()
    return escolha.upper() if escolha else ""


def cotar_binance(prefix, _R):
    """Callback do botão de cotar, em vez de um if st.button() no meio do
    script.

    Escrever numa chave que já é de widget dentro da mesma passagem levanta
    StreamlitAPIException — foi o crash do "Cotar na Binance". Callback roda
    antes dos widgets da nova passagem, então pode gravar; e ainda apaga a
    chave do widget para o value= novo valer no lugar do que estava digitado.
    """
    de = moeda_do_estado(f"{prefix}_de")
    para = moeda_do_estado(f"{prefix}_para")
    if not de or not para:
        st.session_state[f"cotar_msg_{prefix}"] = [
            ("error", "Escolha as duas moedas antes de cotar.")
        ]
        return

    dt = st.session_state[f"{prefix}_data_{_R}"].strftime(DATA_FMT)
    faltou, origens = [], []
    for rot, m in (("de", de), ("para", para)):
        if m == "BRL":
            continue
        p, origem = preco_brl(m, dt)
        if p:
            st.session_state[f"cotado_{prefix}_{rot}_{_R}"] = round(p, 2)
            st.session_state.pop(f"{prefix}_preco_{rot}_{_R}", None)
            origens.append(f"{m} por {origem}")
        else:
            faltou.append(f"{m} (procurei {origem})")

    if faltou:
        st.session_state[f"cotar_msg_{prefix}"] = [
            ("error", "Sem cotação na Binance para " + "; ".join(faltou)
                      + ". Informe o preço manualmente.")
        ]
    else:
        st.session_state[f"cotar_msg_{prefix}"] = [
            ("success", "Cotado na Binance: " + "; ".join(origens) + ".")
        ]


# --------------------------------------------------------------------------
# interface
# --------------------------------------------------------------------------

configure_page(page_title="Adicionar Operação", page_icon="⚡", layout="centered")

# ------------------------------------------------------------------ layout
# O formulário tem ~15 widgets empilhados. Com o padrão do Streamlit (1rem de
# vão entre cada bloco) a tela passa de uma viewport e metade do formulário
# fica embaixo da dobra. Aqui o vão cai para 0.35rem, os rótulos encostam nos
# campos e as métricas perdem a caixa alta.
#
# Padding vertical NÃO é override, e é proposital: ele é emitido por
# CSS-in-JS (emotion) com classe própria, e mexer no padding à mão empurra o
# topo do formulário para fora da viewport. Só o eixo horizontal é tocado.
CSS = """
<style>
#MainMenu, footer { visibility: hidden; }
[data-testid="stHeader"], [data-testid="stToolbar"] { display: none; }

/* Conteúdo grudado à esquerda e largo o bastante para as duas colunas
   respirarem, inclusive a tabela de "O que será gravado", que tem 12 colunas
   e era a que mais sofria com 1120px.
   O Streamlit NÃO centraliza com margin:auto: ele coloca o container
   principal como flex item de um pai com align-items:center. Por isso
   margin-left:0 não surte efeito nenhum — o que resolve é align-self no
   próprio container, que anula o align-items do pai.
   O !important é necessário porque a regra do Streamlit é gerada por
   emotion em tempo de execução e entra depois deste <style>. */
[data-testid="stMainBlockContainer"] {
    align-self: flex-start !important;
    max-width: 1600px !important;
    padding-top: 0 !important;
}

[data-testid="stVerticalBlock"],
[data-testid="stVerticalBlockBorderWrapper"] { gap: 0.35rem; }

[data-testid="stWidgetLabel"] p {
    font-size: 0.78rem;
    margin-bottom: 0.08rem;
    opacity: 0.65;
}

[data-testid="stMetric"] {
    border: 1px solid rgba(128,128,128,0.28);
    border-radius: 6px;
    padding: 0.28rem 0.55rem;
}
[data-testid="stMetricLabel"] p { font-size: 0.7rem; margin: 0; }
[data-testid="stMetricValue"] p { font-size: 1.05rem; margin: 0; }

hr { margin: 0.2rem 0; }

[data-testid="stTextInput"] input,
[data-testid="stNumberInput"] input,
[data-testid="stDateTimeInput"] input { padding-top: 0.28rem; padding-bottom: 0.28rem; }

[data-testid="stCheckbox"] label { font-size: 0.82rem; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)
apply_mobile_layout()

monitor_csv(CSV_PATH, "rapido")

df = carregar()
mark_csv_synced(CSV_PATH, "rapido")

# Título e métricas dividem a mesma linha: um st.title sozinho custa ~2.5rem de
# fonte mais as margens, e as métricas já dizem o essencial.
cab, slot_gravar, m1, m2, m3 = st.columns(
    [3, 2, 2, 2, 3], vertical_alignment="center"
)
with cab:
    if not is_embedded():
        st.markdown("### ⚡ Adicionar operação")
# O botão de gravar fica aqui no topo, mas é escrito no FIM do script. O motivo
# é que o rótulo depende do tipo detectado ("Gravar compra", "Gravar permuta",
# "Gravar venda") e o estado disabled depende da validação do formulário — e
# nada disso existe antes de os campos serem desenhados, lá embaixo.
# st.empty() devolve um placeholder que continua na posição em que foi criado,
# então escrever nele mais tarde coloca o botão no topo, e não no rodapé.

# st.rerun() limpa tudo que foi desenhado, inclusive a mensagem de sucesso.
# Guardar o texto antes do rerun e desenhar no topo do run seguinte e o que
# faz o usuario realmente ver a confirmacao de que gravou.
if "_flash" in st.session_state:
    st.success(st.session_state.pop("_flash"))

# Limpar um campo depois de gravar não pode ser st.session_state["dep_para_qtd_0"] = 0:
# o Streamlit proíbe mexer numa chave depois que o widget existe, e levanta
# "cannot be modified after the widget ... is instantiated". A saída é trocar a
# chave do widget: com um contador novo, o Streamlit vê um widget diferente e
# nasce vazio, sem precisar escrever na chave antiga.
#
# Só os campos que fazem sentido limpar entram no contador. Moeda e corretora
# ficam em chave estável: não faz o usuário redigitar a exchange a cada lançamento.
if "_reset" not in st.session_state:
    st.session_state["_reset"] = 0
_R = st.session_state["_reset"]

agora = datetime.now()
ult = pd.to_datetime(df["Data"], format=DATA_FMT, errors="coerce").max()

m1.metric("💵 Saldo BRL", f"R$ {saldo_brl(df):,.2f}")
m2.metric("📋 Transações", f"{len(df):,}")
m3.metric("🕐 Última operação",
          ult.strftime("%d/%m/%y %H:%M") if pd.notna(ult) else "—")

# st.tabs não lembra a aba ativa entre reruns: volta sempre para a primeira,
# e a primeira é o Depósito. Era por isso que a tela voltava sozinha ao Depósito
# de BRL no meio de uma operação. st.radio com chave guarda a escolha em
# session_state, e é o que o app oficial usa para escolher a operação também.
ABA_DEP = "💵 Depósito de BRL"
ABA_OP = "🪙 Compra, Venda ou Permuta"

opcao = st.radio(
    "O que você quer registrar?",
    [ABA_DEP, ABA_OP],
    horizontal=True,
    key="aba_ativa",
)


def mostrar_preview(linhas, caption):
    st.subheader("O que será gravado")
    # Não pode exigir todas as colunas: as linhas da permuta só carregam
    # "_Index" (o Index real é resolvido na hora de gravar) e o "Preco", que
    # é vestigial, nem sempre vem preenchido.
    df_prev = pd.DataFrame(linhas)
    for col in COLUNAS:
        if col not in df_prev.columns:
            df_prev[col] = "" if col in ("Preco", "Index") else np.nan
    df_prev = df_prev[COLUNAS].copy()
    view = df_prev.copy()
    for col in ("Quantidade", "Preço", "Investimento", "Taxa Quantidade"):
        view[col] = view[col].map(lambda v: f"{v:,.8f}" if pd.notna(v) else "")
    st.dataframe(view, width="stretch", hide_index=True)
    st.caption(caption)


def diagnostico(erros, avisos):
    for a in avisos:
        st.warning(a)
    for e in erros:
        st.error(e)


# --------------------------------------------------------------- formulário
# Um bloco só, no formato do app oficial (app.py:2223-2244): a "Data e Hora"
# ocupa a linha inteira e, abaixo, uma coluna para cada perna — De
# (Pago/Enviado), Para (Recebido) e Taxa — cada uma com a moeda e a
# Quantidade. As três abas chamam esta mesma função, então não existe caminho
# para uma delas ficar diferente das outras.

moedas = sorted(set(df.loc[df["Moeda"] != "BRL", "Moeda"].dropna().astype(str)))
FIAT_REAL = ("BRL", "EUR", "USD", "GBP", "JPY", "CHF", "CAD", "AUD")


def opcoes_moeda():
    """Dinheiro e stablecoin primeiro, depois as criptos que já estão no CSV."""
    out = []
    for m in ["BRL", "EUR", "USD"] + sorted(STABLES) + moedas:
        m = (m or "").upper()
        if m and m not in out:
            out.append(m)
    return out


OPCOES = opcoes_moeda()


def eh_fiat(m):
    return bool(m) and m in FIAT_REAL


def eh_cripto(m):
    """Tudo que não é dinheiro é cripto.

    Não dá para exigir que a moeda esteja na lista do CSV: um ticker novo
    digitado em "🔍 Outra" não está nela, e mesmo assim é uma cripto. Com a
    lista como requisito, comprar a primeira unidade de uma moeda nova —
    justamente o caso mais comum — não seria identificada.
    """
    return bool(m) and m not in FIAT_REAL


def detectar_tipo(de, para):
    """Porta de app.py:2072 (detectar_tipo_transacao), com a convenção do
    app oficial: entrada é o que você PAGA, saída é o que você recebe — que
    nesta tela são os campos De e Para.

    Dinheiro → cripto é Compra. Cripto → cripto é Permuta. Cripto → dinheiro
    é Venda. Dinheiro → dinheiro não é operação de carteira e devolve None.
    """
    if not de or not para or de == para:
        return None
    if eh_fiat(de) and eh_cripto(para):
        return "Compra"
    if eh_cripto(de) and eh_fiat(para):
        return "Venda"
    if eh_cripto(de) and eh_cripto(para):
        return "Permuta"
    return None


NOME_TIPO = {
    "Compra": "🪙 Compra",
    "Venda": "💵 Venda",
    "Permuta": "🔄 Permuta",
}


def marca_tocado(prefixo):
    """on_change dos campos, para saber que o usuário mexeu no formulário.

    Sem isso, um formulário recém-aberto já nasce gritando "informe um valor
    maior que zero" — e, como o Depósito se limpa depois de gravar, o mesmo
    erro volta na tela por cima da mensagem de sucesso. O erro só deve
    aparecer depois que a pessoa digitou algo.
    """
    def _f():
        st.session_state[f"_{prefixo}_tocado"] = True
    return _f


def mexeu(prefixo, *valores):
    """True se a pessoa mexeu no formulário.

    Dois sinais, porque nenhum dos dois sozinho cobre tudo. O on_change pega
    o navegador real, mas o AppTest dos testes não dispara callback — então
    também comparamos com o estado inicial. Basta um dos dois acender.
    """
    if st.session_state.get(f"_{prefixo}_tocado"):
        return True
    for v in valores:
        if isinstance(v, str):
            if v.strip() and v.strip() != "Binance":
                return True
        elif v:
            return True
    return False


def diagnostico_gated(prefixo, erros, avisos, dica, *valores):
    """Formulário intocado não acusa nada: mostra só a dica. O botão continua
    travado, porque quem o trava é a lista de erros — ela é sempre calculada,
    só a exibição é atrasada."""
    mexido = mexeu(prefixo, *valores)
    if not mexido:
        st.caption(dica)
    diagnostico(erros if mexido else [], avisos if mexido else [])


def form_oficial(prefix, _R):
    """Data e Hora estreita com a Corretora ao lado, depois as três colunas.

    Data e Hora ocupa so 1/3 da linha porque é um campo curto (o formato é
    DD/MM/AAAA HH:MM) e a largura inteira desperdiçava espaço horizontal sem
    ganhar nada. A Corretora aproveita a sobra, e a linha inteira do
    identificador da operação emoldura as duas — antes cada uma ocupava uma
    linha separada, e eram duas linhas de altura.
    """
    _t = marca_tocado(prefix)
    c_data, c_cor = st.columns([1, 2], vertical_alignment="bottom")
    with c_data:
        data = st.datetime_input(
            "Data e Hora", key=f"{prefix}_data_{_R}", format="DD/MM/YYYY",
            max_value=agora + timedelta(days=1), on_change=_t,
        )
    with c_cor:
        corretora = st.text_input(
            "Corretora", value="Binance", key=f"{prefix}_corretora",
            on_change=_t,
        )
    c_de, c_para, c_taxa = st.columns(3)
    with c_de:
        st.markdown("**De (Pago/Enviado)**")
        de = select_moeda(" ", f"{prefix}_de", OPCOES, on_change=_t)
        de_qtd = st.number_input(
            "Quantidade", min_value=0.0, format="%.8f",
            key=f"{prefix}_de_qtd_{_R}", on_change=_t,
        )
    with c_para:
        st.markdown("**Para (Recebido)**")
        para = select_moeda(" ", f"{prefix}_para", OPCOES, on_change=_t)
        para_qtd = st.number_input(
            "Quantidade", min_value=0.0, format="%.8f",
            key=f"{prefix}_para_qtd_{_R}", on_change=_t,
        )
    with c_taxa:
        st.markdown("**Taxa**")
        taxa = select_moeda(" ", f"{prefix}_taxa", OPCOES, on_change=_t)
        taxa_qtd = st.number_input(
            "Quantidade", min_value=0.0, format="%.8f",
            key=f"{prefix}_taxa_qtd_{_R}", on_change=_t,
        )
    return data, corretora, de, de_qtd, para, para_qtd, taxa, taxa_qtd


def bloco_precos(prefix, de, para, _R):
    """Preço unitário em R$ de cada lado. BRL vale 1 por definição e por isso
    não ganha campo — só as moedas que precisam mesmo de cotação.

    A data não vem por argumento: o callback cotar_binance lê do session_state,
    porque ele roda antes dos widgets e não tem acesso às variáveis do script.
    """
    st.markdown("**Preço unitário em R$**")
    precisa = [m for m in (de, para) if m and m != "BRL"]
    if not precisa:
        st.caption("Os dois lados em BRL: preço unitário de R$ 1,00, nada a cotar.")
        return 1.0, 1.0
    r1, r2, r3 = st.columns([1, 1, 1.15])
    vals = {}
    for rot, m, col in (("de", de, r1), ("para", para, r2)):
        if m == "BRL":
            vals[rot] = 1.0
            with col:
                st.caption("1 BRL = R$ 1,00")
        else:
            with col:
                vals[rot] = st.number_input(
                    f"1 {m} vale", min_value=0.0, format="%.2f",
                    value=st.session_state.get(f"cotado_{prefix}_{rot}_{_R}", 0.0),
                    key=f"{prefix}_preco_{rot}_{_R}",
                    on_change=marca_tocado(prefix),
                )
    with r3:
        st.write("")
        st.button(
            # Rótulo curto de propósito: a coluna estreita do formulário
            # (quando a tela está em duas colunas) não comporta "na Binance" sem
            # quebrar em duas linhas e esticar a altura da linha. O texto
            # completo fica na dica do botão.
            "🔍 Cotar Binance",
            key=f"btn_cotar_{prefix}",
            help="Cotar na Binance o preço de cada lado da operação",
            on_click=cotar_binance, args=(prefix, _R),
        )
        for _nivel, _txt in st.session_state.pop(f"cotar_msg_{prefix}", []):
            getattr(st, _nivel)(_txt)
    return vals["de"], vals["para"]


# ---------------------------------------------------------------- depósito
# Depósito é a única operação que não tem par de moedas: entra só dinheiro. No
# app oficial é o ramo "Depósito de BRL" do radio (app.py:2296-2303), separado
# do formulário De/Para/Taxa. Aqui é igual: Data e Hora, Valor e Corretora.
if opcao == ABA_DEP:
    # Mesmo esqueleto de duas colunas da operação, para o layout não mudar ao
    # trocar de aba.
    c_esq, c_dir = st.columns([1, 1], gap="medium")

    with c_esq:
        st.caption("Dinheiro real entrando na corretora. Grava como saldo BRL positivo.")

        _t = marca_tocado("dep")
        dep_data = st.datetime_input(
            "Data e Hora", key=f"dep_data_{_R}", format="DD/MM/YYYY",
            max_value=agora + timedelta(days=1), on_change=_t,
        )

        d1, d2 = st.columns([2, 3])
        with d1:
            dep_valor = st.number_input(
                "Valor (R$)", min_value=0.0, step=50.0, format="%.2f",
                key=f"dep_valor_{_R}", on_change=_t,
            )
        with d2:
            dep_corretora = st.text_input(
                "Corretora", value="Binance", key="dep_corretora", on_change=_t
            )

    data_str = dep_data.strftime(DATA_FMT)
    linha_dep = {
        "Data": data_str,
        "Moeda": "BRL",
        "Quantidade": float(dep_valor),
        "Preço": 1.0,
        "Investimento": float(dep_valor),
        "Taxa (%)": 0.0,
        "Taxa Moeda": "BRL",
        "Taxa Quantidade": 0.0,
        "Tipo": "Depósito",
        "Corretora": dep_corretora.strip() or "Binance",
        "Preco": None,
        "Index": None,
    }

    erros, avisos = [], []
    if dep_valor <= 0:
        erros.append("Depósito: informe um valor maior que zero.")
    if not dep_corretora.strip():
        erros.append("Depósito: informe a corretora.")
    if dep_data > agora:
        avisos.append("Depósito: a data está no futuro. Confirme se é o que você quer.")

    dup = df[
        (df["Tipo"] == "Depósito")
        & (df["Data"] == data_str)
        & (pd.to_numeric(df["Quantidade"], errors="coerce").round(8)
           == round(dep_valor, 8))
    ]
    if not dup.empty:
        avisos.append(
            f"Depósito: já existe um Depósito de R$ {dep_valor:,.2f} em {data_str}. "
            "Pode ser duplicata."
        )

    with c_dir:
        mostrar_preview(
            [linha_dep],
            f"Uma linha só, em BRL. Saldo BRL: R$ {saldo_brl(df):,.2f} → "
            f"R$ {saldo_brl(df) + dep_valor:,.2f}",
        )
        diagnostico_gated(
            "dep", erros, avisos,
            "Informe o valor e a corretora para gravar o depósito.",
            dep_valor, dep_corretora,
        )

        _sig_dep = (dep_data, dep_valor, dep_corretora)
        _sig_dep_id = hashlib.sha1(repr(_sig_dep).encode()).hexdigest()[:10]
        confirmado_dep = True
        if avisos:
            confirmado_dep = st.checkbox(
                "Li os avisos acima e quero gravar assim mesmo.", key=f"cc_dep_{_sig_dep_id}"
            )

        if slot_gravar.button(
            "💾 Gravar depósito", type="primary",
            disabled=bool(erros) or (bool(avisos) and not confirmado_dep),
        ):
            try:
                salvar(df, [linha_dep])
                st.session_state["_reset"] += 1
                st.session_state["_dep_tocado"] = False
                st.session_state["_flash"] = (
                    f"Depósito gravado: R$ {dep_valor:,.2f}."
                )
                st.info("O app principal lê o CSV a cada interação — basta trocar de aba nele.")
                st.rerun()
            except Exception as exc:
                st.error(f"❌ Falha ao gravar: {exc}")

# --------------------------------------------------- compra / venda / permuta
# Uma aba só para as três. O app identifica a operação pelas moedas, com a
# mesma regra do app oficial (app.py:2072): o que você paga é a entrada, o que
# você recebe é a saída. Dinheiro → cripto é Compra, cripto → cripto é Permuta,
# cripto → dinheiro é Venda. Não existe aba separada para escolher.
if opcao == ABA_OP:
    # Duas colunas: formulário à esquerda, resultado e ação à direita. Antes o
    # preview, os avisos e o botão ficavam empilhados abaixo do formulário, e
    # era preciso rolar a página para chegar no botão de gravar.
    c_esq, c_dir = st.columns([1, 1], gap="medium")

    with c_esq:
        st.caption(
            "O app identifica pelo par: **dinheiro → cripto** é Compra, "
            "**cripto → cripto** é Permuta, **cripto → dinheiro** é Venda."
        )

        (data, corretora, de, de_qtd, para, para_qtd,
         taxa, taxa_qtd) = form_oficial("op", _R)

        preco_de, preco_para = bloco_precos("op", de, para, _R)

    tipo = detectar_tipo(de, para)
    taxa_cambio = ""

    data_str = data.strftime(DATA_FMT)
    taxa_moeda = taxa or "BRL"
    invest = de_qtd * preco_de
    idx_op = int(pd.to_numeric(df["Index"], errors="coerce").max() or 0) + 1

    erros, avisos = [], []

    # ------------------------------------------------------------- validação
    if not de:
        erros.append("Escolha a moeda que vai pagar.")
    if not para:
        erros.append("Escolha a moeda que vai receber.")
    if de and para and de == para:
        erros.append("A moeda que você paga e a que recebe precisam ser diferentes.")
    if de and para and de != para and tipo is None:
        erros.append(
            f"Não dá para identificar a operação com {de} e {para}: precisa "
            "ser uma cripto em pelo menos um dos lados."
        )
    if de_qtd <= 0:
        erros.append("Informe quanto você está pagando.")
    if para_qtd <= 0:
        erros.append("Informe quanto você está recebendo.")
    if taxa_qtd > 0 and not taxa:
        erros.append("Informou taxa mas não a moeda da taxa.")
    if preco_de <= 0 and de and de != "BRL":
        erros.append(f"Informe o preço de 1 {de} em R$ (use Cotar).")
    if preco_para <= 0 and para and para != "BRL":
        erros.append(f"Informe o preço de 1 {para} em R$ (use Cotar).")
    if data > agora:
        avisos.append("A data está no futuro. Confirme se é o que você quer.")

    # A taxa é descontada da quantidade recebida quando é a mesma moeda dela.
    qty_liquida = (
        para_qtd - taxa_qtd if (taxa_qtd > 0 and taxa == para) else para_qtd
    )

    if tipo == "Compra":
        # O que você pagou manda no custo; o preço unitário da cripto sai da
        # divisão. É o que o app.py faz: custo pela entrada, preço = custo/saída.
        preco_efetivo = invest / para_qtd if para_qtd > 0 else 0.0
        if qty_liquida <= 0 and para_qtd > 0:
            erros.append("A taxa é maior que a quantidade comprada.")
        if eh_cripto(de):
            avisos.append(
                f"Você está pagando em {de}, uma stablecoin. O custo será "
                "convertido pelo preço que você informar."
            )
        if preco_para > 0 and para_qtd > 0 and de_qtd > 0:
            por_preco = para_qtd * preco_para
            if abs(por_preco - invest) > 0.01:
                avisos.append(
                    f"O preço informado dá R$ {por_preco:,.2f}, mas você disse "
                    f"que pagou R$ {invest:,.2f}. Vou gravar pelo valor que você "
                    f"pagou (R$ {invest:,.2f}, {preco_efetivo:,.2f} por {para})."
                )

    if tipo in ("Permuta", "Venda"):
        liquida_saida = de_qtd - (taxa_qtd if taxa == de else 0.0)
        if liquida_saida > 0:
            # Guardado num texto em vez de desenhado aqui: este trecho roda
            # entre as duas colunas, e um st.caption solto aqui apareceria na
            # largura toda, embaixo das duas.
            taxa_cambio = (
                f"Taxa de câmbio efetiva: 1 {de} = "
                f"{para_qtd / liquida_saida:,.8f} {para}"
            )

    # Saldo do que sai. Estourar não é erro de digitação — às vezes a operação
    # e o depósito caem no mesmo minuto — então é aviso com confirmação.
    if de and de_qtd > 0:
        tem = saldo_moeda(df, de, data)
        if de_qtd > tem:
            if eh_fiat(de):
                avisos.append(
                    f"{de} insuficiente: a operação custa R$ {invest:,.2f} e há "
                    f"R$ {tem:,.2f} em {data_str}. Se as duas caírem no mesmo "
                    "minuto, grave o depósito primeiro."
                )
            else:
                avisos.append(
                    f"Saldo de {de} insuficiente: você envia {de_qtd:,.8f} e "
                    f"há {tem:,.8f}."
                )

    if taxa_qtd > 0 and taxa:
        tem_taxa = saldo_moeda(df, taxa, data)
        if taxa_qtd > tem_taxa:
            avisos.append(
                f"Taxa de {taxa_qtd:g} {taxa}, mas o saldo em {data_str} é "
                f"{tem_taxa:,.8f}."
            )

    # ---------------------------------------------------------------- linhas
    if tipo == "Compra":
        linhas = [
            {
                "Data": data_str, "Moeda": para, "Quantidade": float(qty_liquida),
                "Preço": float(preco_efetivo), "Investimento": float(invest),
                "Taxa (%)": 0.0, "Taxa Moeda": taxa_moeda,
                "Taxa Quantidade": float(taxa_qtd), "Tipo": "Compra",
                "Corretora": corretora, "Preco": "", "Index": "",
            },
            {
                "Data": data_str, "Moeda": de, "Quantidade": -float(de_qtd),
                "Preço": float(preco_de), "Investimento": -float(invest),
                "Taxa (%)": 0.0, "Taxa Moeda": taxa_moeda,
                "Taxa Quantidade": float(taxa_qtd), "Tipo": "Compra - Saída",
                "Corretora": corretora, "Preco": "", "Index": "",
            },
        ]
        resumo = (
            f"{de_qtd:,.8f} {de} → {qty_liquida:,.8f} {para} · "
            f"custo R$ {invest:,.2f} · "
            f"saldo {para} {saldo_moeda(df, para):.8f} → "
            f"{saldo_moeda(df, para) + qty_liquida:.8f}"
        )
    elif tipo in ("Permuta", "Venda"):
        # Permuta e Venda têm exatamente a mesma forma: uma perna negativa, uma
        # positiva, as duas com o mesmo Index para dizer que é uma operação só.
        # Muda só o rótulo do Tipo, e é o app oficial que define os nomes.
        saida = "Saída"
        linhas = [
            {
                "Data": data_str, "Moeda": de, "Quantidade": -float(de_qtd),
                "Preço": float(preco_de),
                "Investimento": -float(de_qtd * preco_de), "Taxa (%)": 0.0,
                "Taxa Moeda": taxa_moeda, "Taxa Quantidade": float(taxa_qtd),
                "Tipo": f"{tipo} - {saida}", "Corretora": corretora,
                "Preco": "", "_Index": idx_op,
            },
            {
                "Data": data_str, "Moeda": para, "Quantidade": float(para_qtd),
                "Preço": float(preco_para),
                "Investimento": float(para_qtd * preco_para), "Taxa (%)": 0.0,
                "Taxa Moeda": taxa_moeda, "Taxa Quantidade": float(taxa_qtd),
                "Tipo": f"{tipo} - Entrada", "Corretora": corretora,
                "Preco": "", "_Index": idx_op,
            },
        ]
        resumo = (
            f"{de_qtd:,.8f} {de} → {para_qtd:,.8f} {para} · "
            f"saldo {de} {saldo_moeda(df, de):.8f} → "
            f"{saldo_moeda(df, de) - de_qtd:.8f}"
        )
    else:
        linhas = []
        resumo = "Escolha as duas moedas para ver o que será gravado."

    if tipo and not erros:
        _achados = []
        for _r in linhas:
            _ex = df[
                (pd.to_datetime(df["Data"], format=DATA_FMT, errors="coerce") == data)
                & (df["Moeda"] == _r["Moeda"])
                & (pd.to_numeric(df["Quantidade"], errors="coerce").round(8)
                   == round(float(_r["Quantidade"]), 8))
            ]
            if len(_ex):
                _achados.append(
                    f"{_r['Tipo']} de {float(_r['Quantidade']):,.8f} {_r['Moeda']}"
                )
        if _achados:
            avisos.append(
                f"Pode ser duplicata: já existe {'; '.join(_achados)} "
                f"em {data:%d/%m/%Y %H:%M}."
            )

    with c_dir:
        if tipo:
            st.info(
                f"Operação identificada: **{NOME_TIPO[tipo]}** — {de} → {para}."
            )
        else:
            st.info("Escolha as duas moedas para o app identificar a operação.")
        if taxa_cambio:
            st.caption(taxa_cambio)

        mostrar_preview(
            linhas,
            resumo if not tipo
            else f"{len(linhas)} linha(s) do tipo {tipo}. "
                 + ("As duas com o mesmo Index: é uma operação só. "
                    if tipo != "Compra" else "A perna do dinheiro sai negativa."),
        )

        diagnostico_gated(
            "op", erros, avisos,
            "Escolha as moedas, os valores e a corretora para gravar.",
            de, para, taxa, de_qtd, para_qtd, taxa_qtd, corretora,
        )

        # A confirmação vale para a operação que está na tela, e só para ela: a
        # chave carrega o resumo dos campos, então mexer em qualquer um gera uma
        # chave nova e o checkbox nasce desmarcado.
        _sig = (tipo, data, de, de_qtd, para, para_qtd, taxa, taxa_qtd,
                preco_de, preco_para, corretora)
        _sig_id = hashlib.sha1(repr(_sig).encode()).hexdigest()[:10]

        confirmado = True
        if avisos:
            confirmado = st.checkbox(
                "Li os avisos acima e quero gravar assim mesmo.", key=f"cc_op_{_sig_id}"
            )

        _rotulo = f"💾 Gravar {tipo.lower()}" if tipo else "💾 Gravar"
        if slot_gravar.button(
            _rotulo, type="primary",
            disabled=bool(erros) or (bool(avisos) and not confirmado),
        ):
            try:
                # A Compra já sai com a taxa embutida na quantidade. Permuta e Venda
                # passam por aplicar_taxa, que cria a linha Retirada quando a taxa
                # é de outra moeda.
                _gravar = (
                    linhas if tipo == "Compra"
                    else aplicar_taxa(pd.DataFrame(linhas)).to_dict("records")
                )
                salvar(df, _gravar)
                st.session_state["_reset"] += 1
                st.session_state["_op_tocado"] = False
                st.session_state["_flash"] = (
                    f"{tipo} gravada: {de_qtd:,.8f} {de} → {para_qtd:,.8f} {para}."
                )
                st.info("O app principal lê o CSV a cada interação — basta trocar de aba nele.")
                st.rerun()
            except Exception as exc:
                st.error(f"❌ Falha ao gravar: {exc}")


render_system_backup_ui(
    BASE_DIR,
    files=("app_rapido.py", "utils/csv_sync.py", "utils/system_backup.py"),
    key="rapido_system_backup",
    scope="app_rapido",
)
