# Use F8 through SSH

Run the normal installer on the computer where you type and on each computer hosting Codex. The same package works in either role. Opening a local terminal still gives you the regular local setup. A connection made with `f8-ssh` can use the microphone and speakers on the computer in front of you.

| Where you press F8 in Codex | Microphone and replay |
| --- | --- |
| Directly on the tmux host | The existing local recorder, including its configured input |
| In an `f8-ssh` terminal | The connecting computer’s default input and output |
| In a plain `ssh` terminal | The recorder asks you to reconnect with `f8-ssh`. Both microphones stay off. |

This covers the Codex recorder and its Space replay. Other applications and system sounds stay on their usual devices.

## Install and connect

Use the same checkout revision at each end. For a new machine follow the [Qubes quick start](../README.md#quick-start-for-qubes) or the [Mac installation](macos.md#install). For an existing installation, run this from the updated checkout as your regular user. Review the dry run before applying it.

```sh
./setup doctor
./setup install --dry-run
./setup install
./setup check
"$HOME/.local/bin/f8-ssh" --check
```

The normal install includes `~/.local/bin/f8-ssh`. It is a self-contained Python executable built from the package. No separate download, background login service, shell alias, SSH configuration edit or machine name is needed. The check opens no audio device.

On the computer with the microphone, open a fresh terminal or a shell in your existing local tmux. Use the same destination you normally give SSH.

```sh
f8-ssh user@host
```

If `~/.local/bin` is outside your PATH, run `"$HOME/.local/bin/f8-ssh" user@host`. SSH aliases and the `-F`, `-p`, `-i` and `-l` options work. Put other connection options such as a jump host in your normal OpenSSH host entry. Use this command only for interactive logins to trusted, updated hosts. Keep using ordinary SSH for other tasks.

An existing SSH connection stays as it was. Start a new connection with the helper to enable audio. Your usual interactive shell still handles tmux auto-attach. If your host has no auto-attach, run your usual `tmux attach` command on the host. The helper never selects a session by name.

### Devices

- **Qubes** — Attach the microphone to the qube running `f8-ssh` using the Qubes device menu. Check its default input with `pactl get-default-source` and output with `pactl get-default-sink`. An input ending in `.monitor` normally captures playback. Select the microphone in the audio settings. The helper never transfers a Qubes device or changes permissions.
- **Linux** — Use Python 3.10+, OpenSSH and `parec`/`pacat` from `pulseaudio-utils`. PulseAudio and PipeWire with Pulse compatibility are supported.
- **macOS** — Use Homebrew Python 3.10+ and Apple's Command Line Tools. The installed client shares the recorder's native Swift helper. Select Sound input and output on this Mac. Grant the microphone permission prompt on this Mac when you first record. Press Fn+F8 or Globe+F8 if your keyboard uses F8 for media.

A machine used only as an SSH terminal can optionally use `./setup install --client-only` and `./setup check --client-only` without installing Codex, tmux or the AppVM profile. Skip that option for the normal dual-purpose install. Both modes use the same executable and the installer's backup history. Use `./setup rollback` for the latest changed file set.

## Verify without submitting anything

1. In a Codex pane on the host, press F8 through `f8-ssh`. Check the destination and the **SSH mic** indicator. If there is a picker, choose with N or P and Enter. Wait for the recording screen before speaking.
2. Speak briefly and check the meter. Scroll over the chat. Press F8 or Enter to stop, release it, then Space to listen on the connecting computer. Press Esc to discard. The chat should receive nothing.
3. Keep SSH attached. At the host’s own keyboard press F8 in a Codex pane. Check the local **Mic on** indicator. Repeat the test and discard. Each new recording resolves its own origin.
4. For a second remote terminal start a separate `f8-ssh` connection. A shared tmux window has one visible recorder. Other clients can see it. Finish or discard before starting another recording in that window. Clients with independently focused windows can record concurrently.

Use the [usual review controls](../README.md) to send. **A** sends audio. **D** sends audio and asks for a transcript in the reply. **Enter** sends audio for isolated transcription and displays a preview before delivering text to the working chat. Esc during the preview cancels text delivery. The transcription has already occurred at that point. There is no automatic retry.

## Switching tabs inside SSH

With the full Qubes profile on the connecting computer, **Page Up** and **Page Down** reach the remote terminal when SSH is the only local tmux window. With multiple local windows, use **Shift + Page Up** or **Shift + Page Down** for the remote terminal. Both `ssh` and `f8-ssh` work. The remote tmux must already use page keys for window navigation. See [tab switching](installation.md#switching-numbered-tmux-tabs) for details.

## How the route works

- The existing single F8 binding passes the pane ID and the pressing [tmux client PID](https://man.openbsd.org/tmux.1#FORMATS). The recorder checks its TTY, connection metadata, creation time, session, window and original Codex pane. It ignores the shared tmux environment, pane shell's SSH variables, hostname and last active client.
- The helper uses a dedicated [OpenSSH multiplexed connection](https://man.openbsd.org/ssh_config.5#ControlMaster) per invocation. A noninteractive channel reserves a fresh private directory. The interactive login uses an [SSH reverse Unix socket forward](https://man.openbsd.org/ssh.1#R) in that directory. Both channels share the same `SSH_CONNECTION`. The directory name includes a digest of the connection tuple. Its privacy comes from ownership, permissions and SSH authentication. The helper never forwards a PulseAudio or Codex control socket and opens no TCP audio listener.
- After SSH authentication the local helper relays terminal input to OpenSSH. It recognizes F8 and review keys as short-lived, single-use actions. It does not log keystrokes. A socket request alone cannot start recording or fetch a clip. Use trusted hosts and accounts. Other programs with access to your terminal or account can influence terminal input. Anyone sharing a tmux window can read what appears in it.
- Until confirmation, the samples stay in memory on the connecting computer. Only controls, levels, length and status cross SSH for recording and replay. Replay reads the same local samples. On confirmation, the host rechecks the destination, receives bounded mono PCM and uses the existing encoder and Codex connection. A one-hour recording transfers up to 115.2 MB before encoding. Keep the client connected. The recording limit does not guarantee acceptance by the selected model.
- With both ends updated, capture and review survive local and remote tab switches within the same tmux sessions. The microphone stays live during capture, including while you work in another tab. Return to the original recorder to stop, replay, confirm or discard. Reconnect with the updated `f8-ssh` for local tab switching and update the host recorder for remote tab switching. Detaching the originating client, losing the connection or losing the verified chat blocks unconfirmed delivery. A stalled connection stops active capture after a short watchdog timeout. Once A or D is confirmed, the original window may go into the background in that session. Stay on the recording window for Enter and its preview.

## Troubleshooting

- **SSH audio unavailable** — Reconnect using `f8-ssh`. Confirm that the same package is installed on the destination. Keep SSH's normal environment intact when attaching tmux. Wrappers that remove SSH metadata or change the login TTY prevent reliable routing. Avoid `sudo` or environment scrubbing between login and attachment.
- **Connection fails before the shell** — Check ordinary SSH login and host keys first. The server must allow two sessions on a single transport, a noninteractive command and [remote Unix socket forwarding](https://man.openbsd.org/sshd_config.5#AllowStreamLocalForwarding). An SSH policy or restricted key can block this. A forced command, unsolicited shell output on noninteractive logins, or `ClearAllForwardings yes` can also interfere. Keep the host's security policy in place. No audio port, password storage or SSH agent forwarding is required.
- **No signal or no replay** — Check defaults on the connecting computer. Grant access there. Confirm F8 reaches your terminal. Try a new short recording after changing devices. Only a new recording opens the default input again.
- **Unexpected interruption** — Check that both clients are still attached and the selected window is visible. Confirm the original chat is still active in its pane. Check for a receipt before retrying any already confirmed send.

## Synthetic verification

Run `./tests/ssh_protocol.py` with Python 3.10+ for hardware-free protocol and device checks. On a Linux development host with OpenSSH client and server binaries, tmux, the installed voice dependency and Codex CLI, run `./tests/ssh_tmux.py` as a regular user. It creates temporary keys, a loopback-only SSH daemon, private tmux servers, mock devices and a disposable provider. It never changes the system SSH daemon or reads real pane contents. Add `--accelerated` to test the full one-hour byte limit and four ordered 15-minute clips. This exercises data volume at accelerated speed.
