"""F2 초기 설정: 내 펜과 휴대폰 등록 (docs/SPEC.md 3. F2 초기 설정)

웹캠 앞에서 5단계(단계당 10초, 각 단계 첫 1초는 버림)를 안내하며 샘플을 모으고,
서버(POST /api_root/config/calibrate/)가 임계값을 산출해 저장한다. 성공하면 설정 version이 1 오른다.
detect.py는 시작할 때 이 설정을 읽어 휴대폰 사용을 판정한다.

  1 평소처럼 앉기          person 박스 중앙값 -> 좌석 ROI, 기준 높이 h0 (F3)
  2 펜을 들고 필기          cell phone 박스 conf, 모양 -> c_pen, 펜 색 분포
  3 휴대폰을 들고 사용      cell phone 박스 conf, 모양 -> c_use, 휴대폰 색 분포
  4 엎드리기               ROI 안 가장 큰 person 박스 높이, conf -> lie_height, lie_conf (F3)
                           카메라 구도에 따라 엎드리면 박스가 작아지기도, 커지기도 해서 직접 잰다
  5 자리 비우기            빈 좌석 확인 (ROI 안 person 프레임 비율)

    ..\\venv\\Scripts\\python.exe ..\\tools\\calibrate.py              (Edge_System/yolov5 에서)
    ..\\venv\\Scripts\\python.exe ..\\tools\\calibrate.py --dry-run    (서버에 보내지 않고 결과만 출력)

검출 최소 신뢰도는 detect.py와 같은 0.25 (실제 판정에서 보이는 박스로만 임계값을 정한다).

출력
  docs/logs/calib_<시각>/request.json   서버에 보낸 샘플 (색 분포 포함)
  docs/logs/calib_<시각>/response.json  서버 응답 (산출된 use_conf, version)
  docs/logs/calib_<시각>/register/      등록에 쓴 박스 이미지 (펜, 휴대폰 각 최대 20장)
  docs/captures/calib_<단계>_<시각>.jpg  단계마다 중간 시점 화면 (5667, 시각 표시)
"""
import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import requests

ROOT = Path(__file__).resolve().parents[2]
YOLO = ROOT / 'Edge_System' / 'yolov5'
sys.path.insert(0, str(YOLO))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from phone_usage import crop_of, hist, is_wide  # noqa: E402  (detect.py와 같은 판정 함수)
from mixed_test import overlay  # noqa: E402  (5667, 시각을 찍는 안내 화면)

STEPS = [
    ('sit', '평소처럼 앉아 있기'),
    ('pen', '펜을 들고 필기하기 (휴대폰은 치우기)'),
    ('phone', '휴대폰을 들고 사용하기'),
    ('lie', '책상에 엎드려 가만히 있기'),
    ('empty', '자리 비우기 (카메라 밖으로)'),
]
DET_CONF = 0.25      # detect.py 기본 conf_thres
PERSON_CONF = 0.5    # study_session.StudySessionRecorder.PERSON_CONF
ROI_MARGIN = 0.1     # 앉은 person 박스 좌우로 화면 폭의 10%씩 넓혀 좌석 ROI로 쓴다


def load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / '.env')
    except ImportError:
        pass
    return os.environ['BLOG_HOST'], os.environ['BLOG_USERNAME'], os.environ['BLOG_PASSWORD']


def mean_hist(hs):
    hs = [h for h in hs if h is not None]
    return np.mean(hs, axis=0).tolist() if hs else None


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--step-sec', type=int, default=10)
    ap.add_argument('--prep', type=int, default=8, help='단계마다 자세를 잡는 준비 시간')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    host, username, password = load_env()
    import torch
    model = torch.hub.load(str(YOLO), 'custom', path=str(YOLO / 'yolov5s.pt'), source='local', verbose=False)
    model.conf = DET_CONF
    names = model.names

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    out = ROOT / 'docs' / 'logs' / f'calib_{stamp}'
    for sub in ('register/pen', 'register/phone'):
        (out / sub).mkdir(parents=True, exist_ok=True)
    cap_dir = ROOT / 'docs' / 'captures'

    cam = cv2.VideoCapture(0)
    if not cam.read()[0]:
        raise SystemExit('camera not available (카메라 앱이나 detect.py가 켜져 있는지 확인)')
    win = 'calibrate 5667'
    cv2.namedWindow(win, cv2.WINDOW_AUTOSIZE)
    cv2.setWindowProperty(win, cv2.WND_PROP_TOPMOST, 1)

    persons = []                         # 1단계 person 박스 (비율)
    samples = {'pen': [], 'phone': []}   # (conf, wide, hist)
    saved = {'pen': 0, 'phone': 0}
    empty_frames = empty_person = 0
    lies, lie_frames = [], 0             # 4단계: (높이 비율, conf), 전체 프레임 수
    W = H = None

    for i, (code, desc) in enumerate(STEPS, 1):
        title = f'초기 설정 {i}/{len(STEPS)}: {desc}'
        t0 = time.monotonic()
        while (left := args.prep - (time.monotonic() - t0)) > 0:
            ok, frame = cam.read()
            if ok:
                cv2.imshow(win, overlay(frame, [title, f'{left:4.0f}초 뒤 시작'], (0, 200, 255)))
                cv2.waitKey(1)
        t0, shot = time.monotonic(), False
        while (el := time.monotonic() - t0) < args.step_sec:
            ok, frame = cam.read()
            if not ok:
                continue
            H, W = frame.shape[:2]
            res = model(frame[:, :, ::-1], size=640)
            det = res.xyxy[0].cpu().numpy()
            if el >= 1.0:                                  # 각 단계 첫 1초는 버린다
                person_seen = False
                if code == 'lie':
                    lie_frames += 1
                    best = None   # 좌석 쪽(1단계 박스 중심 x 근처)에서 가장 큰 person 박스
                    cx_sit = statistics.median((p[0] + p[2]) / 2 for p in persons) if persons else 0.5
                    for x1, y1, x2, y2, conf, c in det:
                        if names[int(c)] == 'person' and abs((x1 + x2) / 2 / W - cx_sit) < 0.3:
                            if best is None or (x2 - x1) * (y2 - y1) > best[0]:
                                best = ((x2 - x1) * (y2 - y1), float((y2 - y1) / H), float(conf))
                    if best:
                        lies.append(best[1:])
                for x1, y1, x2, y2, conf, c in det:
                    cls = names[int(c)]
                    if code == 'sit' and cls == 'person' and conf >= PERSON_CONF:
                        persons.append((x1 / W, y1 / H, x2 / W, y2 / H))
                    elif code in samples and cls == 'cell phone':
                        crop = crop_of(frame, x1, y1, x2, y2)
                        samples[code].append((float(conf), is_wide(x1, y1, x2, y2), hist(crop)))
                        if saved[code] < 20 and crop.size:
                            cv2.imwrite(str(out / 'register' / code / f'{saved[code]:02d}_{conf:.2f}.jpg'), crop)
                            saved[code] += 1
                    elif code == 'empty' and cls == 'person' and conf >= PERSON_CONF:
                        person_seen = True
                if code == 'empty':
                    empty_frames += 1
                    empty_person += person_seen
            res.render()
            img = overlay(np.ascontiguousarray(res.ims[0][:, :, ::-1]),
                          [title, f'{el:4.0f} / {args.step_sec}초'])
            cv2.imshow(win, img)
            cv2.waitKey(1)
            if not shot and el >= args.step_sec / 2:
                shot = True
                cv2.imwrite(str(cap_dir / f'calib_{i}{code}_{datetime.now():%H%M%S}.jpg'), img)
    cam.release()
    cv2.destroyAllWindows()

    # ---- 서버로 보낼 샘플
    body = {
        'pen': [{'conf': round(c, 4), 'wide': w} for c, w, _ in samples['pen']],
        'phone': [{'conf': round(c, 4), 'wide': w} for c, w, _ in samples['phone']],
        'hist_pen': mean_hist([h for _, _, h in samples['pen']]),
        'hist_phone': mean_hist([h for _, w, h in samples['phone'] if w]),   # 사용 자세(가로 박스)만
    }
    if persons:
        # 박스 좌표가 numpy.float32라 그대로 두면 JSON 변환이 실패한다
        med = [float(statistics.median(p[k] for p in persons)) for k in range(4)]
        body['roi'] = [round(max(0.0, med[0] - ROI_MARGIN), 3), 0.0,
                       round(min(1.0, med[2] + ROI_MARGIN), 3), 1.0]
        body['base_height'] = round(med[3] - med[1], 3)
    # 엎드린 자세: 프레임의 30% 이상에서 보였을 때만 높이를 등록한다 (안 보이면 Edge가 "가려진 엎드림"으로 처리)
    if lies and len(lies) >= 0.3 * max(1, lie_frames):
        body['lie_height'] = round(float(statistics.median(h for h, _ in lies)), 3)
        body['lie_conf'] = round(float(statistics.median(c for _, c in lies)), 3)
    (out / 'request.json').write_text(json.dumps(body), encoding='utf-8')

    pen_wide = sum(1 for s in samples['pen'] if s[1])
    phone_wide = sum(1 for s in samples['phone'] if s[1])
    print(f'[calibrate] person boxes={len(persons)} roi={body.get("roi")} h0={body.get("base_height")}')
    print(f'[calibrate] lie: person in {len(lies)}/{lie_frames} frames -> lie_height={body.get("lie_height")} lie_conf={body.get("lie_conf")}')
    print(f'[calibrate] pen boxes={len(samples["pen"])} (wide {pen_wide}), '
          f'phone boxes={len(samples["phone"])} (wide {phone_wide})')
    if empty_frames:
        print(f'[calibrate] empty seat: person in {empty_person}/{empty_frames} frames')

    if args.dry_run:
        print('[calibrate] dry run: 서버에 보내지 않음')
        return
    token = requests.post(host + '/api-token-auth/', {'username': username, 'password': password},
                          timeout=5).json()['token']
    res = requests.post(host + '/api_root/config/calibrate/', json=body, timeout=10,
                        headers={'Authorization': 'Token ' + token, 'Accept': 'application/json'})
    data = res.json()
    (out / 'response.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    if res.status_code == 200:
        print('[calibrate] 완료: version {} use_conf={:.3f} (펜 상위 {:.2f}, 휴대폰 하위 {:.2f})'.format(
            data['version'], data['use_conf'], data['c_pen'], data['c_use']))
    else:
        print('[calibrate] 실패 ({}): {}'.format(res.status_code, data.get('reason', data)))
        print('  카메라 위치를 바꾸거나 휴대폰을 더 크게 보이게 들고 다시 하세요. 기존 설정은 그대로입니다.')
    print(f'[calibrate] log: {out}')


if __name__ == '__main__':
    main()
