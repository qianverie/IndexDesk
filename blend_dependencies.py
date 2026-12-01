"""Read dependency addresses from Blender data blocks without opening Blender."""
import ntpath
import os
import re
import struct
from pathlib import Path

from zstandard import ZstdError

from blender_asset_tracer.blendfile import BlendFile
from blender_asset_tracer.blendfile.exceptions import BlendFileError
from blender_asset_tracer.trace import asset_holding_blocks, blocks2assets

from library import local_path
from media_preview import can_read

PARSER_VERSION = "blend-bat-1.23.1"
LABELS = {
    b"IM":"Blender 外部图像", b"LI":"Blender 链接的工程库", b"SO":"Blender 声音素材",
    b"MC":"Blender 影片素材", b"SC":"Blender 场景素材", b"VF":"Blender 外部字体",
    b"VO":"Blender 体积序列", b"CF":"Blender 外部缓存",
}
INVALID_DATA = (BlendFileError,AttributeError,IndexError,KeyError,TypeError,ValueError,NotImplementedError,
                AssertionError,OverflowError,RecursionError,EOFError,ZstdError,struct.error)
TILE_MARKER = re.compile(r"<UDIM>|<UVTILE>",re.I)


def bundled_blender_asset(path):
    folder = Path(path).parent
    name = ntpath.basename(path).lower()
    brush = re.fullmatch(r"essentials_brushes-(?:gp_(?:draw|sculpt|vertex|weight)|mesh_(?:sculpt|texture|vertex|weight)|curve_sculpt)\.blend",name)
    nodes = {"compositing_nodes_essentials.blend", "geometry_nodes_dynamics_assets.blend", "geometry_nodes_essentials.blend",
             "principal_components.blend", "procedural_hair_node_assets.blend", "shading_nodes_essentials.blend"}
    if (brush and folder.name.lower()=="brushes") or (name in nodes and folder.name.lower()=="nodes"):
        if folder.parent.name.lower()!="assets" or folder.parent.parent.name.lower()!="datafiles":
            return False
        version = folder.parent.parent.parent
    elif name=="startup.blend" and folder.name.lower() in {"2d_animation","sculpting","storyboarding","vfx","video_editing"}:
        template = folder.parent
        if (template.name.lower(),template.parent.name.lower(),template.parent.parent.name.lower())!=("bl_app_templates_system","startup","scripts"):
            return False
        version = template.parent.parent.parent
    else:
        return False
    return bool(re.fullmatch(r"\d+\.\d+",version.name) and (version.parent/"blender.exe").is_file())


def _blender_path(source, usage):
    path = bytes(usage.asset_path).decode("utf8",errors="replace")
    if not path or "\ufffd" in path or "\x00" in path or path=="<builtin>":
        return ""
    field = usage.path_full_field or usage.path_dir_field
    if field:
        raw = usage.block.get(field.name.name_only,default=b"")
        if isinstance(raw,bytes) and raw.startswith(b"\\\\"):
            return ""
    if path.startswith("//"):
        path = path[2:]
    elif path.startswith("/"):
        return ""
    path = path.replace("/","\\")
    drive, relative = ntpath.splitdrive(path)
    if (drive and not local_path(path)) or ":" in relative or not relative:
        return ""
    target = ntpath.normpath(ntpath.join(ntpath.dirname(source),path))
    return target if local_path(target) else ""


def read_blend_paths(path):
    if not can_read(path):
        return (), "Blender 工程暂时无法读取"
    records = set()
    skipped = 0
    try:
        with BlendFile(Path(path),mode="rb") as blend:
            for block in asset_holding_blocks(blend.blocks):
                try:
                    for usage in blocks2assets.iter_assets(block):
                        if target := _blender_path(path,usage):
                            label = LABELS.get(block.code,"Blender 引用的文件")
                            if usage.is_sequence and not TILE_MARKER.search(target):
                                label += " · 序列入口"
                            records.add((target,label))
                except INVALID_DATA:
                    skipped += 1
    except (OSError,*INVALID_DATA):
        return (), "Blender 工程依赖暂时无法解析"
    if skipped:
        notice = "已读取 Blender 工程，部分数据块无法识别"
    elif records:
        notice = "已从 Blender 工程读取外部引用"
    else:
        notice = "已读取 Blender 工程，未发现外部文件引用"
    return sorted(records),notice


def expand_tiles(path, reason):
    name = ntpath.basename(path)
    if not TILE_MARKER.search(name):
        return ((path,reason),)
    parts = TILE_MARKER.split(name)
    replacements = {"<UDIM>":r"[1-9][0-9]{3}","<UVTILE>":r"u[1-9][0-9]*_v[1-9][0-9]*"}
    markers = TILE_MARKER.findall(name)
    expression = re.escape(parts[0])
    for marker,tail in zip(markers,parts[1:]):
        expression += replacements[marker.upper()]+re.escape(tail)
    pattern = re.compile(expression,re.I)
    try:
        with os.scandir(ntpath.dirname(path)) as items:
            tiles = sorted(item.path for item in items if pattern.fullmatch(item.name) and item.is_file())
    except OSError:
        tiles = []
    return tuple((tile,reason+" · 分块贴图") for tile in tiles) or ((path,reason+" · 分块贴图"),)
