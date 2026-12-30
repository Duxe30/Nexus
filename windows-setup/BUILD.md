# NEXUS Desktop 1.4.2 Direct beta

This local build is derived from the NEXUS 1.2.1 source and the 1.3.0 beta. Both peers must run Direct. The transport uses iroh 2.0.0 with a minimal preset, no n0 address lookup and a distinct nexus/direct/6 ALPN. The public n0 relays coordinate the QUIC handshake, public-address discovery and hole punching. Names, manifests and file data wait until both peers have selected an IP path, and a session that falls back to the relay is closed and retried. Each peer also asks public STUN servers (Cloudflare and Google) for its public address from the same UDP port, because some networks drop the relay's own check on UDP 7842. `packet_size.py` caps packets at 1280 bytes: iroh's size probes (up to 1480 bytes) make some home routers answer without a size, after which Windows refuses every QUIC packet to that address for about ten minutes. iroh asks the local router for a UPnP, PCP or NAT-PMP mapping when available. Settings support a reachable sender IP and same-numbered UDP port.

See next/docs/README-AR.txt for the Arabic user guide and next/docs/PROVENANCE.md for base version details. Rights and dependency notices are in next/COPYRIGHT.md and next/THIRD_PARTY.md.

## Folder layout

The commands below expect this layout. Copy this windows-setup folder outside the repository, then put the other repository files in next/ inside the copy.

```text
windows-setup/
  build.py, make_setup.py, beta.nsi, installer/, review/
  next/    the repository files (app.py, engine.py, docs/, ...)
  Nexus/   the contents of NEXUS-Desktop-1.2.1-Windows-x64.zip
```

## Reproduce tests

Use Python 3.12 on Linux with Qt system prerequisites. Put the original NEXUS-Desktop-1.2.1-Windows-x64.zip contents inside Nexus/ for the old-to-Direct test and the optional packaging steps. That folder should contain Nexus.exe, runtime/, and app.py. The expected original archive digest is in next/docs/PROVENANCE.md.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r next/requirements.txt
export PYTHONPATH="$PWD/next" PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen
python3 next/run_tests.py
python3 review/direct_ui.py
python3 review/resume_old.py
```

The tests are local. The endpoint and UI tests exercise coordinator tickets, waiting for a direct path and closing on relay fallback, an unreachable local destination with a shortened timeout, fixed IPv4/IPv6 binding where supported. Only loopback transfers were tested. The manual IP tests construct invitations without dialing the advertised addresses. The resume test stops a pair of old-version processes and starts two Direct processes with the original source and destination. Standalone logs omit the temporary report path.

## Build the Windows x64 installer

Run from a fresh extracted source folder using Python 3.12 and NSIS with amd64-unicode support. The original launcher, embedded Windows runtime and Qt notices are copied from the original archive. The launcher resource still says 1.2.1. The version inside the app is 1.4.2 Direct.

```bash
python3 build.py
makensis -V3 beta.nsi
```

On Windows without NSIS, run build.py and then `py -3.12 make_setup.py`. It builds the same per-user layout from installer/ with the C# compiler included in Windows. The published 1.4.2 exe was built this way. Options are /S, /D=folder and /FILESONLY.

The build runs per user and is unsigned. For the NSIS build only, run verify.py with 7-Zip in builder/usr/lib/7zip/7z or edit its 7-Zip executable location. Use a clean verify/ folder. The verifier inspects the PE architecture, NSIS CRC and each file in the extracted payload. The packaged Self-Test.cmd runs the local suite on Windows. An actual two-network test is still needed.
