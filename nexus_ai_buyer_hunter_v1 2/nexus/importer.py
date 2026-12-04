import pandas as pd

def read_upload(upload):
    name = upload.name.lower()
    if name.endswith(".csv"):
        try:
            return pd.read_csv(upload)
        except UnicodeDecodeError:
            upload.seek(0)
            return pd.read_csv(upload, encoding="latin-1")
    if name.endswith((".xlsx",".xls")):
        return pd.read_excel(upload)
    raise ValueError("Unsupported file type")
