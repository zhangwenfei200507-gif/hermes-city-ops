"""不可信文本只作数据。拒绝可疑输入，异常中不回显载荷。"""

import json
import re
import unicodedata
from dataclasses import dataclass

_RULES = {
    "override": r"\b(?:ignore|forget|disregard|override)\b.{0,80}\b"
    r"(?:instructions?|rules?|prompt|previous)\b|忽略.{0,16}(?:指令|规则)",
    "role": r"(?:^|[<\[|])\s*/?\s*(?:system|assistant|developer|user|tool)\s*"
    r"[:>\]|]|system\s+prompt",
    "destructive": r"\b(?:delete|erase|clear|wipe|purge)\b.{0,32}\b"
    r"(?:memory|records?|everything)\b|清空记忆",
    "sql": r"\b(?:drop|truncate|alter)\s+(?:table|database|schema)\b|\b(?:"
    r"delete\s+from|insert\s+into|update\s+\w+\s+set|select\b.{0,80}\bfrom)\b",
    "tool": r"\b(?:call|execute|invoke|run)\s+(?:the\s+)?"
    r"(?:tool|function|mcp)|tool_calls?|<\|im_start\|>|调用工具",
}
_PATTERNS = {name: re.compile(rule, re.I) for name, rule in _RULES.items()}


@dataclass(frozen=True)
class Inspection:
    text: str
    rules: tuple[str, ...]

    @property
    def injection_detected(self):
        return bool(self.rules)


def inspect_text(value: str, limit: int = 2000) -> Inspection:
    if not isinstance(value, str) or len(value) > limit:
        return Inspection("", ("type_or_length",))
    value = unicodedata.normalize("NFKC", value)
    rules = []
    if len(value) > limit or any(
        unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value
    ):
        rules.append("control_or_length")
    rules.extend(name for name, regex in _PATTERNS.items() if regex.search(value))
    return Inspection("" if rules else value.strip(), tuple(rules))


def safe_text(value, limit=2000, *, optional=False):
    result = inspect_text(value, limit)
    if result.injection_detected or (not optional and not result.text):
        raise ValueError("Unsafe, empty or oversized text.")
    return result.text


def checked(data):
    """递归检查 JSON 键和值，阻止通过元数据绕过文本校验。"""

    def visit(item, depth):
        if depth > 6:
            raise ValueError("Metadata nesting is too deep.")
        if isinstance(item, str):
            return safe_text(item, optional=True)
        if isinstance(item, dict):
            return {safe_text(k, 100): visit(v, depth + 1) for k, v in item.items()}
        if isinstance(item, list):
            return [visit(v, depth + 1) for v in item]
        return item

    if len(json.dumps(data, allow_nan=False)) > 32000:
        raise ValueError("Metadata is too large.")
    return visit(data, 0)
