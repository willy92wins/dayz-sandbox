import json, sys, math
from pathlib import Path
sys.path.insert(0, 'DayZSandbox_dev/qa')
import s_mapa_eval as EV

SESS = Path('_encargo/recertvu/diag_sessions')
yn, yx = -11.17496109008789, 6.0
# gather per session
session_lines = {}
for d in sorted(SESS.iterdir()):
    p = d / 'diag_r1.jsonl'
    if p.is_file():
        session_lines[d.name] = [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]

cands = sorted({x['candidate'] for L in session_lines.values() for x in L if x.get('kind')=='patch'})
rows=[]
for cand in cands:
    sess=[]
    mats=set()
    for name,L in session_lines.items():
        pt=[x for x in L if x.get('kind')=='patch' and x.get('candidate')==cand]
        if not pt: continue
        pt=pt[0]; sess.append(name)
        flats=json.dumps(pt['rows'],sort_keys=True); mats.add(flats)
    if len(sess)<2 or len(mats)!=1: continue
    # use last session patch for metrics
    name=sess[0]
    L=session_lines[name]
    pt=[x for x in L if x.get('kind')=='patch' and x.get('candidate')==cand][0]
    rows_=pt['rows']; flat=[rows_[r][c] for r in range(16) for c in range(16)]
    det=EV.locate_world_feature_from_patch(flat,pt['world_roi_m'],pt['feature_kind'],1.0)
    if det is None: 
        rows.append((cand,None)); continue
    w=pt['world_roi_m']; cx=pt['center_x_m']; cz=pt['center_z_m']
    disk = (det['srv_x_m']-10>=w[0] and det['srv_x_m']+10<=w[2] and det['srv_z_m']-10>=w[1] and det['srv_z_m']+10<=w[3])
    near1 = abs(det['srv_x_m']-cx)<=3.75 and abs(det['srv_z_m']-cz)<=3.75
    zok = abs(det['srv_z_m']-7680)>=1500
    places=[x for x in L if x.get('kind')=='place' and x.get('candidate')==cand]
    pok=len(places)==5 and all(p['result']=='placed' and p['elevated'] is False for p in places)
    rows.append((cand, dict(sess=len(sess),kind=pt['feature_kind'],k=det['k_star'],
        cert=(round(det['srv_x_m'],3),round(det['srv_y_m'],3),round(det['srv_z_m'],3)),
        center=(cx,cz), dz=round(abs(det['srv_z_m']-7680),1), disk=disk, near1=near1, zok=zok, places_ok=pok,
        land=round(det['srv_y_m']-1.0,3))))

for cand,info in rows:
    print(cand, info)
