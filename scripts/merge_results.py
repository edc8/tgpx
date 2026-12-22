#!/usr/bin/env python3
"""Merge independent GitHub-hosted runner samples and publish a mobile-first page."""
import glob, json, os, statistics, time, html
from urllib.parse import quote

def main():
    files=glob.glob("probe-results/**/data.json",recursive=True)
    by_proxy={}
    labels=[]
    candidate_count=0
    source_names=set()
    for path in files:
        with open(path,encoding="utf-8") as f: data=json.load(f)
        label=os.path.basename(os.path.dirname(path)).replace("socks5-probe-","") or data.get("probe_label","github-runner")
        labels.append(label)
        candidate_count=max(candidate_count,int(data.get("candidate_count",0)))
        source_names.update(data.get("sources",[]))
        for row in data.get("results",[]):
            if row.get("ok") is True and row.get("telegram_reachable") is True:
                by_proxy.setdefault(row["proxy"],[]).append((row,label))
    results=[]
    rejected={"need_two_runners":0,"latency_over_500ms":0,"speed_under_2mbps_or_missing":0}
    for proxy,tests in by_proxy.items():
        samples=[x[0] for x in tests]
        independent=sorted(set(x[1] for x in tests))
        lat=[float(x["latency_ms"]) for x in samples if x.get("latency_ms") is not None]
        spd=[float(x["speed_mbps"]) for x in samples if x.get("speed_mbps") is not None]
        median_lat=round(statistics.median(lat),1) if lat else None
        median_spd=round(statistics.median(spd),2) if spd else None
        if len(independent)<2:
            rejected["need_two_runners"]+=1
            continue
        if median_lat is None or median_lat>500:
            rejected["latency_over_500ms"]+=1
            continue
        if median_spd is None or median_spd<2:
            rejected["speed_under_2mbps_or_missing"]+=1
            continue
        source_names=sorted(set(s for sample in samples for s in sample.get("sources",[])))
        # Transparent quality score: lower latency and higher measured speed rank first.
        score=round(max(0,100-median_lat/10)+min(median_spd,50),2)
        results.append({"proxy":proxy,"ok":True,"latency_ms":median_lat,
            "speed_mbps":median_spd,"probes":independent,"tests":len(samples),
            "source_names":source_names,"quality_score":score,
            "telegram_reachable":True,"quality":"strict"})
    results.sort(key=lambda x:(-x["quality_score"],x["latency_ms"],-x["speed_mbps"]))
    payload={"updated_at":int(time.time()),"candidate_count":candidate_count,
        "passed_count":len(results),"probe_count":len(set(labels)),
        "probe_labels":sorted(set(labels)),
        "source_names":sorted(source_names),
        "quality_policy":{"min_independent_runners":2,"max_latency_ms":500,"min_speed_mbps":2},
        "rejected":rejected,
        "network_scope":"GitHub-hosted runners only; not China Telecom/Unicom/Mobile access networks",
        "test_note":"Strict list: Telegram TLS/HTTP success, >=2 independent GitHub runners, median latency <=500ms and measured speed >=2Mbps. Not a mainland carrier test.",
        "results":results[:100]}
    with open("data.json","w",encoding="utf-8") as f: json.dump(payload,f,ensure_ascii=False,indent=2)

    cards=[]
    for row in results[:100]:
        host,port=row["proxy"].rsplit(":",1)
        query=f"server={quote(host)}&port={quote(port)}"
        https_link=f"https://t.me/socks?{query}"
        tg_link=f"tg://socks?{query}"
        latency=f'{row["latency_ms"]} ms' if row.get("latency_ms") is not None else "—"
        speed=f'{row["speed_mbps"]} Mbps' if row.get("speed_mbps") is not None else "未测出"
        address=html.escape(row["proxy"])
        cards.append(f"""
        <article class="card">
          <div class="top"><div class="ip">{address}</div><span class="rank">严格优选</span></div>
          <div class="stats"><div><small>延迟</small><strong>{latency}</strong></div><div><small>下载速度</small><strong>{speed}</strong></div><div><small>独立样本</small><strong>{row["tests"]} 次</strong></div></div>
          <div class="actions"><a class="primary" href="{html.escape(https_link,quote=True)}">添加到 Telegram</a><a class="secondary" href="{html.escape(tg_link,quote=True)}">直接唤起</a><button type="button" class="copy" data-copy="{address}">复制地址</button></div>
          <small class="muted">检测节点：{html.escape(", ".join(row["probes"]))}</small>
        </article>""")
    stamp=time.strftime("%Y-%m-%d %H:%M:%S UTC",time.gmtime())
    page=f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#168acd"><title>TG SOCKS5 手机优选池</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f6fa;color:#172033;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
header{{background:#168acd;color:white;padding:22px 16px 20px}}header h1{{font-size:23px;margin:0 0 5px}}header p{{margin:0;opacity:.92;font-size:13px}}
main{{max-width:760px;margin:auto;padding:14px 12px 36px}}.notice{{background:#fff7df;border:1px solid #f2dfa5;border-radius:12px;padding:12px;margin-bottom:12px;font-size:13px}}
.toolbar{{display:flex;gap:8px;margin:12px 0}}input{{min-width:0;flex:1;padding:12px;border:1px solid #d5dce6;border-radius:10px;font-size:15px;background:white}}
.count{{color:#64748b;font-size:13px;margin:10px 2px}}.card{{background:white;border:1px solid #e4e9f0;border-radius:14px;padding:14px;margin:10px 0;box-shadow:0 2px 8px #17203308}}
.top{{display:flex;justify-content:space-between;align-items:center;gap:8px}}.ip{{font-size:18px;font-weight:750;overflow-wrap:anywhere}}.rank{{font-size:11px;color:#087a52;background:#e7f7ef;padding:4px 7px;border-radius:20px;white-space:nowrap}}
.stats{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0}}.stats div{{background:#f6f8fb;padding:8px;border-radius:9px}}.stats small,.muted{{display:block;color:#718096;font-size:11px}}.stats strong{{font-size:14px;display:block;margin-top:3px}}
.actions{{display:grid;grid-template-columns:1.2fr 1fr .8fr;gap:7px;margin-bottom:9px}}.actions a,.actions button{{display:flex;align-items:center;justify-content:center;text-align:center;min-height:42px;border:0;border-radius:9px;padding:8px 5px;text-decoration:none;font-size:13px;font-weight:650}}
.primary{{background:#168acd;color:white}}.secondary{{background:#e8f4fc;color:#0876b5}}.copy{{background:#edf0f4;color:#344054}}
details{{background:white;border-radius:12px;padding:13px;margin-top:14px}}summary{{font-weight:700;cursor:pointer}}details p,details li{{font-size:13px;color:#475569}}footer{{text-align:center;color:#718096;font-size:12px;padding:18px 0}}
@media(min-width:650px){{.card{{padding:17px}}.actions{{max-width:460px}}}}
</style></head><body>
<header><h1>Telegram SOCKS5 优选池</h1><p>自动检测 · 手机一键添加 · 定时更新</p></header>
<main>
<div class="notice"><b>使用说明：</b>点击“添加到 Telegram”后，在 Telegram 确认添加并启用代理。若没有跳转，请使用“直接唤起”或复制地址后手动配置。公共代理不可信，请勿用于敏感账号。</div>
<div class="notice">严格优选标准：至少 2 个独立 Runner 复测成功、Telegram TLS/HTTP 验证通过、延迟不高于 500ms、实测速率不低于 2Mbps。检测来自 GitHub 云端，不是中国大陆三网实测；不达标节点不会进入优选榜。</div>
<div class="toolbar"><input id="filter" type="search" placeholder="搜索 IP 或端口" aria-label="搜索 IP 或端口"></div>
<div class="count">当前 {len(results)} 个严格优选节点（2 个以上 Runner、≤500ms、≥2Mbps） · 更新时间：{stamp}</div>
<section id="list">{''.join(cards) or '<article class="card">当前没有通过 Telegram 检测的节点，请稍后刷新。</article>'}</section>
<details><summary>安卓手动添加方法</summary><ol><li>打开 Telegram，进入“设置”→“数据和存储”→“代理设置”。</li><li>选择“添加代理”→“SOCKS5”。</li><li>填写上方卡片中的服务器 IP 和端口。</li><li>用户名和密码留空，保存后启用代理。</li></ol><p>若 Telegram 没有出现在链接打开选项中，请先安装/更新官方 Telegram，并检查安卓“默认打开链接”设置。</p></details>
<footer>更新时间：{stamp}<br>仅供连通性参考；节点可能随时失效。</footer>
</main>
<script>
document.getElementById('filter').addEventListener('input',function(){{const q=this.value.trim().toLowerCase();document.querySelectorAll('.card').forEach(c=>c.hidden=!c.textContent.toLowerCase().includes(q));}});
document.querySelectorAll('[data-copy]').forEach(b=>b.addEventListener('click',async()=>{{const value=b.dataset.copy;try{{await navigator.clipboard.writeText(value);b.textContent='已复制';}}catch(e){{const t=document.createElement('textarea');t.value=value;document.body.appendChild(t);t.select();document.execCommand('copy');t.remove();b.textContent='已复制';}}setTimeout(()=>b.textContent='复制地址',1600);}}));
</script></body></html>"""
    with open("index.html","w",encoding="utf-8") as f: f.write(page)
    print(f"Merged {len(files)} runner samples; {len(results)} strict-quality Telegram SOCKS5 nodes")

if __name__=="__main__": main()
