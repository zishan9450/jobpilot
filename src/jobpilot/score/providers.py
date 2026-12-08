"""Pluggable chat providers. All of them return a string the caller parses as JSON."""

from __future__ import annotations

from typing import Protocol

import httpx

from jobpilot.config import ProviderSettings


class LLMProvider(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


class LLMError(RuntimeError):
    pass


class OpenAICompatible:
    def __init__(self, settings: ProviderSettings) -> None:
        if not settings.base_url or not settings.api_key:
            raise LLMError("OpenAI-compatible provider needs a base URL and API key")
        self.name = f"openai:{settings.model}"
        self._settings = settings

    def complete(self, system: str, user: str) -> str:
        payload: dict[str, object] = {
            "model": self._settings.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if self._settings.json_mode:
            payload["response_format"] = {"type": "json_object"}
        response = httpx.post(
            self._settings.base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {self._settings.api_key}"},
            json=payload,
            timeout=60,
        )
        if response.status_code >= 400:
            raise LLMError(f"openai-compatible HTTP {response.status_code}")
        data = response.json()
        try:
            return str(data["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("openai-compatible response had no message content") from exc


class GeminiProvider:
    def __init__(self, settings: ProviderSettings) -> None:
        if not settings.api_key:
            raise LLMError("Gemini provider needs an API key")
        self.name = f"gemini:{settings.model}"
        self._settings = settings

    def complete(self, system: str, user: str) -> str:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self._settings.model}:generateContent"
        )
        generation: dict[str, object] = {"temperature": 0}
        if self._settings.json_mode:
            generation["responseMimeType"] = "application/json"
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": generation,
        }
        response = httpx.post(url, params={"key": self._settings.api_key}, json=payload, timeout=60)
        if response.status_code >= 400:
            raise LLMError(f"gemini HTTP {response.status_code}")
        data = response.json()
        try:
            return str(data["candidates"][0]["content"]["parts"][0]["text"])
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("gemini response had no text") from exc


class OllamaProvider:
    def __init__(self, settings: ProviderSettings) -> None:
        self.name = f"ollama:{settings.model}"
        self._settings = settings
        self._base = (settings.base_url or "http://127.0.0.1:11434").rstrip("/")

    def complete(self, system: str, user: str) -> str:
        payload: dict[str, object] = {
            "model": self._settings.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if self._settings.json_mode:
            payload["format"] = "json"
        response = httpx.post(self._base + "/api/chat", json=payload, timeout=120)
        if response.status_code >= 400:
            raise LLMError(f"ollama HTTP {response.status_code}")
        data = response.json()
        try:
            return str(data["message"]["content"])
        except (KeyError, TypeError) as exc:
            raise LLMError("ollama response had no message content") from exc


def build_provider(settings: ProviderSettings) -> LLMProvider:
    if settings.name == "openai":
        return OpenAICompatible(settings)
    if settings.name == "gemini":
        return GeminiProvider(settings)
    if settings.name == "ollama":
        return OllamaProvider(settings)
    raise LLMError(f"unknown provider {settings.name}")
