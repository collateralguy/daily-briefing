#!/usr/bin/env python3
"""Turn a plain-text briefing script into a podcast MP3 with Kokoro TTS,
checking every chunk with Whisper speech recognition so garbled audio is
caught and re-generated instead of published.

Usage: make_audio.py SCRIPT.txt OUT.mp3 [--voice am_michael] [--models DIR]

Blank lines separate paragraphs; a line that is exactly '###' is a section break.
Writes a QA report next to the MP3 (OUT.qa.txt).
"""
import argparse, difflib, json, os, re, subprocess, sys

import numpy as np
from kokoro_onnx import Kokoro

HERE = os.path.dirname(os.path.abspath(__file__))
SR_OUT = 24000
PARA_PAUSE, SECTION_PAUSE, CHUNK_PAUSE = 0.55, 1.4, 0.18
MAX_CHARS = 280          # chunk size: 1–3 sentences
PASS = 0.72              # min word-match ratio vs. the script text


IPA_TOKEN = re.compile(r"⟦([^|⟧]+)\|([^⟧]+)⟧")

# Kokoro was trained on misaki-style phonemes; espeak writes some sounds differently.
# Without this, "ch"/"j" are fed as two symbols (t+ʃ, d+ʒ) and diphthongs as pairs.
ESPEAK_TO_MISAKI = [("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"),   # "er" vowel: espeak leaves the r implied
                    ("tʃ", "ʧ"), ("dʒ", "ʤ"), ("eɪ", "A"), ("aɪ", "I"), ("aʊ", "W"),
                    ("oʊ", "O"), ("ɔɪ", "Y"), ("ɚɹ", "əɹ"), ("ɚ", "əɹ"), ("ɐ", "ə"), ("ʔ", "t"),
                    ("ɾ", "T"), ("ː", "")]


def to_misaki(ph):
    for a, b in ESPEAK_TO_MISAKI:
        ph = ph.replace(a, b)
    return ph


PLACEHOLDER = "zebra"
PLACEHOLDER_PH = re.compile(r"z[ˈˌ]?iːbɹə")


def _token_ipa(text, mm):
    ipa, end = mm.group(2), mm.end()
    if text[end:end + 2] == "'s":                 # possessive: exchange's -> ...z, US's -> ...ɪz
        ipa = ipa + ("ᵻz" if re.search(r"(s|z|ʃ|ʒ|tʃ|dʒ)$", ipa) else "z")
        end += 2
    return ipa, end


def phonemes_for(tokenizer, text):
    """Phonemize text, splicing in exact phonemes for ⟦word|ipa⟧ tokens.

    The whole chunk is phonemized at once with a placeholder word where each
    token goes, so the words around a fixed word keep their normal sentence
    stress; the placeholder's phonemes are then replaced by the token's.
    Falls back to phonemizing the pieces between tokens separately."""
    toks = list(IPA_TOKEN.finditer(text))
    if not toks:
        return to_misaki(tokenizer.phonemize(text, "en-us"))
    if not re.search(rf"(?i)\b{PLACEHOLDER}", text):
        parts, ipas, pos = [], [], 0
        for mm in toks:
            ipa, end = _token_ipa(text, mm)
            parts.append(text[pos:mm.start()] + PLACEHOLDER)
            ipas.append(ipa)
            pos = end
        parts.append(text[pos:])
        ph = tokenizer.phonemize("".join(parts), "en-us")
        pieces = PLACEHOLDER_PH.split(ph)
        if len(pieces) == len(ipas) + 1:
            out = pieces[0]
            for ipa, rest in zip(ipas, pieces[1:]):
                out += ipa + rest
            return to_misaki(out)
    out, pos = [], 0
    for mm in toks:
        before = text[pos:mm.start()]
        if before.strip():
            ph = tokenizer.phonemize(before, "en-us")
            # a segment ending in the article "a" is phonemized as the letter name
            # ("on a" -> "on EIGH"); before a spliced word it is always the article
            if re.search(r"(?i)(?:^|\s)a\s*$", before):
                ph = re.sub(r"[ˈˌ]?eɪ\s*$", "ɐ", ph.rstrip())
            out.append(ph)
        ipa, pos = _token_ipa(text, mm)
        out.append(ipa)
    rest = text[pos:]
    if rest.strip():
        out.append(tokenizer.phonemize(rest, "en-us"))
    joined = ""
    for o in (o.strip() for o in out):
        if o:
            joined += (o if not joined or o[0] in ".,;:!?" else " " + o)
    return to_misaki(joined)


def display(text):
    """Text as heard (for the speech check and audits): ⟦word|ipa⟧ -> word."""
    return IPA_TOKEN.sub(lambda m_: m_.group(1), text)


def load_lexicon():
    p = os.path.join(HERE, "lexicon.json")
    return json.load(open(p)) if os.path.exists(p) else {}


# All-caps words the voice should say as a word, not letter by letter.
# Anything else in caps (USDC, RLUSD, ICBA, IPO...) is spelled out automatically,
# because the voice otherwise guesses a word ("USDC" came out as "usdk").
SAY_AS_WORD = {"NAV", "NASDAQ", "FINRA", "SWIFT", "NATO", "OPEC", "FOREX", "ASEAN", "ISO"}


# A lone capital "A" is read as the article "uh"; "Eigh" is read as the letter name.
LETTER = {"A": "Eigh"}


def spell(letters):
    return " ".join(LETTER.get(c, c) for c in letters)


def context_rules(text):
    """Words whose pronunciation depends on how they are used."""
    # "contract" as a verb (balances contract, could contract): stress the second syllable.
    # "contractt" is a respelling the phonemizer reads as kən-TRACT.
    modal = r"(?:to|will|would|could|can|may|might|should|must|could|began to|continue to|likely to)"
    noun_s = r"(?!(?:futures|options|swaps|derivatives|its|his|this|these|those)\b)[a-z]+s"
    text = re.sub(rf"(?i)\b({modal}\s+)contract\b(?!\s+(?:with|for|to|that|is|was|on)\b)", r"\1contractt", text)
    text = re.sub(rf"\b({noun_s}\s+)contract(?=\s*(?:[.,;:]|$|\s+(?:sharply|further|again|by|as|when|while|if|and|rather)\b))", r"\1contractt", text)
    # past-tense "read" after an auxiliary is "red"
    text = re.sub(r"(?i)\b((?:has|have|had|was|were|been|being|is|are|be|already|widely|I've|we've|they've)\s+)read\b", r"\1red", text)
    # "lives" as a verb (where the token lives) -> livz; noun only after possessives etc.
    text = re.sub(r"(?<!\w)lives(?!\w)(?!\s+of\b)",
                  lambda m_: m_.group(0) if re.search(r"(?i)\b(their|our|his|her|my|your|its|many|save|saves|saved|saving|lose|lost|losing|people's|human|whose|\d+|of)\s+$", text[max(0, m_.start()-20):m_.start()]) else "⟦lives|lˈɪvz⟧", text)
    # "attribute(s)" as a verb (attributes the decline to...): stress the second syllable.
    # Noun after a determiner/adjective ("an attribute", "key attributes") or when no "to" follows.
    def _attr(m_):
        before = text[max(0, m_.start()-25):m_.start()]
        after = text[m_.end():m_.end()+80]
        noun_before = re.search(r"(?i)\b(a|an|the|this|that|these|those|its|their|his|her|our|your|key|one|each|every|other|same|common|protected|important|unique|defining|core|new|asset|data|risk)\s+$", before)
        to_after = re.match(r"^(?:\s+\S+){0,10}?\s+to\b", after.split(".")[0] + " ")
        if noun_before or not to_after:
            return m_.group(0)
        return "⟦" + m_.group(0) + "|ɐtɹˈɪbjuːt" + ("s" if m_.group(1) else "") + "⟧"
    text = re.sub(r"(?<![\w⟦|])[Aa]ttribute(s)?(?![\w|⟧])", _attr, text)
    # "close": the verb (markets close, close out, close positions) and the noun
    # (the close of trading) are klOz; only the adjective (close to, close ties,
    # stay close) is klOs. espeak guesses klOs after a plain subject, so mark
    # every "close" as klOz unless an adjective cue is present.
    adj_after = (r"to|ties|tie|relationship|relationships|watch|attention|cooperation|coordination|"
                 r"eye|call|second|race|look|contact|links|partner|partners|ally|allies|friend|friends|"
                 r"scrutiny|range|proximity|collaboration|alignment|monitoring|oversight|competition|"
                 r"competitor|competitors|match|vote|behind|enough|together|by|quarters|cousin|associate|associates|"
                 r"parallel|parallels|analogue|substitute|substitutes|correlation|second-place")
    adj_before = (r"very|so|too|as|how|more|most|fairly|quite|pretty|relatively|uncomfortably|"
                  r"stay|stays|stayed|staying|remain|remains|remained|keep|keeps|kept|keeping|"
                  r"come|comes|came|coming|get|gets|got|getting|draw|draws|drew|drawing|"
                  r"stick|sticks|stuck|hold|holds|held|is|are|was|were|be|been|being|seems|seemed|"
                  r"a|an|its|their|his|her|our")
    modal_to = r"(?:to|will|would|could|can|may|might|should|must|shall|did|does|do|didn't|won't)"
    def _close(m_):
        before = text[max(0, m_.start()-30):m_.start()]
        after = text[m_.end():m_.end()+30]
        if re.search(rf"(?i)\b{modal_to}\s+$", before):
            return "⟦" + m_.group(0) + "|klˈoʊz⟧"
        if re.match(rf"(?i)^\s+(?:{adj_after})\b", after) or re.search(rf"(?i)\b(?:{adj_before})\s+$", before):
            return m_.group(0)
        return "⟦" + m_.group(0) + "|klˈoʊz⟧"
    text = re.sub(r"(?<![\w⟦|])[Cc]lose(?![\w|⟧'])", _close, text)
    # rehypothecate / -ated / -ating / -ation
    text = re.sub(r"(?i)\bre-?hypothec(ate|ated|ating|ation|ations)\b",
                  lambda m: "ree hy pothik" + m.group(1), text)
    return text


def spell_acronyms(text):
    def rep(m):
        core, tail = m.group(1), m.group(2) or ""
        if core in SAY_AS_WORD:
            return m.group(0)
        if tail.lower() == "s" and core[-1] != "S":   # plural: ETFs -> E T F's
            return spell(core[:-1]) + (" " if len(core) > 1 else "") + spell(core[-1]) + "'s"
        return spell(core) + tail
    # 2–7 capitals, optional plural "s" or possessive "'s"; skips mixed case like DeFi, IonQ
    return re.sub(r"(?<![\w'⟦|])([A-Z]{2,7})('s|s)?(?![\w'|⟧])", rep, text)


STARTERS = "(?:" + "|".join("The This That These Those It Its In On At For But And Also So Yet A An We They He She I Meanwhile Separately Next Turning Finally Still However Elsewhere Overall".split()) + ")"


def undot(text):
    """Remove periods inside abbreviations so the voice doesn't pause after each
    letter and the chunker doesn't treat them as sentence ends:
    "U.S." -> "US" (then spelled "U S"), "J.P. Morgan" -> "JP Morgan", "a.m." -> "AM".
    A period is kept only where the abbreviation ends the paragraph."""
    text = re.sub(r"(?<!\w)e\.g\.,?", "for example,", text)
    text = re.sub(r"(?<!\w)i\.e\.,?", "that is,", text)
    text = re.sub(r"(?<!\w)vs\.", "versus", text)
    for k, v in {"Mr.": "Mister", "Mrs.": "Missus", "Ms.": "Miz", "Dr.": "Doctor"}.items():
        text = re.sub(rf"(?<!\w){re.escape(k)}(?=\s)", v, text)

    def rep(m):
        letters = m.group(1).replace(".", "").upper()
        return letters + ("." if m.group(2) is not None else "")
    # two or more single letters each followed by a period, e.g. U.S., U.K., J.P., a.m.
    # Keep a sentence-ending period at the end of the paragraph or before a word
    # that usually starts a sentence ("...in the U.S. The bill...").
    return re.sub(r"(?<![\w.])((?:[A-Za-z]\.){2,})(\s*$|(?=\s+" + STARTERS + r"\b))?", rep, text)


def clean(text, lex):
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_#`>]+", "", text)
    # "24/7", "24/5", "24x7" -> "twenty-four seven" (never read the slash aloud)
    text = re.sub(r"(?<![\w/])24\s*[/x]\s*([57])(?![\w/])",
                  lambda m: "twenty-four " + ("seven" if m.group(1) == "7" else "five"), text)
    text = text.replace("&", " and ").replace("—", ", ").replace("–", ", ")
    text = re.sub(r"[()]", ", ", text)
    text = undot(text)
    for k in sorted(lex, key=len, reverse=True):
        v = lex[k]
        if len(v) > 2 and v.startswith("/") and v.endswith("/"):
            v = "⟦" + k + "|" + v[1:-1] + "⟧"      # exact phonemes, see synth()
        text = re.sub(rf"(?<![\w⟦|]){re.escape(k)}(?![\w|⟧])", lambda _m, v=v: v, text)
    text = context_rules(text)
    text = spell_acronyms(text)
    text = re.sub(r"\s+,", ",", text)
    return re.sub(r"\s+", " ", text).strip()


def chunks_of(par):
    sents = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", par)
    out, cur = [], ""
    for s in sents:
        if cur and len(cur) + len(s) + 1 > MAX_CHARS:
            out.append(cur); cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


_W = None
def words(s):
    s = s.lower().replace("-", " ")
    return re.findall(r"[a-z]+|\d+", s)


def num_norm(ws):
    try:
        from num2words import num2words
    except ImportError:
        return ws
    out = []
    for w in ws:
        out += words(num2words(int(w))) if w.isdigit() and len(w) < 10 else [w]
    return out


def score(asr, audio, text):
    a16 = np.interp(np.arange(0, len(audio), SR_OUT / 16000), np.arange(len(audio)), audio).astype(np.float32)
    heard = " ".join(s.text for s in asr.transcribe(a16, beam_size=1, language="en")[0])
    # compare letters only (no spaces), so "R C H K D" == "RCHKD" and "stablecoin" == "stable coin"
    a_s = "".join(num_norm(words(display(text)))); b_s = "".join(num_norm(words(heard)))
    r = difflib.SequenceMatcher(None, a_s, b_s, autojunk=False).ratio()
    return r, heard


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script"); ap.add_argument("out")
    ap.add_argument("--voice", default="am_michael")
    ap.add_argument("--models", default=os.path.join(HERE, "..", ".voices"))
    ap.add_argument("--speed", type=float, default=1.0)
    a = ap.parse_args()

    from faster_whisper import WhisperModel
    asr = WhisperModel("base.en", device="cpu", compute_type="int8")
    tts = Kokoro(os.path.join(a.models, "kokoro-v1.0.onnx"), os.path.join(a.models, "voices-v1.0.bin"))
    lex = load_lexicon()

    plan = []
    for block in re.split(r"\n\s*\n", open(a.script, encoding="utf-8").read()):
        block = block.strip()
        if not block:
            continue
        if block == "###":
            plan.append(("pause", SECTION_PAUSE)); continue
        cs = chunks_of(clean(block, lex))
        for i, c in enumerate(cs):
            plan.append(("text", c))
            plan.append(("pause", CHUNK_PAUSE if i < len(cs) - 1 else PARA_PAUSE))

    def synth(t, speed):
        audio, sr = tts.create(phonemes_for(tts.tokenizer, t), voice=a.voice, speed=speed, is_phonemes=True)
        assert sr == SR_OUT
        return audio.astype(np.float32)

    pieces, qa, fixed, flagged = [], [], 0, 0
    n_text = sum(1 for k, _ in plan if k == "text")
    done = 0
    for kind, val in plan:
        if kind == "pause":
            pieces.append(np.zeros(int(SR_OUT * val), np.float32)); continue
        done += 1
        best = None
        # attempt 1: chunk as written; 2: slightly slower; 3: sentence by sentence
        for attempt in range(3):
            if attempt < 2:
                audio = synth(val, a.speed * (1.0 if attempt == 0 else 0.92))
            else:
                parts = re.split(r"(?<=[.!?,;])\s+", val)
                audio = np.concatenate([np.concatenate([synth(p, a.speed), np.zeros(int(SR_OUT * 0.12), np.float32)]) for p in parts if p.strip()])
            r, heard = score(asr, audio, val)
            if best is None or r > best[0]:
                best = (r, audio, heard, attempt)
            if r >= PASS:
                break
        r, audio, heard, attempt = best
        if attempt > 0 and r >= PASS:
            fixed += 1
        if r < PASS:
            flagged += 1
            qa.append(f"FLAGGED ratio={r:.2f}\n  SCRIPT: {val}\n  HEARD:  {heard.strip()}")
        pieces.append(audio)
        if done % 25 == 0:
            print(f"  {done}/{n_text} chunks", flush=True)

    full = np.concatenate(pieces)
    pcm = (np.clip(full, -1, 1) * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(SR_OUT), "-ac", "1", "-i", "-",
                    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "44100", "-ac", "1", "-b:a", "96k", a.out],
                   input=pcm, check=True)
    report = f"chunks={n_text} regenerated_ok={fixed} flagged={flagged}\n" + "\n".join(qa)
    open(os.path.splitext(a.out)[0] + ".qa.txt", "w").write(report + "\n")
    print(f"wrote {a.out}  duration={len(full)/SR_OUT/60:.1f} min  size={os.path.getsize(a.out)/1e6:.1f} MB")
    print(report.splitlines()[0])
    if flagged:
        print("WARNING: some chunks failed the speech check; see the .qa.txt report", file=sys.stderr)


if __name__ == "__main__":
    main()
