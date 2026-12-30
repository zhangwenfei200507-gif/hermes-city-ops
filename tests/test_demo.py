"""Multi-session cross-restart demo, Hermes redaction/trace unpacking & config rendering tests."""

import json
import sys

import pytest
from scripts import hermes_live
from scripts import run_multisession_demo as demo


def test_selection_and_followup_rules():
    items = [
        dict(date="2026-11-09", deviation_pct=-35.3),
        dict(date="2026-11-15", deviation_pct=-60),
        dict(date="2026-11-03", deviation_pct=50),
    ]
    assert demo.choose(items, "2026-11-15")["date"] == "2026-11-09"
    with pytest.raises(ValueError):
        demo.choose(items, "2026-11-09")
    assert demo.followup(100, 100, -40) == ("resolved", 0)
    assert demo.followup(70, 100, -40) == ("monitoring", -30)
    assert demo.followup(55, 100, -40) == ("escalated", -45)


def test_hermes_live_redaction_batch_trace_and_secretless_config():
    fake_key = "sk-" + "proj-1234567890abcdef"
    cleaned = hermes_live.redact(
        {
            "api_key": "drop",
            "note": f"Bearer tok_123 postgresql://u:p@h:5432/db {fake_key}",
        }
    )
    assert "api_key" not in cleaned
    assert fake_key not in cleaned["note"] and "postgresql://" not in cleaned["note"]

    messages = [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call_1",
                    "function": {
                        "name": "tool_call",
                        "arguments": json.dumps(
                            {
                                "calls": [
                                    {"name": "mcp__city_ops__get_ridership_summary"},
                                    {"name": "mcp__city_ops__drilldown_komuter_od"},
                                ]
                            }
                        ),
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": json.dumps({"results": [{"total": 14870}, {"total": 14831}]}),
        },
    ]
    trace = hermes_live.trace_messages(messages)
    assert [s["tool"] for s in trace] == ["get_ridership_summary", "drilldown_komuter_od"]

    cfg = hermes_live.build_hermes_config("docker")
    dumped = json.dumps(cfg)
    assert "city_ops" in dumped and "sk-" not in dumped and "api_key" not in dumped.lower()
    stdio_cfg = hermes_live.build_hermes_config("local-stdio")
    assert stdio_cfg["mcp_servers"]["city_ops"]["command"] == sys.executable
