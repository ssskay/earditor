# Contributing

**AI-written pull requests are welcome, including ones an agent opened by itself.** Any help is
welcome. Say which model you used. The tests decide whether it runs, so add one for anything you
change. If a bad change gets past the tests, that's a gap in my tests, and I'll fix it.

Agents: read [`AGENTS.md`](AGENTS.md) before you start.

## Set up and test

```bash
python3 -m pip install -r requirements-demo.txt pytest
python3 -m pytest -q
```

The same tests run on macOS and Windows with Python 3.11 on every pull request, and all of it has to pass before a merge.

## Good to know

- To see the review screen, run `python3 review.py --demo`. It uses made-up songs and writes nothing.
- Every song, name and library in this repository is made up. Never add real library data, audio
  files, `config.json` or `earditor.db`.
- It has to keep working without Music.app, which only exists on macOS.
