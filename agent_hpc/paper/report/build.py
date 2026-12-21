"""Render the Markdown as a self-contained reading copy and a paginated PDF."""

import re
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt
from weasyprint import HTML

root = Path(__file__).resolve().parent
source = (root / "README.md").read_text()
md = MarkdownIt("commonmark").enable("table")
pages = re.split(r"(?m)(?=^## )", source)
assert len(pages) == 17
titles = [p.splitlines()[0].lstrip("# ") for p in pages]
for path in re.findall(r"\]\(([^)]+)\)", source):
    if not path.startswith("https://"):
        assert (root / path).is_file(), path
style = (root / "style.css").read_text()
parts = []
for i, p in enumerate(pages):
    name = (
        "研究概览"
        if i == 0
        else "动机与场景"
        if i <= 3
        else "系统与算法"
        if i <= 7
        else "实验证据"
        if i <= 11
        else "研究判断"
        if i <= 15
        else "资料索引"
    )
    content = md.render(p)
    if i:
        content = content.replace(f"<h2>{i:02}　", "<h2>")
    if i == 4:

        def architecture(match):
            lines = match[1].strip().splitlines()
            rows = []
            for j, row in enumerate(lines):
                if j % 2 == 0:
                    a, b = re.split(r"  +", row, maxsplit=1)
                    rows.append(
                        f'<div class="box box{j}"><b>{escape(a)}</b><span>{escape(b)}</span></div>'
                    )
                else:
                    rows.append('<div class="flow">' + row.strip() + "</div>")
            return '<div class="arch">' + "".join(rows) + "</div>"

        content = re.sub(
            r'<pre><code class="language-text">(.*?)</code></pre>',
            architecture,
            content,
            flags=re.DOTALL,
        )
    if i == 0:
        content = content.replace(
            "面向 Agent 的多租户 HPC 函数服务", "面向 Agent 的<br>多租户 HPC 函数服务"
        )
    prefix = f'<div class="eyebrow"><b>SZC　 /　{("研究报告" if not i else f"{i:02}　{name}")}</b><span>2026.12.16</span></div>'
    parts.append(f'<section id="s{i}" class="p{i}">{prefix}{content}</section>')
toc = "".join(
    f'<a href="#s{i}">{escape(t if i else "研究概览")}</a>'
    for i, t in enumerate(titles)
)
head = f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{titles[0]} · SZC 研究报告</title><style>{style}</style><body>'
body = "<main>" + "".join(parts) + "</main></body></html>"
(root / "index.html").write_text(
    head
    + f'<nav><strong>SZC / 研究报告</strong><a href="SZC-Agent-HPC.pdf">下载 PDF ↗</a>{toc}</nav>'
    + body
)
paper = re.sub(
    r'<a href="(?!https://)[^"]+">(.+?)</a>',
    r'<span class="local">\1</span>',
    head + body,
)
doc = HTML(string=paper).render()
print("Page count:", len(doc.pages), flush=True)
for i, page in enumerate(doc.pages):
    print(
        i + 1,
        round(page._page_box.height),
        [
            (b.element.get("id"), round(b.height))
            for b in page._page_box.descendants()
            if b.element_tag == "section" and b.element is not None
        ],
        flush=True,
    )
doc.write_pdf(root / "SZC-Agent-HPC.pdf")
