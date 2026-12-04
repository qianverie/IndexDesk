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
import threading
import sqlite3
import os
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cleanup import kernel
from desktop import Desktop
from catalog import DEFAULT_DATA
from virtual_index import VirtualIndex, slot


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
    source_opens = 0
    original_open = kernel.CreateFileW
    def checked_open(path, access, share, security, disposition, flags, template):
        nonlocal source_opens
        if access != 0x81 or disposition != 3 or flags & 0x00300000 != 0x00300000:
            raise AssertionError("unexpected native source access")
        source_opens += 1
        return original_open(path, access, share, security, disposition, flags, template)
    kernel.CreateFileW = checked_open
    def audit(event, args):
        if event in ("os.rename","os.remove","os.rmdir","os.link","os.symlink","os.utime","subprocess.Popen","os.startfile"):
            raise AssertionError("unexpected source mutation or desktop dispatch")
        if event == "open" and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
            raise AssertionError("unexpected Python write")
    sys.addaudithook(audit)

    def timed(name, *args, label=None):
        start = time.perf_counter()
        result = getattr(api, "virtual_" + name)(*args)
        samples[label or name].append((time.perf_counter()-start)*1000)
        if not result["ok"]:
            raise ValueError(result["error"]["code"])
        return result["data"]

    start = time.perf_counter()
    timed("refresh")
    stop = threading.Event()
    publication = []
    def sample_publish():
        while not stop.is_set():
            phase = api.virtual_status()["data"]["state"]
            if phase == "grouping":
                before = time.perf_counter()
                result = api.virtual_summary()
                publication.append((before-start,(time.perf_counter()-before)*1000,result["ok"]))
            stop.wait(.05)
    sampler = threading.Thread(target=sample_publish, daemon=True)
    sampler.start()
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
    stop.set()
    sampler.join()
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
    with api._virtual.settings_db() as prefs:
        active = api._virtual.slot_path(slot(prefs)[0])
    with closing(sqlite3.connect(active)) as inventory:
        largest = inventory.execute("select id,total from project order by total desc,id limit 1").fetchone()
    word = os.environ.get("INDEXDESK_MEASURE_WORD")
    if word:
        matches = timed("items", {"keyword":word}, 0, 30, label="twoCharacter")["total"]
    else:
        matches = None
    if largest:
        timed("project",largest[0],None,0,30,label="largestDetail")
    sizes = {p.name:p.stat().st_size for p in state.glob("*.sqlite3*")}
    latency = {k: {"n": len(v), "p50": round(sorted(v)[(len(v)-1)//2], 2),
                   "p95": round(sorted(v)[math.ceil(len(v)*.95)-1], 2), "max": round(max(v), 2)}
               for k,v in samples.items()}
    print(json.dumps({"snapshot": summary["snapshot"], "projectCount": summary["projectCount"],
                      "elapsed": round(elapsed, 3), "peakWorkingSetBytes": peak_working_set(),
                      "latencyMs": latency, "publication":publication,"sizes":sizes,"active":active.name,
                      "sourceOpens":source_opens, "largest":largest[1] if largest else 0,"matches":matches}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("state", type=Path, help="dedicated non-production state directory")
    run(p.parse_args().state)
