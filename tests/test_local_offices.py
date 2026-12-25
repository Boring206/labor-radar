"""Every city and county in Taiwan has a labor office a worker can go to for mediation, and a worker
may type the place however they write it."""

import json
import re
from pathlib import Path

import pytest

from labor_radar import referrals

CITIES = ["臺北市", "新北市", "桃園市", "臺中市", "臺南市", "高雄市", "基隆市", "新竹市", "嘉義市",
          "新竹縣", "苗栗縣", "彰化縣", "南投縣", "雲林縣", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
          "臺東縣", "澎湖縣", "金門縣", "連江縣"]
LANGS = ["zh-TW", "vi", "id", "th"]
# Subscriber numbers run 5 to 8 digits: 苗栗 037, 臺東 089 and 金門 082 use 6, 連江 0836 uses 5.
PHONE = re.compile(r"^\(0\d{1,3}\)(\d{3,4}-\d{3,4}|\d{5})(#\d+)?$")
DATA = Path(referrals.__file__).parent / "data" / "local_offices.json"


@pytest.mark.parametrize("city", CITIES)
def test_each_city_and_county_has_its_own_labor_office(city):
    office = referrals.local_office(city)
    assert office is not None
    assert PHONE.match(office.phone), office.phone
    assert re.match(r"^https://[^/]+\.gov\.(tw|taipei)/", office.url), office.url


def test_the_offices_are_all_different():
    offices = [referrals.local_office(c) for c in CITIES]
    assert len({o.phone for o in offices}) == len(CITIES)
    assert len({o.name for o in offices}) == len(CITIES)


@pytest.mark.parametrize("typed, city", [
    ("台北市", "臺北市"), ("台北", "臺北市"), ("臺北", "臺北市"), (" 新北市 ", "新北市"), ("新北", "新北市"),
    ("台中", "臺中市"), ("台南市", "臺南市"), ("台東縣", "臺東縣"), ("台東", "臺東縣"), ("彰化", "彰化縣"),
    ("新竹市", "新竹市"), ("新竹縣", "新竹縣"), ("嘉義縣", "嘉義縣"), ("嘉義市", "嘉義市"), ("金門", "金門縣"),
])
def test_a_city_typed_without_its_suffix_or_with_台_finds_the_same_office(typed, city):
    assert referrals.local_office(typed) == referrals.local_office(city)


# The places of CITIES in the same order. Hsinchu and Chiayi are each a city and a county, so those need the word.
NAMES = {
    "en": "Taipei, New Taipei, Taoyuan, Taichung, Tainan, Kaohsiung, Keelung, Hsinchu City, Chiayi City, "
          "Hsinchu County, Miaoli, Changhua, Nantou, Yunlin, Chiayi County, Pingtung, Yilan, Hualien, Taitung, "
          "Penghu, Kinmen, Lienchiang",
    "id": "Kota Taipei, Kota Taipei Baru, Kota Taoyuan, Kota Taichung, Kota Tainan, Kota Kaohsiung, Kota Keelung, "
          "Kota Hsinchu, Kota Chiayi, Kabupaten Hsinchu, Kabupaten Miaoli, Kabupaten Changhua, Kabupaten Nantou, "
          "Kabupaten Yunlin, Kabupaten Chiayi, Kabupaten Pingtung, Kabupaten Yilan, Kabupaten Hualien, "
          "Kabupaten Taitung, Kabupaten Penghu, Kabupaten Kinmen, Kabupaten Lienchiang",
    "vi": "Đài Bắc, Tân Bắc, Đào Viên, Đài Trung, Đài Nam, Cao Hùng, Cơ Long, Thành phố Tân Trúc, "
          "Thành phố Gia Nghĩa, Huyện Tân Trúc, Miêu Lật, Chương Hóa, Nam Đầu, Vân Lâm, Huyện Gia Nghĩa, Bình Đông, "
          "Nghi Lan, Hoa Liên, Đài Đông, Bành Hồ, Kim Môn, Liên Giang",
    "th": "ไทเป, นิวไทเป, เถาหยวน, ไถจง, ไถหนาน, เกาสง, จีหลง, นครซินจู๋, นครเจียอี้, เทศมณฑลซินจู๋, เหมียวลี่, จางฮว่า, "
          "หนานโถว, หยุนหลิน, เทศมณฑลเจียอี้, ผิงตง, อี๋หลาน, ฮวาเหลียน, ไถตง, เผิงหู, จินเหมิน, เหลียนเจียง",
}


@pytest.mark.parametrize("lang", NAMES)
def test_every_place_is_found_by_the_name_a_foreign_worker_types(lang):
    found = [referrals.local_office(name) for name in NAMES[lang].split(", ")]
    assert found == [referrals.local_office(city) for city in CITIES]


@pytest.mark.parametrize("typed, city", [
    (" TAIPEI ", "臺北市"), ("ＴＡＩＰＥＩ", "臺北市"), ("taipei city", "臺北市"), ("dai bac", "臺北市"), ("TP. Đài Bắc", "臺北市"),
    ("New Taipei City", "新北市"), ("taipei baru", "新北市"), ("Tân Trúc (huyện)", "新竹縣"), ("chiayi county", "嘉義縣"),
])
def test_capitals_accents_and_the_word_for_city_do_not_matter(typed, city):
    assert referrals.local_office(typed) == referrals.local_office(city)


@pytest.mark.parametrize("typed", [
    "", "火星市", "新竹", "嘉義", "Hsinchu", "Chiayi", "Tân Trúc", "Gia Nghĩa", "ซินจู๋", "เจียอี้", "Taipei County", "Hanoi",
])
def test_a_place_that_is_unknown_or_ambiguous_gets_the_national_list(typed):
    # 新竹 and 嘉義 are each both a city and a county with different offices, so the worker must say which.
    assert referrals.local_office(typed) is None
    names = [r["name"] for r in referrals.for_city("zh-TW", typed)]
    assert names[1] == "各縣市勞工局"


def test_kaohsiung_keeps_the_number_the_report_already_gives():
    assert referrals.local_office("高雄市").phone == "(07)812-4613"


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("city", CITIES)
def test_the_help_list_names_the_office_and_its_phone_in_every_language(lang, city):
    entries = referrals.for_city(lang, city)
    office = referrals.local_office(city)
    assert len(entries) == 3
    local = entries[1]
    assert office.name in local["name"]
    assert office.phone in local["detail"]
    assert local["phone"] == office.phone and local["url"] == office.url
    assert not any("{" in e["name"] + e["detail"] for e in entries)


def test_every_office_says_where_its_number_was_read():
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    assert sorted(r["city"] for r in rows) == sorted(CITIES)
    for row in rows:
        assert set(row) == {"city", "name", "phone", "address", "url", "source", "checked"}
        assert row["source"].startswith("https://") and re.search(r"\.gov\.(tw|taipei)/", row["source"])
        assert re.match(r"^2026-12-\d{2}$", row["checked"])
        assert row["address"].startswith(row["city"][:2]) or row["address"].startswith(row["city"][:2].replace("臺", "台"))
