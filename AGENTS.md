# Repository Instructions

## Project Overview

This repository, `shell2mouse`, currently provides the `zsh-mouse` plugin for interactive Zsh.

The primary goal is to enable reliable mouse-based caret positioning within the active Zsh Line Editor (ZLE) command buffer while preserving existing terminal functionality.

The intended user experience is similar to a conventional graphical text input field, combined with normal terminal-wide text selection and navigation.

## Repository Rules

- Use `kirameku` for license and author attribution.
- Preserve the existing MIT license.
- Prefer ASCII forms of punctuation in the README where both full-width and ASCII forms exist. Preserve punctuation inside quotations.
- Write source comments, documentation, and user-facing errors in English.
- Maintain support for Zsh 5.9 or later on macOS and Linux.
- Keep shell-side integration in Zsh and its standard modules.
- Use Python for PTY tests, not as a required shell-side runtime dependency.
- Terminal-side integrations and native helpers may use languages appropriate to their environments.
- Do not modify unrelated user configuration files.

## Current Architecture

The existing implementation is organized as follows:

- `zsh-mouse.plugin.zsh`: interactive shell initialization and module loading.
- `src/config.zsh`: configuration, runtime state, diagnostics, and management commands.
- `src/hooks.zsh`: ZLE hooks, key bindings, terminal mode ownership, and cleanup.
- `src/native.zsh`: native terminal capability selection, prompt marks, and edit state.
- `src/mouse.zsh`: terminal protocol parsing, cursor queries, mouse events, and gestures.
- `src/cursor.zsh`: coordinate-to-buffer mapping and layout validation.
- `src/unicode.zsh`: character width calculations.
- `integrations/terminal-patches/`: Ghostty and Kitty scrollback fixes, Ghostty and Kitty edit-session handling, and native click integrations for WezTerm, Alacritty, iTerm2, and Code - OSS.
- `tests/unit.zsh`: unit tests.
- `tests/test_pty.py`: PTY integration tests.
- `docs/architecture.md`: implementation details.
- `docs/compatibility.md`: terminal compatibility and manual verification.
- `.github/workflows/test.yml`: automated testing on Linux and macOS.

The default backend uses Ghostty and Kitty's OSC 133 prompt-click protocol
without requesting mouse tracking. Patched builds of Kitty, WezTerm,
Alacritty, iTerm2, and Code - OSS have explicit signals for the active ZLE edit. The opt-in SGR backend retains
application mouse reporting for compatibility. All backends use cursor
position reports to map clicks to ZLE offsets.

These mechanisms describe the existing implementation, not permanent architectural requirements.

Update this section and the relevant documentation when the architecture changes.

## Mandatory Requirements

All of the following requirements must be satisfied in supported environments:

- Reliable caret positioning using an ordinary left click.
- No required modifier keys or temporary interaction modes during normal use.
- Preservation of existing terminal and operating system functionality.
- Selection and copying of editable and non-editable terminal text.
- Compatibility with external interactive applications.
- Independence from prompt renderers and shell frameworks.
- Shell input integrity and correct terminal state management.

Do not sacrifice one mandatory requirement merely to simplify another.

## Implementation Freedom

Prefer native implementations when they satisfy the requirements.

The project may replace, extend, intercept, or reimplement existing mouse and selection mechanisms when necessary.

Permitted approaches include:

- ZLE widgets and hooks.
- Standard terminal control sequences.
- Terminal-native shell integration.
- Terminal-specific backends.
- Custom mouse event handling.
- Custom text selection and rendering.
- Clipboard integration.
- Native helper processes.
- Terminal emulator extensions or modifications.
- PTY-based integration.
- Event monitoring, asynchronous processing, and polling.

Do not restrict the project to its current SGR mouse-reporting architecture if that architecture prevents mandatory functionality.

Preserving user-visible functionality is more important than preserving the original internal implementation.

## Caret Positioning

A normal, unmodified primary-button single click within the active editable command region must move the actual shell editing caret to the intended position.

- Update the actual ZLE `CURSOR`, or use an equivalent mechanism that changes the shell editor's real caret position.
- Do not implement visual-only cursor movement.
- Support clicking editable characters and the valid caret position immediately after the buffer.
- Preserve correct behavior in Emacs, Vi insert, and Vi command keymaps.
- Respect the editing constraints of the active keymap.
- Do not alter the command buffer merely to reposition the caret.
- Do not require special commands before each interaction.

A valid click that fails to move the caret in a supported environment must be treated as a bug.

## Editing Boundaries

ZLE is the authoritative source of the shell's active editing state.

Caret positioning must affect only the currently editable command buffer.

Never reposition the shell caret in response to clicks on:

- Prompt and right-prompt text.
- Previously executed commands.
- Standard output and standard error.
- Scrollback.
- Autosuggestion text.
- Previously accepted, non-editable command lines.
- External CLI input prompts.
- REPL sessions.
- Other inactive or non-editable regions.

An external application waiting for standard input must not be treated as an active shell command-line editor.

These editing boundaries must not restrict ordinary terminal text selection.

## Existing Functionality Preservation

Replacing an existing mechanism must not remove its user-visible functionality.

Preserve all applicable existing behavior, including:

- Drag-based text selection.
- Double-click word selection.
- Triple-click selection.
- Selection highlighting.
- Copy and paste.
- Clipboard shortcuts.
- Copy-on-select behavior.
- Rectangular selection.
- Context menus.
- Mouse wheel and trackpad scrolling.
- Scrollback navigation.
- Modifier-key interactions.
- Secondary and middle mouse button actions.
- Existing keyboard shortcuts.
- Terminal-specific mouse behavior.

These lists describe minimum requirements, not exhaustive lists.

Before replacing an existing mechanism, identify the affected functionality and its original interaction semantics.

If native handling becomes unavailable because mouse events are intercepted, provide functionally equivalent behavior through another mechanism.

Do not require a modifier key merely to recover ordinary selection, copying, or scrolling that worked without modifiers before the plugin was enabled.

Existing terminal shortcuts and intentional modifier-based gestures must remain available.

## Terminal-Wide Selection

Text selection and copying must remain available independently of whether the selected text is editable.

Support selection of:

- The active command buffer.
- Prompt and right-prompt text.
- Historical commands.
- Command output.
- Scrollback content.
- External CLI prompts.
- Other displayed terminal text.

Support selection across editable and non-editable boundaries without requiring a mode switch or an additional modifier key.

Maintain a clear distinction between:

1. The actual shell editing caret.
2. The ZLE editable command buffer.
3. The ZLE editing region.
4. The terminal's rendered text and scrollback buffer.
5. The terminal text selection.

A terminal text selection must not modify, delete, or replace the shell command buffer.

A ZLE region is not a substitute for terminal-wide text selection.

## Selection and Clipboard Fidelity

Copied content must correspond to the selected displayed terminal text.

Preserve the applicable terminal behavior for:

- Explicit line breaks and soft-wrapped lines.
- Whitespace and indentation.
- Unicode, combining characters, and wide characters.
- Multiline and rectangular selections.
- Historical output and scrollback.
- Platform-specific clipboard behavior.

Do not substitute command history, raw PTY output, or ZLE `BUFFER` for rendered terminal content unless their equivalence has been established.

If implementing terminal-wide selection independently, ensure access to the actual rendered screen and scrollback state.

Do not modify clipboard contents unless requested by the user or required by an existing enabled clipboard behavior.

## Mouse Gesture Handling

Distinguish between:

- Single clicks.
- Drag gestures.
- Double and triple clicks.
- Modified clicks.
- Secondary and middle button interactions.
- Scroll gestures.

Use native gesture recognition where practical. Custom gesture recognition is permitted.

A valid single click inside the active editable region triggers caret positioning.

Dragging must select text without unintended caret movement.

Do not assume that a mouse event received through an escape sequence can be forwarded back to the terminal's native event handler.

Do not treat the current optional ZLE drag-selection and repeated-click features as replacements for ordinary terminal-wide selection.

## Caret Movement Reliability

Do not silently discard valid clicks merely because of temporary failures in terminal queries, redraws, or state acquisition.

When necessary:

1. Detect the intended mouse gesture.
2. Confirm the active editing session.
3. Acquire and validate the current terminal geometry.
4. Determine the target buffer offset.
5. Apply the caret movement.
6. Verify the resulting caret position where possible.
7. Retry transient failures when the original target remains valid.

Reacquire state after temporary failures.

Use bounded retries and reasonable timeouts.

Never send repeated blind movement commands.

Cancel pending requests when:

- The editing session ends.
- The command buffer changes.
- A newer user interaction supersedes the request.
- The original click target is no longer valid.
- The terminal layout changes in a way that invalidates the original mapping.

Do not move the caret later using stale click coordinates.

## Event Monitoring and Performance

Event monitoring is explicitly permitted.

Monitoring may remain active throughout the relevant ZLE editing session when necessary to detect clicks or maintain reliable state.

After receiving a click, temporary monitoring and polling may continue until the caret movement succeeds, fails safely, or is cancelled.

- Prefer event-driven processing where practical.
- Keep monitoring scoped to the relevant terminal session.
- Do not introduce unnecessary system-wide input monitoring.
- Do not consume, suppress, or modify unrelated keyboard and mouse events.
- Avoid unbounded polling and retries.
- Minimize startup overhead, input latency, flickering, and unnecessary redraws.

Correctness and reliable interaction take precedence over eliminating monitoring overhead.

## Terminal Protocol Safety

When using terminal control sequences:

- Validate protocol frames and numeric fields before processing them.
- Never evaluate terminal responses as shell code.
- Bound the amount of input read and the time spent waiting for responses.
- Preserve unrelated keyboard input in its original order.
- Preserve bracketed paste contents.
- Handle incomplete, malformed, delayed, and unexpected responses safely.
- Avoid confusing cursor position reports with ordinary key sequences.
- Respect existing terminal mode ownership.
- Restore only terminal state owned or modified by the plugin.

Preserve the current protocol parser's safety properties when replacing or extending it.

A transient query failure must not permanently disable an otherwise supported terminal without investigating safe automatic recovery.

## Shell Lifecycle and External Applications

Only enable shell caret positioning while the appropriate ZLE editor is active.

Preserve normal terminal behavior during:

- Command execution.
- External CLI input.
- REPL sessions.
- Shell interruption.
- Shell termination.
- Full-screen interactive programs.

Respect applications that manage their own mouse events, including Vim, Neovim, fzf, and tmux.

Account for applications launched from within ZLE widgets, where the outer editing session may remain active.

Restore temporary terminal state when editing ends, the plugin is disabled, or another application takes control.

Do not overwrite existing hooks, widgets, or key bindings unnecessarily.

## Prompt and Framework Independence

The implementation must not depend on Starship, Powerlevel10k, Oh My Zsh, Prezto, or other third-party prompt tools.

Support the same interaction semantics with:

- Plain Zsh.
- Customized `PROMPT` and `RPROMPT`.
- Multiline prompts.
- Asynchronously redrawn prompts.
- ANSI styling and shell integration sequences.
- Dynamic prompt widths.

Do not rely on hardcoded prompt symbols, fixed prompt widths, or framework-specific internal APIs.

Use actual terminal geometry and standard shell integration mechanisms.

Avoid reevaluating prompt substitutions merely to calculate their display width.

## Coordinate Mapping and Unicode

Maintain accurate mapping between terminal screen cells and ZLE character offsets.

Account for:

- Terminal dimensions and resizing.
- Multiline command buffers.
- Soft wrapping.
- Tabs.
- Wide characters.
- Combining characters.
- Emoji and grapheme clusters.
- Right prompts.
- `POSTDISPLAY` content.
- Secondary prompts and `PREBUFFER`.
- Viewport movement and scrolling.

Do not guess a target offset when the mapping is unreliable.

Improve existing layout limitations where technically possible. Do not consider arbitrary implementation limits permanent requirements.

## Compatibility and Failure Handling

Investigate alternative integration mechanisms when the current implementation cannot satisfy mandatory requirements.

Before declaring an environment unsupported:

- Investigate its native capabilities.
- Investigate compatible terminal-side integration.
- Determine whether monitoring or another backend resolves the limitation.
- Document the specific technical blocker.

If accurate movement is temporarily impossible, preserve shell integrity and existing terminal functionality.

Do not silently fall back to an interaction mode that violates mandatory requirements.

A terminal that requires modifiers for ordinary selection because of plugin-controlled mouse reporting does not satisfy the target interaction requirements.

Document partially supported environments honestly.

## Configuration Compatibility

Preserve existing public commands unless a justified migration is required:

- `zsh-mouse enable`
- `zsh-mouse disable`
- `zsh-mouse toggle`
- `zsh-mouse status`
- `zsh-mouse help`

Preserve or explicitly migrate existing settings:

- `ZSH_MOUSE_ENABLED`
- `ZSH_MOUSE_DRAG_SELECT`
- `ZSH_MOUSE_DOUBLE_CLICK`
- `ZSH_MOUSE_DEBUG`

Configuration options must have actual implemented behavior.

Do not require users to enable optional selection settings merely to restore ordinary terminal functionality.

Document configuration changes and migration procedures.

## Diagnostics

Provide useful diagnostics for failed caret movement.

When debug mode is enabled, make it possible to distinguish:

- Missing mouse events.
- Unsupported terminal capabilities.
- Inactive editing state.
- Terminal mode ownership conflicts.
- Query timeouts and invalid responses.
- Invalid or stale layout information.
- Clicks outside the editable region.
- Target offset calculation failures.
- Caret update and verification failures.
- Retry and cancellation outcomes.

Keep diagnostics out of the normal editor display.

Do not unnecessarily record command buffer contents, clipboard contents, credentials, or unrelated keyboard input.

## Testing

Run the existing test suites after implementation changes:

```sh
zsh -f tests/unit.zsh
python3 -m unittest discover -s tests -v
```

Use a UTF-8 locale. Where necessary, set `LC_ALL=en_US.UTF-8`.

Check Zsh syntax for the entry point, runtime modules, and Zsh tests.

Maintain the Linux and macOS CI coverage.

Add regression tests for bugs and behavior changes.

Verify at least:

- Ordinary left-click caret positioning.
- Clicking immediately after the buffer.
- Repeated and rapid clicks.
- Correct movement after redraws and resizing.
- Recovery from transient query failures.
- Native or equivalent terminal-wide selection.
- Copying non-editable content.
- Cross-region selection.
- Double-click and triple-click selection.
- Existing clipboard, scrolling, and context menu behavior.
- External CLI and REPL input.
- Existing ZLE keymaps and widgets.
- Terminal mode restoration.
- Multiline, wrapped, and Unicode input.
- Plain Zsh and third-party prompt configurations.

PTY tests do not establish real GUI mouse event delivery, native selection behavior, or clipboard correctness.

Record automated test results separately from real GUI terminal verification.

Do not claim that an environment is fully supported based solely on protocol evidence or simulated mouse reports.

## Requirement Priority

Mandatory requirements must be satisfied together:

1. Shell correctness and input integrity.
2. Reliable, modifier-free caret positioning.
3. Preservation of existing terminal functionality.
4. Selection and copying of editable and non-editable text.
5. Compatibility with external applications.
6. Independence from prompt frameworks.

Treat the following as optimization goals:

- Reusing native mechanisms.
- Avoiding custom mouse handling.
- Avoiding polling.
- Minimizing dependencies.
- Minimizing implementation complexity.

Never sacrifice mandatory functionality merely to satisfy an optimization goal.

## Development Workflow

Before modifying the implementation, inspect the relevant source code, tests, and architecture documentation.

When fixing a bug:

1. Identify the actual failing processing stage.
2. Reproduce the failure where practical.
3. Determine the affected functionality.
4. Implement a correction.
5. Add regression tests.
6. Run the relevant test suites.
7. Update documentation and compatibility information.
8. Report remaining limitations and unverified behavior.

Do not stop at documentation changes when the task requires an implementation fix.

Do not weaken requirements merely to make tests pass.

## Definition of Done

An implementation is complete only when:

- Ordinary clicks reliably move the actual shell caret.
- Ordinary terminal text selection remains available.
- Non-editable text can be selected and copied.
- Selection can cross editing boundaries.
- Existing terminal functionality is preserved.
- External applications retain their normal behavior.
- No particular prompt framework is required.
- Temporary monitoring terminates safely.
- Relevant regression tests pass.
- Actual interactive behavior has been verified in supported environments.

Distinguish verified functionality, partial support, and unverified behavior.

Do not present an incomplete implementation as complete.
