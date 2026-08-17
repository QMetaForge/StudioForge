"""LLM backends: Claude API (if `anthropic` installed + credentials) or offline stub."""
from __future__ import annotations

import hashlib
import textwrap


class BaseLLM:
    def complete(self, system: str, prompt: str) -> str:
        raise NotImplementedError


class ClaudeLLM(BaseLLM):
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


class StubLLM(BaseLLM):
    """Deterministic offline backend so the pipeline runs without an API key."""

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

            (offline stub; install `anthropic` + set credentials for real output)

            ## Received context
            {prompt[:400]}
            """)


def make_llm(stub: bool) -> BaseLLM:
    if stub:
        return StubLLM()
    try:
        return ClaudeLLM()
    except Exception as e:  # SDK missing or no credentials
        print(f"[warn] Claude unavailable ({e.__class__.__name__}: {e}); falling back to stub")
        return StubLLM()
