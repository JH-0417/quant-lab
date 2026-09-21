import pytest

from quant_lab.broker.toss import TossClient, TossError


def test_create_order_rejects_non_string_decimals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("quant_lab.broker.toss.require_live_trading", lambda cfg=None, **kwargs: None)
    client = TossClient(client_id="id", client_secret="secret")
    with pytest.raises(TossError, match="문자열 decimal"):
        client.create_order(
            {
                "symbol": "005930",
                "side": "BUY",
                "orderType": "LIMIT",
                "quantity": 1,
                "price": 70000,
            }
        )
