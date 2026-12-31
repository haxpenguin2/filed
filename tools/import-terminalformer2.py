#!/usr/bin/env python3
"""Rebuild filed/arcade/terminalformer2/levels.js from a TerminalFormer2 checkout.

    git clone https://github.com/haxpenguin2/TerminalFormer2
    python3 tools/import-terminalformer2.py TerminalFormer2 filed/arcade/terminalformer2/levels.js

Reads campaignlevels/levelN.txt (same format game.py reads: the map, then __METADATA__ and JSON) and writes
them as one JavaScript file for the browser port.  The game's own code is not touched.
"""
import json
import re
import sys
from pathlib import Path


def main(repo, out):
    folder = Path(repo) / "campaignlevels"
    files = sorted(folder.glob("level*.txt"), key=lambda p: int(re.search(r"(\d+)", p.stem).group(1)))
    if not files:
        sys.exit("no campaignlevels/level*.txt found in %s" % repo)
    levels = []
    for path in files:
        text = path.read_bytes().decode("utf-8", "replace")
        parts = text.split("__METADATA__")
        rows = [line.rstrip("\r\n") for line in parts[0].strip().split("\n") if line != ""]
        width = max(len(r) for r in rows)
        meta = {}
        if len(parts) > 1:
            try:
                data = json.loads(parts[1])
                if isinstance(data, dict):
                    meta = data
            except ValueError:
                pass
        levels.append({"n": len(levels) + 1, "title": str(meta.get("title", path.stem)).replace('"', ""),
                       "rows": [r.ljust(width) for r in rows], "platforms": meta.get("platforms", []),
                       "overrides": meta.get("block_overrides", {})})
    Path(out).write_text("window.TF2_LEVELS = " + json.dumps(levels, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    print("wrote %d levels to %s" % (len(levels), out))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
