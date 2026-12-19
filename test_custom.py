"""Run: python test_custom.py — user-defined actions from a TOML file: matching, templating, safety, reload, errors."""
import os
import tempfile
import time

import detect

tmp = os.path.join(tempfile.mkdtemp(), "actions.toml")
detect.CUSTOM_PATH = tmp


def write(text):
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    write.n = getattr(write, "n", 0) + 1
    t = time.time() + write.n  # force a new mtime even within one clock tick
    os.utime(tmp, (t, t))


# the shipped example must load and work as documented
write(open("actions.example.toml", encoding="utf-8").read())
s = detect.detect("6E 2134")
assert s and s.kind == "Flight" and s.preview == "Flight 6E 2134", s
assert s.actions[0].payload == "https://www.google.com/search?q=6E2134+flight+status", s.actions[0].payload
assert detect.detect("B0CHX1W1XY").actions[0].payload == "https://www.amazon.in/dp/B0CHX1W1XY"
assert detect.looks_secret("AAR05/clipwise#12"), "precondition: this id is password-shaped"
s = detect.detect("AAR05/clipwise#12")  # only reachable because user rules run before the secret guard
assert s and s.actions[0].payload == "https://github.com/AAR05/clipwise/issues/12" and s.actions[1].kind == "copy", s
assert detect.detect("UTF-8") is None, "example rules must not fire on ordinary words"
assert detect.detect("taking 6E 2134 tomorrow") is None, "rules match the whole clip only"
assert detect.detect("$49.99").kind == "Money", "built-ins still work when no rule matches"

# values are URL-encoded, so a clip can't smuggle a new host or query into the link
write("""[[rule]]
name = "Lookup"
match = 'find (.+)'
actions = [{ label = "Search", open = "https://example.com/search?q={1}" }]
""")
assert detect.detect("find a&b=c @evil.com?x").actions[0].payload == \
    "https://example.com/search?q=a%26b%3Dc%20%40evil.com%3Fx"

# broken files never crash: no rules, a human message, and built-ins keep working
for bad, want in [('[[rule]]\nname = "X"\nmatch = "(unclosed"\nactions = [{ label = "a", copy = "b" }]', "bad pattern"),
                  ('[[rule]]\nname = "X"\nmatch = "x"\nactions = [{ label = "a", open = "file:///C:/Windows/calc.exe" }]', "'open' must start"),
                  ('[[rule]]\nname = "X"\nmatch = "x"\nactions = [{ label = "a", open = "https://a", copy = "b" }]', "exactly one"),
                  ('[[rule]]\nname = "X"\nactions = [{ label = "a", copy = "b" }]', "missing 'match'"),
                  ('[[rule]\nthis is not toml', "")]:
    write(bad)
    assert detect.detect("x") is None and detect.detect("$5").kind == "Money"
    assert detect.CUSTOM["error"] and want in detect.CUSTOM["error"], detect.CUSTOM["error"]

os.remove(tmp)
detect.detect("x")
assert detect.CUSTOM["error"] is None and detect.CUSTOM["rules"] == [], "deleting the file clears rules and errors"
print("custom actions: all checks pass")
