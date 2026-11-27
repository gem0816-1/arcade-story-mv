"""Render lossless-source-audio deliveries and inspect the decoded result."""
import hashlib,json,subprocess as sp
from fractions import Fraction
from pathlib import Path
import numpy as np
from PIL import Image
from film import NEAR,NAVY,GOLD,caption

def output(*args):
    return sp.check_output([str(a) for a in args])
def probe(p):
    return json.loads(output("ffprobe","-v","error","-show_streams","-show_format","-of","json",p))
def stream(d,kind):
    return next(s for s in d["streams"] if s["codec_type"]==kind)
def seconds(s):
    return Fraction(int(s["duration_ts"]))*Fraction(s["time_base"]) if "duration_ts" in s else Fraction(s["duration"])
def pcm(path):
    return output("ffmpeg","-v","error","-i",path,"-map","0:a:0","-c:a","pcm_s32le","-f","hash","-hash","sha256","-").decode().strip()
def packets(path):
    v=json.loads(output("ffprobe","-v","error","-select_streams","a:0","-show_packets","-show_entries","packet=data_hash","-show_data_hash","sha256","-of","json",path))
    return [entry["data_hash"] for entry in v["packets"]]
def cover_qc(paths):
    result={}
    for p,sz in zip(paths,[(1080,1440),(1920,1080)],strict=True):
        with Image.open(p) as im:
            colors=im.getcolors(256)
            if im.size!=sz or not colors or len(colors)>16:raise ValueError("封面规格错误："+p.name)
            result[p.name]=dict(size=sz,colors=len(colors),sha256=hashlib.sha256(im.convert("RGB").tobytes()).hexdigest())
    return result
def picture_track(film,picture,start,stop):
    cmd=["ffmpeg","-y","-v","error","-f","rawvideo","-pixel_format","rgb24","-video_size",f"{film.size[0]}x{film.size[1]}","-framerate","30","-i","pipe:0","-vf","scale=1920:1080:flags=neighbor:out_color_matrix=bt709","-c:v","libx264","-crf","14","-preset","veryfast","-bf","0","-colorspace","bt709","-color_trc","bt709","-color_primaries","bt709","-pix_fmt","yuv420p","-video_track_timescale","48000","-movie_timescale","48000",str(picture)]
    proc=sp.Popen(cmd,stdin=sp.PIPE)
    try:
        for f in range(start,stop):proc.stdin.write(film.frame(f).tobytes())
        proc.stdin.close()
        if proc.wait():raise RuntimeError("视频编码失败")
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
def preview(film, work, start=None, duration=None):
    moving = next((r for r in film.timeline if film.cameras[r["shot"]]["mode"] != "fixed"), None)
    if start is None:
        start = moving["start"] if moving else 0
        stop = moving["stop"] if moving else film.total
    else:
        start = round(start*30)
        stop = film.total
    if start < 0 or start >= film.total or (duration is not None and duration <= 0):
        raise ValueError("预览起点应在曲内，长度须为正")
    frames = round(duration*30) if duration is not None else min(450,stop-start)
    stop = min(film.total,start+frames)
    if stop <= start:
        raise ValueError("预览至少要有一帧")
    dest = work/"镜头预览.mp4"
    picture_track(film,dest,start,stop)
    v = stream(probe(dest),"video")
    if int(v["nb_frames"]) != stop-start or (v["width"],v["height"]) != (1920,1080):
        raise ValueError("预览规格与选段不符")
    return dict(first_frame=start,frames=stop-start,pixel_grid=film.size,audio=False)

def encode(film,audio,w,source):
    picture=w/"picture.tmp.mp4";pic_time=w/"clock.tmp.mp4"
    picture_track(film,picture,0,film.total)
    ticks=max(1,round(seconds(source)*48000)-(film.total-1)*1600)
    filt=rf"setts=duration=if(eq(N\,{film.total-1})\,{ticks}\,DURATION)"
    output("ffmpeg","-v","error","-y","-i",picture,"-map","0:v:0","-c","copy","-bsf:v",filt,"-movie_timescale","48000","-video_track_timescale","48000",pic_time)
    ext=".mov" if source["codec_name"].startswith("pcm_") else ".mp4"
    file=w/(("MV-draft" if film.status=="draft" else "MV")+ext)
    if audio.suffix.lower() in (".mp4",".m4a",".mov") and source["codec_name"]=="eac3":
        import iso_audio
        if iso_audio.can_attach(pic_time,audio):
            iso_audio.attach(pic_time,audio,file)
            return file
    output("ffmpeg","-y","-v","error","-i",pic_time,"-i",audio,"-map","0:v:0","-map","1:a:0","-c","copy","-video_track_timescale","48000","-movie_timescale","48000",file)
    return file
def verify(movie,audio,source,film):
    info=probe(movie);v=stream(info,"video");a=stream(info,"audio")
    if (v["width"],v["height"],int(v["nb_frames"]))!=(1920,1080,film.total) or Fraction(v["r_frame_rate"])!=30:raise ValueError("成片画幅、帧率或总帧数错误")
    if abs(seconds(v)-seconds(source))>Fraction(1,30) or abs(seconds(a)-seconds(source))>Fraction(1,1000):raise ValueError("媒体时长不匹配")
    for k in ("codec_name","profile","channels","channel_layout","sample_rate"):
        if source.get(k) not in (None,"unknown","unspecified") and a.get(k)!=source[k]:raise ValueError("音轨属性不匹配："+k)
    if pcm(audio)!=pcm(movie):raise ValueError("原始音频与成片解码结果不同")
    count=None
    if not a["codec_name"].startswith("pcm_"):
        before=packets(audio);after=packets(movie)
        if before!=after:raise ValueError("压缩音频包内容不同")
        count=len(after)
    picks={(r["a"]+r["b"]-1)//2 for r in film.timeline}
    vocals={}
    for i,c in enumerate(film.cues):
        for k,f in enumerate(c["frames"]):vocals.setdefault(f,[]).append((i,k))
    f=0;worst=0;still=0;longest=0;prior=None
    proc=sp.Popen(["ffmpeg","-v","error","-i",str(movie),"-map","0:v:0","-vf","format=rgb24,scale=480:270:flags=neighbor","-fps_mode","passthrough","-f","rawvideo","-pix_fmt","rgb24","-"],stdout=sp.PIPE)
    try:
        while raw:=proc.stdout.read(480*270*3):
            im=np.frombuffer(raw,np.uint8).reshape(270,480,3)
            if f in picks:worst=max(worst,float(np.abs(im.astype(np.int16)-np.asarray(film.frame(f).resize((480,270), NEAR))).mean()))
            for i,k in vocals.get(f,[]):
                rail=film.active(f).index(i);layer=np.asarray(film.rail(i,k,rail>0))
                m=np.all(layer[:,:,:3]==[255,211,129],axis=2)&(layer[:,:,3]>127);h,w=m.shape
                x=423-w if rail else round(240-w/2);y=217 if rail else 239
                if not m.any() or x<52 or x+w>429:raise ValueError("当前字形不可见："+film.cues[i]["tokens"][k])
                rgb=im[y:y+h,x:x+w][m].astype(np.int16)
                if ((rgb[:,0]-rgb[:,2]>50)&(rgb[:,1]-rgb[:,2]>18)).mean()<.68:raise ValueError("当前字高亮与时间表不符："+film.cues[i]["text"])
            small=im[34:212:4,::4].astype(np.int16)
            still=still+1 if prior is not None and (np.abs(small-prior).max(2)>12).mean()<.0002 else 1
            prior=small;longest=max(longest,still);f+=1
    finally:
        proc.stdout.close()
        if proc.poll() is None and f!=film.total:proc.kill()
        proc.wait()
    if f!=film.total or worst>10 or proc.returncode:raise ValueError("成片解码或画面比对失败")
    return dict(pixel_grid=film.size,frames=f,beats=len(film.timeline),lyric_lines=len(film.cues),highlight_onsets_checked=sum(map(len,vocals.values())),timing=film.status,source_audio_decoded_equal=True,identical_audio_packets=count,near_static_stage_seconds=round(longest/30,3),needs_visual_review=longest>150,mean_pixel_error_max=round(worst,3))
def planning(film,w):
    from artwork import write
    from camera import LABELS
    rows=[];md=["| 起止时间 | 歌词 | 变化类型 | 具体画面 | UI 变化 |","|---|---|---|---|---|"]
    def tc(f):return f"{f//1800:02}:{(f%1800)/30:06.3f}"
    for r in film.timeline:
        shot=film.all_shots[r["shot"]];a,b=r["a"],r["b"]
        lines=[c["text"] for c in film.cues if c["frames"][0]<b and c["end"]>a]
        camera=film.cameras[r["shot"]]
        row=dict(**r,camera=camera,visual=shot.get("visual",shot["quest"]),lyrics=lines)
        rows.append(row)
        cols=[tc(a)+"–"+tc(b)," / ".join(lines) or "纯音乐","通关界面" if r["ending"] else shot.get("change","角色／场景"),row["visual"]+"（"+LABELS[camera["mode"]]+"）","固定片名与声场条" if r["ending"] else shot["quest"]]
        md.append("| "+" | ".join(str(x).replace("|","／").replace("\n"," ") for x in cols)+" |")
    (w/"节拍表.md").write_text("\n".join(md)+"\n","utf-8-sig");write(w/"timeline.json",rows);write(w/"timing.json",film.cues)
def sheets(film,w):
    from film import bitmap
    def page(items,prefix):
        for a in range(0,len(items),12):
            batch=items[a:a+12];im=Image.new("RGB",(960,162*math.ceil(len(batch)/3)),NAVY)
            for j,(picture,name) in enumerate(batch):
                pic=picture.copy();pic.thumbnail((318,139),NEAR)
                x=j%3*320;y=j//3*162
                im.paste(pic,(x+(320-pic.width)//2,y+(140-pic.height)//2),pic.getchannel("A") if pic.mode=="RGBA" else None)
                caption(im,(x+2,y+141,x+317,y+158),name,GOLD)
            im.save(w/f"{prefix}-{a//12+1:02}.png")
    import math
    page([(bitmap(paths[0]),key) for key,paths in film.assets.items()],"design")
    page([(film.frame((r["a"]+r["b"]-1)//2).resize((320,180),NEAR),f'{i+1:02}  '+film.all_shots[r["shot"]]["quest"]) for i,r in enumerate(film.timeline)],"storyboard")

