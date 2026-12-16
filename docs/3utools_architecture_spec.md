# 3uTools reference behavior and Docklane architecture

This specification describes the Windows v9.13 reference and the independent Linux implementation. It is the handoff between binary inspection and implementation. The Linux app uses public libraries and an original interface.

## Evidence and boundaries

The local installer is `3uTools_v9.13.013_Setup_x64.exe`. The embedded `3uTools.exe` is a 64-bit Windows PE with SHA-256 `1d9cd902ee8c979ecacad1f3066eb0a19dc547f7f9419c0f8aea0c4c7fc843cd`. Relevant companions include `idm_info.dll`, `idm_fm.dll`, `idm_app.dll`, `idm_media.dll`, `idm_datamgr.dll`, `idm_backup.dll`, `idm_sync.dll`, `idm_other.dll`, and the Windows flash helper. REA PE evidence includes `ev_09f748b00b67d0ba3b22b4b0d54224a33f9c97485fb84b82ae73fb10d47e8295` for the executable and `ev_16148c5adb9a8c724122521a2b9961677ce2eca161542cf571011742599c4` for the info DLL.

Evidence levels:

- **Static call** identifies an argument and its handling in a binary. **Static candidate** identifies an import, export, or literal whose role has not been established.
- **Upstream** describes public Linux library behavior that can be used independently. **Observed** requires a controlled reference or replacement run with the device model, iOS build, starting state, actions, and result recorded.
- **Unresolved** identifies missing evidence. This environment exposes no USB bus, has no running Windows reference session, and lacks a configured deep REA provider. Header, symbol, string and disassembly evidence is available. Runtime results, exact private field lists, and exact vendor computations remain incomplete.

Analysis and application source stay separate. Protocol identifiers and observable states may appear in this specification. Keep binaries, decompiler output, captures, credentials, factory responses, and identifying sample data out of the source repository. Use fixture values invented for testing. Exploit-based jailbreaking, security bypasses, and licensing or DRM circumvention are out of scope.

## 1. Device overview and telemetry

| Evidence | Scope |
| --- | --- |
| Static call | In `idm_info.dll` at `0x180011fb8`, the named Lockdown value request receives `RegulatoryModelNumber` and a null domain. This is the A-number request, independent of the sales model. |
| Static candidates | The info DLL contains `ActivationState`, `UniqueChipID`, `MLBSerialNumber`, `BatteryCurrentCapacity`, `TotalDataAvailable`, `com.apple.disk_usage`, `com.apple.disk_usage.factory` and `com.apple.mobile.battery`. Their presence does not establish a complete call schedule or grant access to restricted fields. |
| Upstream implementation | Watch USB attachment and detachment through the host usbmuxd socket. Use paired Lockdown to read root values and the disk and battery domains. Read `ProductType`, `DeviceName`, `ProductVersion`, `BuildVersion`, `SerialNumber`, `UniqueDeviceID`, `UniqueChipID`, `ActivationState`, `HardwareModel`, `ModelNumber` and `RegionInfo` when returned. Query `RegulatoryModelNumber` explicitly if absent. Keep storage bytes and format units at presentation. |

States are USB unavailable, no device, awaiting trust, connected, and disconnected. Treat missing values as unavailable. An activation state is separate from Activation Lock. Jailbreak status remains undetermined absent a verified read-only signal.

## 2. Hardware verification

The reference product describes comparing the live reading to a factory value. The executable references a vendor inspection page and device-check endpoint. Static candidates include `BatterySerialNumber`, `MLBSerialNumber`, `FrontFacingCameraModuleSerialNumber`, `RearFacingCameraModuleSerialNumber`, `PanelSerialNumber`, `RawPanelSerialNumber`, and biometric-related component fields. The per-model lookup order, authorized factory record source, transport response schema, status labels, and scoring formula require further observation. A component name alone does not establish that its serial is readable or that a reported value describes the installed hardware.

Docklane records the source of each available reading and compares a serial only with a reference for the same device and field. A match is unchanged, a mismatch is changed, and an inaccessible value is unverifiable. Preserve compatibility with Docklane version 1 and 2 local reference files. Report configured component values separately from physically read serials when both are available. A local baseline describes the time it was saved. Ex-factory data and authenticity scores require independently verified, authorized evidence. [3uTools reference](https://www.3u.com/tutorial/articles/7614/)

## 3. Battery and diagnostics

REA-assisted disassembly of `idm_info.dll` shows I/O Registry class queries from the battery reader for `IOPMPowerSource` and `AppleSmartBatteryPack` at `0x180014153` and `0x180014233`. The DLL contains `BatteryCurrentCapacity`, `BatterySerialNumber`, `DesignCapacity`, `NominalChargeCapacity`, `AppleRawMaxCapacity`, `CycleCount`, and `Temperature`. Record the exact pairings of keys with service responses, raw numeric units, and Windows thresholds during a controlled run. Static literals do not establish the vendor's rounding, temperature conversion, or health formula.

Read charge percentage and charging state from `com.apple.mobile.battery`. Use the public diagnostics relay for GasGauge and supported registry queries. Keep raw values with their source. Display a directly reported maximum-capacity percentage when present. An independently derived capacity percentage may be labeled as an estimate only when numerator and denominator have verified matching units. Current charge, design capacity, nominal charge capacity, and maximum health are distinct.

## 4. Apps, files, and photos

The reference file module exports directory listing, upload, download, rename and deletion operations and contains the normal AFC service identifier. The app module contains the installation-proxy service identifier and application lifecycle notifications. Media and sync helpers contain AFC and other Apple media service references. A complete mode-specific Windows command trace is unresolved.

Use regular AFC within the device-exposed media namespace. Begin photo browsing at `/DCIM` where accessible. Validate paths, avoid following device symlinks, and stage transfers before final publication. A failed or cancelled transfer must leave an explicit incomplete file or clean its staging data. For apps, query installation proxy and accept user-supplied signed IPA files subject to device provisioning enforcement. Separate browse and export from operations that modify the phone.

## 5. Backup and firmware

The reference backup DLL exposes backup and restore and contains `com.apple.mobilebackup2`, notification proxy, and sync lifecycle names. The flash helper can be identified statically. Windows restore modes, progress mapping, download selection, fallback logic, and disconnect behavior require live runs.

Use published MobileBackup2 interfaces for local backup, retaining the phone's configured encryption. Start with local IPSW manifest inspection and IPSW.me catalog metadata. Treat catalog signing labels as advisory. Use the upstream restore path with Apple validation for the chosen device and build. Require verified device targeting and explicit erase confirmation for restore. [Public firmware catalog integration](https://cgit.libimobiledevice.org/idevicerestore.git/tree/src/ipsw.c)

## 6. Toolbox

The reference toolbox DLL exports screenshot and log lifecycle operations and contains `com.apple.mobile.screenshotr` and `com.apple.syslog_relay`. The file helper references the crash report copy service, and the info helper exports reboot and recovery actions. Treat service availability as model, iOS, and trust dependent.

Implement bounded or cancellable syslog streaming, supported screenshots, crash export that preserves device files, and explicit reboot and recovery operations. Detect DFU when available and rely on the supported hardware entry workflow. Additional traces must record connection changes, unsupported services, and cancellation behavior.

## Linux application contract

Build on the `cleanroom/pymobiledevice3` branch with new `backend/` and `frontend/` packages. Pin pymobiledevice3 11.77.5 as the initial adapter and use the host usbmuxd daemon. Keep all USB and network operations off the GTK event thread. Public JSON reports have a schema version, device identity, field readings, provenance, reference results, and unavailable statuses. Report consumers can distinguish an unavailable value from zero or false. Saved v1 and v2 references are input formats. [pymobiledevice3 release](https://pypi.org/project/pymobiledevice3/11.77.5/)

Ship a native GTK workspace with Info & Verification, Apps, Photos & Files, Backup & Flash, and Toolbox. The status area displays the selected model, iOS build, charge percentage, and data-volume usage. Local fixtures verify parsing, errors, cancellation, path confinement, and report behavior. Windows comparison and Linux USB tests establish live parity. Keep disruptive operations behind explicit capability and acceptance gates, using a separate device for writes, reboot, recovery, restore, and erase. The everyday iPhone is reserved for read-only operations and backup creation.

Release target is GPL-3.0, with a portable Linux build and clean install and launch checks on Fedora, Ubuntu LTS, Debian stable, and Arch on x86-64, plus Fedora and Ubuntu LTS on ARM64.
