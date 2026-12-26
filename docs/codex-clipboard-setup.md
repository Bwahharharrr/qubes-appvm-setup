# Codex selection and local clipboard in a Qubes AppVM

## Request to the receiving agent

Compare this working setup with your qube. I want a plain left-button drag over an assistant reply to show Codex's character count and copy the selected text into my local clipboard as soon as I release the button. Preserve existing terminal, scrolling, keyboard, voice and privacy settings. Diagnose the selection handler first. Only add the X11 helper if clipboard delivery needs it. Do not send data between qubes or display live clipboard contents.

## Identify which layer handles the mouse

The source VM runs Codex CLI 0.180.0 full screen in tmux 3.5a in XFCE Terminal on X11. Codex receives ordinary drags in the active pane. It counts the selected characters and displays the copy feedback. The helper below has no character-count display. A Shift-drag may select through the terminal itself. tmux copy mode can take over selection too. Either can copy without a Codex count.

From a second terminal, check the target pane while Codex is running. Inspect settings without dumping clipboard text.

```bash
codex --version
tmux -V
tmux list-panes -a -F '#{pane_id} #{pane_current_command} alternate=#{alternate_on} mouse=#{mouse_any_flag} mode=#{pane_in_mode}'
tmux show-options -gv mouse
tmux list-keys -T root MouseDrag1Pane
tmux show-options -sv set-clipboard
tmux show-options -sv copy-command
tmux show-hooks -g after-load-buffer
tmux show-environment DISPLAY
```

The reference Codex pane reports alternate=1, mouse=1, mode=0. tmux mouse is on, set-clipboard is external, and the normal MouseDrag1Pane binding uses send-keys -M when the application requests mouse input. Check for custom bindings that always enter copy mode. Compare the launch command, especially --no-alt-screen, and the installed Codex version.

The reference leaves copy_on_select at its default auto. In a compatible build you can make it explicit in the existing [tui] table of ~/.codex/config.toml. Keep the other keys and avoid a duplicate table. Test in a new Codex session without terminating existing work.

```toml
[tui]
copy_on_select = "always"
```

[Codex 0.180.0 settings](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/config.schema.json#L5871-L5883) · [Codex selection feedback](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/tui/src/transcript_view/selection.rs) · [tmux forwarding](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/tui/src/terminal_capabilities/tmux_clipboard.rs)

## Check the clipboard separately

Use harmless sample text. Select exactly ABCDE in an assistant reply without Shift, then release. Look for a five-character copy confirmation. Paste in a local text editor with Ctrl+V. Check Ctrl+Shift+V in XFCE Terminal and middle-click in an X11 text editor separately. Avoid pasting commands into a live shell.

If the count appears but pasting fails, check the display, terminal and tmux clipboard forwarding. Codex can write natively and also forward copies through tmux. The following fallback serves local CLIPBOARD and PRIMARY using GTK. It handles tmux copy-mode selections and explicit unnamed tmux clipboard writes from stdin with -w. It skips routine named load-buffer writes, including local voice drafts. Do not replace it with a hook that copies every tmux buffer.

Verify X11, DISPLAY, the local Python 3 gi bindings for GTK 3, the tmux executable path, and support for the hook and copy-command. This is specific to local X11. Adapt for another display system. Back up the current files before merging. Preserve unrelated hooks and use a free hook index if 72 is occupied. The optional recovery binding here is prefix then uppercase Y. Keep any existing binding if there is a conflict.

Save the Python block at ~/.local/libexec/tmux-x11-copy with permissions 700. Adapt the absolute paths if needed. Merge the tmux fragment into the active tmux config, syntax-check it with tmux source-file -n, and load the fragment. Repeat the separate character count and paste tests. No clipboard manager or cross-qube shortcut is required by this helper.

## Reference tmux fragment

```tmux
# Let two-finger scrolling move through tmux's pane history.
set -g mouse on

# Send tmux copy-mode selections and explicit clipboard writes from Codex
# (tmux load-buffer -w -) to the two local X11 selections. Keep ordinary
# tmux buffers private. No Qubes inter-qube clipboard shortcuts are sent.
set -s copy-command '/home/user/.local/libexec/tmux-x11-copy'
set-hook -g after-load-buffer[72] {
    if-shell -F '#{&&:#{hook_flag_w},#{&&:#{==:#{hook_flag_b},},#{==:#{hook_argument_0},-}}}' {
        run-shell -b '/usr/bin/tmux save-buffer -b #{q:buffer_name} - | /home/user/.local/libexec/tmux-x11-copy'
    }
}

# Prefix then Shift+Y recovers the most recent text after a stray blank drag.
bind-key Y run-shell -b '/home/user/.local/libexec/tmux-x11-copy --recover'
```

## Reference helper

```python
#!/usr/bin/python3 -I
"""Own this qube's two X11 text selections while they are in use."""
import os
import sys


def recall():
    """Re-copy the last tmux selection, skipping one accidental blank drag."""
    import re
    import subprocess

    def tmux(*args):
        return subprocess.check_output(["/usr/bin/tmux", *args], stderr=subprocess.DEVNULL)

    try:
        names = tmux("list-buffers", "-F", "#{buffer_name}").splitlines()
        for name in names[:2]:
            # Stop at an explicitly named buffer. Do not search old history.
            if not re.fullmatch(rb"buffer[0-9]+", name):
                break
            data = tmux("save-buffer", "-b", name, "-")
            if data.strip():
                return data
    except subprocess.CalledProcessError:
        pass
    return b""


def notify(message):
    import subprocess
    subprocess.run(["/usr/bin/tmux", "display-message", message], check=False)


def main():
    if not os.environ.get("DISPLAY"):
        return
    recovering = sys.argv[1:] == ["--recover"]
    data = recall() if recovering else sys.stdin.buffer.read()
    if not data or b"\0" in data:
        if recovering:
            notify("No recent tmux text selection to recover")
        return
    try:
        value = data.decode("utf-8")
    except UnicodeDecodeError:
        if recovering:
            notify("The last tmux selection is not UTF-8 text")
        return

    # The tmux job may finish immediately. X11 needs a live selection owner.
    if os.fork():
        return
    os.setsid()
    with open(os.devnull, "r+b") as sink:
        for fd in (0, 1, 2):
            os.dup2(sink.fileno(), fd)
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GLib, Gtk

    if not Gtk.init_check([])[0]:
        return
    atoms = (Gdk.SELECTION_CLIPBOARD, Gdk.SELECTION_PRIMARY)
    selections = [Gtk.Clipboard.get(atom) for atom in atoms]

    def check_ownership():
        owners = (Gdk.selection_owner_get(a) for a in atoms)
        if not any(w and w.get_window_type() != Gdk.WindowType.FOREIGN for w in owners):
            Gtk.main_quit()
        return GLib.SOURCE_REMOVE

    for selection in selections:
        selection.connect("owner-change", lambda *_: GLib.idle_add(check_ownership))
        selection.set_text(value, -1)
    Gdk.Display.get_default().sync()
    if recovering:
        notify("Recovered tmux selection to the local clipboard")
    GLib.idle_add(check_ownership)
    Gtk.main()


if __name__ == "__main__":
    main()
```
