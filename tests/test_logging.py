"""结构化日志：JSON 字段、request_id/tenant 绑定、文本模式。"""

from __future__ import annotations

import io
import json
import logging

from app.logging_setup import JsonFormatter, bind_request, bind_tenant, reset_context


def _record(**kwargs) -> logging.LogRecord:
    return logging.LogRecord(
        name=kwargs.get("name", "test.logger"),
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=kwargs.get("msg", "hello"),
        args=(),
        exc_info=None,
    )


def test_json_formatter_contains_request_and_tenant() -> None:
    reset_context()
    bind_request("rid-123")
    bind_tenant("acme", "alice", "s1")
    out = JsonFormatter().format(_record(msg="开始处理"))
    payload = json.loads(out)
    assert payload["request_id"] == "rid-123"
    assert payload["tenant"] == "acme/alice/s1"
    assert payload["level"] == "INFO"
    assert payload["msg"] == "开始处理"
    assert payload["logger"] == "test.logger"


def test_json_formatter_includes_extras() -> None:
    reset_context()
    record = _record()
    record.tool = "sql_query"          # 自定义字段
    record.elapsed_ms = 12
    payload = json.loads(JsonFormatter().format(record))
    assert payload["tool"] == "sql_query"
    assert payload["elapsed_ms"] == 12


def test_text_mode_still_readable() -> None:
    from app.logging_setup import TextFormatter

    reset_context()
    bind_request("rid-text")
    out = TextFormatter("%(levelname)s [%(request_id)s] %(message)s").format(_record(msg="ping"))
    assert "rid-text" in out and "ping" in out


def test_setup_logging_switches(monkeypatch) -> None:
    from app.logging_setup import setup_logging

    setup_logging("DEBUG", "json")
    root = logging.getLogger()
    assert root.level == logging.DEBUG
    assert isinstance(root.handlers[0].formatter, JsonFormatter)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logging.getLogger("probe").addHandler(handler)
    logging.getLogger("probe").propagate = False
    logging.getLogger("probe").info("一条日志")
    assert json.loads(stream.getvalue().strip())["msg"] == "一条日志"
