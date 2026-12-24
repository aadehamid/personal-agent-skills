"""How Oracle Fusion Cloud, release 26D, records orders, receipts, invoices and holds, for receipts.py.

The column names and the 15 receiving types are from Oracle's public 26D documentation (SOURCES.md). The files are CSV
extracts with those columns; other columns are passed over. Nothing here connects to Oracle.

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
TABLES = {
    ORDERS: ("LINE_LOCATION_ID", "QUANTITY", "QUANTITY_RECEIVED", "QUANTITY_BILLED", "UOM_CODE"),
    RECEIPTS: ("TRANSACTION_ID", "PARENT_TRANSACTION_ID", "TRANSACTION_TYPE", "TRANSACTION_DATE", "QUANTITY", "UOM_CODE",
               "SOURCE_DOC_QUANTITY", "SOURCE_DOC_UOM_CODE", "PO_LINE_LOCATION_ID"),
    BILLS: ("INVOICE_ID", "LINE_NUMBER", "LINE_TYPE_LOOKUP_CODE", "QUANTITY_INVOICED", "UNIT_MEAS_LOOKUP_CODE",
            "PO_LINE_LOCATION_ID", "RCV_TRANSACTION_ID", "DISCARDED_FLAG", "CANCELLED_FLAG"),
    HOLDS: ("HOLD_ID", "INVOICE_ID", "LINE_LOCATION_ID", "HOLD_LOOKUP_CODE", "HOLD_DATE", "RELEASE_LOOKUP_CODE"),
    COMPLETE: ("PO_LINE_LOCATION_ID", "RECEIPTS_COMPLETE_TO"),   # not Oracle's: who made the extract says it
}
REQUIRED = (ORDERS, RECEIPTS, BILLS, HOLDS)   # without the holds, "no hold on record" would say nothing
EFFECT = {"RECEIVE": 1, "MATCH": 1, "RETURN TO VENDOR": -1, "CORRECT": "correct",
          "ACCEPT": 0, "REJECT": 0, "DELIVER": 0, "TRANSFER": 0, "RETURN TO RECEIVING": 0, "RETURN TO CUSTOMER": None,
          "RETURN TO ORGANIZATION": None, "CANCEL": None, "RECEIPT ADVICE": None, "SHIP": None, "UNORDERED": None}


def flag(row, column, problems):
    value = row[column]
    if value not in ("Y", "N", ""):
        problems.append(f"{row.at}: {column} is {value!r}, and not Y or N")
    return value == "Y"


def read(tables, number, day):
    """(the order lines that an invoice line names, the invoice lines that name none). number and day read a column."""
    orders, loose, seen = {}, [], set()
    ids = {}
    for row in tables[ORDERS]:
        ids.setdefault(row["LINE_LOCATION_ID"], []).append(row)
    for row in tables[BILLS]:
        where, key = row["PO_LINE_LOCATION_ID"], (row["INVOICE_ID"], row["LINE_NUMBER"])
        bill = {"invoice": key[0], "line": key[1], "receipt": row["RCV_TRANSACTION_ID"], "unit": row["UNIT_MEAS_LOOKUP_CODE"], "at": row.at}
        if row["LINE_TYPE_LOOKUP_CODE"] != "ITEM" or where not in ids:
            kind = row["LINE_TYPE_LOOKUP_CODE"]
            why = (f"it is a line of type {kind or 'unknown'}, which this check does not compare" if kind != "ITEM" else
                   f"order line {where} is not among the records" if where else "it names no order line")
            loose.append({"invoice": key[0], "line": key[1], "why": why, "source": row.at})
            continue
        order = orders.setdefault(where, {"problems": [], "bills": [], "events": {}, "holds": [], "complete_to": None})
        problems = order["problems"]
        gone = [flag(row, c, problems) for c in ("DISCARDED_FLAG", "CANCELLED_FLAG")]
        bill["live"], bill["quantity"] = not any(gone), number(row, "QUANTITY_INVOICED", [] if any(gone) else problems, blank="a problem")
        if key in seen:
            problems.append(f"{row.at}: this invoice line is there twice")
        if bill["live"] and row.get("CORRECTED_INV_ID"):
            problems.append(f"{row.at}: it corrects another invoice, which this check does not compare")
        seen.add(key)
        order["bills"].append(bill)
    for where, order in orders.items():
        row, problems = ids[where][0], order["problems"]
        if len(ids[where]) > 1:
            problems.append(f"{ORDERS}: order line {where} is there {len(ids[where])} times")
        order |= {"id": where, "unit": row["UOM_CODE"], "at": row.at, "ordered": number(row, "QUANTITY", problems, blank="a problem"),
                  "received": number(row, "QUANTITY_RECEIVED", problems), "billed": number(row, "QUANTITY_BILLED", problems)}
    every = set()
    for row in tables[RECEIPTS]:
        i, order = row["TRANSACTION_ID"], orders.get(row["PO_LINE_LOCATION_ID"])
        twice = i in every
        every.add(i)
        if order is None:
            continue
        problems, kind = order["problems"], row["TRANSACTION_TYPE"]
        if twice or not i:
            problems.append(f"{row.at}: " + (f"receipt record {i} is there twice" if i else "the record has no id"))
        effect, quantity, unit = EFFECT.get(kind), number(row, "QUANTITY", problems, blank="a problem"), row["UOM_CODE"]
        if quantity is not None and quantity < 0 and effect != "correct":
            problems.append(f"{row.at}: a {kind} below zero is not understood")
        if unit != order["unit"] and row["SOURCE_DOC_UOM_CODE"] == order["unit"] and row["SOURCE_DOC_QUANTITY"]:
            quantity, unit = number(row, "SOURCE_DOC_QUANTITY", problems), order["unit"]   # Oracle's own conversion
        order["events"][i] = {"parent": row["PARENT_TRANSACTION_ID"], "effect": effect, "kind": kind, "quantity": quantity,
                              "unit": unit, "date": row["TRANSACTION_DATE"], "at": row.at}
    for row in tables.get(COMPLETE, ()):
        order = orders.get(row["PO_LINE_LOCATION_ID"])
        if order is not None:
            found = day(row, "RECEIPTS_COMPLETE_TO", order["problems"])
            if order["complete_to"] not in (None, found and found.isoformat()):
                order["problems"].append(f"{row.at}: a second date for the same order line")
            order["complete_to"] = found and found.isoformat()
    invoices = {}
    for where, order in orders.items():
        for b in order["bills"]:
            invoices.setdefault(b["invoice"], set()).add(where)
    for row in tables[HOLDS]:
        hold = {"id": row["HOLD_ID"], "invoice": row["INVOICE_ID"], "code": row["HOLD_LOOKUP_CODE"], "date": row["HOLD_DATE"],
                "reason": row.get("HOLD_REASON", ""), "released": bool(row["RELEASE_LOOKUP_CODE"]), "source": row.at}
        # a hold without an order line stands on the whole invoice, so on each of its lines
        for where in ([row["LINE_LOCATION_ID"]] if row["LINE_LOCATION_ID"] else sorted(invoices.get(row["INVOICE_ID"], ()))):
            if where in orders:
                orders[where]["holds"].append(hold | {"on": "this order line" if row["LINE_LOCATION_ID"] else "the whole invoice"})
    return list(orders.values()), loose
