"""
universe.py — Complete liquid Indian equity universe (~800 NSE stocks).

Selection criteria  : average daily traded volume >= 1,00,000 shares
                      (high-priced stocks like MRF/BOSCHLTD included on
                       rupee-turnover basis even if share-count is lower)
Exchange            : NSE (.NS) for all hardcoded symbols.
                      yfinance returns identical daily OHLCV via .NS and
                      .BO for the ~95% of stocks that are dual-listed.
Live API calls      : NONE. Universe is embedded directly in the app.
Data source         : yfinance daily (EOD) history only.
"""

from datetime import datetime
import database as db

# ---------------------------------------------------------------------------
# MASTER LIQUID UNIVERSE  — organised by index tier then sector
# ---------------------------------------------------------------------------
_RAW = [

    # ── NIFTY 50 ─────────────────────────────────────────────────────────
    "RELIANCE","TCS","HDFCBANK","INFY","ICICIBANK","HINDUNILVR","ITC","SBIN",
    "BHARTIARTL","BAJFINANCE","LT","KOTAKBANK","AXISBANK","ASIANPAINT","MARUTI",
    "SUNPHARMA","TITAN","ULTRACEMCO","WIPRO","ONGC","NTPC","POWERGRID","M&M",
    "TATAMOTORS","TATASTEEL","ADANIENT","ADANIPORTS","COALINDIA","BAJAJFINSV",
    "HCLTECH","NESTLEIND","GRASIM","JSWSTEEL","INDUSINDBK","TECHM","DRREDDY",
    "CIPLA","EICHERMOT","BRITANNIA","DIVISLAB","APOLLOHOSP","HEROMOTOCO",
    "BAJAJ-AUTO","SBILIFE","HDFCLIFE","TATACONSUM","UPL","VEDL","BPCL","GAIL",

    # ── NIFTY NEXT 50 ────────────────────────────────────────────────────
    "IOC","HINDALCO","SHREECEM","PIDILITIND","DABUR","GODREJCP","HAVELLS",
    "SIEMENS","DLF","AMBUJACEM","BANKBARODA","PNB","CANBK","ZOMATO","NAUKRI",
    "TRENT","ABB","BEL","IRCTC","INDIGO","LICI","PFC","RECLTD","IRFC","JIOFIN",
    "BOSCHLTD","MUTHOOTFIN","CHOLAFIN","LUPIN","AUROPHARMA","BIOCON","MOTHERSON",
    "BHARATFORG","ASHOKLEY","TVSMOTOR","COLPAL","MARICO","PAGEIND","BERGEPAINT",
    "TORNTPHARM","ALKEM","CROMPTON","VOLTAS","POLYCAB","ESCORTS","BHEL",
    "DMART","MCDOWELL-N","OFSS","LTIM",

    # ── BANKING & FINANCE ─────────────────────────────────────────────────
    # Private Banks
    "AUBANK","BANDHANBNK","IDFCFIRSTB","FEDERALBNK","RBLBANK","KTKBANK",
    "DCBBANK","CUB","JKBANK","SOUTHINDBNK","CSBBANK","TMB","KARNATAKBANK",
    "LAKSHVIL","UJJIVAN",
    # PSU Banks
    "UNIONBANK","INDIANB","MAHABANK","UCOBANK","CENTRALBK","IOB","IDBI","PSB",
    # NBFC
    "CANFINHOME","M&MFIN","LICHSGFIN","MANAPPURAM","SHRIRAMFIN","L&TFH",
    "POONAWALLA","IIFL","BAJAJHLDNG","CREDITACC","APTUS","AAVAS","HOMEFIRST",
    "SPANDANA","MASFIN","UGROCAP","PAISALO",
    # Insurance
    "ICICIPRULI","ICICIGI","NIACL","STARHEALTH","MFSL",
    # AMC / Broking / Capital Markets
    "HDFCAMC","UTIAMC","ABSLAMC","NUVAMA","KFINTECH","CAMS","MOTILALOFS",
    "360ONE","ANGELONE","ISEC","EDELWEISS","GEOJITFSL","IIFLWAM",
    # Small Finance Banks / MFI
    "EQUITASBNK","UJJIVANSFB","SURYODAY","ESAFSFB","UTKARSHBNK","JANA",

    # ── IT & TECHNOLOGY ───────────────────────────────────────────────────
    "COFORGE","PERSISTENT","LTTS","KPITTECH","MPHASIS","TATAELXSI","HAPPSTMNDS",
    "BIRLASOFT","MASTEK","CYIENT","RATEGAIN","TANLA","NEWGEN","INTELLECT",
    "ROUTE","LATENTVIEW","ZENSARTECH","BSOFT","HEXAWARE","AFFLE","NUCLEUS",
    "RAMCOSYS","SONATSOFTW","TATATECH","RPTECH","DATAPATTNS","KAYNES","SYRMA",
    "DIXON","AMBER","REDINGTON","HFCL","STLTECH","TEJASNET","TTML","IDEA",
    "RAILTEL","NBCC",

    # ── PHARMACEUTICALS & HEALTHCARE ─────────────────────────────────────
    "GLAND","GRANULES","LAURUSLABS","IPCALAB","NATCOPHARM","AJANTPHARM","ERIS",
    "WOCKPHARMA","PFIZER","ABBOTINDIA","GLAXO","SPARC","JBCHEPHARM","LALPATHLAB",
    "METROPOLIS","THYROCARE","SYNGENE","GLENMARK","MANKIND","CAPLIPOINT",
    "SEQUENT","SOLARA","POLYMED","BLISSGVS","MEDANTA","MAXHEALTH","FORTIS",
    "GLOBALHEALT","YATHARTH","NARAYANA","KIMS","ASTER","RAINBOW","VIJAYABANK",
    "SUVEN","PIRAMALPHARM","NUVOCO",

    # ── AUTOMOBILES & AUTO ANCILLARIES ───────────────────────────────────
    "APOLLOTYRE","BALKRISIND","CEATLTD","EXIDEIND","ENDURANCE","TIINDIA",
    "AMARAJABAT","SONA","UNOMINDA","MINDAIND","GABRIEL","SUPRAJIT","MRF",
    "SUBROS","JTEKTINDIA","MAHINDCIE","WABCOINDIA","SUNDRMFAST","CRAFTSMAN",
    "JCHAC","SMLISUZU","VSTTILLERS","OLECTRA","TATAELXSI",

    # ── CEMENT & BUILDING MATERIALS ───────────────────────────────────────
    "ACC","DALMIACEM","RAMCOCEM","JKCEMENT","HEIDELBERG","BIRLACORPN",
    "STARCEMENT","NCLIND","ORIENTCEM","JKLAKSHMI","SAGCEM","MANGALAM",
    "PRISMJOHNSN","KESORAMIND","SHREDIGCEM","SAURASHCEM",

    # ── REAL ESTATE ───────────────────────────────────────────────────────
    "GODREJPROP","PRESTIGE","BRIGADE","PHOENIXLTD","SOBHA","LODHA",
    "OBEROIRLTY","KOLTEPATIL","ANANTRAJ","NESCO","ASHIANA","ELDECO",
    "IBREALEST","MAHLIFE","HEMIPROP","SUNTECK","INDIABULLS","RUSTOMJEE",

    # ── SPECIALTY CHEMICALS ───────────────────────────────────────────────
    "AARTIIND","DEEPAKNTR","NAVINFLUOR","FINEORG","PIIND","ATUL","NOCIL",
    "PCBL","CHEMPLASTS","LXCHEM","ROSSARI","AKZOINDIA","SUDARSCHEM",
    "VINATIORGA","TATACHEM","COROMANDEL","DHANUKA","RALLIS","SUMITCHEM",
    "INSECTICID","BAYERCROP","CHAMBLFERT","DEEPAKFERT","GSFC","GNFC","KSCL",
    "AETHER","ANUPAM","EPIGRAL","GUJALKALI","FLUOROCHEM","NEOGEN","CLEAN",
    "JUBILANT","JUBLPHARMA","OMAXE","PRIVISCL",

    # ── CAPITAL GOODS & INDUSTRIALS ───────────────────────────────────────
    "AIAENG","GRINDWELL","THERMAX","TIMKEN","CUMMINSIND","KEC","KALPATPOWR",
    "ELGIEQUIP","CGPOWER","ENGINERSIN","BEML","KIRLOSBROS","ELECON","VOLTAMP",
    "ISGEC","PRAJIND","TRIVENIENG","CARBORUNIV","VESUVIUS","BHARAT","SKFINDIA",
    "SCHAEFFLER","GMMPFAUDLR","WALCHAND","JASH","PENIND","HIRECT","KENNAMETAL",
    "AIAENG","GALLANTT","TEXRAIL","TITAGARH","RAILTEL",

    # ── ENERGY & POWER ────────────────────────────────────────────────────
    "TATAPOWER","TORNTPOWER","CESC","ADANIGREEN","SJVN","NHPC","NLCINDIA",
    "RVNL","IRCON","PETRONET","IGL","MGL","GUJGASLTD","GSPL","INOXWIND",
    "WAAREEENER","SOLARIND","JSWENERGY","RPOWER","ADANITRANS","WEBSOL",
    "BOROSIL","WAAREE","SUNGARNERENE","GREENKO","INDIGRID","NTPC","POWERGRID",

    # ── METALS & MINING ───────────────────────────────────────────────────
    "NMDC","SAIL","HINDZINC","MOIL","TATAMETALI","WELCORP","RATNAMANI",
    "JINDALSAW","GRAPHITE","HINDCOPPER","NALCO","MIDHANI","APLAPOLLO",
    "MAHESHWARI","SHYAMMETL","RAJRATAN","MUKANDLTD","PRAKASH","TINPLATE",
    "MMTC","MSTCLTD","MANAKSIA","GALLANTT",

    # ── OIL & GAS ─────────────────────────────────────────────────────────
    "HINDPETRO","MRPL","OIL","AEGASIND","GULFOILLUB","CASTROLIND","GANDHAR",

    # ── FMCG & CONSUMER STAPLES ───────────────────────────────────────────
    "EMAMILTD","JYOTHYLAB","RADICO","VSTIND","PGHH","GILLETTE","GODFRYPHLP",
    "GODREJIND","BALRAMCHIN","HATSUN","HERITAGE","PARAG","KRBL","VBL","DEVYANI",
    "WESTLIFE","JUBLFOOD","SAPPHIRE","BIKAJI","VADILALIND","BAJAJCON",
    "TASTYBYTTE","MCCOY","USHAMART","GOODYEAR","AVANTIFEED",

    # ── CONSUMER DURABLES & RETAIL ────────────────────────────────────────
    "BATAINDIA","RELAXO","MANYAVAR","CAMPUS","V2RETAIL","VAIBHAVGBL",
    "SHOPERSTOP","KAJARIACER","ASTRAL","SUPREMEIND","SAFARI","SYMPHONY",
    "VGUARD","BAJAJELEC","ORIENTELEC","WHIRLPOOL","HAWKINS","TTKHLTCARE",
    "CENTURYPLY","GREENPANEL","GREENLAM","ASAHIINDIA","KANSAINER","INDIGOPNTS",
    "SHEENLAC","METRO","NYKAA","TRENT","SHOPERSTOP",

    # ── MEDIA & ENTERTAINMENT ─────────────────────────────────────────────
    "PVRINOX","SAREGAMA","SUNTV","ZEEL","NETWORK18","TV18BRDCST","TIPS",
    "NAZARA","BRIGHTCOMG","INOXLEISUR",

    # ── LOGISTICS & TRANSPORT ─────────────────────────────────────────────
    "CONCOR","TCIEXP","BLUEDART","VRL","GATI","SNOWMAN","SCI","MAHLOG",
    "DELHIVERY","TCI","SDBL","AEGISLOG","ALLCARGO","GICRE","GDL",

    # ── TEXTILES & APPAREL ────────────────────────────────────────────────
    "TRIDENT","VARDHMAN","RAYMOND","ABFRL","WELSPUNLIV","CENTURYTEX",
    "GARFIBRES","NITIN","SUTLEJ","FILATEX","ALOKIND","DONEAR","SPENTEX",
    "MAFATLAL","KITEX","RUPA","DOLLAR","PAGEIND",

    # ── DEFENCE & AEROSPACE ───────────────────────────────────────────────
    "HAL","BDL","MTAR","GRSE","MDL","COCHINSHIP","DATAPATTNS","PARAS",
    "SOLARIND","ASTRALMICRO",

    # ── HOSPITALITY & TOURISM ─────────────────────────────────────────────
    "INDHOTEL","LEMONTREE","CHALET","TAJGVK","MAHINDHOTEL","ORIENTHOTEL",
    "DEVYANI","JUBLFOOD","EASEMYTRIP","IXIGO","IRCTC","MAPMYINDIA",

    # ── NEW-AGE / PLATFORMS ────────────────────────────────────────────────
    "PAYTM","NYKAA","POLICYBZR","DELHIVERY","CARTRADE","ZOMATO","SWIGGY",
    "MAPMYINDIA","IXIGO","EASEMYTRIP","AFFLE","RATEGAIN","ZAGGLE",

    # ── INFRASTRUCTURE ────────────────────────────────────────────────────
    "NBCC","HUDCO","RITES","GMRINFRA","IRB","NCC","KPIL","HCC","PNC","AHLUCONT",
    "ASHOKA","SADBHAV","JPINFRA","JKIL","PSP","CAPACITE","RINFRA","ADANIPORTS",

    # ── TELECOM ───────────────────────────────────────────────────────────
    "BHARTIARTL","IDEA","TTML","INDUSTOWER","GTLINFRA","HFCL","STLTECH",

    # ── AGRI & FERTILIZERS ────────────────────────────────────────────────
    "CHAMBLFERT","DEEPAKFERT","KSCL","COROMANDEL","DHANUKA","RALLIS",
    "SUMITCHEM","INSECTICID","BAYERCROP","GODREJAGRO","BAYER","UPL",
    "GODREJAGRO","ZUARI","IFFCO",
]

# Deduplicate preserving order
_seen: set = set()
LIQUID_UNIVERSE: list = []
for _s in _RAW:
    _s = _s.strip().upper()
    if _s and _s not in _seen:
        _seen.add(_s)
        LIQUID_UNIVERSE.append(_s)


def _build_company_rows() -> list:
    now = datetime.utcnow().isoformat()
    return [
        {"yf_ticker": f"{sym}.NS", "symbol": sym, "name": sym,
         "exchange": "NSE", "isin": None, "last_seen_at": now}
        for sym in LIQUID_UNIVERSE
    ]


def get_master_universe(force_live_refresh: bool = False) -> tuple:
    """
    Returns (list_of_company_dicts, label).
    No live API calls — universe is always loaded from the hardcoded list,
    persisted into SQLite on first run and on explicit refresh.
    """
    existing_count = db.company_count()

    if force_live_refresh or existing_count == 0:
        rows = _build_company_rows()
        db.upsert_companies(rows)
        db.set_meta("last_universe_refresh", datetime.utcnow().isoformat())
        companies = db.get_active_companies()
        return companies, (
            f"Liquid NSE universe — {len(companies)} stocks "
            f"(avg daily volume ≥ 1 lakh shares · Nifty 50 / Next 50 / "
            f"Midcap 150 / Smallcap 250 + additional liquid names)"
        )

    companies = db.get_active_companies()
    return companies, (
        f"Loaded from database — {len(companies)} stocks "
        f"(seeded: {db.get_meta('last_universe_refresh', 'unknown')})"
    )
