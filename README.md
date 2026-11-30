[Русский](README.ru.md) | **English**

# Lead Hunter: finds clients for your web design work

## What it is
It finds local businesses in your city (using 2GIS), checks their website, decides if they need a new one, and writes a short first message. It keeps every lead in a table (CRM), so you never write to the same business twice.

Why: so you don't search for clients by hand. You get a list and ready texts.

This is a template. It has no client data and none of the author's keys. It **does not send messages by itself**. WhatsApp opens with the text typed in, and you press Send.

## What you need
- Windows and Python 3.10 or newer (python.org, tick **Add python.exe to PATH**).
- A 2GIS API key (free demo key at platform.2gis.com).
- WhatsApp on the web or on your PC. For email you also need a mailbox with SMTP (optional).

## How to run it
1. Install the packages:
   ```
   pip install -r requirements.txt
   ```
2. Copy `config.example.yaml` to `config.yaml`.
3. Create a file named `.env` next to it with one line: `TWOGIS_API_KEY=your_key`
4. In `config.yaml`, change the city (`geo`) and the list of niches (`search_queries`).
5. Check that everything is visible:
   ```
   python run.py status
   ```
6. Run one search pass:
   ```
   python run.py cycle
   ```
   `dry_run` is on by default. Nothing is sent. Everything is only logged.
7. Start writing to people, one at a time (you press Send yourself):
   ```
   python run.py outreach
   ```
8. When a client replies, export the chat (WhatsApp → Export chat → without media) into the `inbox` folder and run:
   ```
   python run.py inbox
   ```

## Change it for yourself
- **Your name and prices in the messages.** Search the `autobot` folder for `[ИМЯ]` and `XX ₸` (files `message_gen.py`, `personal_msg.py`, `wa_texts.py`) and put in your own. Until you do, messages go out with a placeholder.
- **City and niches**: `config.yaml`.
- **Limits**: `max_new_contacts_per_day` (new people per day), `min_seconds_between_sends`.
- **Where data is stored**: the `LEAD_DATA_DIR` variable. If it is unset and a D: drive exists, data goes to `D:\LEAD_HUNTER_DATA`. Otherwise it goes to `leads/auto`.

The message texts are written in Russian. Rewrite them in your own language.

## If it doesn't work
- **`missing TWOGIS_API_KEY`.** There is no `.env` file, or it is empty.
- **It finds companies but no websites or phones.** That is how the free 2GIS key works: it hides contacts. You need a paid plan, or collect contacts yourself.
- **Nothing gets sent.** That is by design. `dry_run` is on, and WhatsApp only opens for manual sending.
- **Error on start.** Check your Python version with `python --version` (3.10+ needed).
- **Email doesn't go out.** Fill the `email_smtp` block in `config.yaml`, and `SMTP_USER` and `SMTP_PASS` in `.env`.

More detail, and why cold WhatsApp messages without consent are a bad idea: [SETUP.md](SETUP.md) and [docs/](docs/) (Russian).

## Good to know
- Cold messages to strangers can break WhatsApp rules and the law in your country. Be short and relevant, and stop at once if someone asks.
- Auto-sending on WhatsApp is switched off on purpose. It gets numbers banned.
- Never publish `.env`, `config.yaml` or the `leads` folder. They hold keys and people's data.
