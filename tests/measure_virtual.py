"""One complete native refresh, anonymous Windows process and API measurements, no desktop."""
import argparse
from collections import defaultdict
import ctypes
from ctypes import wintypes
import json
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop import Desktop
from catalog import DEFAULT_DATA
from virtual_index import VirtualIndex


class Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("pageFaults", wintypes.DWORD),
                ("peakWorkingSet", ctypes.c_size_t), ("workingSet", ctypes.c_size_t),
                ("rest", ctypes.c_size_t * 6)]


def peak_working_set():
    counters = Memory()
    counters.cb = ctypes.sizeof(counters)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return counters.peakWorkingSet


def run(state):
    if state.resolve() == DEFAULT_DATA.resolve() or (state/"catalog.sqlite3").exists():
        raise ValueError("请为验收选择独立状态目录")
    # A fresh Python process for each pass provides independent lifetime peaks.
    api = Desktop.__new__(Desktop)
    api._virtual = VirtualIndex(state)
    samples = defaultdict(list)

    def timed(name, *args, label=None):
        start = time.perf_counter()
        result = getattr(api, "virtual_" + name)(*args)
        samples[label or name].append((time.perf_counter()-start)*1000)
        if not result["ok"]:
            raise ValueError(result["error"]["code"])
        return result["data"]

    start = time.perf_counter()
    timed("refresh")
    previous = None
    while (status := timed("status"))["state"] in ("scanning", "grouping"):
        timed("summary")
        page = timed("projects", None, 0, 30)
        if page["items"]:
            timed("project", page["items"][0]["id"], None, 0, 30)
        if status["state"] != previous:
            print(status["state"], flush=True, file=sys.stderr)
            previous = status["state"]
        time.sleep(.5)
    if status["state"] != "done":
        raise RuntimeError(status["error"])
    elapsed = time.perf_counter()-start
    for _ in range(10):
        summary = timed("summary")
        page = timed("projects", None, 0, 30)
        if page["items"]:
            timed("project", page["items"][0]["id"], None, 0, 30)
        timed("types")
        timed("locations")
        timed("items")
        if summary["drives"]:
            scope = {"drive": summary["drives"][0]["drive"], "category": "文档表格"}
            timed("projects", scope, 0, 30, label="filteredProjects")
            timed("items", scope, 0, 30, label="filteredItems")
            timed("types", scope, label="filteredTypes")
        timed("residue")
    timed("projects", {"keyword": "IndexDesk_QA_no_match_86a4c"}, label="projectSubstringMiss")
    timed("items", {"keyword": "IndexDesk_QA_no_match_86a4c"}, label="itemSubstringMiss")
    latency = {k: {"n": len(v), "p50": round(sorted(v)[(len(v)-1)//2], 2),
                   "p95": round(sorted(v)[math.ceil(len(v)*.95)-1], 2), "max": round(max(v), 2)}
               for k,v in samples.items()}
    print(json.dumps({"snapshot": summary["snapshot"], "projectCount": summary["projectCount"],
                      "elapsed": round(elapsed, 3), "peakWorkingSetBytes": peak_working_set(),
                      "latencyMs": latency}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("state", type=Path, help="dedicated non-production state directory")
    run(p.parse_args().state)
