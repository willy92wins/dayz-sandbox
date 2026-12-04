import json, hashlib, sys
from pathlib import Path
sys.path.insert(0, 'DayZSandbox_dev/qa')
import s_mapa_eval as EV

SESS = Path('_encargo/recertvu/diag_sessions')
SELS = Path('_encargo/r7/ref/seleccion_final.json')
y_min = -11.17496109008789
y_max = 6.0
for cand in ['R2A03', 'R1A11']:
    print('====', cand)
    mats = {}
    for ses in ['r1_s1','r1_s2','r2a','r3a','r3b']:
        p = SESS / ses / 'diag_r1.jsonl'
        if not p.is_file():
            continue
        lines = [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()]
        patches = [x for x in lines if x.get('kind')=='patch' and x.get('candidate')==cand]
        places = [x for x in lines if x.get('kind')=='place' and x.get('candidate')==cand]
        if not patches:
            continue
        pt = patches[0]
        rows = pt['rows']
        flat = [rows[r][c] for r in range(16) for c in range(16)]
        det = EV.locate_world_feature_from_patch(flat, pt['world_roi_m'], pt['feature_kind'], 1.0)
        key = json.dumps(rows, sort_keys=True)
        mats.setdefault(key, []).append(ses)
        pl = {x['offset_cells']:(round(x['terrain_y_m'],3),x['elevated'],x['result']) for x in places}
        print(ses, pt['feature_kind'], 'roi', pt['roi_px'], 'center', pt['center_x_m'], pt['center_z_m'],
              'det', None if det is None else {k: round(det[k],3) if isinstance(det[k],float) else det[k] for k in ('k_star','srv_x_m','srv_y_m','srv_z_m','prominence_m')})
        if places:
            print('   places', {o:pl[o] for o in sorted(pl)})
        else:
            print('   NO PLACES')
    print('distinct matrices:', len(mats), [v for v in mats.values()])
