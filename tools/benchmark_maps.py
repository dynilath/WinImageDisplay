"""离屏批量检查 PDF 和图片，只向终端报告统计，不写出页面或素材配置。"""

import argparse
import os
from pathlib import Path
from statistics import median
from time import perf_counter

import pymupdf
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QApplication

from image_viewer.grid_detection import detect_grid
from image_viewer.pdf_selector import PdfPageSelector
from image_viewer.wall_detection import detect_walls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="本地地图目录")
    parser.add_argument("--grid", type=int, nargs=2, metavar=("A", "B"),
                        help="参考格数，自动兼容横竖版")
    parser.add_argument("--verbose", action="store_true", help="逐页报告文件名、格距、原点和墙线数")
    args = parser.parse_args()
    formats = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp"}
    files = sorted(p for p in args.directory.rglob("*") if p.suffix.lower() in formats and p.is_file())
    if not files:
        parser.error("未找到 PDF 或图片")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance() or QApplication([])
    detected = matched = errors = 0
    counts = []
    elapsed = []
    pdf_count = 0
    for path in files:
        is_pdf = path.suffix.lower() == ".pdf"
        pages = 1
        if is_pdf:
            pdf_count += 1
            try:
                with pymupdf.open(path) as doc:
                    pages = len(doc)
            except (OSError, pymupdf.FileDataError) as exc:
                print(f"{path.name}  读取失败 {exc}")
                errors += 1
                continue
        for index in range(pages):
            pixmap = PdfPageSelector.render_page(str(path), index) if is_pdf else QPixmap(str(path))
            if pixmap is None or pixmap.isNull():
                print(f"{path.name}  第 {index + 1} 页渲染失败")
                errors += 1
                continue
            start = perf_counter()
            grid = detect_grid(pixmap)
            walls = detect_walls(pixmap, 100)
            elapsed.append(perf_counter() - start)
            counts.append(len(walls))
            result = "无格距"
            if grid:
                detected += 1
                result = f"{grid.cell_px:.2f} px  原点 ({grid.origin_x:.1f}, {grid.origin_y:.1f})"
                if args.grid:
                    sizes = sorted([pixmap.width(), pixmap.height()])
                    if all(abs(s / grid.cell_px - n) <= 0.1 for s, n in zip(sizes, sorted(args.grid))):
                        matched += 1
                    else:
                        result += "  偏离参考格数"
            if args.verbose:
                print(f"{path.name}  第 {index + 1} 页  {result}  墙线 {len(walls)}", flush=True)
            del pixmap
    print(f"{pdf_count} 份 PDF，{len(files) - pdf_count} 张图片，成功渲染 {len(counts)} 页，失败 {errors} 次，找到网格 {detected} 页")
    if args.grid:
        print(f"两边均在参考格数 ±0.1 格范围内的有 {matched} 页（含裁边或留白的页面请单独核对）")
    if counts:
        print(f"每页墙线中位数 {median(counts):g}，最多 {max(counts)}，超过 500 段的有 {sum(n > 500 for n in counts)} 页")
        print(f"每页依次执行两个识别操作耗时中位数 {median(elapsed) * 1000:.0f} ms（不含 PDF 渲染）")
    return int(errors > 0)


if __name__ == "__main__":
    raise SystemExit(main())
