#!/usr/bin/env python3
"""手册自检 + 提示词检查：把《制作流程》第三节、第五节里能写成规则的部分自动查一遍。

  python tools/lint.py EP15              # shots.yaml ＋ 已有的提示词
  python tools/lint.py EP15 --yaml-only  # 只查 shots.yaml（写提示词之前）

❌ 错误：必须改；⚠ 提醒：看情况改。结果同时写进 episodes/<集>/lint_report.md。
每条规则后面的括号是它的来源（哪一集出过这个问题）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from djlib import WORDS_PER_SEC, CONFIG, ep_dir, load_shots, load_yaml, shot_words, expand_env  # noqa: E402
from pack import resolve  # noqa: E402

ACTION_VERBS = ['走进', '走出', '走来', '走过', '推开', '拿起', '刚走', '进门', '出门', '打开', '跑', '坐下',
                '站起', '转身', '递给', '放下', '拉开']
SECTION_RE = re.compile(r'^\[(\d\d:\d\d(?:\.\d+)?)[–-](\d\d:\d\d(?:\.\d+)?)\]\s*(.*)$', re.M)


def tsec(s):
    m, x = s.split(':')
    return int(m) * 60 + float(x)


def strip_quotes(text):
    return re.sub(r'“[^”]*”', '', text)


def parse_prompt(text):
    secs = []
    ms = list(SECTION_RE.finditer(text))
    for i, m in enumerate(ms):
        body = text[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(text)]
        secs.append({'t0': tsec(m.group(1)), 't1': tsec(m.group(2)), 'title': m.group(3).strip(), 'body': body})
    head = text[: ms[0].start()] if ms else text
    return head, secs


class Report:
    def __init__(self):
        self.items = []

    def err(self, where, msg):
        self.items.append(('❌', where, msg))

    def warn(self, where, msg):
        self.items.append(('⚠', where, msg))

    @property
    def errors(self):
        return sum(1 for i in self.items if i[0] == '❌')


def lint_yaml(ep, shots, R: Report, channels):
    posture = shots.get('posture', {}) or {}
    voices = shots.get('voices', {}) or {}
    for e in shots.get('entries', []):
        eid, dur = e['id'], float(e['duration'])
        ch = (channels.get('channels') or {}).get(e.get('channel'))
        if channels and not ch:
            R.err(eid, f"渠道 {e.get('channel')} 不在 channels.yaml 里")
        elif ch and ch.get('billing') == 'per_entry' and int(dur) not in [int(x) for x in ch.get('durations', [])]:
            R.err(eid, f"{e['channel']} 按条只支持 {ch.get('durations')} 秒，写的是 {dur}")
        # 素材存在
        for it in e.get('images', []) or []:
            if not resolve(ep, shots, it).exists():
                R.err(eid, f'找不到图片 {it}')
        for who in e.get('audios', []) or []:
            if not resolve(ep, shots, voices.get(who, who)).exists():
                R.err(eid, f'找不到 {who} 的音色参考 {voices.get(who, who)}')
        if ch and len(e.get('images', []) or []) > int(ch.get('max_images', 99)):
            R.err(eid, f"图片 {len(e['images'])} 张，超过渠道上限 {ch['max_images']}")
        # 台词量（制作流程二：≤60%，最高点 ≤65%）
        sh = e.get('shots', []) or []
        w = sum(shot_words(s) for s in sh)
        lim = 0.65 if e.get('peak') else 0.60
        if dur <= 8:                      # 单句补镜：短条目容许更满（EP15 B02 71% 正常）
            lim = 0.75
        ratio = w / (dur * WORDS_PER_SEC)
        if ratio > lim + 0.05 + 1e-9:
            R.err(eid, f'台词量 {w} 词 = {ratio:.0%}，超过 {lim:.0%} 太多（EP13 台词加速）')
        elif ratio > lim + 1e-9:
            R.warn(eid, f'台词量 {w} 词 = {ratio:.0%}，略超 {lim:.0%}（EP16 实测 60–65% 仍正常）')
        # 时间
        last = 0.0
        for s in sh:
            sid = s.get('id', '?')
            t0, t1 = s['t']
            if t0 < last - 1e-6:
                R.err(f'{eid}/{sid}', f'时间重叠：{t0} < 上一镜结束 {last}')
            last = t1
            spoken = shot_words(s) / WORDS_PER_SEC
            if spoken and t1 - t0 + 1e-6 < spoken:
                R.err(f'{eid}/{sid}', f'镜头 {t1 - t0:.1f}s 比台词估时 {spoken:.1f}s 还短，说不完（EP15 手册 v3）')
            elif spoken and t1 - t0 + 1e-6 < spoken + 0.5:
                R.warn(f'{eid}/{sid}', f'镜头 {t1 - t0:.1f}s，台词 {spoken:.1f}s，余量不足 0.5s')
            ppl = s.get('people', []) or []
            if '全景' in (s.get('framing') or '') and len(ppl) > 7:
                R.warn(f'{eid}/{sid}', f'全景里点名 {len(ppl)} 人（>7），次要人物会被丢掉或合并；其余写成后景，或拆两镜（EP15 G05）')
            for who in ppl:
                if who in posture and not s.get('posture', {}).get(who):
                    pass  # 姿态在提示词里查
            if s.get('os') and not s.get('os', {}).get('who'):
                R.err(f'{eid}/{sid}', 'OS 没写是谁')
        if last > dur + 1e-6:
            R.err(eid, f'最后一镜结束在 {last}s，超过条目 {dur}s')
        elif dur >= 15 and last > dur - 0.4:
            R.warn(eid, f'最后一镜结束在 {last}s，条目 {dur}s，尾部余量不足 0.5s')
        # 外形相近的人（EP15 G03）
        for grp in shots.get('similar_people', []) or []:
            names = grp.get('names') or [grp.get('name')]
            present = {n for s in sh for n in (s.get('people') or []) if n in names}
            if len(names) > 1 and len(present) > 1:
                R.warn(eid, f"同条里有外形相近的 {', '.join(present)}：每镜都要重复服装区分点（EP15 布列塔尼）")


def lint_prompts(ep, shots, R: Report):
    forbid = shots.get('forbid', []) or []
    posture = shots.get('posture', {}) or {}
    similar = {}
    for grp in shots.get('similar_people', []) or []:
        for n, k in (grp.get('keys') or {}).items():
            similar[n] = k
    for e in shots.get('entries', []):
        eid = e['id']
        files = sorted((ep_dir(ep) / 'prompts').glob(f'{ep}_{eid}_*.txt'))
        if not files:
            R.warn(eid, '还没有提示词')
            continue
        text = files[-1].read_text(encoding='utf-8')
        head, secs = parse_prompt(text)
        if '【总控】' not in text or '【时间戳分镜】' not in text:
            R.err(eid, '缺【总控】或【时间戳分镜】')
        for bad in ('情感解析', 'LUT', 'ARRI', 'SONY', 'RED ', 'CANON', '摄影机'):
            if bad in text:
                R.err(eid, f'提示词里有“{bad}”（制作流程五：不写情感解析和摄影机型号）')
        # 禁词（台词里出现可以）
        bare = strip_quotes(text)
        for w in forbid:
            if w in bare:
                R.err(eid, f'提示词里出现了“{w}”：画面里不该出现的东西一个字都不提（EP16 腕表）')
        # @图N / @音频N
        ni, na = len(e.get('images', []) or []), len(e.get('audios', []) or [])
        refs_i = {int(x) for x in re.findall(r'@图(\d+)', text)}
        refs_a = {int(x) for x in re.findall(r'@音频(\d+)', text)}
        if refs_i and max(refs_i) > ni:
            R.err(eid, f'引用了 @图{max(refs_i)}，但只上传 {ni} 张')
        if refs_a and max(refs_a) > na:
            R.err(eid, f'引用了 @音频{max(refs_a)}，但只上传 {na} 个')
        for i in range(1, ni + 1):
            if i not in refs_i:
                R.warn(eid, f'@图{i} 上传了但提示词里没引用')
        # 分段
        shot_secs = [s for s in secs if '镜头' in s['title']]
        ys = e.get('shots', []) or []
        if len(shot_secs) != len(ys):
            R.err(eid, f'提示词有 {len(shot_secs)} 个镜头，shots.yaml 有 {len(ys)} 个；后面的逐镜检查按顺序对应，可能错位')
        if secs and secs[-1]['t1'] > float(e['duration']) + 1e-6:
            R.err(eid, f"时间戳到 {secs[-1]['t1']}s，超过条目时长 {e['duration']}s")
        for s in secs:
            if '起幅' in s['title']:
                hit = [v for v in ACTION_VERBS if v in strip_quotes(s['body'])]
                if hit:
                    R.err(eid, f'起幅里有动作“{"、".join(hit)}”：起幅只写静止状态，否则会被重演一遍（EP15 G04）')
            if '落幅' in s['title'] and '看着' in s['body']:
                R.warn(eid, '落幅里写了“看着…”，可能被理解成视点空镜；写“画面里仍是谁”（EP15 G02）')
        for y, s in zip(ys, shot_secs):
            where = f"{eid}/{y.get('id', s['title'])}"
            body = s['body']
            if abs(s['t0'] - y['t'][0]) > 0.3 or abs(s['t1'] - y['t'][1]) > 0.3:
                R.warn(where, f"时间戳 {s['t0']}–{s['t1']} 和 shots.yaml {y['t']} 不一致")
            if '场景：' not in body:
                R.warn(where, '没写“场景：”（每镜锚定场景，EP13）')
            lines = y.get('lines') or []
            if not lines and not y.get('os') and '没有任何人声' not in body:
                R.err(where, '无台词镜头要写“这一镜没有任何人声”（EP15 多出 4 处人声）')
            for ln in lines:
                if ln.get('text') and ln['text'] not in body:
                    R.err(where, f"台词没有原样出现：{ln['text'][:40]}")
                if ln.get('who') and f"只有{ln['who']}在说话" not in body:
                    R.warn(where, f"没写“只有{ln['who']}在说话”")
            if y.get('os'):
                if '嘴唇始终闭合' not in body:
                    R.err(where, 'OS 镜头要写“嘴唇始终闭合，这一镜没有人张嘴说话”（EP15 G05 验证）')
                if y['os'].get('text') and y['os']['text'] not in body:
                    R.err(where, 'OS 台词没有原样出现')
            for who in y.get('people', []) or []:
                if who in posture and posture[who] not in body:
                    R.warn(where, f'{who} 的姿态“{posture[who]}”没写进这一镜（只写在总控会被忽略，EP15 G05）')
                if who in similar and similar[who] not in body:
                    R.warn(where, f'{who} 的服装区分点“{similar[who]}”没写进这一镜（EP15 G03）')
            if re.search(r'(纸|欠条|文件|信封).{0,12}(拍在|拍下)', body) and '手掌下' not in body and '手掌压' not in body:
                R.warn(where, '手里拿着东西“拍”：写成“手掌压着纸一起拍下去，纸始终在手掌下面”（EP15 G05）')
            for soft in ('工装', '衣服', '外套', '毯子', '围巾'):
                if soft in body and re.search(r'拿起|提起|拎起', body) and '垂' not in body:
                    R.warn(where, f'拿起{soft}：写出软布料展开、下垂的物理状态（EP15 G01）')
                    break


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ep')
    ap.add_argument('--yaml-only', action='store_true')
    a = ap.parse_args()
    shots = load_shots(a.ep)
    chp = CONFIG / 'channels.yaml'
    channels = expand_env(load_yaml(chp)) if chp.exists() else {}
    R = Report()
    lint_yaml(a.ep, shots, R, channels)
    if not a.yaml_only:
        lint_prompts(a.ep, shots, R)
    out = [f'# {a.ep} 检查报告', '', f'错误 {R.errors} 条，提醒 {len(R.items) - R.errors} 条', '']
    for lvl, where, msg in R.items:
        out.append(f'- {lvl} **{where}**：{msg}')
    (ep_dir(a.ep) / 'lint_report.md').write_text('\n'.join(out) + '\n', encoding='utf-8')
    print('\n'.join(out))
    sys.exit(1 if R.errors else 0)


if __name__ == '__main__':
    main()
