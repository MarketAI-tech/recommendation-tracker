# Stock Recommendation Tracker

A local research-desk dashboard for tracking medium-term stock recommendations. Paste or import recommendation messages, load daily OHLC price data, and the system records the first SL/TGT hit date from the recommendation date onward.

## Run

```powershell
cd "G:\Antigravity Projects\Dashboard App\recommendation_tracker"
pip install -r requirements.txt
python app.py
```

Open:

```text
http://127.0.0.1:5055
```

## Recommendation Message Example

```text
POSITIONAL 6/9 Months Buy Vedanta Aluminium Metal Ltd CMP 458 SL 424 TGT 590/600 : BSSPL -BADJATE
```

After parsing, the symbol remains editable. Correct exchange symbols are important because price data is matched by symbol.

## Price Import Format

Minimum CSV/Excel columns:

```text
Symbol, Date, High, Low, Close
```

Optional columns:

```text
Open, Volume
```

Buy calls:

```text
SL hit = Daily Low <= SL
TGT hit = Daily High >= Target
```

Sell calls:

```text
SL hit = Daily High >= SL
TGT hit = Daily Low <= Target
```

For old recommendations, hit dates are calculated only when historical prices are available from near the recommendation date. If only the latest day price is available, the dashboard shows `History Needed` instead of assigning an incorrect latest-date SL/TGT hit.

## Data API

The dashboard can fetch daily OHLC history and live LTP from a configured market data API. Daily OHLC is used for SL/TGT hit detection, and live LTP is used for current price display.

You can save the access token once from the dashboard, or set it through an environment variable:

```powershell
$env:UPSTOX_ACCESS_TOKEN="your_token_here"
python app.py
```

## Symbol Review

Use **Download Symbol Review List** to export rows that need symbol review. Fill the `corrected_symbol` column, then upload the completed file with **Import Symbol Corrections**.

Expected correction file columns:

```text
recommendation_id,current_symbol,corrected_symbol
```

The exported file already contains all required columns.

## Old Recommendations Import

WhatsApp/exported text files are supported:

```text
[29/07/25 9:31 am] AX-BSSPLN-S: POSITIONAL 6/9 Months Buy Indian Toners & Developers Ltd CMP 269 SL 235 TGT 430/450 : BSSPL -BADJATE
```

CSV/Excel option 1:

```text
Date,Message
2026-07-31,POSITIONAL 6/9 Months Buy Vedanta Aluminium Metal Ltd CMP 458 SL 424 TGT 590/600 : BSSPL -BADJATE
```

CSV/Excel option 2:

```text
Date,Symbol,Stock Name,Action,CMP,SL,TGT1,TGT2,Period,Category,Source
2026-07-31,VAML,Vedanta Aluminium Metal Ltd,Buy,458,424,590,600,6/9 Months,POSITIONAL,BSSPL -BADJATE
```

## Local Data

Database:

```text
recommendation_tracker\data\tracker.db
```

Uploaded files:

```text
recommendation_tracker\data\uploads
```

Saved API token:

```text
recommendation_tracker\data\upstox_token.txt
```
