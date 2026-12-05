#!/usr/bin/env python3
"""Pluggable LLM runner. Reads a prompt on stdin, writes the model's final reply to --out.

Usage:  llm.py --out reply.txt [--workdir DIR] [--log FILE] [--timeout SECONDS] [--effort high] < prompt.txt
Exit code 0 only if --out exists and is non-empty.

Backend is chosen with LLM_BACKEND:
  codex    (default) OpenAI Codex CLI in non-interactive mode, using your own `codex login` session.
           Env: CODEX_BIN (default: `codex` on PATH), CODEX_MODEL (optional; empty = CLI default),
                CODEX_EFFORT (default: high). API-key env vars are removed from the child process so the CLI
                uses the signed-in account; set CODEX_KEEP_API_KEYS=1 to keep them.
  command  Any CLI you like. LLM_COMMAND is run through the shell, receives the prompt on stdin and must
           print the reply on stdout. Example: LLM_COMMAND='my-llm --no-tools'
  grok     OPTIONAL, UNTESTED STUB. Calls an OpenAI-compatible chat-completions endpoint with XAI_API_KEY.
           Env: XAI_API_KEY (required), XAI_MODEL (required, no default), XAI_BASE_URL (default https://api.x.ai/v1).
           Check xAI's current docs for model names and pricing; API use is billed per token.
"""
import argparse, json, os, shlex, shutil, subprocess, sys


def run_codex(prompt, a):
    exe = os.environ.get("CODEX_BIN") or shutil.which("codex")
    if not exe:
        sys.exit("llm.py: codex CLI not found (set CODEX_BIN, or choose another LLM_BACKEND)")
    env = dict(os.environ)
    if os.environ.get("CODEX_KEEP_API_KEYS") != "1":
        for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY"):
            env.pop(k, None)
    cmd = [exe, "exec", "--skip-git-repo-check", "--ephemeral", "--color", "never",
           "-C", a.workdir, "-s", "read-only"]
    model = os.environ.get("CODEX_MODEL", "")
    if model:
        cmd += ["-m", model]
    effort = a.effort or os.environ.get("CODEX_EFFORT", "high")
    cmd += ["-c", f'model_reasoning_effort="{effort}"', "-o", a.out, "-"]
    log = open(a.log, "a") if a.log else subprocess.DEVNULL
    try:
        subprocess.run(cmd, input=prompt, text=True, stdout=log, stderr=subprocess.STDOUT,
                       env=env, cwd=a.workdir, timeout=a.timeout)
    except subprocess.TimeoutExpired:
        print("llm.py: codex timed out", file=sys.stderr)


def run_command(prompt, a):
    cmdline = os.environ.get("LLM_COMMAND")
    if not cmdline:
        sys.exit("llm.py: LLM_BACKEND=command needs LLM_COMMAND")
    try:
        r = subprocess.run(cmdline, shell=True, input=prompt, text=True, capture_output=True,
                           timeout=a.timeout, cwd=a.workdir)
    except subprocess.TimeoutExpired:
        print("llm.py: command timed out", file=sys.stderr)
        return
    if r.returncode == 0 and r.stdout.strip():
        open(a.out, "w", encoding="utf-8").write(r.stdout)
    elif a.log:
        open(a.log, "a").write(r.stderr[-2000:])


def run_grok(prompt, a):
    """OPTIONAL / UNTESTED. Uses the OpenAI-compatible /chat/completions shape."""
    import requests
    key = os.environ.get("XAI_API_KEY")
    model = os.environ.get("XAI_MODEL")
    if not key or not model:
        sys.exit("llm.py: LLM_BACKEND=grok needs XAI_API_KEY and XAI_MODEL")
    base = os.environ.get("XAI_BASE_URL", "https://api.x.ai/v1").rstrip("/")
    try:
        r = requests.post(base + "/chat/completions",
                          headers={"Authorization": "Bearer " + key},
                          json={"model": model, "messages": [{"role": "user", "content": prompt}]},
                          timeout=a.timeout)
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
    except Exception as e:  # never print the key
        print("llm.py: grok backend failed:", str(e).replace(key, "***")[:300], file=sys.stderr)
        return
    open(a.out, "w", encoding="utf-8").write(text)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--workdir", default=os.getcwd())
    p.add_argument("--log")
    p.add_argument("--timeout", type=int, default=int(os.environ.get("LLM_TIMEOUT", "1200")))
    p.add_argument("--effort")
    a = p.parse_args()
    prompt = sys.stdin.read()
    if os.path.exists(a.out):
        os.remove(a.out)
    backend = os.environ.get("LLM_BACKEND", "codex")
    {"codex": run_codex, "command": run_command, "grok": run_grok}.get(
        backend, lambda *_: sys.exit(f"llm.py: unknown LLM_BACKEND={backend}"))(prompt, a)
    sys.exit(0 if os.path.exists(a.out) and os.path.getsize(a.out) > 0 else 2)


if __name__ == "__main__":
    main()
