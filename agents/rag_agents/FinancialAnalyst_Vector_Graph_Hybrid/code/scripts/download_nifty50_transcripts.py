import csv
import datetime
import io
import json
import os
import re
import time
import urllib.parse
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
# !pip install requests beautifulsoup4 pypdf

# EXAMPLE
# • Company Name: Reliance Industries Ltd
# • Ticker : RELIANCE
# • Exact Screener URL: https://www.screener.in/company/RELIANCE/consolidated/
# • Other "Reliance" entries to ignore: RELINFRA, RPOWER, RIIL, RELCHEMQ, RELCAPITAL (none of these are in the Nifty 50).

# Fallback list in case NSE blocks automated CSV requests
FALLBACK_NIFTY_50 = [
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK",
    "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV", "BEL", "BHARTIARTL",
    "BPCL", "BRITANNIA", "CIPLA", "COALINDIA", "DRREDDY",
    "EICHERMOT", "ETERNAL", "GRASIM", "HCLTECH", "HDFCBANK",
    "HDFCLIFE", "HEROMOTOCO", "HINDALCO", "HINDUNILVR", "ICICIBANK",
    "INDUSINDBK", "INFY", "ITC", "JIOFIN", "JSWSTEEL",
    "KOTAKBANK", "LT", "M&M", "MARUTI", "MAXHEALTH",
    "NESTLEIND", "NTPC", "ONGC", "POWERGRID", "RELIANCE",
    "SBILIFE", "SBIN", "SHRIRAMFIN", "SUNPHARMA", "TATACONSUM",
    "TATAMOTORS", "TATASTEEL", "TCS", "TECHM", "TITAN",
    "TRENT", "ULTRACEMCO", "WIPRO"
][:50]

CACHE_FILE = "nifty50_cache.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

#-----------------------------------------------------------------------
# to get json file with 2 section 
# - management_remarks : contain high-level summaries and boilerplate disclaimers
# - analyst_qa : contains granular, high-signal back-and-forth questions and management answers
#               —making it directly usable for extracting analyst Q&A evaluation pairs or building entity/relationship graphs (GraphRAG).

# sample=>
# 1. Companies like TCS, Infosys, HDFC Bank, and ICICI Bank use varied transitions such as:
# 	    • "We will now move on to the Q&A session"
# 	    • "Moderator: Thank you very much. We will now begin the question-and-answer session." (sometimes broken across a line break \n by pypdf, which stops a single-line regex from matching)
# 	    • "The first question is from the line of..." (when the moderator skips the formal announcement)
# 2. Presentation-Only Calls (Reliance Industries): Reliance Industries frequently uploads a Media & Analyst Presentation Transcript containing only management commentary (Chairman/CFO/Segment Heads) without an open analyst Q&A floor.

QA_SPLIT_PATTERNS = [
    # Standard moderator announcements (handles newlines between words)
    r"(?:we\s+will\s+now\s+(?:begin|start|commence|move\s+on\s+to)\s+(?:the\s+)?(?:question[\s-]+and[\s-]+answer|q\s*&\s*a)\s+session)",
    r"(?:open\s+(?:the\s+)?(?:floor|line|lines|session)\s+for\s+(?:the\s+)?(?:question[\s-]+and[\s-]+answer|questions|q\s*&\s*a))",
    r"(?:ladies\s+and\s+gentlemen[\s,]+we\s+will\s+now\s+begin)",
    r"(?:question[\s-]+and[\s-]+answer\s+session)",
    # Fallback: first analyst question cue if formal intro wasn't matched
    r"(?:the\s+first\s+question\s+is\s+from\s+(?:the\s+line\s+of)?)",
    r"(?:we\s+have\s+(?:our|the)\s+first\s+question\s+from)",
]
#------------------------------------------------------------------------
def _parse_nse_csv(csv_text):
    reader = csv.DictReader(io.StringIO(csv_text))
    tickers = [
        row["Symbol"].strip()
        for row in reader
        if row.get("Symbol") and row.get("Series", "EQ").strip() == "EQ"
    ]
    return tickers if len(tickers) == 50 else []

# • Tier 1 URL: "https://nseindia.com"
# • Tier 2 Mirror URL: "https://niftyindices.com"
def fetch_live_nifty50(session):
    """Fetches the exact 50 Nifty 50 constituents via NSE, NiftyIndices mirror, local cache, or fallback."""
    # Tier 1: NSE Archives CSV
    try:
        session.get("https://nseindia.com", headers=HEADERS, timeout=10)
        resp = session.get(
            "https://nseindia.com",
            headers={**HEADERS, "Referer": "https://nseindia.com"},
            timeout=15,
        )
        resp.raise_for_status()
        tickers = _parse_nse_csv(resp.text)
        if tickers:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(tickers, f, indent=2)
            print("[+] Fetched live Nifty 50 constituents from NSE Archives.")
            return tickers
    except Exception:
        pass

    # Tier 2: NIFTY Indices Mirror CSV
    try:
        resp = session.get(
            "https://niftyindices.com",
            headers=HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        tickers = _parse_nse_csv(resp.text)
        if tickers:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(tickers, f, indent=2)
            print("[+] Fetched live Nifty 50 constituents from NIFTY Indices.")
            return tickers
    except Exception:
        pass

    # Tier 3: Local Cache
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, list) and len(cached) == 50:
                print(f"[+] Loaded 50 Nifty 50 constituents from local cache ({CACHE_FILE}).")
                return cached
        except Exception:
            pass

    print("[!] Using built-in 50-stock fallback list.")
    return FALLBACK_NIFTY_50

def get_current_indian_fy():
    """Returns the current Indian Financial Year ending year (e.g., Dec 2026 -> FY 2027)."""
    today = datetime.date.today()
    return today.year + 1 if today.month >= 4 else today.year

def get_quarter_details(fy_year, quarter):
    """Maps an Indian Financial Year and Quarter to period info and Screener concall months."""
    prev_year = fy_year - 1
    mapping = {
        "Q1": {
            "period": f"Apr {prev_year} - Jun {prev_year}",
            "concall_months": [f"Jul {prev_year}", f"Aug {prev_year}"],
            "note": f"Earnings calls for Q1 FY{fy_year} typically take place in Jul/Aug {prev_year}.",
        },
        "Q2": {
            "period": f"Jul {prev_year} - Sep {prev_year}",
            "concall_months": [f"Oct {prev_year}", f"Nov {prev_year}"],
            "note": f"Earnings calls for Q2 FY{fy_year} typically take place in Oct/Nov {prev_year}.",
        },
        "Q3": {
            "period": f"Oct {prev_year} - Dec {prev_year}",
            "concall_months": [f"Jan {fy_year}", f"Feb {fy_year}"],
            "note": f"Earnings calls for Q3 FY{fy_year} typically take place in Jan/Feb {fy_year}.",
        },
        "Q4": {
            "period": f"Jan {fy_year} - Mar {fy_year}",
            "concall_months": [f"Apr {fy_year}", f"May {fy_year}"],
            "note": f"Earnings calls for Q4 FY{fy_year} typically take place in Apr/May {fy_year}.",
        },
    }
    return mapping[quarter]

def prompt_fy_and_quarter():
    """Prompts user for valid FY, Quarter, displays concall details, and asks confirmation."""
    max_fy = get_current_indian_fy()

    while True:
        print("\n" + "-" * 65)
        fy_raw = input(
            f"Enter Financial Year (e.g., 2026 for FY2025-26; max allowed {max_fy}): "
        ).strip().upper().replace("FY", "")

        if not fy_raw.isdigit():
            print("[!] Please enter a valid 4-digit year (e.g., 2024, 2026).")
            continue

        fy_year = int(fy_raw)
        if fy_year < 2000 or fy_year > max_fy:
            print(f"[!] Invalid Financial Year. Must be between 2000 and {max_fy} (cannot be a future FY).")
            continue

        while True:
            q_raw = input("Enter Quarter (Q1, Q2, Q3, or Q4): ").strip().upper()
            if q_raw in {"1", "2", "3", "4"}:
                q_raw = f"Q{q_raw}"
            if q_raw in {"Q1", "Q2", "Q3", "Q4"}:
                break
            print("[!] Invalid choice. Please enter Q1, Q2, Q3, or Q4.")

        details = get_quarter_details(fy_year, q_raw)

        print("\n" + "=" * 65)
        print(f"SELECTED PERIOD SUMMARY : {q_raw} FY{fy_year} (FY {fy_year - 1}-{str(fy_year)[-2:]})")
        print("=" * 65)
        print(f"  • Quarter Months      : {details['period']}")
        print(f"  • Screener Concalls   : {', '.join(details['concall_months'])}")
        print(f"  • Info                : {details['note']}")
        print("=" * 65)

        confirm = input("Proceed with this selection? (Y/N): ").strip().upper()
        if confirm in {"Y", "YES"}:
            return fy_year, q_raw, details["concall_months"]
        print("Let's re-enter the Financial Year and Quarter.")


# Automatically initializes an NSE session cookie and pulls the latest ind_nifty50list.csv 
# from https://nseindia.com before listing the 50 tickers, 
# falling back gracefully if NSE rate-limits the request.
def fetch_live_nifty50(session):
    """Fetches the live Nifty 50 constituent CSV from NSE Archives."""
    nse_csv_url = "https://nseindia.com"
    try:
        # Warm up NSE cookies first
        session.get("https://nseindia.com", headers=HEADERS, timeout=10)
        resp = session.get(
            nse_csv_url,
            headers={**HEADERS, "Referer": "https://nseindia.com"},
            timeout=15,
        )
        resp.raise_for_status()

        reader = csv.DictReader(io.StringIO(resp.text))
        tickers = [
            row["Symbol"].strip()
            for row in reader
            if row.get("Symbol") and row.get("Series", "EQ").strip() == "EQ"
        ]
        if len(tickers) >= 50:
            print("[+] Successfully fetched live Nifty 50 constituents from NSE.")
            return tickers[:50]
    except Exception as e:
        print(f"[!] Could not fetch live NSE CSV ({e}). Using fallback list.")

    print("[+] FALLBACK NIFTY as failed to fetched live Nifty 50 constituents from NSE.")
    return FALLBACK_NIFTY_50

def display_tickers(tickers):
    print("\n" + "=" * 65)
    print(f"NIFTY 50 COMPANIES ({len(tickers)} Tickers)")
    print("=" * 65)
    rows = (len(tickers) + 2) // 3
    for r in range(rows):
        row_items = []
        for c in range(3):
            idx = r + c * rows
            if idx < len(tickers):
                row_items.append(f"{idx + 1:>2}. {tickers[idx]:<14}")
        print("".join(row_items))
    print("=" * 65)

def parse_selection(user_input, total):
    user_input = user_input.strip().upper()
    if user_input == "ALL":
        return list(range(total))

    selected_indices = set()
    parts = [p.strip() for p in user_input.split(",") if p.strip()]

    for part in parts:
        if "-" in part:
            start_str, end_str = part.split("-", 1)
            if start_str.isdigit() and end_str.isdigit():
                start, end = int(start_str), int(end_str)
                for num in range(start, end + 1):
                    if 1 <= num <= total:
                        selected_indices.add(num - 1)
        elif part.isdigit():
            num = int(part)
            if 1 <= num <= total:
                selected_indices.add(num - 1)

    return sorted(selected_indices)

def resolve_screener_url(session, nse_ticker):
    base = "https://www.screener.in"
    api_path = "/api/company/search/"
    try:
        # Passing params={'q': nse_ticker} automatically URL-encodes 'M&M' safely!
        resp = session.get(
            urllib.parse.urljoin(base, api_path),
            params={"q": nse_ticker},
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code == 200:
            target_prefix = f"/company/{nse_ticker.upper()}/"
            for item in resp.json():
                url = item.get("url", "")
                if urllib.parse.unquote(url).upper().startswith(target_prefix):
                    return urllib.parse.urljoin(base, url)
    except Exception:
        pass

    encoded_ticker = urllib.parse.quote(nse_ticker)
    return urllib.parse.urljoin(base, f"/company/{encoded_ticker}/consolidated/")

def get_company_soup(session, ticker):
    # # Note: Special Character Encoding for tickers for URL having characters like '&' (e.g., M&M -> M%26M) for clean routing
    # encoded_ticker = ticker.replace("&", "%26")
    resolved_url = resolve_screener_url(session, ticker)
    encoded_ticker = urllib.parse.quote(ticker)

    urls = [
        f"https://www.screener.in/company/{encoded_ticker}/consolidated/",
        f"https://www.screener.in/company/{encoded_ticker}/",
    ]

    for url in urls:
        resp = session.get(url, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            if soup.select_one("div.documents.concalls"):
                return soup
    return None

# function extracts raw text from a downloaded earnings call PDF, 
# splits the transcript into Management Remarks and Analyst Q&A,
# and saves the results as both a .txt file and a structured .json file.
def extract_and_split_pdf(pdf_path, ticker, concall_label, fy_label, parsed_dir):
    try:
        reader = PdfReader(pdf_path)
        pages_text = []
        for page in reader.pages:
            txt = page.extract_text() or ""
            txt = re.sub(r"\n{3,}", "\n\n", txt)
            pages_text.append(txt.strip())

        full_text = "\n\n".join(pages_text)

        split_pos = None
        for pattern in QA_SPLIT_PATTERNS:
            match = re.search(pattern, full_text, flags=re.IGNORECASE)
            if match:
                split_pos = match.start()
                break

        if split_pos is not None:
            mgmt_remarks = full_text[:split_pos].strip()
            analyst_qa = full_text[split_pos:].strip()
            split_found = True
        else:
            mgmt_remarks = full_text
            analyst_qa = ""
            split_found = False

        base_name = os.path.splitext(os.path.basename(pdf_path))[0]

        txt_path = os.path.join(parsed_dir, f"{base_name}.txt")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(full_text)

        json_path = os.path.join(parsed_dir, f"{base_name}.json")
        payload = {
            "ticker": ticker,
            "fiscal_quarter": fy_label,
            "concall_period": concall_label,
            "page_count": len(reader.pages),
            "qa_split_detected": split_found,
            "management_remarks": mgmt_remarks,
            "analyst_qa": analyst_qa,
        }
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        status = "split into Remarks + Q&A" if split_found else "full text (no Q&A marker)"
        print(f"    -> Parsed ({len(reader.pages)} pages, {status}): {json_path}")

    except Exception as e:
        print(f"    [!] PDF parsing failed for {ticker}: {e}")

# function handles the end-to-end download and parsing pipeline for a single company ticker, 
# returning True if a transcript was successfully downloaded and processed, or False otherwise.
# 1. Loads the Company Page (get_company_soup):
# 2. Searches for the Target Quarter's Transcript:
# 3. Builds the File Path & Downloads the PDF:
# 4. Triggers Text Extraction (extract_and_split_pdf)
def process_company(session, ticker, target_months, fy_label, pdf_dir, parsed_dir):
    # 1. Quick local check: skip Screener web scrape if this ticker + FY quarter PDF already exists
    existing_pdfs = [
        f for f in os.listdir(pdf_dir)
        if f.startswith(f"{ticker}_{fy_label}_") and f.endswith("_Transcript.pdf")
    ]
    if existing_pdfs:
        existing_pdf_path = os.path.join(pdf_dir, existing_pdfs[0])
        base_name = os.path.splitext(existing_pdfs[0])[0]
        expected_json = os.path.join(parsed_dir, f"{base_name}.json")

        print(f"[=] {ticker}: Already downloaded -> {existing_pdf_path} (skipping download)")
        if not os.path.exists(expected_json):
            extract_and_split_pdf(existing_pdf_path, ticker, "Cached", fy_label, parsed_dir)
        return True

    # 2. Fetch company page and search Concalls section
    soup = get_company_soup(session, ticker)
    if not soup:
        print(f"[-] {ticker}: Could not load Screener page or Concalls section.")
        return False

    concalls_div = soup.select_one("div.documents.concalls")
    items = concalls_div.find_all("li")

    matched_url = None
    matched_label = ""

    for li in items:
        row_text = " ".join(li.get_text(" ", strip=True).split())
        row_lower = row_text.lower()

        if any(m.lower() in row_lower for m in target_months):
            for a_tag in li.find_all("a", href=True):
                if "transcript" in a_tag.get_text(strip=True).lower():
                    matched_url = a_tag["href"]
                    matched_label = row_text.split("Transcript")[0].strip()
                    break
        if matched_url:
            break

    if not matched_url:
        print(f"[-] {ticker}: No transcript found for {fy_label} ({', '.join(target_months)}).")
        return False

    if matched_url.startswith("/"):
        matched_url = "https://www.screener.in" + matched_url

    safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", matched_label).strip("_") or "Concall"
    pdf_path = os.path.join(pdf_dir, f"{ticker}_{fy_label}_{safe_label}_Transcript.pdf")

    try:
        pdf_resp = session.get(matched_url, headers=HEADERS, timeout=25)
        pdf_resp.raise_for_status()
        with open(pdf_path, "wb") as f:
            f.write(pdf_resp.content)
        print(f"[+] {ticker}: Downloaded -> {pdf_path}")

        extract_and_split_pdf(pdf_path, ticker, matched_label, fy_label, parsed_dir)
        return True
    except Exception as e:
        print(f"[!] {ticker}: Download failed ({e})")
        return False
    
def download_transcript(session, ticker, target_months, output_dir):
    soup = get_company_soup(session, ticker)
    if not soup:
        print(f"[-] {ticker}: Could not load Screener page or Concalls section.")
        return False

    concalls_div = soup.select_one("div.documents.concalls")
    items = concalls_div.find_all("li")

    matched_url = None
    matched_label = ""

    for li in items:
        row_text = " ".join(li.get_text(" ", strip=True).split())
        row_lower = row_text.lower()

        # Match if no filter was specified OR any target month appears in the row
        month_matched = (not target_months) or any(
            m.lower() in row_lower for m in target_months
        )

        if month_matched:
            for a_tag in li.find_all("a", href=True):
                if "transcript" in a_tag.get_text(strip=True).lower():
                    matched_url = a_tag["href"]
                    matched_label = row_text.split("Transcript")[0].strip()
                    break
        if matched_url:
            break

    if not matched_url:
        label_msg = f" for {target_months}" if target_months else ""
        print(f"[-] {ticker}: No transcript found{label_msg}.")
        return False

    if matched_url.startswith("/"):
        matched_url = "https://screener.in" + matched_url

    safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", matched_label).strip("_") or "Latest"
    filename = os.path.join(output_dir, f"{ticker}_{safe_label}_Transcript.pdf")

    try:
        pdf_resp = session.get(matched_url, headers=HEADERS, timeout=25)
        pdf_resp.raise_for_status()
        with open(filename, "wb") as f:
            f.write(pdf_resp.content)
        print(f"[+] {ticker}: Saved -> {filename}")
        return True
    except Exception as e:
        print(f"[!] {ticker}: Download failed ({e})")
        return False

def main():
    with requests.Session() as session:
        tickers = fetch_live_nifty50(session)
        display_tickers(tickers)

        print("\nSelection Examples:")
        print("  • Specific numbers : 1, 5, 20, 48")
        print("  • Ranges           : 1-10, 45-50")
        print("  • Everything       : ALL")

        choice = input("\nEnter your company selection: ")
        indices = parse_selection(choice, len(tickers))

        if not indices:
            print("No valid numbers selected. Exiting.")
            return

        fy_year, quarter, target_months = prompt_fy_and_quarter()
        fy_label = f"{quarter}_FY{fy_year}"

       # Creates quarter-specific subfolders (e.g., ./nifty50_transcripts_pdf/Q1_FY2024/)
        pdf_dir = os.path.join("nifty50_transcripts_pdf", fy_label)
        parsed_dir = os.path.join("nifty50_transcripts_parsed", fy_label)
        os.makedirs(pdf_dir, exist_ok=True)
        os.makedirs(parsed_dir, exist_ok=True)

        print(f"\nStarting download for {len(indices)} companies ({fy_label})...\n")

        success_count = 0
        for i, idx in enumerate(indices, start=1):
            ticker = tickers[idx]
            print(f"[{i}/{len(indices)}] Checking {ticker}...")
            if process_company(session, ticker, target_months, fy_label, pdf_dir, parsed_dir):
                success_count += 1
            time.sleep(1.5)

        print(f"\nDone! Processed {success_count}/{len(indices)} transcripts for {fy_label}.")
        print(f"PDFs saved in:   ./{pdf_dir}/")
        print(f"Parsed files in: ./{parsed_dir}/")


if __name__ == "__main__":
    main()