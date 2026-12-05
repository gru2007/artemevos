#!/usr/bin/env python3
"""Tests for artemevos-eac: the Easy Anti-Cheat readiness checks, on a fake /sys, /proc and ESP.

Run: python3 tests/test_eac.py
"""
import os
import shutil
import struct
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FAKE = tempfile.mkdtemp(prefix="artemevos-eac-test-")
os.environ["ARTEMEVOS_EAC_ROOT"] = FAKE

eac = types.ModuleType("artemevos_eac")
eac.__file__ = os.path.join(ROOT, "rootfs/usr/bin/artemevos-eac")
with open(eac.__file__) as f:
    exec(compile(f.read(), eac.__file__, "exec"), eac.__dict__)

CA = b"0\x82fake-cachyos-eac-ca-der"
OTHER = b"0\x82microsoft-uefi-ca"
DEP = "artemevos-2_test"
GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
DB = "d719b2cb-3d3a-4596-a3bc-dad00e67656f"
LOADER = "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
OPTS = ("lockdown=integrity lsm=landlock,lockdown,yama,integrity,bpf iommu.passthrough=0 "
        "intel_iommu=on module.sig_enforce=1 sysctl.kernel.kexec_load_disabled=1")


def put(path, data, mode="w"):
    full = FAKE + path
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, mode) as f:
        f.write(data)


def efivar(name, guid, payload):
    put("/sys/firmware/efi/efivars/%s-%s" % (name, guid), b"\x07\x00\x00\x00" + payload, "wb")


def siglist(certs):
    """EFI_SIGNATURE_LIST with X.509 entries of equal size (one list per cert, like firmware does)."""
    out = b""
    for c in certs:
        entry = b"\x11" * 16 + c
        out += eac.X509_GUID + struct.pack("<III", 28 + len(entry), 0, len(entry)) + entry
    return out


def pe(nsigs):
    """Minimal PE32+ with nsigs WIN_CERTIFICATE entries in its security directory."""
    head = bytearray(0x200)
    head[0:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, 0x80)
    head[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", head, 0x80 + 24, 0x20B)
    certs = b""
    for i in range(nsigs):
        body = b"sig%d" % i + b"\0" * 20
        certs += struct.pack("<IHH", 8 + len(body), 0x200, 2) + body
    struct.pack_into("<II", head, 0x80 + 24 + 112 + 32, len(head), len(certs))
    return bytes(head) + certs


def healthy_system(intel=True):
    shutil.rmtree(FAKE, ignore_errors=True)
    os.makedirs(FAKE)
    os.makedirs(FAKE + "/sys/firmware/efi/efivars")
    efivar("SecureBoot", GLOBAL, b"\x01")
    efivar("SetupMode", GLOBAL, b"\x00")
    efivar("db", DB, siglist([OTHER, CA]))
    efivar("LoaderImageIdentifier", LOADER, "\\EFI\\systemd\\systemd-bootx64.efi\0".encode("utf-16-le"))
    put(eac.CA_DER, CA, "wb")
    put("/sys/class/tpm/tpm0/tpm_version_major", "2\n")
    os.makedirs(FAKE + "/sys/class/tpm/tpm0/pcr-sha256")
    put("/frzr_root/boot/%s/vmlinuz-linux" % DEP, pe(1), "wb")
    put("/frzr_root/boot/EFI/systemd/systemd-bootx64.efi", pe(1), "wb")
    os.makedirs(FAKE + "/frzr_root/boot/loader")
    put("/proc/sys/kernel/osrelease", "7.3.7-2-cachyos-eac\n")
    put("/proc/cmdline", "initrd=\\x root=LABEL=frzr_root rw rootflags=subvol=deployments/%s quiet %s\n" % (DEP, OPTS))
    put("/proc/cpuinfo", "vendor_id\t: %s\n" % ("GenuineIntel" if intel else "AuthenticAMD"))
    put("/sys/kernel/security/lockdown", "none [integrity] confidentiality\n")
    put("/sys/kernel/security/lsm", "capability,landlock,lockdown,yama,integrity,bpf")
    put("/sys/module/module/parameters/sig_enforce", "Y\n")
    put("/proc/sys/kernel/kexec_load_disabled", "1\n")
    put("/sys/kernel/btf/vmlinux", "btf")
    put("/sys/kernel/iommu_groups/0/type", "DMA-FQ\n")
    put("/sys/kernel/iommu_groups/0/devices/0000:00:00.0/vendor", "0x8086\n")
    put("/sys/kernel/iommu_groups/0/devices/0000:00:00.0/class", "0x060000\n")


EVENTLOG_CA = """---
version: 1
events:
- EventNum: 1
  PCRIndex: 7
  EventType: EV_EFI_VARIABLE_AUTHORITY
  Event:
    VariableName: d719b2cb-3d3a-4596-a3bc-dad00e67656f
    VariableData: "%s"
- EventNum: 2
  PCRIndex: 4
  EventType: EV_EFI_BOOT_SERVICES_APPLICATION
""" % ("11" * 16 + CA.hex())


class EACChecks(unittest.TestCase):
    def setUp(self):
        healthy_system()
        # sbverify is not here in tests: a file "verifies" when it has one signature
        eac.run = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="", stderr="")

    def states(self, r):
        return {i["id"]: i["state"] for i in r.items}

    def test_ready_system_passes(self):
        r = eac.check(eventlog_text=EVENTLOG_CA)
        self.assertEqual(r.failed, 0, [i for i in r.items if i["state"] != "ok"])
        self.assertEqual(self.states(r)["pcr7"], "ok")
        self.assertIn("Всё готово", eac.summary(r))

    def test_db_parser_finds_ca_among_others(self):
        self.assertEqual(eac.db_certificates(), [OTHER, CA])

    def test_setup_mode_and_missing_ca(self):
        efivar("SetupMode", GLOBAL, b"\x01")
        efivar("SecureBoot", GLOBAL, b"\x00")
        efivar("db", DB, siglist([OTHER]))
        st = self.states(eac.check(eventlog_text=EVENTLOG_CA))
        self.assertEqual((st["setup_mode"], st["ca"], st["secure_boot"]), ("fail", "fail", "fail"))

    def test_double_signed_kernel_fails(self):
        put("/frzr_root/boot/%s/vmlinuz-linux" % DEP, pe(2), "wb")
        r = eac.check(eventlog_text=EVENTLOG_CA)
        self.assertEqual(self.states(r)["kernel_signed"], "fail")
        self.assertEqual(eac.pe_signature_count("/frzr_root/boot/%s/vmlinuz-linux" % DEP), 2)

    def test_unsigned_loader_fails(self):
        put("/frzr_root/boot/EFI/systemd/systemd-bootx64.efi", pe(0), "wb")
        self.assertEqual(self.states(eac.check(eventlog_text=EVENTLOG_CA))["loader_signed"], "fail")

    def test_wrong_kernel_stops_early(self):
        put("/proc/sys/kernel/osrelease", "7.3.7-2-cachyos\n")
        st = self.states(eac.check(eventlog_text=EVENTLOG_CA))
        self.assertEqual(st["kernel"], "fail")
        self.assertNotIn("lockdown", st)

    def test_edited_cmdline_is_caught(self):
        put("/proc/cmdline", "root=LABEL=frzr_root rootflags=subvol=deployments/%s %s lockdown=none\n" % (DEP, OPTS))
        r = eac.check(eventlog_text=EVENTLOG_CA)
        self.assertEqual(self.states(r)["cmdline"], "fail")

    def test_intel_iommu_option_not_needed_on_amd(self):
        healthy_system(intel=False)
        put("/proc/cmdline", "root=x rootflags=subvol=deployments/%s %s\n" % (DEP, OPTS.replace(" intel_iommu=on", "")))
        self.assertEqual(self.states(eac.check(eventlog_text=EVENTLOG_CA))["cmdline"], "ok")

    def test_iommu_passthrough_and_amd_gpu(self):
        put("/sys/kernel/iommu_groups/1/type", "identity\n")
        put("/sys/kernel/iommu_groups/1/devices/0000:03:00.0/vendor", "0x1002\n")
        put("/sys/kernel/iommu_groups/1/devices/0000:03:00.0/class", "0x030000\n")
        st = eac.check(eventlog_text=EVENTLOG_CA)
        self.assertEqual(self.states(st)["iommu"], "ok")
        self.assertEqual(self.states(st)["iommu_amdgpu"], "warn")
        put("/sys/kernel/iommu_groups/2/type", "identity\n")
        put("/sys/kernel/iommu_groups/2/devices/0000:05:00.0/vendor", "0x10ec\n")
        self.assertEqual(self.states(eac.check(eventlog_text=EVENTLOG_CA))["iommu"], "fail")

    def test_pcr7_without_ca(self):
        log = EVENTLOG_CA.replace(CA.hex(), OTHER.hex())
        eac.cert_cn = lambda der: "Microsoft Corporation UEFI CA 2011"
        try:
            st = self.states(eac.check(eventlog_text=log))
        finally:
            del eac.cert_cn
            exec(compile(open(eac.__file__).read(), eac.__file__, "exec"), eac.__dict__)
            eac.run = lambda cmd, **kw: types.SimpleNamespace(returncode=0, stdout="", stderr="")
        self.assertEqual(st["pcr7"], "fail")
        self.assertNotIn("pcr7_other", st)  # Microsoft is not worth a warning

    def test_not_uefi(self):
        shutil.rmtree(FAKE + "/sys/firmware/efi")
        r = eac.check()
        self.assertEqual([i["id"] for i in r.items], ["uefi"])

    def test_cmdline_last_value_wins(self):
        self.assertEqual(eac.cmdline_value("a=1 lockdown=none lockdown=integrity", "lockdown"), "lockdown=integrity")

    def test_bootconfig_has_every_required_option(self):
        with open(os.path.join(ROOT, "rootfs/usr/lib/frzr.d/bootconfig.conf")) as f:
            opts = f.read().split()
        for o in eac.REQUIRED_OPTIONS:
            self.assertIn(o, opts)

    def test_unlock_efivars_for_leftover_keys(self):
        # Setup Mode with the old KEK and db still there (Lenovo): sbctl needs them writable
        efivar("KEK", GLOBAL, b"old-kek")
        calls = []
        eac.run = lambda cmd, **kw: calls.append(cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr="")
        paths = eac.unlock_efivars()
        self.assertEqual([os.path.basename(x) for x in paths], ["KEK-" + GLOBAL, "db-" + DB])
        self.assertEqual(calls, [["chattr", "-i"] + paths])

    def test_status_json_file(self):
        out = os.path.join(FAKE, "run/eac.json")
        real = eac.check
        eac.check = lambda: real(eventlog_text=EVENTLOG_CA)
        try:
            rc = eac.cmd_status(["--output", out])
        finally:
            eac.check = real
        import json
        with open(out) as f:
            data = json.load(f)
        self.assertEqual(rc, 0)
        self.assertTrue(data["ready"])
        self.assertTrue(all("title" in c and "state" in c for c in data["checks"]))


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(FAKE, ignore_errors=True)
