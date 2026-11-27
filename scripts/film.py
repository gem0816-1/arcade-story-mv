"""Pixel stages, camera paths, beat clock, karaoke and two native cover layouts."""
import bisect, math
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont,ImageOps
from camera import background_margin, camera_spec, finite, grid_size, pose, project as project_plane
from features import analyse
from lyrics import make_cues,read_rows
NEAR=Image.Resampling.NEAREST
FONT=ImageFont.truetype(str(next((Path(__file__).resolve().parents[1]/"assets/fonts").glob("*.ttf"))),12)
NAVY="#10172e"; BLUE="#799fb7"; GOLD="#ffd381"; WHITE="#fff1d6"; PINK="#dd88a4"; MINT="#99c4ac"
@lru_cache(2048)
def mask(text):
    im=Image.new("L",(max(1,math.ceil(FONT.getlength(text))),16))
    d=ImageDraw.Draw(im);d.fontmode="1";d.text((0,12),text,font=FONT,fill=255,anchor="ls")
    return im
def caption(im,box,text,ink=WHITE,max_scale=1,align="center"):
    if not text:return
    m=mask(str(text));bounds=m.getbbox()
    if not bounds:return
    m=m.crop(bounds);x,y,r,b=box
    scale=min(max_scale,(r-x+1)/m.width,(b-y+1)/m.height)
    m=m.resize((max(1,round(m.width*scale)),max(1,round(m.height*scale))),NEAR)
    x=x if align=="left" else (x+r-m.width+1)//2;y=(y+b-m.height+1)//2
    im.paste(ink,(x,y,x+m.width,y+m.height),m)
def box(im,bounds,edge=BLUE,fill=NAVY):
    x,y,r,b=bounds;c=3
    ImageDraw.Draw(im).polygon([(x+c,y),(r-c,y),(r,y+c),(r,b-c),(r-c,b),(x+c,b),(x,b-c),(x,y+c)],fill=fill,outline=edge)
def breaks(start,end,onsets,lyrics):
    length=end-start
    if length<=0:return [start]
    if 90<length<120:return [start,start+length//2,end]
    n=max(1,min(max(1,length//60),max(math.ceil(length/90),round(length/75))))
    points=[start];starts={c["frames"][0] for c in lyrics};ref=max(.001,float(np.percentile(onsets,95)))
    for j in range(1,n):
        ideal=round(start+length*j/n)
        lo=max(points[-1]+60,end-(n-j)*90,ideal-10);hi=min(points[-1]+90,end-(n-j)*60,ideal+10)
        points.append(max(range(lo,hi+1),key=lambda f:min(2,onsets[f]/ref)+1.6*(f in starts)-.08*abs(f-ideal)))
    return points+[end]
@lru_cache(96)
def bitmap(path):
    with Image.open(path) as im:return im.copy()
def palette_for(shapes):
    atlas=Image.new("RGB",(128,64+32*(len(shapes)-1)))
    for i,im in enumerate(shapes):
        cell=Image.new("RGB",(128,64 if i==0 else 32),NAVY)
        patch=im.copy();patch.thumbnail(cell.size,NEAR);cell.paste(patch,(0,0),patch.getchannel("A") if patch.mode=="RGBA" else None)
        atlas.paste(cell,(0,0 if i==0 else 64+(i-1)*32))
    return atlas.quantize(colors=16,dither=Image.Dither.NONE)
def reduced(im,palette):
    rgb=im.convert("RGB").quantize(palette=palette,dither=Image.Dither.NONE).convert("RGB")
    if im.mode=="RGBA":rgb.putalpha(im.getchannel("A"))
    return rgb
class Film:
    def __init__(self,project):
        self.project=project;self.cfg=cfg=project.cfg;self.title=cfg["title"].strip()
        if not self.title:raise ValueError("请填写本曲片名")
        self.records = {key: project.record(key) for key in project.design}
        self.assets = {key: record["paths"] for key, record in self.records.items()}
        self.size = grid_size(project.pixel_grid)
        self.scale = self.size[0] // 480
        self.shots=cfg.get("shots") or []
        if not self.shots:raise ValueError("助手需根据本次剧情填写 shots")
        self.ending=cfg.get("ending",self.shots[-1]);self.cover=cfg.get("cover",next((sh for sh in self.shots if sh.get("cast")),self.shots[0]))
        self.all_shots=self.shots+[self.ending,self.cover]
        self.cameras = [camera_spec(shot.get("camera", cfg.get("camera", "fixed"))) for shot in self.all_shots[:-1]] + [camera_spec("fixed")]
        self.spatial = None
        for shot, camera in zip(self.all_shots, self.cameras):
            self.require(shot["scene"],"scene")
            if "foreground" in shot:self.require(shot["foreground"],"foreground")
            if camera["mode"] == "spatial":
                from spatial import validate
                validate(camera, shot, self.assets)
            if camera["mode"] == "through" and not (shot.get("foreground") or shot.get("layers")):
                raise ValueError("穿越镜头需要有透明开口的本项目前景")
            scene_depth = finite(shot.get("scene_depth", 3.5))
            if scene_depth <= 0 or finite(shot.get("scene_overscan", background_margin(camera))) < 1:
                raise ValueError("远景深度须为正，远景留边倍数至少为 1")
            for layer in shot.get("layers", []):
                self.require(layer["asset"], "foreground")
            for obj in [*shot.get("layers", []), *shot.get("cast", [])]:
                if not 0 < finite(obj.get("depth", 1.9)) < scene_depth:
                    raise ValueError("人物和遮挡层深度须介于镜头起点与远景之间")
            if "foreground" in shot and not 0 < finite(shot.get("foreground_depth", .85)) < scene_depth:
                raise ValueError("前景深度须介于镜头起点与远景之间")
            for actor in shot.get("cast",[]):
                self.require(actor["asset"],"character")
                for k in ("x","foot","to_x","to_foot"):
                    if k in actor and not 0<=float(actor[k])<=(480 if k.endswith("x") else 270):raise ValueError("角色落点超出画布："+k)
                if not 1<=int(actor.get("height",53))<=240:raise ValueError("角色尺寸超出合理范围")
        if not self.cover.get("cast"):raise ValueError("请在 cover 或歌曲镜头中为封面指定本项目生成的角色")
    def require(self,k,kind):
        if k not in self.assets or self.project.design[k]["kind"]!=kind:raise ValueError(f"{k} 应是本项目已登记的 {kind}")
    def clock(self,total):
        self.total=total;p=self.project;cfg=self.cfg
        audio=p.root/cfg["audio"];lyrics=p.root/cfg["lyrics"]
        raw=read_rows(lyrics,cfg.get("duplicate_policy")=="first")
        self.cues=make_cues(raw,total,cfg.get("timing","acoustic"),p.root/cfg["alignment"] if cfg.get("alignment") else None,p.root/cfg.get("vocals",cfg["audio"]))
        self.status="supplied" if cfg.get("alignment") or all("marked" in c for c in raw) else cfg.get("timing","acoustic")
        self.bands,onsets=analyse(audio,total)
        finish=max(c["end"] for c in self.cues)
        explicit=any("at" in s for s in self.shots)
        if explicit:
            edges=[round(s["at"]*30) for s in self.shots]+[finish]
            if edges[0]!=0 or edges!=sorted(set(edges)):raise ValueError("镜头起点须从 0 递增，最后一拍应早于唱完")
        else:
            edges=breaks(0,finish,onsets,self.cues)
            if len(self.shots)>len(edges)-1:raise ValueError("分镜多于可用节拍；请填写 at 为每个镜头定时")
        self.timeline=[]
        for j,(a,b) in enumerate(zip(edges,edges[1:])):
            si=j if explicit else min(len(self.shots)-1,j*len(self.shots)//(len(edges)-1))
            split=breaks(a,b,onsets,self.cues) if explicit else [a,b]
            for t,e in zip(split,split[1:]):self.timeline.append(dict(a=t,b=e,shot=si,ending=False))
        tail=breaks(finish,total,onsets,self.cues)
        for a,b in zip(tail,tail[1:]):self.timeline.append(dict(a=a,b=b,shot=len(self.shots),ending=True))
        for i,row in enumerate(self.timeline):
            si=row["shot"];row["start"]=self.timeline[i-1]["start"] if i and self.timeline[i-1]["shot"]==si else row["a"]
            row["stop"]=row["b"]
        for i in range(len(self.timeline)-2,-1,-1):
            if self.timeline[i]["shot"]==self.timeline[i+1]["shot"]:self.timeline[i]["stop"]=self.timeline[i+1]["stop"]
        self.cuts=[r["a"] for r in self.timeline]
    @lru_cache(48)
    def palette(self,si):
        shot=self.all_shots[si]
        ids=[shot["scene"]]+[c["asset"] for c in shot.get("cast",[])]
        if "foreground" in shot:ids.append(shot["foreground"])
        ids.extend(layer["asset"] for layer in shot.get("layers", []))
        ids.extend(dict.fromkeys(face["asset"] for face in shot.get("surfaces", [])))
        return palette_for([bitmap(self.assets[k][0]) for k in ids])
    @lru_cache(40)
    def cel(self, si, key, k, height=0, flip=False):
        paths = self.assets[key]
        k %= len(paths)
        spec = self.project.design[key]
        if self.scale > 1 and spec["kind"] in ("scene", "foreground"):
            # Registration also keeps the original, before its classic-grid reduction.
            cols, rows = int(spec.get("cols", 1)), int(spec.get("rows", 1))
            x, y = k % cols, k // cols
            with Image.open(self.records[key]["original_path"]) as master:
                w, h = master.size
                tile = master.crop((round(x*w/cols), round(y*h/rows),
                                    round((x+1)*w/cols), round((y+1)*h/rows)))
            if spec["kind"] == "scene":
                tile = tile.convert("RGB")
            else:
                tile.putalpha(tile.getchannel("A").point(lambda n: 255 if n >= 128 else 0))
            tile = ImageOps.fit(tile, self.size, method=NEAR)
        else:
            tile = bitmap(paths[k])
        im = reduced(tile, self.palette(si))
        if height:
            im = im.resize((max(1, round(im.width*height/im.height)), height), NEAR)
        return ImageOps.mirror(im) if flip else im

    def stage(self, si, f, u):
        shot = self.all_shots[si]
        camera = self.cameras[si]
        moving = camera["mode"] != "fixed"
        position = pose(camera, u)
        tick = f//2*2
        idx = int(tick*shot.get("fps", 8)/30)
        bg = shot["scene"]
        im = self.cel(si, bg, idx % len(self.assets[bg]))
        if camera["mode"] == "spatial":
            if self.spatial is None:
                from spatial import SpatialStage
                self.spatial = SpatialStage(self)
            im = self.spatial.render(si, f, u, im)
        elif moving:
            im = project_plane(im, position, shot.get("scene_depth", 3.5),
                               shot.get("scene_overscan", background_margin(camera)), background=True)
        im = im.copy()
        planes = []
        for c in shot.get("cast", []):
            key = c["asset"]
            index = int(tick*c.get("fps", 8)/30) % len(self.assets[key])
            sprite = self.cel(si, key, index, round(c.get("height", 53)*self.scale), c.get("flip", False))
            x = round((c["x"] + (c.get("to_x", c["x"])-c["x"])*u)*self.scale)
            y = round((c["foot"] + (c.get("to_foot", c["foot"])-c["foot"])*u)*self.scale)
            planes.append((c.get("depth", 1.9), sprite, (x-sprite.width//2, y-sprite.height)))
        layers = list(shot.get("layers", []))
        if "foreground" in shot:
            layers.append({"asset": shot["foreground"], "depth": shot.get("foreground_depth", .85)})
        for layer in layers:
            key = layer["asset"]
            planes.append((layer.get("depth", .85), self.cel(si, key, idx % len(self.assets[key])), (0,0)))
        for depth, art, anchor in sorted(planes, key=lambda item: -item[0]):
            if moving:
                if art.size != self.size or anchor != (0,0):
                    plane = Image.new("RGBA", self.size)
                    plane.paste(art, anchor)
                else:
                    plane = art
                art = project_plane(plane, position, depth)
                if art is None:
                    continue
                anchor = (0,0)
            im.paste(art, anchor, art)
        fx = shot.get("fx")
        if fx:
            d = ImageDraw.Draw(im)
            for j in range(35):
                x = ((j*73+(tick//3 if fx != "stars" else 0))%480)*self.scale
                y = ((j*31+tick//2)%255)*self.scale
                if fx == "rain": d.line([(x,y),(x-self.scale,y+3*self.scale)],fill=BLUE)
                elif fx == "snow": d.point((x,y),fill=WHITE)
                elif fx == "embers": d.point((x,249*self.scale-y),fill=GOLD)
                elif fx == "stars" and (tick//5+j)%7<2: d.point((x,((j*29)%135)*self.scale),fill=WHITE)
        return im
    def visual(self,index,f):
        r=self.timeline[index];u=max(0,min(1,(f-r["start"])/max(1,r["stop"]-r["start"]-1)))
        return self.stage(r["shot"],f-r["start"],u)
    @lru_cache(2048)
    def rail(self,line,word,back):
        c=self.cues[line];sp=c["spans"];text=c["text"]
        def pos(i):
            if i==0:return 0
            if i>=len(sp):return len(text)
            start=sp[i][0];return start-1 if start and text[start-1]=="(" else start
        begin=0
        while True:
            end=begin+1
            while end<len(sp) and FONT.getlength(text[pos(begin):pos(end+1)])<=222:end+=1
            if begin<=word<end:break
            begin=end
        segment=text[pos(begin):pos(end)];m=mask(segment);layer=Image.new("RGBA",m.size)
        a=round(FONT.getlength(text[pos(begin):pos(word)]));b=round(FONT.getlength(text[pos(begin):pos(word+1)]))
        for x,z,col in [(0,a,WHITE),(a,b,GOLD)]:
            if z>x:layer.paste(col,(x,0,z,16),m.crop((x,0,z,16)))
        scale=min(1 if back else 1.5,335/layer.width)
        return layer.resize((max(1,round(layer.width*scale)),max(1,round(16*scale))),NEAR)
    def active(self,f):
        return sorted((i for i,c in enumerate(self.cues) if c["frames"][0]<=f<c["end"]),key=lambda i:(self.cues[i]["backing"],-self.cues[i]["time"]))
    def frame(self,f):
        i=bisect.bisect_right(self.cuts,f)-1;r=self.timeline[i];s=self.all_shots[r["shot"]];local=f-r["a"]
        im=self.visual(i,f)
        if i and local<3 and r["shot"]!=self.timeline[i-1]["shot"]:
            im=Image.composite(im,self.visual(i-1,r["a"]-1),dither_mask(self.size,local))
        ar=np.asarray(im).copy();ar[3::4]=(ar[3::4].astype("uint16")*245//255).astype("uint8");im=Image.fromarray(ar)
        stage = im
        im = Image.new("RGBA", (480, 270))
        d=ImageDraw.Draw(im);level=float(self.bands[f].mean())
        box(im,(5,4,142,28));caption(im,(10,7,69,18),s.get("name",self.cfg.get("player","旅人")),align="left")
        caption(im,(76,7,138,18),f"{s.get('metric','记忆')} {int(level*100)}%",GOLD)
        d.rectangle((12,21,65,23),fill="#363551");d.rectangle((12,21,12+int(level*53),23),fill=MINT)
        for k in range(3):d.point((76+k*8,22),fill=PINK);d.line((75+k*8,21,77+k*8,21),fill=PINK)
        box(im,(301,4,474,28),GOLD);caption(im,(307,7,336,24),"主线",GOLD);d.line((339,8,339,24),fill=BLUE)
        current="已结算" if r["ending"] else s["quest"];prior=self.all_shots[self.timeline[i-1]["shot"]].get("quest","") if i else current
        crossed=i and prior!=current and local<5 and not r["ending"]
        caption(im,(344,8,469,23),prior if crossed else current,BLUE if crossed else WHITE,align="left")
        if crossed:d.line((344,16,344+min(120,mask(prior).width),16),fill=BLUE)
        if r["ending"]:
            box(im,(151,44,329,75),GOLD);caption(im,(157,48,323,70),self.title,GOLD,2)
            for j,power in enumerate(self.bands[f]):
                x=195+j*9;d.rectangle((x,245-round(11*float(power)),x+4,245),fill=MINT if (j+i)%3 else GOLD)
        elif s.get("bubble"):
            area=s.get("bubble_box",[145,43,334,62]);box(im,area,MINT);x,y,rr,b=area
            caption(im,(x+4,y+2,rr-4,b-2),s["bubble"])
        for k,idx in enumerate(self.active(f)):
            cue=self.cues[idx];unit=bisect.bisect_right(cue["frames"],f)-1
            layer=self.rail(idx,unit,k>0)
            if k==0:
                box(im,(50,237,430,264));box(im,(52,239,428,262),BLUE);caption(im,(57,243,68,257),"♪",GOLD)
                x=round(240-layer.width/2);y=239
            else:
                x=423-layer.width;y=217;box(im,(x-12,215,430,234))
            im.paste(layer,(x,y),layer)
        overlay = im if self.scale == 1 else im.resize(self.size, NEAR)
        stage.paste(overlay, (0,0), overlay)
        return stage
    def covers(self,directory):
        si=len(self.all_shots)-1;s=self.cover;result=[]
        for vertical,w,h,outsize in [(True,120,160,(1080,1440)),(False,192,108,(1920,1080))]:
            scene=self.cel(si,s["scene"],0)
            cover_size = (w,h) if self.scale == 1 else tuple(v//(2 if self.scale == 2 else 1) for v in outsize)
            factor = cover_size[0]/w
            bg=ImageOps.fit(scene,cover_size,method=NEAR,centering=(s.get("focus",.5),.5))
            cast=s["cast"];xy=s.get("portrait" if vertical else "landscape")
            if xy is not None and len(xy)!=len(cast):raise ValueError("封面站位数量与小人数量不一致")
            for j,c in enumerate(cast):
                x,y,z=xy[j] if xy else (w*(.5+(j-(len(cast)-1)/2)*min(.27,.7/len(cast))),h*.82,h*(.27 if vertical else .31))
                cel=self.cel(si,c["asset"],0,round(z*factor),c.get("flip",False));x=round(x*factor);y=round(y*factor)
                pad=3 if vertical else 10
                if x-cel.width//2<pad*factor or x+(cel.width+1)//2>(w-pad)*factor or y>(h-9)*factor or y-cel.height<0:raise ValueError("请调整本项目封面小人的站位，让主角完整落在安全区")
                bg.paste(cel,(x-cel.width//2,y-cel.height),cel)
            art = bg
            bg = Image.new("RGBA", (w,h))
            left,right=(6,w-7) if vertical else (20,w-21);y=12 if vertical else 6
            box(bg,(left,y,right,y+27),GOLD);caption(bg,(left+3,y+3,right-3,y+23),self.title,GOLD,3)
            sub=self.cfg.get("subtitle","")
            if sub:box(bg,(left+8,y+29,right-8,y+42));caption(bg,(left+10,y+30,right-10,y+40),sub,WHITE)
            d=ImageDraw.Draw(bg);d.rectangle((0,h-10,w,h),fill=NAVY);caption(bg,(8,h-9,w-9,h-2),"PRESS START",WHITE)
            titles = bg.resize(cover_size, NEAR)
            art.paste(titles, (0,0), titles)
            bg=art.quantize(colors=16,dither=Image.Dither.NONE)
            name=directory/("cover-3x4.png" if vertical else "cover-16x9.png")
            bg.resize(outsize,NEAR).save(name,optimize=True);result.append(name)
        return result
yy,xx=np.indices((270,480))
rank=np.array([[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]])[(yy//2)%4,(xx//2)%4]
DITHER=[Image.fromarray(np.uint8(rank<z)*255) for z in (4,8,12)]


@lru_cache(9)
def dither_mask(size, step):
    return DITHER[step] if size == (480,270) else DITHER[step].resize(size, NEAR)
