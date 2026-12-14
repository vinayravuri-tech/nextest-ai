import json

from models.hf_client import _extract_json


def test_extract_json_plain_object():
    assert json.loads(_extract_json('{"a": 1}')) == {"a": 1}


def test_extract_json_strips_markdown_fence():
    text = 'Here you go:\n```json\n{"scenarios": [1, 2]}\n```'
    assert json.loads(_extract_json(text)) == {"scenarios": [1, 2]}


def test_extract_json_finds_array_inside_prose():
    text = 'Sure! [{"id": 1}, {"id": 2}] Let me know if you need more.'
    assert json.loads(_extract_json(text)) == [{"id": 1}, {"id": 2}]


def test_extract_json_returns_cleaned_text_when_no_json():
    assert _extract_json("  just words  ") == "just words"
