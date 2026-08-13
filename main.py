from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands


# =========================================================
# 裏募集専用 Bot
# 完全新規・1ファイル版
# =========================================================

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()

# サーバー
GUILD_ID = 1518584863454658611

# 性別ロール
MALE_ROLE_ID = 1518597914857963601
FEMALE_ROLE_ID = 1518597980477984768

# 募集作成パネル
RECRUIT_PANEL_CHANNEL_ID = 1537429236854292610

# 投稿先
FEMALE_RECRUIT_CHANNEL_ID = 1537429046915367033
MALE_RECRUIT_CHANNEL_ID = 1537428967164739586

# 立候補確認
APPLICATION_CONFIRM_CHANNEL_ID = 1537430090470658178

# 管理ログ
ADMIN_LOG_CHANNEL_ID = 1524030913023967232

DATABASE_PATH = "ura_recruit.sqlite3"


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

log = logging.getLogger("ura-recruit")


# =========================================================
# DB
# =========================================================

def db_connect() -> sqlite3.Connection:
    con = sqlite3.connect(DATABASE_PATH)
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
            """
        )


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def set_recruitment_message_id(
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
            (message_id, recruitment_id),
        )


def get_recruitment_by_id(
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


def get_active_recruitments_for_user(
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


def update_recruitment_text(
    recruitment_id: int,
    desired_time: str,
    deadline: str,
    place: str,
    content: str,
    reply_method: str,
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
                reply_method=?,
                comment=?
            WHERE id=?
            """,
            (
                desired_time,
                deadline,
                place,
                content,
                reply_method,
                comment,
                recruitment_id,
            ),
        )


def close_recruitment(recruitment_id: int) -> None:
    with db_connect() as con:
        con.execute(
            """
            UPDATE recruitments
            SET active=0
            WHERE id=?
            """,
            (recruitment_id,),
        )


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


def set_application_decision_message(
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


def get_application_by_decision_message(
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


# =========================================================
# 共通
# =========================================================

def get_text_channel(
    guild: discord.Guild,
    channel_id: int,
) -> Optional[discord.TextChannel]:
    channel = guild.get_channel(channel_id)

    if isinstance(channel, discord.TextChannel):
        return channel

    return None


def is_admin(member: discord.Member) -> bool:
    return (
        member.guild_permissions.administrator
        or member.guild_permissions.manage_guild
    )


def target_label(target_type: str) -> str:
    if target_type == "female":
        return "女性"

    return "男性"


def mode_label(mode: str) -> str:
    if mode == "anonymous":
        return "匿名"

    return "記名"


def target_role_id(target_type: str) -> int:
    if target_type == "female":
        return FEMALE_ROLE_ID

    return MALE_ROLE_ID


def target_channel_id(target_type: str) -> int:
    if target_type == "female":
        return FEMALE_RECRUIT_CHANNEL_ID

    return MALE_RECRUIT_CHANNEL_ID


def member_gender_label(member: discord.Member) -> str:
    if member.get_role(MALE_ROLE_ID):
        return "男性"

    if member.get_role(FEMALE_ROLE_ID):
        return "女性"

    return "性別未設定"


async def get_member_safe(
    guild: discord.Guild,
    member_id: int,
) -> Optional[discord.Member]:
    member = guild.get_member(member_id)

    if member:
        return member

    try:
        return await guild.fetch_member(member_id)
    except (
        discord.NotFound,
        discord.Forbidden,
        discord.HTTPException,
    ):
        return None


async def send_admin_log(
    guild: discord.Guild,
    text: str,
) -> None:
    channel = get_text_channel(
        guild,
        ADMIN_LOG_CHANNEL_ID,
    )

    if channel is None:
        return

    try:
        await channel.send(
            text,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.exception("管理ログ送信失敗")


# =========================================================
# 募集Embed
# =========================================================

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

    title = f"{target}への{mode}裏募集"

    embed = discord.Embed(
        title=title,
        color=(
            discord.Color.from_rgb(225, 80, 150)
            if row["target_type"] == "female"
            else discord.Color.from_rgb(70, 130, 230)
        ),
        timestamp=datetime.now(timezone.utc),
    )

    embed.add_field(
        name="【希望日時】",
        value=str(row["desired_time"]) or "指定なし",
        inline=False,
    )

    embed.add_field(
        name="【募集期限】",
        value=str(row["deadline"]) or "消すまで",
        inline=False,
    )

    embed.add_field(
        name="【場所】",
        value=str(row["place"]) or "個室・DM等",
        inline=False,
    )

    embed.add_field(
        name="【内容】",
        value=str(row["content"]) or "雑談等",
        inline=False,
    )

    embed.add_field(
        name="【お返事】",
        value=str(row["reply_method"]) or "立候補ボタン・DM",
        inline=False,
    )

    embed.add_field(
        name="【一言】",
        value=str(row["comment"]) or "よろしくお願いします。",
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


# =========================================================
# 募集作成モーダル
# =========================================================

class RecruitCreateModal(discord.ui.Modal):

    def __init__(
        self,
        target_type: str,
        mode: str,
    ):
        super().__init__(
            title=f"{target_label(target_type)}への{mode_label(mode)}裏募集"
        )

        self.target_type = target_type
        self.mode = mode

        self.desired_time = discord.ui.TextInput(
            label="希望日時",
            placeholder="例：今日 / 今から / 22時頃",
            max_length=100,
            required=False,
        )

        self.deadline = discord.ui.TextInput(
            label="募集期限",
            placeholder="例：消すまで / 今日中",
            max_length=100,
            required=False,
        )

        self.place = discord.ui.TextInput(
            label="場所",
            placeholder="例：個室・DM・寝落ち部屋",
            max_length=150,
            required=False,
        )

        self.content = discord.ui.TextInput(
            label="内容",
            placeholder="例：雑談・寝落ち・大人向け通話など",
            max_length=500,
            style=discord.TextStyle.paragraph,
        )

        self.comment = discord.ui.TextInput(
            label="一言・返事方法",
            placeholder="例：立候補ボタンからお願いします！",
            max_length=500,
            style=discord.TextStyle.paragraph,
            required=False,
        )

        self.add_item(self.desired_time)
        self.add_item(self.deadline)
        self.add_item(self.place)
        self.add_item(self.content)
        self.add_item(self.comment)

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        await interaction.response.defer(
            ephemeral=True,
            thinking=True,
        )

        guild = interaction.guild
        owner = interaction.user

        if (
            guild is None
            or not isinstance(owner, discord.Member)
        ):
            await interaction.followup.send(
                "サーバー内で使用してください。",
                ephemeral=True,
            )
            return

        channel = get_text_channel(
            guild,
            target_channel_id(self.target_type),
        )

        if channel is None:
            await interaction.followup.send(
                "募集投稿先チャンネルが見つかりません。",
                ephemeral=True,
            )
            return

        desired_time = (
            str(self.desired_time.value).strip()
            or "指定なし"
        )

        deadline = (
            str(self.deadline.value).strip()
            or "消すまで"
        )

        place = (
            str(self.place.value).strip()
            or "個室・DM等"
        )

        content = (
            str(self.content.value).strip()
            or "雑談等"
        )

        comment_raw = str(
            self.comment.value
        ).strip()

        reply_method = "立候補ボタン・DM"

        comment = (
            comment_raw
            or "よろしくお願いします。"
        )

        recruitment_id = create_recruitment(
            owner.id,
            self.target_type,
            self.mode,
            desired_time,
            deadline,
            place,
            content,
            reply_method,
            comment,
        )

        row = get_recruitment_by_id(
            recruitment_id
        )

        role = guild.get_role(
            target_role_id(self.target_type)
        )

        embed = build_recruitment_embed(
            row,
            owner,
        )

        try:
            message = await channel.send(
                content=(
                    role.mention
                    if role
                    else None
                ),
                embed=embed,
                view=RecruitmentActionView(),
                allowed_mentions=discord.AllowedMentions(
                    roles=True,
                    users=False,
                    everyone=False,
                ),
            )

        except discord.HTTPException:
            log.exception("募集投稿失敗")

            await interaction.followup.send(
                "募集を投稿できませんでした。",
                ephemeral=True,
            )
            return

        set_recruitment_message_id(
            recruitment_id,
            message.id,
        )

        await send_admin_log(
            guild,
            (
                f"📝 裏募集作成\n"
                f"募集主: {owner} ({owner.id})\n"
                f"対象: {target_label(self.target_type)}\n"
                f"形式: {mode_label(self.mode)}\n"
                f"投稿: {message.jump_url}"
            ),
        )

        await interaction.followup.send(
            f"✅ 募集を投稿しました！\n{message.jump_url}",
            ephemeral=True,
        )


# =========================================================
# 編集モーダル
# =========================================================

class RecruitEditModal(discord.ui.Modal):

    def __init__(
        self,
        row: sqlite3.Row,
    ):
        super().__init__(
            title="裏募集を編集"
        )

        self.recruitment_id = int(
            row["id"]
        )

        self.desired_time = discord.ui.TextInput(
            label="希望日時",
            default=str(
                row["desired_time"]
            )[:100],
            max_length=100,
        )

        self.deadline = discord.ui.TextInput(
            label="募集期限",
            default=str(
                row["deadline"]
            )[:100],
            max_length=100,
        )

        self.place = discord.ui.TextInput(
            label="場所",
            default=str(
                row["place"]
            )[:150],
            max_length=150,
        )

        self.content = discord.ui.TextInput(
            label="内容",
            default=str(
                row["content"]
            )[:500],
            max_length=500,
            style=discord.TextStyle.paragraph,
        )

        self.comment = discord.ui.TextInput(
            label="一言",
            default=str(
                row["comment"]
            )[:500],
            max_length=500,
            style=discord.TextStyle.paragraph,
        )

        self.add_item(self.desired_time)
        self.add_item(self.deadline)
        self.add_item(self.place)
        self.add_item(self.content)
        self.add_item(self.comment)

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        await interaction.response.defer(
            ephemeral=True
        )

        guild = interaction.guild
        member = interaction.user

        if (
            guild is None
            or not isinstance(member, discord.Member)
        ):
            return

        row = get_recruitment_by_id(
            self.recruitment_id
        )

        if row is None:
            await interaction.followup.send(
                "募集が見つかりません。",
                ephemeral=True,
            )
            return

        if (
            member.id != int(row["owner_id"])
            and not is_admin(member)
        ):
            await interaction.followup.send(
                "自分の募集だけ編集できます。",
                ephemeral=True,
            )
            return

        update_recruitment_text(
            self.recruitment_id,
            str(self.desired_time.value),
            str(self.deadline.value),
            str(self.place.value),
            str(self.content.value),
            str(row["reply_method"]),
            str(self.comment.value),
        )

        updated = get_recruitment_by_id(
            self.recruitment_id
        )

        channel = get_text_channel(
            guild,
            target_channel_id(
                str(updated["target_type"])
            ),
        )

        owner = await get_member_safe(
            guild,
            int(updated["owner_id"]),
        )

        if channel:
            try:
                message = await channel.fetch_message(
                    int(updated["message_id"])
                )

                await message.edit(
                    embed=build_recruitment_embed(
                        updated,
                        owner,
                    ),
                    view=RecruitmentActionView(),
                )

            except (
                discord.NotFound,
                discord.Forbidden,
                discord.HTTPException,
            ):
                log.exception(
                    "募集編集反映失敗"
                )

        await send_admin_log(
            guild,
            (
                f"✏️ 裏募集編集\n"
                f"募集ID: {self.recruitment_id}\n"
                f"編集者: {member} ({member.id})"
            ),
        )

        await interaction.followup.send(
            "✅ 募集内容を編集しました。",
            ephemeral=True,
        )


# =========================================================
# 作成対象選択
# =========================================================

class RecruitModeView(discord.ui.View):

    def __init__(
        self,
        target_type: str,
    ):
        super().__init__(
            timeout=120
        )

        self.target_type = target_type

    @discord.ui.button(
        label="匿名で募集",
        emoji="🎭",
        style=discord.ButtonStyle.secondary,
    )
    async def anonymous(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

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
        _: discord.ui.Button,
    ) -> None:

        await interaction.response.send_modal(
            RecruitCreateModal(
                self.target_type,
                "named",
            )
        )


class RecruitTargetView(discord.ui.View):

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
        _: discord.ui.Button,
    ) -> None:

        await interaction.response.edit_message(
            content="募集方法を選択してください。",
            view=RecruitModeView(
                "female"
            ),
        )

    @discord.ui.button(
        label="男性への募集",
        emoji="💎",
        style=discord.ButtonStyle.primary,
    )
    async def male(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        await interaction.response.edit_message(
            content="募集方法を選択してください。",
            view=RecruitModeView(
                "male"
            ),
        )


# =========================================================
# 編集・削除 選択メニュー
# =========================================================

class RecruitmentPicker(discord.ui.Select):

    def __init__(
        self,
        rows: list[sqlite3.Row],
        action: str,
    ):
        self.action = action

        options = []

        for row in rows:
            target = target_label(
                str(row["target_type"])
            )

            mode = mode_label(
                str(row["mode"])
            )

            text = str(
                row["comment"]
            ).replace(
                "\n",
                " ",
            )[:70]

            options.append(
                discord.SelectOption(
                    label=f"#{row['id']} {target} / {mode}",
                    description=text or "募集",
                    value=str(row["id"]),
                )
            )

        super().__init__(
            placeholder="対象の募集を選択してください",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(
        self,
        interaction: discord.Interaction,
    ) -> None:

        recruitment_id = int(
            self.values[0]
        )

        row = get_recruitment_by_id(
            recruitment_id
        )

        if row is None:
            await interaction.response.send_message(
                "募集が見つかりません。",
                ephemeral=True,
            )
            return

        member = interaction.user

        if (
            member.id != int(row["owner_id"])
            and not (
                isinstance(member, discord.Member)
                and is_admin(member)
            )
        ):
            await interaction.response.send_message(
                "自分の募集だけ操作できます。",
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

        if guild:
            close_recruitment(
                recruitment_id
            )

            channel = get_text_channel(
                guild,
                target_channel_id(
                    str(row["target_type"])
                ),
            )

            if channel:
                try:
                    message = await channel.fetch_message(
                        int(row["message_id"])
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

                except (
                    discord.NotFound,
                    discord.Forbidden,
                    discord.HTTPException,
                ):
                    pass

            await send_admin_log(
                guild,
                (
                    f"🗑️ 裏募集削除\n"
                    f"募集ID: {recruitment_id}\n"
                    f"操作: {member} ({member.id})"
                ),
            )

        await interaction.followup.send(
            "✅ 募集を削除しました。",
            ephemeral=True,
        )


class RecruitmentPickerView(discord.ui.View):

    def __init__(
        self,
        rows: list[sqlite3.Row],
        action: str,
    ):
        super().__init__(
            timeout=120
        )

        self.add_item(
            RecruitmentPicker(
                rows,
                action,
            )
        )


# =========================================================
# メインパネル
# =========================================================

class RecruitMainPanel(discord.ui.View):

    def __init__(self):
        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="募集作成",
        emoji="📝",
        style=discord.ButtonStyle.success,
        custom_id="ura_recruit:create",
    )
    async def create_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        await interaction.response.send_message(
            "募集する相手を選択してください。",
            view=RecruitTargetView(),
            ephemeral=True,
        )

    @discord.ui.button(
        label="募集編集",
        emoji="✏️",
        style=discord.ButtonStyle.primary,
        custom_id="ura_recruit:edit",
    )
    async def edit_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        rows = get_active_recruitments_for_user(
            interaction.user.id
        )

        if not rows:
            await interaction.response.send_message(
                "編集できる募集がありません。",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "編集する募集を選択してください。",
            view=RecruitmentPickerView(
                rows,
                "edit",
            ),
            ephemeral=True,
        )

    @discord.ui.button(
        label="募集削除",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="ura_recruit:delete",
    )
    async def delete_button(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        rows = get_active_recruitments_for_user(
            interaction.user.id
        )

        if not rows:
            await interaction.response.send_message(
                "削除できる募集がありません。",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "削除する募集を選択してください。",
            view=RecruitmentPickerView(
                rows,
                "delete",
            ),
            ephemeral=True,
        )


# =========================================================
# 公開募集側 立候補・取消
# =========================================================

class RecruitmentActionView(discord.ui.View):

    def __init__(self):
        super().__init__(
            timeout=None
        )

    @discord.ui.button(
        label="立候補",
        emoji="💞",
        style=discord.ButtonStyle.success,
        custom_id="ura_recruit:apply",
    )
    async def apply(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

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
            or not bool(row["active"])
        ):
            await interaction.response.send_message(
                "この募集は終了しています。",
                ephemeral=True,
            )
            return

        applicant = interaction.user
        owner_id = int(
            row["owner_id"]
        )

        if applicant.id == owner_id:
            await interaction.response.send_message(
                "自分の募集には立候補できません。",
                ephemeral=True,
            )
            return

        required_role = interaction.guild.get_role(
            target_role_id(
                str(row["target_type"])
            )
        )

        if (
            required_role
            and required_role not in applicant.roles
        ):
            await interaction.response.send_message(
                (
                    f"この募集は "
                    f"{required_role.mention} "
                    f"向けです。"
                ),
                ephemeral=True,
            )
            return

        application_id = create_application(
            int(row["id"]),
            interaction.message.id,
            owner_id,
            applicant.id,
        )

        if application_id is None:
            await interaction.response.send_message(
                "すでに立候補済みです。",
                ephemeral=True,
            )
            return

        confirm_channel = get_text_channel(
            interaction.guild,
            APPLICATION_CONFIRM_CHANNEL_ID,
        )

        owner = await get_member_safe(
            interaction.guild,
            owner_id,
        )

        if confirm_channel is None:
            await interaction.response.send_message(
                "立候補確認チャンネルが見つかりません。",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="💞 裏募集への立候補",
            description=(
                f"{applicant.mention} さんから\n"
                "立候補が届きました。"
            ),
            color=discord.Color.pink(),
            timestamp=datetime.now(timezone.utc),
        )

        embed.add_field(
            name="募集主",
            value=(
                owner.mention
                if owner
                else f"<@{owner_id}>"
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
            name="募集",
            value=interaction.message.jump_url,
            inline=False,
        )

        embed.set_thumbnail(
            url=applicant.display_avatar.url
        )

        decision_message = await confirm_channel.send(
            content=(
                owner.mention
                if owner
                else f"<@{owner_id}>"
            ),
            embed=embed,
            view=ApplicationDecisionView(),
            allowed_mentions=discord.AllowedMentions(
                users=True,
                roles=False,
                everyone=False,
            ),
        )

        set_application_decision_message(
            application_id,
            decision_message.id,
        )

        await send_admin_log(
            interaction.guild,
            (
                f"💞 立候補\n"
                f"募集ID: {row['id']}\n"
                f"募集主: {owner_id}\n"
                f"応募者: {applicant.id}"
            ),
        )

        await interaction.response.send_message(
            "✅ 立候補を送りました！\n"
            "募集主の確認をお待ちください。",
            ephemeral=True,
        )

    @discord.ui.button(
        label="取消",
        emoji="🗑️",
        style=discord.ButtonStyle.danger,
        custom_id="ura_recruit:cancel",
    )
    async def cancel(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        if interaction.message is None:
            return

        row = get_recruitment_by_message(
            interaction.message.id
        )

        if row is None:
            await interaction.response.send_message(
                "募集情報が見つかりません。",
                ephemeral=True,
            )
            return

        member = interaction.user

        allowed = (
            member.id == int(row["owner_id"])
            or (
                isinstance(member, discord.Member)
                and is_admin(member)
            )
        )

        if not allowed:
            await interaction.response.send_message(
                "募集主または管理者だけ取消できます。",
                ephemeral=True,
            )
            return

        close_recruitment(
            int(row["id"])
        )

        embed = (
            interaction.message.embeds[0]
            if interaction.message.embeds
            else discord.Embed()
        )

        embed.color = discord.Color.dark_grey()

        embed.set_footer(
            text="この募集は終了しました"
        )

        await interaction.response.edit_message(
            embed=embed,
            view=None,
        )

        if interaction.guild:
            await send_admin_log(
                interaction.guild,
                (
                    f"🗑️ 募集取消\n"
                    f"募集ID: {row['id']}\n"
                    f"操作: {member.id}"
                ),
            )


# =========================================================
# 立候補 承認・拒否
# =========================================================

class ApplicationDecisionView(discord.ui.View):

    def __init__(self):
        super().__init__(
            timeout=None
        )

    async def get_row(
        self,
        interaction: discord.Interaction,
    ) -> Optional[sqlite3.Row]:

        if interaction.message is None:
            return None

        return get_application_by_decision_message(
            interaction.message.id
        )

    @discord.ui.button(
        label="承認",
        emoji="✅",
        style=discord.ButtonStyle.success,
        custom_id="ura_recruit:approve",
    )
    async def approve(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        row = await self.get_row(
            interaction
        )

        if row is None:
            await interaction.response.send_message(
                "立候補データが見つかりません。",
                ephemeral=True,
            )
            return

        if row["status"] != "pending":
            await interaction.response.send_message(
                "この立候補は処理済みです。",
                ephemeral=True,
            )
            return

        member = interaction.user

        allowed = (
            member.id == int(row["owner_id"])
            or (
                isinstance(member, discord.Member)
                and is_admin(member)
            )
        )

        if not allowed:
            await interaction.response.send_message(
                "募集主または管理者だけ操作できます。",
                ephemeral=True,
            )
            return

        await interaction.response.defer(
            ephemeral=True
        )

        guild = interaction.guild

        if guild is None:
            return

        owner = await get_member_safe(
            guild,
            int(row["owner_id"]),
        )

        applicant = await get_member_safe(
            guild,
            int(row["applicant_id"]),
        )

        set_application_status(
            int(row["id"]),
            "approved",
        )

        if applicant:
            try:
                await applicant.send(
                    (
                        f"✅ **{guild.name}** の裏募集への"
                        "立候補が承認されました！\n\n"
                        f"募集主："
                        f"{owner.mention if owner else f'<@{row['owner_id']}>'}"
                    )
                )

            except discord.HTTPException:
                pass

        if owner and applicant:
            try:
                await owner.send(
                    (
                        "✅ 立候補を承認しました。\n\n"
                        f"応募者：{applicant.mention}\n"
                        f"ユーザー名：{applicant}\n\n"
                        "必要に応じてDMや個室で"
                        "連絡を取ってください。"
                    )
                )

            except discord.HTTPException:
                pass

        embed = (
            interaction.message.embeds[0]
            if interaction.message
            and interaction.message.embeds
            else discord.Embed(
                title="💞 裏募集への立候補"
            )
        )

        embed.color = discord.Color.green()

        embed.add_field(
            name="結果",
            value=(
                f"✅ 承認済み\n"
                f"応募者："
                f"{applicant.mention if applicant else row['applicant_id']}"
            ),
            inline=False,
        )

        if interaction.message:
            try:
                await interaction.message.edit(
                    embed=embed,
                    view=None,
                )
            except discord.HTTPException:
                pass

        await send_admin_log(
            guild,
            (
                f"✅ 立候補承認\n"
                f"募集主: {row['owner_id']}\n"
                f"応募者: {row['applicant_id']}"
            ),
        )

        await interaction.followup.send(
            "✅ 立候補を承認しました。",
            ephemeral=True,
        )

    @discord.ui.button(
        label="お断り",
        emoji="❌",
        style=discord.ButtonStyle.danger,
        custom_id="ura_recruit:reject",
    )
    async def reject(
        self,
        interaction: discord.Interaction,
        _: discord.ui.Button,
    ) -> None:

        row = await self.get_row(
            interaction
        )

        if row is None:
            await interaction.response.send_message(
                "立候補データが見つかりません。",
                ephemeral=True,
            )
            return

        if row["status"] != "pending":
            await interaction.response.send_message(
                "この立候補は処理済みです。",
                ephemeral=True,
            )
            return

        member = interaction.user

        allowed = (
            member.id == int(row["owner_id"])
            or (
                isinstance(member, discord.Member)
                and is_admin(member)
            )
        )

        if not allowed:
            await interaction.response.send_message(
                "募集主または管理者だけ操作できます。",
                ephemeral=True,
            )
            return

        await interaction.response.defer(
            ephemeral=True
        )

        guild = interaction.guild

        if guild is None:
            return

        applicant = await get_member_safe(
            guild,
            int(row["applicant_id"]),
        )

        set_application_status(
            int(row["id"]),
            "rejected",
        )

        if applicant:
            try:
                await applicant.send(
                    (
                        f"❌ **{guild.name}** の裏募集への"
                        "立候補は今回は見送られました。"
                    )
                )
            except discord.HTTPException:
                pass

        embed = (
            interaction.message.embeds[0]
            if interaction.message
            and interaction.message.embeds
            else discord.Embed(
                title="💞 裏募集への立候補"
            )
        )

        embed.color = discord.Color.red()

        embed.add_field(
            name="結果",
            value="❌ お断り済み",
            inline=False,
        )

        if interaction.message:
            try:
                await interaction.message.edit(
                    embed=embed,
                    view=None,
                )
            except discord.HTTPException:
                pass

        await send_admin_log(
            guild,
            (
                f"❌ 立候補拒否\n"
                f"募集主: {row['owner_id']}\n"
                f"応募者: {row['applicant_id']}"
            ),
        )

        await interaction.followup.send(
            "❌ 立候補をお断りしました。",
            ephemeral=True,
        )


# =========================================================
# Bot
# =========================================================

intents = discord.Intents.default()

intents.guilds = True
intents.members = True


class UraRecruitBot(commands.Bot):

    def __init__(self):
        super().__init__(
            command_prefix="!",
            intents=intents,
        )

    async def setup_hook(self):

        init_db()

        # 再起動してもボタンが使える
        self.add_view(
            RecruitMainPanel()
        )

        self.add_view(
            RecruitmentActionView()
        )

        self.add_view(
            ApplicationDecisionView()
        )

        guild = discord.Object(
            id=GUILD_ID
        )

        self.tree.copy_global_to(
            guild=guild
        )

        synced = await self.tree.sync(
            guild=guild
        )

        log.info(
            "Synced %s commands",
            len(synced),
        )

    async def on_ready(self):

        log.info(
            "Logged in as %s (%s)",
            self.user,
            self.user.id if self.user else "?",
        )


bot = UraRecruitBot()


# =========================================================
# セットアップコマンド
# =========================================================

@bot.tree.command(
    name="setup_recruit_panel",
    description="裏募集パネルを設置します",
)
@app_commands.guild_only()
@app_commands.checks.has_permissions(
    administrator=True
)
async def setup_recruit_panel(
    interaction: discord.Interaction,
) -> None:

    guild = interaction.guild

    if guild is None:
        return

    channel = get_text_channel(
        guild,
        RECRUIT_PANEL_CHANNEL_ID,
    )

    if channel is None:
        await interaction.response.send_message(
            "募集パネルチャンネルが見つかりません。",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title="🌙 裏募集パネル",
        description=(
            "下のボタンから裏募集を作成できます。\n\n"
            "📝 **募集作成**\n"
            "女性向け／男性向けを選択し、"
            "匿名または記名で募集できます。\n\n"
            "✏️ **募集編集**\n"
            "自分が現在出している募集を編集できます。\n\n"
            "🗑️ **募集削除**\n"
            "自分の募集を終了できます。\n\n"
            "募集投稿には **立候補ボタン** が付きます。\n"
            "立候補すると募集主専用の確認チャンネルに届き、"
            "募集主が承認またはお断りを選択できます。"
        ),
        color=discord.Color.from_rgb(
            190,
            100,
            210,
        ),
    )

    await channel.send(
        embed=embed,
        view=RecruitMainPanel(),
    )

    await interaction.response.send_message(
        f"✅ {channel.mention} に裏募集パネルを設置しました。",
        ephemeral=True,
    )


# =========================================================
# エラーハンドラー
# =========================================================

@setup_recruit_panel.error
async def setup_recruit_panel_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
):

    if isinstance(
        error,
        app_commands.MissingPermissions,
    ):

        if interaction.response.is_done():
            await interaction.followup.send(
                "管理者専用コマンドです。",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "管理者専用コマンドです。",
                ephemeral=True,
            )

        return

    log.exception(
        "setup_recruit_panel error",
        exc_info=error,
    )


# =========================================================
# 起動
# =========================================================

if __name__ == "__main__":

    if not TOKEN:
        raise RuntimeError(
            "環境変数 DISCORD_TOKEN を設定してください。"
        )

    bot.run(TOKEN)
