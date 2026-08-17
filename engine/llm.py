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
import shutil
import subprocess
import textwrap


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
            model=self.MODEL,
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

    def __init__(self, model: "str | None" = None,
                 allowed_tools: "list[str] | None" = None,
                 timeout: int = 1800):
        if not shutil.which("claude"):
            raise FileNotFoundError("claude CLI not found in PATH")
        self.model = model
        self.allowed_tools = allowed_tools or []
        self.timeout = timeout
        self.usage = {"calls": 0}

    def complete(self, system: str, prompt: str) -> str:
        cmd = ["claude", "-p", "--output-format", "text",
               "--append-system-prompt", system]
        if self.model:
            cmd += ["--model", self.model]
        if self.allowed_tools:
            cmd += ["--allowedTools", ",".join(self.allowed_tools)]
        else:
            cmd += ["--tools", ""]  # pure generation: no tool loop
        result = subprocess.run(cmd, input=prompt, capture_output=True,
                                text=True, timeout=self.timeout)
        self.usage["calls"] += 1
        if result.returncode != 0:
            raise RuntimeError(f"claude -p failed: {result.stderr[-500:]}")
        return result.stdout.strip()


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
