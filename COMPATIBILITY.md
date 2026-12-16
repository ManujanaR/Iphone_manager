# Reference evidence and compatibility

The supplied Windows v9.13.013 installer contains a 32-bit launcher and a 64-bit `3uTools.exe`. REA verified the application as PE x86-64. Its SHA-256 is `1d9cd902ee8c979ecacad1f3066eb0a19dc547f7f9419c0f8aea0c4c7fc843cd`. The application imports Qt 5 and bundled device information, data manager, file manager, media, sync, and backup modules. The archive also contains separate `3uViewer.exe` and `iTunesFlash.exe` helpers.

These static observations establish feature candidates. Windows runtime behavior and Linux v9.05 behavior still need comparison against an actual device.

| Reference workflow | Docklane implementation | Verification |
| --- | --- | --- |
| USB detection, trust, pairing | Explicit per-device discovery and pairing | Fixture tests. Real iPhone pending. |
| Device information | Name, model, hardware and iOS version from Lockdown | Fixture tests. Real iPhone pending. |
| Photo and media transfer | Read-only AFC export to the Linux computer | Fixture tests. Real iPhone pending. File import and on-device management pending. |
| Local backup | MobileBackup2 with a new folder per backup | Fixture tests. Real iPhone pending. |
| Apps and diagnostics | View installed apps and diagnostics returned by the device | Real iPhone pending. App management and verification report parity pending. |
| Backup restore, firmware restore, erase | Unavailable in the app | Requires a separate test device. |
| Other toolbox utilities and managed services | Pending reference inventory | Establish requirements and observed outcomes before claiming parity. |

The everyday iPhone is the test device for USB, pairing, device info, read-only diagnostics, photo export, and backup creation only. Use a separate test device for device writes, restore, and erase workflows. No physical USB access is available in the current development environment.
