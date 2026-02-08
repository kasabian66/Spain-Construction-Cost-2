import json
from pathlib import Path
from datetime import datetime
import io

import pandas as pd
import streamlit as st

# PDF export is optional: app should run even if reportlab isn't installed
try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
    REPORTLAB_OK = True
except Exception:
    REPORTLAB_OK = False

st.set_page_config(page_title="2026 Construction Cost Estimation", layout="wide")

ENVELOPE_DISCIPLINE = "Envelope (facade + roof / waterproofing)"
ROOF_ONLY_LABEL = "Roof / waterproofing (excluding facade)"


@st.cache_data
def load_data():
    base = Path(__file__).parent / "data"
    cities = pd.read_csv(base / "cities.csv")
    lib_new = pd.read_csv(base / "library_new_build.csv")
    lib_rep = pd.read_csv(base / "library_refurbishment.csv")
    soft = pd.read_csv(base / "soft_costs.csv")
    settings = json.loads((base / "settings.json").read_text(encoding="utf-8"))
    return cities, lib_new, lib_rep, soft, settings


def fmt_eur(x: float) -> str:
    try:
        return f"€ {x:,.0f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return str(x)


def get_city_factor(city: str, df_cities: pd.DataFrame) -> float:
    m = df_cities.loc[df_cities["City"] == city, "City factor"]
    return float(m.iloc[0]) if len(m) else 1.0


def lookup_rows(lib: pd.DataFrame, typ: str, use: str, qual: str):
    key_ag = f"{typ}|{use}|{qual}|AG"
    key_bg = f"{typ}|{use}|{qual}|BG"
    row_ag = lib.loc[lib["Key"] == key_ag]
    row_bg = lib.loc[lib["Key"] == key_bg]
    ok = (len(row_ag) == 1) and (len(row_bg) == 1)
    if not ok:
        return None, None, False
    return row_ag.iloc[0], row_bg.iloc[0], True


def compute_hard(lib: pd.DataFrame, disciplines: list[str], inputs: dict, scope_df: pd.DataFrame, city_factor: float):
    row_ag, row_bg, ok = lookup_rows(lib, inputs["Typology"], inputs["Use"], inputs["Quality"])
    rows = []
    for d in disciplines:
        match = scope_df.loc[scope_df["Discipline"] == d]
        if match.empty:
            include = True
            factor = 1.0
        else:
            include = bool(match["Include"].iloc[0])
            factor = float(match["Factor"].iloc[0])

        rate_ag = (float(row_ag.get(d, 0)) if ok else 0.0) * city_factor
        rate_bg = (float(row_bg.get(d, 0)) if ok else 0.0) * city_factor

        cost_ag = inputs["Area_AG"] * rate_ag * (1.0 if include else 0.0) * factor
        cost_bg = inputs["Area_BG"] * rate_bg * (1.0 if include else 0.0) * factor

        rows.append(
            {
                "Discipline": d,
                "Include": include,
                "Factor": factor,
                "€/m² AG": rate_ag,
                "€/m² BG": rate_bg,
                "Cost AG (€)": cost_ag,
                "Cost BG (€)": cost_bg,
                "Total (€)": cost_ag + cost_bg,
            }
        )
    df = pd.DataFrame(rows)
    return df, {
        "ok": ok,
        "hard_ag": float(df["Cost AG (€)"].sum()),
        "hard_bg": float(df["Cost BG (€)"].sum()),
        "hard_total": float(df["Total (€)"].sum()),
    }


def compute_soft(soft_df: pd.DataFrame, base_cost: float) -> pd.DataFrame:
    df = soft_df.copy()
    # Percent stored as 7 (=7%), not 0.07
    df["Cost (€)"] = df.apply(
        lambda r: (base_cost * (float(r["Percent"]) / 100.0) if bool(r["Include"]) else 0.0),
        axis=1,
    )
    return df


def compute_contingency(cont: dict, base_cost: float) -> float:
    if not bool(cont.get("Include", True)):
        return 0.0
    return base_cost * (float(cont.get("Percent", 0.0)) / 100.0)


def build_pdf_report(building_name: str, building_address: str, results: dict, soft_df: pd.DataFrame, contingency: dict, detailed: bool) -> bytes:
    if not REPORTLAB_OK:
        raise RuntimeError("reportlab not available")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("2026 Construction Cost Estimation", styles["Title"]))
    story.append(Spacer(1, 6))
    story.append(Paragraph(f"<b>Building name:</b> {building_name or '-'}", styles["Normal"]))
    story.append(Paragraph(f"<b>Building address:</b> {building_address or '-'}", styles["Normal"]))
    story.append(Paragraph(f"<b>Date:</b> {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles["Normal"]))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Soft costs (assumptions)", styles["Heading2"]))
    soft_tbl = [["Concept", "Include", "Percent (%)"]]
    for _, r in soft_df.iterrows():
        soft_tbl.append([str(r["Concept"]), "Yes" if bool(r["Include"]) else "No", f'{float(r["Percent"]):.1f}%'])
    t = Table(soft_tbl, repeatRows=1, hAlign="LEFT", colWidths=[270, 60, 80])
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#F2F2F2")),
        ("GRID",(0,0),(-1,-1),0.5,colors.grey),
        ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
        ("ALIGN",(1,1),(-1,-1),"CENTER"),
    ]))
    story.append(t)
    story.append(Spacer(1, 10))

    story.append(Paragraph("Contingency (assumptions)", styles["Heading2"]))
    ct = Table([["Include", "Percent (%)"],
                ["Yes" if bool(contingency.get("Include", True)) else "No", f'{float(contingency.get("Percent", 0.0)):.1f}%']],
               repeatRows=1, hAlign="LEFT", colWidths=[80, 80])
    ct.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#F2F2F2")),
        ("GRID",(0,0),(-1,-1),0.5,colors.grey),
        ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
        ("ALIGN",(0,0),(-1,-1),"CENTER"),
    ]))
    story.append(ct)
    story.append(PageBreak())

    def eur(x: float) -> str:
        return f"€ {x:,.0f}"

    for block in ["New build", "Refurbishment"]:
        story.append(Paragraph(block, styles["Heading1"]))
        story.append(Spacer(1, 6))

        for scen in ["A", "B", "C"]:
            r = results[block][scen]
            inputs = r["inputs"]

            story.append(Paragraph(f"Scenario {scen}", styles["Heading2"]))

            info = [
                ["City", inputs["City"]],
                ["Typology", inputs["Typology"]],
                ["Use", inputs["Use"]],
                ["Quality", inputs["Quality"]],
                ["Above-grade area (m²)", f'{float(inputs["Area_AG"]):,.0f}'],
                ["Below-grade area (m²)", f'{float(inputs["Area_BG"]):,.0f}'],
                ["Facade area (m²)", f'{float(inputs.get("Facade_area", 0.0)):,.0f}'],
                ["Facade rate (€/m²)", f'{float(inputs.get("Facade_rate", 0.0)):.0f}'],
                ["VAT (%)", f'{float(inputs["VAT_percent"]):.1f}%'],
                ["City factor", f'{float(r["city_factor"]):.2f}'],
            ]
            it = Table(info, hAlign="LEFT", colWidths=[170, 300])
            it.setStyle(TableStyle([
                ("GRID",(0,0),(-1,-1),0.5,colors.grey),
                ("BACKGROUND",(0,0),(0,-1),colors.HexColor("#F9F9F9")),
                ("FONTNAME",(0,0),(0,-1),"Helvetica-Bold"),
            ]))
            story.append(it)
            story.append(Spacer(1, 8))

            sums = [
                ["Hard cost (AG)", eur(r["hard_ag"])],
                ["Hard cost (BG)", eur(r["hard_bg"])],
                ["Facade cost", eur(r["facade_cost"])],
                ["Hard cost (Total incl. facade)", eur(r["hard_total_incl_facade"])],
                ["Soft costs (Total)", eur(r["soft_total"])],
                ["Contingency", eur(r["cont_cost"])],
                ["CAPEX (excl. VAT)", eur(r["capex_ex_vat"])],
                ["CAPEX (incl. VAT)", eur(r["capex_inc_vat"])],
            ]
            stbl = Table(sums, hAlign="LEFT", colWidths=[190, 140])
            stbl.setStyle(TableStyle([
                ("GRID",(0,0),(-1,-1),0.5,colors.grey),
                ("BACKGROUND",(0,0),(0,-1),colors.HexColor("#F9F9F9")),
                ("FONTNAME",(0,0),(0,-1),"Helvetica-Bold"),
            ]))
            story.append(stbl)
            story.append(Spacer(1, 6))
            story.append(Paragraph(f"<b>Facade:</b> {float(inputs.get('Facade_area', 0.0)):.0f} m² × {float(inputs.get('Facade_rate', 0.0)):.0f} €/m² = {eur(r['facade_cost'])}", styles["Normal"]))
            story.append(Spacer(1, 10))

            if detailed:
                story.append(Paragraph("Hard costs by discipline (AG/BG)", styles["Heading3"]))
                df = r["hard_df"].copy()
                rows = [["Discipline", "Inc.", "Factor", "€/m² AG", "€/m² BG", "Total (€)"]]
                for _, rr in df.iterrows():
                    rows.append([
                        str(rr["Discipline"]),
                        "Y" if bool(rr["Include"]) else "N",
                        f'{float(rr["Factor"]):.2f}',
                        f'{float(rr["€/m² AG"]):.0f}',
                        f'{float(rr["€/m² BG"]):.0f}',
                        f'{float(rr["Total (€)"]):.0f}',
                    ])
                dt = Table(rows, repeatRows=1, hAlign="LEFT", colWidths=[210, 30, 45, 55, 55, 70])
                dt.setStyle(TableStyle([
                    ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#F2F2F2")),
                    ("GRID",(0,0),(-1,-1),0.5,colors.grey),
                    ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
                    ("ALIGN",(1,1),(-1,-1),"CENTER"),
                ]))
                story.append(dt)
                story.append(Spacer(1, 10))

            story.append(Spacer(1, 6))

        story.append(PageBreak())

    doc.build(story)
    buf.seek(0)
    return buf.getvalue()


def scenario_block(kind: str, scen: str, lib: pd.DataFrame, cities: pd.DataFrame, disciplines: list[str], defaults: dict,
                   vat_default: float, soft_global: pd.DataFrame, contingency_global: dict):

    st.subheader(f"Scenario {scen} — {'New build' if kind=='new_build' else 'Refurbishment'}")
    key = f"{kind}_{scen}"

    if f"{key}_inputs" not in st.session_state:
        st.session_state[f"{key}_inputs"] = defaults[kind][scen]["inputs"].copy()
    if f"{key}_scope" not in st.session_state:
        st.session_state[f"{key}_scope"] = pd.DataFrame(defaults[kind][scen]["disciplines"])

    inputs = st.session_state[f"{key}_inputs"]
    scope_df = st.session_state[f"{key}_scope"].copy()
    # Safety: if a display label was saved, map it back to the real discipline key
    if "Discipline" in scope_df.columns:
        scope_df["Discipline"] = scope_df["Discipline"].replace({ROOF_ONLY_LABEL: ENVELOPE_DISCIPLINE})
    # Safety: ensure scope table contains all disciplines
    if "Discipline" in scope_df.columns:
        present = set(scope_df["Discipline"].astype(str).tolist())
        missing = [d for d in disciplines if d not in present]
        if missing:
            scope_df = pd.concat(
                [scope_df, pd.DataFrame([{"Discipline": d, "Include": True, "Factor": 1.0} for d in missing])],
                ignore_index=True,
            )
    st.session_state[f"{key}_scope"] = scope_df

    # Fixed facade rates per scenario (requested)
    facade_rate_map = {"A": 1000.0, "B": 1250.0, "C": 1650.0}
    facade_rate = float(facade_rate_map.get(scen, 0.0))

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        city = st.selectbox("City", cities["City"].tolist(),
                            index=max(0, cities["City"].tolist().index(inputs["City"]) if inputs["City"] in cities["City"].tolist() else 0),
                            key=f"{key}_city")
    with c2:
        typ_opts = sorted(lib["Typology"].unique().tolist())
        typ = st.selectbox("Typology", typ_opts,
                           index=max(0, typ_opts.index(inputs["Typology"]) if inputs["Typology"] in typ_opts else 0),
                           key=f"{key}_typ")
    with c3:
        use_opts = sorted(lib["Use"].unique().tolist())
        use = st.selectbox("Use", use_opts,
                           index=max(0, use_opts.index(inputs["Use"]) if inputs["Use"] in use_opts else 0),
                           key=f"{key}_use")
    with c4:
        qual_opts = ["Basic", "Standard", "Premium"]
        qual = st.selectbox("Quality", qual_opts,
                            index=max(0, qual_opts.index(inputs["Quality"]) if inputs["Quality"] in qual_opts else 0),
                            key=f"{key}_qual")

    d1, d2, d3, d4 = st.columns(4)
    with d1:
        area_ag = st.number_input("Above-grade area (m²)", min_value=0.0, value=float(inputs["Area_AG"]), step=100.0, key=f"{key}_ag")
    with d2:
        area_bg = st.number_input("Below-grade area (m²)", min_value=0.0, value=float(inputs["Area_BG"]), step=100.0, key=f"{key}_bg")
    with d3:
        facade_area = st.number_input("Facade area (m²)", min_value=0.0, value=float(inputs.get("Facade_area", 0.0)), step=50.0, key=f"{key}_fac_area")
    with d4:
        vat_pct = st.number_input("VAT (%)", min_value=0.0, max_value=100.0,
                                  value=float(inputs.get("VAT_percent", vat_default)), step=0.5, key=f"{key}_vat")

    inputs.update({"City": city, "Typology": typ, "Use": use, "Quality": qual,
                   "Area_AG": float(area_ag), "Area_BG": float(area_bg),
                   "Facade_area": float(facade_area), "Facade_rate": float(facade_rate),
                   "VAT_percent": float(vat_pct)})
    st.session_state[f"{key}_inputs"] = inputs

    cf = get_city_factor(city, cities)

    hard_df, hard_sum = compute_hard(lib, disciplines, inputs, scope_df, cf)

    # If facade is calculated separately, reduce "Envelope" discipline to roof/waterproofing only
    if bool(st.session_state.get("facade_separate", True)):
        share = float(st.session_state.get("roof_share_percent", 20.0)) / 100.0
        if 0.0 <= share <= 1.0 and "Discipline" in hard_df.columns:
            env_mask = hard_df["Discipline"].astype(str) == ENVELOPE_DISCIPLINE
            if env_mask.any():
                cols = ["€/m² AG", "€/m² BG", "Cost AG (€)", "Cost BG (€)", "Total (€)"]
                for c in cols:
                    if c in hard_df.columns:
                        hard_df.loc[env_mask, c] = hard_df.loc[env_mask, c].astype(float) * share
                hard_df.loc[env_mask, "Discipline"] = ROOF_ONLY_LABEL
                # Recompute sums after adjustment
                hard_sum["hard_ag"] = float(hard_df["Cost AG (€)"].sum())
                hard_sum["hard_bg"] = float(hard_df["Cost BG (€)"].sum())
                hard_sum["hard_total"] = float(hard_df["Total (€)"].sum())

    # Facade cost applies to BOTH new build & refurbishment
    facade_cost = (inputs["Facade_area"] * inputs["Facade_rate"]) if bool(st.session_state.get("facade_separate", True)) else 0.0
    hard_total_incl_facade = hard_sum["hard_total"] + facade_cost

    st.markdown("### Hard costs (by discipline)")
    edited = st.data_editor(
        hard_df,
        hide_index=True,
        use_container_width=True,
        column_config={
            "Include": st.column_config.CheckboxColumn("Include"),
            "Factor": st.column_config.NumberColumn("Factor", min_value=0.0, step=0.05, format="%.2f"),
            "€/m² AG": st.column_config.NumberColumn("€/m² AG", format="€ %.0f"),
            "€/m² BG": st.column_config.NumberColumn("€/m² BG", format="€ %.0f"),
            "Cost AG (€)": st.column_config.NumberColumn("Cost AG (€)", format="€ %.0f"),
            "Cost BG (€)": st.column_config.NumberColumn("Cost BG (€)", format="€ %.0f"),
            "Total (€)": st.column_config.NumberColumn("Total (€)", format="€ %.0f"),
        },
        disabled=["Discipline", "€/m² AG", "€/m² BG", "Cost AG (€)", "Cost BG (€)", "Total (€)"],
        key=f"{key}_hard_editor",
    )
    scope_df = edited[["Discipline", "Include", "Factor"]].copy()
    # Map display label back to the real discipline key to avoid crashes
    scope_df["Discipline"] = scope_df["Discipline"].replace({ROOF_ONLY_LABEL: ENVELOPE_DISCIPLINE})
    st.session_state[f"{key}_scope"] = scope_df

    # Recompute after edits
    hard_df, hard_sum = compute_hard(lib, disciplines, inputs, scope_df, cf)

    # If facade is calculated separately, reduce "Envelope" discipline to roof/waterproofing only
    if bool(st.session_state.get("facade_separate", True)):
        share = float(st.session_state.get("roof_share_percent", 20.0)) / 100.0
        if 0.0 <= share <= 1.0 and "Discipline" in hard_df.columns:
            env_mask = hard_df["Discipline"].astype(str) == ENVELOPE_DISCIPLINE
            if env_mask.any():
                cols = ["€/m² AG", "€/m² BG", "Cost AG (€)", "Cost BG (€)", "Total (€)"]
                for c in cols:
                    if c in hard_df.columns:
                        hard_df.loc[env_mask, c] = hard_df.loc[env_mask, c].astype(float) * share
                hard_df.loc[env_mask, "Discipline"] = ROOF_ONLY_LABEL
                hard_sum["hard_ag"] = float(hard_df["Cost AG (€)"].sum())
                hard_sum["hard_bg"] = float(hard_df["Cost BG (€)"].sum())
                hard_sum["hard_total"] = float(hard_df["Total (€)"].sum())

    hard_total_incl_facade = hard_sum["hard_total"] + facade_cost

    # Soft + contingency from GLOBAL assumptions
    soft_costs = compute_soft(soft_global, hard_total_incl_facade)
    soft_total = float(soft_costs["Cost (€)"].sum())
    cont_cost = compute_contingency(contingency_global, hard_total_incl_facade)

    capex_ex_vat = hard_total_incl_facade + soft_total + cont_cost
    vat_amount = capex_ex_vat * (inputs["VAT_percent"] / 100.0)
    capex_inc_vat = capex_ex_vat + vat_amount

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("City factor", f"{cf:.2f}")
    m2.metric("Hard cost (AG)", fmt_eur(hard_sum["hard_ag"]))
    m3.metric("Hard cost (BG)", fmt_eur(hard_sum["hard_bg"]))
    m4.metric("Facade cost", fmt_eur(facade_cost))
    m5.metric("Hard cost (Total incl. facade)", fmt_eur(hard_total_incl_facade))
    st.info(f"Facade rate for Scenario {scen}: {inputs['Facade_rate']:.0f} €/m² (fixed).")
    with st.expander("Facade (separate) / Envelope split"):
        st.write(f"Facade area: **{inputs['Facade_area']:,.0f} m²**")
        st.write(f"Facade rate: **{inputs['Facade_rate']:.0f} €/m²**")
        st.write(f"Facade cost: **{fmt_eur(facade_cost)}**")
        if not bool(st.session_state.get("facade_separate", True)) and float(inputs.get("Facade_area", 0.0)) > 0:
            st.warning("Facade is NOT being added separately. Set Facade area to 0 to avoid confusion, or enable 'Facade is calculated separately'.")



    t1, t2, t3, t4 = st.columns(4)
    t1.metric("Soft costs (Total)", fmt_eur(soft_total))
    t2.metric("Contingency", fmt_eur(cont_cost))
    t3.metric("CAPEX (excl. VAT)", fmt_eur(capex_ex_vat))
    t4.metric("CAPEX (incl. VAT)", fmt_eur(capex_inc_vat))

    st.markdown("### Soft costs breakdown (from global assumptions)")
    st.dataframe(
        soft_costs[["Concept", "Include", "Percent", "Cost (€)"]],
        hide_index=True,
        use_container_width=True,
        column_config={
            "Include": st.column_config.CheckboxColumn("Include"),
            "Percent": st.column_config.NumberColumn("Percent (%)", format="%.1f"),
            "Cost (€)": st.column_config.NumberColumn("Cost (€)", format="€ %.0f"),
        },
    )

    return {
        "inputs": inputs,
        "city_factor": cf,
        "hard_df": hard_df,
        "hard_ag": hard_sum["hard_ag"],
        "hard_bg": hard_sum["hard_bg"],
        "hard_total": hard_sum["hard_total"],
        "facade_cost": facade_cost,
        "hard_total_incl_facade": hard_total_incl_facade,
        "soft_total": soft_total,
        "cont_cost": cont_cost,
        "capex_ex_vat": capex_ex_vat,
        "capex_inc_vat": capex_inc_vat,
    }


def main():
    st.title("2026 Construction Cost Estimation")
    st.caption("Construction cost estimation (new build & refurbishment). Data is stored inside the app repository.")

    cities, lib_new, lib_rep, soft, settings = load_data()
    disciplines = settings["discipline_order"]
    defaults = settings["defaults"]
    vat_default = float(settings.get("default_vat_percent", 21.0))
    contingency_default = settings["contingency"]

    # Persist building info
    st.session_state.setdefault("building_name", "")
    st.session_state.setdefault("building_address", "")

    # Persist global assumptions
    if "soft_global" not in st.session_state:
        st.session_state["soft_global"] = soft.copy()
    if "contingency_global" not in st.session_state:
        st.session_state["contingency_global"] = contingency_default.copy()

    # Sidebar: GLOBAL assumptions + report
    with st.sidebar:
        st.header("Assumptions (global)")

        st.subheader("Soft costs (editable)")
        soft_df = st.session_state["soft_global"].copy()
        soft_df["Include"] = soft_df["Include"].astype(bool)

        soft_edit = st.data_editor(
            soft_df,
            hide_index=True,
            use_container_width=True,
            column_config={
                "Include": st.column_config.CheckboxColumn("Include"),
                "Percent": st.column_config.NumberColumn("Percent (%)", min_value=0.0, step=0.1, format="%.1f"),
            },
            disabled=["Concept"],
            key="soft_global_editor",
        )
        st.session_state["soft_global"] = soft_edit.copy()
        st.caption("Enter 7 for 7% (not 0.07).")

        st.subheader("Contingency")
        st.subheader("Envelope / facade split")
        st.session_state.setdefault("facade_separate", True)
        st.session_state.setdefault("roof_share_percent", 20.0)

        st.session_state["facade_separate"] = st.checkbox(
            "Facade is calculated separately (recommended)",
            value=bool(st.session_state["facade_separate"]),
        )
        st.session_state["roof_share_percent"] = st.number_input(
            "Roof / waterproofing share inside 'Envelope' discipline (%)",
            min_value=0.0,
            max_value=100.0,
            value=float(st.session_state["roof_share_percent"]),
            step=1.0,
        )
        st.caption("If facade is calculated separately, we reduce the 'Envelope' discipline to roof/waterproofing only using this share.")

        c1, c2 = st.columns(2)
        with c1:
            cont_inc = st.checkbox("Include", value=bool(st.session_state["contingency_global"].get("Include", True)))
        with c2:
            cont_pct = st.number_input(
                "Percent (%)",
                min_value=0.0,
                max_value=100.0,
                value=float(st.session_state["contingency_global"].get("Percent", 0.0)),
                step=0.5,
            )
        st.session_state["contingency_global"] = {"Include": bool(cont_inc), "Percent": float(cont_pct)}

        st.divider()
        st.header("Report")
        detailed = st.checkbox("Include detailed discipline tables", value=True)

        if not REPORTLAB_OK:
            st.warning("PDF export disabled: install 'reportlab' via requirements.txt and reboot the app.")
        else:
            if st.button("Generate PDF report"):
                st.session_state["request_pdf"] = True

    st.markdown("### Building information")
    st.session_state["building_name"] = st.text_input("Building name", value=st.session_state["building_name"])
    st.session_state["building_address"] = st.text_input("Building address", value=st.session_state["building_address"])

    soft_global = st.session_state["soft_global"].copy()
    contingency_global = st.session_state["contingency_global"].copy()

    tab1, tab2 = st.tabs(["New build", "Refurbishment"])

    with tab1:
        a, b, c = st.tabs(["Scenario A", "Scenario B", "Scenario C"])
        with a:
            res_new_a = scenario_block("new_build", "A", lib_new, cities, disciplines, defaults, vat_default, soft_global, contingency_global)
        with b:
            res_new_b = scenario_block("new_build", "B", lib_new, cities, disciplines, defaults, vat_default, soft_global, contingency_global)
        with c:
            res_new_c = scenario_block("new_build", "C", lib_new, cities, disciplines, defaults, vat_default, soft_global, contingency_global)

    with tab2:
        a, b, c = st.tabs(["Scenario A", "Scenario B", "Scenario C"])
        with a:
            res_rep_a = scenario_block("refurbishment", "A", lib_rep, cities, disciplines, defaults, vat_default, soft_global, contingency_global)
        with b:
            res_rep_b = scenario_block("refurbishment", "B", lib_rep, cities, disciplines, defaults, vat_default, soft_global, contingency_global)
        with c:
            res_rep_c = scenario_block("refurbishment", "C", lib_rep, cities, disciplines, defaults, vat_default, soft_global, contingency_global)

    results = {
        "New build": {"A": res_new_a, "B": res_new_b, "C": res_new_c},
        "Refurbishment": {"A": res_rep_a, "B": res_rep_b, "C": res_rep_c},
    }

    # PDF generation request from sidebar
    if REPORTLAB_OK and st.session_state.get("request_pdf", False):
        try:
            pdf_bytes = build_pdf_report(
                building_name=st.session_state.get("building_name", ""),
                building_address=st.session_state.get("building_address", ""),
                results=results,
                soft_df=soft_global,
                contingency=contingency_global,
                detailed=bool(detailed),
            )
            st.session_state["pdf_report_bytes"] = pdf_bytes
        finally:
            st.session_state["request_pdf"] = False

    if REPORTLAB_OK and "pdf_report_bytes" in st.session_state:
        safe = (st.session_state.get("building_name", "").strip() or "building").replace(" ", "_")
        st.sidebar.download_button(
            "Download PDF report",
            data=st.session_state["pdf_report_bytes"],
            file_name=f"2026_Construction_Cost_Estimation_{safe}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )


if __name__ == "__main__":
    main()
