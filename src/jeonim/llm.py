"""LLM 호출부. 환경 변수(또는 .streamlit/secrets.toml)로 고를 수 있어요.

  LLM_PROVIDER = anthropic (기본) | openai | ollama
  LLM_MODEL    = 모델 이름 (선택)
  ANTHROPIC_API_KEY / OPENAI_API_KEY
"""
from __future__ import annotations

import json
import os
import urllib.request

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini", "ollama": "qwen2.5:7b"}


def available() -> bool:
    """API 키가 있거나 Ollama를 쓰도록 설정됐는지."""
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    if provider == "ollama":
        return True
    key = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(provider)
    return bool(key and os.environ.get(key))


def get_llm():
    provider = os.environ.get("LLM_PROVIDER", "anthropic").lower()
    model = os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(provider)

    if provider == "anthropic":
        import anthropic

        client = anthropic.Anthropic()

        def call(prompt: str) -> str:
            # 최신 Anthropic SDK는 temperature 인자를 받지 않아요.
            msg = client.messages.create(model=model, max_tokens=8000,
                                      messages=[{"role": "user", "content": prompt}])
            # 답이 max_tokens에서 잘리면 JSON이 중간에 끊겨요. 원인을 분명히 남겨요.
            if msg.stop_reason == "max_tokens":
                raise ValueError("Claude response was cut off at max_tokens")
            # thinking 블록이 먼저 올 수 있으므로 답변 텍스트만 모아요.


            text = "".join(block.text for block in msg.content if block.type == "text")
            if not text.strip():
                raise ValueError(
                    f"Claude response contained no text answer (stop_reason={msg.stop_reason})"
                )
            return text

    elif provider == "openai":
        from openai import OpenAI

        client = OpenAI()

        def call(prompt: str) -> str:
            res = client.chat.completions.create(model=model, temperature=0,
                                                 messages=[{"role": "user", "content": prompt}])
            return res.choices[0].message.content

    elif provider == "ollama":
        url = os.environ.get("OLLAMA_URL", "http://localhost:11434") + "/api/generate"

        def call(prompt: str) -> str:
            body = json.dumps({"model": model, "prompt": prompt, "stream": False,
                               "options": {"temperature": 0}}).encode()
            req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.loads(r.read())["response"]
    else:
        raise ValueError(f"알 수 없는 LLM_PROVIDER: {provider}")

    call.label = f"{provider}:{model}"  # type: ignore[attr-defined]
    return call
