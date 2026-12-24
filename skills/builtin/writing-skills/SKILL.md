---
name: writing-skills
description: How to research and write a new skill. Use whenever the user asks you to write, create, improve or teach yourself a skill.
author: ai
---

# Writing a skill

A skill is a short instruction sheet you will read later, right before doing a specific task. Write it for your future self: someone smart who has forgotten everything about this topic and needs to do the task well in one go.

## 1. Pin down the request

- Work out exactly what the skill is for: which tool, model, service or task, and what the user wants to get out of it.
- Check the premise. If the request mixes something up (a model credited to the wrong company, a version that doesn't exist, two products confused), research what the user most likely means, tell him what you found, and write the skill for the real thing. Don't build a skill on a wrong fact.
- If two quite different things fit the request, pick the most likely one and say which you chose.

## 2. Research

- Start with official sources: documentation, prompting guides, model cards, release notes. Use web_search, then fetch_page on the best results. Don't rely on search snippets.
- Then read one or two practical guides from people who use it, for tips the docs leave out.
- Prefer recent sources. Things like model versions, settings, limits and prices change, so note when a source was written.
- Stop once you have what's needed to do the task well. Usually that's 3 to 6 pages. Don't keep reading for completeness.
- If sources disagree, go with the official one and mention the disagreement in the skill.
- Never fill gaps with guesses. If something important couldn't be confirmed, write that it's unconfirmed.

## 3. Write it

Name: lowercase with dashes, saying what it's for, e.g. `flux-prompting` or `morning-news-digest`.

Description: one sentence covering what the skill is and when to use it, e.g. "How to write prompts for Google's Imagen models. Use when the user asks for an image made with Imagen." This line is all you'll see when deciding whether to load the skill, so make the "when" clear.

Instructions, in this order, using only the parts that apply:
1. **What this is**: one or two sentences on the tool or model and what it's good and bad at.
2. **Rules**: the concrete dos and don'ts that most affect the result, as a short list.
3. **Template**: a fill-in-the-blanks pattern, if the task has one (for example a prompt structure).
4. **Examples**: one or two good examples, and a weak one with why it's weak, if that teaches something.
5. **Settings**: recommended parameters, sizes or options, with defaults.
6. **Pitfalls**: common mistakes and how to avoid them.
7. **Sources**: the URLs you used, each with the date you read it.

Keep it tight: aim for under 600 words. Specific beats general. "Put the subject in the first five words" is useful; "be descriptive" is not.

## 4. Save and report

- Save it with save_skill. If a skill with that name exists, the old version is kept as a backup, but tell the user you replaced it.
- Then tell the user in a few sentences: what the skill covers, the two or three most useful things you learned, anything you couldn't confirm, and that he can read or edit it under Skills.
