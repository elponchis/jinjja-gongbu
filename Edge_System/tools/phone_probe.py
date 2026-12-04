"""휴대폰 검출 특성 측정 (docs/TEST_LOG.md)

기준 측정에서 펜을 쥔 손이 cell phone으로 검출되고, 책상 위 실제 휴대폰은 검출되지 않았다.
F2 판정 규칙을 정하기 위해 조건별로 1분씩 웹캠을 돌리며 모든 검출(신뢰도 0.10 이상)의
클래스, 신뢰도, 박스를 프레임 단위로 CSV에 남긴다. 서버에는 아무것도 보내지 않는다.

    ..\\venv\\Scripts\\python.exe ..\\tools\\phone_probe.py          (Edge_System/yolov5 에서, 2차 측정은 --phases D1,D2,C2)

출력
  docs/logs/probe_<시각>.csv          프레임별 검출
  docs/captures/probe_<조건>_<시각>.jpg  조건마다 중간 시점의 검출 화면
"""
import argparse
import csv
import statistics
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
YOLO = ROOT / 'Edge_System' / 'yolov5'
FONT = 'C:/Windows/Fonts/malgunbd.ttf'

PHASES = [
    ('A', '휴대폰을 치우고 평소처럼 필기'),
    ('B1', '휴대폰을 책상 위에 엎어 두고 필기 (손대지 않기)'),
    ('B2', '휴대폰 화면이 위로 오게 책상에 두고 필기 (손대지 않기)'),
    ('C', '휴대폰을 손에 들고 사용 (스크롤, 타이핑)'),
    # 2차: 펜을 들고 생각하는 자세 (SPEC F2 남은 문제)
    ('D1', '펜을 쥔 채 턱을 괴고 생각 (필기하지 않기)'),
    ('D2', '펜을 가로로 쥐거나 돌리면서 생각'),
    ('C2', '휴대폰을 들고만 있고 화면은 보지 않기'),
]
DEFAULT = 'A,B1,B2,C'


TAG = '5667'  # 학번 뒤 4자리 (증빙 규칙: 캡처에 표시)


def overlay(img, lines, color=(255, 255, 0)):
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(pil)
    font = ImageFont.truetype(FONT, 22)
    # 맨 아래 줄: 학번 뒤 4자리와 시각
    foot = f'{TAG}  {datetime.now():%Y-%m-%d %H:%M:%S}'
    d.rectangle((0, pil.height - 34, pil.width, pil.height), fill=(0, 0, 0))
    d.text((10, pil.height - 30), foot, font=font, fill=(255, 255, 255))
    y = 8
    for s in lines:
        d.rectangle((0, y - 4, pil.width, y + 28), fill=(0, 0, 0))
        d.text((10, y), s, font=font, fill=color)
        y += 34
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seconds', type=int, default=60)
    ap.add_argument('--prep', type=int, default=30)
    ap.add_argument('--conf', type=float, default=0.10)
    ap.add_argument('--phases', default=DEFAULT, help='예: --phases D1,D2,C2')
    args = ap.parse_args()
    table = dict(PHASES)
    phases = [(c, table[c]) for c in args.phases.split(',')]

    model = torch.hub.load(str(YOLO), 'custom', path=str(YOLO / 'yolov5s.pt'), source='local', verbose=False)
    model.conf = args.conf
    names = model.names

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_path = ROOT / 'docs' / 'logs' / f'probe_{stamp}.csv'
    cap_dir = ROOT / 'docs' / 'captures'
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cap_dir.mkdir(parents=True, exist_ok=True)

    cam = cv2.VideoCapture(0)  # detect.py와 같은 기본 백엔드 (MSMF)
    ok, frame = cam.read()
    if not ok:
        raise SystemExit('camera not available')
    H, W = frame.shape[:2]
    win = 'phone probe'
    cv2.namedWindow(win, cv2.WINDOW_AUTOSIZE)
    cv2.setWindowProperty(win, cv2.WND_PROP_TOPMOST, 1)

    f = open(log_path, 'w', newline='', encoding='utf-8')
    w = csv.writer(f)
    w.writerow(['phase', 't', 'frame', 'cls', 'conf', 'x1', 'y1', 'x2', 'y2', 'img_w', 'img_h'])

    stats = {}
    frame_no = 0
    print(f'log: {log_path}', flush=True)
    for code, desc in phases:
        # 준비 시간: 자세를 바꾸는 동안은 기록하지 않는다
        t0 = time.monotonic()
        while (left := args.prep - (time.monotonic() - t0)) > 0:
            ok, frame = cam.read()
            if not ok:
                continue
            img = overlay(frame, [f'준비 {code}: {desc}', f'{left:4.0f}초 뒤 시작'], (0, 200, 255))
            cv2.imshow(win, img)
            cv2.waitKey(1)

        print(f'[{datetime.now():%H:%M:%S}] phase {code} start: {desc}', flush=True)
        st = stats[code] = {'frames': 0, 'phone': [], 'shot': False, 'start': datetime.now()}
        t0 = time.monotonic()
        while (el := time.monotonic() - t0) < args.seconds:
            ok, frame = cam.read()
            if not ok:
                continue
            frame_no += 1
            st['frames'] += 1
            res = model(frame[:, :, ::-1], size=640)
            det = res.xyxy[0].cpu().numpy()
            best = 0.0
            for x1, y1, x2, y2, conf, c in det:
                cls = names[int(c)]
                w.writerow([code, f'{el:.2f}', frame_no, cls, f'{conf:.3f}',
                            int(x1), int(y1), int(x2), int(y2), W, H])
                if cls == 'cell phone':
                    best = max(best, float(conf))
            if best:
                st['phone'].append(best)

            res.render()
            img = np.ascontiguousarray(res.ims[0][:, :, ::-1])
            img = overlay(img, [f'{code}: {desc}', f'{el:4.0f} / {args.seconds}초   phone {best:.2f}'])
            cv2.imshow(win, img)
            cv2.waitKey(1)
            if not st['shot'] and el >= args.seconds / 2:
                st['shot'] = True
                p = cap_dir / f'probe_{code}_{datetime.now():%H%M%S}.jpg'
                cv2.imwrite(str(p), img)
                print(f'  capture {p}', flush=True)
        f.flush()

    cam.release()
    cv2.destroyAllWindows()
    f.close()

    print('\nphase  frames  phone>=0.10  phone>=0.25  phone>=0.50  max   median')
    for code, _ in phases:
        st = stats[code]
        ph = st['phone']
        n = st['frames'] or 1
        cnt = lambda th: sum(c >= th for c in ph)
        print('{:5} {:7} {:6} ({:4.0%}) {:5} ({:4.0%}) {:5} ({:4.0%})  {:.2f}  {:.2f}'.format(
            code, st['frames'], cnt(.10), cnt(.10) / n, cnt(.25), cnt(.25) / n, cnt(.5), cnt(.5) / n,
            max(ph, default=0), statistics.median(ph) if ph else 0))
    print(f'\nlog: {log_path}')


if __name__ == '__main__':
    main()
