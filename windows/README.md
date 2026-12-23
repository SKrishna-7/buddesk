# Bud Desk for Windows

Native Windows 10/11 port of **Bud Desk** using Python, **PySide6** (Qt 6), Windows **BluetoothAPIs**, **SetupAPI**, **Core Audio (`pycaw` / `IPolicyConfig`)**, and **Winsock2 Bluetooth RFCOMM**.

## What’s Included
- **Device panel** — graphite theme, illustrated battery meters, volume and listening modes. Open ••• for paired devices, system settings, removal and Quit.
- **Bluetooth headphone discovery & controls** — lists paired headphones, displays Windows-reported battery (`DEVPKEY_Bluetooth_Battery`), connects/disconnects audio services, and removes/unpairs devices from Windows.
- **Windows Audio controls** — volume slider, mute toggle, **Audio profile** selector (switch between Stereo A2DP and Hands-Free HFP endpoints), and **Sound output** switcher (`IPolicyConfig::SetDefaultEndpoint`).
- **System tray icon** — minimizes cleanly to the Windows notification area with a live battery percentage badge and quick-action context menu.
- **HeyMelody RFCOMM listening controls** — noise cancellation / transparency / off, low-latency mode, dual-connection toggle, and connected device list for supported OnePlus, OPPO, and realme earbuds (using Winsock2 SDP lookup + `AF_BLUETOOTH` RFCOMM).
- **Windows Settings shortcuts** — opens `ms-settings:bluetooth` and `ms-settings:sound`.
- **Single-instance lock** — launching Bud Desk again brings the existing window to the front instead of creating duplicate tray icons.

Windows 0.4.0 also checks Plug and Play service records and active audio endpoints when classifying paired Bluetooth Classic headphones. OnePlus, OPPO and realme model names can trigger a HeyMelody check when the vendor service is missing from Windows’ installed profiles. Bud Desk checks the reported product ID before offering listening controls.

## Run on Windows
1. Install **Python 3.10+** from [python.org](https://www.python.org/downloads/windows/) (check **"Add python.exe to PATH"**).
2. Copy this `windows` folder to Windows (for example `C:\Users\shahi\Downloads\BudDesk-Windows`).
3. Double-click **`run.bat`**.
   - On first run, it creates `.venv`, installs `PySide6`, `pycaw`, and `comtypes`, and launches Bud Desk with no console window.

### Manual run
```powershell
py -3 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pythonw bud_desk_win.py
```

## Build a standalone `.exe`
Double-click **`build-exe.bat`** (on Windows). It packages the app using PyInstaller to:
```
dist\BudDesk.exe
```

## Run tests
```powershell
python -m unittest discover -s . -p "test_*.py" -v
```

## Platform notes
- **AirPods noise control on Windows** uses an already running NTPods daemon with its AAP driver. Connect one pair and use the same Bluetooth device name in Windows and NTPods. Bud Desk reads the daemon's state and sends its SetAnc command over local named pipes. The bridge reports requested modes optimistically. The driver is distributed separately by NTPods and currently lacks Microsoft production signing. Without it, the Windows audio controls and Windows-reported battery are available. [NTPods for Windows](https://github.com/arctumn/ntpods/tree/main/windows)
- **Connect / Disconnect:** Uses `BluetoothSetServiceState` for A2DP/HFP/HSP. Some Bluetooth stacks require toggling the device inside Windows Settings; when that happens, Bud Desk displays the Win32 error and provides the **Bluetooth settings** button.

## Device settings in 0.7.0

Open **Device settings & battery history** and choose a control, then a value and Save.
Bud Desk stores up to 500 readings per selected device locally in %LOCALAPPDATA%\BudDesk.
Low battery alerts start at 20%. Choose Off to disable alerts.

- Galaxy Buds using Samsung's newer SPP service can report battery, placement, EQ, listening modes and latency.
- Soundcore A3004, A3027, A3028, A3029, A3030, A3040 and A3936 have experimental state profiles. A3027 through A3030 offer eight-band custom EQ.
- Identified HeyMelody devices can expose firmware, equalizer presets, gestures, wear detection, bass and spatial settings. The available options depend on device replies. Remove both earbuds before using the locator tone.

Protocol references include [QuickBuds](https://github.com/spizganed/QuickBuds/tree/main/docs), [Galaxy Buds Client](https://github.com/ThePBone/GalaxyBudsClient) and [LibrePods](https://github.com/librepods-org/librepods).

In 0.8.1 Bud Desk can also open a registered NTPodsAAP-compatible Windows
driver directly, without the NTPods desktop software or background service.
If a daemon is already installed its IPC is preferred. The public preview
installer contains the user-mode transport only. A standalone production
distribution requires a redistributable Microsoft-signed driver package.

For the driver-inclusive release, run build-driver-component.ps1 on Windows
with the authorized, production-signed NTPodsAAP-compatible INF/CAT/SYS
package, then set AAP_DRIVER_SETUP to the resulting helper when running
build-installer.sh. The script checks the Microsoft catalog signature and
kernel-policy membership of the INF and SYS. Setup stages the verified files
through Windows Plug and Play with elevation. Authorize redistribution before
publishing. Test ANC on a clean Windows PC with Secure Boot enabled.

## License

The packaged app combines MIT-licensed Bud Desk interface code and GPLv3
vendor integrations. See the installed LICENSE and THIRD_PARTY_NOTICES.md
for scope, library licenses and source access. Use the NSIS release build
for distribution. The PyInstaller batch file is a local development build.

## Signing a Windows installer

On the publisher's Windows signing machine, use a publicly trusted code-signing
certificate accessible through CurrentUser's Personal certificate store. Install
the Windows SDK and run this in a PowerShell session with SignTool on PATH.

```powershell
.\windows\sign-installer.ps1 -Installer .\dist\BudDesk-Setup-0.8.1.exe -Thumbprint $publisherThumbprint -TimestampUrl $issuerTimestampUrl
```

Supply the certificate thumbprint and the issuer's RFC 3161 timestamp service.
Generate release checksums from the signed file. The Linux release workflow
currently rebuilds the installer and does not use a locally signed copy.
Configure the publisher's signing service in that workflow before the checksum
step to distribute signed tag builds.

## Smart App Control and SmartScreen

The v-1 installer is unsigned. Windows may report either of these messages:

- **Smart App Control blocked an app that may be unsafe.** Windows could not
  establish trust in the installer. Smart App Control has no individual-app
  exception. Keep Smart App Control enabled and wait for a trusted release.
- **Windows protected your PC.** SmartScreen does reputation checks on downloaded
  applications. A new signed version may still show a reputation warning.

The release publisher needs a public-trust code signing identity. Sign the
installer and uninstaller, verify the signatures of the bundled executables and
libraries, timestamp the signatures, and calculate checksums after signing.
Test install, launch and uninstall on Windows 11 with Smart App Control enabled.

For open-source projects, [SignPath Foundation](https://signpath.org/) offers
free signing subject to its [eligibility conditions](https://signpath.org/terms).
Bud Desk has not enrolled. Resolve the outstanding license provenance and
redistribution items in THIRD_PARTY_NOTICES.md before applying. A commercial
publicly trusted code-signing certificate is another option. Microsoft's
Artifact Signing service has geographic eligibility restrictions.

[Microsoft signing guidance](https://learn.microsoft.com/windows/apps/develop/smart-app-control/code-signing-for-smart-app-control)
