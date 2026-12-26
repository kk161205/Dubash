# Dubash

**You say it once. Dubash makes the call.**

Dubash is a multilingual AI assistant that talks to other people for you. You give it a task in your language. It reads your file, speaks to several suppliers at once in their languages, bargains within your limit, and reports back in your language. It agrees to nothing until you say yes.

The name comes from *do bhasha*: two languages.

> **Status: working prototype.** The whole path from request to approved deal runs with Sarvam in text: four practice suppliers, real offers used against each other, a report, and your approval. Live voice conversations run through Sarvam Voice Agents with AI suppliers, over simulated phone sound. In the latest talks Dubash brought ₹720 down to ₹680 while the supplier changed from Hindi to English and back. Nobody is really phoned yet.

Built for the Sarvam Year-End Hackathon (25 to 30 December 2026), Stop Procrastinating track.

## What the first version does

- Does two chores: buying something, and getting something repaired, with a visit booked.
- Takes a spoken or typed task, such as "Use the supplier Excel and get me 50 chairs by Friday, at most ₹700 each."
- Reads suppliers from an Excel or CSV file.
- Lets you ask and read the report in 11 languages: Hindi, English, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil and Telugu. Suppliers are spoken to in Hindi or English.
- Reads a photo or PDF of an old bill or a quote, and looks for the same thing for less. The paper is not kept.
- Lets you be the shopkeeper: Dubash calls you, and you bargain against it by typing.
- Holds conversations with up to four **dummy suppliers**. Each is a second AI with its own voice, mood and hidden lowest price.
- Follows the other person from Hindi to English and back.
- Stops when interrupted, stays kind, and records every conversation.
- Uses a real offer from one supplier to bargain with another.
- Shows the best offer with proof, and confirms only after your approval.

## Built with Sarvam

| Product | Its job |
| --- | --- |
| Voice Agents | Dubash's side of each live conversation |
| Sarvam 105B | Plans the task, thinks for the dummy suppliers, and plays Dubash in text tests |
| Document AI | Reading the photo or PDF of a bill or quote |
| Sarvam Translate | The report in nine more languages. Code refuses a translation that changes a number |
| Bulbul | The suppliers' voices and the spoken report |
| Saaras | Turning the user's spoken task into text |

Real phone calls are a possible later step. The first version does not dial anyone.

## How it works

1. You approve a plan before Dubash talks to anyone.
2. Dubash holds each conversation through Sarvam Voice Agents. It sends every price it hears to the **offer desk**.
3. The offer desk is ordinary code, not AI. It checks the price against your limit and tells Dubash what to do next: ask again, mention a real rival offer, hold the offer or decline.
4. Dubash never learns your limit, so it cannot reveal it.
5. You approve one exact offer. If any term changes while confirming, Dubash comes back to you.

| Folder | What is in it |
| --- | --- |
| `server/dubash/desk/` | Offer rules, approvals, and the facts Dubash may know |
| `server/dubash/voice_agents/` | Live conversations and the audio link |
| `server/dubash/suppliers/` | Dummy suppliers |
| `server/dubash/planner/` | Turning words and supplier files into a plan |
| `server/dubash/conversations/` | Running up to four conversations at once |
| `server/dubash/reporter/` | The report in your language |
| `server/dubash/memory/` | What Dubash remembers about each supplier |
| `server/dubash/credits.py` | Spending protection |
| `agent/` | Dubash's instructions and tool list |
| `web/` | The web app |

## Setup

1. Install Python 3.11 or later and Node.js 22.
2. Copy `.env.example` to `.env` and fill in your own values. `.env` is ignored by Git.
3. Install and start the server:

   ```bash
   cd server
   python -m venv .venv
   source .venv/bin/activate      # on Windows: .venv\Scripts\activate
   pip install -e ".[dev]"
   uvicorn --factory dubash.main:create_app --port 8000
   ```

4. In a second terminal, install and start the web app, then open the address it prints:

   ```bash
   cd web
   npm ci
   npm run dev
   ```

The web app and its endpoints answer only the computer that runs them.

### One address for everything

Run `npm run build` in `web/` once. After that the server also serves the web app, at `http://localhost:8000`.

## Public website

The `Dockerfile` builds a public demo: anyone can try Dubash with AI suppliers in text, without a key. Each visitor has a separate database, a daily share, and one spending limit covers everyone. Voice and its tools are closed there.

On [Render](https://render.com), choose **New > Blueprint** and this repository. `render.yaml` holds the settings, and Render asks for your `SARVAM_API_KEY`. The free plan forgets everything when it restarts, including what was spent, so keep the limits low.

## Windows app

The app is one file, `Dubash.exe`. Press **Ctrl+Alt+D** anywhere in Windows to bring it up and start speaking a chore. When the offers are in, its window comes back on its own.

Without a key it uses the public website. To run everything on your own computer, put a file named `.env` with your `SARVAM_API_KEY` in `%APPDATA%\Dubash`. The GitHub job "Windows app" builds it and starts it once before it is offered for download.

## Live conversation

Create the agent as described in [agent/README.md](agent/README.md) and a key under Voice Agents > Settings > API Key (it is separate from the model key). Fill in the Sarvam values in `.env`, and set `LIVE_VOICE_ENABLED=true`. Then run `python -m dubash.talk` in `server/`. This uses Sarvam credits.

## Tests

Run `pytest` in `server/`. These tests are free: they block the network and never contact Sarvam.

`python -m dubash.scenarios` holds text conversations with a real model and checks each one: a rude supplier, a busy one, one who refuses recording, one who demands a yes, and others. Each costs about half a rupee. Add names such as `X1 X4` to run only some.

`python -m dubash.language_check` tries the user's side with Sarvam in all 11 languages, by speech: about ₹0.70 for each. Add names such as `Tamil Odia` to try only some, or `--bill ../web/public/example-bill.png` to read a bill.

## Spending limits

Paid requests are estimated before they are sent. Dubash refuses any request that would pass `SESSION_BUDGET_RUPEES` in a day or `TOTAL_BUDGET_RUPEES` in all.
