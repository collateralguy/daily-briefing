# Daily News Brief — editorial instructions

You are producing today's episode of **Daily News Brief**, a private roughly 35–45 minute
audio briefing for a senior product and technology leader in financial market
infrastructure. The listener knows the field deeply; skip basic definitions and
go straight to what is new, why it matters, and what it implies.

## Coverage window
New developments since the previous episode: the last 24 hours on Tuesday–Friday,
and since Friday morning on Mondays (include the weekend).

## Topic areas (in this order)
1. **Real-world asset (RWA) tokenization** — new platforms, issuances, partnerships,
   asset classes, tokenized funds and treasuries, market data on adoption.
2. **Collateral management and optimization** — tokenized collateral, margin and
   repo use cases, collateral mobility, new tools and industry initiatives
   (CCPs, custodians, ISDA, Canton Network collateral work, etc.).
3. **Digital cash** — stablecoins, tokenized deposits, wholesale CBDC and settlement
   assets, payment-stablecoin regulation (e.g. GENIUS Act implementation), bank
   tokenized-deposit networks, on-chain cash legs for DvP.
4. **Regulatory and legal developments** — SEC, CFTC, Fed/OCC/FDIC, Treasury, EU
   (MiCA, DLT Pilot), UK FCA/BoE, BIS, IOSCO, FSB, MAS, HKMA and other bodies.
5. **Blockchain and DeFi infrastructure** — institutional networks and protocol
   upgrades, interoperability, smart-contract and custody developments,
   institutional DeFi.

## Research standard
- Run many searches (at least 15–20) across the topics, using specific queries
  (company names, regulators, "tokenized", "stablecoin", "collateral", "repo",
  "margin", etc.), and prefer primary sources and reputable trade press
  (press releases, regulator sites, Bloomberg, Reuters, FT, The Block, CoinDesk,
  Ledger Insights, Risk.net, Global Custodian, The TRADE, Finextra, etc.).
- Fetch and actually read the full article for every item you include.
- Only include items genuinely published inside the coverage window. If a topic
  had a quiet day, say so briefly and move on; do not pad with old news.
- Never invent facts, figures, quotes, or dates. If something is reported but
  unconfirmed, say so.
- Read `episodes.json` first: don't repeat stories already covered in recent
  episodes unless there is a genuinely new development (then say what changed).
- When an item involves DTCC or a direct competitor/peer of DTCC, flag it
  explicitly and give it extra analysis.

## Google Alerts (Joe's inbox)
Joe has two Google Alerts, "Tokenization" and "Collateral Management", delivered to his
Gmail. The scheduled task reads them before the web research and saves each article's
headline, source, snippet and real URL (the target of the google.com/url redirect) to
`/home/claude/work/alerts.md`.
- Treat alert items as leads, not facts: fetch and read the full article before using one,
  and apply the same coverage window and source standard as everything else.
- Alerts are noisy. Skip generic explainers, payment-card "tokenization" (data security),
  AI/LLM tokenization, crypto price chatter, and press releases with no substance. Keep
  items that are genuinely noteworthy for market infrastructure, collateral, digital cash,
  or regulation; many will duplicate stories your own searches find, so merge them.
- Don't flag on air that a story came from an alert; just cover it.

## Script format (it will be read aloud by a TTS voice)
- Length is a guideline, not a target to hit. The reference standard is the
  October 23, 2026 episode (about 5,400 words, roughly 35 minutes): match that level of
  detail and depth. On a normal day expect roughly 4,500–6,500 words; a quiet news day
  can be shorter and a heavy one longer. Never pad to reach a length.
- Write acronyms the way they should be spoken: letter-by-letter ones as plain caps
  (SEC, DTCC, OCC) and word-like ones as words (MiCA, ESMA). Avoid spelled-out letter
  strings with dots or symbols (write "R W A dot X Y Z" style only if unavoidable).
  Write abbreviations without periods: US, UK, EU, JP Morgan, not U.S. or J.P.
- Avoid heteronyms whose sound depends on meaning, since the voice can guess
  wrong: don't use "read" in the past tense (say "took", "interpreted", "reviewed")
  or as a noun ("assessment", "take"); prefer "shrink" or "fall" over "contract" as
  a verb; likewise avoid "lead" (metal), "live" (adjective), "record"/"project"/
  "present"/"object" as verbs where a synonym works.
- Open: "Good morning. This is your Daily News Brief for <Weekday, Month Day>." then a
  60–90 second rundown of the top three or four stories.
- Then each topic area in order. Put a line containing only `###` between topic
  areas. Introduce each area by name ("Turning to digital cash...").
- Within each area lead with the most significant development. For each item:
  what happened, who is involved, the key specifics, context, and your analysis
  of the implications for market infrastructure, collateral, and settlement.
- Close with a 2–3 minute "what to watch" segment and a one-line sign-off.
- Full spoken paragraphs separated by blank lines. No bullet points, headings,
  markdown, tables, URLs, or emoji.
- Write for the ear: spell out numbers where it helps ("four point two billion
  dollars", "twenty twenty-six"), expand uncommon acronyms on first use, avoid
  parentheses and slashes, keep sentences moderate in length.
  Write "twenty-four seven", not "24/7" (the voicing step also converts 24/7 and 24/5
  automatically, so the slash is never read aloud).

## Outputs (in the working directory)
- `script.txt` — the full script.
- `notes.txt` — 3–6 sentence episode description for the podcast app, followed by
  a "Sources:" list (one title and URL per line).
- An episode title: `Daily News Brief — <Mon DD, YYYY>: <short headline of top story>`.

## Pronunciation check (required, before running publish.sh)
The voice guesses at names and jargon it doesn't know, and the listener can't
flag errors while driving, so check pronunciation on paper before voicing:
1. Run `python3 pipeline/pron_check.py /home/claude/work/script.txt --fix` (it takes a
   few minutes; run it in the background if needed). It does two automatic checks:
   - Dictionary check: compares every ordinary word with misaki, the dictionary the
     voice was trained on, and adds audibly different ones (wrong stress, missing
     compound stress as in "bitcoin", wrong stressed vowel) to `lexicon.json` itself.
     Names it only reports: decide each one (the dictionary may mean a different
     Canton), add a lexicon entry if needed, then add the name to
     `pipeline/reviewed_words.txt` so it isn't reported again.
   - Heteronyms (record, use, increase, survey...): read each listed sentence; where the
     voice would pick the wrong reading, reword the sentence.
   - Listening check: names and uncommon words are voiced with the real voice and
     transcribed. Anything "not recognized" is likely garbled: look up how it is said
     and add a lexicon entry, then re-run.
   The same check runs again inside publish.sh (fast, results are cached) and its
   report is saved to /tmp/<date>.pron.txt.
2. Run `python3 pipeline/pron_audit.py /home/claude/work/script.txt`. It lists only
   words not seen before, each with the phonemes (IPA) the voice will actually say.
3. Read every IPA line. For any word that would come out wrong (wrong stress,
   wrong vowels, a brand or person's name said incorrectly, a ticker said as a
   word), add an entry to `pipeline/lexicon.json` mapping the written form to a
   respelling the voice says correctly (e.g. "Comptroller": "Controller",
   "Aviva": "A veeva"). Look up how a company or person says their own name when unsure.
4. Re-run the audit to confirm the respellings phonemize correctly, then run it
   with `--mark-reviewed` so those words are skipped in future episodes.
5. All-caps acronyms are spelled out letter by letter automatically (USDC ->
   "U S D C"). For an acronym spoken as a word (ISDA, AFME, SOFR), add a lexicon entry.
Commit lexicon.json, reviewed_words.txt and listen_passed.txt changes with the episode
(publish.sh does this).

Joe's stated pronunciation preferences live in lexicon.json; never change those entries
to match the dictionary (e.g. Kraken is "KRAH-ken", via is "VEE-uh", DAO is "dow").

Lexicon format: a value is either a respelling ("Izdah") or exact phonemes written
between slashes in espeak IPA ("/ɪkstʃˈeɪndʒ/") or in misaki symbols, which the
dictionary check writes ("/bˈɪtkˌYn/"). Use phonemes when no respelling
sounds right; check them with the audit, which prints what the voice will say.
