"""Find renditions and excerpts of project videos and show their frame evidence for review."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from statistics import median
from pathlib import Path
import base64
import io
import math
import ntpath

from PIL import Image, ImageChops, ImageStat
from manifest_projects import plain_local
from media_preview import ffmpeg_executable, media_duration, video_frame
from project_video_timeline import timeline, candidate_offsets
import project_video_edits as edits


FORMATS=("mp4","m4v","mov","mkv","webm","avi","wmv","flv","mpg","mpeg","m2ts","3gp","rmvb","vob")
EVIDENCE="时长接近，片头、中段和片尾的多处画面与项目原片吻合"
EDIT_EVIDENCE="五处画面及动作与项目原片的对应时段吻合"
FRACTIONS=(.08,.27,.50,.72,.92)


def available():
    decoder=ffmpeg_executable()
    return bool(decoder and Path(decoder).with_name("ffprobe.exe").is_file())


def duration(path):
    if plain_local(Path(path)):
        seconds=media_duration(path)
        if seconds and seconds>=2:
            return seconds
    return None


def comparable_lengths(a,b):
    return abs(a-b)<=min(.8,max(.19,min(a,b)*.003))


@dataclass
class Sample:
    aspect: float
    frames: tuple


def times(seconds):
    return [round(seconds*f,3) for f in FRACTIONS]


def sample_frame(path,t):
    raw=video_frame(path,t,192)
    if not raw:return None
    with Image.open(io.BytesIO(raw)) as img:
        w,h=img.size
        if min(w,h)<16:return None
        return math.log(w/h),img.convert("RGB").resize((48,36),Image.Resampling.BOX)


def sample(path,seconds):
    return sample_positions(path,times(seconds))


def sample_positions(path,positions):
    frames=[sample_frame(path,t) for t in positions]
    if not all(frames):return None
    aspects,images=zip(*frames)
    if max(aspects)-min(aspects)>.025:return None
    return Sample(aspects[0],images)


def difference(first,second):
    pixels=ImageChops.difference(first,second)
    mean=sum(ImageStat.Stat(pixels).mean)/3
    local=max(pixels.resize((8,6),Image.Resampling.BOX).tobytes())
    return mean,local


def informative(clip):
    # A logo or one still repeated for the whole duration cannot identify a video.
    if sum(max(ImageStat.Stat(f).stddev)>=12 for f in clip.frames)<3:return False
    return any(a.tobytes()!=b.tobytes() for a,b in zip(clip.frames,clip.frames[1:]))


def matching_motion(first,second):
    # Compare changes at the same pixels. A common background, static poster or
    # similar opening does not establish that both clips contain the same action.
    first_energy=second_energy=agreement=0
    for index in range(1,len(first.frames)):
        frames=(first.frames[index-1],first.frames[index],second.frames[index-1],second.frames[index])
        for a,b,c,d in zip(*(frame.tobytes() for frame in frames)):
            left,right=b-a,d-c
            first_energy+=left*left
            second_energy+=right*right
            agreement+=left*right
    samples=(len(first.frames)-1)*len(first.frames[0].tobytes())
    if min(first_energy,second_energy)<samples*.25:return False
    return agreement>0.5*math.sqrt(first_energy*second_energy)


def aligned_positions(left,right,source,length):
    if abs(left.aspect-right.aspect)>.025:return None
    distances=[difference(a,b) for a,b in zip(left.frames,right.frames)]
    bad=[i for i,(mean,local) in enumerate(distances) if mean>7 or local>42]
    positions=times(length)
    if len(bad)>1:return None
    if bad:
        # A change in frame rate can place a sampled instant on opposite sides
        # of a cut. Require the same visual evidence from an adjacent frame.
        i=bad[0]
        alternatives=[]
        for offset in (-.04,.04,-.08,.08):
            t=round(positions[i]+offset,3)
            if not 0<=t<length:continue
            alternate=sample_frame(source,t)
            if not alternate or abs(alternate[0]-left.aspect)>.025:continue
            mean,local=difference(left.frames[i],alternate[1])
            if mean<=7 and local<=42:alternatives.append((mean,abs(offset),t,alternate[1]))
        if not alternatives:return None
        _,_,positions[i],frame=min(alternatives,key=lambda row:row[:3])
        right=Sample(right.aspect,(*right.frames[:i],frame,*right.frames[i+1:]))
    if not matching_motion(left,right):return None
    return positions


# Each comparison uses the same visible region for every frame. Never pick a
# new area per frame that happens to agree with unrelated footage.
MASKS={"完整画面":None,"底部字幕":(0,27,48,36),"右上角画中画":(32,0,48,13),
       "左上角画中画":(0,0,16,13),"右下角画中画":(32,23,48,36),"左下角画中画":(0,23,16,36)}


def masked(clip,region):
    if region is None:return clip
    frames=[]
    for frame in clip.frames:
        image=frame.copy()
        image.paste(0,region)
        frames.append(image)
    return Sample(clip.aspect,tuple(frames))


def edited_pair(left,right):
    if not right or abs(left.aspect-right.aspect)>.025:return None
    for name,region in MASKS.items():
        a,b=masked(left,region),masked(right,region)
        if all(mean<=7 and local<=42 for mean,local in (difference(x,y) for x,y in zip(a.frames,b.frames))) and matching_motion(a,b):
            return name
    return None


def nearby_frames(clip,markers,source,source_length,start,frame_at):
    # Re-encoding across frame rates can choose a different neighbour at each
    # position. Keep the five selected times in order and enforce a common offset.
    active={name:[] for name in MASKS}
    for target,t in zip(clip.frames,markers):
        best={}
        for delta in (0,-.04,.04,-.08,.08,-.125,.125,-.17,.17):
            at=round(start+t+delta,3)
            if not 0<=at<source_length:continue
            frame=frame_at(source,at)
            if not frame or abs(clip.aspect-frame[0])>.025:continue
            pixels=ImageChops.difference(target,frame[1])
            for name in active:
                region=MASKS[name]
                diff=pixels
                if region:
                    diff=pixels.copy()
                    diff.paste(0,region)
                mean=sum(ImageStat.Stat(diff).mean)/3
                local=max(diff.resize((8,6),Image.Resampling.BOX).tobytes())
                distance=(mean,local,abs(delta))
                if mean<=7 and local<=42 and (name not in best or distance<best[name][0]):
                    best[name]=(distance,at,frame[1])
        active={name:[*active[name],record] for name,record in best.items()}
        if not active:return None
    for name,records in active.items():
        positions=[r[1] for r in records]
        offsets=[p-t for p,t in zip(positions,markers)]
        if max(offsets)-min(offsets)>.205:continue
        region=MASKS[name]
        other=Sample(clip.aspect,tuple(r[2] for r in records))
        if matching_motion(masked(clip,region),masked(other,region)):
            return {"start":round(max(0,median(offsets)),3),"mask":name,"positions":positions}
    return None


def edit_match(clip,length,source,source_length,original,get_index,frame_at=sample_frame):
    markers=times(length)
    if comparable_lengths(length,source_length):
        name=edited_pair(clip,original)
        if name:return {"start":0,"mask":name,"positions":times(source_length)}
        return nearby_frames(clip,markers,source,source_length,0,frame_at)
    if source_length<length:return None
    index=get_index(source,source_length)
    if index is None:return None
    offsets=candidate_offsets(index,clip.frames,markers,source_length,length)
    found=None
    for coarse in offsets:
        if found and abs(coarse-found["start"])<.38:continue
        match=nearby_frames(clip,markers,source,source_length,coarse,frame_at)
        if match:
            if found and abs(found["start"]-match["start"])>.35:return None
            if not found:found=match
    return found


class Originals:
    def __init__(self,sources,get_index=timeline,get_edits=None):
        self.originals=[]
        self.get_index=get_index
        self.get_edits=get_edits or lru_cache(maxsize=2)(edits.build)
        self.frame_at=lru_cache(maxsize=512)(sample_frame)
        self.paths=set()
        for source,owners in sources.items():
            length=duration(source)
            clip=sample(source,length) if length else None
            if clip:
                self.paths.add(ntpath.normcase(source))
                row=(source,owners,length,clip)
                self.originals.append(row)

    def candidates(self,path):
        length=duration(path)
        if not length:return {}
        peers=[row for row in self.originals if row[2]>=length*.25]
        if not peers:return {}
        clip=sample(path,length)
        if not clip:return None
        if not informative(clip):return {}
        matches=defaultdict(list)
        def motion(a,b):
            return matching_motion(Sample(clip.aspect,a),Sample(clip.aspect,b))
        for source,owners,source_length,original in peers:
            delta=clip.aspect-original.aspect
            if not edits.spatial_views(delta):continue
            result=source
            if abs(delta)>.025 or not comparable_lengths(length,source_length) or aligned_positions(clip,original,source,source_length) is None:
                edit=None
                if abs(delta)<=.025:
                    edit=edit_match(clip,length,source,source_length,original,self.get_index,self.frame_at)
                if not edit:
                    edit=edits.match(path,clip,length,times(length),source,source_length,original,self.get_edits(source,source_length),motion)
                if not edit:continue
                result={"source":source,**edit}
            for owner in owners:
                matches[owner].append(result)
        # A shared clip may belong to multiple projects. Within a project, two plausible
        # originals give no basis for naming either of them as the source.
        return {pid:paths[0] for pid,paths in matches.items() if len(paths)==1}


def pair_positions(path,source,hint=None):
    left,right=duration(path),duration(source)
    if not left or not right:return None
    a=sample(path,left)
    if not a or not informative(a):return None
    if hint and hint.get("source")==source:
        positions=hint.get("positions")
        if not isinstance(positions,list) or len(positions)!=len(FRACTIONS) or not all(isinstance(t,(int,float)) and 0<=t<right for t in positions):return None
        if "view" in hint:
            view=hint["view"]
            if not isinstance(view,list) or len(view)!=2 or not all(isinstance(n,(int,float)) and math.isfinite(n) for n in view):return None
            x,width=view
            if not (0<=x<1 and 0<width<=1 and x+width<=1.000001):return None
            read=edits.frame_reader(source)
            frames=[read(t) for t in positions]
            if any(frame is None for frame in frames):return None
            cropped=Sample(a.aspect,tuple(edits.crop_frame(frame,x,width) for frame in frames))
            if all(mean<=7 and local<=42 for mean,local in map(difference,a.frames,cropped.frames)) and matching_motion(a,cropped):
                return ((left,times(left)),(right,positions))
            return None
        b=sample_positions(source,positions)
        if edited_pair(a,b):return ((left,times(left)),(right,positions))
        return None
    if not comparable_lengths(left,right):return None
    b=sample(source,right)
    if a and b and informative(a) and informative(b):
        aligned=aligned_positions(a,b,source,right)
        if aligned:return ((left,times(left)),(right,aligned))
    return None


def valid_pair(path,source,hint=None):
    return pair_positions(path,source,hint) is not None


def comparison(path,source,hint=None):
    positions=pair_positions(path,source,hint)
    if not positions:raise ValueError("已无法复现两段视频的画面匹配，请检查原件后重新识别。")
    result=[]
    for name,(length,markers) in zip((path,source),positions):
        frames=[]
        for t in markers:
            raw=video_frame(name,t,480)
            if not raw:raise ValueError("无法读取视频画面，请检查原件后重新核对。")
            with Image.open(io.BytesIO(raw)) as frame,io.BytesIO() as output:
                frame.convert("RGB").save(output,format="JPEG",quality=83)
                data=base64.b64encode(output.getvalue()).decode("ascii")
            frames.append({"time":t,"src":"data:image/jpeg;base64,"+data})
        result.append({"path":name,"key":ntpath.normcase(name),"name":ntpath.basename(name),"size":f"{length:.1f} 秒","frames":frames})
    edit={"start":hint["start"],"mask":hint["mask"]} if hint else None
    if hint and "view" in hint:
        edit.update(rate=hint["rate"],cropped=hint["view"][1]<1)
    return {"videos":result,"edit":edit}
