"""Read the standard ComfyUI PNG prompt and trace only the branch used to save that image."""
import json
import ntpath
import os
import re
import struct
import zlib
from pathlib import Path

from media_preview import can_read

LIMIT = 2 * 1024 * 1024


def prompt_graph(path, keyword=b"prompt"):
    if not can_read(path):
        return {}
    try:
        with open(path,"rb") as stream:
            if stream.read(8)!=b"\x89PNG\r\n\x1a\n":
                return {}
            for _ in range(256):
                size,kind = struct.unpack(">I4s",stream.read(8))
                if kind in (b"IDAT",b"IEND"):
                    break
                if size>LIMIT or kind not in (b"tEXt",b"iTXt",b"zTXt"):
                    stream.seek(size+4,1)
                    continue
                chunk = stream.read(size)
                checksum, = struct.unpack(">I",stream.read(4))
                key,_,value = chunk.partition(b"\0")
                if key!=keyword or checksum!=zlib.crc32(kind+chunk):
                    continue
                compressed = kind==b"zTXt"
                if kind==b"zTXt":
                    if value[:1]!=b"\0":
                        return {}
                    value = value[1:]
                elif kind==b"iTXt":
                    if value[:2] not in (b"\0\0",b"\1\0"):
                        return {}
                    compressed = bool(value[0])
                    _,_,value = value[2:].split(b"\0",2)
                if compressed:
                    decoder = zlib.decompressobj()
                    value = decoder.decompress(value,LIMIT+1)
                    if len(value)>LIMIT or not decoder.eof:
                        return {}
                graph = json.loads(value)
                return graph if isinstance(graph,dict) else {}
    except (OSError,ValueError,RecursionError,struct.error,zlib.error):
        pass
    return {}


def saved_branch(graph,relative,verify_edge=None):
    saves = {}
    for key,node in graph.items():
        if not isinstance(node,dict) or node.get("class_type")!="SaveImage":
            continue
        inputs = node.get("inputs")
        if isinstance(inputs,dict):
            saves[key] = inputs
    if not saves:
        return None
    stem = re.sub(r"_\d{5,}_$","",ntpath.splitext(relative)[0]).casefold()
    matches = [key for key,v in saves.items() if isinstance(v.get("filename_prefix"),str)
               and ntpath.normcase(v["filename_prefix"])==stem]
    if len(matches)==1:
        save_id = matches[0]
    elif len(saves)==1:
        save_id = next(iter(saves))
    else:
        return None
    save=saves[save_id]
    title = save.get("filename_prefix")
    title = ntpath.basename(title.strip()) if isinstance(title,str) else ""
    pending = [(save_id,"images",save.get("images"))]
    seen,paths = set(),set()
    while pending:
        target,field,link = pending.pop()
        if (not isinstance(link,list) or len(link)!=2 or not isinstance(link[0],str)
                or type(link[1]) is not int or link[1]<0):
            continue
        node = graph.get(link[0])
        if not isinstance(node,dict) or not isinstance(node.get("inputs"),dict):
            continue
        if verify_edge and not verify_edge(link[0],link[1],target,field):
            return None
        if link[0] in seen:continue
        seen.add(link[0])
        inputs = node["inputs"]
        if node.get("class_type") in ("LoadImage","LoadImageMask") and isinstance(inputs.get("image"),str):
            paths.add(inputs["image"])
        pending.extend((link[0],key,value) for key,value in inputs.items() if isinstance(value,list))
    return (title,paths) if seen else None


def cached_branch(image,relative,cache,updates):
    if not can_read(image):
        return None
    key = ntpath.normcase(image)
    try:
        before = os.stat(image)
        signature = f"image-workflow-2:{before.st_size}:{before.st_mtime_ns}:{before.st_ctime_ns}"
        if key in cache and cache[key]["signature"]==signature:
            payload = json.loads(cache[key]["refs"])
        else:
            branch = saved_branch(prompt_graph(image),relative)
            payload = {"branch":[branch[0],sorted(branch[1])] if branch else None}
            after = os.stat(image)
            if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                return None
        updates[key] = signature,payload
        return payload["branch"]
    except (OSError,ValueError,KeyError):
        return None


def saved_artwork(raw,eligible,previous_links,cache,updates):
    markers = raw.execute("SELECT path FROM files WHERE name='folder_paths.py' COLLATE NOCASE")
    for marker, in markers:
        root = Path(marker).parent
        output = root/"output"
        if not (os.path.isfile(marker) and (root/"comfy").is_dir() and output.is_dir()):
            continue
        prefix = str(output)+ntpath.sep
        rows = raw.execute("""SELECT path,area FROM files WHERE path COLLATE NOCASE>=? AND path COLLATE NOCASE<?
            AND extension='png'""",(prefix,prefix[:-1]+"]"))
        for image,area in rows:
            if not eligible(image,area):
                continue
            branch = cached_branch(image,ntpath.relpath(image,str(output)),cache,updates)
            if not branch:
                continue
            title,inputs = branch
            sources = {}
            for value in sorted(inputs):
                match = re.fullmatch(r"(.+?)(?:\s+\[(input|output|temp)\])?",value.strip(),re.I)
                if not match:
                    continue
                name,scope = match.groups()
                name = ntpath.normpath(name)
                if (ntpath.isabs(name) or ntpath.splitdrive(name)[0] or name.startswith(".."+ntpath.sep)
                        or ":" in name or "\0" in name or name==".." or (scope or "").lower()=="temp"):
                    continue
                if ntpath.splitext(name)[1].lower() not in (".png",".jpg",".jpeg",".webp",".gif",".tif",".tiff",".bmp",".avif"):
                    continue
                path = str(root/(scope or "input").lower()/name)
                if ntpath.normcase(path)==ntpath.normcase(image):
                    continue
                row = raw.execute("SELECT path,area FROM files WHERE path=? COLLATE NOCASE",(path,)).fetchone()
                if row and eligible(*row) and os.path.isfile(row[0]):
                    sources[row[0]] = 1
                elif (ntpath.normcase(image),ntpath.normcase(path)) in previous_links and eligible(path,""):
                    sources[path] = int(os.path.isfile(path))
            yield image,title,sources
