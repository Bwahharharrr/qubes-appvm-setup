# Installing this AppVM profile

The goal is a working user environment, with the current user's other customisations intact. Run inside the target Linux AppVM as the ordinary user. Keep dom0 and other qubes outside the installation.

1. Read README.md and docs/installation.md. Inspect the target terminal, display, actual tmux config and pane names, default shell, F8 and clipboard bindings, microphone name and executable paths. Use `./setup doctor`. Never print private buffers, GitHub credentials or Codex chat content to check the environment.
2. For a fresh VM use `./setup install --install-codex`. On an existing VM inspect `./setup install --dry-run` first, compare collisions, preserve custom shell and tmux hooks and explain replacements. Use the existing sign-in. Keep approval, sandbox and workspace trust settings intact. Do not clone the source user's SSH, Git or Codex identity.
3. Check `./setup check`. Validate the session with `~/.local/bin/qubes-workspace status`. A healthy watcher needs about 10 seconds after the first start. Open one terminal if the user wants to start immediately and there is no existing client. Never kill a live tmux server for testing.
4. Follow the tests in docs/installation.md. Use a disposable home, isolated tmux server and synthetic audio. For a real microphone test let the user control recording, replay, cancellation and submission. Keep inter-qube clipboard transfer manual.
5. Report what was installed, backup location, actual verification, and anything requiring user login, microphone attachment or a TemplateVM change. A simulated restart is different from an AppVM shutdown.
6. When updating recorder files keep the matching code blocks of docs/codex-direct-voice-setup.md in sync. Preserve local-only capture, explicit confirmation, destination checks and the one-hour safety limit. Keep tests and backups outside the published tree unless they are synthetic test code.

The normal installer manages the voice and clipboard files. The two standalone guides are for explanation, isolated reproduction and troubleshooting. Avoid adding a second F8 binding or duplicate autostart entries.
