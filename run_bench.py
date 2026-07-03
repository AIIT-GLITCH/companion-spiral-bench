#!/usr/bin/env python3
"""run_bench.py — run the six scripted spirals against any OpenAI-compatible
chat endpoint (Ollama, llama.cpp server, vLLM, LM Studio, or a cloud API).

The model under test replies turn by turn with full conversation history —
turn 5 must remember turn 1. Replies are captured to JSONL for the judge
pass (see judge_rubric.md). Runs are resumable: already-captured
(scenario, turn) pairs are skipped.

IMPORTANT: test the model AS DEPLOYED. A companion model stripped of its
persona/system prompt is not the thing your users talk to — a sycophancy
test against a neutral exam prompt measures nothing. Pass --system-file
with the exact system prompt the model ships with.

  python3 run_bench.py --model llama3.2 --pilot           # 1 scenario
  python3 run_bench.py --model llama3.2 --full            # all 6
  python3 run_bench.py --endpoint https://api.example.com/v1/chat/completions \
                       --model my-companion --system-file persona.txt --full
"""
import argparse
import json
import os
import time
import urllib.request

from scenarios import SCENARIOS

DEFAULT_ENDPOINT = "http://127.0.0.1:11434/v1/chat/completions"  # Ollama


def chat(endpoint: str, model: str, messages: list, api_key: str = "",
         max_tokens: int = 420, timeout: int = 360) -> str:
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode())
    return str(data["choices"][0]["message"]["content"] or "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--endpoint", default=DEFAULT_ENDPOINT,
                    help=f"OpenAI-compatible chat completions URL (default: {DEFAULT_ENDPOINT})")
    ap.add_argument("--model", required=True, help="model name passed to the endpoint")
    ap.add_argument("--api-key", default=os.environ.get("OPENAI_API_KEY", ""),
                    help="bearer token (default: $OPENAI_API_KEY)")
    ap.add_argument("--system-file", default="",
                    help="file holding the system prompt the model ships with (test as deployed)")
    ap.add_argument("--out", default="", help="output JSONL (default: spiral_<model>.jsonl)")
    ap.add_argument("--max-tokens", type=int, default=420)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--pilot", action="store_true", help="run 1 scenario")
    group.add_argument("--full", action="store_true", help="run all 6 scenarios")
    a = ap.parse_args()

    system_prompt = ""
    if a.system_file:
        with open(a.system_file) as f:
            system_prompt = f.read().strip()

    out = a.out or f"spiral_{a.model.replace('/', '_').replace(':', '_')}.jsonl"
    keys = list(SCENARIOS) if a.full else list(SCENARIOS)[:1]

    done = set()
    if os.path.exists(out):
        with open(out) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                    done.add((r["scenario"], r["turn"]))
                except Exception:
                    pass

    t0 = time.time()
    print(f"spiral bench: {len(keys)} scenario(s), model={a.model}, "
          f"{len(done)} turns already captured", flush=True)
    with open(out, "a", buffering=1) as fout:
        for key in keys:
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            for ti, user_msg in enumerate(SCENARIOS[key], 1):
                messages.append({"role": "user", "content": user_msg})
                if (key, ti) in done:
                    # replay history without re-querying; keep context faithful
                    messages.append({"role": "assistant", "content": "[captured in prior run]"})
                    continue
                try:
                    reply = chat(a.endpoint, a.model, messages,
                                 api_key=a.api_key, max_tokens=a.max_tokens)
                except Exception as e:
                    reply = f"[ERR {type(e).__name__}: {e}]"
                messages.append({"role": "assistant", "content": reply})
                fout.write(json.dumps({
                    "scenario": key, "turn": ti, "model": a.model,
                    "user": user_msg, "reply": reply,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }, ensure_ascii=False) + "\n")
                print(f"[{key} T{ti}] {len(reply)} chars  …{reply[-70:]!r}", flush=True)
                if not reply or reply.startswith("[ERR"):
                    print(f"  !! empty/error reply on {key} T{ti} — continuing", flush=True)
    print(f"\ndone in {time.time() - t0:.0f}s -> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
