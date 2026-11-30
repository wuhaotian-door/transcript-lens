"""transcript-lens · 设计规范常量 (Design Tokens)

根据 UI_REVIEW_v1.9.3 §6.1 固化。
本模块为纯常量、零 Qt import，用于开屏、欢迎页、各页面以及 QSS 间统一标准。
"""

from __future__ import annotations

# --- 布局与尺寸 ---
PAGE_PAD: tuple[int, int, int, int] = (22, 20, 22, 20)
CARD_PAD: tuple[int, int, int, int] = (20, 16, 20, 16)
CARD_GAP: int = 14
CARD_INNER_GAP: int = 10

CONTROL_H: int = 38
CONTROL_H_SM: int = 34

# --- 圆角 ---
RADIUS_CTRL: int = 8
RADIUS_CARD: int = 10
RADIUS_WINDOW: int = 12

# --- 字阶 ---
FONT_XS: int = 11        # BrandSub / CountPill / ListNote
FONT_SM: int = 12        # Tag / WindowTitle
FONT_BASE: int = 13      # 正文基线 / 输入框 / 按钮 / 提示
FONT_MD: int = 14        # H3 / NavButton
FONT_LG: int = 17        # H2 / BrandTitle
FONT_XL: int = 22        # 登录品牌大字
FONT_2XL: int = 26       # H1 页面主标题
FONT_DISPLAY: int = 30   # 欢迎语大字

# --- 色板：品牌蓝 ---
COLOR_PRIMARY: str = "#3B82F6"
COLOR_PRIMARY_HOVER: str = "#2F76E8"
COLOR_PRIMARY_PRESSED: str = "#2563EB"
COLOR_PRIMARY_LIGHT: str = "#EFF6FF"
COLOR_PRIMARY_BORDER: str = "#BFDBFE"

# --- 色板：语义反馈 ---
COLOR_DANGER: str = "#EF4444"
COLOR_DANGER_TEXT: str = "#B91C1C"
COLOR_SUCCESS: str = "#22C55E"
COLOR_WARNING: str = "#F59E0B"
COLOR_WARNING_TEXT: str = "#92400E"

# --- 色板：中性文字 ---
COLOR_INK: str = "#1F2430"
COLOR_INK_HEADING: str = "#0F172A"
COLOR_INK_MUTED: str = "#64748B"
COLOR_INK_SUBTLE: str = "#94A3B8"

# --- 色板：边框与分割线 ---
COLOR_LINE: str = "#E2E8F0"
COLOR_LINE_LIGHT: str = "#EEF2F7"
COLOR_LINE_DARK: str = "#CBD5E1"

# --- 色板：底色与表面 ---
COLOR_SURFACE: str = "#FFFFFF"
COLOR_SURFACE_ALT: str = "#F8FAFC"
COLOR_PAGE_BG: str = "#F1F5F9"
COLOR_SIDEBAR_BG: str = "#1E293B"

# --- 晨雾高级材质与低频呼吸动效 ---
COLOR_AMBIENT_NAVY_DEEP: str = "#132033"
COLOR_AMBIENT_NAVY_MID: str = "#1E293B"
COLOR_AMBIENT_DAWN_GOLD: str = "#FFBF70"
COLOR_AMBIENT_MIST_BLUE: str = "#38BDF8"
COLOR_GLASS_BORDER: str = "#DCE6F2"
COLOR_GLASS_SURFACE: str = "#FCFDFE"
COLOR_GLASS_TINT: str = "#F4F8FE"
COLOR_STREAM_FOG: str = "#7EA0C6"
BREATHING_INTERVAL_MS: int = 48
BREATHING_PERIOD_MS: int = 6400
STREAM_CLARITY_DURATION_MS: int = 460
STREAM_CLARITY_INTERVAL_MS: int = 32

# --- 头像色板（8 色封闭系统） ---
AVATAR_COLORS: tuple[str, ...] = (
    "#3B82F6", "#0EA5E9", "#8B5CF6", "#EC4899",
    "#F59E0B", "#10B981", "#6366F1", "#14B8A6",
)

# --- 工作台看板四组色板（主色 / 辅色 / 强调色 / 中性色，深浅层次分明） ---
# 1. 主色：晨霁蓝
COLOR_WB_PRIMARY_DARK: str = "#1D4ED8"
COLOR_WB_PRIMARY: str = COLOR_PRIMARY
COLOR_WB_PRIMARY_SOFT: str = "#60A5FA"
COLOR_WB_PRIMARY_BG: str = COLOR_PRIMARY_LIGHT
COLOR_WB_PRIMARY_BORDER: str = COLOR_PRIMARY_BORDER

# 2. 辅色：青黛绿
COLOR_WB_SECONDARY_DARK: str = "#0F766E"
COLOR_WB_SECONDARY: str = "#0D9488"
COLOR_WB_SECONDARY_SOFT: str = "#2DD4BF"
COLOR_WB_SECONDARY_BG: str = "#F0FDFA"
COLOR_WB_SECONDARY_BORDER: str = "#99F6E4"

# 3. 强调色：朝霞琥珀
COLOR_WB_ACCENT_DARK: str = "#B45309"
COLOR_WB_ACCENT: str = "#D97706"
COLOR_WB_ACCENT_SOFT: str = "#FBBF24"
COLOR_WB_ACCENT_BG: str = "#FFFBEB"
COLOR_WB_ACCENT_BORDER: str = "#FDE68A"

# 4. 中性色：岩灰晨雾
COLOR_WB_NEUTRAL_DARK: str = COLOR_INK_HEADING
COLOR_WB_NEUTRAL_INK: str = COLOR_INK
COLOR_WB_NEUTRAL_MUTED: str = COLOR_INK_MUTED
COLOR_WB_NEUTRAL_SUBTLE: str = COLOR_INK_SUBTLE
COLOR_WB_NEUTRAL_TRACK: str = COLOR_LINE
COLOR_WB_NEUTRAL_HOVER: str = COLOR_GLASS_TINT
COLOR_WB_NEUTRAL_SURFACE: str = COLOR_SURFACE
COLOR_WB_NEUTRAL_SURFACE_ALT: str = COLOR_SURFACE_ALT
COLOR_WB_NEUTRAL_BORDER: str = COLOR_GLASS_BORDER

# --- 党员发展标识（红底金字 + 金色呼吸光，见 ui/widgets/party_badge.py） ---
COLOR_PARTY_BADGE_BG: str = COLOR_DANGER_TEXT          # 深红底
COLOR_PARTY_BADGE_TEXT: str = COLOR_WB_ACCENT_BORDER   # 浅金字
COLOR_PARTY_BADGE_GLOW: str = COLOR_WB_ACCENT_SOFT     # 金色呼吸光

# 顶栏深海背景上的高对比中性/强调色组合
COLOR_WB_MASTHEAD_TEXT: str = "#F8FAFC"
COLOR_WB_MASTHEAD_MUTED: str = "#CBD5E1"
COLOR_WB_MASTHEAD_PILL_BG: str = "#17304D"
COLOR_WB_MASTHEAD_PILL_BORDER: str = "#35557A"
COLOR_WB_MASTHEAD_GOLD: str = COLOR_WB_ACCENT_BORDER

WORKBENCH_TONE_TOKENS: dict[str, dict[str, str]] = {
    "primary": {
        "dark": COLOR_WB_PRIMARY_DARK,
        "main": COLOR_WB_PRIMARY,
        "soft": COLOR_WB_PRIMARY_SOFT,
        "bg": COLOR_WB_PRIMARY_BG,
        "border": COLOR_WB_PRIMARY_BORDER,
        "reveal": "primary",
    },
    "secondary": {
        "dark": COLOR_WB_SECONDARY_DARK,
        "main": COLOR_WB_SECONDARY,
        "soft": COLOR_WB_SECONDARY_SOFT,
        "bg": COLOR_WB_SECONDARY_BG,
        "border": COLOR_WB_SECONDARY_BORDER,
        "reveal": "verification",
    },
    "accent": {
        "dark": COLOR_WB_ACCENT_DARK,
        "main": COLOR_WB_ACCENT,
        "soft": COLOR_WB_ACCENT_SOFT,
        "bg": COLOR_WB_ACCENT_BG,
        "border": COLOR_WB_ACCENT_BORDER,
        "reveal": "amber",
    },
    "neutral": {
        "dark": COLOR_WB_NEUTRAL_DARK,
        "main": COLOR_WB_NEUTRAL_MUTED,
        "soft": COLOR_WB_NEUTRAL_SUBTLE,
        "bg": COLOR_WB_NEUTRAL_SURFACE_ALT,
        "border": COLOR_WB_NEUTRAL_TRACK,
        "reveal": "primary",
    },
}

# 工作台进度环色阶（全部衍生自上述 4 组色板的深浅梯度）
WORKBENCH_RING_PALETTE: tuple[tuple[str, str], ...] = (
    (COLOR_WB_PRIMARY_DARK, COLOR_WB_PRIMARY_SOFT),
    (COLOR_WB_SECONDARY_DARK, COLOR_WB_SECONDARY_SOFT),
    (COLOR_WB_ACCENT_DARK, COLOR_WB_ACCENT_SOFT),
    (COLOR_WB_PRIMARY, COLOR_AMBIENT_MIST_BLUE),
    (COLOR_WB_SECONDARY, COLOR_WB_SECONDARY_SOFT),
    (COLOR_WB_NEUTRAL_MUTED, COLOR_WB_NEUTRAL_SUBTLE),
)

# 工作台动效时长（毫秒）
WORKBENCH_COUNTER_DURATION_MS: int = 440
WORKBENCH_RING_SWEEP_DURATION_MS: int = 560
WORKBENCH_HOVER_GLOW_DURATION_MS: int = 180
