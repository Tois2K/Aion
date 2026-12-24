---
name: customizing-the-interface
description: How to change the look and layout of this chat interface (colors, text size, fonts, layout, buttons, wording). Use whenever the user asks to change how the interface looks or works.
author: ai
---

# Customizing the interface

The interface is one file: HTML, then one `<style>` block, then one `<script>` block. You change it with `ui_search` (find), `ui_read` (see exact lines), and `ui_edit` (replace exact text). Every edit is saved as a new version; `ui_undo` reverts the latest one. The page reloads by itself after your reply.

## How to work

1. Make sure you understand the request. If it's vague ("make it nicer"), propose one or two concrete changes and ask which one.
2. Prefer **adding CSS rules in the customizations block** at the end of the `<style>` block, instead of editing the original rules. Find it with `ui_search("customizations (the assistant")`. Append your rules right after that comment line, using `ui_edit` with the marker line as `old_text` and the marker line plus your new rules as `new_text`. Later rules win, so this overrides the defaults cleanly and keeps changes easy to see and undo.
3. For wording, new buttons or behavior, edit the HTML or JavaScript directly, with the smallest exact `old_text` that's unique. Read the lines first with `ui_read` and copy them exactly (indentation included, without the line numbers).
4. Make one logical change per `ui_edit`, with a short `summary` like "larger chat text".
5. Afterwards, tell the user in one or two plain sentences what changed, that the page reloads, and that they can say "undo that" if they don't like it.

## Never

- Remove or rename these, or the page stops working: the elements with ids `log`, `input`, `form`, `send`, the `<script>` block, or `</html>`. `ui_edit` refuses changes that do.
- Load scripts or fonts from new websites. Google Fonts already works.
- Rewrite large parts of the file at once. Small edits only.

## Map of the page

Colors are variables on `:root` (dark theme), redefined for the light theme in `@media (prefers-color-scheme: light)` and `:root[data-theme="light"]`. When changing a color, change it for both themes, or ask which one the user uses.

| Variable | What it is |
|---|---|
| `--night` | page background |
| `--night-2` | panels, message box, menus |
| `--night-3` | the user's chat bubbles, hover |
| `--line` | borders |
| `--snow` | main text |
| `--mist` | secondary text |
| `--green`, `--teal`, `--violet` | accent colors (the orb, buttons, highlights) |
| `--ember` | errors |
| `--sans` | font for the interface; `--serif` font for the assistant's answers |
| `--col` | width of the chat column (740px) |

| Selector | What it is |
|---|---|
| `body` | everything; base text size 16px |
| `.sidebar` | chat list on the left |
| `.stage > header` | top bar with the name and the buttons |
| `main` / `.col` | the scrolling chat column |
| `.msg.user .bubble` | the user's messages |
| `.answer` | the assistant's answers (17.5px serif) |
| `.steps .step` | the small "Searching the web…" lines |
| `footer` / `.composer` | the message box at the bottom |
| `.welcome h1` | the big greeting on an empty chat |
| `.sky` and `.orb` | the animated glow and the orb |

## Recipes

- **Bigger text everywhere:** `body { font-size: 18px; } .answer { font-size: 20px; } textarea { font-size: 18px; }`
- **Wider chat:** `:root { --col: 920px; }`
- **Chat column to the left:** `.col, .composer, .hint, .paused-bar { margin-left: 32px; margin-right: auto; }`
- **Message box at the top:** `.stage footer { order: -1; padding-top: 10px; } .stage header { order: -2; }`
- **Different answer font:** set `.answer { font-family: var(--sans); }`, or add a Google Fonts `<link>` next to the existing one in `<head>` and use that family.
- **Calmer look, no animation:** `.sky { display: none; } .orb::before { animation: none; }`
- **Always light theme:** set `data-theme="light"` on the `<html>` tag (edit `<html lang="en">`).
