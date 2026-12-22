# Power BI – build and embed guide (Network Intelligence Hub)

Goal for today: a 3-page Power BI report on Databricks gold data, shown in the portal's **BI Dashboards** tab.
Time: about 45–60 minutes. No code and no Claude Code session needed.

**About the "Power BI SDK":** the Power BI JavaScript SDK (`powerbi-client`) only **embeds** reports. It doesn't build them.
Embedding with the SDK also needs an Entra ID app registration (usually an admin task). For today use the **secure embed link**
(Option A), which the portal already supports through `NIH_POWERBI_EMBED_URL`. SDK embedding is a later step (Part F).

---

## A. Connect Power BI Desktop to Databricks (10 min)

1. Power BI Desktop → **Get data → More… → Azure Databricks → Connect**.
2. Enter:
   - **Server hostname:** `adb-3666479212731434.14.azuredatabricks.net`
   - **HTTP path:** `/sql/1.0/warehouses/0419731c9b641b8d`
   - **Data connectivity mode:** **DirectQuery** (matches the deck: "live dashboards, DirectQuery")
3. Authentication: **Microsoft Entra ID** → Sign in (your company account) → Connect.
   Wake the warehouse first by opening the portal's Overview page, or by starting the warehouse in Databricks; otherwise the first load can time out.
4. Navigator → `dbx_migration_poc` → `nih_gold` → tick:
   - `mart_network_health_15m` (main table, site × 15 min)
   - `dim_site` (site name, area, ring, coordinates)
   → **Load**.
5. **Model view:** make sure there's a relationship `dim_site[site_id]` (1) → `mart_network_health_15m[site_id]` (*), single direction. Create it by dragging if it's missing.

## B. Measures (5 min)

Select `mart_network_health_15m` → **New measure**, and paste each line:

```DAX
Avg Drop % = AVERAGE ( mart_network_health_15m[sess_drop_rate_pct] )
Avg Loss % = AVERAGE ( mart_network_health_15m[csr_uplink_loss_pct] )
Max Loss % = MAX ( mart_network_health_15m[csr_uplink_loss_pct] )
Peak Util % = MAX ( mart_network_health_15m[csr_uplink_util_pct] )
Avg PRB % = AVERAGE ( mart_network_health_15m[prb_util_dl_pct] )
Active Alarms = SUM ( mart_network_health_15m[alarm_count_total] )
Care Contacts = SUM ( mart_network_health_15m[care_contact_count] )
Degraded Sites =
CALCULATE (
    DISTINCTCOUNT ( mart_network_health_15m[site_id] ),
    FILTER (
        mart_network_health_15m,
        mart_network_health_15m[sess_drop_rate_pct] > 1
            || mart_network_health_15m[csr_uplink_loss_pct] > 0.05
    )
)
```

Format: the % measures as decimal numbers with 2 decimals (they're already percentages, so don't use the % format, which would multiply by 100).
The thresholds (drop > 1%, loss > 0.05%) are the same ones the portal's detector uses.

## C. Three report pages (25–30 min)

Theme: **View → Themes → Customize current theme** → main colour `#1F4FD8`, background `#F8F8FF`, text `#0B1F4D`, font Segoe UI.
Add these to every page: a **Date slicer** on `ts_local` (Between) and a **Ring slicer** (`dim_site[ring_id]`).

### Page 1 – "Network health"
| Visual | Fields |
|---|---|
| 4 Cards | Avg Drop %, Avg Loss %, Active Alarms, Degraded Sites |
| Line chart | X: `ts_local` · Y: Avg Drop %, Avg Loss % |
| Map (or Scatter if maps are disabled) | Lat/Long from `dim_site` · Size: Active Alarms · Colour: Avg Drop % (green → red) |
| Table | `dim_site[site_name]`, `ring_id`, Avg Drop %, Max Loss %, Care Contacts (sorted by Max Loss %) |
Set the date slicer to **30 Oct 2026 16:00 → 23:30**.

### Page 2 – "Transport: Riverside East vs West" (the key visual)
| Visual | Fields |
|---|---|
| Line chart | X: `ts_local` · Y: Avg Loss % · Legend: `ring_id` · Filter ring_id ∈ {R3, R4} |
| Scatter chart | X: Peak Util % · Y: Max Loss % · Details: `site_id` · Legend: `ring_id` · Filter R3, R4 |
| Small multiples (optional) | Same line chart with the date filter 17 Oct vs 30 Oct evening |
Title: **"Same load, different behaviour: R3 loses packets, R4 doesn't."** Set the date slicer to 30 Oct 18:00–23:30, then show 17 Oct 18:00–23:30 (no loss on either ring) to make the point.

### Page 3 – "Alarms and customer impact"
| Visual | Fields |
|---|---|
| Stacked column | X: `ring_id` · Y: `alarm_count_critical`, `alarm_count_major`, `alarm_count_minor`, `alarm_count_warning` (Sum) |
| Bar chart | Y: `dim_site[site_name]` · X: Care Contacts (top 10) |
| Line chart | X: `ts_local` · Y: Active Alarms, Care Contacts |
| Card | `event_in_progress` (Max) labelled "Event in progress" |

Save the file as `powerbi/NetworkIntelligenceHub.pbix`. It's covered by .gitignore rules for the PBI cache only, so commit it if you want it versioned.

## D. Publish and set up credentials (5 min)

1. **Home → Publish** → choose your **Premium Per User** workspace.
2. In the Power BI service (app.powerbi.com) → workspace → the **semantic model** → **Settings → Data source credentials → Edit credentials** → Authentication **OAuth2** → Sign in.
   **Without this step the visuals show errors in the service.**
3. Open the report in the browser once and check that all 3 pages load.

## E. Show it in the portal (5 min)

1. In the report (service): **File → Embed report → Website or portal** → copy the **link** (it starts with `https://app.powerbi.com/reportEmbed?reportId=…`).
2. In `.env` add:
   ```
   NIH_POWERBI_EMBED_URL=https://app.powerbi.com/reportEmbed?reportId=...&autoAuth=true&ctid=...
   ```
3. Restart `just run-api` and open **BI Dashboards** in the portal. The first time, the frame asks you to sign in. Use your PPU account.
4. If sign-in loops inside the frame: sign in to app.powerbi.com in the **same browser** first, and allow third-party cookies for `app.powerbi.com` / `login.microsoftonline.com`.
5. Demo prep: open the BI tab once before the call so the warehouse and the report are warm.

## F. Later (not today): SDK embedding

For a seamless experience (no iframe sign-in, filters synced with the portal's replay clock):
- an Entra ID **app registration** (SPA, redirect `http://localhost:3000`, delegated scope `Report.Read.All`), which your tenant admin may need to approve
- `@azure/msal-browser` sign-in + `powerbi-client-react` `<PowerBIEmbed>` with `tokenType: Aad`, workspace ID + report ID
- set report filters from the portal's clock (`ts_local ≤ as_of`) through the SDK's `setFilters`

With PPU this is "embed for your organization" (viewers need Pro/PPU). "Embed for your customers" (no viewer licence) needs Fabric F or Premium P capacity.
