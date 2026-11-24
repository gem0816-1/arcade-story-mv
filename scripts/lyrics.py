"""Subtitle input, frame validation and word timing for the 30 fps lyric rail."""
import json
import math
import re
import subprocess
from pathlib import Path

FPS = 30
STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
WORD = re.compile(r"[\u3400-\u9fff]|[A-Za-zÀ-ÿ0-9]+(?:['’\-][A-Za-zÀ-ÿ0-9]+)*|[^\W_]", re.UNICODE)
INNER = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>")
def seconds(m):
    return 60*int(m[1]) + float(m[2].replace(":", "."))
def srt_time(s):
    h, m, sec = s.replace(",", ".").split(":")
    return 3600*int(h) + 60*int(m) + float(sec)
def read_rows(path, first_at_time=False):
    raw = path.read_text(encoding="utf-8-sig")
    rows = []
    if path.suffix.lower() == ".srt":
        for b in re.split(r"\n\s*\n", raw.strip()):
            lines=b.strip().splitlines()
            if lines and lines[0].isdigit(): lines=lines[1:]
            a,end=lines[0].split(" --> ")
            rows.append(dict(time=srt_time(a), until=srt_time(end), text=" ".join(lines[1:]).strip()))
    elif path.suffix.lower() == ".lrc":
        offset=re.search(r"(?im)^\[offset:\s*([+-]?\d+)\s*\]",raw)
        shift=-int(offset[1])/1000 if offset else 0
        for line in raw.splitlines():
            head=re.match(r"^(?:\[\d+:\d+(?:[.:]\d+)?\])+",line.strip())
            if not head:continue
            body=line.strip()[head.end():].strip()
            if not body:continue
            marks=list(INNER.finditer(body))
            text=INNER.sub("",body)
            for t in STAMP.finditer(head[0]):
                row=dict(time=round(seconds(t)+shift,5),text=text)
                if marks:
                    starts=[(len(INNER.sub("",body[:m.start()])),seconds(m)+shift) for m in marks]
                    lookup=dict(starts)
                    if any(word.start() not in lookup for word in WORD.finditer(text)):
                        raise ValueError("增强 LRC 需要为每个汉字或英文词标记起点："+text)
                    row["marked"]=[round(lookup[word.start()]*FPS) for word in WORD.finditer(text)]
                    if len(text) in lookup:row["until"]=lookup[len(text)]
                rows.append(row)
    else:raise ValueError("歌词请使用 UTF-8 LRC 或 SRT")
    rows.sort(key=lambda r:r["time"])
    unique=[];seen=set()
    for row in rows:
        key=row["time"] if first_at_time else (row["time"],row["text"])
        if key not in seen:unique.append(row);seen.add(key)
    if not unique:raise ValueError("没有读取到歌词时间码")
    return unique

def acoustic_starts(audio, rows, total):
    import numpy as np
    import torch
    import torchaudio
    bundle=torchaudio.pipelines.MMS_FA
    torch.set_num_threads(min(5,torch.get_num_threads()))
    model=bundle.get_model().eval()
    alphabet=bundle.get_dict()
    rate=bundle.sample_rate
    samples=np.frombuffer(subprocess.check_output(["ffmpeg","-v","error","-i",str(audio),"-map","0:a:0","-ac","1","-ar",str(rate),"-f","f32le","-"]),dtype="<f4").copy()
    result=[]
    with torch.inference_mode():
        for row in rows:
            start=max(0,row["time"]-.35);end=min(len(samples)/rate,row["limit"]/FPS+.08)
            if end-start<.05:raise ValueError("人声区间太短："+row["text"])
            ipa=[]
            for token in row["tokens"]:
                if re.search(r"[\u3400-\u9fff]",token):
                    from pypinyin import lazy_pinyin
                    token=lazy_pinyin(token)[0].replace("ü","u").replace("v","u")
                ids=[alphabet[c] for c in token.lower().replace("’","'") if c in alphabet and c!="-"]
                if not ids:raise ValueError("无法自动对齐此词，请提供校准时间："+token)
                ipa.append(ids)
            sample=torch.from_numpy(samples[round(start*rate):round(end*rate)])[None]
            emission=model(sample)[0][0]
            # Viterbi through CTC blanks and phones; uses only NumPy on CPU.
            logp=emission.detach().cpu().numpy()
            phones=[p for word in ipa for p in word]
            seq=np.zeros(2*len(phones)+1,dtype=int);seq[1::2]=phones
            scores=np.full(len(seq),-np.inf);scores[0]=0.
            history=np.zeros((len(logp),len(seq)),dtype=np.int8)
            skip=(seq!=0)&(seq!=np.roll(seq,2));skip[:2]=False
            for j,frame in enumerate(logp):
                one=np.r_[-np.inf,scores[:-1]];two=np.r_[-np.inf,-np.inf,scores[:-2]]
                two[~skip]=-np.inf
                candidates=np.stack((scores,one,two))
                history[j]=candidates.argmax(0)
                scores=candidates.max(0)+frame[seq]
            state=len(seq)-2+int(scores[-1]>scores[-2])
            if not np.isfinite(scores[state]):raise ValueError("人声窗口容不下这句，请检查行时间："+row["text"])
            trace=np.empty(len(logp),dtype=int)
            for j in range(len(logp)-1,-1,-1):
                trace[j]=state;state-=history[j,state]
            offsets=np.flatnonzero(np.diff(trace,prepend=-1)!=0)
            first={int(trace[j]):int(j) for j in offsets}
            starts=[first[2*int(i)+1] for i in np.cumsum([0]+[len(w) for w in ipa[:-1]])]
            last=int(np.flatnonzero(trace==len(seq)-2)[-1])+1
            step=sample.shape[-1]/rate/len(emission)
            result.append(([round((start+pos*step)*FPS) for pos in starts],
                           round((start+last*step+.25)*FPS)))
    return result

def make_cues(rows, total, mode, alignment, audio):
    from bisect import bisect_right
    points=sorted({round(row["time"]*FPS) for row in rows})
    if alignment:
        checked=json.loads(alignment.read_text(encoding="utf-8-sig"))
        if len(checked)!=len(rows):raise ValueError("校准表与歌词行数不同")
    cues=[]
    for i,entry in enumerate(rows):
        c=entry.copy();matches=list(WORD.finditer(c["text"]));a=round(c["time"]*FPS)
        if not 0<=a<total or not matches:raise ValueError("歌词为空或超出音轨："+c["text"])
        pos=bisect_right(points,a)
        until=round(c["until"]*FPS) if "until" in c else (points[pos] if pos<len(points) else min(total,a+120))
        if not alignment and "until" not in c:until=min(until,a+180)
        c.update(tokens=[m[0] for m in matches],spans=[list(m.span()) for m in matches],backing=False,limit=until)
        if alignment:
            v=checked[i]
            if v["text"]!=c["text"] or abs(float(v["time"])-c["time"])>.0001:raise ValueError("校准表歌词或行时间不一致："+c["text"])
            c.update(frames=v["frames"],end=v["end"],backing=bool(v.get("backing",False)))
        elif "marked" in c:c.update(frames=c["marked"],end=until)
        elif mode=="draft":
            c.update(frames=[a+(until-a)*j//len(matches) for j in range(len(matches))],end=until)
        cues.append(c)
    missing=[c for c in cues if "frames" not in c]
    if missing and mode!="acoustic":raise ValueError("需要逐字时间。提供 alignment／增强 LRC，或选择 acoustic、draft。")
    for c,(starts,end) in zip(missing, acoustic_starts(audio,missing,total) if missing else [], strict=True):
        for k in range(1,len(starts)):starts[k]=max(starts[k],starts[k-1]+1)
        c.update(frames=starts,end=min(c["limit"],max(end,starts[-1]+1)))
    for c in cues:
        f=c["frames"];b=c["end"]
        if len(f)!=len(c["tokens"]) or any(type(x) is not int for x in [*f,b]) or f!=sorted(set(f)) or not 0<=f[0]<=f[-1]<b<=total:
            raise ValueError("检查这一句的逐字时间、字数和结束帧："+c["text"])
    for f in {c["frames"][0] for c in cues}:
        active=[c for c in cues if c["frames"][0]<=f<c["end"]]
        if len(active)>2:raise ValueError("同一时刻超过两条歌词，请在校准表中分轨")
    return cues

