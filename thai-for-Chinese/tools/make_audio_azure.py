"""Make MP3 files for every Thai text in audio/texts.json with Microsoft Azure neural voices
(female th-TH-PremwadeeNeural, male th-TH-NiwatNeural). Works on the free F0 tier.

Needs AZURE_TTS_KEY and AZURE_TTS_REGION (for example southeastasia). Run by .github/workflows/thai-audio.yml.
The free tier allows about 20 requests a minute, so texts are sent in groups of up to 20 with a 2-second pause
between them and the returned audio is cut at those pauses. If a group cannot be cut cleanly, its texts are sent
one by one instead. Files that already exist are skipped, so the script can be run again to continue.

Output: audio/f/<id>.mp3, audio/m/<id>.mp3, audio/voices.json (same layout as make_audio.py).
"""
import io, json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error, wave
from array import array
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_audio import cyrb53  # the web page uses the same file names

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
AUD = os.path.join(ROOT, "audio")
KEY = os.environ.get("AZURE_TTS_KEY", "").strip()
REGION = os.environ.get("AZURE_TTS_REGION", "").strip().lower().replace(" ", "")
VOICES = {"f": "th-TH-PremwadeeNeural", "m": "th-TH-NiwatNeural"}
GROUP = 20               # texts per request
GAP_MS = 2000            # pause put between texts, used to cut the audio
MIN_GAP_S = 1.2          # a silence at least this long is a cut point
PACE_S = 3.2             # at most ~19 requests a minute on the free tier
MAX_CHARS = 400_000      # safety cap per run; the free tier gives 500,000 a month
TIME_BUDGET = 5 * 3600
RATE = 24000

last_call = 0.0


def synth(texts, voice):
    """One request; returns 16-bit mono PCM samples at 24 kHz."""
    global last_call
    body = "".join(escape(t) + (f'<break time="{GAP_MS}ms"/>' if i < len(texts) - 1 else "") for i, t in enumerate(texts))
    ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="th-TH">'
            f'<voice name="{voice}">{body}</voice></speak>').encode("utf-8")
    url = f"https://{REGION}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {"Ocp-Apim-Subscription-Key": KEY, "Content-Type": "application/ssml+xml",
               "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm", "User-Agent": "thai-for-chinese-audio"}
    for attempt in range(7):
        wait = last_call + PACE_S - time.time()
        if wait > 0:
            time.sleep(wait)
        last_call = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=ssml, headers=headers), timeout=120) as r:
                with wave.open(io.BytesIO(r.read())) as w:
                    pcm = array("h")
                    pcm.frombytes(w.readframes(w.getnframes()))
                    return pcm
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                sys.exit(f"Azure refused the key ({e.code}). Check AZURE_TTS_KEY and AZURE_TTS_REGION ({REGION}).")
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(60, 5 * 2 ** attempt))
                continue
            raise
        except urllib.error.URLError as e:
            if attempt == 0 and "Name or service not known" in str(e):
                sys.exit(f"Unknown region '{REGION}'. Use the Location/Region shown on the Azure Speech resource, e.g. southeastasia.")
            time.sleep(5 * 2 ** attempt)
    raise RuntimeError("Azure did not answer after several tries")


def split(pcm, n):
    """Cut at silences >= MIN_GAP_S. Returns n segments or None."""
    fr = RATE // 100  # 10 ms frames
    loud = []
    for i in range(0, len(pcm), fr):
        seg = pcm[i:i + fr]
        loud.append(max(abs(min(seg)), abs(max(seg))) > 300 if len(seg) else False)
    runs, i = [], 0  # spans of speech, in frames
    while i < len(loud):
        if loud[i]:
            j = i
            while j < len(loud) and loud[j]:
                j += 1
            runs.append([i, j])
            i = j
        else:
            i += 1
    if not runs:
        return None
    parts, cur = [], runs[0][:]
    for a, b in runs[1:]:
        if (a - cur[1]) * 0.01 >= MIN_GAP_S:
            parts.append(cur)
            cur = [a, b]
        else:
            cur[1] = b
    parts.append(cur)
    if len(parts) != n:
        return None
    pad = 8  # 80 ms
    return [pcm[max(0, a - pad) * fr:min(len(loud), b + pad) * fr] for a, b in parts]


def save_mp3(pcm, path):
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        tmp = f.name
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", tmp, "-ac", "1", "-b:a", "48k", path], check=True)
    os.unlink(tmp)


def main():
    if not KEY or not REGION:
        sys.exit("Set AZURE_TTS_KEY and AZURE_TTS_REGION under GitHub > Settings > Secrets and variables > Actions.")
    texts = json.load(open(os.path.join(AUD, "texts.json"), encoding="utf-8"))
    start, chars, made, single = time.time(), 0, 0, 0
    stop = None
    for k, voice in VOICES.items():
        os.makedirs(os.path.join(AUD, k), exist_ok=True)
        todo = [t for t in texts if not os.path.exists(os.path.join(AUD, k, cyrb53(t) + ".mp3"))]
        print(f"{voice}: {len(todo)} files to make", flush=True)
        for g in range(0, len(todo), GROUP):
            grp = todo[g:g + GROUP]
            if time.time() - start > TIME_BUDGET:
                stop = "time budget reached"; break
            if chars + sum(map(len, grp)) > MAX_CHARS:
                stop = "character cap for one run reached"; break
            chars += sum(map(len, grp))
            segs = split(synth(grp, voice), len(grp)) if len(grp) > 1 else None
            if segs is None:  # could not cut cleanly: one request per text
                segs = []
                for t in grp:
                    chars += len(t) if len(grp) > 1 else 0
                    segs.append(synth([t], voice))
                single += len(grp) if len(grp) > 1 else 0
            for t, s in zip(grp, segs):
                save_mp3(s, os.path.join(AUD, k, cyrb53(t) + ".mp3"))
                made += 1
            if (g // GROUP) % 10 == 0:
                print(f"  {made} made, {chars} characters", flush=True)
        if stop:
            break
    have = {k: len([f for f in os.listdir(os.path.join(AUD, k)) if f.endswith(".mp3")]) for k in VOICES if os.path.isdir(os.path.join(AUD, k))}
    json.dump({"model": "Microsoft Azure neural", "voices": VOICES, "files": have, "texts": len(texts), "updated": time.strftime("%Y-%m-%d")},
              open(os.path.join(AUD, "voices.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Made {made} files ({chars} characters; {single} sent one by one). Files now: {have}")
    if stop:
        print("Stopped early:", stop, "- run the workflow again to continue.")


if __name__ == "__main__":
    main()
