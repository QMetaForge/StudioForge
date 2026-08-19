"""LLM backends.

  stub        — deterministic offline, no calls
  api         — Anthropic API via SDK ("воткнул токен — работает"); needs
                ANTHROPIC_API_KEY / `ant auth login`
  claude-code — headless `claude -p` sessions: runs on the user's Claude
                subscription, inherits the user's MCP servers; optional
                per-run tool allowlist (e.g. mcp__higgsfield__*)
  codex       — headless `codex exec` sessions on the user's Codex plan
  auto        — claude-code if the CLI exists, else api, else stub

Same BaseLLM interface everywhere, so switching subscription <-> API token
is one flag, nothing else changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import textwrap
import threading
import time
from pathlib import Path

from .context import current_model, current_tools
from .sessions import GlobalSessionSlot


class BaseLLM:
    name = "base"

    def complete(self, system: str, prompt: str) -> str:
        raise NotImplementedError


class ClaudeAPILLM(BaseLLM):
    name = "api"
    MODEL = "claude-opus-5"

    def __init__(self, max_tokens: int = 8000):
        import anthropic  # optional dependency
        self.client = anthropic.Anthropic()
        self.max_tokens = max_tokens
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def complete(self, system: str, prompt: str) -> str:
        response = self.client.messages.create(
            model=current_model.get() or self.MODEL,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        self.usage["input_tokens"] += response.usage.input_tokens
        self.usage["output_tokens"] += response.usage.output_tokens
        if response.stop_reason == "refusal":
            return "REFUSED: model declined this request."
        return "".join(b.text for b in response.content if b.type == "text")


class ClaudeCodeLLM(BaseLLM):
    """One headless Claude Code session per agent call (subscription-billed).

    allowed_tools: Claude Code tool patterns, e.g. ["mcp__higgsfield__*"] —
    the subagent then really calls the user's MCP servers. Empty list (default)
    = pure text generation, no tools.
    """
    name = "claude-code"
    RETRIES = 3

    def __init__(self, model: "str | None" = None,
                 allowed_tools: "list[str] | None" = None,
                 timeout: int = 1800, cwd: "Path | str | None" = None,
                 disallowed_tools: "list[str] | None" = None):
        if not shutil.which("claude"):
            raise FileNotFoundError("claude CLI not found in PATH")
        self.model = model
        self.allowed_tools = allowed_tools or []
        self.timeout = timeout
        # cwd = project home: sessions belong to the project workspace, so
        # visualizers watching that workspace (Pixel Agents) see the agents
        self.cwd = str(cwd) if cwd else None
        self.disallowed_tools = disallowed_tools or []
        self.usage = {"calls": 0, "retries": 0}
        # on_progress(partial_text) — called (throttled) while the model
        # generates; wired by the runner to emit agent.thinking events
        self.on_progress = None
        self.progress_interval = 2.0

    def _attempt(self, system: str, prompt: str) -> "tuple[int, str, str]":
        cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--append-system-prompt", system]
        model = current_model.get() or self.model
        if model:
            cmd += ["--model", model]
        allowed = list(current_tools.get()) or self.allowed_tools
        if allowed:
            cmd += ["--allowedTools", ",".join(allowed)]
        else:
            cmd += ["--tools", ""]  # pure generation: no tool loop
        if self.disallowed_tools:
            cmd += ["--disallowedTools", ",".join(self.disallowed_tools)]
        env = {**os.environ,
               "PATH": f"{Path(__file__).parent.parent / '.venv' / 'bin'}:{os.environ.get('PATH', '')}"}
        # cross-process limit: shared by every project's worker
        with GlobalSessionSlot():
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, cwd=self.cwd, env=env)
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            chunks, result_text, last_emit = [], None, 0.0
            deadline = time.time() + self.timeout
            for line in proc.stdout:
                if time.time() > deadline:
                    proc.kill()
                    return 1, "", "timeout"
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if obj.get("type") == "stream_event":
                    delta = obj.get("event", {}).get("delta", {})
                    if delta.get("type") == "text_delta":
                        chunks.append(delta.get("text", ""))
                        now = time.time()
                        if self.on_progress and now - last_emit > self.progress_interval:
                            last_emit = now
                            self.on_progress("".join(chunks))
                elif obj.get("type") == "result":
                    result_text = obj.get("result")
            proc.wait(timeout=30)
            err = proc.stderr.read()
        final = (result_text if result_text is not None else "".join(chunks)).strip()
        return proc.returncode, final, err

    @staticmethod
    def _is_bogus(out: str) -> bool:
        # headless CLI failure modes that still exit 0
        return not out or (len(out) < 80 and "execution error" in out.lower())

    def complete(self, system: str, prompt: str) -> str:
        last_err = ""
        for attempt in range(1, self.RETRIES + 1):
            rc, out, err = self._attempt(system, prompt)
            self.usage["calls"] += 1
            if rc == 0 and not self._is_bogus(out):
                return out
            last_err = err.strip() or out or f"exit {rc}"
            self.usage["retries"] += 1
            if attempt < self.RETRIES:
                time.sleep(5 * attempt)  # backoff before retry
        raise RuntimeError(f"claude -p failed after {self.RETRIES} attempts: {last_err[-500:]}")


class CodexLLM(BaseLLM):
    """Headless `codex exec` per agent call (Codex subscription)."""
    name = "codex"

    def __init__(self, timeout: int = 1800):
        if not shutil.which("codex"):
            raise FileNotFoundError("codex CLI not found in PATH")
        self.timeout = timeout
        self.usage = {"calls": 0}

    def complete(self, system: str, prompt: str) -> str:
        full = f"{system}\n\n---\n\n{prompt}"
        result = subprocess.run(
            ["codex", "exec", "--skip-git-repo-check", "-"],
            input=full, capture_output=True, text=True, timeout=self.timeout)
        self.usage["calls"] += 1
        if result.returncode != 0:
            raise RuntimeError(f"codex exec failed: {result.stderr[-500:]}")
        return result.stdout.strip()


class StubLLM(BaseLLM):
    """Deterministic offline backend so the pipeline runs without anything."""
    name = "stub"

    def __init__(self):
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def complete(self, system: str, prompt: str) -> str:
        digest = hashlib.sha256((system + prompt).encode()).hexdigest()[:8]
        if "You are the Critic" in system:
            return "VERDICT: APPROVED\nConsistent with upstream artifacts (stub review)."
        if "===FILE:" in prompt:  # files-mode contract requested
            return textwrap.dedent(f"""\
                Stub file output {digest}.
                ===FILE: STUB.md===
                # stub artifact {digest}
                Real files appear here in non-stub mode.
                ===END===
                ===FILE: smoke.test.mjs===
                console.log("stub smoke ok");
                ===END===
                """)
        role_line = system.splitlines()[0] if system else "agent"
        return textwrap.dedent(f"""\
            <!-- stub output {digest} -->
            # {role_line}

            (offline stub; use --llm claude-code / api for real output)

            ## Received context
            {prompt[:400]}
            """)


class LoggingLLM(BaseLLM):
    """Wraps any backend: timings to console + <project>/logs/run.log,
    full system/prompt/response of every call to <project>/logs/calls/NNNN.md."""

    def __init__(self, inner: BaseLLM, log_root: Path, quiet: bool = False):
        self.inner = inner
        self.name = inner.name
        self.quiet = quiet          # True: file only, no console prints
        self.log_root = Path(log_root)
        (self.log_root / "calls").mkdir(parents=True, exist_ok=True)
        self._n = 0
        self._lock = threading.Lock()  # parallel pipelines share this logger

    @property
    def usage(self):
        return self.inner.usage

    def _log(self, line: str) -> None:
        msg = f"[{time.strftime('%H:%M:%S')}] {line}"
        if not self.quiet:
            print(msg, flush=True)
        with self._lock, (self.log_root / "run.log").open("a") as f:
            f.write(msg + "\n")

    def complete(self, system: str, prompt: str) -> str:
        with self._lock:
            self._n += 1
            n = self._n
        role = (system.splitlines()[0][:70] if system else "?")
        self._log(f"llm#{n:03d} ▶ {self.inner.name} | {role} | prompt {len(prompt)} chars")
        start = time.time()
        try:
            out = self.inner.complete(system, prompt)
        except Exception as e:
            self._log(f"llm#{n:03d} ✖ FAILED after {time.time() - start:.0f}s: {e}")
            raise
        elapsed = time.time() - start
        dump = self.log_root / "calls" / f"{n:04d}.md"
        dump.write_text(f"# call {n} | {role} | {elapsed:.0f}s\n\n"
                        f"## system\n\n{system}\n\n## prompt\n\n{prompt}\n\n"
                        f"## response\n\n{out}\n")
        self._log(f"llm#{n:03d} ✔ {elapsed:.0f}s -> {len(out)} chars (logs/calls/{dump.name})")
        return out


def make_llm(backend: str = "auto", **kwargs) -> BaseLLM:
    if backend == "stub":
        return StubLLM()
    if backend == "claude-code":
        return ClaudeCodeLLM(**kwargs)
    if backend == "codex":
        return CodexLLM()
    if backend == "api":
        return ClaudeAPILLM()
    # auto: prefer subscription CLI, then API token, then stub
    for factory in (lambda: ClaudeCodeLLM(**kwargs), ClaudeAPILLM):
        try:
            llm = factory()
            print(f"[llm] backend: {llm.name}")
            return llm
        except Exception:
            continue
    print("[llm] no backend available; falling back to stub")
    return StubLLM()
