"""Package the edited picture with the original Dolby track, including its sample tables and edit list."""
from pathlib import Path
import struct, subprocess, sys

def atoms(data):
    pos=0
    while pos<len(data):
        size,kind=struct.unpack_from('>I4s',data,pos)
        header=8
        if size==1:
            size=struct.unpack_from('>Q',data,pos+8)[0];header=16
        elif size==0:
            size=len(data)-pos
        assert header<=size<=len(data)-pos,(kind,pos,size)
        yield kind,data[pos+header:pos+size],pos+header
        pos+=size

def get(data,kind):
    items=[(b,pos) for k,b,pos in atoms(data) if k==kind]
    assert len(items)==1,(kind,len(items))
    return items[0]

def box(k,data):
    return struct.pack('>I4s',len(data)+8,k)+data

def relocate(data,delta,base,length,track):
    result=[]
    for kind,payload,_ in atoms(data):
        if kind in (b'mdia',b'minf',b'stbl'):
            payload=relocate(payload,delta,base,length,track)
        elif kind in (b'stco',b'co64'):
            fmt='>I' if kind==b'stco' else '>Q'
            block=struct.calcsize(fmt);count=struct.unpack_from('>I',payload,4)[0]
            assert len(payload)==8+block*count
            offsets=[v for v, in struct.iter_unpack(fmt,payload[8:])]
            assert all(base<=v<base+length for v in offsets)
            payload=payload[:8]+b''.join(struct.pack(fmt,v+delta) for v in offsets)
        elif kind==b'tkhd':
            pos=20 if payload[0]==1 else 12
            payload=payload[:pos]+struct.pack('>I',track)+payload[pos+4:]
        result.append(box(kind,payload))
    return b''.join(result)

def can_attach(picture,audio):
    # The assembly below preserves one sound track's edit list and sample tables.
    try:
        v,a=[get(f.read_bytes(),b'moov')[0] for f in (picture,audio)]
        vt,at=[get(m,b'trak')[0] for m in (v,a)]
        av=[get(m,b'mvhd')[0] for m in (v,a)]
        return (all(p[0]==0 for p in av) and av[0][12:16]==av[1][12:16] and
                get(get(at,b'mdia')[0],b'hdlr')[0][8:12]==b'soun' and
                get(get(vt,b'mdia')[0],b'hdlr')[0][8:12]==b'vide')
    except (AssertionError,ValueError,struct.error):
        return False

def attach(picture,audio,out):
    video=picture.read_bytes();music=audio.read_bytes()
    vf,_=get(video,b'ftyp');af,_=get(music,b'ftyp')
    brands=[f[i:i+4] for f in (vf,af) for i in range(8,len(f),4)]
    ftyp=box(b'ftyp',vf[:8]+b''.join(dict.fromkeys(brands)))
    vm,_=get(video,b'moov');am,_=get(music,b'moov')
    vt,_=get(vm,b'trak');at,_=get(am,b'trak')
    vdat,vpos=get(video,b'mdat');adat,apos=get(music,b'mdat')
    mvhd=get(vm,b'mvhd')[0][:-4]+struct.pack('>I',3)
    def moov(vshift,ashift):
        return box(b'moov',box(b'mvhd',mvhd)+box(b'trak',relocate(vt,vshift,vpos,len(vdat),1))
                   +box(b'trak',relocate(at,ashift,apos,len(adat),2)))
    m=moov(0,0);vbase=len(ftyp)+len(m)+8;abase=vbase+len(vdat)+8
    final=moov(vbase-vpos,abase-apos)
    assert len(final)==len(m)
    with out.open('wb') as stream:
        for part in (ftyp,final,box(b'mdat',vdat),box(b'mdat',adat)):stream.write(part)
