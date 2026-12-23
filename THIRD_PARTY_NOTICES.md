# Bud Desk license and provenance

The accompanying LICENSE defines the MIT and GPLv3 grants for Bud Desk. Paths below
refer to the source repository. The Windows installer places the Windows Python
files directly in its application directory.

## Artwork

The waveform logo, earbud, case, over-ear headphones and four listening-mode
drawings were created as SVG paths and shapes for this revision. The website
uses copies of those SVGs. The Windows ICO was rendered from the logo. The
website screenshot is a rendering of Bud Desk's Qt window with simulated device
readings. Platform and device names identify compatible products. The website
requests DM Sans and Space Grotesk from Google Fonts at display time.

## Pending provenance

| Files | Origin recorded in the review | Outstanding provenance work |
| --- | --- | --- |
| oneplus.py, windows/oneplus_win.py, windows/bud_tools.py | Both transports use the QuickBuds model catalog. The shared controls cite the OPPO protocol notes for capability groups and setting slots. | Trace the 25 profiles, feature groups and EQ mappings, and confirm authorship of each implementation. Resolve any adapted material with permission or an independently sourced equivalent. |
| windows/galaxy.py, windows/soundcore.py | Samsung packet framing and status fields were reviewed against GalaxyBudsClient. Soundcore layouts reference OpenSCQ30 and QuickBuds. | Confirm parser authorship and the source of the seven Soundcore layouts. |
| airpods.py, windows/airpods_meta.py, windows/aap_device.py | AAP packet fields and Windows interface details were reviewed against LibrePods and NTPods. | Confirm authorship of the packet handlers, pipe adapter and driver interface implementation. |

QuickBuds credits copyright (C) 2026 spizganed, with contributors retaining
copyright in their work, and specifies GPLv3 or later. Its Soundcore work
credits Kyle Scheuing's OpenSCQ30, whose workspace specifies GPLv3 or later.
LibrePods credits copyright (C) 2025 LibrePods contributors. NTPods credits
LibrePods as its origin. GalaxyBudsClient credits its contributors under GPLv3.
These notices acknowledge the references used for compatibility research.

A protocol reference
records technical provenance. It does not establish ownership of a Bud Desk
implementation or permission to relicense an upstream contribution.

Reviewed revisions: [QuickBuds](https://github.com/spizganed/QuickBuds/tree/368291b214c3235864d635dfacdeba1b70ec1d4b),
[GalaxyBudsClient](https://github.com/ThePBone/GalaxyBudsClient/tree/9896f5eac3bee0a45e4e29f1fceb265dce0935f7),
[OpenSCQ30](https://github.com/Oppzippy/OpenSCQ30/tree/b9d2bab0ce94dfd4cfe24ecded80b8c50150f817),
[LibrePods](https://github.com/librepods-org/librepods/tree/89356c08cea3db0b6b54792d9329d09a87cc85fa)
and [NTPods](https://github.com/arctumn/ntpods/tree/188e45df20259b616ce155be812086259d1a2488).

## Windows installer dependencies

- CPython 3.12.8 and its bundled libraries carry notices in python/LICENSE.txt.
- pycaw 20260927 and comtypes 1.5.0 use MIT. psutil 7.2.2 uses BSD-3-Clause.
  Bud Desk uses pycaw’s IPolicyConfig declaration for default output selection.
  Their upstream notices accompany their installed .dist-info directories in
  python/Lib/site-packages.
- Bud Desk uses Qt, PySide6 Essentials and Shiboken6 6.12.1 under LGPLv3.
  See licenses/LGPL-3.0.txt and licenses/GPL-3.0.txt. The packaged Qt modules
  are Core, Gui, Widgets, Network, OpenGL, Svg and SvgWidgets. The plugins
  provide Windows platform and style integration, image and icon decoding, and TLS.
  The wheels include their upstream software bills of materials in .dist-info/sboms.
- The Qt DLLs, plugins and Python binding modules are dynamically loaded.
  To use a modified compatible build, exit Bud Desk, back up the installed files,
  replace the corresponding files in python/Lib/site-packages/PySide6 and
  shiboken6, and relaunch. You may debug modifications to these libraries.
- The Qt for Python source (including Shiboken), Qt Base and Qt SVG archives
  for 6.12.1 accompany new Windows releases built by the release workflow.
  Verify correspondence to the pinned wheel binaries, including any upstream
  patches and build inputs, before publishing.
  The checksums are recorded in windows/qt-sources.sha256.
  [Qt for Python sources](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/)
  and [Qt module sources](https://download.qt.io/archive/qt/6.12/6.12.1/submodules/).
- The wheels also contain Microsoft's Visual C++ runtime DLLs and a Mesa 11.2.2
  software OpenGL DLL (opengl32sw.dll). These have separate redistribution
  terms. Qt’s published renderer notices are in licenses/Mesa-llvmpipe.txt.
  Verify the exact binary coverage and the distributor’s entitlement for the
  Microsoft runtime before publishing the Windows installer.
- An optional externally supplied AAP kernel driver requires its own license,
  notices and redistribution authorization. The default installer ships the
  Python client.

## Application source

For releases built with these notices, the complete Bud Desk source and
packaging scripts are in the matching GitHub release tag. For example, use
the **Source code** archives alongside the installers. When redistributing a
modified combined application, provide its matching source under GPLv3 and
preserve the applicable notices.

## Ubuntu package

Ubuntu supplies Python, GTK, GNOME, BlueZ and their dependencies as separate
system packages. Their distribution notices are available under /usr/share/doc.
