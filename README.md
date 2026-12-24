# Your own AI assistant

A personal AI assistant that runs on your computer, in your web browser. It can chat, search the web, look at pictures, use websites, remember things about you, and learn new skills. It can also **build new tools for itself** and **redesign its own interface** when you ask it to in plain words.

It thinks with **Claude** (from Anthropic, over the internet, with your own API key) or with a **local model** on your own graphics card (optional, via Ollama).

---

## Install on Linux (once)

1. Put this folder somewhere in your home folder, for example `~/AI-Assistant` (clone it with Git, or download the ZIP and unzip it).
2. Open a terminal in the folder and run:

   ```
   bash setup.sh
   ```

   - It installs what's missing (it may ask for your password to install Python or browser libraries).
   - It takes a few minutes the first time.
   - When it's done, **AI Assistant** is in the app menu and on the desktop. If the desktop icon asks whether to trust it, choose **Allow Launching** (or **Trust**).

Works on Ubuntu, Linux Mint, Debian, Fedora, Arch and most others.

## Start

Click **AI Assistant** in the app menu or on the desktop (or run `./start.sh`). A terminal window opens. Keep it open while you use the assistant. Your web browser opens the assistant at **http://localhost:7860**. Clicking the icon again while it's running just opens the page.

To stop it, close the terminal window.

## On Windows

Double-click **`setup.bat`** (it installs Python if needed and puts **AI Assistant** on the desktop), then start it from the desktop icon or `start.bat`. Everything works the same, except that commands use PowerShell instead of the Linux terminal.

## Connect Claude (once)

The first time, **Settings** opens by itself.

1. Go to [console.anthropic.com](https://console.anthropic.com/settings/keys), sign in, add some credit under **Billing**, and create an **API key**.
2. Paste the key under **Settings > Claude** and press **Save key**. It tests the connection for you.
3. Pick a model:
   - **Haiku**: fastest and cheapest.
   - **Sonnet**: the best all-round choice (the default).
   - **Opus**: the most capable, and costs more.

The key is stored only on this computer, in `data/settings.json`. You pay Anthropic per use. Normal chatting usually costs a few cents per conversation; long web research costs more. You can set a monthly spending limit in the Anthropic console.

---

## Things to try

- **Give it a name:** "From now on, your name is Sixten."
- **Ask anything:** "What's in the news today?", "Explain how a heat pump works."
- **Pictures:** drag a photo into the chat and ask about it.
- **Websites:** "Go to sj.se and find the cheapest train to Gothenburg on Friday." It stops and asks before logging in, buying or sending anything.
- **Memory:** tell it things about yourself. It remembers them in later chats. See and delete memories under **Memories**.

### Change how it looks, by chatting

Press **Customize** (or just say it in any chat):

- "Make the text bigger."
- "Use warmer colors."
- "Move the message box to the top."
- "Add a button that starts a new chat about the weather."

The page reloads with the change. Every change is saved as a version, so you can say **"undo that"**, or go to **Settings > Look and layout** to go back to any earlier version or to the original.

**If a change ever breaks the page,** open **http://localhost:7860/safe**. It always shows the original interface, where you can open Settings and undo.

### The library (works without internet)

Under **Library** there's a collection of practical articles: first aid (CPR, choking, bleeding, burns, cold and heat injuries, broken bones), health (stroke, heart attack, allergic shock, poisoning, dehydration, a home first-aid kit), drinking water, emergency food, crisis recipes, cooking without power, power outages, staying warm, Swedish warning signals, and outdoor survival. They follow Swedish advice from 1177, the Poisons Information Centre, MCF/Krisinformation and the Swedish Food Agency.

- The assistant searches the library when you ask about these things. When it uses an article, the answer shows a green **library link**. Tap it to read the article it came from.
- It's most useful with a local model when the internet is down: the library, the interface and a local model all work offline. (Claude needs internet.)
- **Add to it by asking:** "Add an article about preserving berries without a freezer", or "Add our family's emergency phone numbers." Or press **New article** and write it yourself. Every article can be edited; built-in ones can be reset to the original.

In a real emergency, **call 112 first**. The library is a help, not a replacement for a first-aid course.

### Let it use the computer

Under **Settings > Computer** you choose how much the assistant may do on this computer through the terminal:

- **Off** (the default): it can't run anything.
- **Ask every time** (recommended): before every command or program it shows exactly what it wants to run, and why, with **Allow** and **Don't allow** buttons. If it wrote a script, you can open it and read it first.
- **Free**: commands run without asking. A few dangerous kinds still ask first: deleting folders, admin rights (`sudo`), touching disks, shutting down, uninstalling software. A red **Terminal: free** label in the top bar reminds you it's on. Use it only if you're comfortable with the assistant changing files on its own: a mistake, or a web page that tricks it, could change or delete files.

Then you can ask things like:

- "Open Firefox." / "Open my Pictures folder."
- "How much space is left on the disk?"
- "Rename all the photos from the summer trip by date."
- "Every month I sort my downloads by type. Can you do that for me?"

For fiddly or repeated jobs it writes a small Python script, saves it in `data/workspace`, and runs it. Commands can't use `sudo` (it doesn't know your password); when something needs admin rights it gives you the exact command to run yourself. Commands never see the Claude API key.

### Teach it new skills

Skills are instruction sheets it reads before certain tasks, like "how I want my emails written". Ask: "Write a skill for planning my weekly grocery shopping." See and edit them under **Skills**.

### Let it build new tools

If it needs something it can't do yet, it can write a small program for itself: "Make a tool that converts between currencies."

New tools **don't run until you approve them**. Open **Tools**, read what the tool does, and press **Approve**. You can turn tools off or delete them at any time. Tools run separately from the rest of the assistant, can't see your API key, and are stopped after two minutes.

Only approve tools whose description makes sense to you. If you're unsure, ask the assistant: "What exactly does the currency tool do, and what does it connect to?"

---

## Your data

Everything personal lives in the **`data`** folder: chats, memories, skills, tools, scripts, your library articles, settings (including the API key) and design changes. Nothing is sent anywhere except the messages you send to Claude (to Anthropic) and the web searches and pages the assistant visits.

To back up the assistant, copy the `data` folder. To start completely fresh, delete it.

## Updating

If you installed with Git, run `./update.sh` (on Windows: double-click `update.bat`). Your `data` folder is kept.

If you have customized the look, updates to the original interface show up after **Settings > Look and layout > Back to original** (your changes stay in the version list).

## Local models (optional)

To run without the internet, install [Ollama](https://ollama.com), download a model (for example `ollama pull qwen3:14b`) and enter its name under **Settings > Local model**. Then pick **Local** in the menu next to the assistant's name. This needs a strong graphics card. For smarter memory search, also run `ollama pull bge-m3`.

## Troubleshooting

- **The browser says it can't connect:** the terminal window isn't running. Start it again from the icon.
- **"Claude didn't accept the API key":** paste the key again under Settings, and check that you have credit in the Anthropic console.
- **Something else is wrong:** close the terminal window and start again. Most problems go away with a restart.

Advanced settings (port, search region and so on) are listed in `config.py`; copy `config_local.example.py` to `config_local.py` to change them.
