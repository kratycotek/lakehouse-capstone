"""Made-up visits in Google's nested format. Small enough to check every number by hand."""

import datetime as dt

import pyarrow as pa


def _struct(**types):
    return pa.struct(list(types.items()))


TEXT, NUMBER, FLAG = pa.string(), pa.int64(), pa.bool_()
# The types of the source. Without them, a column that is empty in every visit would get none at all.
PRODUCT = _struct(
    productSKU=TEXT, v2ProductName=TEXT, v2ProductCategory=TEXT, productVariant=TEXT, productBrand=TEXT,
    productListName=TEXT, isImpression=FLAG, isClick=FLAG, productPrice=NUMBER, productQuantity=NUMBER,
    productRevenue=NUMBER,
)  # fmt: skip
HIT = _struct(
    hitNumber=NUMBER, time=NUMBER, type=TEXT, isEntrance=FLAG, isExit=FLAG,
    page=_struct(hostname=TEXT, pagePath=TEXT, pageTitle=TEXT),
    eCommerceAction=_struct(action_type=TEXT),
    eventInfo=_struct(eventCategory=TEXT, eventAction=TEXT),
    transaction=_struct(
        transactionId=TEXT, transactionRevenue=NUMBER, transactionTax=NUMBER, transactionShipping=NUMBER
    ),
    product=pa.list_(PRODUCT),
)  # fmt: skip
VISIT = pa.schema(list(_struct(
    date=pa.date32(), fullVisitorId=TEXT, visitId=NUMBER, visitNumber=NUMBER, visitStartTime=NUMBER,
    channelGrouping=TEXT,
    trafficSource=_struct(isTrueDirect=FLAG, source=TEXT, medium=TEXT, campaign=TEXT, keyword=TEXT, adContent=TEXT),
    device=_struct(deviceCategory=TEXT, browser=TEXT, operatingSystem=TEXT),
    geoNetwork=_struct(continent=TEXT, subContinent=TEXT, country=TEXT, region=TEXT, metro=TEXT, city=TEXT),
    customDimensions=pa.list_(_struct(index=NUMBER, value=TEXT)),
    totals=_struct(
        visits=NUMBER, pageviews=NUMBER, hits=NUMBER, timeOnSite=NUMBER, transactions=NUMBER,
        totalTransactionRevenue=NUMBER, bounces=NUMBER, newVisits=NUMBER,
    ),
    hits=pa.list_(HIT),
    _batch_id=TEXT,
)))  # fmt: skip


SUNDAY, MONDAY = (
    dt.date(2016, 11, 6),
    dt.date(2016, 11, 7),
)  # on the Sunday, Los Angeles changed to winter time


def product(
    sku, name, *, price=0, quantity=None, revenue=None, impression=None, category="Home/Apparel/Shirts/"
):
    return {
        "productSKU": sku,
        "v2ProductName": name,
        "v2ProductCategory": category,
        "productVariant": " MD",
        "productBrand": "(not set)",
        "productListName": "Category" if impression else None,
        "isImpression": impression,
        "isClick": None,
        "productPrice": price * 1_000_000,
        "productQuantity": quantity,
        "productRevenue": revenue and int(revenue * 1_000_000),
    }


def hit(number, action="0", *, path="/home", kind="PAGE", products=(), order=None):
    return {
        "hitNumber": number,
        "time": (number - 1) * 60_000,
        "type": kind,
        "isEntrance": True if number == 1 else None,
        "isExit": None,
        "page": {"hostname": "shop.example", "pagePath": path, "pageTitle": "Shop"},
        "eCommerceAction": {"action_type": action},
        "eventInfo": {"eventCategory": None, "eventAction": None},
        "transaction": {
            "transactionId": order and order[0],
            "transactionRevenue": order and int(order[1] * 1_000_000),
            "transactionTax": order and 1_000_000,
            "transactionShipping": None,
        },
        "product": list(products),
    }


def visit(
    day,
    visitor,
    started,
    hits,
    *,
    orders=None,
    revenue=None,
    bounce=False,
    interaction=True,
    channel="Direct",
    device="desktop",
):
    pages = sum(h["type"] == "PAGE" for h in hits)
    return {
        "date": day,
        "fullVisitorId": visitor,
        "visitId": int(started.timestamp()),
        "visitNumber": 1,
        "visitStartTime": int(started.timestamp()),
        "channelGrouping": channel,
        "trafficSource": {
            "isTrueDirect": None,
            "source": "(direct)",
            "medium": "(none)",
            "campaign": "(not set)",
            "keyword": None,
            "adContent": None,
        },
        "device": {"deviceCategory": device, "browser": "Chrome", "operatingSystem": "Linux"},
        "geoNetwork": {
            "continent": "Americas",
            "subContinent": "Northern America",
            "country": "United States",
            "region": "not available in demo dataset",
            "metro": "(not set)",
            "city": "not available in demo dataset",
        },
        "customDimensions": [{"index": 4, "value": "North America"}],
        "totals": {
            "visits": 1 if interaction else None,
            "pageviews": pages,
            "hits": len(hits),
            "timeOnSite": None if bounce else 60,
            "transactions": orders,
            "totalTransactionRevenue": revenue and int(revenue * 1_000_000),
            "bounces": 1 if bounce else None,
            "newVisits": 1,
        },
        "hits": hits,
    }


SHIRT = ("GGOEGAAX0104", "White Shirt")  # the page that is viewed
SHIRT_L = ("GGOEGAAQ010415", "White Shirt")  # the size that is bought
MUG = ("GGOEGDHC0740", "Mug")


def _utc(day, hour):
    return dt.datetime(2016, 11, day, hour, 30, tzinfo=dt.UTC)


SUNDAY_VISITS = [
    # Two orders with one ID. Google repeats the extra $6 in each order, but counts it once in the visit.
    visit(
        SUNDAY,
        "0011",  # a number would lose the zeros
        _utc(6, 18),
        [
            hit(1, products=[product(*SHIRT, impression=True), product(*MUG, impression=True)]),
            hit(2, "2", path="/shirt/quickview", products=[product(*SHIRT, price=30)]),
            hit(3, "3", kind="EVENT", products=[product(*SHIRT_L, price=30, quantity=1)]),
            hit(
                4,
                "5",
                path="/basket.html",
                products=[product(*SHIRT_L, price=30, quantity=1, category="Apparel")],
            ),
            hit(
                5,
                "6",
                path="/done",
                order=("ORD1", 36),
                products=[product(*SHIRT_L, price=30, quantity=1, revenue=36, category="Apparel")],
            ),
            hit(
                6,
                "6",
                path="/done",
                order=("ORD1", 26),
                products=[product(*MUG, price=10, quantity=2, revenue=26, category="Drinkware")],
            ),
            hit(
                7, "6", path="/done", products=[product(*MUG, price=10, quantity=2, category="Drinkware")]
            ),  # reloaded
        ],
        orders=2,
        revenue=56,
        channel="Referral",
    ),
    # Saw a full product page only, which Google doesn't record as a view (decision 19)
    visit(
        SUNDAY,
        "0012",
        _utc(6, 20),
        [hit(1), hit(2, path="/mug.axd", products=[product(*MUG, impression=True)])],
        device="mobile",
    ),
    visit(SUNDAY, "0013", _utc(6, 21), [hit(1)], bounce=True),
]
_LATE = _utc(7, 7)  # Monday 07:30 UTC is Sunday 23:30 in Los Angeles
SUNDAY_VISITS.append(visit(SUNDAY, "0014", _LATE, [hit(1), hit(2)]))
# The same visit goes on after midnight. Google repeats its ID under the next date.
MONDAY_VISITS = [
    visit(MONDAY, "0014", _LATE, [hit(1)], bounce=True),
    # Google doesn't count a visit without interaction, whatever it contains.
    visit(MONDAY, "0015", _utc(7, 20), [hit(1, "3", kind="EVENT")], interaction=False, bounce=True),
]


def order(day, number, amount, on_the_line):
    """A visit that buys one shirt. The amount on its product line can differ from the order."""
    line = product(*SHIRT_L, price=30, quantity=1, revenue=on_the_line)
    return visit(
        day,
        number,
        dt.datetime.combine(day, dt.time(18), tzinfo=dt.UTC),
        [hit(1, "6", path="/done", order=(number, amount), products=[line])],
        orders=1,
        revenue=amount,
    )


def bronze(visits, batch):
    return pa.Table.from_pylist([{**row, "_batch_id": batch} for row in visits], schema=VISIT)
