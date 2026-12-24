#!/usr/bin/env python3
"""
Multi-provider LLM + embedding client for KB creation.

Supports:
- Ollama native API (via the `ollama` package) — local or reverse-proxied with a Bearer token
- Any OpenAI-compatible API — OpenAI, vLLM, LiteLLM, OpenRouter, Groq, Ollama /v1

This is the "works with all LLM models" piece from the agy_agent GitHub repo,
applied to the KB creation (ticket -> structured KB entry) step.

Environment variables (all optional with sensible defaults):
  LLM_PROVIDER          ollama | openai   (default: ollama)
  LLM_BASE_URL / OLLAMA_HOST              base URL (default: http://localhost:11434)
  LLM_API_KEY / OLLAMA_API_KEY            bearer token for reverse-proxied Ollama
  LLM_CHAT_MODEL / OLLAMA_MODEL           chat model (default: llama3.1:latest)
  EMBED_MODEL / EMBEDDING_MODEL           embedding model (default: nomic-embed-text:latest)
  EMBED_PROVIDER                          embedding provider (defaults to LLM_PROVIDER)
  EMBED_BASE_URL                          embedding base URL (defaults to LLM base URL)
  EMBED_API_KEY                           embedding API key (defaults to LLM API key)
  LLM_TIMEOUT_SECONDS                     request timeout (default: 120)
"""
from __future__ import annotations

import json
import os
from typing import Any

import httpx
import ollama

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


class KBLLMError(RuntimeError):
    """Raised when an LLM/embedding request fails or returns invalid data."""


class KBLLMClient:
    """Unified chat(JSON) + embedding client across Ollama and OpenAI-compatible providers."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        chat_model: str | None = None,
        embed_model: str | None = None,
        embed_provider: str | None = None,
        embed_base_url: str | None = None,
        embed_api_key: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.provider = (provider or _env("LLM_PROVIDER", "ollama")).strip().lower()
        if self.provider not in {"ollama", "openai"}:
            raise KBLLMError(f"Unsupported LLM provider '{self.provider}'. Use 'ollama' or 'openai'.")

        self.base_url = (base_url or _env("LLM_BASE_URL") or _env("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        self.api_key = (api_key if api_key is not None else _env("LLM_API_KEY") or _env("OLLAMA_API_KEY", "")).strip()
        self.chat_model = (chat_model or _env("LLM_CHAT_MODEL") or _env("OLLAMA_MODEL", "llama3.1:latest")).strip()
        self.embed_model = (embed_model or _env("EMBED_MODEL") or _env("EMBEDDING_MODEL", "nomic-embed-text:latest")).strip()
        self.embed_provider = (embed_provider or _env("EMBED_PROVIDER") or self.provider).strip().lower()
        if self.embed_provider not in {"ollama", "openai"}:
            raise KBLLMError(f"Unsupported embed provider '{self.embed_provider}'. Use 'ollama' or 'openai'.")
        self.embed_base_url = (embed_base_url or _env("EMBED_BASE_URL") or self.base_url).rstrip("/")
        self.embed_api_key = (
            (embed_api_key if embed_api_key is not None else _env("EMBED_API_KEY") or self.api_key)
        ).strip()
        self.timeout = float(timeout or _env("LLM_TIMEOUT_SECONDS", "120"))

        self._ollama_client = ollama.Client(host=self.base_url, timeout=httpx.Timeout(self.timeout))

    # ------------------------------------------------------------------ chat
    def chat_json(self, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> dict[str, Any]:
        """Return a parsed JSON object from the model."""
        if self.provider == "openai":
            return self._openai_chat_json(system_prompt, user_prompt, temperature)
        return self._ollama_chat_json(system_prompt, user_prompt, temperature)

    def _ollama_chat_json(self, system_prompt: str, user_prompt: str, temperature: float) -> dict[str, Any]:
        try:
            response = self._ollama_client.chat(
                model=self.chat_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                options={"temperature": temperature},
            )
        except Exception as exc:  # ollama.Client raises its own error types
            raise KBLLMError(f"Ollama chat request failed: {exc}") from exc

        content = (response.get("message") or {}).get("content", "") or ""
        return self._parse_json(content)

    def _openai_chat_json(self, system_prompt: str, user_prompt: str, temperature: float) -> dict[str, Any]:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"} if self.api_key else {"Content-Type": "application/json"}
        payload: dict[str, Any] = {
            "model": self.chat_model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        try:
            resp = httpx.post(f"{self.base_url}/chat/completions", headers=headers, json=payload, timeout=self.timeout)
        except httpx.RequestError as exc:
            raise KBLLMError(f"OpenAI-compatible chat request failed: {exc}") from exc
        if resp.status_code >= 400:
            raise KBLLMError(f"OpenAI-compatible chat HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise KBLLMError(f"Empty choices from /chat/completions: {str(data)[:300]}")
        content = ((choices[0].get("message") or {}).get("content")) or ""
        return self._parse_json(content)

    @staticmethod
    def _parse_json(content: str) -> dict[str, Any]:
        text = content.strip()
        if text.startswith("```"):
            text = text.split("```", 2)
            text = text[1] if len(text) > 1 else ""
            if text.startswith("json"):
                text = text[4:]
        text = text.strip()
        if not text:
            raise KBLLMError("Model returned empty content")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise KBLLMError(f"Invalid JSON from model: {content[:300]}") from exc

    # ----------------------------------------------------------------- embed
    def embed(self, text: str) -> list[float]:
        """Return a single embedding vector."""
        if self.embed_provider == "openai":
            return self._openai_embed([text])[0]
        return self._ollama_embed([text])[0]

    def _ollama_embed(self, texts: list[str]) -> list[list[float]]:
        try:
            response = self._ollama_client.embeddings(model=self.embed_model, prompt=texts[0]) if len(texts) == 1 else None
            if response is not None:
                return [response["embedding"]]
            # Fall back to per-text calls for batching safety
            return [self._ollama_client.embeddings(model=self.embed_model, prompt=t)["embedding"] for t in texts]
        except Exception as exc:
            raise KBLLMError(f"Ollama embedding request failed: {exc}") from exc

    def _openai_embed(self, texts: list[str]) -> list[list[float]]:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.embed_api_key}"} if self.embed_api_key else {"Content-Type": "application/json"}
        payload: dict[str, Any] = {"model": self.embed_model, "input": texts}
        try:
            resp = httpx.post(f"{self.embed_base_url}/embeddings", headers=headers, json=payload, timeout=self.timeout)
        except httpx.RequestError as exc:
            raise KBLLMError(f"OpenAI-compatible embedding request failed: {exc}") from exc
        if resp.status_code >= 400:
            raise KBLLMError(f"OpenAI-compatible embedding HTTP {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        items = data.get("data")
        if not isinstance(items, list):
            raise KBLLMError(f"Unexpected /embeddings payload: {str(data)[:300]}")
        items_sorted = sorted(items, key=lambda x: x.get("index", 0))
        return [item["embedding"] for item in items_sorted]
