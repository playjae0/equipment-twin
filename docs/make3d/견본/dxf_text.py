"""DXF 를 모델에 줄 글로 바꾼다: 치수, 글자, 원, 긴 외형선. 그림만으로 읽기 어려운 좌표를 보탠다."""
import sys,glob,os,ezdxf
def facts(fn,maxl=260):
    d=ezdxf.readfile(fn); m=d.modelspace(); r=lambda v:f"{v:.1f}".rstrip("0").rstrip("."); o=[f"## {os.path.basename(fn)} (도면 좌표, 단위 mm)"]
    o.append("치수: "+"; ".join(f"{e.dxf.text or r(e.get_measurement())} [{r(e.dxf.defpoint2.x)},{r(e.dxf.defpoint2.y)} → {r(e.dxf.defpoint3.x)},{r(e.dxf.defpoint3.y)}]" for e in m.query("DIMENSION")))
    o.append("글자: "+"; ".join(f"{t} @{r(p.x)},{r(p.y)}" for t,p in((e.dxf.text,e.get_placement()[1]) for e in m.query("TEXT")) if t.strip()))
    c={}
    for e in m.query('CIRCLE[layer=="외형선"]'): c.setdefault(r(e.dxf.radius),[]).append(f"{r(e.dxf.center.x)},{r(e.dxf.center.y)}")
    o.append("원: "+"; ".join(f"R{k} @ {' | '.join(v[:40])}" for k,v in c.items()))
    L=sorted(((e.dxf.start-e.dxf.end).magnitude,e) for e in m.query('LINE[layer=="외형선"]')) if 0 else sorted(m.query('LINE[layer=="외형선"]'),key=lambda e:-(e.dxf.start-e.dxf.end).magnitude)[:maxl]
    if L: o.append("외형선(긴 순): "+"; ".join(f"{r(e.dxf.start.x)},{r(e.dxf.start.y)}→{r(e.dxf.end.x)},{r(e.dxf.end.y)}" for e in L))
    return "\n".join(o)
def all_facts(d): return "\n\n".join(facts(f) for f in sorted(glob.glob(os.path.join(d,"*.dxf"))))
if __name__=="__main__": print(all_facts(sys.argv[1]))
