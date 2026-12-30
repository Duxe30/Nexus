"""User-entered upload rate in decimal MB/s."""
import re

def parse_limit(text):
    raw=str(text).strip().replace('٫','.').replace(',','.').replace('،','.')
    if re.fullmatch(r'(?:\d{1,8}(?:\.\d{1,2})?|\.\d{1,2})',raw):
        value=float(raw)
        if value<=1024:
            return value
    raise ValueError('أدخل رقماً من 0.01 إلى 1024 بمنزلتين عشريتين كحد أقصى، أو اكتب 0 لإلغاء الحد.')

def display_limit(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.')
