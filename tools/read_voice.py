#!/usr/bin/env python3
"""เสียง AI อ่านเนื้อหาตามต้นฉบับ (บทความ / ธรรมะ FAQ) → mp3 + srt สำหรับขั้น `audio` ของ samathi-class/1
ใช้:  python3 tools/read_voice.py <read.json> <ไฟล์ออก .mp3> [--dry]
      ได้ <ไฟล์ออก>.mp3 และ <ไฟล์ออก>.srt (คำบรรยายบนจอ = ข้อความต้นฉบับ ตัดเป็นท่อน)
read.json:
  {"segments": [{"voice": "salee", "label": "นักศึกษา", "text": "…"}, …]}
  - หนึ่ง segment = หนึ่งย่อหน้าหรือหนึ่งคำพูด เว้นจังหวะ 0.7 วินาทีระหว่าง segment
  - label (ไม่บังคับ) ขึ้นหน้าคำบรรยายทุกท่อน เช่น "หลวงพ่อ (เสียงอ่านแทน)"
กติกา (ผู้ประสานงานตัดสิน 18 ธ.ค. 2569): อ่านตามต้นฉบับเท่านั้น ไม่สรุป ไม่เรียบเรียง ไม่เติมคำ
- ข้อความบนจอไม่เปลี่ยน ส่วนที่ส่งไปอ่านแปลงคำย่อและตัวเลขเป็นคำอ่าน (ตาราง SAY)
- ไม่โคลนเสียงหลวงพ่อ: คำตอบของหลวงพ่อใช้เสียงทีมที่ยินยอม และบนจอต้องบอกว่าเป็นเสียงอ่านแทน
ทำเสียงทีละท่อน (ส่ง previous_text / next_text ให้น้ำเสียงต่อเนื่อง) เวลาของคำบรรยายจึงตรงกับเสียงทุกท่อน
อ่าน ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID (มณฑป), ELEVENLABS_VOICE_ID_FEMALE (สาลี) จาก .env (ห้ามพิมพ์ค่า) ต้องมี ffmpeg
"""
import argparse, json, os, re, subprocess, sys, tempfile, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VOICES = {"monthop": "ELEVENLABS_VOICE_ID", "salee": "ELEVENLABS_VOICE_ID_FEMALE"}
MODEL, SPEED, STABILITY = "eleven_v4", 0.95, 0.6
CUE_MAX = 110          # อักษรต่อท่อนคำบรรยายโดยประมาณ (ตัดที่ช่องว่าง)
GAP_CUE, GAP_SEG = 0.15, 0.7

WORD = ["ศูนย์", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"]
PLACE = ["", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน", "ล้าน"]
TH_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def num_words(n):
    if n == 0:
        return WORD[0]
    s, out = str(n), []
    for i, ch in enumerate(s):
        d, p = int(ch), len(s) - i - 1
        if d == 0:
            continue
        if p == 1 and d == 1:
            out.append("สิบ")
        elif p == 1 and d == 2:
            out.append("ยี่สิบ")
        elif p == 0 and d == 1 and len(s) > 1:
            out.append("เอ็ด")
        else:
            out.append(WORD[d] + PLACE[p])
    return "".join(out)


# คำอ่าน (เฉพาะเสียง) เรียงตามลำดับที่ใช้
SAY = [
    (r"ด\.ญ\.\s*", "เด็กหญิง"), (r"ด\.ช\.\s*", "เด็กชาย"), (r"น\.ส\.\s*", "นางสาว"),
    (r"ส\.ณ\.\s*", "สามเณร"), (r"พ\.ศ\.\s*", "พุทธศักราช "),
    (r"(?<![ก-๙])อ\.\s*", "อำเภอ"), (r"(?<![ก-๙])จ\.\s*", "จังหวัด"),
    (r"^\d+\.\s+", ""),                      # เลขข้อของรายการ "1. " ไม่อ่าน
    (r"\d+", lambda m: num_words(int(m[0]))),
    (r"[“”\"]", ""), (r"ฯ", ""),
]


def spoken(text):
    text = text.translate(TH_DIGITS)
    for pat, rep in SAY:
        text = re.sub(pat, rep, text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


def cues_of(text):
    """ตัดย่อหน้าเป็นท่อนไม่เกินราว CUE_MAX อักษรที่ช่องว่าง (ภาษาไทยเว้นวรรคระหว่างวลี)"""
    words, out, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > CUE_MAX:
            out.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        out.append(cur)
    return out


def load_env():
    env = {}
    f = os.path.join(ROOT, ".env")
    if os.path.exists(f):
        for line in open(f, encoding="utf8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    env.update({k: v for k, v in os.environ.items() if k.startswith("ELEVENLABS_")})
    return env


def tts(text, voice_id, key, prev, nxt):
    body = {"text": text, "model_id": MODEL, "language_code": "th",
            "voice_settings": {"stability": STABILITY, "similarity_boost": 0.8, "speed": SPEED}}
    if prev:
        body["previous_text"] = prev
    if nxt:
        body["next_text"] = nxt
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128",
        data=json.dumps(body).encode(), method="POST",
        headers={"xi-api-key": key, "Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=180).read()
    except urllib.error.HTTPError as err:
        sys.exit(f"ElevenLabs ตอบ {err.code}: {err.read()[:300].decode('utf8', 'replace')}")


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def ts(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("read_json")
    ap.add_argument("out_mp3")
    ap.add_argument("--dry", action="store_true", help="แสดงท่อนและคำอ่าน ไม่เรียก API")
    a = ap.parse_args()
    segs = json.load(open(a.read_json, encoding="utf-8"))["segments"]
    plan = []   # (voice, label, display, spoken, gap_after)
    for si, sg in enumerate(segs):
        cs = cues_of(sg["text"])
        for ci, c in enumerate(cs):
            last = ci == len(cs) - 1
            plan.append((sg["voice"], sg.get("label"), c, spoken(c), GAP_SEG if last else GAP_CUE))
    if a.dry:
        for v, lab, d, s, _ in plan:
            print(f"[{v}] {('(' + lab + ') ') if lab else ''}{s}")
        print(len(plan), "ท่อน", sum(len(p[3]) for p in plan), "อักษรที่ส่งอ่าน")
        return
    env = load_env()
    for v in {p[0] for p in plan}:
        if not env.get(VOICES[v]) or not env.get("ELEVENLABS_API_KEY"):
            sys.exit(f"ไม่มีคีย์หรือ voice id ของ {v} ใน .env")
    key = env["ELEVENLABS_API_KEY"]
    tmp = tempfile.mkdtemp(prefix="read_voice_", dir=os.path.join(ROOT, ".work") if os.path.isdir(os.path.join(ROOT, ".work")) else None)
    parts, srt, t = [], [], 0.0
    for i, (v, lab, disp, say, gap) in enumerate(plan):
        prev = plan[i - 1][3] if i and plan[i - 1][0] == v else None
        nxt = plan[i + 1][3] if i + 1 < len(plan) and plan[i + 1][0] == v else None
        raw = os.path.join(tmp, f"{i:03d}.mp3")
        open(raw, "wb").write(tts(say, env[VOICES[v]], key, prev, nxt))
        wav = os.path.join(tmp, f"{i:03d}.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", f"apad=pad_dur={gap}", "-ar", "44100", "-ac", "1", wav], check=True)
        d = duration(wav)
        srt.append(f"{len(srt) + 1}\n{ts(t)} --> {ts(t + d - gap)}\n{(lab + ': ') if lab else ''}{disp}\n")
        parts.append(wav)
        t += d
        print(f"{i + 1}/{len(plan)} {d:.1f}s", flush=True)
    lst = os.path.join(tmp, "list.txt")
    open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100", "-c:a", "libmp3lame", "-b:a", "96k", a.out_mp3], check=True)
    open(re.sub(r"\.mp3$", ".srt", a.out_mp3), "w", encoding="utf-8").write("\n".join(srt))
    print("ok", a.out_mp3, f"{t / 60:.1f} นาที", len(srt), "ท่อน")


if __name__ == "__main__":
    main()
