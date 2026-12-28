#!/usr/bin/env python3
"""Build free-node + self-registered WARP subscription.
Runs in GitHub Actions (raw TCP/UDP egress). Never prints secrets:
WARP private key / access token only go into sub.yaml (by design, public repo).
"""
import base64, collections, concurrent.futures, copy, datetime, hashlib, json, os, re, statistics, subprocess, sys, time, urllib.parse, urllib.request

try:
    import yaml
except ImportError:
    subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', 'pyyaml'])
    import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, '.work'); os.makedirs(WORK, exist_ok=True)
SOURCES = [
    'https://raw.githubusercontent.com/looomix/Node-Configs/refs/heads/main/configs/clash/proxies.yaml',
    'https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/clash.yml',
    'https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/Eternity.yml',
    'https://raw.githubusercontent.com/anaer/Sub/main/clash.yaml',
    'https://raw.githubusercontent.com/zhuhaiuk/free-nodes/main/clash_config.yaml',
    'https://raw.githubusercontent.com/vxiaov/free_proxies/main/clash/clash.provider.yaml',
]
REGIONS = {'JP': ['日本', 'japan', 'tokyo', 'osaka', '🇯🇵'], 'KR': ['韩国', 'korea', 'seoul', '🇰🇷'],
           'HK': ['香港', 'hong kong', 'hongkong', '🇭🇰'], 'SG': ['新加坡', 'singapore', '🇸🇬']}
FLAGS = {'JP': '🇯🇵', 'KR': '🇰🇷', 'HK': '🇭🇰', 'SG': '🇸🇬'}
KEEP = {'ss', 'vmess', 'vless', 'trojan', 'hysteria2', 'tuic'}
TEST_URL = 'https://cp.cloudflare.com/generate_204'
MIHOMO_URL = 'https://github.com/MetaCubeX/mihomo/releases/download/v1.19.36/mihomo-linux-amd64-compatible-v1.19.36.gz'
WGCF_URL = 'https://github.com/ViRb3/wgcf/releases/download/v2.3.1/wgcf_2.3.1_linux_amd64'

def sh(cmd, **kw):
    return subprocess.run(cmd, shell=True, text=True, capture_output=True, **kw)

def download(url, dest):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36'})
    with urllib.request.urlopen(req, timeout=90) as r, open(dest, 'wb') as f:
        f.write(r.read())

def fetch_candidates():
    seen, cand = set(), []
    for url in SOURCES:
        fn = os.path.join(WORK, hashlib.md5(url.encode()).hexdigest() + '.yaml')
        try:
            download(url, fn)
            d = yaml.safe_load(open(fn, encoding='utf-8', errors='ignore')) or {}
        except Exception as e:
            print('source failed', url, type(e).__name__); continue
        added = 0
        for p in d.get('proxies') or []:
            if not isinstance(p, dict) or p.get('type') not in KEEP: continue
            name, server = str(p.get('name', '')), str(p.get('server', ''))
            if not server or server.startswith(('127.', '10.', '192.168.')) or 'localhost' in server: continue
            reg = next((r for r, ks in REGIONS.items()
                        if any(k in name.lower() for k in ks) or re.search(r'(?<![A-Za-z])' + r + r'(?![A-Za-z])', name)), None)
            if not reg: continue
            q = {k: v for k, v in p.items() if k != 'name'}
            h = hashlib.sha256(json.dumps(q, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
            if h in seen: continue
            seen.add(h); cand.append({'region': reg, 'proxy': p}); added += 1
        print('source ok', url.split('/')[3], 'added', added)
    print('candidates', len(cand), dict(collections.Counter(c['region'] for c in cand)))
    return cand

def ensure_tools():
    mihomo = os.path.join(WORK, 'mihomo'); wgcf = os.path.join(WORK, 'wgcf')
    if not os.path.exists(mihomo):
        download(MIHOMO_URL, mihomo + '.gz'); sh(f'gunzip -f {mihomo}.gz && chmod +x {mihomo}')
    if not os.path.exists(wgcf):
        download(WGCF_URL, wgcf); sh(f'chmod +x {wgcf}')
    print(sh(f'{mihomo} -v').stdout.strip())
    return mihomo, wgcf

class Mihomo:
    def __init__(self, binary, cfg, port=19090, mixed=17890):
        self.port, self.mixed = port, mixed
        cfg.setdefault('external-controller', f'127.0.0.1:{port}')
        cfg.setdefault('mixed-port', mixed)
        cfg.setdefault('allow-lan', False); cfg.setdefault('mode', 'rule')
        cfg.setdefault('log-level', 'warning'); cfg.setdefault('dns', {'enable': False})
        self.path = os.path.join(WORK, f'mihomo-{port}.yaml')
        yaml.safe_dump(cfg, open(self.path, 'w', encoding='utf-8'), allow_unicode=True, sort_keys=False)
        os.chmod(self.path, 0o600)
        r = sh(f'{binary} -t -d {WORK} -f {self.path}')
        if r.returncode != 0:
            print(r.stdout[-2000:], r.stderr[-2000:]); raise RuntimeError('mihomo config invalid')
        self.proc = subprocess.Popen([binary, '-d', WORK, '-f', self.path],
                                     stdout=open(os.path.join(WORK, f'mihomo-{port}.log'), 'w'), stderr=subprocess.STDOUT)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(50):
            try:
                self.opener.open(f'http://127.0.0.1:{port}/version', timeout=2); return
            except Exception: time.sleep(0.2)
        raise RuntimeError('mihomo did not start')
    def delay(self, name, timeout=6000, url=TEST_URL):
        q = urllib.parse.urlencode({'url': url, 'timeout': timeout})
        url = f"http://127.0.0.1:{self.port}/proxies/{urllib.parse.quote(name)}/delay?{q}"
        try:
            with self.opener.open(url, timeout=timeout / 1000 + 10) as r:
                return json.load(r).get('delay')
        except Exception:
            return None
    def select(self, group, name):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/proxies/{urllib.parse.quote(group)}",
                                     data=json.dumps({'name': name}).encode(), method='PUT',
                                     headers={'Content-Type': 'application/json'})
        self.opener.open(req, timeout=5).read()
    def trace_via_mixed(self):
        # curl through mihomo mixed port; parse colo/loc only
        r = sh(f"curl -s -x http://127.0.0.1:{self.mixed} --max-time 20 https://cp.cloudflare.com/cdn-cgi/trace")
        d = dict(line.split('=', 1) for line in r.stdout.strip().splitlines() if '=' in line)
        return {k: d.get(k) for k in ('colo', 'loc', 'warp')}
    def stop(self):
        self.proc.terminate()
        try: self.proc.wait(timeout=5)
        except Exception: self.proc.kill()

def test_free(mihomo, cand):
    proxies, meta = [], []
    for i, c in enumerate(cand):
        p = copy.deepcopy(c['proxy']); name = f"{c['region']}-{i:03d}"
        p['name'] = name; p.pop('dialer-proxy', None)
        if p.get('type') in ('ss', 'vmess', 'vless', 'trojan'): p['udp'] = True
        proxies.append(p); meta.append((name, c))
    cfg = {'proxies': proxies, 'proxy-groups': [{'name': 'TEST', 'type': 'select', 'proxies': [m[0] for m in meta]}],
           'rules': ['MATCH,TEST']}
    m = Mihomo(mihomo, cfg)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=48) as ex:
            delays = list(ex.map(lambda nm: m.delay(nm, 6000), [x[0] for x in meta]))
        ok_count = sum(1 for d in delays if d)
        print('free ok primary', ok_count, '/', len(meta), flush=True)
        if ok_count < 15:
            # generate_204 can 403 on some exit IPs while the node itself works;
            # retest failures against trace to tell dead nodes from bot checks.
            failed = [i for i, d in enumerate(delays) if not d]
            with concurrent.futures.ThreadPoolExecutor(max_workers=48) as ex:
                d2 = list(ex.map(lambda i: m.delay(meta[i][0], 6000, 'https://cp.cloudflare.com/cdn-cgi/trace'), failed))
            for i, d in zip(failed, d2):
                if d: delays[i] = d
            print('free ok after trace fallback', sum(1 for d in delays if d), '/', len(meta), flush=True)
    finally:
        m.stop()
    ok = [{'region': c['region'], 'proxy': c['proxy'], 'delay': d} for (nm, c), d in zip(meta, delays) if d]
    ok.sort(key=lambda x: x['delay'])
    print('free ok', len(ok), '/', len(cand), dict(collections.Counter(x['region'] for x in ok)))
    # ~40, balanced: guarantee JP>=8 (borrow group), KR/HK/SG>=4 when available
    chosen, rest = [], list(ok)
    for reg, need in [('JP', 8), ('KR', 4), ('HK', 4), ('SG', 4)]:
        for x in [y for y in rest if y['region'] == reg][:need]:
            chosen.append(x); rest.remove(x)
    chosen += rest[:max(0, 40 - len(chosen))]
    chosen.sort(key=lambda x: x['delay'])
    return chosen[:40], len(ok)

def register_warp(wgcf):
    wd = os.path.join(WORK, 'warp'); os.makedirs(wd, exist_ok=True)
    for f in ('wgcf-account.toml', 'wgcf-profile.conf'):
        p = os.path.join(wd, f)
        if os.path.exists(p): os.remove(p)
    r = sh(f'cd {wd} && {wgcf} register --accept-tos')
    if r.returncode != 0 and '429' not in (r.stdout + r.stderr):
        print('wgcf register failed once, retrying after 20s:', (r.stdout + r.stderr)[-400:], flush=True)
        time.sleep(20)
        for f in ('wgcf-account.toml', 'wgcf-profile.conf'):
            p = os.path.join(wd, f)
            if os.path.exists(p): os.remove(p)
        r = sh(f'cd {wd} && {wgcf} register --accept-tos')
    if r.returncode != 0:
        tail = re.sub(r'[A-Za-z0-9+/=_-]{32,}', '***', (r.stdout + r.stderr)[-800:])
        print('wgcf register failed:', tail); raise RuntimeError('wgcf register failed: ' + tail[-300:])
    r = sh(f'cd {wd} && {wgcf} generate')
    if r.returncode != 0:
        print('wgcf generate failed:', (r.stdout + r.stderr)[-800:]); raise RuntimeError('wgcf generate failed')
    prof = open(os.path.join(wd, 'wgcf-profile.conf')).read()
    get = lambda k: re.search(rf'^{k}\s*=\s*(.+)$', prof, re.M).group(1).strip()
    addrs = [a.strip() for a in get('Address').split(',')]
    warp = {'private-key': get('PrivateKey'), 'public-key': get('PublicKey'),
            'ip': addrs[0].split('/')[0], 'ipv6': addrs[1].split('/')[0] if len(addrs) > 1 else None}
    # reserved (client_id) via API, best effort; token never printed
    try:
        acct = open(os.path.join(wd, 'wgcf-account.toml')).read()
        dev = re.search(r"device_id\s*=\s*'([^']+)'", acct).group(1)
        tok = re.search(r"access_token\s*=\s*'([^']+)'", acct).group(1)
        req = urllib.request.Request(f'https://api.cloudflareclient.com/v0a5641/reg/{dev}',
            headers={'Authorization': 'Bearer ' + tok, 'User-Agent': '1.1.1.1/6.38.9-5641 (Android 16.0.0)',
                     'CF-Client-Version': 'a-6.38.9-5641'})
        d = json.load(urllib.request.urlopen(req, timeout=20))
        cid = (d.get('config') or {}).get('client_id')
        if cid: warp['reserved'] = list(base64.b64decode(cid))
        print('reserved obtained:', bool(cid))
    except Exception as e:
        print('reserved not obtained (continuing without):', type(e).__name__)
    print('WARP registered, addresses set, endpoint from profile ignored in favour of scanned IPs')
    return warp

def warp_proxy(warp, name, server, dialer=None):
    p = {'name': name, 'type': 'wireguard', 'server': server, 'port': 2408,
         'ip': warp['ip'], 'private-key': warp['private-key'], 'public-key': warp['public-key'],
         'mtu': 1280, 'remote-dns-resolve': True, 'dns': ['1.1.1.1', '8.8.8.8'], 'udp': True}
    if warp.get('ipv6'): p['ipv6'] = warp['ipv6']
    if warp.get('reserved'): p['reserved'] = warp['reserved']
    if dialer: p['dialer-proxy'] = dialer
    return p

def scan_warp_ips():
    ips = [f'162.159.{seg}.{i}' for seg in (192, 193, 195) for i in range(1, 255)]
    def ping(ip):
        r = sh(f'ping -c 1 -W 1 {ip}')
        m = re.search(r'time[=<]([\d.]+)\s*ms', r.stdout)
        return (ip, float(m.group(1))) if m else None
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        alive = [x for x in ex.map(ping, ips) if x]
    alive.sort(key=lambda x: x[1])
    print('warp ping alive', len(alive), '/', len(ips), 'best', alive[:5])
    return alive

def test_warp(mihomo, warp, alive):
    # ping top-30, then real mihomo delay 4 rounds sequentially (shared key: no concurrent handshakes)
    cands = [ip for ip, _ in alive[:30]] or ['162.159.192.1', '162.159.193.1', '162.159.195.1']
    proxies = [warp_proxy(warp, f'W-{ip}', ip) for ip in cands]
    cfg = {'proxies': proxies, 'proxy-groups': [{'name': 'TEST', 'type': 'select', 'proxies': [p['name'] for p in proxies]}],
           'rules': ['MATCH,TEST']}
    m = Mihomo(mihomo, cfg)
    results = {ip: [] for ip in cands}
    try:
        for rnd in range(4):
            for ip in cands:
                d = m.delay(f'W-{ip}', 8000)
                results[ip].append(d)
            print('warp round', rnd + 1, 'ok', sum(1 for v in results.values() if v[-1]))
        scored = []
        for ip, ds in results.items():
            good = [d for d in ds if d]
            if good:
                scored.append({'ip': ip, 'delays': ds, 'median': statistics.median(good),
                               'ok_count': len(good), 'spread': max(good) - min(good)})
        scored.sort(key=lambda x: (-x['ok_count'], x['median'] + x['spread'] / 2))
        best = scored[:3]
        colo = {}
        if best:
            m.select('TEST', f"W-{best[0]['ip']}")
            colo = m.trace_via_mixed()
        print('warp best', [(b['ip'], b['delays'], b['median']) for b in best], 'colo', colo)
        return best, colo, scored
    finally:
        m.stop()

def assemble(free, warp, best):
    proxies, free_names, jp_names = [], [], []
    counters = collections.Counter()
    for x in free:
        counters[x['region']] += 1
        name = f"{FLAGS[x['region']]}{x['region']}-{counters[x['region']]:02d}"
        p = copy.deepcopy(x['proxy']); p['name'] = name; p.pop('dialer-proxy', None)
        if p.get('type') in ('ss', 'vmess', 'vless', 'trojan'): p['udp'] = True
        proxies.append(p); free_names.append(name)
        if x['region'] == 'JP': jp_names.append(name)
    warp_names = []
    if best and jp_names:
        proxies.append(warp_proxy(warp, 'WARP-JP', best[0]['ip'], dialer='日本借道')); warp_names.append('WARP-JP')
    for i, b in enumerate(best, 1):
        proxies.append(warp_proxy(warp, f'WARP-{i}', b['ip'])); warp_names.append(f'WARP-{i}')
    cfg = {
        'mixed-port': 7890, 'allow-lan': False, 'mode': 'rule', 'log-level': 'info', 'ipv6': True,
        'external-controller': '127.0.0.1:9090',
        'geodata-mode': True, 'geo-auto-update': True, 'geo-update-interval': 24,
        'geox-url': {'geoip': 'https://testingcf.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/geoip.metadb',
                     'geosite': 'https://testingcf.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/geosite.dat'},
        'dns': {'enable': True, 'ipv6': True, 'enhanced-mode': 'fake-ip', 'fake-ip-range': '198.18.0.1/16',
                'nameserver': ['223.5.5.5', '119.29.29.29'], 'fallback': ['1.1.1.1', '8.8.8.8']},
        'proxies': proxies,
        'proxy-groups': [
            {'name': '节点选择', 'type': 'select', 'proxies': ['自动优选', 'WARP优选', 'DIRECT']},
            {'name': '自动优选', 'type': 'url-test', 'proxies': free_names, 'url': TEST_URL, 'interval': 300, 'tolerance': 50, 'lazy': True},
            {'name': 'WARP优选', 'type': 'fallback', 'proxies': warp_names, 'url': TEST_URL, 'interval': 300, 'lazy': True},
            {'name': '日本借道', 'type': 'url-test', 'proxies': jp_names, 'url': TEST_URL, 'interval': 300, 'tolerance': 50, 'lazy': True, 'hidden': True},
        ],
        'rules': ['GEOIP,CN,DIRECT', 'MATCH,节点选择'],
    }
    return cfg, free_names, jp_names, warp_names

STAGE = {'stage': 'init'}
def main():
    try:
        return run()
    except Exception as e:
        # Self-diagnose: commit a sanitized failure report so the cause is
        # visible without Actions log access. Never includes secrets.
        msg = re.sub(r'[A-Za-z0-9+/=_-]{32,}', '***', str(e))[:500]
        report = {'status': 'failed', 'stage': STAGE['stage'], 'error': msg,
                  'built_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat()}
        json.dump(report, open(os.path.join(ROOT, 'report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        print('FAILED', report, flush=True)
        sh(f'cd {ROOT} && git config user.name "github-actions[bot]" && git config user.email "41898282+github-actions[bot]@users.noreply.github.com" && git add report.json && git commit -m "build failed at {STAGE["stage"]} [skip ci]" && git push')
        raise

def run():
    STAGE['stage'] = 'tools'; mihomo, wgcf = ensure_tools()
    STAGE['stage'] = 'fetch_candidates'; cand = fetch_candidates()
    STAGE['stage'] = 'test_free'; free, free_ok = test_free(mihomo, cand)
    if len(free) < 15: raise RuntimeError(f'too few working free nodes: {len(free)} (working total {free_ok})')
    STAGE['stage'] = 'register_warp'; warp = register_warp(wgcf)
    STAGE['stage'] = 'scan_warp'; alive = scan_warp_ips()
    STAGE['stage'] = 'test_warp'; best, colo, scored = test_warp(mihomo, warp, alive)
    if not best: raise RuntimeError('no working WARP endpoint')
    STAGE['stage'] = 'assemble'; cfg, free_names, jp_names, warp_names = assemble(free, warp, best)
    out = os.path.join(ROOT, 'sub.yaml')
    yaml.safe_dump(cfg, open(out, 'w', encoding='utf-8'), allow_unicode=True, sort_keys=False)
    r = sh(f'{mihomo} -t -d {WORK} -f {out}')
    print('final config test rc=', r.returncode)
    if r.returncode != 0: print(r.stdout[-1500:], r.stderr[-1500:]); raise RuntimeError('final yaml invalid')
    report = {
        'built_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'measurement_point': 'GitHub Actions runner (not user home network); delays are runner-relative',
        'free_candidates': len(cand), 'free_working': free_ok, 'free_selected': len(free),
        'free_regions': dict(collections.Counter(x['region'] for x in free)),
        'free_delays_ms': [x['delay'] for x in free],
        'jp_borrow_nodes': len(jp_names),
        'warp_ping_alive': len(alive), 'warp_tested': len(scored),
        'warp_best': best, 'warp_colo': colo, 'warp_group_order': warp_names,
        'test_url': TEST_URL,
    }
    json.dump(report, open(os.path.join(ROOT, 'report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
