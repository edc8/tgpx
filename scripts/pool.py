#!/usr/bin/env python3
"""Public SOCKS5 list collector and Telegram reachability tester.

No subnet scanning, credential guessing, or auth bypass. Only tests explicitly
published IP:port entries from configured public text lists.
"""
from __future__ import annotations
import argparse, concurrent.futures, html, json, os, re, socket, ssl, statistics, time
from urllib.parse import quote
import requests

# Source order is intentional: independently verified / recently checked lists first.
# API-first sources supplied for this pool. Legacy GitHub text lists are removed.
SOURCES = [
    ("proxynest-api", "https://proxynest.live/api/proxies?protocol=socks5&sort=latency&limit=50"),
    ("proxmint-api", "https://proxmint.com/api/free-proxies?protocol=socks5&sort=latency&pageSize=100"),
    ("hproxy-api", "https://hproxy.com/api/proxy-list?protocol=socks5&format=json"),
    ("proxyscrape-api", "https://api.proxyscrape.com/v4/free-proxy-list/get?request=displayproxies&protocol=socks5&timeout=3000&country=all"),
    ("proxyspace-list", "https://proxyspace.pro/socks5.txt"),
]
TARGET_HOST = "api.telegram.org"
TARGET_PORT = 443
SPEED_URL_HOST = "speed.cloudflare.com"
SPEED_PATH = "/__down?bytes=524288"
TIMEOUT = 5
MAX_CANDIDATES = 1500

def extract_entries(payload):
    """Extract IPv4:port pairs from plain text or common nested JSON API shapes."""
    found=[]
    seen=set()
    def add(value):
        if not isinstance(value,str): return
        for m in re.finditer(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3}):(\d{1,5})(?!\d)",value):
            host,port=m.group(1),int(m.group(2))
            try:
                if any(int(part)>255 for part in host.split(".")): continue
            except ValueError:
                continue
            if 1<=port<=65535:
                item=f"{host}:{port}"
                if item not in seen:
                    seen.add(item); found.append(item)
    def walk(obj):
        if isinstance(obj,str):
            add(obj)
        elif isinstance(obj,dict):
            # Common API representations: proxy="ip:port", or ip/host + port.
            for key in ("proxy","proxy_address","proxyAddress","endpoint","ip_port","ipPort","address","server"):
                add(obj.get(key))
            host=None
            for key in ("ip","host","hostname"):
                value=obj.get(key)
                if isinstance(value,str) and re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}",value):
                    host=value; break
            port=obj.get("port")
            if host is not None and port is not None:
                add(f"{host}:{port}")
            for value in obj.values():
                if isinstance(value,(dict,list)): walk(value)
                elif isinstance(value,str): add(value)
        elif isinstance(obj,list):
            for value in obj: walk(value)
    walk(payload)
    return found

def collect():
    # Preserve API ranking/source order; deduplicate across providers.
    found={}
    source_stats={}
    for source_name,url in SOURCES:
        count=0
        try:
            r=requests.get(url, timeout=20, headers={"User-Agent":"tgpx-socks5-monitor/2.0","Accept":"application/json,text/plain,*/*"})
            r.raise_for_status()
            body=r.text
            try:
                payload=r.json() if ("json" in r.headers.get("content-type","").lower() or body.lstrip().startswith(("{","["))) else body
            except ValueError:
                payload=body
            entries=extract_entries(payload)
            for proxy in entries:
                found.setdefault(proxy,[])
                if source_name not in found[proxy]: found[proxy].append(source_name)
                count+=1
        except Exception as e:
            print(f"[source error] {source_name} {url}: {e}")
        source_stats[source_name]=count
        print(f"[source] {source_name}: {count} entries")
    candidates=list(found.items())[:MAX_CANDIDATES]
    return candidates,source_stats

def recv_exact(sock,n):
    out=b""
    while len(out)<n:
        b=sock.recv(n-len(out))
        if not b: raise OSError("proxy closed connection")
        out+=b
    return out

def socks_connect(proxy, host, port, timeout=TIMEOUT):
    ip,p=proxy.rsplit(":",1)
    s=socket.create_connection((ip,int(p)),timeout=timeout)
    s.settimeout(timeout)
    s.sendall(b"\x05\x01\x00")
    if recv_exact(s,2)!=b"\x05\x00": raise OSError("SOCKS5 no-auth unavailable")
    h=host.encode("idna")
    s.sendall(b"\x05\x01\x00\x03"+bytes([len(h)])+h+int(port).to_bytes(2,"big"))
    head=recv_exact(s,4)
    if head[0]!=5 or head[1]!=0: raise OSError(f"CONNECT rejected: {head[1]}")
    atyp=head[3]
    if atyp==1: recv_exact(s,4)
    elif atyp==3: recv_exact(s,recv_exact(s,1)[0])
    elif atyp==4: recv_exact(s,16)
    recv_exact(s,2)
    return s

def test_one(proxy, probe_label="github-runner"):
    start = time.perf_counter()
    try:
        # Basic SOCKS5 tunnel + HTTPS download test. No Telegram-specific gate.
        raw = socks_connect(proxy, SPEED_URL_HOST, 443, timeout=4)
        tls = ssl.create_default_context().wrap_socket(raw, server_hostname=SPEED_URL_HOST)
        latency = (time.perf_counter() - start) * 1000
        tls.settimeout(7)
        request = (f"GET {SPEED_PATH} HTTP/1.1\r\nHost: {SPEED_URL_HOST}\r\n"
                   "User-Agent: tgpx-speed-test/3.0\r\nConnection: close\r\n\r\n").encode()
        t0 = time.perf_counter()
        tls.sendall(request)
        chunks, total = [], 0
        while total < 600000:
            block = tls.recv(min(65536, 600000-total))
            if not block:
                break
            chunks.append(block)
            total += len(block)
        tls.close()
        elapsed = max(time.perf_counter()-t0, 0.001)
        response = b"".join(chunks)
        headers, sep, body = response.partition(b"\r\n\r\n")
        if not sep or not headers.startswith(b"HTTP/"):
            raise OSError("invalid HTTPS speed-test response")
        if b"transfer-encoding: chunked" in headers.lower():
            decoded = bytearray()
            while body:
                line, marker, rest = body.partition(b"\r\n")
                if not marker:
                    break
                try:
                    size = int(line.split(b";",1)[0],16)
                except ValueError:
                    break
                if size == 0 or len(rest) < size+2:
                    break
                decoded.extend(rest[:size])
                body = rest[size+2:]
            body = bytes(decoded)
        if not body:
            raise OSError("empty speed-test response")
        speed = round(len(body)*8/elapsed/1000000, 2)
        return {"proxy":proxy,"ok":True,"latency_ms":round(latency,1),
                "speed_mbps":speed,"bytes":len(body),"probes":[probe_label],
                "tests":1,"telegram_reachable":False}
    except Exception as e:
        return {"proxy":proxy,"ok":False,"error":str(e)[:140],"probes":[probe_label]}

def make_html(rows, configured):
    items=[]
    for row in rows[:200]:
        host,port=row["proxy"].rsplit(":",1)
        params=f"server={quote(host,safe='')}&port={quote(port,safe='')}"
        tg_link=f"tg://socks?{params}"
        web_link=f"https://t.me/socks?{params}"
        lat=row.get("latency_ms")
        speed=row.get("speed_mbps")
        sources=", ".join(row.get("sources",[])) or "public list"
        items.append(f"""<tr><td class="ip">{html.escape(row['proxy'])}</td><td>{lat if lat is not None else '—'} ms</td><td>{speed if speed is not None else '—'} Mbps</td><td>{html.escape(sources)}</td><td class="actions"><a class="open" href="{html.escape(tg_link,quote=True)}">唤起 Telegram 配置</a> <a class="web" href="{html.escape(web_link,quote=True)}" target="_blank" rel="noopener">网页备用</a> <button type="button" data-link="{html.escape(tg_link,quote=True)}">复制配置链接</button></td></tr>""")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Telegram SOCKS5 自动测速池</title><style>body{{font:16px system-ui;max-width:1100px;margin:28px auto;padding:0 14px;background:#f5f7fb;color:#172033}}.note{{padding:12px;background:#fff3cd;border-radius:8px}}table{{width:100%;border-collapse:collapse;background:white;margin-top:18px}}td,th{{padding:11px;border-bottom:1px solid #e5e7eb;text-align:left}}a,button{{display:inline-block;margin:2px;padding:8px 10px;border-radius:7px;text-decoration:none;border:0;font:inherit;font-size:13px;cursor:pointer}}.open{{background:#168acd;color:white}}.web{{background:#e9eef5;color:#172033}}button{{background:#e9eef5;color:#172033}}.ip{{font-weight:700;white-space:nowrap}}small{{color:#667085}}@media(max-width:720px){{table,tbody,tr,td{{display:block}}thead{{display:none}}tr{{background:white;margin:12px 0;padding:8px;border-radius:10px}}td{{border:0;padding:5px}}.actions{{display:flex;flex-wrap:wrap}}}}</style></head><body><h1>Telegram SOCKS5 自动测速池</h1><p class="note">点击“唤起 Telegram 配置”使用 tg://socks 深层链接直接打开 Telegram；如果浏览器未唤起客户端，请使用“网页备用”或复制配置链接。不同浏览器可能会显示外部应用确认提示。</p><p><small>只做 SOCKS5 握手和 HTTPS 下载测速；公共代理不保证长期可用，请勿用于敏感账号。</small></p><p>本轮测通：{len(rows)} 个；按速度从高到低排列。</p><table><thead><tr><th>代理</th><th>延迟</th><th>下载速度</th><th>来源</th><th>操作</th></tr></thead><tbody>{''.join(items) or '<tr><td colspan="5">本轮没有测通的节点</td></tr>'}</tbody></table><p><small>更新时间：{time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime())}</small></p><script>document.querySelectorAll('[data-link]').forEach(b=>b.addEventListener('click',async()=>{{try{{await navigator.clipboard.writeText(b.dataset.link);b.textContent='已复制配置链接'}}catch(e){{b.textContent='请手动复制：'+b.dataset.link}}}}));</script></body></html>"""

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--output",default="docs")
    ap.add_argument("--probe-label",default="github-runner")
    args=ap.parse_args()
    candidates,source_stats=collect()
    print(f"Collected {len(candidates)} unique SOCKS5 candidates from {len(SOURCES)} sources")
    passed=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=100) as pool:
        for result in pool.map(lambda item: test_one(item[0],args.probe_label) | {"sources":item[1]},candidates):
            if result.get("ok"):
                passed.append(result)
    passed.sort(key=lambda x: (-(x.get("speed_mbps") or 0), x.get("latency_ms") or 999999))
    os.makedirs(args.output,exist_ok=True)
    data={"updated_at":int(time.time()),"candidate_count":len(candidates),
          "source_count":len(SOURCES),"source_stats":source_stats,
          "sources":[name for name,_ in SOURCES],
          "passed_count":len(passed),"probe_label":args.probe_label,
          "test_method":"SOCKS5 handshake + Cloudflare HTTPS download speed test; no multi-runner or fixed speed threshold",
          "results":passed[:200]}
    with open(os.path.join(args.output,"data.json"),"w",encoding="utf-8") as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
    with open(os.path.join(args.output,"index.html"),"w",encoding="utf-8") as f:
        f.write(make_html(passed,False))
    print(f"Speed test passed: {len(passed)}/{len(candidates)}; published all passing nodes")

if __name__=="__main__": main()
