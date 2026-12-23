"""Build the online trial as a static site: the page, its answers to /api/meta and /api/i18n, and
the rule engine as a zip that tools/static/engine-worker.js runs in Pyodide. No server, no key:
photo reading and the AI assistant are off, and a schedule never leaves the device.

    uv run python tools/build_static.py <out_dir> [--base <url where out_dir is served>]

--base only changes index.html: its styles and scripts load from that address, so the page can
sit on one host and the rest of the site on a CDN.

Before writing anything it runs both samples through the zipped engine in a clean interpreter
that cannot import fastapi or httpx, and stops unless the answers equal the server's."""

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labor_radar import web  # noqa: E402

PACKAGE = ROOT / "labor_radar"
SERVER_ONLY = {"web.py", "extraction.py", "agent", "static", "__pycache__"}
BROWSER = Path(__file__).parent / "static"

TRIAL_TEXT = {
    "zh-TW": {
        "ui.upload.no_key": "線上試用版不開放讀照片。請用下面的表單填，或先載入範例。",
        "ui.upload.privacy": "線上試用版：檢查在你的手機或電腦上計算，班表和薪資不會上傳到任何伺服器。",
        "agent.no_key": "線上試用版不開放 AI 助理，請改用表單。",
    },
    "vi": {
        "ui.upload.no_key": "Bản dùng thử trực tuyến không đọc ảnh. Hãy điền biểu mẫu bên dưới hoặc tải ví dụ.",
        "ui.upload.privacy": "Bản dùng thử: việc kiểm tra chạy ngay trên máy của bạn, lịch làm và tiền lương không được gửi lên máy chủ nào.",
        "agent.no_key": "Bản dùng thử trực tuyến không có trợ lý AI, hãy dùng biểu mẫu.",
    },
    "id": {
        "ui.upload.no_key": "Versi coba online tidak membaca foto. Isi formulir di bawah atau muat contoh.",
        "ui.upload.privacy": "Versi coba: pemeriksaan dihitung di perangkat Anda, jadwal dan gaji tidak dikirim ke server mana pun.",
        "agent.no_key": "Versi coba online tidak menyediakan asisten AI, silakan gunakan formulir.",
    },
    "th": {
        "ui.upload.no_key": "เวอร์ชันทดลองออนไลน์ไม่อ่านรูปภาพ กรุณากรอกแบบฟอร์มด้านล่างหรือโหลดตัวอย่าง",
        "ui.upload.privacy": "เวอร์ชันทดลอง: การตรวจคำนวณบนเครื่องของคุณ ตารางงานและค่าจ้างไม่ถูกส่งไปยังเซิร์ฟเวอร์ใด",
        "agent.no_key": "เวอร์ชันทดลองออนไลน์ไม่มีผู้ช่วย AI กรุณาใช้แบบฟอร์ม",
    },
}

# With a LINE Official Account set, a photo sent there does go to Google Gemini: the privacy line says so.
LINE_PRIVACY_TEXT = {
    "zh-TW": "線上試用版：在表單填的班表和薪資只在你的手機或電腦上計算，不會上傳。傳給 LINE 官方帳號的照片會交給 Google Gemini 讀出內容，本工具不保存照片；傳之前請先遮住身分證字號、銀行帳號這類用不到的個資。",
    "vi": "Bản dùng thử: lịch làm và tiền lương bạn điền vào biểu mẫu chỉ được tính trên máy của bạn, không tải lên. Ảnh gửi cho tài khoản LINE chính thức sẽ được Google Gemini đọc nội dung; công cụ này không lưu ảnh. Trước khi gửi, hãy che số giấy tờ tùy thân và số tài khoản ngân hàng.",
    "id": "Versi coba: jadwal dan gaji yang Anda isi di formulir hanya dihitung di perangkat Anda dan tidak diunggah. Foto yang dikirim ke akun LINE resmi akan dibaca oleh Google Gemini; alat ini tidak menyimpan foto. Sebelum mengirim, tutupi nomor identitas dan nomor rekening bank.",
    "th": "เวอร์ชันทดลอง: ตารางงานและค่าจ้างที่กรอกในแบบฟอร์มคำนวณบนเครื่องของคุณเท่านั้น ไม่ถูกอัปโหลด รูปที่ส่งไปยังบัญชี LINE ทางการจะถูกส่งให้ Google Gemini อ่านข้อมูล เครื่องมือนี้ไม่เก็บรูป ก่อนส่งโปรดปิดเลขบัตรประจำตัวและเลขบัญชีธนาคาร",
}

# With a LINE Official Account set, the upload card points to it: a photo sent there comes back as a link
# that fills in this form.
LINE_PHOTO_TEXT = {
    "zh-TW": "線上試用版不直接讀照片：把班表照片傳給上面的「勞權雷達」LINE 官方帳號，它會回一個連結，點開就自動帶進這張表。",
    "vi": "Bản dùng thử không đọc ảnh trực tiếp: hãy gửi ảnh lịch làm việc cho tài khoản LINE chính thức 「勞權雷達」 ở trên, bạn sẽ nhận được một đường link, mở ra là dữ liệu tự điền vào biểu mẫu này.",
    "id": "Versi coba tidak membaca foto secara langsung: kirim foto jadwal ke akun LINE resmi 「勞權雷達」 di atas, Anda akan menerima tautan yang otomatis mengisi formulir ini.",
    "th": "เวอร์ชันทดลองไม่อ่านรูปโดยตรง: ส่งรูปตารางงานไปที่บัญชี LINE ทางการ 「勞權雷達」 ด้านบน แล้วจะได้ลิงก์ที่กรอกแบบฟอร์มนี้ให้อัตโนมัติ",
}

# Run with argv[1] = engine.zip and argv[2] = tools/static/engine_entry.py. Unpacks the zip as the browser
# does and takes every other copy of labor_radar off the path (an editable install puts one there, maybe from
# another checkout), so a file missing from the zip fails here instead of being read from disk.
# Call _only_unpacked() after exec-ing the entry file.
ISOLATE = """
import json, pathlib, sys, tempfile, zipfile
sys.modules["fastapi"] = sys.modules["httpx"] = None
_unpacked = pathlib.Path(tempfile.mkdtemp())
zipfile.ZipFile(sys.argv[1]).extractall(_unpacked)
sys.path[:] = [str(_unpacked)] + [p for p in sys.path if p and not (pathlib.Path(p) / "labor_radar").exists()]
sys.meta_path[:] = [f for f in sys.meta_path if "editable" not in repr(f).lower()]

def _only_unpacked():
    import labor_radar
    found = [pathlib.Path(p).resolve() for p in labor_radar.__path__]
    if found != [(_unpacked / "labor_radar").resolve()]:
        raise SystemExit(f"the engine was imported from {found}, not from the zip")
"""

SELF_CHECK = ISOLATE + """
exec(open(sys.argv[2], encoding="utf-8").read())
_only_unpacked()
for record in json.loads(sys.stdin.read()):
    print(check(json.dumps(record), "zh-TW", False))
"""


def zip_engine(target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(PACKAGE.rglob("*")):
            parts = path.relative_to(PACKAGE).parts
            if path.is_file() and not SERVER_ONLY & set(parts) and (path.suffix in {".py", ".json"} or parts == ("rules", "sources.md")):
                archive.write(path, Path("labor_radar", *parts).as_posix())


def same_answers_as_the_server(engine: Path, records: list[dict]) -> None:
    client = TestClient(web.app)
    expected = [client.post("/api/check", json=r).json() for r in records]
    run = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", SELF_CHECK, str(engine), str(BROWSER / "engine_entry.py")],
                         input=json.dumps(records), capture_output=True, text=True, encoding="utf-8", check=True)
    got = [json.loads(line)["body"] for line in run.stdout.splitlines()]
    if got != expected:
        raise SystemExit("the zipped engine answers differently from the server; nothing written")


def main(out: Path, base: str = "", stats_url: str = "", line_oa: str = "") -> None:
    samples = [json.loads((ROOT / "samples" / name).read_text(encoding="utf-8"))
               for name in ("lin_xiaomei.json", "lin_xiaomei_new_year.json")]
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(PACKAGE / "static", out / "static", ignore=shutil.ignore_patterns("index.html"))
    for name in ("browser-api.js", "engine-worker.js", "engine_entry.py"):
        shutil.copy(BROWSER / name, out / "static" / name)
    zip_engine(out / "engine.zip")
    same_answers_as_the_server(out / "engine.zip", samples)

    client = TestClient(web.app)
    meta = client.get("/api/meta").json() | {
        "gemini": False,
        "agent": False,
        "stats": bool(stats_url),
        "line_oa": line_oa or None,
    }
    if stats_url:
        meta["stats_url"] = stats_url
    else:
        meta.pop("stats_url", None)
    (out / "api" / "i18n").mkdir(parents=True)
    (out / "api" / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    for lang in [entry["code"] for entry in meta["languages"]]:
        catalog = client.get(f"/api/i18n/{lang}").json() | TRIAL_TEXT.get(lang, TRIAL_TEXT["zh-TW"])
        if line_oa:
            catalog["ui.upload.no_key"] = LINE_PHOTO_TEXT.get(lang, LINE_PHOTO_TEXT["zh-TW"])
            catalog["ui.upload.privacy"] = LINE_PRIVACY_TEXT.get(lang, LINE_PRIVACY_TEXT["zh-TW"])
        (out / "api" / "i18n" / f"{lang}.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")

    page = (PACKAGE / "static" / "index.html").read_text(encoding="utf-8")
    anchor = '<script src="/static/app.js'
    if page.count(anchor) != 1:
        raise SystemExit("index.html no longer loads /static/app.js exactly once")
    page = page.replace(anchor, '<script src="/static/browser-api.js?v=5"></script>\n  ' + anchor)
    page = page.replace('="/static/', f'="{base.rstrip("/")}/static/')
    (out / "index.html").write_text(page, encoding="utf-8")
    print(f"built {out} ({sum(1 for p in out.rglob('*') if p.is_file())} files)")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--base", default="")
    parser.add_argument("--stats-url", default="")
    parser.add_argument("--line-oa", default="")
    opts = parser.parse_args()
    main(opts.out.resolve(), opts.base, opts.stats_url, opts.line_oa)
