"""Seed a known recognition transcript for one real, indexed image."""
from contextlib import closing
from pathlib import Path
import sys
from assets import AssetIndex, INDEX_VERSION, normalize
from catalog import Catalog
from library import Library
from projects import Projects

catalog=Catalog(Path(sys.argv[1]))
library=Library(catalog)
assets=AssetIndex(library,Projects(catalog))
with closing(library.connect()) as db:
    key,modified,size=db.execute("SELECT key,modified,size FROM entries WHERE name=?",("未命名-004.png",)).fetchone()
caption="交付验收图像"
with closing(assets.connect()) as db, db:
    db.execute("INSERT OR REPLACE INTO scanned VALUES (?,?,?,?)",(key,modified,size,INDEX_VERSION))
    db.execute("INSERT OR REPLACE INTO frame VALUES (?,?,?,?)",(key,-1,caption,normalize(caption)))
