"""The answer without a single surrounding Markdown code fence.

The model sometimes wraps its JSON answer in a code fence (optionally with a
language tag: ```json). The fence is formatting, not content: this function
removes the opening line and the matching closing line, and nothing else. A
line between them is content even when it begins with a fence marker, because
a valid JSON line starts with a brace, a bracket or a quote — never a fence.
An unfenced answer is returned unchanged.
"""

from __future__ import annotations


def strip_code_fence(answer: str) -> str:
    """The answer with its outer code fence removed, if it has one."""
    fence = "```"
    text = answer.strip()
    lines = text.splitlines()
    if not lines or not lines[0].strip().startswith(fence):
        return text
    lines = lines[1:]  # the opening fence
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines.pop()
    if lines and lines[-1].strip().startswith(fence):
        lines = lines[:-1]  # the closing fence
    return "\n".join(lines).strip()
