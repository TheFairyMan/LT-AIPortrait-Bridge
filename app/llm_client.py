"""Text LLM clients for local and external/cloud providers.

Local backends (verified by existing workflow):
- ``openai``     : Local OpenAI-Compatible API (LM Studio, Ollama, vLLM, etc.)
- ``koboldcpp``  : Local KoboldCpp (/api/v1/generate)

External/cloud backends (IMPLEMENTED FROM API DOCS — NOT LIVE END-TO-END TESTED):
- ``openrouter``   : OpenRouter (https://openrouter.ai/api/v1/chat/completions)
- ``deepseek``     : DeepSeek (https://api.deepseek.com/v1/chat/completions)
- ``novelai_text`` : NovelAI Text (https://text.novelai.net/oa/v1/chat/completions)
- ``openai_cloud`` : OpenAI API (https://api.openai.com/v1/chat/completions)
- ``anthropic``    : Anthropic Claude Messages API (https://api.anthropic.com/v1/messages)
- ``gemini``       : Google Gemini REST API (generateContent)
- ``aihorde_text`` : AI Horde / Kobold Horde Text Async API v2
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import requests

from app.models import LlmConfig

# Canonical reasoning effort levels stored in config (UI label 'Normal' maps to 'medium').
REASONING_EFFORT_OPTIONS: List[Tuple[str, str]] = [
    ("Default", "default"),
    ("Off", "off"),
    ("Low", "low"),
    ("Normal", "medium"),
    ("High", "high"),
    ("Xhigh", "xhigh"),
]

_REASONING_ALIASES: Dict[str, str] = {
    "": "default",
    "default": "default",
    "off": "off",
    "none": "off",
    "disabled": "off",
    "low": "low",
    "normal": "medium",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
}


def normalize_reasoning_effort(raw: str | None) -> str:
    """Normalize UI/config reasoning effort values to canonical keys."""
    key = (raw or "default").strip().lower()
    return _REASONING_ALIASES.get(key, "default")


def _extract_context_length(obj: Any) -> Optional[int]:
    """Best-effort extraction of max context length (tokens) from model/server metadata."""
    if not isinstance(obj, dict):
        return None
    keys = (
        "context_length",
        "max_context_length",
        "max_model_len",
        "context_window",
        "n_ctx",
        "n_ctx_train",
        "inputTokenLimit",
        "input_token_limit",
        "max_position_embeddings",
        "value",
    )
    for k in keys:
        val = obj.get(k)
        if isinstance(val, (int, float)) and val > 0:
            return int(val)
    top_provider = obj.get("top_provider")
    if isinstance(top_provider, dict):
        nested = _extract_context_length(top_provider)
        if nested:
            return nested
    meta = obj.get("meta")
    if isinstance(meta, dict):
        nested = _extract_context_length(meta)
        if nested:
            return nested
    return None


def _format_context_suffix(ctx_tokens: Optional[int]) -> str:
    if ctx_tokens is not None and ctx_tokens > 0:
        return f" | Max context: {ctx_tokens:,} tokens"
    return " | Max context: not reported by endpoint"

# Preset endpoints for OpenAI-compatible external providers (untested live).
OPENAI_COMPAT_PRESET_URLS: Dict[str, str] = {
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "novelai_text": "https://text.novelai.net/oa/v1",
    "openai_cloud": "https://api.openai.com/v1",
}

OPENAI_COMPAT_DEFAULT_MODELS: Dict[str, str] = {
    "openrouter": "openai/gpt-4o-mini",
    "deepseek": "deepseek-chat",
    "novelai_text": "glm-4-6",
    "openai_cloud": "gpt-4o-mini",
}


def _clean_base_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def _openai_headers(api_key: str) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def _coerce_llm_cfg(llm_cfg: Dict[str, Any] | LlmConfig) -> LlmConfig:
    return llm_cfg if isinstance(llm_cfg, LlmConfig) else LlmConfig.from_dict(llm_cfg)


def _cloud_cfg(cfg: LlmConfig) -> Dict[str, Any]:
    return cfg.cloud if isinstance(cfg.cloud, dict) else {}


# ---------------------------------------------------------------------------
# Payload Builders (unit-testable, respect use_default_sampling)
# ---------------------------------------------------------------------------

def build_openai_chat_payload(
    llm_cfg: Dict[str, Any] | LlmConfig,
    system_prompt: str,
    user_prompt: str,
    model_override: str = "",
    provider_override: str = "",
) -> Dict[str, Any]:
    """Build an OpenAI-compatible /chat/completions JSON payload.

    When ``use_default_sampling`` is True, ``temperature`` and ``top_p`` are
    omitted so the server or model's default sampling parameters apply.
    ``reasoning_effort`` is always respected independently of default sampling.
    """
    cfg = _coerce_llm_cfg(llm_cfg)
    provider = (provider_override or cfg.provider).strip().lower()
    model = (model_override or cfg.openai_model).strip() or "local-model"
    payload: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": cfg.max_tokens,
    }
    if not cfg.use_default_sampling:
        payload["temperature"] = cfg.temperature
        payload["top_p"] = cfg.top_p

    effort = normalize_reasoning_effort(cfg.reasoning_effort)
    if effort != "default":
        if provider == "openrouter":
            payload["reasoning"] = {"enabled": False} if effort == "off" else {"effort": effort}
        elif effort in {"low", "medium", "high", "xhigh"}:
            payload["reasoning_effort"] = effort
        # For generic OpenAI-compatible / strict cloud endpoints, 'off' omits the field
        # so models that reject unsupported values don't return HTTP 400.
    return payload


def build_kobold_payload(
    llm_cfg: Dict[str, Any] | LlmConfig,
    system_prompt: str,
    user_prompt: str,
) -> Dict[str, Any]:
    """Build a KoboldCpp /api/v1/generate JSON payload.

    When ``use_default_sampling`` is True, ``temperature`` and ``top_p`` are
    omitted so KoboldCpp's default sampling parameters apply.
    """
    cfg = _coerce_llm_cfg(llm_cfg)
    full_prompt = f"{system_prompt.strip()}\n\n{user_prompt.strip()}\n"
    payload: Dict[str, Any] = {
        "prompt": full_prompt,
        "max_length": cfg.max_tokens,
        "stop_sequence": ["\n\n\n", "Character Visual Data:", "###"],
    }
    if not cfg.use_default_sampling:
        payload["temperature"] = cfg.temperature
        payload["top_p"] = cfg.top_p
    return payload


def build_anthropic_payload(
    llm_cfg: Dict[str, Any] | LlmConfig,
    system_prompt: str,
    user_prompt: str,
) -> Dict[str, Any]:
    """Build an Anthropic Messages API (/v1/messages) payload (untested live)."""
    cfg = _coerce_llm_cfg(llm_cfg)
    cloud = _cloud_cfg(cfg)
    model = str(cloud.get("model", "")).strip() or "claude-3-5-sonnet-20241022"
    payload: Dict[str, Any] = {
        "model": model,
        "system": system_prompt,
        "messages": [{"role": "user", "content": user_prompt}],
        "max_tokens": cfg.max_tokens,
    }
    if not cfg.use_default_sampling:
        payload["temperature"] = cfg.temperature
        payload["top_p"] = cfg.top_p

    effort = normalize_reasoning_effort(cfg.reasoning_effort)
    if effort == "off":
        payload["thinking"] = {"type": "disabled"}
    elif effort in {"low", "medium", "high", "xhigh"}:
        # Anthropic Messages API supports low/medium/high effort; map xhigh safely to high.
        payload["output_config"] = {"effort": "high" if effort == "xhigh" else effort}
    return payload


def build_gemini_payload(
    llm_cfg: Dict[str, Any] | LlmConfig,
    system_prompt: str,
    user_prompt: str,
) -> Dict[str, Any]:
    """Build a Google Gemini generateContent REST payload (untested live)."""
    cfg = _coerce_llm_cfg(llm_cfg)
    gen_cfg: Dict[str, Any] = {"maxOutputTokens": cfg.max_tokens}
    if not cfg.use_default_sampling:
        gen_cfg["temperature"] = cfg.temperature
        gen_cfg["topP"] = cfg.top_p

    effort = normalize_reasoning_effort(cfg.reasoning_effort)
    if effort == "off":
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
    elif effort in {"low", "medium", "high", "xhigh"}:
        # Gemini thinkingLevel supports LOW / MEDIUM / HIGH; map xhigh safely to HIGH.
        gen_cfg["thinkingConfig"] = {"thinkingLevel": "HIGH" if effort == "xhigh" else effort.upper()}
    return {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": gen_cfg,
    }


def build_aihorde_text_payload(
    llm_cfg: Dict[str, Any] | LlmConfig,
    system_prompt: str,
    user_prompt: str,
) -> Dict[str, Any]:
    """Build an AI Horde / Kobold Horde text async v2 payload (untested live)."""
    cfg = _coerce_llm_cfg(llm_cfg)
    cloud = _cloud_cfg(cfg)
    params: Dict[str, Any] = {
        "max_length": cfg.max_tokens,
        "max_context_length": 2048,
    }
    if not cfg.use_default_sampling:
        params["temperature"] = cfg.temperature
        params["top_p"] = cfg.top_p
    payload: Dict[str, Any] = {
        "prompt": f"{system_prompt.strip()}\n\n{user_prompt.strip()}\n",
        "params": params,
    }
    model = str(cloud.get("model", "")).strip()
    if model:
        payload["models"] = [model]
    return payload


# ---------------------------------------------------------------------------
# Local & OpenAI-Compatible Helpers
# ---------------------------------------------------------------------------

def fetch_openai_models_info(
    base_url: str,
    api_key: str = "",
    timeout: int = 15,
    preferred_model: str = "",
) -> Tuple[List[str], Optional[int]]:
    """Query GET /models and return (model_ids, max_context_tokens_if_reported)."""
    url = f"{_clean_base_url(base_url)}/models"
    resp = requests.get(url, headers=_openai_headers(api_key), timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    items = payload.get("data", []) if isinstance(payload, dict) else []
    models: List[str] = []
    preferred_ctx: Optional[int] = None
    first_ctx: Optional[int] = None
    pref = preferred_model.strip().lower()

    for m in items:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id", "")).strip()
        if mid:
            models.append(mid)
        ctx = _extract_context_length(m)
        if ctx is not None:
            if first_ctx is None:
                first_ctx = ctx
            if pref and mid.lower() == pref:
                preferred_ctx = ctx

    if preferred_ctx is None and isinstance(payload, dict):
        fallback_top = _extract_context_length(payload)
        if fallback_top is not None and first_ctx is None:
            first_ctx = fallback_top

    return models, (preferred_ctx if preferred_ctx is not None else first_ctx)


def list_openai_models(base_url: str, api_key: str = "", timeout: int = 15) -> List[str]:
    """Query GET /models from an OpenAI-compatible server."""
    models, _ = fetch_openai_models_info(base_url, api_key=api_key, timeout=timeout)
    return models


def _probe_kobold_max_context(base: str, timeout: int) -> Optional[int]:
    """Query KoboldCpp's /api/extra/true_max_context_length when available."""
    try:
        resp = requests.get(f"{base}/api/extra/true_max_context_length", timeout=min(timeout, 5))
        resp.raise_for_status()
        data = resp.json()
        return _extract_context_length(data)
    except (requests.RequestException, ValueError):
        return None


def _test_kobold_connection(cfg: LlmConfig, timeout: int) -> Tuple[bool, str]:
    base = _clean_base_url(cfg.kobold_base_url)
    if not base:
        return False, "KoboldCpp URL is empty."
    resp = requests.get(f"{base}/api/v1/model", timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    model_name = data.get("result", "connected") if isinstance(data, dict) else "connected"
    max_ctx = _probe_kobold_max_context(base, timeout)
    return True, f"Connected to KoboldCpp (model: {model_name}).{_format_context_suffix(max_ctx)}"


def _test_openai_connection(cfg: LlmConfig, timeout: int) -> Tuple[bool, str]:
    base = _clean_base_url(cfg.openai_base_url)
    if not base:
        return False, "OpenAI-compatible base URL is empty."
    models, max_ctx = fetch_openai_models_info(
        base,
        api_key=cfg.openai_api_key,
        timeout=timeout,
        preferred_model=cfg.openai_model,
    )
    # Fallback probe if server is KoboldCpp exposing OpenAI-compatible /v1 on same host.
    if max_ctx is None and base.lower().endswith("/v1"):
        root_base = base[:-3]
        max_ctx = _probe_kobold_max_context(root_base, timeout)
    if models:
        preview = ", ".join(models[:4])
        return True, f"Connected ({len(models)} model(s): {preview}).{_format_context_suffix(max_ctx)}"
    return True, f"Connected to OpenAI-compatible endpoint (no models returned).{_format_context_suffix(max_ctx)}"


def _resolve_cloud_openai_target(cfg: LlmConfig) -> Tuple[str, str, str]:
    cloud = _cloud_cfg(cfg)
    provider = cfg.provider.lower()
    base = _clean_base_url(str(cloud.get("base_url", "")) or OPENAI_COMPAT_PRESET_URLS.get(provider, ""))
    api_key = str(cloud.get("api_key", "")).strip()
    model = str(cloud.get("model", "")).strip() or OPENAI_COMPAT_DEFAULT_MODELS.get(provider, "local-model")
    return base, api_key, model


def _test_cloud_openai(cfg: LlmConfig, timeout: int) -> Tuple[bool, str]:
    base, api_key, model = _resolve_cloud_openai_target(cfg)
    if not base:
        return False, f"Base URL is empty for {cfg.provider}."
    if not api_key:
        return False, f"API key is empty for {cfg.provider}."
    try:
        models, max_ctx = fetch_openai_models_info(
            base,
            api_key=api_key,
            timeout=timeout,
            preferred_model=model,
        )
        return True, (
            f"Connected to {cfg.provider} ({len(models)} model(s); active: {model})."
            f"{_format_context_suffix(max_ctx)}"
        )
    except requests.RequestException as exc:
        return False, f"{cfg.provider} test failed (note: some endpoints restrict GET /models): {exc}"


def _test_anthropic(cfg: LlmConfig, _timeout: int) -> Tuple[bool, str]:
    cloud = _cloud_cfg(cfg)
    api_key = str(cloud.get("api_key", "")).strip()
    if not api_key:
        return False, "Anthropic API key is empty."
    return (
        True,
        "Anthropic API key configured (implemented from API docs; live call occurs on generation)."
        " | Max context: not reported by endpoint",
    )


def _test_gemini(cfg: LlmConfig, timeout: int) -> Tuple[bool, str]:
    cloud = _cloud_cfg(cfg)
    api_key = str(cloud.get("api_key", "")).strip()
    base = _clean_base_url(str(cloud.get("base_url", "")) or "https://generativelanguage.googleapis.com/v1beta")
    pref_model = str(cloud.get("model", "")).strip().lower()
    if not api_key:
        return False, "Gemini API key is empty."
    resp = requests.get(f"{base}/models", params={"key": api_key}, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    models = data.get("models", []) if isinstance(data, dict) else []
    max_ctx: Optional[int] = None
    first_ctx: Optional[int] = None
    for m in models:
        if not isinstance(m, dict):
            continue
        ctx = _extract_context_length(m)
        if ctx is not None:
            if first_ctx is None:
                first_ctx = ctx
            name = str(m.get("name", "")).lower()
            if pref_model and (name.endswith(f"/{pref_model}") or name == pref_model):
                max_ctx = ctx
    resolved_ctx = max_ctx if max_ctx is not None else first_ctx
    return True, f"Connected to Google Gemini ({len(models)} model(s) visible).{_format_context_suffix(resolved_ctx)}"


def _test_aihorde_text(cfg: LlmConfig, timeout: int) -> Tuple[bool, str]:
    cloud = _cloud_cfg(cfg)
    base = _clean_base_url(str(cloud.get("horde_base_url", "")) or "https://aihorde.net")
    api_key = str(cloud.get("horde_api_key", "")).strip() or "0000000000"
    resp = requests.get(f"{base}/api/v2/status/models", params={"type": "text"}, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    count = len(data) if isinstance(data, list) else 0
    key_kind = "anonymous" if api_key == "0000000000" else "registered"
    return (
        True,
        f"Connected to AI Horde text ({count} active model(s), {key_kind} key)."
        " | Max context: not reported by endpoint",
    )


def _refine_kobold(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> str:
    base = _clean_base_url(cfg.kobold_base_url)
    if not base:
        raise ValueError("KoboldCpp URL is not configured.")
    payload = build_kobold_payload(cfg, system_prompt, user_prompt)
    resp = requests.post(f"{base}/api/v1/generate", json=payload, timeout=cfg.timeout_seconds)
    resp.raise_for_status()
    data = resp.json()
    results = data.get("results", []) if isinstance(data, dict) else []
    if not results:
        raise RuntimeError("KoboldCpp returned no results.")
    return _clean_llm_output(str(results[0].get("text", "")))


def _refine_openai(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> str:
    base = _clean_base_url(cfg.openai_base_url)
    if not base:
        raise ValueError("OpenAI-compatible base URL is not configured.")
    payload = build_openai_chat_payload(cfg, system_prompt, user_prompt)
    resp = requests.post(
        f"{base}/chat/completions",
        headers=_openai_headers(cfg.openai_api_key),
        json=payload,
        timeout=cfg.timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices", []) if isinstance(data, dict) else []
    if not choices:
        raise RuntimeError("LLM API returned no choices.")
    message = choices[0].get("message", {})
    content = str(message.get("content", ""))
    return _clean_llm_output(content)


def _refine_cloud_openai(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> str:
    """OpenAI-compatible cloud providers: OpenRouter, DeepSeek, NovelAI Text, OpenAI API (untested live)."""
    base, api_key, model = _resolve_cloud_openai_target(cfg)
    if not base:
        raise ValueError(f"Base URL is not configured for {cfg.provider}.")
    if not api_key:
        raise ValueError(f"API key is not configured for {cfg.provider}.")
    payload = build_openai_chat_payload(
        cfg,
        system_prompt,
        user_prompt,
        model_override=model,
        provider_override=cfg.provider,
    )
    resp = requests.post(
        f"{base}/chat/completions",
        headers=_openai_headers(api_key),
        json=payload,
        timeout=cfg.timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices", []) if isinstance(data, dict) else []
    if not choices:
        raise RuntimeError(f"{cfg.provider} returned no choices.")
    content = str(choices[0].get("message", {}).get("content", ""))
    return _clean_llm_output(content)


def _refine_anthropic(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> str:
    """Anthropic Claude Messages API (implemented from API docs — untested live)."""
    cloud = _cloud_cfg(cfg)
    api_key = str(cloud.get("api_key", "")).strip()
    if not api_key:
        raise ValueError("Anthropic API key is not configured.")
    base = _clean_base_url(str(cloud.get("base_url", "")) or "https://api.anthropic.com")
    version = str(cloud.get("anthropic_version", "")).strip() or "2023-06-01"
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": version,
    }
    payload = build_anthropic_payload(cfg, system_prompt, user_prompt)
    resp = requests.post(f"{base}/v1/messages", headers=headers, json=payload, timeout=cfg.timeout_seconds)
    resp.raise_for_status()
    data = resp.json()
    blocks = data.get("content", []) if isinstance(data, dict) else []
    text_parts = [str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
    if not text_parts:
        raise RuntimeError("Anthropic returned no text content.")
    return _clean_llm_output("\n".join(text_parts))


def _refine_gemini(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> str:
    """Google Gemini generateContent REST API (implemented from API docs — untested live)."""
    cloud = _cloud_cfg(cfg)
    api_key = str(cloud.get("api_key", "")).strip()
    if not api_key:
        raise ValueError("Google Gemini API key is not configured.")
    base = _clean_base_url(str(cloud.get("base_url", "")) or "https://generativelanguage.googleapis.com/v1beta")
    model = str(cloud.get("model", "")).strip() or "gemini-2.5-flash"
    payload = build_gemini_payload(cfg, system_prompt, user_prompt)
    resp = requests.post(
        f"{base}/models/{model}:generateContent",
        params={"key": api_key},
        json=payload,
        timeout=cfg.timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates", []) if isinstance(data, dict) else []
    if not candidates:
        raise RuntimeError("Gemini returned no candidates.")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
    return _clean_llm_output(text)


def _refine_aihorde_text(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> str:
    """AI Horde / Kobold Horde async text API v2 (implemented from API docs — untested live)."""
    cloud = _cloud_cfg(cfg)
    base = _clean_base_url(str(cloud.get("horde_base_url", "")) or "https://aihorde.net")
    api_key = str(cloud.get("horde_api_key", "")).strip() or "0000000000"
    headers = {"Content-Type": "application/json", "apikey": api_key}
    payload = build_aihorde_text_payload(cfg, system_prompt, user_prompt)

    submit = requests.post(f"{base}/api/v2/generate/text/async", headers=headers, json=payload, timeout=30)
    submit.raise_for_status()
    req_id = submit.json().get("id")
    if not req_id:
        raise RuntimeError(f"AI Horde text did not return a request ID: {submit.text[:250]}")

    deadline = time.monotonic() + max(15, int(cfg.timeout_seconds))
    while time.monotonic() < deadline:
        time.sleep(1.5)
        status_resp = requests.get(f"{base}/api/v2/generate/text/status/{req_id}", timeout=20)
        status_resp.raise_for_status()
        status = status_resp.json()
        if status.get("faulted"):
            raise RuntimeError(f"AI Horde text generation faulted: {status}")
        if status.get("done"):
            gens = status.get("generations", [])
            if not gens:
                raise RuntimeError("AI Horde text completed with no generations.")
            return _clean_llm_output(str(gens[0].get("text", "")))

    raise TimeoutError(f"AI Horde text generation timed out after {cfg.timeout_seconds}s.")


# Provider registries allow registering extra local/cloud LLM providers cleanly.
LLM_TEST_HANDLERS: Dict[str, Callable[[LlmConfig, int], Tuple[bool, str]]] = {
    "openai": _test_openai_connection,
    "koboldcpp": _test_kobold_connection,
    "openrouter": _test_cloud_openai,
    "deepseek": _test_cloud_openai,
    "novelai_text": _test_cloud_openai,
    "openai_cloud": _test_cloud_openai,
    "anthropic": _test_anthropic,
    "gemini": _test_gemini,
    "aihorde_text": _test_aihorde_text,
}

LLM_REFINE_HANDLERS: Dict[str, Callable[[LlmConfig, str, str], str]] = {
    "openai": _refine_openai,
    "koboldcpp": _refine_kobold,
    "openrouter": _refine_cloud_openai,
    "deepseek": _refine_cloud_openai,
    "novelai_text": _refine_cloud_openai,
    "openai_cloud": _refine_cloud_openai,
    "anthropic": _refine_anthropic,
    "gemini": _refine_gemini,
    "aihorde_text": _refine_aihorde_text,
}


def test_llm_connection(llm_cfg: Dict[str, Any] | LlmConfig) -> Tuple[bool, str]:
    """Test connectivity to the configured LLM provider."""
    cfg = _coerce_llm_cfg(llm_cfg)
    provider = cfg.provider.lower()
    timeout = min(int(cfg.timeout_seconds or 15), 20)
    handler = LLM_TEST_HANDLERS.get(provider, _test_openai_connection)

    try:
        return handler(cfg, timeout)
    except requests.RequestException as exc:
        return False, f"Connection failed: {exc}"
    except ValueError as exc:
        return False, f"Invalid JSON response: {exc}"


def refine_prompt_with_llm(
    llm_cfg: Dict[str, Any] | LlmConfig,
    system_prompt: str,
    user_prompt: str,
) -> str:
    """Call the configured LLM provider."""
    cfg = _coerce_llm_cfg(llm_cfg)
    provider = cfg.provider.lower()
    handler = LLM_REFINE_HANDLERS.get(provider, _refine_openai)
    return handler(cfg, system_prompt, user_prompt)


def _clean_llm_output(text: str) -> str:
    """Strip surrounding code fences, quotes, and leading labels from LLM output."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```") and cleaned.endswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    for prefix in ("Prompt:", "Positive Prompt:", "Character Prompt:"):
        if cleaned.lower().startswith(prefix.lower()):
            cleaned = cleaned[len(prefix):].strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {'"', "'"}:
        cleaned = cleaned[1:-1].strip()
    return cleaned
