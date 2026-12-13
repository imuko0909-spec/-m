import os
import io
import json
import time
import random
import asyncio
import discord
from discord import app_commands
from discord.ext import tasks
from aiohttp import web

TOKEN = os.environ["DISCORD_TOKEN"]

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)

servers = {}
locks = {}
ready = False

WAIT_TIME = 600
ROOM_TIME = 300
ROOM_NAME = "裏ランダム個室"


# =========================
# サーバー別管理
# =========================

def get_lock(guild_id):
    if guild_id not in locks:
        locks[guild_id] = asyncio.Lock()
    return locks[guild_id]


def get_data(guild_id):
    return servers.get(guild_id)


def private_channel(channel):
    guild = channel.guild

    return not any(
        channel.permissions_for(member).view_channel
        for member in guild.members
        if not member.guild_permissions.administrator
        and member.id != bot.user.id
    )


# =========================
# 設定の永続保存
# =========================

async def save(guild):
    data = get_data(guild.id)
    storage = guild.get_channel(data["storage"])

    if not storage or not private_channel(storage):
        raise RuntimeError("保存先の権限エラー")

    payload = json.dumps({
        "config": data["config"],
        "blocks": [list(x) for x in data["blocks"]]
    }, ensure_ascii=False).encode("utf-8")

    await storage.send(
        "Bot設定バックアップ",
        file=discord.File(
            io.BytesIO(payload),
            filename="settings.json"
        )
    )


async def load(guild):

    storage = discord.utils.get(
        guild.text_channels,
        name="nove-bot-storage"
    )

    if storage is None:
        storage = await guild.create_text_channel(
            "nove-bot-storage",
            overwrites={
                guild.default_role:
                    discord.PermissionOverwrite(
                        view_channel=False
                    ),
                guild.me:
                    discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                        read_message_history=True,
                        attach_files=True
                    )
            }
        )

    if not private_channel(storage):
        raise RuntimeError("保存先が公開されています")

    data = {
        "config": {},
        "blocks": set(),
        "queue": {},
        "rooms": {},
        "storage": storage.id,
        "panel": None
    }

    async for message in storage.history(limit=100):

        if message.author.id != bot.user.id:
            continue

        for attachment in message.attachments:

            if attachment.filename != "settings.json":
                continue

            raw = await attachment.read()
            saved = json.loads(raw)

            data["config"] = saved.get("config", {})
            data["blocks"] = {
                tuple(x)
                for x in saved.get("blocks", [])
            }

            break

        else:
            continue

        break

    servers[guild.id] = data

    config = data["config"]

    # 再起動時の個室復元

    for channel in guild.voice_channels:

        if channel.name != ROOM_NAME:
            continue

        if channel.category_id != config.get("category"):
            continue

        users = tuple(
            member.id
            for member, permission
            in channel.overwrites.items()
            if isinstance(member, discord.Member)
            and not member.bot
            and permission.view_channel is True
        )

        if len(users) == 2:
            data["rooms"][channel.id] = {
                "users": users,
                "created": time.monotonic(),
                "entered": bool(channel.members)
            }

    channel = guild.get_channel(
        config.get("panel_channel", 0)
    )

    if isinstance(channel, discord.TextChannel):
        try:
            data["panel"] = await channel.fetch_message(
                config["panel_message"]
            )
        except (discord.HTTPException, KeyError):
            pass


# =========================
# 利用資格
# =========================

def eligible(member):

    if not isinstance(member, discord.Member):
        return False

    data = get_data(member.guild.id)

    if not data or member.bot:
        return False

    config = data["config"]
    ids = {role.id for role in member.roles}

    return (
        config.get("vip") in ids
        and config.get("adult") in ids
        and (
            (config.get("male") in ids)
            != (config.get("female") in ids)
        )
    )


def active(data, uid):
    return any(
        uid in room["users"]
        for room in data["rooms"].values()
    )


def blocked(data, a, b):
    return (
        (a, b) in data["blocks"]
        or (b, a) in data["blocks"]
    )


async def reply(i, text):

    if i.response.is_done():
        await i.followup.send(
            text, ephemeral=True
        )
    else:
        await i.response.send_message(
            text, ephemeral=True
        )


async def admin(i):

    if (
        not i.guild
        or not isinstance(i.user, discord.Member)
        or not i.user.guild_permissions.administrator
    ):
        await reply(i, "管理者専用です。")
        return False

    if not get_data(i.guild.id):
        await reply(i, "Botの初期化が完了していません。")
        return False

    return True


# =========================
# ロール・カテゴリ設定
# =========================

async def set_value(i, key, value):

    if not await admin(i):
        return

    await i.response.defer(ephemeral=True)

    data = get_data(i.guild.id)

    async with get_lock(i.guild.id):

        if data["rooms"]:
            return await reply(
                i, "通話個室がなくなってから設定してください。"
            )

        old = data["config"].copy()
        data["config"][key] = value

        try:
            await save(i.guild)
        except Exception:
            data["config"] = old
            return await reply(i, "設定保存に失敗しました。")

        data["queue"].clear()

    await refresh(i.guild)
    await reply(i, "設定を保存しました！")


async def set_role(i, key, role):

    if role.is_default() or role.managed:
        return await reply(
            i, "このロールは指定できません。"
        )

    await set_value(i, key, role.id)


@tree.command(
    name="setvip",
    description="VIPロールを設定"
)
@app_commands.default_permissions(administrator=True)
async def setvip(
    i: discord.Interaction,
    role: discord.Role
):
    await set_role(i, "vip", role)


@tree.command(
    name="setadult",
    description="成人ロールを設定"
)
@app_commands.default_permissions(administrator=True)
async def setadult(
    i: discord.Interaction,
    role: discord.Role
):
    await set_role(i, "adult", role)


@tree.command(
    name="setmale",
    description="男性ロールを設定"
)
@app_commands.default_permissions(administrator=True)
async def setmale(
    i: discord.Interaction,
    role: discord.Role
):
    await set_role(i, "male", role)


@tree.command(
    name="setfemale",
    description="女性ロールを設定"
)
@app_commands.default_permissions(administrator=True)
async def setfemale(
    i: discord.Interaction,
    role: discord.Role
):
    await set_role(i, "female", role)


@tree.command(
    name="setcategory",
    description="個室生成カテゴリを設定"
)
@app_commands.default_permissions(administrator=True)
async def setcategory(
    i: discord.Interaction,
    category: discord.CategoryChannel
):
    await set_value(i, "category", category.id)


@tree.command(
    name="setreport",
    description="通報先チャンネルを設定"
)
@app_commands.default_permissions(administrator=True)
async def setreport(
    i: discord.Interaction,
    channel: discord.TextChannel
):

    if not await admin(i):
        return

    if not private_channel(channel):
        return await reply(
            i, "管理者専用の非公開チャンネルを指定してください。"
        )

    await set_value(i, "report", channel.id)


# =========================
# 設定確認
# =========================

@tree.command(
    name="settings",
    description="現在の設定を確認"
)
@app_commands.default_permissions(administrator=True)
async def settings(i: discord.Interaction):

    if not await admin(i):
        return

    config = get_data(i.guild.id)["config"]

    lines = []

    for key, label in [
        ("vip", "VIP"),
        ("adult", "成人"),
        ("male", "男性"),
        ("female", "女性")
    ]:
        value = config.get(key)
        text = f"<@&{value}>" if value else "未設定"
        lines.append(f"{label}：{text}")

    for key, label in [
        ("category", "個室カテゴリ"),
        ("report", "通報先"),
        ("panel_channel", "受付場所")
    ]:
        value = config.get(key)
        text = f"<#{value}>" if value else "未設定"
        lines.append(f"{label}：{text}")

    await reply(i, "\n".join(lines))


# =========================
# 受付パネル
# =========================

def make_embed(guild):

    data = get_data(guild.id)

    count = sum(
        len(channel.members)
        for cid in data["rooms"]
        if isinstance(
            (channel := guild.get_channel(cid)),
            discord.VoiceChannel
        )
    )

    embed = discord.Embed(
        title="💎 裏ランダム個室専用",
        description=(
            "成人VIPメンバー限定\n"
            "男女別ランダムマッチング\n\n"
            "受付ボタンを押してください。\n"
            "お相手は自動で選ばれます。\n"
            "参加者名は一般公開されません。\n"
            "管理者には個室が見えます。"
        ),
        color=0xff69b4
    )

    embed.add_field(
        name="👥 待機人数",
        value=f'{len(data["queue"])}名',
        inline=True
    )

    embed.add_field(
        name="💗 通話人数",
        value=f"{count}名",
        inline=True
    )

    embed.set_footer(
        text="迷惑行為は /report で通報してください"
    )

    return embed


async def refresh(guild):

    data = get_data(guild.id)

    if data and data["panel"]:
        try:
            await data["panel"].edit(
                embed=make_embed(guild)
            )
        except discord.HTTPException:
            pass


# =========================
# ランダムマッチング
# =========================

async def join(i, gender):

    await i.response.defer(ephemeral=True)

    if not i.guild or not eligible(i.user):
        return await reply(
            i, "成人VIP・性別ロールが必要です。"
        )

    guild = i.guild
    data = get_data(guild.id)

    async with get_lock(guild.id):

        config = data["config"]

        if not all(
            config.get(key)
            for key in (
                "vip", "adult", "male",
                "female", "category", "report"
            )
        ):
            return await reply(
                i, "運営の設定が完了していません。"
            )

        if len({
            config["vip"], config["adult"],
            config["male"], config["female"]
        }) != 4:
            return await reply(
                i, "ロール設定が重複しています。"
            )

        if not eligible(i.user):
            return await reply(i, "利用資格がありません。")

        if config[gender] not in {
            role.id for role in i.user.roles
        }:
            return await reply(
                i, "性別ロールが一致しません。"
            )

        if active(data, i.user.id):
            return await reply(
                i, "既に個室があります。"
            )

        category = guild.get_channel(
            config["category"]
        )

        report_channel = guild.get_channel(
            config["report"]
        )

        if not isinstance(
            category, discord.CategoryChannel
        ):
            return await reply(i, "カテゴリ設定エラー。")

        if (
            not isinstance(report_channel, discord.TextChannel)
            or not private_channel(report_channel)
        ):
            return await reply(i, "通報先の設定エラー。")

        data["queue"][i.user.id] = (
            gender,
            time.monotonic()
        )

        candidates = []

        for uid, (g, t) in list(data["queue"].items()):

            member = guild.get_member(uid)

            if (
                not eligible(member)
                or config.get(g) not in {
                    role.id for role in member.roles
                }
                or time.monotonic() - t > WAIT_TIME
                or active(data, uid)
            ):
                data["queue"].pop(uid, None)
                continue

            if (
                uid != i.user.id
                and g != gender
                and not blocked(data, uid, i.user.id)
            ):
                candidates.append(member)

        if not candidates:
            await refresh(guild)
            return await reply(
                i, "待機受付完了！\n待機時間は10分です。"
            )

        other = random.choice(candidates)

        overwrites = {
            guild.default_role:
                discord.PermissionOverwrite(
                    view_channel=False,
                    connect=False
                ),

            guild.me:
                discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    manage_channels=True
                )
        }

        for member in (i.user, other):

            overwrites[member] = (
                discord.PermissionOverwrite(
                    view_channel=True,
                    connect=True,
                    speak=True,
                    create_instant_invite=False,
                    manage_channels=False,
                    manage_permissions=False,
                    move_members=False
                )
            )

        try:
            channel = await guild.create_voice_channel(
                ROOM_NAME,
                category=category,
                user_limit=2,
                overwrites=overwrites,
                reason="裏ランダムマッチング"
            )

        except discord.HTTPException:
            data["queue"].pop(i.user.id, None)
            await refresh(guild)
            return await reply(
                i, "個室作成に失敗しました。"
            )

        data["rooms"][channel.id] = {
            "users": (i.user.id, other.id),
            "created": time.monotonic(),
            "entered": False
        }

        data["queue"].pop(i.user.id, None)
        data["queue"].pop(other.id, None)

        await refresh(guild)

    await reply(
        i,
        f"💗 マッチング成立！\n{channel.mention}"
    )

    for member in (i.user, other):
        try:
            await member.send(
                f"💗 マッチング成立！\n"
                f"サーバー：{guild.name}\n"
                f"{channel.jump_url}\n"
                "5分以内に入室してください。"
            )
        except discord.HTTPException:
            pass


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
    async def male(self, i, button):
        await join(i, "male")

    @discord.ui.button(
        label="♀ 女性受付",
        style=discord.ButtonStyle.success,
        custom_id="nove:female"
    )
    async def female(self, i, button):
        await join(i, "female")

    @discord.ui.button(
        label="待機キャンセル",
        style=discord.ButtonStyle.secondary,
        custom_id="nove:cancel"
    )
    async def cancel(self, i, button):

        await i.response.defer(ephemeral=True)

        if not i.guild:
            return await reply(i, "サーバー内で利用してください。")

        data = get_data(i.guild.id)

        if not data:
            return await reply(i, "起動準備中です。")

        async with get_lock(i.guild.id):
            data["queue"].pop(i.user.id, None)

        await reply(i, "待機をキャンセルしました。")
        await refresh(i.guild)


# =========================
# 受付パネル設置
# =========================

@tree.command(
    name="setup",
    description="受付パネルを設置"
)
@app_commands.default_permissions(administrator=True)
async def setup(i: discord.Interaction):

    if not await admin(i):
        return

    if not isinstance(i.channel, discord.TextChannel):
        return await reply(
            i, "テキストチャンネルで実行してください。"
        )

    await i.response.defer(ephemeral=True)

    data = get_data(i.guild.id)

    async with get_lock(i.guild.id):

        new_panel = await i.channel.send(
            embed=make_embed(i.guild),
            view=Reception()
        )

        old = data["config"].copy()

        data["config"]["panel_channel"] = i.channel.id
        data["config"]["panel_message"] = new_panel.id

        try:
            await save(i.guild)
        except Exception:
            data["config"] = old
            await new_panel.delete()
            return await reply(i, "設定保存に失敗しました。")

        if data["panel"]:
            try:
                await data["panel"].edit(view=None)
            except discord.HTTPException:
                pass

        data["panel"] = new_panel

    await reply(i, "受付パネルを設置しました！")


# =========================
# ブロック・解除
# =========================

async def change_block(i, user, remove=False):

    if not eligible(i.user):
        return await reply(i, "利用できません。")

    if user.id == i.user.id or user.bot:
        return await reply(
            i, "指定できないユーザーです。"
        )

    await i.response.defer(ephemeral=True)

    data = get_data(i.guild.id)

    async with get_lock(i.guild.id):

        old = data["blocks"].copy()
        pair = (i.user.id, user.id)

        if remove:
            data["blocks"].discard(pair)
        else:
            data["blocks"].add(pair)

        try:
            await save(i.guild)
        except Exception:
            data["blocks"] = old
            return await reply(i, "保存に失敗しました。")

    await reply(
        i,
        "ブロックを解除しました。"
        if remove else
        "今後のマッチングを拒否しました。"
    )


@tree.command(
    name="block",
    description="相手をブロック"
)
async def block(
    i: discord.Interaction,
    user: discord.Member
):
    await change_block(i, user)


@tree.command(
    name="unblock",
    description="ブロック解除"
)
async def unblock(
    i: discord.Interaction,
    user: discord.Member
):
    await change_block(i, user, True)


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

    if not eligible(i.user):
        return await reply(i, "利用できません。")

    data = get_data(i.guild.id)

    channel = i.guild.get_channel(
        data["config"].get("report", 0)
    )

    if (
        not isinstance(channel, discord.TextChannel)
        or not private_channel(channel)
    ):
        return await reply(
            i, "通報先の設定エラーです。"
        )

    await i.response.defer(ephemeral=True)

    embed = discord.Embed(
        title="🚨 裏ランダム個室 通報",
        color=0xff0000
    )

    embed.add_field(
        name="通報者",
        value=f"{i.user} ({i.user.id})",
        inline=False
    )

    embed.add_field(
        name="対象者",
        value=f"{user} ({user.id})",
        inline=False
    )

    embed.add_field(
        name="通報理由",
        value=reason[:1000],
        inline=False
    )

    try:
        await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none()
        )
    except discord.HTTPException:
        return await reply(i, "通報に失敗しました。")

    await reply(i, "運営に通報しました。")


# =========================
# 個室自動削除
# =========================

async def cleanup(guild, cid):

    data = get_data(guild.id)
    channel = guild.get_channel(cid)

    if channel:
        try:
            await channel.delete(
                reason="裏ランダム個室終了"
            )
        except discord.NotFound:
            pass
        except discord.HTTPException:
            return

    data["rooms"].pop(cid, None)


@bot.event
async def on_voice_state_update(
    member, before, after
):

    guild = member.guild
    data = get_data(guild.id)

    if not data:
        return

    if before.channel == after.channel:
        return

    async with get_lock(guild.id):

        if (
            after.channel
            and after.channel.id in data["rooms"]
        ):
            room = data["rooms"][after.channel.id]

            if (
                member.id not in room["users"]
                or not eligible(member)
            ):
                try:
                    await member.move_to(None)
                except discord.HTTPException:
                    pass
            else:
                room["entered"] = True

        if (
            before.channel
            and before.channel.id in data["rooms"]
            and not before.channel.members
        ):
            await cleanup(guild, before.channel.id)

        await refresh(guild)


# =========================
# 時間管理
# =========================

@tasks.loop(seconds=30)
async def sweep():

    for guild in list(bot.guilds):

        data = get_data(guild.id)

        if not data:
            continue

        try:
            async with get_lock(guild.id):

                for uid, (_, t) in list(
                    data["queue"].items()
                ):
                    if (
                        time.monotonic() - t > WAIT_TIME
                        or not eligible(guild.get_member(uid))
                    ):
                        data["queue"].pop(uid, None)

                for cid, room in list(
                    data["rooms"].items()
                ):

                    channel = guild.get_channel(cid)

                    if not channel:
                        data["rooms"].pop(cid, None)
                        continue

                    if not all(
                        eligible(guild.get_member(uid))
                        for uid in room["users"]
                    ):
                        await cleanup(guild, cid)
                        continue

                    if (
                        not channel.members
                        and (
                            room["entered"]
                            or time.monotonic()
                            - room["created"] > ROOM_TIME
                        )
                    ):
                        await cleanup(guild, cid)

                await refresh(guild)

        except Exception as error:
            print(f"Cleanup error: {guild.id}: {error}")


# =========================
# サーバー参加・退出
# =========================

@bot.event
async def on_guild_join(guild):

    try:
        await load(guild)

        tree.copy_global_to(guild=guild)
        await tree.sync(guild=guild)

        await refresh(guild)

    except Exception as error:
        print(f"Guild setup error: {guild.id}: {error}")


@bot.event
async def on_guild_remove(guild):

    servers.pop(guild.id, None)
    locks.pop(guild.id, None)


# =========================
# Bot起動
# =========================

@bot.event
async def on_ready():

    global ready

    if ready:
        return

    bot.add_view(Reception())

    for guild in bot.guilds:

        try:
            await load(guild)

            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)

            await refresh(guild)

        except Exception as error:
            print(f"Startup error: {guild.id}: {error}")

    if not sweep.is_running():
        sweep.start()

    ready = True

    print(f"Bot起動完了: {bot.user}")
    print(f"参加サーバー数: {len(bot.guilds)}")


# =========================
# Render用Webサーバー
# =========================

async def health(request):

    return web.Response(
        text="Random Voice Bot",
        status=200 if ready and bot.is_ready() else 503
    )


async def main():

    app = web.Application()
    app.router.add_get("/", health)

    runner = web.AppRunner(app)

    await runner.setup()

    await web.TCPSite(
        runner,
        "0.0.0.0",
        int(os.getenv("PORT", "10000"))
    ).start()

    await bot.start(TOKEN)


asyncio.run(main())
