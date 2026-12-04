"""Serializable pywebview API for the all-drive virtual index."""
from collections import Counter
from functools import wraps
import os
import inspect
from pathlib import Path
import sqlite3
import subprocess
import time
import uuid

from cleanup import BAD_ATTR, metadata_handle, win32_path
from library import openable_types
from organizer_win32 import locked_directories
from virtual_index import ASCII_LOWER, pair_token, slot, validate_id, validate_path
from virtual_scan import FILETIME_EPOCH

FIELDS = ("keyword", "drive", "location", "category", "subtype", "extension", "visibility")
ENTRY_COLUMNS = "path,name,kind,category,subtype,extension,drive,location,size,stamp,membership,hidden,pinned,manualAssignment"
DEFAULT_PAGE = 60


def rpc(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return {"ok": True, "data": fn(*args, **kwargs)}
        except (TypeError, ValueError) as exc:
            return {"ok": False, "error": {"code": "invalid_argument", "message": str(exc)}}
        except (LookupError, FileNotFoundError):
            return {"ok": False, "error": {"code": "not_found", "message": "项目或路径不存在"}}
        except PermissionError:
            return {"ok": False, "error": {"code": "forbidden", "message": "该路径或操作不可用"}}
        except (sqlite3.Error, OSError):
            return {"ok": False, "error": {"code": "unavailable", "message": "本地数据库或系统操作暂不可用"}}
    # pywebview builds its JavaScript signatures using getfullargspec (no unwrapping).
    call.__signature__ = inspect.signature(fn)
    return call


def paging(offset, limit):
    if type(offset) is not int or not 0 <= offset <= 2147483647 or type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("offset 须为非负整数，limit 须在 1–200 之间")
    return offset, limit


def filters(value):
    if value is None:
        return {}
    if not isinstance(value, dict) or any(k not in FIELDS for k in value):
        raise ValueError("筛选字段无效")
    out = {}
    for key, val in value.items():
        if not isinstance(val, str) or len(val) > 256 or "\0" in val:
            raise ValueError("筛选值无效")
        val = val.strip()
        if not val:
            continue
        if key == "drive":
            val = val.upper()
            if len(val) != 2 or not "A" <= val[0] <= "Z" or val[1] != ":":
                raise ValueError("盘符格式无效")
        if key == "visibility" and val not in ("visible", "hidden", "all"):
            raise ValueError("可见性无效")
        if not (key == "visibility" and val == "visible"):
            out[key] = val.lower().lstrip(".") if key == "extension" else val
    return out


def keyword_rows(word, include_titles, pairs):
    # Intersect up to three posting lists, then verify the complete literal.
    # Older published generations retain their trigram read path until refresh.
    args = []
    candidate = ""
    if pairs and len(word) >= 2:
        folded = word.translate(ASCII_LOWER)
        positions = (0, (len(word)-2)//2, len(word)-2)
        args.append(" AND ".join(dict.fromkeys(pair_token(folded[i:i+2]) for i in positions)))
        candidate = "rowid IN (SELECT rowid FROM path_pairs WHERE path_pairs MATCH ?) AND "
    elif not pairs and len(word) >= 3:
        positions = (0, (len(word)-3)//2, len(word)-3)
        pieces = dict.fromkeys(word[i:i+3] for i in positions)
        args.append(" AND ".join('"'+s.replace('"','""')+'"' for s in pieces))
        candidate = "rowid IN (SELECT rowid FROM path_search WHERE path_search MATCH ?) AND "
    query = "SELECT rowid FROM item WHERE " + candidate + "instr(lower(path),lower(?))"
    args.append(word)
    if include_titles:
        query = """WITH named AS MATERIALIZED (SELECT id FROM projects WHERE instr(lower(title),lower(?))) """ + query
        query += """ UNION ALL SELECT i.rowid FROM named n CROSS JOIN item i ON i.project_id=n.id
            LEFT JOIN prefs.overrides o ON i.path=o.path WHERE o.assigned IS NULL
            UNION ALL SELECT i.rowid FROM named n JOIN prefs.overrides o ON o.assigned=n.id
            JOIN item i ON i.path=o.path"""
        args.insert(0, word)
    return "e.item_id IN ("+query+")", args


def conditions(db, f, *, project="", stale_days=None, project_title=False):
    sql, args = [], []
    for key, val in f.items():
        if key in ("visibility", "keyword"):
            continue
        sql.append("e." + key + "=?")
        args.append(val)
    if f.get("visibility") != "all":
        sql.append("e.hidden=?")
        args.append(int(f.get("visibility") == "hidden"))
    if "keyword" in f:
        pairs = db.execute("SELECT 1 FROM sqlite_master WHERE name='path_pairs'").fetchone()
        query, values = keyword_rows(f["keyword"], project_title, pairs)
        sql.append(query)
        args.extend(values)
    if project:
        # The indexed native owner and the small set of manual additions bound the search.
        sql.extend(["(e.project_id=? OR e.path IN (SELECT path FROM prefs.overrides WHERE assigned=?))",
                    "e.membership=?"])
        args.extend([project]*3)
    if stale_days is not None:
        sql.append("e.extension IN ('crdownload','tmp') AND e.stamp<?")
        args.append(FILETIME_EPOCH + int((time.time()-stale_days*86400)*10000000))
    return " AND ".join(sql) or "1", args


def groups(records):
    result = {}
    for category, subtype, total in records:
        group = result.setdefault(category, {"category": category, "total": 0, "types": []})
        group["total"] += total
        group["types"].append({"subtype": subtype, "total": total})
    return list(result.values())


def facet_rows(db, f):
    if not set(f).issubset({"drive","location","category","subtype","visibility"}):
        where, args = conditions(db, f)
        return db.execute(f"""SELECT drive,location,category,subtype,count(*) FROM entries e
                    WHERE {where} GROUP BY 1,2,3,4""", args)
    query, args = cached_facets(f)
    return db.execute(f"""SELECT drive,location,category,subtype,sum(total) AS n FROM ({query})
                          GROUP BY 1,2,3,4 HAVING n>0 ORDER BY 1,2,3,4""", args)


def cached_facets(f, by_project=False):
    columns = "i.drive,i.location,i.category,i.subtype"
    source = " FROM prefs.overrides o CROSS JOIN item i ON i.path=o.path"
    original = "i.project_id," if by_project else ""
    effective = "coalesce(o.assigned,i.project_id) AS project_id," if by_project else ""
    mode = f.get("visibility", "visible")
    edits = []
    if mode != "hidden":
        edits.append("SELECT * FROM " + ("project_distribution" if by_project else "distribution"))
        edits.append(f"SELECT {original}{columns},-1 AS total" + source)
    visible = {"visible": " WHERE NOT o.hidden", "hidden": " WHERE o.hidden", "all": ""}[mode]
    edits.append(f"SELECT {effective}{columns},1 AS total" + source + visible)
    fields = [k for k in ("drive","location","category","subtype") if k in f]
    condition = " AND ".join(k+"=?" for k in fields) or "1"
    return "SELECT * FROM (" + " UNION ALL ".join(edits) + ") WHERE "+condition, [f[k] for k in fields]


def distributions(db, f):
    places, types = Counter(), Counter()
    for drive, location, category, subtype, n in facet_rows(db, f):
        places[drive, location] += n
        types[category, subtype] += n
    drives = {}
    for (drive, loc), n in sorted(places.items()):
        info = drives.setdefault(drive, {"drive": drive, "total": 0, "locations": []})
        info["total"] += n
        info["locations"].append({"location": loc, "total": n})
    return list(drives.values()), groups((c,s,n) for (c,s),n in sorted(types.items()))


def project_rows(db, f, offset, limit):
    if not f and not db.execute("SELECT 1 FROM prefs.changes LIMIT 1").fetchone() and not db.execute(
            "SELECT 1 FROM prefs.overrides LIMIT 1").fetchone():
        rows = db.execute("""SELECT id,title,kind,0 AS pinned,total FROM project
                ORDER BY title COLLATE NOCASE,id LIMIT ? OFFSET ?""", (limit, offset))
        return {"total": db.execute("SELECT count(*) FROM project").fetchone()[0],
                "offset": offset, "limit": limit, "items": [dict(r) for r in rows]}
    if not f:
        query = """WITH delta(id,n) AS (
            SELECT i.project_id,-1 FROM prefs.overrides o JOIN item i ON i.path=o.path
            WHERE o.hidden OR o.assigned IS NOT NULL
            UNION ALL SELECT o.assigned,1 FROM prefs.overrides o JOIN item i ON i.path=o.path
            WHERE o.assigned<>'' AND NOT o.hidden),
            adjustments AS (SELECT id,sum(n) AS n FROM delta GROUP BY id)
            SELECT p.id,p.title,p.kind,p.pinned,p.total+coalesce(a.n,0) AS total FROM projects p
            LEFT JOIN adjustments a ON p.id=a.id"""
        args = []
    elif set(f).issubset({"drive","location","category","subtype","visibility"}):
        facets, args = cached_facets(f, by_project=True)
        query = f"""SELECT p.id,p.title,p.kind,p.pinned,sum(f.total) AS total FROM ({facets}) f
            JOIN projects p ON p.id=f.project_id GROUP BY p.id HAVING sum(f.total)>0"""
    else:
        where, args = conditions(db, f, project_title=True)
        query = f"""SELECT p.id,p.title,p.kind,p.pinned,count(*) AS total
            FROM entries e JOIN projects p ON p.id=e.membership WHERE {where} GROUP BY p.id
            UNION ALL SELECT p.id,p.title,p.kind,p.pinned,0 FROM projects p
            WHERE p.kind='manual' AND ? AND instr(lower(p.title),lower(?))
            AND NOT EXISTS(SELECT 1 FROM entries e WHERE e.membership=p.id AND e.hidden=0)"""
        args.extend([int(set(f) == {"keyword"}), f.get("keyword", "")])
    rows = [dict(r) for r in db.execute("SELECT *,count(*) OVER() AS matches FROM (" + query +
            ") ORDER BY pinned DESC,title COLLATE NOCASE,id LIMIT ? OFFSET ?", [*args, limit, offset])]
    total = rows[0]["matches"] if rows else 0
    if offset and not rows:
        total = db.execute("SELECT count(*) FROM ("+query+")", args).fetchone()[0]
    for row in rows:
        del row["matches"]
    return {"total": total, "offset": offset, "limit": limit, "items": rows}


def item_page(db, f, offset, limit, *, project="", stale_days=None):
    where, args = conditions(db, f, project=project, stale_days=stale_days)
    native_page = project and not f and not db.execute("SELECT 1 FROM prefs.overrides LIMIT 1").fetchone()
    if native_page:
        where, args = "e.project_id=?", [project]
        grouped = groups(db.execute("""SELECT category,subtype,sum(total) FROM project_distribution
            WHERE project_id=? GROUP BY category,subtype ORDER BY 1,2""", args))
    elif not project and stale_days is None and set(f).issubset({"drive","location","category","subtype","visibility"}):
        grouped = distributions(db, f)[1]
    else:
        grouped = groups(db.execute("SELECT category,subtype,count(*) FROM entries e WHERE " +
                                    where + " GROUP BY category,subtype ORDER BY 1,2", args))
    if not grouped:
        return {"items": [], "total": 0, "groups": [], "offset": offset, "limit": limit}
    order = "category,subtype,name COLLATE NOCASE,path"
    if db.execute("SELECT 1 FROM prefs.overrides WHERE pinned LIMIT 1").fetchone():
        order = "pinned DESC," + order
    rows = db.execute("SELECT " + ENTRY_COLUMNS + " FROM entries e WHERE " + where +
                      " ORDER BY " + order + " LIMIT ? OFFSET ?",
                      [*args, limit, offset])
    deleted = {r[0] for r in db.execute("SELECT id FROM prefs.changes WHERE deleted=1")}
    items = []
    for row in rows:
        item = dict(row)
        pid = item.pop("membership")
        item.update(projectId=pid if pid and pid not in deleted else None,
                    modifiedMs=(item.pop("stamp")-FILETIME_EPOCH)//10000,
                    manualAssignment=bool(item["manualAssignment"]), hidden=bool(item["hidden"]), pinned=bool(item["pinned"]))
        items.append(item)
    return {"items": items, "total": sum(x["total"] for x in grouped), "groups": grouped,
            "offset": offset, "limit": limit}


class VirtualAPI:
    def _virtual_methods(self):
        return (self.virtual_refresh, self.virtual_status, self.virtual_summary, self.virtual_rules,
                self.virtual_save_rules, self.virtual_projects, self.virtual_project, self.virtual_items,
                self.virtual_types, self.virtual_locations, self.virtual_residue, self.virtual_edit, self.virtual_action)

    @rpc
    def virtual_refresh(self):
        return self._virtual.refresh()

    @rpc
    def virtual_status(self):
        return self._virtual.status()

    @rpc
    def virtual_rules(self):
        return self._virtual.rules()

    @rpc
    def virtual_save_rules(self, include, exclude):
        return self._virtual.save_rules(include, exclude)

    @rpc
    def virtual_summary(self):
        with self._virtual.database() as db:
            state = self._virtual.snapshot(db)
            drives, types = distributions(db, {})
            return {"snapshot": state, "drives": drives, "types": types,
                    "projectCount": db.execute("SELECT count(*) FROM projects").fetchone()[0]}

    @rpc
    def virtual_projects(self, filters_value=None, offset=0, limit=DEFAULT_PAGE):
        paging(offset, limit)
        with self._virtual.database() as db:
            return project_rows(db, filters(filters_value), offset, limit)

    @rpc
    def virtual_items(self, filters_value=None, offset=0, limit=DEFAULT_PAGE):
        paging(offset, limit)
        with self._virtual.database() as db:
            return item_page(db, filters(filters_value), offset, limit)

    @rpc
    def virtual_project(self, project_id, filters_value=None, offset=0, limit=DEFAULT_PAGE):
        validate_id(project_id)
        paging(offset, limit)
        with self._virtual.database() as db:
            row = db.execute("SELECT id,title,kind,pinned FROM projects WHERE id=?", (project_id,)).fetchone()
            if not row:
                raise KeyError(project_id)
            return {"project": dict(row), **item_page(db, filters(filters_value), offset, limit, project=project_id)}

    @rpc
    def virtual_types(self, filters_value=None):
        with self._virtual.database() as db:
            return distributions(db, filters(filters_value))[1]

    @rpc
    def virtual_locations(self, filters_value=None):
        with self._virtual.database() as db:
            return distributions(db, filters(filters_value))[0]

    @rpc
    def virtual_residue(self, days=7, filters_value=None, offset=0, limit=DEFAULT_PAGE):
        if type(days) is not int or not 1 <= days <= 3650:
            raise ValueError("days 须在 1–3650 之间")
        paging(offset, limit)
        with self._virtual.database() as db:
            return item_page(db, filters(filters_value), offset, limit, stale_days=days)

    @rpc
    def virtual_edit(self, action, project_id=None, path=None, value=None):
        if not isinstance(action, str):
            raise ValueError("操作名称无效")
        titles = action in ("create", "rename")
        if titles:
            if not isinstance(value, str) or not value.strip() or len(value) > 120 or not value.isprintable():
                raise ValueError("项目名称须为 1–120 个可显示字符")
            value = value.strip()
        elif action in ("pin_project", "pin_path", "hide"):
            if type(value) is not bool:
                raise ValueError("value 须为布尔值")
        elif action not in ("delete", "assign", "remove", "automatic") or value is not None:
            raise ValueError("不支持的元数据操作或参数")
        if action in ("rename", "delete", "pin_project", "assign"):
            validate_id(project_id)
        elif project_id is not None:
            raise ValueError("此操作无需项目 ID")
        if action in ("assign", "remove", "automatic", "pin_path", "hide"):
            path = str(validate_path(path))
        elif path is not None:
            raise ValueError("此操作无需路径")
        with self._virtual.settings_db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("ATTACH DATABASE ? AS inventory", (str(self._virtual.slot_path(slot(db)[0])),))
            if project_id and not db.execute("""SELECT 1 FROM (
                SELECT id FROM inventory.project UNION ALL SELECT id FROM changes WHERE title IS NOT NULL)
                WHERE id=? AND NOT EXISTS(SELECT 1 FROM changes WHERE id=? AND deleted=1)""",
                    (project_id, project_id)).fetchone():
                raise KeyError(project_id)
            if path and not db.execute("SELECT 1 FROM inventory.item WHERE path=?", (path,)).fetchone():
                raise KeyError(path)
            if project_id and action in ("assign", "rename", "pin_project"):
                db.execute("""INSERT OR IGNORE INTO changes(id,title)
                           SELECT id,title FROM inventory.project WHERE id=?""", (project_id,))
            if action == "create":
                project_id = "manual-" + uuid.uuid4().hex
                db.execute("INSERT INTO changes(id,title,manual) VALUES (?,?,1)", (project_id, value))
            elif action in ("rename", "pin_project", "delete"):
                field, val = {"rename": ("title", value), "pin_project": ("pinned", value), "delete": ("deleted", 1)}[action]
                db.execute(f"""INSERT INTO changes(id,{field}) VALUES (?,?) ON CONFLICT(id)
                            DO UPDATE SET {field}=excluded.{field}""", (project_id, val))
                if action == "delete":
                    db.execute("UPDATE overrides SET assigned=NULL WHERE assigned=?", (project_id,))
            else:
                field, val = {"assign": ("assigned", project_id), "remove": ("assigned", ""),
                              "automatic": ("assigned", None), "pin_path": ("pinned", value),
                              "hide": ("hidden", value)}[action]
                db.execute(f"""INSERT INTO overrides(path,{field}) VALUES (?,?) ON CONFLICT(path)
                            DO UPDATE SET {field}=excluded.{field}""", (path, val))
        return {"action": action, "projectId": project_id, "path": path}

    @rpc
    def virtual_action(self, action, path):
        if action not in ("open_file", "open_directory", "locate", "copy_path"):
            raise ValueError("未知的桌面操作")
        selected = validate_path(path)
        with self._virtual.database() as db:
            row = db.execute("SELECT kind,extension FROM item WHERE path=?", (str(selected),)).fetchone()
            if not row:
                raise KeyError(path)
        if action == "copy_path":
            try:
                self._clipboard(str(selected))
            except Exception as exc:
                # WinForms may wrap clipboard and disposed-window errors in
                # CLR exceptions which do not inherit from Python OSError.
                raise OSError("原生剪贴板不可用") from exc
        else:
            if not any(selected.is_relative_to(root) for _, root in self._virtual.volumes()):
                raise PermissionError()
            # Revalidate all components, including the selected entry, at the desktop boundary.
            folder = row["kind"] == "folder"
            with locked_directories(selected if folder else selected.parent):
                with metadata_handle(selected, directory=folder, reserve_name=True, add_member=0x20, no_recall=True):
                    attrs = os.lstat(win32_path(selected)).st_file_attributes
                    if attrs & BAD_ATTR or bool(attrs & 0x10) != folder:
                        raise PermissionError()
                    if action == "locate":
                        subprocess.Popen(["explorer.exe", "/select,", str(selected)], creationflags=subprocess.CREATE_NO_WINDOW)
                    elif action == "open_directory":
                        os.startfile(str(selected if folder else selected.parent))
                    elif folder or not openable_types({row["extension"]}):
                        raise PermissionError()
                    else:
                        os.startfile(str(selected))
        return {"action": action, "path": str(selected)}
