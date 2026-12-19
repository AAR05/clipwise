"""Run: python test_detect.py  — accuracy on positives, silence on negatives, and the latency budget."""
import time
import detect as engine
from detect import detect, warm_dates

engine.CUSTOM_PATH = "nonexistent.toml"  # built-ins only: the user's own rules must not change these results

POSITIVE = [  # text -> expected kind
    ("EE123456789IN", "Parcel"), ("1Z999AA10123456784", "Parcel"),
    ("98765 43210", "Phone"), ("+1 (415) 555-0132", "Phone"),
    ("priya.s@example.com", "Email"),
    ("$49.99", "Money"), ("€1,200", "Money"), ("₹2.5 lakh", "Money"), ("300 USD", "Money"),
    ("180 lbs", "Units"), ("5 ft 11 in", "Units"), ("350°F", "Units"), ("42 km", "Units"),
    ("1299*3 + 18%", "Math"), ("(450+320)/3", "Math"),
    ("Dentist next Friday at 4:30pm", "Event"), ("Team dinner Dec 24 7pm", "Event"),
    ("Flat 402, Lotus Tower, 12th Main Road, Indiranagar, Bengaluru 560038", "Address"),
    ("1600 Amphitheatre Parkway, Mountain View, CA 94043", "Address"),
    ("Traceback (most recent call last):\n  File \"a.py\", line 1\nKeyError: 'id'", "Error"),
    ("'git' is not recognized as an internal or external command", "Error"),
    ("明天下午三点在公司开会", "Foreign text"), ("कल सुबह दस बजे मिलते हैं", "Foreign text"),
    ("lorem ipsum dolor sit amet " * 40, "Long read"),
]

NEGATIVE = [  # must stay silent: a card here is noise
    "hello", "Thanks, sounds good!", "https://github.com/AAR05/figgie", "def main():",
    "Tr0ub4dor&3xyz", "sk-ant-api03-abcdefghijklmnop", "482913", "2026-12-19",
    "The quick brown fox jumps over the lazy dog.", "const x = a - b;", "v2.3.1",
]

fails = []
for text, want in POSITIVE:
    s = detect(text)
    got = s.kind if s else None
    if got != want:
        fails.append(f"POS  {text[:50]!r}: want {want}, got {got}")
for text in NEGATIVE:
    s = detect(text)
    if s:
        fails.append(f"NEG  {text!r}: should be silent, got {s.kind} ({s.preview})")

warm_dates()
cases = [t for t, _ in POSITIVE] + NEGATIVE
t0 = time.perf_counter()
for _ in range(20):
    for t in cases:
        detect(t)
per_call_ms = (time.perf_counter() - t0) * 1000 / (20 * len(cases))
slowest = 0.0
for t in cases:
    t1 = time.perf_counter(); detect(t); slowest = max(slowest, (time.perf_counter() - t1) * 1000)

print("\n".join(fails) or "all cases pass")
print(f"{len(POSITIVE)} positive, {len(NEGATIVE)} negative | avg {per_call_ms:.2f} ms, slowest {slowest:.1f} ms")
for t, _ in POSITIVE[:4] + POSITIVE[15:19]:
    s = detect(t); print(f"  {s.icon} {s.kind:8} {s.preview[:70]}  ->  {[a.label for a in s.actions]}")
assert detect("Dentist next Friday at 4:30pm").preview.startswith("Dentist ·"), "event title keeps filler words"
assert not fails, f"{len(fails)} failures"
assert slowest < 50, "latency budget blown"
