# Startup and recovery

## What opens

The graphical Qubes session reads the user's XDG autostart directory. `~/.config/autostart/tmux.desktop` runs `~/.local/bin/qubes-terminal`, which starts XFCE Terminal at the saved text zoom and calls `~/.local/bin/qubes-workspace`. The first launch on a fresh VM creates `main` with one pane. A Bash startup file runs Codex in the configured starting directory. Exiting Codex returns to a shell. Prefix shortcuts use the user's configured prefix, typically Ctrl+B.

### Codex tab names

Type `/rename Travel plans` in Codex and press Enter. The numbered tmux tab follows the chat name. Ctrl+B then comma still changes only the tab. An existing manual label survives a restart and changes to the chat name on the next Codex rename.

The workspace saver checks for changes to the local Codex name index (`session_index.jsonl` under `CODEX_HOME`, normally `~/.codex`). It uses the full name from the newest entry, even if the pane title abbreviates it. It keeps the pane title intact for F8. A synced label is saved in the same private snapshot as other window names.

Each window has one label. In a split window, rename the chat in the focused Codex pane. The saver checks the final thread ID in the pane title and accepts a unique abbreviated ID. An ambiguous ID always blocks a rename.

An older pane may still show just the chat and project names. In that case the saver checks the exact UUID from the foreground `codex resume` command and waits up to three seconds for the pane title to match the new chat name. A manual tab rename during that wait wins. No chat messages are read.

Use a printable name of up to 128 characters. If nothing changes, check `~/.local/bin/qubes-workspace status`, then run `/title activity thread-name project-name thread-id` in Codex and repeat `/rename`. This also covers panes without a resume UUID or with truncated names.

### Text zoom

Use the usual XFCE controls, including Ctrl+Plus, Ctrl+Minus and Ctrl+0.
The last detected change in an attached XFCE window wins. The startup launcher
passes the saved level to XFCE with `--zoom`. To open another terminal at that
level from the desktop, run `~/.local/bin/qubes-terminal`. An ordinary XFCE
launch uses its normal default and joining the session preserves the saved value.

The `client-attached[72]` hook starts a helper for each XFCE client on X11.
It compares the terminal grid with the window dimensions and VTE font metrics
every 200 ms. It reads no keys or terminal text. Give a new window a few
seconds to initialize. After zooming, allow a moment before closing it.
Unrecognized grid sizes are ignored. Very small windows, custom per-window
fonts and changes to the base font or DPI while running can prevent accurate
detection. Reopen the terminal after changing font preferences.

Check `cat ~/.local/state/qubes-vm-setup/terminal-zoom` for the saved level
from -7 through 7. Zero restores normal size. Missing or invalid state uses
the default. This preference is independent of tmux pane zoom (prefix Z).

An ordinary interactive Bash terminal sources `~/.bashrc.d/tmux.bash`. The hook joins `main` when stdin and stdout are terminals. A process inside tmux, a noninteractive Bash command, `bash -ic`, a dumb terminal or a shell started with `QUBES_NO_TMUX=1` skips it. To open a maintenance terminal from an application launcher use the following command.

```bash
env QUBES_NO_TMUX=1 xfce4-terminal --disable-server
```

The workspace launcher serialises competing opens. If `main` exists, it attaches to the live session without moving the active pane. It starts the saver as a tmux background job with a lock to prevent duplicates. This stays local to the AppVM. Nothing modifies dom0 or starts a VM that is powered off.

## Saving and restoring

The saver checks the default tmux server’s `main` session roughly every ten seconds. It writes a snapshot atomically when the layout changes. A timestamp records the last successful check. While a temporary F8 panel is visible, both automatic and manual saves keep the previous snapshot. Finish or discard the recording to resume layout updates. Use the following before a planned shutdown.

```bash
"$HOME/.local/bin/qubes-workspace" save
"$HOME/.local/bin/qubes-workspace" status
```

On a cold start, the launcher builds a temporary session and restores its windows and directories, then renames it to `main`. It restores window indices, manual names, splits, zoom and focus. A terminal of a different size can reflow the layout. With no usable snapshot it starts a new workspace. Shells replace programs other than Codex. Save open edits before shutting down, even if a snapshot exists.

For a running Codex pane the saver checks the foreground process for a `codex resume` UUID. For a plain Codex invocation, it checks local loaded chat metadata without requesting turns. A unique chat and pane sharing the same project directory can be matched. It ignores ephemeral and child chats. The first pane in a new workspace opens Codex. On subsequent launches previously open Codex panes use `codex resume UUID` or `codex resume` for the picker if no clear ID is available. The source profile does not add prompt text, bypass approvals or grant project trust. An archived or missing thread may require manual selection. See [Codex CLI reference](https://developers.openai.com/codex/cli/reference/).

## Where files live

| File or directory under home | Purpose |
| --- | --- |
| `.config/autostart/tmux.desktop` | XFCE Terminal launcher |
| `.bashrc.d/tmux.bash` | Interactive terminal attachment |
| `.tmux.conf` or existing `.config/tmux/tmux.conf` | Sources the managed fragment |
| `.config/qubes-vm-setup/tmux.conf` | Mouse, copy-command, hook 72, recovery key and voice binding |
| `.config/qubes-vm-setup/codex.bash` | Starts Codex in an interactive shell with job control |
| `.config/qubes-vm-setup/settings.json` | Per-VM binary paths, starting directory and mic |
| `.local/bin/qubes-workspace` | Attachment, snapshot and restore commands |
| `.local/libexec/tmux-x11-copy` | Local GTK selection owner |
| `.local/opt/codex-dictation/direct/` | Voice helper, F8 config and private Python library |
| `.local/state/qubes-vm-setup/` | Local `session.json`, locks, saver health and configuration backups |

The snapshot is user-readable only. It includes local paths, manual window names and thread identifiers. Keep these files separate from the Git checkout. This setup cannot restore an unsaved process or recover another qube’s private Codex history.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No terminal at startup | Check that the desktop file exists, run `desktop-file-validate ~/.config/autostart/tmux.desktop` and try its Exec command from a terminal outside tmux. Inspect the graphical session's XDG autostart settings. |
| Additional terminal opens a plain shell | Check that the terminal runs Bash, that the shell actually sources the hook and that `TMUX` or `QUBES_NO_TMUX` is not set in its environment. |
| Wrong session | Use `tmux list-sessions`. The managed name is `main` on the default socket. Other named sessions stay independent. |
| Saved layout is stale | Wait for startup to finish. Run `~/.local/bin/qubes-workspace status`. If `main` exists and saving has stopped, run `~/.local/bin/qubes-workspace save` then `~/.local/bin/qubes-workspace arm`. Look at `watch.error` for the last error type. |
| Codex closed or a different project appeared | Verify the chosen working directory and sign-in. From the relevant directory run `codex resume` to pick the right chat. Reopen it using `codex resume UUID` for an explicit match. |
| Scroll or copy feels wrong | Run `tmux show-options -gv mouse` and check the active pane with `tmux list-panes -F '#{pane_current_command} #{mouse_any_flag} #{pane_in_mode}'`. See the [clipboard guide](codex-clipboard-setup.md). |
| F8 does nothing | Try Fn+F8. Verify the foreground process is Codex, leave copy mode and check `tmux list-keys -T root F8`. Check the [voice guide](codex-direct-voice-setup.md) for microphone and chat capability checks. |

For a deliberate reset, leave `main` intact until work has been saved. After all clients and the session are closed, use a maintenance shell to move only `session.json` to a private backup outside the checkout. The next launch will use the configured starting directory.
