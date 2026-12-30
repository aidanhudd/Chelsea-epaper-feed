"""Build independent static 800x480 pages for reTerminal E1001."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import escape, unescape
import argparse
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "dashboard-pages"
CACHE = ROOT / "dashboard-cache.json"
TZ = ZoneInfo("America/Indiana/Indianapolis")
NOW = datetime.now(timezone.utc)
LOCAL = NOW.astimezone(TZ)
SEASON = LOCAL.year if LOCAL.month >= 7 else LOCAL.year - 1
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/"
TEAM = "363"
SOURCES = {
    "standings": "https://site.api.espn.com/apis/v2/sports/soccer/eng.1/standings",
    "results": ESPN + f"all/teams/{TEAM}/schedule?season={SEASON}",
    "fixtures": ESPN + f"all/teams/{TEAM}/schedule?fixture=true&season={SEASON}",
    "leaders": CORE + f"leagues/eng.1/seasons/{SEASON}/types/1/teams/{TEAM}/leaders",
    "roster": ESPN + f"eng.1/teams/{TEAM}/roster?season={SEASON}",
    "chelsea": ESPN + f"eng.1/news?team={TEAM}&limit=8",
    "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "us": "https://feeds.bbci.co.uk/news/world/us_and_canada/rss.xml",
    "technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "football": "https://www.espn.com/espn/rss/soccer/news",
}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--news-only", action="store_true", help="Refresh headlines without rebuilding match statistics")
NEWS_ONLY = parser.parse_args().news_only
NEWS_SOURCES = ("chelsea", "world", "us", "technology", "business", "football")

def clean(v):
    return re.sub(r"\s+", " ", unescape(str(v or ""))).strip()
def h(v):
    return escape(str(v if v is not None else "—"), quote=True)
def trunc(v, n):
    v = clean(v)
    return v if len(v) <= n else v[:n-1].rsplit(" ", 1)[0] + "…"
def date(v):
    try: return datetime.fromisoformat(str(v).replace("Z","+00:00")).astimezone(timezone.utc)
    except (ValueError, TypeError): return None
def fmt_day(v):
    d=date(v); return d.astimezone(TZ).strftime("%b %-d") if d else "TBD"
def fmt_time(v):
    d=date(v); return d.astimezone(TZ).strftime("%-I:%M %p %Z") if d else "TBD"
def club(name):
    return {"Manchester United":"Man United","Manchester City":"Man City",
            "Brighton & Hove Albion":"Brighton","Brighton and Hove Albion":"Brighton",
            "Nottingham Forest":"Nott’m Forest","Wolverhampton Wanderers":"Wolves",
            "Tottenham Hotspur":"Tottenham","Newcastle United":"Newcastle",
            "AFC Bournemouth":"Bournemouth","West Ham United":"West Ham",
            "Leicester City":"Leicester","Sunderland":"Sunderland",
            "Coventry City":"Coventry","Ipswich Town":"Ipswich","Crystal Palace":"Crystal Palace"}.get(name,name)
def comp(name):
    return {"English Premier League":"Premier League","English FA Cup":"FA Cup",
            "English Carabao Cup":"Carabao Cup","English League Cup":"League Cup",
            "UEFA Champions League":"Champions League","UEFA Europa League":"Europa League",
            "UEFA Conference League":"Conference League"}.get(name,name or "Competition TBD")
def request(url):
    with urlopen(Request(url,headers={"User-Agent":"ChelseaEpaper/1.0 (personal display)", "Accept":"application/json, application/rss+xml, application/xml, */*"}),timeout=12) as r:
        return r.read(5_000_000)
def safe_url(url):
    x=urlparse(url or "")
    return url if x.scheme=="https" and x.netloc else ""
def parse_rss(raw, source):
    tree=ET.fromstring(raw)
    result=[]
    for item in tree.findall(".//item"):
        title=clean(item.findtext("title"))
        if not title: continue
        try: dt=parsedate_to_datetime(item.findtext("pubDate") or "").isoformat()
        except (TypeError,ValueError): dt=None
        result.append({"title":title,"url":safe_url(item.findtext("link")),"published":dt,"source":source})
        if len(result)>=6: break
    if not result: raise ValueError("No RSS items")
    return result
def parse_event(e):
    c=(e.get("competitions") or [{}])[0]
    teams=c.get("competitors") or []
    me=next((t for t in teams if str(t.get("team",{}).get("id",t.get("id")))==TEAM),None)
    if not me or len(teams)!=2: return None
    opp=next(t for t in teams if t is not me)
    status=c.get("status",{}).get("type",{})
    def score(t):
        v=t.get("score")
        if isinstance(v,dict): v=v.get("value")
        try: return int(v) if v is not None else None
        except (ValueError,TypeError): return None
    a,b=score(me),score(opp)
    return {"date":e.get("date"),"timeValid":e.get("timeValid",c.get("timeValid",True)),
            "opponent":opp.get("team",{}).get("displayName","Opponent TBD"),"home":me.get("homeAway")=="home",
            "score":a,"oppScore":b,"completed":bool(status.get("completed")),"status":status.get("name",""),
            "winner":me.get("winner"),"oppWinner":opp.get("winner"),"league":e.get("league",{}).get("name",""),
            "venue":c.get("venue",{}).get("fullName","")}
def parse_json(key,raw):
    d=json.loads(raw)
    if key=="standings":
        rows=[]
        for group in d.get("children",[]):
            for entry in group.get("standings",{}).get("entries",[]):
                s={x["name"]:x.get("value") for x in entry.get("stats",[]) if "name" in x}
                if any(s.get(k) is None for k in ("rank","points","gamesPlayed","pointDifferential")): continue
                rows.append({"id":str(entry["team"]["id"]),"team":entry["team"]["displayName"],
                             **{k:int(s[k]) for k in ("rank","points","gamesPlayed","pointDifferential")},
                             **{k:int(s[k]) if s.get(k) is not None else None for k in ("wins","ties","losses")}})
        if not rows or not any(x["id"]==TEAM for x in rows): raise ValueError("Chelsea absent from standings")
        return sorted(rows,key=lambda x:x["rank"])
    if key in ("results","fixtures"):
        matches=[x for e in d.get("events",[]) if (x:=parse_event(e)) and date(x["date"])]
        # An empty list is legitimate in the close season.
        return matches
    if key=="roster":
        players={str(a["id"]):a.get("displayName") or a.get("fullName") for a in d.get("athletes",[]) if a.get("id")}
        if not players: raise ValueError("Empty roster")
        return players
    if key=="leaders":
        leaders={}
        for cat in d.get("categories",[]):
            if cat.get("name") not in ("goals","assists"): continue
            values=cat.get("leaders") or []
            if values:
                item=values[0]
                m=re.search(r"/athletes/(\d+)",item.get("athlete",{}).get("$ref",""))
                if m: leaders[cat["name"]]={"id":m.group(1),"value":item.get("value")}
        if not leaders: raise ValueError("No goal or assist leaders")
        return leaders
    if key=="chelsea":
        articles=[]
        for a in d.get("articles",[]):
            if a.get("type")=="Media": continue
            title=clean(a.get("headline"))
            if not title: continue
            articles.append({"title":title,"url":safe_url(a.get("links",{}).get("web",{}).get("href")),
                             "published":a.get("published"),"source":"ESPN"})
        if not articles: raise ValueError("No club headlines")
        return articles
    raise ValueError(key)
def load(key):
    raw=request(SOURCES[key])
    return parse_rss(raw,"ESPN" if key=="football" else "BBC News") if key in ("world","us","technology","business","football") else parse_json(key,raw)
try:
    cache=json.loads(CACHE.read_text())
    if not isinstance(cache,dict): cache={}
except (OSError,ValueError): cache={}
# On migration, treat the formerly pinned headlines as the previous edition.
if "_news_rotation" not in cache:
    cache["_news_rotation"]={
        key:[clean(item.get("title")).casefold() for item in cache.get(key,{}).get("data",[])[:(2 if key in ("technology","business") else 1)] if item.get("title")]
        for key in NEWS_SOURCES
    }
failed_sources = set()
with ThreadPoolExecutor(max_workers=8) as pool:
    jobs={k:pool.submit(load,k) for k in (NEWS_SOURCES if NEWS_ONLY else SOURCES)}
    for k,job in jobs.items():
        try:
            cache[k]={"data":job.result(),"fetched":NOW.isoformat()}
            print(f"{k}: updated",flush=True)
        except Exception as exc:
            failed_sources.add(k)
            print(f"{k}: unavailable; retaining prior data ({exc})",flush=True)
CACHE.write_text(json.dumps(cache,ensure_ascii=False,indent=2)+"\n")
def data(key,default):
    return cache.get(key,{}).get("data",default)
def source_state(keys):
    entries=[date(cache.get(k,{}).get("fetched")) for k in keys]
    if any(not d for d in entries): return "Some sources unavailable"
    if any(k in failed_sources for k in keys) or any(NOW-d>timedelta(hours=5) for d in entries): return "Some sources cached"
    return "Updated " + LOCAL.strftime("%-I:%M %p %Z")
def save(section,html):
    folder=OUT/section;folder.mkdir(parents=True,exist_ok=True)
    tmp=folder/"index.html.tmp";tmp.write_text(html,encoding="utf-8");tmp.replace(folder/"index.html")
def page(title,css,body):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{h(title)}</title><style>
*{{box-sizing:border-box}}html,body{{margin:0;background:white;color:#000}}body{{font-family:Arial,Helvetica,sans-serif}}main{{width:800px;height:480px;padding:13px 16px;overflow:hidden}}a{{color:inherit;text-decoration:none}}.small{{font-size:13px}}.muted{{font-weight:400}}.ellipsis{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}{css}
</style></head><body><main>{body}</main></body></html>"""
# Match-centre headlines rotate independently of the Daily Brief.
MATCH_NEWS_PATTERN=re.compile(r'<div class="newsbar"><b>[^<]*</b><span>[^<]*</span></div>')
def match_news():
    items={}
    for item in data("chelsea",[])[:6]:
        ident=clean(item.get("title")).casefold()
        if ident and ident not in items: items[ident]=item
    history=cache.get("_match_news_rotation")
    if not isinstance(history,list):
        # Seed the rotation from the previously published headline, when possible.
        history=[]
        try:
            old=(OUT/"match-centre"/"index.html").read_text(encoding="utf-8")
            bar=MATCH_NEWS_PATTERN.search(old)
            if bar:
                old_title=re.search(r"<span>(.*?)</span>",bar.group(0)).group(1)
                history=[ident for ident,item in items.items() if h(trunc(item["title"],110))==old_title]
        except OSError: pass
    history=[ident for ident in history if ident in items]
    rank={ident:i for i,ident in enumerate(history)}
    transfer=lambda item: bool(re.search(r"transfer|signing|loan|deal|bid|linked",item["title"],re.I))
    # Prefer new or least recently displayed articles; prioritize transfers on ties.
    selected=min(items,key=lambda ident:(rank.get(ident,-1),not transfer(items[ident]))) if items else None
    headline=items.get(selected)
    if selected:
        if selected in history: history.remove(selected)
        history.append(selected)
    label="TRANSFER WATCH" if headline and transfer(headline) else "CLUB NEWS"
    title=h(trunc(headline["title"],110) if headline else "No club headline available")
    return f'<div class="newsbar"><b>{label}</b><span>{title}</span></div>',history
def save_match_rotation(history):
    cache["_match_news_rotation"]=history
    CACHE.write_text(json.dumps(cache,ensure_ascii=False,indent=2)+"\n")
def render_match_news():
    # Replace only the existing news strip. Keep all sports data, countdown,
    # styles and the last statistics-update timestamp exactly as published.
    path=OUT/"match-centre"/"index.html"
    old=path.read_text(encoding="utf-8")
    bar,history=match_news()
    updated,count=MATCH_NEWS_PATTERN.subn(lambda _:bar,old)
    if count!=1: raise ValueError("Expected exactly one match centre news strip")
    save("match-centre",updated)
    save_match_rotation(history)
def render_match():
    rows=data("standings",[]); che=next((x for x in rows if x.get("id")==TEAM),None)
    pos=che.get("rank") if che else None
    ranks=set(range(1,5)) | (set(range(max(1,pos-2),min(len(rows),pos+2)+1)) if pos else set())
    selected=[r for r in rows if r["rank"] in ranks][:9]
    lines=[]
    for i,r in enumerate(selected):
        if i and r["rank"]>selected[i-1]["rank"]+1:
            lines.append('<tr class="gaps"><td colspan="5">···</td></tr>')
        lines.append(f'<tr class="{"current" if r["id"]==TEAM else ""}"><td>{r["rank"]}</td><td>{h(club(r["team"]))}</td><td>{r["gamesPlayed"]}</td><td>{r["pointDifferential"]:+d}</td><td><b>{r["points"]}</b></td></tr>')
    if not lines: lines=['<tr><td colspan="5">Standings unavailable</td></tr>']
    # Use all competitions, including cup ties; skip club friendlies.
    results=sorted((e for e in data("results",[]) if e["completed"] and e["score"] is not None and e["oppScore"] is not None and date(e["date"])<=NOW and "Friendly" not in e["league"]),key=lambda e:e["date"],reverse=True)
    def verdict(e):
        if e["winner"]: return "W"
        if e["oppWinner"]: return "L"
        return "W" if e["score"]>e["oppScore"] else "L" if e["score"]<e["oppScore"] else "D"
    form="".join(f'<div class="formtile {verdict(e)}"><b>{verdict(e)}</b><span>{h(trunc(club(e["opponent"]),10))}</span></div>' for e in reversed(results[:5])) or '<span>Results unavailable</span>'
    fixtures=sorted((e for e in data("fixtures",[]) if date(e["date"])>NOW and not e["completed"] and e["status"] not in ("STATUS_CANCELED","STATUS_POSTPONED")),key=lambda e:e["date"])[:3]
    feed=json.loads((ROOT/"chelsea.json").read_text())
    current=feed.get("last") or {}
    if results:
        r=results[0]
        home,away=("Chelsea",club(r["opponent"])) if r["home"] else (club(r["opponent"]),"Chelsea")
        a,b=(r["score"],r["oppScore"]) if r["home"] else (r["oppScore"],r["score"])
        score=f"{a} – {b}"
        match_meta=f'{fmt_day(r["date"])} · {comp(r["league"])}'
    elif current:
        home,away=club(current.get("home","—")),club(current.get("away","—"))
        score=f'{current.get("homeScore","—")} – {current.get("awayScore","—")}'
        match_meta=f'{current.get("date","")} · {comp(current.get("league"))}'
    else: home=away=score="—";match_meta="Awaiting result"
    fixtures_html=""
    for e in fixtures:
        tm=fmt_time(e["date"]) if e["timeValid"] else "Time TBD"
        fixtures_html+=f'<div class="fixture"><b>{h(fmt_day(e["date"]))}</b><div><strong>{h(club(e["opponent"]))}</strong><span>{h(comp(e["league"]))} · {"HOME" if e["home"] else "AWAY"}</span></div><b>{h(tm)}</b></div>'
    if not fixtures_html:
        f=feed.get("next") or {}
        if f: fixtures_html=f'<div class="fixture"><b>{h(f.get("date",""))}</b><div><strong>{h(f.get("event",""))}</strong><span>{h(comp(f.get("league")))}</span></div><b>{h(f.get("time",""))}</b></div>'
        else: fixtures_html='<div class="fixture">No upcoming fixtures available</div>'
    leaders=data("leaders",{}); roster=data("roster",{})
    def player(k):
        p=leaders.get(k,{})
        value=p.get("value")
        name=roster.get(p.get("id"))
        return (h(trunc(name,22)),h(int(value)) if isinstance(value,(int,float)) else "—") if name else ("Unavailable","—")
    g,gv=player("goals");a,av=player("assists")
    newsbar,match_history=match_news()
    delta=(date(fixtures[0]["date"])-NOW) if fixtures and fixtures[0]["timeValid"] else None
    countdown=(f"{delta.days}d {delta.seconds//3600}h TO KICKOFF" if delta and delta.days>=1 else f"{int(delta.total_seconds()//3600)}h {(delta.seconds%3600)//60}m TO KICKOFF" if delta and delta.total_seconds()>=0 else "KICKOFF TBD")
    css="""
header{height:55px;display:flex;align-items:center;justify-content:space-between;border-bottom:3px solid #000;padding-bottom:8px}header h1{font-size:31px;margin:0;letter-spacing:-1px}header .sub{font-size:13px;font-weight:700;letter-spacing:2px}.headright{text-align:right}.headright b{font-size:20px;display:block}.grid{display:grid;grid-template-columns:309px 1fr;gap:13px;height:337px;padding:10px 0}.tablebox{border-right:2px solid #000;padding-right:12px;overflow:hidden}h2{margin:0 0 5px;font-size:15px;letter-spacing:1px}table{width:100%;border-collapse:collapse;font-size:16px;table-layout:fixed}th{text-align:left;font-size:12px;border-bottom:1px solid #000;height:19px}td{border-bottom:1px solid #d0d0d0;height:24px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}td:first-child,th:first-child{width:25px}td:nth-child(3),th:nth-child(3){width:30px;text-align:right}td:nth-child(4),th:nth-child(4){width:37px;text-align:right}td:nth-child(5),th:nth-child(5){width:37px;text-align:right;padding-right:4px}tr.current td{background:#000;color:white;font-weight:bold}tr.gaps td{height:12px;line-height:9px;text-align:center;border:0;font-size:12px}.record{border-top:2px solid #000;margin-top:7px;padding-top:5px;display:flex;justify-content:space-between;font-size:14px;font-weight:bold}.matches{display:flex;flex-direction:column;gap:6px;min-height:0}.scoreline{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;text-align:center;gap:8px}.club{font-size:19px;font-weight:800;line-height:1.03}.score{font-size:39px;font-weight:900;letter-spacing:-1.7px}.matchmeta{text-align:center;font-size:14px;font-weight:500;margin-top:-3px}.form{display:flex;justify-content:space-between;align-items:center;gap:6px;border-top:1px solid #000;padding-top:5px}.formlabel{font-size:12px;font-weight:800;letter-spacing:.5px;white-space:nowrap}.formtile{display:flex;align-items:center;gap:3px;font-size:10px;flex-direction:column;width:49px}.formtile b{display:block;width:25px;text-align:center;border:1.5px solid #000;font-size:18px;line-height:22px}.formtile.W b{background:#000;color:white}.formtile.L b{background:#ddd}.formtile span{width:48px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:center}.fixtures{border-top:2px solid #000;padding-top:5px}.fixture{display:grid;grid-template-columns:51px 1fr 100px;gap:5px;align-items:center;min-height:35px;border-bottom:1px solid #ccc;font-size:14px}.fixture strong{font-size:16px;display:block;line-height:1.1}.fixture span{display:block;font-size:10px;line-height:1.2}.fixture>b:last-child{text-align:right;font-size:13px}.leaders{display:grid;grid-template-columns:1fr 1fr;gap:7px;margin-top:auto}.leader{border:1px solid #000;padding:5px 7px;display:flex;justify-content:space-between;align-items:center}.leader small{font-size:10px;display:block;font-weight:bold}.leader strong{font-size:17px;line-height:1.1;display:block}.leader em{font-size:24px;font-weight:800;font-style:normal}.newsbar{height:43px;border-top:2px solid #000;border-bottom:1px solid #000;display:flex;align-items:center;gap:9px}.newsbar b{font-size:12px;white-space:nowrap;background:#000;color:white;padding:6px}.newsbar span{font-size:16px;line-height:1.15;font-weight:bold;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.footer{display:flex;justify-content:space-between;font-size:11px;margin-top:4px}
"""
    record=f'<div class="record"><span>W {che["wins"]}</span><span>D {che["ties"]}</span><span>L {che["losses"]}</span><span>GD {che["pointDifferential"]:+d}</span></div>' if che else ""
    body=f"""<header><div><div class="sub">CHELSEA FOOTBALL CLUB</div><h1>Match Centre</h1></div><div class="headright"><b>{h(countdown)}</b><span class="small">{h(LOCAL.strftime("%A, %b %-d · %Y"))}</span></div></header>
<div class="grid"><section class="tablebox"><h2>PREMIER LEAGUE {f"· {pos}" if pos else ""}</h2><table aria-label="League table excerpt"><thead><tr><th>#</th><th>CLUB</th><th>PL</th><th>GD</th><th>PTS</th></tr></thead><tbody>{''.join(lines)}</tbody></table>{record}<div class="small" style="margin-top:5px">Top four + clubs around Chelsea</div></section>
<section class="matches"><div><h2>LAST MATCH · FT</h2><div class="scoreline"><div class="club">{h(home)}</div><div class="score">{h(score)}</div><div class="club">{h(away)}</div></div><div class="matchmeta">{h(match_meta)}</div></div>
<div class="form"><span class="formlabel">LAST 5</span>{form}</div><div class="fixtures"><h2>UPCOMING FIXTURES</h2>{fixtures_html}</div>
<div class="leaders"><div class="leader"><div><small>PL TOP SCORER</small><strong>{g}</strong></div><em>{gv}</em></div><div class="leader"><div><small>PL TOP ASSISTS</small><strong>{a}</strong></div><em>{av}</em></div></div></section></div>
{newsbar}<div class="footer"><span>ESPN · TheSportsDB fallback · Indiana time</span><span>{h(source_state(["standings","results","fixtures","roster","leaders","chelsea"]))}</span></div>"""
    save("match-centre",page("Chelsea Match Centre",css,body))
    cache["_match_stats_rendered_at"]=NOW.isoformat()
    save_match_rotation(match_history)
def render_news():
    def article(item,tag):
        if not item: return '<div class="article"><div class="byline">SOURCE UNAVAILABLE</div><div class="headline">Check back after the next refresh.</div></div>'
        d=date(item.get("published"))
        tim=d.astimezone(TZ).strftime("%b %-d · %-I:%M %p") if d else ""
        title=h(trunc(item["title"],95))
        link=safe_url(item.get("url"))
        headline=f'<a href="{h(link)}">{title}</a>' if link else title
        return f'<div class="article"><div class="byline">{h(tag)} · {h(item["source"])}{(" · "+h(tim)) if tim else ""}</div><div class="headline">{headline}</div></div>'
    # Each successful edition advances the rotation, even if a feed is unchanged.
    # Prefer unseen items, then the least recently displayed items. Feed order
    # breaks ties so newly published stories get priority.
    previous=cache.get("_news_rotation",{})
    if not isinstance(previous,dict): previous={}
    rotation={}
    used=set()
    def identity(item):
        return clean(item.get("title")).casefold()
    def pick(key,count=1):
        items=[]
        keys=set()
        for item in data(key,[])[:6]:
            ident=identity(item)
            if ident and ident not in keys:
                items.append(item)
                keys.add(ident)
        history=previous.get(key,[])
        if not isinstance(history,list): history=[]
        history=[ident for ident in history if ident in keys]
        rank={ident:i for i,ident in enumerate(history)}
        ordered=sorted(items,key=lambda item:rank.get(identity(item),-1))
        # Avoid repeated stories across categories when alternatives exist.
        chosen=[]
        for item in sorted(ordered,key=lambda item:identity(item) in used):
            ident=identity(item)
            chosen.append(item)
            used.add(ident)
            if ident in history: history.remove(ident)
            history.append(ident)
            if len(chosen)==count: break
        rotation[key]=history
        return chosen+[None]*(count-len(chosen))
    def block(title,articles):
        return f'<section><h2>{h(title)}</h2>{"".join(article(i,t) for i,t in articles)}</section>'
    sections=[
        block("WORLD & U.S.",[(pick("world")[0],"WORLD"),(pick("us")[0],"U.S. & CANADA")]),
        block("FOOTBALL",[(pick("chelsea")[0],"CHELSEA"),(pick("football")[0],"FOOTBALL")]),
        block("TECHNOLOGY",[(item,"TECH") for item in pick("technology",2)]),
        block("BUSINESS & ECONOMY",[(item,"BUSINESS") for item in pick("business",2)])]
    status=source_state(NEWS_SOURCES)
    refreshed="Refreshed " + LOCAL.strftime("%-I:%M %p %Z")
    if not status.startswith("Updated "): refreshed+=" · "+status
    css="""
main{padding:11px 16px}header{height:76px;border-top:3px solid black;border-bottom:3px double black;text-align:center;position:relative}h1{font-family:Georgia,'Times New Roman',serif;font-size:43px;letter-spacing:-1.8px;margin:0;line-height:1.13}header .date{font-size:13px;letter-spacing:1.5px;font-weight:bold;text-transform:uppercase;margin-top:3px}.grid{height:356px;display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;gap:9px 13px;padding:9px 0}.grid section{min-width:0;overflow:hidden}.grid section:nth-child(odd){padding-right:11px;border-right:1px solid #000}h2{font-size:15px;letter-spacing:1.15px;background:black;color:white;padding:5px 7px;margin:0 0 5px}.article{padding:4px 0 5px;min-height:65px;border-bottom:1px solid #888}.article:last-child{border-bottom:0}.byline{font-size:10.5px;font-weight:700;letter-spacing:.25px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;line-height:1.15}.headline{font-family:Georgia,'Times New Roman',serif;font-size:20px;line-height:1.08;font-weight:bold;margin-top:3px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}footer{border-top:2px solid #000;padding-top:5px;font-size:11px;display:flex;justify-content:space-between;font-weight:600}
"""
    body=f'<header><h1>The Daily Brief</h1><div class="date">{h(LOCAL.strftime("%A, %B %-d, %Y"))} · INDIANA EDITION</div></header><div class="grid">{"".join(sections)}</div><footer><span>BBC NEWS · ESPN · Public headlines only</span><span>{h(refreshed)}</span></footer>'
    save("news",page("The Daily Brief",css,body))
    cache["_news_rotation"]=rotation
    CACHE.write_text(json.dumps(cache,ensure_ascii=False,indent=2)+"\n")
renderers = (("match-centre news",render_match_news),("news",render_news)) if NEWS_ONLY else (("match-centre",render_match),("news",render_news))
for name,renderer in renderers:
    try: renderer();print(f"{name}: generated",flush=True)
    except Exception as exc: print(f"{name}: rendering failed; retaining previous page ({exc})",flush=True)
