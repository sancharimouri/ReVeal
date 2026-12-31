"""One door to the AI services. An answer either matches the agreed format or the step has failed.

A failed step is always reported as failed, never as "nothing found".
"""
import base64
import json
import os
import time
from pathlib import Path

import httpx

from .audit import Audit, sha256

SERVICES = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    # the token lasts an hour. A hosted app renews it, see renew_login in api.py
    "vertex": ("https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/endpoints/openapi", "VERTEX_TOKEN"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "local": ("http://127.0.0.1:8080/v1", None),  # a model on this computer. Nothing leaves it, so no key is needed
}
# service/model. The two come from different makers, so they are less likely to share a mistake.
MAIN = "vertex/zai-org/glm-5.2-maas"
SKEPTIC = "vertex/deepseek-ai/deepseek-v4.1-flash-maas"
READERS = {"eyes": "vertex/deepseek-ai/deepseek-v4.1-flash-maas", "ears": "groq/whisper-large-v3"}  # they only draft what a person then checks
LONGEST_WAIT = 90  # seconds. A longer wait means the daily limit is used up.
TYPES = {"string": str, "boolean": bool, "integer": int, "object": dict, "array": list}


class StepFailed(Exception):
    pass


def obj(**props) -> dict:
    """Short form for a strict schema: "string", ["string"] for a list, a tuple for fixed choices."""
    def one(p):
        if isinstance(p, str):
            return {"type": p}
        if isinstance(p, tuple):
            return {"type": "string", "enum": list(p)}
        if isinstance(p, list):
            return {"type": "array", "items": one(p[0])}
        return p
    return {"type": "object", "properties": {k: one(v) for k, v in props.items()},
            "required": list(props), "additionalProperties": False}


def mismatch(value, schema: dict, where: str = "answer") -> str | None:
    if not isinstance(value, TYPES[schema["type"]]) or (schema["type"] == "integer" and isinstance(value, bool)):
        return f"{where} is not a {schema['type']}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is not one of the allowed choices"
    if schema["type"] == "object":
        for name, sub in schema["properties"].items():
            if name not in value:
                return f"{where} has no {name}"
            if problem := mismatch(value[name], sub, f"{where}.{name}"):
                return problem
    if schema["type"] == "array":
        return next((p for i, v in enumerate(value) if (p := mismatch(v, schema["items"], f"{where}[{i}]"))), None)
    return None


class Llm:
    def __init__(self, audit: Audit, env=None, transport=None, sleep=time.sleep, cache: Path | None = None):
        env = os.environ if env is None else env
        self.env = env
        self.models = {"main": env.get("MAIN_MODEL") or MAIN, "skeptic": env.get("SKEPTIC_MODEL") or SKEPTIC}
        self.audit, self.sleep, self.cache = audit, sleep, cache
        self.http = httpx.Client(timeout=45, transport=transport)  # normal answers take up to 30 seconds

    def ask(self, role: str, step: str, system: str, user: str, schema: dict, pictures: list[tuple[str, bytes]] = ()) -> dict:
        model = self.models.get(role) or self.env.get(f"{role.upper()}_MODEL") or READERS[role]
        service, name = model.split("/", 1)
        if service in ("vertex", "local"):  # the server forces the format without showing it to the AI, which then often returns an empty list
            user += "\n\nAnswer with one JSON object that matches this schema, and nothing else:\n" + json.dumps(schema)
        content = user if not pictures else [{"type": "text", "text": user}] + [part for label, jpeg in pictures for part in (
            {"type": "text", "text": label}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode()}"}})]
        body = {"model": name, "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                "temperature": 0, "reasoning_effort": "low",
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": "answer", "strict": True, "schema": schema}}}
        if service == "vertex":
            body["max_tokens"] = 16000
            if name.startswith(("zai-org/", "deepseek-ai/")):  # these ignore the low setting and think for minutes
                del body["reasoning_effort"]
                body["chat_template_kwargs"] = {"enable_thinking": False, "thinking": False}
        if service == "local":
            del body["reasoning_effort"]
            body |= {"max_tokens": 16000, "chat_template_kwargs": {"enable_thinking": False}}
        if service == "openrouter":
            body["provider"] = {"require_parameters": True}  # only hosts that keep to the answer format
        saved = self.cache and Path(self.cache) / f"{sha256(json.dumps(body, sort_keys=True))}.json"
        if saved and saved.exists():
            self.audit.log("AI answer reused", step=step, model=model)
            return json.loads(saved.read_text())
        problem = ""
        for _ in range(2):  # a broken answer is asked for once more
            started = time.monotonic()
            data = self._send(step, service, "chat/completions", json=body)
            usage = data.get("usage") or {}
            try:
                answer = json.loads(data["choices"][0]["message"]["content"])
                problem = mismatch(answer, schema)
            except (KeyError, IndexError, TypeError, ValueError):
                problem = "the answer was not valid JSON"
            self.audit.log("AI call", step=step, model=model, tokens_in=usage.get("prompt_tokens"),
                           tokens_out=usage.get("completion_tokens"),
                           tokens_repeated=(usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0), seconds=round(time.monotonic() - started, 1),
                           question=sha256(system + user), problem=problem)
            if not problem:
                if saved:
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_text(json.dumps(answer, ensure_ascii=False))
                return answer
        raise self._failed(step, problem)

    def hear(self, step: str, sound: bytes) -> list[tuple[float, str]]:
        """Speech with the second at which it starts. Whisper invents words in silence, so doubtful parts are left out."""
        service, name = READERS["ears"].split("/", 1)
        started = time.monotonic()
        data = self._send(step, service, "audio/transcriptions", files={"file": ("sound.mp3", sound)},
                          data={"model": name, "response_format": "verbose_json", "temperature": "0"})
        self.audit.log("AI call", step=step, model=READERS["ears"], seconds=round(time.monotonic() - started, 1), question=sha256(sound))
        try:
            return [(float(s["start"]), s["text"].strip()) for s in data["segments"] if s["text"].strip() and s["no_speech_prob"] < 0.6]
        except (KeyError, TypeError, ValueError):
            raise self._failed(step, "the answer was not a transcript")

    def _failed(self, step: str, why: str) -> StepFailed:
        self.audit.log("AI step failed", step=step, why=why)
        return StepFailed(f"{step}: {why}")

    def _send(self, step: str, service: str, path: str, **what) -> dict:
        url, key_name = SERVICES[service]
        if not (key := self.env.get(key_name) if key_name else "none"):
            raise self._failed(step, f"{key_name} is not set")
        if service == "vertex" and not self.env.get("VERTEX_PROJECT"):
            raise self._failed(step, "VERTEX_PROJECT is not set")
        url = url.format(project=self.env.get("VERTEX_PROJECT"))
        why, slow = "", 0
        for attempt in range(6):
            try:
                r = self.http.post(f"{url}/{path}", **what, timeout=900 if service == "local" else 45, headers={"Authorization": f"Bearer {key}"})
            except httpx.HTTPError as e:
                why = f"could not reach the AI service ({type(e).__name__})"
                self.audit.log("AI service trouble", step=step, why=why)
                if isinstance(e, httpx.TimeoutException) and (slow := slow + 1) == 2:
                    break  # each silent try costs a minute and a half
                self.sleep(2 ** attempt)
                continue
            if r.status_code == 200:
                return r.json()
            why = f"the AI service answered {r.status_code}"
            if r.status_code == 429:
                if "PerDay" in r.text or "per-day" in r.text:
                    raise self._failed(step, "the AI limit is used up for today")
                wait = float(r.headers.get("retry-after") or 20)
                if wait > LONGEST_WAIT:
                    raise self._failed(step, f"the AI limit is used up, try again in {wait / 60:.0f} minutes")
                self.audit.log("waiting for the AI limit", step=step, seconds=wait, why=r.text[:300])
                self.sleep(wait)
            elif r.status_code >= 500:
                self.audit.log("AI service trouble", step=step, why=f"{why}: {r.text[:200]}")
                self.sleep(2 ** attempt)
            elif r.status_code == 400 and "json" in r.text.lower():
                self.audit.log("AI answer refused", step=step, why=r.text[:400])
                return {}  # the service could not finish the format: counts as a broken answer
            else:
                raise self._failed(step, f"{why}: {r.text[:200]}")
        raise self._failed(step, why)
