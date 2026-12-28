# Dubash

**Say what you need. Dubash plans the order, finds suppliers, bargains, compares the offers, and brings one decision back to you.**

Dubash is a multilingual AI procurement agent, for buying things and getting things repaired. You tell it what you need, where, by when and for how much, in any of 11 Indian languages. It looks for suppliers on the web, talks to several at once in Hindi and English, uses one real offer to improve another, and reports back in your language. It agrees to nothing until you say yes.

The name comes from *do bhasha*: two languages.

**Try it:** [dubash.onrender.com](https://dubash.onrender.com). No key and no account needed. The suppliers there are AI voices in text, and nobody is phoned.

Built for the Sarvam Year-End Hackathon (25 to 30 December 2026), Stop Procrastinating track.

## What works today

| Part | State on 28 December 2026 |
| --- | --- |
| Request by voice or text in 11 languages, or from a photo of a bill | Works, on the website too |
| Finding real suppliers with phone number, address and source page | Built and tested. New searches are paused until 1 January 2027, because the free search credits for December are used up. Until then Dubash says so. In our last check by hand 11 of 16 were right, 1 was wrong and 4 could not be confirmed |
| Voice conversations with AI suppliers | 10 different ones in a row passed, with interruptions, a corrected price and a rude shopkeeper |
| The whole job by voice, with four AI suppliers at once | Three in a row passed: 15 of 15 talks, with every promised call back made. The last step, confirming the deal, is in text |
| Bargaining, measured | On ten AI suppliers it had never met, Dubash chose rightly in 6 of 6 jobs, paid about 7% more than the best possible price and won half of the possible discount. 1 of 24 suppliers hung up |
| Phoning a real shop | Built and locked. Not yet tried on a real phone line |

## What it does

- Does two chores: buying something, and getting something repaired, with a visit booked.
- Takes a task such as "Get me 50 chairs in Jaipur by Friday, at most ₹700 each."
- Searches the web for suppliers and keeps only those whose page shows the number, an address in your town and the thing you want. Each one links to that page, so you can check it. Suppliers can also come from an Excel or CSV file.
- Reads a photo or PDF of an old bill or a quote, and looks for the same thing for less. The paper is not kept.
- Follows the other person from Hindi to English and back, stops when interrupted, stays kind, and records every conversation.
- Uses a real offer from one supplier to bargain with another, without naming anyone.
- Asks about GST, a bill, delivery, the warranty and the brand, and compares what one piece costs in the end.
- Knows roughly what things cost. It calls nobody for an iPhone at ₹10, and asks about a limit that looks wrong.
- Calls the best shops again when you ask for less, and keeps the first offers. Asked "why this one?", it answers from the saved offers.
- Remembers "call me in ten minutes" and goes back to that practice supplier by itself.
- Shows the best offer with the moment in the recording when the price was said, and confirms a practice deal only after your approval.
- Lets you be the shopkeeper: Dubash calls you, and you bargain against it by typing.

Practice suppliers are AIs, each with its own voice, mood and hidden lowest price. Their names are invented. Their prices start from a table of usual Indian prices with sources, or from a guess of the model for rarer things, so they are not real quotes and are never told to a real shop.

## Built with Sarvam

| Product | Its job |
| --- | --- |
| Voice Agents | Dubash's side of each live conversation |
| Sarvam 105B | Plans the task, reads the websites of suppliers, thinks for the practice suppliers, and plays Dubash in text |
| Document AI | Reading the photo or PDF of a bill or quote |
| Sarvam Translate | The report in nine more languages. Code refuses a translation that changes a number |
| Bulbul | The suppliers' voices and the spoken report |
| Saaras | Turning the user's spoken task into text |

The supplier search itself uses [Tavily](https://tavily.com), because Sarvam has no web search. [Exa](https://exa.ai) takes over when Tavily has reached its limit. It needs one free key, `TAVILY_API_KEY` or `EXA_API_KEY`. Without one the app hides the search, and everything else works.

## How it works

1. You say what you need. Dubash asks back once if something important is missing, such as your highest price. Then it works alone.
2. Dubash holds each conversation through Sarvam Voice Agents. It sends every price it hears to the **offer desk**.
3. The offer desk is ordinary code, not AI. It bargains from the first price, also when that is already under your limit, and tells Dubash what to do next: ask again, mention a real rival offer, hold the offer or decline.
4. Dubash never learns your limit, so it cannot reveal it.
5. Dubash tells you the best offer, and you say yes or no to that exact offer. If any term changes while confirming, Dubash comes back to you.

| Folder | What is in it |
| --- | --- |
| `server/dubash/desk/` | Offer rules, approvals, and the facts Dubash may know |
| `server/dubash/voice_agents/` | Live conversations and the audio link |
| `server/dubash/finder/` | Finding suppliers on the web, and checking each one |
| `server/dubash/suppliers/` | Practice suppliers |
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

Dubash works as a website and as an app. The website is for trying it without an install. The app lives in your computer.

The app is one file, `Dubash.exe`. It cannot be downloaded yet, because it is still being tried with a real microphone. It is not signed, so Windows will warn before the first start. It waits beside the clock. Press **Ctrl+Alt+D** in any program and say what you need. A small window with your conversation listens, goes away while Dubash works, and comes back when it needs your yes or no. "See everything about this job" opens the shops it found and every conversation.

Without a key it uses the public website. To run everything on your own computer, put a file named `.env` with your `SARVAM_API_KEY` in `%APPDATA%\Dubash`. The GitHub job "Windows app" builds it and starts it once before it is offered for download.

## Live conversation

Create the agent as described in [agent/README.md](agent/README.md) and a key under Voice Agents > Settings > API Key (it is separate from the model key). Fill in the Sarvam values in `.env`, and set `LIVE_VOICE_ENABLED=true`. Then run `python -m dubash.talk` in `server/`. This uses Sarvam credits.

## Calling a real shop

This phones a real person, so it is locked. It needs a number rented from Sarvam, its values in `.env`, `REAL_CALLS_ENABLED=true` and a public address for the server.

Then the plan offers a list for real shops only. You approve each call by typing the last four digits of its number. Each approval places one call, nobody is called twice within 20 hours, and calls go out only from 10:00 to 19:00. Dubash says first that it is an AI and that the call is recorded. The public website can never call anyone.

Before you use it, check the rules for calls with an AI voice in your country. In India, ask the phone company that gives you the number.

## Tests

Run `pytest` in `server/`. These tests are free: they block the network and never contact Sarvam.

`python -m dubash.scenarios` holds text conversations with a real model and checks each one: a rude supplier, a busy one, one who refuses recording, one who demands a yes, and others. Each costs about half a rupee. Add names such as `X1 X4` to run only some.

`python -m dubash.language_check` tries the user's side with Sarvam in all 11 languages, by speech: about ₹0.70 for each. Add names such as `Tamil Odia` to try only some, or `--bill ../web/public/example-bill.png` to read a bill.

## Spending limits

Paid requests are estimated before they are sent. Dubash refuses any request that would pass `SESSION_BUDGET_RUPEES` in a day or `TOTAL_BUDGET_RUPEES` in all.
