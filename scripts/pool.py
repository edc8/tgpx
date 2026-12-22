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
        for m in re.finditer(r"(?<![\\w.])((?:\\d{1,3}\\.){3}\\d{1,3}):(\\d{1,5})(?!\\d)",value):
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
                if isinstance(value,str) and re.fullmatch(r"(?:\\d{1,3}\\.){3}\\d{1,3}",value):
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
    start=time.perf_counter()
    try:
        # A successful SOCKS CONNECT alone is insufficient: complete a verified
        # TLS handshake with Telegram and require an HTTP response from its API host.
        s=socks_connect(proxy,TARGET_HOST,TARGET_PORT)
        ctx=ssl.create_default_context()
        tls=ctx.wrap_socket(s,server_hostname=TARGET_HOST)
        tls.settimeout(TIMEOUT)
        latency=(time.perf_counter()-start)*1000
        tls.sendall(b"HEAD / HTTP/1.1\r\nHost: api.telegram.org\r\nUser-Agent: tgpx-monitor/1.0\r\nConnection: close\r\n\r\n")
        response=tls.recv(4096)
        if not response.startswith(b"HTTP/"):
            raise OSError("Telegram TLS connected but no valid HTTP response")
        tls.close()
        mbps=None
        try:
            speed_sock=socks_connect(proxy,SPEED_URL_HOST,443)
            t0=time.perf_counter()
            ctx=ssl.create_default_context()
            tls=ctx.wrap_socket(speed_sock,server_hostname=SPEED_URL_HOST)
            req=(f"GET {SPEED_PATH} HTTP/1.1\r\nHost: {SPEED_URL_HOST}\r\n"
                 "User-Agent: tgpx-monitor/1.0\r\nConnection: close\r\n\r\n").encode()
            tls.sendall(req)
            data=b""
            while len(data)<600000:
                chunk=tls.recv(min(65536,600000-len(data)))
                if not chunk: break
                data+=chunk
            elapsed=max(time.perf_counter()-t0,0.001)
            body=data.split(b"\r\n\r\n",1)[-1] if b"\r\n\r\n" in data else b""
            mbps=round((len(body)*8/1_000_000)/elapsed,2) if body else None
            tls.close()
        except Exception as speed_error:
            print(f"[speed test] {proxy}: {speed_error}")
        return {"proxy":proxy,"ok":True,"latency_ms":round(latency,1),"speed_mbps":mbps,
                "tested_at":int(time.time()),"source":probe_label,"telegram_tls_ok":True}
    except Exception as e:
        return {"proxy":proxy,"ok":False,"error":str(e)[:140],"source":probe_label}

def make_html(rows, configured):
    items=[]
    for row in rows[:50]:
        host,port=row["proxy"].rsplit(":",1)
        link=f"https://t.me/socks?server={quote(host)}&port={quote(port)}"
        lat=row.get("latency_ms")
        speed=row.get("speed_mbps")
        carrier=", ".join(row.get("probes",[])) or "github-runner"
        items.append(f"""<tr><td>{html.escape(row['proxy'])}</td><td>{lat if lat is not None else '—'} ms</td><td>{speed if speed is not None else '—'} Mbps</td><td>{html.escape(carrier)}</td><td><a href="{html.escape(link,quote=True)}">添加到 Telegram</a></td></tr>""")
    status="GitHub 托管 Runner 多路独立抽样；不是中国电信/联通/移动真实网络出口测试"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TG SOCKS5 优选池</title><style>body{{font:16px system-ui;max-width:980px;margin:32px auto;padding:0 16px;background:#f5f7fb;color:#172033}}.tag{{padding:10px;background:#fff3cd;border-radius:8px}}table{{width:100%;border-collapse:collapse;background:white;margin-top:18px}}td,th{{padding:12px;border-bottom:1px solid #e5e7eb;text-align:left}}a{{color:#0879cf}}small{{color:#667085}}</style><h1>Telegram SOCKS5 优选池</h1><p class="tag">{status}</p><p><small>仅列出通过 SOCKS5 握手并能连接 Telegram API 的节点。公共代理可能记录流量，勿用于敏感账号。</small></p><table><thead><tr><th>节点</th><th>延迟</th><th>速度</th><th>测试出口</th><th>配置</th></tr></thead><tbody>{''.join(items) or '<tr><td colspan="5">当前没有通过检测的节点</td></tr>'}</tbody></table><p><small>更新时间：{time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime())}</small></p></html>"""

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--output",default="docs")
    ap.add_argument("--probe-label",default="github-runner")
    args=ap.parse_args()
    candidates,source_stats=collect()
    print(f"Collected {len(candidates)} unique SOCKS5 candidates from {len(SOURCES)} sources")
    runner=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=40) as pool:
        for result in pool.map(lambda item: test_one(item[0],args.probe_label) | {"sources":item[1]},candidates):
            if result.get("ok"): runner.append(result)
    rows={}
    for r in runner:
        p=r.get("proxy")
        if not r.get("ok") or not p: continue
        rows.setdefault(p,[]).append(r)
    final=[]
    for proxy,tests in rows.items():
        lat=[float(x["latency_ms"]) for x in tests if x.get("latency_ms") is not None]
        spd=[float(x["speed_mbps"]) for x in tests if x.get("speed_mbps") is not None]
        probes=sorted(set(x["source"] for x in tests))
        final.append({"proxy":proxy,"ok":True,"latency_ms":round(statistics.median(lat),1) if lat else None,
          "speed_mbps":round(statistics.median(spd),2) if spd else None,"probes":probes,
          "tests":len(tests),"telegram_reachable":True,"sources":sorted(set(s for x in tests for s in x.get("sources",[])))})
    final.sort(key=lambda x: ((x["latency_ms"] if x["latency_ms"] is not None else 999999),
                              -(x["speed_mbps"] or 0)))
    os.makedirs(args.output,exist_ok=True)
    data={"updated_at":int(time.time()),"candidate_count":len(candidates),
          "source_count":len(SOURCES),"source_stats":source_stats,
          "sources":[name for name,_ in SOURCES],
          "passed_count":len(final),"probe_label":args.probe_label,
          "network_scope":"github-hosted-runner; not carrier-specific",
          "results":final[:100]}
    with open(os.path.join(args.output,"data.json"),"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=2)
    with open(os.path.join(args.output,"index.html"),"w",encoding="utf-8") as f: f.write(make_html(final,False))
    print(f"Passed {len(final)}; wrote {args.output}/data.json and index.html")

if __name__=="__main__": main()
