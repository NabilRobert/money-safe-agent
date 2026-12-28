"""What the fictional suppliers sell, where they are, and what their companies are called.

Data only. Item prices are whole thousands of rupiah, as business-to-business price lists
usually are. Region codes are Kemendagri kabupaten/kota codes from the public
cahyadsn/wilayah data (MIT), checked on the date in 08-decisions, D27.
"""

from dataclasses import dataclass

from app.tax import SupplyKind


@dataclass(frozen=True)
class Item:
    """Something a supplier sells, with the range its unit price is drawn from."""

    description: str
    unit: str
    kind: SupplyKind
    lowest_price: int
    highest_price: int


@dataclass(frozen=True)
class City:
    """A city a supplier is in, with its Kemendagri region code."""

    name: str
    region_code: str


# Item(description, unit, kind, lowest_price, highest_price), one row per item.
ITEMS = [
    Item("Kertas HVS A4 80 gsm", "rim", "goods", 45_000, 65_000),
    Item("Tinta printer hitam", "botol", "goods", 85_000, 160_000),
    Item("Kabel NYM 3x2,5 mm", "roll", "goods", 900_000, 1_400_000),
    Item("Semen Portland 50 kg", "sak", "goods", 62_000, 78_000),
    Item("Besi beton ulir 13 mm", "batang", "goods", 95_000, 130_000),
    Item("Cat tembok 25 kg", "pail", "goods", 650_000, 1_200_000),
    Item("Kursi kantor ergonomis", "unit", "goods", 1_250_000, 3_900_000),
    Item("Meja kerja 120 cm", "unit", "goods", 1_100_000, 2_800_000),
    Item("Laptop 14 inci", "unit", "goods", 7_500_000, 16_000_000),
    Item("Monitor 24 inci", "unit", "goods", 1_600_000, 3_200_000),
    Item("Air mineral galon 19 L", "galon", "goods", 18_000, 25_000),
    Item("Karton box 40x30x30", "pcs", "goods", 6_000, 11_000),
    Item("Palet kayu", "pcs", "goods", 85_000, 175_000),
    Item("Sarung tangan nitril", "box", "goods", 55_000, 95_000),
    Item("Oli mesin 20 L", "pail", "goods", 1_350_000, 2_100_000),
    Item("Jasa servis AC", "unit", "service", 150_000, 350_000),
    Item("Jasa kebersihan kantor", "bulan", "service", 4_500_000, 12_000_000),
    Item("Jasa keamanan (satpam)", "bulan", "service", 5_000_000, 9_500_000),
    Item("Sewa kendaraan operasional", "bulan", "service", 6_500_000, 14_000_000),
    Item("Jasa pengiriman barang", "trip", "service", 350_000, 2_500_000),
    Item("Jasa konsultan pajak", "paket", "service", 7_500_000, 25_000_000),
    Item("Jasa perawatan jaringan", "bulan", "service", 2_500_000, 8_000_000),
    Item("Jasa desain grafis", "paket", "service", 1_500_000, 6_000_000),
    Item("Jasa instalasi listrik", "titik", "service", 175_000, 450_000),
]

# City(name, region_code).
CITIES = [
    City("Jakarta Pusat", "31.71"),
    City("Jakarta Barat", "31.73"),
    City("Jakarta Selatan", "31.74"),
    City("Bandung", "32.73"),
    City("Bekasi", "32.75"),
    City("Depok", "32.76"),
    City("Bogor", "32.71"),
    City("Semarang", "33.74"),
    City("Surakarta", "33.72"),
    City("Yogyakarta", "34.71"),
    City("Surabaya", "35.78"),
    City("Malang", "35.73"),
    City("Tangerang", "36.71"),
    City("Medan", "12.71"),
    City("Palembang", "16.71"),
    City("Denpasar", "51.71"),
    City("Balikpapan", "64.71"),
    City("Makassar", "73.71"),
]

# A supplier name is a legal form, a family or place word, and a trade word:
# "CV Haryanto Teknik", "PT Sinar Abadi Logistik".
NAME_WORDS = [
    "Sinar", "Abadi", "Jaya", "Makmur", "Sentosa", "Mandiri", "Karya", "Mulia",
    "Cahaya", "Berkah", "Prima", "Utama", "Nusantara", "Bintang", "Harapan", "Sejahtera",
]  # fmt: skip
TRADE_WORDS = {
    "goods": ["Teknik", "Niaga", "Supplies", "Elektrik", "Bangunan", "Office", "Trading"],
    "service": ["Solusi", "Servis", "Logistik", "Konsultan", "Kreatif", "Facility"],
}
