#!/usr/bin/env python3
"""The Last Boat: build the sound.

    python3 lastboat/mix.py

Builds the shared M&E stem (rain, water, boat creaks, harbour bell, music), then lays each
language's lines over it on the English timeline. A line starts on its English cue, unless the
line before it is still speaking, in which case it waits for it. Writes mixes/*.mp3 and
mixes/timings.json with the measured start, end, lateness and overrun of every line.
Needs ffmpeg on the path."""
import json, os, re, subprocess, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOTAL = 25.52       # length of the English scene
ME_LEN = 32.0       # the M&E is built longer, so a dub that runs late still has sound under it
# line, cue start, cue length (seconds). Four seconds of open, then the lines back to back.
CUES = [(1, 4.000, 3.240), (2, 7.240, 2.120), (3, 9.360, 4.040), (4, 13.400, 1.160),
        (5, 14.560, 3.720), (6, 18.280, 2.600), (7, 20.880, 1.800), (8, 22.680, 1.800)]
TRACKS = ['en', 'es-literal', 'es-adapted']
GAP = 0.12          # shortest silence left between two lines
ME_UNDER = -2.0     # dB applied to the M&E under dialogue


def ff(*args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args], check=True)


def speech(path):
    """Where the voice starts and stops inside a line file."""
    log = subprocess.run(['ffmpeg', '-hide_banner', '-i', path, '-af', 'silencedetect=noise=-40dB:d=0.08',
                          '-f', 'null', '-'], capture_output=True, text=True).stderr
    h, m, s = re.search(r'Duration: (\d+):(\d+):([\d.]+)', log).groups()
    dur = int(h) * 3600 + int(m) * 60 + float(s)
    ss = [float(x) for x in re.findall(r'silence_start: (-?[\d.]+)', log)]
    se = [float(x) for x in re.findall(r'silence_end: ([\d.]+)', log)]
    start = se[0] if ss and ss[0] <= 0.02 and se else 0.0
    end = ss[-1] if ss and (len(se) < len(ss) or se[-1] >= dur - 0.03) else dur
    return start, end


def build_me(tmp):
    st = lambda n: os.path.join(HERE, 'stems', n)
    fx, mu, me = (os.path.join(tmp, n) for n in ('fx.wav', 'music.wav', 'me.wav'))
    ff('-stream_loop', '-1', '-i', st('rain.mp3'), '-stream_loop', '-1', '-i', st('water.mp3'),
       '-i', st('creak_1.mp3'), '-i', st('creak_2.mp3'), '-i', st('bell_1.mp3'), '-i', st('bell_2.mp3'),
       '-filter_complex',
       '[0]volume=10dB[a];[1]volume=-5dB[b];[2]adelay=1500:all=1[c];[3]adelay=13500:all=1[d];'
       '[4]adelay=300:all=1[e];[5]adelay=20000:all=1[f];'
       f'[a][b][c][d][e][f]amix=inputs=6:normalize=0:duration=longest,atrim=0:{ME_LEN},'
       'aformat=sample_rates=48000:channel_layouts=stereo[o]', '-map', '[o]', fx)
    ff('-i', st('music.mp3'), '-af', f'volume=-9dB,atrim=0:{ME_LEN},aformat=sample_rates=48000:channel_layouts=stereo', mu)
    ff('-i', fx, '-i', mu, '-filter_complex', '[0][1]amix=inputs=2:normalize=0:duration=longest[o]', '-map', '[o]', me)
    return me


def build_track(track, me, out):
    en = {l: speech(os.path.join(HERE, 'audio', 'en', f'L{l}.mp3')) for l, _, _ in CUES}
    lines, inputs, filt, prev_end = [], [], [], 0.0
    for i, (l, cue, length) in enumerate(CUES):
        f = os.path.join(HERE, 'audio', track, f'L{l}.mp3')
        s, e = speech(f)
        want = cue + en[l][0]                       # where the English voice starts
        # English is the performance the scene was cut to, so it never waits. A dub does.
        onset = want if track == 'en' or not lines else max(want, prev_end + GAP)
        prev_end = onset + (e - s)
        en_end = cue + en[l][1]
        lines.append(dict(line=l, english_start=round(want, 3), english_end=round(en_end, 3),
                          start=round(onset, 3), end=round(prev_end, 3),
                          late=round(onset - want, 3), over=round(max(0.0, prev_end - en_end), 3),
                          length_vs_english=round((e - s) / (en[l][1] - en[l][0]), 2)))
        inputs += ['-i', f]
        filt.append(f'[{i}]adelay={int(round((onset - s) * 1000))}:all=1,'
                    f'aformat=sample_rates=48000:channel_layouts=stereo[d{i}]')
    n = len(CUES)
    total = max(TOTAL, prev_end + 1.2)              # a dub that ends late makes the scene longer
    filt.append(''.join(f'[d{i}]' for i in range(n)) + f'amix=inputs={n}:normalize=0:duration=longest,apad[dlg]')
    filt.append(f'[{n}]volume={ME_UNDER}dB[me]')
    filt.append(f'[dlg][me]amix=inputs=2:normalize=0:duration=shortest,atrim=0:{total},'
                f'afade=t=out:st={total - 1.0}:d=1.0,alimiter=limit=0.89:level=disabled[o]')
    ff(*inputs, '-i', me, '-filter_complex', ';'.join(filt), '-map', '[o]', '-b:a', '192k', out)
    return lines


if __name__ == '__main__':
    mixes = os.path.join(HERE, 'mixes')
    os.makedirs(mixes, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        me = build_me(tmp)
        ff('-i', me, '-af', f'atrim=0:{TOTAL},afade=t=out:st={TOTAL - 1.0}:d=1.0', '-b:a', '192k', os.path.join(mixes, 'me.mp3'))
        timings = {t: build_track(t, me, os.path.join(mixes, f'{t}.mp3')) for t in TRACKS}
    with open(os.path.join(mixes, 'timings.json'), 'w') as f:
        json.dump(timings, f, indent=1)
    for t in TRACKS:
        print(t)
        for d in timings[t]:
            print(f"  L{d['line']}  {d['length_vs_english']:.2f}x English   late {d['late']:.2f}s   over {d['over']:.2f}s")
