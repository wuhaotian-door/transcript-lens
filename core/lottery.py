"""当前账户的课表、摇号轮次与审计事件。"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
import re
from secrets import choice
from typing import Literal
from uuid import uuid4

from core.crypto_store import CryptoError, CryptoStore, app_salt_path, load_encrypted
from core.database import StudentStore, _bare_student_id
from core.excel_io import read_frame
from core.user_store import ROSTER_WRITE_LOCK, save_user_json, user_file

LOTTERY_FILE = "lottery.json.enc"
TimetableKind = Literal["class", "personal"]
ImportMode = Literal["merge", "replace"]
Exclusion = Literal["disabled", "drawn", "in_class", "next_class"]


class LotteryConflictError(ValueError):
    """预览所用的数据已经变更。"""


class NoEligibleStudentError(ValueError):
    """当前没有可抽取的学生。"""


@dataclass(frozen=True)
class TimeSlot:
    """同一天内连续的大课时段，包含大课内部的课间。"""

    key: str
    start: time
    end: time


@dataclass(frozen=True)
class TimetableEntry:
    weekday: int  # 周一为 1
    slot_key: str
    course: str = ""
    weeks: tuple[int, ...] = ()  # 空表示每周
    no_class: bool = False


@dataclass(frozen=True)
class StudentException:
    day: date
    slot_key: str
    no_class: bool
    course: str = ""


@dataclass(frozen=True)
class DrawEvent:
    event_id: str
    student_id: str
    drawn_at: datetime
    forced: bool
    withdrawn_at: datetime | None = None


@dataclass(frozen=True)
class LotteryRound:
    number: int
    events: tuple[DrawEvent, ...] = ()
    closed_at: datetime | None = None


@dataclass(frozen=True)
class LotterySnapshot:
    revision: str | None
    slots: tuple[TimeSlot, ...]
    first_monday: date | None
    lead_minutes: int
    class_timetables: dict[str, tuple[TimetableEntry, ...]]
    personal_timetables: dict[str, tuple[TimetableEntry, ...]]
    exceptions: dict[str, tuple[StudentException, ...]]
    disabled_ids: frozenset[str]
    current_round: LotteryRound
    history: tuple[LotteryRound, ...]


@dataclass(frozen=True)
class Candidate:
    student_id: str
    name: str
    class_name: str
    exclusion: Exclusion | None = None


@dataclass(frozen=True)
class CandidatePreview:
    round_number: int
    candidates: tuple[Candidate, ...]
    missing_first_monday: bool

    @property
    def eligible(self) -> tuple[Candidate, ...]:
        return tuple(student for student in self.candidates if student.exclusion is None)


@dataclass(frozen=True)
class ImportIssue:
    row: int  # 表头为第 1 行，0 表示整份预览有误
    message: str


@dataclass(frozen=True)
class TimetableImportPreview:
    account: Path
    base_revision: str | None
    kind: TimetableKind
    target: str
    mode: ImportMode
    incoming: tuple[TimetableEntry, ...]
    before: tuple[TimetableEntry, ...]
    after: tuple[TimetableEntry, ...]
    issues: tuple[ImportIssue, ...]


def _is_sid(value: object) -> bool:
    return isinstance(value, str) and value.startswith("sid:") and value[4:] == _bare_student_id(value) != ""


def _student_key(value: str) -> str:
    sid = _bare_student_id(value)
    if not sid:
        raise ValueError("请选择带学号的学生。")
    return f"sid:{sid}"


def _now(at: datetime | None) -> datetime:
    return at if at is not None else datetime.now()


def _slot_config(
    slots: tuple[TimeSlot, ...], first_monday: date | None, lead_minutes: int,
) -> tuple[TimeSlot, ...]:
    if first_monday is not None and (
        type(first_monday) is not date or first_monday.weekday() != 0
    ):
        raise ValueError("首周日期须为周一。")
    if type(lead_minutes) is not int or not 0 <= lead_minutes <= 1440:
        raise ValueError("提前量须为 0 至 1440 分钟的整数。")
    for slot in slots:
        if (not isinstance(slot.key, str) or not slot.key.strip() or slot.key != slot.key.strip()
                or not isinstance(slot.start, time) or not isinstance(slot.end, time)
                or slot.start.tzinfo is not None or slot.end.tzinfo is not None
                or slot.start >= slot.end):
            raise ValueError("大课时段须有标识，且同日结束时间须晚于开始时间。")
    ordered = tuple(sorted(slots, key=lambda slot: slot.start))
    if len({slot.key for slot in ordered}) != len(ordered):
        raise ValueError("大课时段标识重复。")
    if any(left.end > right.start for left, right in zip(ordered, ordered[1:])):
        raise ValueError("大课时段不能重叠。")
    return ordered


def _entry_key(entry: TimetableEntry) -> tuple[int, str, tuple[int, ...]]:
    return entry.weekday, entry.slot_key, entry.weeks


def _validate_timetable(
    rows: tuple[TimetableEntry, ...], slots: set[str],
) -> tuple[TimetableEntry, ...]:
    indexed: dict[tuple[int, str], set[int]] = {}
    normalized = []
    for entry in rows:
        if type(entry.weekday) is not int or not 1 <= entry.weekday <= 7:
            raise ValueError("星期须为 1 至 7 的整数。")
        if entry.slot_key not in slots:
            raise ValueError("课表引用了未配置的大课时段。")
        if any(type(week) is not int or week < 1 for week in entry.weeks):
            raise ValueError("周次须为正整数。")
        weeks = set(entry.weeks)
        if len(weeks) != len(entry.weeks):
            raise ValueError("同一条课表记录的周次重复。")
        if type(entry.no_class) is not bool or not isinstance(entry.course, str):
            raise ValueError("课程名称或上课状态无效。")
        if entry.no_class and entry.course.strip():
            raise ValueError("明确无课的记录不能填写课程名称。")
        key = entry.weekday, entry.slot_key
        if key in indexed and (not weeks or not indexed[key] or weeks & indexed[key]):
            raise ValueError("同一星期和时段的周次存在重叠。")
        indexed.setdefault(key, set()).update(weeks)
        normalized.append(replace(entry, weeks=tuple(sorted(weeks)), course=entry.course.strip()))
    return tuple(sorted(normalized, key=_entry_key))


def _validate_exceptions(
    rows: tuple[StudentException, ...], slots: set[str],
) -> tuple[StudentException, ...]:
    keys = set()
    for row in rows:
        if (type(row.day) is not date or row.slot_key not in slots or type(row.no_class) is not bool
                or not isinstance(row.course, str) or (row.no_class and row.course.strip())):
            raise ValueError("学生例外须指定有效日期、时段与上课状态。")
        key = row.day, row.slot_key
        if key in keys:
            raise ValueError("同一天的大课时段只能有一条学生例外。")
        keys.add(key)
    return tuple(sorted(rows, key=lambda row: (row.day, row.slot_key)))


def _new_payload() -> dict:
    return {
        "version": 1, "revision": None, "slots": [], "first_monday": None, "lead_minutes": 0,
        "class_timetables": {}, "personal_timetables": {}, "exceptions": {}, "disabled_ids": [],
        "current_round": {"number": 1, "events": [], "closed_at": None}, "history": [],
    }


def _decode_round(payload: dict) -> LotteryRound:
    if type(payload["number"]) is not int or payload["number"] < 1:
        raise ValueError("无效轮次")
    if not isinstance(payload["events"], list) or any(
        not _is_sid(row["student_id"]) or not isinstance(row["event_id"], str)
        or not row["event_id"] or type(row["forced"]) is not bool
        for row in payload["events"]
    ):
        raise ValueError("无效抽签事件")
    events = tuple(DrawEvent(
        row["event_id"], row["student_id"], datetime.fromisoformat(row["drawn_at"]), row["forced"],
        datetime.fromisoformat(row["withdrawn_at"]) if row["withdrawn_at"] else None,
    ) for row in payload["events"])
    return LotteryRound(
        payload["number"], events,
        datetime.fromisoformat(payload["closed_at"]) if payload["closed_at"] else None,
    )


def _decode(payload: dict) -> LotterySnapshot:
    def timetable(raw: dict) -> dict[str, tuple[TimetableEntry, ...]]:
        return {
            key: _validate_timetable(tuple(
                TimetableEntry(row["weekday"], row["slot_key"], row["course"],
                               tuple(row["weeks"]), row["no_class"])
                for row in rows
            ), slot_keys)
            for key, rows in raw.items()
        }

    try:
        if payload["version"] != 1:
            raise ValueError("未知摇号数据版本")
        for field in ("personal_timetables", "exceptions"):
            if not isinstance(payload[field], dict) or any(not _is_sid(sid) for sid in payload[field]):
                raise ValueError("无效学生课表标识")
        if not isinstance(payload["disabled_ids"], list) or any(
            not _is_sid(sid) for sid in payload["disabled_ids"]
        ):
            raise ValueError("无效停用标识")
        first_monday = date.fromisoformat(payload["first_monday"]) if payload["first_monday"] else None
        slots = _slot_config(tuple(
            TimeSlot(row["key"], time.fromisoformat(row["start"]), time.fromisoformat(row["end"]))
            for row in payload["slots"]
        ), first_monday, payload["lead_minutes"])
        slot_keys = {slot.key for slot in slots}
        return LotterySnapshot(
            payload["revision"], slots, first_monday, payload["lead_minutes"],
            timetable(payload["class_timetables"]), timetable(payload["personal_timetables"]),
            {key: _validate_exceptions(tuple(
                StudentException(date.fromisoformat(row["day"]), row["slot_key"], row["no_class"],
                                 row["course"]) for row in rows
            ), slot_keys) for key, rows in payload["exceptions"].items()},
            frozenset(payload["disabled_ids"]), _decode_round(payload["current_round"]),
            tuple(_decode_round(row) for row in payload["history"]),
        )
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise CryptoError("摇号数据格式异常，无法读取。") from exc


def _with_revision(payload: dict) -> dict:
    return {**payload, "revision": uuid4().hex}


def _encode_event(event: DrawEvent) -> dict:
    return {
        **asdict(event), "drawn_at": event.drawn_at.isoformat(),
        "withdrawn_at": event.withdrawn_at.isoformat() if event.withdrawn_at else None,
    }


def _entry_on(entries: tuple[TimetableEntry, ...], day: date, slot_key: str,
              first_monday: date | None) -> bool | None:
    week = (day - first_monday).days // 7 + 1 if first_monday else None
    for entry in entries:
        if entry.weekday != day.isoweekday() or entry.slot_key != slot_key:
            continue
        if not entry.weeks or week in entry.weeks:
            return not entry.no_class
        # 未知周次时，不能用只在部分周生效的无课记录放行。
        if week is None and not entry.no_class:
            return True
    return None


def _has_class(state: LotterySnapshot, sid: str, class_name: str,
               day: date, slot_key: str) -> bool:
    for item in state.exceptions.get(sid, ()):
        if item.day == day and item.slot_key == slot_key:
            return not item.no_class
    for entries in (state.personal_timetables.get(sid, ()),
                    state.class_timetables.get(class_name, ())):
        scheduled = _entry_on(entries, day, slot_key, state.first_monday)
        if scheduled is not None:
            return scheduled
    return False


def _schedule_windows(state: LotterySnapshot, at: datetime) -> tuple[tuple[date, str, Exclusion], ...]:
    at = at.replace(tzinfo=None)  # 使用调用方提供的本地钟面时间
    until = at + timedelta(minutes=state.lead_minutes)
    today = at.date()
    days = (today,) if until.date() == today else (today, until.date())
    windows: list[tuple[date, str, Exclusion]] = []
    for day in days:
        for slot in state.slots:
            starts = datetime.combine(day, slot.start)
            if starts <= at < datetime.combine(day, slot.end):
                windows.append((day, slot.key, "in_class"))
            elif at < starts < until:
                windows.append((day, slot.key, "next_class"))
    return tuple(windows)


_HEADERS = {
    "星期": "weekday", "weekday": "weekday", "大课时段": "slot_key", "slot_key": "slot_key",
    "课程": "course", "course": "course", "周次": "weeks", "weeks": "weeks",
    "状态": "status", "status": "status",
}
_WEEKDAYS = {label: i for i, label in enumerate("一二三四五六日", 1)}
_WEEKDAYS["天"] = 7


def _cell(value: object) -> str:
    if value is None or (isinstance(value, float) and value != value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _import_entry(values: dict[str, str]) -> TimetableEntry:
    weekday = values["weekday"]
    weekday = weekday.removeprefix("星期").removeprefix("周")
    if weekday in _WEEKDAYS:
        weekday = str(_WEEKDAYS[weekday])
    if weekday not in "1234567" or len(weekday) != 1:
        raise ValueError("星期须为 1 至 7，或写为周一至周日。")
    weeks = []
    raw_weeks = values.get("weeks", "")
    if raw_weeks not in ("", "每周"):
        for part in re.split(r"[,，、]", raw_weeks):
            match = re.fullmatch(r"\s*([0-9]{1,2})(?:\s*[-–]\s*([0-9]{1,2}))?\s*", part)
            if not match:
                raise ValueError("周次请填写正整数、范围或逗号分隔的组合。")
            start, end = int(match[1]), int(match[2] or match[1])
            if not 1 <= start <= end:
                raise ValueError("周次范围无效。")
            weeks.extend(range(start, end + 1))
    status = values.get("status", "")
    if status not in ("", "有课", "无课"):
        raise ValueError("状态须填写有课或无课。")
    return TimetableEntry(int(weekday), values["slot_key"], values.get("course", ""),
                          tuple(weeks), status == "无课")


def _read_import(path: str | Path, sheet_name: int | str) -> tuple[
    list[tuple[int, TimetableEntry]], list[ImportIssue],
]:
    frame = read_frame(path, header=None, sheet_name=sheet_name)
    records = iter(frame.itertuples(index=False, name=None))
    headers = tuple(_HEADERS.get(_cell(cell)) for cell in next(records, ()))
    counts = Counter(header for header in headers if header)
    if not {"weekday", "slot_key"} <= counts.keys() or any(n > 1 for n in counts.values()):
        return [], [ImportIssue(1, "表头须包含星期和大课时段，且已识别的列不能重复。")]
    rows = []
    issues = []
    for number, cells in enumerate(records, 2):
        if not any(_cell(cell) for cell in cells):
            continue
        values = {header: _cell(cell) for header, cell in zip(headers, cells) if header}
        try:
            rows.append((number, _import_entry(values)))
        except ValueError as exc:
            issues.append(ImportIssue(number, str(exc)))
    if not rows and not issues:
        issues.append(ImportIssue(0, "课表中没有记录。"))
    return rows, issues


def _merge_timetable(before: tuple[TimetableEntry, ...], incoming: tuple[TimetableEntry, ...],
                     mode: ImportMode, slots: set[str]) -> tuple[TimetableEntry, ...]:
    if mode not in ("merge", "replace"):
        raise ValueError("导入模式须为合并或替换。")
    by_key = {_entry_key(row): row for row in before} if mode == "merge" else {}
    by_key.update((_entry_key(row), row) for row in incoming)
    return _validate_timetable(tuple(by_key.values()), slots)


def _rewrite_students(payload: dict, student_ids: set[str], *, new_id: str | None = None,
                      class_name: str | None = None) -> dict:
    """改号或彻底删除时重写所有引用，保留其余轮次和课表。"""
    _decode(payload)
    updated = dict(payload)
    for field in ("personal_timetables", "exceptions"):
        table = payload[field]
        rewritten = {sid: rows for sid, rows in table.items() if sid not in student_ids}
        if new_id is not None:
            old_id = next(iter(student_ids))
            if old_id in table:
                if new_id in table:
                    raise CryptoError("新学号下已有摇号数据，无法合并。")
                rewritten[new_id] = table[old_id]
        updated[field] = rewritten
    disabled = set(payload["disabled_ids"])
    updated["disabled_ids"] = sorted(
        (disabled - student_ids) | ({new_id} if new_id is not None and disabled & student_ids else set())
    )

    def rewrite_round(round_: dict) -> dict:
        return {**round_, "events": [
            {**row, "student_id": new_id} if row["student_id"] in student_ids else row
            for row in round_["events"] if new_id is not None or row["student_id"] not in student_ids
        ]}

    updated["current_round"] = rewrite_round(payload["current_round"])
    updated["history"] = [rewrite_round(round_) for round_ in payload["history"]]
    if class_name is not None:
        updated["class_timetables"] = {
            key: rows for key, rows in payload["class_timetables"].items() if key != class_name
        }
    return _with_revision(updated) if updated != payload else payload


def _stage_lottery_rekey(store: CryptoStore, base: Path, old_id: str, new_id: str) -> tuple[
    Path, bytes, dict,
] | None:
    path = base / LOTTERY_FILE
    if not path.exists() and not path.is_symlink():
        return None
    before = _read_lottery_file(store, path, path.parent)
    after = _rewrite_students(before, {old_id}, new_id=new_id)
    return (path, path.read_bytes(), after) if before != after else None


def _stage_lottery_purge(store: CryptoStore, base: Path, student_ids: set[str], *,
                         class_name: str | None = None) -> tuple[Path, bytes, dict] | None:
    path = base / LOTTERY_FILE
    if not path.exists() and not path.is_symlink():
        return None
    before = _read_lottery_file(store, path, base)
    after = _rewrite_students(before, student_ids, class_name=class_name)
    return (path, path.read_bytes(), after) if before != after else None


def _read_lottery_file(store: CryptoStore, path: Path, base: Path) -> dict:
    if (path.is_symlink() or path.is_junction() or base.is_symlink() or base.is_junction()
            or path.resolve() != base.resolve() / LOTTERY_FILE):
        raise CryptoError("摇号数据路径存在重定向。")
    if not app_salt_path(store.root).is_file():
        raise CryptoError("本地加密盐缺失，无法读取摇号数据。")
    return load_encrypted(path, root=store.root)


class LotteryService:
    """摇号页与工作台共用的当前 UID 服务。实例不缓存课表、名单或轮次。"""

    def __init__(self, *, store: CryptoStore, username: str) -> None:
        if not username:
            raise CryptoError("请选择当前摇号账户。")
        self._students = StudentStore(store=store, username=username)
        self._store = store
        self._username = self._students.username
        self._path()

    def _path(self) -> Path:
        path = user_file(self._store, self._username, LOTTERY_FILE)
        uid = self._students.uid
        if path is None or not uid or path.parent != self._store.user_dir(uid):
            raise CryptoError("当前摇号账户已失效。")
        if path.is_symlink() or path.is_junction() or path.parent.is_symlink() or path.parent.is_junction():
            raise CryptoError("摇号数据路径存在重定向。")
        return path

    def _load(self) -> dict:
        path = self._path()
        return _read_lottery_file(self._store, path, path.parent) if path.exists() else _new_payload()

    def _save(self, payload: dict) -> None:
        self._path()
        save_user_json(self._store, self._username, LOTTERY_FILE, _with_revision(payload))

    def snapshot(self) -> LotterySnapshot:
        with ROSTER_WRITE_LOCK:
            return _decode(self._load())

    def configure(self, slots: tuple[TimeSlot, ...], *, first_monday: date | None = None,
                  lead_minutes: int = 0) -> None:
        ordered = _slot_config(tuple(slots), first_monday, lead_minutes)
        slot_keys = {slot.key for slot in ordered}
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            state = _decode(payload)
            for rows in (*state.class_timetables.values(), *state.personal_timetables.values()):
                _validate_timetable(rows, slot_keys)
            for rows in state.exceptions.values():
                _validate_exceptions(rows, slot_keys)
            self._save({
                **payload,
                "slots": [{"key": s.key, "start": s.start.isoformat(), "end": s.end.isoformat()}
                          for s in ordered],
                "first_monday": first_monday.isoformat() if first_monday else None,
                "lead_minutes": lead_minutes,
            })

    def _scope(self, kind: TimetableKind, target: str, *, recover: bool) -> tuple[str, str]:
        if kind == "personal":
            sid = _student_key(target)
            self._require_student(sid, recover=recover)
            return "personal_timetables", sid
        if kind == "class" and target.strip():
            return "class_timetables", target.strip()
        raise ValueError("请选择班级或个人课表的适用对象。")

    def _require_student(self, sid: str, *, recover: bool = True) -> None:
        if self._students.get(sid, strict=True, recover=recover) is None:
            raise ValueError("该学号在学生主档中不存在。")

    def set_timetable(self, kind: TimetableKind, target: str,
                      entries: tuple[TimetableEntry, ...]) -> None:
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            field, key = self._scope(kind, target, recover=True)
            rows = _validate_timetable(tuple(entries), {s.key for s in _decode(payload).slots})
            self._set_rows(payload, field, key, [asdict(row) for row in rows])

    def preview_import(self, path: str | Path, *, kind: TimetableKind, target: str,
                       mode: ImportMode = "merge", sheet_name: int | str = 0) -> TimetableImportPreview:
        if mode not in ("merge", "replace"):
            raise ValueError("导入模式须为合并或替换。")
        raw_rows, issues = _read_import(path, sheet_name)
        with ROSTER_WRITE_LOCK:
            account = self._path()
            state = _decode(self._load())
            field, key = self._scope(kind, target, recover=False)
            before = getattr(state, field).get(key, ())
            slots = {slot.key for slot in state.slots}
            incoming: tuple[TimetableEntry, ...] = ()
            after = before if mode == "merge" else ()
            for number, raw in raw_rows:
                try:
                    with_row = _validate_timetable((*incoming, raw), slots)
                    with_after = _merge_timetable(before, with_row, mode, slots)
                except ValueError as exc:
                    issues.append(ImportIssue(number, str(exc)))
                else:
                    incoming, after = with_row, with_after
            return TimetableImportPreview(
                account, state.revision, kind, key, mode, incoming, before, after,
                tuple(sorted(issues, key=lambda issue: issue.row)),
            )

    def apply_import(self, preview: TimetableImportPreview) -> tuple[TimetableEntry, ...]:
        if preview.issues or not preview.incoming:
            raise ValueError("请先修正课表导入预览中的错误。")
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            state = _decode(payload)
            if preview.account != self._path() or preview.base_revision != state.revision:
                raise LotteryConflictError("摇号数据已变更，请重新预览课表。")
            try:
                field, key = self._scope(preview.kind, preview.target, recover=True)
            except ValueError as exc:
                raise LotteryConflictError("课表适用对象已变更，请重新预览课表。") from exc
            before = getattr(state, field).get(key, ())
            slots = {slot.key for slot in state.slots}
            incoming = _validate_timetable(preview.incoming, slots)
            after = _merge_timetable(before, incoming, preview.mode, slots)
            if before != preview.before or after != preview.after:
                raise LotteryConflictError("导入结果已变更，请重新预览课表。")
            self._set_rows(payload, field, key, [asdict(row) for row in after])
            return after

    def set_exceptions(self, student_id: str, entries: tuple[StudentException, ...]) -> None:
        sid = _student_key(student_id)
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            self._require_student(sid)
            rows = _validate_exceptions(tuple(entries), {s.key for s in _decode(payload).slots})
            self._set_rows(payload, "exceptions", sid, [
                {**asdict(row), "day": row.day.isoformat()} for row in rows
            ])

    def _set_rows(self, payload: dict, field: str, key: str, rows: list[dict]) -> None:
        if rows:
            payload[field][key] = rows
        else:
            payload[field].pop(key, None)
        self._save(payload)

    def set_disabled(self, student_id: str, disabled: bool = True) -> bool:
        sid = _student_key(student_id)
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            self._require_student(sid)
            ids = set(_decode(payload).disabled_ids)
            if (sid in ids) == disabled:
                return False
            if disabled:
                ids.add(sid)
            else:
                ids.remove(sid)
            self._save({**payload, "disabled_ids": sorted(ids)})
            return True

    def _preview(self, state: LotterySnapshot, at: datetime, class_name: str | None,
                 force: bool, *, recover: bool) -> CandidatePreview:
        drawn = {event.student_id for event in state.current_round.events if event.withdrawn_at is None}
        windows = () if force else _schedule_windows(state, at)
        candidates = []
        for row in self._students.rows(include_archived=False, strict=True, recover=recover):
            sid = row.get("student_id", "")
            group = row.get("class_name") or ""
            if not _is_sid(sid):
                continue
            if class_name is not None and group != class_name:
                continue
            exclusion: Exclusion | None = None
            if sid in state.disabled_ids:
                exclusion = "disabled"
            elif sid in drawn:
                exclusion = "drawn"
            else:
                exclusion = next(
                    (reason for day, slot, reason in windows if _has_class(state, sid, group, day, slot)),
                    None,
                )
            candidates.append(Candidate(sid, row.get("name") or "", group, exclusion))
        missing_first_monday = not force and state.first_monday is None and any(
            row.weeks for table in (state.class_timetables, state.personal_timetables)
            for rows in table.values() for row in rows
        )
        return CandidatePreview(state.current_round.number, tuple(candidates), missing_first_monday)

    def preview_candidates(self, *, at: datetime | None = None, class_name: str | None = None,
                           force: bool = False) -> CandidatePreview:
        with ROSTER_WRITE_LOCK:
            return self._preview(_decode(self._load()), _now(at), class_name, force, recover=False)

    def draw(self, *, at: datetime | None = None, class_name: str | None = None,
             force: bool = False, expected_round: int | None = None) -> DrawEvent:
        with ROSTER_WRITE_LOCK:
            now = _now(at)
            payload = self._load()
            state = _decode(payload)
            if expected_round is not None:
                self._check_round(state, expected_round)
            preview = self._preview(state, now, class_name, force, recover=True)
            eligible = preview.eligible
            if not eligible:
                raise NoEligibleStudentError("当前没有符合条件的学生。")
            event = DrawEvent(uuid4().hex, choice(eligible).student_id, now, force)
            payload["current_round"]["events"].append(_encode_event(event))
            self._save(payload)
            return event

    def withdraw(self, event_id: str, *, at: datetime | None = None) -> bool:
        """撤回当前轮的一次抽签。已撤回、旧轮或未知事件返回 False。"""
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            current = _decode(payload).current_round
            for index, event in enumerate(current.events):
                if event.event_id == event_id and event.withdrawn_at is None:
                    payload["current_round"]["events"][index] = _encode_event(
                        replace(event, withdrawn_at=_now(at))
                    )
                    self._save(payload)
                    return True
            return False

    @staticmethod
    def _check_round(state: LotterySnapshot, expected: int) -> None:
        if state.current_round.number != expected:
            raise LotteryConflictError("摇号轮次已变更，请刷新后重试。")

    def next_round(self, *, expected_round: int, at: datetime | None = None) -> LotteryRound:
        with ROSTER_WRITE_LOCK:
            payload = self._load()
            state = _decode(payload)
            self._check_round(state, expected_round)
            payload["history"].append({
                **payload["current_round"], "closed_at": _now(at).isoformat(),
            })
            new = LotteryRound(expected_round + 1)
            payload["current_round"] = {"number": new.number, "events": [], "closed_at": None}
            self._save(payload)
            return new
