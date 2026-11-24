"""Portable CLI for the current project's reference-led 8-bit MV."""
import argparse
import json
import math
import re
import sys
import tempfile
from pathlib import Path
sys.dont_write_bytecode=True
from artwork import REQUESTS,Project,missing,read,write

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command",choices=["start","brief","register","plan","covers","render"],nargs="?",default="start")
    ap.add_argument("--project",type=Path);ap.add_argument("--out",type=Path)
    ap.add_argument("--asset");ap.add_argument("--image",type=Path)
    argv=sys.argv[1:]
    if argv and re.fullmatch(r"制作\s*8\s*[- ]?bit\s*游戏像素风\s*MV",argv[0],re.I):
        argv=["start",*argv[1:]]
    args=ap.parse_args(argv)
    if args.command=="start":
        cfg=read(args.project) if args.project else {}
        keys=missing(cfg,args.project.resolve().parent if args.project else Path.cwd())
        if keys:print("请发我以下素材，可以分几次上传。\n"+"\n".join(f"{j}. {REQUESTS[k]}" for j,k in enumerate(keys,1)))
        else:print("四项素材已收齐，可以根据剧情和示例图设计本次角色与场景。")
        return
    if not args.project:ap.error("需要 --project 指向助手为本项目编制的 JSON")
    p=Project(args.project)
    if args.command=="register":
        if args.asset not in p.design or not args.image or not args.image.is_file():ap.error("需要本项目的 --asset 与新生成的 --image")
        p.register(args.asset,args.image);print("已登记",args.asset);return
    import media
    from lyrics import read_rows
    audio=p.root/p.cfg["audio"];src=media.stream(media.probe(audio),"audio")
    rows=read_rows(p.root/p.cfg["lyrics"],p.cfg.get("duplicate_policy")=="first")
    out=(args.out or p.root/"output").resolve();out.mkdir(parents=True,exist_ok=True)
    if args.command=="brief":
        write(out/"美术任务.json",dict(direction=p.cfg["direction"],duration_seconds=float(media.seconds(src)),lyrics_lines=len(rows),tasks=p.briefs()))
        print(out/"美术任务.json");return
    from film import Film
    film=Film(p)
    with tempfile.TemporaryDirectory(dir=out,prefix=".render-") as temp:
        work=Path(temp);checks={}
        if args.command!="covers":
            film.clock(math.ceil(media.seconds(src)*30));media.planning(film,work)
            if args.command=="plan":media.sheets(film,work)
            if args.command=="render":
                movie=media.encode(film,audio,work,src);checks.update(media.verify(movie,audio,src,film))
        if args.command in ("covers","render"):checks["covers"]=media.cover_qc(film.covers(work))
        checks["artwork"]={key:dict(generation=p.record(key)["generation"],references=p.design[key]["refs"]) for key in p.design}
        write(work/("checks-"+args.command+".json"),checks)
        for file in work.iterdir():
            if file.is_file() and ".tmp." not in file.name:file.replace(out/file.name)
    print(args.command,out)
if __name__=="__main__":main()

