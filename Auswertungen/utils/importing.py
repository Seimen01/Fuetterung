import pdfplumber
import pandas as pd
import glob
import os
import re
from datetime import datetime
import numpy as np

# ==========================
# Hilfsfunktionen
# ==========================
def normalize_cell(x):
    if isinstance(x, list):
        return x[0] if x else np.nan
    elif x == '':
        return np.nan
    else:
        return x

def parse_pdf(file_path):
    """Extrahiert die Tageswerte aus einer PDF und gibt einen DataFrame zurück"""
    
    table_settings = {
        "vertical_strategy": "text",
        "horizontal_strategy": "lines",  # wichtig für Spalten ohne Linien
        "text_x_tolerance": 1,          # kleiner Wert, trennt Einzelzeichen
        "text_y_tolerance": 0.5,
        "snap_tolerance": 2,
        "join_tolerance": 1,            # kleiner Wert → Textobjekte nicht zusammenfügen
    }

    header = [
        "Tag",
        "Milch kg",
        "Temp",
        "Fett %",
        "Eiw %",
        "Laktose",
        "Keimzahl",
        "Zellzahl",
        "Gefrierpunkt",
        "Harnstoff",
    ]

    col_crops = [[50, 120],
                [120, 180],
                [275, 310],
                [310, 350],
                [360, 405],
                [410, 460],
                [520, 570],
                [560, 610],
                [610, 670],
                [670, 720]]

    # Jahr und Monat direkt aus dem Dateinamen parsen
    base = os.path.basename(file_path)
    try:
        _, year, month = base.replace(".pdf","").split("-")
        month = int(month)
        year = int(year)
    except:
        year, month = 1900, 1  # Fallback

    with pdfplumber.open(file_path) as pdf:
        page = pdf.pages[0]
        df = pd.DataFrame()

        for i, col_name in enumerate(header):
            left, right = col_crops[i]
            cropped_page = page.crop((left, 220, right, page.height-130))
            col = cropped_page.extract_table(table_settings)

            if len(col) < len(df):
                # Spalte ist kürzer als DataFrame, mit None auffüllen
                col += [[""]] * (len(df) - len(col))

            df[col_name] = col

        # Letzte Zeile separat auslesen
        for i, col_name in enumerate(header):
            left, right = col_crops[i]
            # Crop nur auf letzte Zeile (z.B. letzte 20 Punkte unter der letzten Zeile)
            cropped_last = page.crop((left, page.height-165, right, page.height-130))
            last_col = cropped_last.extract_text()

            df.at[len(df)-1, col_name] = last_col.strip()


        for col in df.columns:
            df[col] = df[col].apply(normalize_cell)

        # Optional: alle leeren Zeilen (außer Tag) entfernen
        df = df.dropna(how="all", subset=df.columns[1:])


        for col in df.columns:
            df[col] = pd.to_numeric(df[col].astype(str).str.replace(',', '.'), errors='coerce')


    # Datum aus Tag + Jahr/Monat vom Dateinamen
    def make_date(tag):
        try:
            t = int(tag)
            return pd.Timestamp(year=year, month=month, day=t)
        except:
            return pd.NaT  # ungültige Tage als NaT markieren

    df["Datum"] = df["Tag"].apply(make_date)

    # Spalten Tag, Uhrzeit, Tour löschen
    df = df.drop(columns=["Tag"], errors="ignore")

    # Leere Zeile löschen
    df = df.dropna(how="all", subset=df.columns.difference(["Datum"]))

    # FEQ berechnen
    df["FEQ"] = df["Fett %"] / df["Eiw %"]

    return df

def load_milchergebnisse(folder_path, csv_file):
    """Lädt Milchergebnisse aus PDFs in einem Ordner und speichert sie in einer CSV-Datei.
    Bereits vorhandene Daten in der CSV werden berücksichtigt und nur neue PDFs werden eingelesen.
    Bestehende Monatsdaten werden überschrieben.
    """

    # ==========================
    # Vorhandene CSV einlesen
    # ==========================

    # CSV einlesen / Datumsspalte konvertieren
    if os.path.exists(csv_file):
        df_existing = pd.read_csv(csv_file)

        # Datumsspalte erzwingen
        df_existing["Datum"] = pd.to_datetime(df_existing["Datum"], errors="coerce")
        df_existing = df_existing.dropna(subset=["Datum"])  # alle ungültigen Werte entfernen
        last_date = df_existing["Datum"].max()
        print(f"Vorhandene CSV gefunden, letztes Datum: {last_date}")
    else:
        df_existing = pd.DataFrame()
        last_date = None
        print("Keine vorhandene CSV, alle PDFs werden eingelesen")


    # ==========================
    # PDF-Dateien filtern
    # ==========================
    pdf_files = sorted(glob.glob(os.path.join(folder_path, "*.pdf")))
    pdf_files_to_read = []

    for pdf_file in pdf_files:
        base = os.path.basename(pdf_file)
        try:
            _, year_str, month_str = base.replace(".pdf", "").split("-")
            year = int(year_str)
            month = int(month_str)

            if last_date is None or (year > last_date.year) or (year == last_date.year and month >= last_date.month):
                pdf_files_to_read.append(pdf_file)
        except Exception as e:
            print(f"Fehler beim Parsen von {pdf_file}: {e}")

    # ==========================
    # PDFs einlesen und Monatsdaten überschreiben
    # ==========================
    for pdf_file in pdf_files_to_read:
        try:
            base = os.path.basename(pdf_file)
            _, year_str, month_str = base.replace(".pdf","").split("-")
            year = int(year_str)
            month = int(month_str)

            df_parsed = parse_pdf(pdf_file)  # deine bestehende Funktion

            if not df_existing.empty:
                # Zeilen mit Datum aus dem gleichen Monat/Jahr entfernen
                month_start = pd.Timestamp(year=year, month=month, day=1)
                month_end = month_start + pd.offsets.MonthEnd(0)
                df_existing = df_existing[~df_existing["Datum"].between(month_start, month_end)]

            df_existing = pd.concat([df_existing, df_parsed], ignore_index=True)
            print(f"{os.path.basename(pdf_file)} verarbeitet, {len(df_parsed)} Zeilen")

        except Exception as e:
            print(f"Fehler bei {pdf_file}: {e}")

    # ==========================
    # CSV speichern
    # ==========================
    if not df_existing.empty:
        df_existing.to_csv(csv_file, index=False)
        print(f"CSV gespeichert: {csv_file}, Gesamtzeilen: {len(df_existing)}")
    else:
        print("Keine neuen PDFs zum Einlesen.")

    df_existing["Name"] = "milchprobe"

    return df_existing

def load_probeergebnisse(ordner):
    """Lädt alle Probeergebnisse aus CSV-Dateien in einem Ordner.
    Fügt Mittelwert-Zeilen pro Datum hinzu.
    Liest zusätzlich milchproben.csv ein und fügt diese Daten hinzu.
    """
    # ===============================
    # Alle CSV-Dateien im Ordner einlesen
    # ===============================

    dfs = []
    # Liste der Spalten, die Zahlen enthalten (kann angepasst werden)
    num_cols = [
        "Milch kg", "Fett %", "Eiw %", "Harnstoff", "Laktose",
        "FEQ", "ECM", "Zellzahl", "Laktationstag", "Laktation"
    ]

    for file in glob.glob(ordner):

        # Nur Dateiname für Regex nutzen
        filename = os.path.basename(file)
        
        # Datum aus Dateiname extrahieren
        match = re.search(r"(\d{2}\.\d{2}\.\d{4})", filename)
        datum = datetime.strptime(match.group(1), "%d.%m.%Y") if match else None

        # CSV einlesen
        try:
            df = pd.read_csv(
                file,
                sep=';',
                decimal=",",
                quotechar='"',
                encoding='cp1252'
            )
        except UnicodeDecodeError:
            df = pd.read_csv(file, sep=';', decimal=",", quotechar='"', encoding='latin1')

        # Spalten umbenennen
        df = df.rename(columns={
            "Harn-stoff": "Harnstoff",
            "Lak-tose": "Laktose",
            "ZZ": "Zellzahl",
            "Lakt. Tage": "Laktationstag",
            "Lakt. Zahl": "Laktation"
        })

        # Datum hinzufügen
        df["Datum"] = datum

        # Leerzeilen rausfiltern
        df = df[df["Name"].notna() & (df["Name"].str.strip() != "")]

        # Whitespace entfernen
        str_cols = df.select_dtypes(include='object').columns
        for col in str_cols:
            df[col] = df[col].str.strip()

        # Zahlenspalten bereinigen
        for col in num_cols:
            if col in df.columns:
                df[col] = df[col].astype(str).str.replace(",", ".", regex=False)
                df[col] = pd.to_numeric(df[col], errors='coerce')

        dfs.append(df)


    # ===============================
    # Alles zusammenführen
    # ===============================
    if dfs:
        data = pd.concat(dfs, ignore_index=True)

        # --- Mittelwert pro Datum berechnen ---
        mean_rows = []
        for datum, df_day in data.groupby("Datum"):
            mean_row = {"Datum": datum, "Name": "Mittelwert"}
            for col in num_cols:
                if col in df_day.columns:
                    mean_row[col] = df_day[col].mean()
            mean_rows.append(mean_row)

        df_means = pd.DataFrame(mean_rows)
        data = pd.concat([data, df_means], ignore_index=True)

        return data


    else:
        print("Keine CSV-Dateien gefunden oder alle DataFrames leer.")
        return None