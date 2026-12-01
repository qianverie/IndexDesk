"""Match searches to authored work titles and files used in a project."""
import ntpath
import re


def display_titles(record):
    labels = []
    for field in ("title", "name", "titles"):
        value = record.get(field)
        if isinstance(value, dict):
            candidates = (label for locale, label in value.items()
                          if isinstance(locale,str) and re.fullmatch(r"[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]{2,8})*", locale))
        else:
            candidates = (value,)
        for label in candidates:
            if isinstance(label, str) and len(label) <= 160 and label.isprintable() and label.strip():
                labels.append(label.strip())
    return tuple(dict.fromkeys(labels))


def title_matches(db, query):
    terms = query.casefold().split()
    if not terms or any(char in query for char in "/\\*") or not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_title'"
    ).fetchone():
        return []
    hits = []
    for pid, key, path, title, owner in db.execute("""
        SELECT DISTINCT t.project_id,t.key,m.path,t.title,p.title FROM work_title t
        JOIN member m ON m.project_id=t.project_id AND m.key=t.key AND m.source=t.source
        JOIN project p ON p.id=t.project_id
        LEFT JOIN decision d ON d.project_id=t.project_id AND d.key=t.key
        WHERE m.role='reference' AND m.present=1 AND d.value IS NOT 'excluded'"""):
        folded = title.casefold()
        name = ntpath.basename(path).casefold()
        if any(term in folded for term in terms) and all(
                term in folded or term in owner.casefold() or term in name for term in terms):
            quality = 0 if folded == query.casefold() else 1 if folded.startswith(query.casefold()) else 2
            cover = ntpath.splitext(name)[1] not in {".mp4", ".mov", ".webm", ".mkv", ".avi"}
            hits.append((quality, cover, pid, key, path, title, owner))
    return sorted(hits)


def project_filenames(db, terms):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='project_search_files'").fetchone():
        return ()
    # A directory can qualify a filename. Searching only a directory does not
    # give every asset underneath it a ranking advantage.
    rows = db.execute("SELECT key,project FROM project_search_files WHERE instr(key,?)>0 ORDER BY key,project",
                      (max(terms,key=len),))
    owners = {}
    for path,project in rows:
        if any(term in ntpath.basename(path) for term in terms) and all(term in path for term in terms):
            owners.setdefault("file:"+path,[]).append(project)
    return tuple((key,tuple(names)) for key,names in owners.items())
