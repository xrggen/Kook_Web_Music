"""Local OTA orchestration; no HTTP client, source URL or process launcher.

The trusted host must inject a verifying provider and an audited installer.
These are Python ports, not wire schemas or renderer-configurable plugins.
Production does not supply either port in this release.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Iterable, Protocol

from desktop.update_state import UpdateFailure, UpdateStore, exclusive_lock


def version_key(value):
    match = re.fullmatch(r'(0|[1-9][0-9]{0,15})\.(0|[1-9][0-9]{0,15})\.(0|[1-9][0-9]{0,15})(?:-beta\.([1-9][0-9]{0,15}))?', value) if isinstance(value, str) else None
    if not match:
        raise UpdateFailure('OTA_VERSION_UNSUPPORTED')
    values = [int(part) for part in match.groups() if part is not None]
    if any(part > 2**53-1 for part in values):
        raise UpdateFailure('OTA_VERSION_UNSUPPORTED')
    return (*values[:3], 1 if match[4] is None else 0, int(match[4] or 0))


@dataclass(frozen=True)
class Identity:
    project: str
    component: str
    line: str
    target: str
    product: str
    scope: str
    version: str
    release_id: str | None = None
    stage: str = 'stable'
    promotion_target: str | None = None

    def context(self):
        return (self.project, self.component, self.line, self.target, self.product, self.scope)


@dataclass(frozen=True)
class Candidate:
    identity: Identity
    channel: str
    sha256: str
    size: int
    manifest_sha256: str
    minimum_version: str
    security_epoch: int
    promotes_from: tuple[str, ...] = ()
    notes: str = ''


@dataclass(frozen=True)
class CheckRequest:
    current: Identity
    channel: str
    opt_in: bool
    highest_revision: int
    nonce: str
    intent: str
    requested_release_id: str | None


@dataclass(frozen=True)
class VerifiedDecision:
    """Only produced by the trusted signature-verifying adapter, never JSON IPC."""
    request: CheckRequest
    status: str
    candidate: Candidate | None
    catalog_revision: int
    minimum_security_epoch: int
    issued_at: float
    expires_at: float


class VerifyingProvider(Protocol):
    def check(self, request: CheckRequest) -> VerifiedDecision: ...
    def chunks(self, candidate: Candidate, cancelled: threading.Event) -> Iterable[bytes]: ...


class Installer(Protocol):
    def can_install(self, current: Identity, candidate: Candidate) -> bool: ...
    def execute(self, package, candidate: Candidate, transaction_id: str) -> None: ...
    def healthy(self, current: Identity) -> bool: ...


BUSY = {'checking', 'downloading', 'rechecking', 'installing'}
MESSAGES = {
    'idle': '可以检查应用更新。', 'checking': '正在检查更新…',
    'available': '发现可用更新，可下载后选择安装。', 'downloading': '正在准备更新包…',
    'ready': '更新包校验通过，安装前还会重新检查。', 'rechecking': '正在复核安装资格…',
    'installing': '正在执行更新，请勿关闭程序。', 'awaiting-restart': '等待新版启动并确认结果。',
    'confirmed': '新版本身份与健康检查已确认。', 'recovery-required': '上次更新未确认，需要检查恢复状态。',
    'up-to-date': '当前已是符合更新策略的最新版本。',
    'no-compatible-release': '暂无适合当前客户端的更新。',
    'manual-upgrade-required': '当前版本需要通过手动升级迁移。',
    'error': '更新未完成，请检查更新状态后重试。',
}


class UpdateEngine:
    def __init__(self, current: Identity, store: UpdateStore, provider: VerifyingProvider,
                 installer: Installer | None = None, clock=time.time, monotonic=time.monotonic):
        store = UpdateStore(store.base_root, 'product:' + json.dumps(current.context(), separators=(',', ':')))
        self.current, self.store, self.provider, self.installer, self.clock = current, store, provider, installer, clock
        self.monotonic = monotonic
        self._lock, self._operation = threading.RLock(), threading.Lock()
        self._cancel = threading.Event()
        self.state, self.code = 'idle', None
        self.candidate = self.handle = self.package = None
        self.progress = 0
        self.data = store.load()
        journal = self.data['journal']
        if journal and journal.get('stage') != 'confirmed':
            self.state = 'recovery-required'

    def snapshot(self):
        with self._lock:
            candidate = self.candidate
            blocked = self.state in BUSY | {'awaiting-restart', 'recovery-required'}
            return {'state': self.state, 'phase': 'local-logic', 'code': self.code,
                    'current_version': self.current.version, 'project_id': self.current.project,
                    'channel': self.data['channel'], 'prerelease_opt_in': self.data['opt_in'],
                    'can_check': not blocked, 'can_download': self.state == 'available',
                    'can_install': self.state == 'ready' and self.installer is not None,
                    'can_cancel': self.state == 'downloading', 'downloaded_bytes': self.progress,
                    'total_bytes': candidate.size if candidate else 0,
                    'candidate_handle': self.handle,
                    'available_version': candidate.identity.version if candidate else None,
                    'notes': candidate.notes if candidate else '', 'message': MESSAGES[self.state]}

    def subscription(self, channel, opt_in):
        with self._lock:
            if self.state in BUSY | {'awaiting-restart', 'recovery-required'}:
                raise UpdateFailure('OTA_BUSY')
            if type(opt_in) is not bool or (channel, opt_in) not in [('stable', False), ('beta', True)]:
                raise UpdateFailure('OTA_INVALID_REQUEST')
            updated = {**self.data, 'channel': channel, 'opt_in': opt_in}
            self.store.save(updated); self.data = updated
            self.candidate = self.handle = self.package = None
            self.state, self.code = 'idle', None

    def _validate_candidate(self, candidate):
        if not isinstance(candidate, Candidate) or not isinstance(candidate.identity, Identity):
            raise UpdateFailure('OTA_TRUST_ERROR')
        installed, newer = self.current, candidate.identity
        if newer.context() != installed.context():
            raise UpdateFailure('OTA_IDENTITY_MISMATCH')
        try:
            if str(uuid.UUID(newer.release_id, version=4)) != newer.release_id or uuid.UUID(newer.release_id).version != 4:
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise UpdateFailure('OTA_TRUST_ERROR') from None
        current, target = version_key(installed.version), version_key(newer.version)
        if target <= current:
            raise UpdateFailure('OTA_NOT_NEWER')
        if version_key(candidate.minimum_version) > current:
            raise UpdateFailure('OTA_SOURCE_TOO_OLD')
        if candidate.channel not in {'stable', 'beta'} or (candidate.channel == 'beta' and not self.data['opt_in']):
            raise UpdateFailure('OTA_CHANNEL_DENIED')
        if (target[3] == 1 and (candidate.channel != 'stable' or newer.stage != 'stable' or newer.promotion_target is not None)) or (target[3] == 0 and (candidate.channel != 'beta' or newer.stage not in {'beta', 'ga'})):
            raise UpdateFailure('OTA_TRUST_ERROR')
        if newer.stage == 'ga' and newer.promotion_target != '.'.join(map(str, target[:3])):
            raise UpdateFailure('OTA_TRUST_ERROR')
        if newer.stage == 'beta' and newer.promotion_target is not None:
            raise UpdateFailure('OTA_TRUST_ERROR')
        if type(candidate.promotes_from) is not tuple or len(candidate.promotes_from) > 128 or any(not isinstance(value, str) for value in candidate.promotes_from):
            raise UpdateFailure('OTA_TRUST_ERROR')
        if current[3] == 0 and target[3] == 1:
            if not (installed.stage == 'ga' and installed.release_id and installed.promotion_target == newer.version
                    and current[:3] == target[:3] and installed.release_id in candidate.promotes_from):
                raise UpdateFailure('OTA_GA_REQUIRED')
        if any(not isinstance(value, str) or not re.fullmatch('[a-f0-9]{64}', value) for value in [candidate.sha256, candidate.manifest_sha256]):
            raise UpdateFailure('OTA_TRUST_ERROR')
        if type(candidate.size) is not int or not 0 < candidate.size <= 2*1024**3:
            raise UpdateFailure('OTA_PACKAGE_TOO_LARGE')
        if type(candidate.security_epoch) is not int or not self.data['security_epoch'] <= candidate.security_epoch <= 2**53-1:
            raise UpdateFailure('OTA_SECURITY_ROLLBACK')
        if not isinstance(candidate.notes, str) or len(candidate.notes.encode('utf-8')) > 8192:
            raise UpdateFailure('OTA_TRUST_ERROR')

    def _decision(self, intent='discover', candidate=None):
        request = CheckRequest(self.current, self.data['channel'], self.data['opt_in'],
                               self.data['catalog_revision'], secrets.token_hex(16), intent,
                               candidate.identity.release_id if candidate else None)
        decision = self.provider.check(request)
        now = self.clock()
        if not isinstance(decision, VerifiedDecision) or decision.request != request:
            raise UpdateFailure('OTA_TRUST_ERROR')
        if any(type(value) not in {int, float} or not math.isfinite(value) for value in [decision.issued_at, decision.expires_at]):
            raise UpdateFailure('OTA_TRUST_ERROR')
        if not decision.issued_at <= now+60 or not now < decision.expires_at or not 0 < decision.expires_at-decision.issued_at <= 600:
            raise UpdateFailure('OTA_DECISION_EXPIRED')
        for value in [decision.catalog_revision, decision.minimum_security_epoch]:
            if type(value) is not int or not 0 <= value <= 2**53-1:
                raise UpdateFailure('OTA_TRUST_ERROR')
        if decision.catalog_revision < self.data['catalog_revision']:
            raise UpdateFailure('OTA_CATALOG_ROLLBACK')
        if decision.minimum_security_epoch < self.data['security_epoch']:
            raise UpdateFailure('OTA_SECURITY_ROLLBACK')
        if decision.status == 'update-available':
            self._validate_candidate(decision.candidate)
            if decision.candidate.security_epoch < decision.minimum_security_epoch:
                raise UpdateFailure('OTA_SECURITY_ROLLBACK')
        elif decision.status not in {'up-to-date', 'no-compatible-release', 'manual-upgrade-required'} or decision.candidate is not None:
            raise UpdateFailure('OTA_TRUST_ERROR')
        if candidate is not None and decision.candidate != candidate:
            raise UpdateFailure('OTA_CANDIDATE_CHANGED')
        updated = {**self.data, 'catalog_revision': decision.catalog_revision,
                   'security_epoch': decision.minimum_security_epoch}
        self.store.save(updated); self.data = updated
        return decision

    def _run(self, action):
        if not self._operation.acquire(blocking=False):
            raise UpdateFailure('OTA_BUSY')
        try:
            return action()
        except UpdateFailure as error:
            with self._lock:
                self.code = error.code
                if error.code not in {'OTA_BUSY', 'OTA_INVALID_REQUEST', 'OTA_CONFIRMATION_REQUIRED'}:
                    self.state = 'recovery-required' if self.data['journal'] and self.data['journal'].get('stage') != 'confirmed' else 'error'
                    if error.code == 'OTA_VERSION_UNSUPPORTED': self.state = 'manual-upgrade-required'
            raise
        except Exception:
            with self._lock:
                self.code = 'OTA_OPERATION_FAILED'
                self.state = 'recovery-required' if self.data['journal'] and self.data['journal'].get('stage') != 'confirmed' else 'error'
            raise UpdateFailure('OTA_OPERATION_FAILED') from None
        finally:
            self._operation.release()

    def check(self):
        def execute():
            with self._lock:
                if self.state in {'awaiting-restart', 'recovery-required'}:
                    raise UpdateFailure('OTA_BUSY')
                self.state, self.code = 'checking', None
                self.candidate = self.handle = self.package = None
            version_key(self.current.version)
            decision = self._decision()
            with self._lock:
                self.candidate = decision.candidate
                self.handle = secrets.token_hex(16) if self.candidate else None
                self.state = 'available' if self.candidate else decision.status
        return self._run(execute)

    def _require(self, handle, state):
        if self.state != state or not self.candidate or not isinstance(handle, str) or not secrets.compare_digest(handle, self.handle or ''):
            raise UpdateFailure('OTA_INVALID_REQUEST')
        return self.candidate

    def download(self, handle):
        def execute():
            with self._lock:
                candidate = self._require(handle, 'available')
                self.state, self.code, self.progress = 'downloading', None, 0
                self._cancel.clear()
            self.store.prepare()
            if shutil.disk_usage(self.store.root).free < candidate.size + 8*1024**2:
                raise UpdateFailure('OTA_DISK_SPACE')
            name = secrets.token_hex(16)
            partial = self.store.path(name + '.partial')
            digest, deadline = hashlib.sha256(), self.monotonic()+1800
            with partial.open('xb') as output:
                for chunk in self.provider.chunks(candidate, self._cancel):
                    if self._cancel.is_set(): break
                    if self.monotonic() > deadline: raise UpdateFailure('OTA_DOWNLOAD_TIMEOUT')
                    if type(chunk) is not bytes or len(chunk) > 1024**2 or self.progress+len(chunk) > candidate.size:
                        raise UpdateFailure('OTA_SIZE_MISMATCH')
                    output.write(chunk); digest.update(chunk)
                    with self._lock: self.progress += len(chunk)
                output.flush(); os.fsync(output.fileno())
            with self._lock:
                if self._cancel.is_set():
                    self.state, self.code = 'available', 'OTA_CANCELLED'
                    return
                if self.progress != candidate.size:
                    raise UpdateFailure('OTA_SIZE_MISMATCH')
                if digest.hexdigest() != candidate.sha256:
                    raise UpdateFailure('OTA_HASH_MISMATCH')
                ready = self.store.path(name + '.pkg')
                partial.replace(ready)
                self.package, self.state = ready.name, 'ready'
        return self._run(execute)

    def cancel(self):
        with self._lock:
            if self.state != 'downloading': raise UpdateFailure('OTA_INVALID_REQUEST')
            self._cancel.set()

    def install(self, handle, confirmed):
        def execute():
            with self._lock:
                candidate = self._require(handle, 'ready')
                if confirmed is not True: raise UpdateFailure('OTA_CONFIRMATION_REQUIRED')
                if self.installer is None: raise UpdateFailure('OTA_PROFILE_UNAVAILABLE')
                self.state, self.code = 'rechecking', None
            decision = self._decision('install', candidate)
            if self.installer.can_install(self.current, candidate) is not True:
                raise UpdateFailure('OTA_PROFILE_UNAVAILABLE')
            path = self.store.path(self.package)
            digest, size = hashlib.sha256(), 0
            with path.open('rb') as source:
                while chunk := source.read(1024**2): digest.update(chunk); size += len(chunk)
            if size != candidate.size or digest.hexdigest() != candidate.sha256:
                raise UpdateFailure('OTA_HASH_MISMATCH')
            if self.clock() >= decision.expires_at:
                raise UpdateFailure('OTA_DECISION_EXPIRED')
            with exclusive_lock(self.store.path('install.lock'), 'OTA_INSTALL_LOCKED'):
                transaction = uuid.uuid4().hex
                journal = {'transaction': transaction, 'stage': 'prepared',
                           'previous': asdict(self.current), 'target': asdict(candidate.identity),
                           'manifest_sha256': candidate.manifest_sha256, 'artifact_sha256': candidate.sha256,
                           'security_epoch': candidate.security_epoch}
                self.data = {**self.data, 'journal': journal}; self.store.save(self.data)
                with self._lock: self.state = 'installing'
                journal['stage'] = 'installing'; self.store.save(self.data)
                self.installer.execute(path, candidate, transaction)
                journal['stage'] = 'awaiting-restart'; self.store.save(self.data)
                with self._lock: self.state = 'awaiting-restart'
        return self._run(execute)

    def reconcile(self):
        def execute():
            journal = self.data['journal']
            if not journal or journal.get('stage') == 'confirmed': return
            if journal.get('target') != asdict(self.current) or self.installer is None or self.installer.healthy(self.current) is not True:
                raise UpdateFailure('OTA_RECOVERY_REQUIRED')
            epoch = journal.get('security_epoch')
            if type(epoch) is not int or not 0 <= epoch <= 2**53-1:
                raise UpdateFailure('OTA_STATE_INVALID')
            journal['stage'] = 'confirmed'
            self.data['security_epoch'] = max(self.data['security_epoch'], epoch)
            self.store.save(self.data)
            with self._lock: self.state, self.code = 'confirmed', None
        return self._run(execute)
