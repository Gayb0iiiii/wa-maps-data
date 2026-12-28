"""Only synthetic data, throwaway in-memory signing fixtures and an in-memory origin."""
import base64
import gzip
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import hosted as h
import manifest
import publish as p
from protocol import canonical, parse, sha, Refused
from test_publish import COMMIT, FakeGitHub


class HostedTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.api = FakeGitHub()
        self.enterContext(patch.object(p, 'GitHub', return_value=self.api))
        self.enterContext(patch.object(p, 'public_bytes', side_effect=self.api.get))
        self.key = Ed25519PrivateKey.generate()
        self.pin = self.key.public_key().public_bytes_raw()
        self.candidate = self.root/'candidate.zip'
        self.pending = self.root/'pending.zip'
        self.folder = self.root/'bundle'

    def fixture(self, count=10, components=None):
        paths = ['atlas/index.json','atlas/overview.json','land/35-117.jsonl',
                 'overview/35-117.jsonl','search/35-117.jsonl','tiles/0/000/001.gph',
                 'tiles/1/021/011.gph','tiles/2/000/123/456.gph']
        paths += [f'features/{i//1000}-{i%1000:03}.jsonl' for i in range(count-len(paths))]
        inv = dict(osm='2026-12-12',files={},graph={})
        feed = self.root/'feed'
        (feed/'objects').mkdir(parents=True)
        if components:
            paths=list(components)
        for k in paths:
            raw = components[k] if components else k.encode()
            data = gzip.compress(raw,mtime=0)
            (feed/'objects'/(sha(data)+'.gz')).write_bytes(data)
            inv['files'][k] = dict(raw_sha256=sha(raw),raw_size=len(raw),sha256=sha(data),
                                   size=len(data),bounds=[117,-36,118,-35])
        sources=dict(osm=dict(timestamp=inv['osm']+'T00:00:00Z',sequence=1,sha256='a'*64),ga={})
        # Exercise the pinned timezone provenance when the timed writer is
        # present. Keep this rehearsal usable on the pre-migration branch.
        if Path(__file__).with_name('timezones.py').is_file():
            from timezones import SOURCE
            sources['timezones'] = dict(SOURCE)
        self.body = manifest.plan(inv,{'files':{}},manifest.watermarks(dict(sources=sources)),COMMIT,feed,self.folder)
        self.old = dict(files=dict(inv['files']),osm=inv['osm'])
        tiles=[k for k in paths if k.startswith('tiles/')]
        del self.old['files'][tiles[0]]
        self.report = h.change_plan.compare(self.old,self.body)
        self.report.update(sources=sources,baseline_sequence=None,baseline_sha256=sha(canonical(self.old)),
                           delta_projection=h.object_delta.prepare(self.old,self.body,self.report,self.root/'unused',feed)[1],repeat=dict(
            exact=len(tiles),total=len(tiles),equal_bodies=len(tiles),body_differences=[],header_classes={'equal':len(tiles)}))
        manifest.account_transfer(inv, self.old, self.report, {})
        self.save()

    def save(self):
        audit = canonical(self.report)
        self.body.update(audit_sha256=sha(audit),previous_channel_sha256=None)
        (self.folder/'audit.json').write_bytes(audit)
        (self.folder/'target.json').write_bytes(canonical(self.body))
        self.candidate.unlink(missing_ok=True)
        self.digest = h.pack(self.folder,self.candidate,h.META)

    def seal(self, **kw):
        self.pipe = io.BytesIO(self.key.private_bytes_raw())
        os.environ.update(WA_APPROVED_CANDIDATE=self.digest, WA_INITIAL_UNTIL=str(int(h.time.time())+3600))
        h.sign(self.candidate,self.pending,kw.get('digest',self.digest),COMMIT,1,kw.get('pin',self.pin),self.old,None,self.pipe)

    def run_phase(self, phase, index=None):
        return h.resume(self.pending,COMMIT,1,self.pin,phase,index)

    def test_restart_full_starter_scale_and_reconcile(self):
        self.fixture(4213)
        self.seal()
        self.assertNotIn('WA_SIGN_SEED',os.environ)
        self.assertEqual(self.run_phase('inspect'),6)
        with self.assertRaisesRegex(RuntimeError,'Missing completed'):
            self.run_phase('finish')
        self.assertFalse(self.api.drafts)
        for i in range(6):
            if i==1:
                original=self.api.call
                def interrupt(path,*args,**kw):
                    result=original(path,*args,**kw)
                    if kw.get('upload') and len(self.api.assets[3])==5:
                        raise RuntimeError('lost receipt')
                    return result
                with patch.object(self.api,'call',side_effect=interrupt), self.assertRaisesRegex(RuntimeError,'lost receipt'):
                    self.run_phase('stage',i)
            self.run_phase('stage',i)
            self.assertIsNone(self.api.last)
        self.assertEqual([len(self.api.assets[i]) for i in range(2,8)],[800]*5+[213])
        self.assertEqual(self.api.patch_order[0],'wa-1-database')
        self.assertIn('wa-1-database/database.zip',self.api.drafts[2]['body'])
        self.run_phase('finish')
        self.assertEqual(self.api.patch_order[-2:],['wa-1','wa-1-channel'])
        before=len(self.api.calls)
        self.run_phase('confirm')
        self.assertTrue(all(m=='GET' for m,_ in self.api.calls[before:]))
        self.assertEqual(sum(m=='POST' and '/assets?' in url for m,url in self.api.calls),4217)

    def test_reject_wrong_transfer_key_hold_and_nonidentical_graph(self):
        self.fixture()
        for kw in [dict(digest='0'*64),dict(pin=b'0'*32)]:
            with self.assertRaises(Refused):
                self.seal(**kw)
        with patch.dict(os.environ,WA_PUBLISH_TOKEN='synthetic'), self.assertRaises(Refused):
            self.seal()
        self.report['reasons']=['atlas churn']
        self.save()
        with self.assertRaisesRegex(Refused,'held'):
            self.seal()
        self.report['reasons']=[]
        self.report['repeat']['exact']=2
        self.save()
        with self.assertRaisesRegex(Refused,'graph'):
            self.seal()
        self.assertFalse(self.pending.exists())

    def test_bad_checkpoint_and_identity_cannot_write(self):
        self.fixture()
        self.seal()
        for commit,seq in [('b'*40,1),(COMMIT,2)]:
            with self.assertRaises(Refused):
                h.resume(self.pending,commit,seq,self.pin,'stage',0)
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)
            h.unpack(self.pending,dest,h.signed_files(1))
            (dest/'audit.json').write_bytes(b'{}')
            self.pending.unlink()
            h.pack(dest,self.pending,h.signed_files(1))
            with self.assertRaisesRegex(Refused,'audit'):
                self.run_phase('stage',0)
        with zipfile.ZipFile(self.pending,'a') as z:
            z.writestr('../escape',b'bad')
        with self.assertRaisesRegex(Refused,'unsafe'):
            self.run_phase('stage',0)
        self.assertFalse(self.api.calls)

    def test_corrupt_offer_stops_before_first_shard_and_hydrates_cleanly(self):
        self.fixture()
        self.seal()
        url=p.BASE+'wa-1-database/database.zip'
        self.api.reject=url
        with self.assertRaisesRegex(RuntimeError,'integrity'):
            self.run_phase('stage',0)
        self.assertEqual(self.api.patch_order,['wa-1-database'])
        self.api.reject=None
        self.run_phase('stage',0)
        raw=self.api.downloads[url]
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(parse(z.read('inventory.json')),self.body)
            self.assertIn(b'ODbL',z.read('DATABASE.md'))
            self.assertNotIn('audit.json',z.namelist())
            self.assertEqual(len(z.namelist()),15)
        with patch.object(p,'public_bytes',return_value=raw):
            p.hydrate(self.root,self.body)
        folder=self.root/'sequence-1'
        self.assertEqual((folder/'atlas/index.json').read_bytes(),b'atlas/index.json')
        self.assertEqual(len(list((folder/'objects').iterdir())),10)
        with patch.object(p,'public_bytes',return_value=raw), self.assertRaises(p.protocol.Refused):
            self.body['files']['atlas/index.json']['raw_sha256']='1'*64
            p.hydrate(self.root/'other',self.body)
        self.assertFalse((self.root/'other/sequence-1').exists())

    def test_explicit_confirm_after_lost_stable_response(self):
        self.fixture()
        self.seal()
        self.run_phase('stage',0)
        self.api.reject=p.LATEST
        with self.assertRaises(RuntimeError):
            self.run_phase('finish')
        self.api.reject=None
        with self.assertRaisesRegex(RuntimeError,'Expected first'):
            self.run_phase('finish')
        self.run_phase('confirm')
        self.assertEqual(self.api.patch_order.count('wa-1-channel'),1)

    def test_changed_head_or_draft_blocks_later_jobs(self):
        self.fixture()
        self.seal()
        self.run_phase('stage',0)
        self.api.head='c'*40
        with self.assertRaisesRegex(RuntimeError,'commit'):
            self.run_phase('finish')
        self.api.head=COMMIT
        self.api.drafts[2]['body']='different'
        with self.assertRaisesRegex(RuntimeError,'Different release'):
            self.run_phase('finish')
        self.assertIsNone(self.api.last)

    def test_receipt_bound_to_sequence_and_predecessor(self):
        path = self.root/'prior.json'
        path.write_bytes(canonical(dict(sequence=1,channel_sha256='a'*64,checkpoint_sha256='b'*64)))
        os.environ['WA_PRIOR_RECEIPT']=sha(path.read_bytes())
        h.require_receipt(path,2,'a'*64)
        with patch.dict(os.environ,WA_PRIOR_RECEIPT='c'*64),self.assertRaises(Refused):
            h.require_receipt(path,2,'a'*64)
        for n, digest in [(2,'c'*64),(3,'a'*64)]:
            with self.assertRaises(Refused):
                h.require_receipt(path,n,digest)

    def test_forged_change_list_cannot_skip_repeat(self):
        self.fixture()
        self.report['changed']=['atlas/index.json']
        self.report.pop('repeat')
        self.save()
        with self.assertRaisesRegex(Refused,'plan mismatch'):
            self.seal()
        self.assertFalse(self.pending.exists())

    def test_wrong_predecessor_or_adjusted_payload_is_rejected(self):
        self.fixture()
        self.report['payload_bytes']+=1
        self.save()
        with self.assertRaisesRegex(Refused,'plan mismatch'):
            self.seal()
        self.old['osm']='2026-12-13'
        with self.assertRaisesRegex(Refused,'baseline'):
            self.seal()

    def test_real_signed_offer_to_client_before_channel(self):
        import test_update as client
        import update
        self.fixture(components=client.fixture())
        self.seal()
        self.run_phase('stage',0)
        self.assertIsNone(self.api.last)
        http=client.HTTP()
        http.opener=client.Origin()
        http.opener.urls=self.api.downloads
        ticket=self.api.downloads[p.BASE+'wa-1-database/initial.json']
        report={}
        root=self.root/'headunit'
        with update.locked(root,self.pin):
            with self.assertRaisesRegex(Refused,'approval'):
                update.initial_install(root,self.pin,http,report,ticket)
            self.assertFalse(http.opener.requests)
            update.initial_install(root,self.pin,http,report,ticket,report['approval_required'])
            self.assertEqual(report['status'],'staged')
            self.assertEqual(http.received['payload'],report['payload_required'])
            self.run_phase('finish')
            self.assertEqual((root/'channel.json').read_bytes(),self.api.downloads[p.LATEST])

    def test_first_download_includes_audit_binding_and_measured_signatures(self):
        self.fixture()
        self.seal()
        with zipfile.ZipFile(self.pending) as archive:
            plan = self.report['transfer']
            pointer = len(archive.read('channel.json'))
            target = len(archive.read('manifest.json'))
            self.assertEqual([pointer, target], [plan['channel_bytes'], plan['manifest_bytes']])
            self.assertEqual(plan['empty_cache_bytes'], pointer+target+sum(
                e.file_size for e in archive.infolist() if e.filename.startswith('objects/')))

    def test_wrong_transfer_metadata_rejected_before_key_use(self):
        self.fixture()
        self.report['transfer']['ordinary_bytes'] -= 1
        self.save()
        with self.assertRaisesRegex(Refused, 'transfer'):
            self.seal()
        self.assertEqual(self.pipe.tell(),0)
        self.assertFalse(self.pending.exists())

    def test_unaccounted_manifest_field_rejected_before_key_use(self):
        self.fixture()
        self.body['extra'] = 'unplanned'
        self.save()
        with self.assertRaisesRegex(Refused, 'transfer'):
            self.seal()
        self.assertEqual(self.pipe.tell(),0)

    def test_adjusted_delta_stats_block_signing(self):
        self.fixture()
        self.report['delta_projection']['payload_bytes']=0
        self.save()
        with self.assertRaisesRegex(Refused,'delta binding'):
            self.seal()

    def test_no_storage_or_seed_environment_on_signer(self):
        self.fixture()
        for name in ('AWS_ACCESS_KEY_ID','BACKUP_AWS_SESSION_TOKEN','WA_SIGN_SEED',
                     'WA_CONFIRM_TOKEN','GITHUB_ACTIONS','WA_REPO_METADATA_TOKEN'):
            with patch.dict(os.environ,{name:'fixture'}),self.assertRaisesRegex(Refused,'separation'):
                self.seal()
            self.assertEqual(self.pipe.tell(),0)
        self.assertFalse(self.pending.exists())

    def test_source_mismatch_before_key_use(self):
        self.fixture()
        self.report['sources']['osm']['sha256']='c'*64
        self.save()
        with self.assertRaisesRegex(Refused,'source mismatch'):
            self.seal()
        self.assertEqual(self.pipe.tell(),0)

    def test_bad_regional_watermarks_refused_before_key_use(self):
        self.fixture()
        source = self.report['sources']['osm']
        for field, invalid in [('sequence',True),('sequence',-1),('sequence',10**9),
                               ('timestamp','2026-12-12T29:00:00Z'),('sha256','Z'*64)]:
            with self.subTest(field=field,invalid=invalid):
                original = source[field]
                try:
                    source[field] = self.body['sources']['osm'][field] = invalid
                    manifest.account_transfer(self.body,self.old,self.report,{})
                    self.save()
                    with self.assertRaisesRegex(Refused,'regional watermark'):
                        self.seal()
                    self.assertEqual(self.pipe.tell(),0)
                    self.assertFalse(self.pending.exists())
                finally:
                    source[field] = self.body['sources']['osm'][field] = original
                    self.pending.unlink(missing_ok=True)

    def test_precomputed_recovery_record_matches_confirmed_receipt(self):
        self.fixture()
        self.seal()
        digest=sha(self.pending.read_bytes())
        record=parse(h.recovery_record(self.pending,1,COMMIT,digest))
        self.assertFalse(self.api.calls)
        self.assertEqual(record['pending'],digest)
        with self.assertRaises(Refused):
            h.recovery_record(self.pending,1,COMMIT,'0'*64)
        self.run_phase('stage',0)
        result=self.run_phase('finish')
        self.assertEqual(record['receipt'],sha(canonical(dict(sequence=1,commit=COMMIT,
            checkpoint_sha256=digest,channel_sha256=sha(self.api.downloads[p.LATEST]),release=result))))

    def test_expired_ticket_cannot_start_or_promote_a_draft(self):
        self.fixture()
        self.seal()
        now=h.time.time()
        with patch.object(p.time,'time',return_value=now+4000),self.assertRaisesRegex(RuntimeError,'expires'):
            self.run_phase('stage',0)
        self.assertFalse(self.api.drafts)
        with patch.object(p.time,'time',side_effect=[now,now,now+4000]),self.assertRaisesRegex(RuntimeError,'expires'):
            self.run_phase('stage',0)
        self.assertFalse(self.api.patch_order)
        with patch.object(p.time,'time',return_value=now+4000),self.assertRaisesRegex(RuntimeError,'expires'):
            self.run_phase('stage',0)
        self.assertFalse(self.api.patch_order)
        self.run_phase('stage',0)
        with patch.object(p.time,'time',return_value=now+4000):
            self.run_phase('finish')
            self.run_phase('confirm')

    def test_offline_cli_checks_baseline_before_reading_pipe(self):
        import sys
        import types
        self.fixture()
        (self.root/'publisher.pub.hex').write_text(self.pin.hex())
        baseline=canonical([self.old,None])
        (self.root/'baseline.json').write_bytes(baseline)
        pipe=io.BytesIO(self.key.private_bytes_raw())
        os.environ.update(GITHUB_SHA=COMMIT,WA_APPROVED_COMMIT=COMMIT,WA_SEQUENCE='1',
            GITHUB_REF_PROTECTED='true',GITHUB_REF='refs/heads/main',GITHUB_REPOSITORY=p.REPO,
            GITHUB_EVENT_NAME='workflow_dispatch',WA_PIN_SHA256=sha(self.pin),RUNNER_TEMP=str(self.root),
            WA_APPROVED_BASELINE='0'*64,WA_APPROVED_CANDIDATE=self.digest,
            WA_INITIAL_UNTIL=str(int(h.time.time())+3600))
        self.enterContext(patch.object(sys,'argv',['hosted.py','sign']))
        self.enterContext(patch.object(sys,'stdin',types.SimpleNamespace(buffer=pipe)))
        self.enterContext(patch.object(h,'ROOT',self.root))
        self.enterContext(patch.object(h.os,'umask'))
        git=self.enterContext(patch.object(h.subprocess,'check_output',side_effect=[COMMIT,b'']*2))
        with self.assertRaisesRegex(Refused,'baseline'):
            h.main()
        self.assertEqual(pipe.tell(),0)
        os.environ['WA_APPROVED_BASELINE']=sha(baseline)
        h.main()
        self.assertTrue(pipe.closed)
        self.assertTrue(all(c.kwargs['stdin']==h.subprocess.DEVNULL for c in git.call_args_list))
        self.assertEqual(parse((self.root/'recovery.json').read_bytes())['pending'],sha(self.pending.read_bytes()))
        self.assertFalse(self.api.calls)

    def test_initial_install_to_measured_second_release(self):
        """Exercise both publication paths on a simulated origin with one regional edit."""
        from contextlib import nullcontext
        import random
        import pipeline
        import runner
        import test_update as client
        import update

        parts = client.fixture()
        name = 'features/35-117.jsonl'
        row = parse(parts[name])
        rng = random.Random(54)
        rest = b''.join(canonical([*row[:2], 'Track '+rng.randbytes(16).hex(), *row[3:]])+b'\n'
                        for _ in range(1200))
        parts[name] = canonical(row)+b'\n'+rest
        self.fixture(components=parts)
        self.seal()
        self.run_phase('stage', 0)
        self.run_phase('finish')
        first = self.api.downloads[p.LATEST]
        previous = sha(first)
        prior_channel = h.protocol.channel(first, self.pin)
        old = h.protocol.manifest(self.api.downloads[prior_channel['manifest_url']], prior_channel, self.pin)
        root = self.root/'fresh'
        ticket = self.api.downloads[p.BASE+'wa-1-database/initial.json']
        archive = self.api.downloads[p.BASE+'wa-1-database/database.zip']
        http = client.HTTP()
        http.opener = client.Origin()
        http.opener.urls = self.api.downloads
        with update.locked(root, self.pin):
            consent = prior_channel['manifest_sha256']+':'+str(len(archive))
            update.initial_install(root, self.pin, http, {}, ticket, consent, nullcontext(client.Reader()))
            self.assertEqual(update.current(root), prior_channel['manifest_sha256'])

        receipt = h.receipt_bytes(1, COMMIT, previous, sha(self.pending.read_bytes()))
        (self.root/'prior.json').write_bytes(receipt)
        os.environ['WA_PRIOR_RECEIPT'] = sha(receipt)
        row[2] = 'Edited'
        edit = canonical(row)+b'\n'+rest
        packed = gzip.compress(edit, compresslevel=5, mtime=0)
        cache = self.root/'cache'
        second = self.root/'second.zip'
        signed = self.root/'signed.zip'
        report = {}

        def changed_region(cache, work, old):
            inv = dict(osm=old['osm'], graph=old['graph'], files=dict(old['files']))
            inv['files'][name] = dict(sha256=sha(packed), size=len(packed), raw_sha256=sha(edit),
                                      raw_size=len(edit), bounds=old['files'][name]['bounds'])
            feed = work/'feed'
            (feed/'objects').mkdir(parents=True)
            (feed/'objects'/(sha(packed)+'.gz')).write_bytes(packed)
            (work/'described.json').write_bytes(canonical(inv))
            report.update(h.change_plan.compare(old, inv), sources=self.report['sources'],
                          baseline_sequence=1, baseline_sha256=sha(canonical(old)))
            recipes, report['delta_projection'] = h.object_delta.prepare(
                old, inv, report, cache/'sequence-1', feed)
            manifest.account_transfer(inv, old, report, recipes)
            return report

        with patch.object(runner,'identity',return_value=COMMIT), \
                patch.object(pipeline,'previous',return_value=(old, previous)), \
                patch.object(pipeline,'build',side_effect=changed_region), \
                patch.object(p,'public_bytes',return_value=archive):
            digest = h.build(cache, second, COMMIT, 2, self.pin)
        self.assertEqual(report['changed'],[name])
        self.assertEqual(report['delta_projection']['patches'],1)
        # Independent signer restores donors through the prior database offer.
        with patch.object(p, 'public_bytes', return_value=archive):
            p.hydrate(self.root/'donors',old)
        # The independent signer cannot trust a builder to enforce replication
        # progress. Use valid candidate/audit bindings and identical field widths.
        for n, clock in [(0, '00:00:01'), (1, '00:00:01'), (2, '00:00:00')]:
            with self.subTest(sequence=n, clock=clock), TemporaryDirectory() as temp:
                stage = Path(temp)
                h.unpack(second, stage, h.META)
                target = parse((stage/'target.json').read_bytes())
                audit = parse((stage/'audit.json').read_bytes())
                for data in (target, audit):
                    data['sources']['osm'].update(sequence=n,timestamp=target['osm']+'T'+clock+'Z')
                raw = canonical(audit)
                target['audit_sha256'] = sha(raw)
                (stage/'audit.json').write_bytes(raw)
                (stage/'target.json').write_bytes(canonical(target))
                bad = self.root/('conflict-'+str(n)+'.zip')
                bound = h.pack(stage,bad,h.META)
                os.environ['WA_APPROVED_CANDIDATE'] = bound
                pipe = io.BytesIO(self.key.private_bytes_raw())
                destination = self.root/('refused-'+str(n)+'.zip')
                with self.assertRaisesRegex(Refused, 'regional watermark'):
                    h.sign(bad,destination,bound,COMMIT,2,self.pin,old,previous,pipe)
                self.assertEqual(pipe.tell(),0)
                self.assertFalse(destination.exists())
        os.environ['WA_APPROVED_CANDIDATE'] = digest
        h.sign(second, signed, digest, COMMIT, 2, self.pin, old, previous,
               io.BytesIO(self.key.private_bytes_raw()))
        count = h.resume(signed, COMMIT, 2, self.pin, 'inspect')
        self.assertEqual(count, 2)
        for index in range(count):
            h.resume(signed, COMMIT, 2, self.pin, 'stage', index)
            self.assertEqual(self.api.downloads[p.LATEST],first)
        h.resume(signed, COMMIT, 2, self.pin, 'finish')
        h.resume(signed, COMMIT, 2, self.pin, 'confirm')
        plan = report['transfer']
        meter = client.HTTP(plan['delta_bytes'])
        meter.opener = http.opener
        meter.opener.requests.clear()
        result = {}
        with update.locked(root, self.pin):
            update.run(root, self.pin, meter, result, supervisor=nullcontext(client.Reader()))
            self.assertEqual(result['status'], 'activated')
            self.assertEqual(result['sequence'], 2)
            self.assertEqual(result['delta_objects'], 1)
            self.assertEqual(len(meter.opener.requests), 3)
            self.assertEqual(sum(meter.received.values()), plan['delta_bytes'])
            self.assertEqual(meter.received['payload'],report['delta_projection']['patch_bytes'])
            self.assertEqual((root/'objects'/(sha(packed)+'.gz')).read_bytes(), packed)


    def test_validator_hydrates_verified_prior_before_build(self):
        import pipeline
        import sys
        cache = self.root/'empty-validator'
        self.fixture()
        self.seal()
        self.run_phase('stage', 0)
        url = p.BASE+'wa-1-database/database.zip'
        with zipfile.ZipFile(self.pending) as z:
            digest = sha(z.read('channel.json'))
        def build(dest, work, prior):
            self.assertEqual(dest, cache)
            self.assertEqual(prior, self.body)
            self.assertEqual((dest/'sequence-1/atlas/index.json').read_bytes(),b'atlas/index.json')
            self.assertEqual(len(list((dest/'sequence-1/objects').iterdir())),10)
            return dict(changed=[],removed=[],reasons=[],component_diagnostics={})
        with patch.object(sys,'argv',['pipeline.py','--cache',str(cache)]), \
                patch.object(pipeline,'previous',return_value=(self.body,digest)), \
                patch.object(pipeline,'build',side_effect=build) as actual, \
                patch.object(p,'public_bytes',return_value=self.api.downloads[url]) as get, \
                patch('builtins.print'):
            pipeline.main()
            pipeline.main()
        self.assertEqual(actual.call_count, 2)
        get.assert_called_once_with(url,512*1024**2)
