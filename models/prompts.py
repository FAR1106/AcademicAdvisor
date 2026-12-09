"""Prompt wording for the four architectures.

The base model is the reasoning ("thinking") build of Qwen3-4B. It answers most
reliably with short, plainly worded prompts, so these stay brief; facts are checked
after generation instead of being enforced with long rule lists.

The LoRA and Hybrid wording is also used to build the fine-tuning data. If it is
changed, the adapter must be retrained.
"""
from __future__ import annotations

PROMPT_ONLY_SYSTEM = (
    "You are an academic advisor for {institution}. Answer the student's question briefly and directly. "
    "You cannot look up the course catalog, so say when you are not sure instead of guessing."
)

RAG_SYSTEM = (
    "You are an academic advisor for {institution}. Answer the student's question briefly and directly, "
    "using the catalog records in the message. If the records do not contain the answer, say the catalog "
    "does not have that information."
)

LORA_SYSTEM = (
    "You are an academic advisor for {institution}. Answer the student's question briefly and directly "
    "from what you know about the {institution} course catalog. If you do not know, say so."
)

HYBRID_SYSTEM = (
    "You are an academic advisor for {institution}. Answer the student's question briefly and directly, "
    "using the catalog records in the message. The records are the current catalog; if they differ from "
    "what you remember, follow the records. If they do not contain the answer, say the catalog does not "
    "have that information."
)


def grounded_user_message(question: str, records: list[str], not_found: list[str], version_number: int | None,
                          note: str | None = None) -> str:
    """User turn carrying retrieved catalog records followed by the question."""
    label = f"Catalog records (dataset version {version_number}):" if version_number else "Catalog records:"
    lines = [label, ""]
    if records:
        for i, text in enumerate(records, start=1):
            lines.append(f"[{i}] {text}")
            lines.append("")
    else:
        lines += ["No matching records were found.", ""]
    if not_found:
        lines += ["No record exists in the catalog for: " + ", ".join(not_found) + ".", ""]
    if note:
        lines += [note, ""]
    lines.append(f"Question: {question}")
    return "\n".join(lines)
