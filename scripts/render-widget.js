const fs = require("node:fs");
const path = require("node:path");
const root = path.join(__dirname, "..");
const data = JSON.parse(fs.readFileSync(path.join(root, "chelsea.json"), "utf8"));
const last = data.last || {};
const next = data.next || {};
const escape = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const label = (value, fallback) => escape(value || fallback);
const niceDate = str => {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(str || "");
  if (!m) return str || "";
  const date = new Date(Date.UTC(Number(m[3]), Number(m[1])-1, Number(m[2])));
  return new Intl.DateTimeFormat("en-US", {timeZone:"UTC", month:"short", day:"numeric"}).format(date);
};
const short = team => ({"Ipswich Town":"Ipswich","Coventry City":"Coventry City","Manchester United":"Man United","Manchester City":"Man City","Wolverhampton Wanderers":"Wolves","Nottingham Forest":"Nott'm Forest","Brighton and Hove Albion":"Brighton","Newcastle United":"Newcastle","Tottenham Hotspur":"Tottenham","Queens Park Rangers":"QPR"}[team] || team || "");
const score = last.homeScore != null && last.homeScore !== "" && last.awayScore != null && last.awayScore !== "" ? escape(last.homeScore) + " – " + escape(last.awayScore) : "—";
const fixture = next.home && next.away ? short(next.home) + " vs " + short(next.away) : next.event || "Awaiting fixture";
const kickoff = [niceDate(next.date), next.time].filter(Boolean).join(" · ");
const html = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Chelsea FC match card</title>
<style>
*{box-sizing:border-box}html,body{margin:0;width:100%;height:100%;background:white;color:black;font-family:Arial,Helvetica,sans-serif}body{display:flex;align-items:stretch;justify-content:center}main{width:100%;height:100%;min-height:0;border:2px solid #000;display:flex;flex-direction:column;padding:9px 12px;overflow:hidden}header{background:#000;color:white;text-align:center;font-weight:800;font-size:23px;letter-spacing:1.6px;line-height:1.2;padding:9px 5px;flex-shrink:0}section{flex:1;display:flex;flex-direction:column;justify-content:center;min-height:0;text-align:center;gap:6px}.label{font-weight:700;font-size:15px;letter-spacing:1.15px}.scoreline{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:7px}.team{font-weight:700;font-size:19px;line-height:1.1;overflow-wrap:break-word}.score{font-size:43px;font-weight:800;line-height:1.1;white-space:nowrap;letter-spacing:-2px;font-variant-numeric:tabular-nums}.fixture{font-size:23px;font-weight:800;line-height:1.12;overflow-wrap:break-word}.meta{font-size:17px;line-height:1.15;font-weight:600}hr{border:0;border-top:2px solid black;width:100%;margin:0} @media(max-width:330px){header{font-size:19px}.score{font-size:35px}.team{font-size:16px}.fixture{font-size:19px}.meta{font-size:15px}.label{font-size:13px}} @media(max-height:240px){main{padding:6px 8px}header{font-size:19px;padding:5px}section{gap:3px}.score{font-size:35px}.fixture{font-size:19px}.meta{font-size:15px}}
</style></head><body><main><header>CHELSEA FC</header><section aria-label="Last result"><div class="label">LAST RESULT${last.status ? " · " + escape(last.status) : ""}</div><div class="scoreline"><div class="team">${label(short(last.home),"—")}</div><div class="score">${score}</div><div class="team">${label(short(last.away),"—")}</div></div><div class="meta">${label(niceDate(last.date),"Awaiting result")}</div></section><hr><section aria-label="Next match"><div class="label">NEXT MATCH</div><div class="fixture">${escape(fixture)}</div><div class="meta">${label(kickoff,"Kickoff TBD")}</div></section></main></body></html>\n`;
const dest = path.join(root,"widget-site");
fs.mkdirSync(dest,{recursive:true});
fs.writeFileSync(path.join(dest,"index.html"),html);
console.log("Generated Chelsea match card");
