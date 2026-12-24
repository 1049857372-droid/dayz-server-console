"""spawnabletypes.xml（物品配件 / 初始货品表）的解析与「定点改写」。

和 ``types_doc`` 同样的取舍：**文本切片**，不重排整份文件。
原版 ``cfgspawnabletypes.xml`` 有 5000+ 行、738 个 ``<type>``，用 DOM 重写会把
注释、缩进、属性顺序全部洗掉。

与 types.xml 的结构差异（决定了必须单独一套解析器）
--------------------------------------------------
- 一个 ``<type>`` 里可以有**多组** ``<attachments>``，每组是独立的概率池
- ``<cargo>`` 有两种形态：
  ``<cargo preset="foodArmy" />``（引用 cfgrandompresets.xml 的预设）
  ``<cargo chance="1"><item .../></cargo>``（内联货品）
- 健康度用 ``<damage min max />``（部分版本写作 ``<health>``）
- 还有 ``<hoarder />``、``<tag name="shelves" />``
- ``<item>`` 的 ``chance`` 可以省略（走默认值）

本模块只认识上述节点，**不认识的子节点原样保留**——将来版本新增标签也不会被破坏。
不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

ROOT_TAG = "spawnabletypes"

GROUP_KINDS: tuple[str, ...] = ("attachments", "cargo")
GROUP_LABELS: dict[str, str] = {"attachments": "配件", "cargo": "货品"}

# 健康度：两种写法都认，统一成 (min, max)
_DAMAGE_TAGS: tuple[str, ...] = ("damage", "health")

_TYPE_RE = re.compile(r"<type\b([^>]*)>", re.S)
_GROUP_RE = re.compile(r"<(attachments|cargo)\b([^>]*?)(/?)>", re.S)
_ITEM_RE = re.compile(r"<item\b([^>]*?)(/?)>", re.S)
_DAMAGE_RE = re.compile(r"<(damage|health)\b([^>]*?)(/?)>", re.S)
_HOARDER_RE = re.compile(r"<hoarder\b[^>]*?/?>", re.S)
_TAG_RE = re.compile(r"<tag\b([^>]*?)(/?)>", re.S)
_ATTR_RE = re.compile(r'([\w:]+)\s*=\s*"([^"]*)"')
_ROOT_RE = re.compile(r"<\s*([A-Za-z_][\w.:-]*)")


def _attrs(chunk: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in _ATTR_RE.finditer(chunk)}


def root_tag(text: str) -> str:
    """第一个真正的元素名（跳过 XML 声明、注释与 DOCTYPE）。

    与 ``types_doc._root_tag`` 保持同一套逻辑：跳过任意个注释块。写成固定
    次数会在「根标签前有一整块 ASCII 画框注释」的文件上失败（一个边框就是
    6 个 ``<!-- … -->``），返回空串后配件表会被判成「不是 spawnabletypes」
    而整表禁用。
    """
    t = text
    for _ in range(10000):
        t = t.lstrip("\ufeff \t\r\n")
        if t.startswith("<?"):
            end = t.find("?>")
            if end < 0:
                return ""
            t = t[end + 2:]
            continue
        if t.startswith("<!--"):
            end = t.find("-->")
            if end < 0:
                return ""
            t = t[end + 3:]
            continue
        if t.startswith("<!"):          # <!DOCTYPE …> / <!ENTITY …>
            end = t.find(">")
            if end < 0:
                return ""
            t = t[end + 1:]
            continue
        break
    m = _ROOT_RE.match(t)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- 数据结构
@dataclass
class SpawnItem:
    """``<item name="X" chance="0.5" />``"""

    name: str
    chance: str = ""            # 空串表示原文没写 chance
    start: int = 0
    end: int = 0


@dataclass
class SpawnGroup:
    """一组 ``<attachments>`` 或 ``<cargo>``。区间按整行取，删除时不留空行。"""

    kind: str                   # attachments | cargo
    chance: str = ""
    preset: str = ""            # cargo preset 引用
    items: list[SpawnItem] = field(default_factory=list)
    start: int = 0              # 组首行的行首
    end: int = 0                # 组末行换行符之后

    @property
    def preset_ref(self) -> bool:
        return bool(self.preset) and not self.items

    def summary(self) -> str:
        if self.preset_ref:
            return f"预设 {self.preset}"
        return f"{len(self.items)} 项" + (f" · {self.chance}" if self.chance else "")


@dataclass
class SpawnEntry:
    """一个 ``<type name="...">`` 条目。区间相对整份文本。"""

    index: int
    name: str
    start: int                          # '<type' 起点
    end: int                            # '</type>' 之后
    groups: list[SpawnGroup] = field(default_factory=list)
    damage: tuple[str, str] | None = None
    damage_tag: str = "damage"          # 原文用的是 damage 还是 health
    damage_span: tuple[int, int] | None = None   # 整个 <damage .../> 区间
    hoarder: bool = False
    hoarder_span: tuple[int, int] | None = None
    tags: list[str] = field(default_factory=list)
    tag_spans: list[tuple[int, int]] = field(default_factory=list)

    # -- 查询 ---------------------------------------------------------
    def groups_of(self, kind: str) -> list[SpawnGroup]:
        return [g for g in self.groups if g.kind == kind]

    def attachment_count(self) -> int:
        return sum(len(g.items) for g in self.groups if g.kind == "attachments")

    def cargo_count(self) -> int:
        return sum(len(g.items) for g in self.groups if g.kind == "cargo")

    def preset_count(self) -> int:
        return sum(1 for g in self.groups if g.preset_ref)

    def damage_text(self) -> str:
        if self.damage is None:
            return ""
        return f"{_fmt_num(self.damage[0])} ~ {_fmt_num(self.damage[1])}"

    def shape(self) -> str:
        """一眼看出这个条目都配了什么，表格里用。"""
        bits: list[str] = []
        a = self.attachment_count()
        c = self.cargo_count()
        p = self.preset_count()
        if a:
            bits.append(f"配件 {a}")
        if c:
            bits.append(f"货品 {c}")
        if p:
            bits.append(f"预设 {p}")
        if self.hoarder:
            bits.append("仓库")
        if self.tags:
            bits.append("标签 " + "/".join(self.tags))
        if self.damage is not None:
            bits.append(f"耐久 {self.damage_text()}")
        return " · ".join(bits)


# ---------------------------------------------------------------- 文档
class SpawnDocument:
    """一份 spawnabletypes.xml 的可编辑视图。"""

    def __init__(self, text: str, unit: str = "\t", eol: str = "\n") -> None:
        self._text = text
        self.unit = unit
        self.eol = eol
        self.root = root_tag(text)
        self.entries: list[SpawnEntry] = []
        self.parse()

    # -- 解析 ---------------------------------------------------------
    def parse(self) -> None:
        text = self._text
        self.entries = []
        for m in _TYPE_RE.finditer(text):
            name = _attrs(m.group(1)).get("name")
            if name is None:
                continue
            if m.group(0).rstrip().endswith("/>"):
                end = m.end()
            else:
                close = text.find("</type>", m.end())
                end = (close + len("</type>")) if close >= 0 else len(text)
            e = SpawnEntry(index=len(self.entries), name=name,
                           start=m.start(), end=end)
            body_start = m.end()
            self._read_groups(e, body_start, end)
            self._read_simple(e, body_start, end)
            self.entries.append(e)

    def _read_groups(self, e: SpawnEntry, base: int, limit: int) -> None:
        text = self._text
        pos = base
        while True:
            m = _GROUP_RE.search(text, pos, limit)
            if m is None:
                break
            kind = m.group(1)
            attrs = _attrs(m.group(2))
            self_closing = m.group(3) == "/"
            if self_closing:
                raw_end = m.end()
            else:
                close = text.find(f"</{kind}>", m.end())
                raw_end = (close + len(f"</{kind}>")) if close >= 0 and close < limit else m.end()
            g = SpawnGroup(kind=kind, chance=attrs.get("chance", ""),
                           preset=attrs.get("preset", ""))
            if not self_closing:
                inner = text[m.end():raw_end]
                for im in _ITEM_RE.finditer(inner):
                    ia = _attrs(im.group(1))
                    if "name" not in ia:
                        continue
                    g.items.append(SpawnItem(
                        name=ia["name"],
                        chance=ia.get("chance", ""),
                        start=m.end() + im.start(),
                        end=m.end() + im.end(),
                    ))
            # 区间扩到整行：删一组不会留下空行
            line_start = text.rfind("\n", 0, m.start()) + 1
            nl = text.find("\n", raw_end)
            line_end = (nl + 1) if nl >= 0 else raw_end
            # 行首只有空白才吃进来，避免跨行吞掉别的节点
            if text[line_start:m.start()].strip():
                line_start = m.start()
            g.start, g.end = line_start, line_end
            e.groups.append(g)
            pos = raw_end

    def _read_simple(self, e: SpawnEntry, base: int, limit: int) -> None:
        text = self._text
        m = _DAMAGE_RE.search(text, base, limit)
        if m is not None:
            a = _attrs(m.group(2))
            e.damage_tag = m.group(1)
            e.damage = (a.get("min", "0"), a.get("max", "1"))
            e.damage_span = (m.start(), m.end())
        h = _HOARDER_RE.search(text, base, limit)
        if h is not None:
            e.hoarder = True
            e.hoarder_span = (h.start(), h.end())
        for tm in _TAG_RE.finditer(text, base, limit):
            name = _attrs(tm.group(1)).get("name")
            if name:
                e.tags.append(name)
                e.tag_spans.append((tm.start(), tm.end()))

    # -- 查询 ---------------------------------------------------------
    def text(self) -> str:
        return self._text

    @property
    def count(self) -> int:
        return len(self.entries)

    def get(self, index: int) -> SpawnEntry | None:
        if 0 <= index < len(self.entries):
            return self.entries[index]
        return None

    def index_of(self, name: str) -> int | None:
        low = name.strip().lower()
        for e in self.entries:
            if e.name.lower() == low:
                return e.index
        return None

    def stats(self) -> dict[str, int]:
        return {
            "types": len(self.entries),
            "attachments": sum(len(g.items) for e in self.entries
                               for g in e.groups if g.kind == "attachments"),
            "cargo": sum(len(g.items) for e in self.entries
                         for g in e.groups if g.kind == "cargo"),
            "presets": sum(e.preset_count() for e in self.entries),
            "damage": sum(1 for e in self.entries if e.damage is not None),
            "hoarder": sum(1 for e in self.entries if e.hoarder),
        }

    # -- 改写 ---------------------------------------------------------
    def _splice(self, edits: list[tuple[int, int, str]]) -> bool:
        """一批互不重叠的区间替换一次落盘，只重新解析一次。"""
        edits = [e for e in edits if e[0] is not None]
        if not edits:
            return False
        parts: list[str] = []
        cursor = 0
        for start, end, new in sorted(edits, key=lambda it: it[0]):
            if start < cursor:
                continue
            parts.append(self._text[cursor:start])
            parts.append(new)
            cursor = end
        parts.append(self._text[cursor:])
        self._text = "".join(parts)
        self.parse()
        return True

    def _line_indent(self, pos: int) -> str:
        """``pos`` 所在行的行首空白。pos 落在行首时也要能正确取到。"""
        start = self._text.rfind("\n", 0, pos) + 1
        end = start
        while end < len(self._text) and self._text[end] in " \t":
            end += 1
        return self._text[start:end]

    def _entry_indent(self, e: SpawnEntry) -> str:
        return self._line_indent(e.start)

    def render_group(self, g: SpawnGroup, indent: str) -> str:
        """把一组渲染成文本（含行尾换行）。"""
        attr = ""
        if g.chance:
            attr += f' chance="{g.chance}"'
        if g.preset_ref:
            return f'{indent}<{g.kind} preset="{g.preset}" />{self.eol}'
        head = f"{indent}<{g.kind}{attr}>"
        if not g.items:
            return head + f"{self.eol}{indent}</{g.kind}>{self.eol}"
        inner = indent + self.unit
        lines = [head]
        for it in g.items:
            a = f' name="{_esc(it.name)}"'
            if it.chance:
                a += f' chance="{it.chance}"'
            lines.append(f"{inner}<item{a} />")
        lines.append(f"{indent}</{g.kind}>")
        return self.eol.join(lines) + self.eol

    def _plan_entry(self, e: SpawnEntry, want: dict) -> list[tuple[int, int, str]]:
        """算出让条目变成 want 需要哪些区间替换。"""
        edits: list[tuple[int, int, str]] = []

        # -- 组：按位置逐个替换，多删少补 -----------------------------
        if want.get("groups") is not None:
            base_indent = self._entry_indent(e)
            target: list[SpawnGroup] = list(want["groups"])
            cur = e.groups
            for i in range(min(len(cur), len(target))):
                old, new = cur[i], target[i]
                if _same_group(old, new):
                    continue
                ind = self._line_indent(old.start)
                edits.append((old.start, old.end, self.render_group(new, ind)))
            if len(target) > len(cur):
                anchor = cur[-1].end if cur else e.start
                ind = self._line_indent(cur[-1].start) if cur else base_indent + self.unit
                if not cur:                       # 空条目：插在 <type> 行之后
                    nl = self._text.find("\n", e.start)
                    anchor = (nl + 1) if nl >= 0 else e.end
                    ind = base_indent + self.unit
                block = "".join(self.render_group(g, ind) for g in target[len(cur):])
                edits.append((anchor, anchor, block))
            elif len(cur) > len(target):
                for old in cur[len(target):]:
                    edits.append((old.start, old.end, ""))

        # -- 耐久 -----------------------------------------------------
        if want.get("damage", "keep") != "keep":
            dmg = want["damage"]
            if dmg is None:
                if e.damage_span is not None:
                    edits.append(_kill_line(self._text, e.damage_span, self.eol))
            else:
                lo, hi = str(dmg[0]), str(dmg[1])
                new = f'<{e.damage_tag} min="{lo}" max="{hi}" />'
                if e.damage_span is not None:
                    if e.damage != (lo, hi):
                        edits.append((e.damage_span[0], e.damage_span[1], new))
                else:
                    anchor, ind = self._append_anchor(e)
                    edits.append((anchor, anchor, f"{ind}{new}{self.eol}"))

        # -- hoarder --------------------------------------------------
        if want.get("hoarder") is not None:
            on = bool(want["hoarder"])
            if on and not e.hoarder:
                anchor, ind = self._append_anchor(e)
                edits.append((anchor, anchor, f"{ind}<hoarder />{self.eol}"))
            elif not on and e.hoarder_span is not None:
                edits.append(_kill_line(self._text, e.hoarder_span, self.eol))

        # -- 标签 -----------------------------------------------------
        if want.get("tags") is not None:
            tags = [str(t).strip() for t in want["tags"] if str(t).strip()]
            if tags != e.tags:
                if len(tags) == len(e.tags):
                    for (s, en), name in zip(e.tag_spans, tags):
                        m = _TAG_RE.match(self._text, s, en)
                        if m is not None and _attrs(m.group(1)).get("name") != name:
                            old = _attrs(m.group(1)).get("name", "")
                            off = m.group(1).find(f'name="{old}"')
                            if off >= 0:
                                p = m.start(1) + off + len("name=\"")
                                edits.append((p, p + len(old), _esc(name)))
                else:
                    removed = [sp for sp, _n in zip(e.tag_spans, e.tags) if _n not in tags]
                    for sp in removed:
                        edits.append(_kill_line(self._text, sp, self.eol))
                    added = [t for t in tags if t not in e.tags]
                    if added:
                        anchor, ind = self._append_anchor(e)
                        block = "".join(f'{ind}<tag name="{_esc(t)}" />{self.eol}'
                                        for t in added)
                        edits.append((anchor, anchor, block))
        return edits

    def _append_anchor(self, e: SpawnEntry) -> tuple[int, str]:
        """新子节点插在哪：最后一个组的下一行行首；没有组则 <type> 行之后。"""
        ind = self._entry_indent(e) + self.unit
        if e.groups:
            return e.groups[-1].end, ind
        nl = self._text.find("\n", e.start)
        return ((nl + 1) if nl >= 0 else e.end), ind

    def _next_line_start(self, pos: int) -> int:
        """``pos`` 若正好在换行符上，返回下一行行首；否则原样返回。"""
        for nl in (self.eol, "\r\n", "\n"):
            if self._text.startswith(nl, pos):
                return pos + len(nl)
        return pos

    def apply_entry(self, index: int, want: dict) -> bool:
        """按字段字典改一个条目（弹窗保存用）。"""
        e = self.get(index)
        if e is None or not want:
            return False
        return self._splice(self._plan_entry(e, want))

    def add_entry(self, name: str, want: dict | None = None) -> tuple[bool, str]:
        """新增一个 ``<type>``：追加到根节点最后一个条目之后。"""
        name = (name or "").strip()
        if not name:
            return False, "物品名不能为空"
        if self.index_of(name) is not None:
            return False, f"{name} 已经在这个文件里了"
        if not self.entries:
            return False, "文件里还没有任何 <type>，请先用「文档模式」建好骨架"

        last = self.entries[-1]
        ind = self._entry_indent(last)
        want = dict(want or {})
        body: list[str] = [f'{ind}<type name="{_esc(name)}">{self.eol}']
        for g in (want.get("groups") or []):
            body.append(self.render_group(g, ind + self.unit))
        if want.get("damage") is not None:
            lo, hi = want["damage"]
            body.append(f'{ind}{self.unit}<damage min="{lo}" max="{hi}" />{self.eol}')
        if want.get("hoarder"):
            body.append(f"{ind}{self.unit}<hoarder />{self.eol}")
        for t in (want.get("tags") or []):
            body.append(f'{ind}{self.unit}<tag name="{_esc(str(t))}" />{self.eol}')
        body.append(f"{ind}</type>{self.eol}")
        pos = self._next_line_start(last.end)
        block = "".join(body)
        if pos == last.end:                  # </type> 后面本来没有换行
            block = self.eol + block
        return self._splice([(pos, pos, block)]), f"{name} 已新增"

    def remove_entry(self, index: int) -> tuple[bool, str]:
        """删除一个 ``<type>``（含其整行区间）。"""
        e = self.get(index)
        if e is None:
            return False, "条目不存在"
        start = self._text.rfind("\n", 0, e.start) + 1
        nl = self._text.find("\n", e.end)
        end = (nl + 1) if nl >= 0 else e.end
        return self._splice([(start, end, "")]), f"{e.name} 已删除"


# ---------------------------------------------------------------- 工具
def _esc(value: str) -> str:
    return (value.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _fmt_num(value: str) -> str:
    """``0.700000`` → ``0.7``：只影响显示，不改文件里的原文。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    out = f"{f:.3f}".rstrip("0").rstrip(".")
    return out or "0"


def _same_group(a: SpawnGroup, b: SpawnGroup) -> bool:
    if a.kind != b.kind or a.chance != b.chance or a.preset != b.preset:
        return False
    if len(a.items) != len(b.items):
        return False
    return all(x.name == y.name and x.chance == y.chance
               for x, y in zip(a.items, b.items))


def _kill_line(text: str, span: tuple[int, int], eol: str) -> tuple[int, int, str]:
    """删掉一个节点所在的整行；行内有别的内容时只删节点本身。"""
    start, end = span
    line_start = text.rfind("\n", 0, start) + 1
    nl = text.find("\n", end)
    line_end = (nl + 1) if nl >= 0 else end
    if not text[line_start:start].strip() and not text[end:line_end].strip():
        return (line_start, line_end, "")
    return (start, end, "")


def sniff_unit(text: str) -> str:
    """从原文推断一级缩进单位（tab 还是几个空格）。"""
    m = re.search(r"\n(\s+)<type\b", text)
    if m is None:
        return "\t"
    ws = m.group(1)
    return "\t" if "\t" in ws else (" " * len(ws) if ws else "\t")
