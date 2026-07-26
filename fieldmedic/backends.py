"""Model socket: the single point where fieldmedic touches a model."""

import os
from abc import ABC, abstractmethod

import anthropic

# Team decision: Sonnet 5 everywhere for cost efficiency ($3/$15 per MTok vs
# Opus $5/$25). Override per-run with FIELDMEDIC_MODEL if a change needs more.
MODEL = os.environ.get("FIELDMEDIC_MODEL", "claude-sonnet-5")

# Effort controls thinking depth / token spend. "medium" is the cost sweet
# spot for routine fixes; raise to "high"/"xhigh" for hard changes.
EFFORT = os.environ.get("FIELDMEDIC_EFFORT", "medium")


class ModelBackend(ABC):
    @abstractmethod
    def run(self, system: str, task: str, tools: list) -> str: ...


class ClaudeBackend(ModelBackend):
    def __init__(self):
        self.client = anthropic.Anthropic()

    def run(self, system: str, task: str, tools: list) -> str:
        runner = self.client.beta.messages.tool_runner(
            model=MODEL,
            max_tokens=16000,
            thinking={"type": "adaptive"},
            output_config={"effort": EFFORT},
            system=system,
            tools=tools,
            messages=[{"role": "user", "content": task}],
        )
        last_message = None
        for message in runner:
            last_message = message
            for block in message.content:
                if block.type == "tool_use" and block.name != "ask_user":
                    summary = str(block.input)
                    if len(summary) > 120:
                        summary = summary[:120] + "..."
                    print(f"  [tool] {block.name} {summary}")
        if last_message is None:
            return ""
        return "".join(b.text for b in last_message.content if b.type == "text")


def get_backend() -> ModelBackend:
    return ClaudeBackend()
