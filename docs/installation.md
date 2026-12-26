# Installation and verification

## Target

The reference environment is a persistent Fedora 41 Qubes AppVM on X11 with XFCE Terminal, Bash, tmux 3.5a, Python 3.13, PulseAudio-compatible Qubes devices and Codex CLI 0.180.0. Other versions need their own checks. Use the real XFCE desktop session. The tools expect Linux `/proc` and the standard Qubes home layout. Neither a dom0 service nor a global clipboard synchroniser is installed.

### Prerequisites

Run `./setup doctor` in the AppVM. For missing system software, use the package manager in the corresponding trusted TemplateVM per the [Qubes software installation guide](https://www.qubes-os.org/doc/how-to-install-software/). Shut down that template and restart the AppVM when it is safe to do so. A StandaloneVM can install its own packages. Do not run the user setup as root.

Typical Fedora packages for the reference environment are below. Skip packages already provided, especially when an equivalent FFmpeg build with libopus is installed.

```bash
sudo dnf install git openssh-clients curl bash tmux xfce4-terminal procps-ng \
  python3 python3-pip python3-gobject gtk3 vte291 xprop xfconf pulseaudio-utils ffmpeg-free
```

For Debian, package names generally include `git openssh-client curl bash tmux xfce4-terminal procps python3 python3-pip python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91 x11-utils xfconf pulseaudio-utils ffmpeg`. Use Python 3.10 or newer. For the optional tests use `xdotool`, `espeak-ng`, `zstd` for compressed responses, `desktop-file-utils`, `xauth`, `xdpyinfo` and either Xvfb or Xephyr. Fedora provides the latter tools through `xorg-x11-xauth`, `xdpyinfo` or the corresponding X11 utilities, and `xorg-x11-server-Xvfb` or `xorg-x11-server-Xephyr`.

The CLI and tmux may live at `~/.local/bin` or `/usr/bin`. Native Codex must report `codex` as its foreground command. A wrapper which stays in front can break the recorder and session identification. The CLI installation flag downloads the official shell installer over HTTPS, runs it in this AppVM and skips an existing executable. To review the installer first, install Codex separately following the [official CLI setup](https://developers.openai.com/codex/cli/). Run `codex login` in the target qube or use the first-launch sign-in. This profile does not configure an API key.

### Copy without GitHub access

From a trusted checkout on the original VM, export only committed files. Select the destination in the Qubes file-copy dialog.

```bash
git -C "$HOME/qubes-vm-setup" archive --format=tar.gz --prefix=qubes-vm-setup/ \
  -o "$HOME/qubes-vm-setup.tar.gz" HEAD
qvm-copy "$HOME/qubes-vm-setup.tar.gz"
```

In the receiving AppVM, replace SOURCE-QUBE with the sending qube’s name. Check the contents and extract only into a fresh directory.

```bash
archive="$HOME/QubesIncoming/SOURCE-QUBE/qubes-vm-setup.tar.gz"
tar -tzf "$archive"
test ! -e "$HOME/qubes-vm-setup" && tar -xzf "$archive" -C "$HOME"
cd "$HOME/qubes-vm-setup"
./setup install --install-codex
./setup check
```

An archive has no Git metadata. To update, transfer a fresh archive to a new directory or use an authorised Git clone. The install still needs local packages and access to the dependency wheel unless a trusted local pip source or the installed voice library is available.

## Installation behaviour

- `./setup doctor` checks executables, GTK, the X11 display variable, PulseAudio input names and FFmpeg’s libopus encoder. `./setup install --dry-run` shows intended managed file changes without writing them. `./setup install --mic NAME` changes the input. Use `pactl list short sources` to inspect candidates. Select the real Qubes input and grant access in the Qubes device menu.
- `./setup install` writes user files, validates syntax, keeps unrelated tmux settings, and loads the managed fragment in the running server. A foreground session is preserved. If a project directory does not exist, create it before supplying `--start-dir`. The choice applies to a first start without a saved layout.
- The installer recognises a Fedora-style `~/.bashrc.d` loader. If the target uses a custom loader, check it actually sources `~/.bashrc.d/tmux.bash` once. Without a loader the installer adds a guarded source line to `~/.bashrc`. Standard tmux config discovery covers `~/.tmux.conf` or an existing XDG `tmux/tmux.conf`. Check `tmux display-message -p '#{config_files}'` if the server uses a custom `-f` path.
- The installer checks each managed helper against its most recent installation in the local backup history. It can recognise an unchanged recorder even after an intervening update touched other files. Review conflicts before `./setup install --replace`. Keep an independent backup for custom integrations. Avoid relying on duplicate bindings. The reference uses F8, prefix Y and after-load-buffer slot 72.
- `./setup check` compares the installed configuration against the checkout. It checks live tmux settings when a server is present. A fresh install needs to launch once before the watcher can report success. It cannot independently verify the user's hardware or GitHub account.
- The dependency `websockets==16.1.1` lives under `~/.local/opt/codex-dictation/direct/lib`. No global Python packages are changed. The voice helper uses a shared local app-server and requires a model that advertises audio support. Recheck after CLI upgrades.

### Live activation and restarts

Every installation reloads the managed fragment on a running tmux server, even when the files already match. Both install and check verify mouse support, F8, the clipboard command, hook 72 and prefix Y. They also flag Codex panes without mouse tracking or the alternate screen. The check command only inspects state. With no server, the first launch applies the settings.

- If the live checks pass, leave tmux and Codex running. The next F8 panel and clipboard action use the installed helpers. Bash and autostart changes apply to new shells and future desktop logins.
- When the workspace saver changes, the installer saves the layout, verifies the lock holder and replaces just the old saver process. After ten seconds check `~/.local/bin/qubes-workspace status`. If the installer could not verify the old saver, resolve the warning before recording or restart the AppVM at the next safe opportunity. A previous saver could include the temporary recorder pane in a snapshot.
- If a binding is missing, rerun `./setup install` and check for conflicting overrides. For a pane warning, retry at the normal Codex prompt and inspect session mouse settings and CLI launch flags.
- When a change genuinely requires a fresh process, save the workspace and verify the snapshot first. Restart only the affected component when safe, resume the intended chat and rerun `./setup check` and `qubes-workspace status`. If doing so would interrupt active work, discard input or end the installing agent's session, report the specific blocker and arrange a safe handoff. The installer never kills live panes or the server automatically.

### Migrating an existing tmux workspace

Before installation, check `tmux list-sessions`, `tmux show-hooks -g after-load-buffer` and the desktop entries in `~/.config/autostart`. Back up any retired launcher outside the autostart directory. Keep unrelated hooks. An older unindexed `after-load-buffer` hook can still run alongside slot 72, even after `--replace`. If it copies ordinary buffers, remove that specific hook from the configuration and unset its verified live index. Review existing F8 bindings before installing the voice recorder.

#### Retiring local Whisper dictation

Remove previous Whisper or Faster Whisper dictation integrations during migration. Do not reassign them to F9 or another key. The installer leaves custom files in place, so this cleanup is a separate migration step.

1. Inspect the active tmux configuration and `tmux list-keys -T root` for old dictation bindings, including F8 and F9. Identify the helper and its environment. Let any active recording finish.
2. Delete only the old dictation bindings from the configuration. Unbind each confirmed legacy shortcut in the running server, for example `tmux unbind-key -T root F9` if F9 launches Whisper. Preserve unrelated shortcuts.
3. Remove the old helper (for example `~/.local/bin/codex-dictate`) and its dedicated virtual environment and models (for example `~/.local/share/dictation`). Verify ownership and usage first. Keep shared models, other applications' dependencies and the managed F8 recorder under `~/.local/opt/codex-dictation/direct`.
4. After installation, run `./setup check` and inspect the live bindings again. Confirm F8 launches `direct/voice.py` and no key launches the retired helper.

The saver tracks only `main`. If the intended session has another name and no `main` exists, you can adopt it without closing panes. Check whether old launchers or scripts depend on the old name first. Replace OLD with the session name.

```bash
tmux rename-session -t '=OLD' main
~/.local/bin/qubes-workspace save
~/.local/bin/qubes-workspace arm
```

After about ten seconds, run `~/.local/bin/qubes-workspace status` and check for a recent good snapshot. If you prefer a separate workspace, leave the existing session alone and open a new terminal to start `main`.

## Verification

Run these from the checkout after installation. The tests leave the user's live tmux server alone.

```bash
./setup check
./tests/workspace.py
./tests/workspace.py --desktop
./tests/zoom.py
./tests/clipboard.py
./tests/voice.py
```

| Test | Evidence of a pass |
| --- | --- |
| Workspace | A temporary home with a fake Codex executable survives a fresh installation, a repeat install, killing the isolated tmux server, rebuilding two windows and four panes, restarting the saver, and rollback. The working directory containing shell punctuation stays literal. |
| Desktop | Runs the installed launcher command and a second XFCE terminal on an isolated X server. Both join the same session. With Xephyr a small test window may appear. |
| Zoom | On a private X display, zoom in, out and reset. Resize the window and attach another client. Restart XFCE and tmux and verify the saved level. |
| Clipboard | A synthetic selection reaches both X selections on a separate test display. Ordinary and named buffers leave them unchanged. |
| Voice | Compares the six embedded guide files against the checkout. Checks the installed scripts, device name, capabilities, meter, playback, cancellation and a synthetic recording at a disposable loopback endpoint. The test verifies isolated transcription, the preview and a single text submission in that order. It also checks that D sends one immediate audio request with the transcript instruction. Verify recognition separately with a live voice note. Run it with a signed-in compatible Codex session open. It reads local model and thread metadata. No microphone capture or real chat submission occurs. |

The workspace test normally installs a fresh wheel in a disposable home. To reuse a verified local installation, set `QVM_TEST_LIB="$HOME/.local/opt/codex-dictation/direct/lib"` for the test process.

**User acceptance.** Select harmless text in Codex and paste it into a local editor. Scroll the transcript and a long shell output. Open a second terminal and confirm it sees the same window. Press Fn+F8, record a pause and scroll up and down over the chat without clicking. Stop, scroll again, replay, then discard. Check the layout and keyboard focus return to Codex. After Enter a temporary transcription turn receives audio and the selected chat receives the displayed text. D sends audio directly to that chat. Verify the transcript appears before work begins. To check persistence after a real restart, save work, run `~/.local/bin/qubes-workspace save`, then shut down normally. The next graphical start should reopen the workspace.

## Rollback

`./setup rollback` restores only the most recent changed configuration files. It refuses to overwrite files edited after installation. Look under `~/.local/state/qubes-vm-setup/backups/` for the manifest and private originals. Keep those backups in this VM. They can include the prior Bash configuration. The installed dependency, CLI, login and saved layout remain local. Existing tmux jobs and settings persist until the current server exits. Plan a normal restart after saving work.
