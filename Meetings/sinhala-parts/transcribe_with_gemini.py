"""Transcribe the meeting parts in this folder to Sinhala with the Gemini API.

Usage:
  python transcribe_with_gemini.py KEY_FILE --list-models
  python transcribe_with_gemini.py KEY_FILE --model MODEL_NAME

KEY_FILE is a text file that contains only the Gemini API key; the key is
never printed. Each part's result is saved as partNN_....txt, and parts that
already have a result are skipped, so the script can be rerun after an
interruption. All parts are then combined into one transcript whose
timestamps are shifted to the real meeting time.
"""
import argparse
import base64
import json
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Try IPv4 addresses before IPv6: on networks with broken IPv6, Python otherwise
# waits on each IPv6 address in turn and the request appears to hang.
_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **k: sorted(_getaddrinfo(*a, **k), key=lambda r: r[0] != socket.AF_INET)

API = "https://generativelanguage.googleapis.com/v1beta"
HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE.parent / "[SB Internal] - QA Status Update-20261120_150613-Meeting Recording - Sinhala.txt"

PROMPT = """This audio is Part {n} of {total} of {context}. People speak Sinhala mixed with English technical words.

Transcribe it word for word in Sinhala script.
- Keep English words in English as spoken (for example: test case, ticket, UI, flow, deploy, UAT, OTP, bug).
- Start each new speaker turn on a new line with a timestamp [mm:ss] measured from the start of this audio, and a label: Speaker 1, Speaker 2, and so on.
- Do not translate, summarise, correct or skip anything. Include the whole audio, from start to end.
- If a word cannot be heard clearly, write [අපැහැදිලි] instead of guessing.
- Output only the transcript, with no introduction or closing remarks."""


TRIES = 5  # attempts per request; set with --tries


def call(key, method, path, body=None, timeout=900):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    for attempt in range(TRIES):
        req = urllib.request.Request(
            f"{API}/{path}", data=data, method=method,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", errors="replace")[:600]
            if e.code == 429 and ("per day" in msg.lower() or "perday" in msg.lower()):
                sys.exit(f"Daily free-tier limit reached; rerun tomorrow or enable billing. {msg}")
            if e.code in (429, 500, 502, 503, 504) and attempt < TRIES - 1:
                wait = 30 * (attempt + 1)
                print(f"  HTTP {e.code}; retrying in {wait}s. {msg[:200]}", flush=True)
                time.sleep(wait)
                continue
            sys.exit(f"HTTP {e.code}: {msg}")
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < TRIES - 1:
                print(f"  network error ({e}); retrying in 30s", flush=True)
                time.sleep(30)
                continue
            raise


def list_models(key):
    token = ""
    while True:
        page = call(key, "GET", f"models?pageSize=1000{'&pageToken=' + token if token else ''}")
        for m in page.get("models", []):
            if "generateContent" in m.get("supportedGenerationMethods", []):
                print(m["name"].removeprefix("models/"), "|", m.get("displayName", ""))
        token = page.get("nextPageToken")
        if not token:
            break


def shift_timestamps(text, offset_s):
    def repl(m):
        secs = 0
        for p in m.group(1).split(":"):
            secs = secs * 60 + int(p)
        secs += offset_s
        return f"[{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}]"
    return re.sub(r"\[(\d{1,2}(?::\d{2}){1,2})\]", repl, text)


def normalize(text):
    """Bring the layouts Gemini sometimes uses into one: '[mm:ss] Speaker N: text'."""
    # "00:00 - 00:36 | Speaker 1 | text"  ->  "[00:00] Speaker 1: text"
    text = re.sub(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*-\s*\d{1,2}:\d{2}(?::\d{2})?\s*\|\s*([^|\n]+?)\s*\|\s*",
                  r"[\1] \2: ", text, flags=re.M)
    # "00:00 Speaker 1: text" (no brackets)  ->  "[00:00] Speaker 1: text"
    text = re.sub(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s+(Speaker \d+)\s*:\s*", r"[\1] \2: ", text, flags=re.M)
    # "Speaker 1 [00:00]: text"  ->  "[00:00] Speaker 1: text"
    text = re.sub(r"^\s*(Speaker \d+)\s*(\[\d{1,2}:\d{2}(?::\d{2})?\])\s*:?\s*", r"\2 \1: ", text, flags=re.M)
    # "[00:00]" alone on a line, speaker on the next line  ->  one line
    text = re.sub(r"^(\[\d{1,2}:\d{2}(?::\d{2})?\])[ \t]*\n(?=\S)", r"\1 ", text, flags=re.M)
    return "\n\n".join(line.strip() for line in text.splitlines() if line.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("key_file")
    ap.add_argument("--model")
    ap.add_argument("--list-models", action="store_true")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--parts", default=str(HERE), help="folder with part*_starts_*.mp3 files")
    ap.add_argument("--context", default="an internal QA status meeting at a Sri Lankan software company",
                    help="what the recording is, used in the prompt")
    ap.add_argument("--tries", type=int, default=5,
                    help="attempts per part when the server is busy (each one may count toward the daily quota)")
    args = ap.parse_args()
    global TRIES
    TRIES = max(1, args.tries)

    key = Path(args.key_file).read_text(encoding="utf-8-sig").strip()
    if not key:
        sys.exit("The key file is empty.")
    if args.list_models:
        list_models(key)
        return
    if not args.model:
        sys.exit("Pass --model (run with --list-models to see the choices).")

    parts_dir = Path(args.parts)
    parts = sorted(parts_dir.glob("part*_starts_*.mp3"))
    if not parts:
        sys.exit(f"No part*_starts_*.mp3 files in {parts_dir}")

    for i, mp3 in enumerate(parts, 1):
        result = mp3.with_suffix(".txt")
        if result.exists() and result.stat().st_size > 0:
            print(f"part {i}/{len(parts)}: already done, skipping", flush=True)
            continue
        print(f"part {i}/{len(parts)}: sending {mp3.name} ...", flush=True)
        body = {
            "contents": [{"parts": [
                {"text": PROMPT.format(n=i, total=len(parts), context=args.context)},
                {"inline_data": {"mime_type": "audio/mp3",
                                 "data": base64.b64encode(mp3.read_bytes()).decode("ascii")}},
            ]}],
            "generationConfig": {"temperature": 0},
        }
        t0 = time.time()
        resp = call(key, "POST", f"models/{args.model}:generateContent", body)
        cands = resp.get("candidates") or [{}]
        cand = cands[0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", [])
                       if not p.get("thought"))
        finish = cand.get("finishReason")
        if not text.strip():
            print(f"  NO TEXT (finishReason={finish}, feedback={resp.get('promptFeedback')}); "
                  "will retry this part on the next run", flush=True)
            continue
        result.write_text(text, encoding="utf-8")
        lines = sum(1 for line in text.splitlines() if line.strip())
        stamps = re.findall(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]", text)
        last = stamps[-1] if stamps else "none"
        print(f"  done in {time.time() - t0:.0f}s: {lines} lines, last timestamp [{last}], "
              f"finishReason={finish}", flush=True)
        if finish != "STOP":
            print("  WARNING: the answer may be cut off before the end of this part", flush=True)

    out = []
    missing = []
    for i, mp3 in enumerate(parts, 1):
        h, m = map(int, re.search(r"starts_(\d+)h(\d+)m", mp3.name).groups())
        result = mp3.with_suffix(".txt")
        if not result.exists():
            missing.append(i)
            continue
        out.append(f"===== Part {i} of {len(parts)} (from {h}:{m:02d}:00) =====")
        out.append(shift_timestamps(normalize(result.read_text(encoding="utf-8")), (h * 60 + m) * 60))
        out.append("")
    Path(args.out).write_text("\n".join(out), encoding="utf-8")
    print(f"\nCombined transcript: {args.out}")
    if missing:
        print(f"Missing parts (rerun the same command to retry): {missing}")


if __name__ == "__main__":
    main()
