"""密码解锁的学生资料。每位学生一份密文，避免扫描或重写全班照片。"""

import base64
from collections.abc import Callable
import hashlib
import json
import os
import time
from datetime import date, datetime
from pathlib import Path
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from core.crypto_store import (
    CryptoError, CryptoStore, StoreCorruptError, WrongPasswordError, _atomic_write_bytes,
)
from core.mentor_points import (
    PRACTICE_LEDGER_FILE,
    normalize_practice_session_id,
    validate_practice_ledger,
    validate_settled_entry,
)
from core.user_store import ROSTER_WRITE_LOCK, load_user_json, save_user_json, user_file

LOCK_SECONDS = 600
LOCK_CHOICES = (5, 10, 30)
PRIVACY_FILE = "privacy_settings.json.enc"
AUDIT_FILE = "audit/sensitive_access.json.enc"
CONTACT_FIELDS = ("student_phone", "father_phone", "mother_phone", "guardian_phone")
CONTACT_LABELS = ("学生本人", "父亲", "母亲", "其他监护人")


def sensitive_filename(student_id: str) -> str:
    return "sensitive/student_" + hashlib.sha256(student_id.removeprefix("sid:").encode("utf-8")).hexdigest() + ".enc"


def _derive(key: bytes, context: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=context).derive(key)


def _seal(key: bytes, value: bytes, context: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, value, context)


def _open(key: bytes, blob: bytes, context: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(blob[:12], blob[12:], context)
    except (InvalidTag, ValueError) as error:
        raise StoreCorruptError("学生资料无法解密，请检查文件是否损坏。") from error


def mask_phone(number: str) -> str:
    if not number:
        return "未登记"
    return (number[:-8] if len(number) > 8 else "") + "****" + number[-4:]


class SensitiveVault:
    def __init__(self, store: CryptoStore, username: str):
        self.store = store
        self.username = username
        self._key: bytes | None = None
        self._uid = ""
        self._last_access = 0.0
        self._failures = 0
        self._retry_at = 0.0
        self.lock_seconds = LOCK_SECONDS
        self._lock_listeners: list[Callable[[], None]] = []
        self._volatile_practice_state: dict = {}
        if self.username:
            try:
                cfg = load_user_json(self.store, self.username, PRIVACY_FILE, {}, strict=True)
                minutes = int(cfg.get("lock_minutes", LOCK_SECONDS // 60)) if isinstance(cfg, dict) else 0
                if minutes in LOCK_CHOICES:
                    self.lock_seconds = minutes * 60
            except (CryptoError, OSError, ValueError, TypeError):
                self.lock_seconds = LOCK_SECONDS

    @property
    def lock_minutes(self) -> int:
        return self.lock_seconds // 60

    def set_lock_minutes(self, minutes: int) -> None:
        if minutes not in LOCK_CHOICES:
            raise ValueError(f"不支持的自动锁定时间：{minutes} 分钟")
        if not self.username:
            raise CryptoError("未登录账户，无法保存隐私设置。")
        save_user_json(self.store, self.username, PRIVACY_FILE, {"lock_minutes": int(minutes)})
        self.lock_seconds = int(minutes) * 60

    @property
    def unlocked(self) -> bool:
        if self._key is not None and time.monotonic() - self._last_access >= self.lock_seconds:
            self.lock()
        return self._key is not None

    def register_lock_listener(self, callback: Callable[[], None]) -> None:
        if callback not in self._lock_listeners:
            self._lock_listeners.append(callback)

    def unregister_lock_listener(self, callback: Callable[[], None]) -> None:
        try:
            self._lock_listeners.remove(callback)
        except ValueError:
            pass

    def lock(self) -> None:
        with ROSTER_WRITE_LOCK:
            self._key = None
            self._volatile_practice_state.clear()
            listeners = list(self._lock_listeners)
        for callback in listeners:
            try:
                callback()
            except Exception:
                pass

    def unlock(self, password: str) -> None:
        if time.monotonic() < self._retry_at:
            raise CryptoError("尝试次数过多，请等 30 秒后再试。")
        try:
            session = self.store.login(self.username, password)
        except WrongPasswordError:
            self._failures += 1
            self.audit("vault_unlock_failed")
            if self._failures >= 5:
                self._retry_at = time.monotonic() + 30
                self._failures = 0
            raise
        self._uid = session.uid
        self._key = _derive(base64.urlsafe_b64decode(session.key), b"transcript-lens/sensitive-vault/v1")
        self._last_access = time.monotonic()
        self._failures = 0
        self.audit("vault_unlock")

    def _require_key(self) -> bytes:
        if not self.unlocked or self._key is None:
            raise CryptoError("学生敏感资料已锁定，请重新输入登录密码。")
        self._last_access = time.monotonic()
        return self._key

    def _context(self, filename: str) -> bytes:
        return (self._uid + "/" + filename).encode("utf-8")

    def _encode(self, filename: str, data: dict) -> bytes:
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        return _seal(self._require_key(), raw, self._context(filename))

    def _read(self, filename: str, base: Path | None = None) -> dict:
        key = self._require_key()
        path = (base or self.store.user_dir(self._uid)) / filename
        if not path.is_file():
            return {}
        value = json.loads(_open(key, path.read_bytes(), self._context(filename)))
        if not isinstance(value, dict):
            raise StoreCorruptError("学生资料格式损坏。")
        return value

    def student(self, sid: str) -> dict:
        with ROSTER_WRITE_LOCK:
            return self._read(sensitive_filename(sid))

    def encoded_student(self, sid: str, record: dict) -> tuple[str, bytes]:
        filename = sensitive_filename(sid)
        return filename, self._encode(filename, record)

    def update(self, sid: str, transform) -> dict:
        from core.database import StudentStore
        from core.workbench_journal import recover_import

        with ROSTER_WRITE_LOCK:
            recover_import(self.store, self.username)
            if not StudentStore(store=self.store, username=self.username).has(sid):
                raise CryptoError("学生已从名单中移除，请返回后刷新。")
            data = self._read(sensitive_filename(sid))
            transform(data)
            filename, blob = self.encoded_student(sid, data)
            _atomic_write_bytes(self.store.user_dir(self._uid) / filename, blob)
            return data

    def move_student(self, old_sid: str, new_sid: str) -> None:
        """重新绑定电话的字段密钥，并与主档变更记入同一提交。"""
        from core.crypto_store import app_fernet
        from core.database import StudentStore, _student_id_of
        from core.workbench_journal import recover_import, commit_import

        if _student_id_of(old_sid) == _student_id_of(new_sid):
            return
        roster = StudentStore(store=self.store, username=self.username)
        old_key, new_key = _student_id_of(old_sid), _student_id_of(new_sid)
        old_file = sensitive_filename(old_sid)
        new_file = sensitive_filename(new_sid)
        with ROSTER_WRITE_LOCK:
            recover_import(self.store, self.username)
            rows = roster._load(strict=True)
            if new_key in rows or (self.store.user_dir(roster.uid) / new_file).exists():
                raise CryptoError("目标学号已有学生资料，请检查后再修改。")
            data = self._read(old_file)
            for field, entry in data.get("contacts", {}).items():
                context = self._phone_context(old_sid, field)
                raw = _open(_derive(self._require_key(), context), base64.b64decode(entry["cipher"]), context)
                entry["cipher"] = self.seal_phone(new_sid, field, raw.decode("utf-8"))
            row = rows.pop(old_key)
            row["student_id"] = new_key
            row["updated_at"] = datetime.now().isoformat(timespec="seconds")
            rows[new_key] = row
            payload = {"table": roster.table, "version": 1, "rows": rows}
            commit_import(self.store, self.username, {
                new_file: self._encode(new_file, data),
                old_file: None,
                roster.filename: app_fernet(self.store.root).encrypt(json.dumps(payload).encode("utf-8")),
            })

    def practice_rounds(self) -> list[dict]:
        directory = "sensitive/practice"
        with ROSTER_WRITE_LOCK:
            self._require_key()
            base = self.store.user_dir(self._uid)
            rounds = [self._read(f"{directory}/{path.name}", base)
                      for path in (base / directory).glob("*.enc")]
            return sorted((item for item in rounds if item), key=lambda item: item["started_at"], reverse=True)

    def _practice_ref(self, sid: str) -> str:
        filename = sensitive_filename(sid)
        data = self._read(filename)
        if not data.get("practice_ref"):
            # 记录仅引用随机标记。这个标记随学号更正移动，随学生资料删除。
            data["practice_ref"] = uuid4().hex
            _atomic_write_bytes(self.store.user_dir(self._uid) / filename, self._encode(filename, data))
        return data["practice_ref"]

    def record_practice_answer(self, round_: dict, number: int, mode: str, target: str, selected: str) -> dict:
        from core.database import StudentStore
        from core.mentor_practice import MODE_NAMES, MODE_PHOTOS, ROUND_LENGTH
        from core.workbench_journal import recover_import

        round_id = self._normalize_session_id(round_["id"])
        if mode not in (MODE_NAMES, MODE_PHOTOS) or not 1 <= number <= round_["total"] <= ROUND_LENGTH:
            raise ValueError("题号或题型无效。")
        filename = f"sensitive/practice/{round_id}.enc"
        with ROSTER_WRITE_LOCK:
            self._require_key()
            recover_import(self.store, self.username)
            stored = self._read(filename) or {**round_, "id": round_id, "answers": []}
            answers = stored["answers"]
            if len(answers) == number:
                return stored
            if len(answers) != number - 1:
                raise CryptoError("答题进度已变化，请重新开始练习。")
            active_ids = {row["student_id"].removeprefix("sid:") for row in
                          StudentStore(store=self.store, username=self.username).rows(include_archived=False)}
            target, selected = target.removeprefix("sid:"), selected.removeprefix("sid:")
            if target not in active_ids or selected not in active_ids:
                raise CryptoError("名单已变更，请返回后重新开始练习。")
            target_ref = self._practice_ref(target)
            correct = target == selected
            answers.append({
                "at": datetime.now().isoformat(sep=" ", timespec="microseconds"),
                "mode": mode, "target": target_ref,
                "selected": target_ref if correct else self._practice_ref(selected),
                "correct": correct,
            })
            if len(answers) == stored["total"]:
                from core.mentor_practice import round_settlement_date
                stored["completed_date"] = round_settlement_date(stored)
                stored["settlement_pending"] = True
            _atomic_write_bytes(self.store.user_dir(self._uid) / filename, self._encode(filename, stored))
            return stored

    @staticmethod
    def _normalize_session_id(session_id: str) -> str:
        return normalize_practice_session_id(session_id)

    @classmethod
    def _validate_settled_entry(cls, round_key: object, entry: object) -> None:
        validate_settled_entry(round_key, entry)

    def _read_practice_ledger(self) -> dict:
        from core.mentor_practice import resolve_level

        path = user_file(self.store, self.username, PRACTICE_LEDGER_FILE)
        if path is None:
            raise CryptoError("当前账户不存在，无法读取练习积分账本。")
        if not path.exists():
            base_level = resolve_level(0)
            return {
                "version": 1,
                "total_points": 0,
                "level": base_level.level,
                "title": base_level.title,
                "title_replace_enabled": False,
                "settled": {},
            }
        try:
            raw = load_user_json(self.store, self.username, PRACTICE_LEDGER_FILE, default=None, strict=True)
        except (CryptoError, OSError, ValueError) as error:
            raise StoreCorruptError("练习积分账本无法解密或已损坏。") from error
        return validate_practice_ledger(raw)

    def _write_practice_ledger(self, ledger: dict) -> None:
        save_user_json(self.store, self.username, PRACTICE_LEDGER_FILE, ledger)

    def practice_points_total(self) -> int:
        with ROSTER_WRITE_LOCK:
            self._require_key()
            return int(self._read_practice_ledger()["total_points"])

    def practice_settlement(self, session_id: str):
        from core.mentor_practice import settlement_result_from_dict

        round_id = self._normalize_session_id(session_id)
        with ROSTER_WRITE_LOCK:
            self._require_key()
            entry = self._read_practice_ledger()["settled"].get(round_id)
            if not entry:
                return None
            return settlement_result_from_dict(entry["result"])

    @staticmethod
    def _round_completed_at(stored: dict) -> str:
        answers = stored.get("answers") or []
        if answers and isinstance(answers[-1], dict):
            at = str(answers[-1].get("at") or "").strip()
            if at:
                return at
        return str(stored.get("started_at") or "").strip()

    def _prior_daily_rounds_for_session(
        self,
        ledger: dict,
        target_round_id: str,
        target_day: str,
        target_completed_at: str,
    ) -> tuple[int, int]:
        """按同日完成时间全序统计早于目标轮次的已占额度轮次（含已结算与同日先完成的待结算轮次）。"""
        from core.mentor_practice import (
            MODE_REVIEW,
            REGULAR_MODES,
            consumes_daily_quota,
            round_settlement_date,
        )

        settled = ledger["settled"]
        base = self.store.user_dir(self._uid)
        directory = "sensitive/practice"
        # rid -> (completed_at, kind, correct, total)
        day_rounds: dict[str, tuple[str, str, int, int]] = {}

        practice_dir = base / directory
        if practice_dir.exists():
            for path in practice_dir.glob("*.enc"):
                item = self._read(f"{directory}/{path.name}", base)
                if not item or item.get("settlement_pending") is not True:
                    continue
                total = int(item.get("total", 0))
                answers = item.get("answers") or []
                if total <= 0 or len(answers) != total:
                    continue
                try:
                    rid = self._normalize_session_id(str(item.get("id", "")))
                except ValueError:
                    continue
                item_day = str(item.get("completed_date") or "").strip() or round_settlement_date(item)
                if item_day != target_day:
                    continue
                correct = sum(1 for ans in answers if bool(ans.get("correct")))
                day_rounds[rid] = (
                    self._round_completed_at(item),
                    str(item.get("kind", "")),
                    correct,
                    total,
                )

        # 兜底纳入账本中同日已结算但磁盘练习记录已不存在的条目
        for rid, entry in settled.items():
            if entry.get("day") != target_day or rid in day_rounds:
                continue
            res_data = entry.get("result") or {}
            completed_at = str(entry.get("completed_at") or entry.get("settled_at") or "").strip()
            day_rounds[rid] = (
                completed_at,
                str(entry.get("kind", "")),
                int(res_data.get("correct", 0)),
                int(res_data.get("total", 0)),
            )

        target_key = (target_completed_at, target_round_id)
        ordered = sorted(
            ((meta[0], rid, meta[1], meta[2], meta[3]) for rid, meta in day_rounds.items()),
            key=lambda item: (item[0], item[1]),
        )

        prior_regular = 0
        prior_review = 0
        for completed_at, rid, kind, correct, total in ordered:
            if rid == target_round_id or (completed_at, rid) >= target_key:
                break
            settled_entry = settled.get(rid)
            if settled_entry is not None:
                if not settled_entry.get("consumes_quota"):
                    continue
                entry_kind = str(settled_entry.get("kind", ""))
                if entry_kind in REGULAR_MODES:
                    prior_regular += 1
                elif entry_kind == MODE_REVIEW:
                    prior_review += 1
                continue

            if consumes_daily_quota(
                kind,
                correct=correct,
                total=total,
                completed=True,
                prior_review_scored_rounds=prior_review,
            ):
                if kind in REGULAR_MODES:
                    prior_regular += 1
                elif kind == MODE_REVIEW:
                    prior_review += 1

        return prior_regular, prior_review

    def pending_practice_settlements(self) -> list[str]:
        with ROSTER_WRITE_LOCK:
            self._require_key()
            ledger = self._read_practice_ledger()
            settled = ledger["settled"]
            base = self.store.user_dir(self._uid)
            directory = "sensitive/practice"
            pending: list[tuple[str, str]] = []
            for path in (base / directory).glob("*.enc"):
                item = self._read(f"{directory}/{path.name}", base)
                if not item or item.get("settlement_pending") is not True:
                    continue
                total = int(item.get("total", 0))
                answers = item.get("answers") or []
                if total <= 0 or len(answers) != total:
                    continue
                round_id = self._normalize_session_id(str(item.get("id", "")))
                if round_id in settled:
                    continue
                last_at = self._round_completed_at(item)
                pending.append((last_at, round_id))
            pending.sort(key=lambda pair: (pair[0], pair[1]))
            return [round_id for _, round_id in pending]

    def settle_practice_round(self, session_id: str):
        """以敏感库已保存答题记录为准幂等结算单轮练习积分。

        - 积分账本与无库密称号摘要合并为单份应用级加密载荷原子写入，杜绝分叉；
        - 同 session_id 重复调用直接返回原 SettlementResult，不重复加分、不重复消耗当日轮次；
        - 未答完（len(answers) != total）或升级前无 settlement_pending 标记的历史轮次不结算；
        - 若单次加密写入失败，保留待结算状态，支持同 session_id 重试及跨日/重新解锁后幂等续结；
        - 自然日归属固定为最后一题持久化时的本地日期（YYYY-MM-DD），跨日续结不漂移；
        - 同日额度严格按各轮完成时间顺序分配，先完成但挂起待重试的轮次不会被后完成轮次抢占档位。
        """
        from core.mentor_practice import (
            calculate_settlement,
            consumes_daily_quota,
            round_settlement_date,
            settlement_result_from_dict,
            settlement_result_to_dict,
        )

        round_id = self._normalize_session_id(session_id)
        filename = f"sensitive/practice/{round_id}.enc"
        with ROSTER_WRITE_LOCK:
            self._require_key()
            ledger = self._read_practice_ledger()
            existing = ledger["settled"].get(round_id)
            if existing is not None:
                return settlement_result_from_dict(existing["result"])

            stored = self._read(filename)
            if not stored:
                raise CryptoError("找不到该轮练习记录，无法结算。")
            try:
                stored_id = self._normalize_session_id(str(stored.get("id", "")))
            except ValueError as error:
                raise StoreCorruptError("练习记录轮次编号损坏。") from error
            if stored_id != round_id:
                raise StoreCorruptError("练习记录轮次编号与文件名不一致。")
            total = int(stored.get("total", 0))
            answers = stored.get("answers") or []
            if total <= 0 or len(answers) != total:
                raise ValueError("本轮尚未全部作答完成，无法结算。")
            if stored.get("settlement_pending") is not True:
                raise ValueError("该轮次为历史练习记录，不参与积分结算。")

            normalized_round = {**stored, "id": round_id}
            day = str(stored.get("completed_date") or "").strip() or round_settlement_date(stored)
            completed_at = self._round_completed_at(stored)
            prior_regular, prior_review = self._prior_daily_rounds_for_session(
                ledger,
                round_id,
                day,
                completed_at,
            )
            result = calculate_settlement(
                normalized_round,
                before_points=ledger["total_points"],
                prior_regular_rounds=prior_regular,
                prior_review_scored_rounds=prior_review,
            )
            kind = str(stored.get("kind", ""))
            used_quota = consumes_daily_quota(
                kind,
                correct=result.correct,
                total=result.total,
                completed=True,
                prior_review_scored_rounds=prior_review,
            )

            ledger["total_points"] = result.after_points
            ledger["level"] = result.after_level
            ledger["title"] = result.after_title
            ledger["settled"][round_id] = {
                "session_id": round_id,
                "day": day,
                "completed_at": completed_at,
                "kind": kind,
                "awarded_points": result.awarded_points,
                "consumes_quota": used_quota,
                "settled_at": datetime.now().isoformat(sep=" ", timespec="seconds"),
                "result": settlement_result_to_dict(result),
            }
            self._write_practice_ledger(ledger)
            return result

    def resume_pending_settlements(self) -> list:
        """重新解锁后按完成顺序幂等续结全部待结算的新版轮次。"""
        results = []
        for session_id in self.pending_practice_settlements():
            results.append(self.settle_practice_round(session_id))
        return results

    def options(self) -> dict:
        with ROSTER_WRITE_LOCK:
            return self._read("sensitive/options.enc")

    def save_options(self, data: dict) -> None:
        filename = "sensitive/options.enc"
        with ROSTER_WRITE_LOCK:
            _atomic_write_bytes(self.store.user_dir(self._uid) / filename, self._encode(filename, data))

    def _phone_context(self, sid: str, field: str) -> bytes:
        if field not in CONTACT_FIELDS:
            raise ValueError("不支持的联系方式")
        return "|".join(("phone", sid.removeprefix("sid:"), field)).encode("utf-8")

    def seal_phone(self, sid: str, field: str, number: str) -> str:
        context = self._phone_context(sid, field)
        return base64.b64encode(_seal(_derive(self._require_key(), context), number.encode("utf-8"), context)).decode("ascii")

    def phone(self, sid: str, field: str, *, action: str = "phone_reveal") -> str:
        context = self._phone_context(sid, field)
        with ROSTER_WRITE_LOCK:
            contact = self.student(sid).get("contacts", {}).get(field)
            if not contact:
                return ""
            key = _derive(self._require_key(), context)
            value = _open(key, base64.b64decode(contact["cipher"]), context).decode("utf-8")
            self.audit(action, sid, field)
            return value

    def audit(self, action: str, sid: str = "", field: str = "") -> None:
        with ROSTER_WRITE_LOCK:
            data = load_user_json(self.store, self.username, AUDIT_FILE, {}, strict=True)
            entries = data.get("events", [])
            entries.append({"at": datetime.now().isoformat(timespec="seconds"),
                            "action": action, "student_id": sid, "field": field})
            save_user_json(self.store, self.username, AUDIT_FILE, {"events": entries[-5000:]})
