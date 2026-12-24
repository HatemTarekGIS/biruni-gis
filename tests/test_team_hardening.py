import os, struct, sys, tempfile, unittest, time, json, base64, io, zipfile, hashlib
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app/plugins'))
os.environ['QGIS_CUSTOM_CONFIG_PATH'] = tempfile.mkdtemp()
from qgis.core import QgsApplication, QgsVectorLayer, QgsFeature, QgsGeometry
app = QgsApplication([], False)
app.initQgis()
from biruni.vendor import ensure_vendor
ensure_vendor()


class Hardening(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)

    def test_vault(self):
        from biruni.team_vault import core, net
        v = core.Vault(str(self.root), os.urandom(32))
        self.addCleanup(v.db.close)
        k = net.Keeper(v, lambda: None, hold=False)
        pack = 'a'*16
        meta = dict(pack=pack, idx=0, part=0, parts=2, size=net.PIECE+1)
        item = {'from':'x', 'kind':'shard', 'meta':meta, 'data':'YQ=='}
        k._assemble(item)
        self.assertFalse(k.incoming)
        k.pending[pack, 0] = ('y', 1)
        k._on_ack('x', '', dict(meta, ok=True))
        self.assertIn((pack, 0), k.pending)
        v.pub_claim = {'x': {'age': 0, 'proof': True, 'inv': {pack: {'o': v.pub, 'i': [0]}}}}
        k.status = {'members': v.pub_claim, 'live': 90}
        self.assertEqual(k.holders_of(pack), {'x': [0]})      # a claim counts
        v.sample_shard(pack, 0, b'BVS1' + struct.pack('>I', 4) + os.urandom(9000))
        k.me, k._call = 'me', lambda *a: {}
        for _ in range(net.FAILS):
            self.assertEqual(k.holders_of(pack), {'x': [0]})
            k._probe_claims()
            self.assertEqual(len(k.probes), 1)
            k.probes = {key: (0, h) for key, (_t, h) in k.probes.items()}
        k._probe_claims()
        self.assertEqual(k.holders_of(pack), {})              # three questions without an answer
        (key, (_t, want)), = k.probes.items()
        k._on_mail({'from': 'x', 'kind': 'proof', 'meta': {'pack': pack, 'idx': 0, 'hash': want}})
        self.assertEqual(k.holders_of(pack), {'x': [0]})      # answered after all
        for bad in ('../abc', 'a'*15, 'a'*65, 'A'*16):
            with self.assertRaises(core.VaultError):
                v.held_shard(bad, 0)


    def test_proofs(self):
        from biruni.fingerprint import proof, totals, stamp
        layer = QgsVectorLayer('Polygon?crs=EPSG:32638&field=x:integer', 'a', 'memory')
        area = QgsGeometry.fromWkt('POLYGON((0 0,1 0,1 1,0 1,0 0))')
        for make, verify in [(proof.prove, proof.verify), (totals.prove_totals, totals.verify_totals)]:
            d = make(layer, area, 0)
            self.assertTrue(verify(d).ok)
            d['settings']['step'] *= 2
            self.assertFalse(verify(d).ok)
            d['settings']['step'] /= 2
            d['area']['tolerance'] = 0.01
            self.assertFalse(verify(d).ok)
            d['format'] = 1
            self.assertEqual(verify(d).why, 'legacy')
        self.assertIsNone(stamp.block_header(1, lambda url: b'0'*(160 if url.endswith('header') else 64)))

    def test_psi(self):
        from biruni.psi import core
        with self.assertRaises(core.PsiError):
            core._session_path('../bad', 'answer', str(self.root))
        with self.assertRaisesRegex(core.PsiError, 'limit'):
            core._raise_all([1]*200001, 1)

    def test_secure(self):
        from biruni.secure import container as c, crypto, project_lock as pl
        u = dict(wrap='ok', expires='2001-01-01')
        self.assertFalse(c.Session._active_users(SimpleNamespace(m={'users':[u]})))
        for bad in ('../x', 'a/CON.txt', 'C:/x', '//pc/a', 'x:stream', 'a/.. /x'):
            with self.assertRaises(pl.ProjectLockError):
                pl._inside(str(self.root), bad)
        with self.assertRaises(crypto.CryptoError):
            crypto.derive('x', dict(crypto.ARGON2, m=64, t=9, salt=crypto.b64(b'0'*16)))
        path = str(self.root/'data.bgpkg')
        c.write_records(path, [(b'M', b'{}'), (b'S', b's')])
        with open(path, 'ab') as f:
            f.write(b'Cxx')
        size = os.path.getsize(path)
        self.assertEqual(len(c.read_records(path)), 2)
        self.assertEqual(os.path.getsize(path), size)        # a reader changes nothing: a colleague may be writing
        self.assertTrue(c.set_aside_cut(path, wait=0))
        self.assertEqual(len(list(self.root.glob('*.cut'))), 1)
        self.assertEqual(os.path.getsize(path), size - 3)
        self.assertEqual(c.set_aside_cut(path, wait=0), '')
        with patch('os.fsync') as flush:
            c.append_record(path, b'A', b'{}')
            flush.assert_called_once()

    def test_pigeon(self):
        from biruni.pigeon import core
        n = Mock(since=1, epoch=1)
        n.store.get.return_value = 10
        with patch.object(core, '_answers'):
            core._member_take(n, dict(made=1, settings={'delete_limit': 999}), {})
        n._keep_settings.assert_not_called()

    def test_light(self):
        from biruni.lightsync import frames, files
        f = frames.Frame(1, 1, 1, 1, 0, b'0'*8, b'a')
        self.assertIsNone(frames.unpack(frames.pack(f)))
        data = files.pack('a.txt', b'abc', 'phrase')
        self.assertNotIn(b'a.txt', data)       # the name is inside the seal (L10-07)
        for altered in (data.replace(b'BLF3', b'BLF2', 1), data.replace(b'"p":', b'"q":', 1),
                        data[:-1] + bytes([data[-1] ^ 1])):
            self.assertNotEqual(altered, data)
            with self.assertRaises(files.FileError):
                files.unpack(altered, 'phrase')
        with patch('os.replace', side_effect=OSError):
            dest = self.root/'old'
            dest.write_bytes(b'old')
            with self.assertRaises(OSError):
                files.crypto.atomic_write(dest, b'new')
            self.assertEqual(dest.read_bytes(), b'old')

    def test_compute(self):
        from biruni.team_compute import jobs, owner
        self.assertEqual(jobs.same_hash([1.0]), jobs.same_hash([1.00000000001]))
        self.assertNotEqual(jobs.result_hash([1.0]), jobs.result_hash([1.00000000001]))     # signed as before
        with self.assertRaises(jobs.JobError):
            jobs.check_result('bufferdissolve', {}, {'geoms':['bad']})
        link = Mock()
        link.call.side_effect = ConnectionError()
        o = owner.Owner(link, 'bufferdissolve', {}, [{'tid':'1', 'data':{}}], {},
                        run=lambda *a: {'geoms':[]}, poll=0.01, retry_waits=(0.01, 0.01))     # retries, then alone
        o.start()
        self.assertTrue(o.done.wait(3))
        self.assertEqual(o.result, {'1':{'geoms':[]}})

    def test_review(self):
        from biruni.peer_review import store
        row = dict(lot='a', name='  =1+1', N=1, n=1, c=0, done=1, errors=0, bounds=None, decision='ok')
        self.assertIn("'  =1+1", store.csv_text(dict(lots=[row], total=None, decision='ok')))
        rec = dict(id='test', body={'reviewer_hashes':{'r':hashlib.sha256(b'A').hexdigest()}})
        rows = [dict(feature=1, lot='l', reviewer='B', print='p')]
        with patch.object(store, 'names_of', return_value={}):
            self.assertTrue(store.matches(dict(id='old', body={}), rows, [(1,'p','l','r')]))
        self.assertFalse(store.matches(rec, rows, [(1,'p','l','r')]))

    def test_scrub(self):
        from biruni.scrub import core
        import openpyxl
        r = core.Receipt('test')
        r.add('author', 1, 'PRIVATE')
        self.assertNotIn('PRIVATE', r.as_text())
        p = self.root/'table.xlsx'
        w = openpyxl.Workbook()
        w.active.append(['public','private'])
        w.active.append(['ok','secret'])
        w.save(p)
        core.scrub_file(str(p), options={'drop_fields':{'*':['private']}})
        self.assertEqual(list(openpyxl.load_workbook(p).active.values), [('public',), ('ok',)])
        p = self.root/'a.dxf'
        data = '9\r\n$DWGCODEPAGE\r\n3\r\nANSI_1256\r\n1\r\nالقاهرة\r\n'.encode('cp1256')
        p.write_bytes(data)
        core.scrub_file(str(p))
        self.assertEqual(data, p.read_bytes())

    def test_watermark(self):
        from biruni.watermark import core
        path = self.root/'register.json'
        entry = dict(key='ab'*32, recipient='A')
        path.write_text(json.dumps(dict(format=1,copies=[entry])))
        self.assertEqual(core.register(str(path)), [entry])
        self.assertNotIn(entry['key'], path.read_text())
        path.write_bytes(b'broken')
        with self.assertRaises(core.WatermarkError):
            core._remember(entry, str(path))
        self.assertEqual(path.read_bytes(), b'broken')

    def test_inventory(self):
        from biruni.team_vault import core, net
        v = core.Vault(str(self.root), os.urandom(32))
        self.addCleanup(v.close)
        k = net.Keeper(v, lambda: None)
        pack = 'a'*16
        k.status = {'members':{'x':{'age':0, 'inv':{pack:{'o':v.pub,'i':[1]}}}}}
        self.assertEqual(k.holders_of(pack), {'x':[1]})       # an older version cannot answer: its claim counts
        k._call = lambda *a: {}
        v.sample_shard(pack, 1, b'BVS1' + struct.pack('>I', 4) + os.urandom(9000))
        k._probe_claims()
        self.assertFalse(k.probes)

    def test_disclosure(self):
        from biruni.fingerprint import core, disclose
        layer = QgsVectorLayer('Point?crs=EPSG:32638&field=owner:string', 'a', 'memory')
        f = QgsFeature(layer.fields())
        f.setAttributes(['Ali'])
        f.setGeometry(QgsGeometry.fromWkt('POINT(1 1)'))
        layer.dataProvider().addFeatures([f])
        t = core.build(layer, commit=True, sums=True)
        old = dict(t.settings(), **t.legacy)
        self.assertTrue(core.check(layer, old)['same'])
        doc, _, _ = disclose.share(layer, [])
        with patch.object(disclose, 'read', return_value=[('a', doc)]):
            self.assertTrue(disclose.verify('', layer).ok)
            item = doc['items'][0]
            item['c']['owner'] = core.field_commit(item['s']['owner'], 'owner', core._value('Ali'))
            self.assertFalse(disclose.verify('', layer).ok)
            item['c'].clear()
            item['s']['extra'] = 'bad'
            self.assertFalse(disclose.verify('', layer).ok)

    def test_board_limits(self):
        from biruni.team_compute import jobs
        b = jobs.Board({'L':True})
        tile = dict(core=[0,0,1,1], feats=[], owned=[])
        msg = dict(job='j', task='bufferdissolve', layer='L',
                   tiles=[dict(tid=str(i), data=tile) for i in range(5)])
        a, w = dict(id='a'), dict(id='w', rights={'L':'edit'})
        b._post(msg, a)
        self.assertFalse(b._get({}, dict(id='v', rights={'L':'view'})))
        got = [b._get({}, w) for _ in range(4)]
        self.assertFalse(b._get({}, w))
        before = b.bytes
        result = dict(job='j', oid=got[0]['oid'], result={'geoms':[]})
        with patch.object(jobs, 'MAX_BOARD', before):
            with self.assertRaises(jobs.JobError):
                b._put(result, w)
        b._put(result, w)
        self.assertGreater(b.bytes, before)
        b._take(msg, a)
        self.assertEqual(b.bytes, before)

    def test_locked_autosave(self):
        from biruni import autosave
        with patch('biruni.secure.runtime.any_open', return_value=True):
            prj = Mock()
            self.assertIsNone(autosave.write_recovery(prj, str(self.root)))
            prj.write.assert_not_called()

    def test_legacy_light(self):
        from biruni.lightsync import files
        from biruni.secure import crypto
        import struct
        kdf = dict(crypto.SCRYPT, n=1024, salt=crypto.b64(b'0'*16))
        head = json.dumps(dict(name='untrusted.exe', size=3, kdf=kdf,
                               sha256=hashlib.sha256(b'old').hexdigest())).encode()
        body = crypto.seal(crypto.derive('pw', kdf), b'old', files.AAD, compress=True)
        self.assertEqual(files.unpack(b'BLF1'+struct.pack('>I',len(head))+head+body, 'pw'), ('file', b'old'))

    def test_shard_limits(self):
        from biruni.team_vault import core, net
        v = core.Vault(str(self.root), os.urandom(32))
        self.addCleanup(v.close)
        k = net.Keeper(v, lambda: None)
        meta = dict(pack='b'*16, idx=1, parts=2, part=1, size=net.PIECE+1)
        item = {'from':'m', 'kind':'shard', 'meta':meta, 'data':'YQ=='}
        v.quota = net.PIECE
        k._assemble(item)
        self.assertFalse(k.incoming)
        v.quota *= 100
        for changed in [dict(part=-1), dict(part=2), dict(size=-1), dict(size=(64<<20)+1)]:
            k._assemble(dict(item, meta=dict(meta, **changed)))
            self.assertFalse(k.incoming)
        k._assemble(item)
        slot = next(iter(k.incoming.values()))
        self.assertEqual(slot['pieces'], {1:b'a'})
        slot['ts'] -= 61
        k._expire_parts()
        self.assertFalse(k.incoming)

    def test_stamp_calendar(self):
        from biruni.fingerprint import stamp
        fetch = Mock()
        p = self.root/'doc'
        p.write_bytes(b'a')
        with self.assertRaises(stamp.StampError):
            stamp.stamp(str(p), fetch, calendars=['https://invalid.example'])
        fetch.assert_not_called()

if __name__ == '__main__':
    unittest.main()
