"""Atlas: a read-only map of the shared Filed tree.

``build_atlas`` walks a directory the same way the file browser does (dot-files and symbolic links are never
included, and files in ``hidden`` are skipped so a viewer never sees private chat files they cannot open) and returns
one JSON-ready dict:

* ``root``   a size-pruned folder tree for the treemap and sunburst views. Only the biggest folders are expanded
             (``NODE_BUDGET`` nodes in total, at most ``MAX_CHILDREN`` per folder); everything else is rolled into
             "+N smaller" nodes, so the payload stays small however big the drive is.
* ``stats``  totals computed from every file scanned: bytes and file counts per file type, the most common
             extensions (by size and by count), per-hour "added" buckets for the upload charts, per-month totals for
             both the added and the modified date, the biggest files, the newest files and the busiest folders.

Every file has an *added* time: when it landed on this server (birth time where the platform reports it, otherwise
the inode change time). A copied or restored file keeps the modified date it had on its old drive, which is why the
modified date alone can claim a file from years before Filed existed. ``FILED_ATLAS_DATES=modified`` goes back to
the old behaviour.

Nothing here writes to disk, follows links or reads file contents.
"""

import heapq
import os
import stat
import time
from datetime import datetime, timezone

CATEGORIES = ("video", "audio", "image", "document", "code", "archive", "data", "other")

_EXTENSIONS = {
    "video": "mp4 mkv mov avi webm m4v wmv flv mpg mpeg ts m2ts 3gp ogv",
    "audio": "mp3 wav flac ogg oga m4a aac opus wma aiff mid midi",
    "image": "jpg jpeg png gif webp bmp svg tif tiff heic heif avif ico raw cr2 nef psd xcf",
    "document": "pdf doc docx odt rtf txt md epub mobi azw3 ppt pptx odp xls xlsx ods csv tsv pages key numbers tex",
    "code": "py js mjs ts tsx jsx c h cpp hpp cc cs go rs java kt swift rb php sh bash zsh lua html htm css scss json "
            "yml yaml toml xml sql bat ps1 pl r",
    "archive": "zip rar 7z tar gz tgz bz2 xz zst iso img dmg cab jar apk deb rpm",
    "data": "db sqlite sqlite3 bin dat log sav cfg ini conf bak tmp cache pak wad dll so dylib exe msi",
}
EXTENSION_CATEGORY = {ext: name for name, words in _EXTENSIONS.items() for ext in words.split()}

MAX_FILES = 400000        # stop scanning after this many files (the result is marked truncated)
MAX_SECONDS = 12.0        # ...or after this long
MAX_DEPTH = 40            # folders nested deeper than this are not entered
NODE_BUDGET = 6000        # tree nodes sent to the browser
MAX_CHILDREN = 40         # children kept per expanded folder before the rest are rolled up
BIGGEST_FILES = 25
TOP_EXTENSIONS = 14
EARLIEST = 315532800      # 1980-01-01: older timestamps are clamped so a bad mtime cannot stretch the timeline
MAX_HOURS = 6000          # distinct "added" hours sent to the browser (~250 days); older files are folded into "older"
BUSIEST_FOLDERS = 12
NEWEST_FILES = 15


def added_time(info):
    """When a file arrived on this drive: birth time if known, else the inode change time (a copy or upload sets it
    to now whatever modified date the file carries). ``FILED_ATLAS_DATES=modified`` uses the modified date instead."""
    if os.environ.get("FILED_ATLAS_DATES", "").strip().casefold() == "modified":
        return info.st_mtime
    born = getattr(info, "st_birthtime", 0) or 0
    return born if born > EARLIEST else info.st_ctime


def category_for(name):
    """File-type bucket for a filename, by extension."""
    ext = os.path.splitext(name)[1].lstrip(".").casefold()
    return EXTENSION_CATEGORY.get(ext, "other")


class _Folder:
    __slots__ = ("name", "size", "files", "newest", "folders", "leaves", "by_type")

    def __init__(self, name):
        self.name = name
        self.size = 0
        self.files = 0
        self.newest = 0
        self.folders = []
        self.leaves = []          # (name, size, added, category index, modified)
        self.by_type = [0] * len(CATEGORIES)


class _Scan:
    def __init__(self, hidden, deadline, file_limit):
        self.hidden = hidden or frozenset()
        self.deadline = deadline
        self.file_limit = file_limit
        self.files = 0
        self.folders = 0
        self.bytes = 0
        self.depth = 0
        self.truncated = False
        self.types = [[0, 0] for _ in CATEGORIES]
        self.exts = {}
        self.months = {}           # added month -> [bytes, files]
        self.mod_months = {}       # modified month -> [bytes, files]
        self.hours = {}            # (added epoch hour, category index) -> [bytes, files]
        self.biggest = []          # min-heap of (size, path, added)
        self.recent = []           # min-heap of (added, path, size)
        self.busiest = []          # min-heap of (direct files, path, direct bytes)
        self.oldest = None         # (added, path)
        self.newest = None


def _month_key(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m")


def _walk(path, relative, name, depth, scan):
    folder = _Folder(name)
    scan.folders += 1
    scan.depth = max(scan.depth, depth)
    if depth >= MAX_DEPTH:
        return folder
    try:
        entries = list(os.scandir(path))
    except OSError:
        return folder
    now = time.time() + 366 * 86400
    for entry in entries:
        if scan.truncated:
            break
        entry_name = entry.name
        if entry_name.startswith("."):
            continue
        try:
            if entry.is_symlink():
                continue
            child_relative = entry_name if not relative else relative + "/" + entry_name
            if entry.is_dir(follow_symlinks=False):
                if scan.files >= scan.file_limit or time.monotonic() > scan.deadline:
                    scan.truncated = True
                    break
                child = _walk(entry.path, child_relative, entry_name, depth + 1, scan)
                folder.folders.append(child)
                folder.size += child.size
                folder.files += child.files
                folder.newest = max(folder.newest, child.newest)
                for index, amount in enumerate(child.by_type):
                    folder.by_type[index] += amount
                continue
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or child_relative in scan.hidden:
            continue
        if scan.files >= scan.file_limit or (scan.files % 512 == 0 and time.monotonic() > scan.deadline):
            scan.truncated = True
            break
        size = int(info.st_size)
        mtime = int(min(max(info.st_mtime, EARLIEST), now))
        added = int(min(max(added_time(info), EARLIEST), now))
        index = CATEGORIES.index(category_for(entry_name))
        scan.files += 1
        scan.bytes += size
        scan.types[index][0] += size
        scan.types[index][1] += 1
        ext = os.path.splitext(entry_name)[1].lstrip(".").casefold() or "(none)"
        slot = scan.exts.setdefault(ext[:16], [0, 0])
        slot[0] += size
        slot[1] += 1
        for table, stamp in ((scan.months, added), (scan.mod_months, mtime)):
            month = table.setdefault(_month_key(stamp), [0, 0])
            month[0] += size
            month[1] += 1
        slot = scan.hours.setdefault((added // 3600, index), [0, 0])
        slot[0] += size
        slot[1] += 1
        if len(scan.biggest) < BIGGEST_FILES:
            heapq.heappush(scan.biggest, (size, child_relative, added))
        elif size > scan.biggest[0][0]:
            heapq.heapreplace(scan.biggest, (size, child_relative, added))
        if len(scan.recent) < NEWEST_FILES:
            heapq.heappush(scan.recent, (added, child_relative, size))
        elif added > scan.recent[0][0]:
            heapq.heapreplace(scan.recent, (added, child_relative, size))
        if scan.oldest is None or added < scan.oldest[0]:
            scan.oldest = (added, child_relative)
        if scan.newest is None or added > scan.newest[0]:
            scan.newest = (added, child_relative)
        folder.size += size
        folder.files += 1
        folder.newest = max(folder.newest, added)
        folder.by_type[index] += size
        folder.leaves.append((entry_name, size, added, index, mtime))
    if folder.leaves:
        direct = (len(folder.leaves), relative or "", sum(leaf[1] for leaf in folder.leaves))
        if len(scan.busiest) < BUSIEST_FOLDERS:
            heapq.heappush(scan.busiest, direct)
        elif direct[0] > scan.busiest[0][0]:
            heapq.heapreplace(scan.busiest, direct)
    return folder


def _dominant(by_type):
    best = max(range(len(by_type)), key=lambda i: by_type[i])
    return best if by_type[best] > 0 else len(CATEGORIES) - 1


def _folder_node(folder, expanded):
    node = {"n": folder.name, "s": folder.size, "f": folder.files, "m": folder.newest, "t": _dominant(folder.by_type)}
    if expanded:
        node["c"] = []
    return node


def _prune(root):
    """Turn the scanned tree into the compact node tree, expanding the biggest folders first.

    "Biggest" is judged by both measures at once (a node's share of all bytes or of all files, whichever is larger),
    so a folder of thousands of tiny files is expanded as eagerly as a folder with a few huge ones. Every node keeps
    its true size ``s`` and file count ``f``, so the browser can size blocks by either."""
    total_size = max(1, root.size)
    total_files = max(1, root.files)

    def score(size, files):
        return max(size / total_size, files / total_files)

    root_node = _folder_node(root, True)
    queue = [(-1.0, 0, root, root_node)]
    serial = 1
    budget = NODE_BUDGET
    while queue and budget > 0:
        _, _, folder, node = heapq.heappop(queue)
        candidates = [(score(sub.size, sub.files), 0, sub) for sub in folder.folders if sub.files > 0]
        candidates += [(score(leaf[1], 1), 1, leaf) for leaf in folder.leaves]
        candidates.sort(key=lambda item: -item[0])
        keep, rest = candidates[:MAX_CHILDREN], candidates[MAX_CHILDREN:]
        if rest:  # leave room for the "+N smaller" node inside MAX_CHILDREN
            keep, rest = candidates[:MAX_CHILDREN - 1], candidates[MAX_CHILDREN - 1:]
        for rank, is_leaf, item in keep:
            if budget <= 0:
                rest.append((rank, is_leaf, item))
                continue
            budget -= 1
            if is_leaf:
                node["c"].append({"n": item[0], "s": item[1], "m": item[2], "t": item[3], "d": int(item[4])})
            else:
                child_node = _folder_node(item, True)
                node["c"].append(child_node)
                heapq.heappush(queue, (-rank, serial, item, child_node))
                serial += 1
        if rest:
            by_type = [0] * len(CATEGORIES)
            total_rest_files = 0
            total_rest_size = 0
            newest = 0
            for rank, is_leaf, item in rest:
                if is_leaf:
                    by_type[item[3]] += item[1]
                    total_rest_files += 1
                    total_rest_size += item[1]
                    newest = max(newest, item[2])
                else:
                    for index, amount in enumerate(item.by_type):
                        by_type[index] += amount
                    total_rest_files += item.files
                    total_rest_size += item.size
                    newest = max(newest, item.newest)
            node["c"].append({"n": "+%d smaller" % len(rest), "s": total_rest_size, "f": total_rest_files,
                              "m": newest, "t": _dominant(by_type), "o": 1})
    _strip_unexpanded(root_node)
    return root_node


def _strip_unexpanded(node):
    """Folders that were never expanded have an empty child list; drop it so the browser treats them as leaves."""
    stack = [node]
    while stack:
        current = stack.pop()
        children = current.get("c")
        if children is None:
            continue
        if not children:
            del current["c"]
            continue
        stack.extend(children)


def _hour_rows(hours):
    """[epoch_hour, category index, bytes, files] rows for the newest MAX_HOURS distinct hours, plus the totals of
    everything older so cumulative charts still start from the right place."""
    distinct = sorted({key[0] for key in hours})
    cutoff = distinct[-MAX_HOURS] if len(distinct) > MAX_HOURS else None
    rows = []
    older = [0, 0]
    for (hour, index), (size, files) in sorted(hours.items()):
        if cutoff is not None and hour < cutoff:
            older[0] += size
            older[1] += files
        else:
            rows.append([hour, index, size, files])
    return rows, older


def build_atlas(directory, hidden=None, max_seconds=MAX_SECONDS, max_files=MAX_FILES):
    """Scan ``directory`` and return the Atlas payload (see the module docstring)."""
    started = time.monotonic()
    scan = _Scan(hidden, started + max_seconds, max_files)
    root = _walk(str(directory), "", "", 0, scan)
    root_node = _prune(root)
    biggest = sorted(scan.biggest, key=lambda item: (-item[0], item[1]))
    recent = sorted(scan.recent, key=lambda item: (-item[0], item[1]))
    busiest = sorted(scan.busiest, key=lambda item: (-item[0], item[1]))
    months = sorted(([key, value[0], value[1]] for key, value in scan.months.items()), key=lambda item: item[0])
    mod_months = sorted(([key, value[0], value[1]] for key, value in scan.mod_months.items()), key=lambda item: item[0])
    ext_rows = [[key, value[0], value[1]] for key, value in scan.exts.items()]
    by_size = sorted(ext_rows, key=lambda item: (-item[1], item[0]))[:TOP_EXTENSIONS]
    by_count = sorted(ext_rows, key=lambda item: (-item[2], item[0]))[:TOP_EXTENSIONS]
    extensions = list(by_size) + [row for row in by_count if row not in by_size]
    hour_rows, older = _hour_rows(scan.hours)
    return {
        "ok": True,
        "generated": int(time.time()),
        "scan_ms": int((time.monotonic() - started) * 1000),
        "truncated": scan.truncated,
        "date_source": "modified" if os.environ.get("FILED_ATLAS_DATES", "").strip().casefold() == "modified" else "added",
        "categories": list(CATEGORIES),
        "root": root_node,
        "stats": {
            "bytes": scan.bytes,
            "files": scan.files,
            "folders": max(0, scan.folders - 1),
            "depth": scan.depth,
            "types": {name: scan.types[index] for index, name in enumerate(CATEGORIES)},
            "extensions": extensions,
            "months": months,
            "modified_months": mod_months,
            "hours": hour_rows,
            "older": older,
            "biggest": [[path, size, added] for size, path, added in biggest],
            "recent": [[path, size, added] for added, path, size in recent],
            "busiest": [[path or "", files, size] for files, path, size in busiest],
            "oldest": list(scan.oldest) if scan.oldest else None,
            "newest": list(scan.newest) if scan.newest else None,
        },
    }
