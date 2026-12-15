"""Extract short, page-level excerpts from as-of annual reports."""
from datetime import date
import gzip
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .model import YEARS, write_json

CODE = re.compile(r"(?:6\d{5}\.SH|[03]\d{5}\.SZ)")
SOURCE = re.compile(r"/finalpage/(\d{4}-\d{2}-\d{2})/[\w-]+\.pdf", re.IGNORECASE)
NAME = {
    "600519.SH": "贵州茅台", "600031.SH": "三一重工", "000820.SZ": "神雾节能",
    "000651.SZ": "格力电器", "000858.SZ": "五粮液", "600050.SH": "中国联通",
}
RULES = {
    "持续经营": r"与持续经营相关的重大不确定性|持续经营能力存在重大不确定性|可能导致对.{0,30}持续经营能力产生重大疑虑",
    "债务与流动性": r"(?:债务|借款|贷款|债券|本息).{0,18}(?:逾期|违约)|(?:逾期|违约).{0,14}(?:债务|借款|贷款|债券)|流动性风险|偿债压力",
    "审计关注": r"保留意见|无法表示意见|否定意见|强调事项",
    "经营与市场": r"宏观经济.{0,12}(?:风险|下行)|市场竞争.{0,10}(?:风险|加剧)|市场需求.{0,10}(?:放缓|下滑)|(?:行业|政策|市场|经营|汇率|价格)风险|成本.{0,8}(?:上升|上涨).*风险",
    "运营与合规": r"环保风险|环境保护风险|安全生产风险|合规风险|舆情风险|安全风险|知识产权.{0,6}风险|诉讼风险",
}
RULES = {label: re.compile(p) for label, p in RULES.items()}
NEGATED = re.compile(
    r"不构成.{0,18}(?:风险|承诺)|不存在|未发生|未出现|未发现|均未|没有|"
    r"无需|无逾期|无重大|不适用|标准无保留意见|不影响.{0,15}审计意见|"
    r"作为审计师.{0,15}判断|如果我们得出.{0,30}结论|我们需要.{0,20}提请|"
    r"当存在.{0,20}不确定性|我们作为审计师|可能存在的风险请查阅|"
    r"借款单位.{0,18}逾期金额.{0,18}逾期原因|根据获取的审计证据.{0,100}是否存在|持续经营假设的恰当性|风险[，,， ]*是指|风险[，,， ]*指企业")
HEADING = re.compile(r"可能面对的风险|可能面临的风险|面临的主要风险|风险及应对措施|风险因素")
PRIORITY = {"持续经营": 80, "债务与流动性": 60, "审计关注": 55,
            "经营与市场": 34, "运营与合规": 33}


def clean_text(value):
    return re.sub(r"\s+", " ", value).strip()


def source_date(url):
    parsed = urlsplit(url)
    match = SOURCE.fullmatch(parsed.path)
    if (parsed.scheme != "https" or parsed.netloc != "static.cninfo.com.cn"
            or not match or parsed.query or parsed.fragment):
        raise ValueError("须提供巨潮资讯网 static.cninfo.com.cn 的年报 PDF 原始链接。")
    return date.fromisoformat(match[1]).isoformat()


def page_is_in(page, section):
    return bool(section and section["start_pdf_page"] <= page <= section["end_pdf_page"])


def extract_candidates(pages, sections):
    scored = []
    seen = set()
    for page in pages:
        num = page["pdf_page"]
        body = clean_text(page["text"])
        if num <= 2 or not body:
            continue
        management = page_is_in(num, sections.get("management_discussion"))
        auditor = page_is_in(num, sections.get("auditor_report"))
        if auditor:
            duties = re.search(r"(?:五|六|七)[、．.]\s*注册会计师对财务报表审计的责任", body)
            if duties:
                body = body[:duties.start()]
        headings = [hit for hit in HEADING.finditer(body)
                    if not re.search(r"请|敬请|详见|参见|查阅", body[max(0, hit.start()-20):hit.start()])]
        heading = headings[-1] if headings and (management or num < 90) else None
        sentence = re.compile(r"[^。！？!?；;]+[。！？!?；;]?")
        clauses = [(hit, 0) for hit in sentence.finditer(body)]
        if heading:
            # A titled subsection can start mid-line after the previous paragraph.
            segment = body[heading.end():heading.end()+650]
            segment = re.split(r"(?:[（(][一二三四五六七八九十][）)]\s*(?:其他|发展)|第[一二三四五六七八九十]节)", segment)[0]
            clauses = [(hit, heading.end()) for hit in sentence.finditer(segment)] + clauses
        for clause, offset in clauses:
            full_quote = clause.group().strip()
            if not 7 <= len(full_quote) <= 350:
                continue
            quote = re.sub(r"^.*?(?=(?:一是|二是|三是|四是|五是|公司面临))", "", full_quote,
                           count=1) if HEADING.search(full_quote) else full_quote
            quote = re.sub(r"^\s*(?:[√☑□]\s*(?:不适用|适用)\s*)+", "", quote).strip()
            if len(quote) < 7 or quote in seen or re.search(r"\.{3,}|…{3,}|□\s*适用\s*[√☑]\s*不适用", quote):
                continue
            for label, pattern in RULES.items():
                match = pattern.search(quote)
                if not match or NEGATED.search(quote):
                    continue
                if label == "审计关注" and (not auditor or "无保留意见" in quote):
                    continue
                if label == "持续经营" and not auditor and not re.search(
                        r"公司|本集团|本公司", quote[:match.end()]):
                    continue
                near_heading = heading and 0 <= clause.start() + offset - heading.start() < 850
                # Short, verbatim excerpt centered on the matching phrase if needed.
                excerpt = quote
                if len(excerpt) > 135:
                    start = max(0, min(match.start() - 50, len(quote) - 135))
                    excerpt = quote[start:start + 135].strip()
                score = PRIORITY[label] + (43 if near_heading else 0) + (18 if auditor else 0)
                score += 55 if re.search(r"出现逾期|已经逾期|债务违约|相关的重大不确定性", excerpt) else 0
                score -= 28 if re.search(r"金融工具|保持管理层认为|经营风险有效控制|规避可能产生", excerpt) else 0
                score += 8 if re.search(r"本公司|公司|本集团", excerpt) else 0
                scored.append((score, num, label, excerpt))
                seen.add(quote)
                break

    # Diversify priority for the default summary while keeping additional evidence for AI.
    ranked = sorted(scored, key=lambda item: (-item[0], item[1]))
    selected, categories = [], set()
    for item in ranked:
        if item[2] not in categories:
            selected.append(item)
            categories.add(item[2])
    selected += [item for item in ranked if item not in selected]
    return [{"id": f"E{i}", "page": num, "category": label, "quote": quote}
            for i, (_, num, label, quote) in enumerate(selected[:12], 1)]


def to_report(entry):
    code = entry["ts_code"]
    year = int(entry["target_year"])
    cutoff = f"{year}-04-30"
    title = clean_text(entry["title"])
    disclosed = source_date(entry["url"])
    if (not CODE.fullmatch(code) or year not in YEARS or entry.get("base_year") != year - 1
            or disclosed != entry.get("announcement_date") or disclosed > cutoff
            or f"{year - 1}年" not in re.sub(r"\s+", "", title) or "年度报告" not in title
            or "摘要" in title):
        raise ValueError("年报证券代码、财年、披露日或文件类型与预测口径不符。")
    if entry.get("status") != "已提取":
        return None
    pages = entry["pages"]
    return {
        "title": title, "url": entry["url"], "disclosed": disclosed,
        "page_count": entry["page_count"], "candidates": extract_candidates(pages, entry.get("sections", {})),
    }


def import_reports(archive, output):
    output = Path(output)
    records = json.loads(output.read_text()) if output.exists() else {}
    with gzip.open(archive, "rt", encoding="utf-8") as source:
        for line in source:
            item = json.loads(line)
            if item["target_year"] not in YEARS:
                continue
            report = to_report(item)
            if report:
                records[f'{item["ts_code"]}/{item["target_year"]}'] = report
    write_json(output, records)
    return len(records)


def add_pdf(pdf_path, code, year, url, output):
    import pymupdf

    disclosed = source_date(url)
    if year not in YEARS or not CODE.fullmatch(code) or disclosed > f"{year}-04-30":
        raise ValueError("证券代码、目标财年或披露时间不符。")
    with pymupdf.open(pdf_path) as pdf:
        if pdf.needs_pass or not pdf.is_pdf or len(pdf) > 900 or not len(pdf):
            raise ValueError("请选择可读取的完整 PDF 年报，最多 900 页。")
        cover = " ".join(pdf[i].get_text() for i in range(min(5, len(pdf))))
        compact = re.sub(r"\s+", "", cover)
        if not re.search(rf"(?<!\d){code[:6]}(?!\d)", compact) or not re.search(
                rf"{year - 1}年(?:度)?(?:报告)?", compact):
            raise ValueError("未能在 PDF 首页至第 5 页核验证券代码和年报财年。扫描版需先人工核验。")
        first = re.sub(r"\s+", "", pdf[0].get_text())
        if "年度报告" not in first or "年度报告摘要" in first:
            raise ValueError("PDF 封面须为年度报告全文。")
        pages = [{"pdf_page": page.number + 1, "text": page.get_text()} for page in pdf]
    item = {
        "ts_code": code, "target_year": year, "base_year": year - 1,
        "announcement_date": disclosed, "title": f"{year - 1} 年年度报告",
        "url": url, "status": "已提取", "pages": pages, "page_count": len(pages),
    }
    # Locate the financial audit opinion from section headings when available.
    for page in pages:
        flat = re.sub(r"\s+", "", page["text"])
        if ("审计报告" in flat and re.search(r"[一二]、(?:审计意见|形成审计意见的基础)", flat)
                and ("会计师事务所" in flat or "财务报表" in flat)):
            n = page["pdf_page"]
            item["sections"] = {"auditor_report": {"start_pdf_page": n, "end_pdf_page": n + 2}}
            break
    output = Path(output)
    records = json.loads(output.read_text()) if output.exists() else {}
    records[f"{code}/{year}"] = to_report(item)
    write_json(output, records)
