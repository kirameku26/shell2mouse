# Compatibility

The PTY suite has been run with Zsh 5.9 on macOS arm64, macOS x86_64
under Rosetta, and Alpine Linux aarch64 in QEMU. A separate smoke test
using xterm.js headless 6.0.0 exercised mouse mode negotiation,
recovery from a missed ownership reply and cursor report, Unicode and
multiline cursor mapping, resize, and teardown. It injected
mouse reports at the PTY boundary. GUI click delivery and terminal
settings still need verification for the applications below.

Cursor queries require the terminal to report its DEC origin and
left-right margin modes. The widget skips clicks while either mode is
active or its status is unavailable. This avoids using scroll-region
coordinates or horizontal margins with a full-screen cell map. A
separate PTY smoke test using the Ghostty 1.4.0 VT library verified
that a relative cursor report leaves the caret in place and an
absolute report works again after origin mode is reset.
The same library also verified actual ZLE insertion on both sides of
escaped joiner and keycap components with injected mouse reports.

The PTY tests cover probing a complex layout with synchronized output when
available and with temporary cursor hiding when cursor visibility can be
queried. GUI terminals that report neither capability can still briefly show
the probe position when a second sample is needed. The tests also verify
that a click on a known logical line or in the empty cells after it uses
only the current caret report when both capabilities go unanswered. The
same holds for a click before the caret on an unwrapped first line with
wide characters when its starting column can be established. The
PTY suite checks protocol state and cannot verify what a GUI renderer
presents between terminal writes.

Separate PTY tests exercise ZLE's single-line viewport. They cover clicks
on visible ASCII, Japanese characters, and escaped newlines, rejection of
the continuation markers and previous output, and automatic single-line
mode in a two-row terminal or without the cursor-up termcap capability.
A headless xterm.js 6.0.0 test with a live ZLE verified actual insertion
in the horizontally scrolled ASCII and fully visible Japanese cases.

The PTY suite also covers ZLE's vertically scrolled viewport in a six-row
terminal. It checks insertion into soft-wrapped ASCII and explicit multiline
Japanese, the visible final caret, and rejection of continuation rows even
when `PREDISPLAY` wraps above the buffer. A headless xterm.js 6.1.0-beta.337
run with live ZLE checked the rendered grid, both continuation markers, and
actual insertion with injected click reports.
Further PTY tests cover Japanese soft wraps without newlines, wide-glyph
wrap padding, and rejection of ambiguous wrap layouts. With live ZLE and
xterm.js headless, a click on the second cell of a wide glyph inserted at
that glyph. The xterm.js and Alacritty VT models both reproduced an extra
terminal scroll in a six-row case where ZLE displayed the trailing
continuation marker over a wide layout. The click guard leaves the caret
unchanged in that case.

## Terminal emulators

The default backend uses native prompt clicks on direct Ghostty 1.3+
and Kitty sessions. The WezTerm, Alacritty, iTerm2, and Code - OSS source patches add
native click paths for direct local sessions.
It leaves terminal selection, copying, and other
gestures with the terminal. PTY tests cover prompt markers, actual ZLE
offsets, delayed responses, one same-edit retry, cancellation on resize
or newer input, and cleanup. PTY regressions cover recovery on a new
click in the same edit after both initial position probes fail, including
late frames, interleaved keys, and persistent timeouts. Separate runs
connected live ZLE to the xterm.js 6.1.0-beta.337 and Alacritty 0.17.0 VT
models and withheld their actual replies until the recovery query.
A PTY smoke test also sourced Ghostty 1.4.0's
bundled Zsh integration and checked that its existing prompt hints remained
present alongside the plugin's click marker. A separate smoke test with
Kitty 0.51.1's bundled Zsh script verified that its command metadata
survived prompt hook reordering across edits.
GUI selection across prompt and output, the clipboard, contextual menus,
and differences between prompt renderers still require interactive
verification. Unpatched Ghostty 1.4.0 and Kitty 0.51.1 report clicks using
viewport rows. Since cursor position replies use active-screen rows, a
click can map to the wrong row when scrollback and the prompt are both
visible. The optional patches and their regression tests are documented
with the [terminal source patches](../integrations/terminal-patches/README.md).
Ghostty's VT tests exercise the patched absolute-click filter for
modified presses and releases, drags, and application mouse reporting.
The same tests verify the text returned by native word and line selections
and that their releases are ineligible for prompt clicks. A one-shot
timer delays a single click until the native multi-click interval ends.
The first click of a repeated gesture is cancelled when the next press
arrives before delivery.
The patched Ghostty VT also distinguishes a prompt row marker from
an open input session. OSC 133 close markers stop absolute clicks
on the same row, and a new prompt must opt in to resume delivery.
The shell-side test verifies disable, re-enable, and exit from a widget.

With the default Zsh prompt and with Starship 1.27.0, a headless Ghostty
1.4.0 test used the VT library to extract selected text across command
output, the prompt, and the edit. It checked that a paste queued after
a click inserted that text at the current caret without another query.
The PTY suite covers a paste longer than the query read limit and a late
prompt hook that replaces the prompt before ZLE starts.

Other terminals, including stock WezTerm, Alacritty, iTerm2, and VS Code builds,
retain native selection under `auto`. The following
table also describes the legacy opt-in `sgr`
backend. That backend needs tracking modes 1000 and 1006, mode replies
(DECRPM), and cursor position reports (CPR). PTY regressions cover
same-edit cursor query recovery, bounded ownership probing, and stale
replies arriving before a new ownership check. The legacy backend's
bypass modifiers mean it provides partial compatibility.

| Terminal | Protocol evidence and configuration | GUI verification |
| --- | --- | --- |
| Ghostty | For the native backend, leave `cursor-click-to-move` enabled. The optional 1.4.0 source patch filters modified absolute clicks and corrects scrollback coordinates. The legacy backend uses application mouse reporting. [Native prompt clicks](https://ghostty.org/docs/install/release-notes/1-3-0#click-to-move-cursor-in-shell-prompts) · [Configuration](https://ghostty.org/docs/config/reference#cursor-click-to-move) | VT tests passed. Patched GUI build and verification pending. |
| iTerm2 | The [3.7.9 source patch](../integrations/terminal-patches/README.md#iterm2) adds a local-session click path. Stock iTerm2 offers its own Option-click cursor action. With the legacy SGR backend, Option bypasses reporting for native selection. [Pointer settings](https://iterm2.com/3.6/documentation-one-page.html#pointer) · [Protocol](https://iterm2.com/feature-reporting/) | Shell-side PTY tests passed. Patched application build and GUI verification pending. |
| WezTerm | The [source patch](../integrations/terminal-patches/README.md#wezterm) forwards eligible default left clicks from local panes. The stock Lua mouse callback exposes button and streak data. The legacy backend uses SGR tracking, and Shift bypasses reporting by default. [Current event API](https://wezterm.org/config/lua/window/current_event.html) · [Mouse configuration](https://wezterm.org/config/mouse.html) | Pending |
| Kitty | The native backend uses `TERM=xterm-kitty`, a local `KITTY_WINDOW_ID`, and the default ungrabbed left-click prompt action. Kitty 0.39 and newer source versions implement prompt-click events. The [0.51.1 source patch](../integrations/terminal-patches/README.md#ghostty-and-kitty) also stops click delivery when ZLE exits or the plugin is disabled, independently of command markers. [Native protocol](https://sw.kovidgoyal.net/kitty/shell-integration/#notes-for-shell-developers) · [Mouse mappings](https://sw.kovidgoyal.net/kitty/conf/#opt-kitty.mouse_map) | Pending |
| Alacritty | The [0.17.0 source patch](../integrations/terminal-patches/README.md#alacritty) forwards eligible physical left clicks in local sessions after recognizing single clicks. The legacy backend uses SGR tracking, and Shift suppresses mouse reporting. [0.17.0 release](https://github.com/alacritty/alacritty/releases/tag/v0.17.0) · [Mouse configuration](https://alacritty.org/config-alacritty.html) | Partial. The earlier macOS arm64 build passed click-to-insert and cross-region drag highlighting. The updated multi-click handling has Rust and PTY coverage. |
| macOS Terminal | Apple documents application mouse reporting. The required SGR encoding and mode replies are unconfirmed. The plugin stays inactive if its probe fails. [Apple Terminal guide](https://support.apple.com/guide/terminal/turn-on-mouse-reporting-trmlc69728a5/mac) | Pending |
| VS Code Integrated Terminal | The [1.149.0 Code - OSS source patch](../integrations/terminal-patches/README.md#code---oss) adds a local click path for macOS and Linux. In stock builds, the legacy opt-in backend uses xterm.js tracking and queries. Alt forces selection on Linux and Windows. On macOS, `terminal.integrated.macOptionClickForcesSelection` enables the Option bypass. [xterm.js control sequences](https://xtermjs.org/docs/api/vtfeatures/) · [VS Code selection](https://code.visualstudio.com/docs/terminal/basics#_mouse-events) | Shell-side PTY and headless xterm.js checks passed with simulated input. Full patched build and GUI verification pending. |
| Windows Terminal via WSL | Windows Terminal documents WSL mouse reporting, and its VT adapter implements replies for 1000 and 1006. The complete WSL/ConPTY route still needs a test. Shift selects terminal text. [Mode handling](https://github.com/microsoft/terminal/blob/main/src/terminal/adapter/adaptDispatch.cpp) · [Microsoft selection guide](https://learn.microsoft.com/en-us/windows/terminal/selection) | Pending |

## Zsh integrations

| Integration | Behavior or setup |
| --- | --- |
| Starship and Powerlevel10k | ZLE samples the displayed prompt, so prompt substitution and ANSI styling can be handled without evaluating the prompt again. Run the async redraw and resize checks with the theme enabled. |
| Oh My Zsh | The repository uses the standard `zsh-mouse.plugin.zsh` layout. Existing hooks and reserved key sequences can be checked using the PTY tests and a real profile. |
| zsh-autosuggestions | Suggestion text in `POSTDISPLAY` stays outside the editable region. The PTY suite covers clicks next to a wrapped Japanese suggestion and on its padding. |
| zsh-syntax-highlighting | The widget leaves highlighting to the existing ZLE redraw lifecycle. Load the highlighter according to its own installation instructions. |
| Vim, Neovim, and fzf from a command line | ZLE releases the modes before command execution, so the program can choose its own mouse settings. |
| fzf or another interactive program from a ZLE widget | Use `zsh-mouse-run-widget` to end the edit's mouse session while the program runs and restore it on return. This also covers inline programs on the main screen. |
| tmux | tmux needs to answer the private mode queries and pass SGR cell coordinates to the pane. Current source implements reporting 1000/1002/1006. Older versions can leave zsh-mouse inactive. tmux's own mouse bindings can intercept pane events. [Mode handling](https://github.com/tmux/tmux/blob/master/input.c) · [Mouse forwarding](https://github.com/tmux/tmux/blob/master/input-keys.c) |
| Emacs and Vi | PTY tests cover Emacs, Vi insert, and Vi command mode. Use the keyboard in transient menus and operator-pending states. |

A headless xterm.js 6.0.0 test with zsh-autosuggestions v0.7.1 exercised
a history suggestion beginning with a wide character at a wrap boundary.
Insertion after a click used the expected `BUFFER` offset. A separate
run confirmed that a right prompt remains outside the editable region
when a tab wraps on the same row.

The following optional wrapper assumes fzf installed `fzf-history-widget`.
Bind the wrapper in the keymap where you use that widget.

```zsh
mouse-safe-fzf-history() {
    zsh-mouse-run-widget fzf-history-widget
}
zle -N mouse-safe-fzf-history
bindkey '^R' mouse-safe-fzf-history
```

## Manual verification

1. Open the terminal in a fresh session and run `zsh -df`. Record the OS,
   terminal version, `zsh --version`, and whether tmux is involved.
2. Leave Ghostty's `cursor-click-to-move` or Kitty's default ungrabbed
   left-click prompt action enabled. For patched WezTerm and Alacritty,
   keep the default unmodified left mouse bindings. Set a UTF-8 locale, then source
   `zsh-mouse.plugin.zsh` and run `zsh-mouse status`.
   For separate legacy testing, set `ZSH_MOUSE_BACKEND=sgr` before loading
   and enable `ZSH_MOUSE_DRAG_SELECT` and `ZSH_MOUSE_DOUBLE_CLICK`.
3. Type `print -r -- abcdef`, click before `c`, then type `X`.
   The edit should read `abXcdef` after the command prefix. Repeat
   with arrow keys and with Emacs or Vi mode. Use Ctrl+C to clear the
   test buffer.
4. Set `PROMPT=$'header\n%F{cyan}mouse>%f '` and `RPROMPT='right'`.
   Enable `setopt combiningchars` and paste multiple editable lines
   containing Japanese, `e` followed by U+0301, a standalone emoji,
   and a literal tab. Click each line, both cells of a Japanese
   character, and a tab cell. Verify clicks on the prompt, suggestion
   text, and off-buffer cells leave the cursor in place. Narrow the
   window to force wraps and repeat after resizing.
   With the caret on the second line, repeatedly click different cells
   on that line and check for a momentary jump to the first line.
5. In the native backend, drag across output, prompt text, and the editable
   buffer without a modifier. Copy and paste into a scratch editor and
   compare the displayed text, including tabs, line breaks, and wrapping.
   Try double-click word selection, triple-click line selection, rectangular
   selection, scrolling, copy-on-select, and context-menu copy. Confirm
   that starting a drag leaves the next edit at the previous caret position.
   With patched Ghostty, try a Shift-click with no selection and check
   that it does not move the shell caret. Repeat with Shift held only
   on press and then only on release. With a selection, check that
   Shift-click still extends it according to the terminal's settings.
   Double- and triple-click editable text, then wait for longer than
   the configured click interval. Check that the selection remains and
   the editing caret has not moved. Check that a separate single click
   moves the caret after the interval, and that a key or resize during
   the interval cancels the pending move.
   In the legacy backend, verify the terminal's mouse-reporting bypass.
6. Run `zsh-mouse disable`, select terminal text normally, and run
   `zsh-mouse enable` to resume. Check Ctrl+C and plain shell exit.
   With patched Ghostty, also disable from a ZLE widget and click the
   current row before submitting the line. The caret should stay in
   place. A pending click should be dropped if ZLE closes first.
   Run Vim, Neovim, or fzf as a command with its own mouse mode, then
   confirm click-to-move resumes at the next ZLE prompt.
7. Repeat with the theme, ZLE plugins, or tmux enabled individually.
   Test a theme's prompt update while the edit buffer is displayed.
   Record unsupported gestures or intercepted events with the
   terminal version and modifier settings.
8. For the patched native builds, print enough output to create scrollback,
   then paste a multiline edit long enough to stay partly visible when
   scrolled up. Scroll up a few rows. Click within the visible edit and
   check that typing inserts at the clicked character. Click several
   visible history rows and check that the caret stays in place. Repeat
   after scrolling back down and after resizing. Drag and copy across the
   visible boundary, and confirm the copied text and unchanged edit.
9. Return to the active screen and make the window about six rows high.
   Paste a long soft-wrapped ASCII edit until ZLE shows `>....` above the
   visible text. Click partway through a visible row and type a test
   character. Move to the beginning with the keyboard and repeat while
   `<....` is visible at the bottom. Check that clicking either marker
   leaves the caret in place. Repeat with a multiline Japanese edit.
10. In the six-row window, paste a long single line mixing Japanese and
    ASCII. Leave the caret at the end and click both cells of a Japanese
    character on a visible row. Verify insertion at the same offset and
    no movement when clicking padding at a wrap. Move to the start with
    the keyboard and verify the caret stays in place if ZLE clips the
    wide-character line at the bottom.
