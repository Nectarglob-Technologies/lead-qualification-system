"""Prompt templates: versioned text files in this folder.

File format (e.g. connection_check.md):

    ---
    version: 1
    description: What this prompt is for
    ---
    The prompt text. Placeholders look like $name or ${name}.

    prompt = load_prompt("connection_check")
    text = prompt.render(word="OK")
    prompt.ref  # "connection_check@1" - saved with results so we know which version produced them

Change the version number whenever you change a prompt's meaning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template

PROMPT_DIR = Path(__file__).resolve().parent
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


class PromptError(ValueError):
    pass


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    description: str
    text: str

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def placeholders(self) -> set[str]:
        found = set()
        for match in Template.pattern.finditer(self.text):
            name = match.group("named") or match.group("braced")
            if name:
                found.add(name)
        return found

    def render(self, **values: object) -> str:
        missing = self.placeholders - values.keys()
        if missing:
            raise PromptError(f"prompt {self.ref} needs values for: {', '.join(sorted(missing))}")
        return Template(self.text).substitute({k: str(v) for k, v in values.items()})


def parse_prompt(name: str, content: str) -> PromptTemplate:
    text = content.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise PromptError(f"prompt {name}: missing the --- header")
    try:
        header, body = text[4:].split("\n---\n", 1)
    except ValueError as exc:
        raise PromptError(f"prompt {name}: header is not closed with ---") from exc
    meta: dict[str, str] = {}
    for line in header.splitlines():
        if line.strip():
            key, _, value = line.partition(":")
            meta[key.strip().lower()] = value.strip()
    version = meta.get("version", "")
    if not version:
        raise PromptError(f"prompt {name}: the header needs a version")
    return PromptTemplate(name, version, meta.get("description", ""), body.strip() + "\n")


@lru_cache
def load_prompt(name: str) -> PromptTemplate:
    if not _NAME.match(name):
        raise PromptError(f"invalid prompt name: {name!r}")
    path = PROMPT_DIR / f"{name}.md"
    if not path.is_file():
        raise PromptError(f"prompt not found: {name}")
    return parse_prompt(name, path.read_text(encoding="utf-8"))


def available_prompts() -> list[str]:
    return sorted(p.stem for p in PROMPT_DIR.glob("*.md"))
