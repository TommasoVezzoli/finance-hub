"""Advisor agent loop + chat endpoint, driven by a mocked LLM (no network)."""

import asyncio
import json

import pytest

from app.db.models import Account, AccountKind
from app.services import advisor
from app.services.advisor import MAX_TOOL_ROUNDS, RATE_LIMIT_MESSAGE, run_chat
from app.services.llm import LLMRateLimitedError


class FakeDriver:
    """Scripted driver: each entry is the final message of one LLM round.

    Records every messages list it receives so tests can assert what the
    model was shown (tool results fed back, history shape, ...).
    """

    model = "fake-model"

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0
        self.seen = []

    async def stream(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        if not self.script:
            raise AssertionError("FakeDriver script exhausted")
        entry = self.script[0]
        if len(self.script) > 1:
            self.script.pop(0)  # last entry repeats (for the iteration-cap test)
        self.calls += 1
        if isinstance(entry, Exception):
            raise entry
        for piece in entry.get("deltas", []):
            yield {"type": "delta", "text": piece}
        yield {
            "type": "message",
            "content": entry.get("content", ""),
            "tool_calls": entry.get("tool_calls", []),
            "raw": None,
        }


def collect(db, message, driver, conversation_id=None):
    async def _run():
        return [
            e
            async for e in run_chat(db, message, conversation_id=conversation_id, driver=driver)
        ]

    return asyncio.run(_run())


def test_tool_dispatch_feeds_result_back(db):
    db.add(Account(name="Conto", kind=AccountKind.checking, current_balance=1234))
    db.commit()

    driver = FakeDriver(
        [
            {"tool_calls": [{"id": "c1", "name": "get_net_worth_summary", "arguments": "{}"}]},
            {"deltas": ["Your net worth ", "is €1,234."], "content": "Your net worth is €1,234."},
        ]
    )
    events = collect(db, "how am I doing?", driver)

    assert {"type": "tool", "name": "get_net_worth_summary"} in events
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "Your net worth is €1,234."
    assert events[-1]["type"] == "done"
    assert driver.calls == 2

    # Round 2 must contain the tool result with real numbers from the DB.
    tool_msgs = [m for m in driver.seen[1] if m["role"] == "tool"]
    assert len(tool_msgs) == 1
    assert json.loads(tool_msgs[0]["content"])["net_worth"] == 1234.0
    # Privacy guard: no external ids in tool output.
    assert "external_id" not in tool_msgs[0]["content"]


def test_max_iteration_cap(db):
    # Driver requests a tool on every round, forever: loop must stop at the cap.
    driver = FakeDriver(
        [{"tool_calls": [{"id": "c", "name": "get_net_worth_summary", "arguments": "{}"}]}]
    )
    events = collect(db, "loop forever", driver)
    assert driver.calls == MAX_TOOL_ROUNDS
    assert events[-1]["type"] == "done"


def test_malformed_tool_args_recoverable(db):
    driver = FakeDriver(
        [
            {"tool_calls": [{"id": "c1", "name": "search_transactions", "arguments": "{not json"}]},
            {"tool_calls": [{"id": "c2", "name": "no_such_tool", "arguments": "{}"}]},
            {"content": "recovered"},
        ]
    )
    events = collect(db, "find stuff", driver)
    assert events[-1]["type"] == "done"

    # Both failures were returned as {"error": ...} tool results, not raised.
    second_round = [m for m in driver.seen[1] if m["role"] == "tool"]
    assert "invalid arguments" in json.loads(second_round[0]["content"])["error"]
    third_round = [m for m in driver.seen[2] if m["role"] == "tool"]
    assert "unknown tool" in json.loads(third_round[-1]["content"])["error"]


def test_rate_limit_surfaces_friendly_message(db):
    driver = FakeDriver([LLMRateLimitedError("429")])
    events = collect(db, "hello", driver)
    assert events == [{"type": "error", "message": RATE_LIMIT_MESSAGE}]


def test_history_is_capped(db):
    driver = FakeDriver([{"content": "ok"}])
    conv = "conv-cap"
    for i in range(30):
        advisor._save(db, conv, "user", f"msg {i}")
        advisor._save(db, conv, "assistant", f"reply {i}")
    collect(db, "latest question", driver, conversation_id=conv)
    # system prompt + capped history + date message
    sent = driver.seen[0]
    assert len(sent) == 1 + advisor.HISTORY_LIMIT + 1
    assert sent[0]["role"] == "system"
    assert "Today's date" in sent[-1]["content"]


def test_chat_endpoint_contract(client, db, monkeypatch):
    driver = FakeDriver(
        [
            {"tool_calls": [{"id": "c1", "name": "get_positions", "arguments": "{}"}]},
            {"deltas": ["All good."], "content": "All good."},
        ]
    )
    monkeypatch.setattr("app.api.advisor.get_driver", lambda: driver)

    resp = client.post("/api/advisor/chat", json={"message": "portfolio?"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[5:].strip())
        for line in resp.text.splitlines()
        if line.startswith("data:")
    ]
    types = [e["type"] for e in events]
    assert types == ["tool", "delta", "done"]
    conversation_id = events[-1]["conversation_id"]

    # History survives and is exposed via the conversations endpoint.
    history = client.get(f"/api/advisor/conversations/{conversation_id}").json()
    roles = [m["role"] for m in history]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert history[-1]["content"] == "All good."

    # Follow-up in the same conversation reuses the stored history.
    driver2 = FakeDriver([{"deltas": ["Hi again"], "content": "Hi again"}])
    monkeypatch.setattr("app.api.advisor.get_driver", lambda: driver2)
    resp2 = client.post(
        "/api/advisor/chat",
        json={"message": "and now?", "conversation_id": conversation_id},
    )
    assert resp2.status_code == 200
    sent_roles = [m["role"] for m in driver2.seen[0]]
    assert sent_roles.count("user") >= 2  # previous turn + new question


def test_chat_endpoint_unconfigured(client, monkeypatch):
    from app.services.llm import LLMNotConfiguredError

    def boom():
        raise LLMNotConfiguredError("ADVISOR_API_KEY is not set")

    monkeypatch.setattr("app.api.advisor.get_driver", boom)
    resp = client.post("/api/advisor/chat", json={"message": "hi"})
    assert resp.status_code == 200
    events = [
        json.loads(line[5:].strip())
        for line in resp.text.splitlines()
        if line.startswith("data:")
    ]
    assert events[0]["type"] == "error"
    assert "not configured" in events[0]["message"].lower()


def test_status_endpoint(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "advisor_provider", "groq")
    monkeypatch.setattr(settings, "advisor_api_key", None)
    status = client.get("/api/advisor/status").json()
    assert status == {
        "provider": "groq",
        "model": "llama-3.3-70b-versatile",
        "configured": False,
        "reason": "ADVISOR_API_KEY is not set (provider 'groq')",
    }

    monkeypatch.setattr(settings, "advisor_api_key", "gsk_test")
    status = client.get("/api/advisor/status").json()
    assert status["configured"] is True


def test_null_and_empty_arguments_are_accepted(db):
    # Groq's llama sends arguments "null" for parameterless tools; "" also happens.
    for raw in ("null", "", "{}"):
        out = json.loads(advisor.execute_tool(db, "get_net_worth_summary", raw))
        assert "error" not in out


@pytest.mark.parametrize(
    "name,args",
    [
        ("get_spending_by_category", {"month": "2026-05"}),
        ("get_monthly_cashflow", {"months": 3}),
        ("search_transactions", {"query": "esselunga", "limit": 5}),
    ],
)
def test_db_tools_run_without_network(db, name, args):
    out = json.loads(advisor.execute_tool(db, name, json.dumps(args)))
    assert isinstance(out, list)
