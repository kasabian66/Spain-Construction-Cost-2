# 2026 Construction Cost Estimation (Streamlit)

## What this app does
- New build & refurbishment cost estimation
- No Excel uploads (data stored under /data)
- Soft costs % editable in the sidebar (global assumptions)
- Facade cost uses a separate input: Facade area (m²)
- Fixed facade rates by scenario: A=1000, B=1250, C=1650 €/m²
- Facade applies to BOTH New build and Refurbishment
- PDF report export (requires reportlab)

## Run locally
pip install -r requirements.txt
streamlit run app.py

- Envelope discipline is reduced to roof/waterproofing when facade is calculated separately (editable % in sidebar).
