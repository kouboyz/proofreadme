import json
from unittest.mock import Mock

import pytest

from proofreadme import ollama

TAG = "local-1:3b"
MODEL = {
    "name": TAG,
    "model": TAG,
    "digest": "a" * 64,
    "details": {"format": "safetensors"},
}
CHAT = {
    "model": TAG,
    "done": True,
    "done_reason": "stop",
    "message": {"role": "assistant", "content": '{"features":[1]}'},
}
ARGS = {"system": "選定", "prompt": "[]", "schema": {"type": "object"}, "seed": 11}


@pytest.fixture
def api(monkeypatch):
    replies = {
        "/api/tags": {"models": [MODEL]},
        "/api/version": {"version": "0.40.22"},
        "/api/chat": CHAT,
    }
    connection = Mock()
    monkeypatch.setattr(ollama, "HTTPConnection", connection)
    client = connection.return_value
    response = client.getresponse.return_value
    response.status = 200

    def read(limit):
        data = replies[client.request.call_args.args[1]]
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        return data[:limit]

    response.read.side_effect = read
    return connection, replies


def test_local_chat_is_structured_and_tag_pinned(api):
    connection, replies = api
    model = ollama.Ollama(TAG)
    description = model.describe()
    assert description["digest"] == MODEL["digest"]
    assert description["version"] == "0.40.22"
    assert model.complete(**ARGS) == '{"features":[1]}'
    connection.assert_called_with("127.0.0.1", 11434, timeout=60)
    client = connection.return_value
    request = client.request.call_args
    assert request.args[:2] == ("POST", "/api/chat")
    assert json.loads(request.kwargs["body"]) == {
        "model": TAG,
        "format": ARGS["schema"],
        "messages": [
            {"role": "system", "content": "選定"},
            {"role": "user", "content": "[]"},
        ],
        "options": {"num_ctx": 4096, "num_predict": 128, "seed": 11, "temperature": 0},
        "think": False,
        "stream": False,
    }
    assert client.close.call_count == connection.call_count
    replies["/api/tags"] = {"models": [dict(MODEL, digest="b" * 64)]}
    with pytest.raises(ValueError):
        model.describe()


@pytest.mark.parametrize("tag", ["name:cloud", "a:x-cloud", "http://evil/x:1", "a:1\n"])
def test_no_cloud_or_remote_names(api, tag):
    with pytest.raises(ValueError):
        ollama.Ollama(tag).describe()
    api[0].assert_not_called()


@pytest.mark.parametrize(
    "models",
    [
        [],
        [MODEL, MODEL],
        [dict(MODEL, remote_host="https://host")],
        [dict(MODEL, remote_model="alias")],
        [dict(MODEL, digest="invalid")],
        [dict(MODEL, model="different:1")],
    ],
)
def test_unavailable_or_remote_models_never_receive_candidates(api, models):
    connection, replies = api
    replies["/api/tags"] = {"models": models}
    with pytest.raises(ValueError):
        ollama.Ollama(TAG).complete(**ARGS)
    assert all(
        c.args[0] == "GET" for c in connection.return_value.request.call_args_list
    )


@pytest.mark.parametrize(
    "reply",
    [
        b'{"done":false,' + json.dumps(CHAT).encode()[1:],
        json.dumps(CHAT).encode() + b" " * (2**21),
        dict(CHAT, done_reason="length"),
        dict(CHAT, done=1),
        dict(CHAT, model="other:1"),
        dict(CHAT, message={"role": "user", "content": "hiddenValue"}),
        dict(CHAT, error="hiddenValue"),
    ],
)
def test_chat_envelope_must_be_complete(api, reply):
    api[1]["/api/chat"] = reply
    with pytest.raises(ValueError) as error:
        ollama.Ollama(TAG).complete(**ARGS)
    assert "hiddenValue" not in str(error.value)


def test_no_redirect_or_transport_detail(api):
    client = api[0].return_value
    client.getresponse.return_value.status = 307
    model = ollama.Ollama(TAG)
    with pytest.raises(ValueError):
        model.describe()
    assert client.request.call_count == 1
    client.request.side_effect = TimeoutError("hiddenValue")
    with pytest.raises(OSError) as error:
        model.describe()
    assert "hiddenValue" not in str(error.value)


@pytest.mark.parametrize("tokens", [(42, 8), (None, None), (True, -1)])
def test_per_attempt_token_counts_reset(api, tokens):
    model = ollama.Ollama(TAG)
    api[1]["/api/chat"] = dict(CHAT, prompt_eval_count=tokens[0], eval_count=tokens[1])
    model.complete(**ARGS)
    assert model.last_usage == (tokens if tokens[0] == 42 else (None, None))
    api[1]["/api/tags"] = {"models": []}
    with pytest.raises(ValueError):
        model.complete(**ARGS)
    assert model.last_usage == (None, None)
