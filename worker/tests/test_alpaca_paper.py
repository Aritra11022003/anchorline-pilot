"""The real Alpaca client's new order paths, against a fake HTTP session."""
import pytest
import requests

from anchorline.alpaca import Alpaca

PAPER = "https://paper-api.alpaca.markets"


class Resp:
    def __init__(self, code=200, body=None):
        self.status_code, self.body = code, body if body is not None else {}
    def raise_for_status(self):
        if self.status_code >= 400:
            e = requests.HTTPError(str(self.status_code)); e.response = self; raise e
    def json(self): return self.body


class Session:
    def __init__(self, *resps):
        self.resps, self.calls = list(resps), []
    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.resps.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def client(*resps):
    s = Session(*resps)
    return Alpaca("k", "s", PAPER, session=s, sleep=lambda x: None), s


def test_limit_order_body_is_a_day_limit_and_posts_once():
    a, s = client(Resp(200, {"id": "1"}))
    a.submit_limit_order("KO", 5, "buy", 94.0, "paper_test-x-buy")
    (method, url, kw), = s.calls
    assert method == "POST" and url == PAPER + "/v2/orders"
    assert kw["json"] == {"symbol": "KO", "qty": "5", "side": "buy", "type": "limit", "limit_price": "94.00",
                          "time_in_force": "day", "client_order_id": "paper_test-x-buy"}


def test_limit_order_never_retries_or_swallows_errors():
    a, s = client(requests.exceptions.ReadTimeout("t"), Resp(200, {"id": "2"}))
    with pytest.raises(requests.exceptions.ReadTimeout):
        a.submit_limit_order("KO", 5, "buy", 94.0, "c")
    assert len(s.calls) == 1
    a, s = client(Resp(422, {"message": "bad"}))
    with pytest.raises(requests.HTTPError):  # a 422 is NOT converted into "the original order"
        a.submit_limit_order("KO", 5, "buy", 94.0, "c")


def test_order_by_client_id_returns_none_only_for_404():
    a, _ = client(Resp(404))
    assert a.order_by_client_id("c") is None
    a, _ = client(Resp(500))
    with pytest.raises(requests.HTTPError):
        a.order_by_client_id("c")
    a, _ = client(Resp(200, {"id": "9"}))
    assert a.order_by_client_id("c")["id"] == "9"


def test_truncated_lists_are_errors_not_silent_partial_views():
    a, _ = client(Resp(200, [{"id": str(i)} for i in range(500)]))
    with pytest.raises(RuntimeError, match="truncated"):
        a.list_orders("all", "KO")
    a, _ = client(Resp(200, [{} for _ in range(100)]))
    with pytest.raises(RuntimeError, match="truncated"):
        a.fill_activities()


def test_paper_url_only():
    with pytest.raises(Exception):
        Alpaca("k", "s", "https://api.alpaca.markets")
