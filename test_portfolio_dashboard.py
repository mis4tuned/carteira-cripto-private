from types import SimpleNamespace

import portfolio_dashboard as dashboard


def test_fetch_live_prices_falls_back_to_coingecko_for_unavailable_binance_pairs(
    monkeypatch,
):
    monkeypatch.setattr(
        dashboard,
        "_fetch_binance_ticker_price",
        lambda pair: (pair, None, "Binance indisponível"),
    )
    requested = {}

    def fake_get(url, *, params, timeout):
        requested.update(url=url, params=params, timeout=timeout)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "bitcoin": {"brl": 420000},
                "pudgy-penguins": {"brl": 0.04},
                "pump-fun": {"brl": 0.02},
            },
        )

    monkeypatch.setattr(dashboard.requests, "get", fake_get)

    prices, sources, messages = dashboard.fetch_live_prices(
        ("BTC", "PENGU", "PUMP")
    )

    assert prices == {"BTC": 420000, "PENGU": 0.04, "PUMP": 0.02}
    assert sources == {
        "BTC": "CoinGecko",
        "PENGU": "CoinGecko",
        "PUMP": "CoinGecko",
    }
    assert messages == []
    assert requested["url"].endswith("/simple/price")
    assert set(requested["params"]["ids"].split(",")) == {
        "bitcoin",
        "pudgy-penguins",
        "pump-fun",
    }
