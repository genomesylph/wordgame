"""Rebuild audio/texts.json: every Thai string the site can speak.
Sources: words.json, ex.json (example sentences), phrases.json, grammar.json (examples and quiz sentences
without a blank) and tools/extra_texts.json (lesson examples, consonant names and other fixed strings)."""
import json, os
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
L = lambda f: json.load(open(os.path.join(D, f), encoding="utf-8"))
t = set(x[0] for x in L("words.json"))
t |= set(s[0] for v in L("ex.json").values() for s in v)
t |= set(x[0] for c in L("phrases.json") for x in c["i"])
G = L("grammar.json")
t |= set(e[0] for x in G for e in x["e"]) | set(q[0] for x in G for q in x["q"] if "＿" not in q[0])
t |= set(L("tools/extra_texts.json"))
t = sorted(s.strip() for s in t if s and s.strip())
json.dump(t, open(os.path.join(D, "audio", "texts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
print(len(t), "texts,", sum(map(len, t)), "characters")
