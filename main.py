import argparse
import json
import sys
from pathlib import Path

from catalog import DEFAULT_DATA, PORTABLE_INSTANCE, Catalog, Everything, read_source_options
from library import Library


def main():
    parser = argparse.ArgumentParser(description="IndexDesk · Everything")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    visual = parser.add_mutually_exclusive_group()
    visual.add_argument("--launcher", action="store_true")
    visual.add_argument("--preload", action="store_true")
    parser.add_argument("--session-hotkeys", action="store_true", help="窗口运行期间监听启动快捷键")
    parser.add_argument("--instance", default=None)
    parser.add_argument("--es", type=Path)
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--virtual-refresh", action="store_true", help="后台原生刷新全盘虚拟项目树并输出匿名统计")
    task.add_argument("--refresh", action="store_true")
    task.add_argument("--rebuild-library", action="store_true")
    task.add_argument("--statistics", action="store_true")
    options = parser.parse_args()
    data = options.data_dir.resolve()
    if options.virtual_refresh:
        from time import sleep
        from virtual_index import VirtualIndex
        virtual = VirtualIndex(data)
        virtual.refresh()
        while (job := virtual.status())["state"] in ("scanning", "grouping"):
            sleep(.2)
        if job["state"] != "done":
            raise SystemExit(job["error"] or job["state"])
        with virtual.database() as db:
            print(json.dumps(virtual.snapshot(db), ensure_ascii=False))
        return
    if not (options.refresh or options.rebuild_library or options.statistics):
        from launcher_signal import LauncherSignal
        signal = LauncherSignal(data, False)
        if signal.existing:
            if not options.preload:
                signal.activate(organizer=not options.launcher)
            signal.close()
            return
    settings = read_source_options(data)
    instance = options.instance
    if instance is None:
        instance = settings.get("instance", PORTABLE_INSTANCE if (data / "Everything.exe").is_file() else "")
    source = Everything(data, instance, options.es or settings.get("es") or None)
    catalog = Catalog(data)
    library = Library(catalog)
    if options.refresh or options.rebuild_library:
        from native_index import index_writer, update_catalog
        from projects import Projects
        with index_writer(data):
            update_catalog(catalog, source, print, options.rebuild_library,
                           explicit_connection=options.es is not None or options.instance is not None,
                           persist_connection=False)
            print(f"已载入 {library.rebuild(print):,} 项")
            projects = Projects(catalog)
            projects.scan()
            print(f"已识别 {projects.count():,} 个项目")
    elif options.statistics:
        meta, groups, formats = library.snapshot()
        print(json.dumps({"meta": meta, "groups": {
            f"{kind} / {category}": total for (kind, category), total in groups.items()
        }, "formats": len(formats)}, ensure_ascii=False, indent=2))
    else:
        from desktop import Desktop
        desktop = Desktop(catalog, library, source)
        from threading import Lock, Thread
        hotkey_lock=Lock()
        hotkey_thread=None
        def start_hotkeys():
            nonlocal hotkey_thread
            with hotkey_lock:
                if hotkey_thread and hotkey_thread.is_alive():
                    return
                from launcher_hotkey import main as listen_for_keys
                hotkey_thread=Thread(target=listen_for_keys,args=(data,),name="session-hotkeys",daemon=True)
                hotkey_thread.start()
        desktop.start_hotkeys=start_hotkeys
        def start_listener():
            Thread(target=signal.watch, args=(desktop._window, options.launcher), daemon=True).start()
            if options.session_hotkeys or desktop.preferences()["win_key_launcher"]:
                start_hotkeys()
        desktop.run(start_hook=start_listener,background=options.preload,launcher=options.launcher,
                    organizer=not (options.preload or options.launcher))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if sys.stderr is None:
            if {"--preload", "--virtual-refresh"}.intersection(sys.argv[1:]):
                sys.exit(1)
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(error), "IndexDesk · Everything", 0x10)
        else:
            raise
