"""Project input intake, image generation briefs, and immutable registered cels."""
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

REQUESTS = {
    "audio":"歌曲音频（整首 WAV、M4A、MP3 等）",
    "lyrics":"与音频对应的 LRC 或 SRT 歌词",
    "references":"人物或场景示例图片（一张图也可以同时说明两者）",
    "direction":"剧情走向（直接发文字，或上传剧情文档）"
}
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+"."+uuid.uuid4().hex+".part")
    tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),"utf8")
    os.replace(tmp,path)
def read(path):return json.loads(path.read_text("utf-8-sig"))
def digest(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def file_hash(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def image_hash(im):
    rgba=im.convert("RGBA")
    return hashlib.sha256(str(rgba.size).encode()+rgba.tobytes()).hexdigest()
def asset_id(s):
    if not isinstance(s,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}",s):
        raise ValueError("素材 ID 请用英文小写字母开头的小写路径名："+str(s))
    return s
def missing(cfg,root):
    absent=[]
    for key in REQUESTS:
        value=cfg.get(key)
        ok=bool(value)
        if ok and key in ("audio","lyrics"):ok=isinstance(value,str) and (root/value).is_file()
        if ok and key=="lyrics":ok=Path(value).suffix.lower() in (".srt",".lrc")
        if ok and key=="references":ok=isinstance(value,list) and all(isinstance(r,dict) and (root/r.get("path","")).is_file() for r in value)
        if ok and key=="direction":ok=isinstance(value,str) and bool(value.strip())
        if not ok:absent.append(key)
    return absent
class Project:
    def __init__(self,path):
        from PIL import Image, ImageOps
        self.cfg=read(path);self.root=path.resolve().parent
        needed=missing(self.cfg,self.root)
        if needed:raise ValueError("请补充："+"；".join(REQUESTS[k] for k in needed))
        self.art=self.root/".arcade-art"
        settings = self.art/"defaults.json"
        self.new_collection = not settings.exists() and not any(self.art.glob("*/registered.json"))
        default_grid = read(settings)["pixel_grid"] if settings.exists() else ("fine" if self.new_collection else "classic")
        self.pixel_grid = self.cfg.get("pixel_grid", default_grid)
        self.refs={}
        for ref in self.cfg["references"]:
            key=asset_id(ref["id"]);src=(self.root/ref["path"]).resolve()
            if key in self.refs:raise ValueError("示例图 ID 重复："+key)
            with Image.open(src) as im:
                px=image_hash(ImageOps.exif_transpose(im))
            self.refs[key]=dict(path=str(src),sha256=file_hash(src),pixels=px,role=ref.get("role","风格与造型"))
        self.design={}
        for item in self.cfg.get("design",[]):
            key=asset_id(item["id"])
            if key in self.design:raise ValueError("重复素材 ID："+key)
            if item.get("kind") not in ("character","scene","foreground"):raise ValueError("未知素材种类："+key)
            if not item.get("prompt","").strip() or not item.get("refs") or set(item["refs"])-self.refs.keys():raise ValueError("请指定当次示例图和美术说明："+key)
            if set(item.get("uses",[]))-self.design.keys():raise ValueError("请先列出要参考的角色或场景母版："+key)
            for axis in ("cols","rows"):
                if not 1<=int(item.get(axis,1))<=16:raise ValueError("无效动作格数："+key)
            self.design[key]=item
        if not {"character","scene"}<={v["kind"] for v in self.design.values()}:raise ValueError("助手需根据剧情编制本项目的人物和场景美术任务 design")
    def materials(self,key):
        spec=self.design[key]
        return [self.refs[k]["path"] for k in spec["refs"]]+[str(self.record(k)["original_path"]) for k in spec.get("uses",[])]
    def signature(self,key):
        spec=self.design[key]
        return digest([self.cfg["direction"],spec,[(k,self.refs[k]["sha256"]) for k in spec["refs"]],
                       [(k,self.record(k)["generation"]) for k in spec.get("uses",[])]])
    def record(self,key):
        if key not in self.design:raise ValueError("当前项目未设计此素材："+key)
        p=self.art/key/"registered.json"
        if not p.is_file():raise ValueError("请按本次参考图生成并登记："+key)
        rec=read(p)
        if rec["basis"]!=self.signature(key):raise ValueError("参考图、剧情或母版已更新，请重做："+key)
        directory=p.parent/rec["generation"]
        original=directory/"master.png"
        if not original.is_file() or file_hash(original)!=rec["master_hash"]:raise ValueError("生成母版缺失或已变更："+key)
        cels=[]
        for name,sha in rec["cells"]:
            cel=directory/name
            if not cel.is_file() or file_hash(cel)!=sha:raise ValueError("动作或场景文件完整性错误："+key)
            cels.append(str(cel))
        return dict(rec,original_path=str(original),paths=cels)
    def briefs(self):
        from camera import grid_size
        width, height = grid_size(self.pixel_grid)
        records=[]
        for key,d in self.design.items():
            layout=f'{d.get("cols",1)} 列 × {d.get("rows",1)} 行等大像素格，按行排列'
            framing={"character":"横版游戏全身小人，侧面，同一脚底基准、头身比例和服装，透明背景，每格有留白。",
                     "scene":"无人物、无文字的横版 16:9 游戏空景。按分镜取景，描出地面透视，为镜头移动留足四周画面和小人活动区。",
                     "foreground":"与对应背景同一视点和地平线的透明前景遮挡层，保留遮挡轮廓。穿窗时窗洞透明，前后景分开画。"}[d["kind"]]
            records.append(dict(id=key,kind=d["kind"],references=[self.refs[k]["path"] for k in d["refs"]],
                                add_generated_masters=d.get("uses",[]),transparent_background=d["kind"]!="scene",
                                prompt=f"根据随附示例图重新设计此项目的 {key}。剧情：{self.cfg['direction']}。{d['prompt']}。{framing} {layout}。8-bit 街机像素画，按 {width}×{height} 场景原生网格创作，每个空景格都留足该分辨率的真实细节。角色按其出镜尺寸刻画轮廓，有限调色板，像素边缘清楚，无抗锯齿。不要文字、边框、水印或 HUD。"))
        return records
    def register(self,key,path):
        from PIL import Image, ImageOps
        spec=self.design[key];basis=self.signature(key)
        with Image.open(path) as source:im=ImageOps.exif_transpose(source).convert("RGBA")
        if image_hash(im) in {r["pixels"] for r in self.refs.values()}:raise ValueError("此图与上传的示例图片像素相同，请先创作本次游戏素材")
        cols=int(spec.get("cols",1));rows=int(spec.get("rows",1))
        gen=digest([basis,image_hash(im)])
        dest=self.art/key/gen;dest.mkdir(parents=True,exist_ok=True)
        im.save(dest/"master.png")
        cells=[]
        for y in range(rows):
            for x in range(cols):
                tile=im.crop((round(x*im.width/cols),round(y*im.height/rows),round((x+1)*im.width/cols),round((y+1)*im.height/rows)))
                if spec["kind"]=="scene":
                    tile=ImageOps.fit(tile.convert("RGB"),(480,270),method=Image.Resampling.NEAREST)
                else:
                    alpha=tile.getchannel("A").point(lambda a:255 if a>=128 else 0)
                    if not alpha.getbbox() or alpha.getextrema()!=(0,255):raise ValueError("请生成透明背景且包含可见像素的完整素材："+key)
                    tile.putalpha(alpha)
                    if spec["kind"]=="foreground":tile=ImageOps.fit(tile,(480,270),method=Image.Resampling.NEAREST)
                cells.append(tile)
        if spec["kind"]=="character":
            # Trim the union, not each animation frame, to preserve foot and head positions.
            boxes=[c.getchannel("A").getbbox() for c in cells]
            box=(min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes))
            cells=[c.crop(box) for c in cells]
        files=[]
        for i,cel in enumerate(cells):
            name=f"{i:03}.png";cel.save(dest/name);files.append([name,file_hash(dest/name)])
        if self.new_collection:
            write(self.art/"defaults.json", {"pixel_grid":"fine"})
        write(self.art/key/"registered.json",dict(id=key,kind=spec["kind"],generation=gen,basis=basis,master_hash=file_hash(dest/"master.png"),cells=files,references=spec["refs"]))

