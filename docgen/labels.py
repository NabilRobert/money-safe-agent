"""The words printed on the documents, in Indonesian and English.

Templates take every label from here, so a pack can be printed in Indonesian, English or
both ("Jatuh Tempo / Due Date"), as real Indonesian documents are. The wording follows
the published templates in 04 (Jurnal, Accurate, Paper.id); no text is copied from them.
"""

from docgen.keys import Language

LABELS: dict[str, tuple[str, str]] = {
    "invoice": ("Faktur Penjualan", "Invoice"),
    "number": ("Nomor", "Number"),
    "date": ("Tanggal", "Date"),
    "due_date": ("Jatuh Tempo", "Due Date"),
    "bill_to": ("Kepada Yth.", "Bill To"),
    "po_reference": ("No. PO", "PO Number"),
    "delivery_reference": ("No. Surat Jalan / BAST", "Delivery Note"),
    "item": ("Barang / Jasa", "Item"),
    "quantity": ("Qty", "Qty"),
    "unit": ("Satuan", "Unit"),
    "unit_price": ("Harga Satuan", "Unit Price"),
    "amount": ("Jumlah", "Amount"),
    "subtotal": ("Subtotal (DPP)", "Subtotal"),
    "ppn": ("PPN", "VAT (PPN)"),
    "down_payment": ("Uang Muka", "Down Payment"),
    "total": ("Total Tagihan", "Total Due"),
    "in_words": ("Terbilang", "In Words"),
    "payment_info": ("Informasi Pembayaran", "Payment Details"),
    "bank": ("Bank", "Bank"),
    "account_number": ("No. Rekening", "Account Number"),
    "account_holder": ("Atas Nama", "Account Holder"),
    "notes": ("Keterangan", "Notes"),
    "terms": ("Termin", "Terms"),
    "days": ("hari", "days"),
    "regards": ("Hormat kami", "Sincerely"),
    "purchase_order": ("Purchase Order", "Purchase Order"),
    "supplier": ("Pemasok", "Supplier"),
    "surat_jalan": ("Surat Jalan", "Delivery Note"),
    "bast": ("Berita Acara Serah Terima", "Handover Record"),
    "received_by": ("Diterima oleh", "Received by"),
    "delivered_by": ("Dikirim oleh", "Delivered by"),
    "credit_note": ("Nota Kredit", "Credit Note"),
    "for_invoice": ("Atas Faktur", "For Invoice"),
    "reason": ("Alasan", "Reason"),
}


def labels_for(language: Language) -> dict[str, str]:
    """Every label in `language`; "both" prints "Indonesian / English" unless they agree."""
    labels: dict[str, str] = {}
    for key, (id_word, en_word) in LABELS.items():
        if language == "id":
            labels[key] = id_word
        elif language == "en":
            labels[key] = en_word
        elif id_word == en_word:
            labels[key] = id_word
        else:
            labels[key] = f"{id_word} / {en_word}"
    return labels
