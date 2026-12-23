<div align="center">
  <img src="bud-desk.svg" width="96" alt="Bud Desk logo" />
  <h1>Bud Desk</h1>
  <p><strong>Wireless listening, under your control.</strong></p>
  <p>A desktop control panel for wireless earbuds and headphones on Ubuntu and Windows.</p>
  <img alt="Version" src="https://img.shields.io/badge/version-v0.9.0%20Beta-ff814e">
  <img alt="Platforms" src="https://img.shields.io/badge/platform-Ubuntu%20%7C%20Windows-333333">
  <img alt="Language" src="https://img.shields.io/badge/language-Python-3776ab">
</div>

## Overview

Bud Desk brings battery monitoring, everyday audio controls and compatible headphone-specific settings into a compact native desktop panel. It supports multiple Bluetooth headphone families through the operating system's audio interfaces and device-specific protocols.

<div align="center">
  <img src="website/assets/Bud-Desk-preview.png" width="430" alt="Bud Desk showing simulated individual earbud battery readings and listening controls">
  <p><em>Interface preview with illustrative device readings.</em></p>
</div>

## Download

| Platform | Release | Installer |
| --- | --- | --- |
| Windows 10 / 11 x64 | v0.9.0 Beta | [BudDesk-Setup-0.9.0.exe](https://github.com/SKrishna-7/buddesk/releases/download/v-2/BudDesk-Setup-0.9.0.exe) |
| Ubuntu / GNOME | v0.9.0 Beta | [bud-desk_0.9.0_all.deb](https://github.com/SKrishna-7/buddesk/releases/download/v-2/bud-desk_0.9.0_all.deb) |

[SHA-256 checksums](https://github.com/SKrishna-7/buddesk/releases/download/v-2/Bud-Desk-0.9.0-SHA256.txt)

Current release: **v0.9.0 Beta** (GitHub tag `v-2`).

The Windows installer bundles the Python runtime and the desktop application. Windows AirPods advanced controls require a compatible AAP driver that is separately distributed.

### Ubuntu

Download the Debian package and open it with your package installer, or run the following in the download directory.

```bash
sudo apt install ./bud-desk_0.9.0_all.deb
bud-desk
```

### Windows

Quit a previous Bud Desk instance from the system tray, run the installer, then launch Bud Desk from the Start menu. Pair and connect your headphones using Windows Bluetooth settings.

The v0.9.0 Beta Windows installer is unsigned. Microsoft Defender SmartScreen may display an unrecognized-app warning, and Windows 11 Smart App Control may block Setup entirely. A publicly trusted signed installer is pending. Keep Windows protections enabled. See the [Windows installation and signing notes](windows/README.md#smart-app-control-and-smartscreen).

## Features

- Paired device detection, connection management and device removal.
- Separate earbud and charging-case battery readings when reported by the hardware.
- Local battery history and configurable low-battery alerts.
- Volume, mute, audio profile and output selection.
- Noise cancellation, transparency, off and adaptive modes on compatible devices.
- Equalizer presets, custom eight-band EQ on selected Soundcore models, touch gesture configuration and wear detection.
- Supported spatial audio, low-latency and bass settings.
- Multipoint device management, locator tones and ear-tip fit tests for supported models.
- System tray access and a compact desktop interface.

## Compatibility

Advanced features depend on the headphones' model, firmware, active Bluetooth service and OS capabilities. The compatibility matrix is intentionally scoped to interfaces implemented in the current beta.

| Device family | Ubuntu | Windows |
| --- | --- | --- |
| Apple AirPods | AAP battery and compatible listening controls | System battery/audio; AAP driver required for advanced controls |
| OnePlus / OPPO / realme | Supported HeyMelody models | Supported HeyMelody models |
| Samsung Galaxy Buds | Experimental newer SPP models | Experimental newer SPP models |
| Soundcore | Experimental selected models | Experimental selected models |
| Other Bluetooth audio devices | System-reported audio and battery when available | System-reported audio and battery when available |

### AirPods on Windows

Noise control uses the Bluetooth Apple Accessory Protocol (AAP). Bud Desk supports a compatible registered AAP driver directly and can also communicate with a running NTPods daemon. A standalone driver-inclusive installer requires a production-signed, redistributable driver. See [Windows-specific documentation](windows/README.md) for implementation details.

## Project structure

```text
.
├── bud_desk.py              # Ubuntu GTK desktop application
├── devices.py               # BlueZ / system device discovery
├── airpods.py               # Linux Apple accessory protocol
├── oneplus.py               # HeyMelody protocol on Linux
├── artwork/                 # SVG device illustrations and icons
├── windows/                 # Qt app, Windows APIs and shared device controls
├── website/                 # Static product website and beta downloads
├── build-deb.sh             # Debian package builder
└── vercel.json              # Static website deployment configuration
```

## Development

### Ubuntu

Install the GTK, GNOME, BlueZ and UPower dependencies listed in [build-deb.sh](build-deb.sh). Run from the repository root using the system Python interpreter.

```bash
/usr/bin/python3 bud_desk.py
./build-deb.sh
```

### Windows

From PowerShell, with Python 3.10+ installed:

```powershell
cd windows
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bud_desk_win.py
```

Build a standalone Windows application with [build-exe.bat](windows/build-exe.bat). The [NSIS installer build script](windows/build-installer.sh) produces the distributable x64 installer on a Linux build machine with Python, pip and NSIS or Docker.

### Tests

```bash
/usr/bin/python3 -m unittest test_compatibility
/usr/bin/python3 -m unittest discover -s windows
```

Physical headset validation is ongoing. Automated tests use simulated device reports and verify protocol and state handling.

## Product website

The single-page landing site contains downloads, feature information, compatibility, limitations and FAQ. To preview locally:

```bash
python3 -m http.server 8000 --directory website
```

Open http://localhost:8000.

### Deploy to Vercel

1. Import this GitHub repository into Vercel.
2. Set Root Directory to `website` and choose the Other framework preset.
3. Set Output Directory to `.`. Leave Build Command and Install Command empty.
4. In the Vercel project dashboard, open **Analytics** and enable Web Analytics.
5. Deploy. Download buttons use the assets attached to the GitHub `v-2` release.

The static landing page loads Vercel's HTML analytics script. After deployment, visit the production site and check the Analytics dashboard for page views and visitors.

Alternatively, deploy from the repository root using the included `vercel.json`, which sets Output Directory to `website`.

### Publish the GitHub release

The [release workflow](.github/workflows/release.yml) builds both installers from the tagged source and attaches them with a SHA-256 checksum file and corresponding Qt source archives. The existing `v-1` beta keeps its original release assets. The workflow skips that tag.

For a new release, set the three-part application version in `VERSION` and point the README and website buttons at the new tag under GitHub Releases. Use the filenames `BudDesk-Setup-<version>.exe`, `bud-desk_<version>_all.deb` and `Bud-Desk-<version>-SHA256.txt`. Push a new tag beginning with `v` when ready to publish.

## Current limitations and roadmap

- Production-signed Windows AAP driver distribution and physical AirPods testing.
- Broader model and firmware compatibility testing across brands.
- Hearing assessment, firmware flashing and automatic cross-device handoff remain incomplete.
- Device-reported battery readings may be partial or unavailable depending on OS and hardware.

## Updates

Bud Desk checks public GitHub releases shortly after launch and every six hours while running. When a newer installer version is published, it displays a notification with a link to the release page. Updates are installed manually. The request includes no headphone information.

## Privacy

The product website uses [Vercel Web Analytics](https://vercel.com/docs/analytics/privacy-policy) for aggregate site traffic, including page views, referral sources, approximate location and browser/device information.


Battery history is stored locally on the user's device. Default history locations are the BudDesk folder under the Linux XDG state directory or Windows LocalAppData. Headphone state and commands travel over local Bluetooth and operating-system APIs.

## Contributions and feedback

When reporting an issue, include your OS version, headphone model, firmware version if known, steps to reproduce, expected behavior and actual behavior. Do not include device addresses, serial numbers or private logs unless needed and appropriately redacted.

## Acknowledgments

Protocol references and related open-source projects include [QuickBuds](https://github.com/spizganed/QuickBuds), [LibrePods](https://github.com/librepods-org/librepods), [Galaxy Buds Client](https://github.com/ThePBone/GalaxyBudsClient), and [NTPods](https://github.com/arctumn/ntpods). Python, GTK, Qt/PySide6, BlueZ and pycaw underpin the platform implementations.

## Licensing

Bud Desk uses MIT for its original interface, packaging, documentation and new artwork. The author's contributions to the vendor protocol modules use GPLv3, including the OnePlus drivers on both platforms. The combined application is distributed under GPLv3. The provenance notes identify third-party material still under review. This licensing update applies to this source revision. The published v-1 assets predate it. [License](LICENSE) · [Third-party notices and provenance](THIRD_PARTY_NOTICES.md)

The Windows installer uses LGPLv3 Qt libraries. New release builds also attach the pinned Qt Base, Qt SVG and Qt for Python source archives. Review the pending driver provenance and Windows binary redistribution items before publishing a new build.
