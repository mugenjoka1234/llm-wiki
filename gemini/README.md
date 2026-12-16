# context-wiki on Gemini CLI

The Gemini CLI shim lives here, outside the Claude Code plugin bundle in
`../plugin/` (the Anthropic directory bundle cannot contain the `.toml`
command files Gemini CLI uses). The skills, agents, and scripts themselves
are shared: they live in `../plugin/`, and this directory only adds the
Gemini extension manifest (`gemini-extension.json`), the extension context
(`GEMINI.md`), and the slash-command definitions (`commands/context-wiki/`).

There is no one-command Gemini install; setup is a clone plus symlinks:

```bash
git clone https://github.com/mugenjoka1234/llm-wiki.git
cd llm-wiki/gemini

# Link the shared plugin content into the extension root
ln -s ../plugin/skills skills
ln -s ../plugin/agents agents
ln -s ../plugin/scripts scripts
ln -s ../plugin/assets assets

# Register the extension with Gemini CLI
mkdir -p ~/.gemini/extensions
ln -s "$PWD" ~/.gemini/extensions/context-wiki
```

Then start Gemini CLI and use e.g. `/context-wiki:wiki-init` or
`/context-wiki:research`. The wiki skills and `/staff` run on Gemini CLI
(with the degradations documented in `GEMINI.md`); the other factory skills
(`factory-init`, `/team`, `/session-close`, `/improve`) are Claude Code-only.

To update: `git pull` in the checkout — the symlinks pick up new skills,
commands, and scripts automatically.
