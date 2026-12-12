import argparse
import json
from collections import Counter
from pathlib import Path
from typing import cast

parser = argparse.ArgumentParser()
_ = parser.add_argument("command", choices=["counts"])
_ = parser.add_argument("directory", type=Path)
directory = cast(Path, vars(parser.parse_args())["directory"])
tags = Counter(word for path in directory.glob("*.md") for word in path.read_text().split() if word.startswith("#"))
print(json.dumps([{"tag": tag, "count": n} for tag, n in sorted(tags.items(), key=lambda item: (-item[1], item[0]))]))
