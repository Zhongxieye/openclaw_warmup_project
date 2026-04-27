from __future__ import annotations

from pathlib import Path


def append_memory_items(memory_file: str | Path, items: list[str], source_tag: str = "warmup") -> None:
    path = Path(memory_file)
    path.parent.mkdir(parents=True, exist_ok=True)

    existing = path.read_text(encoding="utf-8") if path.exists() else "# Long-term Memory\n\n"
    lines = [existing.rstrip(), "", f"## Imported from {source_tag}"]
    for item in items:
        lines.append(f"- {item}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
