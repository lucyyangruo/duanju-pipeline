#!/usr/bin/env python3
"""审片的机械部分：把每条视频拆成“镜头 × 人声”，和 shots.yaml 对照，给审片 agent 和人看。

  python tools/review.py EP15                     # videos/ 里所有还没审过的视频
  python tools/review.py EP15 --files EP15_G03_erchun-chengmeng_30s_v1.mp4
  python tools/review.py EP15 --all               # 全部重审

每条视频输出到 episodes/<集>/review/<视频名>/：
  sheet.jpg      带时间码的缩略图表（每秒 2 帧）
  shot_XX.jpg    每个镜头的首、中、尾三帧（给看图审片用）
  review.json    元数据、硬切点、镜头列表、每段人声（起止、音高、男/女）、和 shots.yaml 的对照、自动发现的问题
  review.md      同上的表格版，判定一栏留空，由审片 agent 填写、人确认
自动发现的问题：镜头数和设计不符；无台词镜头里有人声；该说话的镜头没有人声；说话人性别和设计不符；
               画面开头 / 结尾有多余的空镜（需看图确认）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from djlib import (contact_sheet, detect_cuts, ep_dir, frame_at, gender_of, load_audio, load_shots,  # noqa: E402
                   pitch, probe, voice_segments)

NAME_RE = re.compile(r'^(?P<ep>[^_]+)_(?P<eid>[A-Za-z]\d+)_(?P<ch>.+?)_(?P<dur>\d+)s_v(?P<take>\d+)\.mp4$')


def align(det, design, dur, gt):
    n, m = len(det), len(design)
    if not m:
        for s in det:
            s['design'], s['_d'] = None, None
        return
    dtot = max(d['t'][1] for d in design) or 1

    def spk(d):
        w = [ln.get('who') for ln in (d.get('lines') or []) if ln.get('who')]
        if d.get('os'):
            w.append(d['os'].get('who'))
        return w

    def cost(i, j):
        s, d = det[i], design[j]
        c = abs((s['t0'] + s['t1']) / 2 / dur - (d['t'][0] + d['t'][1]) / 2 / dtot) * 4
        v = [x for x in s['voices'] if min(x['t1'], s['t1']) - max(x['t0'], s['t0']) >= 0.15]
        talk = bool(spk(d))
        if talk != bool(v):
            c += 1.0
        want = {gt.get(w) for w in spk(d) if gt.get(w)}
        got = {x['gender'] for x in v if x['gender'] != '?'}
        if want and got and not (want & got):
            c += 0.7
        return c

    INF = 1e9
    dp = [[INF] * m for _ in range(n)]
    bk = [[None] * m for _ in range(n)]
    for j in range(min(2, m)):
        dp[0][j] = cost(0, j) + (0.8 if j else 0)
    for i in range(1, n):
        for j in range(m):
            opts = [(dp[i - 1][j] + 0.6, j)]                       # 多切：两个检测镜头对一个设计镜头
            if j >= 1:
                opts.append((dp[i - 1][j - 1], j - 1))
            if j >= 2:
                opts.append((dp[i - 1][j - 2] + 0.8, j - 2))         # 合并：跳过一个设计镜头
            best = min(opts)
            dp[i][j], bk[i][j] = best[0] + cost(i, j), best[1]
    j = min(range(max(0, m - 2), m), key=lambda k: dp[n - 1][k] + (0.8 if k < m - 1 else 0))
    for i in range(n - 1, -1, -1):
        det[i]['design'], det[i]['_d'] = design[j].get('id'), design[j]
        j = bk[i][j] if i else j


def gender_table(shots) -> dict:
    return shots.get('gender', {}) or {}


def analyze(ep, video: Path, shots: dict) -> dict:
    out_dir = ep_dir(ep) / 'review' / video.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    dur = info['duration']
    cuts = detect_cuts(video)
    bounds = [0.0] + cuts + [round(dur, 3)]
    shots_det = [{'i': i + 1, 't0': bounds[i], 't1': bounds[i + 1]} for i in range(len(bounds) - 1)]
    # 小于 0.4 秒的“镜头”是急推、闪白之类的过渡帧，并进前一个镜头
    merged = []
    for s in shots_det:
        if merged and s['t1'] - s['t0'] < 0.4:
            merged[-1]['t1'] = s['t1']
        else:
            merged.append(s)
    for i, s in enumerate(merged):
        s['i'] = i + 1
    shots_det = merged
    a = load_audio(video)
    segs = []
    for s0, s1 in voice_segments(a):
        f0 = pitch(a, s0, s1)
        segs.append({'t0': s0, 't1': s1, 'f0': f0, 'gender': gender_of(f0)})
    for s in shots_det:
        s['voices'] = [v for v in segs if v['t0'] < s['t1'] and v['t1'] > s['t0']]
    contact_sheet(video, out_dir / 'sheet.jpg')
    # 每镜三帧
    for s in shots_det:
        ts = [s['t0'] + 0.08, (s['t0'] + s['t1']) / 2, max(s['t0'], s['t1'] - 0.08)]
        ims = []
        for k, t in enumerate(ts):
            p = out_dir / f'_f{k}.jpg'
            frame_at(video, t, p, width=360)
            ims.append(Image.open(p).convert('RGB'))
        W = sum(i.width for i in ims)
        c = Image.new('RGB', (W, ims[0].height), 'black')
        x = 0
        for im in ims:
            c.paste(im, (x, 0)); x += im.width
        c.save(out_dir / f"shot_{s['i']:02d}.jpg", quality=85)
        s['frames'] = f"shot_{s['i']:02d}.jpg"
    for p in out_dir.glob('_f*.jpg'):
        p.unlink()

    # 对照设计
    m = NAME_RE.match(video.name)
    design, issues = [], []
    eid = m.group('eid') if m else None
    entry = next((e for e in shots.get('entries', []) if e['id'] == eid), None) if eid else None
    gt = gender_table(shots)
    if entry:
        design = entry.get('shots', []) or []
        if len(design) != len(shots_det):
            issues.append(f'检测到 {len(shots_det)} 个镜头，设计是 {len(design)} 个（模型合并 / 多切了镜头，或多出起幅、落幅空镜；下面按时间重叠对应）')
        # 检测镜头 → 设计镜头：单调对齐（模型的切点会整体漂移，镜头会被合并或多切），
        # 代价 = 相对位置差 ＋ 有无人声不符 ＋ 说话人性别不符
        align(shots_det, design, dur, gt)
        hit = {s['design'] for s in shots_det}
        for d in design:
            if d.get('id') not in hit:
                issues.append(f"设计镜头 {d.get('id')}（{d['t'][0]}–{d['t'][1]}s）没有对应的检测镜头，可能被合并进相邻镜头")
        for s in shots_det:
            d = s['_d']
            if d is None:
                issues.append(f"镜头{s['i']}（{s['t0']:.2f}–{s['t1']:.2f}）在设计时间之外，可能是多出的空镜")
                continue
            spk = [ln.get('who') for ln in (d.get('lines') or []) if ln.get('who')]
            if d.get('os'):
                spk.append(d['os'].get('who'))
            vin = [v for v in s['voices'] if min(v['t1'], s['t1']) - max(v['t0'], s['t0']) >= 0.15]
            if not spk and vin:
                issues.append(f"镜头{s['i']}（设计 {d.get('id')}）应无人声，检测到 {[(v['t0'], v['t1'], v['gender']) for v in vin]}")
            if spk and not vin:
                issues.append(f"镜头{s['i']}（设计 {d.get('id')}）应有 {'、'.join(spk)} 说话，没检测到人声")
            want = {gt.get(w) for w in spk if gt.get(w)}
            got = {v['gender'] for v in vin if v['gender'] != '?'}
            if want and got and not got & want:
                issues.append(f"镜头{s['i']}（设计 {d.get('id')}）应是{'/'.join(want)}声，检测到{'/'.join(got)}声")
        for s in shots_det:
            s.pop('_d', None)
    else:
        issues.append('文件名不符合 <集>_<条目>_<渠道>_<时长>s_v<次>.mp4，无法和 shots.yaml 对照')
    rep = {'file': video.name, 'entry': eid, 'duration': round(dur, 2), 'fps': str(info.get('fps')),
           'size': f"{info.get('width')}x{info.get('height')}", 'cuts': cuts, 'shots': shots_det,
           'voices': segs, 'design': [d.get('id') for d in design], 'auto_issues': issues,
           'verdicts': [{'shot': s['i'], 'design': s.get('design'),
                         'verdict': '', 'in': None, 'out': None, 'note': ''} for s in shots_det]}
    (out_dir / 'review.json').write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    md = [f"# 审片：{video.name}", '',
          f"时长 {rep['duration']}s，{rep['fps']} 帧，{rep['size']}；硬切 {cuts}", '',
          '| 镜头 | 区间 | 设计 | 人声（起止 / 音高 / 性别） | 判定 | 入出点 | 说明 |', '|---|---|---|---|---|---|---|']
    for i, s in enumerate(shots_det):
        dz = s.get('design') or '—'
        vs = '；'.join(f"{v['t0']}–{v['t1']} {v['f0'] or '?'}Hz {v['gender']}" for v in s['voices']) or '无'
        md.append(f"| {s['i']} | {s['t0']:.2f}–{s['t1']:.2f} | {dz} | {vs} |  |  |  |")
    md += ['', '自动发现：'] + [f'- {x}' for x in issues or ['无']]
    (out_dir / 'review.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ep')
    ap.add_argument('--files', nargs='*')
    ap.add_argument('--all', action='store_true')
    a = ap.parse_args()
    shots = load_shots(a.ep)
    vdir = ep_dir(a.ep) / 'videos'
    vids = [vdir / f for f in a.files] if a.files else sorted(vdir.glob('*.mp4'))
    for v in vids:
        done = (ep_dir(a.ep) / 'review' / v.stem / 'review.json').exists()
        if done and not (a.all or a.files):
            continue
        rep = analyze(a.ep, v, shots)
        print(f"✓ {v.name}：{len(rep['shots'])} 个镜头，{len(rep['voices'])} 段人声，自动发现 {len(rep['auto_issues'])} 个问题")
        for x in rep['auto_issues']:
            print('   ⚠', x)


if __name__ == '__main__':
    main()
