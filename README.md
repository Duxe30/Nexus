# NEXUS Desktop

**Version 1.4.2 Direct beta** · Windows x64 · Maintained by [Dhergam Labib](https://github.com/Duxe30)

NEXUS transfers a file or folder between two computers using QUIC through iroh. The sender shares a private invitation, checks the recipient’s displayed code, and approves the request. The recipient reviews the file count, total size and destination before accepting.

[دليل الاستخدام بالعربي](docs/README-AR.txt) · [Test results](docs/TEST-RESULTS.txt) · [Source provenance](docs/PROVENANCE.md)

## How a transfer works

- The sender builds a list of files with BLAKE3 digests for blocks of up to 4 MiB.
- File data uses direct IP paths only. A public iroh relay introduces the two peers so they can open a path through their routers. Both peers must use this version. Keep the invitation private and compare the displayed code using a trusted channel.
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
| [direct_link.py](direct_link.py) | Tickets, hole punching, direct-path guard and address validation |
| [public_addr.py](public_addr.py) | STUN lookup of the public address and NAT type |
| [packet_size.py](packet_size.py) | Caps UDP packets at 1280 bytes on iroh's Windows sockets |
| [helpers.py](helpers.py) | Shares one transfer over eight direct connections, so packet loss does not slow the upload |
| [engine.py](engine.py) | Peer approval, QUIC sessions, reconnection and repair |
| [stripes.py](stripes.py) | Parallel streams, shared upload limit and parity |
| [storage.py](storage.py) | File lists, staging and integrity checks |
| [launcher.c](launcher.c) | Windows launcher for the packaged runtime |

## Known limits

Both peers use nexus/direct/6 with early requests, small-block bundling and list resumption during a session. Sessions use the minimal iroh preset with the public n0 relays for coordination. The relay operator can see both IP addresses and connection timing, not file names or contents. Cloudflare and Google STUN servers see the IP address that asks. There is no relayed transfer: when both routers assign a different port per destination (symmetric NAT), a direct path may be impossible and the session stops after three attempts. The initial dial has a 20-second timeout. Reconnects after an established connection stop after four consecutive failures without progress.

Auto mode uses interface addresses, the public address reported by STUN or the relay and any port mapping the router grants. For a manually reachable UDP socket, the sender can supply IPv4:port or [IPv6]:port in Settings. This advertises the supplied IP and binds the same port locally on the corresponding address family. It does not configure routers or firewalls. An external address needs a working route to this host. A private address alone usually works only on a shared network. Link-local and loopback addresses are excluded in network mode.

Pause drains outstanding requests. The payload counter starts after review. Simulated large-file checks do not measure internet throughput.

## Rights

[Copyright © 2026 Duxe_1](COPYRIGHT.md). All rights reserved for original contributions. [Third-party notices](THIRD_PARTY.md) cover bundled license texts and external dependencies.
