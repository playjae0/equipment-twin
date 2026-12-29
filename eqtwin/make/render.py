"""out/unit.glb 를 그림으로 그린다(VTK, 화면 없이).
견본 tools/render.py를 옮긴 것. 사용: python -m eqtwin.make.render out [보기 ...]      보기: iso iso2 front right top  또는  이름=카메라x,y,z:초점x,y,z:높이mm
      --only 번호,번호   해당 품번만     --hide 번호,번호   빼고
      --line             도면과 비교하기 좋은 평행 투영 + 모서리 선
front = -Y 쪽에서 봄(X 오른쪽, Z 위) / right = +X 쪽에서 봄(+Y 오른쪽) / top = 위에서 봄(X 오른쪽, Y 위)
"""
import sys, os, json, struct, math, numpy as np, vtk
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
def load(p):
    b=open(p,"rb").read(); n=struct.unpack_from("<I",b,12)[0]; j=json.loads(b[20:20+n]); return j,b[28+n:]
def arr(j,B,i):
    a=j["accessors"][i]; v=j["bufferViews"][a["bufferView"]]; d={5126:"f4",5123:"u2",5125:"u4"}[a["componentType"]]; k=3 if a["type"]=="VEC3" else 1
    return np.frombuffer(B,d,a["count"]*k,v["byteOffset"]).reshape(-1,k)
def env():
    W,H=512,256; y=np.linspace(-1,1,H)[:,None]; x=np.linspace(0,2*np.pi,W)[None,:]
    g=np.where(y>0,.55+.35*y,.32+.12*y)*np.ones((1,W)); 
    for cx,cy,sx,sy,k in((.9,.62,.35,.16,5),(2.6,.5,.25,.25,2.5),(4.4,.7,.5,.12,4),(5.6,.35,.12,.35,2)):
        g=g+k*(np.abs(x-cx)<sx)*(np.abs(y-cy)<sy)
    a=np.repeat(g[:,:,None],3,2).astype("f4"); im=vtk.vtkImageData(); im.SetDimensions(W,H,1); v=numpy_to_vtk(a.reshape(-1,3),1); im.GetPointData().SetScalars(v)
    t=vtk.vtkTexture(); t.SetColorModeToDirectScalars(); t.MipmapOn(); t.InterpolateOn(); t.SetInputData(im); return t
def main():
    a=sys.argv[1:]; out=a.pop(0); opt={}
    for k in("--only","--hide","--size","--prefix"):
        if k in a: i=a.index(k); opt[k]=a[i+1]; del a[i:i+2]
    line="--line" in a; a=[x for x in a if x!="--line"] or ["iso"]
    j,B=load(f"{out}/unit.glb"); parts=json.load(open(f"{out}/parts.json",encoding="utf-8"))["parts"]; no={n:str(p["no"]) for p in parts for n in p["nodes"]}
    only=set(opt["--only"].split(",")) if "--only" in opt else None; hide=set(opt.get("--hide","").split(","))
    ren=vtk.vtkRenderer(); ren.SetBackground(1,1,1) if line else (ren.SetBackground(.80,.83,.86),ren.SetBackground2(.95,.96,.97),ren.GradientBackgroundOn())
    pd={}; lo=np.full(3,1e9); hi=-lo
    for nd in j["nodes"][1:]:
        q=no.get(nd["name"],"")
        if (only and q not in only) or q in hide: continue
        me=nd["mesh"]; pr=j["meshes"][me]["primitives"][0]
        if me not in pd:
            p,n,t=arr(j,B,pr["attributes"]["POSITION"]),arr(j,B,pr["attributes"]["NORMAL"]),arr(j,B,pr["indices"]).reshape(-1,3).astype("i8")
            d=vtk.vtkPolyData(); P=vtk.vtkPoints(); P.SetData(numpy_to_vtk(p.copy(),1)); d.SetPoints(P); N=numpy_to_vtk(n.copy(),1); d.GetPointData().SetNormals(N)
            c=vtk.vtkCellArray(); c.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.c_[np.full(len(t),3),t].reshape(-1).astype("i8"),1)); d.SetPolys(c); pd[me]=(d,p)
        d,p=pd[me]; mp=vtk.vtkPolyDataMapper(); mp.SetInputData(d); mp.ScalarVisibilityOff(); ac=vtk.vtkActor(); ac.SetMapper(mp)
        M=np.array(nd.get("matrix",np.eye(4).reshape(-1))).reshape(4,4).T; vm=vtk.vtkMatrix4x4(); [vm.SetElement(r,c,M[r,c]) for r in range(4) for c in range(4)]; ac.SetUserMatrix(vm)
        w=(np.c_[p,np.ones(len(p))]@M.T)[:,:3]; lo=np.minimum(lo,w.min(0)); hi=np.maximum(hi,w.max(0))
        m=j["materials"][pr["material"]]["pbrMetallicRoughness"]; pp=ac.GetProperty(); c=m["baseColorFactor"]
        if line: pp.SetColor(*[.75+.25*x for x in c[:3]]); pp.SetAmbient(.55); pp.SetDiffuse(.5); 
        else: pp.SetInterpolationToPBR(); pp.SetColor(*[x**2.2 for x in c[:3]]); pp.SetMetallic(m["metallicFactor"]); pp.SetRoughness(max(.12,m["roughnessFactor"]))
        if c[3]<1: pp.SetOpacity(c[3]*(.5 if line else 1.2))
        ren.AddActor(ac)
        if line and c[3]==1:
            cl=vtk.vtkCleanPolyData(); cl.SetInputData(d); cl.PointMergingOn()
            fe=vtk.vtkFeatureEdges(); fe.SetInputConnection(cl.GetOutputPort()); fe.SetFeatureAngle(28); fe.BoundaryEdgesOff(); fe.NonManifoldEdgesOff(); fe.ColoringOff()
            em=vtk.vtkPolyDataMapper(); em.SetInputConnection(fe.GetOutputPort()); em.SetResolveCoincidentTopologyToPolygonOffset(); ea=vtk.vtkActor(); ea.SetMapper(em); ea.SetUserMatrix(vm); ea.GetProperty().SetColor(.1,.1,.12); ea.GetProperty().SetLineWidth(1.2); ea.GetProperty().LightingOff(); ren.AddActor(ea)
    C=(lo+hi)/2; D=np.linalg.norm(hi-lo)
    if not line:
        ren.UseImageBasedLightingOn(); ren.SetEnvironmentTexture(env(),False); ren.SetEnvironmentUp(0,0,1); ren.SetEnvironmentRight(1,0,0)
        g=vtk.vtkPlaneSource(); z=lo[2]-1; g.SetOrigin(C[0]-3*D,C[1]-3*D,z); g.SetPoint1(C[0]+3*D,C[1]-3*D,z); g.SetPoint2(C[0]-3*D,C[1]+3*D,z); gm=vtk.vtkPolyDataMapper(); gm.SetInputConnection(g.GetOutputPort()); ga=vtk.vtkActor(); ga.SetMapper(gm); ga.GetProperty().SetInterpolationToPBR(); ga.GetProperty().SetColor(.30,.32,.34); ga.GetProperty().SetRoughness(.8)
        if not only: ren.AddActor(ga)
        for pos,k in(((-.6,-1,1.6),2.2),((1.2,-.4,.9),.8)):
            l=vtk.vtkLight(); l.SetLightTypeToSceneLight(); l.SetPosition(*(C+np.array(pos)*D)); l.SetFocalPoint(*C); l.SetIntensity(k); ren.AddLight(l)
        bp=vtk.vtkRenderStepsPass(); ss=vtk.vtkSSAOPass(); ss.SetRadius(.035*D); ss.SetBias(.0015*D); ss.SetKernelSize(96); ss.BlurOn(); ss.SetDelegatePass(bp)
        fx=vtk.vtkSSAAPass(); fx.SetDelegatePass(ss); ren.SetPass(ss)
    rw=vtk.vtkRenderWindow(); rw.SetOffScreenRendering(1); W,H=[int(x) for x in opt.get("--size","1400x1000").split("x")]; rw.SetSize(W,H); rw.SetMultiSamples(0 if not line else 8); rw.AddRenderer(ren)
    cam=ren.GetActiveCamera(); os.makedirs(f"{out}/render",exist_ok=True)
    std={"iso":(-.75,-1.25,.75),"iso2":(1.0,1.1,.65),"front":(0,-1,0),"right":(1,0,0),"top":(0,0,1),"back":(0,1,0),"left":(-1,0,0)}
    for v in a:
        if "=" in v:
            nm,r=v.split("=",1); p,f,h=r.split(":"); p=[float(x) for x in p.split(",")]; f=[float(x) for x in f.split(",")]; h=float(h)
            cam.SetFocalPoint(*f); d=np.array(p)-np.array(f); 
        else: nm=v; d=np.array(std[v]); f=C; h=None
        d=d/np.linalg.norm(d); cam.SetFocalPoint(*f); cam.SetViewUp(*((0,1,0) if abs(d[2])>.99 else (0,0,1)))
        flat=line or nm in("front","right","top","back","left"); cam.SetParallelProjection(1 if flat else 0); cam.SetViewAngle(24)
        cam.SetPosition(*(np.array(f)+d*3*D))
        ren.ResetCamera(*[float(x) for q in zip(lo,hi) for x in q]); cam.SetFocalPoint(*f)
        if h:
            if flat: cam.SetParallelScale(h/2)
            else: cam.SetPosition(*(np.array(f)+d*h/2/math.tan(math.radians(12))))
        elif flat:
            r=np.cross(d,cam.GetViewUp()); e=hi-lo; hh=abs(e@np.abs(np.array(cam.GetViewUp()))); ww=abs(e@np.abs(r)); cam.SetParallelScale(max(hh,ww*H/W)/2*1.04); cam.SetPosition(*(np.array(f)+d*3*D))
        else: pass
        ren.ResetCameraClippingRange(); rw.Render(); rw.Render()
        w=vtk.vtkWindowToImageFilter(); w.SetInput(rw); w.ReadFrontBufferOff(); w.SetInputBufferTypeToRGB(); s=vtk.vtkPNGWriter(); fn=f"{out}/render/{opt.get('--prefix','')}{nm}{'_line' if line else ''}.png"; s.SetFileName(fn); s.SetInputConnection(w.GetOutputPort()); s.Write(); print(fn)

if __name__=="__main__": main()
