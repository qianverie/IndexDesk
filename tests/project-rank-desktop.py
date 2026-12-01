"""Replace the system image viewer only inside the private acceptance process."""
import hashlib
import json
import os
from pathlib import Path
import sys

root=Path(os.environ["INDEXDESK_RANK_MEDIA"]).resolve(strict=True)
profile=Path(sys.argv[sys.argv.index("--data-dir")+1]).resolve(strict=True)
assert root.parent==Path.home()/"Documents" and root.name.startswith("IndexDesk排序验收-")
sample=json.loads((profile/"ranking-sample.json").read_text("utf8"))
allowed={Path(p).resolve(strict=True) for p in [*sample["owners"],sample["demo"]]}

def read_opened_file(path, *args, **kwargs):
    actual=Path(path).resolve(strict=True)
    if actual not in allowed or root not in actual.parents:
        raise ValueError("Unexpected file-open target in isolated test")
    with actual.open("rb") as stream:
        opened={"path":str(actual),"sha":hashlib.file_digest(stream,"sha256").hexdigest()}
    with (profile/"rank-opened.jsonl").open("a",encoding="utf8") as log:
        log.write(json.dumps(opened,ensure_ascii=False)+"\n")

os.startfile=read_opened_file
from main import main
main()
