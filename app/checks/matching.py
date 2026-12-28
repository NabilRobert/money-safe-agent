"""The three-way match: the invoice against the buyer's PO and what was received.

Quantities are matched as well as prices, so an invoice for 100 units when 60 arrived is
caught (case 13). Lines pair up by description, ignoring case and spacing; a real AP
system would pair by item code, which these documents don't carry.
"""

from collections.abc import Sequence

from app.checks.context import CheckContext, OrderedLine, OrderRecord, ReceivedLine
from app.checks.flags import Flag, rupiah
from app.reading.fields import LineFields


def check_three_way_match(context: CheckContext) -> list[Flag]:
    """Flag an invoice whose PO or receipt isn't on record, or whose lines don't match them."""
    if context.order is None:
        return [
            Flag(
                "po_not_found",
                f"No purchase order {context.invoice.po_number} is on record for this supplier.",
            )
        ]
    flags: list[Flag] = []
    if context.received is None:
        flags.append(
            Flag(
                "delivery_not_found",
                f"No receipt {context.invoice.delivery_number} is recorded against PO "
                f"{context.order.number}.",
            )
        )
    flags.extend(line_flags(context, context.order))
    return flags


def line_flags(context: CheckContext, order: OrderRecord) -> list[Flag]:
    """Each invoice line's price against the PO, and each item's quantity against receipts.

    An item can appear on several lines, so quantities are compared per item, summed.
    """
    ordered_prices = highest_price_by_item(order.lines)
    invoiced = quantity_by_item(context.invoice.lines)
    received = quantity_by_item(context.received or [])
    flags: list[Flag] = []
    for line in context.invoice.lines:
        highest = ordered_prices.get(item_key(line.description))
        if highest is None:
            flags.append(Flag("not_on_po", f"'{line.description}' isn't on PO {order.number}."))
        else:
            flags.extend(price_flags(line.description, line.unit_price, highest))
    # The invoice's own wording of each item, for the flag sentence.
    description_by_key = {
        item_key(line.description): line.description for line in context.invoice.lines
    }
    if context.received is not None:
        for key, quantity in invoiced.items():
            flags.extend(quantity_flags(description_by_key[key], quantity, received.get(key, 0)))
    return flags


def price_flags(description: str, invoiced_price: int, ordered_price: int) -> list[Flag]:
    if invoiced_price <= ordered_price:
        return []
    return [
        Flag(
            "price_over_po",
            f"'{description}' is invoiced at {rupiah(invoiced_price)} a unit; the PO says "
            f"{rupiah(ordered_price)}.",
        )
    ]


def quantity_flags(description: str, invoiced: int, received: int) -> list[Flag]:
    if invoiced <= received:
        return []
    return [
        Flag(
            "quantity_over_received",
            f"{invoiced} of '{description}' are invoiced, but {received} were received.",
        )
    ]


def highest_price_by_item(lines: list[OrderedLine]) -> dict[str, int]:
    """Each item's highest unit price on the PO, by `item_key`."""
    prices: dict[str, int] = {}
    for line in lines:
        key = item_key(line.description)
        prices[key] = max(prices.get(key, 0), line.unit_price)
    return prices


def quantity_by_item(lines: Sequence[ReceivedLine | LineFields]) -> dict[str, int]:
    """Each item's quantity summed over its lines, by `item_key`."""
    totals: dict[str, int] = {}
    for line in lines:
        key = item_key(line.description)
        totals[key] = totals.get(key, 0) + line.quantity
    return totals


def item_key(description: str) -> str:
    """The description lower-cased with its spacing collapsed, to pair lines by item."""
    return " ".join(description.lower().split())
