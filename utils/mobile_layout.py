"""Mobile-only full-width AMOLED layout for Streamlit screens."""

import os

import streamlit as st


def configure_page(**kwargs):
    if os.environ.get("PORTFOLIO_HUB_MODE") != "1":
        st.set_page_config(**kwargs)


def is_embedded():
    return (
        os.environ.get("PORTFOLIO_HUB_MODE") == "1"
        or st.query_params.get("embedded") == "1"
    )


def apply_mobile_layout():
    st.markdown(
        """
        <style>
        @media (max-width: 768px) {
            :root {
                color-scheme: dark;
                font-size: clamp(14px, 3.8vw, 16px);
                background: #000000 !important;
            }
            h1 {
                font-size: clamp(1.25rem, 5vw, 1.55rem) !important;
                line-height: 1.2 !important;
            }
            h2 {
                font-size: clamp(1.15rem, 4.5vw, 1.4rem) !important;
                line-height: 1.25 !important;
            }
            h3, h4 {
                font-size: clamp(1rem, 4vw, 1.2rem) !important;
                line-height: 1.3 !important;
            }
            html, body, #root, .stApp, [data-testid="stAppViewContainer"],
            [data-testid="stMain"] {
                background: #000000 !important;
                color: #eaecef;
                box-sizing: border-box !important;
                max-width: 100% !important;
                overflow-x: hidden !important;
            }
            body { margin: 0 !important; }
            [data-testid="stAppViewContainer"], [data-testid="stMain"] {
                width: 100% !important;
                max-width: 100% !important;
                margin: 0 !important;
                padding: 0 !important;
            }
            [data-testid="stMainBlockContainer"], .block-container {
                width: 100% !important;
                max-width: 100% !important;
                margin: 0 !important;
                padding: 0 !important;
                box-sizing: border-box !important;
            }
            [data-testid="stHorizontalBlock"],
            [data-testid="stColumn"],
            [data-testid="stElementContainer"] {
                min-width: 0 !important;
                max-width: 100% !important;
                box-sizing: border-box !important;
            }
            [data-testid="stHorizontalBlock"] {
                display: grid !important;
                grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr)) !important;
                gap: 0.6rem !important;
            }
            [data-testid="stColumn"] {
                width: auto !important;
                min-width: 0 !important;
                flex: none !important;
            }
            [data-testid="stWidgetLabel"] p {
                color: #c4c9cf !important;
                opacity: 1 !important;
            }
            [data-testid="stMetricLabel"] p,
            [data-testid="stCaptionContainer"] {
                color: #9aa3ad !important;
            }
            [data-testid="stMetricValue"],
            [data-testid="stMetricValue"] p {
                color: #eaecef !important;
            }
            [data-testid="stTabs"] button[role="tab"] {
                color: #aeb7c2 !important;
                min-height: 44px !important;
            }
            [data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
                color: #f5f6f7 !important;
            }
            [data-testid="stTabScrollButton"],
            [data-testid="stTabs"] button[aria-label*="Scroll"] {
                background: #080808 !important;
                color: #eaecef !important;
                border-color: #303030 !important;
                min-width: 44px !important;
                min-height: 44px !important;
            }
            [data-testid="stAlert"] p {
                color: #eaecef !important;
            }
            [data-testid="stTextInput"] input,
            [data-testid="stNumberInput"] input,
            [data-testid="stDateInput"] input,
            [data-testid="stDateTimeInput"] input,
            [data-testid="stTimeInput"] input,
            [data-testid="stTextArea"] textarea,
            [data-testid="stSelectbox"] [data-baseweb="select"] > div,
            [data-testid="stMultiSelect"] [data-baseweb="select"] > div {
                background: #000000 !important;
                color: #eaecef !important;
                border-color: #303030 !important;
            }
            [data-testid="stTextInput"] input,
            [data-testid="stNumberInput"] input,
            [data-testid="stDateInput"] input,
            [data-testid="stDateTimeInput"] input,
            [data-testid="stTimeInput"] input,
            [data-testid="stTextArea"] textarea {
                font-size: max(16px, 1rem) !important;
            }
            [data-testid="stNumberInput"] button,
            [data-testid="stDateInput"] button,
            [data-testid="stDateTimeInput"] button,
            button[kind="secondary"] {
                background: #080808 !important;
                color: #eaecef !important;
                border-color: #303030 !important;
            }
            [data-testid="stButton"] button,
            [data-testid="stFormSubmitButton"] button,
            [data-testid="stDownloadButton"] button {
                min-height: 44px !important;
                font-size: clamp(0.9rem, 3.8vw, 1rem) !important;
            }
            [data-baseweb="popover"],
            [data-baseweb="menu"],
            [role="listbox"],
            [role="option"] {
                background: #000000 !important;
                color: #eaecef !important;
            }
            .bi-nova {
                color: #4ade80 !important;
                background: rgba(34, 197, 94, 0.12) !important;
                border-color: #16a34a !important;
            }
            .bi-existe, .bi-horario {
                color: #fca5a5 !important;
                background: rgba(239, 68, 68, 0.12) !important;
                border-color: #ef4444 !important;
            }
            .bi-fusao, .bi-pino-selo {
                color: #93c5fd !important;
                background: rgba(59, 130, 246, 0.12) !important;
                border-color: #3b82f6 !important;
            }
            div[class*="st-key-app-refresh-control"] {
                position: static !important;
                inset: auto !important;
                z-index: auto !important;
                width: auto !important;
            }
            [data-testid="stDataFrame"], [data-testid="stTable"] {
                max-width: 100% !important;
                overflow-x: auto !important;
            }
            [data-testid="stWidgetLabel"] p { overflow-wrap: anywhere; }
            [data-testid="stSidebar"] { display: none !important; }
            footer { display: none !important; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
