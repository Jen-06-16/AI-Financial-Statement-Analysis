"use strict";

const published = new Map();

async function getPublished(path) {
  if (!published.has(path)) {
    published.set(path, fetch(path).then(async (response) => {
      if (response.status === 404) return null;
      if (!response.ok) throw new Error("站点数据加载失败，请稍后重试。");
      return response.json();
    }).catch((error) => {
      published.delete(path);
      throw error;
    }));
  }
  return published.get(path);
}

window.pagesRequest = async function(path) {
  if (path === "/api/catalog") {
    const catalog = await getPublished("./data/catalog.json");
    if (!catalog) throw new Error("站点目录缺失。");
    return catalog;
  }
  if (!path.startsWith("/api/analysis?")) throw new Error("公开站点只提供已生成的报告。");
  const params = new URLSearchParams(path.split("?")[1]);
  let code = (params.get("code") || "").trim().toUpperCase();
  if (/^[036]\d{5}$/.test(code)) code += code.startsWith("6") ? ".SH" : ".SZ";
  if (!/^(6\d{5}\.SH|[03]\d{5}\.SZ)$/.test(code)) {
    throw new Error("请输入沪深 A 股代码，例如 600519 或 000651.SZ。");
  }
  const year = params.get("year");
  const shard = await getPublished("./data/" + code.slice(3, 6) + ".json");
  const records = shard?.[code];
  if (!records) throw new Error("正式样本中未找到此代码的可用预测。");
  if (!records[year]) {
    throw new Error(code + " 没有 " + year + " 年的样本。可查询目标财年为 " +
      Object.keys(records).sort().join("、") + "。");
  }
  return records[year];
};
