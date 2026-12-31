<div align="center">

<a href="https://pullthethread.vercel.app">
  <img src="media/banner.gif" alt="The home page of RE:VEAL. A red thread leads through one paper hole after another, past the detective, an officer, witnesses, a camera and a crow with a magnifier." width="100%">
</a>

<br>

<a href="https://pullthethread.vercel.app"><img alt="Open the website" src="https://img.shields.io/badge/open-pullthethread.vercel.app-ffcb05?style=for-the-badge&labelColor=000000"></a>
<img alt="Main test: 9 of 9 runs passed" src="https://img.shields.io/badge/main_test-9_of_9_passed-ffcb05?style=for-the-badge&labelColor=000000">
<img alt="Made for hackmas" src="https://img.shields.io/badge/made_for-hackmas-ffcb05?style=for-the-badge&labelColor=000000">

<p>
  <a href="#the-problem"><b>The problem</b></a> ·
  <a href="#inside-the-case-room"><b>Inside the case room</b></a> ·
  <a href="#how-it-works"><b>How it works</b></a> ·
  <a href="#how-it-was-tested"><b>Tests</b></a> ·
  <a href="#run-it"><b>Run it</b></a>
</p>

</div>

**Every case has a loose thread. Pull it.** RE:VEAL is an AI investigation workspace that has to prove every finding, tries to disprove itself, and shows what is still missing. It never names a suspect. An officer decides.

Built by team Rookiez: Sanchari Mouri, Saptak Saha and Gargee Ghosh.

## The problem

In 2013 somebody stole a mailbox. A week later a man was in handcuffs. The story had holes: a phone call that never happened, and a technician whose bank records put them at a bank when they claimed to be at the house. It took six years for a court to say so.

Case files are full of statements that don't fit together, and nobody has time to check each one against all the others. RE:VEAL does that, and shows the exact words behind everything it says.

<a href="https://pullthethread.vercel.app"><img src="media/film.jpg" alt="6-year case solved in 80 seconds. A carved mailbox in black and yellow." width="100%"></a>

<sub>The 80 seconds is one recorded run of this case, which took 76. We knew how the case ended, so treat it as a demonstration.</sub>

## Inside the case room

<table>
  <tr>
    <td width="50%"><img src="media/evidence.jpg" alt="The evidence box with the documents of the case" width="100%"></td>
    <td width="50%"><img src="media/case-board.jpg" alt="The case board with statements marked supported, contradicted or disputed" width="100%"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Put the evidence in.</b> Every file gets a fingerprint and can't be edited.</sub></td>
    <td align="center"><sub><b>Doubt everything.</b> Every statement is a claim, even the police report.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="media/reasoning.jpg" alt="A finding with its quotes, the Skeptic's attack and the accept and reject buttons" width="100%"></td>
    <td width="50%"><img src="media/evidence-map.jpg" alt="The evidence map, linking documents to findings" width="100%"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Read the reasoning.</b> One AI finds, another attacks, you decide.</sub></td>
    <td align="center"><sub><b>Pull a document out.</b> See which findings fall with it.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="media/what-next.jpg" alt="Missing evidence, what if and next steps" width="100%"></td>
    <td width="50%"><img src="media/on-record.jpg" alt="The log and the report" width="100%"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Know what to look for.</b> Missing evidence, what if, next steps.</sub></td>
    <td align="center"><sub><b>Keep a record.</b> A log that shows tampering, and a report.</sub></td>
  </tr>
</table>

## Try it

Open [pullthethread.vercel.app](https://pullthethread.vercel.app), go to **the case room** and submit the evidence of a saved case. Known cases show their saved run at once. No account or key is needed.

- **The stolen mailbox** is a real case from 2013, rebuilt from public reports and court records with the names removed.
- **The mobile shop theft** is invented, with a CCTV recording, a phone call, and an anonymous letter that tries to trick the AI.

## How it works

1. **Locks the evidence.** Every file gets a fingerprint, and originals can't be edited.
2. **Doubts everything.** Every statement is a claim, even the police report. Each one is supported, contradicted, disputed, or has no evidence.
3. **Proves every finding.** Plain code checks that each quote is really in the file. If it isn't, the finding is blocked.
4. **Attacks itself.** A second AI from a different maker, the Skeptic, tries to break every finding. It can lower a label but never raise one.
5. **Watches recordings and listens to calls.** The AI writes a draft, and a named person corrects and signs it.
6. **Ignores orders hidden in documents.** Text that tries to instruct the AI is held back and shown to the officer.
7. **Evidence map.** See what each finding rests on, how the case built up, and what falls if you doubt a document.
8. **Missing evidence.** What to look for, why, and what each result would mean.
9. **What if.** Test another version of events against the file. It describes the access and tools needed, never a person.
10. **Next steps for the crime and the district** (Delhi and Malda). These can never change a finding.
11. **Keeps a log that shows tampering,** and writes a report that says how AI was used.

## How it was tested

| Check | Result |
|---|---|
| Our main test: both cases, with and without the trick letter | 9 of 9 runs passed, after earlier runs failed and we fixed the engine |
| Quotes that are not in the evidence | None can pass: code refuses them |
| The Skeptic, over the 78 findings of an earlier set of 9 passing runs | Lowered 9. Reading them, 4 were clearly right, 2 arguable, 3 too cautious |
| The same AI with one plain question, no RE:VEAL | 2 of 9 passed, 3 of 9 with longer thinking |
| The main test with one open model we ran ourselves (Qwen3.8-27B), no AI company involved | 9 of 9 passed, on a slightly older version. It wrongly doubted two true statements, though never as Confirmed, and took 17 to 47 minutes a run |
| Facts seen in a real, blurry robbery recording | 4 of 6. It misses the person on the floor |

**Read these with care.** We improved RE:VEAL on these two cases, and the plain question had no such practice, so part of that gap is ours by design. Plain AI did not invent quotes. It mostly said too much: it treated an unchecked camera clock as a fact, and called a statement false when nothing in the file showed it.

## Run it

With Docker:

    docker build -t reveal .
    docker run -p 8000:8000 reveal

Then open http://localhost:8000. The saved runs work without any keys. For live runs, copy `.env.example` to `.env`, fill it in, and add `--env-file .env`.

Without Docker you need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), Node 24 and ffmpeg:

    cd frontend && npm ci && npm run build && cd ..
    uv run uvicorn backend.api:app

Tests: `uv run pytest`

## How it is built

Python and FastAPI, React, and files on disk instead of a database. GLM-5.2 investigates and DeepSeek V4.1 Flash is the Skeptic and watches recordings, both on Google Cloud Vertex AI. Whisper turns speech into text. The labels are set by code, not by the AI.

## Limits

- A prototype tested on two cases. No police force has used it.
- We knew how the mailbox case ended before we tested it, and some records in it were found by investigators years later. Treat it as a demonstration, not a blind test.
- It sends documents to hosted AI services, so real case files must not be uploaded.
- It can be wrong, and sometimes misses things. It supports an investigator and does not replace one.

## Credits

RE:VEAL builds on open-source work by others. Licence texts are in [licenses/](licenses/).

| Project | What we use | Licence |
|---|---|---|
| [Protocol SIFT++](https://github.com/tupils1/protocol-siftpp), by the Protocol SIFT++ contributors | Investigator and Skeptic loop, tamper-evident log | MIT |
| [TRUDI](https://github.com/nebulae/trudi), by Trinity Harrison | Check on times, amounts and other details, fact-check prompts | MIT |
| [CasePulse](https://github.com/hackthelaw-cambridge/2026-Hacking-Ambiguity), by Stanislaw Wasilewski and team | Claim-checking prompts, parts of the interface | MIT |
| [Mulder](https://github.com/calebevans/mulder), by Caleb Evans | Approach to treating evidence as data | Apache-2.0 |
| [lodge-verbatim](https://github.com/lodge-data/lodge-verbatim), by Lodge | Exact quote matching | Apache-2.0 |
| [ACH Workbench](https://github.com/danielneustadter/ach-workbench), by Daniel Neustadter | Ranking explanations by the evidence against them | MIT |
| [Witness](https://github.com/faytonn/witness), by Fatima Valiyeva | Listing and testing the assumptions behind a contradiction | Apache-2.0 |
| [AlibiTrace](https://github.com/Anvar9698/AlibiTrace-AgentStack48), by Anvar Sayfullaev | Check for one person in two places at once | MIT |
| [Document injection benchmark](https://github.com/ErnisBadmae/document-injection-bench), by ErnisBadmae | Poisoned-document test patterns | MIT |

**Ideas that inspired us, no code used:** Allegator, Consistency Check, MahaCrimeOS, NARIT AI, Longeye, CaseDiary.AI, Saboot and BNS Legal RAG.

**Fonts:** Anek Latin, Besley, League Gothic and Tiro Devanagari Hindi, all under the SIL Open Font License.

**Pictures, voice and music** on the home page and in the film were made with AI tools and then cut, inked and arranged by our own code.
