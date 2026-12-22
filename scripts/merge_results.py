#!/usr/bin/env python3
"""Merge independent GitHub-hosted runner samples; never labels them as ISPs."""
import glob, json, os, statistics, time, html
from urllib.parse import quote

def main():
    files=glob.glob("probe-results/**/data.json",recursive=True)
    by_proxy={}
    labels=[]
    candidate_count=0
    for path in files:
        with open(path,encoding="utf-8") as f: data=json.load(f)
        labels.append(os.path.basename(os.path.dirname(path)).replace("socks5-probe-","") or data.get("probe_label","github-runner"))
        candidate_count=max(candidate_count,int(data.get("candidate_count",0)))
        label=os.path.basename(os.path.dirname(path)).replace("socks5-probe-","") or data.get("probe_label","github-runner")
        for row in data.get("results",[]):
            if row.get("ok") is True:
                by_proxy.setdefault(row["proxy"],[]).append((row,label))
    results=[]
    for proxy,tests in by_proxy.items():
        samples=[x[0] for x in tests]
        lat=[float(x["latency_ms"]) for x in samples if x.get("latency_ms") is not None]
        spd=[float(x["speed_mbps"]) for x in samples if x.get("speed_mbps") is not None]
        results.append({
            "proxy":proxy,"ok":True,
            "latency_ms":round(statistics.median(lat),1) if lat else None,
            "speed_mbps":round(statistics.median(spd),2) if spd else None,
            "probes":sorted(set(x[1] for x in tests)),
            "tests":len(samples),"telegram_reachable":True
        })
    results.sort(key=lambda x:((x["latency_ms"] if x["latency_ms"] is not None else 999999),-(x["speed_mbps"] or 0)))
    os.makedirs("docs",exist_ok=True)
    payload={"updated_at":int(time.time()),"candidate_count":candidate_count,
             "passed_count":len(results),"probe_count":len(set(labels)),
             "probe_labels":sorted(set(labels)),
             "network_scope":"GitHub-hosted runners only; not China Telecom/Unicom/Mobile access networks",
             "results":results[:100]}
    with open("docs/data.json","w",encoding="utf-8") as f: json.dump(payload,f,ensure_ascii=False,indent=2)
    rows=[]
    for row in results[:50]:
        host,port=row["proxy"].rsplit(":",1)
        link=f"https://t.me/socks?server={quote(host)}&port={quote(port)}"
        rows.append(f"<tr><td>{html.escape(row['proxy'])}</td><td>{row['latency_ms'] if row['latency_ms'] is not None else '—'} ms</td><td>{row['speed_mbps'] if row['speed_mbps'] is not None else '—'} Mbps</td><td>{html.escape(', '.join(row['probes']))}</td><td><a href='{html.escape(link,quote=True)}'>添加到 Telegram</a></td></tr>")
    page=f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TG SOCKS5 优选池</title><style>body{{font:16px system-ui;max-width:980px;margin:32px auto;padding:0 16px;background:#f5f7fb;color:#172033}}.tag{{padding:10px;background:#fff3cd;border-radius:8px}}table{{width:100%;border-collapse:collapse;background:white;margin-top:18px}}td,th{{padding:12px;border-bottom:1px solid #e5e7eb;text-align:left}}a{{color:#0879cf}}small{{color:#667085}}</style><h1>Telegram SOCKS5 优选池</h1><p class="tag">GitHub Actions 多 Runner 并行抽样，不代表中国电信/联通/移动真实网络出口。</p><p><small>仅列出通过 SOCKS5 握手并能连接 Telegram API 的节点。公共代理可能记录流量，勿用于敏感账号。</small></p><table><thead><tr><th>节点</th><th>延迟</th><th>速度</th><th>测试 Runner</th><th>配置</th></tr></thead><tbody>{''.join(rows) or '<tr><td colspan="5">当前没有通过检测的节点</td></tr>'}</tbody></table><p><small>更新时间：{time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime())}</small></p></html>"""
    with open("docs/index.html","w",encoding="utf-8") as f:f.write(page)
    print(f"Merged {len(files)} runner samples; {len(results)} unique passing proxies")

if __name__=="__main__": main()
