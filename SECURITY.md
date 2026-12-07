# Security

## What this tool can do

On an unlocked iPhone that trusts your Mac and has Developer Mode on, `apara` can see the screen,
type, tap, read app containers of development apps, install apps and more. Treat access to your
Mac user account as access to that phone.

- The daemon listens on a Unix socket readable only by your user.
- The live-mirror VNC server binds to `127.0.0.1` and has no password: other local users or
  processes on the Mac can connect while it runs.
- The `--yes` requirement prevents accidents. It does not stop a malicious program.
- Screenshots may contain private information. They are written to `shots/` and `run/`, which
  are ignored by git. Delete them when you no longer need them.
- Wi-Fi access stays enabled on the phone until you turn it off
  (`apara lockdown wifi-connections off --yes`).

## Reporting a problem

Please use GitHub's private vulnerability reporting on this repository
(**Security → Report a vulnerability**) rather than a public issue.
