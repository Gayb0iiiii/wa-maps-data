"""GitHub Releases backend. Call only with an already validated, signed generation.

The runner owns the exclusive publisher lock and checks signatures. This module
never reads a signing key, changes repository settings, or deletes an asset.
"""
import hashlib
from concurrent.futures import ThreadPoolExecutor
import base64
import io
import tempfile
import importlib.util
import os
import re
import stat
import time
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

import requests

import atlas_archive

# Load the reviewed client's wire validation from this exact checkout.
_spec = importlib.util.spec_from_file_location(
    'wa_protocol', Path(__file__).resolve().parents[1] / 'client' / 'protocol.py')
protocol = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(protocol)

REPO = 'Gayb0iiiii/wa-maps-data'
API = 'https://api.github.com/repos/' + REPO
UPLOAD = 'https://uploads.github.com/repos/' + REPO
WEB = 'https://github.com/' + REPO + '/releases/'
BASE = WEB + 'download/'
LATEST = WEB + 'latest/download/channel.json'
MAX_OBJECT = 128 * 1024 * 1024
MAX_MANIFEST = 8 * 1024 * 1024
MAX_CHANNEL = 64 * 1024
HASH = re.compile('[a-f0-9]{64}')
CDN = {'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
ASSET = re.compile(re.escape(BASE) + r'wa-[1-9][0-9]{0,15}(?:-[1-9][0-9]{0,5}/[a-f0-9]{64}\.gz'
                   r'|-database/(?:database\.zip|atlas\.zip|initial\.json)|/manifest\.json|-channel/channel\.json)')
NOTICE = ('Offline WA map data. © OpenStreetMap contributors via Geofabrik, '
          '[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). '
          'Historical TOPO250K Roads, © Commonwealth of Australia '
          '(Geoscience Australia) 2016, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). '
          'Selected, rounded and grouped. Access and closures unknown. '
          'Based on LIVI by Lasse Heitgres (https://github.com/f-io/LIVI).')


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path, limit):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= limit, 'Invalid asset file')
    data = path.read_bytes()
    require(len(data) == st.st_size, 'File changed')
    return data


def session():
    s = requests.Session()
    # No ambient proxies, netrc credentials, cookies or inherited authentication.
    s.trust_env = False
    return s


def public_bytes(url, limit, digest=None, size=None):
    """Unauthenticated clean-client download, with a hard byte limit."""
    require(url == LATEST or ASSET.fullmatch(url), 'Foreign object URL')
    for attempt in range(3):
        current = url
        try:
            for hop in range(5):
                u = urlsplit(current)
                require(u.scheme == 'https' and not u.fragment and
                        (u.netloc in CDN or (u.netloc == 'github.com' and
                         (current == LATEST or ASSET.fullmatch(current)))), 'Unexpected redirect')
                with session() as s, s.get(current, headers={'Accept-Encoding': 'identity',
                                                            'Cache-Control': 'no-cache'},
                                            stream=True, allow_redirects=False, timeout=(10, 60)) as r:
                    if r.is_redirect:
                        current = urljoin(current, r.headers['Location'])
                        continue
                    if r.status_code in (404, 500, 502, 503, 504):
                        break  # allow for short CDN propagation delays
                    require(r.status_code == 200 and
                            r.headers.get('Content-Encoding', 'identity') == 'identity',
                            f'Anonymous download failed ({r.status_code})')
                    length = r.headers.get('Content-Length')
                    require(length is not None and not r.headers.get('Transfer-Encoding') and
                            0 < int(length) <= limit and (size is None or int(length) == size),
                            'Unexpected public transport or byte count')
                    data = bytearray()
                    for part in r.iter_content(65536):
                        require(len(data) + len(part) <= limit, 'Oversize public response')
                        data.extend(part)
                    require(len(data) == int(length) and
                            (digest is None or sha(data) == digest), 'Public asset mismatch')
                    return bytes(data)
            else:
                raise RuntimeError('Redirect limit')
        except requests.RequestException:
            pass  # Never display a signed redirect URL in logs.
        if attempt < 2:
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError('Anonymous read unavailable after bounded retries')


class GitHub:
    def __init__(self, *, readonly=False):
        self.readonly = readonly
        self._token = os.environ.get('WA_CONFIRM_TOKEN' if readonly else 'WA_PUBLISH_TOKEN')
        require(self._token and not any(c.isspace() for c in self._token),
                'missing or invalid GitHub credential')
        self.next_write = time.monotonic() + 9

    def call(self, path, method='GET', body=None, upload=None, missing=False):
        # Absolute API addresses are never taken from remote responses.
        require(path == '' or path.startswith('/'), 'Expected relative endpoint')
        url = (UPLOAD if upload is not None else API) + path
        headers = {'Accept': 'application/vnd.github+json',
                   'X-GitHub-Api-Version': '2026-03-10',
                   'Authorization': 'Bearer ' + self._token,
                   'Cache-Control': 'no-cache'}
        if upload is not None:
            headers['Content-Type'] = 'application/octet-stream'
        writing = method != 'GET'
        if writing:
            require(not self.readonly,'read-only reconciliation')
            time.sleep(max(0, self.next_write - time.monotonic()))
            self.next_write = time.monotonic() + 9
        # An uncertain write is reconciled from the draft on the next invocation.
        attempts = 1 if writing else 3
        for attempt in range(attempts):
            try:
                with session() as s, s.request(method, url, headers=headers, json=body, data=upload,
                                               allow_redirects=False, timeout=(10, 120)) as r:
                    if r.status_code == 404 and missing:
                        return None
                    if r.status_code in (403, 429) or r.headers.get('X-RateLimit-Remaining') == '0':
                        raise RuntimeError('GitHub permission or rate limit. Stop until verified/reset.')
                    if r.status_code in (200, 201):
                        return r.json()
                    if writing or r.status_code not in (500, 502, 503, 504):
                        raise RuntimeError(f'GitHub {method} failed ({r.status_code}). Reconcile state.')
            except requests.RequestException:
                pass
            if attempt + 1 < attempts:
                time.sleep(2 ** (attempt + 1))
        raise RuntimeError('Unconfirmed API operation. Reconcile same generation before retrying.')

    def guard(self, commit):
        meta = self.call('')
        require(meta.get('full_name') == REPO and meta.get('visibility') == 'public' and
                meta.get('private') is False and not meta['archived'] and
                (getattr(self,'readonly',False) or meta.get('permissions', {}).get('push') is True), 'Public writable repo required')
        require(self.call('/immutable-releases').get('enabled') is True, 'Immutable releases required')
        branch = quote(meta['default_branch'], safe='')
        head = self.call('/branches/' + branch)
        require(branch == 'main' and head.get('protected') is True, 'Protected main required')
        require(head['commit']['sha'] == commit,
                'Approved commit must match default branch head')

    def previous(self, sequence, expected, public_key, candidate_files=None):
        last = self.call('/releases/latest', missing=True)
        if expected is None:
            require(sequence == 1 and last is None, 'Expected first publication')
            return set()
        require(last and last['immutable'] is True and not last['draft'] and not last['prerelease'],
                'Stable immutable predecessor missing')
        old_data = public_bytes(LATEST, MAX_CHANNEL, expected)
        channel = protocol.channel(old_data, public_key)
        n = channel['sequence']
        require(type(n) is int and 0 < n < sequence and last['tag_name'] == f'wa-{n}-channel' and
                channel['manifest_url'] == BASE + f'wa-{n}/manifest.json', 'Stale or mismatched channel')
        if candidate_files is None:
            return
        data = public_bytes(channel['manifest_url'], MAX_MANIFEST,
                            channel['manifest_sha256'], channel['manifest_size'])
        manifest = protocol.manifest(data, channel, public_key)
        require(manifest['sequence'] == n, 'Predecessor sequence mismatch')
        old = manifest['files']
        require({k: v['raw_sha256'] for k, v in candidate_files.items()} !=
                {k: v['raw_sha256'] for k, v in old.items()}, 'No content changes')
        by_raw = {v['raw_sha256']: (v['url'], v['sha256'], v['size']) for v in old.values()}
        for item in candidate_files.values():
            if item['raw_sha256'] in by_raw:
                require((item['url'], item['sha256'], item['size']) == by_raw[item['raw_sha256']],
                        'Identical content must reuse the previous object')
        return set(by_raw.values())

    def index(self):
        # The runner holds the single-writer lock. Scan the release history once.
        if not hasattr(self, '_releases'):
            items = defaultdict(list)
            for page in range(1, 101):
                batch = self.call(f'/releases?per_page=100&page={page}')
                for item in batch:
                    items[item['tag_name']].append(item)
                if len(batch) < 100:
                    break
            else:
                raise RuntimeError('Incomplete release lookup')
            self._releases = items
        return self._releases

    def verify_reuse(self, reused):
        # Immutable objects can disappear if a whole release is removed.
        # Confirm the complete set of old shard releases without fetching old payloads.
        for tag in sorted({url.removeprefix(BASE).split('/')[0] for url, _, _ in reused}):
            records = self.index()[tag]
            require(len(records) == 1 and records[0]['immutable'] is True and
                    records[0]['draft'] is False, 'Missing immutable dependency')

    def draft(self, tag, commit, stable, manifest_hash, verify_only, guard=None, *, atlas=False):
        # Include drafts, which may be invisible to the by-tag endpoint.
        seq = tag.split('-')[1]
        text = (NOTICE + f'\n\n[Complete database]({BASE}wa-{seq}-database/database.zip) '
                f'[Format and attribution](https://github.com/{REPO}/blob/{commit}/DATABASE.md)' + '\n\nManifest SHA-256 ' + manifest_hash +
                f'\n\n[Build source and notices](https://github.com/{REPO}/tree/{commit})')
        if atlas:
            text += (f'\n\n[Westward 4WD track atlas]({BASE}wa-{seq}-database/atlas.zip) '
                     f'[Track sources and attribution](https://github.com/{REPO}/blob/{commit}/track-library/SOURCES.md)')
        candidates = self.index()[tag]
        require(len(candidates) <= 1, 'Duplicate releases')
        if candidates:
            obj = candidates[0]
            require(obj['target_commitish'] == commit and obj['body'].replace('\r\n', '\n') == text and
                    obj['prerelease'] is (not stable), 'Different release already occupies this tag')
            require(verify_only or not stable or obj['draft'], 'Stable publication already exists. Verify latest.')
            return obj
        require(not verify_only, 'Missing completed release')
        require(self.call('/git/ref/tags/' + tag, missing=True) is None, 'Existing tag collision')
        if guard:
            guard()
        return self.call('/releases', method='POST',
                         body=dict(tag_name=tag, name=tag, target_commitish=commit, body=text,
                                   draft=True, prerelease=not stable, make_latest='false'))

    def asset_list(self, prefix):
        found = {}
        for page in range(1, 10):
            batch = self.call(prefix + f'/assets?per_page=100&page={page}')
            for item in batch:
                require(item['name'] not in found, 'Duplicate release asset')
                found[item['name']] = item
            if len(batch) < 100:
                return found
        raise RuntimeError('Too many release assets')

    def release(self, tag, assets, commit, manifest_hash, final_guard=None, *, verify_only=False,
                draft_guard=None, atlas=False):
        stable = final_guard is not None
        obj = self.draft(tag, commit, stable, manifest_hash, verify_only, draft_guard, atlas=atlas)
        require(not verify_only or obj['draft'] is False, 'Unfinished release')
        require(type(obj['id']) is int and obj['tag_name'] == tag and
                obj['target_commitish'] == commit, 'Release identity mismatch')
        if obj['draft'] and draft_guard:
            draft_guard()
        prefix = '/releases/' + str(obj['id'])
        current = self.asset_list(prefix)
        require(current.keys() <= assets.keys(), 'Unknown draft assets')

        def check(item, name, digest, size):
            require(item['state'] == 'uploaded' and item['name'] == name and
                    item['size'] == size and item['digest'] == 'sha256:' + digest,
                    'GitHub asset size or digest mismatch')

        for name, (path, digest, size) in sorted(assets.items()):
            if name not in current:
                require(obj['draft'], 'Missing immutable asset')
                data = read(path, size)
                require(sha(data) == digest and len(data) == size, 'Local bytes changed')
                current[name] = self.call(prefix + '/assets?name=' + quote(name, safe=''),
                                          method='POST', upload=data)
            check(current[name], name, digest, size)
        if obj['draft']:
            latest = self.asset_list(prefix)
            require(latest.keys() == assets.keys(), 'Changed draft')
            for name, (_, digest, size) in assets.items():
                check(latest[name], name, digest, size)
            # Verify the draft still belongs to the same signed bundle.
            detail = self.call(prefix)
            require(detail['draft'] and all(detail.get(k) == obj.get(k) for k in
                    ('tag_name', 'target_commitish', 'body', 'prerelease', 'id')),
                    'Release metadata changed while uploading')
            # Do not sleep for the usual write interval after the last pointer check.
            time.sleep(max(0, self.next_write - time.monotonic()))
            self.guard(commit)
            require(self.call('/git/ref/tags/' + tag, missing=True) is None,
                    'Unexpected tag before publication')
            if draft_guard:
                draft_guard()
            if stable:
                final_guard()
            obj = self.call(prefix, method='PATCH', body=dict(draft=False, prerelease=not stable,
                                                              make_latest='true' if stable else 'false'))
        require(obj['immutable'] is True and not obj['draft'] and obj['prerelease'] is (not stable)
                and obj['tag_name'] == tag, 'Published release state unconfirmed')
        require(self.call('/commits/' + tag)['sha'] == commit, 'Wrong release commit')
        def verify_public(item):
            name, (_, digest, size) = item
            public_bytes(BASE + tag + '/' + name, size, digest, size)
        # Only parallelise small anonymous reads. Every result is required before promotion.
        if verify_only and len(assets)>1 and max(a[2] for a in assets.values())<=8*1024**2:
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(verify_public,sorted(assets.items())))
        else:
            for item in sorted(assets.items()):
                verify_public(item)


def hydrate(cache, old):
    """Fresh runner only. Trust the verified prior manifest, never ZIP paths or metadata."""
    directory = cache/f"sequence-{old['sequence']}"
    if directory.exists() or directory.is_symlink():
        require(directory.is_dir() and not directory.is_symlink(), 'unsafe prior directory')
        return
    protocol.check_files(old['files'],old['sequence'])
    url = BASE + f"wa-{old['sequence']}-database/database.zip"
    data = public_bytes(url,512*1024**2)
    cache.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp, zipfile.ZipFile(io.BytesIO(data)) as z:
        dest = Path(tmp)/'verified'
        (dest/'objects').mkdir(parents=True)
        (dest/'atlas').mkdir()
        expected = {'objects/'+row['sha256']+'.gz' for row in old['files'].values()}
        expected.update(('manifest.json','inventory.json','NOTICE','LICENSE','DATABASE.md'))
        require(set(z.namelist())==expected and len(z.namelist())==len(expected), 'database file set')
        for name, row in old['files'].items():
            file = 'objects/'+row['sha256']+'.gz'
            info = z.getinfo(file)
            require(info.compress_type==zipfile.ZIP_STORED and info.file_size==info.compress_size==row['size'],
                    'database member size')
            if not (dest/file).exists():
                (dest/file).write_bytes(z.read(info))
            raw = protocol.verify_object(dest/file,row)
            if name.startswith('atlas/'):
                (dest/name).write_bytes(raw)
        dest.rename(directory)


def database(bundle, manifest, signed, location):
    """Build from an explicit allowlist. Never include review data, keys or personal files."""
    path = location/'database.zip'
    root = Path(__file__).resolve().parents[1]
    entries = {'manifest.json': signed, 'inventory.json': protocol.canonical(manifest)}
    for name in ('DATABASE.md', 'NOTICE', 'LICENSE'):
        entries[name] = read(root/name, 1024*1024)
    seen = set()
    with path.open('xb') as handle, zipfile.ZipFile(handle, 'w') as archive:
        for name, data in entries.items():
            archive.writestr(zipfile.ZipInfo(name), data)
        for key, row in sorted(manifest['files'].items()):
            name = row['sha256']+'.gz'
            if name in seen:
                continue
            seen.add(name)
            obj = bundle/'objects'/name
            protocol.verify_object(obj, row)
            data = read(obj, row['size'])
            require(sha(data) == row['sha256'], 'Database object changed')
            archive.writestr(zipfile.ZipInfo('objects/'+name), data)
    require(path.stat().st_size <= 512*1024**2, 'Database offer exceeds hosted memory budget')
    return path, sha(path.read_bytes()), path.stat().st_size


def publish(bundle: Path, expected_previous_sha256: str | None, commit: str, public_key: bytes,
            *, phase='full', shard=None):
    """Publish a verified signed bundle under a runner-wide exclusive lock."""
    require(re.fullmatch('[0-9a-f]{40}', commit), 'Full commit SHA required')
    require(expected_previous_sha256 is None or HASH.fullmatch(expected_previous_sha256),
            'Invalid predecessor digest')
    bundle = Path(bundle)
    channel_file, manifest_file = bundle / 'channel.json', bundle / 'manifest.json'
    channel_data = read(channel_file, MAX_CHANNEL)
    manifest_data = read(manifest_file, MAX_MANIFEST)
    channel = protocol.channel(channel_data, public_key)
    manifest = protocol.manifest(manifest_data, channel, public_key)
    n = channel['sequence']
    require(type(n) is int and 0 < n < 2**53 and n == manifest['sequence'] and
            manifest.get('commit') == commit and channel['manifest_size'] == len(manifest_data)
            and channel['manifest_sha256'] == sha(manifest_data) and
            channel['manifest_url'] == BASE + f'wa-{n}/manifest.json', 'Wrong manifest binding')
    require(manifest['files'] and not (bundle / 'objects').is_symlink(), 'Missing files or link')
    tracks = manifest['sources'].get('tracks')
    atlas = isinstance(tracks, dict) and 'archive' in tracks
    if atlas:
        signed_archive = tracks['archive']
        require(isinstance(signed_archive, dict) and set(signed_archive) == {'sha256', 'size'} and
                isinstance(signed_archive['sha256'], str) and HASH.fullmatch(signed_archive['sha256']) and
                protocol.integer(signed_archive['size'], atlas_archive.MAX_ZIP), 'Invalid signed atlas archive')
    shards = defaultdict(dict)
    reused = set()
    assets = list(manifest['files'].values())
    assets.extend(recipe['patch'] for recipe in manifest.get('deltas', {}).values())
    for row in assets:
        url, digest, size = row['url'], row['sha256'], row['size']
        require(HASH.fullmatch(digest) and type(size) is int and 0 < size <= MAX_OBJECT, 'Bad object')
        name = digest + '.gz'
        match = re.fullmatch(re.escape(BASE) + r'(wa-([1-9][0-9]{0,15})-[1-9][0-9]{0,5})/' + re.escape(name), url)
        require(match and int(match[2]) <= n, 'Bad immutable URL')
        if int(match[2]) < n:
            reused.add((url, digest, size))
        else:
            path = bundle / 'objects' / name
            protocol.verify_object(path, row)
            shards[match[1]][name] = (path, digest, size)
    require(all(len(files) <= 800 for files in shards.values()), 'Oversize shard')
    require(phase in ('full','stage','finish','confirm'), 'Unknown publication phase')
    tags = sorted(shards)
    require((phase == 'stage' and type(shard) is int and 0 <= shard < max(1,len(tags)))
            or (phase != 'stage' and shard is None), 'Invalid shard selection')
    api = GitHub(readonly=phase=='confirm')
    api.guard(commit)
    confirming = phase == 'confirm'
    if confirming:
        require(api.call('/releases/latest')['tag_name'] == f'wa-{n}-channel', 'Manual reconciliation needed')
        previous = set()
    else:
        previous = api.previous(n, expected_previous_sha256, public_key, manifest['files'])
    api.verify_reuse(reused)
    for url, digest, size in sorted(reused - previous):
        public_bytes(url, size, digest, size)
    # The first visible asset must itself fulfil the complete database offer.
    # Recreate the same ZIP on restart, never trust a cached extra member.
    with tempfile.TemporaryDirectory(dir=bundle) as tmp:
        location = Path(tmp)
        for url, digest, size in reused:
            path = bundle/'objects'/(digest+'.gz')
            if not path.exists():
                with path.open('xb') as out:
                    out.write(public_bytes(url,size,digest,size))
        # Recreate the companion from the complete set, including reused
        # objects. Fail before the first draft if the signed bytes disagree.
        if atlas:
            companion = location/'atlas.zip'
            built = atlas_archive.build(bundle/'objects', manifest['files'], companion)
            require(built == signed_archive, 'Signed atlas archive mismatch')
        offer = database(bundle, manifest, manifest_data, location)
        verify = phase in ('finish','confirm')
        contents = {'database.zip':offer}
        if atlas:
            contents['atlas.zip'] = (companion, signed_archive['sha256'], signed_archive['size'])
        initial = bundle/'initial.json'
        ticket_guard = None
        if initial.exists():
            data = read(initial,128*1024)
            auth = protocol.verify(data,public_key)
            require(n==auth['sequence']==1 and auth['purpose']=='wa-initial-v1'
                    and all(protocol.canonical(auth[k])==protocol.canonical(channel[k]) for k in protocol.COMMON)
                    and type(auth['expires']) is int and offer[2] <= 500_000_000
                    and (auth['archive_sha256'],auth['archive_size']) == offer[1:]
                    and base64.b64decode(auth['channel'],validate=True)==channel_data,
                    'initial offer mismatch')
            def ticket_guard():
                # Allow for the final PATCH timeout. Immutable releases remain verifiable after expiry.
                now = time.time()
                require(now + 180 < auth['expires'] <= now + 7*86400, 'initial ticket expires too soon')
            contents['initial.json'] = (initial,sha(data),len(data))
        api.release(f'wa-{n}-database', contents, commit, sha(manifest_data),
                    draft_guard=ticket_guard, verify_only=verify or (phase == 'stage' and shard != 0),
                    atlas=atlas)
    if phase == 'stage':
        if tags:
            api.release(tags[shard], shards[tags[shard]], commit, sha(manifest_data), atlas=atlas)
        return 'Staged only'
    for tag, assets in sorted(shards.items()):
        api.release(tag, assets, commit, sha(manifest_data), verify_only=verify, atlas=atlas)
    api.release(f'wa-{n}', {'manifest.json': (manifest_file, sha(manifest_data), len(manifest_data))},
                commit, sha(manifest_data), verify_only=confirming, atlas=atlas)
    tag = f'wa-{n}-channel'
    api.release(tag, {'channel.json': (channel_file, sha(channel_data), len(channel_data))}, commit,
                sha(manifest_data), verify_only=confirming, atlas=atlas,
                final_guard=lambda: api.previous(n, expected_previous_sha256, public_key))
    require(api.call('/releases/latest')['tag_name'] == tag, 'Latest pointer unconfirmed')
    public_bytes(LATEST, MAX_CHANNEL, sha(channel_data), len(channel_data))
    return WEB + 'tag/' + tag
