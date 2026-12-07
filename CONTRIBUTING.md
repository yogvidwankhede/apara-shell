# Contributing

Issues and pull requests are welcome, especially results from other iPhone models.

## Setup

```bash
./install.sh
apara doctor
```

## Guidelines

- Verify changes on a real device and say which model and iOS version.
- Keep `apara` free of third-party imports so it starts quickly.
- Anything that changes or erases device state must require `--yes`.
- Do not add features that enter passcodes, confirm purchases or get around app protections.
- Never commit screenshots, device identifiers, logs or signing material.
- Finish test runs with `apara release`.

`pymobiledevice3` is pinned because the daemon uses some of its internals. When bumping it,
re-test touch, screenshots and `release`.
