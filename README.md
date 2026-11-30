[Русский](README.ru.md) | **English**

# Lead Hunter: finds clients for your web design work

A command-line tool that finds local businesses without a good website, checks their site, writes a short personal first message, and keeps every lead in a table (CRM) so you never write to the same business twice.

**No git needed:** [download the latest zip](https://github.com/ilyasaffonovv-commits/lead-hunter/releases/latest), unpack, double-click `START.bat` (Windows).

It is a **template**. It has no client data and none of the author's keys. By default it **sends nothing**: everything runs in dry-run mode, and WhatsApp only opens with the text typed in so you press Send yourself.

## Contents
- [What it does](#what-it-does)
- [How the pipeline works](#how-the-pipeline-works)
- [What you need](#what-you-need)
- [Quick start](#quick-start)
- [Commands](#commands)
- [Configuration](#configuration)
- [Make it yours (name, prices, language)](#make-it-yours-name-prices-language)
- [Lead states (CRM)](#lead-states-crm)
- [Channels and rules](#channels-and-rules)
- [Where data is stored](#where-data-is-stored)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [FAQ](#faq)
- [Limits and disclaimer](#limits-and-disclaimer)
- [License](#license)

## What it does
- **Finds businesses** by niche and city through the 2GIS Places API, or for free through OpenStreetMap (`harvest`).
- **Qualifies them**: rating, number of reviews, and whether they have a website at all (none, only a marketplace page, weak landing, dead link, outdated).
- **Audits their site** and lists concrete problems (`audit`), so your message can name a real reason.
- **Writes personal drafts** (`draft`): short, human, no pressure, with an opt-out line.
- **Keeps a CRM** in `leads/leads.csv` with a state machine and anti-duplicate keys (phone, name, email, Telegram).
- **Assisted WhatsApp outreach** (`outreach`): opens the chat with the text ready. You press Send. Then Enter in the terminal marks it as contacted.
- **Imports replies** from exported WhatsApp chats (`inbox`) and classifies them: interested, price question, question, refusal, auto-reply.
- **Opt-out list** (`optout`): numbers, emails and domains you never contact again.
- **Dashboard** (`dashboard`): a Markdown report of where every lead stands.
- **Optional outbound WhatsApp autosend** (`wa …`): off by default, dry-run unless you set flags in the config and pass `--live`. Read [Channels and rules](#channels-and-rules) before touching it.

## How the pipeline works
```
harvest / find  ->  audit  ->  draft  ->  (you approve)  ->  promote  ->  outreach  ->  inbox / reply  ->  dashboard
 businesses         site       personal    READY_TO_         CRM          you press     replies           report
                    problems   messages    CONTACT           entry        Send          classified
```
Nothing moves forward without a command from you. `promote` is the human gate: only drafts you promote reach the outreach step.

## What you need
| Thing | Needed? | Notes |
|---|---|---|
| Windows or Linux/macOS, Python 3.10+ | Yes | python.org. On Windows tick **Add python.exe to PATH**. |
| `pip install -r requirements.txt` | Yes | Only `requests` and `PyYAML`. |
| 2GIS API key | For `find` | Free demo key at platform.2gis.com. It does **not** return contacts (see Troubleshooting). |
| Nothing at all | For `harvest`, `audit`, `draft` | These work from OpenStreetMap and need no key. |
| WhatsApp on your phone/PC | For `outreach` | You send each message by hand. |
| SMTP mailbox | Optional | Only for the email channel. |
| Playwright + a browser | Only for `wa …` autosend | Not in `requirements.txt`. Install it yourself if you use that feature. |

## Quick start
**Easiest way.** Double-click **`START.bat`**. On the first run it installs the packages and asks for your name, your prices and an optional 2GIS key. Then it opens a window (or a text menu with `START.bat --menu`): find clients for free, review and approve drafts, write to approved leads, import replies, show the report. You never have to type a command. The manual steps below are for people who prefer them. No Python on the PC? START.bat installs it itself with winget (Windows 10/11).

Manual way:
1. Install the packages:
   ```
   pip install -r requirements.txt
   ```
2. Copy `config.example.yaml` to `config.yaml`.
3. Create a file named `.env` next to it with one line:
   ```
   TWOGIS_API_KEY=your_key
   ```
4. In `config.yaml` set your city (`geo`) and your niches (`search_queries`).
5. Put your name and prices into the `profile:` block of `config.yaml` (see [Make it yours](#make-it-yours-name-prices-language)).
6. Check that everything is visible:
   ```
   python run.py status
   ```
7. Run one search pass (dry-run, nothing is sent):
   ```
   python run.py cycle
   ```
8. Write to people, one at a time. Each chat opens with the text typed in, you press Send:
   ```
   python run.py outreach
   ```
9. When a client replies, export the chat (WhatsApp, Export chat, without media) into the `inbox` folder and run:
   ```
   python run.py inbox
   ```

No 2GIS key? Use the free route:
```
python run.py harvest --cities "Almaty"
python run.py audit --limit 20
python run.py draft --limit 20
```

## Commands
All commands are `python run.py <command>`.

| Command | What it does |
|---|---|
| `status` | Shows what is configured, what mode you are in, CRM counts, data folder. Start here. |
| `find [--query "..."]` | One discovery pass through 2GIS. Without `--query` it takes the next niche from the list. |
| `send` | Processes the send queue once (email channel; respects dry-run). |
| `cycle` | `find` + `send` + dashboard. The unit for a scheduled task. |
| `outreach [--dry] [--limit N] [--only "A,B"]` | Assisted WhatsApp: opens each chat with the text, you press Send. `--dry` only prints. |
| `inbox` | Imports replies from exported chat `.txt` files in `inbox/`. |
| `reply "<company>" "<text>"` | Logs and classifies one pasted reply. |
| `sent "<company>"` | Marks a first message as sent (if you sent it outside the tool). |
| `dashboard` | Rebuilds `reports/dashboard.md`. |
| `report` | Short summary of who is waiting for your decision. |
| `migrate` | Upgrades an old `leads.csv` to the current columns. |
| `harvest [--cities "A,B"\|all] [--csv file]` | Free discovery from OpenStreetMap into the data folder. |
| `audit [--limit N]` | Checks each site and writes concrete problems to `audits.jsonl`. |
| `draft [--limit N]` | Builds personal drafts and a dry-run schedule in `queue/`. |
| `optout add <phone\|email\|domain>` | Never contact this one again. |
| `promote <draft_id> ...` | Moves approved drafts into the CRM as `READY_TO_CONTACT`. Only then `outreach` sees them. |
| `phone …` | Phone-number helpers (normalising, checking mobile format). |
| `wa import / analyze / queue / status / run / check / login / resume / board / daily / watchdog / selftest` | Optional WhatsApp Web autosend. Details in [docs/WA_OUTBOUND.md](docs/WA_OUTBOUND.md) (Russian). |

## Configuration
Copy `config.example.yaml` to `config.yaml`. Secrets never go there: they go in `.env`.

| Key | Meaning |
|---|---|
| `mode` | `dry_run` (default: find, qualify, write, **send nothing**) or `live`. |
| `i_authorize_live_sending` | Kill switch. Live sending is refused unless this is exactly `true`. |
| `geo.city`, `region_id`, `center_lon`, `center_lat`, `radius_m` | Your city and search radius. The example is Almaty (2GIS region 16). Change all of them for another city. |
| `search_queries` | List of niches. Each run takes the next one. The example list is in Russian; use words your city's businesses use. |
| `qualify.min_rating`, `min_reviews` | A business must be at least this good to be worth a message. |
| `qualify.lead_website_states` | Which site states count as a lead: `none`, `marketplace_only`, `weak_landing`, `dead_link`, `outdated`. |
| `qualify.reject_if_site_ok` | Skip businesses whose site already looks fine. |
| `limits.max_new_leads_per_run` | Discovery cap per cycle. |
| `limits.max_new_contacts_per_day` | Hard cap on first messages per 24 h. |
| `limits.max_sends_per_run` | Cap per run. |
| `limits.min_seconds_between_sends` | Delay between automated sends (email). |
| `limits.pause_seconds` | Wait after each confirmed assisted WhatsApp send. 0 goes straight to the next lead. |
| `first_contact.channel` | `email`, `whatsapp` or `none`. |
| `first_contact.require_business_email` | Only use real business addresses, not guessed personal ones. |
| `channels.email_smtp.*` | `host`, `port`, `use_tls`, `from_name`, `from_email`, `reply_to`, `physical_address`, `unsubscribe_mailto`. Credentials go in `.env`. |
| `channels.whatsapp_cloud.*` | Official WhatsApp Cloud API: `api_version`, `phone_number_id`, `template_name`, `template_lang`. Token in `.env`. |
| `follow_up.*` | Follow-ups. Off by default. |
| `dashboard_path` | Where the report is written. |
| `auto_outreach.*` | Limits for the draft autopilot: drafts per day, time window (10:00 to 19:00), gap between items. It never sends. |
| `wa_outbound.*` | Optional WhatsApp Web autosend. Not in the example file. Defaults: `enabled: false`, `live_sending: false`, `daily_limit: 15`, `first_day_limit: 10`, pauses 120 to 300 s, window 10:00 to 19:00, no Sundays, `skip_if_process: ["dota2.exe"]` (do not run while that program runs; change or empty it). |

`.env` keys: `TWOGIS_API_KEY`, `SMTP_USER`, `SMTP_PASS`, `WHATSAPP_ACCESS_TOKEN`. A real environment variable overrides the file.

The time window and "Sundays skipped" use Almaty time (UTC+5). Change `ALMATY` in `autobot/wa_sender.py` and the window values for your zone.

## Make it yours (name, prices, language)
The message texts are in **Russian** and have placeholders. Until you fill the profile, drafts contain `[ИМЯ]` and `XX ₸`.

1. Put your name and prices into the `profile:` block of `config.yaml` (`START.bat` asks for them on first run):
   ```
   profile:
     name: "Anna"
     prices: "лендинг от 150 000 ₸, сайт от 300 000 ₸"
   ```
   They replace `[ИМЯ]` and `лендинг от XX ₸, сайт от YY ₸` in every message.
2. Prices are inserted as written, so write them in the language of your texts.
3. For another language, rewrite the texts in `message_gen.py`, `personal_msg.py` and `wa_texts.py` (keep the placeholders if you want the profile to fill them). Keep them short, polite, with a line that lets the person say no.
4. Check the banned-words list `BANNED` in `message_gen.py`. It stops texts that sound pushy ("100% guarantee", "free", "best developer"). Adjust it to your language.
5. Run `python run.py draft --limit 3` and read the drafts before you send anything.

## Lead states (CRM)
```
NEW -> RESEARCHED -> QUALIFIED -> READY_TO_CONTACT -> CONTACTED -> REPLIED -> INTERESTED -> WON
                  \-> REJECTED                          \-> CLOSED_NO_RESPONSE   \-> NOT_INTERESTED
any state -> DO_NOT_CONTACT (final)
```
`REJECTED`, `DO_NOT_CONTACT` and `WON` are final. The CRM refuses illegal jumps. Duplicates are caught by phone, normalised company name, email and Telegram.

## Channels and rules
Short version of the author's own research (full text in [SETUP.md](SETUP.md), [docs/CHANNELS.md](docs/CHANNELS.md), [docs/WHATSAPP_AUDIT.md](docs/WHATSAPP_AUDIT.md), all in Russian, written in Nov 2026 from the author's reading of the rules, not legal advice):

| Channel | Mode | Verdict |
|---|---|---|
| Email to a business address | Automated, behind the kill switch, needs SMTP and your postal address and an unsubscribe line | Lowest risk. Check anti-spam law in your country. |
| WhatsApp, assisted | Chat opens with the text, **you** press Send | OK in small batches (10 to 20 a day), every text personal, with an opt-out line. |
| WhatsApp, script presses Send | Optional `wa …` feature | Against WhatsApp terms. Numbers get banned. Off by default. If you use it, use a separate number, accept the risk. |
| WhatsApp Cloud API, cold | Not possible | Meta requires the recipient's opt-in first. |
| Telegram mass messages | Not supported | Bots cannot write first. Account mailings get banned. |

Rules built in: dry-run by default; a kill-switch for live mode; daily caps; a global opt-out list; one message per person ever; replies stop all further automatic messages; anything that looks like trouble (logged out, block text, 3 invalid numbers in a row) stops the autosend until you run `wa resume`.

## Where data is stored
By default in `leads/auto/` inside the project (harvest results, audits, drafts, opt-out list, WhatsApp ledger). Set the environment variable `LEAD_DATA_DIR` to use another folder. `python run.py status` prints the folder in use. The CRM table itself is `leads/leads.csv`.

PowerShell example:
```
$env:LEAD_DATA_DIR = "D:\lead-data"
python run.py status
```

## Project layout
```
run.py                 command-line entry point
config.example.yaml    copy to config.yaml
autobot/
  config.py            loads config.yaml and .env
  crm.py               CSV CRM, state machine, anti-duplicates
  finder.py            2GIS discovery
  sources_osm.py       free OpenStreetMap discovery
  qualify.py, audit.py rating filter, site audit
  message_gen.py, personal_msg.py, wa_texts.py   message texts
  draftqueue.py        drafts and schedule
  outreach_assist.py   assisted WhatsApp
  inbox.py, classify.py  reply import and classification
  optout.py            never-contact list
  messaging/           email and WhatsApp Cloud channels
  wa_db.py, wa_queue.py, wa_sender.py   optional autosend
  datadir.py           data folder (LEAD_DATA_DIR)
docs/                  channel notes, WhatsApp audit, autopilot, autosend (Russian)
tests/                 unit tests
```

## Tests
```
python -m unittest tests.test_autopilot tests.test_crm_dedup tests.test_wa_outbound
```
46 tests, no browser, no network. All pass on the author's machine at release. The `e2e_*` files in `tests/` are manual scripts for the author's setup, not part of the normal run.

## Troubleshooting
- **`missing TWOGIS_API_KEY`.** No `.env` file, or it is empty. Or use `harvest`, which needs no key.
- **It finds companies but no websites or phones.** That is how the free 2GIS key works: it hides contacts. A paid plan returns them. Or use `harvest` and `audit`, which read OpenStreetMap and the sites directly.
- **Nothing gets sent.** By design. `mode` is `dry_run` and WhatsApp only opens for manual sending.
- **Messages contain `[ИМЯ]`.** The `profile:` block in `config.yaml` is empty.
- **Error on start.** Check `python --version` (3.10 or newer) and run `pip install -r requirements.txt`.
- **Email does not go out.** Fill `channels.email_smtp` in `config.yaml`, `SMTP_USER` and `SMTP_PASS` in `.env`, set `mode: live` and `i_authorize_live_sending: true`.
- **WhatsApp does not open.** `outreach` needs a phone number on the lead. Check `status` for how many leads have one.
- **`wa …` says live sending is off.** Set `wa_outbound.enabled: true` and `live_sending: true` in `config.yaml` and pass `--live`. Think twice first.

## FAQ
**Does it send messages on its own?** No, not by default. Assisted WhatsApp needs your click on Send. Email needs two switches in the config.

**Is this legal?** It depends on your country. Cold messages to strangers can break messenger rules and anti-spam laws. You are responsible. Keep messages short and relevant, and stop at once when someone asks.

**Can I use it outside Kazakhstan?** Partly. The free `harvest` command knows 20 Kazakh cities (list in `autobot/sources_osm.py`, `CITIES`); to add a city, add `"City": (lat, lon, radius_m)` there. The 2GIS search works wherever your key does: change `geo` and the niches. The texts are Russian, rewrite them.

**Where are my leads?** In `leads/leads.csv` and `leads/auto/`. Both are git-ignored.

## Limits and disclaimer
- Texts are Russian by default and you must edit them.
- The WhatsApp Web driver depends on selectors that WhatsApp changes. It was tested only up to the QR screen plus the author's own runs. Use `wa selftest` on your own number first.
- The analysis sample behind the "which style works" report was small (58 people). Treat it as a hint.
- This is provided as is, with no warranty. You are responsible for what you send and for following the laws and platform rules where you work.
- Never publish `.env`, `config.yaml` or the `leads` folder. They hold keys and people's data.

## License
MIT. See [LICENSE](LICENSE).
