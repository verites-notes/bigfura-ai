"""Тесты AI-ассистента: без сети, с фейковым клиентом Anthropic."""
from __future__ import annotations

import json
from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest

from ai.assistant import Assistant, AssistantError, sanitize_telegram_html
from ai.tools import ToolExecutor
from db.models import Product
from db.repo import Repo


def text_block(t):
    return SimpleNamespace(type="text", text=t)


def tool_block(id_, name, inp):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=inp)


def resp(content, stop):
    return SimpleNamespace(content=content, stop_reason=stop)


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.messages = self

    async def create(self, **kw):
        # копия messages на момент вызова
        kw = dict(kw, messages=json.loads(json.dumps(kw["messages"], default=str)))
        self.calls.append(kw)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
async def repo():
    r = await Repo(":memory:").connect()
    await r.upsert_products([
        Product(url="https://bigfura.ru/p/1", name="Фильтр масляный DAF XF106", brand="STARTEC",
                article="INF1110", price=1500, in_stock=True, truck_brand="DAF", model="DAF XF106",
                unit="Фильтры DAF XF106"),
        Product(url="https://bigfura.ru/p/2", name="Подушка кабины MAN TGA", brand="FEBI",
                article="FB-2222", price=None, in_stock=False, truck_brand="MAN", model="MAN TGA",
                unit="Кабина MAN TGA"),
    ])
    yield r
    await r.close()


def make(repo, responses, **kw):
    client = FakeClient(responses)
    return Assistant(repo, api_key="test", model="claude-sonnet-5-5", client=client, **kw), client


async def test_tool_loop_and_product_ids(repo):
    a, client = make(repo, [
        resp([text_block("Ищу"), tool_block("tu1", "search_products", {"query": "фильтр масляный DAF"})], "tool_use"),
        resp([text_block("Подойдёт <b>Фильтр</b>, артикул <code>INF1110</code> **в наличии**")], "end_turn"),
    ])
    r = await a.ask(1, "что поставить на DAF?")
    assert "<b>в наличии</b>" in r.text
    assert len(r.product_ids) == 1
    assert r.wants_manager is False
    assert len(client.calls) == 2
    second = client.calls[1]["messages"]
    assert second[-1]["role"] == "user"
    tr = second[-1]["content"][0]
    assert tr["type"] == "tool_result" and tr["tool_use_id"] == "tu1"
    data = json.loads(tr["content"])
    assert data["products"][0]["article"] == "INF1110"
    # кеширование: system и последний tool
    assert client.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert client.calls[0]["tools"][-1]["cache_control"] == {"type": "ephemeral"}


async def test_mentioned_products_first_max5(repo):
    a, _ = make(repo, [
        resp([tool_block("t", "list_products_in_category", {"truck_brand": "MAN"}),
              tool_block("t2", "search_products", {"query": "INF1110"})], "tool_use"),
        resp([text_block("Берите FB-2222")], "end_turn"),
    ])
    r = await a.ask(1, "x")
    p2 = (await repo.search_by_article("FB2222"))[0].id
    assert r.product_ids[0] == p2 and len(r.product_ids) == 2


async def test_tool_error_is_error_result_and_manager(repo):
    a, client = make(repo, [
        resp([tool_block("a", "get_product", {"product_id": 9999}),
              tool_block("b", "nope", {}),
              tool_block("c", "request_manager", {"reason": "VIN"})], "tool_use"),
        resp([text_block("Передал менеджеру")], "end_turn"),
    ])
    r = await a.ask(1, "подберите по VIN")
    assert r.wants_manager is True
    res = client.calls[1]["messages"][-1]["content"]
    assert [x["tool_use_id"] for x in res] == ["a", "b", "c"]
    assert res[0].get("is_error") and res[1].get("is_error") and not res[2].get("is_error")


async def test_history_saved_trimmed_and_reset(repo):
    a, client = make(repo, [resp([text_block(f"ответ {i}")], "end_turn") for i in range(6)], history_limit=4)
    for i in range(5):
        await a.ask(7, f"вопрос {i}")
    h = a.history(7)
    assert len(h) == 4 and h[0]["role"] == "user" and h[-1]["content"] == "ответ 4"
    assert h[0]["content"] == "вопрос 3"
    # во вторую итерацию ушла предыдущая история
    assert client.calls[1]["messages"][0]["content"] == "вопрос 0"
    assert a.history(8) == []
    a.reset(7)
    assert a.history(7) == []


async def test_history_stores_only_text(repo):
    a, _ = make(repo, [
        resp([tool_block("t", "search_products", {"query": "INF1110"})], "tool_use"),
        resp([text_block("ok")], "end_turn"),
    ])
    await a.ask(1, "hi")
    assert a.history(1) == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "ok"}]


async def test_context_product(repo):
    pid = (await repo.search_by_article("INF1110"))[0].id
    a, client = make(repo, [resp([text_block("ok")], "end_turn")])
    await a.ask(1, "подойдёт?", context_product_id=pid)
    msg = client.calls[0]["messages"][-1]["content"]
    assert "INF1110" in msg and "подойдёт?" in msg


async def test_api_error_to_assistant_error(repo):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    a, _ = make(repo, [anthropic.APIConnectionError(request=req)])
    with pytest.raises(AssistantError):
        await a.ask(1, "x")
    assert a.history(1) == []


async def test_disabled_without_key(repo):
    a = Assistant(repo, api_key="", model="m")
    assert a.enabled is False
    with pytest.raises(AssistantError):
        await a.ask(1, "x")


async def test_max_iterations(repo):
    loop = [resp([tool_block(f"t{i}", "list_catalog", {})], "tool_use") for i in range(5)]
    a, client = make(repo, loop + [resp([text_block("итог")], "tool_use")])
    r = await a.ask(1, "x")
    assert r.text == "итог" and len(client.calls) == 6
    assert client.calls[-1]["tool_choice"] == {"type": "none"}


async def test_executor_catalog(repo):
    ex = ToolExecutor(repo)
    s, ids, m = await ex.execute("list_catalog", {})
    assert {b["name"] for b in json.loads(s)["brands"]} == {"DAF", "MAN"}
    s, _, _ = await ex.execute("list_catalog", {"truck_brand": "DAF"})
    assert json.loads(s)["models"][0]["name"] == "DAF XF106"
    s, ids, _ = await ex.execute("search_products", {"query": "масляный", "truck_brand": "MAN"})
    assert json.loads(s)["count"] == 0 and ids == []


# ---------------- sanitizer
def test_san_script_escaped():
    out = sanitize_telegram_html("a <script>alert(1)</script> b")
    assert "<script" not in out and "&lt;script&gt;" in out


def test_san_unclosed_and_misnested():
    assert sanitize_telegram_html("<b>жирный") == "<b>жирный</b>"
    assert sanitize_telegram_html("<b><i>x</b>") == "<b><i>x</i></b>"
    assert sanitize_telegram_html("x</b>y") == "xy"


def test_san_markdown_and_br():
    assert sanitize_telegram_html("**md** текст") == "<b>md</b> текст"
    assert sanitize_telegram_html("a<br>b<br/>c") == "a\nb\nc"


def test_san_amp_lt():
    assert sanitize_telegram_html("A & B < C > D") == "A &amp; B &lt; C &gt; D"
    assert sanitize_telegram_html("A &amp; B &lt;") == "A &amp; B &lt;"


def test_san_link():
    assert sanitize_telegram_html('<a href="https://bigfura.ru/x?a=1&b=2">т</a>') == \
        '<a href="https://bigfura.ru/x?a=1&amp;b=2">т</a>'
    assert sanitize_telegram_html('<a href="javascript:alert(1)">т</a>') == "т"


def test_san_truncate():
    out = sanitize_telegram_html("<b>" + "слово " * 2000 + "</b>")
    assert len(out) <= 3800 and out.endswith("</b>") and "…" in out
    out = sanitize_telegram_html("x" * 5000 + " &amp; ")
    assert len(out) <= 3800


async def test_request_manager_does_not_claim_manager_was_notified():
    from ai.tools import ToolExecutor

    res, ids, mgr = await ToolExecutor(None).execute("request_manager", {"reason": "VIN"})
    assert mgr is True and "НЕ уведомлён" in res and "будет подключён" not in res
