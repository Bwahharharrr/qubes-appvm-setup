# Installation and verification

**On macOS** use the [Mac instructions](macos.md) for installation, live activation, verification and rollback. The following system packages and workspace steps apply to a Qubes AppVM.

For [F8 over SSH](ssh-audio.md), run the same normal installer on both machines. It installs the recorder endpoint and `~/.local/bin/f8-ssh`. The `--mic` setting applies to direct local use. SSH recordings use the connecting computer’s default input and output.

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
- For the default Codex title, the Qubes installer adds `thread-id` after activity, chat name and project in the user's Codex `config.toml`. F8 and [automatic tab naming after `/rename`](workspace.md#codex-tab-names) both use this ID. The installer checks that all other TOML values are preserved and backs up the file locally. It leaves custom titles alone. Use `/title` to put `thread-id` last on a custom title, on Python 3.10, or if the installer could not safely edit the configuration.
- The installer checks each managed helper against its most recent installation in the local backup history. It can recognise an unchanged recorder even after an intervening update touched other files. Review conflicts before `./setup install --replace`. Keep an independent backup for custom integrations. Avoid relying on duplicate bindings. The reference uses F8, prefix Y and after-load-buffer slot 72.
- `./setup check` compares the installed configuration against the checkout. It checks live tmux settings when a server is present. A fresh install needs to launch once before the watcher can report success. It cannot independently verify the user's hardware or GitHub account.
- The dependency `websockets==16.1.1` lives under `~/.local/opt/codex-dictation/direct/lib`. No global Python packages are changed. The voice helper uses a shared local app-server and requires a model that advertises audio support. Recheck after CLI upgrades.

### Live activation and restarts

Every installation reloads the managed fragment on a running tmux server, even when the files already match. Both install and check verify mouse support, Page Up and Page Down, F8, the clipboard command, hook 72 and prefix Y. They also flag Codex panes without mouse tracking or the alternate screen. The check command only inspects state. With no server, the first launch applies the settings.

- If the live checks pass, leave tmux and Codex running. The next F8 panel and clipboard action use the installed helpers. Bash and autostart changes apply to new shells and future desktop logins.
- New Codex processes use the saved title format. To enable ID matching in existing panes with the default title, run `/title activity thread-name project-name thread-id` once in each open Codex prompt. No restart is required. The recorder never types into the chat.
- When the workspace saver changes, the installer saves the layout, verifies the lock holder and replaces just the old saver process. After ten seconds check `~/.local/bin/qubes-workspace status`. If the installer could not verify the old saver, resolve the warning before recording or restart the AppVM at the next safe opportunity. A previous saver could include the temporary recorder pane in a snapshot.
- If a binding is missing, rerun `./setup install` and check for conflicting overrides. For a pane warning, retry at the normal Codex prompt and inspect session mouse settings and CLI launch flags.
- When a change genuinely requires a fresh process, save the workspace and verify the snapshot first. Restart only the affected component when safe, resume the intended chat and rerun `./setup check` and `qubes-workspace status`. If doing so would interrupt active work, discard input or end the installing agent's session, report the specific blocker and arrange a safe handoff. The installer never kills live panes or the server automatically.

### Switching numbered tmux tabs

The Qubes installer loads these bindings from `~/.config/qubes-vm-setup/tmux.conf` automatically. No extra lines are needed in `~/.tmux.conf`. On an existing AppVM, follow the [update steps](../README.md#maintenance) and review any conflicting shortcuts listed by `./setup install --dry-run`.

**Page Up** goes to the previous window and **Page Down** to the next, wrapping at either end. No prefix is needed. With SSH in the focused pane, the number of windows in the current local session determines where the keys go.

| Local windows | Page Up / Down | Shift + Page Up / Down |
| --- | --- | --- |
| Two or more | Switch local windows | Send the plain page key through SSH |
| One, with `ssh` or `f8-ssh` in focus | Send the plain page key through SSH | Same remote shortcut |
| One, with a local command in focus | Keep local window navigation | Pass the modified key to the local program |

For example, close the local Codex tab and leave your laptop SSH tab open. Plain Page Up and Page Down now reach the laptop. Open a second local window and plain keys immediately switch local tabs again. Split panes, including the F8 recorder, do not increase the window count. You can leave the SSH connection open throughout.

The receiving terminal decides what to do with a page key. Remote tmux needs its own Page Up and Page Down bindings, such as those in the full Qubes profile. The audio-only client does not install tmux shortcuts. Some terminal emulators reserve Shift + Page for scrollback. The shortcut works when the terminal passes it to tmux. The installer respects explicit Shift bindings in your tmux configuration.

Local copy mode keeps its history keys. Use the wheel or two fingers to scroll in Codex. Automatic forwarding is disabled for synchronized panes to avoid sending the same key to multiple programs.

To check the live bindings, run `tmux list-keys -T root PageUp` and `tmux list-keys -T root PageDown`. tmux may display the key names as `PPage` and `NPage` respectively. Run `./tests/page_keys.py` on Linux to exercise the shortcuts in a private tmux server without connecting to another computer.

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

## Verify the F8 recorder

For a Mac, follow [the macOS verification steps](macos.md#verify-the-recorder). They use the same pane, scrolling and send checks with native audio and a separate installation test.

Use this checklist for a new AppVM and after every update. Run commands inside the target AppVM as its normal desktop user. The repository includes the recorder and binding. The installer renders them for this user's home directory, programs and microphone. Use the standalone transfer guide only when the repository is unavailable.

The review screen should have this arrangement in **one terminal window**. The recording screen uses the same bottom pane for the timer, meter and stop controls.

```text
┌────────────────────────────────────────────────────┐
│ Codex chat                                         │
│ Hover here to scroll up and down without clicking. │
├────────────────────────────────────────────────────┤
│ Voice review                          Mic off      │
│ Space  Listen back             Esc  Discard        │
│ Enter  Send transcribed text                       │
│ D      Send audio and ask for a transcript         │
│ A      Send audio only                             │
└────────────────────────────────────────────────────┘
```

1. **Install the current checkout.** For updates follow [Maintenance](../README.md#maintenance). Finish any existing recording first. Inspect `git status --short --branch` and the install preview. Preserve local changes. If the update fails, report the actual revision and resolve the conflict before claiming the VM is current. Pulling alone leaves the running setup unchanged.
2. **Open Codex in tmux.** Use the target qube's signed-in account. Choose an audio-capable model. In the Codex pane allow at least 32 columns and 12 rows, leave copy mode and disable synchronized input. An agent can run the following from the checkout without reading the chat or opening the mic.

   ```bash
   if test -d .git; then git rev-parse HEAD; fi
   ./setup check
   tmux list-keys -T root F8
   tmux list-panes -a -F '#{pane_id} #{pane_current_command} #{pane_width}x#{pane_height} mouse=#{mouse} tracking=#{mouse_any_flag} alternate=#{alternate_on} sync=#{synchronize-panes}'
   "$HOME/.local/bin/qubes-workspace" status
   ./tests/voice.py
   ```

3. **Check what is actually running.** The managed settings load `~/.local/opt/codex-dictation/direct/tmux.conf`. Expect one root F8 binding calling `voice.py --open #{pane_id} #{client_pid}` with `run-shell -b` for a foreground Codex pane. Other programs should receive F8 normally. A `display-popup` binding blocks the chat. Reapply `./setup install` and repeat the checks if the binding is stale. For an idle Codex pane expect mouse, tracking and alternate to be 1 and sync to be 0. Investigate any warnings using [live activation](#live-activation-and-restarts). Keep the same live Codex process whenever the checks pass.
4. **Verify layout and routing.** Run `./tests/voice.py` from the current checkout. This tests the installed helper and binding with the current fixtures. Ignore any legacy tests left beside the installed helper. The disposable voice test checks a six-row recorder in a 32×12 pane and a seven-row recorder in a larger pane, wheel up and down on the chat during recording and review, keyboard focus, and restoration of the original layout and zoom. It uses synthetic speech and a local test server. Run `./tests/workspace.py` to verify installation, detection of a stale F8 binding and exclusion of the temporary pane from saved layouts.
5. **Leave the physical check to the user.** With the mic attached, press F8 or Fn+F8. Choose the destination if asked. The recorder occupies six rows below a 12–16 row Codex pane or seven below a taller one. Move the pointer over the chat and scroll both ways without clicking. If a click moved focus to Codex, press F8 there once to refocus the same recorder. Pauses do not submit audio. Press Enter or F8 in the recorder, release the key and wait for review. Scroll again. Space plays locally. Space again returns to review. Esc discards. The chat should have received nothing.
6. **Check the send choices.** At review the keyboard must offer all three options below. Leave live submissions to the user. A missing option usually means an old installed helper. Compare the checkout and `./setup check` before editing any binding.

   | Key at review | Expected result |
   | --- | --- |
   | **A** | Send the audio and duration label together. No separate transcription or request for a transcript. |
   | **D** | Send the audio and ask for a transcript at the start of the reply. The model controls the reply. |
   | **Enter** | Request a separate transcription, show a 1.5-second preview, then send the full text to the working chat. Esc during preview cancels that last step. |

7. **Report verification honestly.** Give the revision, installed helper location, backup, any live reload, test results and any untested physical or remote behaviour. Keep transcripts, audio, chat titles, socket contents and login files private. If scrolling fails, check focus, mouse reporting and the active binding before changing the user's terminal configuration. Avoid restarting the entire tmux server.

### Recorder diagnostics

F8 checks the last field of the original pane title against all loaded chat IDs. Codex 0.180 shows 29 characters of the UUID followed by three dots. The recorder also accepts a full UUID. A single match starts recording immediately. A missing or ambiguous match for a displayed ID stops recording before the microphone opens. The recorder checks the destination again before transcription and delivery, including changes made with `/new` or `/resume` in the same process.

Older panes without an ID can still start automatically with one open chat or a unique full name and optional project suffix. When multiple names match, the microphone stays off until you use N or P and press Enter. Use `/title activity thread-name project-name thread-id` in Codex to resolve duplicate names for future recordings. Check the name and last eight ID characters at review. A running chat can receive a follow-up.

For a missing message, check the local events before retrying.

```bash
tail -n 24 "$HOME/.local/state/codex-dictation/events.jsonl"
```

Each attempt uses a recorder process ID and Unix timestamps. The events identify the tmux window and pane, selection method, a short hash of the chat ID, duration in seconds, confirmation key and outcome. Match the process ID and timestamps to follow one attempt. `accepted` means the local Codex server returned a turn ID. The model may still be working. If the receipt is uncertain, check the chosen chat. The recorder never retries automatically.

After **A** or **D**, switching tabs in the same tmux session allows the send to finish in the original chat. The test suite switches tabs while the encoder is busy and checks both send keys, then replaces the source chat to verify that delivery stops. Keep the original terminal attached. The microphone keeps recording when you switch tabs in the same tmux session. Return to the original tab to stop, review, send or discard. Detaching the recorder client discards unconfirmed audio. Stay on the recorder through the **Enter** transcript preview and delivery.

For messages over 90 seconds, `encoding` marks the start of Opus compression. On `sending`, `background` indicates whether the client was viewing another tab at the delivery check. An `interrupted` event now gives a reason, such as `window_hidden`, `client_detached`, `session_changed`, `window_zoomed`, `pane_changed`, `tmux_timeout`, `tmux_error` or `keyboard_interrupt`. If the recorder exits before `sending`, it has no saved audio to recover.

The recorder creates a private file with mode 0600, clears it at 128 KiB and skips logging if it cannot write safely. It omits audio, transcripts, chat titles, paths, full IDs and error messages. The file stays on this device and can be removed when the recorder is closed.

### Optional long recording check

Choose one of these from the checkout. Both run the short checks first. Neither listens to the user's mic or submits a real chat message.

| Command | What it verifies |
| --- | --- |
| `./tests/voice.py --continuous` | Keep the VM awake for 31 minutes plus encoding time. The test feeds synthetic speech at normal speed, including two minutes of silence, and scrolls the chat during recording. |
| `./tests/voice.py --accelerated` | Supply the same 31 minutes of audio as fast as possible to check processing and message size. Use the continuous check to test elapsed recording time. |

Both checks compare all 59,520,000 captured bytes against the source, verify no request before confirmation and press A in a disposable session. Expect one message to the local test server with the duration label and three Opus clips of 15, 15 and 1 minute. An accelerated pass cannot establish real-time stability. Neither test measures the remote model's limits or recognition accuracy.

## Verification

Run these from the checkout after installation. The tests leave the user's live tmux server alone.

```bash
./setup check
./tests/workspace.py
./tests/workspace.py --desktop
./tests/zoom.py
./tests/clipboard.py
./tests/voice.py
./tests/ssh_protocol.py
./tests/ssh_tmux.py             # requires local OpenSSH server binaries
```

| Test | Evidence of a pass |
| --- | --- |
| Workspace | A temporary home with a fake Codex executable survives a fresh installation, a repeat install, killing the isolated tmux server, rebuilding two windows and four panes, restarting the saver, and rollback. The working directory containing shell punctuation stays literal. |
| Desktop | Runs the installed launcher command and a second XFCE terminal on an isolated X server. Both join the same session. With Xephyr a small test window may appear. |
| Zoom | On a private X display, zoom in, out and reset. Resize the window and attach another client. Restart XFCE and tmux and verify the saved level. |
| Clipboard | A synthetic selection reaches both X selections on a separate test display. Ordinary and named buffers leave them unchanged. |
| Voice | Compares the seven embedded guide files against the checkout. Checks the installed scripts, device name, capabilities, meter, playback, cancellation and a synthetic recording at a disposable loopback endpoint. The test verifies isolated transcription, the preview and a single text submission in that order. It checks that A has no effect during recording. At review A and D each send one audio message. Only D requests a transcript. Run it with a signed-in compatible Codex session open. It reads local model and thread metadata. No microphone capture or real chat submission occurs. |

The workspace test normally installs a fresh wheel in a disposable home. To reuse a verified local installation, set `QVM_TEST_LIB="$HOME/.local/opt/codex-dictation/direct/lib"` for the test process. The [SSH checks](ssh-audio.md#synthetic-verification) use isolated terminals and synthetic audio. Use `./tests/ssh_tmux.py --accelerated` for the one-hour SSH transfer test.

**User acceptance.** Select harmless text in Codex and paste it into a local editor. Scroll the transcript and a long shell output. Open a second terminal and confirm it sees the same window. Press Fn+F8, record a pause and scroll up and down over the chat without clicking. Stop, scroll again, replay, then discard. Check the layout and keyboard focus return to Codex. At review, Enter uses a temporary transcription turn and delivers the displayed text to the selected chat. A sends the recording with a duration label. D also asks the model to show a transcript before working. To check persistence after a real restart, save work, run `~/.local/bin/qubes-workspace save`, then shut down normally. The next graphical start should reopen the workspace.

## Rollback

`./setup rollback` restores only the most recent changed configuration files. It refuses to overwrite files edited after installation. Look under `~/.local/state/qubes-vm-setup/backups/` for the manifest and private originals. Keep those backups in this VM. They can include the prior Bash configuration. The installed dependency, CLI, login and saved layout remain local. Existing tmux jobs and settings persist until the current server exits. Plan a normal restart after saving work.
