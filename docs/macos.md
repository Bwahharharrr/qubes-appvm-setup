# F8 voice input for Codex on macOS

Use **F8** in a Codex CLI pane in tmux to record a message, listen back and choose how to send it. The recorder opens in a small pane below the chat. You can keep reading and scrolling while you talk. If your keyboard uses F8 for media playback, press [Fn or Globe with F8](https://support.apple.com/en-us/102439).

This is a terminal shortcut. It leaves the Codex desktop app, the built-in `/voice` command, macOS Dictation and other applications alone.

The normal installation also includes [F8 over SSH](ssh-audio.md). Use `f8-ssh user@host` to connect to another updated machine and record on this Mac. Both modes share the same native audio helper. A Mac hosting tmux can also receive connections from a Linux or Mac client.

## Install

Use your own Mac account and existing Codex sign-in. The Mac installer needs Apple’s developer tools with Swift, Homebrew Python 3.10 or later, tmux, FFmpeg with libopus and a native [Codex CLI](https://developers.openai.com/codex/cli/). Standard Homebrew locations are `/opt/homebrew/bin` on Apple silicon and `/usr/local/bin` on Intel. Run just the commands you need.

```sh
xcode-select -p                  # if missing, run xcode-select --install
brew install python tmux ffmpeg
brew install zstd                # for compressed responses in the tests
brew install --cask codex        # only if the CLI is missing
```

Clone the full repository with the signed-in GitHub CLI, or use your usual Git clone command. For an existing checkout, use [Update or roll back](#update-or-roll-back).

```sh
gh repo clone Bwahharharrr/qubes-appvm-setup "$HOME/qubes-appvm-setup"
cd "$HOME/qubes-appvm-setup"
./setup doctor
./setup install --dry-run
```

Check the file list and any F8 conflict. Preserve your existing bindings. Then run the following from the checkout.

```sh
./setup install
./setup check
```

The Mac installer uses the shared recorder and tmux binding. It builds a native audio helper, installs a private `websockets==16.1.1` dependency and adds one source line to the user’s tmux configuration. The recorder lives at `~/.local/opt/codex-dictation/direct/`. The binding enables tmux mouse support so the chat can receive scroll events. The installer leaves shell startup, clipboard, workspace restoration, permissions and Codex settings alone. It reloads only its own tmux fragment on a running server. If there is no server, it takes effect on the next normal tmux start.

If Codex is already open in tmux, keep that session. Otherwise run `tmux new -s voice` from a terminal outside tmux, then run `codex` in that shell. Open or resume a chat on a model with audio input. Leave copy mode and turn off synchronized input. The pane needs at least 32 columns and 12 rows. Keep the chat open while running the checks from a second shell.

## Verify the recorder

### Automated checks

The local test suite uses Apple’s `say` command to generate a synthetic sample, Apple Clang for a disposable foreground process and `zstd` to decode compressed test requests. Run from your regular signed-in account.

```sh
cd "$HOME/qubes-appvm-setup"
./setup check
tmux list-keys -T root F8
tmux list-panes -a -F '#{pane_id} #{pane_current_command} #{pane_width}x#{pane_height} mouse=#{mouse} tracking=#{mouse_any_flag} alternate=#{alternate_on} sync=#{synchronize-panes}'
./tests/mac_install.py
./tests/mac_audio.py
./tests/ssh_protocol.py
"$HOME/.local/bin/f8-ssh" --check
./tests/voice.py
```

Expect one root F8 binding calling `voice.py --open`. In an attached, idle Codex pane expect `mouse=1 tracking=1 alternate=1 sync=0`. To check the actual foreground process, run `./tests/mac_audio.py --check-pane %0`, replacing `%0` with the Codex pane ID above.

| Check | What it proves |
| --- | --- |
| `mac_install.py` | A disposable home and tmux server exercise installation, preservation of custom settings, conflicts, reinstallation and rollback. |
| `mac_audio.py` | Synthetic samples exercise the native audio conversion. The test also checks permission reporting and failure handling without opening the microphone or playing sound. |
| `mac_audio.py --silent-replay` | Optional hardware check. Plays digital silence through the default output and checks completion, short buffers and malformed input. It never opens the microphone. |
| `voice.py` | The installed recorder and binding run with synthetic speech in an isolated terminal against a local test endpoint. Tests cover scrolling during recording and review, meter, replay, cancellation, destination checks, transcription preview and one message per send choice. A separate read-only check verifies the real Codex server’s capabilities and counts eligible open chats. |
| `./tests/voice.py --accelerated` | Feed 31 minutes of synthetic audio quickly and verify the ordered Opus clips. |
| `./tests/voice.py --continuous` | Run the [same recording at real speed](installation.md#optional-long-recording-check) with two minutes of silence. Keep the Mac awake until encoding finishes. |

### First recording on this Mac

1. Check the [default sound input](https://support.apple.com/guide/mac-help/change-the-sound-input-settings-mchlp2567/mac) in **System Settings → Sound → Input**. In Codex press **Fn+F8**. If the destination picker appears, use **N** or **P** to choose a chat and **Enter** to select it.
2. Allow microphone access if macOS prompts. Check the destination in the strip below the chat. Speak a short test phrase and look for a moving meter. Hover over the chat and scroll up and down without clicking. The recorder should retain keyboard focus.
3. Press **F8** or **Enter** once, then release it. Recording stops and the review appears. Scroll the chat again. Press **Space** to listen locally. **Space** again returns to review.
4. Press **Esc** to discard the test recording. Verify that the recorder closes, the original pane regains focus and no message was sent.

If you click into the chat, press F8 there to refocus the same recorder. The panel uses six rows in a 12–16 row pane and seven in a taller one. The microphone keeps recording when you switch tabs in the same tmux session. Return to the original tab to stop, review, send or discard. Detaching the recorder client discards unconfirmed audio.

### Sending a message

After you confirm **A** or **D**, you can switch tmux windows in the same session while the audio is being prepared. The recorder checks the original pane and chat again before sending once. Keep the original client attached. For **Enter**, stay on the recording window through the transcript preview and delivery.

Audio stays in local memory while you record and review. Recording stops at one hour for review. Pauses never trigger a send. The following keys apply **at review** and contact the selected service. Try them only with material you intend to send.

| Key | What happens |
| --- | --- |
| **A** | Send the audio with its duration in one message. |
| **D** | Send one audio message asking the model to include a transcript in its reply. |
| **Enter** | Send the audio for a separate, temporary transcription with tools disabled. After a 1.5-second preview the text goes to your chat. Press Esc during the preview to cancel that final delivery. The transcription service has already received the audio. |

Audio up to 90 seconds uses WAV. Longer messages use ordered Opus clips up to 15 minutes each. The recorder rechecks the pane, process, chat and model before delivery. It stops on transcription failure and never retries a send automatically. After a connection failure, check the destination before sending again. A local test cannot establish the remote model’s limits or transcription accuracy.

## Troubleshooting

F8 starts automatically for a unique pane title match. For chats with identical names, run `/title activity thread-name project-name thread-id` in Codex or put `thread-id` last in a custom title. The Mac installer leaves these settings to you. Check the destination before sending. For a missing message, review the [private local events](installation.md#recorder-diagnostics) before retrying.

- **F8 controls music or does nothing.** Try Fn+F8 and check the root binding and foreground program above. Outside Codex, F8 passes through. Finish any pending recording before reapplying the installer. Avoid a second binding or a tmux popup.
- **Permission denied or no signal.** Check [System Settings → Privacy & Security → Microphone](https://support.apple.com/guide/mac-help/control-access-to-the-microphone-on-mac-mchla1b1e1fe/mac) for the app named by macOS. Check the selected input and level. Retry F8. Only reopen an affected terminal if macOS asks you to. Preserve the existing tmux session.
- **No eligible chat or unsupported schema.** Check `codex app-server daemon version`. The CLI and running server can differ. The shared server must support audio input, isolated tools and structured output. Use your normal signed-in Codex session with the same `CODEX_HOME` as tmux. Re-run the checks after updating Codex.
- **Scrolling stops.** Confirm the pointer is over the chat, the recorder has keyboard focus and tmux mouse support is enabled. Check the terminal’s mouse reporting and any custom wheel bindings. Do not kill a live server to test this.

## Verified on macOS

On 27 December 2026 the Mac checks ran on Apple silicon with macOS 26.4, iTerm2, tmux 3.8a, Homebrew Python 3.14, Swift 6.3 and FFmpeg 9.1. Codex CLI 0.177.4 connected to the managed server at 0.180.0. The capability check matched the server’s actual socket and version before inspecting its schema.

- **Real microphone.** The user recorded three short messages in an existing Codex pane. D delivered one recording with a transcript request, A delivered one recording with the duration only and Enter delivered a single text transcript. The session stayed open. No recordings or message content are included here.
- **Native audio.** Synthetic input at 16, 24 and 48 kHz mono and 44.1 and 48 kHz stereo converted to 16 kHz mono. A separate silent playback test caught a crash when the last playback buffer finished. The corrected helper passed the native output test from one sample through three seconds and rejected an incomplete sample cleanly.
- **Long recordings.** Both the real-time and accelerated 31-minute runs captured 59,520,000 bytes identical to the synthetic source, including two minutes of silence. Neither made a model request before confirmation. Each sent one message to the local test server containing three clips of 15, 15 and 1 minute. A separate accelerated in-memory test stopped at the one-hour limit and prepared four 15-minute clips. Remote acceptance of long messages was outside these tests.
- **Installation.** Tests covered a running tmux server, first launch, a repeated install, modified files, conflicts, an edit during compilation and rollback. The live session retained its other bindings, hooks and settings. A clean checkout in a path with spaces also preserved an existing XDG tmux configuration.

## Update or roll back

```sh
cd "$HOME/qubes-appvm-setup"
git status --short --branch
git pull --ff-only
./setup doctor
./setup install --dry-run
./setup install
./setup check
./tests/voice.py
```

Finish or discard any recording before updating. A pull updates the checkout. The install step applies the updated helper. Recheck F8 in the live session and repeat the local replay and discard test above.

Use `./setup rollback` to undo the last changed installation. Private backups live under `~/.local/state/qubes-vm-setup/backups/macos/`. Rollback refuses to overwrite later edits. Keep the backup private. The private Python library and separately installed Homebrew packages remain available.
