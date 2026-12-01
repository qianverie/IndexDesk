"""Find corresponding moments in a cut, retimed or vertically reframed local video."""
from functools import lru_cache
from itertools import product
from pathlib import Path
from statistics import median
import math
import subprocess
import zlib

from PIL import Image, ImageChops, ImageStat
from manifest_projects import plain_local
from media_preview import ffmpeg_executable, video_frame


WIDTH,HEIGHT=32,20
BYTES=3*WIDTH*HEIGHT


def sample_rate(length):
    # Bound the working set for long recordings while retaining the original
    # excerpt matcher and its compact high-frequency index.
    return min(8,32*1024*1024//max(1,math.ceil(length)*BYTES))


class Filmstrip:
    def __init__(self,raw,rate):
        self.count=len(raw)//BYTES
        self.rate=rate
        self.image=Image.frombytes("RGB",(WIDTH,HEIGHT*self.count),raw)

    def projection(self,left,width):
        # Crop every frame at one horizontal position. The resize boundaries
        # coincide with the frame boundaries in the vertically stacked strip.
        rows=self.count
        box=(left*WIDTH,0,(left+width)*WIDTH,rows*HEIGHT)
        small=self.image.resize((8,rows*6),Image.Resampling.BOX,box)
        return Image.frombytes("RGB",(48,rows),small.tobytes())


def build(path,length):
    if not plain_local(Path(path)):return None
    rate=sample_rate(length)
    if not rate:return None
    data=bytearray()
    for start in range(0,math.ceil(length),60):
        span=min(60,length-start)
        args=[ffmpeg_executable(),"-nostdin","-v","error","-threads","1","-filter_threads","1","-protocol_whitelist","file,pipe",
              "-ss",str(start),"-i",path,"-t",str(span),"-map","0:V:0","-an","-vf",f"fps={rate}:round=up,scale={WIDTH}:{HEIGHT}:flags=area",
              "-pix_fmt","rgb24","-threads","1","-f","rawvideo","pipe:1"]
        try:
            result=subprocess.run(args,capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError,subprocess.TimeoutExpired):return None
        if result.returncode or len(result.stdout)%BYTES or (span==60 and len(result.stdout)!=60*rate*BYTES):return None
        data.extend(result.stdout)
    return Filmstrip(bytes(data),rate) if data else None


def indexed_reader(db,signatures,file_stamp):
    @lru_cache(maxsize=2)
    def read(path,length):
        stamp=signatures.get(path)
        if not stamp or not sample_rate(length):return None
        cached=db.execute("SELECT frames FROM video_edit_timeline WHERE path=? AND stamp=?",(path,stamp)).fetchone()
        if cached:
            try:
                raw=zlib.decompress(cached[0])
                if raw and len(raw)%BYTES==0:return Filmstrip(raw,sample_rate(length))
            except (ValueError,zlib.error):pass
        strip=build(path,length)
        if strip and file_stamp(path)==stamp:
            with db:db.execute("INSERT OR REPLACE INTO video_edit_timeline VALUES(?,?,?)",(path,stamp,zlib.compress(strip.image.tobytes(),1)))
        return strip
    return read


def row_costs(projection,descriptor):
    row=descriptor.resize(projection.size,Image.Resampling.NEAREST)
    return ImageChops.difference(projection,row).resize((1,projection.height),Image.Resampling.BOX).convert("L").tobytes()


def costs(projection,frame):
    small=frame.resize((8,6),Image.Resampling.BOX)
    return row_costs(projection,Image.frombytes("RGB",(48,1),small.tobytes()))


def peaks(scores,rate,limit=16):
    floor=min(scores)
    if floor>limit:return []
    candidates=[]
    for i in sorted((i for i,cost in enumerate(scores) if cost<=min(limit+1,floor+5)),key=scores.__getitem__):
        if all(abs(i/rate-p)>.32 for p in candidates):candidates.append(i/rate)
        if len(candidates)>12:return []
    return candidates


class Trajectory:
    def __init__(self,reference,query,rate,query_rate):
        self.reference=reference
        self.query=query
        self.rate=rate
        self.query_rate=query_rate
        self.ids=sorted({round((query.height-1)*n/18) for n in range(1,18)})
        self.columns={}
        self.times=[i/query_rate for i in self.ids]

    def column(self,k):
        if k not in self.columns:
            self.columns[k]=row_costs(self.reference,self.query.crop((0,k,48,k+1)))
        return self.columns[k]

    def affine(self,markers,cropped=False):
        columns=[self.column(k) for k in self.ids]
        floors=[min(col) for col in columns]
        groups=[peaks(col,self.rate,25 if cropped else 16) for col in columns]
        lines=[]
        for i in range(0,len(groups)-2,2):
            for j in range(i+3,len(groups),3):
                for a,b in product(groups[i],groups[j]):
                    rate=(b-a)/(self.times[j]-self.times[i])
                    if not .25<=rate<=4:continue
                    start=a-self.times[i]*rate
                    indices=[round((start+t*rate)*self.rate) for t in self.times]
                    if min(indices)<0 or max(indices)>=self.reference.height:continue
                    errors=[c[k] for c,k in zip(columns,indices)]
                    # A narrow crop has less spatial information in the source
                    # index. Rank by each frame's own retrieval error as well
                    # as absolute colour difference; verify against full frames.
                    if cropped:
                        fits=sum(errors)<=19*len(errors) and sum(e-f for e,f in zip(errors,floors))<=6*len(errors) and sum(e>29 for e in errors)<=1
                    else:
                        fits=sum(errors)<=10*len(errors) and sum(e>18 for e in errors)<=1
                    if fits:
                        lines.append((sum(errors)/len(errors),[start+t*rate for t in markers]))
        distinct=[]
        best=min((cost for cost,_ in lines),default=0)
        for cost,line in sorted(lines):
            if cost>best+1.5:break
            if all(max(abs(p-q) for p,q in zip(line,other))>.25 for other in distinct):
                distinct.append(line)
        return distinct if len(distinct)<=6 else []

    def shot(self,t):
        # A cut may fall on either side of the selected frame. Compare a
        # continuous half-second on each available side, including the centre.
        k=min(self.query.height-1,round(t*self.query_rate))
        centre=self.column(k)
        sides=[]
        for sign in (-1,1):
            side=[]
            for step in range(1,max(2,round(self.query_rate*.65))+1):
                q=k+sign*step
                if not 0<=q<self.query.height:break
                side.append((round(sign*step*self.rate/self.query_rate),self.column(q)))
            if len(side)>=2:sides.append(side)
        candidates=[]
        floor=min(centre)
        for i,cost in enumerate(centre):
            if cost>min(17,floor+8):continue
            errors=[sum(col[i+d] for d,col in side)/len(side) for side in sides
                    if all(0<=i+d<len(centre) for d,_ in side)]
            if errors:candidates.append((cost+min(errors),i/self.rate+t-k/self.query_rate))
        found=[]
        for cost,p in sorted(candidates):
            if cost>12 or (found and cost>found[0][0]+3):break
            if all(abs(p-q)>.34 for _,q in found):found.append((cost,p))
        return found if len(found)<=8 else []

    def covers(self,markers,positions):
        # Intermediate frames must also occur on a recovered shot, including
        # footage between the five times exposed in the comparison dialog.
        for k,t in zip(self.ids,self.times):
            col=self.column(k)
            visible=[]
            for marker,p in zip(markers,positions):
                i=round((t+p-marker)*self.rate)
                if 0<=i<len(col):visible.append(min(col[max(0,i-1):i+2]))
            if not visible or min(visible)>17:return False
        return True


def crop_frame(image,left,width):
    w,h=image.size
    return image.resize((48,36),Image.Resampling.BOX,(left*w,0,min(w,(left+width)*w),h))


@lru_cache(maxsize=192)
def _decoded(path,stamp,t):
    from io import BytesIO
    raw=video_frame(path,t,320)
    if raw:
        with Image.open(BytesIO(raw)) as image:return image.convert("RGB")
    return None


def frame_reader(path):
    try:stat=Path(path).stat()
    except OSError:return lambda t:None
    stamp=(stat.st_mtime_ns,stat.st_size)
    return lambda t:_decoded(path,stamp,round(t,3))


def verify_position(target,coarse,source_length,read,left,width,steps=(0,-.04,.04,-.08,.08,-.125,.125,-.18,.18)):
    best=None
    for delta in steps:
        t=round(coarse+delta,3)
        if not 0<=t<source_length:continue
        image=read(t)
        if image is None:continue
        frame=crop_frame(image,left,width)
        diff=ImageChops.difference(target,frame)
        mean=sum(ImageStat.Stat(diff).mean)/3
        if mean>7 or max(diff.resize((8,6),Image.Resampling.BOX).tobytes())>42:continue
        score=(mean,abs(delta))
        if best is None or score<best[0]:best=(score,t,frame)
        if mean<.05:break
    return best


def spatial_views(aspect_difference):
    if abs(aspect_difference)<=.025:return [(0.,1.)]
    width=math.exp(aspect_difference)
    if not .2<=width<=.85:return []
    extent=1-width
    steps=max(2,2*math.ceil(extent*WIDTH/2))
    return [(extent*i/steps,width) for i in range(steps+1)]


def register_view(left,width,positions,read,targets):
    # The coarse strip is only 32 pixels wide. Resolve subpixel crop offsets
    # against actual source frames before checking the five times independently.
    pairs=[(target,frame) for target,t in zip(targets,positions) if t>=0 and (frame:=read(t)) is not None]
    if len(pairs)<3:return left
    step=width/96
    radius=math.ceil(1/(WIDTH*step))
    offsets={max(0,min(1-width,left+i*step)) for i in range(-radius,radius+1)}
    def error(x):
        distances=[sum(ImageStat.Stat(ImageChops.difference(target,crop_frame(frame,x,width))).mean) for target,frame in pairs]
        return sum(sorted(distances)[:3]),abs(x-left)
    return min(offsets,key=error)


def match(path,clip,length,markers,source,source_length,original,strip,check_motion):
    if not strip:return None
    options=[]
    for left,width in spatial_views(clip.aspect-original.aspect):
        proj=strip.projection(left,width)
        columns=[costs(proj,frame) for frame in clip.frames]
        minima=[min(column) for column in columns]
        if max(minima)<=(25 if width<1 else 16) and sum(minima)<=(85 if width<1 else 55):
            options.append((sum(minima),left,width))
    if not options:return None
    query=build(path,length)
    if not query:return None
    query_view=query.projection(0,1)
    source_frame=frame_reader(source)
    clip_frame=frame_reader(path)
    verified=[]
    best_coarse=min(row[0] for row in options)
    for cost,left,width in sorted(options):
        if cost>best_coarse+10:break
        track=Trajectory(strip.projection(left,width),query_view,strip.rate,query.rate)
        lines=track.affine(markers,width<1)
        if width<1:
            anchors=lines[0] if lines else [group[0][1] for t in markers if (group:=track.shot(t))]
            if len(anchors)!=len(markers):continue
            left=register_view(left,width,anchors,source_frame,clip.frames)
        @lru_cache(maxsize=80)
        def check(i,p):
            return verify_position(clip.frames[i],p,source_length,source_frame,left,width)
        @lru_cache(maxsize=160)
        def neighbour(i,p,rate):
            # Score an additional frame inside the shot, with a narrower seek
            # tolerance so a stationary lookalike cannot hide a bad offset.
            scores=[]
            for step in (-.32,.32):
                if not 0<=markers[i]+step<length:continue
                other=clip_frame(markers[i]+step)
                if other is None:continue
                margin=min(.08,abs(step*rate)/3)
                record=verify_position(crop_frame(other,0,1),p+step*rate,source_length,source_frame,left,width,(0,-margin/2,margin/2,-margin,margin))
                if record:scores.append(record[0][0])
            return min(scores) if scores else None
        def proposals():
            previous=len(verified)
            for line in lines:yield line,True
            if len(verified)>previous:return
            single=[]
            for i,t in enumerate(markers):
                matches=[]
                for cost,p in track.shot(t):
                    record=check(i,p)
                    if record:
                        context=neighbour(i,record[1],1.)
                        if context is not None:matches.append((record[0][0]+context+cost*.3,p))
                matches.sort()
                if not matches or (len(matches)>1 and matches[1][0]<=matches[0][0]+.3):break
                single.append(matches[0][1])
            if len(single)==len(markers):yield single,False
        for proposal,linear in proposals():
            records=[check(i,p) for i,p in enumerate(proposal)]
            if not all(records):continue
            positions=[r[1] for r in records]
            if not linear and not track.covers(markers,positions):continue
            rate=median((positions[j]-p)/(markers[j]-markers[i]) for i,p in enumerate(positions) for j in range(i+1,len(positions)))
            offsets=[p-t*rate for p,t in zip(positions,markers)]
            residual=max(offsets)-min(offsets)
            if linear and (not .25<=rate<=4 or residual>.19):continue
            if not check_motion(clip.frames,[r[2] for r in records]):continue
            context=[neighbour(i,p,round(rate,3) if linear else 1.) for i,p in enumerate(positions)]
            if any(error is None for error in context):continue
            error=(sum(r[0][0] for r in records)+sum(context))/len(records)
            if linear:error+=residual*3
            match={"start":round(max(0,median(offsets)),3) if linear else positions[0],"positions":positions,
                   "mask":"完整画面","view":[left,width],"rate":round(rate,3) if linear else None}
            verified.append((error,match))
    if not verified:return None
    verified.sort(key=lambda pair:pair[0])
    best,match=verified[0]
    for error,item in verified[1:]:
        if error>best+.45:break
        if any(abs(a-b)>.38 for a,b in zip(item["positions"],match["positions"])):return None
    return match
