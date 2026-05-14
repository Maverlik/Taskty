import json

from taskty.ai import extract_json, fallback_parse_tasks


def test_fallback_parse_tasks_splits_lines_and_semicolons():
    drafts = fallback_parse_tasks("- купить хлеб\n2. написать отчет; позвонить")

    assert [draft.text for draft in drafts] == ["купить хлеб", "написать отчет", "позвонить"]


def test_extract_json_handles_markdown_fence():
    payload = {"tasks": [{"text": "задача"}]}

    assert extract_json("```json\n" + json.dumps(payload, ensure_ascii=False) + "\n```") == payload
