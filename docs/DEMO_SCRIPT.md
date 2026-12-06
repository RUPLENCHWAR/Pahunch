# Pahunch – Final demo script (Build with Gemini)

**Team BUG BUSTERS** · about 4 minutes · live URL `https://pahunch-htbsymumdq-uc.a.run.app`

## Before you start (2 minutes)
1. Laptop: open `/dispatcher/` (Overview) and keep it visible on screen. Also open `/docs` in a background tab.
2. In `/docs` run `POST /api/v1/demo/reset` with `scenario = final_demo`. Gupta Stores is now closed and **Sharma Traders is the active order**; the dashboard shows 1 delivery, ₹10,000 cash.
3. Phone: open `/app/` (driver app; "Add to Home screen" makes it look like an app) and `/voice-lab` (live Gemini voice) in a second tab. Allow the microphone when asked.
4. Quiet room, phone volume up. Use mobile data rather than venue Wi-Fi if the Wi-Fi is weak.
5. Keep `/demo-audio/` open in a laptop tab, in case you need the backup (see below).

## The sequence (what to do, what to say, what the audience sees)

| # | Do / say | What appears |
|---|---|---|
| 1 | Open the driver app on the phone. | Ravi Kumar, Tata Ace MP 09 GH 4521, cash in hand ₹10,000 |
| 2 | Point at the active card. | **Sharma Traders · ORD-1042 · 40 cartons · Collect ₹20,000** |
| 3 | Switch to the Voice Lab tab, tap the mic and speak in Hinglish: *"Sharma Traders ka order deliver ho gaya, chaalis carton… nahi nahi, adtees, do damage the. Baarah hazaar cash liya, paanch hazaar UPI pe bhejo, baaki do hazaar kal denge."* | Live transcript; the agent answers in Hinglish within about 1–2 s |
| 4 | – | The draft says **38**, never 40 (the correction is applied) |
| 5 | – | **2 damaged**, not billed: bill = 38 × ₹500 = ₹19,000 |
| 6 | – | Cash ₹12,000 |
| 7 | – | **UPI link ₹5,000** (a sandbox payment request, not a payment) |
| 8 | – | Damage claim ₹1,000 (filed when the closure is saved) |
| 9 | Listen to the six-fact read-back, then say *"Haan, sahi hai."* | Agent: approval needed for the **₹2,000 short payment**. On the laptop the approval card appears live with the full context |
| 10 | On the laptop click **Approve**. | Card shows "approved by Meera Joshi" |
| 11 | – | The agent continues by itself; the driver does **not** repeat anything. The delivery is saved once |
| 12 | – | The agent says the final summary: saved, UPI link sent (payment pending), claim filed, ₹2,000 on credit |
| 13 | Show the **Undo** countdown (60 s). Optionally say *"Arre ruko, galti ho gayi, undo karo."* | Undo: cash, UPI link and claim reversed with compensating entries. Originals kept; the order is open again |
| 14 | Laptop: open **Live operations**. | Timeline: session started → intent understood → order retrieved → record created → approval requested → approval granted → cash logged → UPI link → claim → confirmed → undo requested/completed, with timings |

**Closing line:** "One sentence in Hinglish, and about 20 seconds later the delivery is closed, reconciled and audited. The dispatcher is involved only for the one decision that needs a human."

## Backup if something fails
- **Microphone or room noise:** open `/demo-audio/` on the laptop and play `driver_1_hero_hinglish.wav` near the phone running the Voice Lab. Then play `driver_2_haan.wav`, and `driver_3_undo.wav` for the undo. These are the same lines, as clean recorded audio.
- **Network or Gemini down:** play `backup_full_conversation.wav`. It is a real recorded run of this exact sequence against the live system (driver voice = Text-to-Speech, agent voice = Gemini Live). Then walk through the dispatcher timeline from that run.
- **Voice not possible at all:** the driver app (`/app/` → Open delivery → the scripted voice button) runs the same sequence with scripted speech against the real backend. Approval, ledger, undo and timeline are all real. A banner says the voice is simulated.
- If a run goes wrong halfway, reset with `scenario = final_demo` and start again (about 10 seconds).

## Honest notes to say if asked
- UPI and the order system are sandboxes. No real money moves.
- There is no login in this prototype (demo identities).
- The time to the first agent reply is about 1.3 s (median), not under 0.8 s.
