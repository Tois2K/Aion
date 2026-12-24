# Your own AI assistant

A personal AI assistant that runs on your computer, in your web browser. It can chat, search the web, look at pictures, use websites, remember things about you, and learn new skills. It can also **build new tools for itself** and **redesign its own interface** when you ask it to in plain words.

It thinks with **Claude** (from Anthropic, over the internet, with your own API key) or with a **local model** on your own graphics card (optional, via Ollama).

---

## Install (once)

1. Download this folder to your computer (green **Code** button > **Download ZIP**, then unzip it somewhere like `Documents`), or clone it with Git.
2. Double-click **`setup.bat`**.
   - If Python isn't installed, it installs it for you (Windows may ask for permission).
   - It takes a few minutes the first time.
   - When it's done, there's an **AI Assistant** shortcut on the desktop.

## Start

Double-click **AI Assistant** on the desktop (or `start.bat` in the folder). A black window opens. Keep it open while you use the assistant. Your web browser opens the assistant at **http://localhost:7860**.

To stop it, close the black window.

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

### Teach it new skills

Skills are instruction sheets it reads before certain tasks, like "how I want my emails written". Ask: "Write a skill for planning my weekly grocery shopping." See and edit them under **Skills**.

### Let it build new tools

If it needs something it can't do yet, it can write a small program for itself: "Make a tool that converts between currencies."

New tools **don't run until you approve them**. Open **Tools**, read what the tool does, and press **Approve**. You can turn tools off or delete them at any time. Tools run separately from the rest of the assistant, can't see your API key, and are stopped after two minutes.

Only approve tools whose description makes sense to you. If you're unsure, ask the assistant: "What exactly does the currency tool do, and what does it connect to?"

---

## Your data

Everything personal lives in the **`data`** folder: chats, memories, skills, tools, settings (including the API key) and design changes. Nothing is sent anywhere except the messages you send to Claude (to Anthropic) and the web searches and pages the assistant visits.

To back up the assistant, copy the `data` folder. To start completely fresh, delete it.

## Updating

If you installed with Git, double-click **`update.bat`**. Your `data` folder is kept.

If you have customized the look, updates to the original interface show up after **Settings > Look and layout > Back to original** (your changes stay in the version list).

## Local models (optional)

To run without the internet, install [Ollama](https://ollama.com), download a model (for example `ollama pull qwen3:14b`) and enter its name under **Settings > Local model**. Then pick **Local** in the menu next to the assistant's name. This needs a strong graphics card. For smarter memory search, also run `ollama pull bge-m3`.

## Troubleshooting

- **The browser says it can't connect:** the black window isn't running. Start it again.
- **"Claude didn't accept the API key":** paste the key again under Settings, and check that you have credit in the Anthropic console.
- **Something else is wrong:** close the black window and start again. Most problems go away with a restart.

Advanced settings (port, search region and so on) are listed in `config.py`; copy `config_local.example.py` to `config_local.py` to change them.
