"""Generate all placeholder SVG assets for the yuri game."""

import os

BASE_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend", "assets")

# Character color palette
CHAR_COLORS = {
    "sakuranoin": {"main": "#FF6B8A", "bg": "#FFF0F3", "hair": "#2C1810"},
    "urara": {"main": "#9B59B6", "bg": "#F5EEF8", "hair": "#4A235A"},
    "yuri": {"main": "#F8C471", "bg": "#FEF9E7", "hair": "#7D6608"},
    "kokoro": {"main": "#F1948A", "bg": "#FDEDEC", "hair": "#641E16"},
    "ran": {"main": "#5D6D7E", "bg": "#EBF5FB", "hair": "#1B2631"},
    "tsubasa": {"main": "#48C9B0", "bg": "#E8F8F5", "hair": "#0E6251"},
    "tsubaki": {"main": "#E74C3C", "bg": "#FDEDEC", "hair": "#78281F"},
    "haruka": {"main": "#85C1E9", "bg": "#EBF5FB", "hair": "#1A5276"},
    "sayo": {"main": "#D7BDE2", "bg": "#F4ECF7", "hair": "#6C3483"},
    "reika": {"main": "#F1C40F", "bg": "#FEF9E7", "hair": "#7D6608"},
    "mari": {"main": "#F5B7B1", "bg": "#FDEDEC", "hair": "#922B21"},
}

CHAR_NAMES_CN = {
    "sakuranoin": "樱花院", "urara": "乌拉拉", "yuri": "尤莉",
    "kokoro": "白鳥こころ", "ran": "黒澤蘭", "tsubasa": "七海翼",
    "tsubaki": "緋宮椿", "haruka": "月見遥", "sayo": "神薙小夜",
    "reika": "黄金院麗華", "mari": "凤条院茉莉",
}

CHAR_NAMES_JP = {
    "sakuranoin": "桜花院", "urara": "占ら", "yuri": "百合",
    "kokoro": "白鳥こころ", "ran": "黒澤蘭", "tsubasa": "七海翼",
    "tsubaki": "緋宮椿", "haruka": "月見遥", "sayo": "神薙小夜",
    "reika": "黄金院麗華", "mari": "鳳条院茉莉",
}


def generate_character_svg(char_id: str) -> str:
    """Generate a character portrait placeholder SVG."""
    colors = CHAR_COLORS.get(char_id, CHAR_COLORS["yuri"])
    name_cn = CHAR_NAMES_CN.get(char_id, char_id)
    name_jp = CHAR_NAMES_JP.get(char_id, char_id)

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 900" width="600" height="900">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{colors['bg']}"/>
      <stop offset="100%" stop-color="{colors['main']}" stop-opacity="0.2"/>
    </linearGradient>
  </defs>
  <rect width="600" height="900" fill="url(#bg)" rx="8"/>
  <!-- Hair / Head circle -->
  <ellipse cx="300" cy="280" rx="90" ry="95" fill="{colors['hair']}" opacity="0.85"/>
  <circle cx="300" cy="300" r="75" fill="#FDEBD0"/>
  <!-- Eyes -->
  <ellipse cx="275" cy="295" rx="8" ry="10" fill="{colors['hair']}"/>
  <ellipse cx="325" cy="295" rx="8" ry="10" fill="{colors['hair']}"/>
  <!-- Mouth -->
  <path d="M 285 320 Q 300 335 315 320" stroke="#E74C3C" stroke-width="2" fill="none"/>
  <!-- Body -->
  <path d="M 210 380 L 200 650 L 400 650 L 390 380 Z" fill="{colors['main']}" opacity="0.6"/>
  <!-- Shoulders -->
  <ellipse cx="300" cy="380" rx="100" ry="30" fill="{colors['main']}" opacity="0.5"/>
  <!-- Name label background -->
  <rect x="150" y="680" width="300" height="80" rx="12" fill="white" opacity="0.85"/>
  <!-- Name -->
  <text x="300" y="720" text-anchor="middle" font-family="sans-serif" font-size="32" font-weight="bold" fill="{colors['hair']}">{name_cn}</text>
  <text x="300" y="748" text-anchor="middle" font-family="sans-serif" font-size="16" fill="#888">{name_jp}</text>
  <!-- Decoration -->
  <text x="300" y="850" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#CCC">[ 立绘占位 · Placeholder ]</text>
</svg>'''


def generate_background_svg(name: str, label_cn: str) -> str:
    """Generate a background scene placeholder SVG."""
    colors_map = {
        "classroom": ("#FDEBD0", "#D4E6F1", "#E8DAEF"),
        "schoolyard": ("#A9DFBF", "#7DCEA0", "#D5F5E3"),
        "rooftop": ("#AED6F1", "#85C1E9", "#D6EAF8"),
        "library": ("#E8DAEF", "#D7BDE2", "#F4ECF7"),
        "cafeteria": ("#FAE5D3", "#F5CBA7", "#FDEBD0"),
        "festival": ("#F9E79F", "#F7DC6F", "#FCF3CF"),
        "onsen": ("#D6EAF8", "#AED6F1", "#EBF5FB"),
        "ceremony": ("#F5B7B1", "#F1948A", "#FDEDEC"),
    }
    colors = colors_map.get(name, ("#E8DAEF", "#D7BDE2", "#F4ECF7"))

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1920 1080" width="1920" height="1080">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{colors[2]}"/>
      <stop offset="100%" stop-color="{colors[0]}"/>
    </linearGradient>
  </defs>
  <!-- Sky -->
  <rect width="1920" height="700" fill="url(#sky)"/>
  <!-- Ground -->
  <rect y="700" width="1920" height="380" fill="{colors[1]}"/>
  <rect y="700" width="1920" height="8" fill="{colors[2]}" opacity="0.5"/>
  <!-- Horizon line -->
  <line x1="0" y1="700" x2="1920" y2="700" stroke="{colors[0]}" stroke-width="2" opacity="0.3"/>
  <!-- Floating particles -->
  <circle cx="200" cy="300" r="4" fill="white" opacity="0.3"/>
  <circle cx="800" cy="200" r="3" fill="white" opacity="0.2"/>
  <circle cx="1400" cy="400" r="5" fill="white" opacity="0.25"/>
  <circle cx="500" cy="450" r="3" fill="white" opacity="0.15"/>
  <!-- Scene label -->
  <text x="960" y="540" text-anchor="middle" font-family="sans-serif" font-size="60" fill="white" opacity="0.4" font-weight="bold">{label_cn}</text>
  <text x="960" y="1020" text-anchor="middle" font-family="sans-serif" font-size="24" fill="white" opacity="0.3">[ 场景占位 · Placeholder Background ]</text>
</svg>'''


def generate_card_svg(card_id: str, card_name: str, card_type: str) -> str:
    """Generate a card illustration placeholder SVG."""
    type_colors = {
        "gift": "#F4C0D1",
        "equip": "#FAC775",
        "mind": "#AFA9EC",
        "relation": "#F09595",
        "defense": "#5DCAA5",
        "tool": "#85B7EB",
    }
    type_icons = {
        "gift": "🎁",
        "equip": "👗",
        "mind": "💜",
        "relation": "💔",
        "defense": "🛡️",
        "tool": "🔧",
    }
    color = type_colors.get(card_type, "#CCC")
    icon = type_icons.get(card_type, "?")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 140 140" width="140" height="140">
  <rect width="140" height="140" fill="{color}" opacity="0.3" rx="8"/>
  <text x="70" y="55" text-anchor="middle" font-size="36">{icon}</text>
  <text x="70" y="85" text-anchor="middle" font-family="sans-serif" font-size="20" fill="#555" font-weight="bold">{card_name[0]}</text>
  <text x="70" y="115" text-anchor="middle" font-family="sans-serif" font-size="10" fill="#999">{card_type}</text>
</svg>'''


def main():
    """Generate all placeholder files."""
    # Characters
    char_dir = os.path.join(BASE_DIR, "characters")
    os.makedirs(char_dir, exist_ok=True)
    for char_id, name_cn in CHAR_NAMES_CN.items():
        svg = generate_character_svg(char_id)
        path = os.path.join(char_dir, f"{char_id}.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
        print(f"  ✓ {char_id}.svg ({name_cn})")

    # Backgrounds
    bg_dir = os.path.join(BASE_DIR, "backgrounds")
    os.makedirs(bg_dir, exist_ok=True)
    backgrounds = [
        ("classroom", "教室"),
        ("schoolyard", "校庭"),
        ("rooftop", "天台"),
        ("library", "图书馆"),
        ("cafeteria", "食堂"),
        ("festival", "文化祭"),
        ("onsen", "温泉旅馆"),
        ("ceremony", "毕业典礼"),
    ]
    for bg_id, label in backgrounds:
        svg = generate_background_svg(bg_id, label)
        path = os.path.join(bg_dir, f"{bg_id}.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)
        print(f"  ✓ {bg_id}.svg ({label})")

    # Cards
    card_dir = os.path.join(BASE_DIR, "cards")
    os.makedirs(card_dir, exist_ok=True)
    card_types = {
        "gift": [
            "gift_chocolate", "gift_rose", "gift_perfume", "gift_loveletter",
            "gift_bento", "gift_scarf", "gift_album", "gift_cd",
            "gift_picturebook", "gift_amulet", "gift_telescope", "gift_coffee",
            "gift_ring", "gift_plushie", "gift_notebook",
        ],
        "equip": [
            "equip_dress", "equip_heels", "equip_bag", "equip_lipstick",
            "equip_oil", "equip_lens", "equip_earrings", "equip_stockings",
            "equip_glowstick", "equip_pen",
        ],
        "mind": [
            "mind_moonlight", "mind_rumor", "mind_transfer", "mind_scar",
            "mind_gossip", "mind_smear", "mind_mudsling", "mind_expose",
        ],
        "relation": [
            "relation_steal", "relation_distrust", "relation_harem",
            "relation_coerce", "relation_scandal", "relation_moral",
        ],
        "defense": [
            "defense_stubborn", "defense_bff", "defense_amnesia",
            "defense_reflect", "defense_talisman", "defense_stillwater",
            "defense_endure", "defense_advocate",
        ],
        "tool": [
            "tool_diary", "tool_share", "tool_inspire", "tool_jealousy",
            "tool_makeover", "tool_gym", "tool_course", "tool_breakthrough",
            "tool_thief", "tool_fashion", "tool_confessletter", "tool_bloodletter",
        ],
    }
    card_names = {
        "gift_chocolate": "巧克力", "gift_rose": "玫瑰花束", "gift_perfume": "香水",
        "gift_loveletter": "情书", "gift_bento": "手作便当", "gift_scarf": "围巾",
        "gift_album": "相册", "gift_cd": "CD", "gift_picturebook": "绘本",
        "gift_amulet": "护身符", "gift_telescope": "星空望远镜", "gift_coffee": "咖啡",
        "gift_ring": "戒指", "gift_plushie": "布偶", "gift_notebook": "笔记本",
        "equip_dress": "礼服", "equip_heels": "高跟鞋", "equip_bag": "名牌手提包",
        "equip_lipstick": "限定口红", "equip_oil": "香氛精油", "equip_lens": "隐形眼镜",
        "equip_earrings": "珍珠耳环", "equip_stockings": "丝绸长袜",
        "equip_glowstick": "校园偶像应援棒", "equip_pen": "钢笔",
        "mind_moonlight": "月下定情", "mind_rumor": "谣言中伤", "mind_transfer": "移情别恋",
        "mind_scar": "朱砂痣", "mind_gossip": "流言蜚语", "mind_smear": "抹黑",
        "mind_mudsling": "泼脏水", "mind_expose": "跟踪曝光",
        "relation_steal": "夺爱", "relation_distrust": "信任崩塌",
        "relation_harem": "修罗场", "relation_coerce": "胁迫",
        "relation_scandal": "绯闻发酵", "relation_moral": "道德沦丧",
        "defense_stubborn": "死心眼", "defense_bff": "闺蜜挡刀",
        "defense_amnesia": "失忆", "defense_reflect": "谣言反弹",
        "defense_talisman": "护符", "defense_stillwater": "心如止水",
        "defense_endure": "默默忍受", "defense_advocate": "闺蜜辩护",
        "tool_diary": "偷窥日记", "tool_share": "共享心事",
        "tool_inspire": "灵光乍现", "tool_jealousy": "嫉妒之火",
        "tool_makeover": "形象改造", "tool_gym": "健身房特训",
        "tool_course": "名媛课程", "tool_breakthrough": "突破自我",
        "tool_thief": "偷衣贼", "tool_fashion": "时尚审判",
        "tool_confessletter": "告白书", "tool_bloodletter": "血书",
    }

    for ctype, ids in card_types.items():
        for cid in ids:
            name = card_names.get(cid, cid)
            svg = generate_card_svg(cid, name, ctype)
            path = os.path.join(card_dir, f"{cid}.svg")
            with open(path, "w", encoding="utf-8") as f:
                f.write(svg)
        print(f"  ✓ {len(ids)} {ctype} card SVGs generated")

    print("\n✅ All placeholder SVGs generated!")


if __name__ == "__main__":
    main()
