import os
import sqlite3
import asyncio
from datetime import datetime, timezone
from typing import Optional, Tuple, List

import discord
from discord import app_commands
from discord.ext import commands

# ---------------------------
# SETTINGS
# ---------------------------
DEBUG_LOG = True  # set False to silence debug prints

# Preconfigured allowed roles (can be overridden later with /set_allowed_roles)
DEFAULT_ALLOWED_ROLE_IDS = [1412958298705100830, 1412959217983164456, 1412961048092217485]

# DB path (override in env for cloud: DB_PATH=/data/wl_tracker.sqlite3)
DB_PATH = os.getenv("DB_PATH", "wl_tracker.sqlite3")

# Exact Unicode emojis
EMOJI_WIN = "✅"
EMOJI_LOSS = "❌"
EMOJI_PUSH = "🅿️"  # P Button (Squared) as Push

def dprint(*args):
    if DEBUG_LOG:
        print("[DEBUG]", *args)

# ---- Intents ----
INTENTS = discord.Intents.none()
INTENTS.guilds = True
INTENTS.members = True        # for display names on leaderboard
INTENTS.reactions = True      # for reaction events

BOT = commands.Bot(command_prefix="!", intents=INTENTS, help_command=None)
TREE = BOT.tree

# ---------------------------
# DB Helpers
# ---------------------------
def db_connect():
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=WAL;")
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db_connect()
    cur = con.cursor()
    # Basic config (kept for backwards compat; not used for multi-channel except roles)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS config (
        guild_id INTEGER PRIMARY KEY,
        slips_channel_id INTEGER,
        allowed_role_ids TEXT
    );
    """)
    # Raw results (one per slip message)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS results (
        guild_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL UNIQUE,
        channel_id INTEGER NOT NULL,
        slip_owner_id INTEGER NOT NULL,
        recorded_by_id INTEGER NOT NULL,
        outcome TEXT NOT NULL CHECK(outcome IN ('WIN','LOSS','PUSH')),
        created_at TEXT NOT NULL
    );
    """)
    # Multi-channel allowlist
    cur.execute("""
    CREATE TABLE IF NOT EXISTS channels (
        guild_id INTEGER NOT NULL,
        channel_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, channel_id)
    );
    """)
    # Manual adjustments / seeding
    cur.execute("""
    CREATE TABLE IF NOT EXISTS adjustments (
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        wins INTEGER NOT NULL DEFAULT 0,
        losses INTEGER NOT NULL DEFAULT 0,
        pushes INTEGER NOT NULL DEFAULT 0,
        note TEXT,
        created_at TEXT NOT NULL
    );
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_adj_guild_user ON adjustments(guild_id, user_id);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_res_guild_user ON results(guild_id, slip_owner_id);")
    con.commit()
    con.close()

# -------- config helpers --------
def get_allowed_roles(guild_id: int) -> List[int]:
    con = db_connect()
    cur = con.cursor()
    row = cur.execute("SELECT allowed_role_ids FROM config WHERE guild_id=?",(guild_id,)).fetchone()
    con.close()
    if row and row["allowed_role_ids"]:
        try:
            return [int(x) for x in row["allowed_role_ids"].split(",") if x.strip()]
        except Exception:
            return []
    return []

def set_allowed_roles(guild_id: int, role_ids: List[int]):
    con = db_connect()
    cur = con.cursor()
    role_str = ",".join(map(str, role_ids))
    cur.execute("""
    INSERT INTO config(guild_id, slips_channel_id, allowed_role_ids)
    VALUES(?,?,?)
    ON CONFLICT(guild_id) DO UPDATE SET allowed_role_ids=excluded.allowed_role_ids
    """, (guild_id, 0, role_str))
    con.commit()
    con.close()

def add_slips_channel(guild_id: int, channel_id: int):
    con = db_connect()
    cur = con.cursor()
    cur.execute("""
    INSERT OR IGNORE INTO channels(guild_id, channel_id) VALUES(?,?)
    """, (guild_id, channel_id))
    con.commit()
    con.close()

def remove_slips_channel(guild_id: int, channel_id: int) -> bool:
    con = db_connect()
    cur = con.cursor()
    cur.execute("DELETE FROM channels WHERE guild_id=? AND channel_id=?", (guild_id, channel_id))
    changed = cur.rowcount > 0
    con.commit()
    con.close()
    return changed

def list_slips_channels(guild_id: int) -> List[int]:
    con = db_connect()
    cur = con.cursor()
    rows = cur.execute("SELECT channel_id FROM channels WHERE guild_id=? ORDER BY channel_id", (guild_id,)).fetchall()
    con.close()
    return [r["channel_id"] for r in rows]

# -------- data helpers --------
def record_result(guild_id: int, message_id: int, channel_id: int, slip_owner_id: int, recorded_by_id: int, outcome: str) -> bool:
    con = db_connect()
    cur = con.cursor()
    try:
        cur.execute("""
        INSERT INTO results(guild_id, message_id, channel_id, slip_owner_id, recorded_by_id, outcome, created_at)
        VALUES(?,?,?,?,?,?,?)
        """, (guild_id, message_id, channel_id, slip_owner_id, recorded_by_id, outcome, datetime.now(timezone.utc).isoformat()))
        con.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    finally:
        con.close()
    return success

def seed_adjustment(guild_id: int, user_id: int, wins: int, losses: int, pushes: int, note: Optional[str] = None):
    con = db_connect()
    cur = con.cursor()
    cur.execute("""
    INSERT INTO adjustments(guild_id, user_id, wins, losses, pushes, note, created_at)
    VALUES(?,?,?,?,?,?,?)
    """, (guild_id, user_id, wins, losses, pushes, note or "", datetime.now(timezone.utc).isoformat()))
    con.commit()
    con.close()

def clear_user_all(guild_id: int, user_id: int) -> int:
    con = db_connect()
    cur = con.cursor()
    cur.execute("DELETE FROM results WHERE guild_id=? AND slip_owner_id=?", (guild_id, user_id))
    a = cur.rowcount
    cur.execute("DELETE FROM adjustments WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    b = cur.rowcount
    con.commit()
    con.close()
    return a + b

def wipe_all_guild(guild_id: int):
    con = db_connect()
    cur = con.cursor()
    cur.execute("DELETE FROM results WHERE guild_id=?", (guild_id,))
    cur.execute("DELETE FROM adjustments WHERE guild_id=?", (guild_id,))
    con.commit()
    con.close()

def get_user_stats(guild_id: int, user_id: int):
    con = db_connect()
    cur = con.cursor()
    r = cur.execute("""
        SELECT
          SUM(CASE WHEN outcome='WIN' THEN 1 ELSE 0 END) AS wins,
          SUM(CASE WHEN outcome='LOSS' THEN 1 ELSE 0 END) AS losses,
          SUM(CASE WHEN outcome='PUSH' THEN 1 ELSE 0 END) AS pushes
        FROM results WHERE guild_id=? AND slip_owner_id=?
    """, (guild_id, user_id)).fetchone()
    adj = cur.execute("""
        SELECT
          COALESCE(SUM(wins),0) AS wins,
          COALESCE(SUM(losses),0) AS losses,
          COALESCE(SUM(pushes),0) AS pushes
        FROM adjustments WHERE guild_id=? AND user_id=?
    """, (guild_id, user_id)).fetchone()
    con.close()
    wins = (r["wins"] or 0) + (adj["wins"] or 0)
    losses = (r["losses"] or 0) + (adj["losses"] or 0)
    pushes = (r["pushes"] or 0) + (adj["pushes"] or 0)
    denom = wins + losses
    win_pct = (wins / denom * 100.0) if denom > 0 else 0.0
    return wins, losses, pushes, win_pct

def get_leaderboard(guild_id: int, limit: int = 10):
    # SQLite-safe merge of results + adjustments
    con = db_connect()
    cur = con.cursor()
    res_rows = cur.execute("""
        SELECT slip_owner_id AS uid,
               SUM(CASE WHEN outcome='WIN' THEN 1 ELSE 0 END) AS r_wins,
               SUM(CASE WHEN outcome='LOSS' THEN 1 ELSE 0 END) AS r_losses,
               SUM(CASE WHEN outcome='PUSH' THEN 1 ELSE 0 END) AS r_pushes
        FROM results WHERE guild_id=?
        GROUP BY slip_owner_id
    """, (guild_id,)).fetchall()
    adj_rows = cur.execute("""
        SELECT user_id AS uid,
               COALESCE(SUM(wins),0) AS a_wins,
               COALESCE(SUM(losses),0) AS a_losses,
               COALESCE(SUM(pushes),0) AS a_pushes
        FROM adjustments WHERE guild_id=?
        GROUP BY user_id
    """, (guild_id,)).fetchall()
    con.close()
    merged = {}
    for r in res_rows:
        merged[int(r["uid"])] = [int(r["r_wins"] or 0), int(r["r_losses"] or 0), int(r["r_pushes"] or 0)]
    for a in adj_rows:
        uid = int(a["uid"])
        if uid not in merged:
            merged[uid] = [0,0,0]
        merged[uid][0] += int(a["a_wins"] or 0)
        merged[uid][1] += int(a["a_losses"] or 0)
        merged[uid][2] += int(a["a_pushes"] or 0)
    out = []
    for uid, (w,l,p) in merged.items():
        denom = w + l
        pct = (w*100.0/denom) if denom>0 else 0.0
        total = w + l + p
        out.append((uid, w, l, p, pct, total))
    out.sort(key=lambda x: (-x[4], -x[1], -x[5]))  # by win%, then wins, then total
    return out[:limit]

# ---------------------------
# Utils
# ---------------------------
def outcome_from_emoji(emoji: str) -> Optional[str]:
    if emoji == EMOJI_WIN:
        return "WIN"
    if emoji == EMOJI_LOSS:
        return "LOSS"
    if emoji == EMOJI_PUSH:
        return "PUSH"
    return None

async def reactor_allowed(member: discord.Member, guild_id: int) -> bool:
    configured = get_allowed_roles(guild_id)
    effective_ids = configured if configured else DEFAULT_ALLOWED_ROLE_IDS
    if not effective_ids:
        return True
    return any(role.id in effective_ids for role in member.roles)

# ---------------------------
# Events
# ---------------------------
@BOT.event
async def on_ready():
    init_db()
    try:
        await TREE.sync()
    except Exception as e:
        dprint("TREE.sync error:", e)
    print(f"Logged in as {BOT.user} (ID: {BOT.user.id})")

@BOT.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    dprint("raw_reaction_add", {
        "guild_id": payload.guild_id,
        "channel_id": payload.channel_id,
        "user_id": payload.user_id,
        "emoji": str(payload.emoji),
        "message_id": payload.message_id,
    })
    if payload.guild_id is None:
        return
    guild = BOT.get_guild(payload.guild_id)
    if guild is None:
        return

    # Channel must be in the configured list (if none set, ignore)
    allowed_channels = set(list_slips_channels(payload.guild_id))
    if not allowed_channels:
        # Back-compat fallback to single channel in config (if set)
        con = db_connect()
        row = con.execute("SELECT slips_channel_id FROM config WHERE guild_id=?", (payload.guild_id,)).fetchone()
        con.close()
        if row and row["slips_channel_id"] and payload.channel_id != row["slips_channel_id"]:
            dprint("ignored: not slips channel")
            return
        elif not row or not row["slips_channel_id"]:
            dprint("ignored: no slips channels configured")
            return
    else:
        if payload.channel_id not in allowed_channels:
            dprint("ignored: channel not in configured list")
            return

    outcome = outcome_from_emoji(str(payload.emoji))
    if outcome is None:
        dprint("ignored: emoji not mapped")
        return

    channel = guild.get_channel(payload.channel_id) or await guild.fetch_channel(payload.channel_id)
    try:
        message = await channel.fetch_message(payload.message_id)
    except (discord.NotFound, discord.Forbidden):
        dprint("fetch_message failed")
        return

    if payload.user_id == BOT.user.id:
        return

    reactor = guild.get_member(payload.user_id) or await guild.fetch_member(payload.user_id)
    if not await reactor_allowed(reactor, payload.guild_id):
        dprint("ignored: reactor not allowed by role")
        return

    slip_owner = message.author
    if slip_owner.bot:
        dprint("ignored: message author is a bot")
        return

    saved = record_result(
        guild_id=guild.id,
        message_id=message.id,
        channel_id=channel.id,
        slip_owner_id=slip_owner.id,
        recorded_by_id=reactor.id,
        outcome=outcome
    )
    if not saved:
        dprint("ignored: duplicate message id already recorded")
        return

    try:
        confirm = await channel.send(
            f"Recorded **{outcome}** for {slip_owner.mention} (reacted by {reactor.mention})."
        )
        await asyncio.sleep(3)
        await confirm.delete()
    except Exception as e:
        dprint("confirmation send/delete failed:", e)

# ---------------------------
# Slash Commands
# ---------------------------
@TREE.command(name="add_slips_channel", description="Allow reactions in this channel to be tracked.")
@app_commands.checks.has_permissions(manage_guild=True)
async def add_slips_channel_cmd(interaction: discord.Interaction, channel: discord.TextChannel):
    add_slips_channel(interaction.guild_id, channel.id)
    await interaction.response.send_message(f"✅ Added slips channel: {channel.mention}", ephemeral=True)

@TREE.command(name="remove_slips_channel", description="Stop tracking reactions in this channel.")
@app_commands.checks.has_permissions(manage_guild=True)
async def remove_slips_channel_cmd(interaction: discord.Interaction, channel: discord.TextChannel):
    ok = remove_slips_channel(interaction.guild_id, channel.id)
    if ok:
        await interaction.response.send_message(f"✅ Removed: {channel.mention}", ephemeral=True)
    else:
        await interaction.response.send_message(f"Channel wasn't configured: {channel.mention}", ephemeral=True)

@TREE.command(name="list_slips_channels", description="List channels currently tracked for slip reactions.")
@app_commands.checks.has_permissions(manage_guild=True)
async def list_slips_channels_cmd(interaction: discord.Interaction):
    ids = list_slips_channels(interaction.guild_id)
    if not ids:
        await interaction.response.send_message("No slips channels configured.", ephemeral=True)
        return
    mentions = []
    for cid in ids:
        ch = interaction.guild.get_channel(cid)
        mentions.append(ch.mention if ch else f"<#{cid}>")
    await interaction.response.send_message("Tracking: " + ", ".join(mentions), ephemeral=True)

@TREE.command(name="set_allowed_roles", description="Restrict who can record results by reactions (comma-separated IDs).")
@app_commands.checks.has_permissions(manage_guild=True)
async def set_allowed_roles_cmd(interaction: discord.Interaction, roles: str):
    try:
        role_ids = [int(x.strip()) for x in roles.split(",") if x.strip()]
    except Exception:
        await interaction.response.send_message("❌ Invalid role ID list. Use comma-separated numeric IDs.", ephemeral=True)
        return
    set_allowed_roles(interaction.guild_id, role_ids)
    await interaction.response.send_message(f"✅ Allowed role IDs set: {', '.join(map(str, role_ids)) or 'None (anyone)'}", ephemeral=True)

@TREE.command(name="seed", description="Add existing totals for a user (wins, losses, pushes).")
@app_commands.checks.has_permissions(manage_guild=True)
async def seed_cmd(interaction: discord.Interaction, user: discord.Member, wins: int, losses: int, pushes: int, note: Optional[str] = None):
    seed_adjustment(interaction.guild_id, user.id, max(0,wins), max(0,losses), max(0,pushes), note)
    await interaction.response.send_message(
        f"✅ Seeded for {user.mention}: +{wins}W +{losses}L +{pushes}P" + (f" ({note})" if note else ""),
        ephemeral=True
    )

@TREE.command(name="clear_user", description="Remove all data (results + seeds) for a user.")
@app_commands.checks.has_permissions(manage_guild=True)
async def clear_user_cmd(interaction: discord.Interaction, user: discord.Member):
    removed = clear_user_all(interaction.guild_id, user.id)
    await interaction.response.send_message(f"🗑️ Removed {removed} rows for {user.mention}.", ephemeral=True)

@TREE.command(name="wipe_all", description="Delete ALL data for this server. Type I_UNDERSTAND to confirm.")
@app_commands.checks.has_permissions(manage_guild=True)
async def wipe_all_cmd(interaction: discord.Interaction, confirmation: str):
    if confirmation != "I_UNDERSTAND":
        await interaction.response.send_message("❌ Confirmation mismatch. Type exactly: I_UNDERSTAND", ephemeral=True)
        return
    wipe_all_guild(interaction.guild_id)
    await interaction.response.send_message("🧹 All results and adjustments wiped for this server.", ephemeral=True)

@TREE.command(name="leaderboard", description="Show the top W-L-P and Win% leaderboard.")
async def leaderboard_cmd(interaction: discord.Interaction, limit: Optional[int] = 10):
    rows = get_leaderboard(interaction.guild_id, max(1, min(limit or 10, 25)))
    if not rows:
        await interaction.response.send_message("No results yet.", ephemeral=True)
        return

    lines = []
    lines.append("**Leaderboard (by Win%)**\n")
    lines.append("`Rank`  Name — Wins-Losses-Pushes  |  Win%  |  Total")
    rank = 1
    for (uid, wins, losses, pushes, win_pct, total) in rows:
        try:
            member = interaction.guild.get_member(uid) or await interaction.guild.fetch_member(uid)
            name = member.display_name if member else f"<@{uid}>"
        except Exception:
            name = f"<@{uid}>"
        line = f"`{rank:>2}.`  {name} — {wins}W-{losses}L-{pushes}P  |  {win_pct:.1f}%  |  {total}"
        lines.append(line)
        rank += 1

    await interaction.response.send_message("\n".join(lines))

@TREE.command(name="stats", description="Show a single user's W-L-P and Win%.")
async def stats_cmd(interaction: discord.Interaction, user: Optional[discord.Member] = None):
    user = user or interaction.user
    wins, losses, pushes, pct = get_user_stats(interaction.guild_id, user.id)
    await interaction.response.send_message(
        f"**{user.display_name}** — {wins}W-{losses}L-{pushes}P  |  **Win%:** {pct:.1f}%"
    )

@TREE.command(name="export_csv", description="Export all recorded results as a CSV file.")
@app_commands.checks.has_permissions(manage_guild=True)
async def export_csv_cmd(interaction: discord.Interaction):
    con = db_connect()
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    rows_r = cur.execute("SELECT * FROM results WHERE guild_id=? ORDER BY created_at ASC", (interaction.guild_id,)).fetchall()
    rows_a = cur.execute("SELECT * FROM adjustments WHERE guild_id=? ORDER BY created_at ASC", (interaction.guild_id,)).fetchall()
    con.close()

    import io, csv
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["type","guild_id","message_id","channel_id","slip_owner_id/user_id","recorded_by_id","outcome","wins","losses","pushes","note","created_at"])
    for r in rows_r:
        writer.writerow(["result", r["guild_id"], r["message_id"], r["channel_id"], r["slip_owner_id"], r["recorded_by_id"], r["outcome"], "", "", "", "", r["created_at"]])
    for a in rows_a:
        writer.writerow(["adjustment", a["guild_id"], "", "", a["user_id"], "", "", a["wins"], a["losses"], a["pushes"], a["note"], a["created_at"]])
    buf.seek(0)

    file = discord.File(io.BytesIO(buf.getvalue().encode("utf-8")), filename="cashbot_export.csv")
    await interaction.response.send_message("Here is your CSV export:", file=file, ephemeral=True)

# ---------------------------
# Run
# ---------------------------
def main():
    init_db()
    token = os.getenv("DISCORD_TOKEN")
    if not token and os.path.exists(".env"):
        for line in open(".env", "r", encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == "DISCORD_TOKEN" and not token:
                token = v.strip()
                break
    if not token:
        print("Set DISCORD_TOKEN env var or put it in .env")
        raise SystemExit(1)
    BOT.run(token)

if __name__ == "__main__":
    main()
