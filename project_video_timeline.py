"""Locate candidate offsets in a source video using a small, regularly sampled visual index."""
from functools import lru_cache
from pathlib import Path
import subprocess
import zlib

from PIL import Image, ImageChops
from manifest_projects import plain_local
from media_preview import ffmpeg_executable


RATE=8
# The central area stays visible under typical subtitles and corner overlays.
REGION=(3,2,9,6)
WIDTH=(REGION[2]-REGION[0])*(REGION[3]-REGION[1])


def timeline(path,length):
    if not plain_local(Path(path)):return None
    if length*RATE*WIDTH*3>32*1024*1024:return None
    return _timeline(path,length)


def _timeline(path,length):
    data=bytearray()
    # Seek and decode in bounded chunks. Each second adds only 576 bytes of
    # central colour samples; this index stays in the local process.
    for start in range(0,int(length)+1,60):
        span=min(60,length-start)
        if span<=.001:break
        args=[ffmpeg_executable(),"-nostdin","-v","error","-threads","1","-filter_threads","1",
              "-protocol_whitelist","file,pipe","-ss",str(start),"-i",path,"-t",str(span),"-map","0:V:0",
              "-vf",f"fps={RATE}:round=up,scale=12:8:flags=area,format=rgb24,crop=6:4:3:2",
              "-an","-pix_fmt","rgb24","-threads","1","-f","rawvideo","pipe:1"]
        try:
            result=subprocess.run(args,capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError,subprocess.TimeoutExpired):return None
        if result.returncode or len(result.stdout)%(3*WIDTH):return None
        if span==60 and len(result.stdout)!=60*RATE*3*WIDTH:return None
        data.extend(result.stdout)
    rows=len(data)//(3*WIDTH)
    return Image.frombytes("RGB",(WIDTH,rows),bytes(data)) if rows else None


def indexed_reader(db,signatures,file_stamp):
    @lru_cache(maxsize=4)
    def read(path,length):
        stamp=signatures.get(path)
        if not stamp:return None
        cached=db.execute("SELECT frames FROM video_source_timeline WHERE path=? AND stamp=?",(path,stamp)).fetchone()
        if cached:
            try:
                raw=zlib.decompress(cached[0])
                rows=len(raw)//(3*WIDTH)
                if rows:return Image.frombytes("RGB",(WIDTH,rows),raw)
            except (ValueError,zlib.error):pass
        strip=timeline(path,length)
        if strip is not None and file_stamp(path)==stamp:
            packed=zlib.compress(strip.tobytes(),1)
            with db:db.execute("INSERT OR REPLACE INTO video_source_timeline VALUES(?,?,?)",(path,stamp,packed))
        return strip
    return read


def candidate_offsets(index,frames,positions,source_length,clip_length):
    markers=[round(t*RATE) for t in positions]
    count=min(index.height-max(markers),int((source_length-clip_length)*RATE+.5)+1)
    if count<=0:return []
    columns=[]
    for frame,mark in zip(frames,markers):
        sample=frame.resize((12,8),Image.Resampling.BOX).crop(REGION)
        row=Image.frombytes("RGB",(WIDTH,1),sample.tobytes()).resize((WIDTH,count),Image.Resampling.NEAREST)
        diff=ImageChops.difference(index.crop((0,mark,WIDTH,mark+count)),row)
        costs=diff.resize((1,count),Image.Resampling.BOX).convert("L").tobytes()
        # At search resolution a cut can fall between two adjacent samples.
        # The winning location is checked again against actual decoded frames.
        columns.append(bytes(map(min,costs[:1]+costs[:-1],costs,costs[1:]+costs[-1:])))
    costs=[]
    for i,values in enumerate(zip(*columns)):
        if max(values)<=24 and sum(values)<=len(values)*13:costs.append((sum(values),i))
    proposals=[]
    for cost,i in sorted(costs):
        if proposals and cost>proposals[0][0]+25:break
        if any(abs(i-j)<=3 for _,j in proposals):continue
        proposals.append((cost,i))
        # Many equally plausible positions cannot support a unique timestamp.
        if len(proposals)>8:return []
    return [min(source_length-clip_length,i/RATE) for _,i in proposals]
