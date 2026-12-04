import os
import hmac
import streamlit as st
import pandas as pd
from pathlib import Path
from nexus.db import (backup_download, USE_PG, init_db, upsert_buyers, get_buyers, update_status, get_stats, add_activity,
                      get_activities, STATUSES, ACTIVITY_TYPES, DNC)
from nexus.importer import read_upload
from nexus.scoring import score_buyer
from nexus.ai import generate_buyer_brief, ai_is_configured

st.set_page_config(page_title="NEXUS AI Buyer Hunter", page_icon="🌐", layout="wide")

# --- Login gate: active whenever APP_PASSWORD is set (always set it on a server) ---
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
if APP_PASSWORD and not st.session_state.get("auth_ok"):
    st.title("🌐 NEXUS AI BUYER HUNTER")
    with st.form("login"):
        pw = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in"):
            if hmac.compare_digest(pw.encode(), APP_PASSWORD.encode()):
                st.session_state["auth_ok"] = True
                st.rerun()
            else:
                st.error("Wrong password.")
    st.stop()

init_db()

st.title("🌐 NEXUS AI BUYER HUNTER")
st.caption("Global B2B sourcing intelligence · MVP 1.2")

buyers = get_buyers()
stats = get_stats()
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Total leads", stats["total"])
c2.metric("Hot leads", stats["hot"])
c3.metric("Verified companies", stats["verified"])
c4.metric("Open follow-ups", stats["followups"])
c5.metric("Do not contact", stats["dnc"])

tab1, tab2, tab3, tab4 = st.tabs(["Buyer pipeline", "Import leads", "AI buyer analyst", "Settings & data"])

with tab1:
    st.subheader("Buyer pipeline")
    if buyers.empty:
        st.info("No buyers yet. Import a CSV file in the Import leads tab or add a buyer manually.")
    else:
        f1, f2, f3, f4 = st.columns(4)
        countries = ["All"] + sorted([x for x in buyers["country"].dropna().unique() if x])
        sources = ["All"] + sorted([x for x in buyers["source"].dropna().unique() if x])
        selected_country = f1.selectbox("Country", countries)
        selected_tier = f2.selectbox("Lead tier", ["All", "Hot", "Warm", "Cold"])
        selected_status = f3.selectbox("Status", ["All"] + sorted(buyers["status"].dropna().unique().tolist()))
        selected_source = f4.selectbox("Source", sources)
        show_dnc = st.checkbox("Show 'Do not contact' buyers (they are always excluded from CSV export)", value=False)
        view = buyers.copy()
        if selected_country != "All": view = view[view["country"] == selected_country]
        if selected_tier != "All": view = view[view["lead_tier"] == selected_tier]
        if selected_status != "All": view = view[view["status"] == selected_status]
        if selected_source != "All": view = view[view["source"] == selected_source]
        if not show_dnc and selected_status != DNC: view = view[view["status"] != DNC]
        cols = ["company", "country", "website", "buyer_type", "product_interest", "email", "lead_score", "lead_tier", "status", "source"]
        st.dataframe(view[cols], width="stretch", hide_index=True)
        st.download_button("Download filtered leads as CSV", view[view["status"] != DNC].to_csv(index=False).encode("utf-8-sig"),
                           "nexus_buyers_export.csv", "text/csv")
        st.divider()
        st.subheader("Buyer detail, status and activity log")
        options = {f'{r["company"]} — {r["country"]} (#{r["id"]})': int(r["id"]) for _, r in buyers.iterrows()}
        chosen = st.selectbox("Select buyer", list(options.keys()))
        bid = options[chosen]
        current = buyers[buyers["id"] == bid].iloc[0]
        st.caption(f"Current status: **{current['status']}** · Score {current['lead_score']} ({current['lead_tier']})")
        if current["status"] == DNC:
            st.error("This buyer is marked 'Do not contact'. Outreach logging is blocked.")

        s1, s2 = st.columns([3, 1])
        new_status = s1.selectbox("New status", STATUSES, index=STATUSES.index(current["status"]) if current["status"] in STATUSES else 0)
        s2.write(""); s2.write("")
        if s2.button("Save status"):
            update_status(bid, new_status)
            st.success("Status updated.")
            st.rerun()

        with st.form("activity_form", clear_on_submit=True):
            a1, a2 = st.columns([1, 3])
            act_type = a1.selectbox("Activity", ACTIVITY_TYPES)
            note = a2.text_input("Note (subject line, what they said, next step)")
            if st.form_submit_button("Log activity"):
                try:
                    add_activity(bid, act_type, note)
                    st.success("Logged.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))
        history = get_activities(bid)
        if history.empty:
            st.caption("No activity logged yet.")
        else:
            st.dataframe(history, width="stretch", hide_index=True)

with tab2:
    st.subheader("Import buyer leads")
    st.write("Upload a CSV or Excel file. Existing buyers are matched by company name + country (ignoring GmbH/Ltd/LLC, spelling of country) or by website domain. Existing values are never overwritten, and status is never reset.")
    template = pd.DataFrame([{
        "company":"Example Importer GmbH", "country":"Germany", "website":"https://example.com",
        "email":"buyer@example.com", "contact_person":"Purchasing Manager", "buyer_type":"Importer",
        "product_interest":"commercial furniture", "hs_code":"9403", "purchase_activity":"Imported furniture",
        "last_activity_date":"2026-10-01", "source":"Manual research", "source_url":"",
        "rfq_text":"Looking for 500 units of commercial chairs", "verified":"false"
    }])
    st.download_button("Download CSV template", template.to_csv(index=False).encode("utf-8-sig"),
                       "nexus_import_template.csv", "text/csv")
    upload = st.file_uploader("Choose CSV or Excel", type=["csv", "xlsx", "xls"])
    if upload:
        try:
            df = read_upload(upload)
            st.write("Preview", df.head(10))
            if st.button("Import records", type="primary"):
                new, updated, skipped = upsert_buyers(df)
                st.success(f"{new} new, {updated} merged into existing buyers, {skipped} skipped (no company name).")
                st.rerun()
        except Exception as e:
            st.error(f"Could not read file: {e}")

    st.divider()
    st.subheader("Add buyer manually")
    with st.form("manual_buyer"):
        a, b = st.columns(2)
        company = a.text_input("Company name *")
        country = b.text_input("Country")
        website = a.text_input("Website")
        email = b.text_input("Business email")
        product = a.text_input("Product interest")
        source = b.text_input("Lead source", value="Manual")
        submitted = st.form_submit_button("Add buyer")
        if submitted:
            if not company.strip():
                st.error("Company name is required.")
            else:
                manual = pd.DataFrame([{"company":company, "country":country, "website":website,
                                        "email":email, "product_interest":product, "source":source}])
                new, updated, _ = upsert_buyers(manual)
                st.success("Buyer saved." if new else "Already in your database; blank fields were filled in.")
                st.rerun()

with tab3:
    st.subheader("AI buyer analyst")
    st.caption("AI analysis uses only the buyer information already stored in your database.")
    if not ai_is_configured():
        st.warning("OpenAI API key not configured. Add OPENAI_API_KEY to your .env file to enable AI analysis.")
    if buyers.empty:
        st.info("Import at least one buyer first.")
    else:
        buyer_options = {f'{r["company"]} — {r["country"]} (score {r["lead_score"]})': int(r["id"]) for _, r in buyers.iterrows()}
        selected = st.selectbox("Choose buyer to analyze", list(buyer_options.keys()), key="ai_buyer")
        row = buyers[buyers["id"] == buyer_options[selected]].iloc[0].to_dict()
        st.json({k: row.get(k) for k in ["company","country","website","buyer_type","product_interest","purchase_activity","rfq_text","source"]})
        if row.get("status") == DNC:
            st.error("Marked 'Do not contact'. Brief and email draft are disabled.")
        if st.button("Generate AI buyer brief", disabled=(not ai_is_configured()) or row.get("status") == DNC):
            with st.spinner("Analyzing buyer..."):
                try:
                    st.markdown(generate_buyer_brief(row))
                except Exception as e:
                    st.error(f"AI request failed: {e}")

with tab4:
    st.subheader("Configuration")
    st.write("The app runs locally. API credentials are read from your local .env file and are never stored in the buyer database.")
    st.write("OpenAI API:", "Configured" if ai_is_configured() else "Not configured")
    st.write("Database:", "Postgres (hosted)" if USE_PG else "SQLite local file at `data/nexus.db`")
    st.write("Connector status: CSV/manual import active. Trade-platform connectors require authorized API credentials or licensed exports.")
    st.subheader("Backup")
    st.write("Download a full copy of your database. Do this regularly, and before every update.")
    bdata, bname, bmime = backup_download()
    st.download_button("Download backup", bdata, bname, bmime)
    st.subheader("Data governance")
    st.markdown("- Store only business contact data you are authorized to use.\n- Respect platform terms, privacy laws, opt-outs and do-not-contact requests.\n- Keep the source URL and collection date for every lead.\n- Do not treat customs activity as proof of current buying intent.")
