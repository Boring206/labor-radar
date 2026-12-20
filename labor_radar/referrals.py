"""Where to get help. Every entry was read from the linked page on 2026-11-01."""

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path

from labor_radar.i18n import t


@dataclass(frozen=True)
class Referral:
    key: str
    phone: str
    url: str
    name: str = ""
    address: str = ""


HOTLINE_1955 = Referral(
    "1955", "1955",
    "https://fw.wda.gov.tw/wda-employer/home/foreign-worker-affairs/searchByName?name=%E8%AB%AE%E8%A9%A2%E7%94%B3%E8%A8%B4",
)
LEGAL_AID = Referral("laf", "412-8518", "https://www.laf.org.tw/service-project-detail/9")
LOCAL_OFFICES = "https://www.mol.gov.tw/media/jmbfdmzt/勞資爭議調解仲裁申請-承辦單位聯繫資訊一覽表.pdf"

_DATA_FILE = Path(__file__).parent / "data" / "local_offices.json"
LOCAL: dict[str, Referral] = {
    row["city"]: Referral("local.office", row["phone"], row["url"], row["name"], row["address"])
    for row in json.loads(_DATA_FILE.read_text(encoding="utf-8"))
}

_SHORT_COUNTS = Counter(city[:-1] for city in LOCAL)
_ALIASES: dict[str, Referral] = {
    **LOCAL,
    **{city[:-1]: ref for city, ref in LOCAL.items() if _SHORT_COUNTS[city[:-1]] == 1},
}


def local_office(city: str) -> Referral | None:
    return _ALIASES.get(city.strip().replace("台", "臺"))


def _entry(lang: str, referral: Referral) -> dict:
    params = {"name": referral.name, "phone": referral.phone, "address": referral.address}
    return {
        "name": t(lang, f"referral.{referral.key}", **params),
        "detail": t(lang, f"referral.{referral.key}.detail", **params),
        "phone": referral.phone,
        "url": referral.url,
    }


def for_city(lang: str, city: str) -> list[dict]:
    local = local_office(city)
    entries = [_entry(lang, HOTLINE_1955)]
    if local:
        entries.append(_entry(lang, local))
    else:
        entries.append({"name": t(lang, "referral.local"), "detail": t(lang, "referral.local.detail"),
                        "phone": "", "url": LOCAL_OFFICES})
    entries.append(_entry(lang, LEGAL_AID))
    return entries
