"""Make short listening samples from the open-source Thai voices in PyThaiTTS, so they can be compared
before choosing one for the whole site. Run by .github/workflows/thai-tts-samples.yml.

Output: audio-samples/<voice-id>/<n>.mp3 and audio-samples/samples.json (which voices worked, and errors).
"""
import json, os, subprocess, sys, tempfile, time, traceback

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "audio-samples")

TEXTS = [
    "ก็",
    "ยักษ์",
    "จั๊กจั่น",
    "ธรรมชาติ",
    "กา ข่า ข้า ค้า ขา",          # the five tones
    "ไม่ ไม้ ใหม่ ไหม",            # tone pairs learners mix up
    "ใกล้ ไกล ไข้",
    "เจ็ด เจ็บ จัด จิต",
    "แดง แดด ดัง ดอง",
    "เริ่มต้น",
    "แต่",
    "กอ, ไก่",                     # consonant name
    "สวัสดีครับ",
    "ผมเป็นนักเรียน",
    "วันนี้อากาศดีมาก เราไปเที่ยวทะเลกันไหม",
]

# (id, pretrained model, speaker or None, label)
VOICES = [
    ("vachana-f1", "vachana", "th_f_1", "VachanaTTS · หญิง 1"),
    ("vachana-f2", "vachana", "th_f_2", "VachanaTTS · หญิง 2"),
    ("vachana-m1", "vachana", "th_m_1", "VachanaTTS · ชาย 1"),
    ("vachana-m2", "vachana", "th_m_2", "VachanaTTS · ชาย 2"),
    ("makham-f", "makham", "newvoice_female", "MakHam (Kokoro) · หญิง"),
    ("makham-m", "makham", "newvoice_male", "MakHam (Kokoro) · ชาย"),
    ("paradee", "makham_paradee", None, "MakHam Paradee · หญิง"),
    ("fastthaig2p", "fastthaig2p", "thai_som", "FastThaiG2P · thai_som"),
    ("lunarlist", "lunarlist_onnx", None, "Lunarlist"),
    ("khanomtan-f", "khanomtan", "Linda", "KhanomTan · Linda"),
    ("khanomtan-m", "khanomtan", "Bernard", "KhanomTan · Bernard"),
]


def to_mp3(wav, mp3):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-ac", "1", "-b:a", "64k", mp3], check=True)


def main():
    from pythaitts import TTS
    os.makedirs(OUT, exist_ok=True)
    report = {"texts": TEXTS, "voices": [], "errors": {}, "made": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
    models = {}
    for vid, model, speaker, label in VOICES:
        print(f"== {vid}", flush=True)
        try:
            if model not in models:
                models[model] = TTS(pretrained=model)
            tts = models[model]
            folder = os.path.join(OUT, vid)
            os.makedirs(folder, exist_ok=True)
            start = time.time()
            for i, text in enumerate(TEXTS):
                with tempfile.TemporaryDirectory() as tmp:
                    wav = os.path.join(tmp, "o.wav")
                    kw = {"filename": wav}
                    if speaker:
                        kw["speaker_idx"] = speaker
                    try:
                        tts.tts(text, **kw)
                    except KeyError:  # some models have no symbol for punctuation such as ","
                        tts.tts(text.replace(",", " ").replace("  ", " "), **kw)
                    to_mp3(wav, os.path.join(folder, f"{i}.mp3"))
            report["voices"].append({"id": vid, "label": label, "model": model, "speaker": speaker,
                                     "seconds": round(time.time() - start, 1)})
            print(f"   ok in {time.time() - start:.1f}s", flush=True)
        except Exception as e:  # keep going: one model failing must not stop the others
            report["errors"][vid] = f"{type(e).__name__}: {e}"[:400]
            traceback.print_exc()
    json.dump(report, open(os.path.join(OUT, "samples.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"ok": [v["id"] for v in report["voices"]], "errors": report["errors"]}, ensure_ascii=False, indent=1))
    if not report["voices"]:
        sys.exit("No voice worked")


if __name__ == "__main__":
    main()
