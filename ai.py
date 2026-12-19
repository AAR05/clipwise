"""AI backends for Clipwise: Claude, any OpenAI-compatible API (OpenAI, Groq, OpenRouter, Gemini...),
or a local model (Ollama, LM Studio). Only used for fuzzy cases, only on keypress."""
import json
import os
import urllib.error
import urllib.request

CONFIG_PATH = os.path.expanduser("~/.clipwise.json")

# name -> defaults shown in the settings dialog
PRESETS = {
    "Claude (Anthropic)": {"provider": "anthropic", "base_url": "", "model": "claude-opus-5-5"},
    "OpenAI": {"provider": "openai", "base_url": "https://api.openai.com/v1", "model": ""},
    "Google Gemini": {"provider": "openai", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": ""},
    "Groq": {"provider": "openai", "base_url": "https://api.groq.com/openai/v1", "model": ""},
    "OpenRouter": {"provider": "openai", "base_url": "https://openrouter.ai/api/v1", "model": ""},
    "Mistral": {"provider": "openai", "base_url": "https://api.mistral.ai/v1", "model": ""},
    "DeepSeek": {"provider": "openai", "base_url": "https://api.deepseek.com/v1", "model": ""},
    "Together AI": {"provider": "openai", "base_url": "https://api.together.xyz/v1", "model": ""},
    "Other OpenAI-compatible API": {"provider": "openai", "base_url": "", "model": ""},
    # local gateway that forwards to free cloud tiers; the self-hosted server listens on http://localhost:3001/v1 instead
    "FreeLLMAPI (gateway)": {"provider": "openai", "base_url": "http://127.0.0.1:31415/v1", "model": "auto", "gateway": True},
    "Magnitude (local)": {"provider": "openai", "base_url": "http://127.0.0.1:10100/inference/v1",
                          "model": "hf:unsloth/Qwen3.5-4B-GGUF/Qwen3.5-4B-UD-Q4_K_XL.gguf"},
    "Ollama (local)": {"provider": "openai", "base_url": "http://localhost:11434/v1", "model": "qwen2.5:3b"},
    "LM Studio (local)": {"provider": "openai", "base_url": "http://localhost:1234/v1", "model": ""},
}

SYSTEM = ("You are Clipwise, a clipboard assistant. Your answer appears in a small popup next to the user's work: "
          "plain text only, no markdown headings, no preamble, as short as the task allows.")
TASKS = {
    "fix": "Explain this error in one sentence, then give the most likely fix as a command or short code snippet. Max 80 words.",
    "translate": "Translate this into natural English. Output only the translation.",
    "tldr": "Give a TL;DR as exactly 3 bullet points ('• '), max 14 words each.",
    "ping": "Reply with exactly: ok",
}


class AIError(Exception):
    """Message is shown to the user as-is."""


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return {"preset": "Claude (Anthropic)", **PRESETS["Claude (Anthropic)"], "api_key": ""}
    return None


def save_config(cfg):
    # shortcut: key stored in plain JSON in the user's home folder; move to Windows Credential Manager (keyring) before wide release
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def list_models(cfg):
    """Model ids the key/server can use, for the settings dropdown. Raises AIError."""
    if cfg["provider"] == "anthropic":
        import anthropic
        try:
            return [m.id for m in anthropic.Anthropic(api_key=cfg.get("api_key") or None, max_retries=0).models.list()]
        except anthropic.AuthenticationError:
            raise AIError("Claude rejected the API key.")
        except anthropic.APIConnectionError:
            raise AIError("Can't reach Anthropic. Are you online?")
        except anthropic.AnthropicError as e:
            raise AIError(f"Couldn't list models: {type(e).__name__}")
    base = (cfg.get("base_url") or "").rstrip("/")
    headers = {"Authorization": f"Bearer {cfg['api_key']}"} if cfg.get("api_key") else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(base + "/models", headers=headers), timeout=15) as r:
            data = json.load(r).get("data", [])
    except urllib.error.HTTPError as e:
        raise AIError("API key rejected." if e.code in (401, 403) else f"Error {e.code} listing models.")
    except (urllib.error.URLError, OSError, ValueError):
        raise AIError(f"Can't reach {base or 'that URL'}.")
    return sorted(m["id"] for m in data if isinstance(m, dict) and m.get("id"))


def stream(task, text, cfg):
    """Yield answer text chunks. Raises AIError with a human message on any failure."""
    if not cfg:
        raise AIError("Set up AI first: tray icon → AI settings (any API key or a local model).")
    prompt = f"{TASKS[task]}\n\n<clip>\n{text[:60000]}\n</clip>"
    chunks = _anthropic(prompt, cfg) if cfg["provider"] == "anthropic" else _openai(prompt, cfg)
    yield from _strip_think(chunks)


def _anthropic(prompt, cfg):
    import anthropic
    if not (cfg.get("api_key") or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
            or os.path.isdir(os.path.expanduser("~/.config/anthropic"))):  # fail instantly, not after SDK retries
        raise AIError("No Claude key. Add one in tray → AI settings.")
    client = anthropic.Anthropic(api_key=cfg.get("api_key") or None, max_retries=1)
    try:
        with client.beta.messages.stream(
            model=cfg.get("model") or "claude-opus-5-5", max_tokens=2000, system=SYSTEM,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}],
        ) as s:
            yield from s.text_stream
            if s.get_final_message().stop_reason == "refusal":
                raise AIError("Can't help with this one.")
    except anthropic.AuthenticationError:
        raise AIError("Claude rejected the API key. Check tray → AI settings.")
    except anthropic.NotFoundError:
        raise AIError(f"Model '{cfg.get('model')}' not found.")
    except anthropic.APIConnectionError:
        raise AIError("You're offline. Local actions still work.")
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude error {e.status_code}.")


def _openai(prompt, cfg):
    base = (cfg.get("base_url") or "").rstrip("/")
    body = {"model": cfg.get("model") or "default", "stream": True,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    gateway = PRESETS.get(cfg.get("preset"), {}).get("gateway")
    if base.startswith(("http://127.0.0.1", "http://localhost")) and not gateway:
        # Local reasoning models (Qwen 3.5) otherwise think silently for minutes at ~9 tok/s before answering.
        # One switch only: Magnitude 400s if reasoning_effort is also sent. Cloud APIs reject unknown fields, so
        # local models only, not local gateways that forward to the cloud.
        body["chat_template_kwargs"] = {"enable_thinking": False}
    headers = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    req = urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(), headers)
    try:
        resp = urllib.request.urlopen(req, timeout=120)  # local models can take a while to load on first call
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:160]
        raise AIError("API key rejected." if e.code in (401, 403) else f"Error {e.code}: {detail}")
    except TimeoutError:
        raise AIError("The model took too long to answer. It may still be loading, or it's too big for free memory.")
    except (urllib.error.URLError, OSError):
        raise AIError(f"Can't reach {base}. Is Magnitude / Ollama / LM Studio / FreeLLMAPI running?")
    with resp:
        for raw in resp:  # server-sent events: "data: {...}" lines
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                choice = json.loads(data)["choices"][0]
            except (ValueError, KeyError, IndexError):
                continue
            piece = (choice.get("delta") or {}).get("content")
            if piece:
                yield piece


def _strip_think(chunks):
    """Small reasoning models (Qwen3, DeepSeek-R1 distills) stream <think>...</think> first; hide it."""
    buf, thinking = "", False
    for c in chunks:
        buf += c
        while True:
            if thinking:
                end = buf.find("</think>")
                if end < 0:
                    buf = buf[-8:]  # keep a tail in case the closing tag is split across chunks
                    break
                buf, thinking = buf[end + 8:].lstrip(), False
            else:
                start = buf.find("<think>")
                if start < 0:
                    safe = len(buf) - 7 if "<" in buf[-7:] else len(buf)  # hold back a possibly split tag
                    if safe > 0:
                        yield buf[:safe]
                        buf = buf[safe:]
                    break
                if start:
                    yield buf[:start]
                buf, thinking = buf[start + 7:], True
    if buf and not thinking:
        yield buf
