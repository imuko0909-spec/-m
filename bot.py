import os
import asyncio
import random
import sqlite3
import time
import discord
from discord import app_commands
from discord.ext import tasks
from aiohttp import web

# =========================
# サーバー設定
# =========================

GUILD = int(os.environ["GUILD_ID"])
VIP = int(os.environ["VIP_ROLE_ID"])
ADULT = int(os.environ["ADULT_ROLE_ID"])
MALE = int(os.environ["MALE_ROLE_ID"])
FEMALE = int(os.environ["FEMALE_ROLE_ID"])
CATEGORY = int(os.environ["CATEGORY_ID"])
REPORT = int(os.environ["REPORT_CHANNEL_ID"])
PANEL = int(os.environ["PANEL_CHANNEL_ID"])

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)

queue = {}
rooms = {}
lock = asyncio.Lock()
panel = None

# =========================
# ブロック情報
# =========================

db = sqlite3.connect(
    os.getenv("DB_PATH", "blocks.db")
)

db.execute("""
CREATE TABLE IF NOT EXISTS blocks (
    a INTEGER,
    b INTEGER,
    PRIMARY KEY(a, b)
)
""")
db.commit()


def blocked(a, b):
    return db.execute(
        "SELECT 1 FROM blocks WHERE "
        "(a=? AND b=?) OR (a=? AND b=?)",
        (a, b, b, a)
    ).fetchone() is not None


# =========================
# 利用資格の確認
# =========================

def eligible(member):
    ids = {r.id for r in member.roles}

    return (
        VIP in ids
        and ADULT in ids
        and ((MALE in ids) != (FEMALE in ids))
    )


def active(uid):
    return any(
        uid in room["users"]
        for room in rooms.values()
    )


# =========================
# 受付パネル
# =========================

def embed():
    count = sum(
        len(channel.members)
        for cid in rooms
        if isinstance(
            (channel := bot.get_channel(cid)),
            discord.VoiceChannel
        )
    )

    return discord.Embed(
        title="💎 裏ランダム個室",
        description=(
            "成人VIP限定・男女別ランダム通話\n\n"
            f"👥 待機人数：{len(queue)}名\n"
            f"💗 通話人数：{count}名\n\n"
            "参加者名は公開されません。\n"
            "管理者には個室が見えます。"
        ),
        color=0xc35b9c
    )


async def refresh():
    if panel:
        try:
            await panel.edit(
                embed=embed(),
                view=Reception()
            )
        except discord.HTTPException:
            pass


# =========================
# ランダムマッチング
# =========================

async def join(i, role):

    await i.response.defer(
        ephemeral=True,
        thinking=True
    )

    async with lock:

        member = i.user

        if (
            i.guild_id != GUILD
            or not isinstance(member, discord.Member)
            or not eligible(member)
            or role not in {r.id for r in member.roles}
        ):
            return await i.followup.send(
                "対象ロールが必要です。",
                ephemeral=True
            )

        if active(member.id):
            return await i.followup.send(
                "既に個室があります。",
                ephemeral=True
            )

        queue[member.id] = (
            role,
            time.monotonic()
        )

        candidates = []

        for uid, (r, t) in list(queue.items()):

            other = i.guild.get_member(uid)

            if (
                not other
                or not eligible(other)
                or r not in {x.id for x in other.roles}
                or time.monotonic() - t > 600
            ):
                queue.pop(uid, None)
                continue

            if (
                uid != member.id
                and r != role
                and not blocked(uid, member.id)
            ):
                candidates.append(other)

        if not candidates:

            await i.followup.send(
                "受付しました！\n"
                "10分以内にマッチすると"
                "個室が表示されます。",
                ephemeral=True
            )

            await refresh()
            return

        other = random.choice(candidates)
        category = i.guild.get_channel(CATEGORY)

        if not isinstance(
            category,
            discord.CategoryChannel
        ):
            return await i.followup.send(
                "個室カテゴリの設定エラーです。",
                ephemeral=True
            )

        # 参加者以外には個室を非表示

        overwrites = {
            i.guild.default_role:
                discord.PermissionOverwrite(
                    view_channel=False,
                    connect=False
                ),

            i.guild.me:
                discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    manage_channels=True
                )
        }

        for user in (member, other):

            overwrites[user] = (
                discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    speak=True
                )
            )

        try:

            channel = await i.guild.create_voice_channel(
                "裏ランダム個室",
                category=category,
                user_limit=2,
                overwrites=overwrites,
                reason="Random match"
            )

        except discord.HTTPException:

            return await i.followup.send(
                "個室生成に失敗しました。"
                "運営に連絡してください。",
                ephemeral=True
            )

        rooms[channel.id] = {
            "users": (member.id, other.id),
            "created": time.monotonic(),
            "entered": False
        }

        queue.pop(member.id, None)
        queue.pop(other.id, None)

        await i.followup.send(
            f"💗 マッチしました！\n{channel.mention}",
            ephemeral=True
        )

        for user in (member, other):

            try:
                await user.send(
                    "💗 マッチしました！\n"
                    f"{channel.jump_url}\n"
                    "DMが届かなくても"
                    "サーバーに個室が表示されます。"
                )

            except discord.HTTPException:
                pass

        await refresh()


# =========================
# 受付ボタン
# =========================

class Reception(discord.ui.View):

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="♂ 男性受付",
        style=discord.ButtonStyle.primary,
        custom_id="nove:male"
    )
    async def male(self, i, b):
        await join(i, MALE)

    @discord.ui.button(
        label="♀ 女性受付",
        style=discord.ButtonStyle.success,
        custom_id="nove:female"
    )
    async def female(self, i, b):
        await join(i, FEMALE)

    @discord.ui.button(
        label="待機キャンセル",
        style=discord.ButtonStyle.secondary,
        custom_id="nove:cancel"
    )
    async def cancel(self, i, b):

        async with lock:
            queue.pop(i.user.id, None)

        await i.response.send_message(
            "待機を解除しました。",
            ephemeral=True
        )

        await refresh()


# =========================
# ブロック機能
# =========================

@tree.command(
    name="block",
    description="指定ユーザーとのマッチングを拒否"
)
async def block(
    i: discord.Interaction,
    user: discord.Member
):

    if i.guild_id != GUILD or not eligible(i.user):
        return await i.response.send_message(
            "利用できません。",
            ephemeral=True
        )

    db.execute(
        "INSERT OR IGNORE INTO blocks VALUES (?,?)",
        (i.user.id, user.id)
    )

    db.commit()

    await i.response.send_message(
        "ブロックしました。",
        ephemeral=True
    )


# =========================
# ブロック解除
# =========================

@tree.command(
    name="unblock",
    description="ブロック解除"
)
async def unblock(
    i: discord.Interaction,
    user: discord.Member
):

    if i.guild_id != GUILD or not eligible(i.user):
        return await i.response.send_message(
            "利用できません。",
            ephemeral=True
        )

    db.execute(
        "DELETE FROM blocks WHERE a=? AND b=?",
        (i.user.id, user.id)
    )

    db.commit()

    await i.response.send_message(
        "ブロックを解除しました。",
        ephemeral=True
    )


# =========================
# 通報機能
# =========================

@tree.command(
    name="report",
    description="運営に非公開で通報"
)
async def report(
    i: discord.Interaction,
    user: discord.Member,
    reason: str
):

    if i.guild_id != GUILD or not eligible(i.user):
        return await i.response.send_message(
            "利用できません。",
            ephemeral=True
        )

    channel = bot.get_channel(REPORT)

    if not isinstance(channel, discord.TextChannel):
        return await i.response.send_message(
            "通報先が未設定です。",
            ephemeral=True
        )

    try:

        await channel.send(
            f"🚨 裏ランダム個室 通報\n"
            f"通報者：{i.user} ({i.user.id})\n"
            f"対象：{user} ({user.id})\n"
            f"理由：{reason[:1200]}",
            allowed_mentions=discord.AllowedMentions.none()
        )

    except discord.HTTPException:

        return await i.response.send_message(
            "送信失敗。運営に直接連絡してください。",
            ephemeral=True
        )

    await i.response.send_message(
        "運営に通報しました。",
        ephemeral=True
    )


# =========================
# 管理者用パネル設置
# =========================

@tree.command(
    name="setup",
    description="受付パネル設置"
)
@app_commands.default_permissions(administrator=True)
async def setup(i: discord.Interaction):

    global panel

    if (
        i.guild_id != GUILD
        or not i.user.guild_permissions.administrator
    ):
        return await i.response.send_message(
            "管理者専用です。",
            ephemeral=True
        )

    channel = bot.get_channel(PANEL)

    if not isinstance(channel, discord.TextChannel):
        return await i.response.send_message(
            "受付チャンネル設定エラー。",
            ephemeral=True
        )

    panel = await channel.send(
        embed=embed(),
        view=Reception()
    )

    await i.response.send_message(
        "受付パネルを設置しました。",
        ephemeral=True
    )


# =========================
# 個室自動削除
# =========================

async def cleanup(cid):

    channel = bot.get_channel(cid)

    if channel:

        try:
            await channel.delete(
                reason="Random room ended"
            )

        except discord.NotFound:
            pass

        except discord.HTTPException:
            return

    rooms.pop(cid, None)


@bot.event
async def on_voice_state_update(
    member,
    before,
    after
):

    async with lock:

        if after.channel and after.channel.id in rooms:
            rooms[after.channel.id]["entered"] = True

        if (
            before.channel
            and before.channel.id in rooms
            and not before.channel.members
        ):
            await cleanup(before.channel.id)

        await refresh()


# =========================
# 待機・個室の時間管理
# =========================

@tasks.loop(seconds=30)
async def sweep():

    async with lock:

        for uid, (_, t) in list(queue.items()):

            if time.monotonic() - t > 600:
                queue.pop(uid, None)

        for cid, room in list(rooms.items()):

            channel = bot.get_channel(cid)

            if not channel or (
                not channel.members
                and (
                    room["entered"]
                    or time.monotonic()
                    - room["created"] > 300
                )
            ):
                await cleanup(cid)

        await refresh()


# =========================
# Bot起動・個室復元
# =========================

@bot.event
async def on_ready():

    global panel

    if sweep.is_running():
        return

    category = bot.get_channel(CATEGORY)

    if isinstance(category, discord.CategoryChannel):

        for channel in category.voice_channels:

            if channel.name != "裏ランダム個室":
                continue

            users = tuple(
                user.id
                for user, permission
                in channel.overwrites.items()
                if isinstance(user, discord.Member)
                and not user.bot
                and permission.view_channel is True
            )

            if len(users) == 2:

                rooms[channel.id] = {
                    "users": users,
                    "created": time.monotonic(),
                    "entered": bool(channel.members)
                }

    channel = bot.get_channel(PANEL)

    if isinstance(channel, discord.TextChannel):

        async for message in channel.history(limit=50):

            if message.author == bot.user and message.components:
                panel = message
                break

    bot.add_view(Reception())

    tree.copy_global_to(
        guild=discord.Object(id=GUILD)
    )

    await tree.sync(
        guild=discord.Object(id=GUILD)
    )

    sweep.start()

    await refresh()


# =========================
# Render用Webサーバー
# =========================

async def main():

    app = web.Application()

    app.router.add_get(
        "/",
        lambda request: web.Response(
            text="Noveria bot"
        )
    )

    runner = web.AppRunner(app)

    await runner.setup()

    await web.TCPSite(
        runner,
        "0.0.0.0",
        int(os.getenv("PORT", "10000"))
    ).start()

    await bot.start(
        os.environ["DISCORD_TOKEN"]
    )


asyncio.run(main())
