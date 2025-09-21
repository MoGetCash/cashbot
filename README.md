# CashBot (Slip Tracker) — Extended

**Features**
- Track via reactions in **multiple channels**: `/add_slips_channel #chan`, `/remove_slips_channel #chan`, `/list_slips_channels`
- **Manual seeding/import**: `/seed @user wins losses pushes [note]`
- **Clear data**: `/clear_user @user` or `/wipe_all I_UNDERSTAND`
- Leaderboard & stats combine **reaction results + manual adjustments**
- Role‑gated recorders (preconfigured and overrideable)
- Emoji mapping: ✅ Win, ❌ Loss, 🅿️ Push
- Cloud‑ready DB path via `DB_PATH` env (default `wl_tracker.sqlite3`)

## Commands
- Setup channels: `/add_slips_channel`, `/remove_slips_channel`, `/list_slips_channels`
- Roles: `/set_allowed_roles 123,456`
- Use: React with ✅ ❌ 🅿️ in tracked channels
- Stats: `/leaderboard [limit]`, `/stats [@user]`
- Data mgmt: `/seed @user W L P [note]`, `/clear_user @user`, `/wipe_all I_UNDERSTAND`
- Export: `/export_csv`

## Run locally
```bash
python -m venv venv
# Windows: venv\Scripts\Activate.ps1
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
# Provide token
#   Windows:  $env:DISCORD_TOKEN="YOUR_TOKEN"
#   macOS/Linux: export DISCORD_TOKEN="YOUR_TOKEN"
python bot.py
```

## Cloud hint (Render/Railway)
Set env:
- `DISCORD_TOKEN` = your token
- `DB_PATH` = `/data/wl_tracker.sqlite3`
Mount a persistent volume at `/data`.
