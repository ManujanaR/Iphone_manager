# Reference evidence and compatibility

The supplied Windows v9.13.013 installer contains a 32-bit launcher and a 64-bit `3uTools.exe`. REA verified the application as PE x86-64. Its SHA-256 is `1d9cd902ee8c979ecacad1f3066eb0a19dc547f7f9419c0f8aea0c4c7fc843cd`. The application imports Qt 5 and bundled device information, data manager, file manager, media, sync, and backup modules. The archive also contains separate `3uViewer.exe` and `iTunesFlash.exe` helpers.

These static observations establish feature candidates. Windows runtime behavior and Linux v9.05 behavior still need comparison against an actual device.

The file manager exports operations for directory listing, capacity, upload, download, and deletion. The media module exposes photo and ringtone operations and playlist management. The backup module has backup and restore, password management, and erase entry points. The toolbox module exposes screenshots, a running-process query, and start, wait, and stop operations for logs. The app module exports configuration-profile installation. These exports identify the scope to check on the reference builds.

The Windows verification flow references the vendor inspection page and a device-check web endpoint in `3uTools.exe`. The bundled `idm_info.dll` battery reader queries I/O Registry by class for `IOPMPowerSource` and `AppleSmartBatteryPack`. Its calls are at `0x180014153` and `0x180014233`, respectively. The call at `0x180011fb8` requests `RegulatoryModelNumber` through Lockdown without a domain. Docklane tries that targeted lookup when the A-number is missing from bulk device information, with read-only I/O Registry and MobileGestalt fallbacks. The original Windows network requests and factory record responses remain unverified. [3uTools verification documentation](https://www.3u.com/tutorial/articles/7614/)

| Reference workflow | Docklane implementation | Verification |
| --- | --- | --- |
| USB detection, trust, pairing | Explicit per-device discovery and pairing | Fixture tests. Real iPhone pending. |
| Device information and battery details | Dashboard with identity, model photography, iOS version, charge and storage, plus battery capacity, cycles, and serial when exposed | Fixture tests. Live model-photo download and dashboard hardware checks pending. |
| Photo and media transfer | Read-only AFC export to the Linux computer | Fixture tests. Real iPhone pending. File import and on-device management pending. |
| Local backup | MobileBackup2 with a new folder per backup | Fixture tests. Real iPhone pending. |
| Apps and diagnostics | View installed apps and diagnostics returned by the device | Signed app install, update and removal require supported deployment and testing on a separate device. |
| Parts verification | Show a verification table with device details, storage, component serials, and battery statistics exposed over USB. Compare device identifiers and serials against a local reference and export the report as HTML. | Fixture tests. Live availability varies by device and iOS. Factory records and Apple repair history are unavailable through this workflow. |
| Screen capture and logs | Capture screenshots, list processes, and export a recent log archive through supported services | Live screen, recording, and streaming logs are pending. Device services determine availability. |
| Ringtones and media tools | Create a local M4R from the first 30 seconds of a selected audio file | Local conversion tested with FFmpeg. Ringtone sync, audio tags, media conversion, photo compression and deduplication are pending. |
| Firmware browsing and import | Inspect a local IPSW, display version and build, and check the selected USB model against the manifest | Fixture tests. Online firmware browsing and Apple signing checks are pending. |
| Backup restore, firmware restore, erase | Unavailable in the app | Requires a separate test device. |
| Contacts, migration, books and music management | Pending | Observe reference behavior and validate safe reads and supported writes on test hardware. |
| App catalog, accessory lookup, cloud and factory records | Pending provider investigation | Requires an authorized service or supported public interface and live verification. |
| Other toolbox tasks | Device-side settings and batch actions are pending | Observe supported actions on test hardware. Jailbreak exploits and security bypasses are outside implementation scope. |

The everyday iPhone is the test device for USB, pairing, device info, read-only diagnostics, photo export, and backup creation only. Use a separate test device for device writes, restore, and erase workflows. No physical USB access is available in the current development environment.
