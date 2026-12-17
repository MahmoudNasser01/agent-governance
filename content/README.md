# Your organisation's content

Files in this folder are loaded into the database when the server starts
(`start.sh`) or when you run `server/manage.py load_content`. Keep them in your
own private copy; nothing here is needed for the product to work.

```
content/skills/<name>/SKILL.md      a skill, plus any supporting files beside it
content/connectors.json             [{"name", "url", "transport", "description", "enabled"}]
content/demo_team.json              [{"name", "email", "role"}] people to show in demo data
```

- **Skills** are added switched off, so nothing reaches developer machines
  until an admin switches one on. Load them from another folder with
  `load_content --skills-dir path/to/skills`; add `--update` to refresh ones
  that already exist.
- **Connectors** are remote MCP servers, https only. See
  `examples/connectors.json`; copy it to `content/connectors.json` to use it.
- **Demo team** roles are `backend`, `frontend`, `fullstack`, `integrations`
  or `agentic`. The activity shown for these people is invented.
