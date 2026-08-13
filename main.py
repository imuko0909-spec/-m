from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks


# ============================================================
# 新規Bot
# 裏2ショット ＋ 裏募集 完全統合版
# ============================================================

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()

# ------------------------------------------------------------
# サーバー
# ------------------------------------------------------------

GUILD_ID = 1518584863454658611

# 男性 / 女性ロール
MALE_ROLE_ID = 1518597914857963601
FEMALE_ROLE_ID = 1518597980477984768


# ------------------------------------------------------------
# 裏募集
# ------------------------------------------------------------

# 募集パネルを置くチャンネル
RECRUIT_PANEL_CHANNEL_ID = 1537429236854292610

# 女性向け募集 投稿先
FEMALE_RECRUIT_CHANNEL_ID = 1537429046915367033

# 男性向け募集 投稿先
MALE_RECRUIT_CHANNEL_ID = 1537428967164739586

# 立候補確認先
APPLICATION_CONFIRM_CHANNEL_ID = 1537430090470658178


# ------------------------------------------------------------
# 裏2ショット
# ------------------------------------------------------------

# 裏2ショットパネル
TWO_SHOT_PANEL_CHANNEL_ID = 1537430090470658178

# 作成された個室を入れるカテゴリー
TWO_SHOT_CATEGORY_ID = 1537428815700303992

# 待機ルーム一覧表示
WAITING_PANEL_CHANNEL_ID = 1537430090470658178


# ------------------------------------------------------------
# 管理ログ
# ------------------------------------------------------------

ADMIN_LOG_CHANNEL_ID = 1524030913023967232


# ------------------------------------------------------------
# その他
# ------------------------------------------------------------

DB_PATH = "ura_system.sqlite3"

# OPENルームへ一時入室できる時間
TEMP_ACCESS_SECONDS = 60

# 一人が同時に作れる裏2ショット部屋
MAX_ACTIVE_ROOMS_PER_OWNER = 1


# ============================================================
# Logging
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

log = logging.getLogger("ura-system")


# ============================================================
# SQLite
# ============================================================

def db_connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:

    with db_connect() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS recruitments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL DEFAULT 0,
                owner_id INTEGER NOT NULL,
                target_type TEXT NOT NULL,
                mode TEXT NOT NULL,
                desired_time TEXT NOT NULL,
                deadline TEXT NOT NULL,
                place TEXT NOT NULL,
                content TEXT NOT NULL,
                reply_method TEXT NOT NULL,
                comment TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recruitment_id INTEGER NOT NULL,
                recruitment_message_id INTEGER NOT NULL,
                decision_message_id INTEGER NOT NULL DEFAULT 0,
                owner_id INTEGER NOT NULL,
                applicant_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER NOT NULL DEFAULT 0,
                owner_id INTEGER NOT NULL,
                mode TEXT NOT NULL,
                owner_gender TEXT NOT NULL,
                allowed_users TEXT NOT NULL DEFAULT '[]',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS temp_access (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL
            );
            """
        )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# 共通DB
# ============================================================

def create_recruitment(
    owner_id: int,
    target_type: str,
    mode: str,
    desired_time: str,
    deadline: str,
    place: str,
    content: str,
    reply_method: str,
    comment: str,
) -> int:

    with db_connect() as con:

        cur = con.execute(
            """
            INSERT INTO recruitments (
                owner_id,
                target_type,
                mode,
                desired_time,
                deadline,
                place,
                content,
                reply_method,
                comment,
                active,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                owner_id,
                target_type,
                mode,
                desired_time,
                deadline,
                place,
                content,
                reply_method,
                comment,
                utc_now(),
            ),
        )

        return int(cur.lastrowid)


def set_recruitment_message(
    recruitment_id: int,
    message_id: int,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE recruitments
            SET message_id=?
            WHERE id=?
            """,
            (
                message_id,
                recruitment_id,
            ),
        )


def get_recruitment(
    recruitment_id: int,
) -> Optional[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM recruitments
            WHERE id=?
            """,
            (recruitment_id,),
        ).fetchone()


def get_recruitment_by_message(
    message_id: int,
) -> Optional[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM recruitments
            WHERE message_id=?
            """,
            (message_id,),
        ).fetchone()


def get_user_recruitments(
    owner_id: int,
) -> list[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM recruitments
            WHERE owner_id=? AND active=1
            ORDER BY id DESC
            LIMIT 25
            """,
            (owner_id,),
        ).fetchall()


def update_recruitment(
    recruitment_id: int,
    desired_time: str,
    deadline: str,
    place: str,
    content: str,
    comment: str,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE recruitments
            SET
                desired_time=?,
                deadline=?,
                place=?,
                content=?,
                comment=?
            WHERE id=?
            """,
            (
                desired_time,
                deadline,
                place,
                content,
                comment,
                recruitment_id,
            ),
        )


def close_recruitment(
    recruitment_id: int,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE recruitments
            SET active=0
            WHERE id=?
            """,
            (recruitment_id,),
        )


# ============================================================
# 立候補DB
# ============================================================

def create_application(
    recruitment_id: int,
    recruitment_message_id: int,
    owner_id: int,
    applicant_id: int,
) -> Optional[int]:

    with db_connect() as con:

        old = con.execute(
            """
            SELECT id
            FROM applications
            WHERE recruitment_id=?
              AND applicant_id=?
              AND status='pending'
            LIMIT 1
            """,
            (
                recruitment_id,
                applicant_id,
            ),
        ).fetchone()

        if old:
            return None

        cur = con.execute(
            """
            INSERT INTO applications (
                recruitment_id,
                recruitment_message_id,
                owner_id,
                applicant_id,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (
                recruitment_id,
                recruitment_message_id,
                owner_id,
                applicant_id,
                utc_now(),
            ),
        )

        return int(cur.lastrowid)


def set_application_message(
    application_id: int,
    message_id: int,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE applications
            SET decision_message_id=?
            WHERE id=?
            """,
            (
                message_id,
                application_id,
            ),
        )


def get_application_by_message(
    message_id: int,
) -> Optional[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM applications
            WHERE decision_message_id=?
            """,
            (message_id,),
        ).fetchone()


def set_application_status(
    application_id: int,
    status: str,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE applications
            SET status=?
            WHERE id=?
            """,
            (
                status,
                application_id,
            ),
        )


# ============================================================
# 裏2ショットDB
# ============================================================

def create_room_record(
    owner_id: int,
    mode: str,
    owner_gender: str,
    allowed_users: list[int],
) -> int:

    with db_connect() as con:

        cur = con.execute(
            """
            INSERT INTO rooms (
                owner_id,
                mode,
                owner_gender,
                allowed_users,
                active,
                created_at
            )
            VALUES (?, ?, ?, ?, 1, ?)
            """,
            (
                owner_id,
                mode,
                owner_gender,
                json.dumps(allowed_users),
                utc_now(),
            ),
        )

        return int(cur.lastrowid)


def set_room_channel(
    room_id: int,
    channel_id: int,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE rooms
            SET channel_id=?
            WHERE id=?
            """,
            (
                channel_id,
                room_id,
            ),
        )


def get_room(
    room_id: int,
) -> Optional[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM rooms
            WHERE id=?
            """,
            (room_id,),
        ).fetchone()


def get_room_by_channel(
    channel_id: int,
) -> Optional[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM rooms
            WHERE channel_id=? AND active=1
            """,
            (channel_id,),
        ).fetchone()


def get_owner_rooms(
    owner_id: int,
) -> list[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM rooms
            WHERE owner_id=? AND active=1
            ORDER BY id DESC
            """,
            (owner_id,),
        ).fetchall()


def get_open_rooms() -> list[sqlite3.Row]:

    with db_connect() as con:
        return con.execute(
            """
            SELECT *
            FROM rooms
            WHERE mode='open'
              AND active=1
              AND channel_id != 0
            ORDER BY id DESC
            LIMIT 25
            """
        ).fetchall()


def close_room_record(
    room_id: int,
) -> None:

    with db_connect() as con:

        con.execute(
            """
            UPDATE rooms
            SET active=0
            WHERE id=?
            """,
            (room_id,),
        )

        con.execute(
            """
            DELETE FROM temp_access
            WHERE room_id=?
            """,
            (room_id,),
        )


def set_room_allowed_users(
    room_id: int,
    user_ids: list[int],
) -> None:

    with db_connect() as con:
        con.execute(
            """
            UPDATE rooms
            SET allowed_users=?
            WHERE id=?
            """,
            (
                json.dumps(user_ids),
                room_id,
            ),
        )


def parse_allowed_users(
    row: sqlite3.Row,
) -> list[int]:

    try:
        data = json.loads(
            str(row["allowed_users"])
        )

        return [
            int(x)
            for x in data
        ]

    except Exception:
        return []


# ============================================================
# 一時アクセスDB
# ============================================================

def save_temp_access(
    room_id: int,
    channel_id: int,
    user_id: int,
    expires_at: datetime,
) -> None:

    with db_connect() as con:

        con.execute(
            """
            DELETE FROM temp_access
            WHERE room_id=? AND user_id=?
            """,
            (
                room_id,
                user_id,
            ),
        )

        con.execute(
            """
            INSERT INTO temp_access (
                room_id,
                channel_id,
                user_id,
                expires_at
            )
            VALUES (?, ?, ?, ?)
            """,
            (
                room_id,
                channel_id,
                user_id,
                expires_at.isoformat(),
            ),
        )


def get_expired_temp_access() -> list[sqlite3.Row]:

    with db_connect() as con:

        return con.execute(
            """
            SELECT *
            FROM temp_access
            WHERE expires_at <= ?
            """,
            (
                datetime.now(
                    timezone.utc
                ).isoformat(),
            ),
        ).fetchall()


def delete_temp_access(
    access_id: int,
) -> None:

    with db_connect() as con:
        con.execute(
            """
            DELETE FROM temp_access
            WHERE id=?
            """,
            (access_id,),
        )


# ============================================================
# 共通関数
# ============================================================

def text_channel(
    guild: discord.Guild,
    channel_id: int,
) -> Optional[discord.TextChannel]:

    channel = guild.get_channel(
        channel_id
    )

    if isinstance(
        channel,
        discord.TextChannel,
    ):
        return channel

    return None


def get_category(
    guild: discord.Guild,
) -> Optional[discord.CategoryChannel]:

    category = guild.get_channel(
        TWO_SHOT_CATEGORY_ID
    )

    if isinstance(
        category,
        discord.CategoryChannel,
    ):
        return category

    return None


def is_admin(
    member: discord.Member,
) -> bool:

    return (
        member.guild_permissions.administrator
        or member.guild_permissions.manage_guild
    )


async def get_member_safe(
    guild: discord.Guild,
    user_id: int,
) -> Optional[discord.Member]:

    member = guild.get_member(
        user_id
    )

    if member:
        return member

    try:
        return await guild.fetch_member(
            user_id
        )

    except (
        discord.NotFound,
        discord.Forbidden,
        discord.HTTPException,
    ):
        return None


def get_gender(
    member: discord.Member,
) -> Optional[str]:

    has_male = (
        member.get_role(
            MALE_ROLE_ID
        )
        is not None
    )

    has_female = (
        member.get_role(
            FEMALE_ROLE_ID
        )
        is not None
    )

    if has_male and not has_female:
        return "male"

    if has_female and not has_male:
        return "female"

    return None


def opposite_role_id(
    gender: str,
) -> int:

    if gender == "male":
        return FEMALE_ROLE_ID

    return MALE_ROLE_ID


def gender_label(
    gender: str,
) -> str:

    if gender == "male":
        return "男性"

    return "女性"


def target_label(
    target_type: str,
) -> str:

    if target_type == "female":
        return "女性"

    return "男性"


def target_role_id(
    target_type: str,
) -> int:

    if target_type == "female":
        return FEMALE_ROLE_ID

    return MALE_ROLE_ID


def target_channel_id(
    target_type: str,
) -> int:

    if target_type == "female":
        return FEMALE_RECRUIT_CHANNEL_ID

    return MALE_RECRUIT_CHANNEL_ID


def mode_label(
    mode: str,
) -> str:

    if mode == "anonymous":
        return "匿名"

    return "記名"


def clean_channel_name(
    name: str,
) -> str:

    name = name.lower()

    name = re.sub(
        r"[^\wぁ-んァ-ヶ一-龠-]+",
        "-",
        name,
    )

    name = name.strip("-")

    if not name:
        name = "member"

    return name[:40]


async def admin_log(
    guild: discord.Guild,
    message: str,
) -> None:

    channel = text_channel(
        guild,
        ADMIN_LOG_CHANNEL_ID,
    )

    if channel is None:
        return

    try:
        await channel.send(
            message,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    except discord.HTTPException:
        log.exception(
            "管理ログ送信失敗"
        )


# ============================================================
# 募集 Embed
# ============================================================

def build_recruitment_embed(
    row: sqlite3.Row,
    owner: Optional[discord.Member],
) -> discord.Embed:

    target = target_label(
        str(row["target_type"])
    )

    mode = mode_label(
        str(row["mode"])
    )

    if row["target_type"] == "female":
        color = discord.Color.from_rgb(
            240,
            100,
            170,
        )
    else:
        color = discord.Color.from_rgb(
            80,
            150,
            255,
        )

    embed = discord.Embed(
        title=f"{target}への{mode}裏募集",
        color=color,
    )

    embed.add_field(
        name="【希望日時】",
        value=str(
            row["desired_time"]
        ),
        inline=False,
    )

    embed.add_field(
        name="【募集期限】",
        value=str(
            row["deadline"]
        ),
        inline=False,
    )

    embed.add_field(
        name="【場所】",
        value=str(
            row["place"]
        ),
        inline=False,
    )

    embed.add_field(
        name="【内容】",
        value=str(
            row["content"]
        ),
        inline=False,
    )

    embed.add_field(
        name="【お返事】",
        value=str(
            row["reply_method"]
        ),
        inline=False,
    )

    embed.add_field(
        name="【一言】",
        value=str(
            row["comment"]
        ),
        inline=False,
    )

    if row["mode"] == "named" and owner:

        embed.add_field(
            name="募集主",
            value=owner.mention,
            inline=False,
        )

        embed.set_thumbnail(
            url=owner.display_avatar.url
        )

    else:

        embed.set_footer(
            text="募集主は匿名です"
        )

    return embed


# ============================================================
# 募集作成 Modal
# ============================================================

class RecruitCreateModal(
    discord.ui.Modal
):

    def __init__(
        self,
        target_type: str,
        mode: str,
    ):

        self.target_type = (
            target_type
        )

        self.mode = mode

        super().__init__(
            title=(
                f"{target_label(target_type)}への"
                f"{mode_label(mode)}裏募集"
            )
        )

        self.desired_time = (
            discord.ui.TextInput(
                label="希望日時",
                placeholder="例：今日 / 今から / 22時頃",
                max_length=100,
                required=False,
            )
        )

        self.deadline = (
            discord.ui.TextInput(
                label="募集期限",
                placeholder="例：消すまで / 今日中",
                max_length=100,
                required=False,
            )
        )

        self.place = (
            discord.ui.TextInput(
                label="場所",
                placeholder="例：個室・DM・寝落ち等",
                max_length=150,
                required=False,
            )
        )

        self.content_text = (
            discord.ui.TextInput(
                label="内容",
                placeholder=(
                    "例：雑談・寝落ち・"
                    "大人向け通話など"
                ),
                style=discord.TextStyle.paragraph,
                max_length=500,
            )
        )

        self.comment = (
            discord.ui.TextInput(
                label="一言",
                placeholder=(
                    "例：まずはゆっくり"
                    "お話したいです"
                ),
                style=discord.TextStyle.paragraph,
                max_length=500,
                required=False,
            )
        )

        self.add_item(
            self.desired_time
        )

        self.add_item(
            self.deadline
        )

        self.add_item(
            self.place
        )

        self.add_item(
            self.content_text
        )

        self.add_item(
            self.comment
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        await interaction.response.defer(
            ephemeral=True,
            thinking=True,
        )

        guild = interaction.guild

        if (
            guild is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        owner = interaction.user

        post_channel = text_channel(
            guild,
            target_channel_id(
                self.target_type
            ),
        )

        if post_channel is None:

            await interaction.followup.send(
                "募集投稿先が見つかりません。",
                ephemeral=True,
            )

            return

        desired_time = (
            str(
                self.desired_time.value
            ).strip()
            or "指定なし"
        )

        deadline = (
            str(
                self.deadline.value
            ).strip()
            or "消すまで"
        )

        place = (
            str(
                self.place.value
            ).strip()
            or "個室・DM等"
        )

        content_text = (
            str(
                self.content_text.value
            ).strip()
            or "雑談等"
        )

        comment = (
            str(
                self.comment.value
            ).strip()
            or "よろしくお願いします。"
        )

        reply_method = (
            "立候補ボタン・DM"
        )

        recruitment_id = (
            create_recruitment(
                owner.id,
                self.target_type,
                self.mode,
                desired_time,
                deadline,
                place,
                content_text,
                reply_method,
                comment,
            )
        )

        row = get_recruitment(
            recruitment_id
        )

        role = guild.get_role(
            target_role_id(
                self.target_type
            )
        )

        try:

            message = (
                await post_channel.send(
                    content=(
                        role.mention
                        if role
                        else None
                    ),
                    embed=(
                        build_recruitment_embed(
                            row,
                            owner,
                        )
                    ),
                    view=RecruitmentActionView(),
                    allowed_mentions=(
                        discord.AllowedMentions(
                            roles=True,
                            users=False,
                            everyone=False,
                        )
                    ),
                )
            )

        except discord.HTTPException:

            log.exception(
                "募集投稿失敗"
            )

            await interaction.followup.send(
                "募集を投稿できませんでした。",
                ephemeral=True,
            )

            return

        set_recruitment_message(
            recruitment_id,
            message.id,
        )

        await admin_log(
            guild,
            (
                "📝 裏募集作成\n"
                f"募集ID: {recruitment_id}\n"
                f"募集主: {owner} ({owner.id})\n"
                f"対象: {target_label(self.target_type)}\n"
                f"形式: {mode_label(self.mode)}\n"
                f"{message.jump_url}"
            ),
        )

        await interaction.followup.send(
            (
                "✅ 募集を投稿しました！\n"
                f"{message.jump_url}"
            ),
            ephemeral=True,
        )


# ============================================================
# 募集編集 Modal
# ============================================================

class RecruitEditModal(
    discord.ui.Modal
):

    def __init__(
        self,
        row: sqlite3.Row,
    ):

        self.recruitment_id = int(
            row["id"]
        )

        super().__init__(
            title="裏募集を編集"
        )

        self.desired_time = (
            discord.ui.TextInput(
                label="希望日時",
                default=str(
                    row["desired_time"]
                )[:100],
                max_length=100,
            )
        )

        self.deadline = (
            discord.ui.TextInput(
                label="募集期限",
                default=str(
                    row["deadline"]
                )[:100],
                max_length=100,
            )
        )

        self.place = (
            discord.ui.TextInput(
                label="場所",
                default=str(
                    row["place"]
                )[:150],
                max_length=150,
            )
        )

        self.content_text = (
            discord.ui.TextInput(
                label="内容",
                default=str(
                    row["content"]
                )[:500],
                style=discord.TextStyle.paragraph,
                max_length=500,
            )
        )

        self.comment = (
            discord.ui.TextInput(
                label="一言",
                default=str(
                    row["comment"]
                )[:500],
                style=discord.TextStyle.paragraph,
                max_length=500,
            )
        )

        self.add_item(
            self.desired_time
        )

        self.add_item(
            self.deadline
        )

        self.add_item(
            self.place
        )

        self.add_item(
            self.content_text
        )

        self.add_item(
            self.comment
        )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        await interaction.response.defer(
            ephemeral=True
        )

        guild = interaction.guild

        if (
            guild is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        row = get_recruitment(
            self.recruitment_id
        )

        if row is None:

            await interaction.followup.send(
                "募集が見つかりません。",
                ephemeral=True,
            )

            return

        member = interaction.user

        if (
            member.id
            != int(
                row["owner_id"]
            )
            and not is_admin(
                member
            )
        ):

            await interaction.followup.send(
                "自分の募集だけ編集できます。",
                ephemeral=True,
            )

            return

        update_recruitment(
            self.recruitment_id,
            str(
                self.desired_time.value
            ),
            str(
                self.deadline.value
            ),
            str(
                self.place.value
            ),
            str(
                self.content_text.value
            ),
            str(
                self.comment.value
            ),
        )

        updated = get_recruitment(
            self.recruitment_id
        )

        owner = (
            await get_member_safe(
                guild,
                int(
                    updated["owner_id"]
                ),
            )
        )

        channel = text_channel(
            guild,
            target_channel_id(
                str(
                    updated["target_type"]
                )
            ),
        )

        if channel:

            try:

                msg = (
                    await channel.fetch_message(
                        int(
                            updated["message_id"]
                        )
                    )
                )

                await msg.edit(
                    embed=(
                        build_recruitment_embed(
                            updated,
                            owner,
                        )
                    ),
                    view=RecruitmentActionView(),
                )

            except (
                discord.NotFound,
                discord.Forbidden,
                discord.HTTPException,
            ):
                pass

        await admin_log(
            guild,
            (
                "✏️ 裏募集編集\n"
                f"募集ID: {self.recruitment_id}\n"
                f"編集者: {member} ({member.id})"
            ),
        )

        await interaction.followup.send(
            "✅ 募集を編集しました。",
            ephemeral=True,
        )


# ============================================================
# 募集対象選択
# ============================================================

class RecruitModeView(
    discord.ui.View
):

    def __init__(
        self,
        target_type: str,
    ):

        super().__init__(
            timeout=120
        )

        self.target_type = (
            target_type
        )

    @discord.ui.button(
        label="匿名で募集",
        emoji="🎭",
        style=discord.ButtonStyle.secondary,
    )
    async def anonymous(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_modal(
            RecruitCreateModal(
                self.target_type,
                "anonymous",
            )
        )

    @discord.ui.button(
        label="記名で募集",
        emoji="🪪",
        style=discord.ButtonStyle.primary,
    )
    async def named(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_modal(
            RecruitCreateModal(
                self.target_type,
                "named",
            )
        )


class RecruitTargetView(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=120
        )

    @discord.ui.button(
        label="女性への募集",
        emoji="💗",
        style=discord.ButtonStyle.danger,
    )
    async def female(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.edit_message(
            content=(
                "女性への募集方法を"
                "選択してください。"
            ),
            view=RecruitModeView(
                "female"
            ),
        )

    @discord.ui.button(
        label="男性への募集",
        emoji="💙",
        style=discord.ButtonStyle.primary,
    )
    async def male(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.edit_message(
            content=(
                "男性への募集方法を"
                "選択してください。"
            ),
            view=RecruitModeView(
                "male"
            ),
        )


# ============================================================
# 募集選択
# ============================================================

class RecruitmentSelect(
    discord.ui.Select
):

    def __init__(
        self,
        rows: list[sqlite3.Row],
        action: str,
    ):

        self.action = action

        options = []

        for row in rows:

            label = (
                f"#{row['id']} "
                f"{target_label(str(row['target_type']))}"
                f" / {mode_label(str(row['mode']))}"
            )

            description = (
                str(
                    row["comment"]
                )
                .replace(
                    "\n",
                    " ",
                )[:80]
            )

            options.append(
                discord.SelectOption(
                    label=label[:100],
                    description=(
                        description
                        or "募集"
                    ),
                    value=str(
                        row["id"]
                    ),
                )
            )

        super().__init__(
            placeholder=(
                "募集を選択してください"
            ),
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):

        recruitment_id = int(
            self.values[0]
        )

        row = get_recruitment(
            recruitment_id
        )

        if row is None:

            await interaction.response.send_message(
                "募集が見つかりません。",
                ephemeral=True,
            )

            return

        if self.action == "edit":

            await interaction.response.send_modal(
                RecruitEditModal(
                    row
                )
            )

            return

        await interaction.response.defer(
            ephemeral=True
        )

        guild = interaction.guild

        if guild is None:
            return

        close_recruitment(
            recruitment_id
        )

        channel = text_channel(
            guild,
            target_channel_id(
                str(
                    row["target_type"]
                )
            ),
        )

        if channel:

            try:

                message = (
                    await channel.fetch_message(
                        int(
                            row["message_id"]
                        )
                    )
                )

                embed = (
                    message.embeds[0]
                    if message.embeds
                    else discord.Embed()
                )

                embed.color = (
                    discord.Color.dark_grey()
                )

                embed.set_footer(
                    text="この募集は終了しました"
                )

                await message.edit(
                    embed=embed,
                    view=None,
                )

            except Exception:
                pass

        await admin_log(
            guild,
            (
                "🗑️ 裏募集削除\n"
                f"募集ID: {recruitment_id}\n"
                f"操作: {interaction.user} "
                f"({interaction.user.id})"
            ),
        )

        await interaction.followup.send(
            "✅ 募集を削除しました。",
            ephemeral=True,
        )


class RecruitmentSelectView(
    discord.ui.View
):

    def __init__(
        self,
        rows: list[sqlite3.Row],
        action: str,
    ):

        super().__init__(
            timeout=120
        )

        self.add_item(
            RecruitmentSelect(
                rows,
                action,
            )
        )


# ============================================================
# 募集メインパネル
# ============================================================

class RecruitMainPanel(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="募集作成",
        emoji="📝",
        style=discord.ButtonStyle.success,
        custom_id="ura:recruit:create",
    )
    async def create_recruit(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_message(
            "募集する相手を選択してください。",
            view=RecruitTargetView(),
            ephemeral=True,
        )

    @discord.ui.button(
        label="募集編集",
        emoji="✏️",
        style=discord.ButtonStyle.primary,
        custom_id="ura:recruit:edit",
    )
    async def edit_recruit(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        rows = get_user_recruitments(
            interaction.user.id
        )

        if not rows:

            await interaction.response.send_message(
                "編集中の募集はありません。",
                ephemeral=True,
            )

            return

        await interaction.response.send_message(
            "編集する募集を選択してください。",
            view=RecruitmentSelectView(
                rows,
                "edit",
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="募集削除",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="ura:recruit:delete",
    )
    async def delete_recruit(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        rows = get_user_recruitments(
            interaction.user.id
        )

        if not rows:

            await interaction.response.send_message(
                "削除できる募集はありません。",
                ephemeral=True,
            )

            return

        await interaction.response.send_message(
            "削除する募集を選択してください。",
            view=RecruitmentSelectView(
                rows,
                "delete",
            ),
            ephemeral=True,
        )


# ============================================================
# 公開募集 立候補 / 取消
# ============================================================

class RecruitmentActionView(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="立候補",
        emoji="💞",
        style=discord.ButtonStyle.success,
        custom_id="ura:recruit:apply",
    )
    async def apply(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        if (
            interaction.guild is None
            or interaction.message is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        row = get_recruitment_by_message(
            interaction.message.id
        )

        if (
            row is None
            or not bool(
                row["active"]
            )
        ):

            await interaction.response.send_message(
                "この募集は終了しています。",
                ephemeral=True,
            )

            return

        applicant = interaction.user

        if applicant.id == int(
            row["owner_id"]
        ):

            await interaction.response.send_message(
                "自分の募集には立候補できません。",
                ephemeral=True,
            )

            return

        needed_role = (
            interaction.guild.get_role(
                target_role_id(
                    str(
                        row["target_type"]
                    )
                )
            )
        )

        if (
            needed_role is not None
            and needed_role
            not in applicant.roles
        ):

            await interaction.response.send_message(
                (
                    "この募集は "
                    f"{needed_role.mention} "
                    "向けです。"
                ),
                ephemeral=True,
            )

            return

        application_id = (
            create_application(
                int(
                    row["id"]
                ),
                interaction.message.id,
                int(
                    row["owner_id"]
                ),
                applicant.id,
            )
        )

        if application_id is None:

            await interaction.response.send_message(
                "すでに立候補しています。",
                ephemeral=True,
            )

            return

        confirm_channel = (
            text_channel(
                interaction.guild,
                APPLICATION_CONFIRM_CHANNEL_ID,
            )
        )

        if confirm_channel is None:

            await interaction.response.send_message(
                "立候補確認先が見つかりません。",
                ephemeral=True,
            )

            return

        owner = await get_member_safe(
            interaction.guild,
            int(
                row["owner_id"]
            ),
        )

        embed = discord.Embed(
            title="💞 裏募集への立候補",
            description=(
                f"{applicant.mention} さんから"
                "立候補が届きました。"
            ),
            color=discord.Color.pink(),
        )

        embed.add_field(
            name="募集主",
            value=(
                owner.mention
                if owner
                else f"<@{row['owner_id']}>"
            ),
            inline=False,
        )

        embed.add_field(
            name="応募者",
            value=(
                f"{applicant.mention}\n"
                f"`{applicant.id}`"
            ),
            inline=False,
        )

        embed.add_field(
            name="元募集",
            value=interaction.message.jump_url,
            inline=False,
        )

        embed.set_thumbnail(
            url=applicant.display_avatar.url
        )

        decision_message = (
            await confirm_channel.send(
                content=(
                    owner.mention
                    if owner
                    else f"<@{row['owner_id']}>"
                ),
                embed=embed,
                view=ApplicationDecisionView(),
                allowed_mentions=(
                    discord.AllowedMentions(
                        users=True,
                        roles=False,
                        everyone=False,
                    )
                ),
            )
        )

        set_application_message(
            application_id,
            decision_message.id,
        )

        await interaction.response.send_message(
            (
                "✅ 立候補しました！\n"
                "募集主の確認をお待ちください。"
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="取消",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="ura:recruit:cancel",
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        if (
            interaction.guild is None
            or interaction.message is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        row = get_recruitment_by_message(
            interaction.message.id
        )

        if row is None:
            return

        member = interaction.user

        if (
            member.id
            != int(
                row["owner_id"]
            )
            and not is_admin(
                member
            )
        ):

            await interaction.response.send_message(
                "募集主のみ取消できます。",
                ephemeral=True,
            )

            return

        close_recruitment(
            int(
                row["id"]
            )
        )

        embed = (
            interaction.message.embeds[0]
            if interaction.message.embeds
            else discord.Embed()
        )

        embed.color = (
            discord.Color.dark_grey()
        )

        embed.set_footer(
            text="この募集は終了しました"
        )

        await interaction.response.edit_message(
            embed=embed,
            view=None,
        )


# ============================================================
# 立候補 承認 / お断り
# ============================================================

class ApplicationDecisionView(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="承認",
        emoji="✅",
        style=discord.ButtonStyle.success,
        custom_id="ura:application:approve",
    )
    async def approve(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        if (
            interaction.guild is None
            or interaction.message is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        row = get_application_by_message(
            interaction.message.id
        )

        if row is None:

            await interaction.response.send_message(
                "データが見つかりません。",
                ephemeral=True,
            )

            return

        if str(
            row["status"]
        ) != "pending":

            await interaction.response.send_message(
                "すでに処理済みです。",
                ephemeral=True,
            )

            return

        if (
            interaction.user.id
            != int(
                row["owner_id"]
            )
            and not is_admin(
                interaction.user
            )
        ):

            await interaction.response.send_message(
                "募集主のみ操作できます。",
                ephemeral=True,
            )

            return

        await interaction.response.defer(
            ephemeral=True
        )

        owner = await get_member_safe(
            interaction.guild,
            int(
                row["owner_id"]
            ),
        )

        applicant = await get_member_safe(
            interaction.guild,
            int(
                row["applicant_id"]
            ),
        )

        set_application_status(
            int(
                row["id"]
            ),
            "approved",
        )

        if applicant:

            try:

                owner_text = (
                    str(owner)
                    if owner
                    else "募集主"
                )

                await applicant.send(
                    (
                        f"✅ **{interaction.guild.name}**\n"
                        "裏募集への立候補が"
                        "承認されました！\n\n"
                        f"募集主：{owner_text}"
                    )
                )

            except discord.HTTPException:
                pass

        if owner and applicant:

            try:

                await owner.send(
                    (
                        "✅ 立候補を承認しました。\n\n"
                        f"応募者：{applicant}\n"
                        f"ユーザーID：{applicant.id}\n\n"
                        "必要に応じてDMや個室で"
                        "連絡してください。"
                    )
                )

            except discord.HTTPException:
                pass

        embed = (
            interaction.message.embeds[0]
            if interaction.message.embeds
            else discord.Embed()
        )

        embed.color = (
            discord.Color.green()
        )

        embed.add_field(
            name="結果",
            value="✅ 承認済み",
            inline=False,
        )

        await interaction.message.edit(
            embed=embed,
            view=None,
        )

        await admin_log(
            interaction.guild,
            (
                "✅ 立候補承認\n"
                f"募集主: {row['owner_id']}\n"
                f"応募者: {row['applicant_id']}"
            ),
        )

        await interaction.followup.send(
            "✅ 承認しました。",
            ephemeral=True,
        )

    @discord.ui.button(
        label="お断り",
        emoji="❌",
        style=discord.ButtonStyle.danger,
        custom_id="ura:application:reject",
    )
    async def reject(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        if (
            interaction.guild is None
            or interaction.message is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        row = get_application_by_message(
            interaction.message.id
        )

        if row is None:

            await interaction.response.send_message(
                "データが見つかりません。",
                ephemeral=True,
            )

            return

        if str(
            row["status"]
        ) != "pending":

            await interaction.response.send_message(
                "すでに処理済みです。",
                ephemeral=True,
            )

            return

        if (
            interaction.user.id
            != int(
                row["owner_id"]
            )
            and not is_admin(
                interaction.user
            )
        ):

            await interaction.response.send_message(
                "募集主のみ操作できます。",
                ephemeral=True,
            )

            return

        await interaction.response.defer(
            ephemeral=True
        )

        applicant = await get_member_safe(
            interaction.guild,
            int(
                row["applicant_id"]
            ),
        )

        set_application_status(
            int(
                row["id"]
            ),
            "rejected",
        )

        if applicant:

            try:

                await applicant.send(
                    (
                        f"**{interaction.guild.name}**\n"
                        "今回の裏募集への立候補は"
                        "見送られました。"
                    )
                )

            except discord.HTTPException:
                pass

        embed = (
            interaction.message.embeds[0]
            if interaction.message.embeds
            else discord.Embed()
        )

        embed.color = (
            discord.Color.red()
        )

        embed.add_field(
            name="結果",
            value="❌ お断り済み",
            inline=False,
        )

        await interaction.message.edit(
            embed=embed,
            view=None,
        )

        await interaction.followup.send(
            "❌ お断りしました。",
            ephemeral=True,
        )


# ============================================================
# 裏2ショット
# 部屋作成
# ============================================================

async def create_two_shot_room(
    guild: discord.Guild,
    owner: discord.Member,
    mode: str,
    selected_users: list[discord.Member],
) -> tuple[
    Optional[discord.TextChannel],
    Optional[str],
]:

    gender = get_gender(
        owner
    )

    if gender is None:

        return (
            None,
            (
                "男性または女性ロールの"
                "どちらか1つが必要です。"
            ),
        )

    existing = get_owner_rooms(
        owner.id
    )

    if (
        len(existing)
        >= MAX_ACTIVE_ROOMS_PER_OWNER
    ):

        return (
            None,
            (
                "すでに裏2ショット部屋を"
                "持っています。\n"
                "先に「ルーム削除」を"
                "押してください。"
            ),
        )

    category = get_category(
        guild
    )

    if category is None:

        return (
            None,
            "個室カテゴリーが見つかりません。",
        )

    allowed_users = [
        x.id
        for x in selected_users
        if x.id != owner.id
    ]

    room_id = create_room_record(
        owner.id,
        mode,
        gender,
        allowed_users,
    )

    default_role = (
        guild.default_role
    )

    bot_member = guild.me

    overwrites = {
        default_role: discord.PermissionOverwrite(
            view_channel=False,
        ),
        owner: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        ),
    }

    if bot_member:

        overwrites[
            bot_member
        ] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            manage_messages=True,
            read_message_history=True,
        )

    if mode == "open":

        opposite_role = guild.get_role(
            opposite_role_id(
                gender
            )
        )

        if opposite_role:

            overwrites[
                opposite_role
            ] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=False,
                read_message_history=True,
            )

    else:

        for member in selected_users:

            overwrites[
                member
            ] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
            )

    owner_name = clean_channel_name(
        owner.display_name
    )

    if mode == "open":
        prefix = "open"
    elif mode == "close":
        prefix = "close"
    else:
        prefix = "multi"

    channel_name = (
        f"{prefix}-{owner_name}-{room_id}"
    )

    try:

        channel = (
            await guild.create_text_channel(
                channel_name,
                category=category,
                overwrites=overwrites,
                topic=(
                    "裏2ショットルーム "
                    f"| owner={owner.id} "
                    f"| room={room_id}"
                ),
                reason="裏2ショットBot",
            )
        )

    except discord.HTTPException:

        close_room_record(
            room_id
        )

        return (
            None,
            "部屋を作成できませんでした。",
        )

    set_room_channel(
        room_id,
        channel.id,
    )

    if mode == "open":

        description = (
            "💚 **OPENルーム**\n\n"
            "この部屋は募集主と異性側から"
            "見ることができます。\n"
            "参加したい方は"
            "裏2ショットパネルの"
            "「待機ルーム一覧」から"
            "申請してください。\n\n"
            f"申請後 **{TEMP_ACCESS_SECONDS}秒間** "
            "入室できます。"
        )

    elif mode == "close":

        description = (
            "❤️ **CLOSEルーム**\n\n"
            "募集主と指定された相手だけが"
            "見られる完全個室です。"
        )

    else:

        description = (
            "💙 **複数待機ルーム**\n\n"
            "募集主と選択された複数ユーザーが"
            "利用できる部屋です。"
        )

    embed = discord.Embed(
        title="裏2ショットルーム",
        description=description,
        color=discord.Color.from_rgb(
            190,
            100,
            210,
        ),
    )

    embed.add_field(
        name="部屋主",
        value=owner.mention,
        inline=False,
    )

    await channel.send(
        content=owner.mention,
        embed=embed,
    )

    await admin_log(
        guild,
        (
            "🚪 裏2ショット部屋作成\n"
            f"部屋主: {owner} ({owner.id})\n"
            f"モード: {mode}\n"
            f"部屋: {channel.mention}"
        ),
    )

    return (
        channel,
        None,
    )


# ============================================================
# CLOSE / 複数 ユーザー選択
# ============================================================

class CreateRoomUserSelect(
    discord.ui.UserSelect
):

    def __init__(
        self,
        mode: str,
    ):

        self.mode = mode

        if mode == "close":

            placeholder = (
                "CLOSEに招待する相手を選択"
            )

            max_values = 1

        else:

            placeholder = (
                "待機するユーザーを選択"
            )

            max_values = 10

        super().__init__(
            placeholder=placeholder,
            min_values=1,
            max_values=max_values,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):

        await interaction.response.defer(
            ephemeral=True,
            thinking=True,
        )

        if (
            interaction.guild is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        selected_members = []

        for user in self.values:

            if isinstance(
                user,
                discord.Member,
            ):
                selected_members.append(
                    user
                )

        if not selected_members:

            await interaction.followup.send(
                "ユーザーを選択できませんでした。",
                ephemeral=True,
            )

            return

        channel, error = (
            await create_two_shot_room(
                interaction.guild,
                interaction.user,
                self.mode,
                selected_members,
            )
        )

        if error:

            await interaction.followup.send(
                error,
                ephemeral=True,
            )

            return

        await interaction.followup.send(
            (
                "✅ 部屋を作成しました！\n"
                f"{channel.mention}"
            ),
            ephemeral=True,
        )


class CreateRoomUserView(
    discord.ui.View
):

    def __init__(
        self,
        mode: str,
    ):

        super().__init__(
            timeout=120
        )

        self.add_item(
            CreateRoomUserSelect(
                mode
            )
        )


# ============================================================
# OPEN待機ルーム一覧
# ============================================================

class OpenRoomSelect(
    discord.ui.Select
):

    def __init__(
        self,
        guild: discord.Guild,
        rows: list[sqlite3.Row],
    ):

        self.guild = guild

        options = []

        for row in rows:

            owner = guild.get_member(
                int(
                    row["owner_id"]
                )
            )

            owner_name = (
                owner.display_name
                if owner
                else f"ID {row['owner_id']}"
            )

            owner_gender = str(
                row["owner_gender"]
            )

            emoji = (
                "🔵"
                if owner_gender == "male"
                else "🔴"
            )

            gender_text = gender_label(
                owner_gender
            )

            options.append(
                discord.SelectOption(
                    label=(
                        f"{emoji} {owner_name}"
                    )[:100],
                    description=(
                        f"{gender_text}待機ルーム"
                    ),
                    value=str(
                        row["id"]
                    ),
                )
            )

        super().__init__(
            placeholder=(
                "入室したいルームを選択"
            ),
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):

        if (
            interaction.guild is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        room_id = int(
            self.values[0]
        )

        row = get_room(
            room_id
        )

        if (
            row is None
            or not bool(
                row["active"]
            )
            or str(
                row["mode"]
            )
            != "open"
        ):

            await interaction.response.send_message(
                "このルームは利用できません。",
                ephemeral=True,
            )

            return

        visitor = interaction.user

        if visitor.id == int(
            row["owner_id"]
        ):

            await interaction.response.send_message(
                "自分の部屋です。",
                ephemeral=True,
            )

            return

        visitor_gender = get_gender(
            visitor
        )

        if visitor_gender is None:

            await interaction.response.send_message(
                (
                    "男性または女性ロールが"
                    "必要です。"
                ),
                ephemeral=True,
            )

            return

        owner_gender = str(
            row["owner_gender"]
        )

        if visitor_gender == owner_gender:

            await interaction.response.send_message(
                (
                    "OPENルームは"
                    "異性側のみ申請できます。"
                ),
                ephemeral=True,
            )

            return

        channel = interaction.guild.get_channel(
            int(
                row["channel_id"]
            )
        )

        if not isinstance(
            channel,
            discord.TextChannel,
        ):

            close_room_record(
                room_id
            )

            await interaction.response.send_message(
                "部屋が見つかりません。",
                ephemeral=True,
            )

            return

        try:

            await channel.set_permissions(
                visitor,
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                reason="OPENルーム一時入室",
            )

        except discord.HTTPException:

            await interaction.response.send_message(
                "入室権限を付与できませんでした。",
                ephemeral=True,
            )

            return

        expires = (
            datetime.now(
                timezone.utc
            )
            + timedelta(
                seconds=TEMP_ACCESS_SECONDS
            )
        )

        save_temp_access(
            room_id,
            channel.id,
            visitor.id,
            expires,
        )

        await interaction.response.send_message(
            (
                "✅ 入室可能になりました！\n"
                f"{channel.mention}\n\n"
                f"⚠️ 入室可能時間は "
                f"**{TEMP_ACCESS_SECONDS}秒間**です。"
            ),
            ephemeral=True,
        )

        owner = await get_member_safe(
            interaction.guild,
            int(
                row["owner_id"]
            ),
        )

        if owner:

            try:

                await owner.send(
                    (
                        "💌 OPENルームに"
                        "入室申請がありました。\n\n"
                        f"申請者：{visitor}\n"
                        f"部屋：#{channel.name}"
                    )
                )

            except discord.HTTPException:
                pass


class OpenRoomListView(
    discord.ui.View
):

    def __init__(
        self,
        guild: discord.Guild,
        rows: list[sqlite3.Row],
    ):

        super().__init__(
            timeout=120
        )

        self.add_item(
            OpenRoomSelect(
                guild,
                rows,
            )
        )


# ============================================================
# 部屋削除
# ============================================================

class DeleteRoomSelect(
    discord.ui.Select
):

    def __init__(
        self,
        rows: list[sqlite3.Row],
    ):

        options = []

        for row in rows:

            mode = str(
                row["mode"]
            ).upper()

            options.append(
                discord.SelectOption(
                    label=(
                        f"#{row['id']} {mode}"
                    ),
                    value=str(
                        row["id"]
                    ),
                )
            )

        super().__init__(
            placeholder="削除する部屋を選択",
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):

        await interaction.response.defer(
            ephemeral=True
        )

        if interaction.guild is None:
            return

        room_id = int(
            self.values[0]
        )

        row = get_room(
            room_id
        )

        if row is None:
            return

        channel = interaction.guild.get_channel(
            int(
                row["channel_id"]
            )
        )

        close_room_record(
            room_id
        )

        if isinstance(
            channel,
            discord.TextChannel,
        ):

            try:

                await channel.delete(
                    reason="裏2ショット部屋削除"
                )

            except discord.HTTPException:
                pass

        await interaction.followup.send(
            "✅ 部屋を削除しました。",
            ephemeral=True,
        )


class DeleteRoomView(
    discord.ui.View
):

    def __init__(
        self,
        rows: list[sqlite3.Row],
    ):

        super().__init__(
            timeout=120
        )

        self.add_item(
            DeleteRoomSelect(
                rows
            )
        )


# ============================================================
# リスト変更
# ============================================================

class ChangeUserSelect(
    discord.ui.UserSelect
):

    def __init__(
        self,
        room_id: int,
    ):

        self.room_id = (
            room_id
        )

        super().__init__(
            placeholder=(
                "新しい許可ユーザーを選択"
            ),
            min_values=1,
            max_values=10,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):

        await interaction.response.defer(
            ephemeral=True
        )

        if (
            interaction.guild is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        row = get_room(
            self.room_id
        )

        if row is None:
            return

        if (
            interaction.user.id
            != int(
                row["owner_id"]
            )
            and not is_admin(
                interaction.user
            )
        ):
            return

        channel = interaction.guild.get_channel(
            int(
                row["channel_id"]
            )
        )

        if not isinstance(
            channel,
            discord.TextChannel,
        ):

            await interaction.followup.send(
                "部屋が見つかりません。",
                ephemeral=True,
            )

            return

        old_users = parse_allowed_users(
            row
        )

        new_members = [
            x
            for x in self.values
            if isinstance(
                x,
                discord.Member,
            )
            and x.id
            != interaction.user.id
        ]

        new_ids = [
            x.id
            for x in new_members
        ]

        # 古い権限を削除
        for user_id in old_users:

            member = interaction.guild.get_member(
                user_id
            )

            if (
                member
                and user_id
                not in new_ids
            ):

                try:

                    await channel.set_permissions(
                        member,
                        overwrite=None,
                    )

                except discord.HTTPException:
                    pass

        # 新しい権限
        for member in new_members:

            try:

                await channel.set_permissions(
                    member,
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True,
                )

            except discord.HTTPException:
                pass

        set_room_allowed_users(
            self.room_id,
            new_ids,
        )

        await interaction.followup.send(
            "✅ リストを変更しました。",
            ephemeral=True,
        )


class ChangeUserView(
    discord.ui.View
):

    def __init__(
        self,
        room_id: int,
    ):

        super().__init__(
            timeout=120
        )

        self.add_item(
            ChangeUserSelect(
                room_id
            )
        )


class ChangeRoomSelect(
    discord.ui.Select
):

    def __init__(
        self,
        rows: list[sqlite3.Row],
    ):

        options = []

        for row in rows:

            options.append(
                discord.SelectOption(
                    label=(
                        f"#{row['id']} "
                        f"{str(row['mode']).upper()}"
                    ),
                    value=str(
                        row["id"]
                    ),
                )
            )

        super().__init__(
            placeholder=(
                "変更する部屋を選択"
            ),
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ):

        room_id = int(
            self.values[0]
        )

        await interaction.response.send_message(
            (
                "新しい許可ユーザーを"
                "選択してください。"
            ),
            view=ChangeUserView(
                room_id
            ),
            ephemeral=True,
        )


class ChangeRoomView(
    discord.ui.View
):

    def __init__(
        self,
        rows: list[sqlite3.Row],
    ):

        super().__init__(
            timeout=120
        )

        self.add_item(
            ChangeRoomSelect(
                rows
            )
        )


# ============================================================
# 裏2ショットメインパネル
# ============================================================

class TwoShotMainPanel(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="OPEN",
        emoji="💚",
        style=discord.ButtonStyle.success,
        custom_id="ura:room:open",
        row=0,
    )
    async def open_room(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.defer(
            ephemeral=True,
            thinking=True,
        )

        if (
            interaction.guild is None
            or not isinstance(
                interaction.user,
                discord.Member,
            )
        ):
            return

        channel, error = (
            await create_two_shot_room(
                interaction.guild,
                interaction.user,
                "open",
                [],
            )
        )

        if error:

            await interaction.followup.send(
                error,
                ephemeral=True,
            )

            return

        await interaction.followup.send(
            (
                "✅ OPENルームを作りました！\n"
                f"{channel.mention}"
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="CLOSE",
        emoji="❤️",
        style=discord.ButtonStyle.danger,
        custom_id="ura:room:close",
        row=0,
    )
    async def close_room(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_message(
            (
                "CLOSEルームへ招待する"
                "ユーザーを選択してください。"
            ),
            view=CreateRoomUserView(
                "close"
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="複数待機",
        emoji="💙",
        style=discord.ButtonStyle.primary,
        custom_id="ura:room:multi",
        row=0,
    )
    async def multi_room(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        await interaction.response.send_message(
            (
                "複数待機に追加する"
                "ユーザーを選択してください。"
            ),
            view=CreateRoomUserView(
                "multi"
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="ルーム削除",
        emoji="🗑️",
        style=discord.ButtonStyle.secondary,
        custom_id="ura:room:delete",
        row=1,
    )
    async def delete_room(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        rows = get_owner_rooms(
            interaction.user.id
        )

        if not rows:

            await interaction.response.send_message(
                "作成中の部屋はありません。",
                ephemeral=True,
            )

            return

        await interaction.response.send_message(
            "削除する部屋を選択してください。",
            view=DeleteRoomView(
                rows
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="リスト確認",
        emoji="📋",
        style=discord.ButtonStyle.secondary,
        custom_id="ura:room:list",
        row=1,
    )
    async def list_room(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        if interaction.guild is None:
            return

        rows = get_owner_rooms(
            interaction.user.id
        )

        if not rows:

            await interaction.response.send_message(
                "作成中の部屋はありません。",
                ephemeral=True,
            )

            return

        texts = []

        for row in rows:

            allowed = parse_allowed_users(
                row
            )

            mentions = []

            for user_id in allowed:

                member = (
                    interaction.guild.get_member(
                        user_id
                    )
                )

                if member:
                    mentions.append(
                        member.mention
                    )
                else:
                    mentions.append(
                        f"`{user_id}`"
                    )

            if not mentions:
                user_text = "なし"
            else:
                user_text = "\n".join(
                    mentions
                )

            texts.append(
                (
                    f"**#{row['id']} "
                    f"{str(row['mode']).upper()}**\n"
                    f"{user_text}"
                )
            )

        await interaction.response.send_message(
            "\n\n".join(
                texts
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="リスト変更",
        emoji="✏️",
        style=discord.ButtonStyle.secondary,
        custom_id="ura:room:change",
        row=1,
    )
    async def change_room(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        rows = get_owner_rooms(
            interaction.user.id
        )

        if not rows:

            await interaction.response.send_message(
                "作成中の部屋はありません。",
                ephemeral=True,
            )

            return

        await interaction.response.send_message(
            "変更する部屋を選択してください。",
            view=ChangeRoomView(
                rows
            ),
            ephemeral=True,
        )


# ============================================================
# 訪問者用パネル
# ============================================================

class WaitingRoomPanel(
    discord.ui.View
):

    def __init__(self):

        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="待機ルーム一覧",
        emoji="🚪",
        style=discord.ButtonStyle.primary,
        custom_id="ura:waiting:list",
    )
    async def waiting_list(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ):

        if interaction.guild is None:
            return

        rows = get_open_rooms()

        valid_rows = []

        for row in rows:

            channel = (
                interaction.guild.get_channel(
                    int(
                        row["channel_id"]
                    )
                )
            )

            if isinstance(
                channel,
                discord.TextChannel,
            ):
                valid_rows.append(
                    row
                )
            else:
                close_room_record(
                    int(
                        row["id"]
                    )
                )

        if not valid_rows:

            await interaction.response.send_message(
                (
                    "現在入室できる"
                    "OPENルームはありません。"
                ),
                ephemeral=True,
            )

            return

        await interaction.response.send_message(
            (
                "入室したいルームを"
                "選択してください。\n\n"
                "🔵 男性待機\n"
                "🔴 女性待機\n\n"
                f"⚠️ 申請後 "
                f"{TEMP_ACCESS_SECONDS}秒間のみ"
                "入室できます。"
            ),
            view=OpenRoomListView(
                interaction.guild,
                valid_rows,
            ),
            ephemeral=True,
        )


# ============================================================
# Bot
# ============================================================

intents = discord.Intents.default()

intents.guilds = True
intents.members = True


class UraSystemBot(
    commands.Bot
):

    def __init__(self):

        super().__init__(
            command_prefix="!",
            intents=intents,
        )

    async def setup_hook(
        self,
    ):

        init_db()

        # 再起動後もボタンを使えるようにする
        self.add_view(
            RecruitMainPanel()
        )

        self.add_view(
            RecruitmentActionView()
        )

        self.add_view(
            ApplicationDecisionView()
        )

        self.add_view(
            TwoShotMainPanel()
        )

        self.add_view(
            WaitingRoomPanel()
        )

        guild_obj = discord.Object(
            id=GUILD_ID
        )

        self.tree.copy_global_to(
            guild=guild_obj
        )

        commands_synced = (
            await self.tree.sync(
                guild=guild_obj
            )
        )

        log.info(
            "Synced %s commands",
            len(
                commands_synced
            ),
        )

        if not cleanup_temp_access.is_running():
            cleanup_temp_access.start()

    async def on_ready(
        self,
    ):

        log.info(
            "Logged in as %s (%s)",
            self.user,
            (
                self.user.id
                if self.user
                else "?"
            ),
        )

    async def on_guild_channel_delete(
        self,
        channel: discord.abc.GuildChannel,
    ):

        row = get_room_by_channel(
            channel.id
        )

        if row:

            close_room_record(
                int(
                    row["id"]
                )
            )


bot = UraSystemBot()


# ============================================================
# 一時アクセス自動解除
# ============================================================

@tasks.loop(
    seconds=15
)
async def cleanup_temp_access():

    if bot.user is None:
        return

    rows = (
        get_expired_temp_access()
    )

    for row in rows:

        guild = bot.get_guild(
            GUILD_ID
        )

        if guild is None:
            continue

        channel = guild.get_channel(
            int(
                row["channel_id"]
            )
        )

        member = guild.get_member(
            int(
                row["user_id"]
            )
        )

        room = get_room(
            int(
                row["room_id"]
            )
        )

        # 永久許可リスト入りなら消さない
        permanent = []

        if room:
            permanent = (
                parse_allowed_users(
                    room
                )
            )

        if (
            isinstance(
                channel,
                discord.TextChannel,
            )
            and member
            and member.id
            not in permanent
        ):

            try:

                await channel.set_permissions(
                    member,
                    overwrite=None,
                    reason="一時入室時間終了",
                )

            except discord.HTTPException:
                pass

        delete_temp_access(
            int(
                row["id"]
            )
        )


@cleanup_temp_access.before_loop
async def before_cleanup():

    await bot.wait_until_ready()


# ============================================================
# パネル設置コマンド
# ============================================================

@bot.tree.command(
    name="setup_panels",
    description=(
        "裏2ショットと裏募集パネルを設置します"
    ),
)
@app_commands.guild_only()
@app_commands.checks.has_permissions(
    administrator=True
)
async def setup_panels(
    interaction: discord.Interaction,
):

    if interaction.guild is None:
        return

    await interaction.response.defer(
        ephemeral=True,
        thinking=True,
    )

    guild = interaction.guild

    # --------------------------------------------------------
    # 裏募集パネル
    # --------------------------------------------------------

    recruit_channel = (
        text_channel(
            guild,
            RECRUIT_PANEL_CHANNEL_ID,
        )
    )

    if recruit_channel:

        embed = discord.Embed(
            title="🌙 裏募集パネル",
            description=(
                "下のボタンから裏募集を"
                "作成できます。\n\n"
                "📝 **募集作成**\n"
                "女性向け・男性向けを選択し、"
                "匿名または記名で募集できます。\n\n"
                "✏️ **募集編集**\n"
                "現在出している募集を編集します。\n\n"
                "🗑️ **募集削除**\n"
                "現在の募集を終了します。\n\n"
                "投稿された募集には"
                "**立候補ボタン**が表示されます。"
            ),
            color=discord.Color.from_rgb(
                210,
                100,
                200,
            ),
        )

        await recruit_channel.send(
            embed=embed,
            view=RecruitMainPanel(),
        )

    # --------------------------------------------------------
    # 裏2ショットパネル
    # --------------------------------------------------------

    two_channel = text_channel(
        guild,
        TWO_SHOT_PANEL_CHANNEL_ID,
    )

    if two_channel:

        embed = discord.Embed(
            title="🌙 裏2ショットパネル",
            description=(
                "● **待機者用** ●\n\n"
                "💚 **OPENルーム**\n"
                "あなたと異性に見える"
                "待機ルームを作成します。\n\n"
                "❤️ **CLOSEルーム**\n"
                "あなたと指定した相手だけが"
                "見える完全個室を作成します。\n\n"
                "💙 **複数待機**\n"
                "指定した複数ユーザーが"
                "利用できる部屋を作成します。\n\n"
                "🗑️ **ルーム削除**\n"
                "自分の部屋を削除します。\n\n"
                "📋 **リスト確認**\n"
                "許可ユーザーを確認します。\n\n"
                "✏️ **リスト変更**\n"
                "許可ユーザーを変更します。"
            ),
            color=discord.Color.from_rgb(
                150,
                120,
                230,
            ),
        )

        await two_channel.send(
            embed=embed,
            view=TwoShotMainPanel(),
        )

    # --------------------------------------------------------
    # 訪問者パネル
    # --------------------------------------------------------

    waiting_channel = text_channel(
        guild,
        WAITING_PANEL_CHANNEL_ID,
    )

    if waiting_channel:

        embed = discord.Embed(
            title="🚪 訪問者用パネル",
            description=(
                "入室したいOPENルームを"
                "選択してください。\n\n"
                f"⚠️ 選択したルームへの"
                f"入室可能時間は申請後"
                f" **{TEMP_ACCESS_SECONDS}秒間**です。\n\n"
                "制限時間を超えた場合は"
                "再度ボタンを押してください。\n\n"
                "🔵 男性待機ルーム\n"
                "🔴 女性待機ルーム"
            ),
            color=discord.Color.from_rgb(
                90,
                170,
                240,
            ),
        )

        await waiting_channel.send(
            embed=embed,
            view=WaitingRoomPanel(),
        )

    await interaction.followup.send(
        "✅ 全パネルを設置しました！",
        ephemeral=True,
    )


# ============================================================
# 管理者用 部屋強制削除
# ============================================================

@bot.tree.command(
    name="cleanup_ura_rooms",
    description=(
        "存在しない裏2ショット部屋を整理します"
    ),
)
@app_commands.guild_only()
@app_commands.checks.has_permissions(
    administrator=True
)
async def cleanup_ura_rooms(
    interaction: discord.Interaction,
):

    if interaction.guild is None:
        return

    await interaction.response.defer(
        ephemeral=True
    )

    guild = interaction.guild

    with db_connect() as con:

        rows = con.execute(
            """
            SELECT *
            FROM rooms
            WHERE active=1
            """
        ).fetchall()

    count = 0

    for row in rows:

        channel = guild.get_channel(
            int(
                row["channel_id"]
            )
        )

        if not isinstance(
            channel,
            discord.TextChannel,
        ):

            close_room_record(
                int(
                    row["id"]
                )
            )

            count += 1

    await interaction.followup.send(
        (
            f"✅ 整理完了！\n"
            f"{count}件を整理しました。"
        ),
        ephemeral=True,
    )


# ============================================================
# コマンドエラー
# ============================================================

@setup_panels.error
async def setup_panels_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
):

    if isinstance(
        error,
        app_commands.MissingPermissions,
    ):

        text = (
            "❌ 管理者専用コマンドです。"
        )

        if interaction.response.is_done():

            await interaction.followup.send(
                text,
                ephemeral=True,
            )

        else:

            await interaction.response.send_message(
                text,
                ephemeral=True,
            )

        return

    log.exception(
        "setup_panels error",
        exc_info=error,
    )


# ============================================================
# 起動
# ============================================================

if __name__ == "__main__":

    if not TOKEN:

        raise RuntimeError(
            (
                "DISCORD_TOKEN が"
                "設定されていません。"
            )
        )

    bot.run(
        TOKEN
    )
