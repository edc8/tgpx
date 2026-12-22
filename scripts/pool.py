#!/usr/bin/env python3
"""Public SOCKS5 list collector and Telegram reachability tester.

No subnet scanning, credential guessing, or auth bypass. Only tests explicitly
published IP:port entries from configured public text lists.
"""
from __future__ import annotations
import argparse, concurrent.futures, html, json, os, re, socket, ssl, statistics, time
from urllib.parse import quote
import requests

SOURCES = [
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/socks5.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/socks5.txt",
]
TARGET_HOST = "api.telegram.org"
TARGET_PORT = 443
SPEED_URL_HOST = "speed.cloudflare.com"
SPEED_PATH = "/__down?bytes=524288"
TIMEOUT = 5
MAX_CANDIDATES = 500

def collect():
    found=set()
    for url in SOURCES:
        try:
            r=requests.get(url, timeout=12, headers={"User-Agent":"tgpx-socks5-monitor/1.0"})
            r.raise_for_status()
            for line in r.text.splitlines():
                line=line.strip()
                m=re.search(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3}):(\d{1,5})(?!\d)", line)
                if not m: continue
                host,port=m.group(1),int(m.group(2))
                if port < 1 or port > 65535: continue
                try:
                    if any(int(x)>255 for x in host.split(".")): continue
                except ValueError: continue
                found.add(f"{host}:{port}")
        except Exception as e:
            print(f"[source error] {url}: {e}")
    return sorted(found)[:MAX_CANDIDATES]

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

def test_one(proxy):
    start=time.perf_counter()
    try:
        s=socks_connect(proxy,TARGET_HOST,TARGET_PORT)
        latency=(time.perf_counter()-start)*1000
        s.close()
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
        return {"proxy":proxy,"ok":True,"latency_ms":round(latency,1),"speed_mbps":mbps,"tested_at":int(time.time()),"source":"runner"}
    except Exception as e:
        return {"proxy":proxy,"ok":False,"error":str(e)[:140],"source":"runner"}

def remote_probe(url, token, proxies, carrier):
    if not url or not token: return []
    clean=[]
    for offset in range(0,len(proxies),200):
        batch=proxies[offset:offset+200]
        try:
            r=requests.post(url, json={"proxies":batch}, timeout=150,
                           headers={"User-Agent":"tgpx-socks5-monitor/1.0","Authorization":"Bearer "+token})
            r.raise_for_status()
            payload=r.json()
            if payload.get("carrier") != carrier: raise ValueError("probe carrier label mismatch")
            rows=payload.get("results",[])
            if not isinstance(rows,list): raise ValueError("results must be a list")
            allowed=set(batch)
            for row in rows:
                if not isinstance(row,dict) or row.get("proxy") not in allowed or row.get("ok") is not True:
                    continue
                try:
                    latency=float(row["latency_ms"])
                    speed=float(row["speed_mbps"]) if row.get("speed_mbps") is not None else None
                    if latency < 0 or (speed is not None and speed < 0): continue
                except (KeyError,TypeError,ValueError):
                    continue
                clean.append({"proxy":row["proxy"],"ok":True,"latency_ms":latency,
                              "speed_mbps":speed,"tested_at":int(time.time()),"source":carrier})
        except Exception as e:
            print(f"[{carrier} probe error] batch {offset//200+1}: {e}")
    return clean

def make_html(rows, configured):
    items=[]
    for row in rows[:50]:
        host,port=row["proxy"].rsplit(":",1)
        link=f"https://t.me/socks?server={quote(host)}&port={quote(port)}"
        lat=row.get("latency_ms")
        speed=row.get("speed_mbps")
        carrier=", ".join(row.get("carriers",[])) or "runner"
        items.append(f"""<tr><td>{html.escape(row['proxy'])}</td><td>{lat if lat is not None else '—'} ms</td><td>{speed if speed is not None else '—'} Mbps</td><td>{html.escape(carrier)}</td><td><a href="{html.escape(link,quote=True)}">添加到 Telegram</a></td></tr>""")
    status=("三网探针已配置；每个节点按实际成功回传的运营商标记" if configured else "仅 GitHub runner 单出口测试；非三网实测")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TG SOCKS5 优选池</title><style>body{{font:16px system-ui;max-width:980px;margin:32px auto;padding:0 16px;background:#f5f7fb;color:#172033}}.tag{{padding:10px;background:#fff3cd;border-radius:8px}}table{{width:100%;border-collapse:collapse;background:white;margin-top:18px}}td,th{{padding:12px;border-bottom:1px solid #e5e7eb;text-align:left}}a{{color:#0879cf}}small{{color:#667085}}</style><h1>Telegram SOCKS5 优选池</h1><p class="tag">{status}</p><p><small>仅列出通过 SOCKS5 握手并能连接 Telegram API 的节点。公共代理可能记录流量，勿用于敏感账号。</small></p><table><thead><tr><th>节点</th><th>延迟</th><th>速度</th><th>测试出口</th><th>配置</th></tr></thead><tbody>{''.join(items) or '<tr><td colspan="5">当前没有通过检测的节点</td></tr>'}</tbody></table><p><small>更新时间：{time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime())}</small></p></html>"""

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--output",default="docs")
    args=ap.parse_args()
    candidates=collect()
    print(f"Collected {len(candidates)} unique SOCKS5 candidates")
    runner=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=40) as pool:
        for result in pool.map(test_one,candidates):
            if result.get("ok"): runner.append(result)
    envs={
        "telecom":(os.getenv("TELECOM_PROBE_URL"),os.getenv("TELECOM_PROBE_TOKEN")),
        "unicom":(os.getenv("UNICOM_PROBE_URL"),os.getenv("UNICOM_PROBE_TOKEN")),
        "mobile":(os.getenv("MOBILE_PROBE_URL"),os.getenv("MOBILE_PROBE_TOKEN")),
    }
    remote=[]
    for carrier,(url,token) in envs.items():
        remote.extend(remote_probe(url,token,candidates,carrier))
    rows={}
    for r in runner+remote:
        p=r.get("proxy")
        if not r.get("ok") or not p: continue
        rows.setdefault(p,[]).append(r)
    final=[]
    for proxy,tests in rows.items():
        lat=[float(x["latency_ms"]) for x in tests if x.get("latency_ms") is not None]
        spd=[float(x["speed_mbps"]) for x in tests if x.get("speed_mbps") is not None]
        carriers=sorted(set(x["source"] for x in tests))
        final.append({"proxy":proxy,"ok":True,"latency_ms":round(statistics.median(lat),1) if lat else None,
          "speed_mbps":round(statistics.median(spd),2) if spd else None,"carriers":carriers,
          "tests":len(tests),"telegram_reachable":True})
    final.sort(key=lambda x: ((x["latency_ms"] if x["latency_ms"] is not None else 999999),
                              -(x["speed_mbps"] or 0)))
    os.makedirs(args.output,exist_ok=True)
    configured=all(url and token for url,token in envs.values())
    data={"updated_at":int(time.time()),"candidate_count":len(candidates),
          "passed_count":len(final),"carrier_probes_configured":configured,
          "carrier_probe_configured":[k for k,(url,token) in envs.items() if url and token],
          "results":final[:100]}
    with open(os.path.join(args.output,"data.json"),"w",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,indent=2)
    with open(os.path.join(args.output,"index.html"),"w",encoding="utf-8") as f: f.write(make_html(final,configured))
    print(f"Passed {len(final)}; wrote {args.output}/data.json and index.html")

if __name__=="__main__": main()
