# NEXUS Desktop

**Version 1.2.1** · Windows x64 · Maintained by [Dhergam Labib](https://github.com/Duxe30)

NEXUS transfers a file or folder between two computers using QUIC through iroh. The sender shares a private invitation, checks the recipient’s displayed code, and approves the request. The recipient reviews the file count, total size and destination before accepting.

[دليل الاستخدام بالعربي](docs/README-AR.txt) · [Test results](docs/TEST-RESULTS.txt) · [Source provenance](docs/PROVENANCE.md)

## How a transfer works

- The sender builds a list of files with BLAKE3 digests for blocks of up to 4 MiB.
- The connection can use a direct path or a relay. Keep the invitation private and compare the displayed code using a trusted channel.
- The receiver checks its staging folder and requests missing or damaged blocks. The sender can set a shared upload limit in decimal MB/s during a transfer.
- Optional XOR parity can recover one missing data block in an eligible group. After downloading, the receiver reads the staged data again before moving it into place. Keep the source available until the receiver reports completion.

## Run from source

Use Python 3.12 x64. In PowerShell, open the source folder and run the following commands.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B app.py
```

For a local check, run the following commands from the same folder.

```powershell
.\.venv\Scripts\python.exe -B app.py --verify-window
.\.venv\Scripts\python.exe -B ui_test.py
```

The Arabic guide describes the packaged Windows edition. To use the batch scripts in `packaging/windows`, place them beside the built launcher and the packaged runtime. The full Windows test runner expects that layout.

## Source map

| File | Responsibility |
| --- | --- |
| [desktop.py](desktop.py) | Arabic Qt interface and transfer display |
| [app.py](app.py) | Session controls and desktop entry point |
| [engine.py](engine.py) | Peer approval, QUIC sessions, reconnection and repair |
| [stripes.py](stripes.py) | Parallel streams, shared upload limit and parity |
| [storage.py](storage.py) | File lists, staging and integrity checks |
| [launcher.c](launcher.c) | Windows launcher for the packaged runtime |

## Known limits

On a slow connection the receiver may still display “waiting for approval” while the file list arrives. The payload counter starts after review. Relay speed and availability vary. A simulated large-file check does not measure internet throughput.

## Rights

[Copyright © 2026 Dhergam Labib](COPYRIGHT.md). All rights reserved for original contributions. [Third-party notices](THIRD_PARTY.md) cover bundled license texts and external dependencies.
