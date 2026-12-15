import argparse
from pathlib import Path

from .app import normalize_code, serve, ApiError
from .evidence import add_pdf, import_reports
from .model import build_predictions


def main():
    cli = argparse.ArgumentParser(description="年报观察台")
    cli.add_argument("--data-dir", type=Path, default=Path("data"))
    commands = cli.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="启动本地网页")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8765)
    trainer = commands.add_parser("prepare", help="复算 Notebook 口径的滚动预测")
    trainer.add_argument("--panel", type=Path, required=True)
    trainer.add_argument("--reports", type=Path)
    archive = commands.add_parser("import-reports", help="导入年报逐页文本")
    archive.add_argument("archive", type=Path)
    pdf = commands.add_parser("add-report", help="为指定公司导入一份公开年报 PDF")
    pdf.add_argument("--code", required=True)
    pdf.add_argument("--year", type=int, required=True)
    pdf.add_argument("--pdf", type=Path, required=True)
    pdf.add_argument("--source", required=True, help="巨潮资讯 PDF 原始链接")
    args = cli.parse_args()
    reports = args.data_dir / "reports.json"
    try:
        if args.command == "serve":
            serve(args.data_dir, args.host, args.port)
        elif args.command == "prepare":
            build_predictions(args.panel, args.data_dir / "predictions.json")
            if args.reports:
                print(f"已索引 {import_reports(args.reports, reports)} 份年报。")
        elif args.command == "import-reports":
            print(f"已索引 {import_reports(args.archive, reports)} 份年报。")
        elif args.command == "add-report":
            code = normalize_code(args.code)
            add_pdf(args.pdf, code, args.year, args.source, reports)
            print(f"已导入 {code}／{args.year} 对应基期年报。重启服务即可加载。")
    except (OSError, ValueError, ApiError) as error:
        cli.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
