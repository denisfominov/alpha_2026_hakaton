KEY_RATE = "key_rate"
FX = "fx"
FOREIGN_TRADE = "foreign_trade"
SANCTIONS = "sanctions"
LABOR = "labor_market"
CONSUMER = "consumer_demand"
INFLATION = "inflation"
REAL_ESTATE = "real_estate"
PUBLIC_PROCUREMENT = "public_procurement"
LOGISTICS = "logistics"
ENERGY_TARIFFS = "energy_tariffs"
EXPORT = "export"
OIL_GAS = "commodities:oil_gas"
METALS = "commodities:metals"
AGRI = "commodities:agri"
GOLD = "commodities:gold"
IT_REGULATION = "it_regulation"
TOURISM = "tourism"
HEALTHCARE = "healthcare_regulation"

MACRO = {
    KEY_RATE: "Bank of Russia key rate and the cost of borrowing",
    FX: "ruble exchange rate",
    FOREIGN_TRADE: "import and export conditions, customs, tariffs and duties",
    SANCTIONS: "sanctions and restrictions on trade, payments and technology",
    LABOR: "labor market, wages and staff shortages",
    CONSUMER: "household demand and consumer spending",
    INFLATION: "inflation and price growth",
    REAL_ESTATE: "real estate market and mortgage lending",
    PUBLIC_PROCUREMENT: "government contracts, tenders and budget spending",
    LOGISTICS: "transport, freight rates and supply chains",
    ENERGY_TARIFFS: "electricity, gas and utility tariffs",
    EXPORT: "export demand and export prices",
    OIL_GAS: "oil and gas prices and production",
    METALS: "metal prices and the metals market",
    AGRI: "agricultural commodity prices and harvests",
    GOLD: "gold price",
    IT_REGULATION: "IT industry regulation and support measures",
    TOURISM: "tourism flows",
    HEALTHCARE: "healthcare regulation and pharmaceutical market",
}


def industry(okved2):
    return f"industry:{okved2}"


def region(name):
    return f"region:{name}"


def country(name):
    return f"country:{name}"


_SECTIONS = [
    (range(1, 4), "Agriculture, forestry and fishing", [AGRI, EXPORT]),
    (range(5, 7), "Mining of coal, oil and gas", [OIL_GAS, EXPORT, SANCTIONS, FX]),
    (range(7, 10), "Mining of metal ores and other minerals", [METALS, EXPORT, SANCTIONS, FX]),
    (range(10, 13), "Food, beverages and tobacco production", [AGRI, CONSUMER, INFLATION]),
    (range(13, 16), "Textiles, apparel and leather", [CONSUMER, FOREIGN_TRADE, FX]),
    (range(16, 19), "Wood, paper and printing", [EXPORT, LOGISTICS]),
    (range(19, 20), "Coke and refined petroleum products", [OIL_GAS, EXPORT, SANCTIONS]),
    (range(20, 23), "Chemicals, pharmaceuticals, rubber and plastics", [OIL_GAS, FOREIGN_TRADE, FX]),
    (range(23, 24), "Other non-metallic mineral products", [REAL_ESTATE, ENERGY_TARIFFS]),
    (range(24, 26), "Metallurgy and fabricated metal products", [METALS, EXPORT, ENERGY_TARIFFS, SANCTIONS]),
    (range(26, 29), "Electronics, electrical equipment and machinery", [FOREIGN_TRADE, FX, SANCTIONS, PUBLIC_PROCUREMENT]),
    (range(29, 31), "Motor vehicles and other transport equipment", [FOREIGN_TRADE, FX, KEY_RATE, CONSUMER]),
    (range(31, 34), "Furniture, other manufacturing and repair", [CONSUMER, FOREIGN_TRADE]),
    (range(35, 36), "Electricity, gas and steam supply", [ENERGY_TARIFFS, OIL_GAS]),
    (range(36, 40), "Water supply, sewerage and waste management", [ENERGY_TARIFFS, PUBLIC_PROCUREMENT]),
    (range(41, 44), "Construction", [KEY_RATE, REAL_ESTATE, PUBLIC_PROCUREMENT, METALS]),
    (range(45, 46), "Motor vehicle trade and repair", [CONSUMER, KEY_RATE, FX, FOREIGN_TRADE]),
    (range(46, 47), "Wholesale trade", [FX, FOREIGN_TRADE, LOGISTICS, INFLATION]),
    (range(47, 48), "Retail trade", [CONSUMER, INFLATION, FX]),
    (range(49, 54), "Transportation and storage", [LOGISTICS, OIL_GAS, FOREIGN_TRADE]),
    (range(55, 57), "Accommodation and food service", [CONSUMER, TOURISM, INFLATION]),
    (range(58, 64), "Information and communication", [IT_REGULATION, FX, SANCTIONS]),
    (range(64, 67), "Financial and insurance activities", [KEY_RATE, FX, GOLD]),
    (range(68, 69), "Real estate activities", [KEY_RATE, REAL_ESTATE]),
    (range(69, 76), "Professional, scientific and technical activities", [PUBLIC_PROCUREMENT, LABOR]),
    (range(77, 83), "Administrative and support services", [CONSUMER, LABOR, TOURISM]),
    (range(84, 85), "Public administration", [PUBLIC_PROCUREMENT]),
    (range(85, 86), "Education", [PUBLIC_PROCUREMENT, LABOR]),
    (range(86, 89), "Health and social work", [HEALTHCARE, PUBLIC_PROCUREMENT, FOREIGN_TRADE]),
    (range(90, 94), "Arts, sports and recreation", [CONSUMER, TOURISM]),
    (range(94, 97), "Other services", [CONSUMER]),
]


def okved2_section(okved2):
    try:
        code = int(okved2)
    except (TypeError, ValueError):
        return None, []
    for codes, label, factors in _SECTIONS:
        if code in codes:
            return label, factors
    return None, []


def sections():
    return [{"okved2": [f"{code:02d}" for code in codes], "label": label, "factors": factors}
            for codes, label, factors in _SECTIONS]
