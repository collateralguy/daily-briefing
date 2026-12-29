#!/usr/bin/env python3
"""Automatic pronunciation check: run BEFORE voicing (publish.sh runs it).

Two checks, so mispronunciations are caught without anyone pointing them out:

1. Dictionary check. Every ordinary word in the script is compared with misaki,
   the pronunciation dictionary the Kokoro voice was trained on. A word is
   flagged when espeak (our phonemizer) would say it audibly differently:
   stress on a different syllable, a missing secondary stress in a compound
   (bitcoin, blockchain), or a different stressed vowel. Unstressed vowel
   reduction differences are ignored (they are inaudible in practice).
   --fix adds each flagged ordinary (lowercase) word to lexicon.json with
   misaki's pronunciation, never overriding an entry that is already there.
   Capitalized names are only reported (the dictionary may mean a different
   Canton or Paxos), and skipped once listed in reviewed_words.txt.
   Heteronyms (close, read, record, lead...) are listed with their sentences
   unless a context rule in make_audio.py already decides them.

2. Listening check. Each word the dictionary doesn't know (names, brands,
   jargon) and each lexicon word used in the script is voiced in a neutral
   carrier phrase ("Next word, ...") with the episode voice and
   transcribed with Whisper, with no meaningful sentence to guess from. Words
   Whisper can't recognize are flagged. This catches badly garbled words only:
   recognition can't tell right from wrong stress or vowels, which is what the
   dictionary check is for. Words that
   passed before with the same phonemes are cached in listen_passed.txt.

Usage: python3 pipeline/pron_check.py SCRIPT.txt [--fix] [--no-listen] [--report FILE]
Exit code is 0 even when words are flagged; the report says what to review.
"""
import json, os, re, sys, difflib, glob, subprocess
from wordfreq import zipf_frequency
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from make_audio import clean, load_lexicon, display, to_misaki, phonemes_for, IPA_TOKEN, words as norm_words, num_norm

DICT_DIR = os.path.join(ROOT, ".voices", "misaki")
LISTEN_CACHE = os.path.join(HERE, "listen_passed.txt")   # word<TAB>phonemes that passed the listening check
VOWELS = set("AIOWYaeiouæɑɔəɛɜɪʊʌᵊᵻɐ")
REDUCED = set("əᵊᵻɪɐ")
# Words make_audio.context_rules already resolves by context.
CONTEXT_HANDLED = {"close", "read", "lives", "contract", "attribute", "attributes"}
# Heteronym pairs where the difference is not worth flagging (dictionary noise).
HETERONYM_IGNORE = {"a", "the", "us", "an", "to", "for", "of", "or", "and", "that", "as", "at", "in",
                    "on", "by", "with", "from", "but", "not", "can", "will", "was", "were", "are", "is",
                    "has", "have", "had", "do", "does", "be", "been", "it", "its", "this", "these", "those",
                    "than", "then", "there", "their", "them", "they", "he", "his", "her", "him", "we",
                    "our", "you", "your", "i", "my", "me", "so", "up", "out", "off", "over", "into", "some",
                    "all", "any", "one", "no", "just", "more", "most", "also", "only", "very", "even",
                    "would", "could", "should", "must", "might", "may", "shall", "what", "which", "who",
                    "when", "where", "how", "why", "if", "about", "after", "before", "under", "through"}


def ensure_dict():
    if not glob.glob(os.path.join(DICT_DIR, "us_gold.json")):
        os.makedirs(DICT_DIR, exist_ok=True)
        tmp = os.path.join(DICT_DIR, "_dl")
        subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "misaki==0.7.4", "-d", tmp], check=True)
        import zipfile
        whl = glob.glob(os.path.join(tmp, "misaki-*.whl"))[0]
        with zipfile.ZipFile(whl) as z:
            for n in ("us_gold.json", "us_silver.json"):
                open(os.path.join(DICT_DIR, n), "wb").write(z.read("misaki/data/" + n))
    gold = json.load(open(os.path.join(DICT_DIR, "us_gold.json")))
    silver = json.load(open(os.path.join(DICT_DIR, "us_silver.json")))
    return gold, silver


def norm(p):
    return p.replace("ɾ", "T").replace("ː", "")


def syllables(p):
    """[(stress, vowel)] per vowel nucleus; stress is 2 primary, 1 secondary, 0 none."""
    out, pending = [], 0
    i = 0
    while i < len(p):
        c = p[i]
        if c == "ˈ":
            pending = 2
        elif c == "ˌ":
            pending = max(pending, 1)
        elif c in VOWELS:
            out.append((pending, c))
            pending = 0
            while i + 1 < len(p) and p[i + 1] in VOWELS:   # vowel sequence = one nucleus
                i += 1
        i += 1
    return out


def audible_difference(ours, ref):
    a, b = syllables(norm(ours)), syllables(norm(ref))
    if not a or not b:
        return None
    pa = [i for i, (s, _) in enumerate(a) if s == 2]
    pb = [i for i, (s, _) in enumerate(b) if s == 2]
    if len(a) == len(b):
        if pa and pb and pa[0] != pb[0]:
            return "stress on a different syllable"
        for (sa, va), (sb, vb) in zip(a, b):
            if sb >= 1 and sa == 0 and va not in REDUCED:
                return "missing secondary stress"
            if sb == 2 and sa == 2 and va != vb and {va, vb} != {"ɑ", "ɔ"}:
                return "different stressed vowel"
        return None
    # different syllable counts: compare stress counted from the end of the word
    if pa and pb and (len(a) - pa[0]) != (len(b) - pb[0]):
        return "stress on a different syllable"
    return None


def ref_for(word, gold, silver):
    for d in (gold, silver):
        for k in (word, word.lower(), word.capitalize()):
            if k in d:
                return d[k]
    return None


def sentence_of(raw, word):
    for s in re.split(r"(?<=[.!?])\s+", raw):
        if re.search(rf"(?<![\w']){re.escape(word)}(?![\w'])", s):
            return s.strip()[:160]
    return ""


def main():
    args = sys.argv[1:]
    path = args[0]
    fix, listen = "--fix" in args, "--no-listen" not in args
    report = args[args.index("--report") + 1] if "--report" in args else None
    from kokoro_onnx.tokenizer import Tokenizer
    tok = Tokenizer()
    gold, silver = ensure_dict()
    lex = load_lexicon()
    rp = os.path.join(HERE, "reviewed_words.txt")
    reviewed = set(open(rp).read().split()) if os.path.exists(rp) else set()
    raw = open(path, encoding="utf-8").read().replace("###", "")
    lines = []

    # words the voice will receive as text (lexicon-forced phonemes are excluded)
    spoken = clean(raw, lex)
    lexicon_words = sorted({m.group(1) for m in IPA_TOKEN.finditer(spoken)})
    plain = IPA_TOKEN.sub(" ", spoken)
    words = sorted(set(re.findall(r"[A-Za-z][A-Za-z']*[A-Za-z]", plain)))
    raw_words = set(re.findall(r"[A-Za-z][A-Za-z']*[A-Za-z]", raw))
    # words a lexicon respelling produced (e.g. "Next Trade") are not checked separately
    respelled = {w for w in words if w not in raw_words}

    flagged, hetero, unknown = [], [], []
    for w in words:
        if w in respelled or len(w) < 2 or w.isupper():
            continue
        base = re.sub(r"'s$", "", w)
        ref = ref_for(base, gold, silver)
        if ref is None:
            unknown.append(base)
            continue
        if isinstance(ref, dict):
            vals = {v for v in ref.values() if v}
            if len(vals) > 1:
                if base.lower() not in CONTEXT_HANDLED and base.lower() not in HETERONYM_IGNORE:
                    hetero.append((base, ref))
                continue
            ref = vals.pop() if vals else None
            if not ref:
                continue
        ours = to_misaki(tok.phonemize(base, "en-us")).strip()
        why = audible_difference(ours, ref)
        if why:
            # an ordinary word: lowercase in the script, or capitalized only at a sentence start
            # (capitalized everyday words like Friday or Network count; known names in
            # reviewed_words.txt, like Canton, do not)
            common = base.islower() or (base not in reviewed and (
                base.lower() in gold or base.lower() in silver or zipf_frequency(base.lower(), "en") >= 4.0))
            if not common and base in reviewed:
                continue
            flagged.append((base, ours, ref, why, common))

    lines.append(f"DICTIONARY CHECK: {len(words)} words, {len(flagged)} would sound different from the voice's own dictionary")
    added = []
    for w, ours, ref, why, common in flagged:
        act = "  -> already in lexicon" if (w in lex or w.lower() in lex) else \
            ("" if common else "  -> name: not changed automatically; check how it is said")
        if fix and common and w not in lex and w.lower() not in lex:
            for form in {w, w.lower(), w.capitalize()}:
                lex[form] = "/" + ref + "/"
            added.append(w)
            act = "  -> fixed in lexicon"
        lines.append(f"  {w:22s} ours {ours:22s} dictionary {ref:22s} ({why}){act}")
    if added:
        p = os.path.join(HERE, "lexicon.json")
        json.dump(lex, open(p, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    if hetero:
        lines.append(f"HETERONYMS to check in context ({len(hetero)}): reword or add a context rule if the sentence needs the other reading")
        for w, ref in hetero:
            lines.append(f"  {w:22s} {json.dumps(ref, ensure_ascii=False)}")
            lines.append(f"      \"{sentence_of(raw, w)}\"")

    if listen:
        from kokoro_onnx import Kokoro
        from faster_whisper import WhisperModel
        import numpy as np
        models = os.path.join(ROOT, ".voices")
        tts = Kokoro(os.path.join(models, "kokoro-v1.0.onnx"), os.path.join(models, "voices-v1.0.bin"))
        asr = WhisperModel("small.en", device="cpu", compute_type="int8")
        vp = os.path.join(HERE, "voice.txt")
        voice = open(vp).read().strip() if os.path.exists(vp) else "am_michael"
        carrier = to_misaki(tts.tokenizer.phonemize("Next word,", "en-us")).strip()
        targets = sorted(set(unknown) | set(lexicon_words) | {f[0] for f in flagged})
        passed = {}
        if os.path.exists(LISTEN_CACHE):
            for ln in open(LISTEN_CACHE, encoding="utf-8"):
                if "\t" in ln:
                    k, v = ln.rstrip("\n").split("\t", 1)
                    passed[k] = v
        newly = []
        bad = []
        todo = []
        for w in targets:
            item = clean(w + ".", lex)
            ph = phonemes_for(tts.tokenizer, item)
            if passed.get(w) != ph:
                todo.append((w, item, ph))

        def transcribe(ph):
            audio, sr = tts.create(ph, voice=voice, speed=1.0, is_phonemes=True)
            a16 = np.interp(np.arange(0, len(audio), sr / 16000), np.arange(len(audio)), audio).astype(np.float32)
            return " ".join(s.text for s in asr.transcribe(a16, beam_size=1, language="en", condition_on_previous_text=False)[0]).strip()

        def judge(w, item, ph, heard):
            a = "".join(num_norm(norm_words(display(item))))
            b = "".join(num_norm(norm_words(heard)))
            r = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
            if r < 0.6:
                bad.append((w, heard, r))
            else:
                newly.append(f"{w}\t{ph}")

        # a neutral carrier phrase gives Whisper enough audio without hinting at the word;
        # words are voiced 15 to a recording and split apart again on the carrier
        split = re.compile(r"(?i)\bnext\s+word\b[\W]*")
        for i in range(0, len(todo), 15):
            batch = todo[i:i + 15]
            heard = transcribe(" ".join(carrier + " " + ph for _, _, ph in batch))
            parts = [x.strip(" .,") for x in split.split(heard)][1:]
            print(f"  listening check {min(i + 15, len(todo))}/{len(todo)}", file=sys.stderr, flush=True)
            if len(parts) == len(batch):
                for (w, item, ph), h in zip(batch, parts):
                    judge(w, item, ph, h)
            else:                                   # couldn't split cleanly: one at a time
                for w, item, ph in batch:
                    judge(w, item, ph, split.sub("", transcribe(carrier + " " + ph)).strip(" .,"))
        if newly:
            with open(LISTEN_CACHE, "a", encoding="utf-8") as f:
                f.write("\n".join(newly) + "\n")
        lines.append(f"LISTENING CHECK: {len(targets)} names and uncommon words, {len(newly) + len(bad)} voiced (the rest passed before), {len(bad)} not recognized")
        for w, heard, r in bad:
            lines.append(f"  {w:22s} heard as \"{heard}\" ({r:.2f}) -> check how it is said; add a lexicon entry")

    text = "\n".join(lines)
    print(text)
    if report:
        open(report, "w", encoding="utf-8").write(text + "\n")


if __name__ == "__main__":
    main()
