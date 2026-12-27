"""The optional classifier must never require a running model or a network."""
import json

import httpx
import pytest

from fish import duty_match as match


MODEL = "local/qwen2.5:3b-instruct_q4"
WORDS = ["材质", "洗护"]
QUESTION = "这款能机洗吗"


def answer(value, **fields):
    return httpx.Response(200, json={"choices": [{"message": {"content": value}, **fields}]})


@pytest.fixture(autouse=True)
def transport(monkeypatch):
    client = httpx.Client
    calls, results = [], []

    def factory(**options):
        def handle(request):
            calls.append((options, request))
            item = results.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return client(transport=httpx.MockTransport(handle), **options)

    monkeypatch.setattr(match.httpx, "Client", factory)
    return calls, results


def test_only_selected_question_and_words_go_to_fixed_loopback(transport, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://invalid.example:8080")
    calls, results = transport
    results.extend([answer(" 2\n"), answer("1")])
    assert match.select_keyword(MODEL, QUESTION, WORDS) == 1
    assert match.select_keyword(MODEL, "这是棉的吗", WORDS) == 0
    opts, request = calls[0]
    assert opts["trust_env"] is opts["follow_redirects"] is False
    assert opts["timeout"].read <= 5 and opts["timeout"].connect <= 1
    assert request.method == "POST"
    assert str(request.url) == "http://127.0.0.1:11434/v1/chat/completions"
    assert "authorization" not in request.headers and "cookie" not in request.headers
    assert request.headers["accept-encoding"] == "identity"
    body = json.loads(request.content)
    assert body["model"] == MODEL and body["stream"] is False
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert json.loads(body["messages"][1]["content"]) == {"question": QUESTION, "keywords": WORDS}
    assert QUESTION not in calls[1][1].content.decode()


def test_rejects_invalid_models_and_oversized_inputs_before_io(transport):
    calls, _ = transport
    assert all(match.valid_model(m) for m in ["qwen2.5:3b", MODEL, "x" * 80])
    for bad in ["", None, "x" * 81, "qwen:cloud", "model:12B-CLOUD", "model name", "m\n",
                "http://host", "a/../b", "/abs", "model//x", "foo?b", "中文", "m;cmd", "m:"]:
        assert not match.valid_model(bad)
        assert match.select_keyword(bad, QUESTION, WORDS) is None
    for text, words in [("", WORDS), ("问" * 501, WORDS), (QUESTION, []), (QUESTION, [" "]),
                        (QUESTION, ["a", "a"]), (QUESTION, ["a" * 41]), (QUESTION, [None]),
                        (QUESTION, list(map(str, range(21))))]:
        assert match.select_keyword(MODEL, text, words) is None
    assert not calls


def test_only_one_complete_in_range_integer_is_allowed(transport):
    _, results = transport
    for wrong in ["0", "-1", "3", "02", "1.0", "２", "1\n2", "选择1", "1 发送", "[1]",
                  "", True, 1, [1], None]:
        results.append(answer(wrong))
        assert match.select_keyword(MODEL, QUESTION, WORDS) is None
    for malformed in [
        answer("1", finish_reason="length"),
        httpx.Response(200, json={"choices": [{"message": {"content": "1", "role": "user"}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "1", "tool_calls": [1]}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "1"}}] * 2}),
        httpx.Response(200, content=b'{"choices":[{"message":{"content":"0","content":"1"}}]}'),
        httpx.Response(200, content=b"bad json"),
        httpx.Response(200, json={"choices": [None]}),
        httpx.Response(200, json=[]),
    ]:
        results.append(malformed)
        assert match.select_keyword(MODEL, QUESTION, WORDS) is None


def test_skip_when_busy_or_unavailable_never_log_private_input(transport, capsys, caplog):
    calls, results = transport
    with match._SLOT:
        assert match.select_keyword(MODEL, QUESTION, WORDS) is None
    assert not calls
    for failure in [httpx.ReadTimeout(QUESTION), httpx.ConnectError(QUESTION), httpx.Response(503),
                    httpx.Response(307, headers={"Location": "https://redirect.example"}),
                    httpx.Response(200, content=b" " * 9000 + answer("2").content),
                    httpx.Response(200, content=iter([b" " * 8000, b" " * 999, answer("2").content]))]:
        results.append(failure)
        assert match.select_keyword(MODEL, QUESTION, WORDS) is None
    assert len(calls) == 6
    results.append(answer("2"))
    assert match.select_keyword(MODEL, QUESTION, WORDS) == 1
    captured = capsys.readouterr()
    for private in [QUESTION, *WORDS, match._PROMPT]:
        assert private not in caplog.text + captured.out + captured.err
