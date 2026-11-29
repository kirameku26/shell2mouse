# zsh-mouse

Click an editable character in your terminal to place the Zsh Line Editor
(ZLE) cursor before it. zsh-mouse runs in interactive Zsh on macOS and Linux
using standard Zsh modules. It requires Zsh 5.9 or later and a terminal that
reports its mouse modes and supports SGR cell-coordinate mouse events.

## Install

Keep `zsh-mouse.plugin.zsh` and its `src/` directory together. Add the
following to your `.zshrc` after your prompt and keymap configuration.

```zsh
source /path/to/zsh-mouse/zsh-mouse.plugin.zsh
```

With Oh My Zsh, put the checkout in
`${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/zsh-mouse` and add
`zsh-mouse` to your existing `plugins` array. With other plugin managers,
select `zsh-mouse.plugin.zsh` as the entry point.

## Use

- Left-click a character to put the cursor before it. Both cells of a
  double-width character go to the same offset.
- Click the caret cell immediately after the buffer to move to the end.
  Clicks in the prompt, right prompt, suggestion text, or scrollback are
  outside the editable buffer.
- Shift-click extends the region if the terminal forwards the Shift
  modifier. Drag selection and repeated-click selection are optional.
- In Vi command mode, clicks move the cursor within the rules of that
  keymap. Selection gestures are available in Emacs and Vi insert mode.

Set any overrides before sourcing the plugin. The following example
enables all selection gestures and leaves debug diagnostics off.

```zsh
ZSH_MOUSE_ENABLED=true
ZSH_MOUSE_DRAG_SELECT=true
ZSH_MOUSE_DOUBLE_CLICK=true
ZSH_MOUSE_DEBUG=false
```

| Setting | Default | Effect |
| --- | --- | --- |
| `ZSH_MOUSE_ENABLED` | `true` | Requests mouse reporting while ZLE reads a command. |
| `ZSH_MOUSE_DRAG_SELECT` | `false` | Extends the region while the left button is held when mode 1002 is available. |
| `ZSH_MOUSE_DOUBLE_CLICK` | `false` | Selects a word on a double-click or the logical input line on a triple-click. |
| `ZSH_MOUSE_DEBUG` | `false` | Includes the latest diagnostic in `zsh-mouse status`. |

```zsh
zsh-mouse enable
zsh-mouse disable
zsh-mouse toggle
zsh-mouse status
zsh-mouse help
```

`enable` retries terminal detection after a failed probe. `disable` also
works from a ZLE widget and relinquishes the terminal modes immediately.
At a shell prompt, `status` reports the most recent terminal state since
the line editor has already stopped by the time the command runs.

## Terminal selection and display limits

Use your terminal's mouse-reporting bypass modifier to select text or use
mouse actions such as scrolling through history. This is commonly Shift,
while VS Code commonly uses Alt or Option. If Shift bypasses reporting,
Shift-click cannot extend the ZLE region. `zsh-mouse disable` returns mouse
interaction to the terminal for the session.

ASCII, Japanese and other wide characters, tabs, explicit newlines, soft
wraps, and common standalone emoji are supported when Zsh and the terminal
agree on cell widths. Use a UTF-8 locale. With Zsh's `combiningchars` option
enabled, attached combining marks share the base character's cell. For
multi-code-point emoji that can be shaped differently by Zsh and the
terminal (such as ZWJ emoji and flags), clicks are skipped in that buffer.
Other cases that can make the layout unavailable include buffers that
scroll inside ZLE, terminal width-policy differences, and custom prompts
that move the cursor independently of ZLE.

See the [compatibility matrix and manual checks](docs/compatibility.md) for
terminal-specific details and [architecture](docs/architecture.md) for
the protocol and layout rules.

## Tests

Run these from the checkout. The PTY suite uses Python 3.9 or later and
the standard library. Python is a test dependency.

```sh
LC_ALL=en_US.UTF-8 zsh -f tests/unit.zsh
python3 -m unittest discover -s tests -v
```

[MIT License](LICENSE) (c) 2026 kirameku.
