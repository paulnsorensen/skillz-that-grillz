# /// script
# requires-python = ">=3.11"
# dependencies = ["fromargs>=0.2,<0.3"]
# ///
from collections import Counter
from pathlib import Path

import fromargs

app = fromargs.App("tags", help="Count Markdown tags.")


@app.command(limit=10)
def counts(directory: Path) -> list[dict[str, str | int]]:
    """Count tag occurrences in Markdown notes."""
    tags = Counter(word for path in directory.glob("*.md") for word in path.read_text().split() if word.startswith("#"))
    return [{"tag": tag, "count": n} for tag, n in sorted(tags.items(), key=lambda item: (-item[1], item[0]))]


if __name__ == "__main__":
    raise SystemExit(app.run())
