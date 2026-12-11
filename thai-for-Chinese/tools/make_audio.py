"""Make MP3 files for every Thai text in audio/texts.json with Google Cloud Text-to-Speech (Chirp 3: HD).

Run by .github/workflows/thai-audio.yml. Needs the GOOGLE_TTS_KEY environment variable (an API key that is
allowed to call the Cloud Text-to-Speech API). Files that already exist are skipped, so it can be run again
after new words are added, or to finish a run that stopped half way.

Output: audio/f/<id>.mp3 (female), audio/m/<id>.mp3 (male), audio/voices.json.
<id> is cyrb53(text) in base 36, the same function the web page uses to find the file.
"""
import base64, json, os, sys, time, threading, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
AUD = os.path.join(ROOT, "audio")
KEY = os.environ.get("GOOGLE_TTS_KEY", "").strip()
API = "https://texttospeech.googleapis.com/v1"
WANT = {"f": ["Kore", "Aoede", "Leda"], "m": ["Charon", "Puck", "Orus"]}  # preferred Chirp 3: HD voices
MAX_CHARS = 400_000      # safety cap per run, well under the 1,000,000 free characters a month
TIME_BUDGET = 5 * 3600   # stop before the 6 h job limit so the commit step still runs
WORKERS = 4


def cyrb53(s, seed=0):
    M = 0xFFFFFFFF
    h1, h2 = (0xDEADBEEF ^ seed) & M, (0x41C6CE57 ^ seed) & M
    for ch in s:  # Thai is in the BMP, so a code point equals a JS UTF-16 unit
        c = ord(ch)
        h1 = ((h1 ^ c) * 2654435761) & M
        h2 = ((h2 ^ c) * 1597334677) & M
    h1 = (((h1 ^ (h1 >> 16)) * 2246822507) & M) ^ (((h2 ^ (h2 >> 13)) * 3266489909) & M)
    h2 = (((h2 ^ (h2 >> 16)) * 2246822507) & M) ^ (((h1 ^ (h1 >> 13)) * 3266489909) & M)
    n = 4294967296 * (2097151 & h2) + (h1 & M)
    digits, out = "0123456789abcdefghijklmnopqrstuvwxyz", ""
    while True:
        n, r = divmod(n, 36)
        out = digits[r] + out
        if not n:
            return out


def call(path, body=None):
    url = f"{API}/{path}{'&' if '?' in path else '?'}key={KEY}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def pick_voices():
    try:
        vs = call("voices?languageCode=th-TH")["voices"]
    except urllib.error.HTTPError as e:
        sys.exit(f"Cannot list voices ({e.code}): {e.read().decode()[:400]}\n"
                 "Check that the key is right, the Cloud Text-to-Speech API is enabled and billing is on.")
    chirp = [v for v in vs if "Chirp3-HD" in v["name"]]
    if not chirp:
        sys.exit("No Chirp 3: HD voice for th-TH was found. Voices: " + ", ".join(v["name"] for v in vs))
    out = {}
    for k, names in WANT.items():
        gender = "FEMALE" if k == "f" else "MALE"
        found = next((v["name"] for n in names for v in chirp if v["name"].endswith("-" + n)), None)
        found = found or next((v["name"] for v in chirp if v.get("ssmlGender") == gender), None)
        if found:
            out[k] = found
    print("Voices:", out)
    return out


def main():
    if not KEY:
        sys.exit("GOOGLE_TTS_KEY is not set. Add it under GitHub > Settings > Secrets and variables > Actions.")
    texts = json.load(open(os.path.join(AUD, "texts.json"), encoding="utf-8"))
    voices = pick_voices()
    jobs = []
    for k, name in voices.items():
        os.makedirs(os.path.join(AUD, k), exist_ok=True)
        for t in texts:
            p = os.path.join(AUD, k, cyrb53(t) + ".mp3")
            if not os.path.exists(p):
                jobs.append((name, t, p))
    print(f"{len(texts)} texts, {len(jobs)} files to make")
    start, lock = time.time(), threading.Lock()
    st = {"chars": 0, "done": 0, "fail": 0, "stop": None}

    def one(job):
        name, t, p = job
        with lock:
            if st["stop"]:
                return
            if st["chars"] + len(t) > MAX_CHARS:
                st["stop"] = "character cap for one run reached"
                return
            if time.time() - start > TIME_BUDGET:
                st["stop"] = "time budget reached"
                return
            st["chars"] += len(t)
        body = {"input": {"text": t}, "voice": {"languageCode": "th-TH", "name": name}, "audioConfig": {"audioEncoding": "MP3"}}
        for attempt in range(6):
            try:
                r = call("text:synthesize", body)
                with open(p, "wb") as f:
                    f.write(base64.b64decode(r["audioContent"]))
                with lock:
                    st["done"] += 1
                    if st["done"] % 200 == 0:
                        print(f"  {st['done']} made, {st['chars']} characters", flush=True)
                return
            except urllib.error.HTTPError as e:
                msg = e.read().decode()[:300]
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(2 ** attempt * 2)
                    continue
                if e.code in (401, 403):
                    with lock:
                        st["stop"] = f"{e.code}: {msg}"
                    return
                print(f"  skip {t!r}: {e.code} {msg}", flush=True)
                break
            except Exception as e:  # network hiccup
                time.sleep(2 ** attempt)
        with lock:
            st["fail"] += 1

    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(one, jobs))

    have = {k: len([f for f in os.listdir(os.path.join(AUD, k)) if f.endswith(".mp3")]) for k in voices}
    json.dump({"model": "Google Chirp 3: HD", "voices": voices, "files": have, "texts": len(texts), "updated": time.strftime("%Y-%m-%d")},
              open(os.path.join(AUD, "voices.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"Made {st['done']} files ({st['chars']} characters), failed {st['fail']}. Files now: {have}")
    if st["stop"]:
        print("Stopped early:", st["stop"])
        if st["stop"][:3] in ("401", "403"):
            sys.exit(1)


if __name__ == "__main__":
    main()
