"""Exercise interrupted state transitions on temporary directories, without systemd."""
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

if sys.platform == "linux":
    from system import maintenance as m


@unittest.skipUnless(sys.platform == "linux", "Linux-only maintenance")
class RestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.state = home / "state"
        self.staged = home / "staging"
        self.hold = home / "hold"
        for path in (self.state, self.staged):
            path.mkdir()
        (self.state / "node.key").write_text("fresh")
        (self.staged / "node.key").write_text("enrolled")
        (self.staged / "node.json").write_text("{}")
        (home / "network.json").write_text("{}")
        self.hold.write_text("test digest")
        self.enterContext(patch.multiple(m, STATE=self.state, RESTORING=self.staged, CONF=home,
                                         HOLD=self.hold, active=lambda unit: False))
        self.enterContext(patch.object(os, "sync"))

    @staticmethod
    def exchange(first, second):
        # The real atomic exchange is exercised on Debian 13.
        tmp = first.with_suffix(".swap")
        first.rename(tmp)
        second.rename(first)
        tmp.rename(second)

    def test_encrypted_restore_preserves_grants_and_replay_protection(self):
        import shutil
        import sqlite3
        import subprocess
        from contextlib import closing
        from types import SimpleNamespace
        from uuid import uuid4

        from gate_connector import executor, node, secure, selfhost

        if os.getuid() or not (shutil.which("age") and shutil.which("age-keygen")):
            self.skipTest("Run in a disposable Debian container with age")
        self.addCleanup(os.umask, os.umask(0o077))
        self.hold.unlink()
        self.staged.joinpath("node.json").unlink()
        self.staged.joinpath("node.key").unlink()
        self.staged.rmdir()
        source = self.state.parent / "source"
        source.mkdir(mode=0o700)
        (source / "runtime").mkdir()
        key, signer = node.SigningKey.generate(), node.SigningKey.generate()
        public = key.verify_key.encode().hex()
        node.write(source / "node.key", key.encode())
        node.write(source / "node.json", secure.encode(dict(
            node=public, url="https://gatebykey.com", project=str(uuid4()), tenant="sample")))
        account = str(uuid4())
        template = Path(__file__).parents[1] / "gate_connector/stripe.example.json"
        policy = source.parent / "usd.json"
        policy.write_bytes(secure.encode(dict(node.decode(template.read_text()), currencies=["USD"],
                                              max_total_minor={"USD": 10000}, usd_budget={"total": "10"})))
        grant = SimpleNamespace(account=account, policy=policy, signer=signer.verify_key.encode().hex(),
                                allow_origin="https://api.stripe.com", sealed=None)
        with patch.object(node, "hidden", return_value=uuid4().hex):
            selfhost.trust(source, key, grant)
        job = dict(account=account, id="order1", operation="stripe.checkout")
        order = dict(currency="USD", amount_minor=990)
        accounts = node.base_config(source)["accounts"]
        executor.initialize(source / "runtime/journal.db")
        with closing(sqlite3.connect(source / "runtime/journal.db")) as db:
            self.assertIsNone(executor._reserve(db, job, 2, order, spend=(accounts[account], accounts, 9900000)))

        def local_check(app=None, state=None, archive=False, reconciled=False):
            path = state or m.STATE
            identity = node.private(path / "node.key").verify_key.encode().hex()
            selfhost.check(path, identity, archive=archive, reconciled=reconciled)

        args = SimpleNamespace(archive=source.parent / "backup.age", identity=source.parent / "identity",
                               verified_node=public)
        subprocess.run(["age-keygen", "-o", args.identity], check=True, stderr=subprocess.PIPE)
        recipient = subprocess.check_output(["age-keygen", "-y", args.identity], text=True).strip()
        owner = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
        self.enterContext(patch.object(m.pwd, "getpwnam", return_value=owner))
        self.enterContext(patch.object(m, "preflight", side_effect=local_check))
        with patch.object(m, "STATE", source):
            args.grants_sha256 = m.grant_digest()
            m.backup(args.archive, recipient)
        self.assertNotIn(key.encode(), args.archive.read_bytes())
        args.sha256 = "0" * 64
        with self.assertRaises(ValueError):
            m.restore(args)
        args.sha256 = m.digest(args.archive)
        m.restore(args)
        self.assertEqual(m.grant_digest(), args.grants_sha256)
        with self.assertRaisesRegex(ValueError, "Reconcile pending"):
            m.approve_restore(args)
        self.assertTrue(self.hold.exists())
        db_path = self.state / "runtime/journal.db"
        selfhost.ledger.reconcile(db_path, account, job["id"], "confirmed", b"fixture")
        with closing(sqlite3.connect(db_path)) as db:
            self.assertEqual(executor._reserve(db, job, 2, order), "duplicate_unknown")
            restored = node.base_config(self.state)["accounts"]
            self.assertEqual(selfhost.usd.report(db, restored[account], restored)["total"]["remaining"], "0.100000")
            self.assertEqual(executor._reserve(db, dict(job, id="order2"), 2, order,
                                               spend=(restored[account], restored, 9900000)), "quota_exhausted")
        m.approve_restore(args)
        self.assertFalse(self.hold.exists())

    def test_interrupted_update_cannot_start_unverified_prior_image(self):
        if os.getuid():
            self.skipTest("Disposable Linux root namespace required")
        self.addCleanup(os.umask, os.umask(0o077))
        base = self.state.parent
        live, units, prior = base / "live", base / "units", base / "pending"
        live.mkdir()
        units.mkdir()
        barrier = units / "service.d/90-update.conf"
        (live / "VERSION").write_text("prior")
        (units / m.SERVICE).write_bytes(b"old unit")
        journal = self.state / "journal.db"
        journal.write_bytes(b"preserve")
        with patch.multiple(m, APP=live, UNITS=units, PENDING=prior, BARRIER=barrier, exchange=self.exchange), \
                patch.object(m, "run"), patch.object(m, "preflight"), patch.object(m, "ready") as ready:
            m.save_version(prior)
            (base / "pending.sha256").write_bytes(m.image_digest(prior))
            (live / "VERSION").write_text("partial")
            (units / m.SERVICE).write_bytes(b"new unit")
            (prior / "app/VERSION").write_text("changed")
            with self.assertRaisesRegex(ValueError, "Rollback image differs"):
                m.recover_update()
            ready.assert_not_called()
            self.assertTrue(barrier.is_file())
            (prior / "app/VERSION").write_text("prior")
            m.recover_update()
            ready.assert_called_once()
            self.assertFalse(barrier.exists() or prior.exists())
            self.assertEqual((live / "VERSION").read_text(), "prior")
            self.assertEqual((units / m.SERVICE).read_bytes(), b"old unit")
            self.assertEqual(journal.read_bytes(), b"preserve")

    def test_wait_for_new_poll_after_start(self):
        marker = self.state / "runtime/ready"
        marker.parent.mkdir()
        marker.write_bytes(b"ok")
        with patch.object(m, "active", return_value=True), patch.object(m.time, "sleep"), patch.object(m, "run") as run:
            with self.assertRaises(RuntimeError):
                m.ready()
            run.side_effect = lambda *_: os.utime(marker, (1, 1))
            m.ready()

    def test_release_paths_are_validated_before_writes(self):
        base = self.state.parent
        source = base / "source"
        source.mkdir()
        archive = base / "archive.zip"
        for name in ("gatebykey-vds/../other", "gatebykey-vds/./setup.sh", "gatebykey-vds//setup.sh",
                     "/gatebykey-vds/setup.sh", "another/setup.sh", "gatebykey-vds/link"):
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("gatebykey-vds/setup.sh", "synthetic")
                entry = zipfile.ZipInfo(name)
                if name.endswith("/link"):
                    entry.external_attr = 0o120777 << 16
                z.writestr(entry, "synthetic")
            with self.assertRaises(ValueError):
                m.unpack_release(archive, source)
            self.assertFalse(list(source.iterdir()))
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("gatebykey-vds/setup.sh", "synthetic")
        m.unpack_release(archive, source)
        self.assertEqual((source / "gatebykey-vds/setup.sh").read_text(), "synthetic")
        with self.assertRaises(FileExistsError):
            m.unpack_release(archive, source)

    def test_resume_before_and_after_exchange(self):
        with patch.object(m, "exchange", side_effect=OSError()), self.assertRaises(OSError):
            m.finish_restore()
        self.assertTrue(self.hold.exists())
        self.assertEqual((self.state / "node.key").read_text(), "fresh")
        with patch.object(m, "exchange", self.exchange), patch.object(m, "preflight", side_effect=OSError()):
            with self.assertRaises(OSError):
                m.finish_restore()
        self.assertTrue(self.hold.exists())
        self.assertEqual((self.state / "node.key").read_text(), "enrolled")
        with patch.object(m, "preflight"):
            m.finish_restore()
            m.finish_restore()
        self.assertFalse(self.staged.exists())
        self.assertTrue(self.hold.exists())

    def test_never_discard_another_enrollment(self):
        (self.state / "node.json").write_text("{}")
        with patch.object(m, "preflight"), self.assertRaises(ValueError):
            m.finish_restore()
        self.assertTrue((self.staged / "node.json").exists())

    @unittest.skipUnless(Path("/etc/debian_version").exists() and
                         Path("/etc/debian_version").read_text().startswith("13"), "Debian 13")
    def test_native_exchange_and_real_unit_files(self):
        # Use actual Debian rename-exchange and real file writes in isolated paths.
        import subprocess
        import hashlib
        base = self.state.parent
        live, new = base / "live", base / "next"
        units, staged = base / "units", base / "staged"
        for path in (live, new, units, staged):
            path.mkdir(mode=0o700)
        for directory in (live, new):
            (directory / "VERSION").write_text(directory.name)
        unit = (Path(__file__).parents[1] / "system/gatebykey.service").read_bytes()
        (staged / m.SERVICE).write_bytes(unit)
        (units / m.SERVICE).write_bytes(b"old")
        journal = self.state / "journal.db"
        journal.write_bytes(b"preserve")
        checksum = hashlib.sha256(journal.read_bytes()).digest()

        def run(*cmd):
            if cmd[0] == "systemctl":
                self.assertEqual(cmd, ("systemctl", "daemon-reload"))
                return
            subprocess.run(cmd, check=True)

        with patch.multiple(m, APP=live, UNITS=units, run=run):
            m.switch_image(new, staged)
            self.assertEqual((live / "VERSION").read_text(), "next")
            self.assertEqual((new / "VERSION").read_text(), "live")
            self.assertEqual((units / m.SERVICE).read_bytes(), unit)
            self.assertEqual((units / m.SERVICE).stat().st_mode & 0o777, 0o644)
            self.assertEqual((units / m.SERVICE).stat().st_uid, os.getuid())
            m.exchange(new, live)
            self.assertEqual((live / "VERSION").read_text(), "live")
        self.assertEqual(hashlib.sha256(journal.read_bytes()).digest(), checksum)

    def test_grant_digest_detects_a_revocation(self):
        policy, box = self.state / "one.policy.json", self.state / "one.box"
        policy.write_text("test")
        box.write_bytes(b"synthetic")
        approved = m.grant_digest()
        policy.unlink()
        box.unlink()
        self.assertNotEqual(approved, m.grant_digest())
