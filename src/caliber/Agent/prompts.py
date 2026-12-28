"""Versioned system prompts.

Each prompt version is a folder under Prompts/ (for example Prompts/V0/system.md).
The run configuration's PROMPT_VERSION picks the folder; matching ignores case, so
"v0" finds the folder V0. Keeping prompts as files means every iteration is a
readable diff in git.
"""

from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "Prompts"


def load_system_prompt(version: str) -> str:
    for folder in PROMPTS_DIR.iterdir():
        if folder.is_dir() and folder.name.lower() == version.lower():
            return (folder / "system.md").read_text(encoding="utf-8").strip()
    available = sorted(p.name for p in PROMPTS_DIR.iterdir() if p.is_dir())
    raise FileNotFoundError(f"No prompt version {version!r}. Available: {', '.join(available)}")
