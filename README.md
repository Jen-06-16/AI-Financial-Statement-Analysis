# 年报观察台

输入沪深 A 股股票代码和目标财年，查看历史时点的全年 ROA 预测、基期 ROA 对照及可回溯的年报风险证据。每条引用都可打开巨潮资讯公告的对应 PDF 页，并附实际披露日。支持下载含原文链接的 Markdown 分析报告。

## 启动

需要 Python 3.11 或更新版本。网页与内置演示使用 Python 标准库，无需 API 密钥或安装依赖。

~~~bash
python -m finreport serve
~~~

打开 <http://127.0.0.1:8765>。可试查 **600519 / 2025**（贵州茅台）或 **000820 / 2021**（神雾节能）。默认优先读取当前目录的本地数据。已导入本地数据时，也可以单独启动内置演示。

~~~bash
python -m finreport --data-dir demo-local serve --port 8766
~~~

演示覆盖 6 家公司、34 条公司—财年预测，提供数值快照、少量引文和公告地址。预测年份为 2020–2025。本应用用于历史时点复盘。

## 导入正式样本

下面的路径适用于本项目放在课程的「期末项目_新」目录内时。独立下载使用时，替换为本机已取得的文件路径。Windows 可直接调用虚拟环境中的 Python。

~~~bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-rebuild.txt
python -m finreport prepare \
  --panel ../盈利能力预测样本.csv \
  --reports ../年报文本试取/年报逐页文本.jsonl.gz
python -m finreport serve
~~~

复算整合 Notebook 中 2017 起点、极端样本剔除后重训的 RBF-SVR。每轮使用从 2017 基期开始、且到目标年 4 月 30 日已披露的历史标签；使用当轮训练集的中位数填补、缺失指示项与标准化。模型参数为 C=1、epsilon=0.03、gamma=scale。目标 ROA 是目标财年归母净利润除以基期期末总资产。基准直接沿用基期 ROA。神雾节能的首次披露口径按 Notebook 修订，该条观测可查预测，展示的样本外误差按剔除后评分口径计算。

数据准备会拟合六轮。正式课程样本生成 26,628 条查询记录。目前文本索引覆盖其中 34 条；漏覆盖的公司—财年仍能查到预测，页面会提示证据缺失。本地数据写入 data/。

## 补充年报

已持有逐页文本归档时，可以独立更新风险索引。

~~~bash
python -m finreport import-reports path/to/年报逐页文本.jsonl.gz
~~~

也可从巨潮资讯下载当时已披露的**基期年度报告全文 PDF**，单独导入。例如目标财年为 2025，应选 2024 年报，披露日期须不晚于 2025 年 4 月 30 日。

~~~bash
python -m finreport add-report --code 600519 --year 2025 \
  --pdf path/to/2024年年度报告.pdf \
  --source 'https://static.cninfo.com.cn/finalpage/YYYY-MM-DD/公告编号.PDF'
~~~

替换为 PDF 的官方原始地址。工具检查 URL 日期、封面和 PDF 中可提取的证券代码；导入者应核对本地文件确属对应公告版本。扫描件应先完成 OCR 与人工核验。重启服务可加载新索引。页面按 PDF 实际页序计数，含封面。

## 可选的本地 AI 证据筛选

默认提取候选风险引文及其类别。无命中时提示打开原文核对。自动提取可能遗漏跨页、表格或扫描页中的披露，适合辅助人工复核。

已有 Ollama 时，可指定本机已安装、支持 JSON schema 的模型。

~~~bash
FINREPORT_OLLAMA_MODEL='本地已安装模型名' python -m finreport serve
~~~

查询后点击「AI 重选证据」。服务向本机 127.0.0.1:11434 发送本次候选引文，请模型选择证据编号。网页按编号显示已定位的原文、页码及披露日。模型调用失败时回退到原文提取。ROA 推理与文本证据筛选各自运行，风险文本不参与 ROA 预测。[Ollama Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs)

## 测试与项目结构

~~~bash
python -m unittest discover -s tests -v
~~~

- finreport/model.py 复算股票—财年预测。
- finreport/evidence.py 校验披露日期、提取引文并保留 PDF 页码。
- finreport/app.py 提供网页 API 与可选的本地模型调用。
- finreport/static/ 页面、样式与交互。
- finreport/demo/ 演示快照及其原公告出处。
- .github/workflows/check.yml GitHub 上的自动测试。

本目录可单独建为 GitHub 仓库。data/、源 CSV、完整年报、凭证及本机环境文件留在本地。项目默认监听本机回环地址，适合课堂演示与本地复现。

## 批量扩充公开年报

已有正式预测缓存时，可直接以预测清单为输入扩充年报覆盖。批量采集使用 requests 与 PyMuPDF；执行后模型预测文件保持原有口径。

~~~bash
python -m pip install -r requirements-harvest.txt
python -m finreport.harvest
~~~

默认遍历 2025 至 2020 年，分页建立两市 1–4 月公告清单并缓存。以目标财年对应的基期、证券代码和 4 月 30 日截止日选择最近的有效年报全文。公告列表时间和原文 URL 中的披露日须一致。截止日同日存在多个候选版本时转人工核查。若年报版本与预测财务记录的披露日不同，页面会显示对应日期差异。PDF 提取会验证证券代码及财年；扫描件、文本不足、无法核对封面与下载失败均记录在本地覆盖表中。

逐份写入 data/coverage.sqlite3，网页会实时读取已经落库的原文证据。只取一个年份或先验证少量 PDF，可设置参数：

~~~bash
python -m finreport.harvest --years 2025 --limit 30
python -m finreport.harvest --years 2025 2024 --retry-failures
~~~

第二次执行会复用已下载的公告目录并略过已完成的 PDF。遇到网站限流或拒绝访问时任务暂停。全文 PDF 仅用于本地提取，导出的风险条目保留公告链接、日期、物理页码及原文节选。较早试取的固定样例也可继续独立使用。若尚缺预测缓存，可从本地课程数据执行前文的准备步骤。

发布目录仅包含源码、README、依赖清单、自动检查和内置演示。正式预测缓存、批量公告目录、全文年报、采集日志和私有环境应保留在本地 data/。GitHub 上的独立演示可直接运行。

## GitHub Pages 网页

公开版使用正式预测与已核验年报的快照，按股票代码加载查询数据。每条风险摘要保留年报披露日期、原文摘录、PDF 页码和链接。公开网页可运行预测查询和报告下载。本机 Ollama 证据重选仍由本地平台提供。

以本地数据更新发布内容时，在仓库根目录运行：

~~~bash
python tools/publish_pages.py --data-dir ../财报分析平台/data --out docs
~~~

GitHub Pages 的发布来源设为 main 分支的 /docs 目录。该目录里的目录索引记录本次快照的实际覆盖。
