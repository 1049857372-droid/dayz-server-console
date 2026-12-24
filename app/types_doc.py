"""types.xml（物品刷新表）的解析与「定点改写」。

为什么不用 ElementTree 重写整个文件
----------------------------------
原版 ``db/types.xml`` 有近 3 万行、3000 多个 ``<type>``，里面还有大量人工注释。
用 DOM 解析再序列化会把注释、缩进、属性顺序全部洗掉，改一个 nominal 值就把整个
文件重排一遍，diff 完全没法看。所以这里和 ``cfg_doc`` / ``ce_doc`` 一样走
**文本切片**：解析时记下每个值在原文里的字符区间，修改时只替换那一段。

支持的操作
----------
- 改数值字段：nominal / min / lifetime / restock / quantmin / quantmax / cost
- 改标记：count_in_cargo / count_in_hoarder / count_in_map / count_in_player / crafted / deloot
- 改分类：``<category name="..."/>``
- 改用途 / 等级 / 标签：usage、value、tag 的多行列表

本模块不依赖 Qt，可单独测试。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

# 可编辑的数值字段（也是表格里的列）
NUM_KEYS: tuple[str, ...] = (
    "nominal", "min", "lifetime", "restock", "quantmin", "quantmax", "cost",
)
NUM_LABELS: dict[str, str] = {
    "nominal": "目标数量",
    "min": "最小数量",
    "lifetime": "存活时间",
    "restock": "补货间隔",
    "quantmin": "数量下限",
    "quantmax": "数量上限",
    "cost": "权重",
}

FLAG_KEYS: tuple[str, ...] = (
    "count_in_cargo", "count_in_hoarder", "count_in_map",
    "count_in_player", "crafted", "deloot",
)
FLAG_LABELS: dict[str, str] = {
    "count_in_cargo": "背包内计数",
    "count_in_hoarder": "仓库计数",
    "count_in_map": "地图上计数",
    "count_in_player": "玩家身上计数",
    "crafted": "手工制作",
    "deloot": "动态事件",
}

LIST_KEYS: dict[str, str] = {"usage": "usage", "value": "value", "tag": "tag"}
LIST_LABELS: dict[str, str] = {"usage": "用途", "value": "等级", "tag": "标签"}

_TYPE_RE = re.compile(r"<type\b[^>]*>", re.S)
_NAME_RE = re.compile(r'name\s*=\s*"([^"]*)"')
_ROOT_RE = re.compile(r"<\s*([A-Za-z_][\w.:-]*)")
_NUM_RE_CACHE: dict[str, re.Pattern[str]] = {}
_FLAGS_RE = re.compile(r"<flags\b([^>]*?)/?>", re.S)
_ATTR_RE = re.compile(r'([\w:]+)\s*=\s*"([^"]*)"')
_CAT_RE = re.compile(r"<category\b[^>]*?/?>", re.S)


def _num_re(key: str) -> re.Pattern[str]:
    pat = _NUM_RE_CACHE.get(key)
    if pat is None:
        pat = re.compile(rf"<{key}\b[^>]*>(?P<val>-?\d+)\s*</{key}>", re.S)
        _NUM_RE_CACHE[key] = pat
    return pat


def _root_tag(text: str) -> str:
    """第一个真正的元素名（跳过 XML 声明、注释与 DOCTYPE）。

    不能只跳固定几次：模组作者常在根标签前放一整块 ASCII 画框注释，一个边框
    就是 6 个 ``<!-- … -->``（FOG_Types.xml 实测 6 个）。原先最多跳 5 次，会
    停在最后一个注释上、返回空串，随后 ``TypesDocument.root`` 变空，types 页
    判定「根标签不是 types」把整个表格禁用——文件本身完全正常，只是读不出来。
    这里改成跳过任意个数，并留次数上限防写坏的文件造成死循环。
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


@dataclass
class TypeEntry:
    """一个 ``<type>`` 条目。区间都是相对整份文本的字符下标。"""

    index: int
    name: str
    start: int                      # '<type' 的起点
    end: int                        # '</type>' 之后（自闭合则是 '/>' 之后）
    nums: dict[str, str] = field(default_factory=dict)
    num_spans: dict[str, tuple[int, int]] = field(default_factory=dict)
    flags: dict[str, str] = field(default_factory=dict)
    flag_spans: dict[str, tuple[int, int]] = field(default_factory=dict)
    category: str = ""
    cat_name_span: tuple[int, int] | None = None
    usages: list[str] = field(default_factory=list)
    values: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    # key -> [(名字区间, 整条标签区间), ...]
    list_spans: dict[str, list[tuple[tuple[int, int], tuple[int, int]]]] = field(default_factory=dict)

    def num(self, key: str, default: int = 0) -> int:
        try:
            return int(self.nums.get(key, default))
        except (TypeError, ValueError):
            return default

    def flag_on(self, key: str) -> bool:
        return str(self.flags.get(key, "0")).strip() in ("1", "true", "True")

    def tier_text(self) -> str:
        return " ".join(self.values)

    def usage_text(self) -> str:
        return " ".join(self.usages)


class TypesDocument:
    """一份 types.xml 的可编辑视图。"""

    def __init__(self, text: str) -> None:
        self._text = text
        self.root = _root_tag(text)
        self.entries: list[TypeEntry] = []
        # 打开文件时的 nominal 快照：整体缩放以它为基准，100% 即复原，反复缩放不会越滚越偏
        self._base_nominal: list[int] = []
        self.parse()

    # -- 解析 ---------------------------------------------------------
    def parse(self) -> None:
        text = self._text
        self.entries = []
        for i, m in enumerate(_TYPE_RE.finditer(text)):
            head = m.group(0)
            name_m = _NAME_RE.search(head)
            if name_m is None:
                continue
            if head.rstrip().endswith("/>"):
                end = m.end()
            else:
                close = text.find("</type>", m.end())
                end = (close + len("</type>")) if close >= 0 else len(text)
            block = text[m.start():end]
            e = TypeEntry(index=len(self.entries), name=name_m.group(1),
                          start=m.start(), end=end)
            self._read_nums(e, block, m.start())
            self._read_flags(e, block, m.start())
            self._read_category(e, block, m.start())
            for key in LIST_KEYS:
                items, spans = self._read_list(block, m.start(), key)
                if key == "usage":
                    e.usages = items
                elif key == "value":
                    e.values = items
                else:
                    e.tags = items
                e.list_spans[key] = spans
            self.entries.append(e)
        if not self._base_nominal:
            self._base_nominal = [e.num("nominal") for e in self.entries]

    @staticmethod
    def _read_nums(e: TypeEntry, block: str, base: int) -> None:
        for key in NUM_KEYS:
            m = _num_re(key).search(block)
            if m is None:
                continue
            e.nums[key] = m.group("val")
            e.num_spans[key] = (base + m.start("val"), base + m.end("val"))

    @staticmethod
    def _read_flags(e: TypeEntry, block: str, base: int) -> None:
        m = _FLAGS_RE.search(block)
        if m is None:
            return
        for am in _ATTR_RE.finditer(m.group(1)):
            key = am.group(1)
            e.flags[key] = am.group(2)
            start = base + m.start(1) + am.start(2)
            e.flag_spans[key] = (start, start + len(am.group(2)))

    @staticmethod
    def _read_category(e: TypeEntry, block: str, base: int) -> None:
        m = _CAT_RE.search(block)
        if m is None:
            return
        name_m = _NAME_RE.search(m.group(0))
        if name_m is None:
            return
        e.category = name_m.group(1)
        start = base + m.start(0) + name_m.start(1)
        e.cat_name_span = (start, start + len(name_m.group(1)))

    @staticmethod
    def _read_list(block: str, base: int, key: str) -> tuple[list[str], list[tuple[tuple[int, int], tuple[int, int]]]]:
        items: list[str] = []
        spans: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for m in re.finditer(rf"<{key}\b[^>]*>", block):
            tag = m.group(0)
            name_m = _NAME_RE.search(tag)
            if name_m is None:
                continue
            items.append(name_m.group(1))
            name_span = (base + m.start(0) + name_m.start(1),
                         base + m.start(0) + name_m.end(1))
            tag_span = (base + m.start(0), base + m.end(0))
            spans.append((name_span, tag_span))
        return items, spans

    # -- 查询 ---------------------------------------------------------
    def text(self) -> str:
        return self._text

    @property
    def count(self) -> int:
        return len(self.entries)

    def get(self, index: int) -> TypeEntry | None:
        if 0 <= index < len(self.entries):
            return self.entries[index]
        return None

    def categories(self) -> list[tuple[str, int]]:
        c = Counter(e.category or "（无分类）" for e in self.entries)
        return c.most_common()

    def stats(self) -> dict[str, int]:
        return {
            "types": len(self.entries),
            "nominal0": sum(1 for e in self.entries if e.num("nominal") == 0),
            "crafted": sum(1 for e in self.entries if e.flag_on("crafted")),
            "categories": len(self.categories()),
        }

    # -- 改写 ---------------------------------------------------------
    def _body_indent(self, e: TypeEntry) -> str:
        """条目内部子标签的缩进：优先抄已有子节点那一行。"""
        if e.num_spans:
            pos = next(iter(e.num_spans.values()))[0]
            return self._line_indent(pos)
        if e.cat_name_span is not None:
            return self._line_indent(e.cat_name_span[0])
        return self._line_indent(e.start) + self._unit()

    def _unit(self) -> str:
        """文件用的缩进单位（Tab 还是几个空格），从现有子节点里推。"""
        for e in self.entries[:80]:
            if not e.num_spans:
                continue
            pos = next(iter(e.num_spans.values()))[0]
            ind = self._line_indent(pos)
            base = self._line_indent(e.start)
            if ind.startswith(base) and len(ind) > len(base):
                return ind[len(base):]
        return "    "

    def _line_indent(self, pos: int) -> str:
        start = self._text.rfind("\n", 0, pos) + 1
        i = start
        while i < len(self._text) and self._text[i] in " \t":
            i += 1
        return self._text[start:i]

    def _eol(self) -> str:
        return "\r\n" if "\r\n" in self._text else "\n"

    def _replace(self, start: int, end: int, new: str) -> None:
        self._text = self._text[:start] + new + self._text[end:]
        self.parse()

    def _insert_lines(self, index: int, lines: list[str]) -> bool:
        """在 ``</type>`` 前插入若干行，兼容「整条写在一行」的条目。"""
        if not lines:
            return False
        e = self.get(index)
        if e is None:
            return False
        if self._is_self_closing(e):
            self._expand_self_closing(index)
            e = self.get(index)
            if e is None:
                return False
        close_pos = self._text.rfind("</type>", e.start, e.end)
        if close_pos < 0:
            return False
        indent = self._body_indent(e)
        entry_indent = self._line_indent(e.start)
        eol = self._eol()
        block = eol.join(f"{indent}{ln}" for ln in lines)
        line_start = self._text.rfind("\n", 0, close_pos) + 1
        before = self._text[line_start:close_pos]
        if before.strip() == "":
            self._replace(line_start, line_start, block + eol)   # </type> 独占一行
        elif before.lstrip().startswith("<type"):
            # 整条写在一行：跟着内联写，别把紧凑写法拆散
            self._replace(close_pos, close_pos, " " + " ".join(lines))
        else:
            self._replace(close_pos, close_pos, f"{eol}{block}{eol}{entry_indent}")
        return True

    def _is_self_closing(self, e: TypeEntry) -> bool:
        return self._text[e.start:e.end].rstrip().endswith("/>")

    def _expand_self_closing(self, index: int) -> bool:
        """``<type name="X"/>`` → ``<type name="X">\\n</type>``，方便往里加字段。"""
        e = self.get(index)
        if e is None or not self._is_self_closing(e):
            return False
        head = self._text[e.start:e.end]
        indent = self._line_indent(e.start)
        new_head = head.rstrip()[:-2].rstrip() + ">"
        eol = self._eol()
        self._replace(e.start, e.end, f"{new_head}{eol}{indent}</type>")
        return True

    def set_num(self, index: int, key: str, value: int) -> bool:
        e = self.get(index)
        if e is None or key not in NUM_KEYS:
            return False
        value = int(value)
        if key in e.nums and e.num(key) == value:
            return False
        span = e.num_spans.get(key)
        if span is not None:
            self._replace(span[0], span[1], str(value))
            return True
        return self._insert_lines(index, [f"<{key}>{value}</{key}>"])

    def set_flag(self, index: int, key: str, on: bool) -> bool:
        e = self.get(index)
        if e is None or key not in FLAG_KEYS:
            return False
        want = "1" if on else "0"
        if e.flags.get(key) == want:
            return False
        span = e.flag_spans.get(key)
        if span is not None:
            self._replace(span[0], span[1], want)
            return True
        m = _FLAGS_RE.search(self._text, e.start, e.end)
        if m is not None:
            tag = m.group(0)
            pos = m.start(0) + tag.rfind("/")
            self._replace(pos, pos, f' {key}="{want}"')
            return True
        return self._insert_lines(index, [f'<flags {key}="{want}"/>'])

    def set_category(self, index: int, name: str) -> bool:
        e = self.get(index)
        if e is None:
            return False
        name = (name or "").strip()
        if (e.category or "") == name:
            return False
        if e.cat_name_span is not None:
            self._replace(e.cat_name_span[0], e.cat_name_span[1], name)
            return True
        if not name:
            return False
        return self._insert_lines(index, [f'<category name="{name}"/>'])

    def set_list(self, index: int, key: str, values: list[str]) -> bool:
        e = self.get(index)
        if e is None or key not in LIST_KEYS:
            return False
        cleaned = [v.strip() for v in values if v and v.strip()]
        current = {"usage": e.usages, "value": e.values, "tag": e.tags}[key]
        if current == cleaned:
            return False
        edit = self._list_edit(e, key, cleaned)
        if edit is None:
            if not cleaned:
                return False
            return self._insert_lines(index, [f'<{key} name="{v}"/>' for v in cleaned])
        self._replace(*edit)
        return True

    def _list_edit(
        self, e: TypeEntry, key: str, cleaned: list[str]
    ) -> tuple[int, int, str] | None:
        """把条目里 usage/value/tag 那一组整体换掉，返回一段 (起点, 终点, 新文本)。"""
        spans = e.list_spans.get(key) or []
        if not spans:
            return None
        first_tag = spans[0][1][0]
        last_tag = spans[-1][1][1]
        line_start = self._text.rfind("\n", 0, first_tag) + 1
        multiline = self._text[line_start:first_tag].strip() == ""
        joined = "".join(f'<{key} name="{v}"/>' for v in cleaned)
        if not multiline:
            return (first_tag, last_tag, joined)
        indent = self._line_indent(first_tag)
        eol = self._eol()
        end = self._text.find("\n", last_tag)
        if end < 0:
            end = len(self._text)
        if cleaned:
            block = eol.join(f'{indent}<{key} name="{v}"/>' for v in cleaned)
            return (line_start, end, block)
        cut_end = end + (len(eol) if end < len(self._text) else 0)
        return (line_start, cut_end, "")

    # -- 批量 ---------------------------------------------------------
    def _splice(self, edits: list[tuple[int, int, str]]) -> bool:
        """把一批互不重叠的区间替换一次性落进文本，只重新解析一次。

        从后往前改，前面的下标才不会被打乱；原版 2000+ 条一次解析 ~0.1s，
        逐条走 ``set_num`` 会变成 200 秒，所以批量必须走这里。
        """
        if not edits:
            return False
        parts: list[str] = []
        cursor = 0
        for start, end, new in sorted(edits, key=lambda it: it[0]):
            if start < cursor:                      # 理论上不会重叠，真撞了就跳过
                continue
            parts.append(self._text[cursor:start])
            parts.append(new)
            cursor = end
        parts.append(self._text[cursor:])
        self._text = "".join(parts)
        self.parse()
        return True

    def _plan_entry(
        self, e: TypeEntry, want: dict
    ) -> tuple[list[tuple[int, int, str]], list[tuple[str, object]]]:
        """算出「把条目改成 want」需要哪些区间替换；文件里没有的元素放进 missing。"""
        edits: list[tuple[int, int, str]] = []
        missing: list[tuple[str, object]] = []

        for key in NUM_KEYS:
            if key not in want or want[key] is None:
                continue
            try:
                value = int(want[key])
            except (TypeError, ValueError):
                continue
            if key in e.nums and e.num(key) == value:
                continue
            span = e.num_spans.get(key)
            if span is not None:
                edits.append((span[0], span[1], str(value)))
            else:
                missing.append((key, value))

        if want.get("category") is not None:
            name = str(want["category"]).strip()
            if name != (e.category or ""):
                if e.cat_name_span is not None:
                    edits.append((e.cat_name_span[0], e.cat_name_span[1], name))
                elif name:
                    missing.append(("category", name))

        for key, on in (want.get("flags") or {}).items():
            if key not in FLAG_KEYS:
                continue
            val = "1" if on else "0"
            if e.flags.get(key) == val:
                continue
            span = e.flag_spans.get(key)
            if span is not None:
                edits.append((span[0], span[1], val))
            else:
                missing.append((f"flag:{key}", val))

        for key in LIST_KEYS:
            if key not in want or want[key] is None:
                continue
            items = [str(v).strip() for v in want[key] if str(v).strip()]
            current = {"usage": e.usages, "value": e.values, "tag": e.tags}[key]
            if items == current:
                continue
            edit = self._list_edit(e, key, items)
            if edit is not None:
                edits.append(edit)
            elif items:
                missing.append((key, items))

        return edits, missing

    def apply_entry(self, index: int, want: dict) -> bool:
        """按字段字典改一个条目（弹窗保存用）。常见情形只重解析一次。"""
        e = self.get(index)
        if e is None or not want:
            return False
        edits, missing = self._plan_entry(e, want)
        changed = self._splice(edits)
        for key, val in missing:            # 文件里本来没有这个元素：只能追加
            if key.startswith("flag:"):
                changed = self.set_flag(index, key[5:], val == "1") or changed
            elif key in LIST_KEYS:
                changed = self.set_list(index, key, list(val)) or changed  # type: ignore[arg-type]
            elif key == "category":
                changed = self.set_category(index, str(val)) or changed
            else:
                changed = self.set_num(index, key, int(val)) or changed  # type: ignore[arg-type]
        return changed

    def bulk(self, indices, maker) -> tuple[int, int]:  # noqa: ANN001
        """批量改：``maker(entry) -> {字段: 新值}``，返回 (改动条数, 跳过条数)。

        一次 splice 完成，2000 条全量表整体调整也只花一次解析的时间。
        """
        edits: list[tuple[int, int, str]] = []
        changed = 0
        skipped = 0
        for idx in indices:
            e = self.get(int(idx))
            if e is None:
                skipped += 1
                continue
            want = maker(e)
            if not want:
                skipped += 1
                continue
            got, _missing = self._plan_entry(e, want)
            if got:
                edits.extend(got)
                changed += 1
            else:
                skipped += 1
        self._splice(edits)
        return changed, skipped

    # -- 整体缩放（物品刷新数量） --------------------------------------
    def baseline_nominal(self, index: int) -> int:
        """打开文件时的 nominal（不是当前值）。"""
        if 0 <= index < len(self._base_nominal):
            return self._base_nominal[index]
        e = self.get(index)
        return e.num("nominal") if e is not None else 0

    def scaled_nominal(self, index: int, percent: int) -> int:
        """按百分比把原始 nominal 缩放；原本是 0 的保持 0，其余至少 1。"""
        base = self.baseline_nominal(index)
        if base <= 0:
            return base
        return max(1, round(base * percent / 100))

    def preview_scale(self, indices, percent: int) -> tuple[int, int, int]:  # noqa: ANN001
        """返回 (改动条数, 缩放前总数, 缩放后总数)。"""
        count = 0
        before = 0
        after = 0
        for idx in indices:
            e = self.get(int(idx))
            if e is None or "nominal" not in e.num_spans:
                continue
            new = self.scaled_nominal(int(idx), percent)
            if new == e.num("nominal"):
                continue
            count += 1
            before += e.num("nominal")
            after += new
        return count, before, after

    def scale_nominal(self, indices, percent: int) -> tuple[int, int]:  # noqa: ANN001
        """整体调整 nominal，返回 (改动条数, 跳过条数)。"""
        def maker(e: TypeEntry) -> dict:
            if "nominal" not in e.num_spans:
                return {}
            return {"nominal": self.scaled_nominal(e.index, percent)}

        return self.bulk(indices, maker)
