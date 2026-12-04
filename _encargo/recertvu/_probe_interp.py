import sys, json, tempfile
from pathlib import Path
sys.path.insert(0, str(Path('DayZSandbox_dev/qa').resolve()))
sys.path.insert(0, str(Path('DayZSandbox_dev').resolve()))
from tests import test_s_mapa_offline as T

C = T.SMapaOracleOfflineTests
C.setUpClass()
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / 'coast_healthy'
    T._build_synthetic_part(p, git_head=C.real_git_head, probe_stamp=C.real_probe_stamp)
    cert = json.loads((p / 'samples' / 's_mapa_certifying_capture.json').read_text(encoding='utf-8'))
    fx = json.loads((p / 'samples' / 's_mapa_puntos.json').read_text(encoding='utf-8'))
    v1 = next(x for x in fx['verification_points'] if x['point_id'] == 'V1')
    print('V1 certified', v1['certified_x_m'], v1['certified_y_m'], v1['certified_z_m'])
    patch = cert['patches']['V1']
    for _r, res, u in T._iter_done_reads(T.f03_common.read_jsonl(p / 'samples' / 'bridge.jsonl')):
        if u['str'].get('point_id') == 'V1' and u['str'].get('decision_id') == 'placed':
            ox = float(u['num']['obs_x_m']); oz = float(u['num']['obs_z_m'])
            surf = float(u['num']['obs_surf_y_m'])
            rx = float(u['num']['req_x_m']); rz = float(u['num']['req_z_m'])
            print('req', rx, rz)
            print('obs', ox, oz, 'obs_surf', surf)
            bi = T.s_mapa_eval.interpolate_patch_surface(patch['samples_256'], patch['roi_px'], ox, oz)
            tri = T._independent_ad_surface(patch['samples_256'], patch['roi_px'], ox, oz)
            bi_req = T.s_mapa_eval.interpolate_patch_surface(patch['samples_256'], patch['roi_px'], rx, rz)
            tri_req = T._independent_ad_surface(patch['samples_256'], patch['roi_px'], rx, rz)
            print('bilinear@obs', bi, 'tri@obs', tri)
            print('bilinear@req', bi_req, 'tri@req', tri_req)
            print('obs_surf - tri@obs', surf - tri)
            print('obs_surf - bilin@obs', surf - bi)
            print('obs == req+0.0125?', ox - rx, oz - rz)
            break
