import json

import httpx
import pytest

from backend.audit import Audit, verify
from backend.llm import Llm, StepFailed, obj

SCHEMA = obj(answer="string", tags=["string"])
GOOD = {"answer": "yes", "tags": ["a"]}


def reply(content, status=200, **headers):
    body = {"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    return httpx.Response(status, json=body, headers=headers)


@pytest.fixture
def make(tmp_path):
    def _make(*replies, **kw):
        queue, sent, waits, went, paths = list(replies), [], [], [], []

        def handler(request):
            sent.append(json.loads(request.content) if "json" in request.headers["content-type"] else request.content)
            went.append((request.url.host, request.headers["authorization"]))
            paths.append(request.url.path)
            r = queue.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        llm = Llm(Audit(tmp_path / "log.jsonl"), env={"GROQ_API_KEY": "test-key", "GEMINI_API_KEY": "other", "MAIN_MODEL": "groq/openai/gpt-oss-120b",
                                                      "SKEPTIC_MODEL": "gemini/gemini-3.5-flash-lite", **kw.pop("env", {})},
                  transport=httpx.MockTransport(handler), sleep=waits.append, **kw)
        llm.sent, llm.waits, llm.went, llm.paths = sent, waits, went, paths
        return llm
    return _make


def events(llm):
    return [json.loads(x) for x in llm.audit.path.read_text().splitlines()]


def test_returns_the_structured_answer_and_logs_the_call(make):
    llm = make(reply(GOOD))
    assert llm.ask("main", "claims", "system", "user", SCHEMA) == GOOD
    e = events(llm)[-1]
    assert (e["event"], e["step"], e["model"], e["tokens_in"], e["tokens_out"]) == ("AI call", "claims", llm.models["main"], 10, 5)
    assert "test-key" not in llm.audit.path.read_text() and verify(llm.audit.path)["ok"]


def test_investigator_and_skeptic_are_different_models(make):
    llm = make(reply(GOOD), reply(GOOD))
    llm.ask("main", "a", "s", "u", SCHEMA)
    llm.ask("skeptic", "b", "s", "u", SCHEMA)
    assert llm.sent[0]["model"] != llm.sent[1]["model"]
    assert llm.sent[0]["response_format"]["json_schema"]["strict"] is True


@pytest.mark.parametrize("broken", ["", "not json", {"answer": "yes"}, {"answer": 3, "tags": []}, {"answer": "x", "tags": [1]}])
def test_broken_answer_is_retried_once(make, broken):
    llm = make(reply(broken), reply(GOOD))
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD and len(llm.sent) == 2


def test_broken_twice_is_a_failed_step_never_an_empty_answer(make):
    llm = make(reply("nope"), reply("nope"), reply(GOOD))
    with pytest.raises(StepFailed, match="claims"):
        llm.ask("main", "claims", "s", "u", SCHEMA)
    assert len(llm.sent) == 2 and events(llm)[-1]["event"] == "AI step failed"


def test_short_rate_limit_waits_as_long_as_the_service_says(make):
    llm = make(httpx.Response(429, headers={"retry-after": "7"}), reply(GOOD))
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD and llm.waits == [7.0]


def test_used_up_daily_limit_fails_at_once_and_says_so(make):
    llm = make(httpx.Response(429, headers={"retry-after": "5000"}))
    with pytest.raises(StepFailed, match="limit"):
        llm.ask("main", "claims", "s", "u", SCHEMA)
    assert llm.waits == []


def test_server_trouble_is_retried_then_reported(make):
    llm = make(httpx.Response(503), httpx.ConnectError("down"), reply(GOOD))
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD
    llm = make(*[httpx.Response(503)] * 9)
    with pytest.raises(StepFailed, match="503"):
        llm.ask("main", "claims", "s", "u", SCHEMA)


def test_wrong_key_is_reported_without_retrying(make):
    llm = make(httpx.Response(401, json={"error": {"message": "Invalid API Key"}}))
    with pytest.raises(StepFailed, match="401"):
        llm.ask("main", "claims", "s", "u", SCHEMA)


def test_missing_key_is_reported(make):
    with pytest.raises(StepFailed, match="GROQ_API_KEY is not set"):
        make(env={"GROQ_API_KEY": ""}).ask("main", "claims", "s", "u", SCHEMA)


def test_each_model_goes_to_its_own_service_with_its_own_key(make):
    llm = make(reply(GOOD), reply(GOOD), env={"GEMINI_API_KEY": "second-key", "MAIN_MODEL": "groq/openai/gpt-oss-120b",
                                              "SKEPTIC_MODEL": "gemini/gemini-3.6-flash"})
    llm.ask("main", "claims", "s", "u", SCHEMA)
    llm.ask("skeptic", "skeptic", "s", "u", SCHEMA)
    assert [(s["model"], h, k) for s, (h, k) in zip(llm.sent, llm.went)] == [
        ("openai/gpt-oss-120b", "api.groq.com", "Bearer test-key"),
        ("gemini-3.6-flash", "generativelanguage.googleapis.com", "Bearer second-key")]


def test_cache_is_off_unless_asked_for(make, tmp_path):
    llm = make(reply(GOOD), reply(GOOD))
    [llm.ask("main", "a", "s", "u", SCHEMA) for _ in range(2)]
    assert len(llm.sent) == 2
    llm = make(reply(GOOD), reply(GOOD), cache=tmp_path / "cache")
    [llm.ask("main", "a", "s", "u", SCHEMA) for _ in range(2)]
    assert len(llm.sent) == 1
    llm.ask("main", "a", "s", "changed", SCHEMA)
    assert len(llm.sent) == 2


def test_a_silent_service_is_logged_and_given_up_after_two_tries(make):
    llm = make(httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow"), reply(GOOD))
    with pytest.raises(StepFailed, match="ReadTimeout"):
        llm.ask("main", "claims", "s", "u", SCHEMA)
    assert [e["why"] for e in events(llm) if e["event"] == "AI service trouble"] == ["could not reach the AI service (ReadTimeout)"] * 2


def test_server_errors_are_logged(make):
    llm = make(httpx.Response(503), reply(GOOD))
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD
    assert "503" in [e for e in events(llm) if e["event"] == "AI service trouble"][0]["why"]


def test_a_used_up_daily_limit_stops_at_once_and_says_so(make):
    llm = make(httpx.Response(429, json=[{"error": {"code": 429, "details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}]))
    with pytest.raises(StepFailed, match="used up for today"):
        llm.ask("main", "claims", "s", "u", SCHEMA)
    assert llm.waits == []


def test_openrouter_only_uses_hosts_that_keep_to_the_answer_format(make):
    llm = make(reply(GOOD), env={"OPENROUTER_API_KEY": "third", "MAIN_MODEL": "openrouter/z-ai/glm-5.3:free"})
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD
    assert llm.sent[0]["model"] == "z-ai/glm-5.3:free" and llm.sent[0]["provider"] == {"require_parameters": True}
    assert llm.went == [("openrouter.ai", "Bearer third")]


def test_openrouter_daily_limit_stops_at_once(make):
    llm = make(httpx.Response(429, json={"error": {"message": "Rate limit exceeded: free-models-per-day"}}))
    with pytest.raises(StepFailed, match="used up for today"):
        llm.ask("main", "claims", "s", "u", SCHEMA)


def test_google_cloud_uses_the_project_and_token_from_the_settings(make):
    llm = make(reply(GOOD), env={"VERTEX_TOKEN": "t", "VERTEX_PROJECT": "my-project", "MAIN_MODEL": "vertex/openai/gpt-oss-120b-maas"})
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD
    assert llm.sent[0]["model"] == "openai/gpt-oss-120b-maas" and llm.sent[0]["max_tokens"] >= 8000
    assert llm.went == [("aiplatform.googleapis.com", "Bearer t")] and "/projects/my-project/" in llm.paths[0]


def test_google_cloud_is_also_told_the_format_in_words(make):
    """Its server forces the format without showing it to the AI, which then often returns an empty list."""
    llm = make(reply(GOOD), reply(GOOD), env={"VERTEX_TOKEN": "t", "VERTEX_PROJECT": "p", "MAIN_MODEL": "vertex/openai/gpt-oss-120b-maas"})
    llm.ask("main", "claims", "s", "u", SCHEMA)
    llm.ask("skeptic", "skeptic", "s", "u", SCHEMA)
    main, skeptic = llm.sent
    assert json.dumps(SCHEMA) in main["messages"][1]["content"] and main["response_format"]["json_schema"]["schema"] == SCHEMA
    assert skeptic["messages"][1]["content"] == "u"


def test_google_cloud_without_a_project_is_a_failed_step(make):
    with pytest.raises(StepFailed, match="VERTEX_PROJECT"):
        make(env={"VERTEX_TOKEN": "t", "MAIN_MODEL": "vertex/openai/gpt-oss-120b-maas"}).ask("main", "claims", "s", "u", SCHEMA)


def test_models_that_ignore_the_low_setting_have_long_thinking_switched_off(make):
    """GLM and DeepSeek think for minutes on one step otherwise, and did no better for it."""
    env = {"VERTEX_TOKEN": "t", "VERTEX_PROJECT": "p", "MAIN_MODEL": "vertex/zai-org/glm-5.2-maas", "SKEPTIC_MODEL": "vertex/openai/gpt-oss-120b-maas"}
    llm = make(reply(GOOD), reply(GOOD), env=env)
    llm.ask("main", "claims", "s", "u", SCHEMA)
    llm.ask("skeptic", "skeptic", "s", "u", SCHEMA)
    glm, oss = llm.sent
    assert glm["chat_template_kwargs"] == {"enable_thinking": False, "thinking": False} and "reasoning_effort" not in glm
    assert oss["reasoning_effort"] == "low" and "chat_template_kwargs" not in oss


def test_the_two_ais_come_from_different_makers_unless_told_otherwise(make):
    models = make(env={"MAIN_MODEL": "", "SKEPTIC_MODEL": ""}).models
    assert models == {"main": "vertex/zai-org/glm-5.2-maas", "skeptic": "vertex/deepseek-ai/deepseek-v4.1-flash-maas"}


# --- pictures and sound ----------------------------------------------------

def test_pictures_go_along_with_their_labels(make):
    llm = make(reply(GOOD), env={"VERTEX_TOKEN": "t", "VERTEX_PROJECT": "p"})
    assert llm.ask("eyes", "video", "s", "Look.", SCHEMA, pictures=[("Second 3:", b"abc")]) == GOOD
    content = llm.sent[0]["messages"][1]["content"]
    assert content[0]["text"].startswith("Look.") and content[1] == {"type": "text", "text": "Second 3:"}
    assert content[2]["image_url"]["url"] == "data:image/jpeg;base64,YWJj" and "deepseek" in llm.sent[0]["model"]


def heard(*segments):
    return httpx.Response(200, json={"segments": [{"start": a, "text": t, "no_speech_prob": p} for a, t, p in segments]})


def test_speech_comes_back_with_its_seconds_and_silence_is_left_out(make):
    llm = make(heard((3.2, " Where were you? ", 0.02), (9.0, "Thank you.", 0.93), (11, " ", 0.1)))
    assert llm.hear("audio", b"sound") == [(3.2, "Where were you?")]
    assert llm.paths == ["/openai/v1/audio/transcriptions"] and b"whisper-large-v3" in llm.sent[0] and b"sound" in llm.sent[0]
    assert "AI call" in str(events(llm))


def test_an_answer_without_speech_segments_is_a_failed_step(make):
    with pytest.raises(StepFailed):
        make(httpx.Response(200, json={"text": "hello"})).hear("audio", b"sound")


def test_a_local_model_needs_no_key_and_nothing_leaves_the_computer(make):
    llm = make(reply(GOOD), env={"MAIN_MODEL": "local/muse", "GROQ_API_KEY": ""})
    assert llm.ask("main", "claims", "s", "u", SCHEMA) == GOOD
    assert llm.went[0][0] == "127.0.0.1" and llm.sent[0]["model"] == "muse"
    assert "matches this schema" in llm.sent[0]["messages"][1]["content"] and llm.sent[0]["max_tokens"] == 16000
    assert llm.sent[0]["chat_template_kwargs"]["enable_thinking"] is False


def test_the_eyes_can_be_a_local_model_too(make):
    llm = make(reply(GOOD), env={"EYES_MODEL": "local/muse"})
    llm.ask("eyes", "x", "s", "u", SCHEMA, pictures=[("Second 0:", b"jpeg")])
    assert llm.went[0][0] == "127.0.0.1"
