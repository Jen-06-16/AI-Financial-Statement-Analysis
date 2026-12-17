"""Export the public report views from a local FinReport data directory."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from finreport.app import create_app  # noqa: E402


def api(app, path, **args):
    environ = {}
    setup_testing_defaults(environ)
    environ.update(PATH_INFO=path, QUERY_STRING=urlencode(args))
    statuses = []
    body = b"".join(app(environ, lambda status, headers: statuses.append(status)))
    if statuses != ["200 OK"]:
        raise ValueError(f"{path}: {statuses} {args}")
    return json.loads(body)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                    encoding="utf-8")


def export(source, output):
    rows = json.loads((source / "predictions.json").read_text())["records"]
    app = create_app(source)
    catalog = api(app, "/api/catalog")
    catalog["mode"] = "published"
    catalog["ai_available"] = False
    output.mkdir(parents=True, exist_ok=True)
    data = output / "data"
    data.mkdir(exist_ok=True)
    sections = defaultdict(dict)
    with_risk = with_source = 0
    for key in sorted(rows):
        code, year = key.split("/")
        summary = api(app, "/api/analysis", code=code, year=year)
        with_source += summary["risk"]["source"] is not None
        with_risk += summary["risk"]["status"] == "ok"
        sections[code[3:6]].setdefault(code, {})[year] = summary
    catalog["report_count"] = with_source
    catalog["risk_count"] = with_risk
    assert sum(len(years) for shard in sections.values() for years in shard.values()) == len(rows)
    for shard, records in sections.items():
        write_json(data / f"{shard}.json", records)
    for path in data.glob("*.json"):
        if path.stem.isdecimal() and path.stem not in sections:
            path.unlink()
    write_json(data / "catalog.json", catalog)

    static = PROJECT / "finreport/static"
    html = (static / "index.html").read_text()
    html = html.replace('href="/styles.css"', 'href="./styles.css"')
    html = html.replace('src="/app.js"', 'src="./app.js"').replace('href="/"', 'href="./"')
    html = html.replace('<script src="./app.js" defer></script>',
                        '<script src="./pages-api.js" defer></script>\n  <script src="./app.js" defer></script>')
    (output / "index.html").write_text(html, encoding="utf-8")
    (output / "styles.css").write_bytes((static / "styles.css").read_bytes())
    js = (static / "app.js").read_text()
    marker = "async function request(path, options) {\n"
    assert js.count(marker) == 1
    js = js.replace(marker, marker + "  return window.pagesRequest(path, options);\n")
    # Remove the local HTTP client body because the hosted build is static.
    first = js.index("  const response = await fetch(path, options);", js.index(marker))
    end = js.index("\n}", first)
    js = js[:first] + js[end:]
    js = js.replace('history.replaceState(null, "", "/?"', 'history.replaceState(null, "", location.pathname + "?"')
    (output / "app.js").write_text(js, encoding="utf-8")
    (output / "pages-api.js").write_bytes((PROJECT / "tools/pages-api.js").read_bytes())
    (output / ".nojekyll").touch()
    print(f"{len(rows)} predictions, {with_source} reports, {with_risk} with risk excerpts")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    export(args.data_dir.resolve(), args.out.resolve())
