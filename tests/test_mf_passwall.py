import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('mf', Path(__file__).resolve().parents[1] / 'scripts/mf-passwall.py')
mf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mf)
PROFILE = 'nokia_xg-040g-mf-ubi'


class BuildPolicyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.target = self.root / 'bin/targets/airoha/an7583'
        self.target.mkdir(parents=True)

    def make_config(self):
        lines = [f'CONFIG_PACKAGE_{p}=y' for p in mf.REQUIRED]
        lines += ['CONFIG_PACKAGE_luci-app-passwall_INCLUDE_SingBox=y',
                  'CONFIG_PACKAGE_luci-app-passwall_INCLUDE_NaiveProxy=y',
                  'CONFIG_KERNEL_DEBUG_FS=y',
                  f'CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_{PROFILE}=y']
        (self.root / '.config').write_text('\n'.join(lines) + '\n')

    def make_artifacts(self):
        name = 'mf-squashfs-sysupgrade.itb'
        payload = bytes.fromhex('d00dfeed') + bytes(8192)
        (self.target / name).write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        data = {'profiles': {PROFILE: {'images': [
            {'name': name, 'type': 'sysupgrade', 'sha256': digest}]}}}
        (self.target / 'profiles.json').write_text(json.dumps(data))
        (self.target / 'sha256sums').write_text(f'{digest}  {name}\n')
        return name

    def test_requested_config(self):
        self.make_config()
        mf.verify_config(self.root, PROFILE)

    def test_missing_pppoe_is_rejected(self):
        self.make_config()
        p = self.root / '.config'
        p.write_text(p.read_text().replace('CONFIG_PACKAGE_ppp-mod-pppoe=y', '# CONFIG_PACKAGE_ppp-mod-pppoe is not set'))
        with self.assertRaises(SystemExit):
            mf.verify_config(self.root, PROFILE)

    def test_unrequested_proxy_or_core_is_rejected(self):
        for name in ('dae', 'honk', 'daeuniverse', 'daeuniverse-dae',
                     'luci-app-daeuniverse', 'xray-core',
                     'luci-app-passwall_INCLUDE_Hysteria'):
            with self.subTest(name=name):
                self.make_config()
                with (self.root / '.config').open('a') as f:
                    f.write(f'CONFIG_PACKAGE_{name}=y\n')
                with self.assertRaises(SystemExit):
                    mf.verify_config(self.root, PROFILE)

    def test_valid_artifact_hashes(self):
        self.make_artifacts()
        mf.verify_artifacts(self.root, PROFILE)

    def test_missing_image_rejected_even_with_metadata(self):
        name = self.make_artifacts()
        (self.target / name).unlink()
        with self.assertRaises(SystemExit):
            mf.verify_artifacts(self.root, PROFILE)

    def test_modified_image_rejected(self):
        name = self.make_artifacts()
        with (self.target / name).open('ab') as f:
            f.write(b'corruption')
        with self.assertRaises(SystemExit):
            mf.verify_artifacts(self.root, PROFILE)

    def test_image_without_sysupgrade_rejected(self):
        self.make_artifacts()
        p = self.target / 'profiles.json'
        p.write_text(p.read_text().replace('"sysupgrade"', '"kernel"'))
        with self.assertRaises(SystemExit):
            mf.verify_artifacts(self.root, PROFILE)

    def test_reindex_does_not_update_sources(self):
        (self.root / 'feeds').mkdir()
        (self.root / 'feeds/test.index').write_text(''.join(
            f'Package: {p}\n' for p in mf.REQUIRED - mf.PPP_REQUIRED))
        stale = self.root / 'tmp/info/.packageinfo-old'
        stale.parent.mkdir(parents=True)
        stale.write_text('stale')
        source = self.root / 'feeds/keep-source'
        source.write_text('keep')
        with patch.object(mf.subprocess, 'check_call') as call:
            mf.rebuild_indexes(self.root)
            call.assert_called_once_with(['./scripts/feeds', 'update', '-i', '-a'], cwd=self.root)
        self.assertFalse(stale.exists())
        self.assertEqual(source.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main()
