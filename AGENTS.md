# Repository instructions

- Use `kirameku` for license and author attribution.
- Prefer ASCII forms of punctuation in the README where both full-width and
  ASCII forms exist. Preserve punctuation inside quotations.
- Write source comments, the README, and user-facing errors in English.
- Keep the runtime in Zsh and its standard modules. Python is for PTY tests.
- Run `zsh -f tests/unit.zsh` and `python3 -m unittest discover -s tests -v`
  after changes. Record GUI terminal verification separately from PTY results.
