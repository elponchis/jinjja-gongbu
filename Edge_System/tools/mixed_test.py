"""10분 혼합 측정 (SPEC F2 검증, T11)

1) 초기 설정 (40초) : 앉기 / 펜을 들고 필기 / 휴대폰을 들고 사용 / 자리 비우기
   - 펜 단계와 휴대폰 단계에서 잡힌 cell phone 박스로 use_conf를 정하고,
     박스 이미지의 색 분포(HSV 히스토그램)를 '내 펜', '내 휴대폰'으로 등록한다.
2) 10분 혼합 측정 : 필기, 생각, 휴대폰 거치, 휴대폰 사용을 정해진 순서로 섞는다.
   - 휴대폰을 들 때와 내려놓을 때 스페이스바를 눌러 정답 구간을 남긴다 (검출 창을 클릭해 둔 상태에서).
   - q 를 누르면 중단한다.
3) 끝나면 규칙별로 판정한 사용 시간을 정답과 비교해 출력한다.
   v1 : 가로 박스 & conf >= use_conf, 구간 규칙
   v2 : v1 & 등록한 휴대폰과 더 닮음 (sim_phone > sim_pen)

    ..\\venv\\Scripts\\python.exe ..\\tools\\mixed_test.py                 (Edge_System/yolov5 에서)
    ..\\venv\\Scripts\\python.exe ..\\tools\\mixed_test.py --eval docs\\logs\\mixed_<시각>   (다시 평가만)
    ..\\venv\\Scripts\\python.exe ..\\tools\\mixed_test.py --minutes 2 --step-sec 10 --setup-sec 3   (짧게 시험)

출력 (docs/logs/mixed_<시각>/)
  frames.csv    프레임별 시각, 정답(gt), 안내 순서
  dets.csv      프레임별 검출, 신뢰도, 박스, 등록 외형과의 유사도
  calib.json    초기 설정 결과 (use_conf, ar_max, 등록 히스토그램)
  register/     등록에 쓴 박스 이미지 (펜, 휴대폰 각 최대 20장)
  crops/        측정 중 cell phone, remote 박스 이미지 (10프레임마다, 저장소에 올리지 않음)
  result.txt    평가 결과
docs/captures/mixed_<순서>_<시각>.jpg  안내 구간마다 중간 시점 화면
"""
import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
YOLO = ROOT / 'Edge_System' / 'yolov5'
FONT = 'C:/Windows/Fonts/malgunbd.ttf'
TAG = '5667'  # 학번 뒤 4자리 (증빙 규칙: 캡처에 표시)

SETUP = [
    ('sit', '평소처럼 앉아 있기'),
    ('pen', '펜을 들고 필기하기 (휴대폰은 치우기)'),
    ('phone', '휴대폰을 들고 사용하기'),
    ('empty', '자리 비우기 (카메라 밖으로)'),
]
# 10분 혼합 측정 순서 (각 1분). 휴대폰을 들고 내려놓을 때 스페이스바
SCHEDULE = [
    '필기 (휴대폰은 치우기)',
    '펜을 들고 생각 (턱 괴기 등)',
    '휴대폰 화면이 위로 오게 책상에 두고 필기',
    '휴대폰 사용 (들 때, 내려놓을 때 스페이스바)',
    '휴대폰을 책상에 두고 필기',
    '펜을 가로로 쥐거나 돌리며 생각',
    '휴대폰을 엎어 두고 필기',
    '휴대폰 사용 (들 때, 내려놓을 때 스페이스바)',
    '휴대폰을 책상에 두고 필기',
    '펜을 들고 생각',
]

AR_MAX = 1.0                 # 박스 h/w 가 이보다 작으면 '가로 박스'
DEFAULT_USE_CONF = 0.735     # 1차 측정에서 얻은 값 (초기 설정 실패 시 사용)
WIN_SEC, START_RATIO, END_RATIO, START_SEC, END_SEC = 3.0, 0.6, 0.2, 2.0, 5.0


# ---------------------------------------------------------------- 화면

def overlay(img, lines, color=(255, 255, 0), alert=None):
    from PIL import Image, ImageDraw, ImageFont
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(pil)
    font = ImageFont.truetype(FONT, 22)
    y = 8
    for s in lines:
        d.rectangle((0, y - 4, pil.width, y + 28), fill=(0, 0, 0))
        d.text((10, y), s, font=font, fill=color)
        y += 34
    foot = f'{TAG}  {datetime.now():%Y-%m-%d %H:%M:%S}'
    d.rectangle((0, pil.height - 34, pil.width, pil.height), fill=(0, 0, 0))
    d.text((10, pil.height - 30), foot, font=font, fill=(255, 255, 255))
    if alert:
        d.text((pil.width - 230, pil.height - 30), alert, font=font, fill=(255, 60, 60))
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


# ---------------------------------------------------------------- 외형

def hist(crop):
    if crop.size == 0:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h = cv2.calcHist([hsv], [0, 1], None, [18, 8], [0, 180, 0, 256])
    return cv2.normalize(h, None).flatten()


def sim(h, ref):
    if h is None or ref is None:
        return float('nan')
    return float(cv2.compareHist(h.astype(np.float32), ref.astype(np.float32), cv2.HISTCMP_CORREL))


def crop_of(frame, x1, y1, x2, y2):
    H, W = frame.shape[:2]
    return frame[max(0, int(y1)):min(H, int(y2)), max(0, int(x1)):min(W, int(x2))]


# ---------------------------------------------------------------- 판정

def segments(t, cand):
    """프레임 시각 t와 사용 후보 여부 cand로 사용 구간 [(시작, 끝)]을 만든다 (SPEC F2 구간 규칙)."""
    t = np.asarray(t, float)
    cand = np.asarray(cand, bool)
    out, state, on, off, start = [], False, None, None, None
    lo = 0
    for i in range(len(t)):
        while t[lo] <= t[i] - WIN_SEC:
            lo += 1
        r = cand[lo:i + 1].mean()
        if not state:
            on = (t[i] if on is None else on) if r >= START_RATIO else None
            if on is not None and t[i] - on >= START_SEC:
                state, start, off = True, on, None
        else:
            off = (t[i] if off is None else off) if r < END_RATIO else None
            if off is not None and t[i] - off >= END_SEC:
                out.append((start, off))
                state, on = False, None
    if state:
        out.append((start, t[-1]))
    return out


def gt_segments(t, gt):
    out, start = [], None
    for ti, g in zip(t, gt):
        if g and start is None:
            start = ti
        elif not g and start is not None:
            out.append((start, ti))
            start = None
    if start is not None:
        out.append((start, t[-1]))
    return out


def overlap(a, b):
    return sum(max(0.0, min(e1, e2) - max(s1, s2)) for s1, e1 in a for s2, e2 in b)


def evaluate(out_dir):
    out_dir = Path(out_dir)
    calib = json.loads((out_dir / 'calib.json').read_text(encoding='utf-8'))
    use_conf = calib['use_conf']
    frames = list(csv.DictReader(open(out_dir / 'frames.csv', encoding='utf-8')))
    dets = list(csv.DictReader(open(out_dir / 'dets.csv', encoding='utf-8')))
    t = [float(f['t']) for f in frames]
    gt = [f['gt'] == '1' for f in frames]
    idx = {int(f['frame']): i for i, f in enumerate(frames)}

    rules = {
        'v1 (모양+신뢰도)': lambda d: True,
        'v2 (v1+등록 외형)': lambda d: float(d['sim_phone']) > float(d['sim_pen']),
    }
    gts = gt_segments(t, gt)
    gt_sec = sum(e - s for s, e in gts)
    total = t[-1] - t[0] if t else 0
    lines = [f'use_conf={use_conf:.3f}  ar_max={calib["ar_max"]}  setup_ok={calib["ok"]}',
             f'길이 {total:.1f}초, 정답 사용 {gt_sec:.1f}초 ({len(gts)}구간)', '']
    lines.append('규칙              판정 사용(초)  구간  겹침(초)  오탐(초)  놓침(초)  오차(초)')
    for name, extra in rules.items():
        cand = [False] * len(frames)
        for d in dets:
            if d['cls'] != 'cell phone':
                continue
            x1, y1, x2, y2 = (float(d[k]) for k in ('x1', 'y1', 'x2', 'y2'))
            if (y2 - y1) / max(1.0, x2 - x1) < calib['ar_max'] and float(d['conf']) >= use_conf and extra(d):
                cand[idx[int(d['frame'])]] = True
        segs = segments(t, cand)
        pred = sum(e - s for s, e in segs)
        ov = overlap(segs, gts)
        lines.append('{:16} {:12.1f} {:5} {:9.1f} {:9.1f} {:9.1f} {:+9.1f}'.format(
            name, pred, len(segs), ov, pred - ov, gt_sec - ov, pred - gt_sec))
        lines.append('    구간: ' + ', '.join(f'{s:.0f}~{e:.0f}s' for s, e in segs))
    lines.append('    정답: ' + ', '.join(f'{s:.0f}~{e:.0f}s' for s, e in gts))
    text = '\n'.join(lines)
    (out_dir / 'result.txt').write_text(text + '\n', encoding='utf-8')
    print(text)


# ---------------------------------------------------------------- 측정

def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=int, default=len(SCHEDULE))
    ap.add_argument('--setup-sec', type=int, default=10)
    ap.add_argument('--prep', type=int, default=8)
    ap.add_argument('--step-sec', type=int, default=60, help='안내 한 구간 길이 (시험용으로 줄일 때)')
    ap.add_argument('--eval', help='저장된 측정 폴더를 다시 평가만 한다')
    args = ap.parse_args()
    if args.eval:
        evaluate(args.eval)
        return

    import torch
    model = torch.hub.load(str(YOLO), 'custom', path=str(YOLO / 'yolov5s.pt'), source='local', verbose=False)
    model.conf = 0.10
    names = model.names

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    out = ROOT / 'docs' / 'logs' / f'mixed_{stamp}'
    for sub in ('register/pen', 'register/phone', 'crops'):
        (out / sub).mkdir(parents=True, exist_ok=True)
    cap_dir = ROOT / 'docs' / 'captures'

    cam = cv2.VideoCapture(0)  # detect.py와 같은 기본 백엔드 (MSMF)
    if not cam.read()[0]:
        raise SystemExit('camera not available (카메라 앱이 켜져 있는지 확인)')
    win = 'mixed test'
    cv2.namedWindow(win, cv2.WINDOW_AUTOSIZE)
    cv2.setWindowProperty(win, cv2.WND_PROP_TOPMOST, 1)

    def detect(frame):
        res = model(frame[:, :, ::-1], size=640)
        return res, res.xyxy[0].cpu().numpy()

    def show(img, lines, color=(255, 255, 0), alert=None):
        cv2.imshow(win, overlay(img, lines, color, alert))
        return cv2.waitKey(1) & 0xFF

    def prep(sec, lines):
        t0 = time.monotonic()
        while (left := sec - (time.monotonic() - t0)) > 0:
            ok, frame = cam.read()
            if ok:
                show(frame, lines + [f'{left:4.0f}초 뒤 시작'], (0, 200, 255))

    # ---- 1) 초기 설정
    samples = {'pen': [], 'phone': []}   # (conf, wide, hist)
    saved = {'pen': 0, 'phone': 0}
    for i, (code, desc) in enumerate(SETUP, 1):
        prep(args.prep, [f'초기 설정 {i}/{len(SETUP)}: {desc}'])
        t0 = time.monotonic()
        while (el := time.monotonic() - t0) < args.setup_sec:
            ok, frame = cam.read()
            if not ok:
                continue
            res, det = detect(frame)
            if code in samples and el >= 1.0:          # 각 단계 첫 1초는 버린다
                for x1, y1, x2, y2, conf, c in det:
                    if names[int(c)] != 'cell phone':
                        continue
                    crop = crop_of(frame, x1, y1, x2, y2)
                    wide = (y2 - y1) / max(1.0, x2 - x1) < AR_MAX
                    samples[code].append((float(conf), bool(wide), hist(crop)))
                    if saved[code] < 20 and crop.size:
                        cv2.imwrite(str(out / 'register' / code / f'{saved[code]:02d}_{conf:.2f}.jpg'), crop)
                        saved[code] += 1
            res.render()
            show(np.ascontiguousarray(res.ims[0][:, :, ::-1]),
                 [f'초기 설정 {i}/{len(SETUP)}: {desc}', f'{el:4.0f} / {args.setup_sec}초'])

    pen_wide = [s[0] for s in samples['pen'] if s[1]]
    use = [s[0] for s in samples['phone'] if s[1]]
    c_pen = float(np.percentile(pen_wide, 95)) if pen_wide else 0.0
    c_use = float(np.percentile(use, 10)) if use else 0.0
    ok_setup = bool(use) and c_pen < c_use
    use_conf = float(np.clip((c_pen + c_use) / 2, 0.5, 0.9)) if ok_setup else DEFAULT_USE_CONF
    mean_hist = lambda hs: (np.mean([h for h in hs if h is not None], axis=0)
                            if any(h is not None for h in hs) else None)
    ref_pen = mean_hist([s[2] for s in samples['pen']])
    ref_phone = mean_hist([s[2] for s in samples['phone'] if s[1]])
    calib = {'stamp': stamp, 'ok': ok_setup, 'use_conf': use_conf, 'ar_max': AR_MAX,
             'c_pen_p95': c_pen, 'c_use_p10': c_use,
             'n_pen': len(samples['pen']), 'n_phone': len(samples['phone']),
             'hist_pen': None if ref_pen is None else ref_pen.tolist(),
             'hist_phone': None if ref_phone is None else ref_phone.tolist()}
    (out / 'calib.json').write_text(json.dumps(calib), encoding='utf-8')
    msg = (f'초기 설정 {"완료" if ok_setup else "실패 (기본값 사용)"}: use_conf={use_conf:.3f} '
           f'(펜 상위 {c_pen:.2f}, 휴대폰 하위 {c_use:.2f})')
    print(msg, flush=True)

    # ---- 2) 혼합 측정
    ff = open(out / 'frames.csv', 'w', newline='', encoding='utf-8')
    fd = open(out / 'dets.csv', 'w', newline='', encoding='utf-8')
    wf, wd = csv.writer(ff), csv.writer(fd)
    wf.writerow(['frame', 't', 'gt', 'step'])
    wd.writerow(['frame', 'cls', 'conf', 'x1', 'y1', 'x2', 'y2', 'sim_phone', 'sim_pen'])

    schedule = SCHEDULE[:args.minutes]
    prep(15, [msg[:28], f'혼합 측정 1/{len(schedule)}: {schedule[0]}'])
    gt, frame_no, shot = False, 0, set()
    total = float(args.step_sec * len(schedule))
    t0 = time.monotonic()
    print(f'[{datetime.now():%H:%M:%S}] mixed start', flush=True)
    while (el := time.monotonic() - t0) < total:
        ok, frame = cam.read()
        if not ok:
            continue
        frame_no += 1
        step = int(el // args.step_sec)
        res, det = detect(frame)
        for x1, y1, x2, y2, conf, c in det:
            cls = names[int(c)]
            sp = sn = float('nan')
            if cls in ('cell phone', 'remote'):
                crop = crop_of(frame, x1, y1, x2, y2)
                h = hist(crop)
                sp, sn = sim(h, ref_phone), sim(h, ref_pen)
                if frame_no % 10 == 0 and crop.size:
                    cv2.imwrite(str(out / 'crops' / f'{frame_no:05d}_{cls.replace(" ", "")}_{conf:.2f}.jpg'), crop)
            wd.writerow([frame_no, cls, f'{conf:.3f}', int(x1), int(y1), int(x2), int(y2), f'{sp:.3f}', f'{sn:.3f}'])
        wf.writerow([frame_no, f'{el:.2f}', int(gt), step])

        res.render()
        img = np.ascontiguousarray(res.ims[0][:, :, ::-1])
        left = args.step_sec - (el % args.step_sec)
        lines = [f'{step + 1}/{len(schedule)}: {schedule[step]}', f'남은 {left:3.0f}초']
        if left <= 10 and step + 1 < len(schedule):
            lines.append(f'다음: {schedule[step + 1]}')
        key = show(img, lines, alert='정답: 휴대폰 사용 중' if gt else None)
        if step not in shot and el % args.step_sec >= args.step_sec / 2:
            shot.add(step)
            cv2.imwrite(str(cap_dir / f'mixed_{step + 1:02d}_{datetime.now():%H%M%S}.jpg'),
                        overlay(img, lines, alert='정답: 휴대폰 사용 중' if gt else None))
        if key == ord(' '):
            gt = not gt
            print(f'  [{el:6.1f}s] gt -> {"use" if gt else "none"}', flush=True)
        elif key == ord('q'):
            print('aborted', flush=True)
            break

    ff.close()
    fd.close()
    cam.release()
    cv2.destroyAllWindows()
    print(f'\nlog: {out}\n')
    evaluate(out)


if __name__ == '__main__':
    main()
