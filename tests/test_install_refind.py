"""Run only in the dedicated acceptance VM, using temporary ESP fixtures."""

import importlib.util
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("install_refind", ROOT / "scripts/install-refind.py")
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


def efi(marker):
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 128)
    data[128:132] = b"PE\0\0"
    struct.pack_into("<H", data, 132, 0x8664)
    struct.pack_into("<H", data, 152, 0x20B)
    struct.pack_into("<H", data, 220, 10)
    return bytes(data) + marker


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.esp = self.root / "esp"
        self.fallback = self.esp / "EFI/boot/bootx64.efi"
        self.fallback.parent.mkdir(parents=True)
        self.grub = efi(b"GRUB baseline")
        self.fallback.write_bytes(self.grub)
        self.grub_config = self.esp / "grub/grub.cfg"
        self.grub_config.parent.mkdir()
        self.grub_config.write_text("menuentry 'ZenOS' {}\nsubmenu 'Generations' {}\n")
        self.saved = self.esp / "EFI/zenos/grubx64.efi"
        self.named = self.esp / "EFI/zenos/refind/refind_x64.efi"
        self.journal = self.esp / "EFI/zenos/refind-deployment.json"
        self.binary = self.root / "refind_x64.efi"
        self.binary.write_bytes(efi(b"rEFInd one"))
        self.resources = ROOT / "assets/refind"

    def deploy(self):
        installer.deploy(self.esp, self.resources, self.binary)

    def test_fresh_install_preserves_grub_and_both_launch_locations(self):
        original_config = self.grub_config.read_bytes()
        self.deploy()
        self.assertEqual(self.saved.read_bytes(), self.grub)
        self.assertEqual(self.fallback.read_bytes(), self.binary.read_bytes())
        self.assertEqual(self.grub_config.read_bytes(), original_config)
        for directory in ("EFI/zenos/refind", "EFI/boot"):
            for source in self.resources.rglob("*"):
                if source.is_file():
                    self.assertEqual(
                        (self.esp / directory / source.relative_to(self.resources)).read_bytes(),
                        source.read_bytes(),
                    )
            self.assertTrue((self.esp / directory / "vars").is_dir())
        self.assertFalse((self.esp / "EFI/BOOT").exists())

    def test_rebuild_does_not_back_up_refind_as_grub(self):
        self.deploy()
        self.deploy()
        self.assertEqual(self.saved.read_bytes(), self.grub)

    def test_grub_upgrade_updates_saved_loader(self):
        self.deploy()
        updated = efi(b"GRUB updated")
        self.fallback.write_bytes(updated)
        self.deploy()
        self.assertEqual(self.saved.read_bytes(), updated)

    def test_refind_upgrade_preserves_saved_grub(self):
        self.deploy()
        self.binary.write_bytes(efi(b"rEFInd two"))
        self.deploy()
        self.assertEqual(self.saved.read_bytes(), self.grub)
        self.assertEqual(self.fallback.read_bytes(), self.binary.read_bytes())

    def test_missing_backup_on_rebuild_fails_without_touching_picker(self):
        self.deploy()
        self.saved.unlink()
        with self.assertRaisesRegex(RuntimeError, "fallback is missing"):
            self.deploy()
        self.assertEqual(self.fallback.read_bytes(), self.binary.read_bytes())

    def test_foreign_loader_is_not_overwritten(self):
        foreign = efi(b"foreign loader")
        self.fallback.write_bytes(foreign)
        with self.assertRaisesRegex(RuntimeError, "not GRUB"):
            self.deploy()
        self.assertEqual(self.fallback.read_bytes(), foreign)
        self.assertFalse(self.saved.exists())

    def test_wrong_architecture_is_rejected(self):
        data = bytearray(efi(b"GRUB"))
        struct.pack_into("<H", data, 132, 0xAA64)
        self.fallback.write_bytes(data)
        with self.assertRaisesRegex(RuntimeError, "x86_64 EFI"):
            self.deploy()
        self.assertFalse(self.saved.exists())

    def test_missing_generation_config_is_rejected(self):
        self.grub_config.unlink()
        with self.assertRaisesRegex(RuntimeError, "generation configuration"):
            self.deploy()
        self.assertEqual(self.fallback.read_bytes(), self.grub)

    def test_symlinked_target_is_rejected_before_writes(self):
        (self.esp / "EFI/zenos").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, "symlink in ESP"):
            self.deploy()
        self.assertFalse(self.saved.exists())

    def test_resource_failure_keeps_firmware_fallback(self):
        original = installer.atomic_write

        def fail_resource(path, data):
            if path.name == "theme.conf":
                raise OSError("simulated disk full")
            original(path, data)

        with patch.object(installer, "atomic_write", side_effect=fail_resource):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.deploy()
        self.assertEqual(self.saved.read_bytes(), self.grub)
        self.assertEqual(self.fallback.read_bytes(), self.grub)
        self.deploy()
        self.assertEqual(self.fallback.read_bytes(), self.binary.read_bytes())

    def test_interrupted_upgrade_after_fallback_switch_is_retryable(self):
        self.deploy()
        self.binary.write_bytes(efi(b"rEFInd two"))
        original = installer.atomic_write

        def fail_named_picker(path, data):
            if path.name == "refind_x64.efi":
                raise OSError("simulated interrupted upgrade")
            original(path, data)

        with patch.object(installer, "atomic_write", side_effect=fail_named_picker):
            with self.assertRaisesRegex(OSError, "interrupted upgrade"):
                self.deploy()
        self.deploy()
        self.assertEqual(self.saved.read_bytes(), self.grub)

    def test_scan_and_chainload_contract(self):
        config = (self.resources / "refind.conf").read_text()
        self.assertIn("scanfor external, optical, manual\n", config)
        self.assertIn("use_nvram false\n", config)
        self.assertIn("EFI/nixos,EFI/zenos\n", config)
        entries = (self.resources / "zenos-entries.conf").read_text()
        self.assertIn('submenuentry "Generations and recovery"', entries)
        self.assertEqual(entries.count("loader /EFI/zenos/grubx64.efi"), 2)
        self.assertNotIn("initrd ", entries)
        self.assertNotIn("options ", entries)
        self.assertIn("icon /EFI/zenos/refind/themes/zenos-picker/icons/os_zenos.png", entries)

    def test_foreign_named_refind_is_untouched(self):
        foreign = self.esp / "EFI/refind"
        (foreign / "themes/custom").mkdir(parents=True)
        (foreign / "refind_x64.efi").write_bytes(efi(b"foreign rEFInd"))
        (foreign / "refind.conf").write_text("scanfor internal\ntimeout 42\n")
        (foreign / "themes/custom/theme.conf").write_text("# unrelated theme\n")
        before = {p.relative_to(foreign): p.read_bytes() for p in foreign.rglob("*") if p.is_file()}
        self.deploy()
        self.binary.write_bytes(efi(b"rEFInd upgraded"))
        self.deploy()
        after = {p.relative_to(foreign): p.read_bytes() for p in foreign.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(self.named.read_bytes(), self.binary.read_bytes())
        self.assertEqual(self.saved.read_bytes(), self.grub)

    def test_unowned_zenos_named_directory_is_rejected(self):
        self.named.parent.mkdir(parents=True)
        self.named.write_bytes(efi(b"foreign named picker"))
        with self.assertRaisesRegex(RuntimeError, "unowned ZenOS picker directory"):
            self.deploy()
        self.assertEqual(self.named.read_bytes(), efi(b"foreign named picker"))
        self.assertEqual(self.fallback.read_bytes(), self.grub)
        self.assertFalse(self.journal.exists())

    def test_foreign_removable_config_is_rejected_before_writes(self):
        config = self.fallback.parent / "refind.conf"
        config.write_text("scanfor internal\n")
        with self.assertRaisesRegex(RuntimeError, "unowned or modified deployment file"):
            self.deploy()
        self.assertEqual(config.read_text(), "scanfor internal\n")
        self.assertEqual(self.fallback.read_bytes(), self.grub)
        self.assertFalse(self.saved.exists())
        self.assertFalse(self.journal.exists())

    def test_rollback_to_a_after_interrupted_b_preserves_grub(self):
        a = self.binary.read_bytes()
        self.deploy()
        generation_config = self.grub_config.read_bytes()
        b = efi(b"rEFInd B also contains the string GRUB")
        self.binary.write_bytes(b)
        original = installer.atomic_write

        def fail_named_picker(path, data):
            if path == self.named:
                raise OSError("simulated interrupted B")
            original(path, data)

        with patch.object(installer, "atomic_write", side_effect=fail_named_picker):
            with self.assertRaisesRegex(OSError, "interrupted B"):
                self.deploy()
        self.assertEqual(self.fallback.read_bytes(), b)
        self.assertEqual(self.named.read_bytes(), a)
        self.assertIn(hashlib.sha256(b).hexdigest(), json.loads(self.journal.read_text())["loaders"])
        self.binary.write_bytes(a)
        self.deploy()
        self.assertEqual(self.fallback.read_bytes(), a)
        self.assertEqual(self.named.read_bytes(), a)
        self.assertEqual(self.saved.read_bytes(), self.grub)
        self.assertEqual(self.grub_config.read_bytes(), generation_config)
        self.assertEqual(json.loads(self.journal.read_text())["loaders"], [hashlib.sha256(a).hexdigest()])

    def test_modified_owned_config_is_not_overwritten(self):
        self.deploy()
        config = self.named.parent / "refind.conf"
        config.write_text("# independently modified\n")
        with self.assertRaisesRegex(RuntimeError, "unowned or modified deployment file"):
            self.deploy()
        self.assertEqual(config.read_text(), "# independently modified\n")
        self.assertEqual(self.saved.read_bytes(), self.grub)

    def test_modified_saved_grub_is_rejected(self):
        self.deploy()
        modified = efi(b"GRUB modified outside deployment")
        self.saved.write_bytes(modified)
        with self.assertRaisesRegex(RuntimeError, "unowned or modified deployment file"):
            self.deploy()
        self.assertEqual(self.saved.read_bytes(), modified)
        self.assertEqual(self.fallback.read_bytes(), self.binary.read_bytes())

    def test_corrupt_journal_fails_closed(self):
        self.deploy()
        self.journal.write_text('{"owner": "someone-else"}')
        with self.assertRaisesRegex(RuntimeError, "invalid ZenOS deployment journal"):
            self.deploy()
        self.assertEqual(self.saved.read_bytes(), self.grub)
        self.assertEqual(self.fallback.read_bytes(), self.binary.read_bytes())

    def test_pending_journal_failure_leaves_boot_files_unchanged(self):
        self.deploy()
        a = self.fallback.read_bytes()
        journal = self.journal.read_bytes()
        self.binary.write_bytes(efi(b"rEFInd B"))
        original = installer.atomic_write

        def fail_journal(path, data):
            if path == self.journal:
                raise OSError("simulated journal failure")
            original(path, data)

        with patch.object(installer, "atomic_write", side_effect=fail_journal):
            with self.assertRaisesRegex(OSError, "journal failure"):
                self.deploy()
        self.assertEqual(self.fallback.read_bytes(), a)
        self.assertEqual(self.named.read_bytes(), a)
        self.assertEqual(self.saved.read_bytes(), self.grub)
        self.assertEqual(self.journal.read_bytes(), journal)


if __name__ == "__main__":
    unittest.main()
