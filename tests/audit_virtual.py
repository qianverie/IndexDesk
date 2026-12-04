"""Offline, anonymous inspection of a quiescent verification cache."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from virtual_api import VirtualAPI
from virtual_index import VIEWS, slot


def readonly(path):
    wal = Path(str(path) + "-wal")
    if not path.is_file() or wal.is_file() and wal.stat().st_size:
        raise ValueError("Use a closed, checkpointed verification database")
    return path.as_uri() + "?mode=ro&immutable=1"


def source_class(path):
    parts = [p.lower() for p in Path(path).parts]
    if any(p.startswith(("dist.bak-", "build.bak-")) for p in parts):
        return "构建备份"
    if any(p.startswith(".") for p in parts):
        return "点目录"
    if "resources" in parts and "app" in parts:
        return "软件资源"
    if "libs" in parts:
        return "库目录"
    if "assets" in parts:
        return "资源目录"
    if "documents" in parts:
        return "文档位置"
    return "其他位置"


class Frozen:
    def __init__(self, root):
        self.prefs = readonly(root/"virtual-settings.sqlite3")
        with closing(sqlite3.connect(self.prefs, uri=True)) as prefs:
            active, _ = slot(prefs)
        filename = "virtual-inventory-next.sqlite3" if active else "virtual-inventory.sqlite3"
        self.inventory = readonly(root/filename)
        self.statements = []

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.inventory, uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("ATTACH ? AS prefs", (self.prefs,))
            db.executescript(VIEWS)
            db.execute("BEGIN")
            db.set_trace_callback(self.statements.append)
            yield db


def audit(root, legacy=None):
    frozen = Frozen(root.resolve())
    if legacy:
        namespace = {"__name__":"baseline"}
        exec(compile(legacy.read_bytes(), str(legacy), "exec"), namespace)
        api = namespace["VirtualAPI"]()
    else:
        api = VirtualAPI()
    api._virtual = frozen
    with frozen.database() as db:
        largest = db.execute("SELECT id FROM project ORDER BY total DESC,id LIMIT 1").fetchone()[0]
    word = os.environ["INDEXDESK_MEASURE_WORD"]
    for fn, args in ((api.virtual_items, ({"keyword":word}, 0, 30)), (api.virtual_project, (largest, None, 0, 30))):
        frozen.statements.clear()
        start = time.perf_counter()
        data = fn(*args)["data"]
        print(fn.__name__, data["total"], round(1000*(time.perf_counter()-start), 2))
        with frozen.database() as db:
            for query in list(frozen.statements):
                if "FROM entries e WHERE" in query or "FROM project_distribution" in query:
                    print([r[-1] for r in db.execute("EXPLAIN QUERY PLAN "+query)])
    with frozen.database() as db:
        db.set_trace_callback(None)
        expected = {r[0] for r in db.execute("SELECT path FROM entries WHERE hidden=0 AND instr(lower(path),lower(?))",(word,))}
        pages = [api.virtual_items({"keyword":word}, offset, 30)["data"] for offset in range(0,len(expected)+1,30)]
        paths = [row["path"] for page in pages for row in page["items"]]
        assert len(paths) == len(expected) and set(paths) == expected and all(page["total"] == len(expected) for page in pages)
        print("literalTotal", len(paths), "complete", True)
        print("integrity", db.execute("PRAGMA quick_check").fetchone()[0],
              len(db.execute("PRAGMA foreign_key_check").fetchall()))
        for rank,(path,n) in enumerate(db.execute("""
                SELECT directory,count(*) n FROM item GROUP BY directory ORDER BY n DESC,directory LIMIT 20"""),1):
            print("directory", rank, source_class(path), n)
        for rank,(pid,kind,n) in enumerate(db.execute("SELECT id,kind,total FROM project ORDER BY total DESC,id LIMIT 20"),1):
            classes = Counter(source_class(r[0]) for r in db.execute("SELECT path FROM item WHERE project_id=?",(pid,)))
            print("project",rank,kind,classes.most_common(1)[0][0],n)
    with closing(sqlite3.connect(frozen.inventory, uri=True)) as src, closing(sqlite3.connect(":memory:")) as copy:
        src.backup(copy)
        size = copy.execute("PRAGMA page_size").fetchone()[0]
        for kind, name in (("INDEX","item_type"),("INDEX","item_order"),("INDEX","item_project"),
                           ("INDEX","member_page"),("INDEX","project_facet"),("TABLE","path_pairs"),("TABLE","path_search")):
            if copy.execute("SELECT 1 FROM sqlite_master WHERE name=?",(name,)).fetchone():
                before = copy.execute("PRAGMA freelist_count").fetchone()[0]
                copy.execute(f"DROP {kind} {name}")
                print("structureBytes", name, size*(copy.execute("PRAGMA freelist_count").fetchone()[0]-before))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("state",type=Path)
    parser.add_argument("--legacy-api",type=Path)
    args = parser.parse_args()
    audit(args.state,args.legacy_api)
