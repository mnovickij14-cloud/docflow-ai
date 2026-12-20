import io
from decimal import Decimal
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

def excel(docs):
    book = Workbook()
    summary = book.active
    summary.title = "Документи"
    items = book.create_sheet("Позиції")
    warnings = book.create_sheet("Аудит")
    summary.append(["ID", "Тип", "Постачальник", "Номер", "Дата", "Сума", "Валюта", "Умови", "Режим"])
    items.append(["ID", "Постачальник", "Позиція", "Кількість", "Од.", "Ціна", "Сума (джерело)", "Валюта"])
    warnings.append(["ID", "Постачальник", "Тип перевірки", "Зауваження"])
    for d in docs:
        summary.append([d["id"], d["doc_type"], d["vendor_name"], d["doc_number"], d["doc_date"], Decimal(d["total_amount"]) if d["total_amount"] is not None else None, d["currency"], d["terms"], d["mode"]])
        for item in d["items"]:
            def number(key): return Decimal(item[key]) if item[key] is not None else None
            items.append([d["id"], d["vendor_name"], item["name"], number("quantity"), item["unit"], number("price"), number("total"), d["currency"]])
        for kind, key in [("Математика", "math_warnings"), ("Аналіз", "ai_warnings"), ("Еталонний прайс", "price_warnings")]:
            for w in d.get(key,[]):
                warnings.append([d["id"], d["vendor_name"], kind, w])
    for sheet, widths in [(summary, [24,28,32,20,15,18,12,65,12]), (items,[24,32,36,16,12,18,22,12]), (warnings,[24,32,20,100])]:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for n, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(n)].width = width
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="173D50")
            cell.font = Font(color="FFFFFF", bold=True)
        for row in list(sheet.iter_rows())[1:]:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s" # Untrusted text must never become spreadsheet formulas.
                elif isinstance(cell.value, (Decimal, float, int)):
                    cell.number_format = "#,##0.00##"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if cell.row % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="EDF4F6")
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()
