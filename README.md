# ![Qubes AppVM setup — tmux, Codex and F8 voice](docs/images/orcas.jpg)

Open XFCE Terminal in your Qubes AppVM and start working in Codex with a saved tmux layout, touchpad scrolling and clipboard integration inside the qube.

[Quick start for Qubes](#quick-start-for-qubes) · [F8 on macOS](docs/macos.md) · [SSH setup](docs/ssh-audio.md) · [Keyboard shortcuts](#daily-use)

![A split terminal with a restore arrow, a voice waveform and a laptop connected to a remote qube](docs/images/features.svg)

**[Workspace](#what-survives)** · Reopen a terminal to rejoin the live session. After a shutdown, restore your panes, working directories and identifiable Codex chats from a local snapshot.

**[F8 voice](#daily-use)** · Record below the chat while you scroll or switch tabs. The microphone stays on while you’re away. Return to review the clip, then discard it or send audio or text.

**[SSH audio](docs/ssh-audio.md)** · Install on both ends and run `f8-ssh user@host`. Record and listen on your own computer while working in remote Codex. Ordinary `ssh` stays unchanged.

## Quick start for Qubes

Work as the regular user inside the target AppVM. Use the qube's own GitHub authentication to clone the private repository.

```bash
git clone git@github.com:Bwahharharrr/qubes-appvm-setup.git "$HOME/qubes-vm-setup"
cd "$HOME/qubes-vm-setup"
./setup install --install-codex
./setup check
```

`--install-codex` uses the [official Codex installer](https://developers.openai.com/codex/cli/) only if the CLI is missing. Omit the flag for an existing install. The recorder installs a pinned Python dependency under the user's home. The installer runs no system package manager. See [prerequisites](docs/installation.md) if a check fails. To inspect before applying, run `./setup doctor` and `./setup install --dry-run`.

If the VM already uses local Whisper dictation, [remove the old integration](docs/installation.md#retiring-local-whisper-dictation) before installing. Keep F8 for the voice recorder and leave F9 free of dictation.

To start in a particular project on first launch, add `--start-dir "$HOME/path/to/project"` to the install command. The directory must exist. The default is home. For a clean VM with no GitHub access, [transfer the working tree](docs/installation.md#copy-without-github-access) instead of copying an SSH key.

**Start now** by opening XFCE Terminal or running `"$HOME/.local/bin/qubes-workspace"` in an interactive shell outside tmux. Sign in to Codex in the target qube and review its workspace trust prompt. Use the Qubes device menu to allow the microphone when wanted. On future graphical starts, the desktop entry launches a terminal automatically. Installation inside a running `main` preserves the current windows and starts the saver.

**Verify voice after installing or updating.** Follow the [F8 checklist for the target VM](docs/installation.md#verify-the-f8-recorder) with a signed-in Codex pane open. The expected result is one temporary strip under a scrollable chat with three send choices at review. The repository checkout and the installed copy are separate.

## Daily use

| Action | Control |
| --- | --- |
| Start recording | F8 or Fn+F8 inside Codex. Pauses are fine. The recorder stops for review after one hour. |
| Read earlier replies while talking | Hover over the chat above the recorder and scroll with two fingers or a wheel. No click needed. |
| Stop and review locally | Press Enter or F8, then release the key. Nothing has been sent yet. |
| Replay or discard | Space to play or return, Esc to discard |
| Send audio only | At review press A. Codex receives the recording and its duration, with no request for a transcript. |
| Send audio and ask for a transcript | At review press D. Codex receives the recording and a request to show the transcript first in its reply. |
| Send the transcript as your message | At review press Enter. Esc during the 1.5-second preview cancels delivery to the working chat. |
| Remember text size | Use Ctrl+Plus, Ctrl+Minus or Ctrl+0 in an attached XFCE Terminal. The next AppVM login restores the last zoom level. |
| Scroll | Two fingers. Codex handles its own transcript. A shell scrolls through tmux history. |
| Copy within the qube | Drag over a reply and release. Codex shows the character count on supported builds. |
| Paste | Ctrl+Shift+V in XFCE Terminal, Ctrl+V in a graphical editor, middle-click for PRIMARY |
| Recover the previous selection | Ctrl+B then Shift+Y |
| Detach without leaving programs | Ctrl+B then D |
| Switch tmux tabs | **Page Up** goes back and **Page Down** goes forward. With one local tab and SSH in focus, these keys reach the remote terminal automatically. |
| Switch remote tabs with multiple local tabs open | **Shift + Page Up / Page Down** sends the plain page key through `ssh` or `f8-ssh`. The remote tmux must bind it to tab switching. |
| New window or switch with the prefix | Ctrl+B then C, or Ctrl+B then N / P |
| Rename a Codex chat and its tab | Type `/rename Project name` in Codex and press Enter |
| Rename just the tmux tab | Ctrl+B then comma, type the name and press Enter |
| Split horizontally or vertically | Ctrl+B then % for left/right, or Ctrl+B then " for top/bottom |
| Save immediately | `~/.local/bin/qubes-workspace save` |
| Check recent saves | `~/.local/bin/qubes-workspace status` |

Use Enter when you want the transcript saved as your message. The recorder uses your Codex sign-in for a separate, temporary OpenAI transcription turn with tools disabled. The preview appears before the working chat receives the transcript. This uses extra time and model capacity. A failed transcription stops delivery. Recognition mistakes are still possible.

A and D skip the separate transcription step. Both send one message to the selected chat. Only D asks the model to show a transcript in its reply. For long notes the panel shows encoding progress as it prepares ordered audio clips of up to 15 minutes each. The one-hour recording limit is local. Delivery also depends on what the selected model and service accept. Typed messages and the built-in /voice mode are unaffected.

The controls use a temporary pane **below the chat** in the same terminal. Hover over the chat and scroll without clicking, both while recording and during review. If you click into Codex, press F8 there once to return focus to the recorder. The microphone keeps recording when you switch tabs in the same tmux session. Return to the original tab to stop, review, send or discard. Detaching the recorder client discards unconfirmed audio. Finish or cancel it before saving a new workspace layout.

After you confirm **A** or **D**, you can switch tmux windows in the same session while the audio is being prepared. The recorder checks the original pane and chat again before sending once. Keep the original client attached. For **Enter**, stay on the recording window through the transcript preview and delivery.

The tmux status bar shows the active window in **bold white on deep blue** unless you already chose a custom style. Page Up and Page Down wrap between the first and last windows. In tmux copy mode they still scroll through history. [See how local and remote tab switching works](docs/installation.md#switching-numbered-tmux-tabs).

In the Qubes `main` workspace, `/rename` updates the numbered tab within a second or two. A manual tmux label stays until the next rename of that chat. The link uses the same final `thread-id` field as F8. See [tab names](docs/workspace.md#codex-tab-names) for split windows and custom titles.

Prefix examples assume tmux's standard Ctrl+B. Custom prefix settings survive installation.

**With several chats open**, press F8 in the chat you want. Recording starts there automatically, even for two chats with the same name and directory, when the pane title includes the thread ID. Check the destination in the recorder at review. If you switch chats, F8 stops delivery.

The Qubes installer adds the ID to the default Codex title on Python 3.11 or newer. To update an already open Codex pane, run `/title activity thread-name project-name thread-id` in that pane. This changes the title format and keeps your chat names. If you use a custom title, place `thread-id` last in `/title`. Without an ID, F8 can still use a unique name. If the picker opens, the mic stays off until you select a chat with N or P and press Enter.

If a message seems to be missing, see the [local recorder diagnostics](docs/installation.md#recorder-diagnostics) before resending.

## What survives

- Closing a terminal detaches from tmux. While the qube runs, opening another terminal reconnects to the same processes.
- A full VM shutdown ends processes. About every 10 seconds the saver checks `main`. It keeps a private local snapshot of window numbers, manual window names, pane layout, focus, zoom, working directories, and identifiable Codex thread IDs. Save manually immediately before shutdown to capture the last few seconds.
- A cold start restores that snapshot. An identified Codex pane runs `codex resume UUID`. An ambiguous one opens the resume picker. Other panes return to shells. Missing directories fall back to home. Background commands, partial prompts, terminal output, active recordings, clipboard contents and unsaved edits are not restored. No prompt is submitted at login.
- A new qube without a snapshot starts its own Codex workspace. There is no cross-qube chat or project synchronisation. Configuration and state live under `$HOME`. Use a persistent AppVM. A disposable qube discards its changes.

## Maintenance

Pulling changes updates the checkout. Run the installer to apply them to the F8 helper in the AppVM. Review the dry run for conflicts before installing. Keep a signed-in, audio-capable Codex chat open in tmux for the last test.

```bash
cd "$HOME/qubes-vm-setup"
git pull --ff-only
./setup doctor
./setup install --dry-run
./setup install
./setup check
./tests/voice.py
```

The installer reloads live tmux settings and reports whether the bindings took effect. See [live activation and restarts](docs/installation.md#live-activation-and-restarts) for remaining warnings.

To repeat the [31-minute voice test](docs/installation.md#optional-long-recording-check), use `./tests/voice.py --continuous`. Use `--accelerated` for a faster check of the same amount of audio. Both use synthetic speech and a disposable local server.

Review any conflicts. Use `--replace` only after reading the listed files. It backs up and replaces dedicated helpers and allows the managed tmux settings to take precedence. `./setup rollback` restores the last changed file set and refuses to overwrite later edits. Restart the session when safe for a full rollback. Keep the old files and user state until satisfied. See [installation and rollback](docs/installation.md).

## Guides

- [F8 over SSH on Linux and macOS](docs/ssh-audio.md)
- [F8 microphone setup, tests and rollback on macOS](docs/macos.md)
- [Instructions for an agent setting up the next VM](AGENTS.md)
- [Installation, prerequisites, tests and rollback](docs/installation.md)
- [Startup, shell, tmux and Codex recovery](docs/workspace.md)
- [Codex selection, scrolling and X11 clipboard](docs/codex-clipboard-setup.md)
- [Voice setup with standalone code and tests](docs/codex-direct-voice-setup.md)

This repository ships configuration and code only. Never add a live home directory, `.ssh`, `.codex`, OAuth credentials, conversation history, snapshots or recordings.
