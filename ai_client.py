import paths as _paths
import asyncio, logging, os, json, tempfile, shutil, re, subprocess, time
from datetime import datetime
import httpx

logger = logging.getLogger(__name__)

CF_ACCOUNT_ID = os.getenv("CF_ACCOUNT_ID_1")

CF_API_TOKEN = os.getenv("CF_API_TOKEN_1")

CF_MODEL = "@cf/moonshotai/kimi-k2.6"

CF_ACCOUNTS = [
    {"account_id": os.getenv("CF_ACCOUNT_ID_1"), "api_token": os.getenv("CF_API_TOKEN_1")},
    {"account_id": os.getenv("CF_ACCOUNT_ID_2"), "api_token": os.getenv("CF_API_TOKEN_2")},
    {"account_id": os.getenv("CF_ACCOUNT_ID_3"), "api_token": os.getenv("CF_API_TOKEN_3")},
]

NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY")

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"

NVIDIA_MODEL = "qwen/qwen4-35b-a3b"

OPENROUTER_API_KEY_1 = os.getenv("OPENROUTER_API_KEY_1")

OPENROUTER_API_KEY_2 = os.getenv("OPENROUTER_API_KEY_2")

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

OPENROUTER_MODEL_PRIMARY = "nvidia/nemotron-3.5-super-vl:free"

OPENROUTER_MODEL_BACKUP = "nvidia/nemotron-3.5-lightning:free"

def _log_token_usage(provider, model, usage, audit_id=None):
    try:
        log_path = _paths.os.path.join(_paths.DATA_DIR, "token_usage.jsonl")
        entry = {
            "ts": datetime.now().isoformat(),
            "provider": provider,
            "model": model,
            "audit_id": audit_id,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0) or (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)),
        }
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass

async def _call_cloudflare(system_prompt, user_prompt, account_id=None, api_token=None, audit_id=None, temperature=None):
    account_id = account_id or CF_ACCOUNT_ID
    api_token = api_token or CF_API_TOKEN
    base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
    headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
    payload = {
        "model": CF_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_completion_tokens": 40000,
        "reasoning_effort": "high",
        "temperature": temperature if temperature is not None else 1.0,
        "top_p": 1.0,
    }
    async with httpx.AsyncClient(timeout=300.0) as client:
        resp = await client.post(f"{base_url}/chat/completions", headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        try:
            _u = data.get("usage", {})
            if _u:
                _log_token_usage("cloudflare", CF_MODEL, _u, audit_id)
        except Exception:
            pass
        msg = data["choices"][0]["message"]
        reasoning_text = msg.get("reasoning_content") or ""
        content_text = msg.get("content") or ""
        usage_info = data.get("usage", {})
        finish_reason = data["choices"][0].get("finish_reason")
        debug_line = "DEBUG[Cloudflare acc=" + account_id[:8] + "] reasoning_len=" + str(len(reasoning_text)) + " content_len=" + str(len(content_text)) + " usage=" + str(usage_info) + " finish_reason=" + str(finish_reason)
        logger.error(debug_line)
        if not content_text:
            raise ValueError("content kosong meski request sukses. " + debug_line)
        return content_text

def _log_cf_quota(account_id):
    try:
        log_path = _paths.os.path.join(_paths.DATA_DIR, "cloudflare_quota.jsonl")
        entry = {"ts": datetime.now().isoformat(), "account_id": account_id}
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass

async def _call_cloudflare_rotated(system_prompt, user_prompt, audit_id=None, temperature=None):
    last_error = None
    for idx, acc in enumerate(CF_ACCOUNTS, start=1):
        try:
            _result = await _call_cloudflare(system_prompt, user_prompt, acc["account_id"], acc["api_token"], audit_id, temperature)
            _log_cf_quota(acc["account_id"])
            return _result
        except httpx.HTTPStatusError as e:
            last_error = e
            if e.response.status_code == 429:
                logger.error(f"Cloudflare account {idx} got 429, trying the next account...")
                continue
            raise
    raise last_error

async def _call_nvidia_deepseek(system_prompt, user_prompt, audit_id=None, temperature=None):
    headers = {"Authorization": f"Bearer {NVIDIA_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": NVIDIA_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": 40000,
        "temperature": temperature if temperature is not None else 1.0,
        "top_p": 0.95,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if "minimax" in NVIDIA_MODEL.lower():
        payload["chat_template_kwargs"] = {"thinking_mode": "disabled"}
    elif "glm" not in NVIDIA_MODEL.lower():
        payload["chat_template_kwargs"] = {"thinking": False}
    content_text = ""
    usage_info = {}
    finish_reason = None
    async with httpx.AsyncClient(timeout=1200.0) as client:
        async with client.stream("POST", f"{NVIDIA_BASE_URL}/chat/completions", headers=headers, json=payload) as resp:
            try:
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                try:
                    body = await resp.aread()
                    body_text = body.decode("utf-8", errors="replace")[:2000]
                except Exception:
                    body_text = "(failed to read body)"
                err_class = resp.headers.get("X-Error-Classification", "(none)")
                retry_after = resp.headers.get("Retry-After", "(none)")
                logger.error(
                    f"NVIDIA HTTPStatusError DETAIL: status={resp.status_code} "
                    f"X-Error-Classification={err_class} Retry-After={retry_after} "
                    f"body={body_text}"
                )
                raise
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except Exception:
                    continue
                if chunk.get("usage"):
                    usage_info = chunk["usage"]
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta", {})
                    content_text += delta.get("content") or ""
                    if choices[0].get("finish_reason"):
                        finish_reason = choices[0]["finish_reason"]
    try:
        if usage_info:
            _log_token_usage("nvidia", NVIDIA_MODEL, usage_info, audit_id)
    except Exception:
        pass
    debug_line = "DEBUG[NVIDIA-MiniMax] content_len=" + str(len(content_text)) + " usage=" + str(usage_info) + " finish_reason=" + str(finish_reason)
    logger.error(debug_line)
    if not content_text:
        raise ValueError("content kosong meski request sukses. " + debug_line)
    if finish_reason != "stop":
        raise IncompleteResponseError(
            "NVIDIA response did not finish naturally (finish_reason=" + str(finish_reason) +
            ", the stream was probably cut off). " + debug_line
        )
    return content_text

class IncompleteResponseError(Exception):
    pass

async def _call_nvidia_deepseek_with_retry(system_prompt, user_prompt, audit_id=None, temperature=None):
    max_attempts = 3
    backoff_seconds = [5, 15, 30]
    last_error = None
    for attempt in range(max_attempts):
        try:
            return await _call_nvidia_deepseek(system_prompt, user_prompt, audit_id, temperature)
        except (httpx.HTTPStatusError, httpx.TimeoutException, IncompleteResponseError) as e:
            is_504 = isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 504
            is_404 = isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 404
            is_timeout = isinstance(e, httpx.TimeoutException)
            is_incomplete = isinstance(e, IncompleteResponseError)
            if not (is_504 or is_404 or is_timeout or is_incomplete):
                raise
            last_error = e
            if attempt < max_attempts - 1:
                reason = "504" if is_504 else ("timeout" if is_timeout else "response terpotong")
                wait = backoff_seconds[attempt]
                logger.error(f"NVIDIA MiniMax {reason} (percobaan {attempt+1}/{max_attempts}), retry dalam {wait} detik...")
                await asyncio.sleep(wait)
    raise last_error

async def _call_openrouter(system_prompt, user_prompt, api_key=None, model=None, audit_id=None, temperature=None):
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "HTTP-Referer": "https://example.com", "X-Title": "HERMES v6"}
    payload = {
        "model": model or OPENROUTER_MODEL_PRIMARY,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": 40000,
        "temperature": temperature if temperature is not None else 1.0,
        "top_p": 0.95,
        "stream": True,
    }
    content_text = ""
    usage_info = {}
    finish_reason = None
    async with httpx.AsyncClient(timeout=1200.0) as client:
        async with client.stream("POST", f"{OPENROUTER_BASE_URL}/chat/completions", headers=headers, json=payload) as resp:
            try:
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                try:
                    body = await resp.aread()
                    body_text = body.decode("utf-8", errors="replace")[:2000]
                except Exception:
                    body_text = "(failed to read body)"
                logger.error(f"OpenRouter HTTPStatusError: status={resp.status_code} body={body_text}")
                raise
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except Exception:
                    continue
                if chunk.get("usage"):
                    usage_info = chunk["usage"]
                choices = chunk.get("choices") or []
                if choices:
                    delta = choices[0].get("delta", {})
                    content_text += delta.get("content") or ""
                    if choices[0].get("finish_reason"):
                        finish_reason = choices[0]["finish_reason"]
    try:
        if usage_info:
            _log_token_usage("openrouter", model or OPENROUTER_MODEL_PRIMARY, usage_info, audit_id)
    except Exception:
        pass
    debug_line = "DEBUG[OpenRouter model=" + str(model or OPENROUTER_MODEL_PRIMARY) + "] content_len=" + str(len(content_text)) + " usage=" + str(usage_info) + " finish_reason=" + str(finish_reason)
    logger.error(debug_line)
    if not content_text:
        raise ValueError("content kosong meski request sukses. " + debug_line)
    if finish_reason != "stop":
        raise IncompleteResponseError(
            "OpenRouter response did not finish naturally (finish_reason=" + str(finish_reason) +
            ", the stream was probably cut off). " + debug_line
        )
    return content_text

async def _call_openrouter_rotated(system_prompt, user_prompt, audit_id=None, temperature=None):
    last_error = None
    for idx, (key, model) in enumerate([(OPENROUTER_API_KEY_1, OPENROUTER_MODEL_PRIMARY), (OPENROUTER_API_KEY_2, OPENROUTER_MODEL_BACKUP)], start=1):
        if not key:
            continue
        try:
            return await _call_openrouter(system_prompt, user_prompt, key, model, audit_id, temperature)
        except httpx.HTTPStatusError as e:
            last_error = e
            if e.response.status_code == 429:
                logger.error(f"OpenRouter key {idx} got 429, trying the next key/model...")
                continue
            raise
    if last_error is None:
        raise ValueError("All OPENROUTER_API_KEY values are empty or not set in the environment")
    raise last_error

async def call_hermes_api(system_prompt, user_prompt, audit_id=None, temperature=None):
    openrouter_error = None
    try:
        return await _call_openrouter_rotated(system_prompt, user_prompt, audit_id, temperature)
    except Exception as e:
        openrouter_error = e
        logger.error("OpenRouter failed: " + type(e).__name__ + " - " + repr(e))
        logger.error("Falling back to Cloudflare Kimi...")
    try:
        return await _call_cloudflare_rotated(system_prompt, user_prompt, audit_id, temperature)
    except httpx.HTTPStatusError as e:
        logger.error("Cloudflare HTTPStatusError: " + str(e.response.status_code) + " - " + e.response.text[:300])
        logger.error("Fallback ke NVIDIA MiniMax M3...")
        try:
            result = await _call_nvidia_deepseek_with_retry(system_prompt, user_prompt, audit_id, temperature)
            return "_(processed via fallback NVIDIA MiniMax because Cloudflare failed: HTTP " + str(e.response.status_code) + ")_\n\n" + result
        except Exception as e2:
            logger.error("NVIDIA fallback also failed: " + type(e2).__name__ + " - " + repr(e2))
            return "[ERROR] OpenRouter failed (" + type(openrouter_error).__name__ + ") AND Cloudflare failed (HTTP " + str(e.response.status_code) + ") AND NVIDIA fallback failed: " + type(e2).__name__ + ": " + repr(e2)
    except httpx.TimeoutException as e:
        logger.error("Cloudflare TimeoutException: " + type(e).__name__ + " - " + repr(e))
        logger.error("Fallback ke NVIDIA MiniMax V4 Pro...")
        try:
            result = await _call_nvidia_deepseek_with_retry(system_prompt, user_prompt, audit_id, temperature)
            return "_(processed via fallback NVIDIA MiniMax because of Cloudflare timeout)_\n\n" + result
        except Exception as e2:
            logger.error("NVIDIA fallback also failed: " + type(e2).__name__ + " - " + repr(e2))
            return "[ERROR] OpenRouter failed (" + type(openrouter_error).__name__ + ") AND Cloudflare timeout AND NVIDIA fallback failed: " + type(e2).__name__ + ": " + repr(e2)
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        logger.error("Cloudflare exception: " + type(e).__name__ + " - " + repr(e) + "\n" + tb)
        logger.error("Fallback ke NVIDIA MiniMax V4 Pro...")
        try:
            result = await _call_nvidia_deepseek_with_retry(system_prompt, user_prompt, audit_id, temperature)
            return "_(processed via fallback NVIDIA MiniMax due to Cloudflare error: " + type(e).__name__ + ")_\n\n" + result
        except Exception as e2:
            logger.error("NVIDIA fallback also failed: " + type(e2).__name__ + " - " + repr(e2))
            return "[ERROR] OpenRouter failed (" + type(openrouter_error).__name__ + ") AND Cloudflare error (" + type(e).__name__ + ") AND NVIDIA fallback failed: " + type(e2).__name__ + ": " + repr(e2)
