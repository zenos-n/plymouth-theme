# ZenOS boot resources

External source owner for the restored `1.0.0Nb` Plymouth animation, installer
GRUB/Syslinux themes, and installed rEFInd picker. No host configuration lives
here. The former compat recipe remains main's responsibility to retire when
pinning this source through ZPKG.

## Publishing Source

The existing upstream repository is `https://github.com/zenos-n/plymouth-theme`.
The publishing checkout is `/tmp/opencode/plymouth-publish`, cloned from that
repository's `main` branch at `e6478d286075ec85ca8827d3625ed7ecd508c656`.
The restored files were prepared in `/home/doromiert/Projects/zenos-plymouth`,
which is a source directory, not a Git checkout. Publish from the cloned
checkout, not from that old directory. No new repository namespace is needed.

Only the restoration-owned `assets/`, `scripts/`, `package.nix`, `tests/`,
`icons/`, and this README are overlaid. The upstream icons and
`scripts/zenos.script` retain their original bytes. Main owns review, commit,
publication, the ZPKG source pin, and removal of the duplicate compat recipe.

## Provenance

- `assets/refind` was extracted with `git archive` from `zenos-next` commit
  `c24244cbf`. All historical images and the theme file retain their original
  bytes. `refind.conf` adds only the `EFI/zenos` scan exclusion for our namespace;
  the new `zenos-entries.conf` uses that namespace for its icon and GRUB loader.
- `icons/` and `scripts/zenos.script` are unchanged from `zenos-n/plymouth-theme`
  commit `e6478d286075ec85ca8827d3625ed7ecd508c656`, the baseline's locked input
  with NAR hash `sha256-ltX1704M5umTuq78HfapUdUHB1Esfa8PUoSsk7Tg1DU=`.
- `scripts/render.sh`, `assets/grub-theme.txt`, and `assets/syslinux-theme.cfg`
  transcribe the renderer/theme definitions from the baseline
  `packages/zenos-plymouth.nix` and `profiles/installer-iso.nix`.
- Fonts remain Nixpkgs `atkinson-hyperlegible`, regular and bold OpenType.
  Plymouth's watermark remains the ZenOS logo, regardless of the device icon.
  Default glow remains `C532FF`. No logo/background/font redesign is included.
- Upstream source has no license file. The package is conservatively marked
  unfree rather than inventing an asset redistribution license.

## Package and Wiring

`pkgs.callPackage ./package.nix { }` produces:

- `out/share/plymouth/themes/zenos`: the complete script theme and rendered PNGs.
- `boot/share/zenos/boot/grub`: the baseline GRUB theme, header, PF2 font,
  selection/progress graphics, and BIOS/EFI backgrounds.
- `boot/share/zenos/boot/refind`: original picker resources and a new manual
  ZenOS entry whose submenu chainloads GRUB's generation/recovery menu.
- `boot/bin/zenos-install-refind --esp /boot`: post-GRUB deployment tool.

Supported overrides are `distroName`, `releaseVersion`, `deviceName`, `icon`,
and `color`. The current public Plymouth argument names are retained. Defaults
are ZenOS / `1.0.0Nb` / ZenOS / negzero / `C532FF`.

Main can bind the resulting ZPKG derivation as `bootPackage`:

```nix
bootHooks = import "${zenpkgs}/lib/installer-boot.nix" {
  inherit pkgs bootPackage;
};
```

Import `bootHooks.common` and `bootHooks.iso` for the live ISO. Import
`bootHooks.common` and `bootHooks.installed` for both installed OOBE and final
desktop stages. `installed` requires the current removable UEFI GRUB setup
with EFI-variable writes disabled; it does not select or replace that backend.
It installs via `boot.loader.grub.extraInstallCommands`, after GRUB has written
its real generation configuration, not via a separate activation service.

Keep Setup handoff, `/boot` ESP configuration, first-boot services, generation
retention, and host/image wiring under their current ownership. No old
`zenos.platform.refind` schema or ZenBoot activation hook is needed.

## Installed Behavior

The deployment saves the actual GRUB removable EFI executable to
`/EFI/zenos/grubx64.efi`, then installs rEFInd at `/EFI/BOOT/BOOTX64.EFI` and
`/EFI/zenos/refind/refind_x64.efi`. Both launch directories receive the complete
relative-path theme/configuration so neither falls back to default scanning.
The original GRUB config, generations, kernel options, and other OS directories
are untouched. Firmware's file browser can still launch the saved GRUB directly.
Shared `/EFI/refind` is never read or written by deployment, so an unrelated
rEFInd installation and its configuration remain intact.

Repeated rebuilds preserve the saved GRUB if NixOS skipped EFI reinstallation.
GRUB upgrades replace that saved executable. Writes use temporary files and
atomic renames; the firmware fallback changes only after its dependencies exist.
Before any boot file changes, `/EFI/zenos/refind-deployment.json` durably records
ownership and the SHA-256 digests of existing and pending managed files/loaders.
After all writes complete, it records the completed state. If upgrade A-to-B
stops after the removable picker becomes B but the named picker is still A,
a subsequent request for A recognizes pending B from the journal, preserves the
actual saved GRUB, and restores A to both picker locations.

An existing target other than the removable GRUB executable must match a recorded
managed-file digest before it can be overwritten. This includes configuration
and theme files under `/EFI/BOOT`. Unowned namespace collisions, independently
modified managed files, or an invalid journal cause refusal before boot-file
writes. Existing deployments without a journal are not silently adopted. Keep
the journal with the ESP when restoring backups; its digests detect mismatched
files, but are not authentication against someone able to rewrite the ESP.

The internal hook requires a mounted FAT ESP. The Python tool intentionally
accepts directory fixtures for acceptance testing and must not be invoked on
an unmounted real ESP.

The main ZenOS entry and its `Generations and recovery` submenu both open
GRUB's authoritative menu (default five-second timeout). Individual numbered
generations are selected there, not duplicated as direct-kernel rEFInd entries.
No historical hardware-specific forced kernel options are restored.

Scanning stays `external, optical, manual`. No installer runs `refind-install`,
`efibootmgr`, or writes efivars. rEFInd retains baseline `use_nvram false` and
gets writable `vars` directories. Stock rEFInd can fall back to NVRAM at boot
if all its disk variable storage fails; this is an upstream limitation, not a
claim of a firmware-level write prohibition. Secure Boot signing/enrollment,
ARM/32-bit UEFI, and BIOS-installed systems are outside this restoration.

## Acceptance

Run tests only inside the separate acceptance VM assigned by main (SSH 2225),
never the user's VM or the workstation:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

The suite uses temporary directory ESP fixtures, not the VM's mounted ESP.
It covers fresh installation, repeated rebuilds, GRUB/rEFInd upgrades, missing
fallback/configuration, non-GRUB and wrong-architecture rejection, symlink
rejection, interrupted deployment, both rEFInd launch paths, and scan policy.
It also covers preservation of foreign `/EFI/refind`, refusal of unowned named
picker/removable configuration targets, A-after-interrupted-B rollback, modified
saved GRUB/configuration, corrupt journals, and failure to persist pending state.

`zenpkgs/tests/installer-boot.nix { inherit pkgs bootPackage; }` is the matching
Nix evaluation contract for the live and installed hooks. Evaluate it in that
same acceptance VM. It checks Plymouth/theme wiring, the removable no-NVRAM
GRUB contract, the post-install hook, and absence of unrelated daemon enables.

These unit cases do not establish boot acceptance. Main's dedicated VM must
separately verify ISO UEFI GRUB and BIOS Syslinux visuals, Plymouth through
Setup handoff, installed picker mouse/keyboard behavior, the generation menu
with at least two real generations, direct GRUB fallback boot, normal rebuild
and reboot, OOBE-to-desktop transition, and absence of unexpected EFI-variable
changes. Capture screenshots at the actual boot stages before claiming parity.
