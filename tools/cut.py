#!/usr/bin/env python3
"""按剪辑表 edl.yaml 出片，并自检。改剪辑表的一行，重跑即可。

  python tools/cut.py EP15                       # 用 episodes/EP15/edit/edl.yaml
  python tools/cut.py EP15 --edl edit/edl_v4.yaml

剪辑表格式（见 examples/EP15/edit/edl.yaml）：
  output: edit/EP15_rough_v3.mp4
  size: [720, 1280]
  fps: auto            # auto = 取成片里占时长最多的素材帧率；也可写死 24 / 30
  black: 0.5           # 场次之间闪黑默认时长
  end_black: 1.0
  loudnorm: -16
  sources: {G01: videos/EP15_G01_....mp4, ...}
  segments:
    - {name: S1-01 短信, src: G01, in: 0.00, out: 1.75}
    - {black: true}                                   # 用默认 black 时长；也可 {black: 0.8}
    - {name: S2-01 进院, src: G03, in: 0, out: 3.17, mute: [[0, 2.6]], amb: [G03, 27.4]}
    - {name: ..., carry: [G01, 11.2, 13.5]}           # 声音带过后面的镜头（L-cut）；默认不要跨场次黑场
    - {name: ..., text: "That afternoon"}             # 画面字幕（默认不用）
自检：缩略图表、成片里的硬切是否都在剪辑点上、每个剪辑点前后 0.08 秒有没有人声（切到台词）、
      环境声替换的来源段里有没有人声。结果写进 edit/<输出名>_check.md。
"""
from __future__ import annotations

import argparse
import shutil
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from djlib import (contact_sheet, detect_cuts, ep_dir, load_audio, load_yaml, probe, run,  # noqa: E402
                   voice_segments)

FONT_CANDIDATES = ['/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/System/Library/Fonts/Helvetica.ttc',
                   'C:/Windows/Fonts/arial.ttf']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ep')
    ap.add_argument('--edl', default='edit/edl.yaml')
    a = ap.parse_args()
    ep = a.ep
    root = ep_dir(ep)
    edl = load_yaml(root / a.edl)
    W, H = edl.get('size', [720, 1280])
    src = {k: (root / v if not Path(v).is_absolute() else Path(v)) for k, v in edl['sources'].items()}
    for k, p in src.items():
        if not p.exists():
            sys.exit(f'找不到素材 {k}: {p}')
    segs = edl['segments']
    out = root / edl.get('output', f'edit/{ep}_rough.mp4')
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = root / 'edit' / '_tmp'
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    # 帧率：以导入的素材为准
    if str(edl.get('fps', 'auto')) == 'auto':
        w = {}
        for s in segs:
            if s.get('src'):
                f = probe(src[s['src']])['fps']
                w[f] = w.get(f, 0) + (s['out'] - s['in'])
        FPS = max(w, key=w.get)
        print('输出帧率', float(FPS), '（按素材时长：', {float(k): round(v, 1) for k, v in w.items()}, '）')
    else:
        FPS = Fraction(str(edl['fps']))
    tb = f'1/{FPS.numerator * 1000}'
    VF = (f'scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,'
          f'fps={FPS},settb={tb},format=yuv420p')
    ENC = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-c:a', 'aac', '-b:a', '192k',
           '-ar', '48000', '-ac', '2']
    font = next((f for f in FONT_CANDIDATES if Path(f).exists()), None)

    parts, timeline, t, warns = [], [], 0.0, []
    for i, s in enumerate(segs):
        p = tmp / f'{i:03d}.mp4'
        if s.get('black') is not None and not s.get('src'):
            d = float(edl.get('black', 0.5)) if s['black'] is True else float(s['black'])
            if s.get('end'):
                d = float(edl.get('end_black', 1.0))
            run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'color=black:s={W}x{H}:r={FPS}:d={d}',
                 '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', str(d),
                 '-vf', f'setsar=1,settb={tb},format=yuv420p'] + ENC + [str(p)])
            parts.append(p)
            timeline.append((t, d, '黑场', None))
            t += d
            continue
        tin = float(s['in'])
        dur = float(round((float(s['out']) - tin) * FPS) / FPS)
        vf = VF
        if s.get('text') and font:
            vf += (f",drawtext=fontfile={font}:text='{s['text']}':fontcolor=white:fontsize=40:"
                   f"x=(w-text_w)/2:y=h*0.12:shadowcolor=black@0.6:shadowx=2:shadowy=2:enable='lt(t,2.2)'")
        fade = f'apad,atrim=0:{dur:.5f},afade=t=in:st=0:d=0.03,afade=t=out:st={dur - 0.03:.4f}:d=0.03'
        if s.get('mute'):
            amb_src, amb_t = s['amb']
            vol = '*'.join(f'(1-between(t,{x0 - tin:.3f},{x1 - tin:.3f}))' for x0, x1 in s['mute'])
            fc = (f'[0:v]{vf}[v];[0:a]aresample=48000,volume=\'{vol}\':eval=frame[a0];'
                  f'[1:a]aresample=48000,atrim={amb_t}:{float(amb_t) + dur},asetpts=PTS-STARTPTS,'
                  f'volume=\'1-({vol})\':eval=frame[a1];[a0][a1]amix=inputs=2:normalize=0,{fade}[a]')
            run(['ffmpeg', '-y', '-v', 'error', '-ss', str(tin), '-t', str(dur), '-i', str(src[s['src']]),
                 '-i', str(src[amb_src]), '-filter_complex', fc, '-map', '[v]', '-map', '[a]', '-t', str(dur)]
                + ENC + [str(p)])
            # 环境声来源里有没有人声
            aa = load_audio(src[amb_src])
            vs = [v for v in voice_segments(aa) if v[0] < float(amb_t) + dur and v[1] > float(amb_t)]
            if vs:
                warns.append(f"{s.get('name')}：环境声来源 {amb_src} {amb_t}–{float(amb_t) + dur:.1f}s 里有人声 {vs}，换一段")
        else:
            run(['ffmpeg', '-y', '-v', 'error', '-ss', str(tin), '-t', str(dur), '-i', str(src[s['src']]),
                 '-vf', vf, '-af', f'aresample=48000,{fade}', '-t', str(dur)] + ENC + [str(p)])
        parts.append(p)
        timeline.append((t, dur, s.get('name', s['src']), s))
        t += dur

    lst = tmp / 'list.txt'
    lst.write_text(''.join(f"file '{p}'\n" for p in parts))
    cat = tmp / 'concat.mp4'
    run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(lst), '-c', 'copy', str(cat)])

    # 声音带入（L-cut）
    inputs, fc, labels = ['-i', str(cat)], [], ['[0:a]']
    for t0, d, name, s in timeline:
        if s and s.get('carry'):
            cs, x0, x1 = s['carry']
            at = int(round((t0 + d) * 1000))
            k = len(labels)
            inputs += ['-i', str(src[cs])]
            fc.append(f'[{k}:a]aresample=48000,atrim={x0}:{x1},asetpts=PTS-STARTPTS,'
                      f'afade=t=out:st={float(x1) - float(x0) - 0.25:.3f}:d=0.25,adelay={at}|{at}[o{k}]')
            labels.append(f'[o{k}]')
    fc.append(''.join(labels) + f'amix=inputs={len(labels)}:normalize=0,'
              f'loudnorm=I={edl.get("loudnorm", -16)}:TP=-1.5:LRA=11[a]')
    run(['ffmpeg', '-y', '-v', 'error'] + inputs + ['-filter_complex', ';'.join(fc), '-map', '0:v', '-map', '[a]',
                                                     '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
                                                     '-movflags', '+faststart', str(out)])
    shutil.rmtree(tmp, ignore_errors=True)

    # ───────── 自检 ─────────
    info = probe(out)
    seg_starts = [round(t0, 2) for t0, d, n, s in timeline][1:]
    cuts = detect_cuts(out)
    stray = [c for c in cuts if not any(abs(c - b) < 0.1 for b in seg_starts)]
    # 剪辑点有没有切到台词：回到素材里看入点/出点是否落在一句话中间。
    # 和上一段/下一段是同一素材首尾相接（≤0.15s）的不算——声音本来就是连着的。
    src_audio, src_vsegs = {}, {}
    for k in {x['src'] for x in segs if x.get('src')}:
        src_audio[k] = load_audio(src[k])
        src_vsegs[k] = voice_segments(src_audio[k])

    def inside_speech(k, x, s):
        for m0, m1 in s.get('mute') or []:
            if m0 - 0.05 <= x <= m1 + 0.05:
                return None
        for v0, v1 in src_vsegs[k]:
            if v0 + 0.1 < x < v1 - 0.1:
                return (v0, v1)
        return None

    src_rows = [r for r in timeline if r[3]]
    rows = []
    for (t0, d, name, s) in timeline:
        note = ''
        if s:
            j = src_rows.index((t0, d, name, s))
            prev = src_rows[j - 1][3] if j > 0 else None
            nxt = src_rows[j + 1][3] if j + 1 < len(src_rows) else None
            joined_in = prev and prev['src'] == s['src'] and abs(float(s['in']) - float(prev['out'])) <= 0.15
            joined_out = nxt and nxt['src'] == s['src'] and abs(float(nxt['in']) - float(s['out'])) <= 0.15
            hits = []
            if not joined_in and (v := inside_speech(s['src'], float(s['in']), s)):
                hits.append(f"入点在素材人声 {v[0]}–{v[1]}s 中间")
            if not joined_out and not s.get('carry') and (v := inside_speech(s['src'], float(s['out']), s)):
                hits.append(f"出点在素材人声 {v[0]}–{v[1]}s 中间")
            if hits:
                note = ' ⚠ ' + '；'.join(hits)
        src_s = f"{s['src']} {float(s['in']):.2f}–{float(s['out']):.2f}" if s else ''
        rows.append(f"| {int(t0 // 60)}:{t0 % 60:05.2f} | {name} | {src_s} | {d:.2f} | {note.strip() or '—'} |")
    sheet = out.with_name(out.stem + '_sheet.jpg')
    contact_sheet(out, sheet, fps=1, cols=12, width=150)
    md = [f'# {out.name} 自检', '',
          f"时长 {info['duration']:.2f}s，{float(info['fps'])} 帧，{info['width']}×{info['height']}", '',
          '| 时间 | 段落 | 素材 | 时长 | 剪辑点检查 |', '|---|---|---|---|---|'] + rows + ['']
    md.append(f'成片里不在剪辑点上的硬切：{stray or "无"}（素材内部的运镜急推也会出现在这里，看缩略图确认）')
    md += [f'- ⚠ {w}' for w in warns]
    chk = out.with_name(out.stem + '_check.md')
    chk.write_text('\n'.join(md) + '\n', encoding='utf-8')
    print('\n'.join(md))
    print(f'\n✓ {out.relative_to(root)}  缩略图 {sheet.name}  自检 {chk.name}')


if __name__ == '__main__':
    main()
