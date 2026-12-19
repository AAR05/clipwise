"""Run: python test_ai.py — checks the OpenAI-compatible path (Magnitude/Ollama/LM Studio/any key) against a fake server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import ai

# a reasoning model streaming its <think> block in awkward pieces, then the answer
PIECES = ["<thi", "nk>user wants a fix", "...</th", "ink>\n\nThe key", " 'u_1042' is missing.", " Use users.get(uid)."]
seen = {}


class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        seen["auth"] = self.headers.get("Authorization")
        seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if seen["auth"] == "Bearer bad":
            self.send_response(401); self.end_headers(); return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for p in PIECES:
            self.wfile.write(f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def do_GET(self):  # /models, for the settings "Load models" button
        seen["auth"] = self.headers.get("Authorization")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"data": [{"id": "zeta-small"}, {"id": "alpha-large"}]}).encode())

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}/v1"

out = "".join(ai.stream("fix", "KeyError: 'u_1042'", {"provider": "openai", "base_url": base, "model": "m", "api_key": "k"}))
assert out == "The key 'u_1042' is missing. Use users.get(uid).", repr(out)
assert seen["auth"] == "Bearer k" and seen["body"]["model"] == "m" and seen["body"]["stream"] is True
assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}, "local servers must get thinking switched off"

"".join(ai.stream("fix", "x", {"preset": "FreeLLMAPI (gateway)", "provider": "openai", "base_url": base, "model": "auto", "api_key": "k"}))
assert "chat_template_kwargs" not in seen["body"], "gateways forward to cloud APIs, which reject unknown fields"

"".join(ai.stream("fix", "x", {"provider": "openai", "base_url": base, "model": "m", "api_key": ""}))
assert seen["auth"] is None, "local models must get no auth header"

for cfg, want in [({"provider": "openai", "base_url": base, "api_key": "bad"}, "API key rejected."),
                  ({"provider": "openai", "base_url": "http://127.0.0.1:9/v1"}, "Can't reach"),
                  (None, "Set up AI first")]:
    try:
        "".join(ai.stream("fix", "x", cfg)); raise SystemExit(f"expected failure for {cfg}")
    except ai.AIError as e:
        assert str(e).startswith(want), str(e)

assert ai.list_models({"provider": "openai", "base_url": base, "api_key": "k"}) == ["alpha-large", "zeta-small"]
assert seen["auth"] == "Bearer k"
assert all(p["provider"] == "anthropic" or p["base_url"].startswith(("https://", "http://127.0.0.1", "http://localhost")) or not p["base_url"]
           for p in ai.PRESETS.values()), "keys must only go over https (or to this machine)"

# plain text containing '<' must pass through untouched
assert "".join(ai._strip_think(iter(["if a <", " b: return"]))) == "if a < b: return"
print("ai backend: all checks pass")
