"""Text embedders for soft term matching.

Mirrors the LLM layer of the requirement service: a small protocol with
swappable implementations. The lexical embedder is the default. It is
deterministic and offline, so CI needs no network.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request
from pathlib import Path
from typing import Protocol

Vector = dict[str, float]

STOPWORDS = {
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'by', 'can', 'for', 'from', 'has', 'have', 'in', 'is', 'it',
    'its', 'may', 'need', 'of', 'on', 'or', 'should', 'that', 'the', 'this', 'to', 'used', 'which', 'with',
}


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[Vector]:
        ...


def tokenize(text: str) -> list[str]:
    """Split on case changes and separators, lower-case, drop stopwords, light stemming."""
    spaced = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', text)
    spaced = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', spaced)
    tokens = []
    for token in re.findall(r'[a-z0-9]+', spaced.lower()):
        if token in STOPWORDS or len(token) < 2:
            continue
        for suffix in ('ies', 'es', 's'):
            if len(token) > len(suffix) + 2 and token.endswith(suffix):
                token = token[: -len(suffix)] + ('y' if suffix == 'ies' else '')
                break
        tokens.append(token)
    return tokens


class LexicalEmbedder:
    """Bag of word tokens plus character trigrams. No model, no network."""

    name = 'lexical'

    def __init__(self, token_weight: float = 1.0, trigram_weight: float = 0.5):
        self.token_weight = token_weight
        self.trigram_weight = trigram_weight

    def embed(self, texts: list[str]) -> list[Vector]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> Vector:
        vector: Vector = {}
        tokens = tokenize(text)
        for token in tokens:
            vector[f't:{token}'] = vector.get(f't:{token}', 0.0) + self.token_weight
            padded = f'#{token}#'
            for index in range(len(padded) - 2):
                gram = f'g:{padded[index:index + 3]}'
                vector[gram] = vector.get(gram, 0.0) + self.trigram_weight
        # Dampen repeated terms so a long usage note does not drown out the label.
        return {key: 1.0 + math.log(value) if value > 1 else value for key, value in vector.items()}


class OpenAICompatibleEmbedder:
    """Any ``/embeddings`` endpoint that follows the OpenAI request and response shape."""

    def __init__(self, base_url: str, model: str, api_key: str | None = None, cache_dir: str | Path | None = None):
        self.base_url = base_url.rstrip('/')
        self.model = model
        self.api_key = api_key
        self.name = f'openai-compatible:{model}'
        self.cache_path = Path(cache_dir) / f'embeddings-{re.sub(r"[^A-Za-z0-9_.-]", "_", model)}.json' if cache_dir else None
        self.cache: dict[str, list[float]] = {}
        if self.cache_path and self.cache_path.exists():
            self.cache = json.loads(self.cache_path.read_text(encoding='utf-8'))

    def embed(self, texts: list[str]) -> list[Vector]:
        keys = [hashlib.sha256(text.encode('utf-8')).hexdigest() for text in texts]
        missing = [(key, text) for key, text in dict(zip(keys, texts)).items() if key not in self.cache]
        if missing:
            body = json.dumps({'model': self.model, 'input': [text for _, text in missing]}).encode('utf-8')
            headers = {'Content-Type': 'application/json'}
            if self.api_key:
                headers['Authorization'] = f'Bearer {self.api_key}'
            request = urllib.request.Request(f'{self.base_url}/embeddings', data=body, headers=headers)
            with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - user-configured endpoint
                payload = json.loads(response.read().decode('utf-8'))
            for (key, _), item in zip(missing, sorted(payload['data'], key=lambda entry: entry['index'])):
                self.cache[key] = item['embedding']
            if self.cache_path:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                self.cache_path.write_text(json.dumps(self.cache), encoding='utf-8')
        return [{str(index): value for index, value in enumerate(self.cache[key])} for key in keys]


def cosine(left: Vector, right: Vector) -> float:
    if not left or not right:
        return 0.0
    if len(left) > len(right):
        left, right = right, left
    dot = sum(value * right.get(key, 0.0) for key, value in left.items())
    norm = math.sqrt(sum(value * value for value in left.values())) * math.sqrt(sum(value * value for value in right.values()))
    return dot / norm if norm else 0.0


def create_embedder(provider: str | None = None, cache_dir: str | Path | None = None) -> Embedder:
    """Build an embedder from arguments or ``VPE_EVAL_EMBED_*`` environment variables."""
    provider = (provider or os.getenv('VPE_EVAL_EMBED_PROVIDER') or 'lexical').lower()
    if provider in {'lexical', 'none', ''}:
        return LexicalEmbedder()
    if provider in {'openai-compatible', 'openai_compatible', 'openai'}:
        base_url = os.getenv('VPE_EVAL_EMBED_BASE_URL')
        model = os.getenv('VPE_EVAL_EMBED_MODEL')
        if not base_url or not model:
            raise ValueError('VPE_EVAL_EMBED_BASE_URL and VPE_EVAL_EMBED_MODEL are required for the openai-compatible embedder.')
        return OpenAICompatibleEmbedder(base_url, model, os.getenv('VPE_EVAL_EMBED_API_KEY'), cache_dir)
    raise ValueError(f'Unknown embedding provider: {provider}')
