"""How Oracle Fusion Cloud, release 26D, records orders, receipts, invoices and holds, for receipts.py.

The column names and the 15 receiving types are from Oracle's public 26D documentation (SOURCES.md). The files are CSV
extracts with those columns; other columns are passed over. Nothing here connects to Oracle. This file only says what
each row means. receipts.py puts the rows together and decides.

What counts as received: RECEIVE and MATCH, less RETURN TO VENDOR, each with its corrections. ACCEPT, REJECT, DELIVER,
TRANSFER and RETURN TO RECEIVING move goods that are already counted. A return to the supplier writes two
rows; only RETURN TO VENDOR counts, so it is counted once. The other six (CANCEL, RECEIPT ADVICE, SHIP, UNORDERED,
RETURN TO CUSTOMER and RETURN TO ORGANIZATION), like a type that is not listed, give unknown.

Assumption: the QUANTITY of a CORRECT row carries its own sign. Oracle does not say so in the pages read. When the order
line has QUANTITY_RECEIVED, a wrong sign shows as a disagreement, and the answer is unknown.
"""
PRODUCT, RELEASE = "Oracle Fusion Cloud", "26D"
ORDERS, RECEIPTS, BILLS, HOLDS, COMPLETE = ("PO_LINE_LOCATIONS_ALL", "RCV_TRANSACTIONS", "AP_INVOICE_LINES_ALL",
                                            "AP_HOLDS_ALL", "COMPLETENESS")
# The columns that tell which lines this check must not compare are needed too: without them such a line looks ordinary.
TABLES = {
    ORDERS: ("LINE_LOCATION_ID", "QUANTITY", "QUANTITY_RECEIVED", "QUANTITY_BILLED", "UOM_CODE", "MATCHING_BASIS", "CONSIGNED_FLAG"),
    RECEIPTS: ("TRANSACTION_ID", "PARENT_TRANSACTION_ID", "TRANSACTION_TYPE", "TRANSACTION_DATE", "QUANTITY", "UOM_CODE",
               "SOURCE_DOC_QUANTITY", "SOURCE_DOC_UOM_CODE", "PO_LINE_LOCATION_ID", "CONSIGNED_FLAG"),
    BILLS: ("INVOICE_ID", "LINE_NUMBER", "LINE_TYPE_LOOKUP_CODE", "QUANTITY_INVOICED", "UNIT_MEAS_LOOKUP_CODE",
            "PO_LINE_LOCATION_ID", "RCV_TRANSACTION_ID", "DISCARDED_FLAG", "CANCELLED_FLAG", "CORRECTED_INV_ID", "PREPAY_INVOICE_ID"),
    HOLDS: ("HOLD_ID", "INVOICE_ID", "LINE_LOCATION_ID", "HOLD_LOOKUP_CODE", "HOLD_DATE", "RELEASE_LOOKUP_CODE"),
    COMPLETE: ("PO_LINE_LOCATION_ID", "RECEIPTS_COMPLETE_TO"),   # not Oracle's: who made the extract says it
}
REQUIRED = (ORDERS, RECEIPTS, BILLS, HOLDS)   # without the holds, "no hold on record" would say nothing
EFFECT = {"RECEIVE": 1, "MATCH": 1, "RETURN TO VENDOR": -1, "CORRECT": "correct",
          "ACCEPT": 0, "REJECT": 0, "DELIVER": 0, "TRANSFER": 0, "RETURN TO RECEIVING": 0, "RETURN TO CUSTOMER": None,
          "RETURN TO ORGANIZATION": None, "CANCEL": None, "RECEIPT ADVICE": None, "SHIP": None, "UNORDERED": None}


def flag(row, column, doubts):
    if row[column] not in ("Y", "N", ""):
        doubts.append(f"{row.at}: {column} is {row[column]!r}, and not Y or N")
    return row[column] == "Y"


def order(row, number):
    doubts, billing = [], []
    if row["MATCHING_BASIS"] != "QUANTITY":
        doubts.append(f"{row.at}: it is not matched by quantity (MATCHING_BASIS is {row['MATCHING_BASIS'] or 'empty'}), so this check does not compare it")
    if flag(row, "CONSIGNED_FLAG", doubts):
        doubts.append(f"{row.at}: the goods are consigned, which this check does not compare")
    return {"id": row["LINE_LOCATION_ID"], "unit": row["UOM_CODE"], "ordered": number(row, "QUANTITY", doubts, needed=True),
            "received": number(row, "QUANTITY_RECEIVED", doubts), "billed": number(row, "QUANTITY_BILLED", billing),
            "at": row.at, "doubts": doubts, "billing_doubts": billing}


def receipt(row, number, day):
    doubts, amounts = [], []
    if flag(row, "CONSIGNED_FLAG", doubts):
        doubts.append(f"{row.at}: the goods are consigned, which this check does not compare")
    return {"id": row["TRANSACTION_ID"], "parent": row["PARENT_TRANSACTION_ID"], "kind": row["TRANSACTION_TYPE"],
            "effect": EFFECT.get(row["TRANSACTION_TYPE"]), "order": row["PO_LINE_LOCATION_ID"], "date": day(row, "TRANSACTION_DATE", doubts, needed=True),
            "amount": (number(row, "QUANTITY", amounts, needed=True), row["UOM_CODE"]),
            "in_order_unit": (number(row, "SOURCE_DOC_QUANTITY", amounts), row["SOURCE_DOC_UOM_CODE"]),
            "at": row.at, "doubts": doubts, "amount_doubts": amounts}


def bill(row, number):
    doubts, kind = [], row["LINE_TYPE_LOOKUP_CODE"]
    live = not any([flag(row, c, doubts) for c in ("DISCARDED_FLAG", "CANCELLED_FLAG")])
    if live:
        for column, what in (("CORRECTED_INV_ID", "it corrects another invoice"), ("PREPAY_INVOICE_ID", "it applies a prepayment")):
            if row[column]:
                doubts.append(f"{row.at}: {what}, which this check does not compare")
    return {"invoice": row["INVOICE_ID"], "line": row["LINE_NUMBER"], "order": row["PO_LINE_LOCATION_ID"], "receipt": row["RCV_TRANSACTION_ID"],
            "quantity": number(row, "QUANTITY_INVOICED", doubts if live else [], needed=True), "unit": row["UNIT_MEAS_LOOKUP_CODE"], "live": live,
            "other": None if kind == "ITEM" else f"it is a line of type {kind or 'unknown'}, which this check does not compare",
            "at": row.at, "doubts": doubts}


def hold(row):
    return {"id": row["HOLD_ID"], "invoice": row["INVOICE_ID"], "order": row["LINE_LOCATION_ID"], "code": row["HOLD_LOOKUP_CODE"],
            "date": row["HOLD_DATE"], "reason": row.get("HOLD_REASON", ""), "released": bool(row["RELEASE_LOOKUP_CODE"]), "source": row.at}


def complete(row, day):
    doubts = []
    return {"order": row["PO_LINE_LOCATION_ID"], "to": day(row, "RECEIPTS_COMPLETE_TO", doubts), "at": row.at, "doubts": doubts}


def read(tables, number, day):
    """What each row says, table by table. number and day read one column and add to the row's doubts."""
    return {"orders": [order(r, number) for r in tables[ORDERS]], "receipts": [receipt(r, number, day) for r in tables[RECEIPTS]],
            "bills": [bill(r, number) for r in tables[BILLS]], "holds": [hold(r) for r in tables[HOLDS]],
            "complete": [complete(r, day) for r in tables.get(COMPLETE, ())]}
