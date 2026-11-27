import argparse
import json
import sys
from pathlib import Path

from catalog import DEFAULT_DATA, PORTABLE_INSTANCE, Catalog, Everything
from library import Library


def main():
    parser = argparse.ArgumentParser(description="IndexDesk · Everything")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--instance", default=None)
    parser.add_argument("--es", type=Path)
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--refresh", action="store_true")
    task.add_argument("--rebuild-library", action="store_true")
    task.add_argument("--statistics", action="store_true")
    options = parser.parse_args()
    data = options.data_dir.resolve()
    settings = data / "source.json"
    instance = options.instance
    if instance is None:
        if settings.is_file():
            instance = json.loads(settings.read_text(encoding="utf-8"))["instance"]
        else:
            instance = PORTABLE_INSTANCE if (data / "Everything.exe").is_file() else ""
    source = Everything(data, instance, options.es)
    catalog = Catalog(data)
    library = Library(catalog)
    if options.refresh:
        catalog.refresh(source, print)
        print(f"已载入 {library.rebuild(print):,} 项")
    elif options.rebuild_library:
        print(f"已载入 {library.rebuild(print):,} 项")
    elif options.statistics:
        meta, groups, formats = library.snapshot()
        print(json.dumps({"meta": meta, "groups": {
            f"{kind} / {category}": total for (kind, category), total in groups.items()
        }, "formats": len(formats)}, ensure_ascii=False, indent=2))
    else:
        from desktop import Desktop
        Desktop(catalog, library, source).run()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        if sys.stderr is None:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(error), "IndexDesk · Everything", 0x10)
        else:
            raise
