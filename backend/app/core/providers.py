from __future__ import annotations

import math
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.config import settings
from app.core.guardrails import TransientProviderError
from app.core.normalization import estimate_tokens, normalize_text


@dataclass
class CompletionResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    provider_name: str
    model_name: str
    is_mock: bool


class ModelProvider(ABC):
    provider_name: str
    model_name: str
    embedding_model_name: str
    is_mock: bool

    @abstractmethod
    def embed(self, texts: list[str]) -> np.ndarray:
        """Return L2-normalized embedding matrix of shape (len(texts), dim)."""

    @abstractmethod
    def complete(self, messages: list[dict[str, str]], temperature: float = 0.0) -> CompletionResult:
        """Execute chat completion."""


# Domain lexicon for deterministic local semantic vectors (clearly marked as mock similarity)
_LEXICON: dict[str, list[str]] = {
    "billing": [
        "charge", "charged", "visa", "card", "invoice", "vat", "promo", "coupon",
        "discount", "price", "billing", "plan", "refund", "payment", "credit",
        "fee", "statement", "tax", "receipt", "downgrade", "bank", "wire",
        "mastercard", "trial", "billed", "purchase", "euros", "dollars", "seat",
    ],
    "technical": [
        "api", "http", "502", "500", "429", "csv", "crash", "crashes", "update",
        "windows", "webhook", "hmac", "dashboard", "firefox", "safari", "database",
        "tls", "timeout", "excel", "utf", "graphql", "mobile", "freezes", "ci",
        "pdf", "websocket", "proxy", "json", "null", "search", "worker", "memory",
        "sdk", "ssl", "css", "cron", "audio", "browser", "error", "bug",
    ],
    "account": [
        "authenticator", "two", "factor", "login", "workspace", "ownership", "admin",
        "password", "reset", "locked", "saml", "sso", "okta", "delete", "profile",
        "gdpr", "email", "credentials", "sign", "sms", "verification", "role",
        "permissions", "suspended", "azure", "deactivate", "merge", "recovery",
        "revoked", "avatar", "security", "hardware", "registering", "close", "erasure",
    ],
    "shipping": [
        "tracking", "parcel", "hub", "courier", "package", "delivered", "door",
        "delivery", "address", "warehouse", "hardware", "box", "crushed", "glass",
        "shattered", "freight", "customs", "return", "label", "shipped", "dhl",
        "driver", "apartment", "ground", "overnight", "packing", "carton", "pickup",
        "crate", "transit", "ship", "po", "fedex", "fragile", "cracked", "shipment",
    ],
}
_CLASSES = ("billing", "technical", "account", "shipping")


class DeterministicMockProvider(ModelProvider):
    """
    Deterministic, credential-free mock provider.
    Uses local lexical-hash vectors (clearly marked as mock similarity, NOT real embeddings)
    and models realistic few-shot behavior:
    - 0 shots has modest baseline accuracy
    - More relevant dynamic shots improve accuracy up to a plateau around 3-5 shots
    - Static shots underperform dynamic shots
    - Recency bias models real LLM exemplar order effects (last exemplar carries extra weight)
    """

    def __init__(
        self,
        model_name: str = "mock-fewshot-v1",
        fail_first_n: int = 0,
        sleep_seconds: float = 0.0,
        force_invalid_output: bool = False,
    ):
        self.provider_name = "deterministic_mock"
        self.model_name = model_name
        self.embedding_model_name = "mock-lexical-hash-64d"
        self.is_mock = True
        self._fail_remaining = fail_first_n
        self._sleep_seconds = sleep_seconds
        self._force_invalid_output = force_invalid_output

    def embed(self, texts: list[str]) -> np.ndarray:
        dim = 64
        vecs = np.zeros((len(texts), dim), dtype=np.float64)
        for i, t in enumerate(texts):
            tokens = normalize_text(t).split()
            # 4 semantic anchor dimensions + 60 hashed token dimensions
            for c_idx, cls in enumerate(_CLASSES):
                hits = sum(1 for tok in tokens if tok in _LEXICON[cls])
                vecs[i, c_idx] = hits * 2.5
            for tok in tokens:
                bucket = 4 + (sum(ord(ch) for ch in tok) % (dim - 4))
                vecs[i, bucket] += 1.0
            norm = np.linalg.norm(vecs[i])
            if norm > 0:
                vecs[i] /= norm
        return vecs

    def complete(self, messages: list[dict[str, str]], temperature: float = 0.0) -> CompletionResult:
        if self._sleep_seconds > 0:
            time.sleep(self._sleep_seconds)
        if self._fail_remaining > 0:
            self._fail_remaining -= 1
            raise TransientProviderError("Simulated transient 429 rate-limit error")

        prompt_text = "\n".join(m["content"] for m in messages)
        prompt_tokens = estimate_tokens(prompt_text)

        if self._force_invalid_output:
            return CompletionResult(
                content="UNRECOGNIZED_CATEGORY_XYZ",
                prompt_tokens=prompt_tokens,
                completion_tokens=4,
                provider_name=self.provider_name,
                model_name=self.model_name,
                is_mock=True,
            )

        query = messages[-1]["content"]
        # Extract (exemplar_input, exemplar_label) pairs from messages
        shots: list[tuple[str, str]] = []
        inner = messages[1:-1]
        for idx in range(0, len(inner) - 1, 2):
            if inner[idx]["role"] == "user" and inner[idx + 1]["role"] == "assistant":
                shots.append((inner[idx]["content"], inner[idx + 1]["content"].strip().lower()))

        q_vec = self.embed([query])[0]
        q_tokens = set(normalize_text(query).split())

        # Base zero-shot score (intentionally noisy so 0-shot < few-shot)
        scores: dict[str, float] = {}
        for cls in _CLASSES:
            lex_hits = len(q_tokens.intersection(_LEXICON[cls]))
            # Deterministic tie-breaking hash perturbation for 0-shot realism
            noise = ((sum(ord(c) for c in query) + len(cls) * 17) % 7) * 0.28
            scores[cls] = lex_hits * 0.65 + noise

        # Few-shot influence: similarity-weighted + recency bias (models real LLM order effects)
        if shots:
            shot_vecs = self.embed([s[0] for s in shots])
            n_shots = len(shots)
            for idx, (s_text, s_label) in enumerate(shots):
                if s_label not in scores:
                    continue
                sim = float(np.dot(q_vec, shot_vecs[idx]))
                # Recency weight: later exemplars exert stronger influence (order effects)
                recency = 0.75 + 0.65 * ((idx + 1) / n_shots)
                # Diminishing returns after 5 shots (models realistic shot curve plateau)
                shot_scale = 1.0 if idx < 5 else 0.25
                scores[s_label] += (0.45 + 1.85 * max(0.0, sim)) * recency * shot_scale

        predicted = max(_CLASSES, key=lambda c: scores[c])
        return CompletionResult(
            content=predicted,
            prompt_tokens=prompt_tokens,
            completion_tokens=1,
            provider_name=self.provider_name,
            model_name=self.model_name,
            is_mock=True,
        )


class OpenAIProvider(ModelProvider):
    """Real OpenAI provider adapter reading credentials strictly from environment variables."""

    def __init__(self, model_name: str | None = None, embedding_model_name: str | None = None):
        api_key = settings.get_openai_api_key()
        if not api_key:
            raise RuntimeError(
                f"Real provider requested, but environment variable {settings.openai_api_key_env_name} is not set."
            )
        from openai import OpenAI  # Lazy import so mock mode needs no live SDK call

        self._client = OpenAI(api_key=api_key)
        self.provider_name = "openai"
        self.model_name = model_name or settings.openai_model
        self.embedding_model_name = embedding_model_name or settings.openai_embedding_model
        self.is_mock = False

    def embed(self, texts: list[str]) -> np.ndarray:
        resp = self._client.embeddings.create(model=self.embedding_model_name, input=texts)
        mat = np.array([d.embedding for d in resp.data], dtype=np.float64)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return mat / norms

    def complete(self, messages: list[dict[str, str]], temperature: float = 0.0) -> CompletionResult:
        try:
            resp = self._client.chat.completions.create(
                model=self.model_name,
                temperature=temperature,
                messages=messages,
            )
        except Exception as exc:
            msg = str(exc).lower()
            if any(code in msg for code in ("429", "rate limit", "502", "503", "504", "connection")):
                raise TransientProviderError(f"Upstream transient error: {exc.__class__.__name__}")
            raise
        usage = getattr(resp, "usage", None)
        return CompletionResult(
            content=(resp.choices[0].message.content or "").strip(),
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            provider_name=self.provider_name,
            model_name=self.model_name,
            is_mock=False,
        )


def build_provider(mode: str = "mock", model_name: str | None = None) -> ModelProvider:
    if mode == "openai":
        return OpenAIProvider(model_name=model_name)
    return DeterministicMockProvider(model_name=model_name or "mock-fewshot-v1")
