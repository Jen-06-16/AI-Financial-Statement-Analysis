"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("query");
let catalog;
let active;
let sequence = 0;

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}

const number = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const percent = (x) => number.format(x * 100) + "%";
const delta = (x) => (x > 0 ? "+" : "") + number.format(x);
const say = (text) => { byId("status").textContent = text; };
function showError(message = "") {
  byId("error").textContent = message;
  byId("error").hidden = !message;
}

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const info = await response.json().catch(() => ({}));
    throw new Error(info.error || "请求失败，请稍后重试。");
  }
  return response.json();
}

function safeLink(text, url, className) {
  const a = element("a", text, className);
  const parsed = new URL(url);
  if (parsed.protocol === "https:" && parsed.host === "static.cninfo.com.cn") a.href = parsed.href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function renderRisk(risk) {
  const source = byId("source");
  const list = byId("risks");
  source.replaceChildren();
  list.replaceChildren();
  const ai = byId("ai");
  ai.hidden = !catalog.ai_available || risk.status !== "ok";
  const message = {
    ai: "本地 AI 选取证据，引用取自原文",
    extractive: "从年报提取候选风险，按原文核验",
    fallback: "本地 AI 暂不可用，已展示原文提取结果",
  };
  byId("risk-mode").textContent = message[risk.mode] || "年报证据覆盖";
  if (risk.source) {
    const block = element("div", undefined, "source");
    block.append(safeLink(risk.source.title + " ↗", risk.source.url));
    block.append(element("p", "披露日 " + risk.source.disclosed + " · 共 " + risk.source.page_count + " 个 PDF 页"));
    if (risk.source.version_check === "financial_disclosure_date") {
      block.append(element("p", "已匹配财务披露日。截止日前的其它年报版本仍在复核。"));
    }
    if (!risk.source.same_date) {
      block.append(element("p", "原文披露日与预测财务数据记录日不同。该报告在截止日前已公开。"));
    }
    source.append(block);
  }
  if (risk.status !== "ok") {
    const text = risk.status === "missing"
      ? "这个公司与财年尚无已索引的时点内年报。可按项目说明导入原公告 PDF 后重新查看。"
      : "已找到时点内年报，自动提取暂无可展示的风险段落。请打开原文核对。";
    list.append(element("p", text, "empty"));
    return;
  }
  for (const item of risk.items) {
    const entry = element("article", undefined, "risk");
    entry.append(element("h4", item.category), element("blockquote", item.quote),
      safeLink("原文 PDF 第 " + item.page + " 页 · " + risk.source.disclosed + " ↗", item.url, "citation"));
    list.append(entry);
  }
}

function render(report) {
  active = report;
  byId("company").textContent = report.name;
  byId("identity").textContent = report.code + " · " + report.year + " 财年 · 截止 " + report.cutoff;
  byId("prediction").textContent = percent(report.prediction);
  byId("baseline").textContent = percent(report.baseline);
  byId("baseYear").textContent = report.base_year + " 财年";
  byId("delta").textContent = delta(report.delta_pp);
  const caseNote = byId("case-note");
  caseNote.hidden = !report.excluded_from_scoring;
  caseNote.textContent = report.excluded_from_scoring
    ? "该观测为研究中的已核对极端样本。页面保留模型预测，附录的剔除后回测口径将其排除在评分之外。"
    : "";
  const trend = byId("trend");
  trend.replaceChildren();
  for (const item of report.trend) {
    const tr = element("tr", undefined, item.year === report.year ? "selected" : "");
    tr.append(element("td", item.year), element("td", percent(item.prediction)),
      element("td", percent(item.baseline)));
    trend.append(tr);
  }
  const audit = byId("audit");
  audit.replaceChildren();
  for (const [label, value] of [
    ["基期利润表记录日", report.income_date], ["本轮训练观测", report.round.train_n.toLocaleString("zh-CN")],
    ["最晚训练标签披露日", report.round.last_label_date],
    ["同年样本外 MAE", number.format(report.round.mae_pp) + " 个百分点"],
  ]) {
    audit.append(element("dt", label), element("dd", value));
  }
  renderRisk(report.risk);
  byId("results").hidden = false;
}

async function search() {
  const id = ++sequence;
  const code = byId("code").value.trim();
  const year = byId("year").value;
  byId("submit").disabled = true;
  byId("results").hidden = true;
  showError();
  say("正在查询财报。");
  try {
    const query = new URLSearchParams({ code, year });
    const data = await request("/api/analysis?" + query.toString());
    if (id !== sequence) return;
    render(data);
    history.replaceState(null, "", "/?" + new URLSearchParams({ code: data.code, year: data.year }));
    say(data.name + "财报已显示。");
  } catch (error) {
    if (id === sequence) showError(error.message);
  } finally {
    if (id === sequence) byId("submit").disabled = false;
  }
}

byId("ai").addEventListener("click", async () => {
  const version = sequence;
  const button = byId("ai");
  if (!active || button.disabled) return;
  const { code, year } = active;
  button.disabled = true;
  say("本地 AI 正在筛选年报证据。");
  try {
    const next = await request("/api/analysis/ai", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code, year }),
    });
    if (version === sequence) {
      render(next);
      say("已刷新风险证据。");
    }
  } catch (error) {
    if (version === sequence) showError(error.message);
  } finally {
    button.disabled = false;
  }
});

byId("download").addEventListener("click", () => {
  if (!active) return;
  const r = active;
  const lines = [
    "# " + r.name + " · " + r.year + " 财年分析", "", "证券代码 " + r.code,
    "预测截止日 " + r.cutoff, "",
    "- 目标年 ROA 预测 " + percent(r.prediction),
    "- 基期 ROA " + percent(r.baseline), "- 预测较基期 " + delta(r.delta_pp) + " 个百分点",
    "- 模型 2017 起点 RBF-SVR，按披露时点拟合", "",
    "## 风险证据", "",
  ];
  if (r.risk.source) lines.push(r.risk.source.title + " · 披露日 " + r.risk.source.disclosed, "");
  if (!r.risk.items.length) lines.push("当前没有可展示的时点内风险原文。");
  for (const item of r.risk.items) {
    lines.push("- " + item.category + " · [PDF 第 " + item.page + " 页](" + item.url + ")",
      "  > " + item.quote, "");
  }
  const url = URL.createObjectURL(new Blob([lines.join("\n")], {type: "text/markdown;charset=utf-8"}));
  const link = element("a");
  link.href = url;
  link.download = r.code + "-" + r.year + "-财报分析.md";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 500);
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  search();
});
document.querySelector('a[href="#method"]').addEventListener("click", () => {
  byId("method").open = true;
});

async function init() {
  byId("submit").disabled = true;
  try {
    catalog = await request("/api/catalog");
    const params = new URLSearchParams(location.search);
    const example = params.get("code");
    if (example) byId("code").value = example;
    for (const year of [...catalog.years].reverse()) {
      const option = element("option", year + " 年");
      option.value = year;
      byId("year").append(option);
    }
    const target = params.get("year");
    if (catalog.years.includes(Number(target))) byId("year").value = target;
    byId("dataset").textContent = (catalog.mode === "demo" ? "演示快照" : "正式样本") +
      " · " + catalog.company_count.toLocaleString("zh-CN") + " 家";
    byId("coverage").textContent = catalog.analysis_count.toLocaleString("zh-CN") +
      " 条公司—财年预测 · " + catalog.report_count.toLocaleString("zh-CN") + " 份时点内年报已索引";
    for (const item of catalog.examples) {
      const btn = element("button", item.name);
      btn.type = "button";
      btn.addEventListener("click", () => {
        byId("code").value = item.code;
        search();
      });
      byId("examples").append(btn);
    }
    await search();
  } catch {
    showError("无法连接财报分析服务，请刷新页面重试。");
  } finally {
    byId("submit").disabled = false;
  }
}

init();
