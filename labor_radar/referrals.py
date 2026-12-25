"""Where to get help. Every entry was read from the linked page on 2026-11-01."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import product
import json
from pathlib import Path
import unicodedata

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

# How workers write each place in English or Indonesian, in Vietnamese and in Thai. Checked against the four
# Wikipedias on 2026-12-25. Names that two places share stay in both rows, so that neither is guessed.
_FOREIGN_NAMES = {
    "臺北市": ("Taipei", "Đài Bắc", "ไทเป"),
    "新北市": ("New Taipei", "Taipei Baru", "Tân Bắc", "นิวไทเป", "ไทเปใหม่", "ซินเป่ย์"),
    "桃園市": ("Taoyuan", "Đào Viên", "เถาหยวน", "เถา-ยฺเหวียน"),
    "臺中市": ("Taichung", "Đài Trung", "ไถจง"),
    "臺南市": ("Tainan", "Đài Nam", "ไถหนาน", "ไถหนัน"),
    "高雄市": ("Kaohsiung", "Cao Hùng", "เกาสง", "เกาสยง", "เกาซุง"),
    "基隆市": ("Keelung", "Cơ Long", "จีหลง"),
    "新竹市": ("Hsinchu", "Tân Trúc", "ซินจู๋"),
    "嘉義市": ("Chiayi", "Gia Nghĩa", "เจียอี้"),
    "新竹縣": ("Hsinchu", "Tân Trúc", "ซินจู๋"),
    "苗栗縣": ("Miaoli", "Miêu Lật", "เหมียวลี่"),
    "彰化縣": ("Changhua", "Chương Hóa", "จางฮว่า"),
    "南投縣": ("Nantou", "Nam Đầu", "หนานโถว"),
    "雲林縣": ("Yunlin", "Vân Lâm", "หยุนหลิน", "หยวินหลิน"),
    "嘉義縣": ("Chiayi", "Gia Nghĩa", "เจียอี้"),
    "屏東縣": ("Pingtung", "Bình Đông", "ผิงตง"),
    "宜蘭縣": ("Yilan", "Nghi Lan", "อี๋หลาน"),
    "花蓮縣": ("Hualien", "Hoa Liên", "ฮวาเหลียน", "ฮัวเหลียน"),
    "臺東縣": ("Taitung", "Đài Đông", "ไถตง"),
    "澎湖縣": ("Penghu", "Bành Hồ", "เผิงหู"),
    "金門縣": ("Kinmen", "Kim Môn", "จินเหมิน"),
    "連江縣": ("Lienchiang", "Matsu", "Liên Giang", "Mã Tổ", "เหลียนเจียง", "หมาจู่"),
}
_KIND_WORDS = {
    "市": ("", "市", "city", "kota", "thành phố", "tp", "นคร", "เมือง"),
    "縣": ("", "縣", "county", "kabupaten", "huyện", "เทศมณฑล", "มณฑล"),
}


def _fold(text: str) -> str:
    # Unicode treats đ as a letter of its own, so splitting off the accents leaves it as it is.
    letters = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d").replace("台", "臺"))
    return "".join(c for c in letters if c.isalnum())


def _aliases() -> dict[str, str]:
    places: defaultdict[str, set[str]] = defaultdict(set)
    for city, foreign in _FOREIGN_NAMES.items():
        for name, word in product((city[:-1], *foreign), _KIND_WORDS[city[-1]]):
            places[_fold(name + word)].add(city)
            places[_fold(word + name)].add(city)
    return {alias: cities.pop() for alias, cities in places.items() if len(cities) == 1}


_ALIASES = _aliases()


def city_name(typed: str) -> str:
    """The Chinese name of the city or county, or "" when it is unknown or could be two places."""
    return _ALIASES.get(_fold(typed), "")


def local_office(city: str) -> Referral | None:
    return LOCAL.get(city_name(city))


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
