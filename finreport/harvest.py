"""Resumable point-in-time CNINFO annual-report collection."""
import argparse
import calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import unescape
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock
from time import monotonic, sleep
from zoneinfo import ZoneInfo

from .evidence import CODE, source_date, to_report
from .model import YEARS, write_json

QUERY = "https://www.cninfo.com.cn/new/hisAnnouncement/query"
HOST = "https://static.cninfo.com.cn/"
TITLE = re.compile(r"((?:19|20)\d{2})(?:年年度|年度|年)报告")
OTHER = re.compile(r"摘要|英文|外文|取消公告|更正公告|关于|说明|提示性|差错|鉴证|监事会|董事会|独立董事|H股|境外|审计报告")

def candidate(row, exchange):
    title = re.sub(r"\s+|<[^>]+>", "", unescape(row.get("announcementTitle") or ""))
    match = TITLE.search(title)
    code = f"{row.get('secCode')}.{exchange}"
    if not match or OTHER.search(title) or not CODE.fullmatch(code):
        return None
    path = row.get("adjunctUrl") or ""
    try:
        disclosed = source_date(HOST + path)
        stamped = datetime.fromtimestamp(row["announcementTime"] / 1000,
                                         ZoneInfo("Asia/Shanghai")).date().isoformat()
    except (ValueError, KeyError, TypeError, OverflowError):
        return None
    if disclosed != stamped:
        return None
    return {"code":code, "base_year":int(match[1]), "disclosed":disclosed, "title":title,
            "url":HOST + path, "id":str(row.get("announcementId") or ""),
            "cancelled": bool(re.search(r"已取消|已撤销|已作废",title)),
            "size_kb":int(row.get("adjunctSize") or 0), "company":row.get("secName") or None}

def select_version(options, year, income_date):
    eligible = [a for a in options if a["base_year"] == year - 1 and
                f"{year}-01-01" <= a["disclosed"] <= f"{year}-04-30" and not a["cancelled"]]
    if not eligible:
        return None, "no_eligible"
    latest = max(x["disclosed"] for x in eligible)
    finalists = {x["url"]:x for x in eligible if x["disclosed"] == latest}
    if len(finalists) != 1:
        return None, "ambiguous_version"
    choice = next(iter(finalists.values()))
    return choice, "matched" if latest == income_date else "different_disclosure_date"

class CNInfo:
    def __init__(self, rate):
        self.interval = 1 / rate
        self.lock = Lock()
        self.next = 0.0

    def get(self, url, data=None):
        import requests
        for attempt in range(3):
            with self.lock:
                sleep(max(0, self.next - monotonic()))
                self.next = monotonic() + self.interval
            try:
                response = requests.request("POST" if data else "GET", url, data=data,
                    headers={"User-Agent":"Mozilla/5.0", "Referer":"https://www.cninfo.com.cn/",
                             "Accept":"application/json" if data else "application/pdf"},
                    timeout=(10, 70), stream=not data, allow_redirects=False)
            except requests.RequestException as error:
                if attempt == 2:
                    raise OSError("network_error") from error
                sleep(2 ** attempt)
                continue
            if response.status_code in {403,429}:
                response.close()
                raise PermissionError(f"巨潮返回 HTTP {response.status_code}，暂停采集。")
            if response.status_code == 200:
                return response
            status = response.status_code
            response.close()
            if status < 500 or attempt == 2:
                raise OSError(f"http_{status}")
            sleep(2 ** attempt)

    def pages(self, exchange, first, last):
        args = {"pageSize":30, "column":"sse" if exchange == "SH" else "szse",
                "tabName":"fulltext", "plate":exchange.lower(), "stock":"",
                "category":"category_ndbg_szsh;", "searchkey":"", "secid":"",
                "trade":"", "seDate":f"{first}~{last}", "sortName":"", "sortType":""}
        with self.get(QUERY, {**args,"pageNum":1}) as r:
            first_page = r.json()
        total = int(first_page["totalAnnouncement"])
        if total > 600 and first < last:
            middle = first + (last-first)//2
            return self.pages(exchange,first,middle) + self.pages(exchange,middle+timedelta(days=1),last)
        items=list(first_page["announcements"] or [])
        for page in range(2, (total+29)//30+1):
            with self.get(QUERY,{**args,"pageNum":page}) as r:
                payload=r.json()
            pack = payload["announcements"] or []
            if not pack:
                raise ValueError(f"未完成公告分页 {exchange} {first} {last}")
            items.extend(pack)
        if len({str(x.get("announcementId")) for x in items}) < total:
            raise ValueError(f"公告分页含重复记录 {exchange} {first} {last}")
        return [out for x in items if (out:=candidate(x,exchange))]

def download(client, key, record, version):
    import pymupdf
    from tempfile import TemporaryFile
    import hashlib
    code, raw_year = key.split("/")
    year=int(raw_year)
    pdf_url=version["url"]
    source_date(pdf_url)
    with client.get(pdf_url) as response, TemporaryFile() as file:
        size=0
        digest=hashlib.sha256()
        for chunk in response.iter_content(256*1024):
            size+=len(chunk)
            if size > 80*1024*1024:
                raise ValueError("pdf_size_limit")
            digest.update(chunk)
            file.write(chunk)
        file.seek(0)
        content=file.read()
    if not content.startswith(b"%PDF-"):
        raise ValueError("not_pdf")
    with pymupdf.open(stream=content,filetype="pdf") as pdf:
        if pdf.needs_pass or not 1 <= len(pdf) <= 900:
            raise ValueError("pdf_shape")
        # Use sort=False to preserve extraction order and match PDF's physical page index.
        pages=[{"pdf_page":p.number+1,"text":p.get_text()} for p in pdf]
    covers=re.sub(r"\s+","", " ".join(p["text"] for p in pages[:8]))
    if not covers or sum(len(p["text"].strip()) for p in pages) < 2000:
        raise ValueError("ocr_required")
    if not re.search(rf"(?<!\d){code[:6]}(?!\d)", covers) or not re.search(
                rf"{year - 1}(?:年|年度)",covers):
        raise ValueError("verify_cover")
    sections={}
    for p in pages:
        flat=re.sub(r"\s+","",p["text"])
        if "审计报告" in flat and "财务报表" in flat and re.search(r"一[、.]审计意见",flat):
            n=p["pdf_page"]
            sections["auditor_report"]={"start_pdf_page":n,"end_pdf_page":min(n+2,len(pages))}
            break
    out=to_report({"ts_code":code,"target_year":year,"base_year":year-1,
                   "announcement_date":version["disclosed"],"title":version["title"],"url":pdf_url,
                   "status":"已提取","pages":pages,"page_count":len(pages),"sections":sections})
    out.update({"sha256":digest.hexdigest(),"announcement_id":version["id"],
                "match_basis":"latest_before_cutoff",
                "financial_date_agrees":version["disclosed"] == record["income_date"],"company":version.get("company")})
    return out

def harvest(args):
    home=args.data_dir
    panel=json.loads((home/"predictions.json").read_text())["records"]
    if not args.years or any(y not in YEARS for y in args.years):
        raise ValueError("请选择 2020–2025 目标财年。")
    cache=home/"announcements"
    cache.mkdir(parents=True,exist_ok=True)
    client=CNInfo(args.rate)
    db=sqlite3.connect(home/"coverage.sqlite3")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS coverage (key TEXT PRIMARY KEY, status TEXT NOT NULL, detail TEXT, report TEXT)")
    db.commit()
    previous=json.loads((home/"reports.json").read_text()) if (home/"reports.json").exists() else {}
    attempted=0
    for year in args.years:
        catalog={}
        for month in ((args.day.month,) if args.day else (4,3,2,1)):
            for exchange in ("SH","SZ"):
                filename=cache/f"{args.day or f'{year}-{month:02d}'}-{exchange}.json"
                if filename.exists():
                    rows=json.loads(filename.read_text())
                else:
                    rows=client.pages(exchange,args.day or date(year,month,1),
                                      args.day or date(year,month,calendar.monthrange(year,month)[1]))
                    write_json(filename,rows)
                for row in rows:
                    catalog.setdefault(row["code"],[]).append(row)
                print(f"{year}-{month:02d} {exchange} 全文候选 {len(rows)}",flush=True)
        recorded=dict(db.execute("SELECT key,status FROM coverage WHERE key LIKE ?",(f"%/{year}",)))
        jobs=[]
        for key,rec in panel.items():
            code,y=key.split("/")
            if int(y)!=year or key in previous or recorded.get(key) in {"indexed","no_risk_match","download_failed","ocr_required","verify_cover","pdf_shape","pdf_size_limit","not_pdf","extract_failed"} and not args.retry_failures:
                continue
            if recorded.get(key) in {"indexed","no_risk_match"}:
                continue
            report,state=select_version(catalog.get(code,[]),year,rec["income_date"])
            if report:
                if not args.day or report["disclosed"] == rec["income_date"]:
                    jobs.append((key,rec,report))
            elif not args.day:
                db.execute("INSERT OR REPLACE INTO coverage VALUES(?,?,?,NULL)",(key,state,None))
        db.commit()
        # Smaller files first so each batch improves query coverage sooner.
        jobs.sort(key=lambda job:(job[2]["size_kb"] or 10**9,job[0]))
        if args.limit:
            jobs=jobs[:max(0,args.limit-attempted)]
        print(f"{year} 待提取 {len(jobs)} 份",flush=True)
        def collect(task):
            key,rec,version=task
            try:
                result=download(client,key,rec,version)
                if args.day:
                    result["match_basis"]="financial_disclosure_date"
                    return key,"provisional",None,result
                return key,"indexed" if result["candidates"] else "no_risk_match",None,result
            except PermissionError:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                reason=str(error)[:160]
                status=reason if reason in {"ocr_required","verify_cover","pdf_shape","pdf_size_limit","not_pdf"} else (
                    "download_failed" if isinstance(error,OSError) else "extract_failed")
                return key,status,reason,None
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for start in range(0,len(jobs),args.workers*2):
                for key,status,detail,report in pool.map(collect,jobs[start:start+args.workers*2]):
                    db.execute("INSERT OR REPLACE INTO coverage VALUES(?,?,?,?)",
                               (key,status,detail,json.dumps(report,ensure_ascii=False) if report else None))
                    db.commit()
                    attempted+=1
                    if attempted%25==0:
                        print("本轮",attempted,"累计",dict(db.execute("SELECT status,count(*) FROM coverage GROUP BY status")),flush=True)
        if args.limit and attempted >= args.limit:
            break
    print("完成",attempted,dict(db.execute("SELECT status,count(*) FROM coverage GROUP BY status")),flush=True)
    db.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-dir",type=Path,default=Path("data"))
    p.add_argument("--years",type=int,nargs="+",default=list(reversed(YEARS)))
    p.add_argument("--workers",type=int,choices=range(1,7),default=4)
    p.add_argument("--rate",type=float,default=2.0,help="公开数据源的每秒请求上限")
    p.add_argument("--limit",type=int,default=0,help="本次最多尝试的 PDF 份数；0 为不限制")
    p.add_argument("--retry-failures",action="store_true")
    p.add_argument("--day",type=date.fromisoformat,help="只试取一个披露日，未命中项不记失败")
    a=p.parse_args()
    if a.day and (a.years != [a.day.year] or a.day > date(a.day.year,4,30)):
        p.error("--day 需要指定同一个目标财年，且披露日不晚于 4 月 30 日。")
    if not 0<a.rate<=3 or a.limit<0: p.error("rate 应在 (0,3]，limit 不得为负。")
    harvest(a)

if __name__=="__main__":
    main()
