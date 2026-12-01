"""Generate media artwork from local files without starting a player."""
import ctypes
import math
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from library import FILE_TYPES, format_extension, local_path
from thumbnails import FILE_RECALL_OR_OFFLINE

RASTER = {"jpg","jpeg","jfif","png","gif","webp","bmp","tif","tiff","ico","avif","heic","heif"}
SUBTITLES = {"srt","ass","ssa","vtt"}


def media_kind(path):
    extension = format_extension(path)
    kind = FILE_TYPES.get(extension,"")
    return kind if kind in {"图片","视频","音频"} and extension not in SUBTITLES else ""


def can_read(path):
    if not local_path(path):
        return False
    attributes = ctypes.windll.kernel32.GetFileAttributesW(path)
    return attributes != -1 and not attributes & FILE_RECALL_OR_OFFLINE


@lru_cache(maxsize=1)
def ffmpeg_executable():
    return shutil.which("ffmpeg.exe")


def _render(executable,path,input_args,output_args):
    arguments = [executable,"-nostdin","-hide_banner","-loglevel","error",
                 "-filter_threads","1","-filter_complex_threads","1","-threads","1",
                 "-protocol_whitelist","file,pipe",*input_args,"-i",path,
                 *output_args,"-frames:v","1","-threads","1","-c:v","png","-f","image2pipe","pipe:1"]
    try:
        result = subprocess.run(arguments,capture_output=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError,subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 and result.stdout.startswith(b"\x89PNG\r\n\x1a\n") else None


def video_frame(path, seconds, edge=1440):
    executable = ffmpeg_executable()
    if not executable or media_kind(path)!="视频" or not can_read(path):
        return None
    scale = f"scale=w='min(iw,{edge})':h='min(ih,{edge})':force_original_aspect_ratio=decrease"
    return _render(executable,path,["-ss",str(seconds)],["-map","0:V:0","-vf",scale])


def media_duration(path):
    executable = ffmpeg_executable()
    if not executable or not can_read(path):
        return None
    probe = Path(executable).with_name("ffprobe.exe")
    try:
        native = subprocess.run([str(probe),"-v","error","-protocol_whitelist","file,pipe",
                                 "-show_entries","format=duration","-of","default=nw=1:nk=1",path],
                                capture_output=True,timeout=4,creationflags=subprocess.CREATE_NO_WINDOW)
        duration = float(native.stdout.strip())
        if native.returncode or not math.isfinite(duration) or duration<=0:
            return None
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return None
    return duration


def video_sample_times(path):
    if not ffmpeg_executable() or not can_read(path):
        return ()
    duration = media_duration(path)
    if duration is None:
        return (0,3,8)
    if duration<2:
        return (0,round(duration*.55,1))
    return (round(min(1,duration*.12),1),round(duration*.40,1),round(duration*.77,1))


def audio_sample(path, seconds):
    executable = ffmpeg_executable()
    if not executable or not can_read(path):
        return None
    # Bound the bridge payload and preserve left/right content for auditioning.
    args = [executable,"-nostdin","-hide_banner","-loglevel","error","-protocol_whitelist","file,pipe",
            "-ss",str(seconds),"-i",path,"-t","20","-map","0:a:0","-vn","-ac","2","-ar","24000",
            "-c:a","pcm_s16le","-f","s16le","pipe:1"]
    try:
        result = subprocess.run(args,capture_output=True,timeout=8,creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError,subprocess.TimeoutExpired):
        return None
    if result.returncode or not 0<len(result.stdout)<=20*24000*4:
        return None
    import io, wave
    data = io.BytesIO()
    with wave.open(data,"wb") as output:
        output.setparams((2,2,24000,0,"NONE","not compressed"))
        output.writeframes(result.stdout)
    return data.getvalue()


def render_media(path, edge):
    executable = ffmpeg_executable()
    kind = media_kind(path)
    if not executable or not kind or not can_read(path):
        return None
    scale = f"scale=w='min(iw,{edge})':h='min(ih,{edge})':force_original_aspect_ratio=decrease"
    if kind == "音频":
        cover = _render(executable,path,[],["-map","0:v:0","-vf",scale])
        if cover:
            return cover
        graph = f"[0:a:0]atrim=duration=25,showwavespic=s={edge}x{max(40,edge//2)}:colors=0xffd84d:scale=sqrt[out]"
        return _render(executable,path,[],["-filter_complex",graph,"-map","[out]"])
    if kind == "视频":
        filters = ["-map","0:V:0","-vf",scale]
        return _render(executable,path,["-ss","1.2"],filters) or _render(executable,path,[],filters)
    if format_extension(path) in RASTER:
        return _render(executable,path,[],["-map","0:v:0","-vf",scale])
    return None
