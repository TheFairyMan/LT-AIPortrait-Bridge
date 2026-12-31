"""Image generation backends for ComfyUI / ComfyUI Desktop and A1111 / Forge-neo."""
from __future__ import annotations

import base64
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import random
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import uuid
import zipfile

import requests

from app.models import A1111Config, LoraEntry
from app.png_metadata import GenerationMetadata, parse_a1111_parameters

# Modular provider capability matrix used by PromptReviewDialog & MainWindow.
PROVIDER_CAPABILITIES: Dict[str, Dict[str, bool]] = {
    "a1111": {"seed": True, "sampler": True, "scheduler": True, "steps": True, "cfg": True, "size": True},
    "comfyui": {"seed": True, "sampler": True, "scheduler": True, "steps": True, "cfg": True, "size": True},
    "aihorde": {"seed": True, "sampler": True, "scheduler": False, "steps": True, "cfg": True, "size": True},
    "novelai": {"seed": True, "sampler": True, "scheduler": False, "steps": True, "cfg": True, "size": True},
    "openai_images": {"seed": False, "sampler": False, "scheduler": False, "steps": False, "cfg": False, "size": True},
    "gemini_imagen": {"seed": False, "sampler": False, "scheduler": False, "steps": False, "cfg": False, "size": False},
}


def get_provider_capabilities(provider: str) -> Dict[str, bool]:
    """Return which editable generation parameters are supported by an image backend."""
    key = (provider or "comfyui").strip().lower()
    return dict(
        PROVIDER_CAPABILITIES.get(
            key,
            {"seed": True, "sampler": False, "scheduler": False, "steps": True, "cfg": True, "size": True},
        )
    )

DEFAULT_A1111_SCHEDULERS: List[str] = [
    "Automatic",
    "Uniform",
    "Karras",
    "Exponential",
    "Polyexponential",
    "SGM Uniform",
    "KL Optimal",
    "Align Your Steps",
    "Simple",
    "Normal",
    "DDIM",
    "Beta",
]


def _clean_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def resolve_seed(seed: int) -> int:
    """Turn -1 into a random non-negative 32-bit/48-bit seed."""
    return random.randint(1, 2_147_483_647) if seed < 0 else int(seed)


# ---------------------------------------------------------------------------
# ComfyUI / ComfyUI Desktop
# ---------------------------------------------------------------------------

def test_comfyui_connection(comfy_cfg: Dict[str, Any]) -> Tuple[bool, str]:
    base = _clean_url(comfy_cfg.get("base_url", ""))
    if not base:
        return False, "ComfyUI base URL is empty."
    try:
        resp = requests.get(f"{base}/system_stats", timeout=10)
        resp.raise_for_status()
        data = resp.json()
        system = data.get("system", {}) if isinstance(data, dict) else {}
        os_name = system.get("os", "unknown")
        return True, f"Connected to ComfyUI ({os_name})."
    except requests.RequestException as exc:
        return False, f"ComfyUI connection failed: {exc}"
    except ValueError:
        return True, "Connected to ComfyUI."


def _replace_placeholders(obj: Any, positive: str, negative: str) -> Tuple[Any, bool, bool]:
    """Recursively replace {{POSITIVE_PROMPT}} / {{NEGATIVE_PROMPT}} placeholders."""
    pos_hit = False
    neg_hit = False
    if isinstance(obj, str):
        if "{{POSITIVE_PROMPT}}" in obj:
            obj = obj.replace("{{POSITIVE_PROMPT}}", positive)
            pos_hit = True
        if "{{NEGATIVE_PROMPT}}" in obj:
            obj = obj.replace("{{NEGATIVE_PROMPT}}", negative)
            neg_hit = True
        return obj, pos_hit, neg_hit
    if isinstance(obj, list):
        out = []
        for item in obj:
            new_item, p, n = _replace_placeholders(item, positive, negative)
            pos_hit = pos_hit or p
            neg_hit = neg_hit or n
            out.append(new_item)
        return out, pos_hit, neg_hit
    if isinstance(obj, dict):
        out_d = {}
        for k, v in obj.items():
            new_v, p, n = _replace_placeholders(v, positive, negative)
            pos_hit = pos_hit or p
            neg_hit = neg_hit or n
            out_d[k] = new_v
        return out_d, pos_hit, neg_hit
    return obj, False, False


def _detect_clip_nodes(workflow: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """Heuristically locate positive & negative CLIPTextEncode nodes in API workflow JSON."""
    pos_id: Optional[str] = None
    neg_id: Optional[str] = None
    clip_ids: List[str] = []

    for node_id, node in workflow.items():
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type", "")).lower()
        title = str(node.get("_meta", {}).get("title", "")).lower()
        if "cliptextencode" in cls:
            clip_ids.append(node_id)
            if "neg" in title and neg_id is None:
                neg_id = node_id
            elif "pos" in title and pos_id is None:
                pos_id = node_id

    # Fallback: trace from KSampler positive/negative inputs
    if pos_id is None or neg_id is None:
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            cls = str(node.get("class_type", "")).lower()
            if "ksampler" in cls:
                inputs = node.get("inputs", {})
                if pos_id is None and isinstance(inputs.get("positive"), list) and inputs["positive"]:
                    pos_id = str(inputs["positive"][0])
                if neg_id is None and isinstance(inputs.get("negative"), list) and inputs["negative"]:
                    neg_id = str(inputs["negative"][0])

    if pos_id is None and len(clip_ids) >= 1:
        pos_id = clip_ids[0]
    if neg_id is None and len(clip_ids) >= 2:
        neg_id = next((cid for cid in clip_ids if cid != pos_id), None)

    return pos_id, neg_id


def inject_comfyui_workflow(
    workflow: Dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
    comfy_cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """Return a copy of the ComfyUI API workflow JSON with prompts and parameters injected."""
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError("ComfyUI workflow JSON is empty or invalid.")
    if "nodes" in workflow and "links" in workflow:
        raise ValueError(
            "This looks like a UI workflow file, not an API-format workflow. "
            "In ComfyUI, use 'Save (API Format)' / enable Dev Mode -> Export (API)."
        )

    wf = deepcopy(workflow)
    wf, pos_replaced, neg_replaced = _replace_placeholders(wf, positive_prompt, negative_prompt)

    pos_node_cfg = str(comfy_cfg.get("positive_node_id", "")).strip()
    neg_node_cfg = str(comfy_cfg.get("negative_node_id", "")).strip()
    sampler_node_cfg = str(comfy_cfg.get("sampler_node_id", "")).strip()

    auto_pos, auto_neg = _detect_clip_nodes(wf)
    target_pos = pos_node_cfg or auto_pos
    target_neg = neg_node_cfg or auto_neg

    if not pos_replaced and target_pos and target_pos in wf:
        _set_text_input(wf[target_pos], positive_prompt)
    if not neg_replaced and target_neg and target_neg in wf:
        _set_text_input(wf[target_neg], negative_prompt)

    # Inject sampler parameters
    seed = resolve_seed(int(comfy_cfg.get("seed", -1)))
    steps = int(comfy_cfg.get("steps", 24))
    cfg = float(comfy_cfg.get("cfg", 6.5))
    width = int(comfy_cfg.get("width", 832))
    height = int(comfy_cfg.get("height", 1216))
    sampler_override = str(comfy_cfg.get("sampler_name", "")).strip()
    scheduler_override = str(comfy_cfg.get("scheduler", "")).strip()

    sampler_nodes = (
        [sampler_node_cfg] if sampler_node_cfg and sampler_node_cfg in wf else list(wf.keys())
    )
    for nid in sampler_nodes:
        node = wf.get(nid)
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type", "")).lower()
        inputs = node.get("inputs", {})
        if not isinstance(inputs, dict):
            continue
        if "ksampler" in cls or nid == sampler_node_cfg:
            if "seed" in inputs:
                inputs["seed"] = seed
            if "noise_seed" in inputs:
                inputs["noise_seed"] = seed
            if "steps" in inputs:
                inputs["steps"] = steps
            if "cfg" in inputs:
                inputs["cfg"] = cfg
            if sampler_override and "sampler_name" in inputs:
                inputs["sampler_name"] = sampler_override
            if scheduler_override and "scheduler" in inputs:
                inputs["scheduler"] = scheduler_override
            if sampler_node_cfg:
                break

    for node in wf.values():
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type", "")).lower()
        inputs = node.get("inputs", {})
        if isinstance(inputs, dict) and "emptylatentimage" in cls:
            inputs["width"] = width
            inputs["height"] = height

    return wf


def _set_text_input(node: Dict[str, Any], value: str) -> None:
    inputs = node.setdefault("inputs", {})
    if "text" in inputs or "text_g" not in inputs:
        inputs["text"] = value
    if "text_g" in inputs:
        inputs["text_g"] = value
    if "text_l" in inputs:
        inputs["text_l"] = value


def generate_comfyui(
    comfy_cfg: Dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
) -> bytes:
    """Submit an API workflow to ComfyUI, wait for completion, and return raw image bytes."""
    base = _clean_url(comfy_cfg.get("base_url", ""))
    if not base:
        raise ValueError("ComfyUI base URL is not configured.")

    wf_path_str = str(comfy_cfg.get("workflow_path", "")).strip()
    if not wf_path_str:
        raise ValueError("ComfyUI workflow JSON path is not set.")
    wf_path = Path(wf_path_str)
    if not wf_path.is_absolute():
        app_root = Path(__file__).resolve().parent.parent
        wf_path = app_root / wf_path
    if not wf_path.exists():
        raise FileNotFoundError(f"ComfyUI workflow JSON not found: {wf_path}")

    workflow = json.loads(wf_path.read_text(encoding="utf-8"))
    injected = inject_comfyui_workflow(workflow, positive_prompt, negative_prompt, comfy_cfg)

    client_id = str(uuid.uuid4())
    resp = requests.post(
        f"{base}/prompt",
        json={"prompt": injected, "client_id": client_id},
        timeout=30,
    )
    resp.raise_for_status()
    prompt_id = resp.json().get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"ComfyUI did not return a prompt_id: {resp.text[:300]}")

    poll_interval = max(0.3, float(comfy_cfg.get("poll_interval", 1.0)))
    timeout = max(10, int(comfy_cfg.get("timeout_seconds", 180)))
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        hist_resp = requests.get(f"{base}/history/{prompt_id}", timeout=20)
        hist_resp.raise_for_status()
        history = hist_resp.json()
        entry = history.get(prompt_id) if isinstance(history, dict) else None
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI execution error: {status.get('messages', status)}")
            outputs = entry.get("outputs", {})
            for out_node in outputs.values():
                images = out_node.get("images", []) if isinstance(out_node, dict) else []
                if images:
                    img_meta = images[0]
                    params = {
                        "filename": img_meta["filename"],
                        "subfolder": img_meta.get("subfolder", ""),
                        "type": img_meta.get("type", "output"),
                    }
                    view_resp = requests.get(f"{base}/view", params=params, timeout=30)
                    view_resp.raise_for_status()
                    return view_resp.content
        time.sleep(poll_interval)

    raise TimeoutError(f"ComfyUI generation timed out after {timeout} seconds.")


# ---------------------------------------------------------------------------
# A1111 / Forge-neo
# ---------------------------------------------------------------------------

def _coerce_a1111_cfg(a1111_cfg: Dict[str, Any] | A1111Config) -> A1111Config:
    return a1111_cfg if isinstance(a1111_cfg, A1111Config) else A1111Config.from_dict(a1111_cfg)


def test_a1111_connection(
    a1111_cfg: Dict[str, Any] | A1111Config,
    probe_schedulers: bool = True,
) -> Tuple[bool, str]:
    cfg = _coerce_a1111_cfg(a1111_cfg)
    base = _clean_url(cfg.base_url)
    if not base:
        return False, "A1111/Forge-neo base URL is empty."
    try:
        resp = requests.get(f"{base}/sdapi/v1/sd-models", timeout=10)
        resp.raise_for_status()
        models = resp.json()
        count = len(models) if isinstance(models, list) else 0
        if probe_schedulers:
            schedulers = fetch_a1111_schedulers(cfg, timeout=5)
            if schedulers:
                return True, (
                    f"Connected to A1111 / Forge-neo "
                    f"({count} checkpoint(s), {len(schedulers)} scheduler(s))."
                )
        return True, f"Connected to A1111 / Forge-neo ({count} checkpoint(s) found)."
    except requests.RequestException as exc:
        return False, f"A1111/Forge-neo connection failed: {exc}"
    except ValueError as exc:
        return False, f"Invalid JSON from A1111/Forge-neo: {exc}"


def fetch_a1111_checkpoints(a1111_cfg: Dict[str, Any] | A1111Config) -> List[str]:
    cfg = _coerce_a1111_cfg(a1111_cfg)
    base = _clean_url(cfg.base_url)
    resp = requests.get(f"{base}/sdapi/v1/sd-models", timeout=15)
    resp.raise_for_status()
    data = resp.json()
    return [str(m.get("title") or m.get("model_name", "")).strip() for m in data if isinstance(m, dict)]


def fetch_a1111_loras(a1111_cfg: Dict[str, Any] | A1111Config) -> List[str]:
    cfg = _coerce_a1111_cfg(a1111_cfg)
    base = _clean_url(cfg.base_url)
    resp = requests.get(f"{base}/sdapi/v1/loras", timeout=15)
    resp.raise_for_status()
    data = resp.json()
    return [str(m.get("name", "")).strip() for m in data if isinstance(m, dict) and m.get("name")]


def fetch_a1111_samplers(a1111_cfg: Dict[str, Any] | A1111Config) -> List[str]:
    cfg = _coerce_a1111_cfg(a1111_cfg)
    base = _clean_url(cfg.base_url)
    resp = requests.get(f"{base}/sdapi/v1/samplers", timeout=15)
    resp.raise_for_status()
    data = resp.json()
    return [str(s.get("name", "")).strip() for s in data if isinstance(s, dict) and s.get("name")]


def fetch_a1111_schedulers(a1111_cfg: Dict[str, Any] | A1111Config, timeout: int = 10) -> List[str]:
    """Query GET /sdapi/v1/schedulers when supported by A1111/Forge-neo.

    Returns an empty list gracefully if the server does not expose the endpoint.
    """
    cfg = _coerce_a1111_cfg(a1111_cfg)
    base = _clean_url(cfg.base_url)
    if not base:
        return []
    try:
        resp = requests.get(f"{base}/sdapi/v1/schedulers", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return []

    if not isinstance(data, list):
        return []

    seen = set()
    schedulers: List[str] = []
    for item in data:
        if isinstance(item, dict):
            name = str(item.get("label") or item.get("name") or "").strip()
        elif isinstance(item, str):
            name = item.strip()
        else:
            name = ""
        if name and name.lower() not in seen:
            seen.add(name.lower())
            schedulers.append(name)
    return schedulers


def apply_loras_to_prompt(prompt: str, loras: List[LoraEntry]) -> str:
    """Append enabled <lora:name:weight> tags to the prompt without duplication."""
    additions: List[str] = []
    lower_prompt = prompt.lower()
    for lora in loras:
        name = lora.name.strip()
        if not lora.enabled or not name:
            continue
        marker = f"<lora:{name.lower()}:"
        if marker in lower_prompt:
            continue
        additions.append(f"<lora:{name}:{lora.weight:.2f}>")
    if not additions:
        return prompt
    base = prompt.strip().strip(",")
    joined = ", ".join(additions)
    return f"{base}, {joined}" if base else joined


def build_a1111_txt2img_payload(
    a1111_cfg: Dict[str, Any] | A1111Config,
    positive_prompt: str,
    negative_prompt: str,
    loras: Optional[List[LoraEntry]] = None,
) -> Dict[str, Any]:
    """Build the JSON payload sent to A1111 / Forge-neo /sdapi/v1/txt2img."""
    cfg = _coerce_a1111_cfg(a1111_cfg)
    active_loras = loras if loras is not None else cfg.loras
    full_prompt = apply_loras_to_prompt(positive_prompt, active_loras)
    checkpoint = cfg.checkpoint.strip()
    sampler_name = cfg.sampler_name.strip() or "DPM++ 2M Karras"
    scheduler = cfg.scheduler.strip()

    payload: Dict[str, Any] = {
        "prompt": full_prompt,
        "negative_prompt": negative_prompt,
        "steps": cfg.steps,
        "cfg_scale": cfg.cfg_scale,
        "width": cfg.width,
        "height": cfg.height,
        "seed": resolve_seed(cfg.seed),
        "sampler_name": sampler_name,
    }
    if scheduler:
        payload["scheduler"] = scheduler
    if checkpoint:
        payload["override_settings"] = {"sd_model_checkpoint": checkpoint}
        payload["override_settings_restore_afterwards"] = False
    return payload


def generate_a1111(
    a1111_cfg: Dict[str, Any] | A1111Config,
    positive_prompt: str,
    negative_prompt: str,
    loras: Optional[List[LoraEntry]] = None,
) -> bytes:
    """Call A1111 / Forge-neo /sdapi/v1/txt2img and return raw PNG bytes."""
    cfg = _coerce_a1111_cfg(a1111_cfg)
    base = _clean_url(cfg.base_url)
    if not base:
        raise ValueError("A1111 / Forge-neo base URL is not configured.")

    timeout = max(15, int(cfg.timeout_seconds))
    payload = build_a1111_txt2img_payload(cfg, positive_prompt, negative_prompt, loras=loras)

    resp = requests.post(f"{base}/sdapi/v1/txt2img", json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    images = data.get("images", []) if isinstance(data, dict) else []
    if not images:
        raise RuntimeError("A1111 / Forge-neo returned no images.")

    raw_b64 = str(images[0])
    if "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1]
    return base64.b64decode(raw_b64)


# ---------------------------------------------------------------------------
# External / Cloud Image Backends
# IMPLEMENTED FROM API DOCS — NOT LIVE END-TO-END TESTED BY THE DEVELOPER.
# NOTE: Commercial/third-party providers may restrict or block NSFW/adult content.
# ---------------------------------------------------------------------------

def build_aihorde_image_payload(
    cfg: Dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
) -> Dict[str, Any]:
    """Build an AI Horde / Stable Horde /api/v2/generate/async payload (untested live)."""
    full_prompt = positive_prompt.strip()
    if negative_prompt.strip():
        full_prompt = f"{full_prompt} ### {negative_prompt.strip()}"

    params: Dict[str, Any] = {
        "sampler_name": str(cfg.get("sampler_name", "k_euler_a")).strip() or "k_euler_a",
        "cfg_scale": float(cfg.get("cfg_scale", 6.5)),
        "width": int(cfg.get("width", 832)),
        "height": int(cfg.get("height", 1216)),
        "steps": int(cfg.get("steps", 25)),
        "n": 1,
    }
    seed = str(cfg.get("seed", "")).strip()
    if seed:
        params["seed"] = seed

    payload: Dict[str, Any] = {
        "prompt": full_prompt,
        "params": params,
        "nsfw": bool(cfg.get("nsfw", True)),
        "censor_nsfw": False,
        "r2": True,
    }
    model = str(cfg.get("model", "")).strip()
    if model:
        payload["models"] = [model]
    return payload


def generate_aihorde(
    cfg: Dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
) -> bytes:
    """Submit & poll AI Horde image generation async v2 API (untested live)."""
    base = _clean_url(str(cfg.get("base_url", "")) or "https://aihorde.net")
    api_key = str(cfg.get("api_key", "")).strip() or "0000000000"
    headers = {"Content-Type": "application/json", "apikey": api_key}
    payload = build_aihorde_image_payload(cfg, positive_prompt, negative_prompt)

    submit = requests.post(f"{base}/api/v2/generate/async", headers=headers, json=payload, timeout=30)
    submit.raise_for_status()
    req_id = submit.json().get("id")
    if not req_id:
        raise RuntimeError(f"AI Horde did not return a request ID: {submit.text[:250]}")

    poll_interval = max(1.0, float(cfg.get("poll_interval", 2.0)))
    timeout = max(30, int(cfg.get("timeout_seconds", 240)))
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        time.sleep(poll_interval)
        chk = requests.get(f"{base}/api/v2/generate/check/{req_id}", timeout=20)
        chk.raise_for_status()
        chk_data = chk.json()
        if chk_data.get("faulted"):
            raise RuntimeError(f"AI Horde generation faulted: {chk_data}")
        if chk_data.get("done"):
            st = requests.get(f"{base}/api/v2/generate/status/{req_id}", timeout=30)
            st.raise_for_status()
            st_data = st.json()
            gens = st_data.get("generations", [])
            if not gens:
                raise RuntimeError("AI Horde finished with no generated images.")
            img_ref = str(gens[0].get("img", "")).strip()
            if img_ref.startswith("http://") or img_ref.startswith("https://"):
                dl = requests.get(img_ref, timeout=30)
                dl.raise_for_status()
                return dl.content
            return base64.b64decode(img_ref)

    raise TimeoutError(f"AI Horde generation timed out after {timeout} seconds.")


def build_novelai_image_payload(
    cfg: Dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
) -> Dict[str, Any]:
    """Build a NovelAI /ai/generate-image JSON payload (untested live)."""
    seed_val = resolve_seed(int(cfg.get("seed", -1)))
    return {
        "input": positive_prompt,
        "model": str(cfg.get("model", "nai-diffusion-4-5-curated")).strip() or "nai-diffusion-4-5-curated",
        "parameters": {
            "width": int(cfg.get("width", 832)),
            "height": int(cfg.get("height", 1216)),
            "scale": float(cfg.get("scale", 5.0)),
            "sampler": str(cfg.get("sampler", "k_euler")).strip() or "k_euler",
            "steps": int(cfg.get("steps", 28)),
            "n_samples": 1,
            "uc": negative_prompt,
            "seed": seed_val,
        },
    }


def generate_novelai(
    cfg: Dict[str, Any],
    positive_prompt: str,
    negative_prompt: str,
) -> bytes:
    """Call NovelAI image API and extract the first image from its ZIP response (untested live)."""
    base = _clean_url(str(cfg.get("base_url", "")) or "https://image.novelai.net")
    api_key = str(cfg.get("api_key", "")).strip()
    if not api_key:
        raise ValueError("NovelAI API key / token is not configured.")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = build_novelai_image_payload(cfg, positive_prompt, negative_prompt)
    timeout = max(15, int(cfg.get("timeout_seconds", 120)))

    resp = requests.post(f"{base}/ai/generate-image", headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    content_type = resp.headers.get("Content-Type", "").lower()
    if "zip" in content_type or resp.content[:2] == b"PK":
        with zipfile.ZipFile(BytesIO(resp.content)) as zf:
            names = zf.namelist()
            if not names:
                raise RuntimeError("NovelAI returned an empty ZIP archive.")
            return zf.read(names[0])
    return resp.content


def build_openai_image_payload(
    cfg: Dict[str, Any],
    positive_prompt: str,
) -> Dict[str, Any]:
    """Build an OpenAI /v1/images/generations payload (untested live)."""
    model = str(cfg.get("model", "gpt-image-1")).strip() or "gpt-image-1"
    payload: Dict[str, Any] = {
        "model": model,
        "prompt": positive_prompt,
        "size": str(cfg.get("size", "1024x1536")).strip() or "1024x1536",
        "n": 1,
    }
    if not model.lower().startswith("gpt-image"):
        payload["response_format"] = "b64_json"
    return payload


def generate_openai_image(
    cfg: Dict[str, Any],
    positive_prompt: str,
    _negative_prompt: str,
) -> bytes:
    """Call OpenAI Images API (/v1/images/generations) and decode b64_json (untested live)."""
    base = _clean_url(str(cfg.get("base_url", "")) or "https://api.openai.com/v1")
    api_key = str(cfg.get("api_key", "")).strip()
    if not api_key:
        raise ValueError("OpenAI API key is not configured.")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = build_openai_image_payload(cfg, positive_prompt)
    timeout = max(15, int(cfg.get("timeout_seconds", 120)))

    resp = requests.post(f"{base}/images/generations", headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    items = data.get("data", []) if isinstance(data, dict) else []
    if not items or not items[0].get("b64_json"):
        raise RuntimeError("OpenAI Images API returned no b64_json image data.")
    return base64.b64decode(str(items[0]["b64_json"]))


def generate_gemini_imagen(
    cfg: Dict[str, Any],
    positive_prompt: str,
    _negative_prompt: str,
) -> bytes:
    """Call Google Imagen :predict endpoint via Gemini API key (untested live)."""
    base = _clean_url(str(cfg.get("base_url", "")) or "https://generativelanguage.googleapis.com/v1beta")
    api_key = str(cfg.get("api_key", "")).strip()
    if not api_key:
        raise ValueError("Google Gemini API key is not configured.")
    model = str(cfg.get("model", "imagen-3.0-generate-002")).strip() or "imagen-3.0-generate-002"
    payload = {
        "instances": [{"prompt": positive_prompt}],
        "parameters": {
            "sampleCount": 1,
            "aspectRatio": str(cfg.get("aspect_ratio", "3:4")).strip() or "3:4",
        },
    }
    timeout = max(15, int(cfg.get("timeout_seconds", 120)))
    resp = requests.post(
        f"{base}/models/{model}:predict",
        params={"key": api_key},
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    preds = data.get("predictions", []) if isinstance(data, dict) else []
    if not preds or not preds[0].get("bytesBase64Encoded"):
        raise RuntimeError("Google Imagen API returned no image bytes.")
    return base64.b64decode(str(preds[0]["bytesBase64Encoded"]))


# ---------------------------------------------------------------------------
# Provider Dispatch Registry
# ---------------------------------------------------------------------------

IMAGE_GENERATORS: Dict[str, Callable[..., bytes]] = {
    "comfyui": generate_comfyui,
    "a1111": generate_a1111,
    "aihorde": generate_aihorde,
    "novelai": generate_novelai,
    "openai_images": generate_openai_image,
    "gemini_imagen": generate_gemini_imagen,
}


def generate_image(
    provider: str,
    backend_cfg: Dict[str, Any] | A1111Config,
    positive_prompt: str,
    negative_prompt: str,
    loras: Optional[List[LoraEntry]] = None,
) -> bytes:
    """Dispatch image generation to the configured backend provider."""
    key = (provider or "comfyui").lower()
    if key == "a1111":
        return generate_a1111(backend_cfg, positive_prompt, negative_prompt, loras=loras)
    handler = IMAGE_GENERATORS.get(key)
    if handler is None:
        raise ValueError(f"Unsupported image backend provider: {provider}")
    return handler(backend_cfg, positive_prompt, negative_prompt)


def _extract_comfyui_workflow_meta(injected: Dict[str, Any]) -> Tuple[Optional[int], str, str, str]:
    """Read effective (seed, sampler, scheduler, checkpoint) from an injected ComfyUI workflow."""
    seed: Optional[int] = None
    sampler = ""
    scheduler = ""
    model = ""
    for node in injected.values():
        if not isinstance(node, dict):
            continue
        cls = str(node.get("class_type", "")).lower()
        inputs = node.get("inputs", {})
        if not isinstance(inputs, dict):
            continue
        if "ksampler" in cls:
            if seed is None:
                raw_s = inputs.get("seed", inputs.get("noise_seed"))
                if isinstance(raw_s, int):
                    seed = raw_s
            sampler = sampler or str(inputs.get("sampler_name", "")).strip()
            scheduler = scheduler or str(inputs.get("scheduler", "")).strip()
        elif "checkpointloader" in cls and not model:
            model = str(inputs.get("ckpt_name", "")).strip()
    return seed, sampler, scheduler, model


def generate_image_with_metadata(
    provider: str,
    backend_cfg: Dict[str, Any] | A1111Config,
    positive_prompt: str,
    negative_prompt: str,
    loras: Optional[List[LoraEntry]] = None,
) -> Tuple[bytes, GenerationMetadata]:
    """Generate an image and return ``(raw_bytes, GenerationMetadata)`` with resolved seed/params."""
    key = (provider or "comfyui").strip().lower()
    cfg_dict = backend_cfg.to_dict() if isinstance(backend_cfg, A1111Config) else dict(backend_cfg or {})

    # Pre-resolve random seed (-1) once so both the backend call and saved metadata record the exact seed!
    resolved_seed: Optional[int] = None
    if key in {"a1111", "comfyui", "novelai"}:
        try:
            raw_seed = int(cfg_dict.get("seed", -1))
        except (TypeError, ValueError):
            raw_seed = -1
        resolved_seed = resolve_seed(raw_seed)
        cfg_dict["seed"] = resolved_seed
    elif key == "aihorde":
        raw_seed_str = str(cfg_dict.get("seed", "")).strip()
        if raw_seed_str.isdigit():
            resolved_seed = int(raw_seed_str)
        else:
            resolved_seed = resolve_seed(-1)
            cfg_dict["seed"] = str(resolved_seed)

    if key == "a1111":
        cfg = _coerce_a1111_cfg(cfg_dict)
        base = _clean_url(cfg.base_url)
        if not base:
            raise ValueError("A1111 / Forge-neo base URL is not configured.")
        timeout = max(15, int(cfg.timeout_seconds))
        payload = build_a1111_txt2img_payload(cfg, positive_prompt, negative_prompt, loras=loras)
        resp = requests.post(f"{base}/sdapi/v1/txt2img", json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        images = data.get("images", []) if isinstance(data, dict) else []
        if not images:
            raise RuntimeError("A1111 / Forge-neo returned no images.")
        raw_b64 = str(images[0])
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        img_bytes = base64.b64decode(raw_b64)

        meta = GenerationMetadata(
            positive_prompt=str(payload.get("prompt", positive_prompt)),
            negative_prompt=negative_prompt,
            seed=int(payload.get("seed", resolved_seed or 0)),
            sampler=str(payload.get("sampler_name", "")),
            scheduler=str(payload.get("scheduler", "")),
            steps=int(payload.get("steps", cfg.steps)),
            cfg_scale=float(payload.get("cfg_scale", cfg.cfg_scale)),
            width=int(payload.get("width", cfg.width)),
            height=int(payload.get("height", cfg.height)),
            model=cfg.checkpoint.strip(),
            provider="a1111",
            source_format="A1111 / Forge PNG Parameters",
        )
        # Enrich with server-returned `info` JSON (actual checkpoint name, exact seed, infotext)
        info_raw = data.get("info") if isinstance(data, dict) else None
        if isinstance(info_raw, str) and info_raw.strip():
            try:
                info_obj = json.loads(info_raw)
                if isinstance(info_obj, dict):
                    infotexts = info_obj.get("infotexts")
                    if isinstance(infotexts, list) and infotexts and isinstance(infotexts[0], str):
                        parsed_info = parse_a1111_parameters(infotexts[0])
                        if parsed_info.has_any_info:
                            meta = parsed_info
                            meta.provider = "a1111"
                    if info_obj.get("seed") is not None:
                        meta.seed = int(info_obj["seed"])
                    if info_obj.get("sd_model_name") and not meta.model:
                        meta.model = str(info_obj["sd_model_name"])
            except (ValueError, TypeError):
                pass
        return img_bytes, meta

    img_bytes = generate_image(key, cfg_dict, positive_prompt, negative_prompt, loras=loras)

    # Build normalized fallback metadata for ComfyUI & cloud providers
    sampler = str(cfg_dict.get("sampler_name") or cfg_dict.get("sampler") or "").strip()
    scheduler = str(cfg_dict.get("scheduler", "")).strip()
    model = str(cfg_dict.get("model") or cfg_dict.get("checkpoint") or "").strip()
    width = cfg_dict.get("width")
    height = cfg_dict.get("height")
    if key == "openai_images" and isinstance(cfg_dict.get("size"), str) and "x" in cfg_dict["size"].lower():
        parts = cfg_dict["size"].lower().split("x", 1)
        try:
            width, height = int(parts[0]), int(parts[1])
        except ValueError:
            pass
    if key == "comfyui":
        # Inspect workflow JSON for sampler/scheduler/model if not overridden
        wf_path_str = str(cfg_dict.get("workflow_path", "")).strip()
        if wf_path_str:
            wf_path = Path(wf_path_str)
            if not wf_path.is_absolute():
                wf_path = Path(__file__).resolve().parent.parent / wf_path
            if wf_path.is_file():
                try:
                    wf = json.loads(wf_path.read_text(encoding="utf-8"))
                    inj = inject_comfyui_workflow(wf, positive_prompt, negative_prompt, cfg_dict)
                    w_seed, w_samp, w_sched, w_model = _extract_comfyui_workflow_meta(inj)
                    resolved_seed = w_seed if w_seed is not None else resolved_seed
                    sampler = sampler or w_samp
                    scheduler = scheduler or w_sched
                    model = model or w_model
                except Exception:
                    pass

    meta = GenerationMetadata(
        positive_prompt=positive_prompt,
        negative_prompt=negative_prompt,
        seed=resolved_seed,
        sampler=sampler,
        scheduler=scheduler,
        steps=int(cfg_dict["steps"]) if cfg_dict.get("steps") is not None else None,
        cfg_scale=float(cfg_dict.get("cfg_scale", cfg_dict.get("cfg", cfg_dict.get("scale"))))
        if any(k in cfg_dict for k in ("cfg_scale", "cfg", "scale"))
        else None,
        width=int(width) if width is not None else None,
        height=int(height) if height is not None else None,
        model=model,
        provider=key,
        source_format=f"{key} Generation Metadata",
    )
    return img_bytes, meta
