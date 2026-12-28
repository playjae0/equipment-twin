"""unit.py 의 build() 를 실행해 STEP·glb·parts.json·checks.txt 를 만든다.
사용: python build.py unit.py out
"""
import sys, os, json, struct, time, importlib.util, math
import cadquery as cq
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopLoc import TopLoc_Location
from OCP.BRep import BRep_Tool
from OCP.BRepGProp import BRepGProp_Face
from OCP.TopAbs import TopAbs_REVERSED
from OCP.gp import gp_Pnt, gp_Vec
import numpy as np

def mesh(shape, tol, ang):
    """면마다 정점을 따로 두고 곡면의 실제 법선을 쓴다 → 모서리는 날카롭고 원통은 매끈하다."""
    BRepMesh_IncrementalMesh(shape.wrapped, tol, False, ang, True)
    P=[];N=[];I=[];b=0
    for f in shape.Faces():
        loc=TopLoc_Location(); t=BRep_Tool.Triangulation_s(f.wrapped,loc)
        if t is None: continue
        tr=loc.Transformation(); n=t.NbNodes(); g=BRepGProp_Face(f.wrapped); rev=f.wrapped.Orientation()==TopAbs_REVERSED
        pts=np.empty((n,3)); nor=np.zeros((n,3))
        for i in range(1,n+1):
            p=t.Node(i).Transformed(tr); pts[i-1]=(p.X(),p.Y(),p.Z())
            if t.HasUVNodes():
                uv=t.UVNode(i); q=gp_Pnt(); v=gp_Vec()
                try:
                    g.Normal(uv.X(),uv.Y(),q,v); m=v.Magnitude()
                    if m>1e-12: nor[i-1]=(v.X()/m,v.Y()/m,v.Z()/m)
                except Exception: pass
        tri=np.array([t.Triangle(k).Get() for k in range(1,t.NbTriangles()+1)],dtype=np.int64).reshape(-1,3)-1
        if rev: tri=tri[:,::-1]
        fn=np.cross(pts[tri[:,1]]-pts[tri[:,0]],pts[tri[:,2]]-pts[tri[:,0]])
        acc=np.zeros((n,3)); [np.add.at(acc,tri[:,k],fn) for k in range(3)]
        bad=np.linalg.norm(nor,axis=1)<.5
        nor[bad]=acc[bad]/np.maximum(np.linalg.norm(acc[bad],axis=1,keepdims=True),1e-12)
        s=np.sign((nor*acc).sum(1)); s[s==0]=1; nor*=s[:,None]     # 면 방향과 맞춤
        P.append(pts);N.append(nor);I.append(tri+b); b+=n
    return np.vstack(P).astype("f4"),np.vstack(N).astype("f4"),np.vstack(I).astype("u4")

def main(src,out,tol=0.25,ang=0.22):
    os.makedirs(out,exist_ok=True); t0=time.time()
    sp=importlib.util.spec_from_file_location("unit",src); m=importlib.util.module_from_spec(sp); sys.path.insert(0,os.path.dirname(os.path.abspath(src))); sp.loader.exec_module(m)
    items=m.build(); mats=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"materials.json"),encoding="utf-8"))
    ids=set(); warn=[]; buf=bytearray(); acc=[]; views=[]; meshes=[]; nodes=[]; parts=[]; asm=cq.Assembly(name="UNIT"); lo=np.full(3,1e9); hi=-lo; tris=0
    mi={k:i for i,k in enumerate(mats)}
    def push(a,ctype,typ,target):
        while len(buf)%4: buf.append(0)
        o=len(buf); buf.extend(a.tobytes()); views.append({"buffer":0,"byteOffset":o,"byteLength":a.nbytes,"target":target})
        d={"bufferView":len(views)-1,"componentType":ctype,"count":int(a.shape[0]),"type":typ}
        if typ=="VEC3" and ctype==5126: d["min"]=[float(x) for x in a.min(0)]; d["max"]=[float(x) for x in a.max(0)]
        acc.append(d); return len(acc)-1
    for it in items:
        i=it["id"]; s=it["shape"]
        if i in ids: raise SystemExit(f"id 중복: {i}")
        ids.add(i)
        if it["mat"] not in mats: raise SystemExit(f"재질 이름 없음: {it['mat']} ({i})")
        sh=cq.Compound.makeCompound(s.vals()) if isinstance(s,cq.Workplane) else s
        if not sh.Solids(): raise SystemExit(f"빈 형상: {i}")
        if not sh.isValid(): warn.append(f"형상 검사 실패(isValid=False): {i}")
        k=it.get("fine",1.0); p,n,t=mesh(sh,tol*k,ang*k); tris+=len(t)*len(it.get("at") or [1])
        idx=t.reshape(-1); idx=idx.astype("u2") if len(p)<65535 else idx
        meshes.append({"name":i,"primitives":[{"attributes":{"POSITION":push(p,5126,"VEC3",34962),"NORMAL":push(n,5126,"VEC3",34962)},"indices":push(idx,5123 if idx.dtype==np.uint16 else 5125,"SCALAR",34963),"material":mi[it["mat"]]}]})
        at=it.get("at") or [cq.Location()]
        c=cq.Color(it_col:=mats[it["mat"]]["color"]) if False else cq.Color(*[int(mats[it["mat"]]["color"][j:j+2],16)/255 for j in (1,3,5)],mats[it["mat"]].get("alpha",1))
        inst=[]
        for q,L in enumerate(at):
            nid=i if len(at)==1 else f"{i}__{q+1:02d}"
            T=L.wrapped.Transformation(); M=np.array([[T.Value(r,cc) for cc in range(1,5)] for r in range(1,4)]+[[0,0,0,1]])
            nd={"name":nid,"mesh":len(meshes)-1}
            if not np.allclose(M,np.eye(4)): nd["matrix"]=[float(x) for x in M.T.reshape(-1)]
            nodes.append(nd); asm.add(sh,name=nid,loc=L,color=c)
            w=(np.c_[p,np.ones(len(p))]@M.T)[:,:3]; lo=np.minimum(lo,w.min(0)); hi=np.maximum(hi,w.max(0)); inst.append(nid)
            bb=[[round(float(x),1) for x in w.min(0)],[round(float(x),1) for x in w.max(0)]]
        parts.append({k2:v for k2,v in it.items() if k2 not in("shape","at","fine")}|{"nodes":inst,"tris":int(len(t)),"bbox_last":bb})
    js={"asset":{"version":"2.0","generator":"sample_twin build.py"},"scene":0,"scenes":[{"nodes":[0]}],
        "nodes":[{"name":"UNIT","children":list(range(1,len(nodes)+1)),"extras":{"unit":"mm","up":"Z"}}]+nodes,"meshes":meshes,
        "materials":[{"name":k,"pbrMetallicRoughness":{"baseColorFactor":[int(v["color"][j:j+2],16)/255 for j in(1,3,5)]+[v.get("alpha",1)],"metallicFactor":v["metal"],"roughnessFactor":v["rough"]},**({"alphaMode":"BLEND"} if "alpha" in v else {})} for k,v in mats.items()],
        "accessors":acc,"bufferViews":views,"buffers":[{"byteLength":len(buf)}]}
    j=json.dumps(js,ensure_ascii=False,separators=(",",":")).encode(); j+=b" "*(-len(j)%4); buf.extend(b"\0"*(-len(buf)%4))
    with open(f"{out}/unit.glb","wb") as f:
        f.write(struct.pack("<III",0x46546C67,2,28+len(j)+len(buf))+struct.pack("<II",len(j),0x4E4F534A)+j+struct.pack("<II",len(buf),0x004E4942)+bytes(buf))
    json.dump({"bbox":[lo.tolist(),hi.tolist()],"parts":parts},open(f"{out}/parts.json","w",encoding="utf-8"),ensure_ascii=False,indent=1)
    if "--no-step" not in sys.argv: asm.export(f"{out}/unit.step")
    r=[f"부품 항목 {len(items)}, 놓인 개수 {len(nodes)}, 삼각형 {tris:,}",f"전체 외곽 X {lo[0]:.1f}~{hi[0]:.1f}  Y {lo[1]:.1f}~{hi[1]:.1f}  Z {lo[2]:.1f}~{hi[2]:.1f}",f"glb {os.path.getsize(out+'/unit.glb')/1e6:.2f} MB, {time.time()-t0:.0f}초"]+warn
    open(f"{out}/checks.txt","w",encoding="utf-8").write("\n".join(r)); print("\n".join(r))
if __name__=="__main__": main(sys.argv[1],sys.argv[2])
